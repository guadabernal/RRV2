"""The vine told from the walls by what returns, the line it lies along, and an LED placed from its bearings."""
import math
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rrv2.sensing import vinebody  # noqa: E402


def _frame(depth_m: np.ndarray) -> np.ndarray:
    """(1, 64, 2): a frame whose zones in each row across read `depth_m` (8,) along their own bearings, the same down every column."""
    bearing = np.radians((np.arange(8) - 3.5) * 45 / 8)
    xy = np.column_stack([depth_m * np.cos(bearing), depth_m * np.sin(bearing)])
    return np.repeat(xy[:, None, :], 8, axis=1).reshape(1, 64, 2)


def test_a_wall_seen_at_a_slant_still_votes_wall_and_the_vine_votes_vine():
    slant = math.radians(30)
    bearing = np.radians((np.arange(8) - 3.5) * 45 / 8)
    depth = 0.3 / np.cos(bearing - slant) * math.cos(slant)        # a flat wall turned 30 degrees from square on
    xy, thing = _frame(depth), np.ones((1, 64), bool)
    square, step = vinebody.flat(xy, thing)
    assert not step[0, 8:56].any() and np.allclose(square[0, 8:56].reshape(6, 8), np.cos(bearing[1:7] - slant)[:, None], atol=0.03)
    z, reach = np.full((1, 64), 0.05), np.repeat(depth, 8)[None]
    wall_refl = 200 * square                                          # a matt wall: what comes back falls with the cosine
    vine, wall = vinebody.votes(np.nan_to_num(wall_refl), square, step, thing, z, reach)
    assert wall[0, 8:56].all() and not vine.any()
    vine, wall = vinebody.votes(np.full((1, 64), 35.0), square, step, thing, z, reach)
    assert vine[0, 8:56].all() and not wall.any()


def test_a_return_at_an_edge_does_not_vote():
    depth = np.array([0.3, 0.3, 0.3, 0.3, 0.6, 0.6, 0.6, 0.6])
    square, step = vinebody.flat(_frame(depth), np.ones((1, 64), bool))
    assert step.reshape(8, 8)[3:5].all() and not step.reshape(8, 8)[[1, 2, 5, 6]].any()
    vine, wall = vinebody.votes(np.full((1, 64), 30.0), square, step, np.ones((1, 64), bool), np.full((1, 64), 0.05), np.repeat(depth, 8)[None])
    assert not vine.reshape(8, 8)[3:5].any() and vine.reshape(8, 8)[[1, 2, 5, 6]].all()


def _votes_along(curve, cell=0.02, n=120, spread=0.015, each=12, seed=3):
    rng = np.random.default_rng(seed)
    votes = np.zeros((n, n))
    for x, y in curve:
        for dx, dy in rng.normal(0, spread, (each, 2)):
            votes[int((y + dy) / cell), int((x + dx) / cell)] += 1
    return votes


def test_the_centreline_follows_a_bent_ridge_of_votes_and_ends_where_it_does():
    s = np.linspace(0, 1, 400)
    curve = np.column_stack([0.5 + 1.2 * s, 0.6 + 0.5 * np.sin(1.8 * s)])            # 1.4 m, bending
    vine = _votes_along(curve)
    wall = np.zeros_like(vine)
    wall[10:12, 5:110] = 50                                                           # a wall beside it, wall-like
    vine[10:12, 60:64] = 20                                                           # ...with a few vine-like votes on it: outvoted
    mask, cand = vinebody.vine_mask(vine, wall, 0.02)
    assert mask.sum() > 100 and not mask[10:12].any()
    line = vinebody.centreline(vine, wall, 0.0, 0.0, 0.02)
    off = np.array([np.hypot(*(curve - p).T).min() for p in line])
    assert off.max() < 0.02 and np.sqrt((off ** 2).mean()) < 0.008
    ends = sorted([np.hypot(*(curve[0] - line[0])), np.hypot(*(curve[-1] - line[-1]))] if np.hypot(*(curve[0] - line[0])) < np.hypot(*(curve[0] - line[-1]))
                  else [np.hypot(*(curve[0] - line[-1])), np.hypot(*(curve[-1] - line[0]))])
    assert ends[1] < 0.04
    along, left = vinebody.on_line(line, line[len(line) // 2][None] + np.array([[0.0, 0.0]]))
    assert abs(left[0]) < 1e-6


def test_no_vine_is_found_in_scattered_vine_like_cells():
    vine = np.zeros((80, 80))
    vine[[5, 20, 40, 60, 70], [7, 50, 22, 61, 10]] = 40                               # single cells: the dark posts of a wall's corners
    mask, cand = vinebody.vine_mask(vine, np.zeros_like(vine), 0.02)
    assert cand.sum() == 5 and not mask.any()
    assert vinebody.centreline(vine, np.zeros_like(vine), 0.0, 0.0, 0.02) is None


def test_an_led_is_placed_by_its_bearings_and_a_stand_that_disagrees_is_outvoted():
    rng = np.random.default_rng(5)
    led = np.array([0.42, -0.31])
    eyes = np.array([[0.9, -0.2], [0.8, -0.6], [0.6, -0.9], [0.95, -0.45], [0.7, 0.1], [0.75, -0.75]])
    az = np.arctan2(led[1] - eyes[:, 1], led[0] - eyes[:, 0]) + rng.normal(0, math.radians(1.5), len(eyes))
    az[3] += math.radians(25)                                                         # taken with the pose off, or on a reflection
    xy, cov, agree = vinebody.triangulate(eyes, az)
    assert np.hypot(*(xy - led)) < 0.02
    assert agree.tolist() == [True, True, True, False, True, True]
    assert math.sqrt(np.linalg.eigvalsh(cov)[-1]) < 0.03
