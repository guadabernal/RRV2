"""Live 2-D occupancy mapping from the front ToF sensors, with scan matching.

Every valid zone of every ToF frame is a ray from the sensor at that zone's
azimuth; its range, projected to the floor plane from the zone's elevation,
gives a hit, and the cells between sensor and hit are free. Cells hold
log-odds. The pose comes from the odometry (encoder distance, gyro heading)
interpolated at the frame's capture time.

Drift correction / loop closure: before a batch of frames is integrated, the
batch's hit points are matched against the map built so far. A small search
over (dx, dy, dtheta) around the odometry pose finds the offset at which the
points land on the most occupied cells; if that is clearly better than the
odometry pose the correction is folded into a running transform that maps
odometry coordinates into the map. Revisiting a mapped area therefore snaps
the pose back onto the existing walls, as long as the accumulated drift stays
inside the search window at every step. There is no pose graph: a loop that
drifted further than the window between visits is not closed.
"""
from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
import math
import struct
import zlib

import numpy as np

from .geometry import Geometry

SENSOR_MOUNT_DEG = {0: 25.0, 1: 0.0, 2: -25.0}   # A left, B straight, C right; counter-clockwise positive
FOV_DEG = 45.0
VALID_WEIGHT = {5: 1.0, 9: 0.5}


@dataclass
class MapConfig:
    cell_m: float = 0.02
    size_m: float = 6.0                # square map centred on the odometry origin
    sensor_radius_m: float = 0.05      # sensors sit on the sphere this far from the chassis centre
    sensor_height_m: float = 0.045     # downward zones whose range reaches the floor are dropped
    floor_zones: int = 3               # bottom positions of each grid always dropped
    rows_horizontal: bool = True       # zone row*8+col: `row` runs horizontally (robot 1 mounting)
    left_is_high: bool = True          # horizontal index increases to the robot's left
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
    freeze: bool = False               # localisation only: match against the map but do not add to it
    keep_hits: bool = False            # remember every hit point (offline plots)


def frame_points(frame: dict, cfg: MapConfig):
    """Usable zones of one frame -> arrays (azimuth rad, flat range m, weight) in the sensor frame."""
    dist, status = frame["dist"], frame["status"]
    n = int(round(math.sqrt(len(dist))))
    if n * n != len(dist) or n == 0:
        return None
    step = math.radians(FOV_DEG / n)
    az, rng, wt = [], [], []
    for z in range(n * n):
        row, col = divmod(z, n)
        horizontal, vertical = (row, col) if cfg.rows_horizontal else (col, row)
        if vertical >= n - cfg.floor_zones:
            continue
        d, st = dist[z], status[z]
        d, st = (d[0], st[0]) if isinstance(d, (list, tuple)) else (d, st)
        if st not in VALID_WEIGHT or d <= 0:
            continue
        r = d / 1000.0
        h_off = horizontal - (n - 1) / 2
        elev = ((n - 1) / 2 - vertical) * step
        if cfg.sensor_height_m > 0 and elev < 0 and r >= 0.8 * cfg.sensor_height_m / math.sin(-elev):
            continue
        flat = r * math.cos(elev)
        if flat <= 0.01 or flat > cfg.max_range_m:
            continue
        az.append((h_off if cfg.left_is_high else -h_off) * step)
        rng.append(flat)
        wt.append(VALID_WEIGHT[st])
    if not az:
        return None
    return np.array(az), np.array(rng), np.array(wt)


