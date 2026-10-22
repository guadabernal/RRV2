"""Strict v2 feature payloads. Authentication is private; records own no token."""
from dataclasses import replace
import math
import struct
import fleet_protocol as legacy
from . import config_transaction as config
from . import lifecycle_wire, replay
from . import navigation, navigation_wire
from .replay import ReplayObservation, ReplayGap
from .lifecycle import LifecycleRequest, LifecycleEvent, PreOriginState, ZERO_REVISION
from .contracts import ContractError, Frame
from .features import (RequestMeta, MotionRequest, AuthorityRequest, WireReservation,
    ConfigRequest, ConfigResult, CommandResult, Event, Metric, Sample, SampleStamp,
    event_size)
from .types import Identity, Revision, Stamp, require

MEASUREMENT = struct.Struct('<QQII32s')
MOTION = struct.Struct('<B32sQQIQ32s')
AUTHORITY = struct.Struct('<B32sQQIH32s')
HEALTH = struct.Struct('<BBHiQQI')
RESERVATION = struct.Struct('<BQQQQI')
OPS = {0: 'welcome', 1: 'drive', 2: 'stop', 3: 'drive_speed', 5: 'sensors'}
AUTH = ('acquire', 'renew', 'release')
RESERVE = ('request', 'grant', 'release', 'deny')
KINDS = {'state': 2, 'tof': 3, 'imu': 7}


def checked(callback):
    def call(*args, **kwargs):
        try:
            return callback(*args, **kwargs)
        except (ValueError, TypeError, KeyError, IndexError, struct.error, OverflowError):
            raise ContractError('invalid feature payload') from None
    return call


def meta(frame, identity):
    require(type(frame) is Frame and type(identity) is Identity)
    frame.encode()
    require(frame.version == 2 and (frame.robot_id, frame.boot_id, frame.session_id) ==
            (identity.robot_id, identity.boot_id, identity.session_id))
    return RequestMeta(identity, frame.seq)


def authenticate(frame, callback):
    try:
        accepted = callback(frame)
    except Exception:
        accepted = False
    require(accepted is True)


def motion_valid(value):
    if value.opcode in ('drive', 'drive_speed'):
        limit = 100 if value.opcode == 'drive' else 20000
        require(abs(value.left) <= limit and abs(value.right) <= limit and 1 <= value.lease_ms <= 350)
        require(value.owner_id and value.authority_epoch and value.config_epoch and
                value.observed_state_id and value.active_hash != bytes(32))


@checked
def encode_request(value):
    if type(value) is navigation.Request:
        return value.kind, navigation_wire.encode_request(value)
    if type(value) is LifecycleRequest:
        return 14, lifecycle_wire.encode_request(value)
    if type(value) is ConfigRequest:
        return 9, config.encode_request(value)
    if type(value) is MotionRequest:
        motion_valid(value)
        opcode = next(k for k, name in OPS.items() if name == value.opcode)
        body = b''
        if opcode in (1, 3):
            body = struct.pack('<bbH' if opcode == 1 else '<hhH', value.left, value.right, value.lease_ms)
        elif opcode == 5:
            body = struct.pack('<BH', value.demand, value.lease_ms)
        return 5, MOTION.pack(opcode, bytes(32), value.owner_id, value.authority_epoch,
                             value.config_epoch, value.observed_state_id, value.active_hash) + body
    if type(value) is AuthorityRequest:
        return 10, AUTHORITY.pack(AUTH.index(value.action), bytes(32), value.owner_id,
                                 value.authority_epoch, value.config_epoch, value.lease_ms, value.active_hash)
    require(type(value) is WireReservation)
    body = bytes([len(value.path_id)]) + value.path_id.encode('ascii') + bytes([len(value.zones)])
    for zone in value.zones:
        body += bytes([len(zone)]) + zone.encode('ascii')
    return 12, RESERVATION.pack(RESERVE.index(value.action), value.coordinator_epoch,
        value.grant_id, value.owner_id, value.expires_us, len(body)) + body


