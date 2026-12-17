"""Where the robot is, by what it sees: its latest clean returns laid over where the same walls were first seen.

Wheels and gyro only ever say how the robot moved, so their errors add up: over five minutes the heading of the
runs of 2026-12-14 and 15 went 6 to 27 degrees off by the IMU alone. A wall seen before says where the robot is
now, heading included. `Matcher` keeps the walls as they were first seen (`known`, 1 cm cells), and twice a second
slides and turns the returns of the last SEEN_MS over them. What comes back is a measurement with its own doubt:
along a bare wall the slide is left open, and the doubt says so, and so it does not pull the pose along it.

Only returns on a wall known to both sides of them are matched (`_held`). What is seen for the first time lies on nothing
known, so every match would rather pull the pose back to where the wall is: a robot turning on the spot toward new walls
then ends its first turn several degrees short, and one driving down a corridor falls behind.

A cell goes into `known` OLD_MS after it was seen, and only where nothing known is within NOVEL_M: a wall stays
where it was first put, and a later, worse pose does not smear it. Two kinds of return are not walls to go by:
what lies where `ignore` says, and what appeared a short while ago where the map had been free (`add`'s `fixed`). A
known cell whose wall has gone is forgotten (`forget`).
"""
from __future__ import annotations

from collections import deque
import math

import numpy as np
from scipy import ndimage

CELL_M = 0.01
SEEN_MS = 2500          # the returns matched are those of the last this long...
OLD_MS = 3000           # ...against cells first seen longer ago than this
NEAR_M = 1.0            # only returns this near the sensor: farther off the range is too noisy
SIGMA_M = 0.015         # a return this far from any known cell counts for little
NOVEL_M = 0.01
POINTS, MOST = 120, 260 # fewer returns than this are not matched, and at most this many are
SLIDE_M, SLIDE_STEP_M = 0.03, 0.0075        # tried this far each way, this finely
TURN_RAD, TURN_STEP_RAD = math.radians(5.0), math.radians(0.75)
FIT = 0.35              # the returns must fit at least this well somewhere (1: every one on a known cell)
SHARP = 25.0            # how much surer a better fit is: one unit of log-likelihood for 1 / this in the fit, per 100 returns
REACH_M = 0.08          # a return farther than this from every known cell is of something not seen before: it has no say
ALONG_M, LOPSIDED = 0.08, 0.4       # ...nor has one where the known wall ends: the known cells this far round it lie to one side by this share
FLOOR = np.diag([0.002 ** 2, 0.002 ** 2, math.radians(0.25) ** 2])     # no match is surer than this


