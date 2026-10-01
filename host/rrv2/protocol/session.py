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
from .contracts import Frame, HEADER, decode_frame
from .features import Disposition, FeatureHooks, unsupported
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

    def __post_init__(self):
        require(type(self.identity) in (Identity, LegacyIdentity))
        require(type(self.authenticated) is bool and type(self.stopped) is bool)
        uint(self.now_us, 64); uint(self.connect_timeout_ms, 32); uint(self.capabilities, 32)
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
            return Ok(sealed.value.encode()) if isinstance(sealed, Ok) else sealed
        except ValueError:
            return Error(Code.INVALID)

    def begin(self, context):
        return Disposition()

    def received(self, context, frame):
        return Disposition()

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
        pass


def create_policy(credentials, options=None):
    if options is None:
        return SessionPolicy(credentials)
    from .negotiation import PolicyOptions, NegotiatedPolicy
    require(type(options) is PolicyOptions)
    return SessionPolicy(credentials) if options.mode == 'legacy' else NegotiatedPolicy(credentials, options)
