"""Legacy control policy, domain boundaries and await-sensitive characterization."""
from __future__ import annotations

import asyncio
from dataclasses import MISSING, FrozenInstanceError, asdict, fields
import importlib
import inspect
import json
import math
from pathlib import Path
import subprocess
import sys
import time

import pytest

HOST = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HOST))
import fleet_explore
import fleet_navigation
import fleet_protocol as wire
from fleet_server import DEMO_TOKEN, FleetServer, Session, load_profiles
from rrv2.config import ExploreConfig, Profile
from rrv2.control.mission import MissionControl
from rrv2.control.commands import command_payload
from rrv2.control.exploration import Explorer
from rrv2.control.state import ControlState
from rrv2.estimation import Odometry, Pose
from rrv2.estimation.state import EstimationState
from rrv2.navigation import Waypoint


def assert_ack_timeout_outcome(session, state_type):
    """REQ-T05a-4: select by the real dataclass declaration, never latch value."""
    declaration = next((item for item in fields(state_type)
                        if item.name == 'acknowledgment_fault'), None)
    if declaration is None:
        assert session.writer.closed and session.goal.reason == "command acknowledgment timeout"
        return
    assert declaration.type in (bool, 'bool')
    assert declaration.default is False and declaration.default_factory is MISSING
    assert session.writer.closed is False
    assert session.control.acknowledgment_fault is True
    assert session.control.status == session.status == session.goal.status == 'fault'
    assert session.goal.reason == "command acknowledgment timeout"


def demand_api(owner_type):
    """REQ-T05b-1: actual async API declaration selects policy, never its value."""
    absent = object()
    method = inspect.getattr_static(owner_type, 'set_demand', absent)
    if method is absent:
        return False
    assert inspect.isfunction(method) and inspect.iscoroutinefunction(method), 'invalid set_demand declaration'
    return True


def assert_group_outcome(first, second, *, modern, missing, error, commands):
    if modern and missing:
        assert isinstance(error, ValueError)
        assert first.explorer is second.explorer is first.goal is second.goal is None
        assert 2 <= len(commands) <= 4
        assert all(c[1] == wire.SENSORS and c[2] in (0, 1) and c[3] == 0 for c in commands)
        assert not first.sensors_on and not second.sensors_on
        return
    assert error is None
    if modern:
        assert first.explorer.cfg is not second.explorer.cfg
        assert (first.explorer.cfg.sensor_left, first.explorer.cfg.sensor_center,
                first.explorer.cfg.sensor_right) == (0, -1, 2)
        assert (second.explorer.cfg.sensor_left, second.explorer.cfg.sensor_center,
                second.explorer.cfg.sensor_right) == (2, 1, 0)
    else:
        assert first.explorer.cfg is second.explorer.cfg
        assert (second.explorer.cfg.sensor_left, second.explorer.cfg.sensor_center,
                second.explorer.cfg.sensor_right) == (0, -1, 2)
    assert [command[1:4] for command in commands] == [(wire.SENSORS, 1, 0)] * 2


def reset_snapshot(s, commands):
    return (s.odom, s.map, s.trajectory, tuple(s.trajectory), asdict(s.odom.pose),
            s.goal, s.explorer, s.goal.status if s.goal else None, s.sensors_on, tuple(commands))


def assert_reset_outcome(s, before, commands, error, *, modern):
    if modern:
        assert isinstance(error, ValueError)
        assert reset_snapshot(s, commands) == before
    else:
        assert error is None
        assert s.odom is not before[0] and asdict(s.odom.pose) == asdict(Pose())
        assert s.map is not before[1] and not s.trajectory
        assert s.goal is before[5] and s.explorer is before[6] and s.sensors_on
        assert commands == [] and s.goal.status == "moving"


def assert_waypoint_outcome(s, original, *, modern, replace_origin, error, rejected):
    if modern and replace_origin:
        assert isinstance(error, ValueError) and rejected == [True]
        assert s.goal is None and s.odom.pose is original and original.x_m == .1
    else:
        assert error is None
        assert s.goal.initial_distance_m == pytest.approx(.4)
        assert s.odom.pose.x_m == (0 if replace_origin else .1)
        assert s.sensors_on and s.goal.status == 'moving'


