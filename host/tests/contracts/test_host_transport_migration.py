"""Independent M3 caller proofs; fake public owner ports, no consumer implementation."""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import asdict
import json
import time
from types import SimpleNamespace

import pytest
import fleet_protocol as wire
from rrv2.config import Profile
from rrv2.runtime.server import FleetServer, DEMO_TOKEN
from rrv2.runtime.session import Session
from rrv2.estimation import Odometry
from rrv2.estimation.state import EstimationState
from rrv2.protocol.types import Code, Error, Ok


class Writer:
    def __init__(self):
        self.closed = False
        self.packets = []
    def write(self, raw):
        self.packets.append(raw)
    async def drain(self):
        pass
    def close(self):
        self.closed = True


# Explicit old public surfaces: delegation keeps owner-internal self calls intact.
class LegacySurface:
    def __init__(self, owner, excluded):
        object.__setattr__(self, '_owner', owner)
        object.__setattr__(self, '_excluded', excluded)
    def __getattr__(self, name):
        if name in self._excluded:
            raise AttributeError(name)
        return getattr(self._owner, name)
    def __setattr__(self, name, value):
        if name in self._excluded:
            object.__setattr__(self, name, value)
        else:
            setattr(self._owner, name, value)


def robot(server, robot_id=1):
    s = Session(robot_id, 7, Writer(), Profile(calibrated=True),
                wire.MOTORS | wire.ENCODERS | wire.TOF_SENSOR | wire.IMU_SENSOR,
                'fake', '127.0.0.1', 1, 100, ready=True)
    s.estimation = LegacySurface(s.estimation, {'observe_legacy_state', 'legacy_motion_unknown',
        'inherit_legacy_gap', 'prepare_legacy_reset'})
    s.mapping = LegacySurface(s.mapping, {'prepare_reset'})
    s.last_state_at = time.monotonic()
    s.state = dict(encoder_left=0, encoder_right=0, pwm_left=0, pwm_right=0)
    server.sessions[s.key] = s
    return s


@pytest.fixture
def fleet(tmp_path):
    server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
    yield server
    server.recorder.close()


def packet(s, uptime=100):
    return wire.Packet(wire.STATE, s.robot_id, s.session_id, 5, uptime,
                       wire.STATE_DATA.pack(0, 0, 0, 0, -50, 0, 10000, 0))


class OptionalEstimator(EstimationState):
    @property
    def legacy_motion_unknown(self):
        return self.unknown
    def observe_legacy_state(self, profile, encoders, data, uptime, now):
        self.arguments = (profile, encoders, data, uptime, now)
        return self.result
    def inherit_legacy_gap(self, unknown):
        self.unknown |= unknown
    def prepare_legacy_reset(self, profile):
        replacement = Odometry(profile)
        def commit():
            self.odom = replacement
            self.unknown = False
        return commit


def install(s, *, unknown=True, result=Error(Code.NOT_READY)):
    owner = OptionalEstimator.__new__(OptionalEstimator)
    owner.__dict__.update(s.estimation._owner.__dict__ if isinstance(s.estimation, LegacySurface)
                          else s.estimation.__dict__)
    owner.unknown, owner.result = unknown, result
    s.estimation = owner
    return owner


@pytest.mark.parametrize('outcome', ['success', 'failure', 'cancel', 'before'])
def test_actual_send_enters_slot_before_reservation_and_releases(fleet, outcome):
    async def run():
        s = robot(fleet)
        events = []
        baseline = s.tx_seq
        entered = asyncio.Event()
        wait = asyncio.Event()
        @asynccontextmanager
        async def slot(actual):
            assert actual is s and s.tx_seq == baseline and not s.pending
            events.append('enter')
            entered.set()
            if outcome == 'before':
                await wait.wait()
            try:
                yield
            finally:
                events.append('exit')
        begin = fleet.transport.begin_command
        def reserve(actual):
            assert events == ['enter']
            events.append('reserve')
            begin(actual)
        async def write(actual, frame):
            assert actual is s and frame.seq == baseline + 1 == s.tx_seq
            assert frame.seq in s.pending
            records = [json.loads(line) for line in fleet.recorder.path.read_text().splitlines()]
            assert records[-1]['seq'] == frame.seq and records[-1]['event'] == 'tx'
            events.append('write')
            wait.set()
            if outcome == 'failure':
                raise OSError('synthetic')
            if outcome == 'cancel':
                await asyncio.Event().wait()
        fleet.transport.command_slot, fleet.transport.begin_command = slot, reserve
        fleet.transport.write_command = write
        task = asyncio.create_task(fleet._send(s, wire.STOP))
        await entered.wait()
        if outcome in ('before', 'cancel'):
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        elif outcome == 'failure':
            with pytest.raises(OSError):
                await task
        else:
            await task
        if outcome == 'before':
            assert events == ['enter'] and s.tx_seq == baseline and not s.pending
            assert not fleet.recorder.path.read_text()
        else:
            assert events == ['enter', 'reserve', 'write', 'exit']
    asyncio.run(run())


