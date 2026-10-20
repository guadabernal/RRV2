"""Actual runtime and public negotiated peers; no hardware or private policy edits."""
import asyncio
from dataclasses import replace
from pathlib import Path
import sys
import time

import pytest
import fleet_protocol as wire
from rrv2.runtime.server import FleetServer, DEMO_TOKEN
from rrv2.protocol.negotiation import PolicyOptions
from rrv2.config import Profile
from rrv2.protocol.types import Ok, Error, Code

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'fixtures/wire'))
from peers import Peer, Writer, until


async def connect(server, peer=Peer(), *, upgrade=True, token=DEMO_TOKEN.encode(), uptime=100):
    reader, writer = asyncio.StreamReader(), Writer()
    task = asyncio.create_task(server._accept(reader, writer))
    reader.feed_data(replace(peer.hello(token, upgrade=upgrade), uptime_ms=uptime).encode())
    await until(lambda: writer.frames or writer.closed)
    return reader, writer, task


async def prove(link, peer=Peer(), *, confirm=True, features=0):
    reader, writer, _ = link
    v2 = replace(peer, version=2)
    reader.feed_data(peer.ack(2, 1).encode())
    await until(lambda: len(writer.frames) >= 2 or writer.closed)
    assert writer.frames[-1].payload[0] == wire.STOP
    reader.feed_data(peer.frame(wire.STATE, 3, bytes(20)).encode() + peer.ack(4, 2).encode())
    await until(lambda: len(writer.frames) >= 3 or writer.closed)
    assert writer.frames[-1].payload[0] == 6
    reader.feed_data(peer.ack(5, 3).encode() + v2.offer(6, features).encode())
    await until(lambda: len(writer.frames) >= 4 or writer.closed)
    assert writer.frames[-1].kind == 8
    if confirm:
        reader.feed_data(v2.ack(7, 4).encode())


async def active(server, peer=Peer(), *, features=0):
    link = await connect(server, peer)
    await prove(link, peer, features=features)
    await until(lambda: server.transport.negotiated_identity(server.sessions[wire.robot_key(peer.robot_id)]) == replace(peer, version=2).identity)
    return link, server.sessions[wire.robot_key(peer.robot_id)]


async def finish(server, *links):
    for reader, writer, task in links:
        reader.feed_eof()
        if writer.gate:
            writer.gate.set()
    await asyncio.gather(*(link[2] for link in links), return_exceptions=True)
    await server.close()


