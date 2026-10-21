"""Inert credential-free feature values. No wire parsing, admission or activation.

Payloads are immutable exact legacy bytes; full wire parsing belongs to policy.
Size accounting includes the v2 envelope and measurement/diagnostic metadata.
"""
from dataclasses import dataclass, field
import math
from typing import Awaitable, Callable
from .types import (Identity, BootIdentity, Revision, Stamp, Pose2, Velocity, Result,
                    Code, Error, uint, sint, finite, require, identifier, octets, collection, LegacyIdentity)
from .contracts import Frame, decode_offer
from .lifecycle import LifecycleRequest, LifecycleEvent, PreOriginState, EVENT_SIZES
from .replay import ReplayObservation, ReplayGap
from .navigation import Request as NavigationRequest, Event as NavigationEvent
from . import navigation_wire

ZERO_HASH = bytes(32)


def hash_value(value):
    octets(value, 32, 32)


@dataclass(frozen=True, slots=True)
class RequestMeta:
    identity: Identity; command_seq: int
    def __post_init__(self):
        require(type(self.identity) is Identity); uint(self.command_seq, 32)


@dataclass(frozen=True, slots=True)
class ConfigRequest:
    meta: RequestMeta; action: str; transaction_id: int
    total_bytes: int = 0; schema_version: int = 0; hash: bytes = ZERO_HASH
    offset: int = 0; data: bytes = b''
    def __post_init__(self):
        require(type(self.meta) is RequestMeta); uint(self.transaction_id, 64)
        require(self.transaction_id != 0 and type(self.action) is str and self.action in ('begin', 'chunk', 'commit', 'abort'))
        uint(self.total_bytes, 32); uint(self.schema_version, 32); uint(self.offset, 32)
        hash_value(self.hash); octets(self.data, 4051)
        require((1 <= self.total_bytes <= 65536 and self.schema_version == 1) if self.action == 'begin'
                else self.total_bytes == self.schema_version == 0)
        require((0 < len(self.data) and self.offset + len(self.data) <= 65536) if self.action == 'chunk'
                else self.offset == 0 and not self.data)
        require(self.action in ('begin', 'commit') or self.hash == ZERO_HASH)


@dataclass(frozen=True, slots=True)
class AuthorityRequest:
    meta: RequestMeta; action: str; owner_id: int; authority_epoch: int
    config_epoch: int; lease_ms: int; active_hash: bytes
    def __post_init__(self):
        require(type(self.meta) is RequestMeta and type(self.action) is str and self.action in ('acquire', 'renew', 'release'))
        uint(self.owner_id, 64); uint(self.authority_epoch, 64); uint(self.config_epoch, 32); uint(self.lease_ms, 16)
        hash_value(self.active_hash); require(self.owner_id != 0 and self.config_epoch != 0)
        require((self.authority_epoch == 0) == (self.action == 'acquire'))


@dataclass(frozen=True, slots=True)
class MotionRequest:
    meta: RequestMeta; opcode: str; owner_id: int; authority_epoch: int
    config_epoch: int; observed_state_id: int; active_hash: bytes
    left: int = 0; right: int = 0; lease_ms: int = 0; demand: bool = False
    def __post_init__(self):
        require(type(self.meta) is RequestMeta and type(self.opcode) is str and self.opcode in ('welcome', 'drive', 'drive_speed', 'stop', 'sensors'))
        for value in (self.owner_id, self.authority_epoch, self.observed_state_id): uint(value, 64)
        uint(self.config_epoch, 32); uint(self.lease_ms, 16); hash_value(self.active_hash)
        sint(self.left, 16 if self.opcode == 'drive_speed' else 8); sint(self.right, 16 if self.opcode == 'drive_speed' else 8)
        require(type(self.demand) is bool and (self.opcode == 'sensors' or not self.demand))
        require(self.opcode in ('drive', 'drive_speed') or self.left == self.right == 0)
        require(self.opcode not in ('welcome', 'stop') or self.lease_ms == 0)


