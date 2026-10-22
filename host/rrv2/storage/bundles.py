"""Immutable historical derivations owned by the capture writer."""
from .ownership import mutating, writing, writer_constructor
from contextlib import contextmanager
from dataclasses import asdict, dataclass
import fcntl
import hashlib
import os
from pathlib import Path
import sqlite3

from rrv2.mapping.projection import HISTORICAL, validate_definition
from rrv2.mapping.submaps import Submaps, geometry_read
from rrv2.mapping.values import Observation, STATE_BYTES
from .codec import decode, encode
from .coverage import Prefix, counter, identity

JOBS = 16
PAGES = 4096
DESCRIPTORS = 1024
ROOTS = 1024
PAGE_ROWS = 32
PAGE_BYTES = 1024 * 1024
DESCRIPTOR_BYTES = 256 * 1024
WORK = 32


def digest(value):
    if type(value) is not bytes or len(value) != 32:
        raise ValueError("invalid bundle digest")
    return value


@dataclass(frozen=True, slots=True)
class SourceCut:
    source: str
    epoch: str
    through: int
    mutation: int

    def __post_init__(self):
        identity(self.source)
        identity(self.epoch)
        counter(self.through)
        counter(self.mutation)

    def value(self):
        return asdict(self)

    @classmethod
    def from_prefix(cls, prefix):
        if type(prefix) is not Prefix:
            raise ValueError("invalid active prefix")
        return cls(prefix.source, prefix.epoch, prefix.through, prefix.mutation)

    @classmethod
    def read(cls, value):
        if type(value) is not dict or set(value) != set(cls.__dataclass_fields__):
            raise ValueError("invalid bundle source cut")
        return cls(**value)


@dataclass(frozen=True, slots=True)
class BundleRef:
    digest: bytes
    robot: int
    source_cut: SourceCut

    def __post_init__(self):
        digest(self.digest)
        if type(self.robot) is not int or not 0 <= self.robot < 2**64:
            raise ValueError("invalid bundle robot")
        if type(self.source_cut) is not SourceCut:
            raise ValueError("invalid bundle source cut")

    def value(self):
        return asdict(self)

    @classmethod
    def read(cls, value):
        if type(value) is not dict or set(value) != set(cls.__dataclass_fields__):
            raise ValueError("invalid bundle reference")
        return cls(value["digest"], value["robot"], SourceCut.read(value["source_cut"]))


def descriptor(value, *, selective=False):
    fields = {"version", "cut", "robot", "pages", "checkpoint", "rows"}
    if selective and type(value) is dict and value.get("version") == 2:
        fields.add("authority")
        job, expected, generation = value["authority"]
        identity(job)
        digest(expected)
        if not counter(generation):
            raise ValueError("invalid native authority generation")
    if (type(value) is not dict or set(value) != fields
            or type(value["version"]) is not int or value["version"] not in ((1, 2) if selective else (1,)) or type(value["pages"]) is not tuple
            or len(value["pages"]) > PAGES or len(set(value["pages"])) != len(value["pages"])
            or type(value["rows"]) is not int or not 0 <= value["rows"] <= PAGES * PAGE_ROWS):
        raise ValueError("invalid historical descriptor")
    cut = SourceCut.read(value["cut"])
    for page in value["pages"]:
        digest(page)
    BundleRef(digest(value["checkpoint"]), value["robot"], cut)
    encode(value, DESCRIPTOR_BYTES, 32768)
    return cut


def file_name(kind, value):
    if kind not in ("page", "checkpoint", "descriptor"):
        raise ValueError("invalid historical file kind")
    return "history-" + kind + "-" + digest(value).hex() + ".chunk"


def lock_name(value):
    return "history-" + digest(value).hex() + ".lock"


