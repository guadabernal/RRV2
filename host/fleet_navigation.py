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
    speed_control: bool = True      # send wheel speeds (counts/s) to the firmware PI loop instead of raw PWM
    swap_sides: bool = False        # the driver's left channel is wired to the chassis-right wheel (and its encoder)
    kff: float = 0.02               # PWM percent per count/s of target (feed-forward)
    kp: float = 0.01                # PWM percent per count/s of error
    ki: float = 0.05                # PWM percent per count of accumulated error
    min_speed_mps: float = 0.04     # slowest commanded wheel speed while approaching; below it the loop only jerks
    imu_heading: bool = True        # heading from the IMU yaw when a fresh sample exists, encoders otherwise
    imu_yaw_sign: int = 1           # +1 when the IMU's yaw increases for a left (counter-clockwise) turn; check with heading_watch.py
    heading_gain: float = 2.5       # turn command, rad/s per rad of heading error
    heading_damping_s: float = 0.25 # minus this * measured yaw rate (needs the IMU); 0 = none
    camera_url: str = ""            # the robot's own MJPEG stream for the web page, e.g. http://192.168.8.201:81/stream
    tof_left: int = 0               # ToF sensor index (0 = A, 1 = B, 2 = C) that looks left of centre; -1 = none
    tof_center: int = 1             # the one that looks straight ahead; -1 = none (two angled sensors only)
    tof_right: int = 2              # the one that looks right of centre; -1 = none
    cruise_speed_mps: float = 0.12
    waypoint_tolerance_m: float = 0.02
    waypoint_timeout_s: float = 20.0
    stall_timeout_s: float = 1.5

    def __post_init__(self):
        if not isinstance(self.camera_url, str) or (self.camera_url and not self.camera_url.startswith("http")):
            raise ValueError("camera_url must be an http(s) URL or empty")
        if not isinstance(self.name, str) or not self.name.strip() or type(self.calibrated) is not bool \
                or type(self.speed_control) is not bool or type(self.swap_sides) is not bool \
                or type(self.imu_heading) is not bool:
            raise ValueError("profile name/calibrated/speed_control/swap_sides must be a string and booleans")
        for name, high in (("kff", 1), ("kp", 1), ("ki", 10)):
            value = getattr(self, name)
            if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value < high:
                raise ValueError(f"invalid {name}: {value!r} (need 0 <= value < {high})")
        for name, low, high in (
            ("wheel_diameter_left_m", .005, 1), ("wheel_diameter_right_m", .005, 1),
            ("track_width_m", .01, 2), ("counts_per_rev_left", 1, 1000000),
            ("counts_per_rev_right", 1, 1000000),
            ("wheel_speed_at_full_pwm_mps", .01, 3), ("cruise_speed_mps", .01, .3), ("min_speed_mps", 0, .3),
            ("heading_damping_s", 0, 2), ("heading_gain", .2, 10),
            ("waypoint_tolerance_m", .005, .05), ("waypoint_timeout_s", 1, 120),
            ("stall_timeout_s", .2, 5),
        ):
            value = getattr(self, name)
            if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
                raise ValueError(f"invalid {name}: {value!r}")
        for name in ("tof_left", "tof_center", "tof_right"):
            if type(getattr(self, name)) is not int or not -1 <= getattr(self, name) <= 2:
                raise ValueError(f"{name} must be a sensor index 0..2 or -1")
        for name in ("encoder_sign_left", "encoder_sign_right", "motor_sign_left", "motor_sign_right", "imu_yaw_sign"):
            if type(getattr(self, name)) is not int or getattr(self, name) not in (-1, 1):
                raise ValueError(f"{name} must be -1 or 1")
        if type(self.min_pwm) is not int or type(self.max_pwm) is not int or not 0 <= self.min_pwm <= self.max_pwm <= 70:
            raise ValueError("require 0 <= min_pwm <= max_pwm <= 70")
        if self.min_speed_mps > self.cruise_speed_mps:
            raise ValueError("min_speed_mps must not exceed cruise_speed_mps")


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


def to_channels(profile: Profile, left, right):
    """Chassis (left, right) -> motor driver channel order for this robot."""
    return (right, left) if profile.swap_sides else (left, right)


def to_chassis(profile: Profile, state: dict) -> dict:
    """Firmware channel-order state -> chassis order (encoders and PWM)."""
    if not profile.swap_sides:
        return state
    s = dict(state)
    for a, b in (("encoder_left", "encoder_right"), ("pwm_left", "pwm_right")):
        s[a], s[b] = state[b], state[a]
    return s


def counts_per_second(profile: Profile, left_mps: float, right_mps: float) -> tuple[int, int]:
    """Wheel speeds in m/s -> encoder counts per second for DRIVE_SPEED (signs applied by the firmware)."""
    return (round(left_mps / (math.pi * profile.wheel_diameter_left_m) * profile.counts_per_rev_left),
            round(right_mps / (math.pi * profile.wheel_diameter_right_m) * profile.counts_per_rev_right))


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
