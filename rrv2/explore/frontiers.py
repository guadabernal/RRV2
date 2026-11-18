"""Frontiers: known-free cells next to unknown ones (Yamauchi 1997) that a robot can reach.

Reachable means some robot's cost-to-go V is finite there, which gives the same frontier set
as the Wavefront Frontier Detector (Keidar & Kaminka 2014). Clusters smaller than the robot
are dropped and failed targets are left alone for a while, as in ROS explore_lite; unlike there,
the mission does not end while one is waiting to be tried again (mission.py).
"""
from __future__ import annotations

from collections import deque
import math

import numpy as np

from rrv2.sensing.mapping import FREE, UNKNOWN
from rrv2.explore.grid import NEIGHBOURS, line_clear


def frontier_mask(state: np.ndarray, region: np.ndarray, kinds=(FREE,)) -> np.ndarray:
    """Cells of `region` in one of the states `kinds` that touch an unknown cell."""
    unknown = np.pad(state == UNKNOWN, 1)
    h, w = state.shape
    near = np.zeros(state.shape, bool)
    for dr, dc, _ in NEIGHBOURS:
        near |= unknown[1 + dr:1 + dr + h, 1 + dc:1 + dc + w]
    return np.isin(state, kinds) & near & region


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


def viewpoint(group, V: np.ndarray, occupied: np.ndarray, least_cells: float, most_cells: float, looks=(), apart: float = 0.0,
              nearer: float = 0.0, close_cells: float = 0.0):
    """Where to look at a group of cells from: the cheapest cell a robot can reach (finite V) that
    sees the group's middle with nothing occupied in between and is within `most_cells` of it; at
    least `least_cells` away if there is such a cell, and within `close_cells` if there is such a
    cell. `looks` are the looks it has had: (the direction, radians, from the group to where the
    robot stood, how many cells off it stood). A new look keeps `apart` from each of them: the same
    view again would only say the same thing again. Where there is no other side to stand on, it
    stands within `nearer` of the distance it stood at before. None if there is nowhere to look from."""
    reach = np.argwhere(np.isfinite(V))
    if not len(reach):
        return None
    cells = np.asarray(group)
    middle = cells.mean(axis=0)
    d = np.full(len(reach), np.inf)
    for i in range(0, len(cells), 64):
        diff = reach[:, None, :] - cells[None, i:i + 64, :]
        d = np.minimum(d, np.hypot(diff[..., 0], diff[..., 1]).min(axis=1))
    side = np.arctan2(reach[:, 0] - middle[0], reach[:, 1] - middle[1])     # rows are y, columns x
    aside = closer = np.ones(len(reach), bool)
    for seen, far in looks:
        other = np.abs(np.arctan2(np.sin(side - seen), np.cos(side - seen))) >= apart
        aside, closer = aside & other, closer & (other | (d <= nearer * far))
    goal = (int(round(middle[0])), int(round(middle[1])))
    near, back = d <= most_cells, d >= least_cells
    for ok in [fresh & where for fresh in (aside, closer) for where in (back & (d <= close_cells), near & back, near)]:
        for j in np.nonzero(ok)[0][np.argsort(V[reach[ok, 0], reach[ok, 1]])][:200]:
            cell = (int(reach[j, 0]), int(reach[j, 1]))
            if line_clear(occupied, cell, goal):
                return cell
    return None


def unknown_side(state: np.ndarray, cell, radius_cells: float):
    """(row, col), fractional, of the middle of the unknown cells within `radius_cells` of a frontier
    cell: where a robot standing on it must look. None when they lie evenly all round."""
    r = int(math.ceil(radius_cells))
    rows, cols = np.ogrid[max(0, cell[0] - r):min(state.shape[0], cell[0] + r + 1),
                          max(0, cell[1] - r):min(state.shape[1], cell[1] + r + 1)]
    near = (state[rows, cols] == UNKNOWN) & ((rows - cell[0]) ** 2 + (cols - cell[1]) ** 2 <= radius_cells ** 2)
    if not near.any():
        return None
    row, col = (np.broadcast_to(a, near.shape)[near].mean() for a in (rows, cols))
    return (float(row), float(col)) if math.hypot(row - cell[0], col - cell[1]) >= 0.5 else None


class Tried:
    """Places a robot has already tried. After a failure the place is left alone for `wait_s` and then
    tried again; after `max_tries` tries that did not settle it, it is closed for good."""

    def __init__(self, wait_s: float = 30.0, max_tries: int = 3):
        self.wait_s, self.max_tries = wait_s, max_tries
        self.items: list[list] = []     # x, y, radius, tries, free again at

    def add(self, xy, now: float, radius_m: float, failed: bool = True):
        item = next((i for i in self.items if math.hypot(xy[0] - i[0], xy[1] - i[1]) < i[2]), None)
        if item is None:
            item = [xy[0], xy[1], radius_m, 0, 0.0]
            self.items.append(item)
        item[3] += 1
        if item[3] >= self.max_tries:
            item[4] = math.inf
        elif failed:
            item[4] = now + self.wait_s

    def state(self, xy, now: float) -> str | None:
        """"closed" (never again), "waiting" (a failure's wait is running), or None: free to try."""
        found = {"closed" if free == math.inf else "waiting" for x, y, radius, _, free in self.items
                 if free > now and math.hypot(xy[0] - x, xy[1] - y) < radius}
        return "closed" if "closed" in found else "waiting" if found else None
