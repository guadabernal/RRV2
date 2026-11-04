"""Runs the explorer on one robot: read the sensors, ask the explorer, check safety, drive."""
from __future__ import annotations

import threading
import time

from autonomy.explorer import ExploreConfig, Explorer, config_for, sector_ranges_mm
from autonomy.safety import Safety

STEP_S = 0.1
START_TIMEOUT_S = 4.0


def inputs(robot, cfg: ExploreConfig, now: float):
    """(ranges, sensor ages, frames) for Explorer.step, from the robot's latest ToF frames."""
    used = [i for i in (cfg.sensor_left, cfg.sensor_center, cfg.sensor_right) if i >= 0]
    latest = lambda i: robot.tof[i][0] if i in robot.tof else None  # noqa: E731
    frames = dict(left=latest(cfg.sensor_left), center=latest(cfg.sensor_center), right=latest(cfg.sensor_right))
    left, centre, right = (sector_ranges_mm(frames[k], cfg) for k in ("left", "center", "right"))
    if cfg.sensor_center >= 0:
        front = centre[1]
    else:   # two angled sensors only: their inner thirds cover straight ahead
        inner = [v for v in (left[2], right[0]) if v is not None]
        front = min(inner) if inner else None
    ranges = dict(front=front, front_left=left[1], front_right=right[1], left=left[0], right=right[2])
    ages = tuple(now - robot.tof[i][1] if i in robot.tof else float("inf") for i in used)
    return ranges, ages, frames


class Pilot:
    """`pose` is a callable returning the robot's current Pose. Stops by itself; see `reason`."""

    def __init__(self, fleet, robot, pose, config: ExploreConfig | None = None):
        if not robot.profile.calibrated:
            raise ValueError(f"{robot.profile.name} is not calibrated: set its signs in analysis/profiles.py")
        self.fleet, self.robot, self.pose = fleet, robot, pose
        self.cfg = config or config_for(robot.profile)
        self.safety = Safety(robot.profile)
        self.explorer = Explorer(self.cfg, robot.profile.track_width_m, time.monotonic())
        self.reason = ""
        self.running = True
        self.commanded = (0.0, 0.0)
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def stop(self, reason: str = "stopped"):
        self.reason = self.reason or reason
        self.running = False

    def status(self) -> dict:
        e = self.explorer
        return dict(running=self.running, state=e.state, turns=e.turns, backups=e.backups, cliffs=e.cliffs,
                    reason=self.reason or e.reason, cliff=e.cliff.verdict() if e.cliff else None)

    def wait_for_sensors(self) -> bool:
        deadline = time.monotonic() + START_TIMEOUT_S
        while self.running and time.monotonic() < deadline:
            now = time.monotonic()
            if all(age <= self.cfg.stale_s for age in inputs(self.robot, self.cfg, now)[1]):
                return True
            time.sleep(STEP_S)
        return False

    def step(self, now: float):
        robot = self.robot
        reason = self.safety.check(robot.state, now - robot.state_at, inputs(robot, self.cfg, now)[1], self.commanded, now)
        if reason:
            self.stop(reason)
            return
        ranges, ages, frames = inputs(robot, self.cfg, now)
        pose = self.pose()
        forward, turn = self.explorer.step(ranges, ages, pose.heading_rad, (pose.x_m, pose.y_m), now, frames)
        if self.explorer.state == "stopped":
            self.stop(self.explorer.reason)
            return
        half = robot.profile.track_width_m / 2
        self.commanded = forward - turn * half, forward + turn * half
        if forward or turn:
            self.fleet.drive_speed(robot.id, *self.commanded)

    def run(self):
        try:
            if not self.wait_for_sensors():
                self.stop("no fresh frame from every sensor the explorer uses")
            while self.running and self.fleet.robots.get(self.robot.id) is self.robot:
                self.step(time.monotonic())
                time.sleep(STEP_S)
        except OSError:
            pass
        self.running = False
        self.reason = self.reason or "robot disconnected"
        try:
            self.fleet.stop(self.robot.id)
        except OSError:
            pass
