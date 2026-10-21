"""Per-connection protocol policy. Defaults are inert v1 adapters.

Only this owner chooses codecs/negotiation. Credentials are private callbacks;
contexts and feature owners never receive a token or a transport handle.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, TYPE_CHECKING

if TYPE_CHECKING:
    from rrv2.config.snapshot import ConfigSnapshot

import fleet_protocol as wire
from .contracts import Frame, HEADER, KEEPALIVE_CAPABILITY, decode_frame
from .features import Action, Disposition, FeatureHooks, unsupported
from .types import LegacyIdentity, Identity, Code, Error, Ok, require, uint


@dataclass(frozen=True, slots=True)
class Credentials:
    authenticate: Callable = field(repr=False)
    seal: Callable = field(repr=False)


@dataclass(frozen=True, slots=True)
class ProtocolContext:
    identity: Identity | LegacyIdentity
    authenticated: bool
    stopped: bool
    now_us: int
    connect_timeout_ms: int
    config: ConfigSnapshot | None
    capabilities: int
    received_ns: int | None = None

    def __post_init__(self):
        require(type(self.identity) in (Identity, LegacyIdentity))
        require(type(self.authenticated) is bool and type(self.stopped) is bool)
        uint(self.now_us, 64); uint(self.connect_timeout_ms, 32); uint(self.capabilities, 32)
        if self.received_ns is not None:
            uint(self.received_ns, 64)
        from rrv2.config.snapshot import check_snapshot
        check_snapshot(self.config, self.identity.robot_id)


def credential_field(frame):
    """Reserved credential slice of a supported layout, after policy validation.

    Future codecs validate full subtype fields before asking to seal. Keeping
    layout selection here lets T21b extend it without a network-owner edit.
    """
    payload = frame.payload
    if frame.kind == wire.HELLO:
        require(frame.version == 1 and len(payload) == wire.HELLO_DATA.size)
        return slice(4, 36)
    if frame.kind == wire.COMMAND:
        require(bool(payload))
        op = payload[0]
        if frame.version == 1:
            layouts = {0: (37, 5), 1: (37, 5), 2: (37, 5), 3: (39, 7),
                       4: (50, 1), 5: (37, 5), 6: (53, 1)}
        else:
            layouts = {0: (93, 1), 1: (97, 1), 2: (93, 1), 3: (99, 1), 5: (96, 1)}
        require(op in layouts)
        size, offset = layouts[op]
        require(len(payload) == size)
        return slice(offset, offset + 32)
    if frame.version == 2 and frame.kind in (15, 16, 17):
        from . import navigation_wire
        require(bool(payload))
        if payload[0] < 128:
            require(len(payload) == navigation_wire.request_size(frame.kind, payload))
            return slice(1, 33)
        navigation_wire.decode_event(frame.kind, payload, Identity(frame.robot_id, frame.boot_id, frame.session_id))
        return None
    if frame.version == 2 and frame.kind == 14:
        from .lifecycle import REQUEST_SIZES, EVENT_SIZES
        require(bool(payload))
        op = payload[0]
        if op < 3:
            require(len(payload) == REQUEST_SIZES[op])
            return slice(1, 33)
        require(128 <= op <= 131 and len(payload) == EVENT_SIZES[op-128])
        return None
    if frame.version == 2 and frame.kind == 10:
        require(len(payload) == 87 and payload[0] <= 2)
        return slice(1, 33)
    if frame.version == 2 and frame.kind == 9:
        require(bool(payload) and payload[0] <= 4)
        if payload[0] == 4:
            require(len(payload) == 82)
            return None
        size = len(payload)
        require(size == 81 if payload[0] == 0 else 46 <= size <= 4096 if payload[0] == 1
                else size == 73 if payload[0] == 2 else size == 41)
        return slice(9, 41)
    return None


class SessionPolicy:
    def __init__(self, credentials):
        self._credentials = credentials
        self.features = FeatureHooks()
        self.version = 1
        self._heartbeat_reset()

    def bind_features(self, hooks):
        self.features = hooks

    def header_size(self, prefix):
        if type(prefix) is not bytes or len(prefix) != HEADER.size:
            return Error(Code.INVALID)
        magic, version, kind, size, robot, session, _, _ = HEADER.unpack(prefix)
        if magic != b'RR' or version != self.version or kind not in range(1, 8):
            return Error(Code.INVALID)
        if size > 4096 or not robot or not session:
            return Error(Code.INVALID)
        return Ok(26)

    def decode(self, raw):
        try:
            return Ok(decode_frame(raw))
        except ValueError:
            return Error(Code.INVALID)

    def encode(self, frame):
        if frame.version != self.version:
            return Error(Code.UNSUPPORTED)
        try:
            sealed = self._credentials.seal(frame)
            if not isinstance(sealed, Ok):
                return sealed
            raw = sealed.value.encode()
            if (self._hb_identity is not None and frame.kind == wire.COMMAND
                    and frame.payload[0] == wire.WELCOME and self._hb_welcome is None
                    and self._hb_pending is None):
                self._hb_welcome = frame.seq
            return Ok(raw)
        except ValueError:
            return Error(Code.INVALID)

    def begin(self, context):
        self._heartbeat_reset()
        self._hb_identity = context.identity
        self._hb_capable = bool(context.capabilities & KEEPALIVE_CAPABILITY)
        return Disposition()

    def received(self, context, frame):
        if not self._hb_capable:
            return Disposition()
        try:
            if self._heartbeat_ack(context, frame):
                return Disposition(dispatch_legacy=False)
            if frame.kind == wire.ACK and len(frame.payload) == 5 and self._hb_welcome is not None:
                seq, status = wire.ACK_DATA.unpack(frame.payload)
                if seq == self._hb_welcome:
                    self._heartbeat_identity(context, frame)
                    if status == 0:
                        self._hb_ready = True
            return Disposition()  # initial WELCOME ACK keeps its original effects
        except (ValueError, TypeError):
            return Disposition('closed', (Action('close'),), False)

    def _heartbeat_reset(self):
        self._hb_identity = None
        self._hb_capable = self._hb_ready = False
        self._hb_welcome = self._hb_pending = self._hb_last_seq = self._hb_ack_rx = None
        self._hb_retired = ()  # fixed eight late-ACK correlations, no task or clock
        self._hb_now = 0

    def _heartbeat_binding(self, context):
        if not self._hb_capable:
            return Error(Code.UNSUPPORTED)
        if self._hb_identity is None or not self._hb_ready:
            return Error(Code.NOT_READY)
        if not context.authenticated or context.identity != self._hb_identity:
            return Error(Code.STALE)
        return Ok(self._hb_identity)

    def heartbeat(self, context, command_seq):
        """Reserve one correlation; normal encode seals the credential placeholders.

        Caller owns cadence, sequence reservation and captured-connection fencing.
        Cancellation never frees/reuses a reserved sequence. Lost exchanges can be
        replaced after five seconds; eight retired ACKs remain harmless.
        """
        try:
            uint(command_seq, 32)
            result = self._heartbeat_binding(context)
            if isinstance(result, Error):
                return result
            require(context.now_us >= self._hb_now)
            require(context.now_us <= (1 << 64) - 1 - 5_000_000)
            if self._hb_pending is not None and context.now_us < self._hb_pending[1]:
                return Error(Code.BUSY)
            if self._hb_last_seq is not None and not wire.newer(command_seq, self._hb_last_seq):
                return Error(Code.STALE)
            if self.version == 2 and not wire.newer(command_seq, self.tx_seq):
                return Error(Code.STALE)
            identity = result.value
            frame = Frame(wire.COMMAND, identity.robot_id, identity.session_id, command_seq, 0,
                          bytes(37 if self.version == 1 else 93), self.version,
                          getattr(identity, 'boot_id', 0))
            if self._hb_pending is not None:
                self._hb_retire(self._hb_pending[0])
            self._hb_pending = (command_seq, context.now_us + 5_000_000)
            self._hb_last_seq, self._hb_now = command_seq, context.now_us
            return Ok(frame)
        except (ValueError, TypeError, AttributeError):
            return Error(Code.INVALID)

    def _hb_retire(self, sequence):
        self._hb_retired = (*self._hb_retired[-7:], sequence)

    def _heartbeat_identity(self, context, frame):
        require(type(frame) is Frame)
        frame.encode()
        identity = self.identity if self.version == 2 else self._hb_identity
        require(context.authenticated and context.identity == identity and self._credentials.authenticate(frame))
        require(frame.version == self.version and frame.robot_id == identity.robot_id
                and frame.session_id == identity.session_id and frame.boot_id == getattr(identity, 'boot_id', 0))
        require(context.now_us >= self._hb_now)

    def _heartbeat_ack(self, context, frame):
        if frame.kind != wire.ACK or len(frame.payload) != 5:
            return False
        sequence, status = wire.ACK_DATA.unpack(frame.payload)
        pending = self._hb_pending is not None and sequence == self._hb_pending[0]
        if not pending and sequence not in self._hb_retired:
            return False
        self._heartbeat_identity(context, frame)
        require(status == 0 and (self._hb_ack_rx is None or wire.newer(frame.seq, self._hb_ack_rx)))
        self._hb_ack_rx, self._hb_now = frame.seq, context.now_us
        if pending:
            self._hb_retire(sequence)
            self._hb_pending = None
        return True

    def tick(self, context):
        return Disposition()

    def select_version(self, frame):
        return Error(Code.UNSUPPORTED)

    def dispatch(self, request):
        return unsupported()

    def encode_request(self, request):
        return unsupported()

    def encode_event(self, event):
        return unsupported()

    def encode_measurement(self, kind, legacy_payload, stamp):
        return unsupported()

    def active_identity(self):
        return None

    def close(self):
        self._heartbeat_reset()


def create_policy(credentials, options=None):
    if options is None:
        return SessionPolicy(credentials)
    from .negotiation import PolicyOptions, NegotiatedPolicy
    require(type(options) is PolicyOptions)
    return SessionPolicy(credentials) if options.mode == 'legacy' else NegotiatedPolicy(credentials, options)
