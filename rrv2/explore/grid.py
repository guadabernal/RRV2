"""The planning grid: where a robot's centre may go, how sure that is, travel costs and paths.

It is the shared map's states at the map's own 2 cm, cropped to the known area. Nothing here knows
what the place looks like: whether a robot fits somewhere is decided from how far that spot is from
whatever is in the way, whatever its shape, and from how well that thing's position is known.

`room` is, for every cell, the distance to the nearest thing in the way (occupied or suspect) less
what is not known about where that thing is: K_SIGMA times the range noise at the nearest range it
was seen from (3 mm + 2.5% of range, measured on the maze run 11_10_1848). A
robot's centre may be in a free cell when `room` covers half its width, how far it strays from a
path, half a cell, and whatever the pose has lost to a push (rrv2/sensing/odometry.py `lost_m`). Half
the width, not the circle round the whole chassis: that is what driving on takes, and the plan
does not know which way the robot will face. Whether it can turn where it stands, where its tail
sweeps a wider circle, is the guard's to say when the time comes (safety.py); the mission sends
it to stand only where the circle fits. And no part of that half-width may lie over ground the
map has not seen (`unseen`): a line of free cells through the unknown is somewhere to look along,
not somewhere to drive. That gives three answers, not two:
- clear: a free cell where the robot may be;
- blocked: it would not have that room there even if the occupied cells were exactly where
  they seem and nothing suspect were real;
- doubtful: everything else, suspect cells included. It would have the room if what is suspect
  turned out to be nothing and the occupied cells are where they seem. Doubtful places are not
  driven and not written off: the mission goes and looks (mission.py).

Costs follow Burgard et al. 2005, section III-A: a deterministic value iteration from the robot.
A step costs its length, more where there is little room to spare, so through a tight place the
cheapest path is the one with the most room on both sides. Following V downhill from a target
gives the path.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

from rrv2.sensing.mapping import FREE, OCC, SUSPECT, UNKNOWN

MARGIN_M = 0.3          # known area plus this is all the planner looks at; the rest is unknown anyway
TRACK_M = 0.015         # how far a robot strays from its path: a guess until measured from recorded paths
SIGMA0_M, SIGMA_PER_M = 0.003, 0.025    # range noise, one standard deviation: this much plus this share of the range
K_SIGMA = 2.0           # that many standard deviations are kept clear
REACH_M = 0.2           # `room` is worked out up to this far; beyond it there is plenty
SPARE_M = 0.05          # less room to spare than this beyond the need: a tight place
TIGHT_COST = 3.0        # a step with no room to spare costs this many times more than one with plenty
NEIGHBOURS = [(-1, -1, math.sqrt(2)), (-1, 0, 1.0), (-1, 1, math.sqrt(2)), (0, -1, 1.0),
              (0, 1, 1.0), (1, -1, math.sqrt(2)), (1, 0, 1.0), (1, 1, math.sqrt(2))]


@dataclass(frozen=True)
class PlanGrid:
    cell_m: float
    x0: float               # lower-left corner of cell (0, 0)
    y0: float
    state: np.ndarray       # [row = y, col = x] FREE / UNKNOWN / OCC / SUSPECT
    thing: np.ndarray       # for each occupied or suspect cell, minus what is not known about where it is; inf elsewhere
    room: np.ndarray        # metres to the nearest thing in the way, less what is not known about where it is
    solid: np.ndarray       # metres to the nearest occupied cell, taken at face value
    unseen: np.ndarray      # metres to the nearest unknown cell
    occupied: np.ndarray    # state == OCC

    def cell(self, x: float, y: float) -> tuple[int, int]:
        return int((y - self.y0) // self.cell_m), int((x - self.x0) // self.cell_m)

    def xy(self, row: float, col: float) -> tuple[float, float]:
        return self.x0 + (col + 0.5) * self.cell_m, self.y0 + (row + 0.5) * self.cell_m

    def inside(self, cell) -> bool:
        return 0 <= cell[0] < self.state.shape[0] and 0 <= cell[1] < self.state.shape[1]


def nearest(value: np.ndarray, cell_m: float) -> np.ndarray:
    """For every cell, the least of (distance to a cell + `value` there) over cells within REACH_M;
    `value` is inf where there is nothing. Capped at REACH_M."""
    r = int(math.ceil(REACH_M / cell_m))
    h, w = value.shape
    pad = np.pad(value, r, constant_values=np.inf)
    out = np.full(value.shape, REACH_M)
    for dr in range(-r, r + 1):
        for dc in range(-r, r + 1):
            d = math.hypot(dr, dc) * cell_m
            if d <= REACH_M:
                np.minimum(out, pad[r + dr:r + dr + h, r + dc:r + dc + w] + d, out=out)
    return out


def plan_grid(snap) -> PlanGrid | None:
    """Crop a world Snapshot to the known area and work out the room at every cell."""
    if snap.touched is None:
        return None
    n, c = snap.state.shape[0], snap.cell_m
    pad = int(math.ceil(MARGIN_M / c))
    ix0, iy0, ix1, iy1 = snap.touched
    ix0, iy0, ix1, iy1 = max(0, ix0 - pad), max(0, iy0 - pad), min(n, ix1 + 1 + pad), min(n, iy1 + 1 + pad)
    state, near = snap.state[iy0:iy1, ix0:ix1], snap.near[iy0:iy1, ix0:ix1]
    occupied = state == OCC
    unsure = K_SIGMA * (SIGMA0_M + SIGMA_PER_M * np.minimum(near, snap.max_range_m))
    thing = np.where(occupied, -unsure, np.where(state == SUSPECT, 0.0, np.inf))
    solid = nearest(np.where(occupied, 0.0, np.inf), c)
    unseen = nearest(np.where(state == UNKNOWN, 0.0, np.inf), c)
    return PlanGrid(c, snap.origin + ix0 * c, snap.origin + iy0 * c, state, thing, nearest(thing, c), solid, unseen, occupied)


def in_the_way(grid: PlanGrid, cell):
    """The occupied or suspect cell that leaves `cell` the room it has: the thing to look at when
    that room is not enough. None if nothing is within REACH_M."""
    r = int(math.ceil(REACH_M / grid.cell_m))
    r0, c0 = max(0, cell[0] - r), max(0, cell[1] - r)
    window = grid.thing[r0:cell[0] + r + 1, c0:cell[1] + r + 1]
    rows, cols = np.indices(window.shape)
    value = window + np.hypot(rows + r0 - cell[0], cols + c0 - cell[1]) * grid.cell_m
    j = np.unravel_index(int(np.argmin(value)), value.shape)
    return (int(j[0] + r0), int(j[1] + c0)) if np.isfinite(value[j]) else None


def need(grid: PlanGrid, radius_m: float, lost_m: float = 0.0) -> float:
    """The room a robot's centre needs: half its width (`radius_m`) and everything that may put it off its path."""
    return radius_m + TRACK_M + grid.cell_m / 2 + lost_m


