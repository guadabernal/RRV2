"""The planning grid: the shared map at 4 cm in three states, travel costs and paths.

Costs follow Burgard et al. 2005, section III-A: a deterministic value iteration from the
robot, where entering a cell costs the step length times that cell's occupancy probability
(the map smoothed with a Gaussian, so narrow gaps and wall-hugging cost more). Following V
downhill from a target gives the path.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

FREE, UNKNOWN, OCC = 0, 1, 2
CELL_M = 0.04
FREE_L = -0.4           # log-odds at or below this: free
OCC_L = 0.85            # log-odds at or above this: occupied
OCC_MAX = 0.5           # Burgard's occ_max: cells more likely occupied than this are not entered
P_FLOOR = 0.05          # least step cost, so path length still counts on well-seen ground
MARGIN_M = 0.3          # known area plus this is all the planner looks at; the rest is unknown anyway
NEIGHBOURS = [(-1, -1, math.sqrt(2)), (-1, 0, 1.0), (-1, 1, math.sqrt(2)), (0, -1, 1.0),
              (0, 1, 1.0), (1, -1, math.sqrt(2)), (1, 0, 1.0), (1, 1, math.sqrt(2))]


@dataclass(frozen=True)
class PlanGrid:
    cell_m: float
    x0: float               # lower-left corner of cell (0, 0)
    y0: float
    state: np.ndarray       # [row = y, col = x] FREE / UNKNOWN / OCC
    p_occ: np.ndarray       # smoothed occupancy probability
    occupied: np.ndarray    # state == OCC

    def cell(self, x: float, y: float) -> tuple[int, int]:
        return int((y - self.y0) // self.cell_m), int((x - self.x0) // self.cell_m)

    def xy(self, row: int, col: int) -> tuple[float, float]:
        return self.x0 + (col + 0.5) * self.cell_m, self.y0 + (row + 0.5) * self.cell_m

    def inside(self, cell) -> bool:
        return 0 <= cell[0] < self.state.shape[0] and 0 <= cell[1] < self.state.shape[1]


def plan_grid(snap) -> PlanGrid | None:
    """Reduce a world Snapshot (2 cm log-odds) to whole blocks of CELL_M around the known area."""
    if snap.touched is None:
        return None
    f = max(1, round(CELL_M / snap.cell_m))
    n = snap.logodds.shape[0]
    pad = int(math.ceil(MARGIN_M / snap.cell_m))
    ix0, iy0, ix1, iy1 = snap.touched
    ix0, iy0 = max(0, ix0 - pad), max(0, iy0 - pad)
    ix0, iy0 = ix0 - ix0 % f, iy0 - iy0 % f
    ix1 = ix0 + (min(n, ix1 + 1 + pad) - ix0) // f * f
    iy1 = iy0 + (min(n, iy1 + 1 + pad) - iy0) // f * f
    sub = snap.logodds[iy0:iy1, ix0:ix1]
    blocks = sub.reshape(sub.shape[0] // f, f, sub.shape[1] // f, f)
    occupied = (blocks >= OCC_L).any(axis=(1, 3))
    free = (blocks <= FREE_L).sum(axis=(1, 3)) >= max(1, 3 * f * f // 4)
    state = np.full(occupied.shape, UNKNOWN, np.uint8)
    state[free] = FREE
    state[occupied] = OCC
    p_occ = _smooth((1 / (1 + np.exp(-blocks))).mean(axis=(1, 3)))
    return PlanGrid(f * snap.cell_m, snap.origin + ix0 * snap.cell_m, snap.origin + iy0 * snap.cell_m,
                    state, p_occ, occupied)


def _smooth(p: np.ndarray) -> np.ndarray:
    """3x3 Gaussian (binomial) blur."""
    for axis in (0, 1):
        q = np.pad(p, [(1, 1) if a == axis else (0, 0) for a in (0, 1)], mode="edge")
        lo, mid, hi = (np.take(q, range(i, i + p.shape[axis]), axis=axis) for i in range(3))
        p = (lo + 2 * mid + hi) / 4
    return p


def dilate(mask: np.ndarray, radius_cells: int) -> np.ndarray:
    """Grow a boolean mask by a disc."""
    r = max(0, int(radius_cells))
    if r == 0:
        return mask.copy()
    h, w = mask.shape
    padded = np.pad(mask, r)
    out = np.zeros_like(mask)
    for dr in range(-r, r + 1):
        for dc in range(-r, r + 1):
            if dr * dr + dc * dc <= r * r:
                out |= padded[r + dr:r + dr + h, r + dc:r + dc + w]
    return out


def costmap(grid: PlanGrid, radius_m: float, others=()) -> np.ndarray:
    """Step cost of entering each cell for a robot of `radius_m`; inf where it cannot go.
    `others` are (x, y, radius) of the other robots, kept clear like obstacles."""
    lethal = dilate(grid.occupied, math.ceil(radius_m / grid.cell_m))
    rows, cols = np.indices(grid.state.shape)
    for x, y, r in others:
        row, col = grid.cell(x, y)
        lethal |= (rows - row) ** 2 + (cols - col) ** 2 <= ((radius_m + r) / grid.cell_m) ** 2
    ok = (grid.state == FREE) & ~lethal & (grid.p_occ <= OCC_MAX)
    return np.where(ok, np.maximum(grid.p_occ, P_FLOOR), np.inf)


def value_iteration(step: np.ndarray, start) -> np.ndarray:
    """Burgard's V: cost of the cheapest path from `start` to every cell (inf: unreachable)."""
    h, w = step.shape
    V = np.full((h + 2, w + 2), np.inf)
    if not (0 <= start[0] < h and 0 <= start[1] < w):
        return V[1:-1, 1:-1]
    V[start[0] + 1, start[1] + 1] = 0.0
    while True:
        core = V[1:-1, 1:-1]
        best = core.copy()
        for dr, dc, length in NEIGHBOURS:
            np.minimum(best, V[1 + dr:h + 1 + dr, 1 + dc:w + 1 + dc] + length * step, out=best)
        if np.array_equal(best, core):
            return core
        V[1:-1, 1:-1] = best


