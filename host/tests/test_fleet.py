"""Real TCP integration tests plus the actual C++ firmware command guard."""
from __future__ import annotations

import asyncio
from dataclasses import replace
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fleet_protocol as wire
from fleet_navigation import Odometry, Pose, Profile, Waypoint, count_delta, counts_per_second, guide, wheel_speeds, yaw_from_quat
from fleet_server import DEMO_TOKEN, FleetServer, load_profiles
from fleet_sim import SimRobot, demo_profiles


async def until(predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("condition timed out")
        await asyncio.sleep(.02)


async def setup_fleet(tmp_path, count=2, profile_override=None):
    profiles = demo_profiles(count)
    server = FleetServer(DEMO_TOKEN, profile_override or profiles, tmp_path)
    await server.start("127.0.0.1", 0)
    robots = [SimRobot(int(k, 16), p, DEMO_TOKEN, tof=i == 0)
              for i, (k, p) in enumerate(profiles.items())]
    tasks = [asyncio.create_task(r.run("127.0.0.1", server.port)) for r in robots]
    await until(lambda: len(server.sessions) == count and all(s.ready and s.state for s in server.sessions.values()))
    return server, robots, tasks


async def cleanup(server, tasks):
    await server.close()
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


def test_cpp_guard_and_golden_header(tmp_path):
    compiler = shutil.which("clang++") or shutil.which("g++")
    if not compiler:
        pytest.skip("C++ compiler not installed")
    root = Path(__file__).resolve().parents[2]
    binary = tmp_path / "fleet-wire-test"
    subprocess.run([compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-I", str(root / "include"),
                    str(Path(__file__).with_name("fleet_wire_test.cpp")), "-o", str(binary)], check=True)
    golden = subprocess.check_output([str(binary)], text=True).strip()
    packet = wire.Packet(wire.COMMAND, 0x112233445566, 42, 123, 456, b"\0" * 37)
    assert packet.encode()[:wire.HEADER.size].hex() == golden


def test_odometry_straight_arc_wrap_and_jump():
    profile = Profile(calibrated=True, wheel_diameter_left_m=1 / math.pi,
                      wheel_diameter_right_m=1 / math.pi, counts_per_rev_left=1000,
                      counts_per_rev_right=1000, track_width_m=.2, wheel_speed_at_full_pwm_mps=1)
    odom = Odometry(profile)
    odom.update(0, 0, 0xFFFFFFF0)
    odom.update(100, 100, 84)
    assert odom.pose.x_m == pytest.approx(.1)
    odom.update(100, 200, 184)
    assert odom.pose.heading_rad == pytest.approx(.5)
    assert odom.pose.x_m == pytest.approx(.1 + .1 * math.sin(.5))
    assert count_delta(-2147483648, 2147483647) == 1
    with pytest.raises(ValueError, match="jump"):
        odom.update(10000, 200, 284)
    with pytest.raises(ValueError, match="timestamp"):
        odom.update(100, 200, 184)


@pytest.mark.parametrize("values", [dict(track_width_m=0), dict(wheel_diameter_left_m=float("nan")),
                                  dict(encoder_sign_left=0), dict(calibrated="true"), dict(max_pwm=101),
                                  dict(kff=1.0), dict(ki=-0.1), dict(speed_control="yes"), dict(imu_yaw_sign=0)])
def test_bad_profiles(values):
    with pytest.raises(ValueError):
        Profile(**values)


def test_forward_is_relative_to_current_heading():
    profile = Profile(calibrated=True)
    pwm = guide(profile, Pose(.2, .1, math.pi / 2), Waypoint(.2, .6, 0))
    assert pwm[0] == pwm[1] > 0
    assert guide(profile, Pose(.2, .59), Waypoint(.2, .6, 0)) == (0, 0)
    left, right = wheel_speeds(profile, Pose(.2, .1, math.pi / 2), Waypoint(.2, .6, 0))
    assert left == right == pytest.approx(profile.cruise_speed_mps)
    assert wheel_speeds(profile, Pose(.2, .59), Waypoint(.2, .6, 0)) == (0.0, 0.0)


def test_imu_yaw_drives_heading_and_encoders_fill_gaps():
    profile = Profile(calibrated=True, wheel_diameter_left_m=1 / math.pi, wheel_diameter_right_m=1 / math.pi,
                      counts_per_rev_left=1000, counts_per_rev_right=1000, track_width_m=.2, wheel_speed_at_full_pwm_mps=1)
    odom = Odometry(profile)
    odom.update(0, 0, 0, yaw=0.0)
    odom.update(100, 100, 100, yaw=0.3)            # encoders say straight, the gyro says the chassis turned 0.3
    assert odom.pose.heading_rad == pytest.approx(.3) and odom.enc_heading_rad == pytest.approx(0)
    assert odom.imu_steps == 1
    odom.update(100, 200, 200)                     # IMU gap: encoder turn (0.5) is used
    assert odom.pose.heading_rad == pytest.approx(.8) and odom.enc_heading_rad == pytest.approx(.5)
    odom.update(100, 200, 300, yaw=0.9)            # IMU back: first sample only restarts the chain
    assert odom.pose.heading_rad == pytest.approx(.8)
    odom.update(100, 200, 400, yaw=1.0)
    assert odom.pose.heading_rad == pytest.approx(.9) and odom.encoder_steps == 2
    flipped = Odometry(replace(profile, imu_yaw_sign=-1))
    flipped.update(0, 0, 0, yaw=0.0); flipped.update(0, 0, 100, yaw=0.2)
    assert flipped.pose.heading_rad == pytest.approx(-.2)
    off = Odometry(replace(profile, imu_heading=False))
    off.update(0, 0, 0, yaw=0.0); off.update(100, 200, 100, yaw=5.0)
    assert off.pose.heading_rad == pytest.approx(.5) and off.imu_steps == 0
    # yaw from a quaternion: 90 degrees about z
    assert yaw_from_quat(0, 0, math.sin(math.pi / 4), math.cos(math.pi / 4)) == pytest.approx(math.pi / 2)


def test_speed_commands_pack_to_the_firmware_layout():
    profile = Profile(calibrated=True, wheel_diameter_left_m=1 / math.pi, wheel_diameter_right_m=2 / math.pi,
                      counts_per_rev_left=1000, counts_per_rev_right=1000)
    assert counts_per_second(profile, .5, .5) == (500, 250)      # one wheel is twice as large
    token = b"0123456789abcdef0123456789abcdef"
    raw = wire.pack_speed(-1500, 1500, 300, token)
    assert len(raw) == 39 and raw[0] == wire.DRIVE_SPEED and raw[7:] == token
    assert wire.SPEED_DATA.unpack(raw)[1:4] == (-1500, 1500, 300)
    assert wire.SPEED_DATA.unpack(wire.pack_speed(-99999, 99999, 300, token))[1:3] == (-wire.MAX_CPS, wire.MAX_CPS)
    raw = wire.pack_config(token, -1, 1, 1, -1, .02, .01, .05, 40)
    assert len(raw) == 50 and raw[0] == wire.CONFIG and raw[1:33] == token
    assert wire.CONFIG_DATA.unpack(raw)[2:6] == (-1, 1, 1, -1) and raw[49] == 40


def test_calibrated_robots_are_configured_and_driven_by_wheel_speed(tmp_path):
    async def scenario():
        server, robots, tasks = await setup_fleet(tmp_path)
        try:
            keys = list(server.sessions)
            await until(lambda: all(s.speed_mode for s in server.sessions.values()))
            assert all(r.config is not None for r in robots)
            assert robots[1].config[:4] == (1, -1, -1, 1)   # demo profile 2 signs, sent as motor L/R, encoder L/R
            await server.forward(keys)
            await until(lambda: all(s.goal.status == "reached" for s in server.sessions.values()), 12)
            ops = {command[2] for robot in robots for command in robot.commands}
            assert wire.DRIVE_SPEED in ops and wire.DRIVE not in ops
            assert all(s.odom.pose.x_m == pytest.approx(.5, abs=.02) for s in server.sessions.values())
        finally:
            await cleanup(server, tasks)
        records = [json.loads(line) for line in server.recorder.path.read_text().splitlines()]
        assert any(r["event"] == "tx" and r["op"] == wire.CONFIG for r in records)
        assert any(r["event"] == "tx" and r["op"] == wire.DRIVE_SPEED and r["unit"] == "cps" and r["left"] > 0 for r in records)
    asyncio.run(scenario())


def test_swapped_sides_map_chassis_to_driver_channels(tmp_path):
    async def scenario():
        profiles = demo_profiles(1)
        key = next(iter(profiles))
        profiles[key] = replace(profiles[key], swap_sides=True, counts_per_rev_left=1000, counts_per_rev_right=2000,
                                motor_sign_left=1, motor_sign_right=-1, encoder_sign_left=1, encoder_sign_right=-1)
        server = FleetServer(DEMO_TOKEN, profiles, tmp_path)
        await server.start("127.0.0.1", 0)
        robot = SimRobot(1, profiles[key], DEMO_TOKEN, tof=False)
        robot.counts = [10.0, 20.0]
        tasks = [asyncio.create_task(robot.run("127.0.0.1", server.port))]
        try:
            await until(lambda: len(server.sessions) == 1 and server.sessions[key].ready and server.sessions[key].speed_mode)
            s = server.sessions[key]
            assert robot.config[:4] == (-1, 1, -1, 1)          # chassis signs (1,-1 / 1,-1) sent in channel order
            await until(lambda: s.state)
            assert (s.state["encoder_left"], s.state["encoder_right"]) == (20, 10)   # channel counts swapped back to chassis
            await server.forward([key])
            await until(lambda: any(c[2] == wire.DRIVE_SPEED for c in robot.commands))
            op, left, right = next(c[2:5] for c in robot.commands if c[2] == wire.DRIVE_SPEED)
            assert right > 0 and abs(left - 2 * right) <= 1   # chassis-right wheel (2000 counts/rev) rides on channel L
            await server.stop()
        finally:
            await cleanup(server, tasks)
    asyncio.run(scenario())


def test_firmware_without_speed_loop_falls_back_to_raw_pwm(tmp_path):
    async def scenario():
        profiles = demo_profiles(1)
        server = FleetServer(DEMO_TOKEN, profiles, tmp_path)
        await server.start("127.0.0.1", 0)
        robot = SimRobot(1, next(iter(profiles.values())), DEMO_TOKEN, tof=False)
        robot.reject_config = True
        tasks = [asyncio.create_task(robot.run("127.0.0.1", server.port))]
        try:
            await until(lambda: len(server.sessions) == 1 and all(s.ready and s.state for s in server.sessions.values()))
            key = next(iter(server.sessions))
            await until(lambda: any(command[2] == wire.CONFIG for command in robot.commands))
            await until(lambda: not server.sessions[key].pending)
            assert not server.sessions[key].speed_mode and server.sessions[key].connected
            await server.forward([key])
            await until(lambda: server.sessions[key].goal.status == "reached", 12)
            assert wire.DRIVE in {c[2] for c in robot.commands} and wire.DRIVE_SPEED not in {c[2] for c in robot.commands}
        finally:
            await cleanup(server, tasks)
    asyncio.run(scenario())


def test_fragmented_and_malformed_packets():
    async def scenario():
        reader = asyncio.StreamReader()
        packet = wire.Packet(wire.STATE, 1, 3, 4, 50, wire.STATE_DATA.pack(1, 2, 0, 0, -50, 0, 100, 0))
        raw = packet.encode()
        for byte in raw:
            reader.feed_data(bytes([byte]))
        assert await wire.read_packet(reader) == packet
        bad = asyncio.StreamReader()
        bad.feed_data(wire.HEADER.pack(b"RR", 1, wire.STATE, 4097, 1, 2, 3, 4))
        with pytest.raises(wire.WireError, match="length"):
            await wire.read_packet(bad)
        wrong = asyncio.StreamReader()
        wrong.feed_data(b"XX" + raw[2:])
        with pytest.raises(wire.WireError, match="header"):
            await wire.read_packet(wrong)
    asyncio.run(scenario())


def test_two_different_robots_reach_forward_and_capture_all_values(tmp_path):
    async def scenario():
        server, robots, tasks = await setup_fleet(tmp_path)
        try:
            keys = list(server.sessions)
            # Different starting headings prove the preset is robot-relative.
            server.sessions[keys[1]].odom.pose.heading_rad = math.pi / 2
            await server.forward(keys)
            await until(lambda: all(s.goal.status == "reached" for s in server.sessions.values()), 12)
            first, second = (server.sessions[k] for k in keys)
            assert first.odom.pose.x_m == pytest.approx(.5, abs=.02)
            assert second.odom.pose.y_m == pytest.approx(.5, abs=.02)
            assert first.tof and not second.tof
            assert all(not any(robot.pwm) for robot in robots)
            assert all(command[0] == robot.robot_id for robot in robots for command in robot.commands)
            assert all(s.sequence_gaps == 0 for s in server.sessions.values())
        finally:
            await cleanup(server, tasks)
        records = [json.loads(line) for line in server.recorder.path.read_text().splitlines()]
        assert {r["robot_id"] for r in records} == set(keys)
        assert all("session_id" in r for r in records)
        tof = next(r["data"] for r in records if r["event"] == "rx" and r["kind"] == wire.TOF)
        assert len(tof["dist"]) == 64
        assert all(name in tof for name in ("amb", "spads", "ntgt", "sig", "sigma", "status", "refl"))
        assert "token" not in server.recorder.path.read_text()
    asyncio.run(scenario())


def test_four_connections_duplicate_id_capacity_wrong_token_and_spoof(tmp_path):
    async def scenario():
        server, robots, tasks = await setup_fleet(tmp_path, 4)
        try:
            original = server.sessions[wire.robot_key(1)]
            for identity, token in ((1, DEMO_TOKEN), (5, DEMO_TOKEN), (6, "f" * 32)):
                reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
                writer.write(wire.Packet(wire.HELLO, identity, 999, 1, 0,
                                          wire.HELLO_DATA.pack(3, token.encode(), b"test")).encode())
                await writer.drain()
                assert await asyncio.wait_for(reader.read(), 2) == b""
                writer.close()
                await writer.wait_closed()
            assert server.sessions[wire.robot_key(1)] is original
            assert sum(s.connected for s in server.sessions.values()) == 4
            # A packet cannot change identity after the authenticated hello.
            robots[0].seq += 1
            robots[0].writer.write(wire.Packet(wire.STATE, 8, robots[0].session_id, robots[0].seq,
                                               robots[0].uptime(), b"\0" * 20).encode())
            await robots[0].writer.drain()
            await until(lambda: not original.connected)
            assert all(server.sessions[wire.robot_key(i)].connected for i in (2, 3, 4))
        finally:
            await cleanup(server, tasks)
    asyncio.run(scenario())


@pytest.mark.parametrize("failure", ["telemetry", "ack", "stall", "disconnect"])
def test_motion_fault_stops_only_affected_robot(tmp_path, failure):
    async def scenario():
        server, robots, tasks = await setup_fleet(tmp_path)
        try:
            keys = list(server.sessions)
            await server.forward(keys)
            await until(lambda: all(any(r.pwm) for r in robots))
            original = server.sessions[keys[0]]
            if failure == "telemetry":
                robots[0].send_state = False
            elif failure == "ack":
                robots[0].ack_commands = False
            elif failure == "stall":
                robots[0].stalled = [True, True]
            else:
                robots[0].writer.close()
            await until(lambda: original.goal.status == "fault", 3)
            await until(lambda: robots[0].pwm == [0, 0])
            assert server.sessions[keys[1]].goal.status == "moving"
            assert server.sessions[keys[1]].connected
            if failure == "disconnect":
                await until(lambda: server.sessions[keys[0]] is not original and server.sessions[keys[0]].ready)
                assert server.sessions[keys[0]].goal is None
        finally:
            await cleanup(server, tasks)
    asyncio.run(scenario())


def test_uncalibrated_or_missing_encoders_prevents_group_start(tmp_path):
    async def scenario():
        profiles = demo_profiles(2)
        keys = list(profiles)
        profiles[keys[1]] = replace(profiles[keys[1]], calibrated=False)
        server, robots, tasks = await setup_fleet(tmp_path, profile_override=profiles)
        try:
            with pytest.raises(ValueError, match="calibrate"):
                await server.forward(keys)
            assert server.sessions[keys[0]].goal is None
            server.sessions[keys[1]].profile.calibrated = True
            server.sessions[keys[1]].capabilities = wire.MOTORS
            with pytest.raises(ValueError, match="encoders"):
                await server.forward(keys)
            assert server.sessions[keys[0]].goal is None
        finally:
            await cleanup(server, tasks)
    asyncio.run(scenario())


def test_simulator_stops_on_lease_without_server_control():
    async def scenario():
        profile = next(iter(demo_profiles(1).values()))
        robot = SimRobot(1, profile, DEMO_TOKEN, tof=False)
        robot.pwm = [30, 30]
        robot.deadline = time.monotonic() + .1
        task = asyncio.create_task(robot._stream())
        try:
            await until(lambda: robot.pwm == [0, 0], .5)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    asyncio.run(scenario())


def test_operator_stop_and_next_waypoint(tmp_path):
    async def scenario():
        server, robots, tasks = await setup_fleet(tmp_path)
        try:
            keys = list(server.sessions)
            await server.forward(keys)
            await until(lambda: all(any(r.pwm) for r in robots))
            await server.stop([keys[0]])
            await until(lambda: not server.sessions[keys[0]].pending and robots[0].pwm == [0, 0])
            assert server.sessions[keys[0]].goal.status == "stopped"
            assert server.sessions[keys[1]].goal.status == "moving"
            origin = server.sessions[keys[0]].odom.pose.x_m
            await server.forward([keys[0]], .2)
            assert server.sessions[keys[0]].goal.x_m == pytest.approx(origin + .2)
            await server.stop()
            await until(lambda: all(r.pwm == [0, 0] for r in robots))
            assert all(s.goal.status == "stopped" for s in server.sessions.values())
        finally:
            await cleanup(server, tasks)
    asyncio.run(scenario())


def test_wrong_motor_direction_faults_before_runaway(tmp_path):
    async def scenario():
        server, robots, tasks = await setup_fleet(tmp_path, 1)
        try:
            robots[0].wheel_gain = (-1, -1)
            key = next(iter(server.sessions))
            await server.forward([key])
            await until(lambda: server.sessions[key].goal.status == "fault", 3)
            assert "moving away" in server.sessions[key].goal.reason
            await until(lambda: robots[0].pwm == [0, 0])
        finally:
            await cleanup(server, tasks)
    asyncio.run(scenario())


def test_profile_loading_normalizes_ids_and_rejects_placeholder(tmp_path):
    path = tmp_path / "fleet.json"
    path.write_text(json.dumps({"robots": {"AABBCCDDEEFF": {"name": "large robot"}}}))
    assert load_profiles(path)["aabbccddeeff"].name == "large robot"
    path.write_text(json.dumps({"robots": {"REPLACE_WITH_FIRST_CHIP_ID": {}}}))
    with pytest.raises(ValueError, match="replace"):
        load_profiles(path)


def test_waypoint_turns_and_corrects_unequal_wheel_response(tmp_path):
    async def scenario():
        server, robots, tasks = await setup_fleet(tmp_path, 1)
        try:
            key = next(iter(server.sessions))
            robots[0].wheel_gain = (.94, 1.02)
            await server.waypoint(key, .25, .2)
            await until(lambda: server.sessions[key].goal.status == "reached", 12)
            assert server.sessions[key].goal.error(server.sessions[key].odom.pose) <= .02
        finally:
            await cleanup(server, tasks)
    asyncio.run(scenario())
