from dataclasses import asdict, dataclass
from contextlib import closing
import hashlib
import sqlite3
import stat
import sys

from rrv2.mapping.values import Observation
from rrv2.protocol.lifecycle_wire import decode_event
from rrv2.protocol.types import Identity
from .codec import encode, decode
from .coverage import Prefix, identity, counter
from .ownership import check_components

LANES = ("state", "imu", "tof:0", "tof:1", "tof:2")
META_BYTES = 16384
ROW = ("SELECT e.ordinal,e.kind,e.key,e.digest,e.segment,e.acquired,e.stream,e.sequence,"
       "EXISTS(SELECT 1 FROM conflicts WHERE key=e.key),c.hash,c.path,c.bytes,"
       "s.count,s.first,s.last,s.conflicts,s.conflict_digest "
       "FROM events e JOIN chunks c ON c.hash=e.chunk JOIN capture_identity i ON i.id=1 "
       "LEFT JOIN source_evidence s ON s.source=i.source AND s.key=e.key ")


def sha(value):
    return hashlib.sha256(encode(value, META_BYTES)).digest()


def metadata_bytes(value):
    if isinstance(value, dict):
        return sys.getsizeof(value) + sum(metadata_bytes(k) + metadata_bytes(v) for k, v in value.items())
    if isinstance(value, (tuple, list)):
        return sys.getsizeof(value) + sum(metadata_bytes(v) for v in value)
    return sys.getsizeof(value)


def admission_effect(value):
    try:
        if value["kind"] == "retention_gap":
            from rrv2.protocol.replay import ReplayGap, decode as decode_gap
            if type(decode_gap(value["payload"], Identity(**value["identity"]))) is ReplayGap:
                return encode(("gap",))
        if value["kind"] == "observation":
            item = Observation.read(value["observation"])
            return encode(("observation", item.source_segment, item.sensor_generation,
                           item.acquired_us, item.id.stream, item.id.sequence))
    except (ValueError, TypeError, KeyError):
        pass
    return encode(("unknown",))


def harmless(effect, spec):
    value = decode(effect)
    if value == ("gap",):
        return True
    if (len(value) != 6 or value[0] != "observation" or value[1] != spec["segment"] or
            value[2] != spec["sensor_generation"] or value[3] is None or value[4] not in LANES):
        return False
    return all(value[4] != lane["lane"] or not lane["lower_us"] <= value[3] <= lane["upper_us"] and
               not lane["first_id"] <= value[5] <= lane["last_id"] for lane in spec["lanes"])


def hash32(value):
    if type(value) is not bytes or len(value) != 32:
        raise ValueError("invalid native provenance digest")
    return value


def uint(value):
    if type(value) is not int or not 0 < value < 2**64:
        raise ValueError("invalid native counter")
    return value


@dataclass(frozen=True, slots=True)
class TrustedNativeBuild:
    driver: str
    binary_sha256: bytes
    build_manifest_sha256: bytes

    def __post_init__(self):
        if self.driver not in ("bno085", "wt901"):
            raise ValueError("unknown native driver")
        hash32(self.binary_sha256)
        hash32(self.build_manifest_sha256)


@dataclass(frozen=True, slots=True)
class ProducerLaunch:
    driver: str
    binary_sha256: bytes
    build_manifest_sha256: bytes
    pid: int
    prelaunch_ns: int
    launched_ns: int

    def __post_init__(self):
        TrustedNativeBuild(self.driver, self.binary_sha256, self.build_manifest_sha256)
        uint(self.pid)
        if not uint(self.prelaunch_ns) <= uint(self.launched_ns):
            raise ValueError("native launch precedes provenance")


