"""Single-writer corridor reservations. A grant alone cannot authorize motion."""
from dataclasses import dataclass, replace
from typing import Protocol

from rrv2.protocol.types import Code, Error, Identity, Ok, Stamp, finite, identifier, require, uint
from rrv2.runtime.timing import Timing
from .planning_values import OriginScope, fixed_bytes


@dataclass(frozen=True, slots=True)
class ReservationSpace:
    frame: str
    proof: bytes
    width: int
    height: int
    x0_m: float = 0.
    y0_m: float = 0.
    resolution_m: float = .05

    def __post_init__(self):
        identifier(self.frame)
        fixed_bytes(self.proof, 32)
        require(all(type(n) is int and 1 <= n <= 256 for n in (self.width, self.height)))
        for value in (self.x0_m, self.y0_m, self.resolution_m):
            finite(value)
        require(.005 <= self.resolution_m <= 1)


@dataclass(frozen=True, slots=True)
class Envelope:
    """Complete conservative occupied cells, including swept edges and stopping reach."""
    space: ReservationSpace
    cells: bytes

    def __post_init__(self):
        require(type(self.space) is ReservationSpace)
        require(type(self.cells) is bytes and len(self.cells) == self.space.width * self.space.height)
        require(any(self.cells) and all(c <= 1 for c in self.cells))

    def union(self, other):
        require(type(other) is Envelope and other.space == self.space)
        return Envelope(self.space, bytes(a | b for a, b in zip(self.cells, other.cells)))

    def intersects(self, other):
        require(type(other) is Envelope and other.space == self.space)
        return any(a & b for a, b in zip(self.cells, other.cells))


@dataclass(frozen=True, slots=True)
class CoordinatorIdentity:
    instance: bytes
    epoch: int

    def __post_init__(self):
        fixed_bytes(self.instance, 16)
        uint(self.epoch, 64)
        require(self.epoch > 0)


@dataclass(frozen=True, slots=True)
class Authorization:
    coordinator: CoordinatorIdentity
    source: Identity
    origin: OriginScope
    generation: int
    id: bytes
    timing: Timing

    def __post_init__(self):
        require(type(self.coordinator) is CoordinatorIdentity and type(self.source) is Identity)
        require(type(self.origin) is OriginScope and type(self.timing) is Timing)
        uint(self.generation, 64)
        require(self.generation > 0)
        fixed_bytes(self.id, 16)


@dataclass(frozen=True, slots=True)
class IntentKey:
    authorization: Authorization
    operation: bytes

    def __post_init__(self):
        require(type(self.authorization) is Authorization)
        fixed_bytes(self.operation, 16)


@dataclass(frozen=True, slots=True)
class OccupancyEvidence:
    """Original STATE and origin bound to an in-process Timing owner by identity.

    The supplied lower bound must remain conservative under its current anchors.
    The envelope validity deadline is supplied by the trusted evidence producer.
    """
    stamp: Stamp
    envelope: Envelope
    stopped: bool
    proven_after_ns: int
    valid_until_ns: int
    proof: bytes
    origin: OriginScope
    timing: Timing

    def __post_init__(self):
        require(type(self.stamp) is Stamp and type(self.stamp.identity) is Identity)
        require(self.stamp.stream == 'state' and self.stamp.acquired_us is not None)
        require(self.stamp.received_ns is not None and self.stamp.revision is not None)
        require(type(self.envelope) is Envelope and type(self.stopped) is bool)
        require(type(self.origin) is OriginScope and type(self.timing) is Timing)
        uint(self.proven_after_ns, 64)
        uint(self.valid_until_ns, 64)
        require(self.proven_after_ns <= self.stamp.received_ns <= self.valid_until_ns)
        fixed_bytes(self.proof, 32)


@dataclass(frozen=True, slots=True)
class ReservationIntent:
    key: IntentKey
    capture_key: bytes
    corridor: Envelope
    holding: Envelope
    priority: int
    expires_ns: int
    wait_until_ns: int
    required_capabilities: tuple[str, ...] = ()

    def __post_init__(self):
        require(type(self.key) is IntentKey)
        fixed_bytes(self.capture_key, 32)
        require(type(self.corridor) is Envelope and type(self.holding) is Envelope)
        require(self.corridor.space == self.holding.space)
        uint(self.priority, 8)
        uint(self.expires_ns, 64)
        uint(self.wait_until_ns, 64)
        capabilities(self.required_capabilities)


