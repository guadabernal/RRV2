from dataclasses import dataclass
import struct

from .types import Identity, Revision, require, uint

OBSERVATION = struct.Struct('<BBHBBHQQQQQQII32s')
GAP = struct.Struct('<BBHBBBBQQQQII32sQQQQQQ')


@dataclass(frozen=True, slots=True)
class Source:
    robot: int
    boot: int
    kind: int
    sensor: int = 0
    revision: Revision | None = None
    generation: int | None = None
    native_epoch: int | None = None

    def __post_init__(self):
        uint(self.robot, 64); uint(self.boot, 64); uint(self.kind, 8)
        require(self.robot != 0 and self.boot != 0 and self.kind in (2, 3, 7))
        uint(self.sensor, 8)
        require(self.sensor < 3 if self.kind == 3 else self.sensor == 0)
        zero = Revision(0, 0, bytes(32))
        if self.revision is not None:
            require(type(self.revision) is Revision)
            require(self.kind == 2 if self.revision == zero else
                    bool(self.revision.config_epoch and self.revision.calibration_revision
                         and self.revision.active_hash != bytes(32)))
        if self.generation is not None:
            uint(self.generation, 64); require(self.generation != 0)
        if self.native_epoch is not None:
            uint(self.native_epoch, 64)
            require(self.native_epoch != 0 or self.kind == 2 and self.revision == zero)

    @property
    def flags(self):
        return (int(self.revision is not None) | (int(self.generation is not None) << 1)
                | (int(self.native_epoch is not None) << 2))


def delivery(identity, source):
    require(type(identity) is Identity and type(source) is Source)
    require((identity.robot_id, identity.boot_id) == (source.robot, source.boot))


@dataclass(frozen=True, slots=True)
class ReplayObservation:
    delivery: Identity
    source: Source
    acquisition_id: int
    acquired_us: int
    payload: bytes
    received_ns: int | None = None

    def __post_init__(self):
        from .feature_wire import validate_measurement
        delivery(self.delivery, self.source)
        if self.received_ns is not None:
            uint(self.received_ns, 64)
        uint(self.acquisition_id, 64); uint(self.acquired_us, 64)
        require(self.acquisition_id != 0)
        validate_measurement(self.source.kind, self.payload)
        require(self.source.kind != 3 or self.source.sensor == self.payload[0])


@dataclass(frozen=True, slots=True)
class ReplayGap:
    delivery: Identity
    source: Source
    first: int | None
    last: int | None
    first_us: int | None
    last_us: int | None
    count: int
    serial: int
    reason: int
    conservative: bool = False
    received_ns: int | None = None

    def __post_init__(self):
        delivery(self.delivery, self.source)
        if self.received_ns is not None:
            uint(self.received_ns, 64)
        uint(self.count, 64); uint(self.serial, 64); uint(self.reason, 8)
        require(self.count != 0 and self.serial != 0 and self.reason in range(1, 6)
                and type(self.conservative) is bool)
        for low, high in ((self.first, self.last), (self.first_us, self.last_us)):
            require((low is None) == (high is None))
            if low is not None:
                uint(low, 64); uint(high, 64); require(low <= high)
        if self.first is not None:
            require(self.first != 0 and self.count <= self.last - self.first + 1)
        require(self.conservative or self.first is not None and self.count == self.last - self.first + 1)


def source(flags, robot, boot, kind, sensor, generation, epoch, config, calibration, digest):
    require(flags & 2 or generation == 0)
    require(flags & 4 or epoch == 0)
    require(flags & 1 or (config, calibration, digest) == (0, 0, bytes(32)))
    return Source(robot, boot, kind, sensor,
                  Revision(config, calibration, digest) if flags & 1 else None,
                  generation if flags & 2 else None, epoch if flags & 4 else None)


def encode(value):
    s = value.source
    r = s.revision or Revision(0, 0, bytes(32))
    if type(value) is ReplayObservation:
        return OBSERVATION.pack(1, 1, s.flags, s.kind, s.sensor, len(value.payload),
            s.robot, s.boot, value.acquisition_id, value.acquired_us,
            s.generation or 0, s.native_epoch or 0,
            r.config_epoch, r.calibration_revision, r.active_hash) + value.payload
    require(type(value) is ReplayGap)
    flags = (s.flags | (8 if value.conservative else 0) |
             (16 if value.first is not None else 0) | (32 if value.first_us is not None else 0))
    return GAP.pack(1, 2, flags, s.kind, s.sensor, value.reason, 0,
                    s.robot, s.boot, s.generation or 0, s.native_epoch or 0,
                    r.config_epoch, r.calibration_revision, r.active_hash,
                    value.first or 0, value.last or 0, value.first_us or 0,
                    value.last_us or 0, value.count, value.serial)


def decode(raw, identity):
    require(type(raw) is bytes and len(raw) >= 2 and raw[0] == 1)
    if raw[1] == 1:
        require(len(raw) >= 96)
        _, _, flags, kind, sensor, length, robot, boot, acquisition, acquired, generation, epoch, config, calibration, digest = OBSERVATION.unpack_from(raw)
        require(flags & ~7 == 0 and len(raw) == 96 + length)
        s = source(flags, robot, boot, kind, sensor, generation, epoch, config, calibration, digest)
        return ReplayObservation(identity, s, acquisition, acquired, raw[96:])
    require(raw[1] == 2 and len(raw) == 128)
    _, _, flags, kind, sensor, reason, reserved, robot, boot, generation, epoch, config, calibration, digest, first, last, low, high, count, serial = GAP.unpack(raw)
    require(flags & ~63 == 0 and reserved == 0)
    require(flags & 16 or first == last == 0)
    require(flags & 32 or low == high == 0)
    s = source(flags, robot, boot, kind, sensor, generation, epoch, config, calibration, digest)
    return ReplayGap(identity, s, first if flags & 16 else None, last if flags & 16 else None,
                     low if flags & 32 else None, high if flags & 32 else None,
                     count, serial, reason, bool(flags & 8))
