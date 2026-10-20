"""Bounded lifecycle wire values. Codec support does not enable runtime support."""
from dataclasses import dataclass
from .types import Code, Identity, Revision, require, uint


@dataclass(frozen=True, slots=True)
class RequestId:
    value: bytes
    def __post_init__(self):
        require(type(self.value) is bytes and len(self.value) == 16)


ZERO_ID = RequestId(bytes(16))
ZERO_REVISION = Revision(0, 0, bytes(32))


@dataclass(frozen=True, slots=True)
class PreOriginState:
    identity: Identity
    acquisition_id: int
    acquired_us: int
    serialized_ms: int
    received_ns: int | None
    payload: bytes
    def __post_init__(self):
        require(type(self.identity) is Identity)
        uint(self.acquisition_id, 64); require(self.acquisition_id != 0)
        uint(self.acquired_us, 64); uint(self.serialized_ms, 32)
        if self.received_ns is not None: uint(self.received_ns, 64)
        require(type(self.payload) is bytes and len(self.payload) == 20)


@dataclass(frozen=True, slots=True)
class LifecycleRequest:
    identity: Identity
    action: str
    id: RequestId
    lookup: RequestId = ZERO_ID
    expected_epoch: int = 0
    revision: Revision = ZERO_REVISION
    def __post_init__(self):
        require(type(self.identity) is Identity and type(self.id) is RequestId and self.id != ZERO_ID)
        require(type(self.lookup) is RequestId and type(self.revision) is Revision)
        require(self.action in ('time', 'reset', 'status')); uint(self.expected_epoch, 64)
        if self.action == 'status':
            require(self.id != self.lookup)
        else:
            require(self.lookup == ZERO_ID)
        if self.action != 'reset':
            require(self.expected_epoch == 0 and self.revision == ZERO_REVISION)


@dataclass(frozen=True, slots=True)
class ResetEvidence:
    code: Code | None = Code.NOT_READY
    epoch: int = 0
    began_us: int = 0
    completed_us: int = 0
    revision: Revision = ZERO_REVISION
    def __post_init__(self):
        require((self.code is None or type(self.code) is Code) and type(self.revision) is Revision)
        for value in (self.epoch, self.began_us, self.completed_us): uint(value, 64)
        require(not self.completed_us or 0 < self.began_us <= self.completed_us)


@dataclass(frozen=True, slots=True)
class LifecycleEvent:
    identity: Identity
    kind: str
    id: RequestId = ZERO_ID
    lookup: RequestId = ZERO_ID
    result: ResetEvidence = ResetEvidence()
    current_epoch: int = 0
    received_us: int = 0
    admitted_us: int = 0
    phase: str = 'pending'
    received_ns: int | None = None
    def __post_init__(self):
        require(type(self.identity) is Identity and type(self.id) is RequestId and type(self.lookup) is RequestId)
        require(type(self.result) is ResetEvidence and self.kind in ('time', 'reset', 'status', 'epoch'))
        require(self.phase in ('pending', 'complete', 'failed'))
        for value in (self.current_epoch, self.received_us, self.admitted_us): uint(value, 64)
        if self.received_ns is not None: uint(self.received_ns, 64)
        if self.kind != 'epoch': require(self.id != ZERO_ID)
        if self.kind == 'time': require(0 < self.received_us <= self.admitted_us)
        if self.kind == 'status': require(self.id != self.lookup)
        if self.kind == 'epoch': require((self.phase == 'complete') == bool(self.result.completed_us))
        if self.kind == 'reset' and self.result.code is None:
            require(self.result.epoch != 0 and self.result.completed_us != 0)


REQUEST_SIZES = (49, 97, 65)
EVENT_SIZES = (41, 82, 107, 66)
RECENT_RESULTS = 8
