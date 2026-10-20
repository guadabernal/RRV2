import asyncio
from dataclasses import replace

import pytest

from test_origin_publication import fixture
from test_negotiated_runtime import FleetServer, DEMO_TOKEN, PolicyOptions, P, V, Writer, until, wire
from rrv2.protocol.types import Ok


@pytest.mark.parametrize('fault', [None, 'unadvertised', 'truncated'])
def test_negotiation_imu_is_validated_without_publishing_or_refreshing_pose(tmp_path, fault):
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path,
                             protocol_options=PolicyOptions('require_v2', 15))
        assert type(await server.recorder.astart()) is Ok
        reader, writer = asyncio.StreamReader(), Writer()
        task = asyncio.create_task(server._accept(reader, writer))
        capabilities = 3 if fault == 'unadvertised' else 3 | wire.IMU_SENSOR
        reader.feed_data(P.hello(DEMO_TOKEN.encode(), capabilities, True).encode())
        await until(lambda: len(writer.frames) == 1)
        session = server.sessions[wire.robot_key(1)]
        published = []
        server._publish_optional = lambda s, topic, *_a, **_k: published.append(topic)
        payload = wire.IMU_DATA.pack(1, 0, 0, 0, 1, 0, 0, 0, 0, 0, 9.8, 0)
        try:
            reader.feed_data(P.frame(wire.IMU, 2, payload[:-1] if fault == 'truncated' else payload).encode())
            if fault:
                await until(lambda: writer.closed)
                return
            reader.feed_data(P.ack(3, 1).encode())
            await until(lambda: len(writer.frames) == 2)
            reader.feed_data(P.frame(wire.IMU, 4, payload).encode()
                             + P.frame(wire.STATE, 5, bytes(20)).encode() + P.ack(6, 2).encode())
            await until(lambda: len(writer.frames) == 3)
            reader.feed_data(P.ack(7, 3).encode() + P.frame(wire.IMU, 8, payload).encode()
                             + V.offer(9, 15).encode())
            await until(lambda: len(writer.frames) == 4)
            reader.feed_data(V.ack(10, 4).encode())
            await until(lambda: server.transport.negotiated_identity(session) == V.identity)
            assert not writer.closed and not session.ready
            assert session.estimation.imu_count == 0 and session.estimation.last_imu_at == 0
            assert not session.estimation.samples and session.odom.previous is None
            assert session.estimation.snapshot_estimate() is None and 'imu' not in published
            reader.feed_data(P.frame(wire.IMU, 11, payload).encode())
            await until(lambda: writer.closed)
        finally:
            reader.feed_eof()
            await task
            await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('fault', ['extra_ack', 'command', 'identity', 'sequence',
                                  'truncated', 'unadvertised'])
def test_upgrade_tail_rejects_invalid_legacy_traffic(tmp_path, fault):
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path,
                             protocol_options=PolicyOptions('require_v2', 15))
        assert type(await server.recorder.astart()) is Ok
        reader, writer = asyncio.StreamReader(), Writer()
        task = asyncio.create_task(server._accept(reader, writer))
        caps = 3 if fault == 'unadvertised' else 3 | wire.IMU_SENSOR
        reader.feed_data(P.hello(DEMO_TOKEN.encode(), caps, True).encode())
        try:
            await until(lambda: len(writer.frames) == 1)
            reader.feed_data(P.ack(2, 1).encode())
            await until(lambda: len(writer.frames) == 2)
            reader.feed_data(P.frame(wire.STATE, 3, bytes(20)).encode() + P.ack(4, 2).encode())
            await until(lambda: len(writer.frames) == 3)
            payload = wire.IMU_DATA.pack(1, 0, 0, 0, 1, 0, 0, 0, 0, 0, 9.8, 0)
            frame = P.frame(wire.IMU, 6, payload)
            bad = {
                'extra_ack': P.ack(6, 3),
                'command': P.command(6, wire.STOP),
                'identity': replace(frame, session_id=frame.session_id + 1),
                'sequence': replace(frame, seq=5),
                'truncated': replace(frame, payload=payload[:-1]),
                'unadvertised': frame,
            }[fault]
            reader.feed_data(P.ack(5, 3).encode() + bad.encode() + V.offer(7, 15).encode())
            await until(lambda: writer.closed)
            assert not any(f.version == 2 for f in writer.frames)
        finally:
            reader.feed_eof()
            await task
            await server.close()
    asyncio.run(run())


def test_upgrade_tail_flood_and_late_offer_cannot_extend_deadline():
    from test_negotiation import context, policy, send
    p = policy()
    p.begin(context())
    p.encode(P.command(1, 0))
    send(p, p.received(context(), P.ack(2, 1)))
    p.received(context(), P.ack(3, 2))
    send(p, p.tick(context(stopped=True)))
    p.received(context(), P.ack(4, 3))
    deadline = p.deadline
    for seq in range(5, 1005):
        result = p.received(context(now=deadline-1005+seq), P.frame(wire.STATE, seq, bytes(20)))
        assert result.dispatch_legacy and result.mode == 'negotiating'
        assert p.deadline == deadline and not p.samples
    assert p.received(context(now=deadline), V.offer(1005)).mode == 'closed'


def test_reset_during_awaited_state_control_cannot_reach_old_estimator():
    from test_origin_publication import sample
    async def run():
        owner, peer, session, evidence = fixture()
        assert type(await owner.publish(peer, evidence)) is Ok
        entered, release = asyncio.Event(), asyncio.Event()
        async def control(_):
            entered.set()
            await release.wait()
            return Ok(None)
        server = owner.server
        server.lifecycle = owner
        server.transport.negotiated_identity = lambda _: peer.source.identity
        server.control.receive_feature = control
        task = asyncio.create_task(FleetServer._receive_feature(server, session,
                                    sample(peer, evidence.revision, 1, 1100)))
        await entered.wait()
        peer.close_admission()
        release.set()
        assert await task == Ok(None)
        assert session.estimation.snapshot_estimate() is None
    asyncio.run(run())