@pytest.mark.parametrize('boot,session,uptime,relation', [(99, 10, 101, 'same_boot'), (99, 11, 1, 'same_boot'), (100, 10, 0, 'changed_boot')])
def test_actual_authenticated_replacement_fresh_owners_and_no_redrive(tmp_path, boot, session, uptime, relation):
    async def run():
        server = FleetServer(DEMO_TOKEN, profiles={wire.robot_key(1): Profile(calibrated=True)},
                             capture_dir=tmp_path, protocol_options=PolicyOptions('prefer_v2'))
        first, old = await active(server)
        new = None
        try:
            from rrv2.simulation.robot import SimRobot
            assert type(await server.recorder.astart()) is Ok
            assert server._bind_mapping(old) == Ok(None)
            assert type(old.mapping.observe_legacy_pose(50, old.odom.pose, 1)) is Ok
            assert type(old.mapping.observe_legacy_pose(150, old.odom.pose, 2)) is Ok
            sim = SimRobot(1, old.profile, DEMO_TOKEN)
            sim.uptime = lambda: 100
            frame = wire.unpack_tof(bytes([0]) + sim._tof())
            assert type(old.mapping.admit_legacy_frame(frame, 100, 3, True)) is Ok
            await until(lambda: type(old.mapping.revision()) is Ok)
            assert old.map.frames == 1 and old.map.rays > 0
            old.odom.pose.x_m = 4
            old.trajectory.clear()
            old.trajectory.append((4, 0))
            old.uptime_ms = 2**32 - 1
            generation = server.transport.connection_generation(old).value
            peer = Peer(boot_id=boot, session_id=session)
            new = await connect(server, peer, uptime=uptime)
            assert server.sessions[old.key] is old and old.connected
            before_proof = time.monotonic_ns()
            await prove(new, peer)
            await until(lambda: server.sessions[old.key] is not old)
            current = server.sessions[old.key]
            assert server.transport.negotiated_identity(current) == replace(peer, version=2).identity
            assert server.transport.connection_generation(current).value > generation
            freshness = server.transport.freshness(current).value
            assert freshness.last_rx_ns >= before_proof and freshness.last_state_ns is None
            assert server.transport.connection_generation(old) == Error(Code.STALE)
            assert not old.connected and first[1].closed
            assert current.estimation is not old.estimation and current.mapping is not old.mapping
            assert current.odom is not old.odom and current.map is None and old.map.frames == 1
            assert current.mapping.revision() == Error(Code.NOT_READY)
            assert current.odom.pose.x_m == 0 and not current.trajectory
            assert current.controller is None and not current.ready and not current.speed_mode
            assert current.goal is current.explorer is current.resume_explore is None
            assert not current.resume_sensors and current.config_snapshot is None
            event = current._recovery_event.data
            assert event['boot_relation'] == relation and event['continuity'] == 'fresh'
            assert event['previous_identity']['boot_id'] == 99
            assert [frame.payload[0] for frame in new[1].frames if frame.kind == wire.COMMAND] == [wire.WELCOME, wire.STOP, 6]
        finally:
            await finish(server, first, *([new] if new else []))
        assert server.close_result.settled
        assert all(worker.process.exitcode is not None and worker.task.done()
                   for worker in server._mapper_slots.workers)
    asyncio.run(run())


@pytest.mark.parametrize('failure', ['token', 'legacy', 'nack', 'boot', 'replay', 'unconfirmed', 'prepare'])
def test_rejected_candidate_leaves_existing_connection_untouched(tmp_path, failure):
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path, protocol_options=PolicyOptions('prefer_v2'))
        first, old = await active(server)
        baseline = len(first[1].frames)
        if failure == 'prepare':
            server.transport.hooks.prepare_recovery = lambda *args: Error(Code.INVALID)
        new = await connect(server, upgrade=failure != 'legacy', token=bytes(32) if failure == 'token' else DEMO_TOKEN.encode())
        try:
            if failure in ('nack', 'replay'):
                new[0].feed_data(Peer().ack(2 if failure == 'nack' else 1, 1, 1 if failure == 'nack' else 0).encode())
            elif failure in ('unconfirmed', 'prepare', 'boot'):
                await prove(new, confirm=failure == 'prepare')
                if failure == 'boot':
                    new[0].feed_data(Peer(version=2, boot_id=123).ack(7, 4).encode())
                if failure == 'unconfirmed':
                    assert server.sessions[old.key] is old
                    new[0].feed_eof()
            await until(lambda: new[1].closed)
            assert server.sessions[old.key] is old and old.connected
            assert server.transport.negotiated_identity(old) == Peer(version=2).identity
            assert len(first[1].frames) == baseline and not first[1].closed
            assert old._transport_cleanup is None
        finally:
            await finish(server, first, new)
    asyncio.run(run())


def test_v1_active_duplicate_still_rejected(tmp_path):
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        first = await connect(server, upgrade=False)
        old = server.sessions[wire.robot_key(1)]
        duplicate = await connect(server)
        try:
            assert duplicate[1].closed and not duplicate[1].frames
            assert server.sessions[old.key] is old and old.connected
        finally:
            await finish(server, first, duplicate)
    asyncio.run(run())


