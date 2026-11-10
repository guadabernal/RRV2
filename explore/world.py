"""Every robot's map, all in one shared frame, fed by the robot link.

Each robot keeps its own LiveMap (odometry, scan matching, log-odds) from analysis/. It is
started at the robot's start pose: LiveMap's correction transform maps odometry into the
map, so setting it to the start pose puts every robot in the shared frame, and the shared
map is simply the sum of the robots' maps.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import threading

import numpy as np

from analysis.mapping import LiveMap, MapConfig, png_bytes
from analysis.profiles import profile_for
from analysis.replay import Mapper
from cloud import TOF, Cloud, clouds_from_packet

STATE = 2
MAP_SIZE_M = 8.0
CLEAR_L = -2.0          # cells under a robot: it is standing there, so they are free
DROP_L = 4.0            # cells where the floor drops away: never drive there
OTHER_MARGIN_M = 0.03   # points this close to another robot are that robot, not a wall
KNOWN_L = 0.4
EXTENT_MARGIN_M = 0.4
TRAIL_EVERY = 5         # trail points sent to the page: one pose in this many


class CloudMap(LiveMap):
    """LiveMap fed with Clouds instead of raw ToF frames, starting at a pose in the shared frame."""

    def __init__(self, cfg: MapConfig, start):
        super().__init__(cfg)
        self.corr = self.pose = tuple(start)

    def add_cloud(self, cloud: Cloud, keep=None):
        odom = self.odom_at(cloud.t_ms)
        hits, weights = (cloud.hits_xy, cloud.weights) if keep is None else (cloud.hits_xy[keep], cloud.weights[keep])
        if odom is None or not len(hits):
            return
        self.frames += 1
        self.pending[cloud.sensor] = (odom, (np.asarray(cloud.origin_xy, float), hits, weights))
        if not self.cfg.match:
            self._integrate_pending()
        elif self.last_match_ms is None or cloud.t_ms - self.last_match_ms >= self.cfg.match_every_ms:
            self.last_match_ms = cloud.t_ms
            self._match_and_integrate(cloud.t_ms)

    def _world_points(self, corr):
        """Body-frame points through each frame's pose: ray starts, ray ends and weights."""
        sx, sy, hx, hy, w = [], [], [], [], []
        for odom, (origin, points, weights) in self.pending.values():
            x, y, h = self._apply(corr, *odom)
            c, s = math.cos(h), math.sin(h)
            hx.append(x + c * points[:, 0] - s * points[:, 1])
            hy.append(y + s * points[:, 0] + c * points[:, 1])
            sx.append(np.full(len(points), x + c * origin[0] - s * origin[1]))
            sy.append(np.full(len(points), y + s * origin[0] + c * origin[1]))
            w.append(weights)
        return (np.concatenate(v) for v in (sx, sy, hx, hy, w))

    def to_world(self, points: np.ndarray) -> np.ndarray:
        x, y, h = self.pose
        c, s = math.cos(h), math.sin(h)
        return np.stack([x + c * points[:, 0] - s * points[:, 1], y + s * points[:, 0] + c * points[:, 1]], axis=1)

    def clear_disc(self, x: float, y: float, radius: float):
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
        ix, iy, ok = self._cells(points[:, 0], points[:, 1])
        self.grid[iy[ok], ix[ok]] = np.maximum(self.grid[iy[ok], ix[ok]], DROP_L)
        if ok.any():
            self.touched = [min(self.touched[0], int(ix[ok].min())), min(self.touched[1], int(iy[ok].min())),
                            max(self.touched[2], int(ix[ok].max())), max(self.touched[3], int(iy[ok].max()))]


@dataclass(frozen=True)
class Snapshot:
    """A copy of the shared map and the robots' poses, safe to use without the lock."""
    logodds: np.ndarray
    origin: float
    cell_m: float
    touched: tuple | None           # (ix0, iy0, ix1, iy1) inclusive, over every robot's map
    poses: dict                     # robot id -> (x, y, heading), shared frame
    radii: dict                     # robot id -> footprint radius
    trails: dict                    # robot id -> [(x, y), ...]
    extent: tuple                   # (x0, x1, y0, y1) metres the page draws
    known_m2: float


