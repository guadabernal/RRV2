"""Shared source evidence, with historical permission supplied separately."""
from contextlib import contextmanager
from functools import wraps
from pathlib import Path
import sqlite3
import time

from rrv2.mapping.values import Observation, enrich, merge_projections, projection_evidence
from .bundles import BundleReader, BundleRef, InventoryLock, SourceCut, WORK, checked_file, descriptor
from .codec import decode
from .coverage import Prefix
from .evidence import raw_evidence
from .publication import dependencies, object_id
from .store import HistoryReader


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

    def _source_phase(self):
        from .accounting import Budget
        self.source_budget = Budget(terminal=1)
        if self.authority.state in ('committed_draining', 'refused_draining', 'closed'):
            self.authority.drain(self.source_budget)
        else:
            self.authority.advance(self.source_operation, self.source_budget)
        self.source_budget.receipt()

    def _source_close(self):
        self.authority.cancel()
        self._source_phase()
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
        try:
            result = method(self)
            if self._source_finished(result):
                self.source_result = self.authority.consume(self.source_operation, lambda: result)
                self.source_progress = True
                return None
            return result
        except (ValueError, TypeError, KeyError, OSError, sqlite3.Error, OverflowError) as error:
            self.source_error = error
            self.authority.cancel(str(error))
            self.source_progress = True
            return None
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
            return dependencies(tuple(dict(directory=value[0], storage=key[1], capture=key[0],
                bundles=tuple(reference.value() for _, reference in sorted(value[1].items())))
                for key, value in self.sources.items()))
        source = self.workspace.sources[self.index]
        if self.reader is None:
            self.reader = EvidenceReader(source, (), self.prefixes, self.authority)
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
        rows = ()
        if self.cut is not None:
            try:
                with self.reader.content() as history:
                    rows = history.db.execute("SELECT digest,cut,robot FROM historical_bundles "
                        "WHERE state='installed' AND digest>? ORDER BY digest LIMIT ?", (self.cursor, WORK)).fetchall()
            except sqlite3.OperationalError as error:
                if "no such table" not in str(error):
                    raise
        for digest, raw, robot in rows:
            self.cursor = digest
            cut, robot = SourceCut.read(decode(raw)), int.from_bytes(robot, "big")
            if (robot not in self.robots or (cut.source, cut.epoch, cut.mutation) !=
                    (self.cut.source, self.cut.epoch, self.cut.mutation)
                    or cut.through > min(source.watermark, self.cut.through)):
                continue
            reference = BundleRef(digest, robot, cut)
            old = self.best.get(robot)
            if old is None or (cut.through, digest) > (old.source_cut.through, old.digest):
                self.best[robot] = reference
        if len(rows) < WORK:
            if self.best:
                key = source.capture, self.storage
                _, refs = self.sources.setdefault(key, (source.directory, {}))
                refs.update((ref.digest, ref) for ref in self.best.values())
            self.reader.close()
            self.reader = None
            self.index += 1
            self.cursor, self.best = b"", {}
        return None


