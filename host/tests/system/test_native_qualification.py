import asyncio
from pathlib import Path
import sys
import struct
import time

import pytest
import fleet_protocol as wire
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_peer_support import build_native_peer
from native_peer_driver import NativeDriver, TOKEN, floor_ranges
from rrv2.protocol.contracts import Frame, HEADER, MAX_PAYLOAD, decode_frame
from rrv2.protocol.features import AuthorityRequest, RequestMeta, MotionRequest
from rrv2.protocol.feature_wire import decode_event, encode_request
from rrv2.protocol.lifecycle_wire import decode_event as decode_lifecycle
from rrv2.simulation.native import NativePeer, MAX_BYTES, MAX_FRAMES
from rrv2.simulation.proxy import FaultProxy, read_frame


@pytest.fixture(scope='module', params=['bno085', 'wt901'])
def native(request, tmp_path_factory):
    return build_native_peer(request.param, tmp_path_factory.mktemp('native-parent') / request.param)


async def command(driver, request):
    kind, raw = encode_request(request)
    raw = bytearray(raw); raw[1:33] = TOKEN
    seq = await driver.frame(kind, bytes(raw))
    return await driver.ack(seq)


async def configured(native, deadline):
    driver = NativeDriver()
    proxy = FaultProxy(max_connections=1)
    peer = NativePeer(native[0], deadline=deadline)
    try:
        port = await driver.start()
        await proxy.start('127.0.0.1', port)
        await peer.start('127.0.0.1', proxy.port)
        await driver.negotiate()
        for sensor in range(3):
            await peer.inject_tof(sensor, floor_ranges())
        await driver.configure(native[1])
        await driver.until(lambda: any(f.kind == 14 and decode_lifecycle(f.payload, driver.identity).kind == 'epoch'
            and decode_lifecycle(f.payload, driver.identity).phase == 'complete' for f in driver.frames))
        status = await driver.lifecycle('status', 1)
        assert status.phase == 'complete' and status.current_epoch == 1
        await driver.until(lambda: any(f.kind == 2 for f in driver.frames))
        await driver.until(lambda: peer.snapshot().safety_reason == 1)
        await driver.until(lambda: peer.snapshot().permit_until_us > (peer.snapshot().native_ms + 50) * 1000)
        return driver, proxy, peer, status
    except BaseException:
        await peer.close(); await proxy.close(); await driver.close()
        raise


async def moving(driver, peer, revision):
    ack = await command(driver, AuthorityRequest(RequestMeta(driver.identity, 0), 'acquire', 77, 0,
                                                revision.config_epoch, 300, revision.active_hash))
    assert ack.payload[4] == 0
    await driver.until(lambda: any(f.kind == 11 and decode_event(f, driver.identity).reason == 9 for f in driver.frames))
    grant = next(decode_event(f, driver.identity) for f in reversed(driver.frames)
                 if f.kind == 11 and decode_event(f, driver.identity).reason == 9)
    epoch = next(metric.value for metric in grant.metrics if metric.id == 12)
    state = await driver.until(lambda: next((decode_event(f, driver.identity, lifecycle=True)
        for f in reversed(driver.frames) if f.version == 2 and f.kind == 2
        and decode_event(f, driver.identity, lifecycle=True).stamp.acquired_us > grant.occurred_us), None))
    request = MotionRequest(RequestMeta(driver.identity, 0), 'drive_speed', 77, epoch, revision.config_epoch,
                            state.stamp.acquisition_id, revision.active_hash, 100, 100, 300)
    ack = await command(driver, request)
    assert ack.payload[4] == 0
    await driver.until(lambda: peer.snapshot().left_percent > 0 and peer.snapshot().right_percent > 0)
    return request


async def shutdown(driver, proxy, peer):
    await peer.close(); await proxy.close(); await driver.close()
    assert peer.snapshot().child_returncode == 0, peer.stderr
    assert not peer.stderr
    assert peer.snapshot().queued_frames == peer.snapshot().queued_bytes == 0
    assert proxy.connections == proxy.queued_bytes == 0


