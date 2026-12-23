"""The vine's body from what its ToF returns are made of: which returns are vine and which are wall, and the line the vine lies along.

A VL53L5CX zone gives, with its range, how much light came back (`refl`: the reflectance of a surface that would return that
much from that range). On the runs of 2026-12-14 to 2026-12-17 that number tells the vine from the walls, return by return:

- A wall returns like a matt surface: `refl` falls with the cosine of how far from square on it is seen, and `refl` over that
  cosine (`rho`) is the same from every side: 190 to 215 in the middle for the white panels and the fibreboard, 150 at its
  10th percentile.
- The vine returns a fifth of that: `rho` 40 in the middle, 75 at its upper quartile. Its clear skin is hardly seen at all.
  What comes back comes from inside the tube, along its middle (the crumpled inner material, seen through the skin): the
  returns lie on the tube's centreline whether the sensor stands 10 cm from it or 30, and not on its near side.

So a return votes: vine-like under RHO_VINE, wall-like over RHO_WALL, and nothing between. Only a return whose zone has a
neighbour either side at about its own range votes (`flat`): at an edge, or seen more than about 55 degrees from square on,
a zone straddles two things and reads neither's reflectance. A cell is vine when it has VINE_VOTES vine-like votes and more
of them than wall-like ones, and vine cells count once they make a patch of VINE_CELLS: in a place with no vine (two runs of
ten minutes) only single cells came out so, at the black posts of the wall corners.

Since the returns lie along the tube's middle, the ridge of the vine-like votes is the vine's centreline (`centreline`): the
path through the patch between its two farthest ends that keeps to the cells with most votes, then each point moved to the
middle of the votes across it, and the ends carried on for as long as votes last. Where the vine ends is where the ridge
does. How wide the tube is the ranges do not say: the LEDs sit on its skin, and say which side that is and about how far.

`triangulate` places an LED from its bearings alone (leds.py `Stand`s), each stand's misfit capped so that a stand taken
while the pose was off, or on a reflection, is outvoted. No brightness, no chain: on 12_17_1641 the brightness of one LED
differed a hundredfold between stands at the same distance.

Nothing here knows the place, or where the vine is. The numbers are the sensor's and the vine's.
"""
from __future__ import annotations

import math

import numpy as np
from scipy import ndimage
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra

RHO_VINE, RHO_WALL = 80.0, 120.0    # refl over how square on: under, vine-like; over, wall-like
SQUARE_LEAST = 0.3                  # `rho` is not carried past this: a surface is not seen at a flatter angle with neighbours to tell by
STEP = 0.15                         # a neighbouring zone this much nearer or farther (share of the nearer range) is another thing
TOP_M = 0.16                        # returns higher than this do not vote: over the vine's inner material
NEAR_M = 0.8                        # ...nor farther than this: the reflectance of a far, faint return is not to be trusted
VINE_VOTES, VINE_CELLS = 8, 12      # a cell is vine with this many vine-like votes (and more than wall-like); a patch counts from this many cells
JOIN_M = 0.10                       # patches this near the largest are the same vine
STEP_M = 0.02                       # the centreline's points are this far apart
HALF_M = 0.07                       # votes within this of the line, across it, are its own
SMOOTH_M = 0.10
END_CUT_M = 0.06                    # the path's ends start in a corner of the patch: this much is cut, and the line carried on
SIGMA_AZ, SIGMA_SPOT_M, MISFIT_CAP = math.radians(4.0), 0.01, 2.5      # a stand's bearing is good to this; a misfit counts up to this many sigma


