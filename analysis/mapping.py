"""Live 2-D occupancy mapping from the front ToF sensors, with scan matching.

A LiveMap is fed Clouds (analysis/cloud.py): each row is a ray from the sensor to a point in
the robot's body frame. The cells along the ray are free and, where the row has a weight, the
cell at its end holds an obstacle. Cells hold log-odds. The pose comes from the odometry
(encoder distance, gyro heading) interpolated at the frame's capture time.

Drift correction / loop closure: before a batch of frames is integrated, the
batch's hit points are matched against the map built so far. A small search
over (dx, dy, dtheta) around the odometry pose finds the offset at which the
points land on the most occupied cells; if that is clearly better than the
odometry pose the correction is folded into a running transform that maps
odometry coordinates into the map. Revisiting a mapped area therefore snaps
the pose back onto the existing walls, as long as the accumulated drift stays
inside the search window at every step. There is no pose graph: a loop that
drifted further than the window between visits is not closed.

Which frames go in: a sensor adds a frame only after the robot has moved or turned a little
since that sensor's last one (a keyframe), so a parked robot does not pile the same view up.
`look()` lets a robot that stands still on purpose add a few more. Every frame that goes in
is listed in `observations` with the pose it was placed at, and nothing else changes the map
except the disc cleared under the robot.
"""
from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
import math
import struct
import zlib

import numpy as np

CLEAR_L = -2.0          # cells under a robot: it is standing there, so they are free
DROP_L = 4.0            # cells where the floor drops away: never drive there


@dataclass
class MapConfig:
    cell_m: float = 0.02
    size_m: float = 6.0                # square map centred on the origin
    max_range_m: float = 1.2
    hit_logodds: float = 0.9
    free_logodds: float = 0.15
    match: bool = True                 # scan matching against the map
    match_window_m: float = 0.04       # +/- search in x and y
    match_window_deg: float = 4.0      # +/- search in heading
    match_max_turn_rate: float = 0.35  # rad/s: no matching while turning faster (interpolated poses smear the scan)
    match_min_points: int = 30
    match_min_gain: float = 0.03       # required mean-occupancy gain over the odometry pose
    match_min_score: float = 0.35      # the matched scan must land mostly on known structure
    match_min_curvature: float = 0.02  # per axis: score drop two cells / two degrees off the peak, else that axis is unobservable
    match_every_ms: int = 100
    match_gain_fraction: float = 0.5   # apply this share of each found correction (damping)
    match_accept_every_ms: int = 200   # at most one accepted correction per this interval
    reference_lag_ms: int = 1000       # match against the map as it was this long ago, not the newest points
    keyframe_m: float = 0.02           # integrate frames only after this much travel...
    keyframe_deg: float = 2.0          # ...or this much turn since the last integration
    look_frames: int = 3               # frames each sensor adds from one spot when the robot stops to look
    freeze: bool = False               # localisation only: match against the map but do not add to it
    keep_hits: bool = False            # remember every hit point (offline plots)