@dataclass(frozen=True, slots=True)
class WireReservation:
    meta: RequestMeta; action: str; coordinator_epoch: int; grant_id: int
    owner_id: int; expires_us: int; path_id: str; zones: tuple[str, ...]
    def __post_init__(self):
        require(type(self.meta) is RequestMeta and type(self.action) is str and self.action in ('request', 'grant', 'release', 'deny'))
        for value in (self.coordinator_epoch, self.grant_id, self.owner_id, self.expires_us): uint(value, 64)
        require(self.coordinator_epoch != 0 and self.owner_id != 0); identifier(self.path_id)
        zones = collection(self.zones, 16)
        for zone in zones: identifier(zone)
        require(len(set(zones)) == len(zones) and (self.action != 'deny' or not zones))
        require((self.grant_id == self.expires_us == 0) if self.action in ('request', 'deny') else self.grant_id != 0)
        object.__setattr__(self, 'zones', zones)


@dataclass(frozen=True, slots=True)
class CommandResult:
    meta: RequestMeta; result: int
    received_ns: int | None = None
    def __post_init__(self):
        require(type(self.meta) is RequestMeta); uint(self.result, 8)
        if self.received_ns is not None: uint(self.received_ns, 64)


@dataclass(frozen=True, slots=True)
class ConfigResult:
    meta: RequestMeta; transaction_id: int; result: int; revision: Revision; requested_hash: bytes
    def __post_init__(self):
        require(type(self.meta) is RequestMeta and type(self.revision) is Revision)
        uint(self.transaction_id, 64); uint(self.result, 8); hash_value(self.requested_hash)
        require(self.transaction_id != 0 and self.result <= 8)
        # This record conveys the owner's result; construction performs no persistence.
        require(self.result != 0 or (self.revision.config_epoch != 0 and self.revision.active_hash != ZERO_HASH and self.revision.active_hash == self.requested_hash))


@dataclass(frozen=True, slots=True)
class SampleStamp:
    acquisition_id: int; acquired_us: int; revision: Revision
    native_epoch: int | None = None
    def __post_init__(self):
        uint(self.acquisition_id, 64); uint(self.acquired_us, 64)
        require(self.acquisition_id != 0 and type(self.revision) is Revision)
        if self.native_epoch is not None:
            uint(self.native_epoch, 64); require(self.native_epoch != 0)


@dataclass(frozen=True, slots=True)
class StateSample:
    encoder_left: int; encoder_right: int; pwm_left: int; pwm_right: int; stamp: SampleStamp
    def __post_init__(self):
        for value in (self.encoder_left, self.encoder_right, self.pwm_left, self.pwm_right): sint(value, 32)
        require(type(self.stamp) is SampleStamp)


@dataclass(frozen=True, slots=True)
class Sample:
    stamp: Stamp; sensor_id: int; kind: str; payload: bytes
    def __post_init__(self):
        require(type(self.stamp) is Stamp and type(self.kind) is str and self.kind in ('state', 'tof', 'imu')); uint(self.sensor_id, 8)
        require(self.sensor_id < 3 if self.kind == 'tof' else self.sensor_id == 0)
        require(self.stamp.stream == (f'tof:{self.sensor_id}' if self.kind == 'tof' else self.kind)); octets(self.payload, 4096)
        require(len(self.payload) == 20 if self.kind == 'state' else len(self.payload) == 45 if self.kind == 'imu' else len(self.payload) > 0 and self.payload[0] == self.sensor_id)