def passable(grid: PlanGrid, radius_m: float, lost_m: float = 0.0):
    """(clear, maybe) boolean arrays for a robot `radius_m` to each side whose pose has lost `lost_m`: where
    its centre may be, and where it might be if every doubt were settled in its favour and the unseen
    ground were free (clear cells included). By the map alone: the other robots are not in it (`taken`)."""
    room = need(grid, radius_m, lost_m)
    clear = (grid.state == FREE) & (grid.room >= room) & (grid.unseen >= radius_m + grid.cell_m / 2)
    return clear, np.isin(grid.state, (FREE, SUSPECT)) & (grid.solid >= room)


def taken(grid: PlanGrid, radius_m: float, others, spare_m: float = 0.0, here=None) -> np.ndarray:
    """Where a robot `radius_m` to each side may not be just now because another robot is there: `others`
    are (x, y, radius) of the other robots, however they are turned, and `spare_m` is the room to
    keep between the two. Traffic, not the map: what lies past a robot in the way is still there to
    explore, and is reached once it has moved (mission.py). A robot at cell `here` that already
    stands inside that spare room must still be able to leave: round where it stands only the
    other robot itself is kept off, and the guard has the last word."""
    rows, cols = np.indices(grid.state.shape)
    out, body = np.zeros(grid.state.shape, bool), np.zeros(grid.state.shape, bool)
    for x, y, r in others:
        row, col = grid.cell(x, y)
        d2 = (rows - row) ** 2 + (cols - col) ** 2
        out |= d2 <= ((radius_m + r + spare_m) / grid.cell_m) ** 2
        body |= d2 <= ((radius_m + r) / grid.cell_m) ** 2
    if here is not None and grid.inside(here) and out[here]:
        out &= body | ((rows - here[0]) ** 2 + (cols - here[1]) ** 2 > (spare_m / grid.cell_m + 2) ** 2)
    return out