class LiveMap:
    def __init__(self, cfg: MapConfig | None = None, start=(0.0, 0.0, 0.0)):
        """`start` is the robot's pose (x, y, heading) in the map's frame when its odometry begins."""
        self.cfg = cfg or MapConfig()
        self.n = int(round(self.cfg.size_m / self.cfg.cell_m))
        self.origin = -self.cfg.size_m / 2
        self.grid = np.zeros((self.n, self.n), dtype=np.float32)
        self.touched = [self.n, self.n, -1, -1]          # min ix, min iy, max ix, max iy
        self.poses = deque(maxlen=600)                    # odometry (ms, x, y, heading)
        self.corr = tuple(start)                          # map = R(t_theta) * odom + (t_x, t_y)
        self.path = deque(maxlen=8000)                    # corrected (x, y)
        self.pose = tuple(start)                          # latest corrected pose
        self.pending = {}                                 # sensor -> (odometry pose, Cloud, rows to use)
        self.last_seq = {}                                # sensor -> seq of its newest frame: a repeat is dropped
        self.look_left = {}                               # sensor -> frames it may still add standing still
        self.observations = []                            # (sensor, seq, t_ms, x, y, heading) of every frame integrated
        self.last_match_ms = None
        self.last_accept_ms = None
        self.ref = None                                   # lagged blurred occupancy used for matching
        self.ref_ms = None
        self.last_key = None                              # corrected pose at the last integration
        self.keyframes = {}                               # sensor -> corrected pose of its last integrated frame
        self.frames = self.rays = self.matches = self.rejected = self.skipped = self.drops = 0
        self.last_gain = 0.0
        self.hits = [] if self.cfg.keep_hits else None

    # ---- poses ----
    def corrected(self, x: float, y: float, heading: float):
        tx, ty, th = self.corr
        c, s = math.cos(th), math.sin(th)
        return c * x - s * y + tx, s * x + c * y + ty, heading + th

    def add_pose(self, ms: int, x: float, y: float, heading: float):
        self.poses.append((float(ms), x, y, heading))
        self.pose = self.corrected(x, y, heading)
        self.path.append(self.pose[:2])

    def odom_at(self, ms: float):
        if not self.poses:
            return None
        if len(self.poses) == 1:
            return self.poses[0][1:]
        t = np.fromiter((p[0] for p in self.poses), float)
        x = np.fromiter((p[1] for p in self.poses), float)
        y = np.fromiter((p[2] for p in self.poses), float)
        h = np.unwrap(np.fromiter((p[3] for p in self.poses), float))
        ms = min(max(ms, t[0]), t[-1])
        return float(np.interp(ms, t, x)), float(np.interp(ms, t, y)), float(np.interp(ms, t, h))

    # ---- frames ----
    def add_cloud(self, cloud, keep=None):
        """`keep` is a boolean mask over the cloud's rows, for callers that drop some (points on another robot)."""
        odom = self.odom_at(cloud.t_ms)
        if odom is None or not len(cloud.hits_xy) or self.last_seq.get(cloud.sensor) == cloud.seq:
            return
        self.last_seq[cloud.sensor] = cloud.seq
        self.frames += 1
        self.pending[cloud.sensor] = (odom, cloud, slice(None) if keep is None else keep)
        if not self.cfg.match:
            self._integrate_pending()
        elif self.last_match_ms is None or cloud.t_ms - self.last_match_ms >= self.cfg.match_every_ms:
            self.last_match_ms = cloud.t_ms
            self._match_and_integrate(cloud.t_ms)

    def look(self):
        """The robot has stopped to look: let each sensor add `look_frames` more frames from where it
        stands. `looking()` counts down to 0 as they go in."""
        self.look_left = dict.fromkeys(self.last_seq, self.cfg.look_frames)

    def looking(self) -> int:
        return sum(self.look_left.values())

    def _remember_keyframes(self):
        for sensor, (odom, cloud, _) in self.pending.items():
            pose = self._apply(self.corr, *odom)
            self.keyframes[sensor] = pose
            self.observations.append((sensor, cloud.seq, cloud.t_ms, *pose))
            if self.look_left.get(sensor):
                self.look_left[sensor] -= 1
        self.last_key = self._apply(self.corr, *next(iter(self.pending.values()))[0])

    def _world_points(self, corr):
        """Body-frame points through each frame's pose: ray starts, ray ends and weights."""
        sx, sy, hx, hy, w = [], [], [], [], []
        for odom, cloud, keep in self.pending.values():
            x, y, h = self._apply(corr, *odom)
            c, s = math.cos(h), math.sin(h)
            points, origin = cloud.hits_xy[keep], cloud.origin_xy
            hx.append(x + c * points[:, 0] - s * points[:, 1])
            hy.append(y + s * points[:, 0] + c * points[:, 1])
            sx.append(np.full(len(points), x + c * origin[0] - s * origin[1]))
            sy.append(np.full(len(points), y + s * origin[0] + c * origin[1]))
            w.append(cloud.weights[keep])
        return (np.concatenate(v) for v in (sx, sy, hx, hy, w))

    def to_world(self, points: np.ndarray, pose=None) -> np.ndarray:
        """Body-frame (N, 2) points at `pose`, or at the robot's latest pose."""
        x, y, h = pose or self.pose
        c, s = math.cos(h), math.sin(h)
        return np.stack([x + c * points[:, 0] - s * points[:, 1], y + s * points[:, 0] + c * points[:, 1]], axis=1)

    @staticmethod
    def _apply(corr, x, y, heading):
        tx, ty, th = corr
        c, s = math.cos(th), math.sin(th)
        return c * x - s * y + tx, s * x + c * y + ty, heading + th

    def _match_and_integrate(self, ms: float):
        if not self.pending:
            return
        cfg = self.cfg
        sx, sy, hx, hy, w = self._world_points(self.corr)
        centre = self._apply(self.corr, *next(iter(self.pending.values()))[0])
        can_accept = self.last_accept_ms is None or ms - self.last_accept_ms >= cfg.match_accept_every_ms
        corrected = False
        steady = True
        if len(self.poses) >= 2:
            (t0, _, _, h0), (t1, _, _, h1) = self.poses[-2], self.poses[-1]
            dt = max(1e-3, (t1 - t0) / 1000)
            steady = abs(math.atan2(math.sin(h1 - h0), math.cos(h1 - h0))) / dt <= cfg.match_max_turn_rate
        if self.rays > 500 and len(hx) >= cfg.match_min_points and can_accept and steady:
            if self.ref is None or ms - self.ref_ms >= cfg.reference_lag_ms:
                self.ref, self.ref_ms = self._blurred_prob(), ms
            delta = self._search(hx, hy, w, centre[0], centre[1], self.ref)
            if delta:
                f = cfg.match_gain_fraction
                dx, dy, dth = delta[0] * f, delta[1] * f, delta[2] * f
                tx, ty, th = self.corr
                c, s = math.cos(dth), math.sin(dth)
                cx, cy = centre[0], centre[1]
                self.corr = (c * (tx - cx) - s * (ty - cy) + cx + dx, s * (tx - cx) + c * (ty - cy) + cy + dy, th + dth)
                self.matches += 1
                self.last_accept_ms = ms
                corrected = True
        if corrected or cfg.freeze:
            self.pending.clear()
            return   # let the pose settle before these points go into the map
        # Each sensor contributes once per pose region; repeated samples must not
        # dominate matching, while complementary fields of view remain usable.
        # A robot that stopped to look is the exception, for `look_frames` frames.
        skipped = []
        for sensor, (odom, _, _) in self.pending.items():
            previous = self.keyframes.get(sensor)
            pose = self._apply(self.corr, *odom)
            if previous is not None and not self.look_left.get(sensor):
                moved = math.hypot(pose[0] - previous[0], pose[1] - previous[1])
                turned = abs(math.atan2(math.sin(pose[2] - previous[2]), math.cos(pose[2] - previous[2])))
                if moved < cfg.keyframe_m and turned < math.radians(cfg.keyframe_deg):
                    skipped.append(sensor)
        if skipped:
            self.skipped += 1
            for sensor in skipped:
                del self.pending[sensor]
        self._integrate_pending()

    def _integrate_pending(self):
        """Put the pending frames into the map where the current correction places them."""
        if self.pending and not self.cfg.freeze:
            self._integrate(*self._world_points(self.corr))
            for odom, cloud, _ in self.pending.values():
                if len(cloud.drops_xy):
                    self.mark_drops(self.to_world(cloud.drops_xy, self._apply(self.corr, *odom)))
            self._remember_keyframes()
        self.pending.clear()

    def _blurred_prob(self):
        p = 1 / (1 + np.exp(-self.grid))
        for _ in range(1):
            pad = np.pad(p, 1, mode="edge")
            p = (pad[:-2, :-2] + pad[:-2, 1:-1] + pad[:-2, 2:] + pad[1:-1, :-2] + pad[1:-1, 1:-1] + pad[1:-1, 2:]
                 + pad[2:, :-2] + pad[2:, 1:-1] + pad[2:, 2:]) / 9
        return p

    def _search(self, hx, hy, w, cx, cy, prob=None):
        """Best (dx, dy, dtheta) about (cx, cy), or None.

        A correction is only kept along axes the scan constrains: the score must
        fall by `match_min_curvature` two cells (two degrees) either side of the
        peak on that axis. A scan of one straight wall therefore corrects the
        heading and the distance to the wall but never slides along it."""
        cfg = self.cfg
        if prob is None:
            prob = self._blurred_prob()
        n, cell, origin = self.n, cfg.cell_m, self.origin
        wsum = float(w.sum())
        rx, ry = hx - cx, hy - cy

        def score(dx, dy, dth):
            c, s = math.cos(dth), math.sin(dth)
            px = c * rx - s * ry + cx + dx
            py = s * rx + c * ry + cy + dy
            ix = ((px - origin) / cell).astype(int); iy = ((py - origin) / cell).astype(int)
            ok = (ix >= 0) & (ix < n) & (iy >= 0) & (iy < n)
            return float((prob[iy[ok], ix[ok]] * w[ok]).sum() / wsum)

        base = score(0.0, 0.0, 0.0)
        best = (base, 0.0, 0.0, 0.0)
        xy = np.arange(-cfg.match_window_m, cfg.match_window_m + 1e-9, cell)
        th = np.radians(np.arange(-cfg.match_window_deg, cfg.match_window_deg + 1e-9, 1.0))
        for dth in th:
            for dx in xy:
                for dy in xy:
                    sc = score(dx, dy, dth)
                    if sc > best[0] + 1e-9:
                        best = (sc, dx, dy, dth)
        sc, bx, by, bth = best
        self.last_gain = sc - base
        if sc < cfg.match_min_score or sc - base < cfg.match_min_gain:
            self.rejected += 1
            return None
        # Observability per axis: the peak must be a peak, not a ridge, along that axis.
        two = 2 * cell
        curv_x = sc - max(score(bx + two, by, bth), score(bx - two, by, bth))
        curv_y = sc - max(score(bx, by + two, bth), score(bx, by - two, bth))
        curv_t = sc - max(score(bx, by, bth + math.radians(2)), score(bx, by, bth - math.radians(2)))
        dx = bx if curv_x >= cfg.match_min_curvature else 0.0
        dy = by if curv_y >= cfg.match_min_curvature else 0.0
        dth = bth if curv_t >= cfg.match_min_curvature else 0.0
        if dx == 0.0 and dy == 0.0 and dth == 0.0:
            self.rejected += 1
            return None
        return dx, dy, dth

    def _cells(self, x, y):
        ix = ((x - self.origin) / self.cfg.cell_m).astype(int)
        iy = ((y - self.origin) / self.cfg.cell_m).astype(int)
        ok = (ix >= 0) & (ix < self.n) & (iy >= 0) & (iy < self.n)
        return ix, iy, ok

    def _integrate(self, sx, sy, hx, hy, w):
        cfg = self.cfg
        if len(hx) == 0:
            return
        # Free cells: sample each ray at cell spacing, drop the last sample (the hit).
        length = np.hypot(hx - sx, hy - sy)
        steps = np.maximum(1, np.ceil(length / cfg.cell_m).astype(int))
        ray_id = np.repeat(np.arange(len(hx)), steps)
        frac = (np.arange(steps.sum()) - np.repeat(np.cumsum(steps) - steps, steps)) / np.repeat(steps, steps)
        fx = sx[ray_id] + (hx - sx)[ray_id] * frac
        fy = sy[ray_id] + (hy - sy)[ray_id] * frac
        ix, iy, ok = self._cells(fx, fy)
        key = np.unique(ray_id[ok] * (self.n * self.n) + iy[ok] * self.n + ix[ok])
        cells = key % (self.n * self.n)
        np.add.at(self.grid, (cells // self.n, cells % self.n), -cfg.free_logodds)
        ix, iy, ok = self._cells(hx, hy)
        np.add.at(self.grid, (iy[ok], ix[ok]), cfg.hit_logodds * w[ok])
        np.clip(self.grid, -8, 8, out=self.grid)
        self.rays += int(ok.sum())
        if ok.any():
            self.touched = [min(self.touched[0], int(ix[ok].min())), min(self.touched[1], int(iy[ok].min())),
                            max(self.touched[2], int(ix[ok].max())), max(self.touched[3], int(iy[ok].max()))]
        if self.hits is not None:
            self.hits.extend(zip(hx[ok].tolist(), hy[ok].tolist()))

    def clear_disc(self, x: float, y: float, radius: float):
        """The robot is standing here, so the cells under it are free."""
        cell = self.cfg.cell_m
        ix, iy = int((x - self.origin) / cell), int((y - self.origin) / cell)
        r = int(math.ceil(radius / cell))
        x0, x1, y0, y1 = max(0, ix - r), min(self.n, ix + r + 1), max(0, iy - r), min(self.n, iy + r + 1)
        if x0 >= x1 or y0 >= y1:
            return
        rows, cols = np.ogrid[y0:y1, x0:x1]
        disc = (rows - iy) ** 2 + (cols - ix) ** 2 <= r * r
        block = self.grid[y0:y1, x0:x1]
        block[disc] = np.minimum(block[disc], CLEAR_L)

    def mark_drops(self, points: np.ndarray):
        """World (N, 2) points where the floor drops away: walls, as far as driving goes."""
        ix, iy, ok = self._cells(points[:, 0], points[:, 1])
        self.grid[iy[ok], ix[ok]] = np.maximum(self.grid[iy[ok], ix[ok]], DROP_L)
        self.drops += int(ok.sum())
        if ok.any():
            self.touched = [min(self.touched[0], int(ix[ok].min())), min(self.touched[1], int(iy[ok].min())),
                            max(self.touched[2], int(ix[ok].max())), max(self.touched[3], int(iy[ok].max()))]

    # ---- output ----
    def extent(self):
        """(x0, x1, y0, y1) in metres of the touched area with a margin, or the whole map."""
        if self.touched[2] < 0:
            return (self.origin, -self.origin, self.origin, -self.origin)
        m = int(0.15 / self.cfg.cell_m)
        x0, y0 = max(0, self.touched[0] - m), max(0, self.touched[1] - m)
        x1, y1 = min(self.n, self.touched[2] + m + 1), min(self.n, self.touched[3] + m + 1)
        c, o = self.cfg.cell_m, self.origin
        return (o + x0 * c, o + x1 * c, o + y0 * c, o + y1 * c)

    def render_rgb(self, scale: int = 3) -> np.ndarray:
        """Cropped map as an RGB image (rows top-down): white free, black occupied, grey unknown, red path."""
        x0, x1, y0, y1 = self.extent()
        c, o = self.cfg.cell_m, self.origin
        ix0, ix1 = int(round((x0 - o) / c)), int(round((x1 - o) / c))
        iy0, iy1 = int(round((y0 - o) / c)), int(round((y1 - o) / c))
        sub = self.grid[iy0:iy1, ix0:ix1]
        gray = (255 * (1 - 1 / (1 + np.exp(-sub)))).astype(np.uint8)
        rgb = np.stack([gray] * 3, axis=-1)
        for px, py in self.path:
            ix, iy = int((px - o) / c) - ix0, int((py - o) / c) - iy0
            if 0 <= ix < rgb.shape[1] and 0 <= iy < rgb.shape[0]:
                rgb[iy, ix] = (220, 30, 30)
        px, py = self.pose[0], self.pose[1]
        ix, iy = int((px - o) / c) - ix0, int((py - o) / c) - iy0
        rgb[max(0, iy - 1):iy + 2, max(0, ix - 1):ix + 2] = (30, 170, 30)
        rgb = np.repeat(np.repeat(rgb, scale, axis=0), scale, axis=1)
        return rgb[::-1]   # y up

    def render_png(self, scale: int = 3) -> bytes:
        return png_bytes(self.render_rgb(scale))

    def snapshot(self) -> dict:
        x0, x1, y0, y1 = self.extent()
        return dict(frames=self.frames, integrated=len(self.observations), rays=self.rays, matches=self.matches,
                    rejected=self.rejected, skipped=self.skipped, drops=self.drops,
                    correction=dict(x_m=self.corr[0], y_m=self.corr[1], heading_deg=math.degrees(self.corr[2])),
                    pose=dict(x_m=self.pose[0], y_m=self.pose[1], heading_rad=self.pose[2]),
                    extent_m=[x0, x1, y0, y1], cell_m=self.cfg.cell_m, last_gain=self.last_gain,
                    config=asdict(self.cfg))


def png_bytes(rgb: np.ndarray) -> bytes:
    h, w, _ = rgb.shape
    raw = b"".join(b"\x00" + np.ascontiguousarray(rgb[i]).tobytes() for i in range(h))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 3)) + chunk(b"IEND", b""))
