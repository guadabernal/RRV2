"""Durable shared publication attempts and their source bundle dependencies."""
from .ownership import mutating, writing, writer_constructor
from dataclasses import asdict, dataclass
import hashlib
import sqlite3
from pathlib import Path
import uuid
import time

from .bundles import BundleRef, DESCRIPTORS, ROOTS
from .codec import decode, encode
from .coverage import identity

DEPENDENCY_BYTES = 256 * 1024


def object_id(path):
    stat = Path(path).stat()
    return stat.st_dev, stat.st_ino


def dependencies(value):
    if type(value) is not tuple or len(value) > 16:
        raise ValueError("invalid historical dependency inventory")
    seen = set()
    for source in value:
        if type(source) is not dict or set(source) != {"directory", "storage", "capture", "bundles"}:
            raise ValueError("invalid historical source dependency")
        identity(source["capture"])
        storage = source["storage"]
        if (type(source["directory"]) is not str or not 1 <= len(source["directory"]) <= 4096
                or type(storage) is not tuple or len(storage) != 2
                or any(type(number) is not int or number < 0 for number in storage)
                or (source["capture"], storage) in seen
                or type(source["bundles"]) is not tuple or len(source["bundles"]) > DESCRIPTORS):
            raise ValueError("invalid historical source dependency identity")
        seen.add((source["capture"], storage))
        refs = tuple(BundleRef.read(item) for item in source["bundles"])
        if len({ref.digest for ref in refs}) != len(refs):
            raise ValueError("invalid historical bundle dependency")
    encode(value, DEPENDENCY_BYTES, 32768)
    return value


def dependency_target(publication, slot):
    if type(slot) is not int or slot < 0:
        raise ValueError('invalid shared dependency slot')
    for source in publication['dependencies']:
        if slot < len(source['bundles']):
            return source, BundleRef.read(source['bundles'][slot])
        slot -= len(source['bundles'])
    raise ValueError('shared dependency slot is outside the attempt')


@dataclass(frozen=True, slots=True)
class SharedAttempt:
    source: str
    directory: str
    storage: tuple
    database: tuple
    epoch: str
    attempt: str

    def __post_init__(self):
        for value in (self.source, self.epoch, self.attempt):
            identity(value)
        if type(self.directory) is not str or not 1 <= len(self.directory) <= 4096:
            raise ValueError("invalid shared installation path")
        for value in (self.storage, self.database):
            if type(value) is not tuple or len(value) != 2 or any(type(n) is not int or n < 0 for n in value):
                raise ValueError("invalid shared installation identity")

    def value(self):
        return asdict(self)

    @classmethod
    def read(cls, value):
        if type(value) is not dict or set(value) != set(cls.__dataclass_fields__):
            raise ValueError("invalid shared publication attempt")
        return cls(**value)

    def token(self, digest):
        return "shared/" + self.source + "/" + self.attempt + "/" + digest.hex()


def envelope(attempt, sources):
    value = dict(version=1, attempt=attempt.value(), dependencies=dependencies(sources))
    raw = encode(value, DEPENDENCY_BYTES, 32768)
    return dict(value, digest=hashlib.sha256(raw).digest())


def checked_envelope(value):
    if (type(value) is not dict or set(value) != {"version", "attempt", "dependencies", "digest"}
            or type(value["version"]) is not int or value["version"] != 1):
        raise ValueError("invalid shared publication envelope")
    attempt = SharedAttempt.read(value["attempt"])
    if envelope(attempt, value["dependencies"]) != value:
        raise ValueError("invalid shared publication envelope digest")
    return attempt