def positive_semidefinite(m):
    # Preserve original symmetry/signs; global normalization can erase small terms.
    if m[1] != m[3] or m[2] != m[6] or m[5] != m[7] or min(m[0], m[4], m[8]) < 0:
        return False
    correlations = []
    for a, b, cross in ((m[0], m[4], m[1]), (m[0], m[8], m[2]), (m[4], m[8], m[5])):
        if cross == 0:
            correlations.append((0., 0)); continue
        if a == 0 or b == 0:
            return False
        ma, ea = math.frexp(a); mb, eb = math.frexp(b); mc, ec = math.frexp(cross)
        coefficient = mc / math.sqrt(ma * mb) / (math.sqrt(2.) if (ea + eb) % 2 else 1.)
        mantissa, exponent = math.frexp(coefficient)
        exponent += ec - (ea + eb) // 2
        if exponent > 1 or (exponent == 1 and abs(mantissa) > .5):
            return False
        correlations.append((mantissa, exponent))
    a, b, c = [math.ldexp(x, e) for x, e in correlations]
    # Perfect correlation requires equality even when another term underflows.
    for pivot, left, right in ((a, 1, 2), (b, 0, 2), (c, 0, 1)):
        if abs(pivot) == 1:
            lm, le = correlations[left]; rm, re = correlations[right]
            return le == re and rm == pivot * lm
    return abs(c - a*b) <= math.sqrt((1-a)*(1+a)) * math.sqrt((1-b)*(1+b))


@dataclass(frozen=True, slots=True)
class Estimate:
    stamp: Stamp; odom_epoch: int; pose: Pose2; velocity: Velocity
    covariance: tuple[float, ...]; status: str
    def __post_init__(self):
        require(type(self.stamp) is Stamp and type(self.pose) is Pose2 and type(self.velocity) is Velocity)
        uint(self.odom_epoch, 64); require(type(self.status) is str and self.status in ('ready', 'gap', 'uncertain', 'unconfigured'))
        values = collection(self.covariance, 9); require(len(values) == 9)
        for value in values: finite(value)
        require(positive_semidefinite(values))
        object.__setattr__(self, 'covariance', values)


@dataclass(frozen=True, slots=True)
class Metric:
    id: int; value: int
    def __post_init__(self):
        uint(self.id, 16); require(1 <= self.id <= 17)
        uint(self.value, 64) if self.id in (11, 12, 13) else sint(self.value, 64)


@dataclass(frozen=True, slots=True)
class Event:
    identity: Identity | BootIdentity; event_id: int; occurred_us: int
    received_ns: int | None; utc_ns: int | None; category: int; reason: int
    source: int; reset_reason: int | None; sdk_code: int; metrics: tuple[Metric, ...]
    def __post_init__(self):
        require(type(self.identity) in (Identity, BootIdentity)); uint(self.event_id, 64); uint(self.occurred_us, 64)
        require(self.event_id != 0); sint(self.sdk_code, 32)
        for value in (self.received_ns, self.utc_ns):
            if value is not None: uint(value, 64)
        if self.reset_reason is not None: sint(self.reset_reason, 32)
        for value, limit in ((self.category, 7), (self.reason, 10), (self.source, 8)):
            uint(value, 8); require(value <= limit)
        metrics = collection(self.metrics, 16); require(all(type(m) is Metric for m in metrics))
        require(len({m.id for m in metrics}) == len(metrics))
        require(all(m.id != 16 or m.value == self.source for m in metrics))
        require(all(m.id != 17 or m.value == self.reset_reason for m in metrics))
        object.__setattr__(self, 'metrics', metrics)


FeatureRequest = ConfigRequest | AuthorityRequest | MotionRequest | WireReservation | LifecycleRequest | NavigationRequest
FeatureEvent = CommandResult | ConfigResult | Event | Sample | WireReservation | LifecycleEvent | PreOriginState | ReplayObservation | ReplayGap | NavigationEvent


def event_size(event):
    """Exact v2 frame size, or invalid if not a wire-representable event."""
    if type(event) is NavigationEvent: return 34 + len(navigation_wire.encode_event(event))
    if type(event) is ReplayObservation: return 130 + len(event.payload)
    if type(event) is ReplayGap: return 162
    if type(event) is PreOriginState: return 118
    if type(event) is LifecycleEvent: return 34 + EVENT_SIZES[("time", "reset", "status", "epoch").index(event.kind)]
    if type(event) is CommandResult: return 39
    if type(event) is ConfigResult: return 116
    if type(event) is WireReservation: return 73 + len(event.path_id) + sum(1 + len(z) for z in event.zones)
    if type(event) is Sample:
        require(type(event.stamp.identity) is Identity and event.stamp.acquired_us is not None and event.stamp.revision is not None)
        require(len(event.payload) <= 4040)
        return 90 + len(event.payload) + (8 if event.stamp.native_epoch is not None else 0)
    require(type(event) is Event and type(event.identity) is Identity)
    require(any(m.id == 16 for m in event.metrics))
    if event.category == 5 and event.reason == 9: require({11, 12, 13, 14, 15} <= {m.id for m in event.metrics})
    return 63 + 10 * len(event.metrics)