def test_default_uncalibrated_replacement_has_no_map_owner_to_alias(tmp_path):
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path, protocol_options=PolicyOptions('prefer_v2'))
        first, old = await active(server)
        new = await connect(server)
        try:
            assert old.map is None
            await prove(new)
            await until(lambda: new[1].closed or server.sessions[old.key] is not old)
            current = server.sessions[old.key]
            assert current is not old, 'REQ-T08b-2: absent optional maps must not reject recovery'
            assert current.map is None and current.mapping is not old.mapping
            assert not current.ready and current.controller is None
        finally:
            await finish(server, first, new)
    asyncio.run(run())


async def acquire_manual(server, session):
    """Real authority owner, with explicit correlated device reply collaborator."""
    import time
    from rrv2.control.configuration import RawState
    from rrv2.protocol.types import Revision
    from rrv2.protocol.features import RequestMeta, CommandResult, Event, Metric
    core = server.control.authority
    identity = server.transport.negotiated_identity(session)
    revision = Revision(1, 2, bytes([3])*32)
    async def send(request, *, assigned):
        meta = RequestMeta(identity, 50)
        assert assigned(meta) == Ok(None)
        assert core.receive(CommandResult(meta, 0)) == Ok(None)
        health = Event(identity, 1, 1000, None, None, 5, 9, 0, None, 0,
                       tuple(Metric(k, v) for k, v in ((11, request.owner_id), (12, 1),
                           (13, 351000), (14, 50), (15, 1), (16, 0))))
        assert core.receive(health) == Ok(None)
        return Ok(None)
    assert core.bind(identity, session.control, revision, send,
        lambda: server.sessions.get(session.key) is session and session.connected,
        lambda: RawState(identity, 1, 1000, time.monotonic_ns(), revision, 0, 0)) == Ok(None)
    grant = await core.acquire(identity, 7, 'manual', 350)
    assert isinstance(grant, Ok)
    return identity, grant.value


def test_same_wire_identity_cleanup_precedes_new_grant_and_runs_once(tmp_path):
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path, protocol_options=PolicyOptions('prefer_v2'))
        first, old = await active(server)
        await acquire_manual(server, old)
        entered, release = asyncio.Event(), asyncio.Event()
        original = server.control.disconnect
        calls = []
        async def paused(handle):
            calls.append(handle.control)
            if handle.control is old.control:
                entered.set()
                await release.wait()  # paused BEFORE actual wire-keyed retire
            await original(handle)
        server.control.disconnect = paused
        new = await connect(server)
        try:
            await prove(new)
            await entered.wait()
            assert server.sessions[old.key] is old and not new[2].done()
            assert server.transport.connection_generation(old).value == old.recovery_generation
            release.set()
            await until(lambda: server.sessions[old.key] is not old)
            current = server.sessions[old.key]
            identity, grant = await acquire_manual(server, current)
            assert first[2].done() and len(calls) == 1
            # Joining a late transport finalizer cannot invoke owner cleanup again.
            await server.transport._cleanup_once(old)
            await asyncio.gather(first[2], return_exceptions=True)
            assert len(calls) == 1
            assert server.control.authority.snapshot(identity) == Ok(('manual', grant))
            assert not current.ready and current.controller is None
        finally:
            release.set()
            await finish(server, first, new)
    asyncio.run(run())


