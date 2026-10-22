"""Immutable navigation records. Values alone confer no motion authority."""
from dataclasses import dataclass
from enum import IntEnum
import math

from .types import Code, Identity, Revision, require, uint


class Mode(IntEnum):
    PATH = 0
    ISOLATED_LOCAL = 1
    COORDINATED_LOCAL = 2


class Phase(IntEnum):
    IDLE = 0
    BOUND = 1
    TRACKING = 2
    HELD = 3
    COMPLETE = 4
    CANCELLED = 5
    LOCAL = 6


class Reason(IntEnum):
    NONE = 0
    MISSING_POLICY = 1
    STALE_SCOPE = 2
    EXPIRED = 3
    LOCAL_BLOCKED = 4
    DEVIATION = 5
    TAKEOVER = 6
    PARTITION = 7
    REPLACED = 8
    CANCELLED = 9
    STOPPED = 10
    MISSING_ANCHOR = 11
    GRANT_MISMATCH = 12
    OUTPUT_FULL = 13
    CLOCK = 14
    CONFLICT = 15


def octets(value, size, nonzero=True):
    require(type(value) is bytes and len(value) == size)
    require(not nonzero or any(value))


def positive(*values):
    for value in values:
        uint(value, 64)
        require(value != 0)


def revision(value):
    require(type(value) is Revision and value.config_epoch > 0 and value.calibration_revision > 0)
    octets(value.active_hash, 32)


@dataclass(frozen=True, slots=True)
class Header:
    identity: Identity
    request_id: bytes
    runtime_instance: bytes
    native_link: int

    def __post_init__(self):
        require(type(self.identity) is Identity)
        octets(self.request_id, 16)
        octets(self.runtime_instance, 16)
        uint(self.native_link, 64)


@dataclass(frozen=True, slots=True)
class Key:
    operation_id: bytes
    controller_generation: int
    controller_token: int

    def __post_init__(self):
        octets(self.operation_id, 16)
        positive(self.controller_generation, self.controller_token)


@dataclass(frozen=True, slots=True)
class Scope:
    operation_id: bytes
    revision: Revision
    native_reset: int
    native_odom: int
    sensor_generation: int
    host_origin: int
    host_odom: int
    controller_generation: int
    controller_token: int
    owner_id: int
    authority_epoch: int
    policy_digest: bytes
    anchor_id: bytes
    workspace_digest: bytes
    map_number: int
    selection_digest: bytes
    manifest_digest: bytes
    transform_digest: bytes
    coordinator_instance: bytes
    coordinator_epoch: int

    def __post_init__(self):
        octets(self.operation_id, 16)
        revision(self.revision)
        positive(self.native_reset, self.native_odom, self.sensor_generation,
                 self.host_origin, self.host_odom, self.controller_generation,
                 self.controller_token, self.owner_id, self.authority_epoch,
                 self.map_number, self.coordinator_epoch)
        octets(self.anchor_id, 16)
        octets(self.coordinator_instance, 16)
        for value in (self.policy_digest, self.workspace_digest, self.selection_digest,
                      self.manifest_digest, self.transform_digest):
            octets(value, 32)

    @property
    def key(self):
        return Key(self.operation_id, self.controller_generation, self.controller_token)


@dataclass(frozen=True, slots=True)
class Pose:
    x: float
    y: float
    yaw: float

    def __post_init__(self):
        for value in (self.x, self.y, self.yaw):
            require(type(value) is float and math.isfinite(value))


@dataclass(frozen=True, slots=True)
class Vertex:
    pose: Pose
    speed: float
    tolerance: float

    def __post_init__(self):
        require(type(self.pose) is Pose)
        for value in (self.speed, self.tolerance):
            require(type(value) is float and math.isfinite(value) and 1.401298464324817e-45 <= value <= 3.4028234663852886e38)


