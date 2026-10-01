"""Deterministic fault semantics and public production caller interoperability."""
import asyncio
from dataclasses import replace
import random

import pytest
import fleet_protocol as wire
from rrv2.protocol.contracts import Frame, Offer, decode_frame
from rrv2.protocol.session import Credentials, ProtocolContext, create_policy, credential_field
from rrv2.protocol.negotiation import PolicyOptions
from rrv2.protocol.types import Ok, Error, Code, Identity, LegacyIdentity
from rrv2.simulation.faults import Faults, FaultLink, SECOND, MAX_TIME, reconnect_storm
from rrv2.simulation.peer import ProtocolPeer
from rrv2.simulation.proxy import FaultProxy, read_frame

TOKEN = b'0' * 32


def frame(seq=1, kind=6, version=1, payload=b'payload'):
    return Frame(kind, 1, 1, seq, 0, payload, version, 7 if version == 2 else 0)


def command(seq=1, op=wire.WELCOME, session=1):
    return Frame(5, 1, session, seq, 0, wire.COMMAND_DATA.pack(op, 0, 0, 0, TOKEN))


@pytest.mark.parametrize('version', [1, 2])
def test_exact_latency_bandwidth_and_fifo(version):
    item = frame(version=version)
    n = len(item.encode())
    link = FaultLink(up=Faults(delay_ns=3 * SECOND, bytes_per_second=n))
    assert link.submit('up', item, 0) == Ok('queued')
    assert link.submit('up', replace(item, seq=2), 0) == Ok('queued')
    assert link.take(4 * SECOND - 1) == ()
    assert link.take(4 * SECOND)[0].frame == item
    assert link.next_due_ns == 5 * SECOND
    assert link.take(5 * SECOND)[0].frame.seq == 2
    assert link.stats.queued_bytes == link.stats.queued_frames == 0


def test_fixed_seed_loss_and_jitter_match_independent_expected_draws():
    def run():
        link = FaultLink(seed=81, up=Faults(delay_ns=100, jitter_ns=50, loss_ppm=400000))
        expected, rng, due = [], random.Random(81), 0
        for seq in range(1, 101):
            drop = rng.randrange(1_000_000) < 400000
            result = link.submit('up', frame(seq), seq * 100)
            assert result == Ok('lost' if drop else 'queued')
            if not drop:
                due = max(due, seq * 100 + 100 + rng.randrange(51))
                expected.append((seq, due))
        delivered = link.take(20000)
        assert [(d.frame.seq, d.due_ns) for d in delivered] == expected
        assert link.stats.lost == 100 - len(expected)
        return delivered, link.stats
    assert run() == run()


@pytest.mark.parametrize('probability,delivered', [(0, 10), (1000000, 0)])
def test_loss_extremes(probability, delivered):
    link = FaultLink(up=Faults(loss_ppm=probability))
    for seq in range(10):
        link.submit('up', frame(seq), 0)
    assert len(link.take(0)) == delivered
    assert link.stats.lost == 10 - delivered


def test_half_open_is_directional_and_recovery_is_explicit():
    link = FaultLink(up=Faults(delay_ns=10))
    link.submit('up', frame(), 0)
    link.half_open('up')
    assert link.submit('up', frame(2), 0) == Ok('blackholed')
    link.submit('down', frame(3), 0)
    assert [item.direction for item in link.take(10)] == ['down']
    assert link.stats.blackholed == 2
    link.half_open('up', False)
    link.submit('up', frame(4), 10)
    assert link.take(20)[0].frame.seq == 4


@pytest.mark.parametrize('version', [1, 2])
def test_stale_ack_preserves_exact_identity_sequence_bytes(version):
    link = FaultLink(up=Faults(ack_delay_ns=5 * SECOND, ack_replay_ns=10 * SECOND))
    ack = frame(7, 4, version, wire.ACK_DATA.pack(99, 0))
    link.submit('up', ack, 0)
    assert link.take(5 * SECOND - 1) == ()
    first = link.take(5 * SECOND)[0]
    assert not first.replay and first.raw == ack.encode()
    link.submit('up', frame(8, version=version), 6 * SECOND)
    assert link.take(6 * SECOND)[0].frame.seq == 8
    stale = link.take(15 * SECOND)[0]
    assert stale.replay and stale.raw == first.raw and stale.frame == ack
    assert TOKEN.decode() not in repr(stale)


