"""Shared source evidence, with historical permission supplied separately."""
from contextlib import contextmanager
from dataclasses import dataclass
from functools import wraps
from pathlib import Path
import sqlite3
import time

from rrv2.mapping.values import Observation
from .bundles import (BundleRef, InventoryLock, SourceCut, check_legacy_cut, checked_file, descriptor,
                      page_rows, checked_page_row, physical_row, checked_projection_source,
                      checked_projection_anchor)
from .codec import decode, encode
from .coverage import Prefix
from .evidence import raw_evidence
from .publication import DEPENDENCY_BYTES, object_id
from .store import HistoryReader, PayloadUnavailable


class SourceReadOperation:
    def _source_init(self, workspace, dependencies, prefixes, revision=None):
        from .source_authority import SourceAuthority, SourceFact
        self.source_operation = object()
        deadline = time.monotonic() + 30
        if revision is None:
            self.authority = SourceAuthority.for_workspace(self.source_operation, workspace,
                dependencies, prefixes, deadline)
        else:
            self.authority = SourceAuthority(self.source_operation, workspace, revision,
                tuple(SourceFact(*fact) for fact in revision.source_facts), None, deadline, prefixes=prefixes)
            self.authority.bind_references(tuple(SourceFact(*fact) for fact in revision.source_facts), dependencies)
        self.source_result = self.source_error = None
        self.source_progress = True
        self.source_budget = None

    def _source_phase(self, budget=None):
        from .accounting import Budget
        self.source_budget = Budget(terminal=1) if budget is None else budget
        if self.authority.state in ('committed_draining', 'refused_draining', 'closed'):
            self.authority.drain(self.source_budget)
        else:
            self.authority.advance(self.source_operation, self.source_budget)
        self.source_budget.receipt()

    def _source_close(self, cleanup=None):
        from .accounting import Budget
        budget = Budget(terminal=1)
        if cleanup is not None:
            budget.take(2, 'scratch close and removal')
            cleanup()
        self.authority.cancel()
        self._source_phase(budget)
        return self.authority.state == 'closed'


def source_step(method):
    @wraps(method)
    def advance(self):
        self.source_progress = self.authority.state != 'complete'
        if self.source_progress:
            if self.authority.state != 'closed':
                self._source_phase()
                return None
            if self.source_error is not None:
                raise self.source_error
            if self.authority.error is not None:
                raise ValueError(self.authority.error)
            self.source_progress = False
            if hasattr(self, 'result'):
                self.result = self.source_result
            return self.source_result
        from .accounting import Budget
        self.source_budget = Budget(terminal=1)
        try:
            result = method(self)
            if self._source_finished(result):
                self.source_result = self.authority.consume(self.source_operation, lambda: result)
                self.source_progress = True
                return None
            return result
        except (ValueError, TypeError, KeyError, OSError, sqlite3.Error, OverflowError) as error:
            self.source_error = error
            evidence = getattr(self, 'evidence', None)
            if evidence is not None:
                evidence.close()
            self.authority.cancel(str(error))
            self.source_progress = True
            return None
        finally:
            self.source_budget.receipt()
    return advance


def source_stamp(directory):
    result = []
    for name in ("capture.sqlite", "capture.sqlite-wal"):
        try:
            stat = (Path(directory) / name).stat()
            result.append(None if name.endswith("-wal") and stat.st_size == 0 else
                          (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns))
        except FileNotFoundError:
            result.append(None)
    return tuple(result)


def active_prefix(source, prefixes):
    storage = object_id(source.directory)
    return next((prefix for prefix in prefixes
                 if (prefix.source, prefix.storage) == (source.capture, storage)), None)