@dataclass(frozen=True, slots=True)
class NativeOrigin:
    source: str
    identity: Identity
    runtime: str
    transport_generation: int
    received_ns: int
    wire: bytes
    producer: ProducerLaunch

    def __post_init__(self):
        identity(self.source)
        identity(self.runtime)
        uint(self.transport_generation)
        uint(self.received_ns)
        if type(self.identity) is not Identity or type(self.producer) is not ProducerLaunch:
            raise ValueError("invalid native origin owner")
        if type(self.wire) is not bytes or len(self.wire) > 128:
            raise ValueError("native completion wire bound")
        if self.received_ns < self.producer.launched_ns:
            raise ValueError("native completion precedes launch")
        event = decode_event(self.wire, self.identity)
        result = event.result
        if (event.kind not in ("epoch", "reset", "status") or result.code is not None or
                event.kind != "reset" and event.phase != "complete" or
                not 0 < result.began_us <= result.completed_us or not result.epoch):
            raise ValueError("native completion unavailable")

    @classmethod
    def read(cls, value):
        value = dict(value)
        value["identity"] = Identity(**value["identity"])
        value["producer"] = ProducerLaunch(**value["producer"])
        return cls(**value)


@dataclass(frozen=True, slots=True)
class LaneInterval:
    lane: str
    start_us: int
    end_us: int
    lower_us: int
    upper_us: int
    first_id: int
    last_id: int

    def __post_init__(self):
        if (self.lane not in LANES or not uint(self.lower_us) < uint(self.start_us) <=
                uint(self.end_us) < uint(self.upper_us) or not uint(self.first_id) < uint(self.last_id)):
            raise ValueError("invalid strict native interval")


def specification(value):
    if set(value) != {"origin", "target", "target_us", "seed", "seed_us", "state_end_us",
                      "segment", "sensor_generation", "lanes"}:
        raise ValueError("invalid native domain fields")
    hash32(value["origin"])
    from rrv2.mapping.values import ObservationId
    target, seed = (ObservationId(**decode(value[name])) for name in ("target", "seed"))
    if (target.stream not in LANES[2:] or seed.stream != "state" or target.boot is None or
            (target.robot, target.boot) != (seed.robot, seed.boot)):
        raise ValueError("invalid fixed native target or seed")
    if not uint(value["seed_us"]) <= uint(value["target_us"]) <= uint(value["state_end_us"]):
        raise ValueError("invalid native support interval")
    uint(value["sensor_generation"])
    if type(value["lanes"]) is not tuple or not 3 <= len(value["lanes"]) <= 5:
        raise ValueError("native lane bound")
    lanes = tuple(LaneInterval(**lane) for lane in value["lanes"])
    if len({lane.lane for lane in lanes}) != len(lanes):
        raise ValueError("duplicate native lane")
    named = {lane.lane: lane for lane in lanes}
    expected = {"state": (value["seed_us"], value["state_end_us"]),
                "imu": (value["seed_us"] - 120000, value["state_end_us"]),
                target.stream: (value["target_us"], value["target_us"])}
    if any(name not in named or (named[name].start_us, named[name].end_us) != times
           for name, times in expected.items()):
        raise ValueError("incomplete original native support")
    segment = decode(value["segment"])
    if len(segment) != 4 or segment[:2] != (target.robot, target.boot):
        raise ValueError("native segment identity")
    encode(value, META_BYTES)
    return lanes


def namespace(directory):
    check_components(directory)
    folder, database = directory.lstat(), (directory / "capture.sqlite").lstat()
    if not stat.S_ISDIR(folder.st_mode) or not stat.S_ISREG(database.st_mode) or database.st_nlink != 1:
        raise ValueError("native domain namespace type changed")
    return tuple((item.st_dev, item.st_ino) for item in (folder, database))


def resolve(reader, reference, *, retained=False, current=False):
    return resolve_path(reader.directory, reference, retained=retained, current=current)