def test_replay_capacity_is_atomic_and_close_releases_all_bytes():
    link = FaultLink(max_frames=1, up=Faults(ack_replay_ns=1))
    assert link.submit('up', frame(kind=4), 0) == Error(Code.FULL)
    assert link.stats.queued_frames == 0
    big = FaultLink(max_bytes=4130)
    assert big.submit('up', frame(payload=bytes(4096)), 0) == Ok('queued')
    assert big.submit('up', frame(2), 0) == Error(Code.FULL)
    assert big.stats.queued_bytes <= 4130
    big.close(); big.close()
    assert big.stats.queued_bytes == 0 and big.stats.lost == 1
    assert big.submit('up', frame(), 0) == Error(Code.CLOSED)


@pytest.mark.parametrize('kwargs', [dict(loss_ppm=True), dict(loss_ppm=1000001), dict(jitter_ns=-1),
    dict(delay_ns=60 * SECOND + 1), dict(bytes_per_second=1.2), dict(ack_replay_ns=float('nan'))])
def test_invalid_fault_settings(kwargs):
    with pytest.raises(ValueError): Faults(**kwargs)


def test_backward_time_overflow_and_invalid_envelopes_fail_without_queue_growth():
    link = FaultLink(up=Faults(delay_ns=1))
    assert link.submit('up', frame(), MAX_TIME) == Error(Code.INVALID)
    assert link.stats.queued_bytes == 0
    with pytest.raises(ValueError): link.take(MAX_TIME - 1)
    with pytest.raises(ValueError): FaultLink().submit('up', replace(frame(), payload=bytes(4097)), 0)
    with pytest.raises(ValueError): FaultLink().submit('sideways', frame(), 0)


def test_storm_fixed_seed_bounded_sessions_and_boot_acquisition_continuity():
    script = reconnect_storm(seed=77, robots=16, attempts=256, interval_ns=SECOND, jitter_ns=SECOND)
    assert len(script) == 4096 and script == reconnect_storm(seed=77, robots=16, attempts=256, interval_ns=SECOND, jitter_ns=SECOND)
    assert all(script[i].at_ns <= script[i + 1].at_ns for i in range(len(script) - 1))
    assert all(len({e.session_id for e in script if e.robot_id == robot}) == 256 for robot in range(1, 17))
    with pytest.raises(ValueError): reconnect_storm(attempts=257)
    with pytest.raises(ValueError): reconnect_storm(robots=17)
    peer = ProtocolPeer(boot_id=7)
    for event in reconnect_storm(attempts=5):
        hello = peer.connect(event.session_id, event.at_ns)
        assert hello.session_id == event.session_id and hello.boot_id == 0
        assert peer.boot_id == 7 and not peer.active


def seal(value):
    span = credential_field(value)
    return Ok(value if span is None else replace(value, payload=value.payload[:span.start] + TOKEN + value.payload[span.stop:]))


