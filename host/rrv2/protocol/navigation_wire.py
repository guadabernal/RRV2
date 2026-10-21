"""Exact navigation payloads. Session admission authenticates credential bytes."""
import hashlib
import struct

from .contracts import ContractError
from .types import Revision, require
from . import navigation as n

REVISION = struct.Struct('<II32s')
KEY = struct.Struct('<16sQQ')
POSE = struct.Struct('<ddd')
VERTEX = struct.Struct('<dddff')
SCOPE = struct.Struct('<16sII32s9Q32s16s32sQ32s32s32s16sQ')
Q = struct.Struct('<B32s16s16sQ')
E = struct.Struct('<B16s16sQBB')
CODES = (None, *n.Code)
FIXED_REQUESTS = {(15, 0): 226, (15, 1): 169, (15, 3): 105, (15, 4): 105, (15, 5): 73,
                  (16, 0): 217, (16, 1): 105, (16, 2): 105, (17, 1): 121, (17, 2): 121}
assert (Q.size, E.size, SCOPE.size, KEY.size, VERTEX.size) == (73, 43, 336, 32, 32)


def request_size(kind, raw):
    require(type(raw) is bytes and bool(raw))
    tag = kind, raw[0]
    if tag == (15, 2):
        require(len(raw) >= 438 and 1 <= raw[437] <= 8)
        return 438 + 32 * raw[437]
    if tag == (17, 0):
        require(len(raw) >= 470 and raw[469] <= 16)
        return 470 + 16 * raw[469]
    require(tag in FIXED_REQUESTS)
    return FIXED_REQUESTS[tag]


def _revision(v):
    return REVISION.pack(v.config_epoch, v.calibration_revision, v.active_hash)


def _key(v):
    return KEY.pack(v.operation_id, v.controller_generation, v.controller_token)


def _pose(v):
    return POSE.pack(v.x, v.y, v.yaw)


def _scope(v):
    return SCOPE.pack(v.operation_id, v.revision.config_epoch, v.revision.calibration_revision,
                      v.revision.active_hash, v.native_reset, v.native_odom, v.sensor_generation,
                      v.host_origin, v.host_odom, v.controller_generation, v.controller_token,
                      v.owner_id, v.authority_epoch, v.policy_digest, v.anchor_id,
                      v.workspace_digest, v.map_number, v.selection_digest, v.manifest_digest,
                      v.transform_digest, v.coordinator_instance, v.coordinator_epoch)


def encode_request(v):
    require(type(v) is n.Request)
    h, b = v.header, v.body
    raw = Q.pack(v.subtype, bytes(32), h.request_id, h.runtime_instance, h.native_link)
    if type(b) is n.Bind:
        raw += b.operation_id + _revision(b.revision)
        raw += struct.pack('<5Q32s16sQB', b.native_reset, b.host_origin, b.host_odom,
                           b.expected_controller, b.owner_id, b.policy_digest,
                           b.coordinator_instance, b.coordinator_epoch, b.mode)
    elif type(b) is n.Anchor:
        raw += _key(b.key) + _revision(b.revision)
        raw += struct.pack('<3Q', b.native_reset, b.host_origin, b.host_odom)
    elif type(b) is n.Segment:
        raw += _scope(b.scope) + struct.pack('<16sIQB', b.grant_id, b.index, b.deadline_us, len(b.vertices))
        for p in b.vertices:
            raw += VERTEX.pack(p.pose.x, p.pose.y, p.pose.yaw, p.speed, p.tolerance)
    elif type(b) is n.LocalStart:
        raw += _key(b.key) + _revision(b.revision)
        raw += struct.pack('<7Q16s', b.native_reset, b.sensor_generation, b.host_origin,
                           b.host_odom, b.owner_id, b.authority_epoch, b.deadline_us, b.exclusion_grant)
    elif type(b) is n.Grant:
        raw += _scope(b.scope) + struct.pack('<16sI32sQB', b.grant_id, b.index, b.body_digest,
                                            b.expires_us, len(b.zones)) + b''.join(b.zones)
    elif type(b) is n.GrantKey:
        raw += _key(b.key) + b.grant_id
    elif type(b) is n.Key:
        raw += _key(b)
    require(len(raw) == request_size(v.kind, raw))
    return raw


class _Reader:
    def __init__(self, raw, offset):
        self.raw, self.offset = raw, offset

    def unpack(self, layout):
        layout = struct.Struct(layout) if type(layout) is str else layout
        result = layout.unpack_from(self.raw, self.offset)
        self.offset += layout.size
        return result

    def key(self):
        return n.Key(*self.unpack(KEY))

    def revision(self):
        return Revision(*self.unpack(REVISION))

    def scope(self):
        v = self.unpack(SCOPE)
        return n.Scope(v[0], Revision(*v[1:4]), *v[4:])


