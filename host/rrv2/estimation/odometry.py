"""Per-robot encoder/IMU odometry in metres; preserves legacy errors."""
from __future__ import annotations

from dataclasses import dataclass
import math

from rrv2.config import Profile


def wrap(angle: float) -> float:
    return math.atan2(math.sin(angle), math.cos(angle))


def count_delta(now: int, previous: int) -> int:
    return (now - previous + 2**31) % 2**32 - 2**31


@dataclass
class Pose:
    x_m: float = 0.0
    y_m: float = 0.0
    heading_rad: float = 0.0


def yaw_from_quat(i: float, j: float, k: float, real: float) -> float:
    """Heading about the sensor's z axis, radians, counter-clockwise positive when z points up."""
    return math.atan2(2 * (real * k + i * j), 1 - 2 * (j * j + k * k))


class Odometry:
    """Distance always from the encoders; heading from the IMU yaw when the
    profile allows it and a fresh sample is supplied, else from the encoder
    difference. `enc_heading_rad` keeps the encoder-only estimate so the two
    can be compared (slip, or a wrong `imu_yaw_sign`, shows up as a gap)."""

    def __init__(self, profile: Profile):
        self.profile = profile
        self.pose = Pose()
        self.previous = None
        self.enc_heading_rad = 0.0
        self.previous_yaw = None
        self.imu_steps = 0
        self.encoder_steps = 0

    def update(self, left: int, right: int, uptime: int, yaw: float | None = None):
        if self.previous is None:
            self.previous = (left, right, uptime)
            self.previous_yaw = yaw if self.profile.imu_heading else None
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
        self.enc_heading_rad = wrap(self.enc_heading_rad + turn)
        if yaw is not None and p.imu_heading:
            if self.previous_yaw is not None:
                turn = p.imu_yaw_sign * wrap(yaw - self.previous_yaw)
                self.imu_steps += 1
            else:
                self.encoder_steps += 1   # first sample after a gap: no delta yet
            self.previous_yaw = yaw
        else:
            self.previous_yaw = None      # a gap restarts the yaw chain
            self.encoder_steps += 1
        scale = math.sin(turn / 2) / (turn / 2) if abs(turn) > 1e-8 else 1.0
        self.pose.x_m += distance * scale * math.cos(self.pose.heading_rad + turn / 2)
        self.pose.y_m += distance * scale * math.sin(self.pose.heading_rad + turn / 2)
        self.pose.heading_rad = wrap(self.pose.heading_rad + turn)
        self.previous = (left, right, uptime)


class PoseReader:
    """Read-only live view of one pose, including across awaits and replacement.

    Captures the original Pose identity just as the legacy waypoint preflight
    did. Resetting the estimator does not redirect an already captured view.
    """
    __slots__ = ("__pose",)

    def __init__(self, pose: Pose):
        self.__pose = pose

    @property
    def x_m(self):
        return self.__pose.x_m

    @property
    def y_m(self):
        return self.__pose.y_m

    @property
    def heading_rad(self):
        return self.__pose.heading_rad