def exchange(*, device_v2=True, host_mode='prefer_v2', faults=Faults(), limit=10 * SECOND):
    """Test executor uses only public policy, frame and peer APIs."""
    peer = ProtocolPeer(boot_id=7, negotiated=device_v2)
    link = FaultLink(up=faults, down=faults)
    policy = create_policy(Credentials(lambda _: True, seal), PolicyOptions(host_mode, 0 if host_mode == 'legacy' else 1))
    identity = LegacyIdentity(1, 1)
    state, stopped = 'new', False
    effects = []
    now = 0
    hello = peer.connect(1)
    assert hello.payload[4:36] == TOKEN

    def context():
        return ProtocolContext(identity, True, stopped, now // 1000, 5000, None, peer.capabilities)

    def apply(disposition):
        nonlocal identity, state
        state = disposition.mode
        for action in disposition.actions:
            effects.append(action.kind)
            if action.kind == 'send':
                encoded = policy.encode(action.frame)
                assert type(encoded) is Ok
                assert type(link.submit('down', decode_frame(encoded.value, allow_v2=True), now)) is Ok
            elif action.kind == 'set_version':
                assert policy.select_version(action.frame) == Ok(None)
                identity = Identity(1, action.frame.boot_id, 1)

    apply(policy.begin(context()))
    if state != 'closed':
        encoded = policy.encode(command())
        assert type(encoded) is Ok
        link.submit('down', decode_frame(encoded.value), now)
    for _ in range(200):
        for delivery in link.take(now):
            if delivery.direction == 'down':
                for reply in peer.receive(delivery.frame, now):
                    link.submit('up', reply, now)
                if not peer.active and type(peer.identity) is LegacyIdentity:
                    link.submit('up', peer.state(now), now)
            else:
                value = delivery.frame
                # Every frame passes the production selected codec before policy.
                decoded = policy.decode(delivery.raw)
                if type(decoded) is Error:
                    state = 'closed'; break
                if value.kind == wire.STATE:
                    stopped = True
                apply(policy.received(context(), value))
                if state == 'closed': break
        if state == 'closed' or policy.active_identity() is not None:
            break
        if state == 'legacy' and stopped:
            break
        apply(policy.tick(context()))
        if state == 'closed': break
        due = link.next_due_ns
        now = min(limit, max(now + 1_000_000, due if due is not None else limit))
        if now >= limit:
            apply(policy.tick(context())); break
    return policy, peer, state, effects


@pytest.mark.parametrize('host_mode', ['legacy', 'prefer_v2', 'require_v2'])
@pytest.mark.parametrize('device_v2', [False, True])
def test_real_public_policy_compatibility_matrix(host_mode, device_v2):
    policy, peer, state, effects = exchange(host_mode=host_mode, device_v2=device_v2)
    expected = 'closed' if host_mode == 'require_v2' and not device_v2 else 'active' if host_mode != 'legacy' and device_v2 else 'legacy'
    assert state == expected
    assert peer.active == (expected == 'active')
    assert ('resume_start' in effects) == (expected == 'active')
    assert (policy.active_identity() is not None) == (expected == 'active')


@pytest.mark.parametrize('faults', [Faults(delay_ns=3 * SECOND), Faults(loss_ppm=1000000), Faults(ack_delay_ns=5 * SECOND), Faults(bytes_per_second=10)])
def test_real_policy_fails_closed_under_total_negotiation_budget(faults):
    policy, peer, state, effects = exchange(faults=faults)
    assert state == 'closed' and policy.active_identity() is None and 'resume_start' not in effects


def test_small_seeded_delays_complete_and_acquisition_survives_reconnect():
    policy, peer, state, _ = exchange(faults=Faults(delay_ns=10_000_000, jitter_ns=1_000_000))
    assert state == 'active'
    first = peer.state(SECOND)
    assert first.version == 2 and first.boot_id == 7
    assert policy.decode(first.encode()) == Ok(first)
    # Source/acquisition counter is per boot, not per connection.
    peer.connect(2, 2 * SECOND)
    peer.receive(command(session=2), 2 * SECOND)
    offer = Frame(5, 1, 2, 2, 0, bytes([6]) + TOKEN + Offer(2, 2, 1).encode())
    peer.receive(offer, 2 * SECOND)
    peer.receive(Frame(8, 1, 2, 3, 0, Offer(2, 2, 1).encode(), 2, 7), 2 * SECOND)
    second = peer.state(3 * SECOND)
    assert int.from_bytes(second.payload[:8], 'little') > int.from_bytes(first.payload[:8], 'little')
    assert second.session_id != first.session_id and second.boot_id == first.boot_id


@pytest.mark.parametrize('mutation', ['identity', 'token', 'replay', 'version'])
def test_simulated_peer_rejects_invalid_current_session(mutation):
    peer = ProtocolPeer(); peer.connect(1)
    good = command(); peer.receive(good, 0)
    bad = replace(good, seq=2)
    if mutation == 'identity': bad = replace(bad, session_id=2)
    elif mutation == 'token': bad = replace(bad, payload=bad.payload[:-1] + b'x')
    elif mutation == 'replay': bad = good
    else: bad = replace(bad, version=2, boot_id=7)
    with pytest.raises(ValueError, match='simulated peer rejected frame'): peer.receive(bad, 0)
    with pytest.raises(ValueError): peer.state(0)


@pytest.mark.parametrize('device_v2', [False, True])
def test_loopback_actual_fleet_server_through_fault_proxy(tmp_path, device_v2):
    from rrv2.runtime.server import FleetServer
    async def run():
        server = FleetServer(TOKEN.decode(), capture_dir=tmp_path, protocol_options=PolicyOptions('prefer_v2', 1))
        proxy = FaultProxy(up=Faults(delay_ns=1_000_000), down=Faults(delay_ns=1_000_000))
        writer = None
        try:
            await server.start('127.0.0.1', 0)
            await proxy.start('127.0.0.1', server.transport.port)
            reader, writer = await asyncio.open_connection('127.0.0.1', proxy.port)
            peer = ProtocolPeer(negotiated=device_v2)
            writer.write(peer.connect(1).encode()); await writer.drain()
            for tick in range(1, 8):
                incoming = await asyncio.wait_for(read_frame(reader), 2)
                for reply in peer.receive(incoming, tick * 1_000_000):
                    writer.write(reply.encode())
                if peer.active or type(peer.identity) is LegacyIdentity:
                    writer.write(peer.state(tick * 1_000_000).encode())
                await writer.drain()
                if peer.active or not device_v2: break
            await asyncio.sleep(.03)
            sessions = server.registry.sessions
            assert len(sessions) == 1
            session = sessions[wire.robot_key(1)]
            assert server.transport.negotiated_identity(session) == (Identity(1, 1, 1) if device_v2 else None)
            assert proxy.accepted == 1 and proxy.connections == 1
        finally:
            if writer is not None:
                writer.close(); await writer.wait_closed()
            await proxy.close(); await server.close()
            assert proxy.connections == 0 and proxy.queued_bytes == 0
    asyncio.run(run())


def test_proxy_loopback_scope_capacity_half_open_and_shutdown():
    async def run():
        async def echo(reader, writer):
            try:
                while True:
                    value = await read_frame(reader)
                    writer.write(value.encode()); await writer.drain()
            except (OSError, asyncio.IncompleteReadError): pass
            finally: writer.close(); await writer.wait_closed()
        listener = await asyncio.start_server(echo, '127.0.0.1', 0)
        proxy = FaultProxy(max_connections=1)
        writers = []
        try:
            with pytest.raises(ValueError): await proxy.start('192.0.2.1', 7447)
            await proxy.start('127.0.0.1', listener.sockets[0].getsockname()[1])
            reader, writer = await asyncio.open_connection('127.0.0.1', proxy.port); writers.append(writer)
            writer.write(frame().encode()); await writer.drain()
            assert await asyncio.wait_for(read_frame(reader), 1) == frame()
            other, writer2 = await asyncio.open_connection('127.0.0.1', proxy.port); writers.append(writer2)
            assert await asyncio.wait_for(other.read(1), 1) == b''
            assert proxy.rejected == 1
            proxy.half_open('up')
            writer.write(frame(2).encode()); await writer.drain()
            with pytest.raises(asyncio.TimeoutError): await asyncio.wait_for(read_frame(reader), .03)
            assert proxy.connections == 1
            proxy.half_open('up', False)
            writer.write(frame(3).encode()); await writer.drain()
            assert (await asyncio.wait_for(read_frame(reader), 1)).seq == 3
        finally:
            await proxy.close(); await proxy.close()
            for writer in writers: writer.close(); await writer.wait_closed()
            listener.close(); await listener.wait_closed()
        assert proxy.connections == proxy.queued_bytes == 0
    asyncio.run(run())


def test_baseline_simulator_is_unchanged():
    # Behavioral entry point remains the original class and its public defaults.
    from fleet_sim import SimRobot as Legacy
    from rrv2.simulation.robot import SimRobot, demo_profiles
    assert Legacy is SimRobot
    robot = SimRobot(1, demo_profiles(1)[wire.robot_key(1)], TOKEN.decode())
    assert robot.pwm == [0, 0] and robot.capabilities & wire.MOTORS
    assert not robot.capabilities & (1 << 31)


@pytest.mark.parametrize('case', ['truncated', 'oversize', 'bad-version', 'bad-magic'])
def test_proxy_bounded_parser_rejects_before_body_read(case):
    async def run():
        reader = asyncio.StreamReader(limit=8192)
        raw = bytearray(frame().encode())
        if case == 'truncated': raw = raw[:-1]
        elif case == 'oversize': raw[4:6] = (4097).to_bytes(2, 'little'); raw = raw[:26]
        elif case == 'bad-version': raw[2] = 3
        else: raw[0] = 0
        reader.feed_data(raw)
        if case == 'truncated': reader.feed_eof()
        with pytest.raises((ValueError, asyncio.IncompleteReadError)):
            await asyncio.wait_for(read_frame(reader), .2)
    asyncio.run(run())


def test_stale_ack_closes_real_active_policy_without_fabricated_identity():
    policy, peer, state, _ = exchange()
    assert state == 'active'
    sample = peer.state(SECOND)
    ctx = ProtocolContext(peer.identity, True, True, SECOND // 1000, 5000, None, peer.capabilities)
    assert policy.received(ctx, sample).mode == 'active'
    stale = replace(sample, kind=wire.ACK, payload=wire.ACK_DATA.pack(1, 0))
    assert policy.received(ctx, stale).mode == 'closed'
    assert policy.active_identity() is None


def test_proxy_queue_exhaustion_closes_connection_and_concurrent_close_joins():
    async def run():
        finished = asyncio.Event()
        async def consume(reader, writer):
            try: await reader.read()
            finally:
                writer.close(); await writer.wait_closed(); finished.set()
        listener = await asyncio.start_server(consume, '127.0.0.1', 0)
        proxy = FaultProxy(max_frames=1, up=Faults(delay_ns=5 * SECOND))
        writer = None
        try:
            await proxy.start('127.0.0.1', listener.sockets[0].getsockname()[1])
            reader, writer = await asyncio.open_connection('127.0.0.1', proxy.port)
            writer.write(frame().encode() + frame(2).encode()); await writer.drain()
            assert await asyncio.wait_for(reader.read(1), 1) == b''
            await asyncio.wait_for(finished.wait(), 1)
            await asyncio.wait_for(asyncio.gather(proxy.close(), proxy.close()), 1)
            assert proxy.failures == 1 and proxy.connections == 0 and proxy.queued_bytes == 0
        finally:
            if writer is not None: writer.close(); await writer.wait_closed()
            await proxy.close(); listener.close(); await listener.wait_closed()
    asyncio.run(run())


def test_no_global_random_state_or_import_started_work():
    before = random.getstate()
    FaultProxy(seed=91)
    link = FaultLink(seed=73)
    link.submit('up', frame(), 0)
    reconnect_storm(seed=99)
    assert random.getstate() == before


def test_proxy_close_before_accepted_callback_first_turn(monkeypatch):
    async def run():
        entered, release = asyncio.Event(), asyncio.Event()
        actual_start = asyncio.start_server
        async def delayed_start(callback, *args, **kwargs):
            async def delayed(reader, writer):
                entered.set()
                await release.wait()
                await callback(reader, writer)
            return await actual_start(delayed, *args, **kwargs)
        monkeypatch.setattr(asyncio, 'start_server', delayed_start)
        proxy = FaultProxy()
        # No target needs to exist: the deferred accept must reject before dial.
        await proxy.start('127.0.0.1', 1)
        reader, writer = await asyncio.open_connection('127.0.0.1', proxy.port)
        await asyncio.wait_for(entered.wait(), 1)
        closing = asyncio.create_task(proxy.close())
        await asyncio.sleep(0); await asyncio.sleep(0)
        release.set()
        await asyncio.wait_for(closing, 1)
        assert await asyncio.wait_for(reader.read(1), 1) == b''
        writer.close(); await writer.wait_closed()
        assert proxy.accepted == 0 and proxy.rejected == 1
        assert proxy.connections == proxy.queued_bytes == 0 and proxy.port is None
    asyncio.run(run())


def test_proxy_restart_and_close_during_startup(monkeypatch):
    async def run():
        entered, release = asyncio.Event(), asyncio.Event()
        actual_start = asyncio.start_server
        async def delayed_start(*args, **kwargs):
            entered.set(); await release.wait()
            return await actual_start(*args, **kwargs)
        monkeypatch.setattr(asyncio, 'start_server', delayed_start)
        proxy = FaultProxy()
        starting = asyncio.create_task(proxy.start('127.0.0.1', 1))
        await entered.wait()
        closing = asyncio.create_task(proxy.close())
        await asyncio.sleep(0); await asyncio.sleep(0)
        release.set()
        await asyncio.wait_for(asyncio.gather(starting, closing), 1)
        try:
            assert proxy.port is None
            monkeypatch.setattr(asyncio, 'start_server', actual_start)
            first = await proxy.start('127.0.0.1', 1)
            assert type(first) is int and proxy.port == first
            with pytest.raises(ValueError): await proxy.start('127.0.0.1', 1)
            await proxy.close()
            second = await proxy.start('127.0.0.1', 1)
            assert type(second) is int and proxy.port == second
        finally:
            await proxy.close()
    asyncio.run(run())