@pytest.mark.parametrize('stage', ['receive', 'cleanup'])
def test_cancellation_resistant_old_work_keeps_retirement_slot_and_blocks_sends(tmp_path, monkeypatch, stage):
    import rrv2.transport.server as transport_module
    from rrv2.protocol.features import CommandResult, RequestMeta, MotionRequest
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path, protocol_options=PolicyOptions('prefer_v2'))
        entered, cancelled, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        mutations = []
        if stage == 'receive':
            original_features = server.transport.hooks.features
            def features(s):
                hooks = original_features(s)
                async def receive(event):
                    entered.set()
                    try:
                        await release.wait()
                    except asyncio.CancelledError:
                        cancelled.set()
                        await release.wait()
                    mutations.append(server.sessions[s.key] is s)
                    return Ok(None)
                return replace(hooks, received=receive)
            server.transport.hooks.features = features
        first, old = await active(server)
        if stage == 'receive':
            first[0].feed_data(Peer(version=2).ack(8, 999).encode())
            await entered.wait()
        else:
            original_disconnect = server.control.disconnect
            async def disconnect(s):
                if s.control is old.control:
                    entered.set()
                    try:
                        await release.wait()
                    except asyncio.CancelledError:
                        cancelled.set()
                        await release.wait()
                await original_disconnect(s)
            server.control.disconnect = disconnect
        new = await connect(server)
        extra = None
        try:
            monkeypatch.setattr(transport_module, 'WRITE_SECONDS', .06)
            await prove(new)
            await entered.wait()
            if stage == 'receive':
                await cancelled.wait()
            else:
                # Consumer timeout must not cancel owner cleanup at all.
                assert not cancelled.is_set()
            before = list(first[1].frames)
            request = MotionRequest(RequestMeta(Peer(version=2).identity, 0), 'stop', 0, 0, 0, 0, bytes(32))
            assert await server.transport.submit_feature(old, request) == Error(Code.STALE)
            with pytest.raises(ConnectionError):
                async with server.transport.command_slot(old):
                    raise AssertionError('retired command admitted')
            with pytest.raises(ConnectionError):
                server.transport.begin_command(old)
            await server.transport._heartbeat(old)
            assert first[1].frames == before
            await until(lambda: new[1].closed)
            assert server.sessions[old.key] is old and not old._transport_cleanup.done()
            extra = await connect(server)
            assert extra[1].closed and not extra[1].frames
            assert len(server.transport._retiring) == 1
            release.set()
            await until(lambda: old._transport_cleanup.done())
            await asyncio.gather(first[2], return_exceptions=True)
            assert mutations == ([True] if stage == 'receive' else [])
            assert not old.connected and old._transport_receive_done.is_set()
            assert not server.transport._retiring
        finally:
            release.set()
            await finish(server, first, new, *([extra] if extra else []))
    asyncio.run(run())


@pytest.mark.parametrize('failure', ['loss', 'exception', 'cancel'])
def test_irreversible_retirement_failure_never_resurrects_old(tmp_path, failure):
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path, protocol_options=PolicyOptions('prefer_v2'))
        first, old = await active(server)
        entered, release = asyncio.Event(), asyncio.Event()
        original = server.control.disconnect
        calls = 0
        async def paused(handle):
            nonlocal calls
            if handle.control is old.control:
                calls += 1
                entered.set()
                await release.wait()
                if failure == 'exception':
                    raise RuntimeError('synthetic cleanup failure')
            await original(handle)
        server.control.disconnect = paused
        new = await connect(server)
        try:
            await prove(new)
            await entered.wait()
            if failure == 'loss':
                new[0].feed_eof()
            elif failure == 'cancel':
                new[2].cancel()
                await asyncio.gather(new[2], return_exceptions=True)
                assert not old._transport_cleanup.done()
            release.set()
            await until(lambda: new[1].closed and old._transport_cleanup.done())
            assert server.sessions[old.key] is old and not old.connected and first[1].closed
            assert calls == 1
        finally:
            release.set()
            await finish(server, first, new)
    asyncio.run(run())


def test_simultaneous_candidates_are_bounded_and_other_robot_independent(tmp_path):
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path, protocol_options=PolicyOptions('prefer_v2'))
        first, old = await active(server)
        pending = await connect(server)
        rejected = await connect(server)
        other, second = await active(server, Peer(robot_id=2))
        try:
            assert rejected[1].closed and not rejected[1].frames
            assert server.sessions[old.key] is old and old.connected
            assert second.connected and server.transport.negotiated_identity(second).robot_id == 2
            await prove(pending)
            await until(lambda: server.sessions[old.key] is not old)
            assert second.connected
            assert len([s for s in server.sessions.values() if s.connected]) == 2
        finally:
            await finish(server, first, pending, rejected, other)
    asyncio.run(run())