def costmap(grid: PlanGrid, clear: np.ndarray, radius_m: float, lost_m: float = 0.0) -> np.ndarray:
    """Step cost of entering each cell; inf where the robot may not be."""
    spare = np.clip((grid.room - need(grid, radius_m, lost_m)) / SPARE_M, 0.0, 1.0)
    return np.where(clear, 1.0 + (TIGHT_COST - 1.0) * (1.0 - spare), np.inf)


def value_iteration(step: np.ndarray, start) -> np.ndarray:
    """Burgard's V: cost of the cheapest path from `start` to every cell (inf: unreachable). `start`
    is a cell, or a boolean array of cells to start from all at once."""
    h, w = step.shape
    V = np.full((h + 2, w + 2), np.inf)
    if isinstance(start, np.ndarray):
        V[1:-1, 1:-1][start] = 0.0
    elif 0 <= start[0] < h and 0 <= start[1] < w:
        V[start[0] + 1, start[1] + 1] = 0.0
    else:
        return V[1:-1, 1:-1]
    while True:
        core = V[1:-1, 1:-1]
        best = core.copy()
        for dr, dc, length in NEIGHBOURS:
            np.minimum(best, V[1 + dr:h + 1 + dr, 1 + dc:w + 1 + dc] + length * step, out=best)
        if np.array_equal(best, core):
            return core
        V[1:-1, 1:-1] = best


def reach_out(V: np.ndarray, cells: int) -> np.ndarray:
    """The least V within `cells` of each cell: what it costs to get that near it."""
    h, w = V.shape
    pad = np.pad(V, cells, constant_values=np.inf)
    out = V.copy()
    for dr in range(-cells, cells + 1):
        for dc in range(-cells, cells + 1):
            if dr * dr + dc * dc <= cells * cells:
                np.minimum(out, pad[cells + dr:cells + dr + h, cells + dc:cells + dc + w], out=out)
    return out


def start_cell(clear: np.ndarray, cell, within_cells: int = 4):
    """The robot's own cell, or the clear cell nearest it: a robot that stands a little closer to
    something than it would plan to must still be able to leave."""
    h, w = clear.shape
    if 0 <= cell[0] < h and 0 <= cell[1] < w and clear[cell]:
        return cell
    r0, r1 = max(0, cell[0] - within_cells), min(h, cell[0] + within_cells + 1)
    c0, c1 = max(0, cell[1] - within_cells), min(w, cell[1] + within_cells + 1)
    rows, cols = np.nonzero(clear[r0:r1, c0:c1])
    if not len(rows):
        return cell
    j = int(np.argmin((rows + r0 - cell[0]) ** 2 + (cols + c0 - cell[1]) ** 2))
    return int(rows[j] + r0), int(cols[j] + c0)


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
