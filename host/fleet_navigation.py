"""Per-robot encoder odometry and computer-side waypoint guidance, in metres."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import math


def wrap(angle: float) -> float:
    return math.atan2(math.sin(angle), math.cos(angle))


def count_delta(now: int, previous: int) -> int:
    return (now - previous + 2**31) % 2**32 - 2**31


@dataclass
class Profile:
    name: str = "Uncalibrated robot"
    calibrated: bool = False
    wheel_diameter_left_m: float = 0.065
    wheel_diameter_right_m: float = 0.065
    track_width_m: float = 0.14
    counts_per_rev_left: int = 1440
    counts_per_rev_right: int = 1440
    encoder_sign_left: int = 1
    encoder_sign_right: int = 1
    motor_sign_left: int = 1
    motor_sign_right: int = 1
    min_pwm: int = 20
    max_pwm: int = 55
    wheel_speed_at_full_pwm_mps: float = 0.4
    cruise_speed_mps: float = 0.12
    waypoint_tolerance_m: float = 0.02
    waypoint_timeout_s: float = 20.0
    stall_timeout_s: float = 1.5

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip() or type(self.calibrated) is not bool:
            raise ValueError("profile name/calibrated must be a string/boolean")
        for name, low, high in (
            ("wheel_diameter_left_m", .005, 1), ("wheel_diameter_right_m", .005, 1),
            ("track_width_m", .01, 2), ("counts_per_rev_left", 1, 1000000),
            ("counts_per_rev_right", 1, 1000000),
            ("wheel_speed_at_full_pwm_mps", .01, 3), ("cruise_speed_mps", .01, .3),
            ("waypoint_tolerance_m", .005, .05), ("waypoint_timeout_s", 1, 120),
            ("stall_timeout_s", .2, 5),
        ):
            value = getattr(self, name)
            if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
                raise ValueError(f"invalid {name}: {value!r}")
        for name in ("encoder_sign_left", "encoder_sign_right", "motor_sign_left", "motor_sign_right"):
            if type(getattr(self, name)) is not int or getattr(self, name) not in (-1, 1):
                raise ValueError(f"{name} must be -1 or 1")
        if type(self.min_pwm) is not int or type(self.max_pwm) is not int or not 0 <= self.min_pwm <= self.max_pwm <= 70:
            raise ValueError("require 0 <= min_pwm <= max_pwm <= 70")


@dataclass
class Pose:
    x_m: float = 0.0
    y_m: float = 0.0
    heading_rad: float = 0.0


class Odometry:
    def __init__(self, profile: Profile):
        self.profile = profile
        self.pose = Pose()
        self.previous = None

    def update(self, left: int, right: int, uptime: int):
        if self.previous is None:
            self.previous = (left, right, uptime)
            return
        old_l, old_r, old_ms = self.previous
        dt = ((uptime - old_ms) & 0xFFFFFFFF) / 1000
        if not 0 < dt <= 2:
            raise ValueError("invalid encoder timestamp interval")
        p = self.profile
        dl = count_delta(left, old_l) * p.encoder_sign_left * math.pi * p.wheel_diameter_left_m / p.counts_per_rev_left
        dr = count_delta(right, old_r) * p.encoder_sign_right * math.pi * p.wheel_diameter_right_m / p.counts_per_rev_right
        if max(abs(dl), abs(dr)) > p.wheel_speed_at_full_pwm_mps * dt * 2 + .005:
            raise ValueError("encoder jump exceeds configured wheel speed")
        distance, turn = (dl + dr) / 2, (dr - dl) / p.track_width_m
        scale = math.sin(turn / 2) / (turn / 2) if abs(turn) > 1e-8 else 1.0
        self.pose.x_m += distance * scale * math.cos(self.pose.heading_rad + turn / 2)
        self.pose.y_m += distance * scale * math.sin(self.pose.heading_rad + turn / 2)
        self.pose.heading_rad = wrap(self.pose.heading_rad + turn)
        self.previous = (left, right, uptime)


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


def guide(profile: Profile, pose: Pose, goal: Waypoint) -> tuple[int, int]:
    """Heading/position feedback; PWM feed-forward uses this robot's calibration."""
    distance = goal.error(pose)
    if distance <= profile.waypoint_tolerance_m:
        return 0, 0
    angle = wrap(math.atan2(goal.y_m - pose.y_m, goal.x_m - pose.x_m) - pose.heading_rad)
    forward = min(profile.cruise_speed_mps, .8 * distance) * max(0.0, math.cos(angle))
    if abs(angle) > .6:
        forward = 0.0
    turn = max(-1.2, min(1.2, 2.5 * angle))
    velocities = (forward - turn * profile.track_width_m / 2,
                  forward + turn * profile.track_width_m / 2)
    values = []
    for speed, sign in zip(velocities, (profile.motor_sign_left, profile.motor_sign_right)):
        if abs(speed) < .003:
            values.append(0)
        else:
            pwm = min(profile.max_pwm, max(profile.min_pwm, round(abs(speed) / profile.wheel_speed_at_full_pwm_mps * 100)))
            values.append(sign * (pwm if speed > 0 else -pwm))
    return tuple(values)