def capabilities(value):
    require(type(value) is tuple and len(value) <= 32 and len(set(value)) == len(value))
    for item in value:
        identifier(item)


@dataclass(frozen=True, slots=True)
class GrantKey:
    coordinator: CoordinatorIdentity
    serial: int
    intent: IntentKey

    def __post_init__(self):
        require(type(self.coordinator) is CoordinatorIdentity and type(self.intent) is IntentKey)
        uint(self.serial, 64)
        require(self.serial > 0)


@dataclass(frozen=True, slots=True)
class ReservationGrant:
    key: GrantKey
    capture_key: bytes
    envelope: Envelope
    issued_ns: int
    expires_ns: int


@dataclass(frozen=True, slots=True)
class Decision:
    key: IntentKey
    phase: str
    reason: str
    grant: ReservationGrant | None = None
    blocked_by: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class CoordinatorLimits:
    robots: int = 16
    requests: int = 64
    grants: int = 16
    bytes: int = 16 * 1024 * 1024
    max_grant_ns: int = 2000000000
    max_wait_ns: int = 5000000000
    overtakes: int = 3

    def __post_init__(self):
        for value, maximum in ((self.robots, 16), (self.requests, 64), (self.grants, 64),
                (self.bytes, 16 * 1024 * 1024), (self.max_grant_ns, 10000000000),
                (self.max_wait_ns, 60000000000), (self.overtakes, 16)):
            require(type(value) is int and 1 <= value <= maximum)


@dataclass
class _Robot:
    authorization: Authorization
    evidence: OccupancyEvidence
    occupied: Envelope
    capabilities: tuple[str, ...]
    motion_until_ns: int = 0
    enabled: bool = True


@dataclass
class _Request:
    intent: ReservationIntent
    envelope: Envelope
    decision: Decision
    ordinal: int
    overtakes: int = 0


class CoordinatorPort(Protocol):
    identity: CoordinatorIdentity

    def authorize(self, authorization, evidence, available, now_ns): ...
    def observe(self, authorization, evidence, now_ns): ...
    def request(self, intent, now_ns): ...
    def status(self, key, now_ns): ...
    def release(self, key, now_ns): ...
    def cancel(self, key, now_ns): ...
    def advance(self, now_ns): ...
    def fence(self, now_ns): ...
    def assign(self, candidates, required, now_ns): ...


