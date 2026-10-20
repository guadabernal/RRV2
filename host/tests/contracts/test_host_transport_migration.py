"""Independent M3 caller proofs; fake public owner ports, no consumer implementation."""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import asdict
import json
import time
from types import SimpleNamespace

import pytest
import fleet_protocol as wire
from capture_support import capture_text
from rrv2.config import Profile
from rrv2.runtime.server import FleetServer, DEMO_TOKEN
from rrv2.runtime.session import Session
from rrv2.estimation import Odometry
from rrv2.estimation.state import EstimationState
from rrv2.protocol.types import Code, Error, LegacyIdentity, Ok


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


def run_recorded(fleet, operation):
    async def run():
        try:
            assert type(await fleet.recorder.astart()) is Ok
            await operation()
        finally:
            result = await fleet.recorder.aclose()
            assert result.settled and not result.unsettled
            assert fleet.recorder.worker.process.exitcode is not None
            assert fleet.recorder.worker.task.done()
    asyncio.run(run())


def mapping_ports(fleet, s):
    identity = LegacyIdentity(s.robot_id, s.session_id)
    def current(actual, source):
        return actual is s and source == identity and fleet.sessions.get(s.key) is s and s.connected
    def generation(actual):
        return Ok(17) if current(actual, identity) else Error(Code.STALE)
    def bind(source, connection, is_current):
        assert source == identity and connection == 17 and is_current()
        return Ok(None)
    fleet.transport.current = current
    fleet.transport.connection_generation = generation
    s.mapping.bind_runtime = bind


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
        async def slot(actual, *, command_op=None):
            assert command_op == wire.STOP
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
        admitted = []
        record = fleet.recorder.write
        def recording(robot_id, event, **data):
            result = record(robot_id, event, **data)
            assert type(result) is Ok
            admitted.append((robot_id, event, data.copy(), result.value))
            return result
        def reserve(actual, *, command_op=None):
            assert command_op == wire.STOP
            assert events == ['enter']
            events.append('reserve')
            begin(actual, command_op=command_op)
        async def write(actual, frame):
            assert actual is s and frame.seq == baseline + 1 == s.tx_seq
            assert frame.seq in s.pending
            assert len(admitted) == 1
            robot_id, event, data, ticket = admitted[0]
            assert robot_id == s.key and event == 'tx'
            assert data['seq'] == frame.seq and data['session_id'] == s.session_id
            assert ticket == fleet.recorder.count == 1
            events.append('write')
            wait.set()
            if outcome == 'failure':
                raise OSError('synthetic')
            if outcome == 'cancel':
                await asyncio.Event().wait()
        fleet.transport.command_slot, fleet.transport.begin_command = slot, reserve
        fleet.transport.write_command = write
        fleet.recorder.write = recording
        task = asyncio.create_task(fleet._send(s, wire.STOP))
        await entered.wait()
        if outcome in ('before', 'cancel'):
            if outcome == 'cancel':
                await asyncio.wait_for(wait.wait(), 1)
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
            assert not admitted
            assert not (await capture_text(fleet.recorder)).strip()
        else:
            assert events == ['enter', 'reserve', 'write', 'exit']
            records = [json.loads(line) for line in (await capture_text(fleet.recorder)).splitlines()]
            assert len(records) == 1
            assert records[0]['event'] == 'tx' and records[0]['seq'] == baseline + 1
            assert records[0]['robot_id'] == s.key and records[0]['session_id'] == s.session_id
    run_recorded(fleet, run)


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
        fleet.transport.submit_consumer = None
        s = robot(fleet)
        mapping_ports(fleet, s)
        owner = install(s, result=result)
        s.odom.pose.x_m = .25
        s.odom.previous = (0, 0, 100)
        calls = []
        async def received(handle, data):
            assert handle.read('legacy_motion_unknown') is True and handle.ready
            assert handle.last_state_at > 0 and handle.state == data
            calls.append('control')
        fleet.control.state_received = received
        s.mapping.observe_legacy_pose = lambda *a: pytest.fail('unknown pose insertion')
        s.mapping.record_position = lambda *a: pytest.fail('unknown trajectory insertion')
        received_ns = time.monotonic_ns()
        def frame(data, uptime, now, anchored):
            assert anchored is False
            assert data == {'synthetic': True, 'sensor': 0} and uptime == 3200
            assert now == received_ns
            calls.append('tof')
            return Ok(None)
        s.mapping.admit_legacy_frame = frame
        for uptime in (3100, 3200):
            await fleet.transport.dispatch(s, packet(s, uptime), received_ns=time.monotonic_ns())
        monkeypatch.setattr(wire, 'unpack_tof', lambda payload: {'synthetic': True, 'sensor': 0})
        await fleet.transport.dispatch(s, wire.Packet(wire.TOF, s.robot_id, 7, 6, 3200, b'\0'),
                                       received_ns=received_ns)
        imu = wire.IMU_DATA.pack(1, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 3)
        await fleet._receive(s, wire.Packet(wire.IMU, s.robot_id, 7, 7, 3200, imu))
        assert calls == ['control', 'control', 'tof']
        assert s.ready and s.connected and not s.writer.closed
        assert s.uptime_ms == 3200 and s.imu_count == 1 and owner.unknown
        assert s.odom.pose.x_m == .25 and not s.trajectory
        records = [json.loads(line) for line in (await capture_text(fleet.recorder)).splitlines()]
        assert len(records) == 4
        assert all(r['pose'] is None and r['odometry_status'] == 'unknown-displacement' for r in records)
        assert records[0]['uptime_ms'] == 3100 and records[0]['session_id'] == 7
        snapshot = fleet.snapshot()['robots'][0]
        assert snapshot['pose'] is None and snapshot['goal_error_m'] is None
        assert snapshot['odometry_status'] == 'unknown-displacement' and snapshot['ready']
    run_recorded(fleet, run)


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
        assert not (await capture_text(fleet.recorder)).strip()
    run_recorded(fleet, run)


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
        mapping_ports(fleet, s)
        calls = []
        received_ns = time.monotonic_ns()
        def observe(uptime, pose, receipt):
            assert uptime == 100 and receipt == received_ns
            assert (pose.x_m, pose.y_m, pose.heading_rad) == (s.odom.pose.x_m, s.odom.pose.y_m, s.odom.pose.heading_rad)
            calls.append('pose')
            return Ok(None)
        s.mapping.observe_legacy_pose = observe
        await fleet.transport.dispatch(s, packet(s), received_ns=received_ns)
        assert calls == ['pose']
        record = json.loads(await capture_text(fleet.recorder))
        assert record['pose'] == asdict(s.odom.pose) and 'odometry_status' not in record
        assert 'odometry_status' not in fleet.snapshot()['robots'][0]
    run_recorded(fleet, run)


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
    async def run():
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
        assert not (await capture_text(fleet.recorder)).strip()
    run_recorded(fleet, run)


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