class LiveMap:
    def __init__(self, cfg: MapConfig | None = None, *, geometry: Geometry | None = None,
                 integration=None):
        if geometry is not None and type(geometry) is not Geometry:
            raise ValueError("invalid calibrated geometry")
        self.geometry = geometry
        self.projection_rejected = 0
        self.cfg = cfg or MapConfig()
        self.n = int(round(self.cfg.size_m / self.cfg.cell_m))
        self.origin = -self.cfg.size_m / 2
        self.grid = np.zeros((self.n, self.n), dtype=np.float32)
        self.touched = [self.n, self.n, -1, -1]          # min ix, min iy, max ix, max iy
        self.poses = deque(maxlen=600)                    # odometry (ms, x, y, heading)
        self.corr = (0.0, 0.0, 0.0)                       # map = R(t_theta) * odom + (t_x, t_y)
        self.path = deque(maxlen=8000)                    # corrected (x, y)
        self.pose = (0.0, 0.0, 0.0)                       # latest corrected pose
        self.pending = {}
        self.pending_evidence = {}
        self.integration = integration
        self.last_match_ms = None
        self.last_accept_ms = None
        self.ref = None                                   # lagged blurred occupancy used for matching
        self.ref_ms = None
        self.last_key = None                              # corrected pose at the last integration
        self.keyframes = {}                              # at most three sensor poses
        self.frames = self.rays = self.matches = self.rejected = self.skipped = 0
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
    def add_frame(self, frame: dict, uptime_ms: int):
        if self.geometry is None:
            pts = frame_points(frame, self.cfg)  # explicitly legacy/unverified adapter
        else:
            try:
                pts = self.geometry.project(frame)
            except ValueError:
                self.projection_rejected += 1
                return
            if not pts:
                return
        odom = self.odom_at(frame.get("esp_millis", uptime_ms))
        if pts is None or odom is None:
            return
        ms = float(frame.get("esp_millis", uptime_ms))
        self.frames += 1
        self.pending[frame["sensor"]] = (odom, pts)
        if not self.cfg.match:
            self._integrate_pending()
        elif self.last_match_ms is None or ms - self.last_match_ms >= self.cfg.match_every_ms:
            self.last_match_ms = ms
            self._match_and_integrate(ms)

    def capture_alignment(self, ms):
        """Detached legacy-clock bracket evidence; never extrapolate across >250ms.

        This does not establish world alignment or transport/acquisition age.
        The compatibility odom_at method intentionally retains its old clamping.
        """
        if type(ms) not in (int, float) or not math.isfinite(ms) or len(self.poses) < 2:
            return None
        poses = tuple(self.poses)  # existing600-entry bound
        if any(not all(math.isfinite(v) for v in p) for p in poses):
            return None
        if any(b[0] <= a[0] for a, b in zip(poses, poses[1:])):
            return None
        for left, right in zip(poses, poses[1:]):
            if left[0] <= ms <= right[0]:
                dt = right[0]-left[0]
                if dt > 250:
                    return None
                pose = self.odom_at(ms)  # now proven within a genuine bracket
                turn = abs(math.atan2(math.sin(right[3]-left[3]), math.cos(right[3]-left[3])))
                return pose, turn/(dt/1000) <= self.cfg.match_max_turn_rate
        return None

    def add_captured_frame(self, frame, odom, acquired_ms, steady, evidence=None):
        """Owner-validated deferred work: no current-history/pose lookup."""
        if self.geometry is None:
            points = frame_points(frame, self.cfg)
        else:
            try:
                points = self.geometry.project(frame)
            except ValueError:
                self.projection_rejected += 1
                self._outcome(evidence, "projection_rejected", odom)
                return
            if not points:
                self._outcome(evidence, "no_rays", odom)
                return
        if points is None:
            self._outcome(evidence, "no_rays", odom)
            return
        self.frames += 1
        previous = self.pending_evidence.pop(frame["sensor"], None)
        if previous is not None:
            self._outcome(previous, "pending_replaced", self.pending[frame["sensor"]][0])
        if evidence is not None:
            self.pending_evidence[frame["sensor"]] = evidence
        self.pending[frame["sensor"]] = (odom, points)
        if not self.cfg.match:
            self._integrate_pending()
        elif self.last_match_ms is None or acquired_ms-self.last_match_ms >= self.cfg.match_every_ms:
            self.last_match_ms = acquired_ms
            self._match_and_integrate(acquired_ms, steady=steady)

    def _outcome(self, evidence, outcome, odom, rays=()):
        if evidence is not None and self.integration is not None:
            self.integration(evidence, outcome, self._apply(self.corr, *odom), rays)

    def _finish_pending(self, outcome, sensors=None):
        for sensor in tuple(self.pending if sensors is None else sensors):
            odom, points = self.pending[sensor]
            evidence = self.pending_evidence.pop(sensor, None)
            rays = ()
            if evidence is not None and outcome == "integrated":
                pending = self.pending
                self.pending = {sensor: (odom, points)}
                rays = tuple(tuple(float(v) for v in ray) for ray in zip(*self._world_points(self.corr)))
                self.pending = pending
            self._outcome(evidence, outcome, odom, rays)
            del self.pending[sensor]

    def _remember_keyframes(self):
        for sensor, (odom, _) in self.pending.items():
            if type(sensor) is int and 0 <= sensor < 3:
                self.keyframes[sensor] = self._apply(self.corr, *odom)
        self.last_key = self._apply(self.corr, *next(iter(self.pending.values()))[0])

    def add_projected_frame(self, sensor, points, odom, acquired_ms):
        """Typed adapter: caller has proven bounded acquisition-time alignment."""
        if not points:
            return
        self.frames += 1
        self.pending[sensor] = (odom, points)
        if not self.cfg.match:
            self._integrate_pending()
        elif self.last_match_ms is None or acquired_ms-self.last_match_ms >= self.cfg.match_every_ms:
            self.last_match_ms = acquired_ms
            self._match_and_integrate(acquired_ms)

    def _world_points(self, corr):
        sx, sy, hx, hy, w = [], [], [], [], []
        for sensor, (odom, points) in self.pending.items():
            x, y, h = self._apply(corr, *odom)
            if self.geometry is not None:
                c, s = math.cos(h), math.sin(h)
                origins = np.array([ray.origin[:2] for ray in points])
                hits = np.array([ray.hit[:2] for ray in points])
                sx.append(x+c*origins[:, 0]-s*origins[:, 1])
                sy.append(y+s*origins[:, 0]+c*origins[:, 1])
                hx.append(x+c*hits[:, 0]-s*hits[:, 1])
                hy.append(y+s*hits[:, 0]+c*hits[:, 1])
                w.append(np.array([ray.weight for ray in points]))
                continue
            az, rng, wt = points
            mount = math.radians(SENSOR_MOUNT_DEG.get(sensor, 0.0))
            ox = x + self.cfg.sensor_radius_m * math.cos(h + mount)
            oy = y + self.cfg.sensor_radius_m * math.sin(h + mount)
            a = h + mount + az
            hx.append(ox + rng * np.cos(a)); hy.append(oy + rng * np.sin(a))
            sx.append(np.full(len(az), ox)); sy.append(np.full(len(az), oy)); w.append(wt)
        return (np.concatenate(v) for v in (sx, sy, hx, hy, w))

    @staticmethod
    def _apply(corr, x, y, heading):
        tx, ty, th = corr
        c, s = math.cos(th), math.sin(th)
        return c * x - s * y + tx, s * x + c * y + ty, heading + th

    def _match_and_integrate(self, ms: float, *, steady=None):
        if not self.pending:
            return
        cfg = self.cfg
        sx, sy, hx, hy, w = self._world_points(self.corr)
        centre = self._apply(self.corr, *next(iter(self.pending.values()))[0])
        can_accept = self.last_accept_ms is None or ms - self.last_accept_ms >= cfg.match_accept_every_ms
        corrected = False
        captured_steady = steady
        if steady is None:
            steady = True
        if captured_steady is None and len(self.poses) >= 2:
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
            self._finish_pending("pose_settle" if corrected else "frozen")
            return   # let the pose settle before these points go into the map
        # Each sensor contributes once per pose region; repeated samples must not
        # dominate matching, while complementary fields of view remain usable.
        skipped = []
        for sensor, (odom, _) in self.pending.items():
            previous = self.keyframes.get(sensor)
            pose = self._apply(self.corr, *odom)
            if type(sensor) is not int or not 0 <= sensor < 3:
                skipped.append(sensor)
            elif previous is not None:
                moved = math.hypot(pose[0] - previous[0], pose[1] - previous[1])
                turned = abs(math.atan2(math.sin(pose[2] - previous[2]), math.cos(pose[2] - previous[2])))
                if moved < cfg.keyframe_m and turned < math.radians(cfg.keyframe_deg):
                    skipped.append(sensor)
        if skipped:
            self.skipped += 1
            self._finish_pending("keyframe_skip", skipped)
        if self.pending:
            self._integrate(*self._world_points(self.corr))
            self._remember_keyframes()
            self._finish_pending("integrated")

    def _integrate_pending(self):
        if self.pending and not self.cfg.freeze:
            self._integrate(*self._world_points(self.corr))
            self._remember_keyframes()
        self._finish_pending("frozen" if self.cfg.freeze else "integrated")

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
        return dict(frames=self.frames, rays=self.rays, matches=self.matches, rejected=self.rejected, skipped=self.skipped,
                    correction=dict(x_m=self.corr[0], y_m=self.corr[1], heading_deg=math.degrees(self.corr[2])),
                    pose=dict(x_m=self.pose[0], y_m=self.pose[1], heading_rad=self.pose[2]),
                    extent_m=[x0, x1, y0, y1], cell_m=self.cfg.cell_m, last_gain=self.last_gain,
                    config=asdict(self.cfg),
                    geometry=dict(mode="configured" if self.geometry else "legacy-unverified",
                                  calibration_revision=self.geometry.snapshot.revision.calibration_revision if self.geometry else None,
                                  config_hash=self.geometry.snapshot.revision.active_hash.hex() if self.geometry else None,
                                  readiness=self.geometry.snapshot.readiness if self.geometry else "unconfigured",
                                  physical_validation="not-established", rejected_frames=self.projection_rejected))


def png_bytes(rgb: np.ndarray) -> bytes:
    h, w, _ = rgb.shape
    raw = b"".join(b"\x00" + np.ascontiguousarray(rgb[i]).tobytes() for i in range(h))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 3)) + chunk(b"IEND", b""))


def replay(records, cfg: MapConfig | None = None, robot: str | None = None, phases=None) -> LiveMap:
    """Rebuild the live map from capture records (dicts, in file order)."""
    live = LiveMap(cfg)
    phase = None
    for r in records:
        if robot and r.get("robot_id") != robot:
            continue
        if r.get("event") == "tx" and r.get("op") == 3:
            phase = r.get("purpose")
        if r.get("event") != "rx" or not r.get("pose"):
            continue
        if r["kind"] == 2:
            p = r["pose"]
            live.add_pose(r["uptime_ms"], p["x_m"], p["y_m"], p["heading_rad"])
        elif r["kind"] == 3 and (not phases or phase in phases):
            live.add_frame(r["data"], r["uptime_ms"])
    live._integrate_pending()
    return live
