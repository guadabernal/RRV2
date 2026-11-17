"""Checks that run every step, whatever the plan says.

- Stale data and stalled wheels: main/autonomy's Safety. And a stale IMU: without it the pose
  stands still while the robot does not. Stale data is a reason to stand still and wait, not to
  stop for good: the link stalls for a second now and then (the runner decides how long to wait).
- Something in the way: any obstacle point the robot's outline is closing on and would touch,
  moving as it is told to (ahead, back, on an arc, or turning on the spot, where the long tail
  sweeps round), from every zone of every sensor and from what it saw in the last 30 s
  (World.hazards), so a thing that has slipped out of the sensors' view beside the robot still
  stops it. The robot hit a wall end exactly that way on 2026-11-10 (phase2_plan.md).
- Tilt: a robot tilted more than a few degrees has floor readings that mean nothing, so the edge
  detector is not asked. Tilted for more than a moment, it is against something (the runner asks
  World.leaning); a tilt that passes was a bump under a wheel.
- An edge of the floor ahead: main/autonomy's CliffDetector, on a level robot.

The outline is the profile's (analysis/profiles.py `outline_m`: the chassis' reach in evenly spaced
directions, from the CAD), or the footprint circle for a robot without one.
"""
from __future__ import annotations

import math

import numpy as np

from autonomy.explorer import CliffDetector, config_for
from autonomy.safety import Safety

IMU_STALE_S = 0.5       # no IMU sample for this long stops a robot that has one
STOP_MARGIN_M = 0.01    # something that would come this close to the outline...
AHEAD_M = 0.04          # ...within this much more travel...
TURN_AHEAD = math.radians(20)   # ...or this much more turning, whichever comes first, stops the robot
SWEEP_M, SWEEP_RAD = 0.01, math.radians(4)  # the motion is checked in steps no longer than these
MIN_POINTS = 2          # ...if at least this many points say so
INSIDE_M = 0.02         # a remembered point this far inside the outline is where the robot now stands: forgotten


class Guard:
    def __init__(self, profile):
        self.cfg = config_for(profile)
        self.safety = Safety(profile)
        self.cliff = CliffDetector(self.cfg)
        reach = profile.outline_m or (profile.footprint_radius_m,) * 16
        angles = 2 * math.pi * np.arange(len(reach)) / len(reach)
        self.normals, self.reach = np.stack([np.cos(angles), np.sin(angles)], axis=1), np.array(reach)
        self.roles = {role: i for role, i in (("left", self.cfg.sensor_left), ("center", self.cfg.sensor_center),
                                              ("right", self.cfg.sensor_right)) if i >= 0}

    def outside(self, points: np.ndarray) -> np.ndarray:
        """How far outside the outline each point is (robot's frame: x ahead, y left); negative inside."""
        return (points @ self.normals.T - self.reach).max(axis=1)

    def in_way(self, pose, hazards: np.ndarray, forward: float = 1.0, turn: float = 0.0, reach_m: float = AHEAD_M) -> int:
        """How many obstacle points (shared frame) the outline would close on and come within the margin
        of, moving at `forward` m/s and `turn` rad/s (only their ratio and signs matter) for `reach_m`
        of travel or TURN_AHEAD of turning, whichever comes first."""
        if not len(hazards) or not (forward or turn):
            return 0
        x, y, heading = pose
        c, s = math.cos(heading), math.sin(heading)
        dx, dy = hazards[:, 0] - x, hazards[:, 1] - y
        body = np.stack([c * dx + s * dy, -s * dx + c * dy], axis=1)
        near = np.hypot(body[:, 0], body[:, 1]) < self.reach.max() + reach_m + 0.05     # the only points it could come to
        if not turn:
            near &= np.abs(body[:, 1]) < self.reach.max() + 0.02
        body = body[near]
        if not len(body):
            return 0
        time = min(reach_m / abs(forward) if forward else math.inf, TURN_AHEAD / abs(turn) if turn else math.inf)
        steps = max(1, math.ceil(max(abs(forward) * time / SWEEP_M, abs(turn) * time / SWEEP_RAD)))
        now = self.outside(body)
        least = now.copy()
        for k in range(1, steps + 1):       # the points, seen from the robot as it moves along its arc
            t = time * k / steps
            a = turn * t
            mx, my = (forward * t, 0.0) if abs(a) < 1e-6 else (forward / turn * math.sin(a), forward / turn * (1 - math.cos(a)))
            px, py = body[:, 0] - mx, body[:, 1] - my
            ca, sa = math.cos(a), math.sin(a)
            np.minimum(least, self.outside(np.stack([ca * px + sa * py, -sa * px + ca * py], axis=1)), out=least)
        return int(((least < STOP_MARGIN_M) & (now - least > 0.002) & (now > -INSIDE_M)).sum())

    def blocked(self, pose, hazards: np.ndarray, forward: float, turn: float) -> bool:
        """Something is in the way of moving like that."""
        return self.in_way(pose, hazards, forward, turn) >= MIN_POINTS

    def clear_to(self, pose, hazards: np.ndarray, aim) -> bool:
        """Nothing in the way of driving straight to `aim`, once the robot faces it."""
        facing = (pose[0], pose[1], math.atan2(aim[1] - pose[1], aim[0] - pose[0]))
        return self.in_way(facing, hazards, reach_m=math.hypot(aim[0] - pose[0], aim[1] - pose[1])) < MIN_POINTS

    def check(self, robot, pose, hazards: np.ndarray, tilted: bool, commanded, now: float) -> dict:
        """stop: why the robot must stop for good, or None; stale: what has not been heard from the
        robot for too long, or None; learning: the floor is still being learned; contact: tilted;
        cliff: the floor ends ahead."""
        ages = [now - robot.tof[i][1] if i in robot.tof else float("inf") for i in self.roles.values()]
        stop = self.safety.check(robot.state, now - robot.state_at, ages, commanded, now)
        if not stop and robot.profile.has_imu and now - robot.imu_at > IMU_STALE_S:
            stop = "IMU data stale"
        stale = stop if stop and stop.endswith("stale") else None
        if tilted:
            cliff = dict(self.cliff.verdict(), any=False)
        else:
            cliff = self.cliff.update({role: robot.tof[i][0] if i in robot.tof else None for role, i in self.roles.items()}, now)
        return dict(stop=None if stale else stop, stale=stale, learning=cliff["learning"], contact=tilted,
                    cliff=cliff["active"] and cliff["any"])
