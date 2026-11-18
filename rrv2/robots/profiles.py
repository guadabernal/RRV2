"""What each robot is. docs/robots.md is the readable version of this table.

There are two types, Type A (wide) and Type B (compressed), and neither has been
measured yet. Every default below is a placeholder from the previous robots: change
TYPE_A and TYPE_B as values are measured, and set `calibrated` only when they all are.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from functools import cached_property
import hashlib
import json
import math


@dataclass(frozen=True)
class TofMount:
    """Where one ToF sensor sits, in the body frame: x forward, y left, z up, metres, origin on
    the floor midway between the wheel contact points (under the motor axis). rrv2/sensing/pointcloud.py
    turns its frames into points with this."""
    x_m: float
    y_m: float
    z_m: float              # height of the sensor above the floor
    yaw_deg: float          # where it looks, counter-clockwise from straight ahead
    pitch_deg: float = 0.0  # positive tilts it down toward the floor
    # Turned about its own axis, clockwise seen from behind: 0 is the previous robots' mounting,
    # where the Test tab's ToF grid shows the floor at the bottom. 90 if the floor shows on the
    # right of that grid, 180 at the top, -90 on the left.
    roll_deg: float = 0.0


def _ring(radius_m: float, height_m: float) -> dict:
    """Sensors A, B, C at 25 degrees left, straight and 25 degrees right, `radius_m` from the axle centre."""
    return {i: TofMount(radius_m * math.cos(math.radians(a)), radius_m * math.sin(math.radians(a)), height_m, a)
            for i, a in ((0, 25.0), (1, 0.0), (2, -25.0))}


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
    # Which way the robot's front points in the IMU board's own axes. With it, tilt is known as pitch and
    # roll and clouds are levelled; None: only how far the robot is tilted is known (dust/analysis/replay.py).
    imu_forward: tuple | None = None
    has_camera: bool = False
    footprint_radius_m: float = 0.08    # circle that contains the chassis: the room it needs to turn on the spot
    # How far the chassis reaches from the origin in evenly spaced directions, counter-clockwise from
    # straight ahead: with 16 values, every 22.5 degrees. Empty: only the circle is known.
    outline_m: tuple = ()
    height_m: float = 0.08              # top of the chassis: points higher than this are not obstacles
    # ToF sensor index -> TofMount. The default is the previous robots' layout.
    tof_mounts: dict = field(default_factory=lambda: _ring(0.05, 0.045))

    @property
    def half_width_m(self) -> float:
        """The chassis' reach to the side: the room it needs on each side to drive straight on."""
        return self.outline_m[len(self.outline_m) // 4] if self.outline_m else self.footprint_radius_m

    @property
    def tof_mount_deg(self) -> dict:
        """ToF sensor index -> the way it looks, degrees, counter-clockwise positive."""
        return {i: m.yaw_deg for i, m in self.tof_mounts.items()}

    @cached_property
    def version(self) -> str:
        """Changes whenever any value here does. Captures record it, so a replay can tell which
        calibration the robot was run with."""
        return hashlib.sha1(json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()[:8]


# Wide; one motor runs inverted, and which one varies, so signs are per robot. Track, footprint, outline,
# height and ToF positions from the CAD (docs/structure.html; the outline is its top view, mirrored: 41.5 mm
# to the front, 42.4 to each side at the wheels, 70.6 to the back). The sensors' roll is assumed, not checked. The IMU
# board stands on edge with its z axis along the robot's x (CAD). The captures of 2026-11-10 agree on the
# sign: the board's z reads +0.12 m/s2 as the robot sets off and -0.13 as it stops.
TYPE_A = Profile("Type A", track_width_m=0.0484, footprint_radius_m=0.071, height_m=0.062, imu_forward=(0.0, 0.0, 1.0),
                 outline_m=(0.0415, 0.0432, 0.0444, 0.0428, 0.0424, 0.0460, 0.0590, 0.0677,
                            0.0706, 0.0677, 0.0590, 0.0460, 0.0424, 0.0428, 0.0444, 0.0432),
                 tof_mounts={
                     0: TofMount(0.0378, 0.0205, 0.0335, 25.0),
                     1: TofMount(0.0415, 0.0, 0.0335, 0.0),
                     2: TofMount(0.0378, -0.0205, 0.0335, -25.0),
                 })
TYPE_B = Profile("Type B")    # compressed

# Chip ID -> TYPE_A or TYPE_B. firmware/bench_tests/connection_test prints a robot's chip ID, and the
# Test tab shows it. A robot not listed here is Type A: Type B production is paused.
ROBOTS: dict[str, Profile] = {
    "68b639d9b4dc": replace(TYPE_A, motor_sign_left=-1, motor_sign_right=1, encoder_sign_left=1,
                            encoder_sign_right=-1, min_pwm=10, calibrated=True,
                            # Effective in turns: 50.3 to 51.1 mm over the first 74 s of the run of 2026-11-16, before the
                            # lifted floor, where a wheel spun (63 mm there, 56 after). The CAD says 48.4 mm.
                            track_width_m=0.050),
    "ccac39d9b4dc": replace(TYPE_A, swap_sides=True, motor_sign_left=-1, motor_sign_right=1, encoder_sign_left=1,
                            encoder_sign_right=-1, counts_per_rev_left=3120, counts_per_rev_right=3120, min_pwm=10,
                            track_width_m=0.050, calibrated=True,    # effective in turns on the lab floor; the CAD says 48.4 mm
                            # Sensor B looks 5 degrees up: rrv2/robots/calibrate.py on the three captures of 2026-11-10
                            # (between -4.2 and -5.8). With the CAD's 0 the floor 0.3 m ahead read as a drop in 9 frames of 10.
                            tof_mounts={**TYPE_A.tof_mounts, 1: replace(TYPE_A.tof_mounts[1], pitch_deg=-5.0)}),
    "f0b239d9b4dc": TYPE_A,
    "b0f21aad4f7c": replace(TYPE_A, swap_sides=True, motor_sign_left=-1, motor_sign_right=1, encoder_sign_left=1,
                            encoder_sign_right=-1),
}


def profile_for(robot_id: str) -> Profile:
    profile = ROBOTS.get(robot_id, TYPE_A)
    return replace(profile, name=f"{profile.name} {robot_id[:4]}")
