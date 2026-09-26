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
from fleet_explore import CliffDetector, ExploreConfig, Explorer, floor_zones_mm, sector_ranges_mm, zone_range_mm
from fleet_map import LiveMap, MapConfig, replay
from fleet_web import WebServer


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


def test_explorer_backs_up_then_arcs_away_from_the_closer_wall():
    cfg = ExploreConfig(seed=3)
    ex = Explorer(cfg, .06, 0.0)
    fresh = (0.0, 0.0, 0.0)
    far = dict(front=None, front_left=None, front_right=None, left=None, right=None)
    v, w = ex.step(far, fresh, 0.0, (0.0, 0.0), 0.1)                        # open space: cruise, straight
    assert v == pytest.approx(cfg.cruise_mps) and w == pytest.approx(0)
    v, w = ex.step(dict(far, left=120), fresh, 0.0, (0.05, 0.0), 0.2)       # wall alongside on the left: steer right
    assert v > 0 and w < 0
    v, w = ex.step(dict(far, left=120, front=60), fresh, 0.0, (0.1, 0.0), 0.3)   # blocked ahead, left wall: back up
    assert ex.state == "backing" and ex.block_side == "left" and v < 0 and w == 0
    v, w = ex.step(dict(far, left=120, front=60), fresh, 0.0, (0.1 - cfg.backup_m, 0.0), 0.9)   # arc to the right
    assert ex.state == "turning" and ex.turn_dir == -1 and v > 0 and w < 0
    assert v - abs(w) * .03 > 0                                              # gentle arc, not a pivot
    heading = 0.0
    for i in range(40):                                                       # turn through the target into open space
        heading -= math.radians(4)
        v, w = ex.step(far, fresh, heading, (0.0, 0.0), 1.0 + i * .1)
        if ex.state == "forward":
            break
    assert ex.state == "forward" and ex.turns == 1 and ex.backups == 1
    assert -heading >= ex.turn_target - 1e-6
    # An arc that runs into something on the turning side is abandoned for the other way.
    ex.step(dict(far, front=60, right=120), fresh, heading, (0.0, 0.0), 6.0)
    ex.step(dict(far, front=60, right=120), fresh, heading, (0.0 - cfg.backup_m, 0.0), 6.5)
    assert ex.state == "turning" and ex.turn_dir == 1
    ex.step(dict(far, left=40), fresh, heading, (0.0, 0.0), 6.6)
    assert ex.state == "backing" and ex.block_side == "left"
    v, w = ex.step(far, (0.0, 0.9, 0.0), heading, (0.0, 0.0), 7.0)          # stale centre sensor: stop
    assert ex.state == "stopped" and (v, w) == (0.0, 0.0)
    frame = dict(dist=[[i] for i in range(64)], status=[[5]] * 64)
    assert zone_range_mm(frame, 2) == 35 and zone_range_mm(frame, 4) in (34, 35)
    # Sectors follow the mounting: rows horizontal, high index = left, bottom two positions are floor.
    left, middle, right = sector_ranges_mm(frame, cfg)
    assert (left, middle, right) == (49, 25, 2)      # second-smallest of rows 6-7 / 3-5 / 0-2, cols 0-5, zone 0 (range 0) invalid
    plain = ExploreConfig(rows_horizontal=False, left_is_high_index=False, floor_zones=0)
    assert sector_ranges_mm(frame, plain) == (2, 4, 7)
    frame["status"][27] = frame["status"][28] = frame["status"][35] = frame["status"][36] = [255]
    assert zone_range_mm(frame, 2) is None
    with pytest.raises(ValueError):
        ExploreConfig(sensor_left=1)


def _floor_frame(seq, floor=(270, 180, 120), missing=()):
    """8x8 frame in robot 1's mounting: wall at 900 mm everywhere, the bottom three
    positions (col 5..7) see the floor; `missing` = (row, col) zones with no target."""
    dist, status = [], []
    for z in range(64):
        row, col = divmod(z, 8)
        if col >= 5:
            d = floor[col - 5]
        else:
            d = 900
        if (row, col) in missing:
            dist.append([0]); status.append([255])
        else:
            dist.append([d]); status.append([5])
    return dict(seq=seq, dist=dist, status=status)


