"""Frontiers: known-free cells next to unknown ones (Yamauchi 1997) that a robot can reach.

Reachable means some robot's cost-to-go V is finite there, which gives the same frontier set
as the Wavefront Frontier Detector (Keidar & Kaminka 2014). Clusters smaller than the robot
are dropped and failed targets are blacklisted for a while, as in ROS explore_lite.
"""
from __future__ import annotations

from collections import deque
import math

import numpy as np

from grid import FREE, NEIGHBOURS, UNKNOWN


def frontier_mask(state: np.ndarray, reachable: np.ndarray) -> np.ndarray:
    unknown = np.pad(state == UNKNOWN, 1)
    h, w = state.shape
    near = np.zeros(state.shape, bool)
    for dr, dc, _ in NEIGHBOURS:
        near |= unknown[1 + dr:1 + dr + h, 1 + dc:1 + dc + w]
    return (state == FREE) & near & reachable


def clusters(mask: np.ndarray, min_cells: int) -> list[list[tuple[int, int]]]:
    """8-connected groups of frontier cells, largest first."""
    seen = np.zeros_like(mask)
    out = []
    for start in zip(*np.nonzero(mask)):
        if seen[start]:
            continue
        seen[start] = True
        queue, group = deque([start]), []
        while queue:
            r, c = queue.popleft()
            group.append((int(r), int(c)))
            for dr, dc, _ in NEIGHBOURS:
                cell = (r + dr, c + dc)
                if 0 <= cell[0] < mask.shape[0] and 0 <= cell[1] < mask.shape[1] and mask[cell] and not seen[cell]:
                    seen[cell] = True
                    queue.append(cell)
        if len(group) >= min_cells:
            out.append(group)
    return sorted(out, key=len, reverse=True)


def nearest_reachable(group, V: np.ndarray, max_cells: float):
    """The reachable cell (finite V) closest to a frontier group that no robot can reach, the cheapest
    of the equally close ones: (cell, distance in cells), or None if none is within max_cells."""
    reach = np.argwhere(np.isfinite(V))
    if not len(reach):
        return None
    cells = np.asarray(group)
    d = np.full(len(reach), np.inf)
    for i in range(0, len(cells), 64):
        diff = reach[:, None, :] - cells[None, i:i + 64, :]
        d = np.minimum(d, np.hypot(diff[..., 0], diff[..., 1]).min(axis=1))
    if d.min() > max_cells:
        return None
    near = np.nonzero(d <= d.min() + 0.5)[0]
    j = near[int(np.argmin(V[reach[near, 0], reach[near, 1]]))]
    return (int(reach[j, 0]), int(reach[j, 1])), float(d[j])


class Blacklist:
    """Targets a robot failed to reach; frontier cells near them are skipped until they expire."""

    def __init__(self, radius_m: float = 0.2, ttl_s: float = 30.0):
        self.radius_m, self.ttl_s = radius_m, ttl_s
        self.items: list[tuple[float, float, float]] = []    # x, y, expiry

    def add(self, xy, now: float):
        self.items.append((xy[0], xy[1], now + self.ttl_s))

    def blocked(self, xy, now: float) -> bool:
        self.items = [i for i in self.items if i[2] > now]
        return any(math.hypot(xy[0] - x, xy[1] - y) < self.radius_m for x, y, _ in self.items)
