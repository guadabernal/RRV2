from contextlib import contextmanager
from dataclasses import dataclass
import base64
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import zlib

from rrv2.mapping.values import Delivery, Observation, STATE_BYTES
from .bundles import (BundleReader, BundleRef, BundleWriter, DESCRIPTORS, DESCRIPTOR_BYTES,
                      InventoryLock, PAGE_BYTES, PAGES, ROOTS, SourceCut, checked_checkpoint,
                      checked_page, checked_projection, descriptor, file_name, lock_name)
from .codec import decode, encode
from .coverage import SOURCE_KINDS, counter, identity
from .ownership import SourceOwnership

FORMAT = "rrv2-capture-3"
ROW_BYTES = 2 * STATE_BYTES + 1024


def line(value):
    return (json.dumps(value, allow_nan=False, separators=(",", ":")) + "\n").encode()


@dataclass(frozen=True, slots=True)
class Seal:
    cut: SourceCut
    watermark: int

    def __post_init__(self):
        if type(self.cut) is not SourceCut or counter(self.watermark) < self.cut.through:
            raise ValueError("invalid portable seal")

    def value(self):
        return dict(cut=self.cut.value(), watermark=self.watermark)

    @classmethod
    def read(cls, value):
        if type(value) is not dict or set(value) != {"cut", "watermark"}:
            raise ValueError("invalid portable seal")
        return cls(SourceCut.read(value["cut"]), value["watermark"])


def installed(db, reference, local_cut, *, watermark=None):
    try:
        row = db.execute(
            "SELECT s.seal,s.state,s.destination,s.mutation,s.through,s.digest,s.mapping,s.inventory "
            "FROM portable_sources s JOIN portable_bundles b ON b.source=s.source "
            "WHERE b.digest=? AND s.source=?", (reference.digest, reference.source_cut.source)).fetchone()
    except sqlite3.OperationalError as error:
        if "no such table" not in str(error):
            raise
        row = None
    return installation(row, reference, local_cut, watermark=watermark)


def installation(row, reference, local_cut, *, watermark=None):
    if row is None or row[0] is None:
        raise ValueError("historical bundle lacks a portable installation")
    seal = Seal.read(decode(row[0]))
    if (row[1] != "sealed" or (row[2], row[3], row[4]) !=
            (local_cut.source, local_cut.mutation, local_cut.through)
            or any(type(value) is not bytes or len(value) != 32 for value in row[5:])
            or (seal.cut.source, seal.cut.epoch, seal.cut.mutation) !=
               (reference.source_cut.source, reference.source_cut.epoch, reference.source_cut.mutation)
            or reference.source_cut.through > seal.cut.through
            or watermark is not None and row[4] > watermark):
        raise ValueError("portable installation changed or is incomplete")
    return row[4]


def original_row(history, source, key, through):
    from .bundles import physical_row
    row = history.db.execute(
        "SELECT ordinal,local,raw FROM portable_records WHERE source=? AND physical=? AND ordinal<=?",
        (source, key, through)).fetchone()
    if row is None:
        raise ValueError("missing original portable ordinal")
    value = decode(row[2], STATE_BYTES, 32768)
    receipt = history.db.execute("SELECT digest,event FROM import_receipts WHERE source=? AND key=?",
        (source, encode(("event", row[0])))).fetchone()
    if receipt != (hashlib.sha256(row[2]).digest(), row[1]):
        raise ValueError("portable original record receipt mismatch")
    original = Observation.read(value["observation"])
    local, observation, _ = physical_row(history, key, 2**63 - 1)
    if (local != row[1] or original.id.key != key or original.content_hash != observation.content_hash):
        raise ValueError("portable physical mapping changed")
    return row[0], original, value


def _local_seal(history):
    row = history.db.execute(
        "SELECT i.source,e.epoch,e.through,e.mutation,e.state,e.healthy,s.state,s.admission_loss,s.writer_loss "
        "FROM capture_identity i JOIN capture_current c ON c.id=i.id "
        "JOIN capture_epochs e ON e.epoch=c.epoch JOIN capture_status s ON s.id=i.id").fetchone()
    if row is None or row[4:] != ("sealed", 1, "complete", 0, 0):
        raise ValueError("portable export requires a clean durable seal")
    history._snapshot(None)
    if row[2] != history.source_watermark:
        raise ValueError("portable source prefix changed")
    return Seal(SourceCut(*row[:4]), history.watermark)


