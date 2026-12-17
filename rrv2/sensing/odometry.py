"""Encoder and IMU odometry in metres."""
from __future__ import annotations

from dataclasses import dataclass
import math

from rrv2.robots.profiles import Profile


def wrap(angle: float) -> float:
    return math.atan2(math.sin(angle), math.cos(angle))


def count_delta(now: int, previous: int) -> int:
    return (now - previous + 2**31) % 2**32 - 2**31


def yaw_from_quat(i: float, j: float, k: float, real: float) -> float:
    """Heading about the sensor's z axis, radians, counter-clockwise positive when z points up."""
    return math.atan2(2 * (real * k + i * j), 1 - 2 * (j * j + k * k))


GYRO_BIAS_RAD = math.radians(0.3)       # how far off the gyro may read at rest when nothing is known of it yet (one standard deviation)...
GYRO_WANDER_RAD = math.radians(0.01)    # ...how that may change, per root second...
GYRO_NOISE_RAD = math.radians(0.3)      # ...and how far one sample says it wrongly: its noise, and that samples a hundredth apart are alike
GYRO_REST_MS = 400                      # the wheels unturned for this long: at rest
GYRO_PUSHED_RAD = math.radians(0.6)     # ...unless it turns this fast: something is turning it
GYRO_GAP_MS = 100                       # samples farther apart than this: the chip's own heading says what happened between them


class Heading:
    """The heading from the gyro's rate, with what the gyro reads at rest learned every time the robot stands still.

    The WT901 works out a heading of its own (its quaternion), but keeps part of its gyro's bias in it, and how much
    changes from one power-up to the next: 0.03 to 0.05 degrees a second on the runs of 2026-12-14, and all of it, 0.12,
    on 12_15_1719 and 12_15_1725, which ended 25 and 27 degrees off against the video. A robot that stands, stands: at
    rest the heading holds, and the rate it reads then is the bias. `yaw` runs on past half a turn, in the sense of
    `yaw_from_quat`."""

    def __init__(self):
        self.yaw, self.bias, self.doubt = None, 0.0, GYRO_BIAS_RAD ** 2
        self.ms = self.chip = self.rate = None

    def feed(self, ms: int, chip: float, rate: float | None, rest_ms: float):
        """One IMU sample: `chip` its own heading, `rate` its turn rate about straight up (rad/s; None: it gives none),
        `rest_ms` how long the wheels have not turned."""
        if self.yaw is None:
            self.yaw, self.ms, self.chip, self.rate = chip, ms, chip, rate
            return self.yaw
        dt = ((ms - self.ms) & 0xFFFFFFFF) / 1000
        turned = wrap(chip - self.chip)
        if rate is not None and self.rate is not None and dt <= GYRO_GAP_MS / 1000:
            self.doubt += GYRO_WANDER_RAD ** 2 * dt
            rest = rest_ms >= GYRO_REST_MS and abs(rate - self.bias) < GYRO_PUSHED_RAD
            if rest:
                gain = self.doubt / (self.doubt + GYRO_NOISE_RAD ** 2)
                self.bias += gain * (rate - self.bias)
                self.doubt *= 1 - gain
            turned = 0.0 if rest else ((rate + self.rate) / 2 - self.bias) * dt
        self.yaw += turned
        self.ms, self.chip, self.rate = ms, chip, rate
        return self.yaw


@dataclass
class Pose:
    x_m: float = 0.0
    y_m: float = 0.0
    heading_rad: float = 0.0


SLIP = 0.25             # the two wheels' accounts of the centre's move differ by more than this share: one slipped
SLIP_MIN_M = 0.0003     # ...and by more than this, which is a few encoder counts


class Odometry:
    """Distance from the encoders, heading from the IMU (`Heading`).

    The encoders cannot give heading: the wheels creep by an amount that depends on the floor, up to
    18 degrees per metre (docs/robots.md). So a robot with an IMU never falls back on them. When no fresh
    yaw is supplied, or `hold` is set (the robot is tilted against something), the pose stands still
    and the distance the wheels turned meanwhile is added to `lost_m`: how far the pose may be off.
    The heading catches up with the IMU when it returns. A robot without an IMU uses the encoders.

    The wheels slip, at times badly: on 2026-11-11 they turned 1.5 to 1.9 times what the robot did
    (run 11_10_2329). With the turn known from the IMU, each wheel alone says how far
    the centre moved. When the two disagree, one wheel slipped, and since slipping only ever adds
    travel to a wheel, the smaller account is believed (none, if they point opposite ways). What
    was not believed adds up in `slip_m`, what was in `moved_m`. `slip_m` is wheel travel left out,
    not how far the pose may still be off. `wheels_m` is everything the wheels turned, believed or
    not: the most the robot can have moved, whatever the pose says. Both wheels slipping alike cannot be seen this way.

    `turned` is the last step's turn by the wheels and by the IMU, and `claimed_m` the distance the
    wheels are believed to have covered whether or not the pose followed, for whoever watches
    whether the robot is doing what its wheels are (rrv2/sensing/mapper.py `stuck`). With `still` set
    the caller knows the robot is not moving: the pose stands still and the travel counts as slip."""

    def __init__(self, profile: Profile):
        self.profile = profile
        self.pose = Pose()
        self.previous = None
        self.previous_yaw = None
        self.lost_m = 0.0
        self.slip_m = 0.0
        self.moved_m = 0.0
        self.wheels_m = 0.0
        self.turned = (0.0, 0.0)
        self.claimed_m = 0.0

    def update(self, left: int, right: int, yaw: float | None = None, hold: bool = False, still: bool = False):
        """`left` and `right` are chassis-side encoder counts."""
        if self.previous is None:
            self.previous, self.previous_yaw = (left, right), yaw
            return
        p = self.profile
        metres = math.pi * p.wheel_diameter_m
        dl = count_delta(left, self.previous[0]) * p.encoder_sign_left * metres / p.counts_per_rev_left
        dr = count_delta(right, self.previous[1]) * p.encoder_sign_right * metres / p.counts_per_rev_right
        distance, turn = (dl + dr) / 2, (dr - dl) / p.track_width_m
        self.previous = (left, right)
        self.wheels_m += max(abs(dl), abs(dr))
        if p.has_imu:
            if yaw is None:
                self.lost_m += abs(distance)
                return
            by_wheels = turn
            turn = p.imu_yaw_sign * wrap(yaw - self.previous_yaw) if self.previous_yaw is not None else 0.0
            self.previous_yaw = yaw
            self.turned = (by_wheels, turn)
            by_left, by_right = dl + turn * p.track_width_m / 2, dr - turn * p.track_width_m / 2
            if abs(by_left - by_right) > max(SLIP_MIN_M, SLIP * max(abs(by_left), abs(by_right))):
                lesser = min(by_left, by_right, key=abs) if by_left * by_right > 0 else 0.0
                self.slip_m += abs(distance - lesser)
                distance = lesser
        self.claimed_m += distance
        if hold:
            self.lost_m += abs(distance)
            distance = 0.0
        elif still:
            self.slip_m += abs(distance)
            distance = 0.0
        self.moved_m += abs(distance)
        scale = math.sin(turn / 2) / (turn / 2) if abs(turn) > 1e-8 else 1.0
        self.pose.x_m += distance * scale * math.cos(self.pose.heading_rad + turn / 2)
        self.pose.y_m += distance * scale * math.sin(self.pose.heading_rad + turn / 2)
        self.pose.heading_rad = wrap(self.pose.heading_rad + turn)
