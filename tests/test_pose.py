"""Where a robot is and what it maps: the gyro's bias, the match against the walls, and things that appear and go."""
import math
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rrv2.sensing.cloud import HIT, Cloud  # noqa: E402
from rrv2.sensing.mapping import FREE, OCC, LiveMap, MapConfig  # noqa: E402
from rrv2.sensing.matching import OLD_MS, Matcher  # noqa: E402
from rrv2.sensing.odometry import Heading  # noqa: E402


def test_the_gyros_bias_is_learned_at_rest_and_the_heading_holds():
    rng, bias, heading, true = np.random.default_rng(1), math.radians(0.12), Heading(), 0.0
    chip = 0.0
    for i in range(30000):                  # five minutes at 100 Hz: still 2 s in every 10, else turning to and fro
        rest = i % 1000 < 200
        rate = 0.0 if rest else math.radians(40) * math.sin(i / 150)
        true, chip = true + rate / 100, chip + (rate + bias) / 100      # the chip keeps all of the bias
        heading.feed(10 * i, (chip + math.pi) % (2 * math.pi) - math.pi, rate + bias + rng.normal(0, 0.002), 10.0 * (i % 1000) if rest else 0.0)
    assert math.degrees(abs(chip - true)) > 30
    assert math.degrees(abs(heading.yaw - true)) < 2.0
    assert abs(heading.bias - bias) < math.radians(0.02)


def test_without_a_gyro_the_chips_heading_is_taken():
    heading = Heading()
    for i in range(400):
        heading.feed(10 * i, (0.02 * i + math.pi) % (2 * math.pi) - math.pi, None, 0.0)
    assert abs(heading.yaw - 0.02 * 399) < 1e-6


def corner(n=200) -> np.ndarray:
    u = np.linspace(0.0, 0.8, n)
    return np.vstack([np.column_stack([u, np.full(n, 0.5)]), np.column_stack([np.full(n, 0.8), u - 0.3])])


def test_a_match_puts_position_and_heading_right():
    matcher, walls = Matcher(4.0), corner()
    matcher.add(0.0, walls)
    move, turn, about = np.array([0.015, -0.01]), math.radians(3.0), np.array([0.3, 0.1])
    c, s = math.cos(turn), math.sin(turn)
    seen = (walls - about - move) @ np.array([[c, -s], [s, c]]) + about         # what a robot that has it wrong by that much draws
    matcher.add(OLD_MS + 1000.0, seen)
    found, cov, fit = matcher.match(OLD_MS + 1100.0, (*about, 0.0))
    assert np.allclose(found[:2], move, atol=0.01) and abs(found[2] - turn) < math.radians(0.7) and fit > 0.8


def test_along_a_bare_wall_the_match_leaves_the_slide_open():
    matcher, wall = Matcher(4.0), corner(400)[:400]
    matcher.add(0.0, wall)
    matcher.add(OLD_MS + 1000.0, wall[100:300] + [0.0, 0.01])
    move, cov, _ = matcher.match(OLD_MS + 1100.0, (0.4, 0.1, 0.0))
    assert abs(move[1] + 0.01) < 0.004 and cov[0, 0] > 9 * cov[1, 1]


def follow(walls, path) -> np.ndarray:
    """A robot whose own pose is right at every step (`path`: x, y, heading, ten a second) sees `walls` (rows: the two ends) and
    is corrected twice a second, by as much as the match is surer than the pose has become (mapper.py `_fix`): how far off
    that leaves it, (x, y, heading)."""
    doubt, grows = np.zeros((3, 3)), np.diag([0.003 ** 2, 0.003 ** 2, math.radians(0.3) ** 2])
    matcher, rng, off = Matcher(6.0), np.random.default_rng(1), np.zeros(3)
    a, b = np.array(walls, float).reshape(-1, 2, 2).transpose(1, 0, 2)
    for k, (x, y, h) in enumerate(path):
        ways = h + np.radians(np.arange(-47, 48, 2))
        unit, side = np.column_stack([np.cos(ways), np.sin(ways)]), b - a
        cross = unit[:, None, 0] * side[None, :, 1] - unit[:, None, 1] * side[None, :, 0] + 1e-12
        gap = a - [x, y]
        far = (gap[None, :, 0] * side[None, :, 1] - gap[None, :, 1] * side[None, :, 0]) / cross
        on = (gap[None, :, 0] * unit[:, None, 1] - gap[None, :, 1] * unit[:, None, 0]) / cross
        far = np.where((far > 0) & (on >= 0) & (on <= 1), far, np.inf).min(axis=1)
        seen = far < 1.0
        body = (far[seen] + rng.normal(0, 0.003, seen.sum()))[:, None] * np.column_stack([np.cos(ways[seen] - h), np.sin(ways[seen] - h)])
        c, s = math.cos(h + off[2]), math.sin(h + off[2])
        matcher.add(100.0 * k, body @ np.array([[c, s], [-s, c]]) + [x + off[0], y + off[1]])
        doubt = doubt + grows / 5
        if k % 5 == 4 and (found := matcher.match(100.0 * k, (x + off[0], y + off[1], h + off[2]))) is not None:
            gain = doubt @ np.linalg.inv(doubt + found[1])
            move, doubt = gain @ found[0], (np.eye(3) - gain) @ doubt
            matcher.moved(np.array([x + off[0], y + off[1]]), move)
            off += move
    return off