@dataclass(frozen=True, slots=True)
class Bind:
    operation_id: bytes
    revision: Revision
    native_reset: int
    host_origin: int
    host_odom: int
    expected_controller: int
    owner_id: int
    policy_digest: bytes
    coordinator_instance: bytes
    coordinator_epoch: int
    mode: Mode

    def __post_init__(self):
        octets(self.operation_id, 16)
        revision(self.revision)
        positive(self.native_reset, self.host_origin, self.host_odom, self.owner_id)
        uint(self.expected_controller, 64)
        require(type(self.mode) is Mode)
        isolated = self.mode is Mode.ISOLATED_LOCAL
        octets(self.policy_digest, 32, not isolated)
        octets(self.coordinator_instance, 16, not isolated)
        uint(self.coordinator_epoch, 64)
        if isolated:
            require(not any(self.policy_digest) and not any(self.coordinator_instance) and self.coordinator_epoch == 0)
        else:
            positive(self.coordinator_epoch)


@dataclass(frozen=True, slots=True)
class Anchor:
    key: Key
    revision: Revision
    native_reset: int
    host_origin: int
    host_odom: int

    def __post_init__(self):
        require(type(self.key) is Key)
        revision(self.revision)
        positive(self.native_reset, self.host_origin, self.host_odom)


@dataclass(frozen=True, slots=True)
class Segment:
    scope: Scope
    grant_id: bytes
    index: int
    deadline_us: int
    vertices: tuple[Vertex, ...]

    def __post_init__(self):
        require(type(self.scope) is Scope)
        octets(self.grant_id, 16)
        uint(self.index, 32)
        positive(self.deadline_us)
        require(type(self.vertices) is tuple and 1 <= len(self.vertices) <= 8)
        require(all(type(value) is Vertex for value in self.vertices))


@dataclass(frozen=True, slots=True)
class LocalStart:
    key: Key
    revision: Revision
    native_reset: int
    sensor_generation: int
    host_origin: int
    host_odom: int
    owner_id: int
    authority_epoch: int
    deadline_us: int
    exclusion_grant: bytes

    def __post_init__(self):
        require(type(self.key) is Key)
        revision(self.revision)
        positive(self.native_reset, self.sensor_generation, self.host_origin,
                 self.host_odom, self.owner_id, self.authority_epoch, self.deadline_us)
        octets(self.exclusion_grant, 16, False)


@dataclass(frozen=True, slots=True)
class Grant:
    scope: Scope
    grant_id: bytes
    index: int
    body_digest: bytes
    expires_us: int
    zones: tuple[bytes, ...]

    def __post_init__(self):
        require(type(self.scope) is Scope)
        octets(self.grant_id, 16)
        uint(self.index, 32)
        octets(self.body_digest, 32)
        positive(self.expires_us)
        require(type(self.zones) is tuple and len(self.zones) <= 16)
        for value in self.zones:
            octets(value, 16)
        require(len(set(self.zones)) == len(self.zones))


@dataclass(frozen=True, slots=True)
class GrantKey:
    key: Key
    grant_id: bytes

    def __post_init__(self):
        require(type(self.key) is Key)
        octets(self.grant_id, 16)


@dataclass(frozen=True, slots=True)
class Inspect:
    pass


REQUEST_TYPES = {
    (15, 0): Bind, (15, 1): Anchor, (15, 2): Segment, (15, 3): Key, (15, 4): Key,
    (16, 0): LocalStart, (16, 1): Key, (16, 2): Key,
    (17, 0): Grant, (17, 1): GrantKey, (17, 2): GrantKey, (15, 5): Inspect,
}


@dataclass(frozen=True, slots=True)
class Request:
    kind: int
    subtype: int
    header: Header
    body: Bind | Anchor | Segment | Key | LocalStart | Grant | GrantKey | Inspect

    def __post_init__(self):
        uint(self.kind, 8)
        uint(self.subtype, 8)
        require(type(self.header) is Header)
        require(REQUEST_TYPES.get((self.kind, self.subtype)) is type(self.body))
        if type(self.body) is not Inspect:
            positive(self.header.native_link)
        if (self.kind, self.subtype) in ((15, 3), (16, 1), (17, 1)):
            key = self.body.key if type(self.body) is GrantKey else self.body
            require(self.header.request_id != key.operation_id)


@dataclass(frozen=True, slots=True)
class Bound:
    key: Key
    authority_epoch: int
    native_reset: int
    native_odom: int
    sensor_generation: int

    def __post_init__(self):
        require(type(self.key) is Key)
        positive(self.authority_epoch, self.native_reset, self.native_odom, self.sensor_generation)


