"""Which robot explores which frontier: Burgard, Moors, Stachniss, Schneider,
"Coordinated Multi-Robot Exploration", IEEE T-RO 21(3), 2005, section III-B to D.

Every frontier cell starts with utility 1. Assigning a target t' lowers the utility of each
frontier cell t by P(|t - t'|), the chance the robot's sensors cover t from t':
P(d) = 1 - d / max_range below max_range, else 0, and 0 when a wall is in between.
Algorithm 1 repeatedly gives the pair (robot i, cell t) with the largest U_t - beta * V_i(t)
and lowers the utilities. Algorithm 2 instead scores whole assignments,
sum_i U(t_i | the others) - V_i(t_i)^2, over cluster centres; the paper found it only
slightly better, so Algorithm 1 is the default.

Three things here are not the paper's:
- V counts in sensor ranges, not grid cells. A utility is at most 1, and on a 2 cm grid one cell
  more of path cost as much as a whole frontier: every robot went to its own nearest cell,
  whoever else was going there. In ranges, a target nobody else will see is worth one range of
  extra travel, whatever the grid.
- Targets are exclusive: no two robots get targets within `apart_cells` of each other, where
  both could not stand. The paper's utilities only discourage that. A robot left with nothing
  else in reach gets no target (the mission finds it a doubt to look at, or it waits).
- A target is discounted only for frontier the robot sent to it will face: the three sensors
  together see 95 degrees ahead, not all round. The paper's P(d) assumes a sensor that sees
  every way.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations, product
import math

import numpy as np

from rrv2.explore.grid import line_clear

BETA = 1.0              # the paper's choice
MAX_CENTRES = 10        # Algorithm 2 searches every combination, so it only looks at the cheapest few
IDLE = -1e6             # Algorithm 2: what a robot without a target scores, so none is left without one that could have one


@dataclass(frozen=True)
class Choice:
    cell: tuple[int, int]
    utility: float
    cost: float         # as given: the planner's steps


def coverage(occupied: np.ndarray, a, b, range_cells: float, heading=None,
             fov_rad: float = 2 * math.pi) -> float:
    """P(d), zero through walls or outside a's planned sensing direction (rows=y)."""
    d = math.dist(a, b)
    if d >= range_cells or not line_clear(occupied, a, b):
        return 0.0
    if heading is not None and d > 0:
        bearing = math.atan2(b[0] - a[0], b[1] - a[1])
        error = abs(math.atan2(math.sin(bearing - heading), math.cos(bearing - heading)))
        if error > fov_rad / 2:
            return 0.0
    return 1.0 - d / range_cells


def burgard_alg1(cells, costs: dict[str, np.ndarray], occupied: np.ndarray, range_cells: float,
                 apart_cells: float = 0.0, headings=None, fov_rad: float = 2 * math.pi) -> dict[str, Choice]:
    """`cells`: candidate frontier cells; `costs`: robot id -> V. Robots that can reach none, or none
    more than `apart_cells` from every target already given out, get nothing."""
    if not cells:
        return {}
    cells = np.array(cells)
    utility, open_ = np.ones(len(cells)), np.ones(len(cells), bool)
    V = {rid: costs[rid][cells[:, 0], cells[:, 1]] for rid in costs}
    left, out = set(costs), {}
    while left:
        best = None
        for rid in sorted(left):
            score = np.where(np.isfinite(V[rid]) & open_, utility - BETA * V[rid] / range_cells, -np.inf)
            j = int(np.argmax(score))
            if np.isfinite(score[j]) and (best is None or score[j] > best[0]):
                best = (score[j], rid, j)
        if best is None:
            break
        _, rid, j = best
        out[rid] = Choice(tuple(int(v) for v in cells[j]), float(utility[j]), float(V[rid][j]))
        left.discard(rid)
        d = np.hypot(*(cells - cells[j]).T)
        open_ &= d > apart_cells
        for t in np.nonzero(d < range_cells)[0]:
            utility[t] -= coverage(occupied, cells[j], cells[t], range_cells,
                                    (headings or {}).get(tuple(cells[j])), fov_rad)
    return out


def burgard_alg2(centres, costs: dict[str, np.ndarray], occupied: np.ndarray, range_cells: float,
                 apart_cells: float = 0.0, headings=None, fov_rad: float = 2 * math.pi) -> dict[str, Choice]:
    """Best combination of targets, one per robot, no two the same or within `apart_cells` of each
    other; a robot goes without only when there is no such combination that gives it one."""
    robots = [rid for rid in sorted(costs) if any(np.isfinite(costs[rid][c]) for c in centres)]
    if not robots:
        return {}
    centres = sorted(centres, key=lambda c: min(costs[rid][c] for rid in robots))[:MAX_CENTRES]
    V = np.array([[costs[rid][c] for c in centres] for rid in robots])
    P = np.array([[1.0 if a == b else coverage(occupied, a, b, range_cells,
                                             (headings or {}).get(a), fov_rad) for b in centres] for a in centres])
    near = np.array([[a == b or math.dist(a, b) <= apart_cells for b in centres] for a in centres])
    options = [[t for t in range(len(centres)) if np.isfinite(V[i, t])] + [None] for i in range(len(robots))]
    best = None
    for combo in product(*options):
        given = [t for t in combo if t is not None]
        if any(near[a, b] for a, b in combinations(given, 2)):
            continue
        score = sum(IDLE if t is None else 1.0 - sum(P[o, t] for k, o in enumerate(combo) if k != i and o is not None)
                    - (V[i, t] / range_cells) ** 2 for i, t in enumerate(combo))
        if best is None or score > best[0]:
            best = (score, combo)
    out = {}
    for i, t in enumerate(best[1]):
        if t is not None:
            others = sum(P[o, t] for k, o in enumerate(best[1]) if k != i and o is not None)
            out[robots[i]] = Choice(tuple(int(v) for v in centres[t]), 1.0 - others, float(V[i, t]))
    return out