@contextmanager
def snapshot(db):
    db.execute("BEGIN")
    try:
        yield
    finally:
        db.rollback()


def file_bytes(reader, kind, expected):
    from .store import HEADER
    limit = PAGE_BYTES if kind == "page" else DESCRIPTOR_BYTES if kind == "descriptor" else STATE_BYTES
    with snapshot(reader.history.db):
        row = reader.history.db.execute("SELECT bytes FROM historical_files "
            "WHERE hash=? AND kind=? AND state='ready'", (expected, kind)).fetchone()
    if row is None or type(row[0]) is not int or not HEADER.size <= row[0] <= limit + HEADER.size + 4096:
        raise ValueError("invalid portable chunk size")
    with (reader.directory / file_name(kind, expected)).open("rb") as stream:
        raw = stream.read(row[0] + 1)
    if len(raw) != row[0] or hashlib.sha256(raw).digest() != expected:
        raise ValueError("portable chunk hash mismatch")
    return base64.b64encode(raw).decode("ascii")


def export_jsonl(history, destination, source=None):
    history.db.rollback()
    owner = SourceOwnership(history.directory)
    try:
        owner.acquire_shared()
        with snapshot(history.db):
            local = _local_seal(history)
            origins = {SourceCut.read(decode(row[0])).source for row in history.db.execute(
                "SELECT cut FROM historical_bundles WHERE state='installed' LIMIT ?", (DESCRIPTORS + 1,))}
            if source is None:
                if len(origins) != 1:
                    raise ValueError("portable export requires an explicit source for multiple origins")
                source = next(iter(origins))
            identity(source)
            if source not in origins:
                raise ValueError("portable export source has no installed bundles")
            imported = source != local.cut.source
            if imported:
                saved = history.db.execute("SELECT seal,digest FROM portable_sources WHERE source=?", (source,)).fetchone()
                if saved is None:
                    raise ValueError("portable source seal is missing")
                seal = Seal.read(decode(saved[0]))
            else:
                seal = local
        digest = hashlib.sha256()
        count = bundles = 0
        with Path(destination).open("xb") as output:
            def emit(value):
                nonlocal count
                raw = line(value)
                if len(raw) > ROW_BYTES:
                    raise ValueError("oversize portable row")
                output.write(raw)
                digest.update(raw)
                count += 1

            emit(dict(format=FORMAT, source=source, seal_hex=encode(seal.value()).hex()))
            count = 0
            after = 0
            while True:
                with snapshot(history.db):
                    if imported:
                        row = history.db.execute("SELECT ordinal,raw FROM portable_records WHERE source=? "
                            "AND ordinal>? ORDER BY ordinal LIMIT 1", (source, after)).fetchone()
                        event = None if row is None else (row[0], decode(row[1], STATE_BYTES, 32768), row[1])
                    else:
                        row = history.db.execute("SELECT e.ordinal,c.hash,c.path,c.bytes FROM events e "
                            "JOIN chunks c ON c.hash=e.chunk WHERE e.ordinal>? AND e.ordinal<=? "
                            "ORDER BY e.ordinal LIMIT 1", (after, seal.watermark)).fetchone()
                        value = None if row is None else history._read(*row[1:])
                        event = None if row is None else (row[0], value, encode(value, STATE_BYTES, 32768))
                if event is None:
                    if after != seal.watermark:
                        raise ValueError("incomplete original portable prefix")
                    break
                ordinal, value, raw = event
                if ordinal != after + 1:
                    raise ValueError("incomplete original portable prefix")
                after = ordinal
                emit(dict(ordinal=str(after), value_hex=raw.hex()))
                if value["kind"] == "observation":
                    observation = Observation.read(value["observation"])
                    origin = ""
                    while True:
                        with snapshot(history.db):
                            if imported:
                                evidence = history.db.execute("SELECT origin,raw FROM portable_evidence "
                                    "WHERE source=? AND ordinal=? AND origin>? ORDER BY origin LIMIT 1",
                                    (source, after, origin)).fetchone()
                            else:
                                evidence = history.db.execute("SELECT source,count,first,last,conflicts,conflict_digest "
                                    "FROM source_evidence WHERE key=? AND source>? ORDER BY source LIMIT 1",
                                    (observation.id.key, origin)).fetchone()
                                if evidence is not None:
                                    scope, deliveries, first, last, conflicts, conflict_digest = evidence
                                    evidence = scope, encode(dict(source=scope, key=observation.id.key,
                                        digest=observation.content_hash, count=deliveries, first=decode(first),
                                        last=decode(last), conflicts=conflicts, conflict_digest=conflict_digest))
                        if evidence is None:
                            break
                        origin, raw = evidence
                        emit(dict(evidence_hex=raw.hex()))
            cursor = b""
            while True:
                with snapshot(history.db):
                    row = history.db.execute("SELECT digest,cut,robot FROM historical_bundles "
                        "WHERE state='installed' AND digest>? ORDER BY digest LIMIT 1", (cursor,)).fetchone()
                if row is None:
                    break
                cursor, cut, robot = row
                cut = SourceCut.read(decode(cut))
                if cut.source != source:
                    continue
                reference = BundleRef(cursor, int.from_bytes(robot, "big"), cut)
                with BundleReader(history.directory, reference) as reader:
                    emit(dict(bundle=cursor.hex(), kind="descriptor",
                              chunk_base64=file_bytes(reader, "descriptor", cursor)))
                    for slot in range(len(reader.value["pages"])):
                        reader.page(slot)
                        emit(dict(bundle=cursor.hex(), kind="page", slot=slot,
                                  chunk_base64=file_bytes(reader, "page", reader.value["pages"][slot])))
                    reader.checkpoint()
                    emit(dict(bundle=cursor.hex(), kind="checkpoint",
                              chunk_base64=file_bytes(reader, "checkpoint", reader.value["checkpoint"])))
                bundles += 1
            if not bundles:
                raise ValueError("portable export has no installed bundle")
            emit(dict(seal_hex=encode(seal.value()).hex(), bundles=bundles))
            if imported and digest.digest() != saved[1]:
                raise ValueError("portable original stream changed")
            output.write(line(dict(end=FORMAT, count=count, sha256=digest.hexdigest())))
            output.flush()
            os.fsync(output.fileno())
        owner.validate()
    finally:
        owner.close()


