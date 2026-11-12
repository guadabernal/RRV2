"""The point-cloud boundary: robot packets -> what the map needs, in the robot's body frame.

Nothing else knows how points are made: analysis/pointcloud.py turns each ToF frame into
body-frame points from the robot's sensor mounts, and this says what each return is evidence of.
The live mission (explore/) and replays of captures (analysis/replay.py) both come through here,
so a replay sees exactly what the mission saw.

Nothing here knows about the place the robot is in. Every number is the robot's (its height), the
sensor's (how big a zone is, what a doubtful return looks like, fitted on recorded runs: see
phase2_plan.md) or a height above the floor.

What a return is, by the height of its point once the cloud is levelled:
- HIT: between OBSTACLE_MIN_Z and the top of the robot plus CLEARANCE_Z, within range: something
  the robot would touch. The space up to it is free.
- FLOOR: at floor height. The space up to it is free and the floor is there.
- OVER: above the robot, or beyond range: the beam crossed the robot's height unobstructed.
- DROP: below the floor, from a zone steep enough to have met the floor close by (STEEP_DEG): the
  floor is missing where that zone should have met it.
- BELOW: below the floor from a shallower zone. On every recorded run these were something else
  caught by a zone that looks at the floor (a wall, usually), so they say nothing: not that the
  floor is missing, not that the way is free.
A zone with no return says nothing either.

A HIT is `doubt`ful when its zone is at an edge (the zone beside it reads much nearer or farther,
or nothing, and the surface is not simply seen at a slant) or when its range sigma is high: the
zone straddles two things and its range may belong to neither. Such a return can be a thin thing
that is really there, so it is kept, marked.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

from analysis.pointcloud import frame_cloud

TOF = 3
MAX_RANGE_M = 1.2       # farther returns are not mapped
OBSTACLE_MIN_Z = 0.02   # metres above the floor: lower points are floor
DROP_Z = -0.03          # below the floor
CLEARANCE_Z = 0.03      # obstacles count up to the chassis height plus this
STEEP_DEG = 13.0        # zones looking down at least this much meet a level floor within 0.15 m of the sensor
STEP = 0.15             # a neighbouring zone this much nearer or farther (share of the nearer range): an edge...
SLOPE = 2.5             # ...unless the zone on the other side changes the same way, within this factor
SIGMA_MM = 5            # range sigma from this up: doubtful whatever the neighbours read
SLANT_DEG = 50.0        # a surface seen this far from square on, or more: its range reads short
HIT, FLOOR, OVER, DROP, BELOW = range(5)


@dataclass(frozen=True)
class Cloud:
    """One sensor frame. x forward, y left, z up, metres, origin on the floor at the chassis centre.

    `robot`, `sensor` and `seq` name the frame, `zones` the zone behind each point, and `frame` is
    the decoded frame itself, so any point can be traced to its raw return and that return's quality.
    `calibration` is the profile version the points were made with."""
    robot: str
    sensor: int
    seq: int
    t_ms: float                 # robot uptime of the pose the frame belongs to
    calibration: str
    origin: np.ndarray          # (3,) the sensor, where every ray starts
    points: np.ndarray          # (N, 3) one per usable return
    kind: np.ndarray            # (N,) HIT, FLOOR, OVER, DROP or BELOW
    weight: np.ndarray          # (N,) 1 for a good range, 0.5 for a weaker one
    doubt: np.ndarray           # (N,) bool: a HIT that may belong to neither side of an edge
    zones: np.ndarray           # (N,) zone index
    frame: dict | None
    # (N,) the share of each ray known to be clear: 1, or for a doubtful return at a depth step, up to
    # the nearer side of the step. The zone saw two things; nothing is known beyond the nearer one.
    clear: np.ndarray | None = None
    # (N,) bool: a HIT on a surface seen far from square on, whose range reads short (`slanted`). It is
    # still a thing in the way, a little nearer than it is drawn; it is not to be matched against.
    slant: np.ndarray | None = None

    @property
    def hits_xy(self) -> np.ndarray:
        """Every point the robot would touch, doubtful or not."""
        return self.points[self.kind == HIT, :2]


def level(points: np.ndarray, up) -> np.ndarray:
    """Body-frame points as they lie with the floor level, for a robot tilted so that straight up is
    `up` in its own axes. Heights are exact for a robot pitching about its wheels."""
    up = np.asarray(up, float)
    forward = np.array([1.0, 0.0, 0.0]) - up[0] * up
    forward /= np.linalg.norm(forward)
    return np.stack([points @ forward, points @ np.cross(up, forward), points @ up], axis=1)


def doubtful(depth: np.ndarray, hit: np.ndarray, sigma: np.ndarray) -> np.ndarray:
    """Which zones' HITs are doubtful. `depth` (rows, columns) in mm with nan where a zone has no
    usable return, `hit` bool and `sigma` mm of the same shape.

    Along each line of zones (across and up), a zone is at an edge when a neighbour reads STEP
    nearer or farther, or nothing, unless the line simply slopes there: the neighbour on the other
    side continues the change, by no more than SLOPE times as much either way. A surface seen at a
    slant slopes; the end of a thing, with something else behind it, steps. A neighbour counts when
    it could be the other side of an edge: it is a HIT itself, or reads farther (the floor in front
    of a thing does not), or has no return."""
    rows, cols = depth.shape
    d, h = np.pad(depth, 1, constant_values=0.0), np.pad(hit, 1)         # 0: beyond the frame's edge
    out = np.zeros(depth.shape, bool)
    with np.errstate(invalid="ignore", divide="ignore"):
        for dr, dc in ((1, 0), (0, 1)):
            before, after = d[1 - dr:1 - dr + rows, 1 - dc:1 - dc + cols], d[1 + dr:1 + dr + rows, 1 + dc:1 + dc + cols]
            for one, other, one_hit in ((before, after, h[1 - dr:1 - dr + rows, 1 - dc:1 - dc + cols]),
                                        (after, before, h[1 + dr:1 + dr + rows, 1 + dc:1 + dc + cols])):
                counts = np.isnan(one) | ((one > 0) & (one_hit | (one > depth)))
                step = np.where(np.isnan(one), np.inf, np.abs(one - depth) / np.minimum(one, depth))
                rise, run = one - depth, depth - other       # the change to this neighbour, and from the one opposite
                slopes = (other > 0) & (rise * run > 0) & (np.abs(rise) <= SLOPE * np.abs(run)) & (np.abs(run) <= SLOPE * np.abs(rise))
                out |= counts & (step >= STEP) & ~slopes
    return hit & (out | (sigma >= SIGMA_MM))


def slanted(ray: np.ndarray, hit: np.ndarray) -> np.ndarray:
    """Which zones' HITs lie on a surface seen more than SLANT_DEG from square on. `ray` (rows,
    columns, 3): from the sensor to each zone's return; `hit` (rows, columns) bool.

    A zone is 5.6 degrees wide. On a surface seen at a slant its patch is long, and the sensor
    reports about the patch's near edge: 8% short at 60 degrees, 17% at 70 (phase3_plan.md, 2.2), so
    a wall seen from one spot bends toward the robot at its far ends. Which way the surface runs
    comes from the returns either side of the zone at about its own height, whichever way the
    sensor is turned on its mount."""
    flat = np.hypot(ray[..., 0], ray[..., 1])
    climb = np.arctan2(ray[..., 2], flat)
    steps = [np.abs(np.diff(climb, axis=axis)) for axis in (0, 1)]
    steps = [d[np.isfinite(d)].mean() if np.isfinite(d).any() else np.inf for d in steps]
    across = int(np.argmin(steps))                      # along this axis the zones stay level
    xy = np.moveaxis(np.where(hit[..., None], ray[..., :2], np.nan), across, 0)
    before, after = np.full_like(xy, np.nan), np.full_like(xy, np.nan)
    before[1:], after[:-1] = xy[:-1], xy[1:]
    along = np.where(np.isnan(after), xy, after) - np.where(np.isnan(before), xy, before)
    with np.errstate(invalid="ignore", divide="ignore"):    # 1: seen square on; 0: edge on; nan: nothing either side
        square = np.abs(along[..., 0] * xy[..., 1] - along[..., 1] * xy[..., 0]) / (np.hypot(along[..., 0], along[..., 1]) * np.hypot(xy[..., 0], xy[..., 1]))
        out = square < math.cos(math.radians(SLANT_DEG))
    return np.moveaxis(out, 0, across) & hit


def nearer_side(depth: np.ndarray) -> np.ndarray:
    """For each zone, the least of its own depth and its four neighbours', as a share of its own."""
    d = np.pad(depth, 1, constant_values=np.nan)
    around = np.stack([depth, d[:-2, 1:-1], d[2:, 1:-1], d[1:-1, :-2], d[1:-1, 2:]])
    with np.errstate(invalid="ignore", all="ignore"):
        return np.fmin.reduce(around, axis=0) / depth


