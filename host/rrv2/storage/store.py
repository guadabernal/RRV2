"""Single-writer chunk transactions and bounded offline history reads."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import struct
import time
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
                total += entry.stat(follow_symlinks=False).st_size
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
            PRAGMA user_version=1;
        """)
        self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.db.execute(f"PRAGMA max_page_count={max(1, (quota - RESERVE) // 4096)}")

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

    def commit(self, value):
        kind = value["kind"]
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
                    self.db.execute("INSERT INTO conflicts VALUES (?,1,?) ON CONFLICT(key) "
                                    "DO UPDATE SET count=min(count+1,9223372036854775807),digest=excluded.digest",
                                    (key, digest))
                    self.db.commit()
                    return dict(status="conflict", ordinal=previous[0], inserted=False)
                self._delivery(key, value["delivery"])
                self.db.commit()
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
                digest = hashlib.sha256(encode(value["record"])).digest()
            previous = self.db.execute("SELECT ordinal,digest FROM events WHERE key=?", (key,)).fetchone()
            if previous:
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
            if kind == "observation":
                self._delivery(key, value["delivery"])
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

    def _delivery(self, key, delivery):
        raw = encode(delivery)
        self.db.execute("INSERT INTO deliveries VALUES (?,1,?,?) ON CONFLICT(key) "
                        "DO UPDATE SET count=min(count+1,9223372036854775807),last=excluded.last",
                        (key, raw, raw))

    def close(self):
        self.db.close()


class StoreWorker:
    def __init__(self, options):
        self.store = DurableStore(**options)
        self.tickets = {}
        self.incomplete = False
        self.failures = 0

    def __call__(self, raw):
        value = decode(raw, STATE_BYTES, 32768)
        try:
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
        except (OSError, sqlite3.Error, ValueError):
            result = dict(status="failed", ordinal=0, inserted=False)
        if result["status"] == "ok":
            self.tickets[value["ticket"]] = result["ordinal"]
            while len(self.tickets) > 256:
                del self.tickets[next(iter(self.tickets))]
        else:
            self.incomplete = True
            self.failures += 1
        return encode(dict(ticket=value["ticket"], **result))


class HistoryReader:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.db = sqlite3.connect(f"file:{self.directory / 'capture.sqlite'}?mode=ro", uri=True)
        self.db.execute("BEGIN")
        self.watermark = self.db.execute("SELECT coalesce(max(ordinal),0) FROM events").fetchone()[0]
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
        if size > STATE_BYTES + HEADER.size + 4096:
            raise ValueError("oversize chunk")
        path = self.directory / name
        with path.open("rb") as stream:
            raw = stream.read(size + 1)
        if len(raw) != size or hashlib.sha256(raw).digest() != digest:
            raise ValueError("corrupt chunk file")
        return decode(unchunk(raw), STATE_BYTES, 32768)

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
        with Path(destination).open("x", encoding="utf8") as output:
            for ordinal, value in self.events():
                if value["kind"] == "event":
                    row = _json_value(value["record"])
                else:
                    row = _json_value(dict(ordinal=ordinal, **value))
                output.write(json.dumps(row, allow_nan=False, separators=(",", ":")) + "\n")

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