def test_unconfirmed_selected_boot_never_becomes_historical_proof(tmp_path):
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path, protocol_options=PolicyOptions('prefer_v2'))
        first = await connect(server)
        await prove(first, confirm=False)
        old = server.sessions[wire.robot_key(1)]
        assert server.transport.negotiated_identity(old) is None
        first[0].feed_eof()
        await first[2]
        new = await connect(server)
        try:
            current = server.sessions[old.key]
            assert current is not old
            record = current._recovery_event.data
            assert record['previous_identity']['kind'] == 'legacy'
            assert 'boot_id' not in record['previous_identity']
            assert record['boot_relation'] == 'unverified'
            await prove(new)
            await until(lambda: server.transport.negotiated_identity(current) is not None)
            assert current._recovery_event.data == record  # no relabel of historical envelope
        finally:
            await finish(server, first, new)
    asyncio.run(run())


def test_generation_exhaustion_fails_before_publish_or_retirement(tmp_path):
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path, protocol_options=PolicyOptions('prefer_v2'))
        server.transport._generation = 2**64 - 2  # isolated allocator boundary injection
        first, old = await active(server)
        assert server.transport.connection_generation(old) == Ok(2**64 - 1)
        new = await connect(server)
        try:
            await prove(new)
            await until(lambda: new[1].closed)
            assert old.connected and server.sessions[old.key] is old
            assert old._transport_cleanup is None and server.transport._generation == 2**64 - 1
        finally:
            await finish(server, first, new)
    asyncio.run(run())


def test_normal_cleanup_already_running_blocks_admission_until_settled(tmp_path):
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path, protocol_options=PolicyOptions('prefer_v2'))
        first, old = await active(server)
        entered, release = asyncio.Event(), asyncio.Event()
        original = server.control.disconnect
        count = 0
        async def paused(handle):
            nonlocal count
            if handle.control is old.control:
                count += 1
                entered.set()
                await release.wait()
            await original(handle)
        server.control.disconnect = paused
        first[0].feed_eof()
        await entered.wait()
        busy = await connect(server)
        new = None
        try:
            assert busy[1].closed and not busy[1].frames
            with pytest.raises(ConnectionError):
                async with server.transport.command_slot(old):
                    raise AssertionError('ordinary retiring session admitted')
            assert server.transport.connection_generation(old).value == old.recovery_generation
            release.set()
            await first[2]
            new = await connect(server)
            await prove(new)
            current = server.sessions[old.key]
            await until(lambda: server.transport.negotiated_identity(current) is not None)
            assert current is not old and count == 1
            assert current._recovery_event.data['previous_identity']['boot_id'] == 99
            assert current._recovery_event.data['previous_generation'] == old.recovery_generation
        finally:
            release.set()
            await finish(server, first, busy, *([new] if new else []))
    asyncio.run(run())