class World:
    def __init__(self, cfg: MapConfig | None = None):
        self.cfg = cfg or MapConfig(size_m=MAP_SIZE_M)
        self.lock = threading.Lock()
        self.maps: dict[str, Mapper] = {}
        self.radii: dict[str, float] = {}
        self.start_poses: dict[str, tuple] = {}

    def begin(self, start_poses: dict[str, tuple]):
        """Fresh maps for these robots, each starting at its pose (x, y, heading) in the shared frame."""
        with self.lock:
            self.maps, self.start_poses = {}, dict(start_poses)
            for robot_id, pose in start_poses.items():
                mapper = Mapper(robot_id, self.cfg)
                mapper.live = CloudMap(mapper.live.cfg, pose)
                self.maps[robot_id] = mapper
                self.radii[robot_id] = profile_for(robot_id).footprint_radius_m

    def reset(self):
        with self.lock:
            self.maps, self.start_poses = {}, {}

    def feed(self, robot, kind: int, data: dict, uptime_ms: int):
        """Fleet's on_packet: runs in that robot's link thread."""
        with self.lock:
            mapper = self.maps.get(robot.id)
            if mapper is None:
                return
            live = mapper.live
            clouds = clouds_from_packet(robot.profile, kind, data, live.cfg)
            if kind != TOF and not clouds:      # odometry and IMU: the Mapper as usual
                mapper.feed(kind, data, uptime_ms)
                if kind == STATE:
                    live.clear_disc(live.pose[0], live.pose[1], robot.profile.footprint_radius_m)
                return
            others = [(m.live.pose, self.radii[rid]) for rid, m in self.maps.items() if rid != robot.id]
            for cloud in clouds:
                keep = None
                if others and len(cloud.hits_xy):
                    world = live.to_world(cloud.hits_xy)
                    keep = np.ones(len(world), bool)
                    for (x, y, _), radius in others:
                        keep &= np.hypot(world[:, 0] - x, world[:, 1] - y) > radius + OTHER_MARGIN_M
                live.add_cloud(cloud, keep)
                if len(cloud.drops_xy):
                    live.mark_drops(live.to_world(cloud.drops_xy))

    def pose(self, robot_id: str):
        with self.lock:
            mapper = self.maps.get(robot_id)
            return mapper.live.pose if mapper else None

    def poses(self) -> dict:
        with self.lock:
            return {rid: tuple(m.live.pose) for rid, m in self.maps.items()}

    def odometry_heading(self, robot_id: str):
        """Raw odometry heading: turns are counted on this, never on scan-matching jumps."""
        with self.lock:
            mapper = self.maps.get(robot_id)
            return mapper.odometry.pose.heading_rad if mapper else None

    def snapshot(self) -> Snapshot | None:
        with self.lock:
            if not self.maps:
                return None
            lives = {rid: m.live for rid, m in self.maps.items()}
            logodds = np.clip(sum(live.grid for live in lives.values()), -8, 8)
            touched = [t for t in (live.touched for live in lives.values()) if t[2] >= 0]
            poses = {rid: tuple(live.pose) for rid, live in lives.items()}
            trails = {rid: list(live.path)[::TRAIL_EVERY] for rid, live in lives.items()}
            radii = dict(self.radii)
        c, o = self.cfg.cell_m, -self.cfg.size_m / 2
        box = (min(t[0] for t in touched), min(t[1] for t in touched),
               max(t[2] for t in touched), max(t[3] for t in touched)) if touched else None
        xs = [p[0] for p in poses.values()] + ([o + box[0] * c, o + (box[2] + 1) * c] if box else [])
        ys = [p[1] for p in poses.values()] + ([o + box[1] * c, o + (box[3] + 1) * c] if box else [])
        m = EXTENT_MARGIN_M
        extent = (max(o, min(xs) - m), min(-o, max(xs) + m), max(o, min(ys) - m), min(-o, max(ys) + m))
        known = float((np.abs(logodds) >= KNOWN_L).sum()) * c * c
        return Snapshot(logodds, o, c, box, poses, radii, trails, extent, known)

    def png(self, robot_id: str | None, extent) -> bytes | None:
        """One robot's map (or the shared one for None) cropped to `extent`: white free, black occupied."""
        with self.lock:
            if robot_id is None:
                grids = [m.live.grid for m in self.maps.values()]
                if not grids:
                    return None
                grid = np.clip(sum(grids), -8, 8)
            elif robot_id in self.maps:
                grid = self.maps[robot_id].live.grid.copy()
            else:
                return None
        c, o, n = self.cfg.cell_m, -self.cfg.size_m / 2, grid.shape[0]
        x0, x1, y0, y1 = (min(n, max(0, round((v - o) / c))) for v in extent)
        if x1 <= x0 or y1 <= y0:
            return None
        gray = (255 / (1 + np.exp(grid[y0:y1, x0:x1]))).astype(np.uint8)
        return png_bytes(np.repeat(gray[::-1, :, None], 3, axis=2))