class EvidenceReader:
    def __init__(self, source, sources, prefixes, authority):
        self.source, self.authority = source, authority
        self.prefix = active_prefix(source, prefixes)
        self.references = {}
        storage = self.source_fact().storage
        for dependency in sources:
            if (dependency['capture'], dependency['storage']) != (source.capture, storage):
                continue
            for value in dependency['bundles']:
                reference = BundleRef.read(value)
                old = self.references.get(reference.robot)
                if reference.source_cut.through <= source.watermark and (old is None or
                        (reference.source_cut.through, reference.digest) > (old.source_cut.through, old.digest)):
                    self.references[reference.robot] = reference

    @contextmanager
    def content(self):
        if self.prefix is None:
            with self.authority.content(self.source) as history:
                yield history
        else:
            self.authority._current(self.authority.operation)
            with HistoryReader(self.source.directory, prefix=self.prefix.value()) as history:
                yield history

    def source_fact(self):
        from .source_authority import SourceFact
        if self.prefix is None:
            return self.authority.fact(self.source)
        with self.content() as history:
            row = history.db.execute(
                'SELECT i.source,e.epoch,e.mutation,e.through FROM capture_identity i '
                'JOIN capture_current c ON c.id=1 JOIN capture_epochs e ON e.epoch=c.epoch '
                'WHERE i.id=1').fetchone()
            if row is None or row[0] != self.source.capture or row[3] < history.source_watermark:
                raise ValueError('build source facts do not match observed raw maximum')
            return SourceFact(self.source.name, self.source.directory, row[0],
                              object_id(self.source.directory),
                              object_id(Path(self.source.directory) / 'capture.sqlite'), *row[1:])

    @property
    def watermark(self):
        return self.prefix.through if self.prefix is not None else self.authority.watermarks[self.source.directory]

    @property
    def completeness(self):
        if self.prefix is None:
            return dict(state='complete', admission_loss=0, writer_loss=0)
        with self.content() as history:
            return history.completeness

    def event(self, key, through):
        with self.content() as history:
            return history.db.execute(
                'SELECT e.digest,c.hash,c.path,c.bytes,coalesce(f.count,0),e.ordinal '
                'FROM events e JOIN chunks c ON c.hash=e.chunk '
                'LEFT JOIN conflicts f ON f.key=e.key WHERE e.key=? AND e.ordinal<=?',
                (key, through)).fetchone()

    def _read(self, *row):
        with self.content() as history:
            return self.evidence(history, history._read(*row))

    def observation_page(self, **query):
        with self.content() as history:
            cursor, rows = history.observation_page(**query)
            return cursor, tuple((ordinal, self.evidence(history, value), conflicts) for ordinal, value, conflicts in rows)

    def evidence(self, history, value):
        value = raw_evidence(value)
        original = Observation.read(value["observation"])
        reference = self.references.get(original.id.robot)
        if reference is None:
            return value
        with InventoryLock(self.source.directory), InventoryLock(self.source.directory, bundle=reference.digest):
            bundle = BundleReader.__new__(BundleReader)
            bundle.reference, bundle.history = reference, history
            bundle.directory = history.directory
            row = history.db.execute(
                "SELECT b.cut,b.robot,f.bytes FROM historical_bundles b JOIN historical_files f ON f.hash=b.digest "
                "WHERE b.digest=? AND b.state='installed' AND f.kind='descriptor' AND f.state='ready'",
                (reference.digest,)).fetchone()
            if row is None:
                raise ValueError('historical bundle is not installed')
            bundle.value = checked_file(history.directory, reference.digest, 'descriptor', row[2])
            cut = descriptor(bundle.value)
            if (cut != reference.source_cut or bundle.value['robot'] != reference.robot
                    or decode(row[0]) != cut.value() or int.from_bytes(row[1], 'big') != reference.robot):
                raise ValueError('historical descriptor identity')
            bundle._check_cut(self.prefix)
            row = history.db.execute('SELECT k.slot FROM historical_bundles b JOIN historical_keys k '
                'ON k.owner=b.owner WHERE b.digest=? AND k.key=?', (reference.digest, original.id.key)).fetchone()
            rows = () if row is None else bundle._page(row[0])
        if not rows:
            return value
        matches = [item for item in rows if Observation.read(item["observation"]).id == original.id]
        if len(matches) != 1 or matches[0]["physical"] != original.content_hash:
            raise ValueError("shared historical physical identity")
        historical = matches[0]
        projected = Observation.read(historical["observation"])
        combined = enrich(original, projected)
        projections, _ = merge_projections(value["projections"], projection_evidence(projected, historical["geometry"]))
        chosen = original.pose is None and combined.pose is not None
        return dict(value, observation=combined.value(),
                    geometry=historical["geometry"] if chosen else value["geometry"], projections=projections)

    def close(self):
        self.references.clear()
