"""Single-writer chunk transactions and bounded offline history reads."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import struct
import time
import uuid
import zlib

from rrv2.mapping.values import Observation, STATE_BYTES
from .codec import encode, decode
from .ownership import SourceOwnership, mutating, writing, authorize, prepare_directory
from .coverage import HISTORY_REQUESTS, SHARED_REQUESTS, MARKER_EXCLUDED_REQUESTS, MAX_COUNTER, Prefix, counter, identity

HEADER = struct.Struct(">8sBII32s")
MAGIC = b"RRV2CHK1"
RESERVE = 262144


class PayloadUnavailable(ValueError):
    pass


def chunk(raw):
    compressed = zlib.compress(raw, 6)
    return HEADER.pack(MAGIC, 1, len(raw), len(compressed), hashlib.sha256(raw).digest()) + compressed


def unchunk(raw):
    if len(raw) < HEADER.size:
        raise ValueError("truncated chunk")
    magic, version, size, compressed, digest = HEADER.unpack_from(raw)
    if (magic != MAGIC or version != 1 or size > STATE_BYTES
            or compressed != len(raw) - HEADER.size):
        raise ValueError("invalid chunk header")
    inflater = zlib.decompressobj()
    body = inflater.decompress(raw[HEADER.size:], size + 1)
    if (len(body) != size or not inflater.eof or inflater.unused_data or inflater.unconsumed_tail
            or hashlib.sha256(body).digest() != digest):
        raise PayloadUnavailable("corrupt chunk")
    return body


def usage(directory):
    total = 0
    with os.scandir(directory) as entries:
        for entry in entries:
            if entry.is_file(follow_symlinks=False):
                try:
                    total += entry.stat(follow_symlinks=False).st_size
                except FileNotFoundError:
                    continue
    return total


class DurableStore:
    def __init__(self, directory, quota=1024**3, *, fault=None, budget=None, footprint=None, deferred=False):
        if type(quota) is not int or quota < 2 * RESERVE:
            raise ValueError("capture quota must be at least 512 KiB")
        self.directory = prepare_directory(directory, budget)
        self.budget = budget
        self.db = None
        self.ownership = SourceOwnership(self.directory, create=True, budget=budget, namespace_checked=True)
        try:
            if budget is not None:
                budget.take(1, "constructor exceptional connection close")
            with mutating(self):
                try:
                    self._initialize(directory, quota, fault=fault, budget=budget,
                                     footprint=footprint, deferred=deferred)
                except BaseException:
                    if self.db is not None:
                        self.db.close()
                        self.db = None
                    raise
        except BaseException:
            self.ownership.close()
            raise

    def _initialize(self, directory, quota, *, fault, budget, footprint, deferred, recovery=False):
        self.budget = budget
        if budget is not None:
            budget.take(2, "database connection and identity")
        self.footprint = footprint
        self.reclaim = False
        self.directory = Path(directory)
        existed = not self.ownership.created
        self.open_existed = existed
        self.quota, self.fault = quota, fault
        if type(quota) is not int or quota < 2 * RESERVE:
            raise ValueError("capture quota must be at least 512 KiB")
        self.db = sqlite3.connect(self.directory / "capture.sqlite", timeout=0, cached_statements=0)
        self.db.set_authorizer(lambda *args: authorize(self.ownership, *args))
        database = (self.directory / "capture.sqlite").stat()
        self.database = (database.st_dev, database.st_ino)
        self.revision_cursor = None
        self.recovery_only = bool(recovery and existed)
        if self.recovery_only:
            budget.take(4, "existing recovery schema, page size, current pages and allocation cap")
            required = ('capture_identity', 'capture_current', 'capture_epochs', 'quota_accounting',
                        'quota_reservations', 'shared_attempts', 'shared_inventory', 'shared_edge_counts',
                        'shared_publication_roots', 'shared_attempt_edges')
            found = self.db.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name IN (" +
                                    ','.join('?' for _ in required) + ")", required).fetchone()[0]
            if found != len(required):
                raise ValueError("existing shared recovery schema is incomplete")
            self.db.executescript("PRAGMA synchronous=FULL; PRAGMA foreign_keys=ON;")
            self.page_size = self.db.execute("PRAGMA page_size").fetchone()[0]
            pages = self.db.execute("PRAGMA page_count").fetchone()[0]
            self.db.execute(f"PRAGMA max_page_count={pages}")
            return
        if self.measure() + RESERVE > self.quota:
            self._checkpoint()
            if self.measure() + RESERVE > self.quota:
                raise OverflowError("capture metadata quota")
        if budget is not None:
            budget.take(3, "capture status and page size/cap")
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA synchronous=FULL;
            PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS chunks (
                hash BLOB PRIMARY KEY, path TEXT NOT NULL, bytes INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS events (
                ordinal INTEGER PRIMARY KEY, kind TEXT NOT NULL, key BLOB UNIQUE,
                digest BLOB, segment BLOB, acquired BLOB, stream TEXT, sequence BLOB,
                chunk BLOB NOT NULL REFERENCES chunks(hash));
            CREATE INDEX IF NOT EXISTS canonical_events ON events(segment,acquired,stream,sequence);
            CREATE TABLE IF NOT EXISTS compatible_digests (key BLOB NOT NULL,digest BLOB NOT NULL,PRIMARY KEY(key,digest));
            CREATE TABLE IF NOT EXISTS deliveries (
                key BLOB PRIMARY KEY, count INTEGER NOT NULL, first BLOB NOT NULL, last BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS conflicts (
                key BLOB PRIMARY KEY, count INTEGER NOT NULL, digest BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS capture_identity (
                id INTEGER PRIMARY KEY CHECK(id=1), source TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS import_receipts (
                source TEXT NOT NULL, key BLOB NOT NULL, digest BLOB NOT NULL,
                event INTEGER NOT NULL REFERENCES events(ordinal), PRIMARY KEY(source,key));
            CREATE TABLE IF NOT EXISTS source_evidence (
                source TEXT NOT NULL, key BLOB NOT NULL, count INTEGER NOT NULL,
                first BLOB NOT NULL, last BLOB NOT NULL, conflicts INTEGER NOT NULL,
                conflict_digest BLOB, PRIMARY KEY(key,source));
            CREATE TABLE IF NOT EXISTS checkpoints (
                ordinal INTEGER PRIMARY KEY REFERENCES events(ordinal),
                robot TEXT NOT NULL, watermark INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS submaps (
                robot TEXT NOT NULL, segment BLOB NOT NULL, number INTEGER NOT NULL,
                digest BLOB NOT NULL UNIQUE, checkpoint INTEGER NOT NULL REFERENCES checkpoints(ordinal),
                item INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS capture_status (
                id INTEGER PRIMARY KEY CHECK(id=1), state TEXT NOT NULL,
                admission_loss INTEGER NOT NULL, writer_loss INTEGER NOT NULL);
            INSERT OR IGNORE INTO capture_status VALUES (1,'open',0,0);
            CREATE TABLE IF NOT EXISTS capture_epochs (
                epoch TEXT PRIMARY KEY, predecessor TEXT, previous_state TEXT NOT NULL,
                state TEXT NOT NULL, healthy INTEGER NOT NULL,
                mutation INTEGER NOT NULL, through INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS capture_current (
                id INTEGER PRIMARY KEY CHECK(id=1), epoch TEXT NOT NULL REFERENCES capture_epochs(epoch));
            PRAGMA user_version=4;
        """)
        self.db.execute(f"PRAGMA max_page_count={max(1, (quota - RESERVE) // 4096)}")
        self.page_size = self.db.execute("PRAGMA page_size").fetchone()[0]
        if deferred:
            return
        self._initialize_identity(deferred=False)
        self._open_epoch(existed)
        self._checkpoint()
        from .accounting import Footprint
        self.footprint = Footprint(self, initial=footprint)
        if footprint is not None and self.footprint.charge() > self.quota:
            raise OverflowError("workspace startup quota")

    def _initialize_identity(self, *, deferred):
        budget = self.budget
        if budget is not None:
            budget.take(1, "capture identity lookup")
        saved_identity = self.db.execute("SELECT source FROM capture_identity").fetchone()
        self.source = identity(saved_identity[0]) if saved_identity else uuid.uuid4().hex
        if saved_identity is None:
            if budget is not None:
                budget.take(2, "new identity and legacy delivery probe")
            with self.db:
                if deferred and self.db.execute("SELECT 1 FROM deliveries LIMIT 1").fetchone() is not None:
                    raise ValueError("shared workspace contains uncertified raw deliveries")
                self.db.execute("INSERT INTO capture_identity VALUES (1,?)", (self.source,))
                if not deferred:
                    self.db.execute(
                        "INSERT INTO source_evidence SELECT ?,d.key,d.count,d.first,d.last,"
                        "coalesce(c.count,0),c.digest FROM deliveries d LEFT JOIN conflicts c ON c.key=d.key",
                        (self.source,))
                if self.measure() > self.quota:
                    raise OverflowError("capture quota")

    @writing
    def _open_epoch(self, existed, *, shared=False):
        if self.budget is not None:
            self.budget.take(7, "epoch/status/source probes, directory identity and epoch mutations")
        previous = self.db.execute(
            "SELECT e.epoch,e.state,e.healthy,e.mutation,e.through FROM capture_epochs e "
            "JOIN capture_current c ON c.epoch=e.epoch").fetchone()
        status = self.db.execute("SELECT state,admission_loss,writer_loss FROM capture_status WHERE id=1").fetchone()
        if status[0] not in ("open", "incomplete", "complete"):
            raise ValueError("invalid capture status")
        counter(status[1])
        counter(status[2])
        if shared:
            if self.db.execute("SELECT 1 FROM events LIMIT 1").fetchone() is not None:
                raise ValueError("shared workspace contains raw events")
            through = 0
        else:
            through = self.db.execute("SELECT coalesce(max(ordinal),0) FROM events "
                "WHERE kind IN ('observation','retention_gap','coverage_loss')").fetchone()[0]
        if previous is not None:
            identity(previous[0])
            counter(previous[3])
            counter(previous[4])
            if (previous[1] not in ("open", "sealed") or type(previous[2]) is not int
                    or previous[2] not in (0, 1) or previous[4] != through):
                raise ValueError("invalid persisted capture epoch")
        healthy = not existed or bool(previous and previous[1] == "sealed" and previous[2]
                                     and status == ("complete", 0, 0))
        self.epoch = uuid.uuid4().hex
        stat = self.directory.stat()
        self.storage = (stat.st_dev, stat.st_ino)
        mutation = counter(previous[3]) if previous else 0
        with self.db:
            self.db.execute("INSERT INTO capture_epochs VALUES (?,?,?,?,?,?,?)",
                (self.epoch, previous[0] if previous else None, status[0], "open", int(healthy), mutation, through))
            self.db.execute("INSERT OR REPLACE INTO capture_current VALUES (1,?)", (self.epoch,))
            self.db.execute("UPDATE capture_status SET state='open' WHERE id=1")
            if self.measure() > self.quota:
                raise OverflowError("capture quota")

    def coverage(self, cut=0, revision=0):
        state, healthy, mutation, through = self.db.execute(
            "SELECT state,healthy,mutation,through FROM capture_epochs WHERE epoch=?", (self.epoch,)).fetchone()
        if state not in ("open", "sealed") or type(healthy) is not int or healthy not in (0, 1):
            raise ValueError("invalid persisted capture epoch")
        return dict(prefix=Prefix(self.source, self.storage, self.epoch, through, mutation,
                                  counter(cut), counter(revision)).value(), healthy=bool(healthy), state=state)

    def _source_changed(self, ordinal, *, mutation=False, lost=False):
        self._classify_source()
        current = self.db.execute("SELECT mutation FROM capture_epochs WHERE epoch=?", (self.epoch,)).fetchone()[0]
        if mutation and current == MAX_COUNTER:
            raise OverflowError("source mutation exhausted")
        self.db.execute("UPDATE capture_epochs SET through=max(through,?),mutation=mutation+?,"
                        "healthy=CASE WHEN ? THEN 0 ELSE healthy END WHERE epoch=?",
                        (counter(ordinal), int(mutation), int(lost), self.epoch))
        if lost:
            self.db.execute("UPDATE capture_status SET state='incomplete' WHERE id=1")

    def boundary(self, name):
        if self.fault == name:
            os._exit(73)
        if self.fault == "slow":
            time.sleep(10)
        if self.fault == "disk_full":
            raise OSError(28, "synthetic full disk")

    @writing
    def _write(self, raw, *, prefix="", admitted=False, exists=None, body=None):
        file = chunk(raw) if body is None else body
        if body is not None and (len(body) > STATE_BYTES + HEADER.size + 4096 or unchunk(body) != raw):
            raise ValueError("preserved chunk does not match its value")
        digest = hashlib.sha256(file).digest()
        name = prefix + digest.hex() + ".chunk"
        path = self.directory / name
        if exists is None:
            self.footprint.spend(1, "chunk existence")
            exists = path.exists()
        if exists:
            self.footprint.spend(1, "authenticate existing chunk")
            with path.open("rb") as stream:
                existing = stream.read(len(file) + 1)
            if existing != file:
                raise ValueError("existing chunk is corrupt")
        if not exists:
            reservation = None
            if prefix.startswith("history-"):
                self.footprint.spend(1, "chunk reservation")
                reservation = self.db.execute("SELECT bytes FROM quota_reservations WHERE name=?", (name,)).fetchone()
            extra = 0 if reservation is not None else len(file)
            if not admitted and not (reservation is not None and self.budget is not None) and self.measure() + extra + RESERVE > self.quota:
                raise OverflowError("capture quota")
            temporary = self.directory / (name + ".tmp")
            self.footprint.spend(6, "temporary write, file sync, rename, directory open, sync and close")
            with self.footprint.owned((name, name + ".tmp"), reservation=None if reservation is None else reservation[0],
                                      known={name: 0}):
                with temporary.open("wb") as stream:
                    view = memoryview(file)
                    while view:
                        written = stream.write(view)
                        if not written:
                            raise OSError("short chunk write")
                        view = view[written:]
                    self.boundary("file")
                    stream.flush()
                    os.fsync(stream.fileno())
                self.boundary("fsync")
                os.replace(temporary, path)
                descriptor = os.open(self.directory, os.O_RDONLY)
                try:
                    os.fsync(descriptor)
                finally:
                    os.close(descriptor)
                self.boundary("rename")
        return digest, name, len(file)

    def measure(self):
        if self.footprint is None:
            return usage(self.directory)
        return self.footprint.charge()

    def maintenance(self):
        if self.budget is not None:
            self.budget.take(3, "metadata pages, cap and physical headroom")
        pages = self.db.execute("PRAGMA page_count").fetchone()[0]
        maximum = self.db.execute("PRAGMA max_page_count").fetchone()[0]
        space = os.statvfs(self.directory)
        if pages > maximum or space.f_bavail * space.f_frsize < RESERVE:
            raise OverflowError("capture metadata headroom")

    @writing
    def commit(self, value, *, receipt=None, delivery_source=None):
        kind = value["kind"]
        self._source_effect = value if kind in ("observation", "retention_gap", "coverage_loss") else None
        if receipt is not None:
            previous = self.db.execute(
                "SELECT digest,event FROM import_receipts WHERE source=? AND key=?",
                receipt[:2]).fetchone()
            if previous:
                return dict(status="ok" if previous[0] == receipt[2] else "conflict",
                            ordinal=previous[1], inserted=False)
        else:
            delivery_source = self.source
        if self.measure() + RESERVE > self.quota:
            self._checkpoint()
            if self.measure() + RESERVE > self.quota:
                return dict(status="full", ordinal=0, inserted=False, changed=False)
        if kind == "status":
            lost, failed = value["admission_loss"], value["writer_loss"]
            previous = self.db.execute(
                "SELECT admission_loss,writer_loss FROM capture_status WHERE id=1").fetchone()
            lost, failed = max(lost, previous[0]), max(failed, previous[1])
            healthy = self.coverage()["healthy"]
            state = "complete" if not lost and not failed and healthy else "incomplete"
            with self.db:
                self.db.execute("UPDATE capture_status SET state=?,"
                                "admission_loss=max(admission_loss,?),writer_loss=max(writer_loss,?) WHERE id=1",
                                (state, counter(lost), counter(failed)))
                self.db.execute("UPDATE capture_epochs SET state=?,healthy=? WHERE epoch=?",
                                ("sealed" if state == "complete" else "open", int(state == "complete"), self.epoch))
                if self.measure() > self.quota:
                    raise OverflowError("capture quota")
            self._checkpoint()
            ordinal = self.db.execute("SELECT coalesce(max(ordinal),0) FROM events").fetchone()[0]
            return dict(status="ok", ordinal=ordinal, inserted=False, completeness=state)
        if kind == "event" and "record" in value["record"]:
            record = value["record"]["record"]
            if "payload" in record:
                payload = record.pop("payload")
                if record.pop("structured", False):
                    payload = json.dumps(decode(payload), sort_keys=True, separators=(",", ":"),
                                         allow_nan=False).encode()
                record["payload_hex"] = payload.hex()
                revision = record["revision"]
                if revision is not None:
                    revision["active_hash"] = revision["active_hash"].hex()
                record["stamp"].update(identity=record["identity"], revision=revision)
        key = digest = segment = acquired = stream = sequence = None
        if kind == "observation":
            observation = Observation.read(value["observation"])
            from rrv2.mapping.projection import validate_definition, calibration
            if value.get("calibration") is not None:
                calibration(value["calibration"], observation.revision)
            validate_definition(observation, value.get("projection_definition"))
            if (receipt is None and value.get("projection_definition") is not None
                    and value["projection_definition"]["algorithm"] == "rrv2-historical-1"):
                raise ValueError("historical projections require an installed bundle")
            key, digest, segment = observation.id.key, observation.content_hash, observation.source_segment
            acquired = (observation.acquired_us if observation.acquired_us is not None
                        else observation.id.sequence).to_bytes(8, "big")
            stream = ("0" if observation.kind == "state" else "1") + observation.id.stream
            sequence = observation.id.sequence.to_bytes(8, "big")
            previous = self.db.execute("SELECT ordinal,digest FROM events WHERE key=?", (key,)).fetchone()
            if previous:
                from .enrichment import merge
                return merge(self, previous, value, receipt, delivery_source)
            if value.get("projection_only"):
                raise ValueError("projection requires a durable source")
        elif kind == 'retention_gap':
            from rrv2.protocol.replay import ReplayGap, decode as replay_decode
            from rrv2.protocol.types import Identity
            gap = replay_decode(value['payload'], Identity(**value['identity']))
            if type(gap) is not ReplayGap:
                raise ValueError('invalid retained gap')
            key = encode(('retention_gap', gap.source.robot, gap.source.boot, gap.serial))
            digest = hashlib.sha256(value['payload']).digest()
            previous = self.db.execute('SELECT ordinal,digest FROM events WHERE key=?', (key,)).fetchone()
            if previous:
                with self.db:
                    if previous[1] == digest:
                        self._receipt(receipt, previous[0])
                return dict(status='ok' if previous[1] == digest else 'conflict',
                            ordinal=previous[0], inserted=False, changed=False)
        elif kind == "coverage_loss":
            marker = value["marker"]
            if (type(marker) is not dict or set(marker) != {"epoch", "serial", "reason"}
                    or identity(marker["epoch"]) != self.epoch or not counter(marker["serial"])
                    or type(marker["reason"]) is not str or not 1 <= len(marker["reason"]) <= 64):
                raise ValueError("invalid coverage loss")
            key = encode(("coverage_loss", self.epoch, marker["serial"]))
            digest = hashlib.sha256(encode(marker)).digest()
            previous = self.db.execute("SELECT ordinal,digest FROM events WHERE key=?", (key,)).fetchone()
            if previous:
                return dict(status="ok" if previous[1] == digest else "conflict",
                            ordinal=previous[0], inserted=False, changed=False)
        elif kind == "checkpoint" or "import_key" in value:
            if kind == "checkpoint":
                if hashlib.sha256(value["state"]).digest() != value["checksum"]:
                    raise ValueError("checkpoint checksum")
                key = encode(("checkpoint", value["robot"], value["watermark"], value["checksum"]))
                digest = value["checksum"]
            else:
                key = value["import_key"]
                content = (value["record"] if kind == "event" else
                           {key: item for key, item in value.items() if key not in ("import_key", "ticket")})
                digest = hashlib.sha256(encode(content, STATE_BYTES, 32768)).digest()
            previous = self.db.execute("SELECT ordinal,digest FROM events WHERE key=?", (key,)).fetchone()
            if previous:
                if previous[1] == digest:
                    with self.db:
                        self._receipt(receipt, previous[0])
                return dict(status="ok" if previous[1] == digest else "conflict",
                            ordinal=previous[0], inserted=False)
        raw = encode(value, STATE_BYTES, 32768)
        if self.measure() + len(raw) + RESERVE > self.quota:
            return dict(status="full", ordinal=0, inserted=False)
        self.boundary("before_file")
        chunk_hash, name, size = self._write(raw)
        try:
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute("INSERT OR IGNORE INTO chunks VALUES (?,?,?)", (chunk_hash, name, size))
            cursor = self.db.execute("INSERT INTO events(kind,key,digest,segment,acquired,stream,sequence,chunk) "
                                    "VALUES (?,?,?,?,?,?,?,?)",
                                    (kind, key, digest, segment, acquired, stream, sequence, chunk_hash))
            ordinal = cursor.lastrowid
            if kind in ("observation", "retention_gap", "coverage_loss"):
                self._source_changed(ordinal, mutation=kind != "observation", lost=kind == "coverage_loss")
            if kind == "observation" and delivery_source is not None:
                self._delivery(key, value["delivery"], delivery_source)
            self._receipt(receipt, ordinal)
            self.boundary("index")
            if kind == "checkpoint":
                self.db.execute("INSERT INTO checkpoints VALUES (?,?,?)",
                                (ordinal, value["robot"], value["watermark"]))
                from rrv2.mapping.values import Submap
                state = decode(value["state"], STATE_BYTES, 32768)
                for item, sealed in enumerate(state["sealed"]):
                    submap = Submap(**sealed)
                    self.db.execute("INSERT OR IGNORE INTO submaps VALUES (?,?,?,?,?,?)",
                        (value["robot"], submap.segment, submap.ordinal, submap.digest, ordinal, item))
                self.boundary("checkpoint")
            if self.measure() > self.quota:
                raise OverflowError("capture quota")
            self.db.commit()
            self.boundary("commit")
            self._checkpoint()
        except BaseException:
            self.db.rollback()
            raise
        self.boundary("receipt")
        return dict(status="ok", ordinal=ordinal, inserted=True, changed=True)

    @writing
    def _checkpoint(self):
        if self.budget is not None:
            self.budget.take(1, "SQLite checkpoint")
        timeout = self.db.execute("PRAGMA busy_timeout").fetchone()[0]
        self.db.execute("PRAGMA busy_timeout=0")
        try:
            self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            self.db.execute(f"PRAGMA busy_timeout={timeout}")

    def _receipt(self, receipt, ordinal):
        self._classify_source()
        if receipt is not None:
            self.db.execute("INSERT INTO import_receipts VALUES (?,?,?,?)", (*receipt, ordinal))

    def _delivery(self, key, delivery, source):
        self._classify_source()
        raw = encode(delivery)
        self.db.execute(
            "INSERT INTO source_evidence VALUES (?,?,1,?,?,0,NULL) ON CONFLICT(source,key) "
            "DO UPDATE SET count=min(count+1,9223372036854775807),"
            "first=CASE WHEN count=0 THEN excluded.first ELSE first END,last=excluded.last",
            (source, key, raw, raw))
        self.db.execute("INSERT INTO deliveries VALUES (?,1,?,?) ON CONFLICT(key) "
                        "DO UPDATE SET count=min(count+1,9223372036854775807),last=excluded.last",
                        (key, raw, raw))

    def _classify_source(self):
        value = getattr(self, "_source_effect", None)
        if value is not None and hasattr(self, "history_effect"):
            self.history_effect(value)
            self._source_effect = None

    @writing
    def import_evidence(self, value):
        from .evidence import validate
        source, key, digest, count, first, last, conflicts, conflict_digest = validate(value)
        observed = self.db.execute("SELECT digest FROM events WHERE key=?", (key,)).fetchone()
        if observed is None or observed[0] != digest and not self.db.execute(
                "SELECT 1 FROM compatible_digests WHERE key=? AND digest=?", (key, digest)).fetchone():
            raise ValueError("evidence observation mismatch")
        previous = self.db.execute(
            "SELECT count,first,last,conflicts,conflict_digest FROM source_evidence WHERE source=? AND key=?",
            (source, key)).fetchone()
        if previous is not None:
            if previous != (count, first, last, conflicts, conflict_digest):
                raise ValueError("conflicting source evidence")
            return
        if self.measure() + RESERVE > self.quota:
            self._checkpoint()
            if self.measure() + RESERVE > self.quota:
                raise OverflowError("capture quota")
        with self.db:
            if hasattr(self, "history_effect"):
                self.history_effect(None)
            self.db.execute(
                "INSERT INTO source_evidence VALUES (?,?,?,?,?,?,?)",
                (source, key, count, first, last, conflicts, conflict_digest))
            if count:
                self.db.execute(
                    "INSERT INTO deliveries VALUES (?,?,?,?) ON CONFLICT(key) DO UPDATE SET "
                    "count=min(count+excluded.count,9223372036854775807),last=excluded.last",
                    (key, count, first, last))
            if conflicts:
                self.db.execute(
                    "INSERT INTO conflicts VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET "
                    "count=min(count+excluded.count,9223372036854775807),digest=excluded.digest",
                    (key, conflicts, conflict_digest))
                self._source_changed(0, mutation=True)
            self.boundary("index")
            if self.measure() > self.quota:
                raise OverflowError("capture quota")
        self.boundary("commit")
        self._checkpoint()

    def close(self):
        if self.ownership.directory_fd is None:
            return
        if self.budget is not None:
            self.budget.require(6 + int(self.db is not None) + self.ownership.close_cost)
        with mutating(self):
            if self.footprint is not None:
                self.footprint.close()
            if self.db is not None:
                if self.budget is not None:
                    self.budget.take(1, "close writer SQLite connection")
                self.db.close()
                self.db = None
        self.ownership.close(self.budget)