class Selection(SourceReadOperation):
    def __init__(self, workspace, prefixes=()):
        self.workspace, self.prefixes = workspace, tuple(Prefix.read(p) for p in prefixes)
        self.index, self.cursor = 0, b""
        self.reader = None
        self.sources = {}
        self.best = {}
        self.robots = {alignment.robot for alignment in workspace.alignments}
        self._source_init(workspace, (), self.prefixes)

    def _source_finished(self, result):
        return result is not None

    def close(self):
        if self.reader is not None:
            self.reader.close()
            self.reader = None
        return self._source_close()

    @source_step
    def advance(self):
        if self.index == len(self.workspace.sources):
            selected = tuple(dict(directory=value[0], storage=key[1], capture=key[0],
                bundles=tuple(reference.value() for _, reference in sorted(value[1].items())))
                for key, value in self.sources.items())
            encode(selected, DEPENDENCY_BYTES, 32768)
            return selected
        source = self.workspace.sources[self.index]
        if self.reader is None:
            self.reader = EvidenceReader(source, (), self.prefixes, self.authority, self.source_budget)
            self.storage = self.reader.source_fact().storage
            prefix = self.reader.prefix
            if self.reader.watermark < source.watermark:
                raise ValueError("shared selection source changed")
            self.cut = None
            if prefix is not None:
                self.cut = SourceCut.from_prefix(prefix)
            else:
                fact = self.reader.source_fact()
                self.cut = SourceCut(source.capture, fact.epoch, fact.through, fact.mutation)
            return None
        self.reader.budget = self.source_budget
        rows = ()
        if self.cut is not None:
            try:
                with self.reader.content() as history:
                    try:
                        rows = history.db.execute("SELECT b.digest,b.cut,b.robot,s.seal,s.state,s.destination,"
                            "s.mutation,s.through,s.digest,s.mapping,s.inventory FROM historical_bundles b "
                            "LEFT JOIN portable_bundles p ON p.digest=b.digest LEFT JOIN portable_sources s ON s.source=p.source "
                            "WHERE b.state='installed' AND b.digest>? ORDER BY b.digest LIMIT ?", (self.cursor, 8)).fetchall()
                    except sqlite3.OperationalError as error:
                        if "no such table" not in str(error):
                            raise
                        rows = history.db.execute("SELECT digest,cut,robot FROM historical_bundles "
                            "WHERE state='installed' AND digest>? ORDER BY digest LIMIT ?", (self.cursor, 8)).fetchall()
            except sqlite3.OperationalError as error:
                if "no such table" not in str(error):
                    raise
        self.source_budget.take(max(1, len(rows)) + len(rows), 'selection rows and lineage validation')
        for row in rows:
            digest, raw, robot = row[:3]
            self.cursor = digest
            cut, robot = SourceCut.read(decode(raw)), int.from_bytes(robot, "big")
            if robot not in self.robots:
                continue
            reference = BundleRef(digest, robot, cut)
            if cut.source != self.cut.source:
                if self.reader.prefix is not None:
                    continue
                from .portable import installation
                installation(row[3:] or None, reference, self.cut, watermark=source.watermark)
            elif ((cut.epoch, cut.mutation) != (self.cut.epoch, self.cut.mutation)
                    or cut.through > min(source.watermark, self.cut.through)):
                continue
            lineage = (cut.source, cut.epoch, cut.mutation, robot)
            old = self.best.get(lineage)
            if old is None or (cut.through, digest) > (old.source_cut.through, old.digest):
                self.best[lineage] = reference
        if len(rows) < 8:
            if self.best:
                key = source.capture, self.storage
                _, refs = self.sources.setdefault(key, (source.directory, {}))
                refs.update((ref.digest, ref) for ref in self.best.values())
            self.reader.close()
            self.reader = None
            self.index += 1
            self.cursor, self.best = b"", {}
        return None


@dataclass(frozen=True, slots=True)
class LegacyBundleView:
    reference: BundleRef
    history: HistoryReader
    directory: Path
    value: dict
    portable_source: str | None


