import asyncio
from dataclasses import replace

import pytest
import protocol

from test_session_replacement import (
    active, finish, Peer, Writer, until, wire, FleetServer, DEMO_TOKEN, PolicyOptions,
)


IMU = wire.IMU_DATA.pack(1, 0, 0, 0, 1, 0, 0, 0, 0, 0, 9.8, 0)
TOF = bytes([0]) + protocol.HEADER_STRUCT.pack(
    1, 1, 1, 100, 0, 16, 1, 0, 0, 0, 0, 0, 0, 5, 10, 0,
) + bytes(16 * (protocol.ZONE_DTYPE.itemsize + protocol.TARGET_DTYPE.itemsize))
TELEMETRY = {
    'state': (wire.STATE, bytes(20), 0),
    'imu': (wire.IMU, IMU, wire.IMU_SENSOR),
    'tof': (wire.TOF, TOF, wire.TOF_SENSOR),
    'log': (wire.LOG, b'queued diagnostic', 0),
}


async def exchange(tmp_path, replacement, stream, phase, fault=None):
    server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path,
                         protocol_options=PolicyOptions('require_v2', 15))
    links = []
    old = None
    if replacement:
        first, old = await active(server, features=15)
        links.append(first)
    created, callbacks, published = [], [], []
    create = server.transport.hooks.create_session

    def capture(*args):
        session = create(*args)
        created.append(session)
        return session

    server.transport.hooks.create_session = capture
    for kind, handler in tuple(server.transport.hooks.packet_handlers.items()):
        async def observe(session, packet, now, handler=handler):
            callbacks.append(packet.kind)
            return await handler(session, packet, now)
        server.transport.hooks.packet_handlers[kind] = observe
    server._publish_optional = lambda _s, topic, *_a, **_k: published.append(topic)
    peer = Peer(session_id=11)
    v2 = replace(peer, version=2)
    kind, payload, capability = TELEMETRY[stream]
    reader, writer = asyncio.StreamReader(), Writer()
    task = asyncio.create_task(server._accept(reader, writer))
    links.append((reader, writer, task))
    reader.feed_data(peer.hello(DEMO_TOKEN.encode(),
        capabilities=3 | (0 if fault == 'unadvertised' else capability), upgrade=True).encode())
    sequence = 1

    def send(frame):
        nonlocal sequence
        sequence += 1
        reader.feed_data(replace(frame, seq=sequence).encode())

    async def inject(current_phase):
        nonlocal sequence
        if current_phase != phase:
            return True
        frame = peer.frame(kind, sequence + 1, payload)
        if fault == 'truncated':
            frame = replace(frame, payload=payload[:-1])
        elif fault == 'invalid_value':
            body = {
                'imu': IMU[:-1] + bytes([4]),
                'tof': bytes([3]) + TOF[1:],
                'state': wire.STATE_DATA.pack(0, 0, 101, 0, 0, 0, 0, 0),
                'log': b'\xff',
            }[stream]
            frame = replace(frame, payload=body)
        elif fault == 'extra_ack':
            frame = peer.ack(sequence + 1, 3)
        elif fault == 'command':
            frame = peer.command(sequence + 1, wire.STOP, DEMO_TOKEN.encode())
        elif fault in ('robot', 'session'):
            field = 'robot_id' if fault == 'robot' else 'session_id'
            frame = replace(frame, **{field: getattr(frame, field) + 1})
        elif fault == 'sequence':
            frame = replace(frame, seq=sequence)
        reader.feed_data(frame.encode())
        observed_sequence = frame.seq
        sequence += 1
        rejected = fault is not None or phase == 'confirm' or stream == 'state' and phase == 'welcome'
        if rejected:
            await until(lambda: writer.closed)
            assert server.transport.negotiated_identity(created[0]) is None
            if old is not None:
                assert server.sessions[old.key] is old and old.connected
                assert not links[0][1].closed and old._transport_cleanup is None
            return False
        await until(lambda: created[0].rx_seq == observed_sequence or writer.closed)
        assert not writer.closed
        return True

    try:
        await until(lambda: writer.frames or writer.closed)
        assert len(created) == 1 and not writer.closed
        if not await inject('welcome'):
            return
        send(peer.ack(0, 1))
        await until(lambda: len(writer.frames) >= 2 or writer.closed)
        if not await inject('stop_ack'):
            return
        send(peer.ack(0, 2))
        await until(lambda: created[0].rx_seq == sequence or writer.closed)
        if not await inject('stopped'):
            return
        send(peer.frame(wire.STATE, 0, bytes(20)))
        await until(lambda: len(writer.frames) >= 3 or writer.closed)
        if not await inject('offer_ack'):
            return
        send(peer.ack(0, 3))
        await until(lambda: created[0].rx_seq == sequence or writer.closed)
        if not await inject('offer_v2'):
            return
        send(v2.offer(0, 15))
        await until(lambda: len(writer.frames) >= 4 or writer.closed)
        if not await inject('confirm'):
            return
        send(v2.ack(0, 4))
        await until(lambda: server.transport.negotiated_identity(created[0]) == v2.identity or writer.closed)
        current = created[0]
        assert not writer.closed and server.sessions[current.key] is current
        assert not current.ready and current.controller is None
        assert current.estimation.imu_count == 0 and not current.estimation.samples
        assert current.estimation.snapshot_estimate() is None and current.odom.previous is None
        assert current.map.rays == 0 and not current.trajectory
        assert not {'state', 'imu', 'tof'} & set(published)
        freshness = server.transport.freshness(current).value
        assert freshness.last_state_ns is freshness.last_imu_ns is None
        assert freshness.last_tof_ns == (None, None, None)
    finally:
        if replacement:
            assert callbacks == []
        await finish(server, *links)
        assert not server.transport.handlers and not server.transport._retiring


@pytest.mark.parametrize('replacement', [False, True], ids=['first', 'replacement'])
@pytest.mark.parametrize('phase', ['welcome', 'stop_ack', 'stopped', 'offer_ack', 'offer_v2', 'confirm'])
@pytest.mark.parametrize('stream', TELEMETRY)
def test_retained_telemetry_phases(tmp_path, replacement, phase, stream):
    asyncio.run(exchange(tmp_path, replacement, stream, phase))


@pytest.mark.parametrize('replacement', [False, True], ids=['first', 'replacement'])
@pytest.mark.parametrize('stream,fault', [
    ('state', 'truncated'), ('state', 'invalid_value'),
    ('imu', 'truncated'), ('imu', 'invalid_value'), ('imu', 'unadvertised'),
    ('tof', 'truncated'), ('tof', 'invalid_value'), ('tof', 'unadvertised'),
    ('log', 'invalid_value'), ('imu', 'extra_ack'), ('imu', 'command'),
    ('imu', 'robot'), ('imu', 'session'), ('imu', 'sequence'),
])
def test_invalid_tail_cannot_finish_negotiation(tmp_path, replacement, stream, fault):
    asyncio.run(exchange(tmp_path, replacement, stream, 'offer_v2', fault))