class CentralCoordinator:
    def __init__(self, identity, space, *, limits=CoordinatorLimits()):
        require(type(identity) is CoordinatorIdentity and type(space) is ReservationSpace)
        require(type(limits) is CoordinatorLimits)
        self.identity, self.space, self.limits = identity, space, limits
        self._robots, self._requests, self._grants = {}, {}, {}
        self._now = self._ordinal = self._serial = 0
        self._closed = False

    @property
    def _bytes(self):
        cells = self.space.width * self.space.height
        return len(self._robots) * (2 * cells + 2048) + len(self._requests) * (3 * cells + 4096)

    @property
    def inventory(self):
        return dict(robots=len(self._robots), requests=len(self._requests), grants=len(self._grants),
            bytes=self._bytes,
            occupied_cells=sum(sum(r.occupied.cells) for r in self._robots.values()))

    def _tick(self, now):
        if type(now) is not int or not 0 <= now < 2**64:
            return Error(Code.INVALID)
        if self._closed:
            return Error(Code.CLOSED)
        if now < self._now:
            self._fence()
            return Error(Code.STALE)
        self._now = now
        for key, grant in tuple(self._grants.items()):
            robot = self._robots[key.intent.authorization.source.robot_id]
            if now >= grant.expires_ns or not self._valid_evidence(robot.evidence, robot.authorization, now):
                del self._grants[key]
                row = self._requests[key.intent]
                row.decision = Decision(key.intent, 'held',
                    'expired' if now >= grant.expires_ns else 'stale_source')
        return None

    def _valid_evidence(self, evidence, authorization, now):
        if not (type(evidence) is OccupancyEvidence and evidence.stamp.identity == authorization.source
            and evidence.origin == authorization.origin and evidence.timing is authorization.timing
            and evidence.stamp.revision == authorization.origin.revision
            and evidence.stamp.native_epoch == authorization.origin.native_reset_epoch
            and evidence.envelope.space == self.space
            and evidence.stamp.received_ns <= now <= evidence.valid_until_ns):
            return False
        timing = authorization.timing
        if (timing.source.identity != authorization.source
                or bytes.fromhex(timing.source.runtime) != authorization.origin.runtime_instance
                or timing.source.generation != authorization.origin.connection_generation
                or timing.revision != authorization.origin.revision
                or timing.epoch != authorization.origin.native_reset_epoch):
            return False
        interval = timing.interval(evidence.stamp.acquired_us, now,
            uncertainty_us=evidence.stamp.uncertainty_us or 0, receipt_ns=evidence.stamp.received_ns)
        return type(interval) is Ok and evidence.proven_after_ns <= interval.value[0]

    def _current(self, authorization):
        if type(authorization) is not Authorization or authorization.coordinator != self.identity:
            return None
        robot = self._robots.get(authorization.source.robot_id)
        return robot if robot is not None and robot.enabled and robot.authorization == authorization else None

    def authorize(self, authorization, evidence, available=(), now_ns=0):
        error = self._tick(now_ns)
        if error:
            return error
        try:
            capabilities(available)
        except (TypeError, ValueError):
            return Error(Code.INVALID)
        if type(authorization) is not Authorization or authorization.coordinator != self.identity:
            return Error(Code.STALE)
        if not self._valid_evidence(evidence, authorization, now_ns) or not evidence.stopped:
            return Error(Code.NOT_READY)
        robot_id = authorization.source.robot_id
        previous = self._robots.get(robot_id)
        if previous is not None:
            if authorization == previous.authorization:
                return Ok(None) if previous.enabled and evidence == previous.evidence and available == previous.capabilities else Error(Code.CONFLICT)
            if authorization.generation <= previous.authorization.generation:
                return Error(Code.STALE)
            if evidence.proven_after_ns < previous.motion_until_ns:
                return Error(Code.NOT_READY)
        elif len(self._robots) >= self.limits.robots:
            return Error(Code.FULL)
        cells = self.space.width * self.space.height
        if previous is None and self._bytes + 2 * cells + 2048 > self.limits.bytes:
            return Error(Code.FULL)
        for key, grant in tuple(self._grants.items()):
            if key.intent.authorization.source.robot_id == robot_id:
                del self._grants[key]
        self._requests = {key: row for key, row in self._requests.items()
                          if key.authorization.source.robot_id != robot_id}
        self._robots[robot_id] = _Robot(authorization, evidence, evidence.envelope, available)
        self._revoke_conflicts(robot_id)
        return Ok(None)

    def observe(self, authorization, evidence, now_ns):
        error = self._tick(now_ns)
        if error:
            return error
        robot = self._current(authorization)
        if robot is None:
            return Error(Code.STALE)
        if not self._valid_evidence(evidence, authorization, now_ns):
            return Error(Code.NOT_READY)
        before = robot.evidence
        if evidence == before:
            return Ok(None)
        if (evidence.stamp.acquisition_id <= before.stamp.acquisition_id
                or evidence.stamp.acquired_us <= before.stamp.acquired_us
                or evidence.proven_after_ns < before.proven_after_ns):
            return Error(Code.STALE)
        robot.evidence = evidence
        can_replace = evidence.stopped and evidence.proven_after_ns >= robot.motion_until_ns
        robot.occupied = evidence.envelope if can_replace else robot.occupied.union(evidence.envelope)
        self._revoke_conflicts(authorization.source.robot_id)
        return Ok(None)

    def _revoke_conflicts(self, robot_id):
        occupied = self._robots[robot_id].occupied
        for key, grant in tuple(self._grants.items()):
            if key.intent.authorization.source.robot_id != robot_id and occupied.intersects(grant.envelope):
                del self._grants[key]
                self._requests[key.intent].decision = Decision(key.intent, 'held', 'occupancy_changed', blocked_by=(robot_id,))

    def _blockers(self, row):
        own = row.intent.key.authorization.source.robot_id
        return tuple(sorted(robot_id for robot_id, robot in self._robots.items()
                            if robot_id != own and row.envelope.intersects(robot.occupied)))

    def request(self, intent, now_ns):
        error = self._tick(now_ns)
        if error:
            return error
        if type(intent) is not ReservationIntent or intent.corridor.space != self.space:
            return Error(Code.INVALID)
        robot = self._current(intent.key.authorization)
        if robot is None:
            return Error(Code.STALE)
        previous = self._requests.get(intent.key)
        if previous is not None:
            return Ok(previous.decision) if previous.intent == intent else Error(Code.CONFLICT)
        if not set(intent.required_capabilities).issubset(robot.capabilities):
            return Error(Code.UNSUPPORTED, 'capabilities')
        if not self._valid_evidence(robot.evidence, intent.key.authorization, now_ns):
            return Error(Code.NOT_READY)
        if not (now_ns < intent.expires_ns <= now_ns + self.limits.max_grant_ns
                and now_ns < intent.wait_until_ns <= now_ns + self.limits.max_wait_ns):
            return Error(Code.INVALID)
        if any(key.authorization.source.robot_id == intent.key.authorization.source.robot_id
               and row.decision.phase in ('waiting', 'granted') for key, row in self._requests.items()):
            return Error(Code.BUSY)
        cells = self.space.width * self.space.height
        if (len(self._requests) >= self.limits.requests
                or self._bytes + 3 * cells + 4096 > self.limits.bytes
                or self._ordinal == 2**64 - 1):
            return Error(Code.FULL)
        self._ordinal += 1
        row = _Request(intent, intent.corridor.union(intent.holding), Decision(intent.key, 'waiting', 'occupied'), self._ordinal)
        self._requests[intent.key] = row
        self.advance(now_ns)
        return Ok(row.decision)

    def advance(self, now_ns):
        error = self._tick(now_ns)
        if error:
            return error
        waiting = [row for row in self._requests.values() if row.decision.phase == 'waiting']
        waiting.sort(key=lambda row: (0 if row.overtakes >= self.limits.overtakes else 1,
            0 if row.overtakes >= self.limits.overtakes else -row.intent.priority, row.ordinal))
        for row in waiting:
            intent = row.intent
            if now_ns >= min(intent.wait_until_ns, intent.expires_ns):
                row.decision = Decision(intent.key, 'held', 'wait_limit')
                continue
            robot = self._current(intent.key.authorization)
            if robot is None or not self._valid_evidence(robot.evidence, intent.key.authorization, now_ns):
                row.decision = Decision(intent.key, 'held', 'stale_source')
                continue
            blockers = self._blockers(row)
            if blockers:
                row.decision = Decision(intent.key, 'waiting', 'occupied', blocked_by=blockers)
                continue
            if len(self._grants) >= self.limits.grants or self._serial == 2**64 - 1:
                row.decision = Decision(intent.key, 'held', 'capacity')
                continue
            self._serial += 1
            key = GrantKey(self.identity, self._serial, intent.key)
            grant = ReservationGrant(key, intent.capture_key, row.envelope, now_ns, intent.expires_ns)
            self._grants[key] = grant
            robot.occupied = robot.occupied.union(row.envelope)
            robot.motion_until_ns = max(robot.motion_until_ns, intent.expires_ns)
            row.decision = Decision(intent.key, 'granted', 'reserved', grant)
            for older in waiting:
                if (older.ordinal < row.ordinal and older.decision.phase == 'waiting'
                        and older.envelope.intersects(row.envelope)):
                    older.overtakes = min(self.limits.overtakes, older.overtakes + 1)
        self._hold_cycles()
        return Ok(tuple(row.decision for row in waiting))

    def _hold_cycles(self):
        waiting = {row.intent.key.authorization.source.robot_id: row
                   for row in self._requests.values() if row.decision.phase == 'waiting'}
        for robot_id, row in waiting.items():
            visited, todo = set(), list(row.decision.blocked_by)
            while todo:
                blocker = todo.pop()
                if blocker == robot_id:
                    row.decision = Decision(row.intent.key, 'held', 'deadlock', blocked_by=row.decision.blocked_by)
                    break
                if blocker not in visited and blocker in waiting:
                    visited.add(blocker)
                    todo.extend(waiting[blocker].decision.blocked_by)

    def status(self, key, now_ns):
        error = self._tick(now_ns)
        if error:
            return error
        if type(key) is not IntentKey:
            return Error(Code.INVALID)
        row = self._requests.get(key)
        return Error(Code.STALE) if row is None else Ok(row.decision)

    def release(self, key, now_ns):
        error = self._tick(now_ns)
        if error:
            return error
        if type(key) is not GrantKey or key.coordinator != self.identity:
            return Error(Code.STALE)
        row = self._requests.get(key.intent)
        if row is None or row.decision.grant is None or row.decision.grant.key != key:
            return Error(Code.STALE)
        self._grants.pop(key, None)
        row.decision = Decision(key.intent, 'cancelled', 'released')
        return Ok(row.decision)

    def cancel(self, key, now_ns):
        error = self._tick(now_ns)
        if error:
            return error
        if type(key) is not IntentKey:
            return Error(Code.INVALID)
        row = self._requests.get(key)
        if row is None or self._current(key.authorization) is None:
            return Error(Code.STALE)
        if row.decision.grant is not None:
            self._grants.pop(row.decision.grant.key, None)
        row.decision = Decision(key, 'cancelled', 'cancelled')
        return Ok(row.decision)

    def _fence(self):
        for robot in self._robots.values():
            robot.enabled = False
        for key, row in self._requests.items():
            if row.decision.phase in ('waiting', 'granted'):
                row.decision = Decision(key, 'held', 'coordinator_replaced')
        self._grants.clear()
        if self.identity.epoch == 2**64 - 1:
            self._closed = True
        else:
            self.identity = replace(self.identity, epoch=self.identity.epoch + 1)

    def fence(self, now_ns):
        error = self._tick(now_ns)
        if error:
            return error
        self._fence()
        return Ok(self.identity)

    def assign(self, candidates, required, now_ns):
        error = self._tick(now_ns)
        if error:
            return error
        try:
            capabilities(required)
            require(type(candidates) is tuple and 1 <= len(candidates) <= self.limits.robots)
            require(all(type(i) is Identity for i in candidates) and len(set(candidates)) == len(candidates))
        except (TypeError, ValueError):
            return Error(Code.INVALID)
        eligible = []
        for identity in candidates:
            robot = self._robots.get(identity.robot_id)
            if (robot is not None and robot.enabled and robot.authorization.source == identity
                    and set(required).issubset(robot.capabilities)
                    and self._valid_evidence(robot.evidence, robot.authorization, now_ns)
                    and not any(key.authorization.source.robot_id == identity.robot_id
                        and row.decision.phase in ('waiting', 'granted') for key, row in self._requests.items())):
                eligible.append(identity)
        return Ok(min(eligible, key=lambda i: i.robot_id)) if eligible else Error(Code.NOT_READY, 'no_eligible_robot')


class FakeCoordinator:
    """Replaceable adapter with explicit partition and healing, using the same ledger."""
    def __init__(self, identity, space, *, limits=CoordinatorLimits()):
        self._owner = CentralCoordinator(identity, space, limits=limits)
        self.connected = True

    @property
    def identity(self):
        return self._owner.identity

    @property
    def inventory(self):
        return self._owner.inventory

    def partition(self, now_ns):
        self.connected = False
        return self._owner.fence(now_ns)

    def heal(self):
        self.connected = True

    def __getattr__(self, name):
        if name not in ('authorize', 'observe', 'request', 'status', 'release', 'cancel', 'advance', 'fence', 'assign'):
            raise AttributeError(name)
        def call(*args, **kwargs):
            return getattr(self._owner, name)(*args, **kwargs) if self.connected else Error(Code.STALE, 'partition')
        return call