def test_real_lifecycle_acquisition_reset_and_safety(native):
    async def run():
        started = time.monotonic(); deadline = started + 12
        driver, proxy, peer, status = await configured(native, deadline)
        try:
            timed = await driver.lifecycle('time', 2)
            assert 0 < timed.received_us <= timed.admitted_us
            await driver.until(lambda: {decode_event(f, driver.identity, lifecycle=True).stamp.stream
                for f in driver.frames if f.version == 2 and f.kind in (2, 3, 7)}
                >= {'state', 'imu', 'tof:0', 'tof:1', 'tof:2'})
            samples = [decode_event(f, driver.identity, received_ns=2**64-1, lifecycle=True)
                       for f in driver.frames if f.version == 2 and f.kind in (2, 3, 7)]
            assert {s.stamp.stream for s in samples} >= {'state', 'imu', 'tof:0', 'tof:1', 'tof:2'}
            assert all(s.stamp.native_epoch == 1 and s.stamp.received_ns == 2**64-1 for s in samples)
            assert all(s.payload[12] == 64 and s.payload[13] == 2 and len(s.payload) == 1911
                       for s in samples if s.kind == 'tof')
            assert all(s.stamp.acquisition_id > 0 for s in samples)
            reset = await driver.lifecycle('reset', 3, expected_epoch=1, revision=status.result.revision)
            completed = await driver.until(lambda: next((f for f in driver.frames if f.kind == 14
                and decode_lifecycle(f.payload, driver.identity).id == reset.id
                and decode_lifecycle(f.payload, driver.identity).result.completed_us), None))
            evidence = decode_lifecycle(completed.payload, driver.identity)
            assert evidence.result.code is None and evidence.result.epoch == 2
            await driver.until(lambda: any(f.kind in (2, 3, 7) and f.seq > completed.seq for f in driver.frames))
            later = [decode_event(f, driver.identity, lifecycle=True) for f in driver.frames
                     if f.version == 2 and f.kind in (2, 3, 7) and f.seq > completed.seq]
            assert all(s.stamp.native_epoch == 2 and s.stamp.acquired_us > evidence.result.completed_us for s in later)
            for sensor in range(3):
                await peer.inject_tof(sensor, (0,) * 64)
            await driver.until(lambda: peer.snapshot().safety_reason == 4)
            ack = await command(driver, MotionRequest(RequestMeta(driver.identity, 0), 'drive_speed', 77, 1,
                status.result.revision.config_epoch, 1, status.result.revision.active_hash, 100, 100, 100))
            assert ack.payload[4] != 0
            snap = await peer.observe()
            assert snap.left_percent == snap.right_percent == 0
            assert snap.safety_reason == 4
        finally:
            await shutdown(driver, proxy, peer)
        assert time.monotonic() < deadline
    asyncio.run(run())


def test_autonomous_expiry_when_python_and_pipe_output_stall(native):
    async def run():
        deadline = time.monotonic() + 12
        driver, proxy, peer, status = await configured(native, deadline)
        try:
            await moving(driver, peer, status.result.revision)
            before = await peer.observe()
            time.sleep(2.2)
            after = await peer.observe()
            assert after.native_ms >= before.native_ms + 2000
            assert after.left_percent == after.right_percent == 0 and after.mode == 0
            assert after.stopped_at_ms and after.stopped_at_ms <= before.motor_deadline_ms + 10
            assert after.blocked_pipe_writes > 0
            assert after.pipe_peak_bytes <= 16384 and after.output_peak_bytes <= 8192
            assert after.queued_bytes <= MAX_BYTES and after.queued_frames <= 2 * MAX_FRAMES
        finally:
            await shutdown(driver, proxy, peer)
        assert time.monotonic() < deadline
    asyncio.run(run())