def test_cliff_detector_learns_the_floor_and_flags_a_missing_edge():
    cfg = ExploreConfig(cliff_learn_s=.3)
    det = CliffDetector(cfg)
    fz = floor_zones_mm(_floor_frame(0), cfg)
    assert sorted(fz) == [0, 1, 2] and sum(len(v) for v in fz.values()) == 24 and min(len(v) for v in fz.values()) >= 6   # 8 columns x 3 floor positions split in thirds
    frames = lambda seq, **kw: dict(left=_floor_frame(seq), center=_floor_frame(seq, **kw), right=_floor_frame(seq))
    t = 0.0
    for seq in range(6):                                  # learning phase: stand still, all sensors see the floor
        v = det.update(frames(seq), t); t += .1
    assert det.learned and det.active and all(det.usable.values()) and not v["any"] and v["floor_ok"]
    # The middle third of the centre sensor (rows 3..4 in robot 1's mounting, high index = left) loses its floor.
    gone = {(r, c) for r in (3, 4) for c in (5, 6, 7)}
    v = det.update(frames(10, missing=gone), t); t += .1
    assert not v["any"]                                   # one frame is not enough
    v = det.update(frames(11, missing=gone), t); t += .1
    assert v["front"] and v["any"] and not v["left"] and not v["right"] and det.events == 1
    v = det.update(frames(12), t)                        # floor back: flag clears
    assert not v["any"]
    # A zone that reads much farther than learned counts the same as no target.
    far = dict(left=_floor_frame(20), center=_floor_frame(20, floor=(400, 300, 250)), right=_floor_frame(20))
    det.update(far, t); v = det.update(dict(far, center=dict(far["center"], seq=21)), t + .1)
    assert v["front"] and v["left"] and v["right"]       # every third of the centre view lost the floor
    # Sensors that never see the floor while learning take no part; none at all = inactive.
    blind = CliffDetector(ExploreConfig(cliff_learn_s=.3))
    nofloor = {(r, c) for r in range(8) for c in (5, 6, 7)}
    for seq in range(6):
        v = blind.update(dict(left=_floor_frame(seq, missing=nofloor), center=_floor_frame(seq, missing=nofloor), right=None), seq * .1)
    assert blind.learned and not blind.active and "INACTIVE" in blind.log[-1]
    with pytest.raises(ValueError):
        ExploreConfig(sensor_left=-1, sensor_center=-1)
    assert ExploreConfig(sensor_left=-1, sensor_right=-1).sensor_center == 1   # a one-sensor robot is allowed