def test_absent_ports_keep_strict_legacy_gap_and_snapshot_shape(fleet):
    async def run():
        s = robot(fleet)
        await fleet._receive(s, packet(s))
        before = s.odom.previous
        with pytest.raises(ValueError, match='invalid encoder timestamp interval'):
            await fleet._receive(s, packet(s, 3100))
        assert s.odom.previous == before and s.uptime_ms == 100
        assert fleet._control_handle(s).read('legacy_motion_unknown') is False
        assert 'odometry_status' not in fleet.snapshot()['robots'][0]
    asyncio.run(run())


@pytest.mark.parametrize('result', [Error(Code.NOT_READY), Ok(None)])
def test_gap_admits_raw_state_keeps_telemetry_and_records_unknown(fleet, monkeypatch, result):
    async def run():
        s = robot(fleet)
        owner = install(s, result=result)
        s.odom.pose.x_m = .25
        s.odom.previous = (0, 0, 100)
        calls = []
        async def received(handle, data):
            assert handle.read('legacy_motion_unknown') is True and handle.ready
            assert handle.last_state_at > 0 and handle.state == data
            calls.append('control')
        fleet.control.state_received = received
        s.mapping.observe_pose = lambda *a: pytest.fail('unknown pose insertion')
        s.mapping.record_position = lambda *a: pytest.fail('unknown trajectory insertion')
        original_frame = s.mapping.receive_frame
        def frame(data, uptime, now, anchored):
            assert anchored is False
            calls.append('tof')
        s.mapping.receive_frame = frame
        for uptime in (3100, 3200):
            await fleet._receive(s, packet(s, uptime))
        monkeypatch.setattr(wire, 'unpack_tof', lambda payload: {'synthetic': True})
        await fleet._receive(s, wire.Packet(wire.TOF, s.robot_id, 7, 6, 3200, b''))
        imu = wire.IMU_DATA.pack(1, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 3)
        await fleet._receive(s, wire.Packet(wire.IMU, s.robot_id, 7, 7, 3200, imu))
        assert calls == ['control', 'control', 'tof']
        assert s.ready and s.connected and not s.writer.closed
        assert s.uptime_ms == 3200 and s.imu_count == 1 and owner.unknown
        assert s.odom.pose.x_m == .25 and not s.trajectory
        records = [json.loads(line) for line in fleet.recorder.path.read_text().splitlines()]
        assert len(records) == 4
        assert all(r['pose'] is None and r['odometry_status'] == 'unknown-displacement' for r in records)
        assert records[0]['uptime_ms'] == 3100 and records[0]['session_id'] == 7
        snapshot = fleet.snapshot()['robots'][0]
        assert snapshot['pose'] is None and snapshot['goal_error_m'] is None
        assert snapshot['odometry_status'] == 'unknown-displacement' and snapshot['ready']
    asyncio.run(run())


@pytest.mark.parametrize('result,unknown', [(Error(Code.NOT_READY), False), (Error(Code.INVALID), True),
    (Error(Code.STALE), True), (Error(Code.FAILED), True), (Error(Code.UNSUPPORTED), True),
    (Ok(123), True), (None, True), (True, True), (Ok(None), 1), (Ok(None), None)])
def test_observation_failures_never_become_raw_admission(fleet, result, unknown):
    async def run():
        s = robot(fleet)
        install(s, result=result, unknown=unknown)
        before = s.state.copy(), s.uptime_ms, s.last_state_at
        with pytest.raises(wire.WireError):
            await fleet._receive(s, packet(s, 3100))
        assert (s.state, s.uptime_ms, s.last_state_at) == before
        assert not fleet.recorder.path.read_text()
    asyncio.run(run())


@pytest.mark.parametrize('bad', [None, False, 'async', 'raise'])
def test_present_malformed_or_failed_observation_never_uses_fallback(fleet, bad):
    async def run():
        s = robot(fleet)
        owner = install(s)
        async def asynchronous(*args):
            pytest.fail('must not execute awaitable')
        def throwing(*args):
            raise ValueError('strict error')
        owner.observe_legacy_state = asynchronous if bad == 'async' else throwing if bad == 'raise' else bad
        owner.update_odometry = lambda *a: pytest.fail('fallback')
        with pytest.raises(ValueError):
            await fleet._receive(s, packet(s))
    asyncio.run(run())


def test_known_new_observation_preserves_pose_integration(fleet):
    async def run():
        s = robot(fleet)
        install(s, unknown=False, result=Ok(None))
        calls = []
        s.mapping.observe_pose = lambda *a: calls.append('pose')
        s.mapping.record_position = lambda *a: calls.append('position')
        await fleet._receive(s, packet(s))
        assert calls == ['pose', 'position']
        record = json.loads(fleet.recorder.path.read_text())
        assert record['pose'] == asdict(s.odom.pose) and 'odometry_status' not in record
        assert 'odometry_status' not in fleet.snapshot()['robots'][0]
    asyncio.run(run())