class InventoryLock:
    def __init__(self, directory, *, exclusive=False, bundle=None, create=False):
        name = "history-inventory.lock" if bundle is None else lock_name(bundle)
        flags = (os.O_RDWR | os.O_CREAT) if create else os.O_RDONLY
        self.fd = os.open(Path(directory) / name, flags, 0o600)
        try:
            fcntl.flock(self.fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BaseException:
            os.close(self.fd)
            self.fd = None
            raise

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def checked_file(directory, expected, kind, size):
    from .store import HEADER, unchunk
    limit = PAGE_BYTES if kind == "page" else DESCRIPTOR_BYTES if kind == "descriptor" else STATE_BYTES
    if type(size) is not int or not HEADER.size <= size <= limit + HEADER.size + 4096:
        raise ValueError("invalid historical file size")
    with (Path(directory) / file_name(kind, expected)).open("rb") as stream:
        raw = stream.read(size + 1)
    if len(raw) != size or hashlib.sha256(raw).digest() != expected:
        raise ValueError("corrupt historical file")
    return decode(unchunk(raw), limit, 32768)


def checked_page(value):
    rows = page_rows(value)
    keys = set()
    for row in rows:
        checked_page_row(row, keys)
    return rows


def page_rows(value):
    if (type(value) is not dict or set(value) != {"version", "rows"}
            or type(value["version"]) is not int or value["version"] != 1
            or type(value["rows"]) is not tuple or not 1 <= len(value["rows"]) <= PAGE_ROWS):
        raise ValueError("invalid historical page")
    encode(value, PAGE_BYTES, 32768)
    return value["rows"]


def checked_page_row(row, keys):
    if type(row) is not dict or set(row) != {"ordinal", "physical", "observation", "geometry", "definition"}:
        raise ValueError("invalid historical projection row")
    if not counter(row["ordinal"]):
        raise ValueError("invalid historical source ordinal")
    digest(row["physical"])
    observation = Observation.read(row["observation"])
    if (observation.pose is None or observation.gap or observation.id.key in keys
            or type(row["definition"]) is not dict or row["definition"].get("algorithm") != HISTORICAL):
        raise ValueError("invalid historical positive projection")
    keys.add(observation.id.key)
    validate_definition(observation, row["definition"])
    if type(row["geometry"]) is not tuple or len(row["geometry"]) > 3:
        raise ValueError("invalid historical geometry")
    geometry_read(row["geometry"])


def physical_row(history, key, through):
    row = history.db.execute(
        "SELECT e.ordinal,e.digest,c.hash,c.path,c.bytes,coalesce(f.count,0),"
        "e.segment,e.acquired,e.stream,e.sequence FROM events e "
        "JOIN chunks c ON c.hash=e.chunk LEFT JOIN conflicts f ON f.key=e.key "
        "WHERE e.kind='observation' AND e.key=? AND e.ordinal<=?", (key, through)).fetchone()
    if row is None or row[5]:
        raise ValueError("missing or conflicting historical source")
    value = history._read(*row[2:5])
    observation = Observation.read(value["observation"])
    acquired = observation.acquired_us if observation.acquired_us is not None else observation.id.sequence
    if (value.get("kind") != "observation" or observation.id.key != key or observation.content_hash != row[1]
            or observation.source_segment != row[6] or acquired.to_bytes(8, "big") != row[7]
            or ("0" if observation.kind == "state" else "1") + observation.id.stream != row[8]
            or observation.id.sequence.to_bytes(8, "big") != row[9]):
        raise ValueError("historical source identity")
    if observation.id.boot is not None:
        from rrv2.protocol.feature_wire import validate_measurement
        validate_measurement({"state": 2, "imu": 7, "tof": 3}[observation.kind], observation.payload)
        if observation.kind == "tof" and observation.id.stream != "tof:" + str(observation.payload[0]):
            raise ValueError("historical source sensor")
    return row[0], observation, value


def checked_projection(history, row, cut, robot, *, source=None):
    if source is None:
        lookup = lambda key: physical_row(history, key, cut.through)
    else:
        from .portable import original_row
        lookup = lambda key: original_row(history, source, key, cut.through)
    projected = Observation.read(row["observation"])
    original = lookup(projected.id.key)
    origin = checked_projection_source(row, original, robot)
    checked_projection_anchor(row, original[1], lookup(origin[0]))


def checked_projection_source(row, source, robot):
    projected = Observation.read(row["observation"])
    ordinal, original, _ = source
    if ordinal != row["ordinal"] or original.content_hash != row["physical"] or original.id.robot != robot:
        raise ValueError("historical projection source identity")
    for field in ("id", "revision", "reset", "acquired_us", "serialized_ms", "received_ns",
                  "payload", "kind", "origin_session", "utc_ns", "uncertainty_us",
                  "sensor_generation", "native_epoch"):
        if getattr(original, field) != getattr(projected, field):
            raise ValueError("historical projection changed original source facts")
    origin = decode(row["definition"]["origin"])
    if type(origin) is not tuple or len(origin) != 3:
        raise ValueError("historical projection origin")
    return origin


def checked_projection_anchor(row, original, source):
    origin = decode(row["definition"]["origin"])
    _, anchor, value = source
    from .evidence import raw_evidence
    value = raw_evidence(value)
    anchor = Observation.read(value["observation"])
    if (anchor.kind != "state" or anchor.gap or anchor.pose is None
            or (anchor.id.robot, anchor.id.boot, anchor.revision, anchor.native_epoch) !=
                (original.id.robot, original.id.boot, original.revision, original.native_epoch)
            or (anchor.acquired_us, anchor.pose) != origin[1:]
            or anchor.acquired_us is None or original.acquired_us is None
            or anchor.acquired_us > original.acquired_us
            or value.get("calibration") != row["definition"]["calibration"]
            or row["definition"]["frame"] != anchor.frame
            or row["definition"]["parameters"] != (500000, 250000, 120000, 128, 262144)):
        raise ValueError("historical projection lacks original origin evidence")
    validate_definition(anchor, value.get("projection_definition"))
    if value.get("projection_definition") is not None and value["projection_definition"]["algorithm"] == HISTORICAL:
        raise ValueError("historical projection cannot supply its own origin")


def checked_checkpoint(value, cut, robot):
    if (type(value) is not dict or set(value) != {"version", "cut", "robot", "state", "checksum"}
            or type(value["version"]) is not int or value["version"] != 1
            or SourceCut.read(value["cut"]) != cut or value["robot"] != robot
            or type(value["state"]) is not bytes
            or hashlib.sha256(value["state"]).digest() != digest(value["checksum"])):
        raise ValueError("invalid historical checkpoint wrapper")
    maps = Submaps.restore(value["state"])
    if maps.watermark != cut.through or maps.historical is None:
        raise ValueError("historical checkpoint prefix")
    segment = maps.historical["segment"]
    if segment is not None and segment[0] != robot:
        raise ValueError("historical checkpoint robot")
    return value["state"]


class BundleReader:
    def __init__(self, directory, reference, *, prefix=None):
        from .store import HistoryReader
        self.reference = BundleRef.read(reference) if type(reference) is dict else reference
        if type(self.reference) is not BundleRef:
            raise ValueError("invalid bundle reference")
        active = Prefix.read(prefix) if type(prefix) is dict else prefix
        if active is not None and type(active) is not Prefix:
            raise ValueError("invalid active prefix")
        self.prefix = None if active is None else active.value()
        self.value = None
        self.authority = None
        self.admitted_authority = None
        self.validation_cursor = 0
        self.validated = False
        self.lock = self.history = None
        try:
            self.directory = Path(directory)
            self.objects = self._objects()
            with InventoryLock(directory):
                self.lock = InventoryLock(directory, bundle=self.reference.digest)
                self.history = HistoryReader(directory, membership_only=True)
                self.history.db.rollback()
                with self._snapshot():
                    pass
                self.admitted_authority = self.authority
        except BaseException:
            self.close()
            raise

    def _objects(self):
        return tuple((stat.st_dev, stat.st_ino) for stat in
                     (self.directory.stat(), (self.directory / "capture.sqlite").stat()))

    @contextmanager
    def _snapshot(self):
        if self.history is None:
            raise ValueError("historical reader is closed")
        try:
            if self._objects() != self.objects:
                raise ValueError("historical source object changed")
            self.history.db.execute("BEGIN")
            row = self.history.db.execute(
                "SELECT b.cut,b.robot,f.bytes FROM historical_bundles b "
                "JOIN historical_files f ON f.hash=b.digest "
                "WHERE b.digest=? AND b.state='installed' AND f.kind='descriptor' AND f.state='ready'",
                (self.reference.digest,)).fetchone()
            if row is None:
                raise ValueError("historical bundle is not installed")
            value = checked_file(self.directory, self.reference.digest, "descriptor", row[2])
            cut = descriptor(value, selective=True)
            self.authority = value.get("authority")
            self.history._snapshot(None if self.authority else self.prefix)
            if (cut != self.reference.source_cut or value["robot"] != self.reference.robot
                    or decode(row[0]) != cut.value() or int.from_bytes(row[1], "big") != self.reference.robot
                    or self.value is not None and value != self.value):
                raise ValueError("historical bundle identity")
            self._check_cut(self.prefix)
            self.value = value
            yield
            if self.authority:
                from .domains import resolve
                resolve(self.history, self.authority, retained=self.authority == self.admitted_authority)
            if self._objects() != self.objects:
                raise ValueError("historical source object changed")
        finally:
            self.history.db.rollback()

    def _check_cut(self, prefix):
        self.portable_source = None
        cut = self.reference.source_cut
        if self.authority:
            from .domains import resolve
            metadata, certified = resolve(self.history, self.authority,
                                          retained=self.authority == self.admitted_authority)
            self.target = metadata["spec"]["target"]
            if SourceCut.from_prefix(certified) != cut:
                raise ValueError("native bundle cut mismatch")
            return
        row = self.history.db.execute(
            "SELECT e.epoch,e.state,e.healthy,e.mutation,e.through,i.source "
            "FROM capture_epochs e JOIN capture_current c ON c.epoch=e.epoch "
            "JOIN capture_identity i ON i.id=1").fetchone()
        if prefix is not None:
            active = Prefix.read(prefix) if type(prefix) is dict else prefix
            if (type(active) is not Prefix or (cut.source, cut.epoch, cut.mutation) !=
                    (active.source, active.epoch, active.mutation) or cut.through > active.through
                    or row is None or row[1] not in ("open", "sealed")
                    or row[1] == "sealed" and self.history.completeness !=
                        dict(state="complete", admission_loss=0, writer_loss=0)):
                raise ValueError("historical bundle is outside the active cut")
            return
        if row is not None and cut.source != row[5]:
            from .portable import installed
            if (row[1:3] != ("sealed", 1) or row[4] != self.history.source_watermark
                    or self.history.completeness != dict(state="complete", admission_loss=0, writer_loss=0)):
                raise ValueError("portable bundle lacks a clean destination seal")
            installed(self.history.db, self.reference, SourceCut(row[5], row[0], row[4], row[3]))
            self.portable_source = cut.source
            return
        if (row is None or row[1:3] != ("sealed", 1)
                or (row[5], row[0], row[3]) != (cut.source, cut.epoch, cut.mutation)
                or not cut.through <= row[4] == self.history.source_watermark
                or self.history.completeness != dict(state="complete", admission_loss=0, writer_loss=0)):
            raise ValueError("historical bundle lacks a clean sealed source")

    def page(self, index):
        with self._snapshot():
            self._prepared()
            return self._page(index)

    def page_for_key(self, key):
        with self._snapshot():
            self._prepared()
            row = self.history.db.execute("SELECT k.slot FROM historical_bundles b JOIN historical_keys k "
                "ON k.owner=b.owner WHERE b.digest=? AND k.key=?", (self.reference.digest, key)).fetchone()
            return () if row is None else self._page(row[0])

    def _page(self, index):
        if type(index) is not int or not 0 <= index < len(self.value["pages"]):
            raise ValueError("invalid historical page index")
        expected = self.value["pages"][index]
        row = self.history.db.execute(
            "SELECT bytes FROM historical_files WHERE hash=? AND kind='page' AND state='ready'",
            (expected,)).fetchone()
        if row is None:
            raise ValueError("historical page is unavailable")
        rows = checked_page(checked_file(self.history.directory, expected, "page", row[0]))
        for value in rows:
            if self.authority and Observation.read(value["observation"]).id.key != self.target:
                raise ValueError("projection outside native target")
            checked_projection(self.history, value, self.reference.source_cut, self.reference.robot,
                               source=self.portable_source)
        return rows

    def checkpoint(self):
        with self._snapshot():
            self._prepared()
            return self._checkpoint()

    def prepare(self):
        with self._snapshot():
            if self.authority is None or self.validated:
                return True
            from .domains import checked
            row = self.history.db.execute("SELECT ordinal,index_hash FROM historical_dependencies "
                "WHERE job=? AND ordinal>? ORDER BY ordinal LIMIT 1",
                (self.authority[0], self.validation_cursor)).fetchone()
            if row is None:
                self.validated = True
                return True
            checked(self.history, row)
            self.validation_cursor = row[0]
            return False

    def _prepared(self):
        if self.authority:
            if not self.validated:
                raise ValueError("native bundle dependencies require bounded preparation")
            self.validation_cursor, self.validated = 0, False

    def _checkpoint(self):
        expected = self.value["checkpoint"]
        row = self.history.db.execute(
            "SELECT bytes FROM historical_files WHERE hash=? AND kind='checkpoint' AND state='ready'",
            (expected,)).fetchone()
        if row is None:
            raise ValueError("historical checkpoint is unavailable")
        value = checked_file(self.history.directory, expected, "checkpoint", row[0])
        return checked_checkpoint(value, self.reference.source_cut, self.reference.robot)

    def close(self):
        if self.history is not None:
            self.history.close()
            self.history = None
        if self.lock is not None:
            self.lock.close()
            self.lock = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class BundleWriter:
    @writer_constructor
    def __init__(self, store):
        self.store = store
        self.db = store.db
        self.domains = None
        store.maintenance() if store.reclaim else self._admit()
        store.footprint.spend(1, "historical schema presence")
        schemas = self.db.execute("SELECT name FROM sqlite_master WHERE name IN ('historical_jobs','historical_domains')").fetchall()
        fresh = ("historical_jobs",) not in schemas
        self.domain_schema = ("historical_domains",) in schemas
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS historical_files (
                hash BLOB PRIMARY KEY,kind TEXT NOT NULL,bytes INTEGER NOT NULL,
                refs INTEGER NOT NULL,state TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS historical_jobs (
                id TEXT PRIMARY KEY,prefix BLOB NOT NULL,robot BLOB NOT NULL,
                state TEXT NOT NULL,pages INTEGER NOT NULL,verified INTEGER NOT NULL,
                records INTEGER NOT NULL,checkpoint BLOB);
            CREATE TABLE IF NOT EXISTS historical_pages (
                owner TEXT NOT NULL,slot INTEGER NOT NULL,digest BLOB NOT NULL,
                PRIMARY KEY(owner,slot));
            CREATE TABLE IF NOT EXISTS historical_keys (
                owner TEXT NOT NULL,key BLOB NOT NULL,slot INTEGER NOT NULL,PRIMARY KEY(owner,key));
            CREATE TABLE IF NOT EXISTS historical_descriptors (
                owner TEXT PRIMARY KEY,digest BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS historical_verification (
                owner TEXT PRIMARY KEY,page BLOB,position INTEGER NOT NULL,pages BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS historical_stage (
                owner TEXT PRIMARY KEY,kind TEXT NOT NULL,slot INTEGER NOT NULL,digest BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS historical_bundles (
                digest BLOB PRIMARY KEY,owner TEXT NOT NULL UNIQUE,cut BLOB NOT NULL,
                robot BLOB NOT NULL,state TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS historical_roots (
                token TEXT PRIMARY KEY,digest BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS historical_locks (
                digest BLOB PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS historical_shared_pins (
                token TEXT PRIMARY KEY,installation BLOB NOT NULL);
            CREATE INDEX IF NOT EXISTS historical_references ON historical_roots(digest);
            CREATE INDEX IF NOT EXISTS historical_zero_refs ON historical_files(refs);
            CREATE INDEX IF NOT EXISTS historical_job_states ON historical_jobs(state);
            CREATE INDEX IF NOT EXISTS historical_shared_installations ON historical_shared_pins(installation);
        """)
        from .inventory import Inventory
        self.inventory = Inventory(store, "historical", fresh=fresh)
        name = "history-inventory.lock"
        store.footprint.spend(1, "historical inventory lock existence")
        if not store.reclaim and not (store.directory / name).exists():
            store.footprint.spend(3, "historical inventory lock open, acquire and close")
            with store.footprint.owned((name,)):
                with InventoryLock(store.directory, exclusive=True, create=True):
                    pass
        self.collect_cursor = b""
        self.collect_phase = "descriptors"
        self.recovery_cursor = ""
        store.footprint.spend(1, "historical recovery candidate")
        self.recovered = self.db.execute("SELECT 1 FROM historical_jobs LIMIT 1").fetchone() is None

    @writing
    def recover(self):
        if self.recovered:
            return False
        budget = self.store.budget
        limit = 16 if budget is None else max(0, (budget.remaining - 1) // 3)
        if not limit:
            return True
        jobs = self.db.execute("SELECT id,prefix,state FROM historical_jobs WHERE id>? ORDER BY id LIMIT ?",
                               (self.recovery_cursor, limit)).fetchall()
        self.store.footprint.spend(max(1, len(jobs) * 3), "recover historical job candidates, state and counter")
        with self.db:
            for job, raw, state in jobs:
                if state in ("certifying", "staging", "verifying", "verified") and Prefix.read(decode(raw)).epoch != self.store.epoch:
                    self.db.execute("UPDATE historical_jobs SET state='cancelled' WHERE id=?", (job,))
                self.recovery_cursor = job
        self.recovered = len(jobs) < limit
        return bool(jobs)

    @writing
    def call(self, value, last_ticket):
        kind = value["kind"]
        if self.domains is None and self.domain_schema:
            from .domains import DomainWriter
            self.domains = DomainWriter(self)
            if kind != "history_cancel":
                return self._receipt(value.get("job"), progress=True)
        if kind in ("history_origin", "history_certify"):
            if self.inventory.step() or self.recover() or self.store.footprint.refresh():
                return self._receipt(value.get("job"), progress=True)
            if self.domains is None:
                from .domains import DomainWriter
                self.domains = DomainWriter(self)
                return self._receipt(value.get("job"), progress=True)
            if kind == "history_origin":
                return self.domains.origin(value)
            return self.domains.certify(value, last_ticket)
        if kind == "history_begin":
            return self.begin(value, last_ticket)
        if kind == "history_collect":
            return self.collect()
        operation = {"history_page": self.stage_page, "history_checkpoint": self.stage_checkpoint,
                     "history_verify": self.verify, "history_install": self.install, "history_pin": self.pin,
                     "history_release": self.release, "history_cancel": self.cancel}.get(kind)
        if operation is None:
            raise ValueError("invalid historical writer request")
        return operation(value)

    def _admit(self, extra=0):
        from .store import RESERVE
        if self.store.measure() + extra + getattr(self.store, "native_metadata", 0) + RESERVE > self.store.quota:
            raise OverflowError("historical metadata quota")

    def _ready(self, expected, kind, size):
        account = self.store.footprint
        name = file_name(kind, expected)
        physical = sum(account.pair(name))
        account.spend(3, "ready intent, reservation and quota counter")
        with self.db:
            self.db.execute("UPDATE historical_files SET state='ready' WHERE hash=?", (expected,))
            released = account.release(name, size, physical)
        account.credit -= released

    def _healthy(self, prefix):
        self.store.footprint.spend(1, "current source coverage")
        value = self.store.coverage()
        current = Prefix.read(value["prefix"])
        if (not value["healthy"] or value["state"] != "open"
                or (prefix.source, prefix.storage, prefix.epoch, prefix.mutation) !=
                    (current.source, current.storage, current.epoch, current.mutation)
                or prefix.through > current.through):
            raise ValueError("historical source changed")

    def _job(self, value, *, states=("staging",)):
        identity(value)
        self.store.footprint.spend(1, "historical job")
        query = ("SELECT j.prefix,j.robot,j.state,j.pages,j.verified,j.records,j.checkpoint,"
                 "d.digest,d.generation,d.state,d.verified,d.metadata FROM historical_jobs j "
                 "LEFT JOIN historical_domains d ON d.job=j.id WHERE j.id=?" if self.domains is not None else
                 "SELECT prefix,robot,state,pages,verified,records,checkpoint FROM historical_jobs WHERE id=?")
        row = self.db.execute(query, (value,)).fetchone()
        if row is None or row[2] not in states:
            raise ValueError("historical job is not current")
        if (type(row[1]) is not bytes or len(row[1]) != 8
                or any(type(number) is not int or number < 0 for number in row[3:6])
                or not row[4] <= row[3] <= PAGES or row[5] > PAGES * PAGE_ROWS
                or row[6] is not None and (type(row[6]) is not bytes or len(row[6]) != 32)):
            raise ValueError("invalid historical job inventory")
        prefix = Prefix.read(decode(row[0]))
        if len(row) > 7 and row[9] is not None:
            if row[9] != "issued":
                raise ValueError("native domain not issued")
            self.domains.health(prefix)
        else:
            self._healthy(prefix)
        return prefix, int.from_bytes(row[1], "big"), row

    def _file(self, kind, value, *, body=None):
        from .store import HEADER, chunk, unchunk
        limit = PAGE_BYTES if kind == "page" else DESCRIPTOR_BYTES if kind == "descriptor" else STATE_BYTES
        raw = encode(value, limit, 32768)
        preserved = body is not None
        body = chunk(raw) if body is None else body
        if preserved and (len(body) > limit + HEADER.size + 4096 or unchunk(body) != raw):
            raise ValueError("preserved historical chunk does not match its value")
        expected = hashlib.sha256(body).digest()
        self.store.footprint.spend(1, "historical file intent")
        row = self.db.execute("SELECT kind,bytes,state FROM historical_files WHERE hash=?", (expected,)).fetchone()
        if row is not None:
            if row[:2] != (kind, len(body)) or row[2] not in ("writing", "ready"):
                raise ValueError("historical file inventory conflict")
            if row[2] == "ready":
                self.store.footprint.spend(1, "authenticated historical file")
                if checked_file(self.store.directory, expected, kind, row[1]) != value:
                    raise ValueError("historical file content conflict")
                self._admit()
                return expected
            path = self.store.directory / file_name(kind, expected)
            self._admit()
            self.store.footprint.spend(1, "interrupted file existence")
            if path.exists():
                if self.store.budget is not None:
                    self.store.budget.require(12)
                self.store.footprint.spend(1, "authenticated interrupted file")
                if checked_file(self.store.directory, expected, kind, row[1]) != value:
                    raise ValueError("historical interrupted file content conflict")
                self.store.footprint.spend(5, "retry file open/sync and directory open/sync/close")
                with path.open("rb") as stream:
                    os.fsync(stream.fileno())
                self._sync_directory()
                self._ready(expected, kind, row[1])
                return None
        else:
            maximum = PAGES if kind == "page" else DESCRIPTORS
            if self.inventory.totals()[kind] >= maximum:
                raise OverflowError("historical file inventory full")
            self._admit(len(body))
            if self.store.budget is not None:
                self.store.budget.require(5)
            self.store.footprint.spend(4, "file intent, file counter, reservation and quota counter")
            with self.db:
                self.db.execute("INSERT INTO historical_files VALUES (?,?,?,0,'writing')", (expected, kind, len(body)))
                self.store.footprint.reserve(file_name(kind, expected), len(body))
            self.store.boundary("history_registration")
            return None
        if self.store.budget is not None and self.store.budget.remaining < 13:
            return None
        self.store.boundary("before_file")
        actual, _, size = self.store._write(raw, prefix="history-" + kind + "-", exists=False,
                                          body=body if preserved else None)
        if (actual, size) != (expected, len(body)):
            raise ValueError("historical file write identity")
        return None

    @writing
    def begin(self, value, last_ticket):
        job = identity(value["job"])
        prefix = Prefix.read(value["prefix"])
        BundleRef(bytes(32), value["robot"], SourceCut.from_prefix(prefix))
        if prefix.cut > last_ticket:
            raise ValueError("uncertified historical request cut")
        self._healthy(prefix)
        self.store.footprint.spend(1, "historical job retry")
        retained = self.db.execute("SELECT prefix,robot,state FROM historical_jobs WHERE id=?", (job,)).fetchone()
        encoded, robot = encode(prefix.value()), value["robot"].to_bytes(8, "big")
        if retained is not None:
            if retained[:2] != (encoded, robot) or retained[2] not in ("staging", "verifying", "verified", "installed", "duplicate"):
                raise ValueError("historical job identity conflict")
            return self._receipt(job)
        totals = self.inventory.totals()
        if totals["jobs"] >= JOBS:
            raise OverflowError("historical jobs full")
        if totals["roots"] + totals["jobs"] >= ROOTS:
            raise OverflowError("historical roots full")
        self._admit()
        self.store.footprint.spend(2, "new historical job and counter")
        with self.db:
            self.db.execute("INSERT INTO historical_jobs VALUES (?,?,?,'staging',0,0,0,NULL)", (job, encoded, robot))
        return self._receipt(job)

    @writing
    def stage_page(self, value):
        prefix, robot, job = self._job(value["job"], states=("staging", "verifying", "verified", "installed", "duplicate"))
        slot = value["slot"]
        if type(slot) is not int or not 0 <= slot <= job[3] or slot >= PAGES:
            raise ValueError("historical page order")
        encode(value, PAGE_BYTES, 32768)
        rows = checked_page(value["page"])
        if len(job) > 7 and job[7] is not None:
            target = decode(job[11])["spec"]["target"]
            if any(Observation.read(row["observation"]).id.key != target for row in rows):
                raise ValueError("projection outside native target")
        if slot < job[3]:
            self.store.footprint.spend(2, "staged page retry edge and file")
            saved = self.db.execute("SELECT p.digest,f.bytes FROM historical_pages p "
                "JOIN historical_files f ON f.hash=p.digest WHERE p.owner=? AND p.slot=? AND f.state='ready'",
                (value["job"], slot)).fetchone()
            if saved is None or checked_file(self.store.directory, saved[0], "page", saved[1]) != value["page"]:
                raise ValueError("historical page retry conflict")
            return self._receipt(value["job"], digest=saved[0])
        if job[2] != "staging":
            raise ValueError("historical page set is closed")
        if self._stage(value["job"], "page", slot, value["page"]):
            return self._receipt(value["job"], progress=True)
        expected = self._file("page", value["page"])
        if expected is None:
            return self._receipt(value["job"], progress=True)
        if self.inventory.totals()["refs"] >= PAGES:
            raise OverflowError("historical staging references full")
        self.store.footprint.spend(6, "page edge, owner lookup, counter, file reference, job and stage cursor")
        with self.db:
            self.db.execute("INSERT INTO historical_pages VALUES (?,?,?)", (value["job"], job[3], expected))
            self.db.execute("UPDATE historical_files SET refs=refs+1 WHERE hash=?", (expected,))
            self.db.execute("UPDATE historical_jobs SET pages=pages+1,records=records+? WHERE id=?", (len(rows), value["job"]))
            self.db.execute("DELETE FROM historical_stage WHERE owner=?", (value["job"],))
            self.store.boundary("index")
        return self._receipt(value["job"], digest=expected)

    @writing
    def stage_checkpoint(self, value):
        prefix, robot, job = self._job(value["job"], states=("staging", "verifying", "verified", "installed", "duplicate"))
        encode(value, STATE_BYTES, 32768)
        checkpoint = value["checkpoint"]
        checked_checkpoint(checkpoint, SourceCut.from_prefix(prefix), robot)
        if job[6] is not None:
            self.store.footprint.spend(2, "staged checkpoint retry edge and file")
            saved = self.db.execute("SELECT bytes FROM historical_files WHERE hash=? AND state='ready'", (job[6],)).fetchone()
            if saved is None or checked_file(self.store.directory, job[6], "checkpoint", saved[0]) != checkpoint:
                raise ValueError("historical checkpoint retry conflict")
            return self._receipt(value["job"], digest=job[6])
        if self._stage(value["job"], "checkpoint", 0, checkpoint):
            return self._receipt(value["job"], progress=True)
        expected = self._file("checkpoint", checkpoint)
        if expected is None:
            return self._receipt(value["job"], progress=True)
        self.store.footprint.spend(5, "checkpoint reference, job, state counter and progress cursors")
        with self.db:
            self.db.execute("UPDATE historical_jobs SET checkpoint=?,state='verifying' WHERE id=?", (expected, value["job"]))
            self.db.execute("UPDATE historical_files SET refs=refs+1 WHERE hash=?", (expected,))
            self.db.execute("DELETE FROM historical_stage WHERE owner=?", (value["job"],))
            self.db.execute("INSERT OR IGNORE INTO historical_verification VALUES (?,NULL,0,?)",
                            (value["job"], encode(())))
            self.store.boundary("index")
        return self._receipt(value["job"], digest=expected)

    def _stage(self, job, kind, slot, value):
        expected = hashlib.sha256(encode(value, PAGE_BYTES if kind == "page" else STATE_BYTES, 32768)).digest()
        account = self.store.footprint
        account.spend(1, "exact historical staging identity")
        old = self.db.execute("SELECT kind,slot,digest FROM historical_stage WHERE owner=?", (job,)).fetchone()
        if old is not None:
            if old != (kind, slot, expected):
                raise ValueError("historical staging candidate changed")
            return False
        self._admit()
        account.spend(1, "initialize historical staging identity")
        with self.db:
            self.db.execute("INSERT INTO historical_stage VALUES (?,?,?,?)", (job, kind, slot, expected))
        return True

    @writing
    def verify(self, value):
        prefix, robot, job = self._job(value["job"], states=("verifying", "verified"))
        if len(job) > 7 and job[10] is not None and job[10] != -1 and self.domains.verify(value["job"]):
            return self._receipt(value["job"], verified=False)
        if job[2] == "verified":
            return self._receipt(value["job"], verified=True)
        account, budget = self.store.footprint, self.store.budget
        account.spend(1, "verification cursor")
        progress = self.db.execute("SELECT page,position,pages FROM historical_verification WHERE owner=?",
                                   (value["job"],)).fetchone()
        if progress is None:
            account.spend(1, "initialize verification cursor")
            with self.db:
                self.db.execute("INSERT INTO historical_verification VALUES (?,NULL,0,?)",
                                (value["job"], encode(())))
            return self._receipt(value["job"], verified=False)
        hashes = decode(progress[2])
        if type(hashes) is not tuple or len(hashes) > job[4]:
            raise ValueError("invalid historical verification cursor")
        if len(hashes) < job[4]:
            account.spend(2, "recover verified page digest and cursor")
            row = self.db.execute("SELECT digest FROM historical_pages WHERE owner=? AND slot=?",
                                  (value["job"], len(hashes))).fetchone()
            if row is None:
                raise ValueError("missing verified page edge")
            with self.db:
                self.db.execute("UPDATE historical_verification SET pages=? WHERE owner=?",
                                (encode(hashes + row), value["job"]))
            return self._receipt(value["job"], verified=False)
        if job[4] < job[3]:
            account.spend(2, "staged page edge and authenticated file")
            row = self.db.execute("SELECT p.digest,f.bytes FROM historical_pages p JOIN historical_files f "
                                  "ON f.hash=p.digest WHERE p.owner=? AND p.slot=? AND f.state='ready'",
                                  (value["job"], job[4])).fetchone()
            if row is None:
                raise ValueError("historical staged page unavailable")
            rows = checked_page(checked_file(self.store.directory, row[0], "page", row[1]))
            if progress[0] not in (None, row[0]) or not 0 <= progress[1] < len(rows):
                raise ValueError("historical verification page changed")
            from .store import HistoryReader
            reader = HistoryReader.__new__(HistoryReader)
            reader.directory, reader.db = self.store.directory, self.db
            self._admit()
            position = progress[1]
            limit = len(rows) if budget is None else min(len(rows), position + max(0, (budget.remaining - 3) // 6))
            if limit == position:
                raise OverflowError("historical verification work full")
            account.spend((limit - position) * 6 + 2,
                          "two source joins/files, key lookup/insert, cursor and completed page")
            with self.db:
                for projection in rows[position:limit]:
                    checked_projection(reader, projection, SourceCut.from_prefix(prefix), robot)
                    key = Observation.read(projection["observation"]).id.key
                    old = self.db.execute("SELECT slot FROM historical_keys WHERE owner=? AND key=?", (value["job"], key)).fetchone()
                    if old is not None and old != (job[4],):
                        raise ValueError("duplicate historical physical projection")
                    if old is None:
                        self.db.execute("INSERT INTO historical_keys VALUES (?,?,?)", (value["job"], key, job[4]))
                if limit == len(rows):
                    self.db.execute("UPDATE historical_jobs SET verified=verified+1 WHERE id=?", (value["job"],))
                    self.db.execute("UPDATE historical_verification SET page=NULL,position=0,pages=? WHERE owner=?",
                                    (encode(hashes + (row[0],)), value["job"]))
                else:
                    self.db.execute("UPDATE historical_verification SET page=?,position=? WHERE owner=?",
                                    (row[0], limit, value["job"]))
        else:
            content = dict(version=1, cut=SourceCut.from_prefix(prefix).value(),
                robot=robot, pages=hashes, checkpoint=job[6], rows=job[5])
            authority = (value["job"], job[7], job[8]) if len(job) > 7 and job[7] is not None else None
            if authority:
                content.update(version=2, authority=authority)
            expected = self._file("descriptor", content)
            if expected is None:
                return self._receipt(value["job"], verified=False)
            account.spend(2, "staged checkpoint and authenticated file")
            row = self.db.execute("SELECT bytes FROM historical_files WHERE hash=? AND state='ready'", (job[6],)).fetchone()
            if row is None:
                raise ValueError("historical staged checkpoint unavailable")
            checkpoint = checked_file(self.store.directory, job[6], "checkpoint", row[0])
            checked_checkpoint(checkpoint, SourceCut.from_prefix(prefix), robot)
            self.store.footprint.spend(5, "prepared descriptor probe, edge, file reference, job and counter")
            with self.db:
                if self.db.execute("SELECT 1 FROM historical_descriptors WHERE owner=?", (value["job"],)).fetchone() is None:
                    self.db.execute("INSERT INTO historical_descriptors VALUES (?,?)", (value["job"], expected))
                    self.db.execute("UPDATE historical_files SET refs=refs+1 WHERE hash=?", (expected,))
                self.db.execute("UPDATE historical_jobs SET state='verified' WHERE id=?", (value["job"],))
        return self._receipt(value["job"], verified=job[4] == job[3])

    @staticmethod
    def _token(value):
        if type(value) is not str or not 1 <= len(value) <= 160:
            raise ValueError("invalid historical root token")
        return value

    def _pin(self, token, expected):
        token = self._token(token)
        digest(expected)
        self.store.footprint.spend(1, "source root retry")
        if self.db.execute("SELECT 1 FROM historical_roots WHERE token=?", (token,)).fetchone() is None:
            totals = self.inventory.totals()
            if totals["jobs"] + totals["roots"] >= ROOTS:
                raise OverflowError("historical roots full")
        self.db.execute("INSERT INTO historical_roots VALUES (?,?) ON CONFLICT(token) DO UPDATE SET digest=excluded.digest",
                        (token, expected))

    @writing
    def install(self, value):
        prefix, robot, job = self._job(value["job"], states=("verified", "installed", "duplicate"))
        token = self._token(value["root"])
        native = len(job) > 7 and job[9] is not None
        lineage = None
        if native:
            if token != "output/" + str(robot):
                raise ValueError("native output lineage changed")
            self.store.footprint.spend(1, "native expected predecessor")
            lineage = self.db.execute("SELECT l.current,l.previous,l.generation,d.digest,d.generation,b.digest "
                "FROM historical_domain_lineages l LEFT JOIN historical_domains d ON d.job=l.current "
                "LEFT JOIN historical_bundles b ON b.owner=l.current "
                "WHERE l.root=?", (token,)).fetchone()
            predecessor = decode(job[11]).get("predecessor")
            actual = None if lineage is None or lineage[0] is None else (lineage[0], lineage[3], lineage[4])
            if (lineage is None or job[2] != "installed" and
                    (actual != predecessor or lineage[1] is not None or job[8] != lineage[2] + 1)):
                raise ValueError("native predecessor changed")
        self._token(token + "/previous")
        account = self.store.footprint
        account.spend(2, "prepared descriptor edge and authenticated file")
        saved = self.db.execute("SELECT d.digest,f.bytes FROM historical_descriptors d JOIN historical_files f "
                               "ON f.hash=d.digest WHERE d.owner=? AND f.state='ready'", (value["job"],)).fetchone()
        if saved is None and job[2] == "installed":
            account.spend(1, "installed descriptor retry")
            saved = self.db.execute("SELECT b.digest,f.bytes FROM historical_bundles b JOIN historical_files f "
                                   "ON f.hash=b.digest WHERE b.owner=? AND f.state='ready'", (value["job"],)).fetchone()
        if saved is None:
            raise ValueError("historical prepared descriptor unavailable")
        expected = saved[0]
        content = checked_file(self.store.directory, expected, "descriptor", saved[1])
        descriptor(content, selective=True)
        if (len(content["pages"]) != job[3] or job[4] != job[3]
                or (content["cut"], content["robot"], content["checkpoint"], content["rows"]) !=
                   (SourceCut.from_prefix(prefix).value(), robot, job[6], job[5])):
            raise ValueError("historical verification is incomplete")
        reference = BundleRef(expected, robot, SourceCut.from_prefix(prefix))
        account.spend(1, "certified installation, lock reservation, roots and verification cursor")
        state = self.db.execute(
            "SELECT i.ready,i.bundles,i.locks,i.jobs,i.roots,b.state,b.owner,l.digest,q.bytes,"
            "r.digest,p.digest,v.owner FROM historical_inventory i "
            "LEFT JOIN historical_bundles b ON b.digest=? "
            "LEFT JOIN historical_locks l ON l.digest=? "
            "LEFT JOIN quota_reservations q ON q.name=? "
            "LEFT JOIN historical_roots r ON r.token=? "
            "LEFT JOIN historical_roots p ON p.token=? "
            "LEFT JOIN historical_verification v ON v.owner=? WHERE i.id=1",
            (expected, expected, lock_name(expected), token, token + "/previous", value["job"])).fetchone()
        if state is None or not state[0]:
            raise OverflowError("historical inventory requires certification")
        totals = dict(zip(("bundles", "locks", "jobs", "roots"), state[1:5]))
        retained, owner, lock, pending, prior, previous, verification = state[5:]
        if retained is not None and retained != "installed":
            raise ValueError("historical descriptor is retiring")
        if job[2] in ("installed", "duplicate"):
            if owner is None or job[2] == "installed" and owner != value["job"] or prior != expected:
                raise ValueError("historical installation retry is retired")
            self._admit()
            account.spend(3, "installation retry inventory lock open, acquire and close")
            with InventoryLock(self.store.directory, exclusive=True):
                return self._receipt(value["job"], installed=reference.value(),
                    **({"publication": (value["job"], job[7], job[8])} if native else {}))
        if retained is None:
            if totals["bundles"] >= DESCRIPTORS:
                raise OverflowError("historical descriptor inventory full")
            if lock is None:
                if totals["locks"] >= DESCRIPTORS:
                    raise OverflowError("historical lock inventory full")
                self._admit()
                account.spend(4, "descriptor lock intent, reservation and counters")
                with self.db:
                    self.db.execute("INSERT INTO historical_locks VALUES (?)", (expected,))
                    account.reserve(lock_name(expected), 1)
                self.store.boundary("history_lock_registration")
                return self._receipt(value["job"], progress=True)
            if pending is not None:
                if not account.namespace():
                    raise OverflowError("historical lock footprint requires reconciliation")
                if self.store.budget is not None and self.store.budget.remaining < 16:
                    return self._receipt(value["job"], progress=True)
                name = lock_name(expected)
                account.spend(11, "descriptor lock open/lock/close, size/write/sync, directory durability and reservation release")
                with account.owned((name,), reservation=1):
                    with InventoryLock(self.store.directory, exclusive=True, bundle=expected, create=True) as held:
                        if os.fstat(held.fd).st_size == 0:
                            os.write(held.fd, b"1")
                        os.fsync(held.fd)
                        self._sync_directory()
                with self.db:
                    released = account.release(name, 1, 1)
                account.credit -= released
                return self._receipt(value["job"], progress=True)
        if verification is not None:
            self._admit()
            account.spend(1, "release completed verification cursor")
            with self.db:
                self.db.execute("DELETE FROM historical_verification WHERE owner=?", (value["job"],))
            return self._receipt(value["job"], progress=True)
        self._admit()
        account.spend(3, "installation inventory lock open, acquire and close")
        with InventoryLock(self.store.directory, exclusive=True):
            roots = [(token, expected)]
            added = int(prior is None)
            if not native and prior is not None and prior != expected:
                added += previous is None
                roots.append((token + "/previous", prior))
            if totals["jobs"] + totals["roots"] - int(retained is None) + added > ROOTS:
                raise OverflowError("historical roots full")
            cost = (5 if retained is None else 2) + 2 * len(roots) + int(native)
            if self.store.budget is not None:
                self.store.budget.require(cost + 1)
            account.spend(cost, "installed bundle/owner/cursor, root edges and counters")
            with self.db:
                if native:
                    swapped = self.db.execute("UPDATE historical_domain_lineages SET previous=current,current=?,generation=? "
                        "WHERE root=? AND current IS ? AND previous IS NULL AND generation=? "
                        "AND (SELECT digest FROM historical_roots WHERE token=?) IS ?",
                        (value["job"], job[8], token, lineage[0], lineage[2], token, lineage[5]))
                    if swapped.rowcount != 1:
                        raise ValueError("native predecessor changed")
                if retained is None:
                    self.db.execute("INSERT INTO historical_bundles VALUES (?,?,?,?,'installed')",
                                    (expected, value["job"], encode(content["cut"]), robot.to_bytes(8, "big")))
                    prepared = self.db.execute("DELETE FROM historical_descriptors WHERE owner=? AND digest=?", (value["job"], expected))
                    if not prepared.rowcount:
                        raise ValueError("prepared descriptor edge changed")
                    self.db.execute("UPDATE historical_jobs SET state='installed' WHERE id=?", (value["job"],))
                else:
                    self.db.execute("UPDATE historical_jobs SET state='duplicate' WHERE id=?", (value["job"],))
                self.db.executemany("INSERT INTO historical_roots VALUES (?,?) ON CONFLICT(token) "
                                    "DO UPDATE SET digest=excluded.digest", roots)
                self.store.boundary("index")
        return self._receipt(value["job"], installed=reference.value(),
            **({"publication": (value["job"], job[7], job[8])} if native else {}))

    @writing
    def pin(self, value):
        reference = BundleRef.read(value["reference"])
        self.store.footprint.spend(1, "installed source bundle")
        row = self.db.execute("SELECT cut,robot FROM historical_bundles WHERE digest=? AND state='installed'",
                              (reference.digest,)).fetchone()
        if row is None or (decode(row[0]), int.from_bytes(row[1], "big")) != (reference.source_cut.value(), reference.robot):
            raise ValueError("historical root target is unavailable")
        self._admit()
        shared = value.get("shared_attempt")
        if shared is not None:
            from .publication import SharedAttempt
            attempt = SharedAttempt.read(shared)
            if value["root"] != attempt.token(reference.digest):
                raise ValueError("shared source pin identity")
        self.store.footprint.spend(4 if shared is not None else 2, "source root/counter and shared pin probe/write")
        if self.store.budget is not None:
            self.store.budget.require(3)
        with self.db:
            self._pin(value["root"], reference.digest)
            if shared is not None:
                encoded = encode(shared)
                old = self.db.execute("SELECT installation FROM historical_shared_pins WHERE token=?", (value["root"],)).fetchone()
                if old is not None and old != (encoded,):
                    raise ValueError("shared source pin installation changed")
                self.db.execute("INSERT OR IGNORE INTO historical_shared_pins VALUES (?,?)", (value["root"], encoded))
            self.store.boundary("shared_source_pin")
        return self._receipt(reference=reference.value())

    @writing
    def release(self, value):
        token = self._token(value["root"])
        expected = digest(value["digest"])
        self.store.footprint.spend(1, "shared source pin protection")
        if self.db.execute("SELECT 1 FROM historical_shared_pins WHERE token=?", (token,)).fetchone():
            raise ValueError("shared source pin needs current terminal evidence")
        self.store.maintenance()
        self.store.footprint.spend(2, "release source root and counter")
        with self.db:
            self.db.execute("DELETE FROM historical_roots WHERE token=? AND digest=?", (token, expected))
        return self._receipt()

    def release_shared(self, publications, attempt, *, limit=WORK, terminal=False):
        with mutating(self.store, publications.store):
            if not terminal and not publications.terminal(attempt):
                raise ValueError("shared source pin lacks terminal evidence")
            self.store.maintenance()
            if self.store.budget is not None:
                limit = min(limit, self.store.budget.remaining)
            encoded = encode(attempt.value())
            rows = self.db.execute("SELECT token FROM historical_shared_pins WHERE installation=? LIMIT ?",
                                   (encoded, max(1, (limit - 2) // 4))).fetchall()
            self.store.footprint.spend(max(1, len(rows) * 4), "source pin candidates, root/counter and pin removal")
            with self.db:
                for token, in rows:
                    self.db.execute("DELETE FROM historical_roots WHERE token=?", (token,))
                    self.db.execute("DELETE FROM historical_shared_pins WHERE token=?", (token,))
                self.store.boundary("shared_source_unpin")
            self.store.footprint.spend(1, "remaining source pin")
            remains = self.db.execute("SELECT 1 FROM historical_shared_pins WHERE installation=? LIMIT 1", (encoded,)).fetchone()
            return len(rows) * 4, remains is not None

    @writing
    def cancel(self, value):
        job = identity(value["job"])
        self.store.maintenance()
        self.store.footprint.spend(4, "cancel historical job, counter and private progress cursors")
        with self.db:
            self.db.execute("UPDATE historical_jobs SET state='cancelled' WHERE id=? AND state!='installed'", (job,))
            self.db.execute("DELETE FROM historical_verification WHERE owner=?", (job,))
            self.db.execute("DELETE FROM historical_stage WHERE owner=?", (job,))
        return self._receipt(job)

    def _sync_directory(self):
        fd = os.open(self.store.directory, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    @writing
    def collect(self):
        account, budget = self.store.footprint, self.store.budget
        if self.inventory.step():
            return self._receipt(progress=True)
        if self.recover():
            return self._receipt(progress=True)
        if account.refresh():
            return self._receipt(progress=True)
        self.store.maintenance()
        if self.collect_phase == "descriptors":
            account.spend(1, "inventory lock existence")
            if not (self.store.directory / "history-inventory.lock").exists():
                account.spend(3, "create inventory lock, acquire and close")
                with account.owned(("history-inventory.lock",)):
                    with InventoryLock(self.store.directory, exclusive=True, create=True):
                        pass
                return self._receipt(progress=True)
        if self.collect_phase in ("descriptors", "locks"):
            account.spend(3, "collection inventory lock open, acquire and close")
            with InventoryLock(self.store.directory, exclusive=True):
                if self.collect_phase == "locks":
                    return self._collect_lock()
                account.spend(1, "raw descriptor candidate")
                row = self.db.execute("SELECT digest,owner,state FROM historical_bundles WHERE digest>? "
                                      "ORDER BY digest LIMIT 1", (self.collect_cursor,)).fetchone()
                if row is None:
                    self.collect_phase, self.collect_cursor = "cleanup", b""
                    return self._receipt(progress=True)
                expected, owner, state = row
                self.collect_cursor = expected
                if state != "installed":
                    return self._receipt(progress=True)
                account.spend(1, "descriptor root eligibility")
                if self.db.execute("SELECT 1 FROM historical_roots WHERE digest=? LIMIT 1", (expected,)).fetchone():
                    return self._receipt(progress=True)
                account.spend(3, "descriptor retirement lock open, acquire and close")
                try:
                    lock = InventoryLock(self.store.directory, exclusive=True, bundle=expected)
                except BlockingIOError:
                    return self._receipt(progress=True)
                account.spend(3, "descriptor/job retirement and job counter")
                with lock, self.db:
                    self.db.execute("UPDATE historical_bundles SET state='retired' WHERE digest=?", (expected,))
                    self.db.execute("UPDATE historical_jobs SET state='retired' WHERE id=?", (owner,))
                    self.store.boundary("history_retired")
                return self._receipt(progress=True)
        account.spend(1, "terminal job candidate")
        query = ("SELECT j.id,j.checkpoint,d.job,(SELECT key FROM historical_dependencies WHERE job=d.job LIMIT 1) "
                 "FROM historical_jobs j LEFT JOIN historical_domains d ON d.job=j.id "
                 "WHERE j.state IN ('cancelled','retired','duplicate') LIMIT 1" if self.domains is not None else
                 "SELECT id,checkpoint FROM historical_jobs WHERE state IN ('cancelled','retired','duplicate') LIMIT 1")
        job = self.db.execute(query).fetchone()
        if job is not None:
            if len(job) > 2 and job[2] is not None:
                account.spend(1, "native dependency reclamation")
                with self.db:
                    if job[3] is not None:
                        self.db.execute("DELETE FROM historical_dependencies WHERE job=? AND key=?", (job[0], job[3]))
                    else:
                        account.spend(1, "release retired native lineage slot")
                        self.db.execute("UPDATE historical_domain_lineages SET current=CASE WHEN current=? THEN NULL ELSE current END,"
                            "previous=CASE WHEN previous=? THEN NULL ELSE previous END WHERE current=? OR previous=?",
                            (job[0], job[0], job[0], job[0]))
                        self.db.execute("DELETE FROM historical_domains WHERE job=?", (job[0],))
                return self._receipt(progress=True)
            limit = max(1, (budget.remaining - 1) // 2)
            keys = self.db.execute("SELECT key FROM historical_keys WHERE owner=? LIMIT ?", (job[0], limit)).fetchall()
            with self.db:
                if keys:
                    account.spend(len(keys) * 2, "key candidates and removals")
                    self.db.executemany("DELETE FROM historical_keys WHERE owner=? AND key=?", ((job[0], row[0]) for row in keys))
                else:
                    account.spend(1, "empty key range")
                    pages = self.db.execute("SELECT slot,digest FROM historical_pages WHERE owner=? LIMIT ?", (job[0], (budget.remaining - 1) // 5)).fetchall()
                    account.spend(len(pages) * 5, "page candidate, removal, owner lookup, counter and file reference")
                    for slot, expected in pages:
                        self.db.execute("DELETE FROM historical_pages WHERE owner=? AND slot=?", (job[0], slot))
                        self._drop_edge(expected)
                    if not pages:
                        account.spend(1, "empty page range")
                        account.spend(12, "terminal job edge probes, removals, counters and cursors")
                        if job[1] is not None:
                            self._drop_edge(job[1])
                        saved = self.db.execute("SELECT digest FROM historical_bundles WHERE owner=?", (job[0],)).fetchone()
                        if saved is not None:
                            self._drop_edge(saved[0])
                            self.db.execute("DELETE FROM historical_bundles WHERE digest=?", saved)
                        prepared = self.db.execute("SELECT digest FROM historical_descriptors WHERE owner=?", (job[0],)).fetchone()
                        if prepared is not None:
                            self._drop_edge(prepared[0])
                            self.db.execute("DELETE FROM historical_descriptors WHERE owner=?", (job[0],))
                        self.db.execute("DELETE FROM historical_verification WHERE owner=?", (job[0],))
                        self.db.execute("DELETE FROM historical_stage WHERE owner=?", (job[0],))
                        self.db.execute("DELETE FROM historical_jobs WHERE id=?", (job[0],))
                self.store.boundary("history_edges")
            self.store.boundary("history_edges_committed")
            return self._receipt(progress=True)
        account.spend(1, "unreferenced file candidate")
        row = self.db.execute("SELECT hash,kind,bytes,state FROM historical_files WHERE refs=0 LIMIT 1").fetchone()
        if row is not None:
            name = file_name(row[1], row[0])
            if row[3] != "deleting":
                budget.require(6)
                physical = sum(account.pair(name))
                account.spend(3, "deleting intent, reservation and quota counter")
                with self.db:
                    self.db.execute("UPDATE historical_files SET state='deleting' WHERE hash=?", (row[0],))
                    if row[3] == "ready":
                        account.reserve(name, row[2])
                if row[3] == "ready":
                    account.credit += min(row[2], physical)
                self.store.boundary("history_deleting")
                return self._receipt(progress=True)
            budget.require(16)
            account.spend(5, "unlink pair and directory open, sync and close")
            with account.owned((name, name + ".tmp"), reservation=row[2]):
                for suffix in ("", ".tmp"):
                    (self.store.directory / (name + suffix)).unlink(missing_ok=True)
                self._sync_directory()
            self.store.boundary("history_unlinked")
            account.spend(4, "remove file inventory, reservation and their counters")
            with self.db:
                self.db.execute("DELETE FROM historical_files WHERE hash=? AND refs=0", (row[0],))
                account.release(name, row[2], 0)
            self.store.boundary("history_inventory_removed")
            return self._receipt(progress=True)
        self.collect_phase, self.collect_cursor = "locks", b""
        return self._receipt(progress=True)

    def _collect_lock(self):
        account = self.store.footprint
        account.spend(1, "raw descriptor lock candidate")
        row = self.db.execute("SELECT digest FROM historical_locks WHERE digest>? ORDER BY digest LIMIT 1",
                              (self.collect_cursor,)).fetchone()
        if row is None:
            self.collect_phase, self.collect_cursor = "descriptors", b""
            return self._receipt(progress=False)
        account.spend(1, "descriptor lock owner")
        if self.db.execute("SELECT 1 FROM historical_bundles WHERE digest=?", row).fetchone():
            self.collect_cursor = row[0]
            return self._receipt(progress=True)
        name = lock_name(row[0])
        path = self.store.directory / name
        account.spend(1, "lock reservation")
        reserved = self.db.execute("SELECT bytes FROM quota_reservations WHERE name=?", (name,)).fetchone()
        if reserved is None:
            physical = sum(account.pair(name))
            account.spend(2, "reserve deleting lock and quota counter")
            with self.db:
                account.reserve(name, 1)
            account.credit += min(1, physical)
            return self._receipt(progress=True)
        account.spend(1, "lock existence")
        if path.exists():
            account.spend(3, "descriptor lock retirement open, acquire and close")
            try:
                lock = InventoryLock(self.store.directory, exclusive=True, bundle=row[0])
            except BlockingIOError:
                self.collect_cursor = row[0]
                return self._receipt(progress=True)
            account.spend(4, "unlink lock and directory open, sync and close")
            with lock, account.owned((name,), reservation=1):
                path.unlink()
                self._sync_directory()
            return self._receipt(progress=True)
        account.spend(3, "absent lock directory open, sync and close")
        self._sync_directory()
        account.spend(4, "remove lock inventory, reservation and counters")
        with self.db:
            self.db.execute("DELETE FROM historical_locks WHERE digest=?", row)
            released = account.release(name, 1, 0)
        account.credit -= released
        self.collect_cursor = row[0]
        return self._receipt(progress=True)

    def _drop_edge(self, expected):
        changed = self.db.execute("UPDATE historical_files SET refs=refs-1 WHERE hash=? AND refs>0", (expected,))
        if changed.rowcount != 1:
            raise ValueError("historical edge inventory is corrupt")

    @writing
    def _receipt(self, job=None, **values):
        self.store.boundary("commit")
        self.store._checkpoint()
        self.store.boundary("receipt")
        return dict(status="ok", ordinal=0, inserted=False, job=job, **values)