def resolve_path(directory, reference, *, retained=False, current=False):
    job, expected, generation = reference
    identity(job)
    hash32(expected)
    uint(generation)
    before = namespace(directory)
    with closing(sqlite3.connect(f"file:{directory / 'capture.sqlite'}?mode=ro", uri=True)) as fresh:
        row = fresh.execute("SELECT d.metadata,d.digest,d.generation,d.state,j.state,j.prefix,d.count,d.chain "
            "FROM historical_domains d JOIN historical_jobs j ON j.id=d.job WHERE d.job=?", (job,)).fetchone()
        if (row is None or row[1:4] != (expected, generation, "issued") or
                row[4] not in ("staging", "verifying", "verified", "installed") or
                sha((row[0], row[6], row[7])) != expected):
            raise ValueError("native domain authority unavailable")
        metadata = decode(row[0], META_BYTES)
        lineage = fresh.execute("SELECT l.current,l.previous,b.digest,r.digest FROM historical_domain_lineages l "
            "LEFT JOIN historical_bundles b ON b.owner=l.current "
            "LEFT JOIN historical_roots r ON r.token=l.root WHERE l.root=?",
            ("output/" + str(decode(metadata["spec"]["segment"])[0]),)).fetchone()
        if row[4] == "installed" or current:
            if (lineage is None or not (job == lineage[0] and lineage[2] is not None and lineage[2] == lineage[3] or
                    retained and not current and job == lineage[1])):
                raise ValueError("native domain is not current")
        prefix = Prefix.read(decode(row[5]))
        source = fresh.execute("SELECT i.source,e.epoch,e.healthy,e.through FROM capture_identity i "
            "JOIN capture_current c ON c.id=i.id JOIN capture_epochs e ON e.epoch=c.epoch").fetchone()
        if (before != (prefix.storage, metadata["database"]) or source is None or
                source[:3] != (prefix.source, prefix.epoch, 1) or source[3] < prefix.through):
            raise ValueError("native domain source changed")
    if namespace(directory) != before:
        raise ValueError("native domain namespace replaced")
    return metadata, prefix


def checked(reader, dependency):
    ordinal, expected = dependency[:2]
    row = reader.db.execute(ROW + "WHERE e.ordinal=?", (ordinal,)).fetchone()
    if row is None or sha(row) != expected or row[8]:
        raise ValueError("native dependency index changed")
    if row[12] is None or row[12] < 1 or row[15] or row[16] is not None:
        raise ValueError("native dependency source evidence unavailable")
    from rrv2.mapping.values import Delivery
    Delivery(**decode(row[13]))
    Delivery(**decode(row[14]))
    value = reader._read(*row[9:12])
    observation = Observation.read(value["observation"])
    if (value["kind"] != "observation" or observation.id.key != row[2] or
            observation.content_hash != row[3] or observation.source_segment != row[4] or
            observation.acquired_us is None or observation.acquired_us.to_bytes(8, "big") != row[5] or
            ("0" if observation.kind == "state" else "1") + observation.id.stream != row[6] or
            observation.id.sequence.to_bytes(8, "big") != row[7]):
        raise ValueError("native dependency physical identity")
    from rrv2.protocol.feature_wire import validate_measurement
    validate_measurement({"state": 2, "imu": 7, "tof": 3}[observation.kind], observation.payload)
    if observation.kind == "tof" and observation.id.stream != "tof:" + str(observation.payload[0]):
        raise ValueError("native dependency sensor identity")
    from .evidence import raw_evidence
    from rrv2.mapping.submaps import geometry_read
    raw = raw_evidence(value)
    geometry_read(raw["geometry"])
    return row, observation, raw


