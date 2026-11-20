"""Where one robot's map lies in the team's: a belief about it, not a number typed in.

A robot is put down by hand, so where it started is known only roughly. Its map is its own:
right in itself, placed in the frame the team shares by that rough start. This finds how the
map must be moved (shift and turn) to lie where the others' maps say it does, and how sure that is.

What is compared, per robot (rrv2/sensing/mapper.py `evidence`):
- marks: its clean returns (x, y, the direction it looked along), one per centimetre cell and
  eighth of a turn;
- free: the cells its map holds free.

A mark agrees with another robot's map where that robot has a mark close by SEEN FROM THE SAME
SIDE (within an eighth of a turn or the one beside it). The two faces of a wall are two surfaces,
however thin the wall: in run 11_19_1924 each robot drew the thin walls 2 to 3.5 cm beyond where
they stand, so faces seen from opposite sides lie 4 to 7 cm through each other, and letting them
attract turned one map 9 degrees to lay them together. A mark deep inside what the other robot
holds free (DEEP_M from anything it has seen) speaks against the move. Ground the other robot
has not seen says nothing.

Every shift and turn in a window round the placed start is scored (Olson, "Real-time correlative
scan matching", ICRA 2009), both ways: this robot's marks in the others' map and theirs in its.
The score, as a log-likelihood, times the belief about the placing gives the belief about the
move: its mean and covariance. It is taken as sure only when enough marks agree, it is narrow in
every direction (walls seen in two directions), and no other place in the window fits nearly as
well: a maze of equal cells fits itself one cell over (Carpin 2008 ranks merges the same way, by
agreement against disagreement). Until then the placed start stands.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
from scipy import ndimage

CELL_M = 0.01           # marks are compared on a grid this fine
SIDES = 8               # directions a mark can be seen from
SIGMA_M = 0.02          # a mark this far from the other's counts for little
DEEP_M = 0.08           # free space this far from every mark: a mark there speaks against the move. More than the
                        # 7 cm two faces of one thin wall lay through each other in run 11_19_1924
TEMPERATURE = 20.0      # agreeing marks that make one unit of log-likelihood: neighbouring marks say the same thing
MOST = 600              # marks of each robot that are scored
STEPS = 10              # the window is searched in this many steps each way...
FINE = (0.005, math.radians(0.5))       # ...and then round the best place this finely
MIN_AGREE = 120.0       # sure: at least this much agreeing weight...
SURE = (0.02, math.radians(3.0))        # ...the move known this well (one standard deviation)...
RIVAL = 0.85            # ...and no other peak in the window, RIVAL_STEPS search steps or more away, fitting this well compared with it
RIVAL_STEPS = 3


def sides(view: np.ndarray) -> np.ndarray:
    return np.floor((view % (2 * math.pi)) / (2 * math.pi / SIDES)).astype(int) % SIDES


def thin(marks: np.ndarray) -> np.ndarray:
    """One mark (x, y, view) per CELL_M cell and side."""
    if not len(marks):
        return marks.reshape(0, 3)
    key = np.column_stack([np.floor(marks[:, :2] / CELL_M).astype(int), sides(marks[:, 2])])
    return marks[np.unique(key, axis=0, return_index=True)[1]]


def moved(T, marks: np.ndarray) -> np.ndarray:
    """Marks (or points: (N, 2)) after the move T = (x, y, turn): turned about the origin, then shifted."""
    c, s = math.cos(T[2]), math.sin(T[2])
    out = np.array(marks, float)
    out[:, 0], out[:, 1] = c * marks[:, 0] - s * marks[:, 1] + T[0], s * marks[:, 0] + c * marks[:, 1] + T[1]
    if out.shape[1] > 2:
        out[:, 2] = marks[:, 2] + T[2]
    return out


def then(A, B):
    """The move B followed by the move A."""
    c, s = math.cos(A[2]), math.sin(A[2])
    return (c * B[0] - s * B[1] + A[0], s * B[0] + c * B[1] + A[1], A[2] + B[2])


def undo(T):
    c, s = math.cos(T[2]), math.sin(T[2])
    return (-(c * T[0] + s * T[1]), s * T[0] - c * T[1], -T[2])


class Field:
    """A map made ready to have another robot's marks scored against it."""

    def __init__(self, marks: np.ndarray, free: np.ndarray, reach_m: float):
        """`reach_m`: how far outside the marks a moved mark may fall and still be looked up."""
        both = np.vstack([marks[:, :2], free]) if len(free) else marks[:, :2]
        self.lo = both.min(axis=0) - reach_m
        self.shape = tuple(np.ceil((both.max(axis=0) + reach_m - self.lo) / CELL_M).astype(int)[::-1] + 1)
        ij, side = np.floor((marks[:, :2] - self.lo) / CELL_M).astype(int), sides(marks[:, 2])
        self.far = np.full((SIDES,) + self.shape, np.inf, np.float32)      # metres to the nearest mark seen from each side
        seen = np.zeros(self.shape, bool)
        seen[ij[:, 1], ij[:, 0]] = True
        for k in range(SIDES):
            m = np.isin(side, ((k - 1) % SIDES, k, (k + 1) % SIDES))
            if m.any():
                there = np.ones(self.shape, bool)
                there[ij[m, 1], ij[m, 0]] = False
                self.far[k] = ndimage.distance_transform_edt(there) * CELL_M
        deep = np.zeros(self.shape, bool)
        if len(free):
            fj = np.floor((free - self.lo) / CELL_M).astype(int)
            deep[fj[:, 1], fj[:, 0]] = True
            deep = ndimage.binary_dilation(deep, np.ones((3, 3), bool))     # the map's 2 cm cells on this grid
            deep &= ndimage.distance_transform_edt(~seen) * CELL_M > DEEP_M
        self.deep = deep

    def score(self, xy: np.ndarray, side: np.ndarray, sigma_m: float):
        """For marks at `xy` (..., 2) seen from `side` (...): (how well each agrees, 0 to 1; whether it speaks against)."""
        ij = np.floor((xy - self.lo) / CELL_M).astype(int)
        inside = (ij[..., 0] >= 0) & (ij[..., 0] < self.shape[1]) & (ij[..., 1] >= 0) & (ij[..., 1] < self.shape[0])
        ix, iy = np.clip(ij[..., 0], 0, self.shape[1] - 1), np.clip(ij[..., 1], 0, self.shape[0] - 1)
        return np.exp(-(self.far[side, iy, ix] / sigma_m) ** 2 / 2) * inside, self.deep[iy, ix] & inside


