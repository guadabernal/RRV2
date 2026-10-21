"""Explicit per-connection stopped upgrade; no sockets, clocks or global options."""
from dataclasses import dataclass, replace
import fleet_protocol as wire
from .contracts import (Frame, Offer, HEADER, UPGRADE_CAPABILITY, CAMERA_CAPABILITY,
                        KNOWN_FEATURES, KEEPALIVE_FEATURE, decode_frame, decode_offer)
from .types import Identity, LegacyIdentity, Ok, Error, Code, require, uint
from .features import (Action, Disposition, CommandResult, ConfigRequest, ConfigResult,
                       AuthorityRequest, MotionRequest, WireReservation, Sample, Event)
from .lifecycle import LifecycleRequest, LifecycleEvent, PreOriginState
from .replay import ReplayObservation, ReplayGap
from . import navigation
from .session import SessionPolicy, credential_field
from . import feature_wire

IMPLEMENTED_FEATURES = KNOWN_FEATURES
DEPENDENCIES = {1: 1, 2: 11, 3: 1, 4: 1, 5: 3, 6: 2063, 7: 2127, 8: 1, 9: 0, 10: 35, 11: 15, 12: 2063}


def dependencies(mask):
    return all(not mask & (1 << bit) or mask & needed == needed
               for bit, needed in DEPENDENCIES.items())


@dataclass(frozen=True, slots=True)
class PolicyOptions:
    mode: str = 'legacy'
    supported: int = 0
    required: int = 0
    def __post_init__(self):
        require(type(self.mode) is str and self.mode in ('legacy', 'prefer_v2', 'require_v2'))
        uint(self.supported, 64); uint(self.required, 64)
        require(not self.required & ~self.supported and not self.supported & ~IMPLEMENTED_FEATURES)
        require(dependencies(self.supported) and (self.mode != 'legacy' or not (self.supported | self.required)))


def select_offer(local, peer, capabilities):
    """Ignore unknown optional bits; requirements/dependencies never silently weaken."""
    require(type(local) is PolicyOptions and type(peer) is Offer)
    peer.encode()
    require(peer.min_version == peer.max_version == 2 and not peer.required & ~IMPLEMENTED_FEATURES)
    selected = local.supported & peer.supported & IMPLEMENTED_FEATURES
    if not capabilities & CAMERA_CAPABILITY:
        selected &= ~(1 << 4)
    if capabilities & 3 != 3:
        selected &= ~((1 << 2) | (1 << 6) | (1 << 7) | (1 << 12))
    # Remove optional features whose dependencies were not selected.
    for _ in range(10):
        for bit, needed in DEPENDENCIES.items():
            if selected & needed != needed:
                selected &= ~(1 << bit)
    required = local.required | peer.required
    require(not required & ~selected)
    return Offer(2, 2, selected, required)


def feature_bit(value):
    if type(value) in (navigation.Request, navigation.Event):
        return 1 << 12 if value.kind == 16 else 1 << 7 if value.kind == 17 else 192 if type(value) is navigation.Request and value.subtype == 2 else 1 << 6
    if type(value) in (ReplayObservation, ReplayGap): return 1 << 10
    if type(value) is PreOriginState: return (1 << 11) | 1
    if type(value) in (LifecycleRequest, LifecycleEvent): return 1 << 11
    if type(value) in (ConfigRequest, ConfigResult): return 1 << 1
    if type(value) is AuthorityRequest: return 1 << 2
    if type(value) is MotionRequest:
        return 0 if value.opcode in ('stop', 'welcome') else 1 << (8 if value.opcode == 'sensors' else 2)
    if type(value) is Sample: return 1
    if type(value) is Event: return 1 << 3
    if type(value) is WireReservation: return 1 << 7
    if type(value) is CommandResult: return 0
    raise ValueError('unsupported feature')