def clouds_from_packet(profile, kind: int, data: dict, max_range_m: float = MAX_RANGE_M, robot: str = "",
                       up=None) -> list[Cloud]:
    """Every cloud in one decoded packet (none for packets that carry no points). `up` is straight
    up in the robot's axes when it is tilted (analysis/replay.py); None: level."""
    if kind != TOF:
        return []
    c = frame_cloud(profile, data)
    if c is None or not c["points"]:
        return []
    origin, points = np.array(c["origin"], float), np.array(c["points"], float)
    if up is not None:
        origin, points = level(origin[None], up)[0], level(points, up)
    zones = np.array(c["zones"], int)
    ray = points - origin
    reach = np.hypot(ray[:, 0], ray[:, 1])
    down = np.degrees(np.arctan2(-ray[:, 2], reach))
    z = points[:, 2]
    top = profile.height_m + CLEARANCE_Z
    what = np.full(len(points), OVER, np.uint8)
    what[(z > OBSTACLE_MIN_Z) & (z < top) & (reach <= max_range_m)] = HIT
    what[(z <= OBSTACLE_MIN_Z) & (z >= DROP_Z)] = FLOOR
    what[z < DROP_Z] = BELOW
    what[(z < DROP_Z) & (down >= STEEP_DEG)] = DROP
    n = int(round(math.sqrt(len(data["dist"]))))
    depth, hit, sigma = np.full(n * n, np.nan), np.zeros(n * n, bool), np.zeros(n * n)
    first = lambda v: v[0] if isinstance(v, (list, tuple)) else v  # noqa: E731
    depth[zones] = np.linalg.norm(ray, axis=1) * 1000
    hit[zones] = what == HIT
    sigma[zones] = [first(data["sigma"][zone]) for zone in zones] if "sigma" in data else 0
    doubt = doubtful(depth.reshape(n, n), hit.reshape(n, n), sigma.reshape(n, n)).reshape(-1)[zones]
    rays = np.full((n * n, 3), np.nan)
    rays[zones] = ray
    slant = slanted(rays.reshape(n, n, 3), hit.reshape(n, n)).reshape(-1)[zones]
    clear = np.where(doubt, nearer_side(depth.reshape(n, n)).reshape(-1)[zones], 1.0)
    return [Cloud(robot, data["sensor"], data.get("seq", -1), c["t_ms"], profile.version, origin, points, what,
                  np.array(c["weights"], float), doubt, zones, data, clear, slant)]
