"""Immutable observations, delivery evidence and published map handles."""
from dataclasses import dataclass, asdict, replace
import hashlib
import math

from rrv2.storage.codec import encode

OBSERVATION_BYTES = 65536
STATE_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class ObservationId:
    robot: int
    boot: int | None
    stream: str
    sequence: int
    legacy_source: str | None = None

    def __post_init__(self):
        if (type(self.robot) is not int or not 0 <= self.robot < 2**64
                or type(self.sequence) is not int or not 0 <= self.sequence < 2**64
                or self.stream not in ("state", "imu", "tof:0", "tof:1", "tof:2")
                or (self.boot is None) != (self.legacy_source is not None)
                or self.boot is not None and (type(self.boot) is not int or not 0 <= self.boot < 2**64)
                or self.legacy_source is not None and (type(self.legacy_source) is not str or len(self.legacy_source) != 32)):
            raise ValueError("invalid source identity")

    @property
    def key(self):
        return encode(asdict(self))


@dataclass(frozen=True, slots=True)
class Observation:
    id: ObservationId
    revision: tuple | None
    reset: int | None
    frame: str | None
    acquired_us: int | None
    serialized_ms: int | None
    received_ns: int | None
    pose: tuple | None
    payload: bytes
    kind: str
    gap: bool = False
    origin_session: int | None = None
    utc_ns: int | None = None
    uncertainty_us: int | None = None
    sensor_generation: int | None = None
    native_epoch: int | None = None
    projection: bytes | None = None
    format_version: int = 2

    def __post_init__(self):
        if type(self.id) is not ObservationId:
            raise ValueError("invalid observation identity")
        self.id.__post_init__()
        for value in (self.reset, self.acquired_us, self.received_ns, self.origin_session, self.utc_ns,
                      self.uncertainty_us):
            if value is not None and (type(value) is not int or not 0 <= value < 2**64):
                raise ValueError("invalid observation time")
        if self.serialized_ms is not None and (type(self.serialized_ms) is not int or not 0 <= self.serialized_ms < 2**32):
            raise ValueError("invalid serialization time")
        if self.kind not in ("state", "tof", "imu") or type(self.gap) is not bool:
            raise ValueError("invalid observation kind")
        if self.frame is not None and (type(self.frame) is not str or len(self.frame) > 160):
            raise ValueError("invalid frame")
        if self.pose is not None and (type(self.pose) is not tuple or len(self.pose) != 3
                or any(type(v) not in (int, float) or not math.isfinite(v) for v in self.pose)):
            raise ValueError("invalid pose")
        if type(self.payload) is not bytes or len(self.payload) > 60000:
            raise ValueError("invalid payload")
        if self.revision is not None and (type(self.revision) is not tuple or len(self.revision) != 3
                or any(type(v) is not int or not 0 <= v < 2**32 for v in self.revision[:2])
                or type(self.revision[2]) is not bytes or len(self.revision[2]) != 32):
            raise ValueError("invalid revision")
        if self.format_version not in (1, 2):
            raise ValueError("invalid observation version")
        for field in (self.sensor_generation, self.native_epoch):
            if field is not None and (type(field) is not int or not 0 <= field < 2**64):
                raise ValueError("invalid native source attribute")
        if self.projection is not None and (type(self.projection) is not bytes or len(self.projection) != 32):
            raise ValueError("invalid projection identity")
        encode(self.value())

    def value(self):
        value = dict(id=asdict(self.id), revision=self.revision, reset=self.reset, frame=self.frame,
                    acquired_us=self.acquired_us, serialized_ms=self.serialized_ms,
                    received_ns=self.received_ns, pose=self.pose, payload=self.payload,
                    kind=self.kind, gap=self.gap, origin_session=self.origin_session,
                    utc_ns=self.utc_ns, uncertainty_us=self.uncertainty_us)
        if self.format_version == 2:
            value.update(sensor_generation=self.sensor_generation, native_epoch=self.native_epoch,
                         projection=self.projection, format_version=2)
        return value

    @classmethod
    def read(cls, value):
        return cls(**{**value, "format_version": value.get("format_version", 1), "id": ObservationId(**value["id"])})

    @property
    def content_hash(self):
        value = self.value()
        value.pop("received_ns")
        value.pop("origin_session")
        if self.id.boot is not None:
            for field in ("frame", "pose", "gap", "projection"):
                value.pop(field, None)
        return hashlib.sha256(encode(value)).digest()

    @property
    def source_segment(self):
        return (encode((self.id.robot, self.id.boot, self.revision, self.native_epoch))
                if self.id.boot is not None and self.native_epoch is not None else self.segment)

    @property
    def segment(self):
        return encode((self.id.robot, self.id.boot, self.id.legacy_source,
                       self.revision, self.reset, self.frame))


def enrich(previous, incoming):
    if previous.id != incoming.id or previous.kind != incoming.kind or previous.payload != incoming.payload:
        raise ValueError("conflicting physical observation")
    changes = {}
    for field in ("revision", "reset", "acquired_us", "serialized_ms", "utc_ns", "uncertainty_us",
                  "sensor_generation", "native_epoch"):
        old, new = getattr(previous, field), getattr(incoming, field)
        if old is not None and new is not None and old != new:
            raise ValueError("conflicting source attribute " + field)
        if old is None and new is not None:
            changes[field] = new
    for field in ("received_ns", "origin_session"):
        if getattr(previous, field) is None and getattr(incoming, field) is not None:
            changes[field] = getattr(incoming, field)
    if previous.pose is None and incoming.pose is not None:
        changes.update(pose=incoming.pose, frame=incoming.frame, gap=incoming.gap,
                       projection=incoming.projection)
    return replace(previous, **changes, format_version=2) if changes else previous