# M4: exact shared characterizations for the already-approved deadline marker.
def host_deadlines_version(module=None):
    if module is None:
        import rrv2.transport.server as module
    version = getattr(module, 'HOST_DEADLINES_VERSION', 0)
    assert type(version) is int and version in (0, 1), 'unknown host deadline policy'
    return version


def assert_blocked_assignments(version, seen, frames, tasks, *, initial_seq, tx_seq, identity):
    assert type(version) is int and version in (0, 1)
    expected_count = 3 if version == 0 else 1
    assert len(seen) == len(frames) == expected_count
    assert [meta.command_seq for meta in seen] == [frame.seq for frame in frames]
    assert len({meta.command_seq for meta in seen}) == expected_count
    if version == 1:
        assert tx_seq == initial_seq + 1 == seen[0].command_seq
        assert all(not task.done() for task in tasks)
    assert all(meta.identity == identity for meta in seen)
    assert all((frame.robot_id, frame.boot_id, frame.session_id) ==
               (identity.robot_id, identity.boot_id, identity.session_id) for frame in frames)


async def assert_stalled_upgrade(version, writer, session, identity, until, *, started,
                                 clock=time.monotonic, sleep=asyncio.sleep):
    assert type(version) is int and version in (0, 1)
    if version == 0:
        await until(lambda: writer.closed)  # exact original shared three-second bound
        assert identity() is None
        return
    def held():
        assert not session.ready and session._protocol_deferred
        assert identity() is None
    held()
    while clock() - started < 3:
        await sleep(3 - (clock() - started))
    assert 3 <= clock() - started < 5
    assert not writer.closed
    held()
    # A local absolute bound only; do not relax the shared until helper.
    while not writer.closed:
        held()
        remaining = 7 - (clock() - started)
        assert remaining > 0, 'stalled upgrade did not close within seven seconds'
        await sleep(min(.01, remaining))
    assert 5 <= clock() - started <= 7
    held()


