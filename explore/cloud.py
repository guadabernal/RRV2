"""The point-cloud boundary: robot packets -> what the map needs, in the robot's body frame.

Nothing else in explore/ knows how points are made: analysis/pointcloud.py turns each ToF frame
into body-frame points from the robot's sensor mounts, and this sorts them by height.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from analysis.pointcloud import frame_cloud

TOF = 3
OBSTACLE_MIN_Z = 0.02   # metres above the floor: lower points are floor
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
    """Sort a 3-D body-frame cloud by height. A point within `max_range_m` (flat, from the sensor) and
    between OBSTACLE_MIN_Z and the chassis height plus CLEARANCE_Z is an obstacle; below DROP_Z the
    ground ends. Any other return, and every open direction, shows its beam crossed the robot's height
    band unobstructed: the floor is free up to the return, `max_range_m`, or where the beam rises out
    of the band, whichever is nearest."""
    origin = np.asarray(origin, float)
    points = np.asarray(points, float).reshape(-1, 3)
    weights = np.asarray(weights, float).reshape(-1)
    top = height_m + CLEARANCE_Z
    rel = points - origin
    reach = np.hypot(rel[:, 0], rel[:, 1])
    z = points[:, 2]
    obstacle = (z > OBSTACLE_MIN_Z) & (z < top) & (reach <= max_range_m)
    clear = ~obstacle & (z >= DROP_Z)
    dirs, reach = rel[clear], reach[clear]
    if open_dirs is not None and len(open_dirs):
        dirs = np.vstack([dirs, np.asarray(open_dirs, float).reshape(-1, 3)])
        reach = np.concatenate([reach, np.full(len(dirs) - len(reach), np.inf)])
    flat = np.hypot(dirs[:, 0], dirs[:, 1])
    rising = dirs[:, 2] > 1e-9
    leave = np.full(len(dirs), np.inf)
    leave[rising] = (top - origin[2]) * flat[rising] / dirs[rising, 2]
    free = np.minimum(np.minimum(reach, max_range_m), leave)
    keep = (flat > 1e-6) & (free > 0)
    ends = origin[:2] + dirs[keep, :2] / flat[keep, None] * free[keep, None]
    return Cloud(sensor, float(t_ms), tuple(origin[:2]), np.vstack([points[obstacle, :2], ends]),
                 np.concatenate([weights[obstacle], np.zeros(len(ends))]), points[z < DROP_Z, :2])


def clouds_from_packet(profile, kind: int, data: dict, cfg) -> list[Cloud]:
    """Every cloud in one decoded packet (none for packets that carry no points).
    `cfg` is the robot's MapConfig, for its range."""
    if kind != TOF:
        return []
    c = frame_cloud(profile, data)
    if c is None:
        return []
    return [from_points(data["sensor"], c.get("t_ms", data["esp_millis"]), c["origin"], c["points"], c["weights"],
                        profile.height_m, c.get("open_dirs"), cfg.max_range_m)]