class Writer:
    def __init__(self):
        self.closed = False
        self.packets = []
        self.on_drain = None

    def write(self, raw):
        self.packets.append(raw)

    async def drain(self):
        if self.on_drain:
            await self.on_drain()

    def close(self):
        self.closed = True


@pytest.fixture
def fleet(tmp_path):
    server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
    yield server
    server.recorder.close()


def robot(server, robot_id=1, **profile):
    s = Session(robot_id, 7, Writer(), Profile(calibrated=True, **profile),
                wire.MOTORS | wire.ENCODERS | wire.TOF_SENSOR | wire.IMU_SENSOR,
                "fake", "127.0.0.1", 1, 100, ready=True, speed_mode=True)
    s.last_state_at = time.monotonic()
    s.state = dict(encoder_left=0, encoder_right=0, pwm_left=0, pwm_right=0)
    s.tof_at = {i: s.last_state_at for i in range(3)}
    server.sessions[s.key] = s
    return s


def capture_commands(server):
    commands = []

    async def send(s, op, left=0, right=0, purpose=""):
        commands.append((s.key, op, left, right, purpose))

    server._send = send
    return commands


def test_legacy_imports_are_identical_objects_and_domains_do_not_load_clients():
    exports = {
        "rrv2.config": ["Profile", "ExploreConfig", "config_for", "load_profiles"],
        "rrv2.estimation": ["Odometry", "Pose", "count_delta", "wrap", "yaw_from_quat"],
        "rrv2.navigation": ["Waypoint", "guide", "wheel_speeds"],
        "rrv2.control.channels": ["counts_per_second", "to_channels", "to_chassis"],
        "rrv2.control.exploration": ["Explorer", "CliffDetector", "floor_zones_mm", "sector_ranges_mm", "zone_range_mm"],
    }
    for module_name, names in exports.items():
        module = importlib.import_module(module_name)
        for name in names:
            legacy = load_profiles if name == "load_profiles" else getattr(
                fleet_navigation if hasattr(fleet_navigation, name) else fleet_explore, name)
            assert legacy is getattr(module, name)
    code = '''import sys
import rrv2.config, rrv2.control.mission, rrv2.estimation.state, rrv2.navigation
assert not any(n in sys.modules for n in ("fleet_server", "fleet_map", "fleet_gui", "fleet_web", "tkinter", "rrv2.transport", "rrv2.registry"))
'''
    subprocess.run([sys.executable, "-B", "-c", code], cwd=HOST, check=True)


def test_profile_json_validation_and_normalization_unchanged(tmp_path):
    assert load_profiles(None) == {}
    path = tmp_path / "profiles.json"
    path.write_text(json.dumps({"robots": {"001122aabbcc": {"name": "one"}}}))
    assert list(load_profiles(path)) == ["001122aabbcc"]
    for data, message in [({"robots": [], "extra": 1}, "robots object"),
                          ({"robots": {"000000000000": {}}}, "replace"),
                          ({"robots": {"001122aabbcc": {}, "001122AABBCC": {}}}, "duplicate")]:
        path.write_text(json.dumps(data))
        with pytest.raises(ValueError, match=message):
            load_profiles(path)


def test_domain_owners_legacy_aliases_and_detached_inputs(fleet):
    s = robot(fleet)
    for owner, cls in ((s.control, ControlState), (s.estimation, EstimationState)):
        for field in fields(cls):
            assert getattr(s, field.name) is getattr(owner, field.name)
            assert field.name not in s.__dict__
    handle = fleet._control_handle(s)
    assert handle.control is s.control
    assert not hasattr(handle, "writer") and not hasattr(handle, "odom") and not hasattr(handle, "map")
    with pytest.raises(FrozenInstanceError):
        handle.connected = False
    with pytest.raises(TypeError):
        handle.state["pwm_left"] = 50
    with pytest.raises(TypeError):
        handle.pending[1] = (wire.STOP, 0, "")
    handle.profile.track_width_m = 123
    assert s.profile.track_width_m == .14
    s.tofs[0] = {"dist": [[200]], "status": [[5]]}
    handle.tofs[0]["dist"][0][0] = 0
    assert s.tofs[0]["dist"] == [[200]]
    # No unrelated frame copies while reading link or encoder inputs.
    class NoCopy:
        def __deepcopy__(self, memo):
            raise AssertionError("unrelated ToF read")
    s.tofs[1] = NoCopy()
    assert handle.ready and handle.state["encoder_left"] == 0
    s.connected = False
    assert not handle.connected
    pose = handle.pose
    with pytest.raises(AttributeError):
        pose.x_m = 4
    s.odom.pose.x_m = .2
    assert pose.x_m == .2
    s.odom = Odometry(s.profile)
    assert pose.x_m == .2 and handle.pose.x_m == 0