@checked
def decode_request(frame, identity, auth):
    m = meta(frame, identity)
    raw = frame.payload
    if frame.kind in (15, 16, 17):
        value = navigation_wire.decode_request(frame.kind, raw, identity)
        authenticate(frame, auth)
        return value
    if frame.kind == 14:
        value = lifecycle_wire.decode_request(raw, identity)
        authenticate(frame, auth)
        return value
    if frame.kind == 9:
        return config.decode_request(frame, identity, auth)
    if frame.kind == 5:
        require(len(raw) >= MOTION.size)
        op, _, owner, epoch, revision, observation, digest = MOTION.unpack_from(raw)
        require(op in OPS and len(raw) == 93 + {0: 0, 1: 4, 2: 0, 3: 6, 5: 3}[op])
        body = {}
        if op in (1, 3):
            left, right, lease = struct.unpack('<bbH' if op == 1 else '<hhH', raw[93:])
            body = dict(left=left, right=right, lease_ms=lease)
        elif op == 5:
            demand, lease = struct.unpack('<BH', raw[93:]); require(demand in (0, 1))
            body = dict(demand=bool(demand), lease_ms=lease)
        value = MotionRequest(m, OPS[op], owner, epoch, revision, observation, digest, **body)
        motion_valid(value)
    elif frame.kind == 10:
        require(len(raw) == 87)
        action, _, owner, epoch, revision, lease, digest = AUTHORITY.unpack(raw)
        require(action < 3)
        value = AuthorityRequest(m, AUTH[action], owner, epoch, revision, lease, digest)
    else:
        require(frame.kind == 12 and len(raw) >= 39)
        action, epoch, grant, owner, expiry, size = RESERVATION.unpack_from(raw)
        require(action < 4 and size == len(raw) - 37 and size <= 1106)
        offset = 37
        def name():
            nonlocal offset
            n = raw[offset]; offset += 1
            require(1 <= n <= 64 and offset + n <= len(raw))
            result = raw[offset:offset+n].decode('ascii'); offset += n
            return result
        path = name(); count = raw[offset]; offset += 1; require(count <= 16)
        zones = tuple(name() for _ in range(count)); require(offset == len(raw))
        value = WireReservation(m, RESERVE[action], epoch, grant, owner, expiry, path, zones)
    authenticate(frame, auth)
    return value


@checked
def validate_measurement(kind, payload):
    require(type(payload) is bytes)
    if kind == 2:
        legacy.unpack_state(payload)
        require(payload[11] & ~3 == 0)
    elif kind == 7:
        legacy.unpack_imu(payload)
        require(all(math.isfinite(x) for x in legacy.IMU_DATA.unpack(payload)[1:11]))
    else:
        require(kind == 3 and len(payload) >= 23 and payload[0] < 3)
        p = payload[1:]
        require(p[0] == 1 and p[1] == 1 and p[11] in (16, 64) and 1 <= p[12] <= 4 and p[21] <= 32)
        require(len(p) == 22 + p[21] + p[11] * (9 + p[12] * 10))
    return payload


@checked
def encode_measurement(kind, payload, stamp, *, lifecycle=False):
    require(type(stamp) is SampleStamp)
    validate_measurement(kind, payload)
    require(len(payload) <= 4040)
    r = stamp.revision
    require(not lifecycle or stamp.native_epoch is not None)
    prefix = MEASUREMENT.pack(stamp.acquisition_id, stamp.acquired_us, r.config_epoch, r.calibration_revision, r.active_hash)
    if lifecycle:
        prefix += struct.pack("<Q", stamp.native_epoch)
    require(len(prefix) + len(payload) <= 4096)
    return prefix + payload