class DomainWriter:
    def __init__(self, bundles):
        self.bundles, self.store, self.db = bundles, bundles.store, bundles.db
        self.store.footprint.spend(1, "native domain schema")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS historical_native_origin (
                id INTEGER PRIMARY KEY CHECK(id=1),digest BLOB NOT NULL,value BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS historical_domains (
                job TEXT PRIMARY KEY REFERENCES historical_jobs(id),metadata BLOB NOT NULL,
                state TEXT NOT NULL,lane INTEGER NOT NULL,cursor BLOB NOT NULL,
                count INTEGER NOT NULL,chain BLOB NOT NULL,digest BLOB,generation INTEGER NOT NULL,
                verified INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS historical_dependencies (
                job TEXT NOT NULL REFERENCES historical_domains(job),key BLOB NOT NULL,lane TEXT NOT NULL,
                sequence BLOB NOT NULL,acquired BLOB NOT NULL,ordinal INTEGER NOT NULL,
                index_hash BLOB NOT NULL,consume INTEGER NOT NULL,
                PRIMARY KEY(job,key),UNIQUE(job,lane,sequence));
            CREATE INDEX IF NOT EXISTS historical_dependency_order ON historical_dependencies(job,acquired,lane,sequence);
            CREATE INDEX IF NOT EXISTS historical_dependency_ordinal ON historical_dependencies(job,ordinal);
            CREATE TABLE IF NOT EXISTS historical_domain_lineages (
                root TEXT PRIMARY KEY,current TEXT,previous TEXT,generation INTEGER NOT NULL);
        """)
        self.store.history_effect = self.effect

    def origin(self, value):
        origin = NativeOrigin.read(value["origin"])
        build = TrustedNativeBuild(origin.producer.driver, origin.producer.binary_sha256,
                                   origin.producer.build_manifest_sha256)
        if origin.source != self.store.source or build not in self.store.native_builds:
            raise ValueError("untrusted native producer")
        raw = encode(asdict(origin), META_BYTES)
        expected = hashlib.sha256(raw).digest()
        self.store.footprint.spend(1, "native origin lookup")
        existing = self.db.execute("SELECT digest FROM historical_native_origin WHERE id=1").fetchone()
        if existing is not None and existing[0] != expected:
            raise ValueError("native origin already bound")
        self.bundles._admit(metadata_bytes(raw) + metadata_bytes(asdict(origin)) + 4096)
        self.store.footprint.spend(1, "native origin persistence")
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO historical_native_origin VALUES (1,?,?)", (expected, raw))
        return self.bundles._receipt(origin=expected)

    def certify(self, value, last_ticket):
        job = identity(value["job"])
        account = self.store.footprint
        account.spend(1, "native cursor lookup")
        existing = self.db.execute("SELECT metadata,state,lane,cursor,count,chain,digest,generation "
                                   "FROM historical_domains WHERE job=?", (job,)).fetchone()
        if existing is None:
            return self.begin(value, last_ticket)
        metadata = decode(existing[0], META_BYTES)
        if (metadata["spec"] != value["domain"] or metadata["prefix"] != value["prefix"] or
                metadata.get("predecessor") != value.get("predecessor") or
                decode(metadata["spec"]["segment"])[0] != value["robot"]):
            raise ValueError("native job identity conflict")
        if existing[1] == "revoked":
            raise ValueError("native domain revoked")
        self.health(Prefix.read(metadata["prefix"]))
        if existing[1] == "issued":
            return self.bundles._receipt(job, progress=False, certificate=metadata["prefix"],
                                        authority=(job, existing[6], existing[7]))
        lanes = specification(metadata["spec"])
        if existing[2] == len(lanes):
            account.spend(3, "native target seed and final proof")
            for name in ("target", "seed"):
                if self.db.execute("SELECT 1 FROM historical_dependencies WHERE job=? AND key=?",
                                   (job, metadata["spec"][name])).fetchone() is None:
                    raise ValueError("native target or seed absent")
            expected = sha((existing[0], existing[4], existing[5]))
            with self.db:
                self.db.execute("UPDATE historical_domains SET state='issued',digest=? WHERE job=?", (expected, job))
                self.db.execute("UPDATE historical_jobs SET state='staging' WHERE id=?", (job,))
            return self.bundles._receipt(job, progress=True)
        lane = lanes[existing[2]]
        cursor = decode(existing[3])
        stream = ("0" if lane.lane == "state" else "1") + lane.lane
        account.spend(1, "native bounded source candidate")
        args = (metadata["spec"]["segment"], lane.lower_us.to_bytes(8, "big"),
                lane.upper_us.to_bytes(8, "big"), stream, Prefix.read(metadata["prefix"]).through)
        query = ROW + "WHERE e.segment=? AND e.acquired>=? AND e.acquired<=? AND e.stream=? AND e.ordinal<=? "
        if cursor is not None:
            query += "AND (e.acquired,e.sequence,e.ordinal)>(?,?,?) "
            args += (cursor[0], cursor[1], cursor[2])
        row = self.db.execute(query + "ORDER BY e.acquired,e.sequence,e.ordinal LIMIT 1", args).fetchone()
        if row is None:
            if cursor is None or (int.from_bytes(cursor[0], "big"), int.from_bytes(cursor[1], "big")) != (lane.upper_us, lane.last_id):
                self.revoke(job)
                raise ValueError("native strict upper bracket missing")
            account.spend(1, "native lane cursor")
            with self.db:
                self.db.execute("UPDATE historical_domains SET lane=lane+1,cursor=? WHERE job=?", (encode(None), job))
            return self.bundles._receipt(job, progress=True)
        from .store import HistoryReader
        reader = HistoryReader.__new__(HistoryReader)
        reader.directory, reader.db = self.store.directory, self.db
        try:
            account.spend(4, "native dependency validation and durable index")
            _, observation, raw = checked(reader, (row[0], sha(row)))
            seq, acquired = observation.id.sequence, observation.acquired_us
            expected_id = lane.first_id if cursor is None else int.from_bytes(cursor[1], "big") + 1
            if (seq != expected_id or seq > lane.last_id or acquired <= metadata["cutoff"] or
                    observation.sensor_generation != metadata["spec"]["sensor_generation"] or
                    cursor is None and acquired != lane.lower_us or
                    cursor is not None and acquired <= int.from_bytes(cursor[0], "big")):
                raise ValueError("native interval missing integer or context")
            spec = metadata["spec"]
            if observation.id.key == spec["target"] and acquired != spec["target_us"]:
                raise ValueError("native target changed")
            if observation.id.key == spec["seed"]:
                definition = raw.get("projection_definition")
                if (acquired != spec["seed_us"] or definition is None or
                        decode(definition["origin"])[:2] != (spec["seed"], spec["seed_us"]) or
                        Observation.read(raw["observation"]).pose is None):
                    raise ValueError("native original seed unavailable")
            consume = (lane.lane == "imu" or lane.lane == "state" and
                       spec["seed_us"] <= acquired <= spec["state_end_us"] or observation.id.key == spec["target"])
            self.bundles._admit(len(encode(row)) * 4 + 4096)
            with self.db:
                self.db.execute("INSERT INTO historical_dependencies VALUES (?,?,?,?,?,?,?,?)",
                    (job, observation.id.key, stream, row[7], row[5], row[0], sha(row), int(consume)))
                self.db.execute("UPDATE historical_domains SET cursor=?,count=count+1,chain=? WHERE job=?",
                    (encode((row[5], row[7], row[0])), sha((existing[5], sha(row))), job))
        except (ValueError, OSError, KeyError, TypeError):
            self.revoke(job)
            raise
        return self.bundles._receipt(job, progress=True)

    def begin(self, value, last_ticket):
        spec = value["domain"]
        lanes = specification(spec)
        account = self.store.footprint
        prefix = Prefix.read(value["prefix"])
        if prefix.cut > last_ticket:
            raise ValueError("uncertified native request cut")
        self.bundles._healthy(prefix)
        root = "output/" + str(value["robot"])
        account.spend(3, "native residents, lineage and origin lookup")
        residents = self.db.execute("SELECT d.job,d.digest,d.generation,j.state,b.digest,r.token "
            "FROM historical_domains d JOIN historical_jobs j ON j.id=d.job "
            "LEFT JOIN historical_bundles b ON b.owner=d.job "
            "LEFT JOIN historical_roots r ON r.digest=b.digest AND r.token=? LIMIT 3", (root,)).fetchall()
        lineage = self.db.execute("SELECT current,previous,generation FROM historical_domain_lineages WHERE root=?", (root,)).fetchone()
        if lineage is None and residents:
            if len(residents) != 1 or residents[0][3] != "installed" or residents[0][5] != root:
                raise OverflowError("native domain busy")
            self.bundles._admit(8192)
            account.spend(1, "recover installed native lineage")
            with self.db:
                self.db.execute("INSERT INTO historical_domain_lineages VALUES (?,?,NULL,?)",
                    (root, residents[0][0], residents[0][2]))
            return self.bundles._receipt(value["job"], progress=True)
        if len(residents) >= 2 or lineage is not None and lineage[1] is not None:
            raise OverflowError("native domain busy")
        predecessor = value.get("predecessor")
        old = next((row for row in residents if lineage is not None and row[0] == lineage[0]), None)
        if (predecessor != (None if old is None else old[:3]) or residents and old is None or
                old is not None and old[5] != root):
            raise ValueError("native predecessor changed")
        generation = 1 if lineage is None else uint(lineage[2] + 1)
        saved = self.db.execute("SELECT value FROM historical_native_origin WHERE digest=?", (spec["origin"],)).fetchone()
        if saved is None:
            raise ValueError("native origin missing")
        origin = NativeOrigin.read(decode(saved[0], META_BYTES))
        result = decode_event(origin.wire, origin.identity).result
        revision = (result.revision.config_epoch, result.revision.calibration_revision, result.revision.active_hash)
        if (decode(spec["segment"]) != (origin.identity.robot_id, origin.identity.boot_id, revision, result.epoch) or
                value["robot"] != origin.identity.robot_id or min(l.lower_us for l in lanes) <= result.completed_us):
            raise ValueError("native completion source mismatch")
        totals = self.bundles.inventory.totals()
        if totals["jobs"] >= 16 or totals["roots"] + totals["jobs"] >= 1024:
            raise OverflowError("historical jobs full")
        metadata = dict(spec=spec, prefix=prefix.value(), database=self.store.database,
                        cutoff=result.completed_us, predecessor=predecessor)
        raw = encode(metadata, META_BYTES)
        self.bundles._admit(metadata_bytes(raw) + metadata_bytes(metadata) + 8192)
        account.spend(4, "native protected job domain lineage and inventory")
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO historical_domain_lineages VALUES (?,NULL,NULL,0)", (root,))
            self.db.execute("INSERT INTO historical_jobs VALUES (?,?,?,'staging',0,0,0,NULL)",
                (value["job"], encode(prefix.value()), value["robot"].to_bytes(8, "big")))
            self.db.execute("INSERT INTO historical_domains VALUES (?,?,'provisional',0,?,0,?,NULL,?,0)",
                (value["job"], raw, encode(None), bytes(32), generation))
        return self.bundles._receipt(value["job"], progress=True)

    def health(self, prefix):
        self.store.footprint.spend(1, "native source health")
        current = self.store.coverage()
        actual = Prefix.read(current["prefix"])
        if (not current["healthy"] or
                (prefix.source, prefix.storage, prefix.epoch) != (actual.source, actual.storage, actual.epoch) or
                prefix.through > actual.through):
            raise ValueError("native source authority changed")

    def revoke(self, job):
        with self.db:
            self.db.execute("UPDATE historical_domains SET state='revoked' WHERE job=?", (job,))

    def effect(self, value):
        rows = self.db.execute("SELECT job,metadata FROM historical_domains WHERE state!='revoked' LIMIT 2").fetchall()
        for row in rows:
            self.classify(row, value)

    def classify(self, row, value):
        job, metadata = row[0], decode(row[1], META_BYTES)
        spec = metadata["spec"]
        harmless = False
        if value is not None and value["kind"] == "retention_gap":
            harmless = True
        elif value is not None and value["kind"] == "observation":
            item = Observation.read(value["observation"])
            used = self.db.execute("SELECT 1 FROM historical_dependencies WHERE job=? AND key=?", (job, item.id.key)).fetchone()
            if (not used and item.source_segment == spec["segment"] and item.sensor_generation == spec["sensor_generation"] and
                    item.acquired_us is not None and item.id.stream in LANES):
                harmless = all(item.id.stream != lane["lane"] or
                    not lane["lower_us"] <= item.acquired_us <= lane["upper_us"] and
                    not lane["first_id"] <= item.id.sequence <= lane["last_id"] for lane in spec["lanes"])
        if not harmless:
            self.db.execute("UPDATE historical_domains SET state='revoked' WHERE job=?", (job,))

    def verify(self, job):
        account = self.store.footprint
        account.spend(1, "native validation cursor")
        saved = self.db.execute("SELECT verified FROM historical_domains WHERE job=?", (job,)).fetchone()
        if saved is None or saved[0] == -1:
            return False
        account.spend(1, "native verification dependency")
        row = self.db.execute("SELECT ordinal,index_hash FROM historical_dependencies WHERE job=? AND ordinal>? "
                              "ORDER BY ordinal LIMIT 1", (job, saved[0])).fetchone()
        if row is not None:
            from .store import HistoryReader
            reader = HistoryReader.__new__(HistoryReader)
            reader.directory, reader.db = self.store.directory, self.db
            account.spend(2, "native verification index and chunk")
            try:
                checked(reader, row)
            except (ValueError, OSError, TypeError, KeyError):
                self.revoke(job)
                raise
        account.spend(1, "native verification progress")
        with self.db:
            self.db.execute("UPDATE historical_domains SET verified=? WHERE job=?", (-1 if row is None else row[0], job))
        return True



class DomainReplay:
    def __init__(self, directory, robot, reference, prefix):
        from .store import HistoryReader
        from rrv2.mapping.historical import Historical
        self.history = HistoryReader(directory, membership_only=True)
        self.reference = reference
        try:
            self.metadata, self.prefix = resolve(self.history, reference)
            if self.prefix != Prefix.read(prefix) or decode(self.metadata["spec"]["segment"])[0] != robot:
                raise ValueError("native mapper source mismatch")
            self.rows = self.history.db.execute("SELECT ordinal,index_hash,consume FROM historical_dependencies "
                "WHERE job=? ORDER BY acquired,lane,sequence", (reference[0],))
            self.reconstruction = Historical()
            self.steps = None
            self.finishing = self.done = False
        except BaseException:
            self.history.close()
            raise

    def advance(self):
        if self.done:
            return ()
        resolve(self.history, self.reference)
        result = []
        for _ in range(16):
            if self.steps is not None:
                try:
                    item = next(self.steps)
                    if item is not None and Observation.read(item["observation"]).id.key == self.metadata["spec"]["target"]:
                        result.append(dict(ordinal=item["source_ordinal"], physical=item["physical"],
                            observation=item["observation"], geometry=item["geometry"],
                            definition=item["projection_definition"]))
                except StopIteration:
                    self.steps = None
                continue
            saved = self.rows.fetchone()
            if saved is None:
                if not self.finishing:
                    self.finishing = True
                    self.steps = self.reconstruction.finish_steps()
                    continue
                self.reconstruction.maps.watermark = self.prefix.through
                self.done = True
                break
            _, original, value = checked(self.history, saved)
            if saved[2]:
                self.steps = self.reconstruction.consume_steps(saved[0], dict(value, physical=original.content_hash))
        self.reconstruction.maps.historical = self.reconstruction.state()
        resolve(self.history, self.reference)
        if self.done:
            self.close()
        return tuple(result)

    def close(self):
        if self.steps is not None:
            self.steps.close()
            self.steps = None
        if self.history is not None:
            self.rows.close()
            self.history.close()
            self.history = None
            self.history = None