def test_reserved_write_cannot_handoff_after_retirement(tmp_path):
    from rrv2.protocol.negotiation import NegotiatedPolicy
    from rrv2.protocol.features import MotionRequest, RequestMeta
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path, protocol_options=PolicyOptions('prefer_v2'))
        encode_entered, encode_release = asyncio.Event(), asyncio.Event()
        cleanup_entered, cleanup_release = asyncio.Event(), asyncio.Event()
        paused = False
        class Policy(NegotiatedPolicy):
            async def encode(self, frame):
                if paused and frame.version == 2 and frame.kind == wire.COMMAND:
                    encode_entered.set()
                    await encode_release.wait()
                return super().encode(frame)
        server.transport._policy_factory = lambda credentials: Policy(credentials, PolicyOptions('prefer_v2'))
        first, old = await active(server)
        original = server.control.disconnect
        async def disconnect(handle):
            if handle.control is old.control:
                cleanup_entered.set()
                await cleanup_release.wait()
            await original(handle)
        server.control.disconnect = disconnect
        request = MotionRequest(RequestMeta(Peer(version=2).identity, 0), 'stop', 0, 0, 0, 0, bytes(32))
        assigned = []
        paused = True
        outgoing = asyncio.create_task(server.transport.submit_feature(old, request, assigned=lambda meta: assigned.append(meta) or Ok(None)))
        await encode_entered.wait()
        new = await connect(server)
        try:
            await prove(new)
            await cleanup_entered.wait()
            before = list(first[1].frames)
            encode_release.set()
            result = await outgoing
            assert isinstance(result, Error) and not assigned and first[1].frames == before
            paused = False
            cleanup_release.set()
            await until(lambda: server.sessions[old.key] is not old)
            assert server.sessions[old.key].connected
        finally:
            encode_release.set(); cleanup_release.set()
            await asyncio.gather(outgoing, return_exceptions=True)
            await finish(server, first, new)
    asyncio.run(run())


def test_reconnect_preserves_actual_negative_displacement_quality(tmp_path):
    async def run():
        server = FleetServer(DEMO_TOKEN, profiles={wire.robot_key(1): Profile(calibrated=True)},
                             capture_dir=tmp_path, protocol_options=PolicyOptions('prefer_v2'))
        first, old = await active(server)
        data = dict(encoder_left=0, encoder_right=0, pwm_left=0, pwm_right=0)
        assert old.odom.previous is None
        assert server.transport.freshness(old).value.last_state_ns is None
        assert old.estimation.observe_legacy_state(old.profile, True, data, 100, 1) == Ok(None)
        assert old.estimation.observe_legacy_state(old.profile, True, data, 2201, 3.101) == Error(Code.NOT_READY)
        assert old.estimation.legacy_motion_unknown
        new = await connect(server)
        try:
            await prove(new)
            await until(lambda: server.sessions[old.key] is not old)
            current = server.sessions[old.key]
            assert current.estimation.legacy_motion_unknown and old.estimation.legacy_motion_unknown
            assert current.odom is not old.odom and not current.ready
        finally:
            await finish(server, first, new)
    asyncio.run(run())


def test_maintenance_join_waits_for_cancellation_resistant_policy_callback(tmp_path, monkeypatch):
    import rrv2.transport.server as transport_module
    from rrv2.protocol.negotiation import NegotiatedPolicy
    async def run():
        options = PolicyOptions('prefer_v2', supported=1 << 9)
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path, protocol_options=options)
        entered, cancelled, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        count = 0
        class Policy(NegotiatedPolicy):
            def __init__(self, credentials):
                nonlocal count
                super().__init__(credentials, options)
                self.pause = count == 0
                count += 1
            async def heartbeat(self, context, sequence):
                if self.pause:
                    entered.set()
                    try:
                        await release.wait()
                    except asyncio.CancelledError:
                        cancelled.set()
                        await release.wait()
                return super().heartbeat(context, sequence)
        server.transport._policy_factory = Policy
        monkeypatch.setattr(transport_module, 'HEARTBEAT_SECONDS', .02)
        first, old = await active(server, features=1 << 9)
        await entered.wait()
        new = await connect(server)
        try:
            await prove(new, features=1 << 9)
            await cancelled.wait()
            assert server.sessions[old.key] is old
            assert not old._transport_cleanup.done() and not old._transport_maintenance.done()
            release.set()
            await until(lambda: server.sessions[old.key] is not old)
            assert old._transport_maintenance.done() and first[2].done()
            commands = [frame.payload[0] for frame in first[1].frames if frame.kind == wire.COMMAND]
            assert commands[:3] == [wire.WELCOME, wire.STOP, 6]
            assert all(opcode == wire.STOP for opcode in commands[3:])
        finally:
            release.set()
            await finish(server, first, new)
    asyncio.run(run())


