"""What each robot is, keyed by chip ID. robots.md is the readable version of this table.

Values are the last recorded calibration. Where the record has no value the
default is used, so check those before trusting a map; robots.md lists them.
"""
from __future__ import annotations

from dataclasses import dataclass, field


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
    min_pwm: int = 20               # floor the speed loop applies; the wheels themselves need about 80% to start
    calibrated: bool = False        # signs and geometry are known, so it may drive itself
    speed_control: bool = True      # false when an encoder is dead: the speed loop needs both
    has_imu: bool = True
    has_camera: bool = False
    # ToF sensor index -> mounting angle in degrees, counter-clockwise positive.
    tof_mount_deg: dict = field(default_factory=lambda: {0: 25.0, 1: 0.0, 2: -25.0})


PROFILES = {
    "ccac39d9b4dc": Profile("Robot 1", counts_per_rev_left=3151, counts_per_rev_right=3068, swap_sides=True),
    "68b639d9b4dc": Profile("Robot 2", track_width_m=0.038, counts_per_rev_left=3109, counts_per_rev_right=3326,
                            encoder_sign_left=-1, encoder_sign_right=-1, calibrated=True),
    "f0b239d9b4dc": Profile("Robot 3", speed_control=False),
    "70b48b0af6e8": Profile("Robot 4 CAM", has_imu=False, has_camera=True, tof_mount_deg={0: -35.0, 1: 35.0}),
}


def profile_for(robot_id: str) -> Profile:
    return PROFILES.get(robot_id) or Profile(f"Unknown {robot_id}")