def test_turning_toward_walls_not_seen_before_does_not_hold_the_heading_back():
    room = [(0, 0, 0.9, 0), (0.9, 0, 0.9, 0.6), (0.9, 0.6, 0, 0.6), (0, 0.6, 0, 0)]
    off = follow(room, [(0.35, 0.3, math.radians(1.8 * k)) for k in range(150)])
    assert abs(math.degrees(off[2])) < 1.0 and np.hypot(*off[:2]) < 0.01


def test_driving_down_a_corridor_does_not_hold_the_position_back():
    hall = [(-0.3, -0.2, 9, -0.2), (-0.3, 0.2, 9, 0.2), (-0.3, -0.2, -0.3, 0.2)]
    off = follow(hall, [(0.01 * k, 0.0, 0.0) for k in range(600)])
    assert abs(off[0]) < 0.025 and abs(off[1]) < 0.01 and abs(math.degrees(off[2])) < 1.0


def look(live: LiveMap, n: int, eye, far: float, ms: float):
    """One frame from `eye`, facing +x: a fan of returns `far` metres off."""
    ways = np.radians(np.linspace(-12, 12, 9))
    points = np.column_stack([far * np.ones(9), far * np.tan(ways), np.full(9, 0.05)])
    live.add_pose(int(ms), *eye, 0.0)
    live.add_cloud(Cloud("r", 0, n, ms, "", np.array([0.0, 0.0, 0.05]), points, np.full(9, HIT, np.uint8), np.ones(9), np.zeros(9, bool), np.arange(9), None, np.ones(9), np.zeros(9, bool)))


def test_a_thing_that_appears_is_mapped_at_once_and_goes_when_it_goes():
    live, n = LiveMap(MapConfig(size_m=4.0)), 0
    for k in range(40):                     # a wall 0.9 m off, seen from here and there
        look(live, n := n + 1, (0.0, 0.03 * (k % 5 - 2)), 0.9, 100.0 * k)
    assert not live.appeared().any()        # the place as it was first seen
    spot = lambda: live.states()[100 - 1:100 + 2, 100 + 25:100 + 27]        # noqa: E731
    assert (spot() == FREE).all()
    for k in range(40, 50):                 # something now stands 0.5 m off
        look(live, n := n + 1, (0.0, 0.03 * (k % 5 - 2)), 0.5, 100.0 * k)
    patch = live.appeared()
    assert patch.max() == 1 and (spot() == OCC).any()
    assert abs(live.new_at[patch > 0].min() - 4.0) < 0.2
    assert live.unsettled(np.array([[0.5, 0.0]]), 6.0)[0] and not live.unsettled(np.array([[0.5, 0.0], [0.9, 0.0]]), 60.0).any()
    for k in range(50, 110):                # and is gone again
        look(live, n := n + 1, (0.0, 0.03 * (k % 5 - 2)), 0.9, 100.0 * k)
    assert not live.appeared().any() and (spot() == FREE).all()
    assert len(live.gone())


def test_a_robot_standing_still_maps_what_appears_and_nothing_else():
    live = LiveMap(MapConfig(size_m=4.0))
    for k in range(60):
        look(live, k + 1, (0.0, 0.03 * (k % 5 - 2)), 0.9, 100.0 * k)
    frames = len(live.log)
    for k in range(60, 90):
        look(live, k + 1, (0.0, 0.0), 0.9, 100.0 * k)
    assert len(live.log) <= frames + 1
    for k in range(90, 120):
        look(live, k + 1, (0.0, 0.0), 0.5, 100.0 * k)
    assert len(live.log) > frames + 1 and live.appeared().any()
