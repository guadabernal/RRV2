"""Encoder and IMU odometry in metres."""
from __future__ import annotations

from dataclasses import dataclass
import math

from analysis.profiles import Profile


def wrap(angle: float) -> float:
    return math.atan2(math.sin(angle), math.cos(angle))


def count_delta(now: int, previous: int) -> int:
    return (now - previous + 2**31) % 2**32 - 2**31


def yaw_from_quat(i: float, j: float, k: float, real: float) -> float:
    """Heading about the sensor's z axis, radians, counter-clockwise positive when z points up."""
    return math.atan2(2 * (real * k + i * j), 1 - 2 * (j * j + k * k))


@dataclass
class Pose:
    x_m: float = 0.0
    y_m: float = 0.0
    heading_rad: float = 0.0


class Odometry:
    """Distance always from the encoders; heading from the IMU yaw when a fresh
    sample is supplied, else from the encoder difference."""

    def __init__(self, profile: Profile):
        self.profile = profile
        self.pose = Pose()
        self.previous = None
        self.previous_yaw = None

    def update(self, left: int, right: int, yaw: float | None = None):
        """`left` and `right` are chassis-side encoder counts."""
        if self.previous is None:
            self.previous, self.previous_yaw = (left, right), yaw
            return
        p = self.profile
        metres = math.pi * p.wheel_diameter_m
        dl = count_delta(left, self.previous[0]) * p.encoder_sign_left * metres / p.counts_per_rev_left
        dr = count_delta(right, self.previous[1]) * p.encoder_sign_right * metres / p.counts_per_rev_right
        distance, turn = (dl + dr) / 2, (dr - dl) / p.track_width_m
        if yaw is not None and self.previous_yaw is not None:
            turn = p.imu_yaw_sign * wrap(yaw - self.previous_yaw)
        self.previous_yaw = yaw   # a gap in the IMU restarts the yaw chain
        scale = math.sin(turn / 2) / (turn / 2) if abs(turn) > 1e-8 else 1.0
        self.pose.x_m += distance * scale * math.cos(self.pose.heading_rad + turn / 2)
        self.pose.y_m += distance * scale * math.sin(self.pose.heading_rad + turn / 2)
        self.pose.heading_rad = wrap(self.pose.heading_rad + turn)
        self.previous = (left, right)