def test_teardown_exception_is_task_scoped_and_exact_safe_stop_bytes(tmp_path):
    from rrv2.protocol.session import SessionPolicy
    from rrv2.protocol.types import LegacyIdentity
    from rrv2.protocol.contracts import Frame
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        corrupt = False
        encoded_entered, encoded_release = asyncio.Event(), asyncio.Event()
        class Policy(SessionPolicy):
            async def encode(self, frame):
                if corrupt:
                    encoded_entered.set()
                    await encoded_release.wait()
                    frame = replace(frame, payload=wire.COMMAND_DATA.pack(wire.DRIVE, 20, 20, 300, bytes(32)))
                return super().encode(frame)
        server.transport._policy_factory = Policy
        first = await connect(server, upgrade=False)
        old = server.sessions[wire.robot_key(1)]
        observed = []
        async def cleanup(s):
            nonlocal corrupt
            identity = LegacyIdentity(s.robot_id, s.session_id)
            async def external():
                with pytest.raises(ConnectionError):
                    async with server.transport.command_slot(s):
                        raise AssertionError('sibling cleanup sender admitted')
            await asyncio.create_task(external())
            for payload in (wire.COMMAND_DATA.pack(wire.DRIVE, 0, 0, 300, bytes(32)),
                            wire.COMMAND_DATA.pack(wire.STOP, 1, 0, 300, bytes(32)),
                            wire.COMMAND_DATA.pack(wire.STOP, 0, 0, 1, bytes(32)),
                            wire.COMMAND_DATA.pack(wire.STOP, 0, 0, 300, bytes(32)) + b'x'):
                with pytest.raises(wire.WireError):
                    await server.transport._write_frame(s, Frame(wire.COMMAND, s.robot_id, s.session_id, 2, 100, payload), fence=identity)
            frame = Frame(wire.COMMAND, s.robot_id, s.session_id, 2, 100,
                          wire.COMMAND_DATA.pack(wire.STOP, 0, 0, 300, bytes(32)))
            for changed in (replace(frame, robot_id=2), replace(frame, session_id=11)):
                with pytest.raises(wire.WireError):
                    await server.transport._write_frame(s, changed, fence=identity)
            with pytest.raises(wire.WireError):
                await server.transport._write_frame(s, frame, fence=identity, assigned=lambda meta: observed.append(meta) or Ok(None))
            corrupt = True
            with pytest.raises(wire.WireError, match='unsafe teardown encoding'):
                await server.transport._write_frame(s, frame, fence=identity)
            corrupt = False
            # Corrupt encode consumed its sequence. A new safe STOP is still
            # allowed solely in this captured cleanup task; never roll back.
            await server.transport._write_frame(s, replace(frame, seq=3), fence=identity)
            s.connected = False
        server.transport.hooks.disconnect = cleanup
        first[0].feed_eof()
        await until(lambda: encoded_entered.is_set() or first[2].done())
        try:
            assert encoded_entered.is_set(), 'cleanup stopped before encoding test'
            assert len(first[1].frames) == 1 and not observed
            with pytest.raises(ConnectionError):
                async with server.transport.command_slot(old):
                    raise AssertionError('external sender admitted during encode')
            encoded_release.set()
            await first[2]
            assert not observed
            assert [frame.payload[0] for frame in first[1].frames] == [wire.WELCOME, wire.STOP]
            assert first[1].frames[-1].payload == wire.COMMAND_DATA.pack(wire.STOP, 0, 0, 300, DEMO_TOKEN.encode())
        finally:
            encoded_release.set()
            await finish(server, first)
    asyncio.run(run())