def test_native_stop_parser_survives_stalled_fake_socket_output(native):
    async def run():
        deadline = time.monotonic() + 12
        driver, proxy, peer, status = await configured(native, deadline)
        try:
            await moving(driver, peer, status.result.revision)
            await peer.set_output_limit(0)
            request = MotionRequest(RequestMeta(driver.identity, 0), 'stop', 0, 0, 0, 0, bytes(32))
            kind, raw = encode_request(request); raw = bytearray(raw); raw[1:33] = TOKEN
            seq = await driver.frame(kind, bytes(raw))
            await driver.until(lambda: peer.snapshot().parsed_seq >= seq and peer.snapshot().mode == 0)
            snap = await peer.observe()
            assert snap.left_percent == snap.right_percent == 0 and snap.parsed_seq == seq
            await peer.set_output_limit(8192)
            assert (await driver.ack(seq)).payload[4] == 0
        finally:
            await shutdown(driver, proxy, peer)
        assert time.monotonic() < deadline
    asyncio.run(run())


@pytest.mark.parametrize('version', (1, 2))
def test_proxy_matches_canonical_codec_supported_kinds(version):
    async def run():
        for kind in range(256):
            prefix = HEADER.pack(b'RR', version, kind, 0, 1, 1, 0, 0)
            raw = prefix + (struct.pack('<Q', 2) if version == 2 else b'')
            reader = asyncio.StreamReader(); reader.feed_data(raw); reader.feed_eof()
            try:
                expected = decode_frame(raw, allow_v2=True)
            except ValueError:
                with pytest.raises(ValueError):
                    await read_frame(reader)
            else:
                assert await read_frame(reader) == expected
    asyncio.run(run())


@pytest.mark.parametrize('field,value', [('magic', b'XX'), ('version', 3), ('size', MAX_PAYLOAD + 1),
                                         ('robot', 0), ('session', 0), ('kind', 15)])
def test_proxy_rejects_malformed_prefix_without_waiting_for_body(field, value):
    async def run():
        fields = dict(magic=b'RR', version=2, kind=14, size=49, robot=1, session=1, seq=0, uptime=0)
        fields[field] = value
        reader = asyncio.StreamReader()
        reader.feed_data(HEADER.pack(*fields.values()))
        with pytest.raises(ValueError):
            await asyncio.wait_for(read_frame(reader), .1)
    asyncio.run(run())


def test_proxy_maximum_payload_and_zero_boot_rejection():
    async def run():
        frame = Frame(14, 1, 1, 0, 0, bytes(MAX_PAYLOAD), 2, 2)
        reader = asyncio.StreamReader(); reader.feed_data(frame.encode())
        assert await read_frame(reader) == frame
        raw = bytearray(frame.encode()); raw[HEADER.size:HEADER.size+8] = bytes(8)
        reader = asyncio.StreamReader(); reader.feed_data(raw)
        with pytest.raises(ValueError):
            await read_frame(reader)
    asyncio.run(run())


@pytest.mark.parametrize('count', (4, 8, 16))
def test_bounded_native_lifecycle_inventory(native, count):
    async def run():
        deadline = time.monotonic() + 20
        drivers, proxies, peers = [], [], []
        try:
            for robot in range(1, count + 1):
                driver = NativeDriver(); drivers.append(driver)
                proxy = FaultProxy(max_connections=1); proxies.append(proxy)
                port = await driver.start(); await proxy.start('127.0.0.1', port)
                peer = NativePeer(native[0], robot_id=robot, boot_seed=100 + robot * 10, deadline=deadline)
                peers.append(peer); await peer.start('127.0.0.1', proxy.port)
            await asyncio.gather(*(driver.negotiate() for driver in drivers))
            events = await asyncio.gather(*(driver.lifecycle('time', 1) for driver in drivers))
            assert len({event.identity.robot_id for event in events}) == count
            assert len({event.identity.boot_id for event in events}) == count
            assert all(0 < event.received_us <= event.admitted_us for event in events)
            await peers[0].set_output_limit(0)
            progressed = await drivers[-1].lifecycle('time', 2)
            assert progressed.admitted_us >= events[-1].admitted_us
            request = MotionRequest(RequestMeta(drivers[0].identity, 0), 'stop', 0, 0, 0, 0, bytes(32))
            kind, raw = encode_request(request); raw = bytearray(raw); raw[1:33] = TOKEN
            seq = await drivers[0].frame(kind, bytes(raw))
            await drivers[0].until(lambda: peers[0].snapshot().parsed_seq >= seq)
            assert peers[0].snapshot().left_percent == peers[0].snapshot().right_percent == 0
            assert all(p.snapshot().queued_bytes <= MAX_BYTES and p.snapshot().queued_frames <= 2 * MAX_FRAMES for p in peers)
        finally:
            await asyncio.gather(*(peer.close() for peer in peers))
            await asyncio.gather(*(proxy.close() for proxy in proxies))
            await asyncio.gather(*(driver.close() for driver in drivers))
        assert all(p.snapshot().child_returncode == 0 and not p.stderr for p in peers)
        assert all(p.snapshot().queued_bytes == p.snapshot().queued_frames == 0 for p in peers)
        assert time.monotonic() < deadline
    asyncio.run(run())


