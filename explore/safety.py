"""Checks that run every step, whatever the plan says. Reuses main/autonomy's rules:
stale data and stalled wheels (Safety), table edges (CliffDetector), and a stop distance
in front taken from the raw ToF zones."""
from __future__ import annotations

from autonomy.explorer import CliffDetector, config_for, sector_ranges_mm
from autonomy.safety import Safety

STOP_MM = 70            # anything this close in front: do not drive forward


class Guard:
    def __init__(self, profile):
        self.cfg = config_for(profile)
        self.safety = Safety(profile)
        self.cliff = CliffDetector(self.cfg)
        self.roles = {role: i for role, i in (("left", self.cfg.sensor_left), ("center", self.cfg.sensor_center),
                                              ("right", self.cfg.sensor_right)) if i >= 0}

    def check(self, robot, commanded, now: float) -> dict:
        """stop: why the robot must stop, or None; learning: the floor is still being learned;
        cliff / blocked: the ground ends, or something is too close, ahead."""
        ages = [now - robot.tof[i][1] if i in robot.tof else float("inf") for i in self.roles.values()]
        stop = self.safety.check(robot.state, now - robot.state_at, ages, commanded, now)
        frames = {role: robot.tof[i][0] if i in robot.tof else None for role, i in self.roles.items()}
        cliff = self.cliff.update(frames, now)
        ahead = []
        for role, frame in frames.items():      # the middle of each view, as main/autonomy/pilot.py does
            if frame:
                ahead.append(sector_ranges_mm(frame, self.cfg)[1])
        blocked = any(mm is not None and mm < STOP_MM for mm in ahead)
        return dict(stop=stop, learning=cliff["learning"], cliff=cliff["active"] and cliff["any"], blocked=blocked)