def descend(V: np.ndarray, goal) -> list[tuple[int, int]] | None:
    """Cells from the robot to `goal`, by steepest descent of V from the goal."""
    h, w = V.shape
    if not (0 <= goal[0] < h and 0 <= goal[1] < w) or not np.isfinite(V[goal]):
        return None
    cells = [tuple(goal)]
    while V[cells[-1]] > 0 and len(cells) < h * w:
        r, c = cells[-1]
        nxt = min(((r + dr, c + dc) for dr, dc, _ in NEIGHBOURS if 0 <= r + dr < h and 0 <= c + dc < w),
                  key=lambda cell: V[cell])
        if V[nxt] >= V[cells[-1]]:
            break
        cells.append(nxt)
    return cells[::-1]


def line_clear(blocked: np.ndarray, a, b) -> bool:
    """No blocked cell on the straight line from a to b (endpoints excluded)."""
    steps = 2 * max(abs(b[0] - a[0]), abs(b[1] - a[1]))
    for i in range(1, steps):
        t = i / steps
        if blocked[round(a[0] + (b[0] - a[0]) * t), round(a[1] + (b[1] - a[1]) * t)]:
            return False
    return True


def shortcut(cells, blocked: np.ndarray) -> list[tuple[int, int]]:
    """Keep only the corners: from each kept cell, jump as far along the path as is in sight."""
    out, i = [cells[0]], 0
    while i < len(cells) - 1:
        j = i + 1
        while j + 1 < len(cells) and line_clear(blocked, cells[i], cells[j + 1]):
            j += 1
        out.append(cells[j])
        i = j
    return out
