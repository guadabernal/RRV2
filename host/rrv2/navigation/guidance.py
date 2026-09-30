"""Legacy waypoint geometry and wheel-speed guidance."""
from __future__ import annotations

from dataclasses import dataclass
import math

from rrv2.config import Profile
from rrv2.estimation import Pose, wrap


@dataclass
class Waypoint:
    x_m: float
    y_m: float
    started_at: float
    status: str = "moving"
    reason: str = ""
    initial_distance_m: float = 0.0

    def error(self, pose: Pose) -> float:
        return math.hypot(self.x_m - pose.x_m, self.y_m - pose.y_m)


def wheel_speeds(profile: Profile, pose: Pose, goal: Waypoint, yaw_rate: float = 0.0) -> tuple[float, float]:
    """Heading/position feedback -> (left, right) wheel speeds in m/s, chassis-forward positive.

    yaw_rate is the measured chassis turn rate (rad/s, left positive) when an IMU
    provides one; it damps the heading loop, which matters on a narrow track where
    a small wheel-speed difference turns the chassis quickly. Both speeds are
    exactly 0.0 once the goal is within tolerance."""
    distance = goal.error(pose)
    if distance <= profile.waypoint_tolerance_m:
        return 0.0, 0.0
    angle = wrap(math.atan2(goal.y_m - pose.y_m, goal.x_m - pose.x_m) - pose.heading_rad)
    forward = min(profile.cruise_speed_mps, .8 * distance) * max(0.0, math.cos(angle))
    if abs(angle) > .6:
        forward = 0.0
    elif forward > 0:
        forward = max(profile.min_speed_mps, forward)
    turn = max(-1.2, min(1.2, profile.heading_gain * angle - profile.heading_damping_s * yaw_rate))
    left, right = forward - turn * profile.track_width_m / 2, forward + turn * profile.track_width_m / 2
    return (0.0 if abs(left) < .003 else left), (0.0 if abs(right) < .003 else right)


def guide(profile: Profile, pose: Pose, goal: Waypoint) -> tuple[int, int]:
    """Raw-PWM guidance (profiles with speed_control off): wheel speeds scaled by this robot's calibration."""
    values = []
    for speed, sign in zip(wheel_speeds(profile, pose, goal), (profile.motor_sign_left, profile.motor_sign_right)):
        if speed == 0.0:
            values.append(0)
        else:
            pwm = min(profile.max_pwm, max(profile.min_pwm, round(abs(speed) / profile.wheel_speed_at_full_pwm_mps * 100)))
            values.append(sign * (pwm if speed > 0 else -pwm))
    return tuple(values)