@dataclass(frozen=True)
class Fit:
    move: tuple             # (x, y, turn): the robot's map, moved so, lies in the others'
    sigma: tuple            # one standard deviation of each (metres, metres, radians)...
    cov: np.ndarray         # ...and the whole covariance
    agree: float            # agreeing weight at the best place: about the number of centimetre cells both have marked
    against: float          # marks there that lie deep in what the other holds free
    rival: float            # the best fit elsewhere in the window as a share of it
    sure: bool


def _scores(fa, a, fb, b, base, shifts, sigma_m):
    """Score of 'B's map moved by `base`, then shifted by each of `shifts` (S, 2)': (agree (S,), against (S,))."""
    qb = moved(base, b)
    g1, c1 = fa.score(qb[None, :, :2] + shifts[:, None], np.broadcast_to(sides(qb[:, 2]), (len(shifts), len(qb))), sigma_m)
    c, s = math.cos(base[2]), math.sin(base[2])
    d = a[None, :, :2] - np.array(base[:2]) - shifts[:, None]             # A's marks in B's map: the move undone
    qa = np.stack([c * d[..., 0] + s * d[..., 1], -s * d[..., 0] + c * d[..., 1]], axis=-1)
    g2, c2 = fb.score(qa, np.broadcast_to(sides(a[:, 2] - base[2]), qa.shape[:2]), sigma_m)
    return g1.sum(axis=1) + g2.sum(axis=1), (c1.sum(axis=1) + c2.sum(axis=1)).astype(float)


def _volume(fa, a, fb, b, centre, pivot, half, step, sigma_m):
    """Every shift and turn within `half` = (metres, radians) of the move `centre`, the turn about `pivot` (in B's map)."""
    n, nt = max(1, round(half[0] / step[0])), max(1, round(half[1] / step[1]))
    d = np.arange(-n, n + 1) * step[0]
    DX, DY = (v.reshape(-1) for v in np.meshgrid(d, d, indexing="ij"))
    shifts = np.stack([DX, DY], axis=1)
    moves, agree, against = [], [], []
    for th in np.arange(-nt, nt + 1) * step[1]:
        c, s = math.cos(th), math.sin(th)
        base = then(centre, (pivot[0] - c * pivot[0] + s * pivot[1], pivot[1] - s * pivot[0] - c * pivot[1], th))
        g, bad = _scores(fa, a, fb, b, base, shifts, sigma_m)
        moves.append(np.column_stack([base[0] + DX, base[1] + DY, np.full(len(DX), base[2])]))
        agree.append(g), against.append(bad)
    return np.vstack(moves), np.concatenate(agree), np.concatenate(against)