def projection_evidence(observation, geometry):
    return (observation.projection, observation.pose, observation.frame, observation.gap, geometry)


def merge_projections(retained, incoming):
    result = list(retained)
    conflict = False
    for index, old in enumerate(result):
        if old[0] != incoming[0]:
            continue
        if old == incoming:
            return tuple(result), False
        if old[:4] == incoming[:4] and (not old[4] or not incoming[4]):
            result[index] = old if old[4] else incoming
            return tuple(result), False
        if old[1] is None and not old[3] and incoming[1] is not None and (not old[4] or old[4] == incoming[4]):
            result[index] = incoming
            return tuple(result), False
        if incoming[1] is None and not incoming[3] and (not incoming[4] or old[4] == incoming[4]):
            return tuple(result), False
        conflict = True
    if len(result) >= 16:
        raise OverflowError("projection evidence full")
    result.append(incoming)
    return tuple(result), conflict


@dataclass(frozen=True, slots=True)
class Delivery:
    session: int
    generation: int
    arrival_ns: int
    historical: bool = False

    def __post_init__(self):
        if any(type(v) is not int or not 0 <= v < 2**64
               for v in (self.session, self.generation, self.arrival_ns)) or type(self.historical) is not bool:
            raise ValueError("invalid delivery")


@dataclass(frozen=True, slots=True)
class Loss:
    stage: str
    reason: str
    count: int
    first: int | None = None
    last: int | None = None
    completeness: str = "unknown"

    def __post_init__(self):
        if (any(type(v) is not str or not 0 < len(v) <= 64 for v in (self.stage, self.reason))
                or type(self.count) is not int or not 0 <= self.count < 2**64
                or self.completeness not in ("exact", "coarsened", "unknown")
                or any(v is not None and (type(v) is not int or not 0 <= v < 2**64)
                       for v in (self.first, self.last))
                or (self.first is None) != (self.last is None)
                or self.first is not None and self.first > self.last):
            raise ValueError("invalid loss")


@dataclass(frozen=True, slots=True)
class Submap:
    segment: bytes
    ordinal: int
    origin: tuple
    cell_m: float
    cells: int
    grid: bytes
    observed: bytes
    first: bytes
    last: bytes
    observations: int
    world_from_map: None = None

    def __post_init__(self):
        if (type(self.segment) is not bytes or len(self.segment) > 1024
                or type(self.cells) is not int or not 1 <= self.cells <= 512
                or type(self.grid) is not bytes or len(self.grid) != self.cells**2 * 4
                or type(self.observed) is not bytes or len(self.observed) != self.cells**2
                or type(self.origin) is not tuple or len(self.origin) != 2
                or any(type(v) not in (int, float) or not math.isfinite(v) for v in self.origin)
                or type(self.cell_m) not in (int, float) or not .01 <= self.cell_m <= 1
                or any(type(v) is not int or not 0 <= v < 2**64 for v in (self.ordinal, self.observations))
                or any(type(v) is not bytes or len(v) > 1024 for v in (self.first, self.last))
                or self.world_from_map is not None):
            raise ValueError("invalid submap")

    @property
    def digest(self):
        return hashlib.sha256(encode(asdict(self), STATE_BYTES)).digest()


@dataclass(frozen=True, slots=True)
class MapRevision:
    number: int
    submap: Submap | None
    sealed_count: int
    lost_sealed: int
    source_watermark: int
    root: bytes
    durable: bool = False

    def __post_init__(self):
        if (any(type(v) is not int or not 0 <= v < 2**64 for v in
                (self.number, self.sealed_count, self.lost_sealed, self.source_watermark))
                or self.submap is not None and type(self.submap) is not Submap
                or type(self.root) is not bytes or len(self.root) not in (0, 32)
                or type(self.durable) is not bool):
            raise ValueError("invalid map revision")


@dataclass(frozen=True, slots=True)
class Checkpoint:
    watermark: int
    state: bytes
    checksum: bytes
    version: int = 1

    def __post_init__(self):
        if (self.version != 1 or type(self.watermark) is not int or not 0 <= self.watermark < 2**64
                or type(self.state) is not bytes or len(self.state) > STATE_BYTES
                or hashlib.sha256(self.state).digest() != self.checksum):
            raise ValueError("invalid checkpoint")


@dataclass(frozen=True, slots=True)
class CloseResult:
    settled: bool
    unsettled: tuple[int, ...] = ()
    durable_watermark: int = 0
    discarded: int = 0

    def __post_init__(self):
        if (type(self.settled) is not bool or type(self.unsettled) is not tuple
                or len(self.unsettled) > 18 or self.settled and self.unsettled
                or any(type(pid) is not int or pid <= 0 for pid in self.unsettled)
                or any(type(v) is not int or v < 0 for v in (self.durable_watermark, self.discarded))):
            raise ValueError("invalid close result")


@dataclass(frozen=True, slots=True)
class StructuredRecord:
    record: object