def decode_request(kind, raw, identity):
    try:
        require(len(raw) == request_size(kind, raw))
        subtype, _, request_id, runtime, link = Q.unpack_from(raw)
        header, r = n.Header(identity, request_id, runtime, link), _Reader(raw, Q.size)
        tag = kind, subtype
        if tag == (15, 0):
            operation_id, = r.unpack('<16s')
            rev = r.revision()
            values = r.unpack('<5Q32s16sQB')
            body = n.Bind(operation_id, rev, *values[:-1], n.Mode(values[-1]))
        elif tag == (15, 1):
            body = n.Anchor(r.key(), r.revision(), *r.unpack('<3Q'))
        elif tag == (15, 2):
            scope = r.scope()
            grant, index, deadline, count = r.unpack('<16sIQB')
            points = []
            for _ in range(count):
                x, y, yaw, speed, tolerance = r.unpack(VERTEX)
                points.append(n.Vertex(n.Pose(x, y, yaw), speed, tolerance))
            body = n.Segment(scope, grant, index, deadline, tuple(points))
        elif tag == (16, 0):
            body = n.LocalStart(r.key(), r.revision(), *r.unpack('<7Q16s'))
        elif tag == (17, 0):
            scope = r.scope()
            grant, index, digest, expires, count = r.unpack('<16sI32sQB')
            body = n.Grant(scope, grant, index, digest, expires,
                           tuple(r.unpack('<16s')[0] for _ in range(count)))
        elif kind == 17:
            body = n.GrantKey(r.key(), r.unpack('<16s')[0])
        elif tag == (15, 5):
            body = n.Inspect()
        else:
            body = r.key()
        require(r.offset == len(raw))
        return n.Request(kind, subtype, header, body)
    except (ValueError, TypeError, IndexError, struct.error, OverflowError):
        raise ContractError('invalid navigation request') from None


def body_digest(v):
    require(type(v) is n.Request and type(v.body) in (n.Segment, n.LocalStart))
    raw = encode_request(v)
    return hashlib.sha256(bytes((v.kind, v.subtype)) + raw[49:73] + raw[73:]).digest()


def encode_event(v):
    require(type(v) is n.Event)
    h, b = v.header, v.body
    raw = E.pack(v.subtype, h.request_id, h.runtime_instance, h.native_link, CODES.index(v.code), v.reason)
    if b is None:
        return raw
    if type(b) is n.Inspected:
        return raw + struct.pack('<Q', b.controller_generation)
    raw += _key(b.key)
    if type(b) is n.Bound:
        raw += struct.pack('<4Q', b.authority_epoch, b.native_reset, b.native_odom, b.sensor_generation)
    elif type(b) is n.Anchored:
        raw += b.anchor_id + _revision(b.revision)
        raw += struct.pack('<7QI20s', b.native_reset, b.native_odom, b.sensor_generation,
                           b.host_origin, b.host_odom, b.state_id, b.acquired_us,
                           b.serialized_ms, b.state_body) + _pose(b.pose)
    else:
        raw += struct.pack('<IBBI16s3Q', b.original_session, b.phase, b.reason, b.index, b.grant_id,
                           b.deadline_us, b.state_id, b.acquired_us) + _pose(b.pose)
    require(len(raw) == (107 if type(b) is n.Bound else 235 if type(b) is n.Anchored else 149))
    return raw


def decode_event(kind, raw, identity):
    try:
        require(type(raw) is bytes and E.size <= len(raw) <= n.MAX_EVENT)
        subtype, request_id, runtime, link, code, reason = E.unpack_from(raw)
        header = n.Header(identity, request_id, runtime, link)
        r, body = _Reader(raw, E.size), None
        if code == 0:
            if (kind, subtype) == (15, 134):
                body = n.Inspected(*r.unpack('<Q'))
            elif (kind, subtype) == (15, 128):
                key = r.key()
                body = n.Bound(key, *r.unpack('<4Q'))
            elif (kind, subtype) == (15, 129):
                key = r.key()
                anchor, = r.unpack('<16s')
                rev = r.revision()
                body = n.Anchored(key, anchor, rev, *r.unpack('<7QI20s'), n.Pose(*r.unpack(POSE)))
            else:
                key = r.key()
                session, phase, why, index, grant, deadline, state, acquired = r.unpack('<IBBI16s3Q')
                body = n.Status(key, session, n.Phase(phase), n.Reason(why), index, grant,
                                deadline, state, acquired, n.Pose(*r.unpack(POSE)))
        require(r.offset == len(raw))
        return n.Event(kind, subtype, header, CODES[code], n.Reason(reason), body)
    except (ValueError, TypeError, IndexError, struct.error, OverflowError):
        raise ContractError('invalid navigation event') from None