@dataclass(frozen=True, slots=True)
class Inspected:
    controller_generation: int

    def __post_init__(self):
        uint(self.controller_generation, 64)


@dataclass(frozen=True, slots=True)
class Anchored:
    key: Key
    anchor_id: bytes
    revision: Revision
    native_reset: int
    native_odom: int
    sensor_generation: int
    host_origin: int
    host_odom: int
    state_id: int
    acquired_us: int
    serialized_ms: int
    state_body: bytes
    pose: Pose

    def __post_init__(self):
        require(type(self.key) is Key and type(self.pose) is Pose)
        octets(self.anchor_id, 16)
        revision(self.revision)
        positive(self.native_reset, self.native_odom, self.sensor_generation,
                 self.host_origin, self.host_odom, self.state_id, self.acquired_us)
        uint(self.serialized_ms, 32)
        octets(self.state_body, 20, False)
        require(all(value <= 100 or value >= 156 for value in self.state_body[8:10]))
        require(self.state_body[11] & ~3 == 0)


@dataclass(frozen=True, slots=True)
class Status:
    key: Key
    original_session: int
    phase: Phase
    reason: Reason
    index: int = 0
    grant_id: bytes = bytes(16)
    deadline_us: int = 0
    state_id: int = 0
    acquired_us: int = 0
    pose: Pose = Pose(0.0, 0.0, 0.0)

    def __post_init__(self):
        require(type(self.key) is Key and type(self.phase) is Phase and type(self.reason) is Reason)
        uint(self.original_session, 32)
        require(self.original_session != 0)
        uint(self.index, 32)
        octets(self.grant_id, 16, False)
        for value in (self.deadline_us, self.state_id, self.acquired_us):
            uint(value, 64)
        require(type(self.pose) is Pose and bool(self.state_id) == bool(self.acquired_us))
        if self.phase is Phase.COMPLETE:
            positive(self.state_id, self.acquired_us)
        if self.phase in (Phase.TRACKING, Phase.LOCAL, Phase.COMPLETE):
            positive(self.deadline_us)
        if not self.state_id:
            require(self.pose == Pose(0.0, 0.0, 0.0))


@dataclass(frozen=True, slots=True)
class Event:
    kind: int
    subtype: int
    header: Header
    code: Code | None
    reason: Reason
    body: Bound | Anchored | Status | Inspected | None = None
    received_ns: int | None = None

    def __post_init__(self):
        uint(self.kind, 8)
        uint(self.subtype, 8)
        require(type(self.header) is Header and type(self.reason) is Reason)
        positive(self.header.native_link)
        require(self.code is None or type(self.code) is Code)
        if self.received_ns is not None:
            uint(self.received_ns, 64)
        require((self.kind == 15 and 128 <= self.subtype <= 134) or
                (self.kind == 16 and 128 <= self.subtype <= 131) or
                (self.kind == 17 and 128 <= self.subtype <= 130))
        expected = {(15, 128): Bound, (15, 129): Anchored, (15, 134): Inspected}.get((self.kind, self.subtype), Status)
        require(type(self.body) is expected if self.code is None else self.body is None)
        if type(self.body) is Status:
            require(self.body.reason is self.reason)
        if (self.kind, self.subtype) in ((15, 131), (16, 129), (17, 129)) and self.body is not None:
            require(self.header.request_id != self.body.key.operation_id)

    @property
    def delivery_identity(self):
        return self.header.identity

    @property
    def operation_identity(self):
        if type(self.body) is Status:
            return Identity(self.header.identity.robot_id, self.header.identity.boot_id, self.body.original_session)
        return self.header.identity if type(self.body) in (Bound, Anchored) else None

    def names_operation(self, source: Header, key: Key) -> bool:
        return (type(self.body) in (Bound, Anchored, Status) and
                self.operation_identity == source.identity and
                self.header.runtime_instance == source.runtime_instance and
                self.header.native_link == source.native_link and self.body.key == key)


REQUEST_PREFIX = 73
EVENT_PREFIX = 43
SCOPE_BYTES = 336
KEY_BYTES = 32
MAX_REQUEST = 726
MAX_EVENT = 235
MAX_SEGMENT_US = 350_000
MAX_LOCAL_US = 60_000_000
RECENT_RESULTS = 8