@pytest.mark.parametrize('count', (4, 8, 16))
def test_real_fleet_server_admission_stop_and_source_replacement(native, count, tmp_path):
    from rrv2.runtime.server import FleetServer
    from rrv2.protocol.negotiation import PolicyOptions
    async def run():
        deadline = time.monotonic() + 25
        server = FleetServer(TOKEN.decode(), capture_dir=tmp_path, max_robots=count,
                             protocol_options=PolicyOptions('require_v2', 15))
        proxies, peers = [], []
        async def until(predicate):
            async with asyncio.timeout(max(0, deadline - time.monotonic() - 3)):
                while not predicate():
                    await asyncio.sleep(.01)
        def fresh_states():
            states = []
            for session in server.sessions.values():
                identity = server.transport.negotiated_identity(session)
                if identity is None:
                    return None
                state = server.control.configurations.raw_state(identity)
                if (state is None or state.identity != identity or state.acquisition_id == 0
                        or state.acquired_us == 0 or not 0 <= time.monotonic_ns()-state.received_ns <= 350_000_000):
                    return None
                states.append(state)
            return states if len(states) == count else None
        try:
            await server.start('127.0.0.1', 0)
            for robot in range(1, count + 1):
                proxy = FaultProxy(max_connections=1); proxies.append(proxy)
                await proxy.start('127.0.0.1', server.port)
                peer = NativePeer(native[0], robot_id=robot, boot_seed=100 + robot * 10, deadline=deadline)
                peers.append(peer); await peer.start('127.0.0.1', proxy.port)
            await until(lambda: len(server.snapshot()['robots']) == count and
                        all(p.snapshot().version == 2 for p in peers))
            await until(fresh_states)
            initial_states = {state.identity.robot_id: state for state in fresh_states()}
            await until(lambda: (states := fresh_states()) and all(
                state.acquisition_id > initial_states[state.identity.robot_id].acquisition_id
                and state.acquired_us >= initial_states[state.identity.robot_id].acquired_us
                and state.received_ns > initial_states[state.identity.robot_id].received_ns for state in states))
            first = peers[0].snapshot()
            await peers[0].set_output_limit(0)
            other_before = peers[-1].snapshot().native_ms
            await server.stop(['000000000001'])
            await until(lambda: peers[0].snapshot().parsed_seq > first.parsed_seq)
            await until(lambda: peers[-1].snapshot().native_ms > other_before + 50)
            assert peers[0].snapshot().left_percent == peers[0].snapshot().right_percent == 0
            await peers[0].close(); await proxies[0].close()
            replacement_proxy = FaultProxy(max_connections=1); proxies.append(replacement_proxy)
            await replacement_proxy.start('127.0.0.1', server.port)
            replacement = NativePeer(native[0], robot_id=1, boot_seed=10000, deadline=deadline)
            peers.append(replacement); await replacement.start('127.0.0.1', replacement_proxy.port)
            await until(lambda: replacement.snapshot().version == 2)
            assert replacement.snapshot().boot_id != first.boot_id
            await until(lambda: any(robot['robot_id'] == '000000000001' and
                robot['session_id'] == replacement.snapshot().session_id for robot in server.snapshot()['robots']))
        finally:
            await asyncio.gather(*(peer.close() for peer in peers))
            await asyncio.gather(*(proxy.close() for proxy in proxies))
            await server.close()
        assert all(p.snapshot().child_returncode == 0 and not p.stderr for p in peers)
        assert all(p.snapshot().queued_bytes == p.snapshot().queued_frames == 0 for p in peers)
        assert time.monotonic() < deadline
    asyncio.run(run())