class Matcher:
    def __init__(self, size_m: float):
        self.n, self.origin = int(round(size_m / CELL_M)), -size_m / 2
        self.known = np.zeros((self.n, self.n), bool)
        self.waiting = deque()      # (uptime ms, (K, 2) returns) on their way into `known`
        self.seen = deque()         # ...and those of the last SEEN_MS
        self.ignore = None          # (n, n) bool: cells whose returns say nothing of where the robot is

    def add(self, ms: float, points: np.ndarray, fixed: np.ndarray | None = None):
        """One frame's clean returns, in the map. `fixed` (K,) bool: those that may go into `known` (None: all)."""
        fixed = np.ones(len(points), bool) if fixed is None else fixed
        if self.ignore is not None and len(points):
            at, ok = self._cells(points)
            ok[ok] &= ~self.ignore[at[ok, 1], at[ok, 0]]
            points, fixed = points[ok], fixed[ok]
        if len(points):
            self.seen.append((ms, points))
        if fixed.any():
            self.waiting.append((ms, points[fixed]))

    def _cells(self, points):
        at = np.floor((points - self.origin) / CELL_M).astype(int)
        return at, ((at >= 0) & (at < self.n)).all(axis=1)

    def _settle(self, now: float):
        """The returns that have waited long enough go into `known`, where nothing known is near."""
        fresh = []
        while self.waiting and now - self.waiting[0][0] > OLD_MS:
            fresh.append(self.waiting.popleft()[1])
        if not fresh:
            return
        at, ok = self._cells(np.vstack(fresh))
        at = np.unique(at[ok], axis=0)
        if not len(at):
            return
        if self.known.any():
            r = int(round(NOVEL_M / CELL_M))
            lo, hi = np.maximum(0, at.min(axis=0) - r - 1), at.max(axis=0) + r + 2
            near = ndimage.binary_dilation(self.known[lo[1]:hi[1], lo[0]:hi[0]], iterations=r)
            at = at[~near[at[:, 1] - lo[1], at[:, 0] - lo[0]]]
        self.known[at[:, 1], at[:, 0]] = True

    def forget(self, points: np.ndarray, within_m: float = 0.01):
        """What stood at `points` (K, 2) has gone: the known cells within `within_m` of them, each way, are forgotten."""
        if not len(points):
            return
        r = int(round(within_m / CELL_M))
        at, ok = self._cells(points)
        at = at[ok]
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                self.known[np.clip(at[:, 1] + dy, 0, self.n - 1), np.clip(at[:, 0] + dx, 0, self.n - 1)] = False

    def drop(self):
        """Forget the returns waiting and to be matched: they are not where they were thought to be."""
        self.seen.clear()
        self.waiting.clear()

    def moved(self, about, move):
        """The pose was corrected by `move` (x, y, turn) about `about`: so are the returns seen from it."""
        c, s = math.cos(move[2]), math.sin(move[2])
        turn = np.array([[c, s], [-s, c]])
        for queue in (self.seen, self.waiting):
            for i, (ms, points) in enumerate(queue):
                queue[i] = ms, (points - about) @ turn + about + move[:2]

    def _held(self, points: np.ndarray) -> np.ndarray:
        """(K,) bool: the returns that lie on a wall known to both sides of them. The rest fit better the farther the pose is
        pulled back to where the wall is known, whatever the truth: a robot turning on the spot would lag its own turn."""
        r, out = int(round(ALONG_M / CELL_M)), np.zeros(len(points), bool)
        at, ok = self._cells(points)
        if not ok.any():
            return out
        lo, hi = np.maximum(0, at[ok].min(axis=0) - 2 * r), np.minimum(self.n, at[ok].max(axis=0) + 2 * r + 1)
        known = self.known[lo[1]:hi[1], lo[0]:hi[0]]
        if not known.any():
            return out
        away, foot = ndimage.distance_transform_edt(~known, return_indices=True)
        mass, (y, x) = known.astype(np.float32), np.indices(known.shape, np.float32)
        round_it = lambda v: ndimage.uniform_filter(v, 2 * r + 1, mode="constant")      # noqa: E731
        many = np.maximum(round_it(mass), 1e-9)
        ix, iy = (at[ok] - lo).T
        fy, fx = foot[0][iy, ix], foot[1][iy, ix]
        aside = np.hypot(round_it(mass * x)[fy, fx] / many[fy, fx] - fx, round_it(mass * y)[fy, fx] / many[fy, fx] - fy)
        out[ok] = (away[iy, ix] * CELL_M <= REACH_M) & (aside <= LOPSIDED * r)
        return out

    def match(self, now: float, pose, ahead_m: float = 0.0, turn: bool = True):
        """(move (x, y, turn), its covariance, the fit) that lays the returns of the last SEEN_MS best on what is
        known, turned about the robot; None when there is too little of either, or nothing fits. `ahead_m`: look
        this much farther along the way the robot faces (after a tilt, its wheels may have carried it on)."""
        self._settle(now)
        while self.seen and now - self.seen[0][0] > SEEN_MS:
            self.seen.popleft()
        if not self.seen:
            return None
        points = np.vstack([p for _, p in self.seen])
        if not ahead_m:
            points = points[self._held(points)]
        if len(points) < POINTS:
            return None
        points = points[np.linspace(0, len(points) - 1, min(len(points), MOST)).astype(int)]
        about = np.asarray(pose[:2], float)
        rel = points - about
        margin = SLIDE_M + ahead_m + 4 * SIGMA_M + float(np.hypot(*rel.T).max()) * TURN_RAD
        lo = np.maximum(0, np.floor((points.min(axis=0) - margin - self.origin) / CELL_M).astype(int))
        hi = np.minimum(self.n, np.ceil((points.max(axis=0) + margin - self.origin) / CELL_M).astype(int))
        known = self.known[lo[1]:hi[1], lo[0]:hi[0]]
        if known.sum() < POINTS // 3:
            return None
        field = np.exp(-(ndimage.distance_transform_edt(~known) * CELL_M / SIGMA_M) ** 2 / 2).astype(np.float32)
        field = np.pad(field, 1)                    # a return outside lands on the rim, and fits nothing
        turns = np.arange(-round(TURN_RAD / TURN_STEP_RAD), round(TURN_RAD / TURN_STEP_RAD) + 1) * TURN_STEP_RAD if turn else np.zeros(1)
        slides = np.arange(-round(SLIDE_M / SLIDE_STEP_M), round(SLIDE_M / SLIDE_STEP_M) + 1) * SLIDE_STEP_M
        if ahead_m:
            c, s = math.cos(pose[2]), math.sin(pose[2])
            along = np.arange(slides[0], ahead_m + SLIDE_M, SLIDE_STEP_M)
            a, b = (v.ravel() for v in np.meshgrid(along, slides, indexing="ij"))
            dx, dy = c * a - s * b, s * a + c * b
        else:
            dx, dy = (v.ravel() for v in np.meshgrid(slides, slides, indexing="ij"))
        h, w = field.shape
        flat, fits = field.ravel(), np.empty((len(turns), len(dx)), np.float32)
        base = about - self.origin - lo * CELL_M + CELL_M       # the rim is one cell
        for k, t in enumerate(turns):
            c, s = math.cos(t), math.sin(t)
            x, y = c * rel[:, 0] - s * rel[:, 1] + base[0], s * rel[:, 0] + c * rel[:, 1] + base[1]
            ix = np.clip(((x[None] + dx[:, None]) / CELL_M).astype(np.int32), 0, w - 1)
            iy = np.clip(((y[None] + dy[:, None]) / CELL_M).astype(np.int32), 0, h - 1)
            fits[k] = flat[iy * w + ix].mean(axis=1)
        best = float(fits.max())
        if best < FIT:
            return None
        share = np.exp((fits - best) * SHARP * math.sqrt(len(points) / 100))
        share /= share.sum()
        each = np.stack([np.broadcast_to(dx, fits.shape), np.broadcast_to(dy, fits.shape), np.broadcast_to(turns[:, None], fits.shape)]).reshape(3, -1)
        move = each @ share.ravel()
        off = each - move[:, None]
        cov = (off * share.ravel()) @ off.T + FLOOR
        if not turn:
            move[2], cov[2, 2] = 0.0, 1e3
        return move, cov, best