@pytest.mark.parametrize('value', [None, False, True, -1, 2, 1.0, '1', object()])
def test_deadline_migration_rejects_unknown_or_noninteger_markers(value):
    with pytest.raises(AssertionError, match='unknown host deadline policy'):
        host_deadlines_version(SimpleNamespace(HOST_DEADLINES_VERSION=value))


def test_deadline_migration_absent_zero_and_one_select_exact_branches():
    assert host_deadlines_version(SimpleNamespace()) == 0
    assert host_deadlines_version(SimpleNamespace(HOST_DEADLINES_VERSION=0)) == 0
    assert host_deadlines_version(SimpleNamespace(HOST_DEADLINES_VERSION=1)) == 1


@pytest.mark.parametrize('version', [0, 1])
def test_blocked_assignment_assertions_both_policies(version):
    from rrv2.protocol.types import Identity
    from rrv2.protocol.features import RequestMeta
    identity = Identity(1, 99, 10)
    count = 3 if version == 0 else 1
    seen = [RequestMeta(identity, seq) for seq in range(5, 5 + count)]
    frames = [SimpleNamespace(seq=meta.command_seq, robot_id=1, boot_id=99, session_id=10) for meta in seen]
    tasks = [SimpleNamespace(done=lambda: False) for _ in range(3)]
    assert_blocked_assignments(version, seen, frames, tasks, initial_seq=4,
                               tx_seq=4+count, identity=identity)


@pytest.mark.parametrize('case', ['extra_receipt', 'extra_write', 'reserved', 'completed', 'failed',
                                  'wrong_identity', 'wrong_frame_identity', 'wrong_sequence', 'missing_write'])
def test_serialized_blocked_assertion_rejects_early_or_incorrect_effects(case):
    from rrv2.protocol.types import Identity
    from rrv2.protocol.features import RequestMeta
    identity = Identity(1, 99, 10)
    seen = [RequestMeta(identity, 5)]
    frames = [SimpleNamespace(seq=5, robot_id=1, boot_id=99, session_id=10)]
    tasks = [SimpleNamespace(done=lambda: False) for _ in range(3)]
    tx_seq = 5
    if case == 'extra_receipt': seen.append(RequestMeta(identity, 6))
    elif case == 'extra_write': frames.append(SimpleNamespace(seq=6, robot_id=1, boot_id=99, session_id=10))
    elif case == 'reserved': tx_seq = 6
    elif case in ('completed', 'failed'): tasks[1] = SimpleNamespace(done=lambda: True)
    elif case == 'wrong_identity': seen[0] = RequestMeta(Identity(1, 99, 11), 5)
    elif case == 'wrong_frame_identity': frames[0].session_id = 11
    elif case == 'wrong_sequence': frames[0].seq = 6
    elif case == 'missing_write': frames.clear()
    with pytest.raises(AssertionError):
        assert_blocked_assignments(1, seen, frames, tasks, initial_seq=4, tx_seq=tx_seq, identity=identity)


