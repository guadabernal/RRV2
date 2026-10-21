from .ownership import SourceOwnership, canonical_directory, mutating, writing
from dataclasses import asdict
import hashlib
import os
from pathlib import Path
import sqlite3
import stat
import time

from rrv2.mapping.shared_values import PAGE_BYTES, SharedRevision, validate_membership
from rrv2.mapping.values import STATE_BYTES
from .codec import encode, decode
from .store import DurableStore, HistoryReader, RESERVE, chunk


class SharedStore(DurableStore):
    def __init__(self, directory, quota, *, budget=None, footprint=None):
        super().__init__(directory, quota, budget=budget, footprint=footprint)
        self.scratch_bytes = 0
        with mutating(self):
            self.db.execute("PRAGMA cache_spill=OFF")
        self.publications = None
        self.initialized = True
        if budget is None:
            self.publication_owner()

    @classmethod
    def opening(cls, directory, quota, budget):
        from .accounting import Footprint
        value = cls.__new__(cls)
        value.directory, value.quota, value.budget = canonical_directory(directory), quota, budget
        value.path_index = 1
        value.db = value.publications = None
        value.scratch_bytes = 0
        value.initialized = value.reclaim = False
        value.recovery_only = False
        value.open_phase = "namespace"
        value.footprint = Footprint.unopened(value)
        return value

    def open_step(self, *, recovery=False):
        if self.initialized:
            if self.recovery_only and not self.reclaim and (not recovery or self.open_phase == "admission"):
                try:
                    with mutating(self):
                        self.admit()
                finally:
                    self.open_phase = "accounting"
                self.initialized, self.recovery_only = False, False
                self.open_phase = "epoch"
                return True
            return False
        if self.open_phase == "namespace":
            parts = self.directory.parts
            if self.path_index < len(parts):
                component = Path(*parts[:self.path_index + 1])
                self.budget.take(3, "workspace path probe and possible creation/identity")
                try:
                    value = component.lstat()
                except FileNotFoundError:
                    component.mkdir(exist_ok=True)
                    value = component.lstat()
                if not stat.S_ISDIR(value.st_mode):
                    raise ValueError("workspace directory is not canonical")
                self.path_index += 1
                return True
            self.ownership = SourceOwnership(self.directory, create=True, budget=self.budget,
                                             namespace_checked=True)
            try:
                with mutating(self):
                    pass
            except BaseException:
                self.ownership.close()
                del self.ownership
                raise
            self.open_phase = "schema"
            return True
        with mutating(self):
            if self.footprint.version is None or not self.footprint.namespace():
                self.footprint.refresh()
                return True
            return self._open_owned_step(recovery=recovery)

    def _open_owned_step(self, *, recovery=False):
        if (self.open_phase != "schema" and not self.recovery_only
                and self.footprint.charge() + RESERVE > self.quota):
            raise OverflowError("workspace startup headroom")
        footprint, budget, reclaim = self.footprint, self.budget, self.reclaim
        budget.take(1, "shared opening exceptional connection close")
        try:
            if self.open_phase == "schema":
                recovery = (self.reclaim or recovery) and not self.ownership.created
                self._initialize(self.directory, self.quota, fault=None, budget=budget, footprint=footprint,
                                 deferred=True, recovery=recovery)
                self.open_phase = "identity"
            elif self.open_phase == "identity":
                if self.recovery_only:
                    budget.take(1, "existing recovery installation and epoch")
                    row = self.db.execute("SELECT i.source,c.epoch FROM capture_identity i "
                                          "JOIN capture_current c ON c.id=i.id WHERE i.id=1").fetchone()
                    if row is None:
                        raise ValueError("missing recovery installation identity")
                    from .coverage import identity
                    self.source, self.epoch = identity(row[0]), identity(row[1])
                    self.storage = self.ownership.directory_identity
                    self.open_phase = "accounting"
                else:
                    self._initialize_identity(deferred=True)
                    self.open_phase = "epoch"
            elif self.open_phase == "epoch":
                self._open_epoch(self.open_existed, shared=True)
                self._checkpoint()
                self.open_phase = "accounting"
            else:
                from .accounting import Footprint
                self.footprint = Footprint(self, initial=footprint)
                if not self.recovery_only and self.footprint.charge() > self.quota:
                    raise OverflowError("workspace startup quota")
                self.footprint.spend(1, "disable SQLite cache spilling")
                self.db.execute("PRAGMA cache_spill=OFF")
                self.publications, self.initialized = None, True
        except BaseException:
            from .accounting import Footprint
            if self.db is not None:
                self.db.close()
            self.db = None
            self.footprint = Footprint.unopened(self)
            self.open_phase = "schema"
            raise
        self.reclaim = reclaim
        return True

    def close(self):
        if self.db is None:
            self.footprint.close()
            if hasattr(self, "ownership"):
                self.ownership.close(self.budget)
        else:
            super().close()

    @writing
    def publication_owner(self):
        if self.publications is None:
            from .publication import Publications
            self.publications = Publications(self)
        return self.publications

    @writing
    def reserve_scratch(self, requested):
        self._checkpoint()
        measured = self.measure()
        scratch = self.footprint.fixed_sizes[3]
        available = max(0, self.quota - measured + max(scratch, self.scratch_bytes) - scratch - RESERVE)
        granted = min(requested, available // 2) // 4096 * 4096
        if granted < 32768:
            raise OverflowError("workspace scratch quota")
        self.scratch_bytes = granted
        self.admit()
        return dict(status="ok", ordinal=0, inserted=False, scratch_bytes=granted)

    @writing
    def admit(self, extra=0):
        if self.budget is not None and not self.footprint.namespace():
            raise OverflowError("workspace footprint requires reconciliation")
        self.footprint.spend(1, "shared admission checkpoint")
        checkpoint = self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        if checkpoint[0]:
            raise OverflowError("workspace WAL is pinned")
        measured = self.measure()
        if measured + extra + RESERVE > self.quota:
            raise OverflowError("workspace quota")
        reserved = self.footprint.last_reserved if self.budget is not None else self.footprint.reserved()
        other = self.footprint.physical + reserved - self.footprint.credit
        scratch = self.footprint.fixed_sizes[3]
        remaining = self.quota - other - max(scratch, self.scratch_bytes) - extra - 32768 - 32
        self.footprint.spend(2, "SQLite current pages and allocation cap")
        page_size = self.page_size
        pages = max(0, remaining // (2 * page_size + 24 + 16))
        current = self.db.execute("PRAGMA page_count").fetchone()[0]
        if pages < current:
            raise OverflowError("workspace SQLite quota")
        self.db.execute(f"PRAGMA max_page_count={pages}")

    @writing
    def _write(self, raw, *, tail=1, prepare_only=False):
        body = chunk(raw)
        name = hashlib.sha256(body).hexdigest() + ".chunk"
        self.footprint.spend(1, "shared chunk existence")
        if (self.directory / name).exists():
            return super()._write(raw, admitted=True, exists=True)
        if self.budget is not None:
            self.budget.require(21 + tail)
        self.admit(max(len(raw), len(chunk(raw))))
        if self.budget is not None and self.budget.remaining < 11 + tail:
            return None
        prepared = super()._write(raw, admitted=True, exists=False)
        return None if prepare_only and self.budget is not None else prepared


def admit(store):
    if isinstance(store, SharedStore):
        store.admit()


@writing
def commit_page(store, members):
    validate_membership(members)
    digest = hashlib.sha256(encode(members, PAGE_BYTES)).digest()
    if isinstance(store, SharedStore) and store.budget is not None and store.footprint.refresh():
        return dict(status="ok", ordinal=0, inserted=False, progress=True)
    store.db.execute("CREATE TABLE IF NOT EXISTS shared_membership "
                     "(digest BLOB PRIMARY KEY,chunk BLOB NOT NULL REFERENCES chunks(hash),"
                     "first_key BLOB NOT NULL,last_key BLOB NOT NULL,count INTEGER NOT NULL)")
    raw = encode(dict(kind="shared_membership", members=members), PAGE_BYTES + 128)
    store.boundary("before_file")
    prepared = store._write(raw, prepare_only=True) if isinstance(store, SharedStore) else store._write(raw)
    if prepared is None:
        store._checkpoint()
        return dict(status="ok", ordinal=0, inserted=False, progress=True)
    chunk, path, size = prepared
    store.footprint.spend(2, "shared chunk and membership index mutations")
    with store.db:
        store.db.execute("INSERT INTO chunks VALUES (?,?,?) ON CONFLICT(hash) "
                         "DO UPDATE SET path=excluded.path,bytes=excluded.bytes", (chunk, path, size))
        store.db.execute("INSERT INTO shared_membership VALUES (?,?,?,?,?) ON CONFLICT(digest) "
                         "DO UPDATE SET chunk=excluded.chunk,first_key=excluded.first_key,"
                         "last_key=excluded.last_key,count=excluded.count",
                         (digest, chunk, members[0][0], members[-1][0], len(members)))
        store.boundary("index")
        if store.measure() > store.quota:
            raise OverflowError("workspace quota")
    store.boundary("commit")
    store._checkpoint()
    store.boundary("receipt")
    return dict(status="ok", ordinal=0, inserted=False, digest=digest)


def membership_page(reader, expected):
    row = reader.db.execute(
        "SELECT c.hash,c.path,c.bytes FROM shared_membership m "
        "JOIN chunks c ON c.hash=m.chunk WHERE m.digest=?", (expected,)).fetchone()
    if row is None:
        raise ValueError("missing membership page")
    members = reader._read(*row).get("members")
    validate_membership(members)
    if hashlib.sha256(encode(members, PAGE_BYTES)).digest() != expected:
        raise ValueError("invalid membership page")
    return members


def membership_pages(reader, revision):
    last, count = b"", 0
    for expected in revision.membership_pages:
        members = membership_page(reader, expected)
        if members[0][0] <= last:
            raise ValueError("invalid membership page")
        last = members[-1][0]
        count += len(members)
        yield members
    if count != revision.membership_count:
        raise ValueError("incomplete membership")


def read_membership(directory, revision):
    with HistoryReader(directory) as reader:
        yield from membership_pages(reader, revision)


def read_membership_evidence(directory, revision):
    last, count, ordered = b"", 0, True
    for expected in revision.membership_pages:
        try:
            with HistoryReader(directory, membership_only=True) as reader:
                members = membership_page(reader, expected)
        except (ValueError, TypeError, KeyError, OSError, sqlite3.Error):
            members = None
        if members is not None:
            ordered &= members[0][0] > last
            last = members[-1][0]
            count += len(members)
        yield members
    if not ordered or count != revision.membership_count:
        yield None


def drain_revision(store, *, cancel=False):
    cursor = store.revision_cursor
    proof = None if cursor is None else cursor.get('authority')
    if proof is None or proof.state == 'closed':
        return False
    if cancel:
        proof.cancel('publication cancelled')
        cursor['after_drain'] = ('committed' if proof.state == 'committed_draining' else 'refused')
        cursor['phase'] = 'source_drain'
    proof.drain(store.budget)
    return True


def commit_revision(store, value, *, publication=None, prefixes=(), source_store=None,
                    workspace=None, deadline=None):
    """Advance one candidate; callers retain and resubmit it on progress."""
    from .accounting import Budget
    direct = store.budget is None
    if direct:
        store.budget = Budget(terminal=1)
    try:
        with mutating(store, source_store if store.revision_cursor is not None and
                      store.revision_cursor["phase"] == "authority" else None):
            cursor = store.revision_cursor
            proof = None if cursor is None else cursor.get('authority')
            try:
                action = lambda: _revision_step(store, value, publication, prefixes, source_store,
                                                workspace, deadline)
                from .coverage import Prefix
                incoming = hashlib.sha256(encode(dict(revision=asdict(SharedRevision(**value)),
                    publication=publication, workspace=workspace,
                    prefixes=tuple((p if type(p) is Prefix else Prefix.read(p)).value() for p in prefixes)),
                    STATE_BYTES, 32768)).digest()
                if (proof is not None and proof.state == 'complete' and cursor['identity'] == incoming
                        and cursor['phase'] in ('authority', 'repair')):
                    result = proof.consume(cursor['identity'], action)
                    cursor['after_drain'] = cursor['phase'] if result['status'] == 'ok' else 'refused'
                    cursor['phase'] = 'source_drain'
                    cursor['drained_result'] = result
                    return dict(result, status='ok', progress=True)
                return action()
            except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, OverflowError) as error:
                cursor = store.revision_cursor
                proof = None if cursor is None else cursor.get('authority')
                if proof is None or proof.state == 'closed':
                    raise
                if cursor['phase'] == 'committed':
                    proof.state = 'committed_draining'
                    cursor['after_drain'] = 'committed'
                else:
                    proof.cancel(str(error))
                    cursor['after_drain'] = 'refused'
                cursor['phase'] = 'source_drain'
                return (_revision_receipt(cursor, progress=True) if cursor['after_drain'] == 'committed'
                        else dict(status='ok', ordinal=0, inserted=False, progress=True))
    finally:
        if direct:
            store.budget.receipt()
            store.last_budget, store.budget = store.budget, None


def _revision_sources(store, prefixes, source_store):
    from .coverage import Prefix
    if not store.ownership.depth:
        raise ValueError("shared writer is not guarded")
    actual = store.ownership.directory_identity, store.ownership.identity
    if actual != (store.storage, store.database):
        raise ValueError("shared writer installation changed")
    values = tuple(Prefix.read(prefix) for prefix in prefixes)
    if len(values) > 1 or values and source_store is None:
        raise ValueError("missing active source validation context")
    if values:
        if not source_store.ownership.depth:
            raise ValueError("active source is not guarded")
        store.footprint.spend(1, "active source coverage")
        prefix = values[0]
        coverage = source_store.coverage()
        current = Prefix.read(coverage["prefix"])
        if (not coverage["healthy"] or coverage["state"] != "open"
                or (prefix.source, prefix.storage, prefix.epoch, prefix.mutation) !=
                    (current.source, current.storage, current.epoch, current.mutation)
                or prefix.through > current.through
                or source_store.ownership.directory_identity != prefix.storage
                or source_store.ownership.identity != source_store.database):
            raise ValueError("shared active source changed")
    return actual


def _revision_receipt(cursor, *, progress=False):
    record = cursor["record"]
    revision = SharedRevision(**record["revision"])
    result = dict(status="ok", ordinal=revision.number, inserted=record["request"]["inserted"],
                  digest=revision.digest, committed=True, request=record["request_digest"],
                  prefixes=record["request"]["prefixes"])
    if record.get("publication") is not None:
        result["publication"] = record["publication"]
    if progress:
        result["progress"] = True
    return result


def _revision_record(store, revision, publication, frozen):
    request = dict(prefixes=frozen, source=store.source, epoch=store.epoch,
                   storage=store.storage, database=store.database, inserted=True)
    record = dict(kind="shared_revision", revision=asdict(revision), publication=publication, request=request)
    record["request_digest"] = hashlib.sha256(encode(record, STATE_BYTES, 32768)).digest()
    return record


def _recovered_record(store, record, revision, publication, frozen):
    original = dict(record)
    digest = original.pop("request_digest", None)
    if digest != hashlib.sha256(encode(original, STATE_BYTES, 32768)).digest():
        raise ValueError("shared request authentication failed")
    request = record["request"]
    if ((request["source"], request["storage"], request["database"]) !=
            (store.source, store.storage, store.database)):
        raise ValueError("shared request installation changed")
    from .coverage import identity
    identity(request["epoch"])
    if (asdict(SharedRevision(**record["revision"])) != asdict(revision) or record.get("publication") != publication
            or request["prefixes"] != frozen or request["inserted"] is not True):
        raise ValueError("shared request conflicts with committed revision")
    if publication is not None and publication["attempt"]["epoch"] != request["epoch"]:
        raise ValueError("shared request origin epoch changed")


def _revision_step(store, value, publication, prefixes, source_store, workspace, deadline):
    from .coverage import Prefix
    revision = SharedRevision(**value)
    frozen = tuple((prefix if type(prefix) is Prefix else Prefix.read(prefix)).value() for prefix in prefixes)
    if len(frozen) > 1 or frozen and source_store is None:
        raise ValueError("missing active source validation context")
    key = hashlib.sha256(encode(dict(revision=asdict(revision), publication=publication,
                                    prefixes=frozen, workspace=workspace), STATE_BYTES, 32768)).digest()
    cursor = store.revision_cursor
    if cursor is not None and cursor.get('authority') is not None:
        proof = cursor['authority']
        if cursor['identity'] != key and proof.state != 'closed':
            proof.cancel('publication request replaced')
            drain_revision(store)
            return dict(status='ok', ordinal=0, inserted=False, progress=True)
        if cursor['phase'] == 'source_drain':
            drain_revision(store)
            if proof.state == 'closed':
                cursor['phase'] = cursor['after_drain']
            return (_revision_receipt(cursor, progress=True) if cursor['after_drain'] == 'committed'
                    else dict(status='ok', ordinal=0, inserted=False, progress=True))
        if cursor['phase'] == 'refused' and cursor['identity'] == key:
            if 'drained_result' in cursor:
                return cursor['drained_result']
            raise ValueError(proof.error or 'source proof refused')
    if cursor is not None and cursor["phase"] == "committed":
        owner = store.publication_owner() if isinstance(store, SharedStore) else None
        if owner is not None:
            with store.db:
                owner.retire_superseded()
        store._checkpoint()
        store.boundary("retired")
        if cursor["identity"] == key:
            result = _revision_receipt(cursor)
            store.boundary("receipt")
            cursor["phase"] = "acknowledged"
            return result
        store.revision_cursor = None
        return dict(status="ok", ordinal=0, inserted=False, progress=True)
    if cursor is None or cursor["identity"] != key or cursor["phase"] == "acknowledged":
        cursor = store.revision_cursor = dict(identity=key,
                                               phase="footprint" if isinstance(store, SharedStore) else "lookup",
                                               page=0, last=b"", count=0,
                                               prepared=None, record=None, authority=None,
                                               deadline=min(deadline if deadline is not None else time.monotonic() + 30,
                                                            time.monotonic() + 30))
        if workspace is not None:
            from rrv2.mapping.shared_values import Workspace, Source, Alignment
            from .source_authority import SourceAuthority, SourceFact
            selected = Workspace(**dict(workspace,
                sources=tuple(Source(**item) for item in workspace['sources']),
                alignments=tuple(Alignment(**item) for item in workspace['alignments'])))
            cursor['authority'] = SourceAuthority(key, selected, revision,
                tuple(SourceFact(*raw) for raw in revision.source_facts), publication,
                cursor['deadline'], prefixes=tuple(Prefix.read(raw) for raw in frozen))
        elif revision.source_facts or publication is not None and any(
                source_store is None or (item['capture'], item['storage']) !=
                (source_store.source, source_store.storage) for item in publication['dependencies']):
            raise ValueError('external source authority requires the complete workspace manifest')
    if cursor['phase'] == 'footprint':
        if not store.footprint.refresh():
            cursor['phase'] = 'lookup'
        return dict(status='ok', ordinal=0, inserted=False, progress=True)
    if cursor['phase'] == 'source_proof':
        proof = cursor['authority']
        state = proof.advance(key, store.budget)
        if state == 'complete':
            cursor['phase'] = cursor['after_proof']
            if cursor['phase'] == 'committed':
                proof.consume(key, lambda: None)
                cursor['after_drain'], cursor['phase'] = 'committed', 'source_drain'
        elif state == 'refused_draining':
            cursor['after_drain'], cursor['phase'] = 'refused', 'source_drain'
        return dict(status='ok', ordinal=0, inserted=False, progress=True)
    opening_owner = isinstance(store, SharedStore) and store.publications is None
    owner = store.publication_owner() if isinstance(store, SharedStore) else None
    if opening_owner:
        store._checkpoint()
        return dict(status="ok", ordinal=0, inserted=False, progress=True)
    budget, account = store.budget, store.footprint
    number = revision.number.to_bytes(8, "big")
    if cursor["phase"] == "acknowledged":
        cursor["phase"] = "lookup"
    if cursor["phase"] == "lookup":
        store.db.executescript("""
            CREATE TABLE IF NOT EXISTS shared_revisions (
                number BLOB PRIMARY KEY, digest BLOB UNIQUE NOT NULL,
                chunk BLOB NOT NULL REFERENCES chunks(hash), original BLOB);
            CREATE TABLE IF NOT EXISTS shared_head (
                id INTEGER PRIMARY KEY CHECK(id=1), workspace TEXT NOT NULL, number BLOB NOT NULL);
        """)
        account.spend(1, "original manifest descriptor schema")
        columns = store.db.execute("PRAGMA table_info(shared_revisions)").fetchall()
        if not any(row[1] == "original" for row in columns):
            account.spend(1, "add original manifest descriptor column")
            store.db.execute("ALTER TABLE shared_revisions ADD COLUMN original BLOB")
        if owner is not None:
            with store.db:
                owner.retire_superseded()
        account.spend(1, "exact retained request lookup")
        cursor["retained"] = store.db.execute(
            "SELECT r.original,r.chunk,c.path,c.bytes FROM shared_revisions r "
            "LEFT JOIN chunks c ON c.hash=r.chunk WHERE r.number=?",
            (number,)).fetchone()
        if store.recovery_only and cursor["retained"] is None:
            store.open_phase = "admission"
            return dict(status="ok", ordinal=0, inserted=False, progress=True)
        cursor["phase"] = "recover" if cursor["retained"] else "membership"
        store._checkpoint()
        return dict(status="ok", ordinal=0, inserted=False, progress=True)
    if cursor["phase"] == "recover":
        if cursor["retained"][0] is None:
            raise ValueError("legacy revision lacks authenticated original request descriptor")
        descriptor = decode(cursor["retained"][0], 4096)
        if (type(descriptor) is not tuple or len(descriptor) != 4
                or type(descriptor[0]) is not bytes or len(descriptor[0]) != 32
                or descriptor[1] != descriptor[0].hex() + ".chunk"):
            raise ValueError("invalid original manifest descriptor")
        account.spend(1, "authenticate committed request")
        reader = HistoryReader.__new__(HistoryReader)
        reader.directory = store.directory
        try:
            record = reader._read(*descriptor[:3])
        except ValueError as error:
            raise ValueError("existing chunk is corrupt") from error
        if record.get("request_digest") != descriptor[3]:
            raise ValueError("original manifest request identity changed")
        if asdict(SharedRevision(**record["revision"])) != asdict(revision):
            return dict(status="conflict", ordinal=0, inserted=False)
        _recovered_record(store, record, revision, publication, frozen)
        cursor.update(record=record, prepared=descriptor[:3], phase="recovery_membership", page=0, last=b"", count=0)
        cursor["repair_needed"] = cursor["retained"][1:] != descriptor[:3]
        return _revision_receipt(cursor, progress=True)
    if cursor["phase"] == "repair":
        digest, path, size = cursor["prepared"]
        account.spend(1, "reauthenticate original manifest before metadata repair")
        reader = HistoryReader.__new__(HistoryReader)
        reader.directory = store.directory
        if reader._read(digest, path, size) != cursor["record"]:
            raise ValueError("original manifest changed before repair")
        account.spend(2, "repair redundant manifest chunk and revision indexes")
        with store.db:
            store.db.execute("INSERT INTO chunks VALUES (?,?,?) ON CONFLICT(hash) "
                             "DO UPDATE SET path=excluded.path,bytes=excluded.bytes", (digest, path, size))
            original = encode((digest, path, size, cursor["record"]["request_digest"]), 4096)
            repaired = store.db.execute("UPDATE shared_revisions SET chunk=? WHERE number=? AND original=?",
                                        (digest, number, original))
            if repaired.rowcount != 1:
                raise ValueError("original manifest descriptor changed before repair")
            store.boundary("manifest")
            store.boundary("index")
            if store.measure() > store.quota:
                raise OverflowError("workspace quota")
        cursor["phase"] = "committed"
        store.boundary("commit")
        store._checkpoint()
        return _revision_receipt(cursor, progress=True)
    if cursor["phase"] in ("membership", "recovery_membership"):
        recovering = cursor["phase"] == "recovery_membership"
        if cursor["page"] < len(revision.membership_pages):
            account.spend(3, "membership snapshot open begin and close")
            with HistoryReader(store.directory, membership_only=True) as reader:
                while cursor["page"] < len(revision.membership_pages) and budget.remaining >= 3:
                    account.spend(2, "membership index row and authenticated file")
                    members = membership_page(reader, revision.membership_pages[cursor["page"]])
                    if members[0][0] <= cursor["last"]:
                        raise ValueError("invalid membership page")
                    cursor["page"] += 1
                    cursor["last"], cursor["count"] = members[-1][0], cursor["count"] + len(members)
        if cursor["page"] == len(revision.membership_pages):
            if cursor["count"] != revision.membership_count:
                raise ValueError("incomplete membership")
            if not recovering:
                cursor["record"] = _revision_record(store, revision, publication, frozen)
            cursor["phase"] = ("repair" if cursor["repair_needed"] else "committed") if recovering else "prepare"
            if recovering and cursor['authority'] is not None:
                cursor['after_proof'], cursor['phase'] = cursor['phase'], 'source_proof'
        store._checkpoint()
        if recovering:
            return _revision_receipt(cursor, progress=True)
        return dict(status="ok", ordinal=0, inserted=False, progress=True)
    record = cursor["record"]
    if cursor["phase"] == "prepare":
        store.boundary("before_file")
        raw = encode(record, STATE_BYTES, 32768)
        cursor["prepared"] = (store._write(raw, prepare_only=True) if isinstance(store, SharedStore)
                              else store._write(raw))
        if cursor["prepared"] is not None:
            cursor["phase"] = "authority"
            if cursor['authority'] is not None:
                cursor['after_proof'], cursor['phase'] = 'authority', 'source_proof'
        store._checkpoint()
        return dict(status="ok", ordinal=0, inserted=False, progress=True)
    actual = _revision_sources(store, frozen, source_store)
    attempt = None
    if publication is not None:
        if owner is None:
            raise ValueError("historical publication needs the shared writer")
        attempt = owner.validate(publication, revision, actual=actual)
        from .bundles import BundleRef
        for source in publication["dependencies"]:
            if source_store is None or (source["capture"], source["storage"]) != (source_store.source, source_store.storage):
                continue
            if not frozen:
                raise ValueError("missing active publication prefix")
            prefix = Prefix.read(frozen[0])
            for reference in source["bundles"]:
                cut = BundleRef.read(reference).source_cut
                if (cut.source, cut.epoch, cut.mutation) != (prefix.source, prefix.epoch, prefix.mutation) or cut.through > prefix.through:
                    raise ValueError("publication dependency is outside the active prefix")
    account.spend(1, "shared head")
    previous = store.db.execute("SELECT workspace,number FROM shared_head").fetchone()
    if previous and (previous[0] != revision.workspace or previous[1] >= number):
        return dict(status="conflict", ordinal=0, inserted=False)
    digest, path, size = cursor["prepared"]
    account.spend(1, "reauthenticate prepared manifest")
    reader = HistoryReader.__new__(HistoryReader)
    reader.directory = store.directory
    if reader._read(digest, path, size) != record:
        raise ValueError("prepared shared manifest changed")
    account.spend(3, "shared manifest revision and head mutations")
    with store.db:
        store.db.execute("INSERT INTO chunks VALUES (?,?,?) ON CONFLICT(hash) "
                         "DO UPDATE SET path=excluded.path,bytes=excluded.bytes", (digest, path, size))
        original = encode((digest, path, size, record["request_digest"]), 4096)
        store.db.execute("INSERT INTO shared_revisions (number,digest,chunk,original) VALUES (?,?,?,?)",
                         (number, revision.digest, digest, original))
        store.boundary("manifest")
        store.db.execute("INSERT INTO shared_head VALUES (1,?,?) ON CONFLICT(id) "
                         "DO UPDATE SET workspace=excluded.workspace,number=excluded.number", (revision.workspace, number))
        if publication is not None:
            owner.install(publication, revision, validated=attempt)
        store.boundary("index")
        if store.measure() > store.quota:
            raise OverflowError("workspace quota")
    cursor["phase"] = "committed"
    if owner is not None:
        owner.retirement_checked = False
    store.boundary("commit")
    store._checkpoint()
    return _revision_receipt(cursor, progress=True)


def checked_revision(value, workspace, number, expected):
    if value.get("kind") != "shared_revision":
        raise ValueError("invalid shared revision kind")
    try:
        revision = SharedRevision(**value["revision"])
    except (KeyError, TypeError, IndexError) as error:
        raise ValueError("invalid shared revision record") from error
    if (revision.workspace != workspace or revision.number.to_bytes(8, "big") != number
            or revision.digest != expected):
        raise ValueError("shared revision identity mismatch")
    return revision


def read_revisions(directory, workspace, *, allow_rebuild=False):
    with HistoryReader(directory) as reader:
        try:
            head = reader.db.execute("SELECT workspace,number FROM shared_head").fetchone()
            if not head:
                return ()
            if head[0] != workspace:
                raise ValueError("workspace identity mismatch")
            rows = reader.db.execute(
                "SELECT r.number,r.digest,c.hash,c.path,c.bytes FROM shared_revisions r "
                "LEFT JOIN chunks c ON c.hash=r.chunk WHERE r.number<=? ORDER BY r.number DESC LIMIT 2",
                (head[1],))
        except sqlite3.OperationalError as error:
            if "no such table" in str(error):
                return ()
            raise
        result = []
        for number, expected, digest, path, size in rows:
            try:
                value = reader._read(digest, path, size)
                revision = checked_revision(value, workspace, number, expected)
                if value.get("publication") is not None:
                    from .publication import read_envelope
                    read_envelope(reader, revision)
                for _ in membership_pages(reader, revision):
                    pass
                result.append(revision)
            except (ValueError, OSError):
                continue
        if not result and not allow_rebuild:
            raise ValueError("no checked shared revision")
        return tuple(result)
