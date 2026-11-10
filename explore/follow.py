"""Pure pursuit (Coulter 1992) along a planned path, turning in place first when far off course.

The ToF sensors only look forward, so the robot never reverses along a path.
"""
from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass
class FollowConfig:
    lookahead_m: float = 0.15
    cruise_mps: float = 0.06
    slow_mps: float = 0.03          # within slow_within_m of the target
    slow_within_m: float = 0.2
    max_turn_rads: float = 0.6
    turn_in_place_deg: float = 45.0
    arrive_m: float = 0.10


def wrap(angle: float) -> float:
    return math.atan2(math.sin(angle), math.cos(angle))


def pure_pursuit(pose, path, cfg: FollowConfig) -> tuple[float, float, bool]:
    """(forward m/s, turn rad/s with left positive, arrived) for pose (x, y, heading) and path [(x, y), ...]."""
    x, y, heading = pose
    remaining = math.hypot(path[-1][0] - x, path[-1][1] - y)
    if remaining < cfg.arrive_m:
        return 0.0, 0.0, True
    nearest = min(range(len(path)), key=lambda i: math.hypot(path[i][0] - x, path[i][1] - y))
    aim = next((p for p in path[nearest:] if math.hypot(p[0] - x, p[1] - y) >= cfg.lookahead_m), path[-1])
    distance = math.hypot(aim[0] - x, aim[1] - y)
    alpha = wrap(math.atan2(aim[1] - y, aim[0] - x) - heading)
    if abs(alpha) > math.radians(cfg.turn_in_place_deg):
        return 0.0, math.copysign(cfg.max_turn_rads, alpha), False
    speed = cfg.slow_mps if remaining < cfg.slow_within_m else cfg.cruise_mps
    turn = 2 * speed * math.sin(alpha) / max(distance, 1e-3)
    return speed, max(-cfg.max_turn_rads, min(cfg.max_turn_rads, turn)), False
