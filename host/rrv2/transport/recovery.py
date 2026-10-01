"""Isolated, stopped candidate proof; never dispatches application callbacks."""
import asyncio
import inspect
import time

import fleet_protocol as wire
from rrv2.protocol.contracts import Frame
from rrv2.protocol.features import Disposition
from rrv2.protocol.session import ProtocolContext
from rrv2.protocol.types import Identity, LegacyIdentity, Ok, freeze_json


def notify(callback, *args):
    if callback is None:
        raise wire.WireError('recovery binding unavailable')
    result = callback(*args)
    if inspect.isawaitable(result):
        if inspect.iscoroutine(result):
            result.close()
        raise wire.WireError('asynchronous recovery binding')
    if type(result) is not Ok or result.value is not None:
        raise wire.WireError('recovery binding rejected')


def evidence(s, previous, identity, generation, received_ns):
    def record(value):
        if value is None:
            return None
        result = dict(kind='v2' if type(value) is Identity else 'legacy',
                      robot_id=value.robot_id, session_id=value.session_id)
        if type(value) is Identity:
            result['boot_id'] = value.boot_id
        return result
    prior = getattr(previous, 'recovery_identity', None)
    # A disconnected historical adapter may precede this implementation.
    if previous is not None and prior is None:
        prior = LegacyIdentity(previous.robot_id, previous.session_id)
    relation = ('same_boot' if identity.boot_id == prior.boot_id else 'changed_boot') \
        if type(identity) is Identity and type(prior) is Identity else 'unverified'
    return freeze_json(dict(event='session_recovery', continuity='fresh',
        identity=record(identity), previous_identity=record(prior), generation=generation,
        previous_generation=(getattr(previous, 'recovery_generation', 0) or None) if previous else None,
        boot_relation=relation, received_ns=received_ns), max_bytes=1024)


async def negotiate(server, s, reader, policy, seconds):
    """Use only the public policy/codec on one unpublished captured socket.

    This exchange owns no application state or authority. A raw zero-PWM STATE
    is short-lived negotiation evidence only; it is never replayed into owners.
    """
    identity = LegacyIdentity(s.robot_id, s.session_id)
    stopped_at = None
    last_rx_ns = time.monotonic_ns()
    deadline_us = time.monotonic_ns() // 1000 + int(seconds * 1_000_000)
    credentials = server._credentials()

    def context():
        now = time.monotonic_ns() // 1000
        if now >= deadline_us:
            raise TimeoutError('candidate negotiation timeout')
        return ProtocolContext(identity, True,
            stopped_at is not None and 0 <= now - stopped_at <= 350_000,
            now, int(seconds * 1000), None, s.capabilities)

    async def write(frame):
        if (frame.robot_id, frame.session_id) != (s.robot_id, s.session_id) or not wire.newer(frame.seq, s.tx_seq):
            raise wire.WireError('candidate outgoing identity or sequence')
        raw = server._value(await server._policy_call(policy.encode, frame))
        if type(raw) is not bytes or len(raw) > 4130:
            raise wire.WireError('candidate outgoing frame')
        context()  # an asynchronous collaborator cannot extend the total budget
        s.tx_seq = frame.seq
        s.writer.write(raw)
        await s.writer.drain()
        context()

    async def apply(result):
        nonlocal identity
        if type(result) is not Disposition or result.mode in ('closed', 'legacy'):
            raise wire.WireError('candidate requires confirmed v2')
        size = 0
        for action in result.actions:
            size += action.encoded_bytes
            if size > 4096:
                raise wire.WireError('candidate action budget')
            if action.kind == 'send':
                await write(action.frame)
            elif action.kind == 'set_version':
                frame = action.frame
                if (frame.robot_id, frame.session_id) != (s.robot_id, s.session_id):
                    raise wire.WireError('candidate selected identity')
                server._value(await server._policy_call(policy.select_version, frame))
                identity = Identity(s.robot_id, frame.boot_id, s.session_id)
            elif action.kind not in ('defer_start', 'resume_start'):
                raise wire.WireError('candidate application action rejected')

    async with asyncio.timeout(seconds):
        await apply(await server._policy_call(policy.begin, context()))
        await write(Frame(wire.COMMAND, s.robot_id, s.session_id, 1, s.uptime_ms,
                         wire.COMMAND_DATA.pack(wire.WELCOME, 0, 0, 300, bytes(32))))
        while True:
            await apply(await server._policy_call(policy.tick, context()))
            context()
            active = policy.active_identity()
            if type(active) is Identity and active == identity:
                return active, last_rx_ns
            packet = await server.read_frame(reader, policy, seconds)
            received_ns = time.monotonic_ns()
            if ((packet.robot_id, packet.session_id) != (s.robot_id, s.session_id)
                    or type(identity) is Identity and packet.boot_id != identity.boot_id
                    or not wire.newer(packet.seq, s.rx_seq)
                    or not credentials.authenticate(packet)):
                raise wire.WireError('candidate authentication or replay')
            s.rx_seq = packet.seq
            result = await server._policy_call(policy.received, context(), packet)
            await apply(result)
            last_rx_ns = received_ns
            if result.dispatch_legacy and packet.kind == wire.STATE:
                state = wire.unpack_state(packet.payload)
                stopped_at = time.monotonic_ns() // 1000 if state['pwm_left'] == state['pwm_right'] == 0 else None