@pytest.mark.parametrize('missing_center', [True, False])
def test_group_explore_reuses_first_profile_config(fleet, monkeypatch, missing_center):
    async def scenario():
        first = robot(fleet, 1, tof_left=0, tof_center=-1, tof_right=2)
        second = robot(fleet, 2, tof_left=2, tof_center=1, tof_right=0)
        if missing_center:
            second.tof_at.pop(1)
        commands = capture_commands(fleet)
        modern = demand_api(MissionControl)
        # Advance only the owner-loop clock during wake waits; no four-second sleep.
        clock = [time.monotonic()]
        monkeypatch.setattr('rrv2.control.mission.time', type('Clock', (), {'monotonic': staticmethod(lambda: clock[0]),
            'monotonic_ns': staticmethod(lambda: int(clock[0] * 1e9))}))
        async def sleep(delay):
            assert 0 < delay <= .2
            clock[0] += delay
            assert clock[0] - first.last_state_at <= 4.3
        monkeypatch.setattr('rrv2.control.mission.asyncio.sleep', sleep)
        error = None
        try:
            await fleet.explore([first.key, second.key])
        except ValueError as exc:
            error = exc
        assert_group_outcome(first, second, modern=modern, missing=missing_center,
                             error=error, commands=commands)
    asyncio.run(scenario())


@pytest.mark.parametrize("replace_origin", [False, True])
def test_waypoint_keeps_original_live_pose_across_sensor_drain(fleet, replace_origin):
    async def scenario():
        s = robot(fleet)
        original = s.odom.pose
        modern = demand_api(MissionControl)
        rejected = []
        async def drain():
            original.x_m = .1
            if replace_origin:
                before = reset_snapshot(s, s.writer.packets)
                try:
                    await fleet.reset_map(s.key)
                except ValueError:
                    assert modern and reset_snapshot(s, s.writer.packets) == before
                    rejected.append(True)
                    raise
        s.writer.on_drain = drain
        error = None
        try:
            await fleet.waypoint(s.key, .5, 0)
        except ValueError as exc:
            error = exc
        # Another loop turn cannot start hidden continuation after failed preflight.
        await asyncio.sleep(0)
        assert_waypoint_outcome(s, original, modern=modern, replace_origin=replace_origin,
                                error=error, rejected=rejected)

    asyncio.run(scenario())


def test_reset_during_motion_preserves_goal_explorer_sensor_and_commands(fleet):
    async def scenario():
        s = robot(fleet)
        s.goal = Waypoint(.5, 0, time.monotonic())
        s.explorer = Explorer(ExploreConfig(cliff_detect=False), .14)
        s.sensors_on = True
        s.odom.pose.x_m = .2
        s.trajectory.append((.2, 0))
        commands = capture_commands(fleet)
        before = reset_snapshot(s, commands)
        error = None
        try:
            await fleet.reset_map(s.key)
        except ValueError as exc:
            error = exc
        assert_reset_outcome(s, before, commands, error, modern=demand_api(MissionControl))
    asyncio.run(scenario())


@pytest.mark.parametrize("status", ["stopped", "fault"])
def test_halt_stop_then_sensor_off_and_fault_resume_config(fleet, status):
    async def scenario():
        s = robot(fleet)
        s.sensors_on = True
        cfg = ExploreConfig(cliff_detect=False)
        s.explorer = Explorer(cfg, .14, time.monotonic())
        s.goal = Waypoint(.5, 0, time.monotonic())
        commands = capture_commands(fleet)
        await fleet.halt(s, "test halt", status)
        assert [(c[1], c[2]) for c in commands] == [(wire.STOP, 0), (wire.SENSORS, 0)]
        assert s.explore_faulted is (cfg if status == "fault" else None)
        assert s.explorer is None and not s.sensors_on
        assert s.goal.status == status and s.goal.reason == "test halt"
        if status == "fault":
            await fleet.halt(s)
            assert s.explore_faulted is None
    asyncio.run(scenario())


