"""Private, finite source proof held through one synchronous consume action."""
from contextlib import contextmanager
from dataclasses import dataclass, replace
import math
import os
from pathlib import Path
import sqlite3
import stat
import time

from .bundles import BundleRef, InventoryLock, SourceCut, checked_file, descriptor
from .codec import decode
from .coverage import SOURCE_KINDS, counter, identity
from .ownership import SourceOwnership, canonical_directory
from .publication import checked_envelope


@dataclass(frozen=True, slots=True)
class SourceFact:
    name: str
    directory: str
    capture: str
    storage: tuple
    database: tuple
    epoch: str
    mutation: int
    through: int

    def __post_init__(self):
        identity(self.capture)
        identity(self.epoch)
        counter(self.mutation)
        counter(self.through)
        path = canonical_directory(self.directory)
        if not Path(self.directory).is_absolute() or '..' in path.parts:
            raise ValueError("source fact requires a canonical absolute directory")
        for value in (self.storage, self.database):
            if (type(value) is not tuple or len(value) != 2
                    or any(type(n) is not int or n < 0 for n in value)):
                raise ValueError("invalid source installation fact")


@dataclass(frozen=True, slots=True)
class SelectedSource:
    name: str
    directory: str
    capture: str
    storage: tuple | None
    database: tuple | None = None



def bind_sources(workspace, revision, facts, publication, prefixes=()):
    if (type(facts) is not tuple or len(facts) != len(workspace.sources)
            or not 1 <= len(facts) <= 16 or revision.selection != workspace.selection
            or len(revision.sources) != len(facts)):
        raise ValueError("source manifest does not match revision selection")
    by_path, by_inode = {}, {}
    for selected, built, fact in zip(workspace.sources, revision.sources, facts):
        if type(fact) is not SourceFact:
            raise ValueError("missing frozen build source fact")
        if ((selected.name, selected.directory, selected.capture) !=
                (fact.name, fact.directory, fact.capture)
                or built[:3] != (fact.name, fact.capture, selected.watermark)
                or built[3:] not in (('complete', 0, 0), ('open', 0, 0))
                or selected.watermark > fact.through):
            raise ValueError("source revision vector changed")
        if fact.directory in by_path or fact.database in by_inode:
            raise ValueError("ambiguous or aliased SQLite source namespace")
        by_path[fact.directory] = fact
        by_inode[fact.database] = fact.directory
    references = {fact.directory: () for fact in facts}
    if publication is not None:
        checked_envelope(publication)
        for dependency in publication['dependencies']:
            fact = by_path.get(dependency['directory'])
            if (fact is None or (dependency['capture'], dependency['storage']) !=
                    (fact.capture, fact.storage)):
                raise ValueError("publication source is outside the workspace manifest")
            references[fact.directory] = tuple(BundleRef.read(ref) for ref in dependency['bundles'])
    external = []
    for fact in facts:
        active = next((prefix for prefix in prefixes
                       if (prefix.source, prefix.storage) == (fact.capture, fact.storage)), None)
        if active is not None:
            if ((active.epoch, active.mutation) != (fact.epoch, fact.mutation)
                    or revision.sources[facts.index(fact)][2] > active.through):
                raise ValueError('active source facts changed')
        else:
            if revision.sources[facts.index(fact)][3:] != ('complete', 0, 0):
                raise ValueError('external source was not complete at build')
            external.append((fact, references[fact.directory]))
    return tuple(sorted(external, key=lambda item: (item[0].database, item[0].directory)))


