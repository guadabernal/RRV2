"""Which robot explores which frontier: Burgard, Moors, Stachniss, Schneider,
"Coordinated Multi-Robot Exploration", IEEE T-RO 21(3), 2005, section III-B to D.

Every frontier cell starts with utility 1. Assigning a target t' lowers the utility of each
frontier cell t by P(|t - t'|), the chance the robot's sensors cover t from t':
P(d) = 1 - d / max_range below max_range, else 0, and 0 when a wall is in between.
Algorithm 1 repeatedly gives the pair (robot i, cell t) with the largest U_t - beta * V_i(t)
and lowers the utilities. Algorithm 2 instead scores whole assignments,
sum_i U(t_i | the others) - V_i(t_i)^2, over cluster centres; the paper found it only
slightly better, so Algorithm 1 is the default.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import product
import math

import numpy as np

from rrv2.explore.grid import line_clear

BETA = 1.0              # the paper's choice; exploration time hardly changed for 0.01..50
MAX_CENTRES = 10        # Algorithm 2 searches every combination, so it only looks at the cheapest few


@dataclass(frozen=True)
class Choice:
    cell: tuple[int, int]
    utility: float
    cost: float


def coverage(occupied: np.ndarray, a, b, range_cells: float) -> float:
    """P(d) of eq. (2), zero through walls."""
    d = math.dist(a, b)
    if d >= range_cells or not line_clear(occupied, a, b):
        return 0.0
    return 1.0 - d / range_cells


def burgard_alg1(cells, costs: dict[str, np.ndarray], occupied: np.ndarray, range_cells: float) -> dict[str, Choice]:
    """`cells`: candidate frontier cells; `costs`: robot id -> V. Robots that can reach none get nothing."""
    if not cells:
        return {}
    cells = np.array(cells)
    utility = np.ones(len(cells))
    V = {rid: costs[rid][cells[:, 0], cells[:, 1]] for rid in costs}
    left, out = set(costs), {}
    while left:
        best = None
        for rid in sorted(left):
            score = np.where(np.isfinite(V[rid]), utility - BETA * V[rid], -np.inf)
            j = int(np.argmax(score))
            if np.isfinite(score[j]) and (best is None or score[j] > best[0]):
                best = (score[j], rid, j)
        if best is None:
            break
        _, rid, j = best
        out[rid] = Choice(tuple(int(v) for v in cells[j]), float(utility[j]), float(V[rid][j]))
        left.discard(rid)
        near = np.nonzero(np.hypot(*(cells - cells[j]).T) < range_cells)[0]
        for t in near:
            utility[t] -= coverage(occupied, cells[j], cells[t], range_cells)
    return out


def burgard_alg2(centres, costs: dict[str, np.ndarray], occupied: np.ndarray, range_cells: float) -> dict[str, Choice]:
    """Best combination of targets (one per robot, repeats allowed and penalised by P(0) = 1)."""
    robots = [rid for rid in sorted(costs) if any(np.isfinite(costs[rid][c]) for c in centres)]
    if not robots:
        return {}
    centres = sorted(centres, key=lambda c: min(costs[rid][c] for rid in robots))[:MAX_CENTRES]
    V = np.array([[costs[rid][c] for c in centres] for rid in robots])
    P = np.array([[1.0 if a == b else coverage(occupied, a, b, range_cells) for b in centres] for a in centres])
    options = [[t for t in range(len(centres)) if np.isfinite(V[i, t])] for i in range(len(robots))]
    best = None
    for combo in product(*options):
        score = sum(1.0 - sum(P[t, combo[k]] for k in range(len(combo)) if k != i) - V[i, t] ** 2
                    for i, t in enumerate(combo))
        if best is None or score > best[0]:
            best = (score, combo)
    out = {}
    for i, t in enumerate(best[1]):
        others = sum(P[t, best[1][k]] for k in range(len(robots)) if k != i)
        out[robots[i]] = Choice(tuple(int(v) for v in centres[t]), 1.0 - others, float(V[i, t]))
    return out
