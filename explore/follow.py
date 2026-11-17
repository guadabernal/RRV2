"""Pure pursuit (Coulter 1992) along a planned path, turning in place first when far off course.

A turn in place once begun is carried on until the robot nearly faces where it is going. With one
threshold for starting and stopping, a robot that turns slowly hovers at it: on 2026-11-12 it
changed between turning and driving an arc 18 times in 47 s, reversing one wheel each time, and
that wheel spent most of the time standing still (phase3_plan.md, Stage 0b).

The ToF sensors only look forward, so the robot never reverses along a path. The point it steers
for is the farthest one along the path, up to the lookahead, that it can drive straight to with
nothing in the way: aiming past a corner is how a robot clips it.
"""
from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass
class FollowConfig:
    lookahead_m: float = 0.15
    cruise_mps: float = 0.06
    slow_mps: float = 0.045         # through tight places. Not slower: at 0.03 one wheel ran at half speed (2026-11-11)
    tight_lookahead_m: float = 0.08
    max_turn_rads: float = 0.6
    pivot_rads: float = 0.5         # turning on the spot
    turn_in_place_deg: float = 45.0    # farther off course than this: turn in place...
    aligned_deg: float = 25.0          # ...and keep turning until this near
    arrive_m: float = 0.10
    spacing_m: float = 0.02         # candidate points to steer for are this far apart along the path


def wrap(angle: float) -> float:
    return math.atan2(math.sin(angle), math.cos(angle))


def ahead_on(path, x: float, y: float, reach_m: float, spacing_m: float) -> list:
    """Points along the path from where it passes nearest the robot, `spacing_m` apart, out to `reach_m` from the robot."""
    nearest = min(range(len(path)), key=lambda i: math.hypot(path[i][0] - x, path[i][1] - y))
    out = []
    for a, b in zip(path[nearest:], path[nearest + 1:]):
        steps = max(1, int(math.ceil(math.hypot(b[0] - a[0], b[1] - a[1]) / spacing_m)))
        for k in range(1, steps + 1):
            p = (a[0] + (b[0] - a[0]) * k / steps, a[1] + (b[1] - a[1]) * k / steps)
            out.append(p)
            if math.hypot(p[0] - x, p[1] - y) >= reach_m:
                return out
    return out or [path[-1]]


def pure_pursuit(pose, path, cfg: FollowConfig, tight: bool = False, clear=None, turning: bool = False) -> tuple[float, float, bool]:
    """(forward m/s, turn rad/s with left positive, arrived) for pose (x, y, heading) and path
    [(x, y), ...]. `tight`: go slowly and steer for a nearer point. `clear(point)` says whether the
    robot can drive straight to a point. `turning`: it is in the middle of a turn in place."""
    x, y, heading = pose
    remaining = math.hypot(path[-1][0] - x, path[-1][1] - y)
    if remaining < cfg.arrive_m:
        return 0.0, 0.0, True
    points = ahead_on(path, x, y, cfg.tight_lookahead_m if tight else cfg.lookahead_m, cfg.spacing_m)
    aim = next((p for p in reversed(points) if clear is None or clear(p)), points[0])
    distance = math.hypot(aim[0] - x, aim[1] - y)
    alpha = wrap(math.atan2(aim[1] - y, aim[0] - x) - heading)
    if abs(alpha) > math.radians(cfg.aligned_deg if turning else cfg.turn_in_place_deg):
        return 0.0, math.copysign(cfg.pivot_rads, alpha), False
    speed = cfg.slow_mps if tight else cfg.cruise_mps
    turn = 2 * speed * math.sin(alpha) / max(distance, 1e-3)
    return speed, max(-cfg.max_turn_rads, min(cfg.max_turn_rads, turn)), False
