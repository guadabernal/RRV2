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

HEADER = struct.Struct(">8sBII32s")
MAGIC = b"RRV2CHK1"
RESERVE = 262144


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
        raise ValueError("corrupt chunk")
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
    def __init__(self, directory, quota=1024**3, *, fault=None):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.quota, self.fault = quota, fault
        if type(quota) is not int or quota < 2 * RESERVE:
            raise ValueError("capture quota must be at least 512 KiB")
        self.db = sqlite3.connect(self.directory / "capture.sqlite")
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
            UPDATE capture_status SET state='open' WHERE id=1;
            PRAGMA user_version=2;
        """)
        self.db.execute(f"PRAGMA max_page_count={max(1, (quota - RESERVE) // 4096)}")
        identity = self.db.execute("SELECT source FROM capture_identity").fetchone()
        self.source = identity[0] if identity else uuid.uuid4().hex
        if identity is None:
            with self.db:
                self.db.execute("INSERT INTO capture_identity VALUES (1,?)", (self.source,))
                self.db.execute(
                    "INSERT INTO source_evidence SELECT ?,d.key,d.count,d.first,d.last,"
                    "coalesce(c.count,0),c.digest FROM deliveries d LEFT JOIN conflicts c ON c.key=d.key",
                    (self.source,))
                if usage(self.directory) > self.quota:
                    raise OverflowError("capture quota")
        self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def boundary(self, name):
        if self.fault == name:
            os._exit(73)
        if self.fault == "slow":
            time.sleep(10)
        if self.fault == "disk_full":
            raise OSError(28, "synthetic full disk")

    def _write(self, raw):
        file = chunk(raw)
        digest = hashlib.sha256(file).digest()
        name = digest.hex() + ".chunk"
        path = self.directory / name
        if path.exists():
            with path.open("rb") as stream:
                existing = stream.read(len(file) + 1)
            if existing != file:
                raise ValueError("existing chunk is corrupt")
        if not path.exists():
            if usage(self.directory) + len(file) + RESERVE > self.quota:
                raise OverflowError("capture quota")
            temporary = self.directory / (name + ".tmp")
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

    def commit(self, value, *, receipt=None, delivery_source=None):
        kind = value["kind"]
        if receipt is not None:
            previous = self.db.execute(
                "SELECT digest,event FROM import_receipts WHERE source=? AND key=?",
                receipt[:2]).fetchone()
            if previous:
                return dict(status="ok" if previous[0] == receipt[2] else "conflict",
                            ordinal=previous[1], inserted=False)
        else:
            delivery_source = self.source
        if kind == "status":
            lost, failed = value["admission_loss"], value["writer_loss"]
            previous = self.db.execute(
                "SELECT admission_loss,writer_loss FROM capture_status WHERE id=1").fetchone()
            lost, failed = max(lost, previous[0]), max(failed, previous[1])
            state = "complete" if not lost and not failed else "incomplete"
            self.db.execute("UPDATE capture_status SET state=?,"
                            "admission_loss=max(admission_loss,?),writer_loss=max(writer_loss,?) WHERE id=1",
                            (state, min(lost, 2**63 - 1), min(failed, 2**63 - 1)))
            self.db.commit()
            self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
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
            key, digest, segment = observation.id.key, observation.content_hash, observation.segment
            acquired = (observation.acquired_us if observation.acquired_us is not None
                        else observation.id.sequence).to_bytes(8, "big")
            stream = ("0" if observation.kind == "state" else "1") + observation.id.stream
            sequence = observation.id.sequence.to_bytes(8, "big")
            previous = self.db.execute("SELECT ordinal,digest FROM events WHERE key=?", (key,)).fetchone()
            if previous:
                if previous[1] != digest:
                    if receipt is None:
                        with self.db:
                            self.db.execute("INSERT INTO conflicts VALUES (?,1,?) ON CONFLICT(key) "
                                            "DO UPDATE SET count=min(count+1,9223372036854775807),digest=excluded.digest",
                                            (key, digest))
                            self.db.execute(
                                "INSERT INTO source_evidence VALUES (?,?,0,?,?,1,?) ON CONFLICT(source,key) "
                                "DO UPDATE SET conflicts=min(conflicts+1,9223372036854775807),"
                                "conflict_digest=excluded.conflict_digest",
                                (self.source, key, encode(None), encode(None), digest))
                    return dict(status="conflict", ordinal=previous[0], inserted=False)
                with self.db:
                    if delivery_source is not None:
                        self._delivery(key, value["delivery"], delivery_source)
                    self._receipt(receipt, previous[0])
                    self.boundary("index")
                self.boundary("commit")
                self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                return dict(status="ok", ordinal=previous[0], inserted=False)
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
        if usage(self.directory) + len(raw) + RESERVE > self.quota:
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
            if usage(self.directory) > self.quota:
                raise OverflowError("capture quota")
            self.db.commit()
            self.boundary("commit")
            self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except BaseException:
            self.db.rollback()
            raise
        self.boundary("receipt")
        return dict(status="ok", ordinal=ordinal, inserted=True)

    def _receipt(self, receipt, ordinal):
        if receipt is not None:
            self.db.execute("INSERT INTO import_receipts VALUES (?,?,?,?)", (*receipt, ordinal))

    def _delivery(self, key, delivery, source):
        raw = encode(delivery)
        self.db.execute(
            "INSERT INTO source_evidence VALUES (?,?,1,?,?,0,NULL) ON CONFLICT(source,key) "
            "DO UPDATE SET count=min(count+1,9223372036854775807),"
            "first=CASE WHEN count=0 THEN excluded.first ELSE first END,last=excluded.last",
            (source, key, raw, raw))
        self.db.execute("INSERT INTO deliveries VALUES (?,1,?,?) ON CONFLICT(key) "
                        "DO UPDATE SET count=min(count+1,9223372036854775807),last=excluded.last",
                        (key, raw, raw))

    def import_evidence(self, value):
        from .evidence import validate
        source, key, digest, count, first, last, conflicts, conflict_digest = validate(value)
        observed = self.db.execute("SELECT digest FROM events WHERE key=?", (key,)).fetchone()
        if observed is None or observed[0] != digest:
            raise ValueError("evidence observation mismatch")
        previous = self.db.execute(
            "SELECT count,first,last,conflicts,conflict_digest FROM source_evidence WHERE source=? AND key=?",
            (source, key)).fetchone()
        if previous is not None:
            if previous != (count, first, last, conflicts, conflict_digest):
                raise ValueError("conflicting source evidence")
            return
        with self.db:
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
            self.boundary("index")
            if usage(self.directory) > self.quota:
                raise OverflowError("capture quota")
        self.boundary("commit")
        self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def close(self):
        self.db.close()


class StoreWorker:
    def __init__(self, options):
        options = dict(options)
        self.state_directory = options.pop("state_directory", None)
        self.store = DurableStore(**options)
        self.journal = None
        self.tickets = {}
        self.incomplete = False
        self.failures = 0
        self.shared = None

    def __call__(self, raw):
        value = decode(raw, STATE_BYTES, 32768)
        try:
            if value["kind"] == "reset_journal":
                if self.state_directory is None:
                    raise ValueError("missing service state directory")
                if self.journal is None:
                    from .reset_journal import ResetJournal
                    self.journal = ResetJournal(self.state_directory, self.store.quota)
                if value["action"] == "put":
                    self.store.boundary("reset_journal")
                rows = self.journal.call(value)
                return encode(dict(ticket=value["ticket"], status="ok", journal=True, rows=rows), 1024*1024, 32768)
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
            if value["kind"] in ("shared_revision", "shared_membership", "shared_budget"):
                from .shared import SharedStore, commit_page, commit_revision
                directory = value["directory"]
                if self.shared is None:
                    self.shared = SharedStore(directory, self.store.quota)
                if str(self.shared.directory) != directory:
                    raise ValueError("one shared workspace per writer")
                if value["kind"] == "shared_budget":
                    result = self.shared.reserve_scratch(value["scratch_bytes"])
                elif value["kind"] == "shared_revision":
                    result = commit_revision(self.shared, value["revision"])
                else:
                    result = commit_page(self.shared, value["members"])
            else:
                result = self.store.commit(value)
        except OverflowError:
            result = dict(status="full", ordinal=0, inserted=False)
        except sqlite3.OperationalError as error:
            result = dict(status="full" if "full" in str(error) else "failed", ordinal=0, inserted=False)
        except (OSError, sqlite3.Error, ValueError):
            result = dict(status="failed", ordinal=0, inserted=False)
        result["journal"] = value["kind"] == "reset_journal"
        result["shared"] = value["kind"] in ("shared_revision", "shared_membership", "shared_budget")
        if result["status"] == "ok":
            if not result.get("shared", False) and not result["journal"]:
                self.tickets[value["ticket"]] = result["ordinal"]
            while len(self.tickets) > 256:
                del self.tickets[next(iter(self.tickets))]
        elif not result["shared"] and not result["journal"]:
            self.incomplete = True
            self.failures += 1
        return encode(dict(ticket=value["ticket"], **result))


class HistoryReader:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.db = sqlite3.connect(f"file:{self.directory / 'capture.sqlite'}?mode=ro", uri=True)
        try:
            self.db.execute("BEGIN")
            self.watermark = self.db.execute("SELECT coalesce(max(ordinal),0) FROM events").fetchone()[0]
            self.losses = []
            self.loss_count = 0
            state, admitted, failed = self.db.execute(
                "SELECT state,admission_loss,writer_loss FROM capture_status WHERE id=1").fetchone()
            self.completeness = dict(state=state, admission_loss=admitted, writer_loss=failed)
        except Exception:
            self.db.close()
            raise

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
        with path.open("rb") as stream:
            raw = stream.read(size + 1)
        if len(raw) != size or hashlib.sha256(raw).digest() != digest:
            raise ValueError("corrupt chunk file")
        try:
            value = decode(unchunk(raw), STATE_BYTES, 32768)
        except zlib.error as error:
            raise ValueError("corrupt compressed chunk") from error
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
                Submaps.restore(value["state"])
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

    def export_jsonl(self, destination):
        from .interchange import export_jsonl
        export_jsonl(self, destination)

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
