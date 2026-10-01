"""Stopped-only protocol peer for fault tests, separate from baseline SimRobot.

Supports v1 compatibility and negotiated acquisition stamps only. It deliberately
never claims configuration persistence, authority, actuator or physical behavior.
All identities/time are explicit deterministic simulation inputs.
"""
import hmac

import fleet_protocol as wire
from rrv2.protocol.contracts import Frame, Offer, UPGRADE_CAPABILITY, decode_offer
from rrv2.protocol.feature_wire import decode_request, encode_measurement
from rrv2.protocol.features import MotionRequest, SampleStamp
from rrv2.protocol.negotiation import PolicyOptions, select_offer
from rrv2.protocol.session import credential_field
from rrv2.protocol.types import Identity, LegacyIdentity, Revision
from .faults import bounded, MAX_TIME


class ProtocolPeer:
    def __init__(self, robot_id=1, *, boot_id=1, token=b'0' * 32, negotiated=False):
        Identity(robot_id, boot_id, 1)
        if type(token) is not bytes or len(token) != 32 or type(negotiated) is not bool:
            raise ValueError('invalid simulated peer settings')
        self.robot_id, self.boot_id = robot_id, boot_id
        self._token, self.negotiated = token, negotiated
        self.capabilities = UPGRADE_CAPABILITY if negotiated else 0
        self._clock = self._seq = self._sample = 0
        self._session = 0
        self._phase = 'closed'
        self._rx = None
        self._selected = None

    def _time(self, now_ns):
        bounded(now_ns, self._clock, MAX_TIME)
        self._clock = now_ns

    @property
    def identity(self):
        if not self._session:
            return None
        return (Identity(self.robot_id, self.boot_id, self._session) if self._phase in ('confirm', 'active')
                else LegacyIdentity(self.robot_id, self._session))

    @property
    def active(self):
        return self._phase == 'active'

    def _frame(self, kind, payload, version=1):
        self._seq = (self._seq + 1) & 0xffffffff
        return Frame(kind, self.robot_id, self._session, self._seq, self._clock // 1_000_000 & 0xffffffff,
                     payload, version, self.boot_id if version == 2 else 0)

    def connect(self, session_id, now_ns=0):
        self._time(now_ns); LegacyIdentity(self.robot_id, session_id)
        if session_id == self._session:
            raise ValueError('simulated reconnect must change session')
        self._session, self._seq, self._rx = session_id, 0, None
        self._phase, self._selected = 'hello', None
        return self._frame(wire.HELLO, wire.HELLO_DATA.pack(self.capabilities, self._token, b'RRV2 FAULT PEER'))

    def close(self):
        self._phase = 'closed'

    def state(self, now_ns):
        self._time(now_ns)
        if self._phase not in ('legacy', 'active'):
            raise ValueError('simulated peer not ready')
        payload = wire.STATE_DATA.pack(0, 0, 0, 0, -42, 0, 180000, 0)
        if self.active:
            if not self._selected.supported & 1:
                raise ValueError('measurement stamps not selected')
            if self._sample == MAX_TIME:
                raise ValueError('simulated acquisition exhausted')
            self._sample += 1
            payload = encode_measurement(wire.STATE, payload, SampleStamp(self._sample, now_ns // 1000, Revision(0, 0, bytes(32))))
        return self._frame(wire.STATE, payload, 2 if self.active else 1)

    def receive(self, frame, now_ns):
        """Return bounded ordered responses. Malformed/auth/session failures close.

        Returned order is the drain order; callers deliver the old ACK before
        the v2 offer. No motion is implemented; other well-formed motion requests receive
        UNSUPPORTED and no authority is inferred from an ACK.
        """
        self._time(now_ns)
        try:
            if type(frame) is not Frame or self._phase == 'closed':
                raise ValueError('closed')
            frame.encode()
            if (frame.robot_id, frame.session_id) != (self.robot_id, self._session):
                raise ValueError('identity')
            if self._rx is not None and not wire.newer(frame.seq, self._rx):
                raise ValueError('sequence')
            version = 2 if self._phase in ('confirm', 'active') else 1
            if frame.version != version or version == 2 and frame.boot_id != self.boot_id:
                raise ValueError('version')
            span = credential_field(frame)
            if span is not None and not hmac.compare_digest(frame.payload[span], self._token):
                raise ValueError('authentication')
            self._rx = frame.seq
            ack = lambda status=0: self._frame(wire.ACK, wire.ACK_DATA.pack(frame.seq, status), version)
            if self._phase == 'confirm':
                if frame.kind != 8 or decode_offer(frame.payload) != self._selected:
                    raise ValueError('confirmation')
                self._phase = 'active'
                return (ack(),)
            if self.active:
                if frame.kind != wire.COMMAND:
                    raise ValueError('unsupported simulated feature')
                request = decode_request(frame, self.identity, lambda _: True)
                return (ack(0 if type(request) is MotionRequest and request.opcode == 'stop' else 4),)
            if frame.kind != wire.COMMAND or not frame.payload:
                raise ValueError('command')
            op = frame.payload[0]
            if op == 6:
                if not self.negotiated or self._phase != 'legacy':
                    return (ack(4),)
                try:
                    selected = select_offer(PolicyOptions('prefer_v2', 1), decode_offer(frame.payload[33:]), self.capabilities)
                except ValueError:
                    return (ack(1),)
                old_ack = ack()
                self._selected, self._phase = selected, 'confirm'
                return old_ack, self._frame(8, selected.encode(), 2)
            if op in (wire.WELCOME, wire.STOP):
                if len(frame.payload) != wire.COMMAND_DATA.size:
                    raise ValueError('command length')
                if op == wire.WELCOME:
                    self._phase = 'legacy'
                return (ack(),)
            return (ack(4),)
        except (ValueError, TypeError, AttributeError):
            self.close()
            raise ValueError('simulated peer rejected frame') from None
