"""Checks that run every step, whatever the plan says.

- Stale data and stalled wheels: main/autonomy's Safety.
- Something in the way: any obstacle point the robot is closing on that would come inside its
  outline, from every zone of every sensor and from what it saw in the last 30 s (World.hazards),
  so a thing that has slipped out of the sensors' view beside the robot still stops it. The
  robot hit a wall end exactly that way on 2026-11-10 (phase2_plan.md).
- Tilt: a robot tilted more than a few degrees is against something. Its floor readings mean
  nothing then, so the edge detector is not asked.
- An edge of the floor ahead: main/autonomy's CliffDetector, on a level robot.

The outline is the circle of the robot's footprint radius. With the chassis outline from the CAD
this could also check turning in place; a circle turns freely wherever it stands.
"""
from __future__ import annotations

import math

import numpy as np

from autonomy.explorer import CliffDetector, config_for
from autonomy.safety import Safety

STOP_MARGIN_M = 0.01    # something that would come this close to the outline...
AHEAD_M = 0.04          # ...within this much more travel stops the robot
MIN_POINTS = 2          # ...if at least this many points say so
INSIDE_M = 0.02         # a remembered point this far inside the outline is where the robot now stands: forgotten


class Guard:
    def __init__(self, profile):
        self.cfg = config_for(profile)
        self.safety = Safety(profile)
        self.cliff = CliffDetector(self.cfg)
        self.radius = profile.footprint_radius_m
        self.roles = {role: i for role, i in (("left", self.cfg.sensor_left), ("center", self.cfg.sensor_center),
                                              ("right", self.cfg.sensor_right)) if i >= 0}

    def in_way(self, pose, hazards: np.ndarray, toward=None, reach_m: float = AHEAD_M) -> int:
        """How many obstacle points (shared frame) the robot would close on and come within the
        margin of, going `reach_m` straight toward the point `toward` (default: straight ahead)."""
        if not len(hazards):
            return 0
        x, y, heading = pose
        if toward is not None:
            heading = math.atan2(toward[1] - y, toward[0] - x)
        c, s = math.cos(heading), math.sin(heading)
        along = c * (hazards[:, 0] - x) + s * (hazards[:, 1] - y)
        across = -s * (hazards[:, 0] - x) + c * (hazards[:, 1] - y)
        now = np.hypot(along, across)
        closest = np.hypot(along - np.clip(along, 0.0, reach_m), across)
        return int(((closest < self.radius + STOP_MARGIN_M) & (now - closest > 0.002) & (now > self.radius - INSIDE_M)).sum())

    def clear_to(self, pose, hazards: np.ndarray, aim) -> bool:
        """Nothing in the way of driving straight from where the robot is to `aim`."""
        return self.in_way(pose, hazards, aim, math.hypot(aim[0] - pose[0], aim[1] - pose[1])) < MIN_POINTS

    def check(self, robot, pose, hazards: np.ndarray, tilted: bool, commanded, now: float) -> dict:
        """stop: why the robot must stop for good, or None; learning: the floor is still being
        learned; contact: tilted against something; cliff / blocked: the floor ends, or something
        is in the way, ahead."""
        ages = [now - robot.tof[i][1] if i in robot.tof else float("inf") for i in self.roles.values()]
        stop = self.safety.check(robot.state, now - robot.state_at, ages, commanded, now)
        if tilted:
            cliff = dict(self.cliff.verdict(), any=False)
        else:
            cliff = self.cliff.update({role: robot.tof[i][0] if i in robot.tof else None for role, i in self.roles.items()}, now)
        return dict(stop=stop, learning=cliff["learning"], contact=tilted, cliff=cliff["active"] and cliff["any"],
                    blocked=self.in_way(pose, hazards) >= MIN_POINTS)
