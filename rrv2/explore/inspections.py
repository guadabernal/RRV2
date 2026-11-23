"""What the robots have looked at, for rrv2/explore/mission.py.

A look is had when a view reached what the robot was sent to look at (mapping.py `look_reached`):
frames that never got there, a turn that failed, the same view again, none of these count. A view
counts only if it is new: from another side, or clearly nearer, than the views already had there.
It counts for the cell it was sent to look at and the ones touching it, not for the whole wall
round it. MAX_LOOKS views of a suspect cell and the mission stops sending robots to it. A cell that
was cleared and turns suspect again is new doubt and starts again from none (`generation`).

Cells are kept by where they are in metres, so a planning grid cut differently does not change
them; when the map is corrected the mission starts a fresh memory. Having looked enough never makes
a cell free, or a run complete: the doubt left is reported.

A robot on its way to look carries on while what it was sent to look at is still doubtful and it
can still get there (`committed_inspections`), however the frontier and the gates change meanwhile.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

from rrv2.sensing.mapping import SUSPECT


@dataclass(frozen=True)
class InspectionView:
    xy: tuple
    side: float
    far_m: float
    # Only the small footprint around the target certified by look_reached is credited.
    # Neighbouring cells farther along the same wall were not necessarily observed.
    generations: dict


class InspectionMemory:
    """Keep distinct successful views, and reopen a cell when new doubt appears there."""

    def __init__(self):
        self.current = set()
        self.generation = {}
        self.views: list[InspectionView] = []
        self.cell_m = None

    @staticmethod
    def keys(grid, rows, cols):
        xs, ys = grid.xy(rows, cols)
        return list(zip(np.floor(xs / grid.cell_m + 1e-7).astype(int),
                        np.floor(ys / grid.cell_m + 1e-7).astype(int)))

    def update(self, grid):
        if self.cell_m is not None and not math.isclose(self.cell_m, grid.cell_m):
            self.__init__()
        self.cell_m = grid.cell_m
        rows, cols = np.nonzero(grid.state == SUSPECT)
        current = set(self.keys(grid, rows, cols))
        for key in current - self.current:
            self.generation[key] = self.generation.get(key, 0) + 1
        self.current = current

    def record(self, grid, xy, side, far_m, reached, apart_rad, nearer):
        """Record a fresh, target-reaching view if geometrically distinct; return whether counted.

        The map/runner certifies fresh frames and a ray reaching the target. Repeated packets,
        failure to turn, no frames, occlusion, and repeated identical views spend no budget.
        """
        if not reached:
            return False
        existing = self.near(xy, 1.6 * grid.cell_m)
        for view in existing:
            delta = abs(math.atan2(math.sin(side - view.side), math.cos(side - view.side)))
            if delta < apart_rad and far_m > nearer * view.far_m:
                return False
        # look_reached certifies the requested point to one map cell plus a beam footprint.
        # Use only one cell of radius here; never credit every cell in a 25 cm patch.
        radius = grid.cell_m * 1.01
        generations = {}
        for key in self.current:
            centre = ((key[0] + 0.5) * grid.cell_m, (key[1] + 0.5) * grid.cell_m)
            if math.dist(centre, xy) <= radius:
                generations[key] = self.generation[key]
        self.views.append(InspectionView(tuple(xy), float(side), float(far_m), generations))
        return True

    def valid(self, view):
        # An occupied gate may have no suspect cells. It is still a valid observation
        # until a map revision clears this ledger. Suspect evidence is generation scoped.
        if not view.generations:
            return not any(math.dist(((key[0] + 0.5) * self.cell_m,
                                      (key[1] + 0.5) * self.cell_m), view.xy) <= self.cell_m * 1.01
                           for key in self.current)
        return any(key in self.current and self.generation[key] == gen
                   for key, gen in view.generations.items())

    def near(self, xy, radius_m):
        return [view for view in self.views if math.dist(view.xy, xy) < radius_m and self.valid(view)]

    def counts(self, grid):
        """Number of distinct valid inspections at each currently suspect cell."""
        out = np.zeros(grid.state.shape, np.int16)
        counts = {}
        for view in self.views:
            for key, gen in view.generations.items():
                if key in self.current and self.generation[key] == gen:
                    counts[key] = counts.get(key, 0) + 1
        rows, cols = np.nonzero(grid.state == SUSPECT)
        for row, col, key in zip(rows, cols, self.keys(grid, rows, cols)):
            out[row, col] = counts.get(key, 0)
        return out


def local_reach(grid, reachable, xy, radius_m=0.30):
    """Reachable cells near this task; another robot's distant progress is not its success."""
    row, col = grid.cell(*xy)
    radius = int(math.ceil(radius_m / grid.cell_m))
    r0, r1 = max(0, row - radius), min(reachable.shape[0], row + radius + 1)
    c0, c1 = max(0, col - radius), min(reachable.shape[1], col + radius + 1)
    if r0 >= r1 or c0 >= c1:
        return 0
    rr, cc = np.ogrid[r0:r1, c0:c1]
    disc = (rr - row) ** 2 + (cc - col) ** 2 <= (radius_m / grid.cell_m) ** 2
    return int((reachable[r0:r1, c0:c1] & disc).sum())


def committed_inspections(plan, reach_at, runners, grid, costs, tried, now, still_there):
    """Keep an unfinished inspection independently of today's frontier/gate detector.

    Its destination must remain reachable and the target must still contain evidence to
    check. No new target can preempt the stop/turn/measure sequence. A completed look
    removes reach_at in Mission, so this never repeats a finished task implicitly.
    """
    out = {}
    for rid, target in plan.targets.items():
        if rid not in runners or not target.look_at or rid not in reach_at:
            continue
        cell = grid.cell(*target.xy)
        if (tried.state(target.look_at, now) is None and still_there(target.look_at)
                and grid.inside(cell) and np.isfinite(costs[rid][cell])):
            out[rid] = target
    return out