def test_explorer_backs_off_a_cliff_only_as_far_as_it_came():
    cfg = ExploreConfig(seed=1, cliff_learn_s=.45)
    ex = Explorer(cfg, .06, 0.0)
    far = dict(front=None, front_left=None, front_right=None, left=None, right=None)
    fresh = (0.0, 0.0, 0.0)
    ok = lambda seq: dict(left=_floor_frame(seq), center=_floor_frame(seq), right=_floor_frame(seq))
    t = 0.0
    for seq in range(5):                                  # learning: the explorer holds still
        v, w = ex.step(far, fresh, 0.0, (0.0, 0.0), t, ok(seq)); t += .1
        assert (v, w) == (0.0, 0.0)
    v, w = ex.step(far, fresh, 0.0, (0.0, 0.0), t, ok(5)); t += .1
    assert v > 0 and ex.state == "forward"                # learned, driving
    # Drive 4 cm forward, then the floor ahead disappears.
    ex.step(far, fresh, 0.0, (0.04, 0.0), t, ok(6)); t += .1
    gone = {(r, c) for r in range(8) for c in (5, 6, 7)}
    ex.step(far, fresh, 0.0, (0.04, 0.0), t, dict(ok(7), center=_floor_frame(7, missing=gone))); t += .1
    v, w = ex.step(far, fresh, 0.0, (0.04, 0.0), t, dict(ok(8), center=_floor_frame(8, missing=gone))); t += .1
    assert ex.state == "backing" and ex.cliffs == 1 and v < 0
    assert ex.backup_target_m == pytest.approx(.04, abs=1e-6)   # only the ground it has just driven over
    v, w = ex.step(far, fresh, 0.0, (0.0, 0.0), t, ok(9)); t += .1  # backed to the start point
    assert ex.state == "turning" and ex.turns == 1
    # A cliff seen with no ground behind (right after a turn) means a pivot, not an arc.
    ex2 = Explorer(ExploreConfig(seed=1, cliff_learn_s=.45), .06, 0.0)
    for seq in range(6):
        ex2.step(far, fresh, 0.0, (0.0, 0.0), seq * .1, ok(seq))
    for seq in (6, 7):
        v, w = ex2.step(far, fresh, 0.0, (0.0, 0.0), 1.0 + seq * .1, dict(ok(seq), center=_floor_frame(seq, missing=gone)))
    assert ex2.state == "turning" and ex2.pivot and abs(v) < 1e-9 and w != 0
    # With cliff detection off the explorer never holds for learning and never sees a cliff.
    ex3 = Explorer(ExploreConfig(seed=1, cliff_detect=False), .06, 0.0)
    v, w = ex3.step(far, fresh, 0.0, (0.0, 0.0), 0.1, dict(ok(0), center=_floor_frame(0, missing=gone)))
    assert v > 0 and ex3.cliff is None


def test_simulated_robot_stops_at_the_edge_of_the_ground(tmp_path):
    async def scenario():
        profiles = demo_profiles(1)
        key = next(iter(profiles))
        profiles[key] = replace(profiles[key], track_width_m=.06, cruise_speed_mps=.1)
        server = FleetServer(DEMO_TOKEN, profiles, tmp_path)
        await server.start("127.0.0.1", 0)
        # A 2 m x 0.8 m table whose floor ends 0.5 m ahead of the start; walls far away.
        robot = SimRobot(1, profiles[key], DEMO_TOKEN, tof=True, arena=(2.0, 0.8), cliff_x=0.5)
        tasks = [asyncio.create_task(robot.run("127.0.0.1", server.port))]
        try:
            await until(lambda: len(server.sessions) == 1 and server.sessions[key].speed_mode and server.sessions[key].state)
            await server.explore([key], ExploreConfig(seed=2, cliff_learn_s=.5))
            s = server.sessions[key]
            await until(lambda: s.explorer is not None and s.explorer.cliffs >= 1, 25)
            assert not robot.fell, f"went over the edge (x={robot.pose[0]:.3f})"
            await until(lambda: s.explorer is not None and s.explorer.turns >= 1, 10)
            assert not robot.fell and robot.pose[0] < 0.5
            assert s.explorer.cliff.active and s.explorer.cliff.events >= 1
            await server.stop([key])
            await until(lambda: s.explorer is None and robot.pwm == [0, 0])
        finally:
            await cleanup(server, tasks)
    asyncio.run(scenario())


