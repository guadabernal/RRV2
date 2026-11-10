"""The point-cloud boundary: robot packets -> what the map needs, in the robot's body frame.

Nothing else in explore/ knows how points are made. When `analysis/pointcloud.py` exists
(see README.md, "Point cloud requirements") its `frame_cloud()` is used; until then the
ToF zones are turned into floor-plane points with the geometry in analysis/mapping.py.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

from analysis.mapping import MapConfig, frame_points

try:
    from analysis.pointcloud import frame_cloud
except ImportError:
    frame_cloud = None

TOF = 3
OBSTACLE_MIN_Z = 0.02   # metres above the floor: lower points are floor
FLOOR_Z = 0.015         # |z| below this: floor seen, so the ground there is free
DROP_Z = -0.03          # below the floor: the ground ends there (table edge)
CLEARANCE_Z = 0.03      # obstacles count up to the chassis height plus this


@dataclass(frozen=True)
class Cloud:
    """One sensor frame. x forward, y left, metres, origin at the chassis centre."""
    sensor: int
    t_ms: float                 # robot uptime when the frame was captured
    origin_xy: tuple            # the sensor, where free-space rays start
    hits_xy: np.ndarray         # (N, 2) points; the space between origin and each point is free
    weights: np.ndarray         # (N,) > 0: an obstacle at the point; 0: free space only
    drops_xy: np.ndarray        # (M, 2) where the floor drops away


def from_points(sensor: int, t_ms: float, origin, points, weights, height_m: float,
                open_dirs=None, max_range_m: float = 1.2) -> Cloud:
    """Sort a 3-D body-frame cloud by height into obstacles, free floor and drops."""
    points = np.asarray(points, float).reshape(-1, 3)
    weights = np.asarray(weights, float).reshape(-1)
    z = points[:, 2]
    obstacle = (z > OBSTACLE_MIN_Z) & (z < height_m + CLEARANCE_Z)
    floor = np.abs(z) < FLOOR_Z
    xy = [points[obstacle, :2], points[floor, :2]]
    w = [weights[obstacle], np.zeros(int(floor.sum()))]
    if open_dirs is not None and len(open_dirs):
        flat = np.asarray(open_dirs, float).reshape(-1, 3)[:, :2]
        length = np.linalg.norm(flat, axis=1)
        flat = flat[length > 1e-6] / length[length > 1e-6, None]
        xy.append(np.asarray(origin[:2]) + flat * max_range_m)
        w.append(np.zeros(len(flat)))
    return Cloud(sensor, float(t_ms), tuple(origin[:2]), np.vstack(xy), np.concatenate(w), points[z < DROP_Z, :2])


def _from_zones(frame: dict, cfg: MapConfig) -> Cloud | None:
    """Fallback: today's zone geometry. Obstacles only; floor zones are dropped, no drops."""
    pts = frame_points(frame, cfg)
    if pts is None:
        return None
    az, rng, wt = pts
    mount = math.radians(cfg.sensor_mount_deg.get(frame["sensor"], 0.0))
    origin = (cfg.sensor_radius_m * math.cos(mount), cfg.sensor_radius_m * math.sin(mount))
    hits = np.stack([origin[0] + rng * np.cos(mount + az), origin[1] + rng * np.sin(mount + az)], axis=1)
    return Cloud(frame["sensor"], float(frame["esp_millis"]), origin, hits, wt, np.zeros((0, 2)))


def clouds_from_packet(profile, kind: int, data: dict, cfg: MapConfig) -> list[Cloud]:
    """Every cloud in one decoded packet (none for packets that carry no points).
    `cfg` is the robot's map config, which already has its sensor mounts."""
    if kind != TOF:
        return []
    if frame_cloud is not None:
        c = frame_cloud(profile, data)
        if c is None:
            return []
        return [from_points(data["sensor"], data["esp_millis"], c["origin"], c["points"], c["weights"],
                            profile.height_m, c.get("open_dirs"), cfg.max_range_m)]
    cloud = _from_zones(data, cfg)
    return [cloud] if cloud is not None else []
