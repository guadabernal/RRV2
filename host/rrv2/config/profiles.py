"""Legacy fleet profile and JSON validation, unchanged during extraction."""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
import re

import fleet_protocol as wire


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


def load_profiles(path: Path | None) -> dict[str, Profile]:
    if path is None:
        return {}
    from .loader import ConfigLoader, read_json
    data = read_json(path)
    if isinstance(data, dict) and data.get('kind') == 'fleet':
        return ConfigLoader().load_profiles(data, base=Path(path).parent)
    if not isinstance(data, dict) or set(data) != {"robots"} or not isinstance(data["robots"], dict):
        raise ValueError("fleet config must contain a robots object")
    profiles = {}
    for key, values in data["robots"].items():
        if not re.fullmatch(r"[0-9a-fA-F]{12,16}", key) or int(key, 16) == 0:
            raise ValueError(f"replace {key!r} with the chip ID shown in the GUI or USB banner")
        normalized = wire.robot_key(int(key, 16))
        if normalized in profiles:
            raise ValueError(f"duplicate robot ID {key}")
        profiles[normalized] = Profile(**values)
    return profiles