def test_exploration_and_map_survive_a_quick_reconnect(tmp_path):
    async def scenario():
        profiles = demo_profiles(1)
        key = next(iter(profiles))
        profiles[key] = replace(profiles[key], track_width_m=.06, cruise_speed_mps=.1)
        server = FleetServer(DEMO_TOKEN, profiles, tmp_path)
        await server.start("127.0.0.1", 0)
        robot = SimRobot(1, profiles[key], DEMO_TOKEN, tof=True, arena=(1.0, 0.8))
        tasks = [asyncio.create_task(robot.run("127.0.0.1", server.port))]
        try:
            await until(lambda: len(server.sessions) == 1 and server.sessions[key].speed_mode and server.sessions[key].state)
            await server.explore([key], ExploreConfig(seed=5, cliff_detect=False))
            first = server.sessions[key]
            await until(lambda: first.map.rays > 0 and first.explorer.turns >= 1, 25)
            rays, x = first.map.rays, first.odom.pose.x_m
            robot.writer.close()                                   # the Wi-Fi hiccup
            await until(lambda: server.sessions[key] is not first and server.sessions[key].ready)
            second = server.sessions[key]
            assert second.map is first.map and second.odom is first.odom      # carried over
            await until(lambda: second.explorer is not None, 6)             # exploration resumed by itself
            await until(lambda: second.map.rays > rays, 10)
            assert abs(second.odom.pose.x_m - x) < .2
            assert any("resumed" in e for e in server.events)
            await server.stop([key])
            await until(lambda: second.explorer is None)
        finally:
            await cleanup(server, tasks)
    asyncio.run(scenario())


