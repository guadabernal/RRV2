"""Chassis/channel conversion for the existing drive interface."""
from __future__ import annotations

import math
from rrv2.config import Profile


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