def estimate(ours, theirs, sigma=(0.10, math.radians(10.0)), placed=(0.0, 0.0, 0.0)) -> Fit | None:
    """The move of `theirs` = (marks, free) that lays it in `ours`, both in the frame the team shares as
    placed. `sigma`: how well a robot is put down by hand, metres and radians (one standard deviation);
    three of them each way are searched round `placed`. None when either has too little to compare."""
    a, b = thin(ours[0]), thin(theirs[0])
    if len(a) < MIN_AGREE or len(b) < MIN_AGREE:
        return None
    rng = np.random.default_rng(0)
    a, b = (m[np.sort(rng.choice(len(m), MOST, replace=False))] if len(m) > MOST else m for m in (a, b))
    half = (3 * sigma[0], 3 * sigma[1])
    reach = half[0] + float(np.abs(b[:, :2] - b[:, :2].mean(axis=0)).max()) * half[1] + 0.1
    fa, fb = Field(thin(ours[0]), ours[1], reach), Field(thin(theirs[0]), theirs[1], reach)
    pivot = b[:, :2].mean(axis=0)
    step = (max(FINE[0], half[0] / STEPS), max(FINE[1], half[1] / STEPS))
    moves, agree, against = _volume(fa, a, fb, b, placed, pivot, half, step, max(SIGMA_M, step[0]))
    score = agree - against
    best = int(np.argmax(score))
    n = int(round(math.sqrt(len(score) / len(np.unique(moves[:, 2])))))
    volume = score.reshape(-1, n, n)                # turn, shift in x, shift in y
    peak = (volume == ndimage.maximum_filter(volume, size=3, mode="nearest")).reshape(-1)
    k, i, j = np.unravel_index(np.arange(len(score)), volume.shape)
    kb, ib, jb = np.unravel_index(best, volume.shape)
    away = peak & (np.maximum(np.abs(k - kb), np.maximum(np.abs(i - ib), np.abs(j - jb))) >= RIVAL_STEPS)
    rival = float(max(0.0, score[away].max()) / max(score[best], 1e-9)) if away.any() else 0.0
    # ...and round the best place finely
    moves, agree, against = _volume(fa, a, fb, b, tuple(moves[best]), pivot, (1.5 * step[0], 1.5 * step[1]), FINE, SIGMA_M)
    logp = (agree - against) / TEMPERATURE
    prior = np.array(placed)        # the belief about the placing, in the same terms: shift of the pivot and turn
    at = moved_pivot(moves, pivot) - moved(tuple(prior), pivot[None])[0]
    logp = logp - 0.5 * ((at / sigma[0]) ** 2).sum(axis=1) - 0.5 * ((moves[:, 2] - prior[2]) / sigma[1]) ** 2
    p = np.exp(logp - logp.max())
    p /= p.sum()
    state = np.column_stack([moved_pivot(moves, pivot), moves[:, 2]])      # where the pivot lands, and the turn
    mean = (state * p[:, None]).sum(axis=0)
    d = state - mean
    cov = np.einsum("n,ni,nj->ij", p, d, d) + np.diag([(FINE[0] / 2) ** 2, (FINE[0] / 2) ** 2, (FINE[1] / 2) ** 2])
    c, s = math.cos(mean[2]), math.sin(mean[2])
    move = (float(mean[0] - (c * pivot[0] - s * pivot[1])), float(mean[1] - (s * pivot[0] + c * pivot[1])), float(mean[2]))
    g, bad = _scores(fa, a, fb, b, move, np.zeros((1, 2)), SIGMA_M)
    sd = tuple(float(v) for v in np.sqrt(np.diag(cov)))
    sure = bool(g[0] >= MIN_AGREE and rival <= RIVAL and max(sd[:2]) <= SURE[0] and sd[2] <= SURE[1])
    return Fit(move, sd, cov, float(g[0]), float(bad[0]), rival, sure)


def moved_pivot(moves: np.ndarray, pivot) -> np.ndarray:
    """Where each of `moves` (M, 3) puts the point `pivot`."""
    c, s = np.cos(moves[:, 2]), np.sin(moves[:, 2])
    return np.stack([c * pivot[0] - s * pivot[1] + moves[:, 0], s * pivot[0] + c * pivot[1] + moves[:, 1]], axis=1)