def test_sensor_state_is_rechecked_after_stop_await(fleet):
    async def scenario():
        s = robot(fleet)
        s.sensors_on = True
        commands = []
        async def send(session, op, *args, **kwargs):
            commands.append(op)
            session.connected = False
        fleet._send = send
        await fleet.halt(s)
        assert commands == [wire.STOP] and s.sensors_on
    asyncio.run(scenario())


def test_configuration_ack_automatically_resumes_exploration(fleet, monkeypatch):
    async def scenario():
        s = robot(fleet)
        cfg = s.resume_explore = ExploreConfig(seed=21, cliff_detect=False)
        s.speed_mode = False
        s.pending[4] = (wire.CONFIG, time.monotonic(), "profile")
        capture_commands(fleet)
        tasks = []
        with monkeypatch.context() as patch:
            patch.setattr(asyncio, "create_task", lambda coroutine: tasks.append(coroutine))
            packet = wire.Packet(wire.ACK, s.robot_id, s.session_id, 8, 100, wire.ACK_DATA.pack(4, 0))
            await fleet._receive_ack(s, packet, time.monotonic())
        assert s.speed_mode and s.resume_explore is None and len(tasks) == 1
        await tasks[0]
        assert s.explorer.cfg is cfg and s.sensors_on
        assert any("exploration resumed after the reconnect" in event for event in fleet.events)
    asyncio.run(scenario())


@pytest.mark.parametrize("age,pending_age,expected", [(.35, None, wire.DRIVE_SPEED),
                                                       (.351, None, wire.STOP),
                                                       (0, 1.5, None), (0, 1.501, wire.STOP)])
def test_controller_legacy_period_freshness_and_ack_deadlines(fleet, monkeypatch, age, pending_age, expected):
    async def scenario():
        s = robot(fleet)
        s.last_state_at = 10 - age
        s.goal = Waypoint(.5, 0, 10, initial_distance_m=.5)
        s.last_change = [10, 10]
        if pending_age is not None:
            s.pending[1] = (wire.DRIVE_SPEED, 10 - pending_age, "")
        commands = capture_commands(fleet)
        sleeps = []
        async def tick(delay):
            sleeps.append(delay)
            if len(sleeps) > 1:
                raise asyncio.CancelledError
        with monkeypatch.context() as patch:
            patch.setattr(time, "monotonic", lambda: 10)
            patch.setattr(asyncio, "sleep", tick)
            try:
                await fleet._controller(s)
            except asyncio.CancelledError:
                pass
        assert sleeps and all(delay == .05 for delay in sleeps)
        assert [command[1] for command in commands] == ([] if expected is None else [expected])
        if pending_age == 1.501:
            assert_ack_timeout_outcome(s, ControlState)
    asyncio.run(scenario())


@pytest.mark.parametrize("op", [wire.WELCOME, wire.DRIVE, wire.STOP, wire.DRIVE_SPEED, wire.CONFIG, wire.SENSORS])
def test_command_payload_legacy_bytes_and_channel_swap(op):
    p = Profile(swap_sides=True, motor_sign_left=-1, encoder_sign_right=-1)
    token = DEMO_TOKEN.encode()
    if op == wire.DRIVE_SPEED:
        expected = wire.pack_speed(-22, 11, 300, token)
    elif op == wire.CONFIG:
        expected = wire.pack_config(token, 1, -1, -1, 1, p.kff, p.kp, p.ki, p.min_pwm)
    else:
        left, right = (-22, 11) if op == wire.DRIVE else (11, -22)
        expected = wire.COMMAND_DATA.pack(op, left, right, 300, token)
    assert command_payload(p, op, 11, -22, token) == expected


def test_odometry_errors_do_not_advance_anchor_or_pose():
    odom = Odometry(Profile())
    odom.update(0, 0, 10)
    for values, error in [((1, 1, 10), "timestamp"), ((1, 1, 2011), "timestamp"),
                          ((100000, 100000, 110), "jump")]:
        with pytest.raises(ValueError, match=error):
            odom.update(*values)
        assert odom.previous == (0, 0, 10) and asdict(odom.pose) == asdict(Pose())