@dataclass(frozen=True, slots=True)
class FeatureReplyBuffer:
    events: tuple[FeatureEvent, ...] = ()
    def __post_init__(self):
        events = collection(self.events, 8); require(sum(event_size(e) for e in events) <= 4096)
        object.__setattr__(self, 'events', events)
    @property
    def count(self): return len(self.events)
    @property
    def used_bytes(self): return sum(event_size(e) for e in self.events)


@dataclass(frozen=True, slots=True)
class Action:
    kind: str; frame: Frame | None = field(default=None, repr=False); event: FeatureEvent | None = None
    def __post_init__(self):
        require(type(self.kind) is str and self.kind in ('send', 'stop', 'defer_start', 'resume_start', 'set_version', 'close', 'deliver'))
        require((self.frame is not None) == (self.kind in ('send', 'set_version')))
        require((self.event is not None) == (self.kind == 'deliver'))
        if self.frame is not None:
            require(type(self.frame) is Frame); self.frame.encode()
            if self.kind == 'set_version':
                require(self.frame.version == 2 and self.frame.kind == 8)
                offer = decode_offer(self.frame.payload); require(offer.min_version == offer.max_version == 2)
        if self.event is not None: event_size(self.event)
    @property
    def encoded_bytes(self): return len(self.frame.encode()) if self.frame else event_size(self.event) if self.event else 0


@dataclass(frozen=True, slots=True)
class Disposition:
    mode: str = 'legacy'; actions: tuple[Action, ...] = (); dispatch_legacy: bool = True
    def __post_init__(self):
        require(type(self.mode) is str and self.mode in ('legacy', 'negotiating', 'active', 'closed') and type(self.dispatch_legacy) is bool)
        actions = collection(self.actions, 8); require(all(type(a) is Action for a in actions))
        require(sum(a.encoded_bytes for a in actions) <= 4096); object.__setattr__(self, 'actions', actions)


def unsupported(*_): return Error(Code.UNSUPPORTED)
def absent(*_): return None


@dataclass(frozen=True, slots=True)
class FeatureHooks:
    control: Callable[[ConfigRequest | AuthorityRequest | MotionRequest], Result[tuple[FeatureEvent, ...]] | Awaitable[Result[tuple[FeatureEvent, ...]]]] = unsupported
    navigation: Callable[[WireReservation], Result[tuple[FeatureEvent, ...]] | Awaitable[Result[tuple[FeatureEvent, ...]]]] = unsupported
    received: Callable[[FeatureEvent], Result[None] | Awaitable[Result[None]]] = unsupported
    read_revision: Callable[[], Revision | None] = absent
    capture_state: Callable[[], Result[StateSample]] = unsupported
    sample_stamp: Callable[[int, int, int], SampleStamp | None] = absent
    lifecycle_ready: Callable[[], bool] = lambda: False
    def __post_init__(self):
        require(all(callable(getattr(self, name)) for name in self.__dataclass_fields__))


@dataclass(frozen=True, slots=True)
class Record:
    """Immutable owner-redacted observation envelope; no persistence implied."""
    identity: Identity | LegacyIdentity
    stamp: Stamp
    event: str
    payload: bytes
    revision: Revision | None
    reset_epoch: int

    def __post_init__(self):
        require(type(self.identity) in (Identity, LegacyIdentity) and type(self.stamp) is Stamp)
        require(self.identity == self.stamp.identity and self.revision == self.stamp.revision)
        require(self.revision is None or type(self.revision) is Revision)
        self.identity.__post_init__(); self.stamp.__post_init__()
        if self.revision is not None: self.revision.__post_init__()
        identifier(self.event); octets(self.payload, 65536); uint(self.reset_epoch, 64)