class StoreWorker:
    def __init__(self, options):
        options = dict(options)
        from .domains import TrustedNativeBuild, metadata_bytes
        builds = options.pop("native_builds", ())
        if type(builds) is not tuple or len(builds) > 2:
            raise ValueError("native trust inventory bound")
        trusted = tuple(TrustedNativeBuild(**build) for build in builds)
        native_metadata = metadata_bytes(builds) + len(encode(builds))
        self.state_directory = options.pop("state_directory", None)
        self.store = DurableStore(**options)
        self.store.native_builds = trusted
        self.store.native_metadata = native_metadata + metadata_bytes(trusted) if trusted else 0
        self.journal = None
        self.tickets = {}
        self.incomplete = False
        self.failures = 0
        self.shared = None
        self.bundles = None
        self.last_ticket = 0

    def __call__(self, raw):
        from .accounting import Budget
        value = decode(raw, STATE_BYTES, 32768)
        budget = Budget() if value["kind"] in HISTORY_REQUESTS + SHARED_REQUESTS else None
        self.store.budget = budget
        self.store.reclaim = value["kind"] in ("history_collect", "history_cancel", "history_release", "shared_reconcile", "shared_abandon")
        if self.shared is not None:
            self.shared.budget = budget
            self.shared.reclaim = self.store.reclaim
        try:
            return self._call(raw)
        finally:
            if budget is not None:
                budget.receipt()
            self.last_budget = budget
            self.store.budget = None
            self.store.reclaim = False
            if self.shared is not None:
                self.shared.budget = None
                self.shared.reclaim = False

    def _call(self, raw):
        value = decode(raw, STATE_BYTES, 32768)
        derived = value["kind"] in HISTORY_REQUESTS
        marker_required = value.get("coverage_loss") is not None
        marker_committed = False
        marker_excluded = marker_required and value["kind"] in MARKER_EXCLUDED_REQUESTS
        try:
            if marker_excluded:
                raise ValueError("request cannot persist a capture loss marker")
            shared_request = value["kind"] in SHARED_REQUESTS
            external_pin = False
            if value['kind'] == 'shared_pin':
                from .publication import dependency_target
                source, _ = dependency_target(value['publication'], value['slot'])
                external_pin = (source['capture'], source['storage']) != (self.store.source, self.store.storage)
            selected = (self.shared if shared_request and self.shared is not None
                        and hasattr(self.shared, "ownership") else None)
            raw_store = (self.store if not shared_request or marker_required or
                         self.shared is not None and self.shared.initialized and
                         (value["kind"] == "shared_reconcile" or value["kind"] == "shared_pin" and not external_pin) else None)
            with mutating(raw_store, selected):
                ticket = counter(value["ticket"])
                if ticket <= self.last_ticket:
                    raise ValueError("writer request order")
                marker = value.pop("coverage_loss", None)
                if marker is not None and not (value["kind"] == "status" and self.failures):
                    try:
                        marked = self.store.commit(dict(kind="coverage_loss", marker=marker))
                        if marked["status"] != "ok":
                            raise OverflowError("coverage marker refused")
                        marker_committed = True
                    except (OverflowError, OSError, sqlite3.Error, ValueError, TypeError, KeyError):
                        if value["kind"] != "status":
                            raise
                        self.incomplete = True
                        self.failures = min(self.failures + 1, MAX_COUNTER)
                if value["kind"] == "coverage_open":
                    result = dict(status="ok", ordinal=0, inserted=False,
                                  coverage=self.store.coverage(ticket))
                elif value["kind"] == "history_barrier":
                    if (counter(value["cut"]) != self.last_ticket or self.incomplete
                            or not self.store.coverage()["healthy"]):
                        raise ValueError("uncertified source cut")
                    certified = self.store.coverage(value["cut"], value["revision"])
                    result = dict(status="ok", ordinal=certified["prefix"]["through"], inserted=False,
                                  certificate=certified["prefix"])
                elif value['kind'] == 'shared_barrier':
                    from .shared import drain_revision
                    if counter(value['cut']) != self.last_ticket:
                        raise ValueError('shared barrier request order')
                    if self.shared is not None and str(self.shared.directory) != value['directory']:
                        raise ValueError('shared barrier workspace changed')
                    progress = self.shared is not None and drain_revision(self.shared, cancel=True)
                    if (not progress and self.shared is not None and self.shared.publications is not None
                            and self.shared.publications.pin_authority is not None
                            and self.shared.publications.pin_authority.state != 'closed'):
                        self.shared.publications.drain_pin(cancel=True)
                        progress = True
                    result = dict(status='ok', ordinal=0, inserted=False, progress=bool(progress), barrier=value['cut'])
                elif derived:
                    opening_owner = self.bundles is None
                    if self.bundles is None:
                        from .bundles import BundleWriter
                        self.bundles = BundleWriter(self.store)
                    result = (self.bundles._receipt(value.get("job"), progress=True)
                              if opening_owner and value["kind"] not in ("history_cancel", "history_release")
                              else self.bundles.call(value, self.last_ticket))
                elif value["kind"] == "reset_journal":
                    if self.state_directory is None:
                        raise ValueError("missing service state directory")
                    if self.journal is None:
                        from .reset_journal import ResetJournal
                        self.journal = ResetJournal(self.state_directory, self.store.quota)
                    if value["action"] == "put":
                        self.store.boundary("reset_journal")
                    rows = self.journal.call(value)
                    result = dict(status="ok", ordinal=0, inserted=False, rows=rows)
                elif value["kind"] in SHARED_REQUESTS:
                    from .shared import SharedStore, commit_page, commit_revision, drain_revision
                    directory = value["directory"]
                    if self.shared is None:
                        self.shared = SharedStore.opening(directory, self.store.quota, self.store.budget)
                    if str(self.shared.directory) != directory:
                        raise ValueError("one shared workspace per writer")
                    self.shared.reclaim = self.store.reclaim
                    if self.shared.open_step(recovery=value["kind"] == "shared_revision"):
                        result = dict(status="ok" if value["kind"] == "shared_reconcile" else "full",
                                      ordinal=0, inserted=False, progress=True)
                    elif value["kind"] in ('shared_reconcile', 'shared_abandon', 'shared_pin') and drain_revision(self.shared, cancel=True):
                        result = dict(status='ok', ordinal=0, inserted=False, progress=True)
                    elif (value['kind'] != 'shared_pin' and self.shared.publications is not None
                          and self.shared.publications.pin_authority is not None
                          and self.shared.publications.pin_authority.state != 'closed'):
                        self.shared.publications.drain_pin(cancel=True)
                        result = self.shared.publications.receipt(progress=True)
                    elif value["kind"] in ("shared_budget", "shared_prepare") and self.shared.footprint.refresh():
                        result = dict(status="ok", ordinal=0, inserted=False, progress=True)
                    elif value["kind"] == "shared_budget":
                        result = self.shared.reserve_scratch(value["scratch_bytes"])
                    elif value["kind"] == "shared_revision":
                        result = commit_revision(self.shared, value["revision"], publication=value.get("publication"),
                                                 prefixes=value.get("prefixes", ()), source_store=self.store,
                                                 workspace=value.get("workspace"), deadline=value.get("deadline"))
                    elif value["kind"] == "shared_membership":
                        result = commit_page(self.shared, value["members"])
                    else:
                        opening_owner = self.shared.publications is None
                        owner = self.shared.publication_owner()
                        if opening_owner:
                            result = owner.receipt(progress=True)
                        elif value["kind"] == "shared_prepare":
                            result = owner.prepare(value)
                        elif value["kind"] == "shared_abandon":
                            result = owner.abandon(value["attempt"])
                        else:
                            if external_pin:
                                result = owner.pin(value, None, source_store=self.store)
                            elif self.bundles is None:
                                from .bundles import BundleWriter
                                self.bundles = BundleWriter(self.store)
                                result = owner.receipt(progress=True)
                            else:
                                result = (owner.pin(value, self.bundles) if value["kind"] == "shared_pin"
                                          else owner.reconcile(self.bundles))
                else:
                    if value["kind"] == "status":
                        value["writer_loss"] = self.failures
                    if value["kind"] == "checkpoint" and "source_ticket" in value:
                        source = self.tickets.get(value["source_ticket"])
                        if self.incomplete or source is None:
                            raise ValueError("checkpoint source is not durable")
                        state = decode(value["state"], STATE_BYTES, 32768)
                        state["watermark"] = source
                        value["state"] = encode(state, STATE_BYTES, 32768)
                        value["checksum"] = hashlib.sha256(value["state"]).digest()
                        value["watermark"] = source
                    result = self.store.commit(value)
        except OverflowError:
            result = dict(status="full", ordinal=0, inserted=False)
        except sqlite3.OperationalError as error:
            result = dict(status="full" if "full" in str(error) else "failed", ordinal=0, inserted=False)
        except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
            result = dict(status="failed", ordinal=0, inserted=False)
        if (not marker_excluded and value["kind"] == "shared_revision" and self.shared is not None
                and self.shared.revision_cursor is not None
                and self.shared.revision_cursor["phase"] in ("committed", "repair", "recovery_membership")
                and result["status"] != "ok"):
            from .shared import _revision_receipt
            result = dict(_revision_receipt(self.shared.revision_cursor, progress=True),
                          recovery_error=result["status"])
        result["journal"] = value["kind"] == "reset_journal"
        result["shared"] = value["kind"] in SHARED_REQUESTS
        if result["status"] == "ok":
            if not result.get("shared", False) and not result["journal"]:
                self.tickets[value["ticket"]] = result["ordinal"]
            while len(self.tickets) > 256:
                del self.tickets[next(iter(self.tickets))]
        elif (marker_required and not marker_committed or not derived and not result["shared"]
                and not result["journal"] and value["kind"] != "history_barrier"):
            self.incomplete = True
            self.failures = min(self.failures + 1, MAX_COUNTER)
        self.last_ticket = value["ticket"]
        result["coverage"] = self.store.coverage(self.last_ticket)
        if self.incomplete:
            result["coverage"]["healthy"] = False
        return encode(dict(ticket=value["ticket"], **result), 1024*1024, 32768)