@pytest.mark.parametrize('carry', [True, False])
def test_unknown_survives_reconnect_without_mission_carry(fleet, carry):
    old = robot(fleet)
    install(old)
    old.connected = False
    old.last_state_at = time.monotonic() - (0 if carry else 61)
    new = robot(fleet)
    install(new, unknown=False, result=Ok(None))
    fleet.control.prepare_reconnect = lambda *a: pytest.fail('unknown mission continuation')
    fleet._prepare_session(new, old, SimpleNamespace(uptime_ms=200))
    assert new.estimation.legacy_motion_unknown is True


def test_missing_required_reconnect_carry_fails_closed(fleet):
    old = robot(fleet)
    install(old)
    old.connected = False
    new = robot(fleet)
    with pytest.raises(wire.WireError, match='carry unavailable'):
        fleet._prepare_session(new, old, SimpleNamespace(uptime_ms=200))


def reset_ports(s, events, fail=None):
    owner = install(s)
    est_prepare = owner.prepare_legacy_reset
    def prepare_estimation(profile):
        events.append('prepare-estimation')
        commit = est_prepare(profile)
        if fail == 'estimation':
            raise MemoryError('synthetic')
        def done():
            events.append('commit-estimation')
            commit()
        return done
    def prepare_mapping(calibrated):
        events.append('prepare-mapping')
        assert owner.unknown
        if fail == 'mapping':
            raise MemoryError('synthetic')
        replacement = object()
        def done():
            events.append('commit-mapping')
            s.map = replacement
            s.trajectory.clear()
        return done
    owner.prepare_legacy_reset = prepare_estimation
    s.mapping.prepare_reset = prepare_mapping


@pytest.mark.parametrize('failure', ['estimation', 'mapping', 'stale', 'moving', 'pending', 'old-state'])
def test_new_reset_rejection_is_atomic(fleet, failure):
    s = robot(fleet)
    events = []
    reset_ports(s, events, failure)
    generation = s._map_query_generation = object()
    s.trajectory.append((1, 2))
    before = s.odom, s.map, s.trajectory, list(s.trajectory)
    handle = fleet._control_handle(s)
    if failure == 'stale':
        robot(fleet)
    if failure == 'moving':
        s.state['pwm_left'] = 5
    if failure == 'pending':
        s.pending[99] = (wire.STOP, 0, '')
    if failure == 'old-state':
        s.last_state_at -= 1
    with pytest.raises((ValueError, MemoryError)):
        handle.reset()
    assert (s.odom, s.map, s.trajectory, list(s.trajectory)) == before
    assert s.estimation.unknown and s._map_query_generation is generation
    assert all(not e.startswith('commit') for e in events)
    assert not fleet.recorder.path.read_text()


def test_reset_prepares_both_then_commits_without_resume(fleet):
    s = robot(fleet)
    events = []
    reset_ports(s, events)
    old = s.odom, s.map
    generation = s._map_query_generation = object()
    fleet._control_handle(s).reset()
    assert events == ['prepare-estimation', 'prepare-mapping', 'commit-estimation', 'commit-mapping']
    assert (s.odom, s.map) != old and s._map_query_generation is not generation
    assert s.estimation.unknown is False and not s.goal and not s.explorer and not s.writer.packets


@pytest.mark.parametrize('which', ['estimation', 'mapping'])
def test_partial_reset_ports_fail_before_mutation(fleet, which):
    s = robot(fleet)
    if which == 'estimation':
        install(s)
    else:
        s.mapping.prepare_reset = lambda _: lambda: pytest.fail('commit')
    before = s.odom, s.map
    with pytest.raises(ValueError, match='incomplete'):
        fleet._control_handle(s).reset()
    assert (s.odom, s.map) == before


@pytest.mark.parametrize('change', ['moving', 'pending', 'stale', 'async-commit'])
def test_reset_revalidates_proof_and_all_commit_shapes_before_publication(fleet, change):
    s = robot(fleet)
    events = []
    reset_ports(s, events)
    generation = s._map_query_generation = object()
    before = s.odom, s.map, s.trajectory, list(s.trajectory)
    prepare = s.mapping.prepare_reset
    class AsyncCommit:
        async def __call__(self):
            pytest.fail('must never execute')
    def changing(calibrated):
        commit = prepare(calibrated)
        if change == 'moving':
            s.state['pwm_left'] = 1
        elif change == 'pending':
            s.pending[1] = (wire.STOP, 0, '')
        elif change == 'stale':
            robot(fleet)
        else:
            return AsyncCommit()
        return commit
    s.mapping.prepare_reset = changing
    with pytest.raises(ValueError):
        fleet._control_handle(s).reset()
    assert (s.odom, s.map, s.trajectory, list(s.trajectory)) == before
    assert s.estimation.unknown and s._map_query_generation is generation
    assert events == ['prepare-estimation', 'prepare-mapping']
