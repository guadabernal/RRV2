"""Checks that stop a robot driving itself, whatever the explorer wants.

These are the sensing and wheel rules of the old on-robot local safety, run on the
PC. The explorer in this folder handles walls and table edges by itself. If the PC
or the link dies, the firmware's 300 ms lease stops the motors.
"""
from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass
class SafetyConfig:
    state_stale_s: float = 0.4      # encoders older than this: the position is unknown
    tof_stale_s: float = 0.5        # a used ToF sensor older than this: the robot is blind
    stall_s: float = 2.0            # a wheel commanded to move but not moving for this long
    stall_fraction: float = 0.2     # "not moving" is under this share of the command
    stall_min_mps: float = 0.03     # slower commands are not judged: the inner wheel of an arc


class Safety:
    def __init__(self, profile, cfg: SafetyConfig | None = None):
        self.profile = profile
        self.cfg = cfg or SafetyConfig()
        self.previous = None
        self.stalled_since = {}

    def wheel_speeds(self, state: dict, now: float):
        """Measured chassis wheel speeds in m/s since the last call, or None on the first."""
        counts = state["encoder_left"], state["encoder_right"]
        previous, self.previous = self.previous, (now, counts)
        if previous is None or now <= previous[0]:
            return None
        p = self.profile
        metres = math.pi * p.wheel_diameter_m / (now - previous[0])
        return ((counts[0] - previous[1][0]) * p.encoder_sign_left * metres / p.counts_per_rev_left,
                (counts[1] - previous[1][1]) * p.encoder_sign_right * metres / p.counts_per_rev_right)

    def check(self, state: dict | None, state_age: float, tof_ages, commanded, now: float) -> str | None:
        """`commanded` is the (left, right) speed in m/s sent last. Returns why to stop, or None."""
        cfg = self.cfg
        if state is None or state_age > cfg.state_stale_s:
            return "encoder data stale"
        if any(age > cfg.tof_stale_s for age in tof_ages):
            return "ToF data stale"
        measured = self.wheel_speeds(state, now)
        if measured is None:
            return None
        for name, target, actual in zip(("left", "right"), commanded, measured):
            moving = abs(target) < cfg.stall_min_mps or actual * target > 0 and abs(actual) >= cfg.stall_fraction * abs(target)
            if moving:
                self.stalled_since.pop(name, None)
            elif now - self.stalled_since.setdefault(name, now) >= cfg.stall_s:
                return f"{name} wheel stalled"
        return None
