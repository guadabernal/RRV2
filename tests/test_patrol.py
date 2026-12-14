"""Keeping on the move when the map is done (rrv2/explore/mission.py `keep_moving`). python -m pytest tests"""
from __future__ import annotations

import math
from pathlib import Path
import sys
import threading
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rrv2.explore import mission  # noqa: E402


def test_keep_moving_goes_far_and_somewhere_new():
    m = mission.Mission.__new__(mission.Mission)
    records = []
    m.lock, m.wake, m.gotos, m.patrolled = threading.Lock(), threading.Event(), {}, {}
    m.empty_since = m.jam_since = 1.0
    m.record = lambda **f: records.append(f)
    grid = SimpleNamespace(xy=lambda row, col: (0.02 * (col + 0.5), 0.02 * (row + 0.5)))
    room = np.full((50, 60), np.inf)        # 1.0 x 1.2 m; a robot can stand in the middle of it, not along the walls
    room[5:45, 5:55] = 1.0
    room[20:30, 10:50] = np.inf             # nor on the vine across the middle
    pose = [0.2, 0.2, 0.0]
    went = []
    for _ in range(8):
        snap = SimpleNamespace(poses={"r": tuple(pose)})
        assert m.keep_moving(grid, snap, {"r": room}, {"r": None})
        to = m.gotos.pop("r")
        row, col = int(to[1] // 0.02), int(to[0] // 0.02)
        assert np.isfinite(room[row, col])                      # somewhere it can stand
        assert math.dist(to, pose[:2]) >= 0.3                   # worth the trip
        assert all(math.dist(to, w) > 0.15 for w in went[-6:])  # and not where it has just been
        went.append(to)
        pose[:2] = to
    assert m.empty_since is None and len(records) == 8 and records[0]["patrol"] == "r"
    assert len({w[1] > 0.5 for w in went}) == 2                 # both sides of the vine
    # Nowhere to stand: the mission ends as it would.
    assert not m.keep_moving(grid, SimpleNamespace(poses={"r": (0.2, 0.2, 0.0)}), {"r": np.full((50, 60), np.inf)}, {"r": None})