def test_start_close_race_observes_child_settlement(native, monkeypatch):
    async def run():
        entered, release = asyncio.Event(), asyncio.Event()
        actual = asyncio.create_subprocess_exec
        async def delayed(*args, **kwargs):
            entered.set(); await release.wait()
            return await actual(*args, **kwargs)
        monkeypatch.setattr(asyncio, 'create_subprocess_exec', delayed)
        driver = NativeDriver()
        port = await driver.start()
        peer = NativePeer(native[0], deadline=time.monotonic() + 8)
        starting = asyncio.create_task(peer.start('127.0.0.1', port))
        await entered.wait()
        closing = asyncio.create_task(peer.close())
        await asyncio.sleep(0)
        release.set()
        await asyncio.gather(starting, closing)
        await driver.close()
        assert peer.snapshot().child_returncode == 0 and not peer.stderr
        assert peer.snapshot().queued_bytes == peer.snapshot().queued_frames == 0
    asyncio.run(run())


def test_stalled_child_does_not_block_another_native_peer(native):
    import os
    import signal
    async def run():
        deadline = time.monotonic() + 10
        drivers, peers = [], []
        try:
            for robot in (1, 2):
                driver = NativeDriver(); drivers.append(driver)
                port = await driver.start()
                peer = NativePeer(native[0], robot_id=robot, deadline=deadline); peers.append(peer)
                await peer.start('127.0.0.1', port); await driver.negotiate()
            os.kill(peers[0].snapshot().child_pid, signal.SIGSTOP)
            response = await drivers[1].lifecycle('time', 1)
            assert response.received_us > 0
            ack = await command(drivers[1], MotionRequest(RequestMeta(drivers[1].identity, 0),
                'stop', 0, 0, 0, 0, bytes(32)))
            assert ack.payload[4] == 0
        finally:
            await asyncio.gather(*(peer.close() for peer in peers))
            await asyncio.gather(*(driver.close() for driver in drivers))
        assert peers[0].snapshot().child_returncode == -signal.SIGKILL
        assert peers[1].snapshot().child_returncode == 0
        assert all(peer.snapshot().queued_bytes == peer.snapshot().queued_frames == 0 for peer in peers)
        assert time.monotonic() < deadline
    asyncio.run(run())


def test_partial_native_selected_bytes_survive_bridge_assembly(native):
    async def run():
        deadline = time.monotonic() + 10
        driver = NativeDriver(); proxy = FaultProxy(max_connections=1)
        peer = NativePeer(native[0], deadline=deadline)
        try:
            await proxy.start('127.0.0.1', await driver.start())
            await peer.start('127.0.0.1', proxy.port); await driver.negotiate()
            await peer.set_output_limit(1)
            operation = asyncio.create_task(driver.lifecycle('time', 1))
            await asyncio.sleep(.05)
            assert not operation.done()
            await peer.set_output_limit(8192)
            event = await operation
            snap = await peer.observe()
            assert 0 < event.received_us <= event.admitted_us < snap.native_ms * 1000
            assert peer.snapshot().failure is None
        finally:
            await shutdown(driver, proxy, peer)
    asyncio.run(run())


def test_native_requires_one_bounded_absolute_deadline():
    with pytest.raises(ValueError):
        NativePeer('unused', deadline=time.monotonic() + 56)
    with pytest.raises(ValueError):
        NativePeer('unused', deadline=time.monotonic() - 1)


