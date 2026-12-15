"""Turning to an IR emitter (rrv2/explore/runner.py `track`, rrv2/explore/irhold.py), with no robot: a pretend robot
that turns as it is told, and ToF frames with an LED flashing at a fixed place. python -m pytest tests"""
from __future__ import annotations

import math
from pathlib import Path
import sys
import time
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rrv2.emitters import schemes  # noqa: E402
from rrv2.explore import irhold, runner  # noqa: E402
from rrv2.sensing.beacons import Patterns  # noqa: E402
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


BOOK = schemes.words(6)
BIT_S = schemes.WORD_BIT_MS / 1000


def run(led_way: float, start_heading: float, flashing: bool = True, turns_at: float = 0.8, seconds: float = 40.0,
        dark_after: float = math.inf, word: int | None = None, book: bool = False, glint_at: float | None = None):
    """Play a robot through a track; returns (its heading at the end, what went into the capture). The LED is on 1 s
    and off 1 s, or steady, or with `word` flashes that word of BOOK; `book`: the robot has the code book to read by.
    `glint_at`: instead of an LED, one frame of light at that time."""
    clock = [1000.0]
    real = time.monotonic
    time.monotonic = lambda: clock[0]
    try:
        state = SimpleNamespace(heading=start_heading)
        records = []
        ir = irhold.IrHold()
        ir.heading = lambda rid: state.heading
        ir.configure("track", 1000.0, Patterns.of_words(dict(enumerate(BOOK)), BIT_S) if book else None)
        robot = SimpleNamespace(id="r", session=1, profile=TYPE_A, tof={})
        world = SimpleNamespace(odometry_heading=lambda rid: state.heading)
        mission = SimpleNamespace(ir=ir, world=world, ir_track=dict(watch_s=5.0, approach_m=0.0, lost_s=8.0),
                                  record=lambda **f: records.append(f))
        r = runner.Runner.__new__(runner.Runner)
        r.mission, r.robot, r.id, r.state = mission, robot, "r", "follow"
        r.tracking, r.track_rest, r.track_spots, r.track_leds = None, 0.0, [], {}
        r.since = r.look_time = 0.0
        r.looking = r.last_heading = None
        r.turning = r.brake = r.in_way = False
        r.by_robot = None
        r.blocked = lambda pose, forward, turn: False
        seq = 0
        for tick in range(int(seconds / runner.STEP_S)):
            now = clock[0]
            lit = not flashing or int((now - 1000.0 + 0.5) % 2.0) == 0      # 1 s on, 1 s off; dark for the first half second
            if word is not None:
                lit = BOOK[word][int((now - 1000.0 + 0.17) / BIT_S) % len(BOOK[word])] == "1"
            if glint_at is not None:
                lit = abs(now - glint_at) < 0.04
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


def test_reads_the_led_with_no_clock_shared_and_goes_on():
    for word in (0, 3, 5):
        heading, records = run(math.radians(30), 0.0, word=word, book=True, seconds=30.0)
        ends = [f for f in records if f.get("action") == "end"]
        assert ends and ends[0]["reason"] == "read" and ends[0]["led"] == word, ends
        assert ends[0]["watched_s"] < 9.0 and abs(math.degrees(wrap(heading - math.radians(30)))) < 6.0
        assert ends[0]["bright_m"] is not None


def test_light_that_does_not_last_or_follows_no_word_is_left():
    heading, records = run(math.radians(30), 0.0, glint_at=1005.0, seconds=15.0)
    assert not records and heading == 0.0                # one frame of light: the robot's own ToF off something shiny
    heading, records = run(math.radians(30), 0.0, flashing=False, book=True, seconds=20.0)
    ends = [f for f in records if f.get("action") == "end"]
    assert ends and ends[0]["reason"] == "follows no LED's pattern" and ends[0]["led"] is None