class EvidenceReader:
    def __init__(self, source, sources, prefixes, authority, budget=None):
        self.source, self.authority, self.budget = source, authority, budget
        self.spend(1, 'active prefix installation identity')
        self.prefix = active_prefix(source, prefixes)
        self.fact = None
        self.references = tuple(sorted((value
            for dependency in sources if dependency['directory'] == source.directory
            for value in dependency['bundles']),
            key=lambda ref: (ref['source_cut']['source'], ref['source_cut']['epoch'],
                             ref['source_cut']['mutation'], ref['robot'], ref['digest'])))
        self.phase = "descriptor"
        self.reference_index = self.slot = self.row_index = self.emit_index = 0
        self.page = self.original = self.anchor = None
        self.keys = set()

    def spend(self, count, reason):
        if self.budget is not None:
            self.budget.take(count, reason)

    @contextmanager
    def content(self):
        if self.prefix is None:
            self.spend(4, 'source connection, begin, rollback and close')
            with self.authority.content(self.source) as history:
                yield history
        else:
            self.spend(9, 'active source connection, snapshot queries, identity and close')
            self.authority._current(self.authority.operation)
            with HistoryReader(self.source.directory, prefix=self.prefix.value()) as history:
                yield history

    def source_fact(self):
        from .source_authority import SourceFact
        if self.fact is None:
            if self.prefix is None:
                self.fact = self.authority.fact(self.source)
            else:
                with self.content() as history:
                    self.spend(3, 'active source fact and installation identities')
                    row = history.db.execute(
                        'SELECT i.source,e.epoch,e.mutation,e.through FROM capture_identity i '
                        'JOIN capture_current c ON c.id=1 JOIN capture_epochs e ON e.epoch=c.epoch '
                        'WHERE i.id=1').fetchone()
                    if row is None or row[0] != self.source.capture or row[3] < history.source_watermark:
                        raise ValueError('build source facts do not match observed raw maximum')
                    self.fact = SourceFact(self.source.name, self.source.directory, row[0],
                        object_id(self.source.directory),
                        object_id(Path(self.source.directory) / 'capture.sqlite'), *row[1:])
        return self.fact

    @property
    def watermark(self):
        return self.prefix.through if self.prefix is not None else self.authority.watermarks[self.source.directory]

    @property
    def completeness(self):
        if self.prefix is None:
            return dict(state='complete', admission_loss=0, writer_loss=0)
        with self.content() as history:
            return history.completeness

    def raw(self, after):
        with self.content() as history:
            self.spend(1, 'raw observation seek')
            row = history.db.execute(
                "SELECT e.ordinal,c.hash,c.path,c.bytes,coalesce(f.count,0),e.key FROM events e "
                "JOIN chunks c ON c.hash=e.chunk LEFT JOIN conflicts f ON f.key=e.key "
                "WHERE e.kind='observation' AND e.ordinal>? AND e.ordinal<=? "
                "ORDER BY e.ordinal LIMIT 1", (after, self.source.watermark)).fetchone()
            if row is None:
                return None
            self.spend(4, 'raw file open, read, close and evidence validation')
            try:
                value = raw_evidence(history._read(*row[1:4]))
            except (ValueError, TypeError, KeyError, OSError) as error:
                return UnavailableRawContribution(self.source, row[0], row[5], error)
            return RawContribution(self.source, row[0], value, row[4])

    @contextmanager
    def bundle(self):
        reference = BundleRef.read(self.references[self.reference_index])
        with self.content() as history:
            self.spend(6, 'inventory and bundle lock open, acquire and close')
            with InventoryLock(self.source.directory), InventoryLock(self.source.directory, bundle=reference.digest):
                self.spend(5, 'descriptor metadata, file open/read/close and identity')
                row = history.db.execute(
                    "SELECT b.cut,b.robot,f.bytes FROM historical_bundles b JOIN historical_files f ON f.hash=b.digest "
                    "WHERE b.digest=? AND b.state='installed' AND f.kind='descriptor' AND f.state='ready'",
                    (reference.digest,)).fetchone()
                if row is None:
                    raise ValueError('historical bundle is not installed')
                value = checked_file(history.directory, reference.digest, 'descriptor', row[2])
                cut = descriptor(value)
                if (cut != reference.source_cut or value['robot'] != reference.robot
                        or decode(row[0]) != cut.value() or int.from_bytes(row[1], 'big') != reference.robot):
                    raise ValueError('historical descriptor identity')
                self.spend(1 if self.prefix is not None or cut.source == self.source.capture else 2,
                           'current source cut and portable installation')
                portable_source = check_legacy_cut(history, reference, self.prefix)
                yield LegacyBundleView(reference, history, history.directory, value, portable_source)

    def historical(self):
        if self.reference_index == len(self.references):
            return Complete()
        with self.bundle() as bundle:
            if self.slot == len(bundle.value['pages']):
                self.reference_index += 1
                self.slot = 0
                self.phase = 'descriptor'
                return Pending()
            expected = bundle.value['pages'][self.slot]
            self.spend(4, 'page metadata and exact file open/read/close')
            metadata = bundle.history.db.execute(
                "SELECT bytes FROM historical_files WHERE hash=? AND kind='page' AND state='ready'",
                (expected,)).fetchone()
            if metadata is None:
                raise ValueError('historical page is unavailable')
            value = checked_file(bundle.directory, expected, 'page', metadata[0])
            if self.page is None:
                self.spend(1, 'provisional page envelope')
                self.page = page_rows(value)
                self.phase = 'row'
                self.row_index = self.emit_index = 0
                self.keys.clear()
                return Pending()
            if value != dict(version=1, rows=self.page):
                raise ValueError('historical page changed during proof')
            row = self.page[self.row_index] if self.row_index < len(self.page) else None
            if self.phase == 'row':
                self.spend(1, 'historical row schema and geometry')
                checked_page_row(row, self.keys)
                self.phase = 'original'
            elif self.phase in ('original', 'anchor'):
                key = (Observation.read(row['observation']).id.key if self.phase == 'original'
                       else decode(row['definition']['origin'])[0])
                try:
                    if bundle.portable_source is None:
                        self.spend(5, 'original physical row, file open/read/close and validation')
                        found = physical_row(bundle.history, key, bundle.reference.source_cut.through)
                    else:
                        from .portable import original_row
                        self.spend(9, 'portable mapping, receipt, physical row, file and identity proofs')
                        found = original_row(bundle.history, bundle.portable_source, key,
                                             bundle.reference.source_cut.through)
                except PayloadUnavailable as error:
                    self.close()
                    return UnavailableHistoricalContribution(error)
                if self.phase == 'original':
                    self.original, self.phase = found, 'source'
                else:
                    self.anchor, self.phase = found, 'origin'
            elif self.phase == 'source':
                self.spend(1, 'projection original source facts')
                checked_projection_source(row, self.original, bundle.reference.robot)
                self.phase = 'anchor'
            elif self.phase == 'origin':
                self.spend(1, 'projection original anchor evidence')
                checked_projection_anchor(row, self.original[1], self.anchor)
                self.original = self.anchor = None
                self.row_index += 1
                self.phase = 'emit' if self.row_index == len(self.page) else 'row'
            elif self.phase == 'emit':
                self.spend(1, 'checked historical contribution')
                row = self.page[self.emit_index]
                self.emit_index += 1
                if self.emit_index == len(self.page):
                    self.page = None
                    self.slot += 1
                    self.phase = 'descriptor'
                return HistoricalContribution(self.source, bundle.reference, row)
        return Pending()

    def close(self):
        self.page = self.original = self.anchor = None
        self.keys.clear()