def test_delayed_candidate_state_cannot_refresh_stopped_evidence(tmp_path):
    from rrv2.protocol.negotiation import NegotiatedPolicy
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path, protocol_options=PolicyOptions('prefer_v2'))
        entered, release = asyncio.Event(), asyncio.Event()
        count = 0
        class Policy(NegotiatedPolicy):
            def __init__(self, credentials):
                nonlocal count
                super().__init__(credentials, PolicyOptions('prefer_v2'))
                self.pause = count == 1
                count += 1
            async def received(self, context, frame):
                if self.pause and frame.kind == wire.STATE:
                    self.pause = False
                    entered.set()
                    await release.wait()
                return super().received(context, frame)
        server.transport._policy_factory = Policy
        first, old = await active(server)
        new = await connect(server)
        p, v = Peer(), Peer(version=2)
        try:
            new[0].feed_data(p.ack(2, 1).encode())
            await until(lambda: len(new[1].frames) == 2)
            new[0].feed_data(p.frame(wire.STATE, 3, bytes(20)).encode() + p.ack(4, 2).encode())
            await entered.wait()
            await asyncio.sleep(.4)  # actual receipt is older than the unchanged350ms bound
            release.set()
            await asyncio.sleep(.03)
            assert len(new[1].frames) == 2, 'delayed STATE must not permit a stopped offer'
            assert server.sessions[old.key] is old and old.connected
            new[0].feed_data(p.frame(wire.STATE, 5, bytes(20)).encode())
            await until(lambda: len(new[1].frames) == 3)
            assert new[1].frames[-1].payload[0] == 6
            new[0].feed_data(p.ack(6, 3).encode() + v.offer(7, 0).encode())
            await until(lambda: len(new[1].frames) == 4)
            new[0].feed_data(v.ack(8, 4).encode())
            await until(lambda: server.sessions[old.key] is not old)
            current = server.sessions[old.key]
            assert not current.ready and server.transport.freshness(current).value.last_state_ns is None
        finally:
            release.set()
            await finish(server, first, new)
    asyncio.run(run())


@pytest.mark.parametrize('corruption', ['boot', 'robot', 'session', 'sequence', 'uptime',
                                        'owner', 'authority', 'config', 'observation', 'hash'])
def test_selected_teardown_encoding_rejects_changed_header_or_ancillary_fields(tmp_path, corruption):
    from rrv2.protocol.negotiation import NegotiatedPolicy
    from rrv2.protocol.feature_wire import MOTION
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path, protocol_options=PolicyOptions('prefer_v2'))
        class Policy(NegotiatedPolicy):
            def encode(self, frame):
                if self.version == 2 and frame.version == 1:
                    body = [wire.STOP, bytes(32), 0, 0, 0, 0, bytes(32)]
                    field = {'owner': 2, 'authority': 3, 'config': 4, 'observation': 5, 'hash': 6}.get(corruption)
                    if field is not None:
                        body[field] = bytes([1])*32 if corruption == 'hash' else 1
                    frame = replace(frame, version=2, boot_id=99, payload=MOTION.pack(*body))
                    header = {'boot': 'boot_id', 'robot': 'robot_id', 'session': 'session_id',
                              'sequence': 'seq', 'uptime': 'uptime_ms'}.get(corruption)
                    if header:
                        frame = replace(frame, **{header: getattr(frame, header) + 1})
                return super().encode(frame)
        server.transport._policy_factory = lambda credentials: Policy(credentials, PolicyOptions('prefer_v2'))
        first, old = await active(server)
        before = tuple(first[1].frames)
        attempted = []
        async def cleanup(s):
            attempted.append(s)
            with pytest.raises(wire.WireError, match='unsafe teardown encoding'):
                await server._send(s, wire.STOP, purpose='disconnect')
            s.connected = False
        server.transport.hooks.disconnect = cleanup
        try:
            first[0].feed_eof()
            await first[2]
            assert attempted == [old] and tuple(first[1].frames) == before
            assert not old.connected and first[1].closed
        finally:
            await finish(server, first)
    asyncio.run(run())
