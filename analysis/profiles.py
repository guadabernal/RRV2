"""What each robot is. robots.md is the readable version of this table.

There are two types, Type A (wide) and Type B (compressed), and neither has been
measured yet. Every default below is a placeholder from the previous robots: change
TYPE_A and TYPE_B as values are measured, and set `calibrated` only when they all are.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace


@dataclass(frozen=True)
class Profile:
    name: str
    wheel_diameter_m: float = 0.062
    track_width_m: float = 0.06
    counts_per_rev_left: int = 3100
    counts_per_rev_right: int = 3100
    motor_sign_left: int = 1        # sign of the PWM that drives this wheel forward
    motor_sign_right: int = 1
    encoder_sign_left: int = 1      # sign of the count change when this wheel goes forward
    encoder_sign_right: int = 1
    swap_sides: bool = False        # the driver's left channel is wired to the chassis-right wheel
    imu_yaw_sign: int = 1           # +1 when IMU yaw increases on a left turn
    min_pwm: int = 20               # floor the speed loop applies
    calibrated: bool = False        # signs and geometry are known, so it may drive itself
    speed_control: bool = True      # false when an encoder is dead: the speed loop needs both
    has_imu: bool = True
    has_camera: bool = False
    footprint_radius_m: float = 0.08    # circle that contains the chassis; explore/ keeps this far from walls
    height_m: float = 0.08              # top of the chassis: points higher than this are not obstacles
    # ToF sensor index -> mounting angle in degrees, counter-clockwise positive.
    tof_mount_deg: dict = field(default_factory=lambda: {0: 25.0, 1: 0.0, 2: -25.0})


# Wide; one motor runs inverted, and which one varies, so signs are per robot. Footprint and height from the CAD.
TYPE_A = Profile("Type A", footprint_radius_m=0.071, height_m=0.062)
TYPE_B = Profile("Type B")    # compressed

# Chip ID -> TYPE_A or TYPE_B. arduino/connection_test prints a robot's chip ID, and the
# test page shows it. A robot not listed here is Type A: Type B production is paused.
ROBOTS: dict[str, Profile] = {
    "68b639d9b4dc": TYPE_A,
    "ccac39d9b4dc": replace(TYPE_A, motor_sign_right=-1, encoder_sign_left=-1),
    "f0b239d9b4dc": TYPE_A,
}


def profile_for(robot_id: str) -> Profile:
    profile = ROBOTS.get(robot_id, TYPE_A)
    return replace(profile, name=f"{profile.name} {robot_id[:4]}")