@dataclass(frozen=True)
class Pending:
    pass


@dataclass(frozen=True)
class Complete:
    pass


@dataclass(frozen=True)
class RawContribution:
    source: object
    ordinal: int
    value: dict
    conflicts: int


@dataclass(frozen=True)
class UnavailableRawContribution:
    source: object
    ordinal: int
    key: bytes
    error: Exception


@dataclass(frozen=True)
class HistoricalContribution:
    source: object
    reference: BundleRef
    row: dict


@dataclass(frozen=True)
class UnavailableHistoricalContribution:
    error: PayloadUnavailable


class EvidenceStream:
    def __init__(self, workspace, dependencies, prefixes, authority):
        self.workspace, self.dependencies, self.prefixes, self.authority = workspace, dependencies, prefixes, authority
        self.readers = []
        self.index = self.cursor = 0
        self.phase = 'open'
        self.facts, self.sources = [], []

    def advance(self, budget):
        if self.phase == 'open':
            if self.index < len(self.workspace.sources):
                source = self.workspace.sources[self.index]
                reader = EvidenceReader(source, self.dependencies, self.prefixes, self.authority, budget)
                if source.watermark > reader.watermark:
                    raise ValueError('source identity or watermark unavailable')
                self.facts.append(reader.source_fact())
                self.readers.append(reader)
                self.index += 1
                return Pending()
            self.index = 0
            self.phase = 'metadata'
        if self.phase == 'metadata':
            if self.index < len(self.readers):
                reader = self.readers[self.index]
                reader.budget = budget
                complete = reader.completeness
                self.sources.append((reader.source.name, reader.source.capture, reader.source.watermark,
                    complete['state'], complete['admission_loss'], complete['writer_loss']))
                self.index += 1
                return Pending()
            self.index = 0
            self.phase = 'raw'
        if self.index == len(self.readers):
            if self.phase == 'raw':
                self.phase, self.index = 'historical', 0
            else:
                return Complete()
        reader = self.readers[self.index]
        reader.budget = budget
        if self.phase == 'raw':
            row = reader.raw(self.cursor)
            if row is None:
                self.index += 1
                self.cursor = 0
                return Pending()
            self.cursor = row.ordinal
            return row
        result = reader.historical()
        if isinstance(result, Complete):
            self.index += 1
            return Pending()
        return result

    def close(self):
        for reader in self.readers:
            reader.close()