class NegotiatedPolicy(SessionPolicy):
    def __init__(self, credentials, options):
        super().__init__(credentials)
        require(type(options) is PolicyOptions and options.mode != 'legacy')
        self.options = options
        self.close()

    def close(self):
        self._heartbeat_reset()
        self.version = 1
        self.phase = 'new'
        self.identity = None
        self.selected = None
        self.deadline = None
        self.tx_seq = 0
        self.rx_seq = None
        self.expected = None
        self.last_uptime = 0
        self.samples = {}
        self.last_now = 0

    def _result(self, actions=(), legacy=False):
        mode = 'active' if self.phase == 'active' else 'closed' if self.phase == 'closed' else 'legacy' if self.phase == 'legacy' else 'negotiating'
        return Disposition(mode, actions, legacy)

    def _fail(self):
        self.phase = 'closed'
        return self._result((Action('close'),))

    def _frame(self, kind, payload, version=None, boot=None):
        i = self.identity
        v = self.version if version is None else version
        return Frame(kind, i.robot_id, i.session_id, (self.tx_seq + 1) & 0xffffffff,
                     self.last_uptime, payload, v, (i.boot_id if type(i) is Identity else 0) if boot is None else boot)

    def _send(self, kind, payload):
        f = self._frame(kind, payload)
        self.expected = f.seq
        return Action('send', f)

    def begin(self, context):
        if self.phase != 'new': return self._fail()
        super().begin(context)
        self.identity = context.identity
        if self.options.supported & (1 << 11) and not self.features.lifecycle_ready():
            return self._fail()
        self.last_now = context.now_us
        if not context.authenticated: return self._fail()
        if not context.capabilities & UPGRADE_CAPABILITY:
            if self.options.mode == 'require_v2': return self._fail()
            self.phase = 'legacy'
            return Disposition()
        if context.now_us > (1 << 64) - 1 - context.connect_timeout_ms * 1000:
            return self._fail()
        self.phase = 'welcome'
        self.deadline = context.now_us + context.connect_timeout_ms * 1000
        return self._result((Action('defer_start'),))

    def _time(self, context):
        require(context.authenticated and context.identity == self.identity)
        require(context.now_us >= self.last_now)
        self.last_now = context.now_us
        if self.phase not in ('legacy', 'active', 'closed'):
            require(context.now_us < self.deadline)

    def header_size(self, prefix):
        if self.phase in ('new', 'legacy'): return super().header_size(prefix)
        try:
            require(type(prefix) is bytes and len(prefix) == 26)
            magic, version, kind, size, robot, session, _, _ = HEADER.unpack(prefix)
            require(magic == b'RR' and version in (1, 2) and 1 <= kind <= (7 if version == 1 else 17))
            require(size <= 4096 and robot and session)
            if self.phase == 'offer_v2':
                require(version == 2 and kind == 8 and size == 20
                        or version == 1 and kind in (2, 3, 6, 7))
            else:
                require(version == self.version)
            return Ok(34 if version == 2 else 26)
        except (ValueError, TypeError):
            return Error(Code.INVALID)

    def decode(self, raw):
        if self.phase in ('new', 'legacy'): return super().decode(raw)
        try:
            require(type(raw) is bytes and isinstance(self.header_size(raw[:26]), Ok))
            return Ok(decode_frame(raw, allow_v2=True))
        except ValueError:
            return Error(Code.INVALID)

    def encode(self, frame):
        if self.phase == 'legacy': return super().encode(frame)
        try:
            require(frame.version == self.version)
            frame.encode()
            span = credential_field(frame)
            result = self._credentials.seal(frame)
            require(type(result) is Ok and type(result.value) is Frame)
            sealed = result.value
            expected = replace(frame, payload=(frame.payload if span is None else
                frame.payload[:span.start] + sealed.payload[span] + frame.payload[span.stop:]))
            require(sealed == expected)
            raw = sealed.encode()
            require(wire.newer(frame.seq, self.tx_seq))
            self.tx_seq = frame.seq
            if self.phase == 'welcome' and frame.kind == 5 and frame.payload[0] == 0:
                self.expected = frame.seq
            return Ok(raw)
        except Exception:
            return Error(Code.INVALID)

    def received(self, context, frame):
        if self.phase == 'legacy': return super().received(context, frame)
        try:
            self._time(context)
            frame.encode()
            feature_wire.authenticate(frame, self._credentials.authenticate)
            require((frame.robot_id, frame.session_id) == (self.identity.robot_id, self.identity.session_id))
            require(self.rx_seq is None or wire.newer(frame.seq, self.rx_seq))
            self.rx_seq = frame.seq
            if frame.kind == 2: self.last_uptime = frame.uptime_ms
            if (self.phase in ('welcome', 'stop_ack', 'stopped', 'offer_ack', 'offer_v2')
                    and frame.version == 1 and frame.kind in (wire.STATE, wire.TOF, wire.LOG, wire.IMU)):
                if frame.kind == wire.STATE:
                    require(self.phase != 'welcome')
                    wire.unpack_state(frame.payload)
                elif frame.kind == wire.TOF:
                    require(context.capabilities & wire.TOF_SENSOR)
                    wire.unpack_tof(frame.payload)
                elif frame.kind == wire.IMU:
                    require(context.capabilities & wire.IMU_SENSOR)
                    wire.unpack_imu(frame.payload)
                else:
                    frame.payload.decode('utf-8')
                return self._result(legacy=True)
            if self.phase in ('welcome', 'stop_ack', 'stopped', 'offer_ack'):
                require(frame.version == 1)
                require(frame.kind == 4 and len(frame.payload) == 5)
                sequence, status = wire.ACK_DATA.unpack(frame.payload)
                require(sequence == self.expected and status == 0)
                if self.phase == 'welcome':
                    self.phase = 'stop_ack'
                    return self._result((self._send(5, wire.COMMAND_DATA.pack(2, 0, 0, 0, bytes(32))),), legacy=True)
                if self.phase == 'stop_ack':
                    self.phase = 'stopped'
                    return self._result(legacy=True)
                require(self.phase == 'offer_ack')
                self.phase = 'offer_v2'
                return self._result()
            if self.phase == 'offer_v2':
                require(frame.version == 2 and frame.kind == 8 and frame.boot_id)
                peer = decode_offer(frame.payload)
                require(peer == select_offer(self.options, peer, context.capabilities))
                self.selected = peer
                self.phase = 'switch'
                return self._result((Action('set_version', frame),))
            if self.phase == 'confirm':
                require(frame.version == 2 and frame.boot_id == self.identity.boot_id and frame.kind == 4 and len(frame.payload) == 5)
                seq, result = wire.ACK_DATA.unpack(frame.payload)
                require(seq == self.expected and result == 0)
                self.phase = 'active'
                return self._result((Action('resume_start'),))  # runtime releases only the negotiation barrier
            require(self.phase == 'active' and frame.version == 2 and frame.boot_id == self.identity.boot_id)
            if self._heartbeat_ack(context, frame):
                return self._result()
            if frame.kind == 6:
                require(len(frame.payload) <= 1024); frame.payload.decode('utf-8')
                return self._result()  # no credential-bearing arbitrary text publication
            event = feature_wire.decode_event(frame, self.identity, context.received_ns,
                lifecycle=bool(self.selected.supported & (1 << 11)))
            require(self.selected.supported & feature_bit(event) == feature_bit(event))
            if type(event) in (Sample, PreOriginState):
                stamp = event.stamp if type(event) is Sample else event
                stream = stamp.stream if type(event) is Sample else 'state'
                prior = self.samples.get(stream)
                require(prior is None or stamp.acquisition_id > prior[0] and stamp.acquired_us >= prior[1])
                self.samples[stream] = (stamp.acquisition_id, stamp.acquired_us)
            return self._result((Action('deliver', event=event),))
        except (ValueError, TypeError, AttributeError):
            return self._fail()

    def select_version(self, frame):
        try:
            require(self.phase == 'switch' and frame.version == 2 and frame.kind == 8 and
                    decode_offer(frame.payload) == self.selected)
            require((frame.robot_id, frame.session_id) == (self.identity.robot_id, self.identity.session_id))
            self.identity = Identity(frame.robot_id, frame.boot_id, frame.session_id)
            self.version = 2
            self.phase = 'echo'
            return Ok(None)
        except ValueError:
            return Error(Code.INVALID)

    def tick(self, context):
        if self.phase in ('new', 'legacy'): return Disposition()
        if self.phase == 'closed': return self._result()
        try:
            self._time(context)
            if self.phase == 'echo':
                self.phase = 'confirm'
                return self._result((self._send(8, self.selected.encode()),))
            if self.phase == 'stopped' and context.stopped:
                self.phase = 'offer_ack'
                return self._result((self._send(5, bytes([6]) + bytes(32) +
                    Offer(2, 2, self.options.supported, self.options.required).encode()),))
            return self._result()
        except ValueError:
            return self._fail()

    def _heartbeat_binding(self, context):
        if self.phase == 'legacy':
            return super()._heartbeat_binding(context)
        if self.phase != 'active':
            return Error(Code.NOT_READY)
        if not self.selected.supported & KEEPALIVE_FEATURE:
            return Error(Code.UNSUPPORTED)
        if context.now_us < self.last_now:
            return Error(Code.INVALID)
        if not context.authenticated or context.identity != self.identity:
            return Error(Code.STALE)
        return Ok(self.identity)

    def active_identity(self):
        return self.identity if self.phase == 'active' else None

    def _outgoing(self, value, event=False):
        try:
            if self.phase != 'active': return Error(Code.NOT_READY)
            identity = getattr(getattr(value, 'header', None), 'identity', None) or getattr(getattr(value, 'meta', None), 'identity', None) or getattr(getattr(value, 'stamp', None), 'identity', None) or getattr(value, 'identity', None)
            if identity != self.identity: return Error(Code.STALE)
            bit = feature_bit(value)
            if self.selected.supported & bit != bit: return Error(Code.UNSUPPORTED)
            kind, body = (feature_wire.encode_event if event else feature_wire.encode_request)(value)
            return Ok(self._frame(kind, body))
        except ValueError:
            return Error(Code.INVALID)

    def encode_request(self, value): return self._outgoing(value)
    def encode_event(self, value): return self._outgoing(value, True)