def test_synthetic_encoder_input_reaches_actual_state_acquisition(native):
    async def run():
        deadline = time.monotonic() + 10
        driver, proxy, peer, _ = await configured(native, deadline)
        try:
            await peer.inject_encoders(1, 2)
            sample = await driver.until(lambda: next((decode_event(f, driver.identity, lifecycle=True)
                for f in reversed(driver.frames) if f.version == 2 and f.kind == 2
                and struct.unpack_from('<ii', decode_event(f, driver.identity, lifecycle=True).payload) == (1, 2)), None))
            assert sample.stamp.acquisition_id > 0
            snap = await peer.observe()
            assert snap.left_encoder == 1 and snap.right_encoder == 2
        finally:
            await shutdown(driver, proxy, peer)
    asyncio.run(run())


def test_same_child_reconnect_retains_reset_and_fences_partial_transport(native):
    async def run():
        deadline = time.monotonic() + 15
        driver, proxy, peer, status = await configured(native, deadline)
        successor, next_proxy = NativeDriver(), FaultProxy(max_connections=1)
        try:
            reset = await driver.lifecycle('reset', 3, expected_epoch=1, revision=status.result.revision)
            original = await driver.until(lambda: next((decode_lifecycle(f.payload, driver.identity)
                for f in driver.frames if f.kind == 14 and decode_lifecycle(f.payload, driver.identity).id == reset.id
                and decode_lifecycle(f.payload, driver.identity).result.completed_us), None))
            await peer.set_output_limit(1)
            await asyncio.sleep(.03)
            before = await peer.observe()
            retired = await peer.disconnect()
            assert not retired.connected and retired.child_pid == before.child_pid and retired.child_returncode is None
            assert retired.left_percent == retired.right_percent == 0
            await driver.close(); await proxy.close()
            await peer.set_output_limit(8192)
            await next_proxy.start('127.0.0.1', await successor.start())
            await peer.reconnect('127.0.0.1', next_proxy.port)
            await successor.negotiate()
            assert not any(f.version == 2 and f.kind in (2, 3, 7) for f in successor.frames)
            retained = await successor.lifecycle('status', 9, lookup=reset.id)
            assert retained.result == original.result and retained.current_epoch == 2
            after = await peer.observe()
            assert after.child_pid == before.child_pid and after.boot_id == before.boot_id
            assert after.session_id != before.session_id and after.native_ms >= before.native_ms
            assert after.clock_base_us == before.clock_base_us
            assert after.clock_origin_steady_ns == before.clock_origin_steady_ns
            assert after.host_launch_started_ns == before.host_launch_started_ns
            assert after.host_first_reply_ns == before.host_first_reply_ns
            assert 0 < after.host_launch_started_ns <= after.host_first_reply_ns
            assert after.owned_tasks <= 5 and after.failure is None
            await successor.until(lambda: any(f.version == 2 and f.kind in (2, 3, 7) for f in successor.frames))
        finally:
            await peer.close(); await proxy.close(); await driver.close()
            await next_proxy.close(); await successor.close()
        assert peer.snapshot().child_returncode == 0 and not peer.stderr
        assert peer.snapshot().owned_tasks == 0
        assert time.monotonic() < deadline
    asyncio.run(run())


def test_pending_reset_failure_is_retained_across_same_child_reconnect(native):
    from rrv2.protocol.types import Code
    async def run():
        deadline = time.monotonic() + 15
        driver, proxy, peer, status = await configured(native, deadline)
        successor, next_proxy = NativeDriver(), FaultProxy(max_connections=1)
        try:
            await peer.hold_tof(True)
            await asyncio.sleep(.12)
            pending = await driver.lifecycle('reset', 55, expected_epoch=1, revision=status.result.revision)
            assert pending.result.code == Code.BUSY and not pending.result.completed_us
            before = await peer.observe()
            await peer.disconnect()
            await peer.hold_tof(False)
            await next_proxy.start('127.0.0.1', await successor.start())
            await peer.reconnect('127.0.0.1', next_proxy.port); await successor.negotiate()
            retained = await successor.lifecycle('status', 56, lookup=pending.id)
            assert retained.result.code == Code.FAILED and retained.phase == 'failed'
            assert retained.result.epoch == pending.result.epoch
            assert retained.result.began_us == pending.result.began_us and not retained.result.completed_us
            after = await peer.observe()
            assert after.boot_id == before.boot_id and after.child_pid == before.child_pid
            assert after.left_percent == after.right_percent == 0
        finally:
            await peer.close(); await proxy.close(); await driver.close()
            await next_proxy.close(); await successor.close()
        assert peer.snapshot().child_returncode == 0 and not peer.stderr
        assert peer.snapshot().owned_tasks == 0 and time.monotonic() < deadline
    asyncio.run(run())