class Publications:
    @writer_constructor
    def __init__(self, store):
        self.store, self.db = store, store.db
        store.maintenance() if store.reclaim else store.admit()
        store.footprint.spend(1, "shared schema presence")
        fresh = self.db.execute("SELECT 1 FROM sqlite_master WHERE name='shared_attempts'").fetchone() is None
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS shared_attempts (
                id TEXT PRIMARY KEY,request TEXT UNIQUE NOT NULL,installation BLOB NOT NULL,state TEXT NOT NULL,
                dependencies BLOB NOT NULL,revision BLOB);
            CREATE TABLE IF NOT EXISTS shared_publication_roots (
                number BLOB PRIMARY KEY,attempt TEXT UNIQUE NOT NULL REFERENCES shared_attempts(id));
            CREATE TABLE IF NOT EXISTS shared_attempt_edges (
                attempt TEXT NOT NULL REFERENCES shared_attempts(id) ON DELETE CASCADE,
                slot INTEGER NOT NULL,digest BLOB NOT NULL,PRIMARY KEY(attempt,slot));
            CREATE INDEX IF NOT EXISTS shared_attempt_states ON shared_attempts(state);
        """)
        from .inventory import Inventory
        self.inventory = Inventory(store, "shared", fresh=fresh)
        self.recovery_cursor = ""
        self.pin_authority = None
        self.pin_result = None
        self.recovered = False
        self.reconcile_cursor = None
        self.retirement_checked = False
        if store.budget is None:
            self.recover()

    @writing
    def recover(self):
        if self.recovered:
            return False
        budget = self.store.budget
        limit = 16 if budget is None else max(0, (budget.remaining - 1) // 2)
        if not limit:
            return True
        rows = self.db.execute("SELECT id,installation,state FROM shared_attempts WHERE id>? "
                               "ORDER BY id LIMIT ?", (self.recovery_cursor, limit)).fetchall()
        self.store.footprint.spend(max(1, len(rows) * 2), "recover prepared attempt candidates and states")
        with self.db:
            for key, raw, state in rows:
                if state == "prepared" and (self.store.recovery_only or
                        SharedAttempt.read(decode(raw)).epoch != self.store.epoch):
                    self.db.execute("UPDATE shared_attempts SET state='abandoned' WHERE id=? AND state='prepared'", (key,))
                self.recovery_cursor = key
        self.recovered = len(rows) < limit
        return bool(rows)

    def _actual(self, attempt, actual=None):
        if actual is None and self.store.ownership.depth:
            actual = self.store.ownership.directory_identity, self.store.ownership.identity
        self.store.footprint.spend(2 if actual is None else 0, "shared installation objects")
        if actual is None:
            actual = object_id(self.store.directory), object_id(self.store.directory / "capture.sqlite")
        return (attempt.source == self.store.source and attempt.directory == str(self.store.directory)
                and (attempt.storage, attempt.database) == actual)

    @writing
    def prepare(self, value):
        if not self.recovered:
            self.recover()
            if not self.recovered or self.store.budget is not None and self.store.budget.remaining < 12:
                raise OverflowError("shared attempt recovery in progress")
        requested = identity(value["attempt"])
        sources = dependencies(value["dependencies"])
        self.store.footprint.spend(1, "publication request retry")
        old = self.db.execute("SELECT installation,state,dependencies FROM shared_attempts WHERE request=?", (requested,)).fetchone()
        if old is not None:
            attempt = SharedAttempt.read(decode(old[0]))
            if not self._actual(attempt) or old[1] != "prepared" or decode(old[2]) != sources:
                raise ValueError("shared publication attempt is retired or conflicting")
            return self.receipt(publication=envelope(attempt, sources))
        if self.charged() >= ROOTS:
            raise OverflowError("shared publication attempt inventory full")
        self.store.footprint.spend(3, "prepare installation identity and resolved path")
        attempt = SharedAttempt(self.store.source, str(self.store.directory.resolve()), object_id(self.store.directory),
            object_id(self.store.directory / "capture.sqlite"), self.store.epoch, uuid.uuid4().hex)
        self.store.admit()
        self.store.footprint.spend(4, "attempt, total, generation and per-attempt counter")
        with self.db:
            self.db.execute("INSERT INTO shared_attempts VALUES (?,?,?,'prepared',?,NULL)",
                            (attempt.attempt, requested, encode(attempt.value()), encode(sources, DEPENDENCY_BYTES, 32768)))
        self.store.boundary("shared_prepared")
        return self.receipt(publication=envelope(attempt, sources))

    def validate(self, value, revision, *, actual=None):
        attempt = checked_envelope(value)
        self.store.footprint.spend(1, "current publication attempt")
        row = self.db.execute("SELECT installation,state,dependencies,revision FROM shared_attempts WHERE id=?",
                              (attempt.attempt,)).fetchone()
        if (not self._actual(attempt, actual) or row is None or decode(row[0]) != attempt.value()
                or decode(row[2]) != value["dependencies"] or row[1] not in ("prepared", "live")
                or row[1] == "live" and revision is not None and row[3] != revision.number.to_bytes(8, "big")
                or row[1] == "prepared" and attempt.epoch != self.store.epoch):
            raise ValueError("shared publication attempt is not current")
        return attempt

    def drain_pin(self, *, cancel=False):
        proof = self.pin_authority
        if proof is None:
            return False
        if cancel:
            proof.cancel('publication pin cancelled')
        proof.drain(self.store.budget)
        return True

    def pin(self, value, bundles, *, source_store=None):
        with mutating(self.store, None if bundles is None else bundles.store):
            try:
                return self._pin_step(value, bundles, source_store or bundles.store)
            except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, OverflowError) as error:
                if self.pin_authority is None:
                    raise
                self.pin_authority.cancel(str(error))
                return self.receipt(progress=True)

    def _pin_step(self, value, bundles, source_store):
        proof = self.pin_authority
        operation = (value['publication']['digest'], value['slot'])
        if proof is not None:
            if proof.operation != operation:
                proof.cancel('publication pin replaced')
            if proof.state in ('committed_draining', 'refused_draining', 'closed'):
                if proof.state != 'closed':
                    self.drain_pin()
                    return self.receipt(progress=True)
                self.pin_authority = None
                result, self.pin_result = self.pin_result, None
                if proof.operation == operation:
                    if proof.error is not None:
                        raise ValueError(proof.error)
                    return self.receipt(**result)
        try:
            return self._pin(value, bundles, source_store)
        except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, OverflowError) as error:
            if self.pin_authority is None:
                raise
            self.pin_authority.cancel(str(error))
            return self.receipt(progress=True)

    def _external_pin(self, value, attempt, source, reference, old):
        from .source_authority import SourceAuthority
        operation = (value['publication']['digest'], value['slot'])
        if self.pin_authority is None:
            self.pin_authority = SourceAuthority.for_reference(operation, source, reference,
                value.get('deadline', time.monotonic() + 30))
        proof = self.pin_authority
        if proof.state != 'complete':
            proof.advance(operation, self.store.budget)
            return self.receipt(progress=True)
        def install():
            if old is None:
                if self.charged() >= ROOTS:
                    raise OverflowError('shared dependency root inventory full')
                from .store import RESERVE
                if self.store.measure() + RESERVE > self.store.quota:
                    raise OverflowError('shared dependency quota')
                self.store.footprint.spend(4, 'pin shared edge, global/per-attempt counters and generation')
                with self.db:
                    self.db.execute('INSERT INTO shared_attempt_edges VALUES (?,?,?)',
                                    (attempt.attempt, value['slot'], reference.digest))
            return dict(pinned=value['slot'])
        self.pin_result = proof.consume(operation, install)
        return self.receipt(progress=True)

    def _pin(self, value, bundles, source_store):
        with mutating(self.store, None if bundles is None else bundles.store):
            publication = value["publication"]
            attempt = self.validate(publication, None)
            slot = value['slot']
            source, reference = dependency_target(publication, slot)
            self.store.footprint.spend(1, "shared edge retry")
            old = self.db.execute("SELECT digest FROM shared_attempt_edges WHERE attempt=? AND slot=?",
                                  (attempt.attempt, slot)).fetchone()
            if old is not None and old != (reference.digest,):
                raise ValueError("shared dependency edge conflict")
            active = (source["capture"], source["storage"]) == (source_store.source, source_store.storage)
            if not active:
                return self._external_pin(value, attempt, source, reference, old)
            if bundles is None:
                raise ValueError("active source needs its bundle writer")
            if source["directory"] != str(bundles.store.directory) or bundles.store.ownership.directory_identity != source["storage"]:
                raise ValueError("shared source object changed")
            if (source["capture"], source["storage"]) == (bundles.store.source, bundles.store.storage):
                from .coverage import Prefix
                prefix = Prefix.read(value["prefix"])
                bundles._healthy(prefix)
                if ((reference.source_cut.epoch, reference.source_cut.mutation) != (prefix.epoch, prefix.mutation)
                        or reference.source_cut.through > prefix.through):
                    raise ValueError("shared dependency cut changed")
                if old is not None:
                    return self.receipt(pinned=slot)
                self.store.footprint.spend(1, "source root and installation pin")
                pinned = bundles.db.execute("SELECT r.digest,p.installation FROM historical_roots r "
                    "JOIN historical_shared_pins p ON p.token=r.token WHERE r.token=?", (attempt.token(reference.digest),)).fetchone()
                if pinned != (reference.digest, encode(attempt.value())):
                    result = bundles.pin(dict(reference=reference.value(), root=attempt.token(reference.digest), shared_attempt=attempt.value()))
                    return dict(result, progress=True)
            if self.charged() >= ROOTS:
                raise OverflowError("shared dependency root inventory full")
            from .store import RESERVE
            if self.store.measure() + RESERVE > self.store.quota:
                raise OverflowError("shared dependency quota")
            self.store.footprint.spend(4, "pin shared edge, global/per-attempt counters and generation")
            with self.db:
                self.db.execute("INSERT INTO shared_attempt_edges VALUES (?,?,?)", (attempt.attempt, slot, reference.digest))
            return self.receipt(pinned=slot)

    @writing
    def install(self, value, revision, *, validated=None):
        attempt = self.validate(value, revision) if validated is None else validated
        expected = sum(len(source["bundles"]) for source in value["dependencies"])
        if self.inventory.edge_count(attempt.attempt) != expected:
            raise ValueError("shared source pins are incomplete")
        number = revision.number.to_bytes(8, "big")
        self.store.footprint.spend(1, "publication root retry")
        retained = self.db.execute("SELECT r.attempt,a.state FROM shared_publication_roots r "
            "JOIN shared_attempts a ON a.id=r.attempt WHERE r.number=?", (number,)).fetchone()
        if retained is not None and retained != (attempt.attempt, "live"):
            raise ValueError("shared publication revision already has another attempt")
        if retained is not None:
            self.store.boundary("shared_roots")
            return
        self.store.footprint.spend(2, "live attempt and publication root")
        self.db.execute("UPDATE shared_attempts SET state='live',revision=? WHERE id=?", (number, attempt.attempt))
        self.db.execute("INSERT OR IGNORE INTO shared_publication_roots VALUES (?,?)", (number, attempt.attempt))
        self.retirement_checked = False
        self.store.boundary("shared_roots")

    @writing
    def retire_superseded(self):
        self.store.footprint.spend(2, "latest two revision roots")
        newest = self.db.execute("SELECT number FROM shared_revisions ORDER BY number DESC LIMIT 2").fetchall()
        if len(newest) < 2:
            self.store.boundary("shared_roots")
            return False
        self.store.footprint.spend(1, "superseded publication root")
        retired = self.db.execute("SELECT number,attempt FROM shared_publication_roots WHERE number<? "
                                  "ORDER BY number LIMIT 1", newest[-1]).fetchall()
        for old, key in retired:
            self.store.footprint.spend(2, "retire publication root and attempt")
            self.db.execute("DELETE FROM shared_publication_roots WHERE number=?", (old,))
            self.db.execute("UPDATE shared_attempts SET state='retired' WHERE id=? AND state='live'", (key,))
        self.store.boundary("shared_roots")
        return bool(retired)

    @writing
    def abandon(self, value):
        if self.pin_authority is not None and self.pin_authority.state != 'closed':
            self.drain_pin(cancel=True)
            return self.receipt(progress=True)
        attempt = SharedAttempt.read(value)
        if not self._actual(attempt):
            raise ValueError("shared publication installation changed")
        self.store.maintenance()
        self.store.footprint.spend(1, "abandon prepared attempt")
        with self.db:
            self.db.execute("UPDATE shared_attempts SET state='abandoned' WHERE id=? AND installation=? AND state='prepared'",
                            (attempt.attempt, encode(attempt.value())))
        return self.receipt()

    def terminal(self, attempt):
        if not self._actual(attempt):
            return False
        self.store.footprint.spend(2, "terminal attempt and absent publication root")
        row = self.db.execute("SELECT installation,state FROM shared_attempts WHERE id=?", (attempt.attempt,)).fetchone()
        return (row is not None and decode(row[0]) == attempt.value() and row[1] in ("retired", "abandoned")
                and self.db.execute("SELECT 1 FROM shared_publication_roots WHERE attempt=?", (attempt.attempt,)).fetchone() is None)

    @writing
    def acknowledge(self, attempt, *, terminal=False, empty=False):
        if not terminal and not self.terminal(attempt):
            raise ValueError("shared publication lacks current terminal evidence")
        self.store.maintenance()
        if not empty and self.inventory.edge_count(attempt.attempt):
            raise ValueError("shared publication still owns edges")
        self.store.footprint.spend(4, "acknowledge terminal attempt, counters and trigger lookup")
        with self.db:
            self.db.execute("DELETE FROM shared_attempts WHERE id=?", (attempt.attempt,))
        self.store.boundary("shared_unpin_acknowledged")

    def reconcile(self, bundles):
        with mutating(self.store, bundles.store):
            if self.pin_authority is not None and self.pin_authority.state != 'closed':
                self.drain_pin(cancel=True)
                return self.receipt(progress=True)
            if self.inventory.step():
                return self.receipt(progress=True)
            if bundles.inventory.step():
                return self.receipt(progress=True)
            if self.recover():
                return self.receipt(progress=True)
            if bundles.recover():
                return self.receipt(progress=True)
            if self.store.footprint.refresh():
                return self.receipt(progress=True)
            if bundles.store.footprint.refresh():
                return self.receipt(progress=True)
            if not self.retirement_checked:
                try:
                    with self.db:
                        retired = self.retire_superseded()
                except sqlite3.OperationalError as error:
                    if "no such table: shared_revisions" not in str(error):
                        raise
                    retired = False
                self.retirement_checked = not retired
                return self.receipt(progress=True)
            self.store.footprint.spend(1, "terminal attempt candidate")
            row = self.db.execute("SELECT installation FROM shared_attempts WHERE state IN ('retired','abandoned') LIMIT 1").fetchone()
            if row is None:
                return self.receipt(progress=False)
            attempt = SharedAttempt.read(decode(row[0]))
            if not self.terminal(attempt):
                return self.receipt(progress=False)
            if self.reconcile_cursor is None or self.reconcile_cursor[0] != attempt.attempt:
                self.reconcile_cursor = (attempt.attempt, "source")
            phase = self.reconcile_cursor[1]
            if phase == "source":
                _, remains = bundles.release_shared(self, attempt,
                    limit=max(0, self.store.budget.remaining - 1), terminal=True)
                if not remains:
                    self.reconcile_cursor = (attempt.attempt, "edges")
            elif phase == "edges":
                self.store.maintenance()
                self.store.footprint.spend(1, "terminal shared edge candidate")
                edge = self.db.execute("SELECT slot FROM shared_attempt_edges WHERE attempt=? LIMIT 1",
                                       (attempt.attempt,)).fetchone()
                if edge is None:
                    self.reconcile_cursor = (attempt.attempt, "acknowledge")
                else:
                    self.store.footprint.spend(4, "remove terminal shared edge and counters")
                    with self.db:
                        self.db.execute("DELETE FROM shared_attempt_edges WHERE attempt=? AND slot=?",
                                        (attempt.attempt, edge[0]))
            else:
                self.acknowledge(attempt, terminal=True)
                self.reconcile_cursor = None
            return self.receipt(progress=True)

    def charged(self):
        totals = self.inventory.totals()
        return totals["attempts"] + totals["edges"]

    @writing
    def receipt(self, **values):
        self.store.boundary("commit")
        self.store._checkpoint()
        self.store.boundary("receipt")
        return dict(status="ok", ordinal=0, inserted=False, **values)


def read_envelope(reader, revision):
    row = reader.db.execute("SELECT c.hash,c.path,c.bytes FROM shared_revisions r JOIN chunks c ON c.hash=r.chunk "
                            "WHERE r.number=? AND r.digest=?", (revision.number.to_bytes(8, "big"), revision.digest)).fetchone()
    if row is None:
        raise ValueError("shared publication is unavailable")
    value = reader._read(*row).get("publication")
    if value is None:
        return None
    attempt = checked_envelope(value)
    current = reader.db.execute("SELECT a.installation,a.state,a.dependencies FROM shared_publication_roots r "
        "JOIN shared_attempts a ON a.id=r.attempt WHERE r.number=? AND r.attempt=?",
        (revision.number.to_bytes(8, "big"), attempt.attempt)).fetchone()
    if (current is None or current[1] != "live" or decode(current[0]) != attempt.value()
            or decode(current[2]) != value["dependencies"]
            or reader.db.execute("SELECT source FROM capture_identity WHERE id=1").fetchone() != (attempt.source,)
            or attempt.storage != object_id(reader.directory)
            or attempt.database != object_id(reader.directory / "capture.sqlite")):
        raise ValueError("shared publication was retired or replaced")
    return value


class Preparation:
    def __init__(self, recorder, directory, sources, prefixes, current, complete):
        self.recorder, self.directory = recorder, directory
        self.sources, self.prefixes = dependencies(sources), prefixes
        self.current, self.complete = current, complete
        self.publication = None
        self.slot = 0
        self.finished = False
        self.requested = uuid.uuid4().hex
        self.expected = sum(len(source["bundles"]) for source in sources)
        self.deadline = time.monotonic() + 30

    def request(self, kind, callback, **value):
        from rrv2.protocol.types import Error
        result = self.recorder.submit(dict(kind=kind, directory=self.directory, **value), callback,
                                      limit=DEPENDENCY_BYTES + 4096)
        if type(result) is Error:
            self.finish(result.code.value)

    def start(self):
        if not self.sources:
            self.finish("ok")
        else:
            self.request("shared_prepare", self.prepared, attempt=self.requested, dependencies=self.sources)

    def prepared(self, value):
        if self.finished:
            return
        if value.get("progress") and time.monotonic() >= self.deadline:
            self.finish("expired")
            return
        if value.get("status") == "ok" and value.get("progress") and self.current():
            self.request("shared_prepare", self.prepared, attempt=self.requested, dependencies=self.sources)
            return
        if value.get("status") == "ok":
            self.publication = value["publication"]
            checked_envelope(self.publication)
        self.advance(value)

    def advance(self, value):
        if self.finished:
            return
        if time.monotonic() >= self.deadline:
            self.finish("expired")
            return
        if value.get("status") != "ok" or not self.current():
            self.finish(value.get("status") if value.get("status") != "ok" else "retired")
            return
        if value.get("pinned") is not None:
            if value["pinned"] != self.slot:
                self.finish("invalid_pin_receipt")
                return
            self.slot += 1
        if self.slot == self.expected:
            self.finish("ok")
            return
        offset = self.slot
        for source in self.sources:
            if offset < len(source["bundles"]):
                prefix = next((p for p in self.prefixes
                               if (p.source, p.storage) == (source["capture"], source["storage"])), None)
                break
            offset -= len(source["bundles"])
        slot = self.slot
        self.request("shared_pin", self.advance, publication=self.publication, slot=slot,
                     prefix=None if prefix is None else prefix.value(), deadline=self.deadline)

    def finish(self, status):
        if self.finished:
            return
        self.finished = True
        if status != "ok" and self.publication is not None and not self.recorder.closed:
            self.recorder.submit(dict(kind="shared_abandon", directory=self.directory,
                                     attempt=self.publication["attempt"]))
        self.complete(status, self.publication if status == "ok" else None)