@checked
def encode_event(value):
    event_size(value)
    if type(value) is navigation.Event:
        return value.kind, navigation_wire.encode_event(value)
    if type(value) in (ReplayObservation, ReplayGap):
        return 13, replay.encode(value)
    if type(value) is PreOriginState:
        validate_measurement(2, value.payload)
        return 2, MEASUREMENT.pack(value.acquisition_id, value.acquired_us, 0, 0, bytes(32)) + bytes(8) + value.payload
    if type(value) is LifecycleEvent:
        return 14, lifecycle_wire.encode_event(value)
    if type(value) is ConfigResult:
        return 9, config.encode_result(value)
    if type(value) is CommandResult:
        require(value.result <= 4)
        return 4, legacy.ACK_DATA.pack(value.meta.command_seq, value.result)
    if type(value) is WireReservation:
        return encode_request(value)
    if type(value) is Sample:
        stamp = value.stamp
        return KINDS[value.kind], encode_measurement(KINDS[value.kind], value.payload,
            SampleStamp(stamp.acquisition_id, stamp.acquired_us, stamp.revision, stamp.native_epoch),
            lifecycle=stamp.native_epoch is not None)
    require(type(value) is Event)
    body = bytes([len(value.metrics)])
    for metric in value.metrics:
        body += struct.pack('<HQ', metric.id, metric.value & ((1 << 64) - 1))
    return 11, HEALTH.pack(value.category, value.reason, 0, value.sdk_code, value.event_id,
                           value.occurred_us, len(body)) + body


@checked
def decode_event(frame, identity, received_ns=None, *, lifecycle=False):
    m = meta(frame, identity)
    raw = frame.payload
    if frame.kind in (15, 16, 17):
        return replace(navigation_wire.decode_event(frame.kind, raw, identity), received_ns=received_ns)
    if frame.kind == 13:
        return replace(replay.decode(raw, identity), received_ns=received_ns)
    if frame.kind == 14:
        return replace(lifecycle_wire.decode_event(raw, identity), received_ns=received_ns)
    if frame.kind == 9:
        return config.decode_result(frame, identity)
    if frame.kind == 4:
        require(len(raw) == 5)
        seq, status = legacy.ACK_DATA.unpack(raw); require(status <= 4)
        return CommandResult(RequestMeta(identity, seq), status, received_ns)
    if frame.kind == 12:
        return decode_request(frame, identity, lambda _: True)
    if frame.kind in (2, 3, 7):
        prefix = 64 if lifecycle else 56
        require(len(raw) >= prefix)
        native_epoch = struct.unpack_from("<Q", raw, 56)[0] if lifecycle else None
        acquisition, acquired, epoch, calibration, digest = MEASUREMENT.unpack_from(raw)
        payload = validate_measurement(frame.kind, raw[prefix:])
        if lifecycle and native_epoch == 0:
            require(frame.kind == 2 and Revision(epoch, calibration, digest) == ZERO_REVISION)
            return PreOriginState(identity, acquisition, acquired, frame.uptime_ms, received_ns, payload)
        kind = next(k for k, n in KINDS.items() if n == frame.kind)
        sensor = payload[0] if frame.kind == 3 else 0
        stream = f'tof:{sensor}' if frame.kind == 3 else kind
        return Sample(Stamp(identity, stream, acquisition, acquired, frame.uptime_ms,
            received_ns, None, None, Revision(epoch, calibration, digest), native_epoch), sensor, kind, payload)
    require(frame.kind == 11 and len(raw) >= 29)
    category, reason, flags, sdk, event, occurred, size = HEALTH.unpack_from(raw)
    count = raw[28]
    require(flags == 0 and count <= 16 and size == 1 + 10 * count and len(raw) == 28 + size)
    metrics = []
    for i in range(count):
        key, value = struct.unpack_from('<HQ', raw, 29 + i * 10)
        if key not in (11, 12, 13) and value >= 1 << 63:
            value -= 1 << 64
        metrics.append(Metric(key, value))
    values = {v.id: v.value for v in metrics}; require(16 in values)
    value = Event(identity, event, occurred, received_ns, None, category, reason,
                  values[16], values.get(17), sdk, tuple(metrics))
    event_size(value)
    return value