class Importer:
    def __init__(self, store, header):
        self.store, self.db = store, store.db
        self.seal = Seal.read(decode(bytes.fromhex(header["seal_hex"])))
        self.source = identity(header["source"])
        if self.source != self.seal.cut.source or self.source == store.source:
            raise ValueError("portable source cannot replace destination identity")
        self.writer = BundleWriter(store)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS portable_sources (
                source TEXT PRIMARY KEY,seal BLOB NOT NULL,state TEXT NOT NULL,destination TEXT NOT NULL,
                mutation INTEGER,through INTEGER,digest BLOB,mapping BLOB,inventory BLOB);
            CREATE TABLE IF NOT EXISTS portable_records (
                source TEXT NOT NULL,ordinal INTEGER NOT NULL,local INTEGER NOT NULL,physical BLOB,raw BLOB NOT NULL,
                PRIMARY KEY(source,ordinal),UNIQUE(source,physical));
            CREATE TABLE IF NOT EXISTS portable_evidence (
                source TEXT NOT NULL,ordinal INTEGER NOT NULL,origin TEXT NOT NULL,raw BLOB NOT NULL,
                PRIMARY KEY(source,ordinal,origin));
            CREATE TABLE IF NOT EXISTS portable_bundles (digest BLOB PRIMARY KEY,source TEXT NOT NULL);
        """)
        prior = self.db.execute("SELECT seal,digest,destination FROM portable_sources WHERE source=?", (self.source,)).fetchone()
        encoded = encode(self.seal.value())
        if prior is not None and (prior[0], prior[2]) != (encoded, store.source):
            raise ValueError("conflicting portable source seal")
        self.prior_digest = None if prior is None else prior[1]
        if prior is None and self.db.execute("SELECT count(*) FROM portable_sources").fetchone()[0] >= DESCRIPTORS:
            raise OverflowError("portable source inventory full")
        self.writer._admit()
        with self.db:
            self.db.execute("INSERT INTO portable_sources(source,seal,state,destination) VALUES (?,?,'staging',?) "
                "ON CONFLICT(source) DO UPDATE SET state='staging'", (self.source, encoded, store.source))
        self.previous = self.source_through = self.committed = self.inserted = self.bundles = 0
        self.pending = None
        self.delivery_seen = False
        self.origin = ""
        self.current = None
        self.last_bundle = b""
        self.closed = False
        self.mapping = hashlib.sha256()
        self.inventory = hashlib.sha256()

    def _commit(self, value, **kwargs):
        result = self.store.commit(value, **kwargs)
        if result["status"] != "ok":
            raise ValueError(result["status"])
        self.committed += 1
        self.inserted += int(result["inserted"])
        return result["ordinal"]

    def _deliveries(self):
        if self.pending is not None and not self.delivery_seen:
            raise ValueError("missing delivery evidence")
        self.pending, self.delivery_seen, self.origin = None, False, ""

    def record(self, row):
        if self.closed:
            raise ValueError("data after portable closure")
        if "evidence_hex" in row:
            if set(row) != {"evidence_hex"} or self.pending is None:
                raise ValueError("unexpected portable evidence")
            from .evidence import validate
            raw = bytes.fromhex(row["evidence_hex"])
            evidence = decode(raw)
            origin, key, _, count, *_ = validate(evidence)
            if key != self.pending or origin <= self.origin:
                raise ValueError("invalid evidence order")
            self.store.import_evidence(evidence)
            self.writer._admit(len(raw))
            with self.db:
                self.db.execute("INSERT OR IGNORE INTO portable_evidence VALUES (?,?,?,?)",
                                (self.source, self.previous, origin, raw))
            self.origin, self.delivery_seen = origin, self.delivery_seen or count > 0
            self.committed += 1
            return
        self._deliveries()
        if "ordinal" in row:
            if set(row) != {"ordinal", "value_hex"} or self.bundles or self.current is not None:
                raise ValueError("portable record order")
            ordinal = int(row["ordinal"])
            if ordinal != self.previous + 1 or ordinal > self.seal.watermark:
                raise ValueError("invalid original ordinal")
            raw = bytes.fromhex(row["value_hex"])
            value = decode(raw, STATE_BYTES, 32768)
            kind = value["kind"]
            physical = None
            if kind == "observation":
                physical = Observation.read(value["observation"]).id.key
                Delivery(**value["delivery"])
                self.pending = physical
            elif kind == "checkpoint":
                if hashlib.sha256(value["state"]).digest() != value["checksum"]:
                    raise ValueError("checkpoint checksum")
                value = dict(value, kind="source_checkpoint", source=self.source, source_ordinal=ordinal)
            elif kind not in ("event", "source_checkpoint", "source_status", "retention_gap"):
                raise ValueError("unsupported portable source record")
            if kind != "observation":
                value["import_key"] = encode((self.source, ordinal))
            local = self._commit(value, receipt=(self.source, encode(("event", ordinal)), hashlib.sha256(raw).digest()))
            self.writer._admit(len(raw))
            with self.db:
                prior = self.db.execute("SELECT local,raw FROM portable_records WHERE source=? AND ordinal=?",
                                        (self.source, ordinal)).fetchone()
                if prior is not None and prior != (local, raw):
                    raise ValueError("conflicting original ordinal")
                self.db.execute("INSERT OR IGNORE INTO portable_records VALUES (?,?,?,?,?)",
                                (self.source, ordinal, local, physical, raw))
            self.mapping.update(encode((ordinal, local, hashlib.sha256(raw).digest())))
            self.previous = ordinal
            if kind in SOURCE_KINDS:
                self.source_through = ordinal
            return
        if "bundle" in row:
            self.bundle(row)
            return
        if set(row) != {"seal_hex", "bundles"} or self.current is not None:
            raise ValueError("missing portable bundle closure")
        if (Seal.read(decode(bytes.fromhex(row["seal_hex"]))) != self.seal
                or type(row["bundles"]) is not int or row["bundles"] != self.bundles or not self.bundles
                or self.source_through != self.seal.cut.through or self.previous != self.seal.watermark):
            raise ValueError("invalid portable source closure")
        self.closed = True

    def _file(self, kind, value, expected, body):
        if hashlib.sha256(body).digest() != expected:
            raise ValueError("portable bundle file hash mismatch")
        for _ in range(4):
            actual = self.writer._file(kind, value, body=body)
            if actual is not None:
                return
        raise ValueError("portable file did not become durable")

    def bundle(self, row):
        expected = bytes.fromhex(row["bundle"])
        kind = row["kind"]
        fields = {"bundle", "kind", "chunk_base64"} | ({"slot"} if kind == "page" else set())
        if set(row) != fields:
            raise ValueError("invalid portable bundle row")
        from .store import HEADER, unchunk
        limit = PAGE_BYTES if kind == "page" else DESCRIPTOR_BYTES if kind == "descriptor" else STATE_BYTES
        body = base64.b64decode(row["chunk_base64"], validate=True)
        if not HEADER.size <= len(body) <= limit + HEADER.size + 4096:
            raise ValueError("invalid portable chunk size")
        value = decode(unchunk(body), limit, 32768)
        if kind == "descriptor":
            if self.current is not None or len(expected) != 32 or expected <= self.last_bundle or self.bundles >= DESCRIPTORS:
                raise ValueError("portable descriptor order")
            cut = descriptor(value)
            if ((cut.source, cut.epoch, cut.mutation) !=
                    (self.source, self.seal.cut.epoch, self.seal.cut.mutation) or cut.through > self.seal.cut.through):
                raise ValueError("portable descriptor outside seal")
            self._file(kind, value, expected, body)
            owner = "portable/" + expected.hex()
            totals = self.writer.inventory.totals()
            prior = self.db.execute("SELECT owner,cut,robot FROM historical_bundles WHERE digest=?", (expected,)).fetchone()
            if prior is None:
                if (totals["bundles"] >= DESCRIPTORS or totals["locks"] >= DESCRIPTORS
                        or totals["roots"] + totals["jobs"] >= ROOTS):
                    raise OverflowError("historical inventory full")
                name = lock_name(expected)
                self.writer._admit(1)
                with self.db:
                    self.db.execute("INSERT OR IGNORE INTO historical_locks VALUES (?)", (expected,))
                    self.store.footprint.reserve(name, 1)
                with self.store.footprint.owned((name,), reservation=1):
                    with InventoryLock(self.store.directory, exclusive=True, bundle=expected, create=True) as held:
                        if os.fstat(held.fd).st_size == 0:
                            os.write(held.fd, b"1")
                        os.fsync(held.fd)
                        self.writer._sync_directory()
                with self.db:
                    released = self.store.footprint.release(name, 1, 1)
                self.store.footprint.credit -= released
                with self.db:
                    self.db.execute("INSERT INTO historical_jobs VALUES (?,?,?,'installed',0,0,0,NULL)",
                                    (owner, encode(cut.value()), value["robot"].to_bytes(8, "big")))
                    self.db.execute("INSERT INTO historical_bundles VALUES (?,?,?,?,'installed')",
                                    (expected, owner, encode(cut.value()), value["robot"].to_bytes(8, "big")))
                    self.db.execute("INSERT INTO portable_bundles VALUES (?,?)", (expected, self.source))
                    self.db.execute("INSERT INTO historical_roots VALUES (?,?)", (owner, expected))
                    self.db.execute("UPDATE historical_files SET refs=refs+1 WHERE hash=?", (expected,))
            elif prior != (owner, encode(cut.value()), value["robot"].to_bytes(8, "big")):
                raise ValueError("conflicting portable descriptor installation")
            self.current = dict(digest=expected, owner=owner, value=value, slot=0, rows=0)
            self.last_bundle = expected
            return
        current = self.current
        if current is None or expected != current["digest"]:
            raise ValueError("portable bundle lacks descriptor")
        description, owner = current["value"], current["owner"]
        cut = SourceCut.read(description["cut"])
        if kind == "page":
            slot = row["slot"]
            if type(slot) is not int or slot != current["slot"] or slot >= len(description["pages"]):
                raise ValueError("portable page order")
            rows = checked_page(value)
            from .store import HistoryReader
            history = HistoryReader.__new__(HistoryReader)
            history.directory, history.db = self.store.directory, self.db
            for projection in rows:
                checked_projection(history, projection, cut, description["robot"], source=self.source)
                key = Observation.read(projection["observation"]).id.key
                with self.db:
                    prior = self.db.execute("SELECT slot FROM historical_keys WHERE owner=? AND key=?", (owner, key)).fetchone()
                    if prior is not None and prior != (slot,):
                        raise ValueError("duplicate portable projection")
                    self.db.execute("INSERT OR IGNORE INTO historical_keys VALUES (?,?,?)", (owner, key, slot))
            page_hash = description["pages"][slot]
            self._file(kind, value, page_hash, body)
            with self.db:
                added = self.db.execute("INSERT OR IGNORE INTO historical_pages VALUES (?,?,?)", (owner, slot, page_hash)).rowcount
                if added:
                    self.db.execute("UPDATE historical_files SET refs=refs+1 WHERE hash=?", (page_hash,))
                    self.db.execute("UPDATE historical_jobs SET pages=pages+1,records=records+? WHERE id=?", (len(rows), owner))
            current["slot"] += 1
            current["rows"] += len(rows)
        elif kind == "checkpoint":
            if current["slot"] != len(description["pages"]) or current["rows"] != description["rows"]:
                raise ValueError("missing portable pages")
            checked_checkpoint(value, cut, description["robot"])
            self._file(kind, value, description["checkpoint"], body)
            with self.db:
                added = self.db.execute("UPDATE historical_jobs SET checkpoint=?,verified=pages WHERE id=? AND checkpoint IS NULL",
                                        (description["checkpoint"], owner)).rowcount
                if added:
                    self.db.execute("UPDATE historical_files SET refs=refs+1 WHERE hash=?", (description["checkpoint"],))
            self.inventory.update(expected)
            self.bundles += 1
            self.current = None
        else:
            raise ValueError("invalid portable bundle kind")

    def finish(self, digest):
        if not self.closed or self.prior_digest not in (None, digest):
            raise ValueError("missing or conflicting portable footer")
        self._commit(dict(kind="status", admission_loss=0, writer_loss=0))
        coverage = self.store.coverage()
        prefix = coverage["prefix"]
        if coverage["state"] != "sealed" or not coverage["healthy"]:
            raise ValueError("destination remains incomplete")
        self.writer._admit()
        self.store.boundary("portable_install")
        with self.db:
            self.db.execute("UPDATE portable_sources SET state='sealed',mutation=?,through=?,digest=?,mapping=?,inventory=? "
                "WHERE source=?", (prefix["mutation"], prefix["through"], digest,
                    self.mapping.digest(), self.inventory.digest(), self.source))
        self.store.boundary("portable_installed")


def import_jsonl(store, path, *, source=None):
    from .interchange import ImportFailure
    importer = None
    number = count = 0
    digest = hashlib.sha256()
    footer = None
    try:
        with store.db:
            store.db.execute("UPDATE capture_status SET state='open' WHERE id=1")
        with Path(path).open("rb") as stream:
            while True:
                raw = stream.readline((65536 if number == 0 else ROW_BYTES) + 1)
                if not raw:
                    break
                number += 1
                if len(raw) > (65536 if number == 1 else ROW_BYTES) or not raw.endswith(b"\n"):
                    raise ValueError("oversize or truncated portable row")
                row = json.loads(raw)
                if type(row) is not dict or footer is not None:
                    raise ValueError("invalid portable framing")
                if importer is None:
                    if (set(row) != {"format", "source", "seal_hex"} or row["format"] != FORMAT
                            or source is not None and source != row["source"]):
                        raise ValueError("invalid portable header")
                    importer = Importer(store, row)
                elif "end" in row:
                    if (set(row) != {"end", "count", "sha256"} or row["end"] != FORMAT
                            or type(row["count"]) is not int or row["count"] != count
                            or row["sha256"] != digest.hexdigest()):
                        raise ValueError("invalid portable footer")
                    footer = row
                    continue
                else:
                    importer.record(row)
                    count += 1
                digest.update(raw)
        if importer is None or footer is None:
            raise ValueError("missing portable footer")
        importer.finish(digest.digest())
        return importer.source
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, OSError, sqlite3.Error, RecursionError, zlib.error) as error:
        failure = ImportFailure(source if importer is None else importer.source, number,
            0 if importer is None else importer.committed, 0 if importer is None else importer.inserted, str(error))
        try:
            store.commit(dict(kind="status", admission_loss=0, writer_loss=1))
        except (OSError, sqlite3.Error, ValueError, OverflowError) as status_error:
            failure.add_note(f"incomplete status unavailable: {status_error}")
        raise failure from error