class SourceAuthority:
    def __init__(self, operation, workspace, revision, facts, publication, deadline, *, prefixes=()):
        if not isinstance(deadline, (float, int)) or not math.isfinite(deadline):
            raise ValueError("invalid original source deadline")
        self._initialize(operation, bind_sources(workspace, revision, facts, publication, prefixes), deadline)
        self.minimums = {source.directory: source.watermark for source in workspace.sources}

    @classmethod
    def for_reference(cls, operation, dependency, reference, deadline):
        selected = SelectedSource('source', dependency['directory'], dependency['capture'], dependency['storage'])
        value = cls.__new__(cls)
        value._initialize(operation, ((selected, (reference,)),), deadline)
        return value

    @classmethod
    def for_workspace(cls, operation, workspace, dependencies, prefixes, deadline):
        if not 1 <= len(workspace.sources) <= 16:
            raise ValueError('invalid source count')
        selected = {source.directory: source for source in workspace.sources}
        if len(selected) != len(workspace.sources):
            raise ValueError('ambiguous source directory')
        refs = {}
        for dependency in dependencies:
            source = selected.get(dependency['directory'])
            if source is None or source.capture != dependency['capture']:
                raise ValueError('dependency is outside source workspace')
            refs[source.directory] = dependency
        sources = tuple((SelectedSource(source.name, source.directory, source.capture,
            None if source.directory not in refs else refs[source.directory]['storage']),
            tuple(BundleRef.read(ref) for ref in refs.get(source.directory, {}).get('bundles', ())))
            for source in workspace.sources)
        value = cls.__new__(cls)
        value._initialize(operation, sources, deadline)
        value.state = 'resolving'
        value.prefixes = prefixes
        value.minimums = {source.directory: source.watermark for source in workspace.sources}
        value.resolved = []
        return value

    @classmethod
    def conditional(cls, operation, workspace, revision, facts, publication, deadline, *, prefixes=()):
        value = cls(operation, workspace, revision, facts, publication, deadline, prefixes=prefixes)
        value.conditional_parent = True
        value.state = 'opening' if value.sources else 'complete'
        return value

    def _initialize(self, operation, sources, deadline):
        if not isinstance(deadline, (float, int)) or not math.isfinite(deadline):
            raise ValueError('invalid original source deadline')
        self.sources = sources
        self.operation, self.deadline = operation, min(deadline, time.monotonic() + 30)
        self.state = 'acquiring' if self.sources else 'complete'
        self.locks = []
        self.db = None
        self.index = self.reference = 0
        self.path_index = 1
        self.cursor = None
        self.version = None
        self.read_mode = None
        self.read_modes = {}
        self.watermarks = {}
        self.error = None
        self.conditional_parent = self.leases_only = False

    def _current(self, operation):
        if operation != self.operation or time.monotonic() >= self.deadline:
            raise ValueError("source operation changed or expired")

    def bind_references(self, facts, sources):
        from .publication import dependencies
        by_path = {fact.directory: fact for fact in facts}
        references = {}
        for source in dependencies(sources):
            fact = by_path.get(source['directory'])
            if fact is None or (fact.capture, fact.storage) != (source['capture'], source['storage']):
                raise ValueError('dependency is outside source manifest')
            references[fact.directory] = tuple(BundleRef.read(ref) for ref in source['bundles'])
        self.sources = tuple((fact, references.get(fact.directory, ())) for fact, _ in self.sources)

    def cancel(self, reason='cancelled'):
        if self.state not in ('committed_draining', 'closed'):
            self.error = reason
            self.state = 'refused_draining'

    def _open_mode(self, directory, budget):
        sidecars = {}
        for suffix in ('-wal', '-journal'):
            budget.take(1, 'source recovery sidecar admission')
            try:
                value = (directory / ('capture.sqlite' + suffix)).lstat()
            except FileNotFoundError:
                value = None
            if value is not None and (not stat.S_ISREG(value.st_mode) or value.st_nlink != 1):
                raise ValueError('source recovery sidecar is not a single-link regular file')
            sidecars[suffix] = value
        journal, wal = sidecars['-journal'], sidecars['-wal']
        if journal is not None and journal.st_size:
            raise ValueError('source journal requires recovery')
        if wal is None or not wal.st_size:
            return 'immutable'
        budget.take(2, 'source WAL shared-memory identity and write-access admission')
        path = directory / 'capture.sqlite-shm'
        try:
            shared = path.lstat()
        except FileNotFoundError:
            raise ValueError('source WAL requires existing read-only shared memory') from None
        if (not stat.S_ISREG(shared.st_mode) or shared.st_nlink != 1
                or os.access(path, os.W_OK)):
            raise ValueError('source WAL requires existing read-only shared memory')
        return 'readonly_wal'

    @contextmanager
    def _read(self, budget):
        versioned = self.read_mode == 'readonly_wal'
        budget.take(4 if versioned else 2, 'source short transaction and applicable version brackets')
        if versioned:
            before = self.db.execute('PRAGMA data_version').fetchone()[0]
            if self.version is None:
                self.version = before
            if before != self.version:
                raise ValueError('source data version changed')
        self.db.execute('BEGIN')
        try:
            yield
        finally:
            self.db.rollback()
        if versioned and self.db.execute('PRAGMA data_version').fetchone()[0] != self.version:
            raise ValueError('source data version changed')

    def advance(self, operation, budget):
        if self.state in ('committed_draining', 'refused_draining', 'closed'):
            return self.state
        try:
            self._current(operation)
            if self.state == 'complete':
                return self.state
            fact, refs = self.sources[self.index]
            if self.state == 'resolving':
                parts = Path(fact.directory).parts
                if self.path_index < len(parts):
                    budget.take(1, 'resolve source path component')
                    item = Path(*parts[:self.path_index + 1]).lstat()
                    if not stat.S_ISDIR(item.st_mode):
                        raise ValueError('source path is not canonical')
                    self.path_index += 1
                    return self.state
                budget.take(2, 'resolve source directory and database identities')
                directory = Path(fact.directory).lstat()
                database = (Path(fact.directory) / 'capture.sqlite').lstat()
                if not stat.S_ISREG(database.st_mode) or database.st_nlink != 1:
                    raise ValueError('source database is not a single-link regular file')
                storage = directory.st_dev, directory.st_ino
                inode = database.st_dev, database.st_ino
                if fact.storage is not None and fact.storage != storage:
                    raise ValueError('source dependency installation changed')
                if any(saved.database == inode for saved, _ in self.resolved):
                    raise ValueError('aliased source database')
                self.resolved.append((replace(fact, storage=storage, database=inode), refs))
                self.index += 1
                self.path_index = 1
                if self.index == len(self.sources):
                    self.sources = tuple(sorted((item for item in self.resolved if not any(
                        (prefix.source, prefix.storage) == (item[0].capture, item[0].storage)
                        for prefix in self.prefixes)), key=lambda item: (item[0].database, item[0].directory)))
                    self.resolved.clear()
                    self.index = 0
                    self.state = 'acquiring' if self.sources else 'complete'
            elif self.state == 'acquiring':
                parts = Path(fact.directory).parts
                if self.path_index < len(parts):
                    budget.take(1, 'canonical source path component')
                    item = Path(*parts[:self.path_index + 1]).lstat()
                    if not stat.S_ISDIR(item.st_mode):
                        raise ValueError('source directory is not a canonical SQLite namespace')
                    self.path_index += 1
                    return self.state
                budget.require(11)
                owner = SourceOwnership(fact.directory, budget=budget, namespace_checked=True)
                self.locks.append(owner)
                owner.acquire_shared(budget)
                if (fact.database is not None and owner.identity != fact.database or owner.directory_identity != fact.storage):
                    raise ValueError('source installation changed')
                if type(fact) is SelectedSource:
                    self.sources = (*self.sources[:self.index], (replace(fact, database=owner.identity), refs),
                                    *self.sources[self.index + 1:])
                self.state = 'opening'
                if self.leases_only:
                    self.index += 1
                    self.path_index = 1
                    self.state = 'complete' if self.index == len(self.sources) else 'acquiring'
            elif self.state == 'opening':
                budget.require(10)
                directory = Path(fact.directory)
                self.read_mode = self._open_mode(directory, budget)
                self.read_modes[fact.directory] = self.read_mode
                query = '?mode=ro&immutable=1' if self.read_mode == 'immutable' else '?mode=ro'
                budget.take(1, 'source proof connection')
                self.db = sqlite3.connect((directory / 'capture.sqlite').as_uri() + query,
                                          uri=True, timeout=0, isolation_level=None, cached_statements=0)
                self.state = 'proving'
                with self._read(budget):
                    budget.take(1, 'source epoch identity and completeness')
                    row = self.db.execute(
                        'SELECT i.source,e.epoch,e.mutation,e.through,e.state,e.healthy,'
                        's.state,s.admission_loss,s.writer_loss FROM capture_current c '
                        'JOIN capture_epochs e ON e.epoch=c.epoch JOIN capture_identity i ON i.id=1 '
                        'JOIN capture_status s ON s.id=1 WHERE c.id=1').fetchone()
                    if type(fact) is SelectedSource:
                        if row is None or row[0] != fact.capture or row[4:] != ('sealed', 1, 'complete', 0, 0):
                            raise ValueError('selected source is not clean and sealed')
                        fact = SourceFact(fact.name, fact.directory, fact.capture, fact.storage,
                                          fact.database, row[1], row[2], row[3])
                        if fact.through < getattr(self, 'minimums', {}).get(fact.directory, 0):
                            raise ValueError('source watermark is unavailable')
                        self.sources = (*self.sources[:self.index], (fact, refs), *self.sources[self.index + 1:])
                    if (row != (fact.capture, fact.epoch, fact.mutation, fact.through,
                                'sealed', 1, 'complete', 0, 0)
                            or any(type(row[n]) is not int for n in (2, 3, 5, 7, 8))):
                        raise ValueError('source seal does not match frozen build facts')
            elif self.state == 'proving':
                budget.require(12)
                with self._read(budget):
                    query = ('SELECT ordinal,kind FROM events ORDER BY ordinal DESC LIMIT 8'
                             if self.cursor is None else
                             'SELECT ordinal,kind FROM events WHERE ordinal<? ORDER BY ordinal DESC LIMIT 8')
                    rows = self.db.execute(query, () if self.cursor is None else (self.cursor,)).fetchall()
                    budget.take(max(1, len(rows)), 'unfiltered reverse source rows')
                    if self.cursor is None:
                        self.watermarks[fact.directory] = rows[0][0] if rows else 0
                    maximum = 0 if not rows else None
                    for ordinal, kind in rows:
                        counter(ordinal)
                        if type(kind) is not str:
                            raise ValueError('invalid source event kind')
                        if kind in SOURCE_KINDS:
                            maximum = ordinal
                            break
                    if maximum is not None:
                        if maximum != fact.through:
                            raise ValueError('source raw maximum does not match sealed through')
                        self.state = 'checking_references'
                    elif rows:
                        self.cursor = rows[-1][0]
            elif self.state == 'checking_references':
                if self.reference < len(refs):
                    budget.require(12)
                    ref = refs[self.reference]
                    foreign = ref.source_cut.source != fact.capture
                    if not foreign and ((ref.source_cut.epoch, ref.source_cut.mutation) !=
                            (fact.epoch, fact.mutation) or ref.source_cut.through > fact.through):
                        raise ValueError('reference is outside frozen source facts')
                    with self._read(budget):
                        if foreign:
                            from .portable import installed
                            budget.take(1, 'portable original seal and destination installation')
                            installed(self.db, ref, SourceCut(fact.capture, fact.epoch, fact.through, fact.mutation),
                                      watermark=getattr(self, 'minimums', {}).get(fact.directory))
                        budget.take(8, 'inventory/descriptor opens, locks, closes, installed row and file')
                        with InventoryLock(fact.directory), InventoryLock(fact.directory, bundle=ref.digest):
                            row = self.db.execute(
                                'SELECT b.cut,b.robot,f.bytes FROM historical_bundles b '
                                'JOIN historical_files f ON f.hash=b.digest '
                                "WHERE b.digest=? AND b.state='installed' AND f.state='ready'",
                                (ref.digest,)).fetchone()
                            if row is None:
                                raise ValueError('historical bundle is not installed')
                            value = checked_file(Path(fact.directory), ref.digest, 'descriptor', row[2])
                            cut = descriptor(value)
                            if (cut != ref.source_cut or value['robot'] != ref.robot
                                    or decode(row[0]) != cut.value()
                                    or int.from_bytes(row[1], 'big') != ref.robot):
                                raise ValueError('historical descriptor identity mismatch')
                    self.reference += 1
                else:
                    budget.take(1, 'close completed source proof connection')
                    self.db.close()
                    self.db = None
                    self.index += 1
                    if self.index == len(self.sources):
                        self.state = 'complete'
                    else:
                        self.state = 'opening' if self.conditional_parent else 'acquiring'
                        self.reference, self.path_index = 0, 1
                        self.cursor = self.version = self.read_mode = None
            return self.state
        except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, OverflowError) as error:
            self.cancel(str(error))
            return self.state

    def fact(self, source):
        self._current(self.operation)
        if self.state != 'complete' or self.leases_only:
            raise ValueError('source content requires completed live proof')
        fact = next((fact for fact, _ in self.sources if fact.directory == source.directory), None)
        if fact is None or (fact.name, fact.capture) != (source.name, source.capture):
            raise ValueError('source is outside live proof')
        return fact

    @contextmanager
    def content(self, source):
        from .store import HistoryReader
        fact = self.fact(source)
        if self.db is not None:
            raise ValueError('source connection already in use')
        mode = self.read_modes[fact.directory]
        query = '?mode=ro&immutable=1' if mode == 'immutable' else '?mode=ro'
        self.db = sqlite3.connect((Path(fact.directory) / 'capture.sqlite').as_uri() + query,
                                 uri=True, timeout=0, isolation_level=None, cached_statements=0)
        try:
            self.db.execute('BEGIN')
            history = HistoryReader.__new__(HistoryReader)
            history.directory, history.db = Path(fact.directory), self.db
            history.watermark = self.watermarks[fact.directory]
            history.source_watermark = fact.through
            history.prefix = None
            history.losses, history.loss_count = [], 0
            history.completeness = dict(state='complete', admission_loss=0, writer_loss=0)
            yield history
            self._current(self.operation)
        finally:
            self.db.rollback()
            self.db.close()
            self.db = None

    def consume(self, operation, action):
        try:
            self._current(operation)
            if self.state != 'complete':
                raise ValueError('source proof is incomplete')
            result = action()
            self.state = 'committed_draining'
            return result
        except BaseException:
            self.cancel('source consume refused')
            raise

    def drain(self, budget):
        if self.state not in ('committed_draining', 'refused_draining', 'closed'):
            raise ValueError('source authority must finish or cancel before drain')
        if self.db is not None and budget.remaining:
            budget.take(1, 'close source proof connection')
            self.db.close()
            self.db = None
        while self.db is None and self.locks and budget.remaining:
            if budget.remaining < self.locks[-1].close_cost:
                break
            self.locks[-1].close(budget)
            self.locks.pop()
        if self.db is None and not self.locks:
            self.state = 'closed'
        return self.state