@pytest.mark.parametrize('version,close_at,mutation,valid', [
    (0, .2, None, True), (1, 5.01, None, True),
    (0, 5.01, None, False), (1, .2, None, False), (1, 4, None, False),
    (1, 7.1, None, False), (1, 5.01, 'ready', False),
    (1, 5.01, 'barrier', False), (1, 5.01, 'identity', False),
])
def test_stalled_upgrade_branches_with_deterministic_time(version, close_at, mutation, valid):
    async def run():
        now = [0.0]
        session = SimpleNamespace(ready=False, _protocol_deferred=True)
        class TimedWriter:
            @property
            def closed(self):
                return now[0] >= close_at
        async def sleep(delay):
            now[0] = round(now[0] + delay, 8)
            if now[0] >= 3:
                if mutation == 'ready': session.ready = True
                elif mutation == 'barrier': session._protocol_deferred = False
        async def original_until(predicate):
            while not predicate():
                assert now[0] < 3, 'original until exhausted'
                await sleep(.01)
        def identity():
            return object() if mutation == 'identity' and now[0] >= 3 else None
        operation = assert_stalled_upgrade(version, TimedWriter(), session, identity,
            original_until, started=0, clock=lambda: now[0], sleep=sleep)
        if valid:
            await operation
            assert now[0] == (.2 if version == 0 else 5.01)
        else:
            with pytest.raises(AssertionError):
                await operation
    asyncio.run(run())


# M5: only the delayed legacy CONFIG/ACK characterization uses these helpers.
def assert_ack_fault_held(version, session, writer, command, sent, *, started, initial_seq):
    assert type(version) is int and version in (0, 1)
    assert session.control.acknowledgment_fault is True and session.status == 'fault'
    assert session.connected and not writer.closed
    assert session.pending[command.seq][1] == sent
    assert session.last_state_at > started and session.last_imu_at > started
    stops = [f for f in writer.frames if f.kind == 5 and f.payload[0] == wire.STOP]
    if version == 0:
        assert len(stops) == 1 and len(session.pending) == 2
    else:
        assert not stops and len(writer.frames) == 2
        assert set(session.pending) == {command.seq}
        assert session.tx_seq == initial_seq == command.seq
        assert not session.controller.done()
    return stops


def assert_ack_fault_stop(session, writer, command, sent):
    stops = [f for f in writer.frames if f.kind == 5 and f.payload[0] == wire.STOP]
    assert len(writer.frames) == 3 and len(stops) == 1
    stop = stops[0]
    assert stop.seq > command.seq and set(session.pending) == {command.seq, stop.seq}
    assert session.pending[command.seq][1] == sent
    assert session.pending[stop.seq][0] == wire.STOP
    assert session.control.acknowledgment_fault is True and session.status == 'fault'
    assert not session.speed_mode and session.resume_explore is None
    return stop


async def assert_ack_peer_idle(version, writer, *, started, clock=time.monotonic, sleep=asyncio.sleep):
    assert type(version) is int and version in (0, 1)
    if version == 0:
        # Preserve the original local three-second silence bound verbatim.
        async with asyncio.timeout(3):
            while not writer.closed:
                await sleep(.01)
        return
    while clock() - started < 3:
        assert not writer.closed, 'peer closed before three seconds'
        await sleep(min(.01, 3 - (clock() - started)))
    assert 3 <= clock() - started < 10 and not writer.closed
    while not writer.closed:
        remaining = 12 - (clock() - started)
        assert remaining > 0, 'peer silence did not close within twelve seconds'
        await sleep(min(.01, remaining))
    assert 10 <= clock() - started <= 12


