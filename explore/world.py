"""Every robot's map, all in one shared frame, fed by the robot link.

Each robot keeps its own Mapper (odometry, scan matching, log-odds) from analysis/replay.py,
the same one a replay of the capture uses. It is started at the robot's start pose, which
puts every robot in the shared frame, and the shared map is simply the sum of the robots' maps.
"""
from __future__ import annotations

from dataclasses import dataclass
import threading

import numpy as np

from analysis.mapping import MapConfig, png_bytes
from analysis.replay import Mapper, feed, shared_grid

MAP_SIZE_M = 8.0
KNOWN_L = 0.4
EXTENT_MARGIN_M = 0.4
TRAIL_EVERY = 5         # trail points sent to the page: one pose in this many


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
            self.start_poses = dict(start_poses)
            self.maps = {rid: Mapper(rid, self.cfg, pose) for rid, pose in start_poses.items()}
            self.radii = {rid: m.profile.footprint_radius_m for rid, m in self.maps.items()}

    def reset(self):
        with self.lock:
            self.maps, self.start_poses = {}, {}

    def feed(self, robot, kind: int, data: dict, uptime_ms: int):
        """Fleet's on_packet: runs in that robot's link thread."""
        with self.lock:
            feed(self.maps, robot.id, kind, data, uptime_ms)

    def look(self, robot_id: str):
        """The robot has stopped to look: its next few frames go into the map although it is not moving."""
        with self.lock:
            if robot_id in self.maps:
                self.maps[robot_id].live.look()

    def looking(self, robot_id: str) -> int:
        """Frames still to come from that look; 0 when they are all in the map."""
        with self.lock:
            mapper = self.maps.get(robot_id)
            return mapper.live.looking() if mapper else 0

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
            logodds = shared_grid(self.maps)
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
                if not self.maps:
                    return None
                grid = shared_grid(self.maps)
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