def test_unconfigured_lifecycle_boot_has_only_pre_origin_control_state(native):
    from rrv2.protocol.features import Sample
    from rrv2.protocol.lifecycle import PreOriginState
    async def run():
        deadline = time.monotonic() + 10
        driver, proxy = NativeDriver(), FaultProxy(max_connections=1)
        peer = NativePeer(native[0], deadline=deadline)
        try:
            await proxy.start('127.0.0.1', await driver.start())
            await peer.start('127.0.0.1', proxy.port); await driver.negotiate()
            initial = await driver.lifecycle('status', 1)
            print('unconfigured', initial.current_epoch, initial.phase, initial.result.code, flush=True)
            assert initial.current_epoch == 0 and initial.phase == 'failed'
            observed_since = time.monotonic_ns()
            await asyncio.sleep(.12)
            observed_ns = time.monotonic_ns() - observed_since
            typed = [decode_event(f, driver.identity, lifecycle=True) for f in driver.frames
                     if f.version == 2 and f.kind in (2, 3, 7)]
            print('unconfigured_window_ns', observed_ns, 'pre_origin_states', len(typed), flush=True)
            assert typed and all(type(event) is PreOriginState for event in typed)
            assert all(event.identity == driver.identity and event.acquisition_id > 0 for event in typed)
            snap = await peer.observe()
            assert snap.left_percent == snap.right_percent == 0 and snap.native_epoch == 0
            await driver.configure(native[1])
            await driver.until(lambda: any(f.kind == 14 and decode_lifecycle(f.payload, driver.identity).kind == 'epoch'
                and decode_lifecycle(f.payload, driver.identity).phase == 'complete' for f in driver.frames))
            activated = await driver.lifecycle('status', 2)
            assert activated.current_epoch == 1 and activated.result.revision.config_epoch == 1
            await driver.until(lambda: any(type(event := decode_event(f, driver.identity, lifecycle=True)) is Sample
                and event.stamp.native_epoch == 1 and event.stamp.revision == activated.result.revision
                for f in driver.frames if f.version == 2 and f.kind == 2))
            print('configured', activated.current_epoch, activated.phase, activated.result.code, flush=True)
        finally:
            await shutdown(driver, proxy, peer)
    asyncio.run(run())


def test_socket_eof_preserves_native_boot_until_explicit_reconnect(native):
    async def run():
        deadline = time.monotonic() + 10
        driver = NativeDriver(); proxy = FaultProxy(max_connections=1)
        peer = NativePeer(native[0], deadline=deadline)
        successor = NativeDriver(); next_proxy = FaultProxy(max_connections=1)
        try:
            await proxy.start('127.0.0.1', await driver.start())
            await peer.start('127.0.0.1', proxy.port); await driver.negotiate()
            before = await peer.observe()
            await driver.close()
            await driver.until(lambda: not peer.snapshot().connected)
            retired = await peer.observe()
            assert retired.child_pid == before.child_pid and retired.child_returncode is None
            await next_proxy.start('127.0.0.1', await successor.start())
            await peer.reconnect('127.0.0.1', next_proxy.port); await successor.negotiate()
            timed = await successor.lifecycle('time', 1)
            assert timed.identity.boot_id == before.boot_id
            assert timed.identity.session_id != before.session_id
            assert peer.snapshot().failure is None
        finally:
            await peer.close(); await proxy.close(); await driver.close()
            await next_proxy.close(); await successor.close()
        assert peer.snapshot().child_returncode == 0 and not peer.stderr
        assert peer.snapshot().owned_tasks == 0
    asyncio.run(run())