class HistoryReader:
    def __init__(self, directory, *, prefix=None, membership_only=False):
        self.directory = Path(directory)
        self.db = sqlite3.connect(f"file:{self.directory / 'capture.sqlite'}?mode=ro", uri=True)
        try:
            self.db.execute("BEGIN")
            if membership_only:
                return
            self._snapshot(prefix)
        except Exception:
            self.db.close()
            raise

    def _snapshot(self, prefix):
        self.watermark = self.db.execute("SELECT coalesce(max(ordinal),0) FROM events").fetchone()[0]
        self.source_watermark = self.db.execute("SELECT coalesce(max(ordinal),0) FROM events "
            "WHERE kind IN ('observation','retention_gap','coverage_loss')").fetchone()[0]
        self.prefix = None if prefix is None else Prefix.read(prefix)
        if self.prefix is not None:
            source = self.db.execute("SELECT source FROM capture_identity WHERE id=1").fetchone()[0]
            epoch, healthy, mutation, through = self.db.execute(
                "SELECT e.epoch,e.healthy,e.mutation,e.through FROM capture_epochs e "
                "JOIN capture_current c ON c.epoch=e.epoch").fetchone()
            stat = self.directory.stat()
            if (healthy != 1 or (source, (stat.st_dev, stat.st_ino), epoch, mutation) !=
                    (self.prefix.source, self.prefix.storage, self.prefix.epoch, self.prefix.mutation)
                    or not self.prefix.through <= through == self.source_watermark):
                raise ValueError("source prefix no longer matches snapshot")
            self.watermark = self.source_watermark = self.prefix.through
        self.losses = []
        self.loss_count = 0
        state, admitted, failed = self.db.execute(
            "SELECT state,admission_loss,writer_loss FROM capture_status WHERE id=1").fetchone()
        self.completeness = dict(state=state, admission_loss=admitted, writer_loss=failed)

    def _loss(self, ordinal, reason):
        self.loss_count += 1
        if len(self.losses) < 128:
            self.losses.append((ordinal, reason))

    def _read(self, digest, name, size):
        if type(size) is not int or not HEADER.size <= size <= STATE_BYTES + HEADER.size + 4096:
            raise ValueError("invalid chunk size")
        if type(name) is not str:
            raise ValueError("invalid chunk path")
        path = self.directory / name
        try:
            with path.open("rb") as stream:
                raw = stream.read(size + 1)
        except OSError as error:
            raise PayloadUnavailable(str(error)) from error
        if len(raw) != size or hashlib.sha256(raw).digest() != digest:
            raise PayloadUnavailable("corrupt chunk file")
        try:
            value = decode(unchunk(raw), STATE_BYTES, 32768)
        except zlib.error as error:
            raise PayloadUnavailable("corrupt compressed chunk") from error
        if type(value) is not dict:
            raise ValueError("invalid chunk value")
        return value

    def events(self, *, after=0, through=None, canonical=False, robot=None):
        through = self.watermark if through is None else min(through, self.watermark)
        order = "e.segment,e.acquired,e.stream,e.sequence,e.ordinal" if canonical else "e.ordinal"
        query = ("SELECT e.ordinal,c.hash,c.path,c.bytes FROM events e JOIN chunks c ON c.hash=e.chunk "
                 "WHERE e.ordinal>? AND e.ordinal<=? " + ("AND e.kind='observation' " if canonical else "")
                 + "ORDER BY " + order)
        for ordinal, digest, path, size in self.db.execute(query, (after, through)):
            try:
                value = self._read(digest, path, size)
            except (OSError, ValueError, zlib.error):
                self._loss(ordinal, "missing_or_corrupt_chunk")
                continue
            if robot is None or value.get("observation", {}).get("id", {}).get("robot") == robot:
                yield ordinal, value

    def checkpoint(self, robot):
        rows = self.db.execute(
            "SELECT p.watermark,c.hash,c.path,c.bytes FROM checkpoints p "
            "JOIN events e ON e.ordinal=p.ordinal JOIN chunks c ON c.hash=e.chunk "
            "WHERE p.robot=? ORDER BY p.ordinal DESC", (str(robot),))
        for watermark, digest, path, size in rows:
            try:
                value = self._read(digest, path, size)
                if hashlib.sha256(value["state"]).digest() != value["checksum"]:
                    raise ValueError("checkpoint checksum")
                from rrv2.mapping.submaps import Submaps
                restored = Submaps.restore(value["state"])
                if value["watermark"] != watermark or restored.watermark != watermark or str(value["robot"]) != str(robot):
                    raise ValueError("checkpoint index identity")
                if restored.historical is not None:
                    continue
                return watermark, value["state"]
            except (OSError, ValueError, TypeError, KeyError, zlib.error):
                self._loss(watermark, "invalid_checkpoint")
        return 0, None

    def observation_page(self, *, after, through, limit=128):
        if (type(after) is not int or type(through) is not int or after < 0 or through < after
                or type(limit) is not int or not 1 <= limit <= 128):
            raise ValueError("invalid observation page")
        rows = self.db.execute(
            "SELECT e.ordinal,c.hash,c.path,c.bytes,coalesce(f.count,0) FROM events e "
            "JOIN chunks c ON c.hash=e.chunk LEFT JOIN conflicts f ON f.key=e.key "
            "WHERE e.kind='observation' AND e.ordinal>? AND e.ordinal<=? ORDER BY e.ordinal LIMIT ?",
            (after, min(through, self.watermark), limit))
        result, used, cursor = [], 0, after
        for ordinal, digest, path, size, conflicts in rows:
            value = self._read(digest, path, size)
            charge = len(encode(value, STATE_BYTES, 32768))
            if charge > 1024 * 1024:
                raise OverflowError("observation page record full")
            if result and used + charge > 1024 * 1024:
                break
            used += charge
            cursor = ordinal
            result.append((ordinal, value, conflicts))
        return cursor, tuple(result)

    def submaps(self, robot, *, after=0, limit=32):
        from rrv2.mapping.values import Submap
        if type(limit) is not int or not 1 <= limit <= 128 or type(after) is not int or after < 0:
            raise ValueError("invalid submap page")
        rows = self.db.execute(
            "SELECT s.rowid,s.digest,s.item,c.hash,c.path,c.bytes FROM submaps s "
            "JOIN events e ON e.ordinal=s.checkpoint JOIN chunks c ON c.hash=e.chunk "
            "WHERE s.robot=? AND s.rowid>? AND e.ordinal<=? ORDER BY s.rowid LIMIT ?",
            (str(robot), after, self.watermark, limit))
        result, used, next_cursor = [], 0, after
        for cursor, digest, item, chunk_hash, path, size in rows:
            try:
                value = self._read(chunk_hash, path, size)
                state = decode(value["state"], STATE_BYTES, 32768)
                if state.get("historical") is not None:
                    next_cursor = cursor
                    continue
                submap = Submap(**state["sealed"][item])
                if submap.digest != digest:
                    raise ValueError("invalid submap digest")
                size = len(submap.grid) + len(submap.observed)
                if used + size > STATE_BYTES:
                    break
                used += size
                result.append(submap)
                next_cursor = cursor
            except (OSError, ValueError, zlib.error):
                self._loss(cursor, "missing_or_corrupt_submap")
                next_cursor = cursor
        return next_cursor, tuple(result)

    def export_jsonl(self, destination, *, source=None):
        from .interchange import export_jsonl
        export_jsonl(self, destination, source=source)

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def _json_value(value):
    if type(value) is bytes:
        return {"bytes_hex": value.hex()}
    if type(value) is dict:
        return {key: _json_value(child) for key, child in value.items()}
    if type(value) is tuple:
        return [_json_value(child) for child in value]
    return value