# ---- a return's material ----
def flat(xy: np.ndarray, obstacle: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """For frames of 8 x 8 zones, `xy` (N, 64, 2) each zone's return in the sensor's plan (from the sensor, metres; any for a zone
    with none) and `obstacle` (N, 64) which are returns from things: (how square on each is seen, (N, 64): 1 square on, nan
    where no neighbour tells; whether a neighbour across is missing or STEP nearer or farther, (N, 64)). Zone row*8+col, the
    row running across (pointcloud.py)."""
    g = np.where(obstacle[..., None], xy, np.nan).reshape(-1, 8, 8, 2)
    before, after = np.full_like(g, np.nan), np.full_like(g, np.nan)
    before[:, 1:], after[:, :-1] = g[:, :-1], g[:, 1:]
    reach, rb, ra = (np.hypot(a[..., 0], a[..., 1]) for a in (g, before, after))
    with np.errstate(invalid="ignore", divide="ignore"):
        b_ok = np.isfinite(rb) & ~(np.abs(rb - reach) / np.minimum(rb, reach) >= STEP)
        a_ok = np.isfinite(ra) & ~(np.abs(ra - reach) / np.minimum(ra, reach) >= STEP)
        along = np.where(a_ok[..., None], after, g) - np.where(b_ok[..., None], before, g)
        square = np.abs(along[..., 0] * g[..., 1] - along[..., 1] * g[..., 0]) / (np.hypot(along[..., 0], along[..., 1]) * reach)
    square[~(a_ok | b_ok)] = np.nan
    inner_b, inner_a = np.ones((8, 8), bool), np.ones((8, 8), bool)
    inner_b[0], inner_a[-1] = False, False
    step = (inner_b[None] & ~b_ok) | (inner_a[None] & ~a_ok)
    return square.reshape(-1, 64), step.reshape(-1, 64)


def votes(refl: np.ndarray, square: np.ndarray, step: np.ndarray, obstacle: np.ndarray, z: np.ndarray, reach: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(vine-like, wall-like), bool like `refl`: what each return votes for. `square` and `step` from `flat`; `z` its height and
    `reach` its range, metres."""
    with np.errstate(invalid="ignore"):
        counts = obstacle & ~step & np.isfinite(square) & (z < TOP_M) & (reach < NEAR_M)
        rho = refl / np.maximum(square, SQUARE_LEAST)
        return counts & (rho < RHO_VINE), counts & (rho >= RHO_WALL)


# ---- the vine on a grid of votes ----
def vine_mask(vine: np.ndarray, wall: np.ndarray, cell_m: float) -> tuple[np.ndarray, np.ndarray]:
    """(the cells of the vine, every cell that is vine-like), from the votes on each cell: the largest patch of vine-like cells
    and the patches of size within JOIN_M of it; nothing if no patch has VINE_CELLS."""
    cand = (vine >= VINE_VOTES) & (vine > wall)
    lab, n = ndimage.label(cand, structure=np.ones((3, 3)))
    keep = np.zeros_like(cand)
    if not n:
        return keep, cand
    sizes = np.bincount(lab.ravel(), minlength=n + 1)
    big = [k for k in range(1, n + 1) if sizes[k] >= VINE_CELLS]
    if not big:
        return keep, cand
    keep = lab == max(big, key=lambda k: sizes[k])
    reach = int(round(JOIN_M / cell_m))
    for _ in big:
        near = ndimage.binary_dilation(keep, iterations=reach)
        more = [k for k in big if not (keep & (lab == k)).any() and (near & (lab == k)).any()]
        if not more:
            break
        for k in more:
            keep |= lab == k
    return keep, cand


def _path(mask: np.ndarray, weight: np.ndarray) -> np.ndarray:
    """(K, 2) rows and columns of the path through `mask` between its two farthest ends that keeps to the heaviest cells."""
    grown = ndimage.binary_closing(np.pad(mask, 6), structure=np.ones((3, 3)), iterations=5)[6:-6, 6:-6] | mask      # over gaps of a few cells
    iy, ix = np.nonzero(grown)
    index = -np.ones(mask.shape, int)
    index[iy, ix] = np.arange(len(iy))
    cost = 1.0 / (0.02 * weight.max() + weight[iy, ix])
    rows, cols, vals = [], [], []
    for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
        jy, jx = iy + dy, ix + dx
        ok = (jy >= 0) & (jy < mask.shape[0]) & (jx >= 0) & (jx < mask.shape[1])
        j = np.where(ok, index[np.clip(jy, 0, mask.shape[0] - 1), np.clip(jx, 0, mask.shape[1] - 1)], -1)
        ok &= j >= 0
        a, b = np.flatnonzero(ok), j[ok]
        rows += [a, b]
        cols += [b, a]
        vals += [math.hypot(dy, dx) * (cost[a] + cost[b]) / 2] * 2
    graph = coo_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(len(iy), len(iy))).tocsr()
    hops = graph.copy()
    hops.data[:] = 1.0
    inside = mask[iy, ix]

    def farthest(start: int) -> int:
        d = dijkstra(hops, indices=start)
        d[~np.isfinite(d) | ~inside] = -1
        return int(np.argmax(d))

    one = farthest(int(np.flatnonzero(inside)[0]))
    other = farthest(one)
    _, before = dijkstra(graph, indices=one, return_predecessors=True)
    path = [other]
    while path[-1] != one and before[path[-1]] >= 0:
        path.append(int(before[path[-1]]))
    path = np.array(path[::-1])
    return np.column_stack([iy[path], ix[path]])


def resample(p: np.ndarray, step: float = STEP_M) -> np.ndarray:
    s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])
    if s[-1] < step:
        return p[:1]
    u = np.arange(0, s[-1] + 1e-9, step)
    return np.column_stack([np.interp(u, s, p[:, 0]), np.interp(u, s, p[:, 1])])


def smooth(p: np.ndarray, window_m: float = SMOOTH_M) -> np.ndarray:
    """A line of points STEP_M apart, each put on the parabola through its neighbours within `window_m`."""
    half, out = max(2, int(round(window_m / STEP_M))), p.copy()
    for i in range(len(p)):
        a, b = max(0, i - half), min(len(p), i + half + 1)
        t = np.arange(a, b) - i
        w = 1.0 - (np.abs(t) / (half + 1)) ** 2
        for k in range(2):
            out[i, k] = np.polyval(np.polyfit(t, p[a:b, k], 1 if b - a < 7 else 2, w=w), 0)
    return out


def directions(p: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(along, to the left of) a line at each of its points, unit, (K, 2) each."""
    d = np.gradient(p, axis=0)
    d /= np.maximum(np.linalg.norm(d, axis=1), 1e-9)[:, None]
    return d, np.column_stack([-d[:, 1], d[:, 0]])


def _across(q: np.ndarray, w: np.ndarray, at: np.ndarray, along: np.ndarray, left: np.ndarray, reach: float) -> tuple[float, float]:
    """(the votes `w` at places `q` within HALF_M across `at` and `reach` along, where their middle lies across)."""
    rel = q - at
    near = (np.abs(rel @ along) <= reach + 1e-9) & (np.abs(rel @ left) <= HALF_M)
    total = float(w[near].sum())
    return total, float(np.average((rel @ left)[near], weights=w[near])) if total > 0 else 0.0


def along_line(p: np.ndarray, q: np.ndarray, w: np.ndarray) -> np.ndarray:
    """(K,) the votes `w` at places `q` that fall on each point of the line."""
    along, left = directions(p)
    return np.array([_across(q, w, p[i], along[i], left[i], STEP_M / 2)[0] for i in range(len(p))])


def centreline(vine: np.ndarray, wall: np.ndarray, x0: float, y0: float, cell_m: float, mask: np.ndarray | None = None) -> np.ndarray | None:
    """(K, 2) the vine's centreline, points STEP_M apart, in the frame of the grid (cell [row, column] is at x0 + column *
    cell_m, y0 + row * cell_m); None where no vine is found. `vine`, `wall`: the votes on each cell."""
    if mask is None:
        mask, _ = vine_mask(vine, wall, cell_m)
    if mask.sum() < VINE_CELLS:
        return None
    place = lambda iy, ix: np.column_stack([x0 + (ix + 0.5) * cell_m, y0 + (iy + 0.5) * cell_m])      # noqa: E731
    raw = np.where(vine > wall, vine, 0.0)
    weight = ndimage.gaussian_filter(raw, 1.0)
    cells = _path(mask, weight)
    p = resample(place(cells[:, 0], cells[:, 1]))
    if len(p) < 4:
        return None
    iy, ix = np.nonzero(mask | (weight > 0.05 * weight.max()))
    q, w = place(iy, ix), weight[iy, ix]
    for _ in range(3):
        p = smooth(p)
        along, left = directions(p)
        p = resample(np.array([p[i] + left[i] * _across(q, w, p[i], along[i], left[i], 1.5 * STEP_M)[1] for i in range(len(p))]))
        if len(p) < 4:
            return None
    p = smooth(p)
    cut = int(round(END_CUT_M / STEP_M))
    if len(p) > 2 * cut + 6:
        p = p[cut:-cut]
    iy, ix = np.nonzero(raw > 0)
    q, w = place(iy, ix), raw[iy, ix]
    on = along_line(p, q, w)
    least = max(VINE_VOTES, 0.05 * float(np.median(on[on > 0])) if (on > 0).any() else VINE_VOTES)
    for end in (0, -1):                 # each end carried on along its own direction for as long as there are votes across it
        for _ in range(int(0.6 / STEP_M)):
            tail = p[:6] if end == 0 else p[-6:]
            way = (tail[0] - tail[-1]) if end == 0 else (tail[-1] - tail[0])
            way /= max(float(np.linalg.norm(way)), 1e-9)
            left = np.array([-way[1], way[0]])
            at = (p[0] if end == 0 else p[-1]) + way * STEP_M
            total, off = _across(q, w, at, way, left, STEP_M / 2)
            if total < least:
                break
            at = at + left * float(np.clip(off, -0.01, 0.01))
            p = np.vstack([at, p]) if end == 0 else np.vstack([p, at])
    return p


def on_line(p: np.ndarray, xy: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Places (N, 2) against a line (K, 2): (how far along it, from its first point; how far to its left), metres."""
    s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])
    along, left = directions(p)
    xy = np.atleast_2d(xy)
    i = np.hypot(xy[:, None, 0] - p[None, :, 0], xy[:, None, 1] - p[None, :, 1]).argmin(axis=1)
    rel = xy - p[i]
    return s[i] + (rel * along[i]).sum(axis=1), (rel * left[i]).sum(axis=1)


# ---- an LED from its bearings ----
def triangulate(eyes: np.ndarray, az: np.ndarray, reach_m: float = 0.6) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """An LED's place from where it was seen from (`eyes` (N, 2)) and along which bearings (`az` (N,), radians, in the map):
    (xy, its covariance, which stands agree with it). The place whose bearings fit best, each stand's misfit counted up to
    MISFIT_CAP sigma and no farther, looked for within `reach_m` of the middle of the eyes."""
    eyes, az = np.asarray(eyes, float), np.asarray(az, float)

    def misfit(x, y):
        out = []
        for (ex, ey), a in zip(eyes, az):
            off = np.abs((np.arctan2(y - ey, x - ex) - a + np.pi) % (2 * np.pi) - np.pi)
            out.append(off / np.hypot(SIGMA_AZ, SIGMA_SPOT_M / np.maximum(np.hypot(x - ex, y - ey), 0.03)))
        return np.array(out)

    best = eyes.mean(axis=0)
    for step, half in ((0.02, reach_m), (0.004, 0.04)):
        x, y = np.meshgrid(np.arange(best[0] - half, best[0] + half + 1e-9, step), np.arange(best[1] - half, best[1] + half + 1e-9, step))
        cost = np.minimum(misfit(x, y) ** 2, MISFIT_CAP ** 2).sum(axis=0)
        i = np.unravel_index(np.argmin(cost), cost.shape)
        best = np.array([x[i], y[i]])
    agree = misfit(best[0], best[1]) < MISFIT_CAP
    far = np.hypot(*(best - eyes).T)
    info = np.zeros((2, 2))
    for a, d in zip(az[agree], far[agree]):         # each bearing holds the place across its line of sight
        n = np.array([-math.sin(a), math.cos(a)])
        info += np.outer(n, n) / (max(float(d), 0.03) * SIGMA_AZ) ** 2
    cov = np.linalg.inv(info + np.eye(2) * 1e-6) if agree.sum() >= 2 else np.eye(2)
    return best, cov, agree