def test_manual_drive_moves_and_expires_without_keepalive(tmp_path):
    async def scenario():
        profiles = demo_profiles(2)
        keys = list(profiles)
        profiles[keys[1]] = replace(profiles[keys[1]], calibrated=False)      # raw-PWM path
        server = FleetServer(DEMO_TOKEN, profiles, tmp_path)
        await server.start("127.0.0.1", 0)
        robots = [SimRobot(int(k, 16), p, DEMO_TOKEN, tof=False) for k, p in profiles.items()]
        tasks = [asyncio.create_task(r.run("127.0.0.1", server.port)) for r in robots]
        web = WebServer(server, "127.0.0.1", 0)
        await web.start()

        async def http(method, path):
            reader, writer = await asyncio.open_connection("127.0.0.1", web.port)
            writer.write(f"{method} {path} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
            await writer.drain()
            raw = await reader.read()
            writer.close()
            return int(raw.split(b" ")[1])
        try:
            await until(lambda: len(server.sessions) == 2 and all(s.ready and s.state for s in server.sessions.values()))
            for key, robot in zip(keys, robots):
                for _ in range(6):                                            # hold W for 0.6 s via the page's endpoint
                    assert await http("POST", f"/manual/{key}?f=0.1&t=0") == 200
                    await asyncio.sleep(.1)
                assert server.sessions[key].manual is not None and server.sessions[key].status == "manual"
                prof = profiles[key]
                assert robot.pwm[0] * prof.motor_sign_left > 0 and robot.pwm[1] * prof.motor_sign_right > 0   # both wheels forward
                await until(lambda: robot.pwm == [0, 0], 1.5)                  # no keep-alive: stops on its own
                assert server.sessions[key].manual is None
            ops = {c[2] for c in robots[1].commands if c[2] in (wire.DRIVE, wire.DRIVE_SPEED)}
            assert ops == {wire.DRIVE}                                        # uncalibrated robot got raw PWM
            assert await http("POST", f"/manual/{keys[0]}?f=9&t=0") == 409     # out of range refused
        finally:
            await web.close()
            await cleanup(server, tasks)
    asyncio.run(scenario())


def test_simulated_robot_explores_a_box_without_touching_the_walls(tmp_path):
    async def scenario():
        profiles = demo_profiles(1)
        key = next(iter(profiles))
        profiles[key] = replace(profiles[key], track_width_m=.06, cruise_speed_mps=.1)
        server = FleetServer(DEMO_TOKEN, profiles, tmp_path)
        await server.start("127.0.0.1", 0)
        robot = SimRobot(1, profiles[key], DEMO_TOKEN, tof=True, arena=(1.0, 0.8))
        tasks = [asyncio.create_task(robot.run("127.0.0.1", server.port))]
        try:
            await until(lambda: len(server.sessions) == 1 and server.sessions[key].speed_mode and server.sessions[key].state)
            assert not robot.sensors_on and not server.sessions[key].tofs      # idle until Start
            await server.explore([key], ExploreConfig(seed=5))
            s = server.sessions[key]
            assert s.status == "exploring" and s.sensors_on and robot.sensors_on and len(s.tofs) == 3
            await until(lambda: s.explorer is not None and s.explorer.turns >= 2, 40)
            assert not robot.bumped, f"touched a wall (closest {robot.min_wall_m:.3f} m)"
            assert robot.min_wall_m > .03
            assert wire.DRIVE_SPEED in {c[2] for c in robot.commands}
            with pytest.raises(ValueError, match="already exploring"):
                await server.forward([key])
            await server.stop([key])
            await until(lambda: s.explorer is None and robot.pwm == [0, 0])
            assert s.status == "stopped"
            await until(lambda: not robot.sensors_on)                           # idle again after Stop
        finally:
            await cleanup(server, tasks)
        records = [json.loads(line) for line in server.recorder.path.read_text().splitlines()]
        assert any(r["event"] == "explore" for r in records) and any(r["event"] == "explore_end" for r in records)
        assert sum(1 for r in records if r["event"] == "rx" and r["kind"] == wire.TOF) > 100
    asyncio.run(scenario())


def _box_frame(sensor, x, y, heading, half=0.5, radius=0.05, n=8):
    """Synthetic 8x8 frame of a sensor on a sphere inside a square room of half-size `half`."""
    import fleet_map
    mount = math.radians(fleet_map.SENSOR_MOUNT_DEG[sensor])
    ox, oy = x + radius * math.cos(heading + mount), y + radius * math.sin(heading + mount)
    step = math.radians(45 / n)
    dist, status = [], []
    for z in range(n * n):
        row, col = divmod(z, n)
        az = (row - (n - 1) / 2) * step
        elev = ((n - 1) / 2 - col) * step
        a = heading + mount + az
        c, s = math.cos(a), math.sin(a)
        t = float("inf")
        if abs(c) > 1e-9:
            t = min(t, ((half if c > 0 else -half) - ox) / c)
        if abs(s) > 1e-9:
            t = min(t, ((half if s > 0 else -half) - oy) / s)
        dist.append([int(t / math.cos(elev) * 1000)]); status.append([5])   # 3-D range to a vertical wall
    return dict(sensor=sensor, esp_millis=0, dist=dist, status=status)


def test_live_map_scan_matching_corrects_an_odometry_offset():
    cfg = MapConfig(cell_m=.02, size_m=3.0, sensor_height_m=0, floor_zones=0)
    live = LiveMap(cfg)
    ms = 0
    # Build the map while driving a slow arc through the room with truthful odometry.
    for i in range(60):
        h = i * .02
        x, y = -.2 + i * .004, .1 * math.sin(h)
        live.add_pose(ms, x, y, h)
        for sensor in (0, 1, 2):
            f = _box_frame(sensor, x, y, h); f["esp_millis"] = ms
            live.add_frame(f, ms)
        ms += 100
    assert live.rays > 500
    # Now the odometry drifts: it reports a pose offset from the truth while the
    # frames still come from the true pose. With the map frozen (localisation
    # only) the matcher must learn the offset to within a cell on the axes the
    # walls constrain (here y and heading; x is only seen obliquely).
    dx, dy, dth = .03, -.02, math.radians(3)

    def drift(live, ms, steps):
        for i in range(steps):
            h = 1.2 + i * .01
            x, y = .04 + i * .003, .1 * math.sin(h)
            live.add_pose(ms, x - dx, y - dy, h - dth)
            for sensor in (0, 1, 2):
                f = _box_frame(sensor, x, y, h); f["esp_millis"] = ms
                live.add_frame(f, ms)
            ms += 100
        return ms
    live.cfg.freeze = True
    ms = drift(live, ms, 60)
    cx, cy, cth = live.corr
    assert live.matches >= 3
    assert abs(cy - dy) < .04 and abs(cth - dth) <= math.radians(2)   # heading at least halved, y within two cells
    assert abs(cx - dx) < abs(dx)                      # not made worse on the weakly observed axis
    # Building the map while correcting (the live case) is coarser, since points
    # added at a not-yet-corrected pose pull later matches: it may settle a
    # couple of cells off, but must stay bounded and keep the heading.
    live.cfg.freeze = False
    ms = drift(live, ms, 60)
    cx, cy, cth = live.corr
    assert abs(cy - dy) < .05 and abs(cth - dth) < math.radians(2) and abs(cx - dx) < .05
    png = live.render_png()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    snap = live.snapshot()
    assert snap["matches"] == live.matches and snap["rays"] == live.rays


def test_web_page_map_and_controls(tmp_path):
    async def scenario():
        profiles = demo_profiles(1)
        key = next(iter(profiles))
        profiles[key] = replace(profiles[key], track_width_m=.06, camera_url="http://127.0.0.1:81/stream")
        server = FleetServer(DEMO_TOKEN, profiles, tmp_path)
        await server.start("127.0.0.1", 0)
        web = WebServer(server, "127.0.0.1", 0)
        await web.start()
        robot = SimRobot(1, profiles[key], DEMO_TOKEN, tof=True, arena=(1.0, 0.8))
        tasks = [asyncio.create_task(robot.run("127.0.0.1", server.port))]

        async def http(method, path):
            reader, writer = await asyncio.open_connection("127.0.0.1", web.port)
            writer.write(f"{method} {path} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
            await writer.drain()
            raw = await reader.read()
            writer.close()
            head, body = raw.split(b"\r\n\r\n", 1)
            return int(head.split(b" ")[1]), body
        try:
            await until(lambda: len(server.sessions) == 1 and server.sessions[key].speed_mode and server.sessions[key].state)
            status, body = await http("GET", "/")
            assert status == 200 and b"RRV2 fleet" in body
            status, body = await http("GET", "/robots")
            assert status == 200 and json.loads(body)[0]["robot_id"] == key
            status, body = await http("GET", f"/status/{key}")
            assert json.loads(body)["sensors_on"] is False
            status, body = await http("POST", f"/explore/{key}")
            assert status == 200 and server.sessions[key].explorer is not None
            await until(lambda: server.sessions[key].map is not None and server.sessions[key].map.rays > 0)
            status, body = await http("GET", f"/map/{key}.png")
            assert status == 200 and body[:8] == b"\x89PNG\r\n\x1a\n"
            status, body = await http("GET", f"/status/{key}")
            s = json.loads(body)
            assert s["camera_url"] == "http://127.0.0.1:81/stream" and s["map"]["rays"] > 0 and s["sensors_on"] is True
            status, body = await http("POST", "/stop")
            assert status == 200
            await until(lambda: server.sessions[key].explorer is None)
            status, body = await http("GET", "/robots")
            assert json.loads(body)[0]["calibrated"] is True
            rays_before = server.sessions[key].map.rays
            status, body = await http("POST", "/reset")
            assert status == 200 and rays_before > 0 and server.sessions[key].map.rays == 0
            assert server.sessions[key].odom.pose.x_m == 0 and server.sessions[key].odom.previous is None
            await asyncio.sleep(.4)
            assert server.sessions[key].map.rays == 0                          # sensors idle after Stop: nothing arrives
            await server.sensors([key], True)                                  # --sensors style: run them without moving
            await until(lambda: server.sessions[key].map.rays > 0)
            await server.sensors([key], False)
            await until(lambda: not robot.sensors_on)
            status, _ = await http("GET", "/map/nobody.png")
            assert status == 404
        finally:
            await web.close()
            await cleanup(server, tasks)
        records = [json.loads(line) for line in server.recorder.path.read_text().splitlines()]
        live = replay(records, MapConfig(cell_m=.02, size_m=3.0, sensor_height_m=0, floor_zones=0))
        assert live.rays > 0 and live.frames > 0
    asyncio.run(scenario())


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
            assert robot.sensors_on                            # SENSORS is not a drive command: its flag must not be swapped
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
