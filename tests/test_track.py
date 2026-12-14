"""Turning to an IR emitter (rrv2/explore/runner.py `track`, rrv2/explore/irhold.py), with no robot: a pretend robot
that turns as it is told, and ToF frames with an LED flashing at a fixed place. python -m pytest tests"""
from __future__ import annotations

import math
from pathlib import Path
import sys
import time
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rrv2.explore import irhold, runner  # noqa: E402
from rrv2.link.fleet import TOF  # noqa: E402
from rrv2.robots.profiles import TYPE_A  # noqa: E402
from rrv2.sensing.odometry import wrap  # noqa: E402
from rrv2.sensing.pointcloud import FOV_DEG, rotation  # noqa: E402

STEP = math.radians(FOV_DEG / 8)


def frame(sensor: int, seq: int, ms: int, heading: float, led_way: float | None, wall_mm: int = 400) -> dict:
    """One ToF frame of a robot facing `heading`: a wall all round, and an LED lit in the direction `led_way` (or dark)."""
    amb = [40.0] * 64
    if led_way is not None:
        mount = TYPE_A.tof_mounts[sensor]
        left = wrap(led_way - heading - math.radians(mount.yaw_deg))      # the LED far off: the mount's place does not matter
        row = left / STEP + 3.5
        if -0.5 <= row <= 7.5:
            amb[8 * min(7, max(0, round(row))) + 3] += 6000.0
    return dict(sensor=sensor, seq=seq, esp_millis=ms, resolution=64, targets_per_zone=1, amb=amb,
                dist=[[wall_mm]] * 64, status=[[5]] * 64)


def run(led_way: float, start_heading: float, flashing: bool = True, turns_at: float = 0.8, seconds: float = 40.0,
        dark_after: float = math.inf):
    """Play a robot through a track; returns (its heading at the end, what went into the capture)."""
    clock = [1000.0]
    real = time.monotonic
    time.monotonic = lambda: clock[0]
    try:
        state = SimpleNamespace(heading=start_heading)
        records = []
        ir = irhold.IrHold()
        ir.heading = lambda rid: state.heading
        ir.configure("track", 1000.0)
        robot = SimpleNamespace(id="r", session=1, profile=TYPE_A, tof={})
        world = SimpleNamespace(odometry_heading=lambda rid: state.heading)
        mission = SimpleNamespace(ir=ir, world=world, ir_track=dict(watch_s=5.0, approach_m=0.0, lost_s=8.0),
                                  record=lambda **f: records.append(f))
        r = runner.Runner.__new__(runner.Runner)
        r.mission, r.robot, r.id, r.state = mission, robot, "r", "follow"
        r.tracking, r.track_rest, r.track_spots = None, 0.0, []
        r.since = r.look_time = 0.0
        r.looking = r.last_heading = None
        r.turning = r.brake = r.in_way = False
        r.by_robot = None
        r.blocked = lambda pose, forward, turn: False
        seq = 0
        for tick in range(int(seconds / runner.STEP_S)):
            now = clock[0]
            lit = not flashing or int((now - 1000.0 + 0.5) % 2.0) == 0      # 1 s on, 1 s off; dark for the first half second
            if tick % 2 == 0:       # a frame from each sensor every 0.1 s
                for sensor in (0, 1, 2):
                    seq += 1
                    f = frame(sensor, seq, int(1000 * now) + sensor, state.heading, led_way if lit and 1002.0 < now < 1000.0 + dark_after else None)
                    robot.tof[sensor] = (f, now)
                    ir.feed(robot, TOF, f)
            move = r.track((0.0, 0.0, state.heading), dict(cliff=False), now)
            if move is not None:
                assert move[0] == 0.0
                state.heading = wrap(state.heading + turns_at * move[1] * runner.STEP_S)
            clock[0] += runner.STEP_S
        return state.heading, records
    finally:
        time.monotonic = real


def test_bearing_is_left_positive():
    mount = TYPE_A.tof_mounts[1]
    rise = [0.0] * 64
    rise[8 * 6 + 3] = 5000.0        # row 6: two and a half zones to the left of the forward sensor's axis
    way, zone = irhold.bearing(mount, rise)
    assert zone == 51 and abs(math.degrees(way) - 2.5 * FOV_DEG / 8) < 0.5
    assert rotation(mount)[0][0] == 1.0


def test_turns_to_the_led_and_watches():
    for led, start in ((math.radians(40), 0.0), (math.radians(-35), 0.2), (math.radians(170), math.radians(150))):
        heading, records = run(led, start)
        actions = [f["action"] for f in records if "ir_track" in f]
        assert actions == ["start", "centred", "end"], actions
        assert records[-1]["reason"] == "watched" and records[-1]["centred"]
        assert abs(math.degrees(wrap(heading - led))) < 6.0, math.degrees(wrap(heading - led))
        assert records[-1]["ahead_m"] is not None


def test_a_steady_led_starts_nothing_twice_and_a_lost_one_ends():
    heading, records = run(math.radians(30), 0.0, flashing=False, seconds=20.0)
    assert [f["action"] for f in records] == ["start", "centred", "end"]        # the rest after a track: no second one yet
    # An LED that goes dark for good while the robot turns to it: the robot faces where it was, and the track ends.
    heading, records = run(math.radians(40), 0.0, turns_at=0.3, seconds=30.0, dark_after=2.6)
    assert [f["action"] for f in records] == ["start", "centred", "end"]
    assert records[-1]["reason"] == "nothing lit any more" and abs(math.degrees(wrap(heading - math.radians(40)))) < 8.0