def ack_fault_fixture(version):
    command = SimpleNamespace(seq=2, kind=5, payload=bytes([wire.CONFIG]))
    stop = SimpleNamespace(seq=3, kind=5, payload=bytes([wire.STOP]))
    writer = SimpleNamespace(closed=False, frames=[SimpleNamespace(kind=1), command])
    session = SimpleNamespace(control=SimpleNamespace(acknowledgment_fault=True), status='fault',
        connected=True, pending={2:(wire.CONFIG, 100, '')}, last_state_at=102, last_imu_at=102,
        tx_seq=2, controller=SimpleNamespace(done=lambda: False), speed_mode=False, resume_explore=None)
    if version == 0:
        writer.frames.append(stop); session.pending[3] = (wire.STOP, 103, ''); session.tx_seq = 3
    return session, writer, command, stop


@pytest.mark.parametrize('version', [0, 1])
def test_ack_fault_expectations_both_branches(version):
    s,w,command,stop = ack_fault_fixture(version)
    assert_ack_fault_held(version,s,w,command,100,started=101,initial_seq=2)
    if version == 1:
        w.frames.append(stop); s.pending[3] = (wire.STOP,103,''); s.tx_seq = 3
    assert assert_ack_fault_stop(s,w,command,100) is stop


@pytest.mark.parametrize('case', ['early_write', 'early_pending', 'early_sequence', 'cleared_fault',
    'status', 'closed', 'completed', 'timestamp', 'stale_state', 'stale_imu'])
def test_held_ack_fault_rejects_incorrect_serialized_effects(case):
    s,w,command,stop = ack_fault_fixture(1)
    if case == 'early_write': w.frames.append(stop)
    elif case == 'early_pending': s.pending[3] = (wire.STOP,103,'')
    elif case == 'early_sequence': s.tx_seq = 3
    elif case == 'cleared_fault': s.control.acknowledgment_fault = False
    elif case == 'status': s.status = 'idle'
    elif case == 'closed': w.closed = True
    elif case == 'completed': s.controller = SimpleNamespace(done=lambda: True)
    elif case == 'timestamp': s.pending[2] = (wire.CONFIG,102,'')
    elif case == 'stale_state': s.last_state_at = 101
    else: s.last_imu_at = 101
    with pytest.raises(AssertionError):
        assert_ack_fault_held(1,s,w,command,100,started=101,initial_seq=2)


@pytest.mark.parametrize('case', ['duplicate', 'missing_pending', 'wrong_pending', 'timestamp',
                                  'cleared_fault', 'resumed', 'speed'])
def test_released_ack_fault_rejects_incorrect_stop_or_motion(case):
    s,w,command,stop = ack_fault_fixture(0)
    if case == 'duplicate': w.frames.append(stop)
    elif case == 'missing_pending': del s.pending[3]
    elif case == 'wrong_pending': s.pending[3] = (wire.CONFIG,103,'')
    elif case == 'timestamp': s.pending[2] = (wire.CONFIG,102,'')
    elif case == 'cleared_fault': s.control.acknowledgment_fault = False
    elif case == 'resumed': s.resume_explore = object()
    else: s.speed_mode = True
    with pytest.raises(AssertionError): assert_ack_fault_stop(s,w,command,100)


@pytest.mark.parametrize('version,close_at,valid', [(0,2,True),(1,10.01,True),
    (1,0,False),(1,2.9,False),(1,3,False),(1,9.9,False),(1,12.1,False),(1,float('inf'),False)])
def test_ack_idle_expectations_with_deterministic_clock(version, close_at, valid):
    async def run():
        now = [0.0]
        class TimedWriter:
            @property
            def closed(self): return now[0] >= close_at
        async def sleep(delay): now[0] = round(now[0]+delay, 8)
        operation = assert_ack_peer_idle(version,TimedWriter(),started=0,
            clock=lambda:now[0],sleep=sleep)
        if valid: await operation
        else:
            with pytest.raises(AssertionError): await operation
    asyncio.run(run())
