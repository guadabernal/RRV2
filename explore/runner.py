"""One robot's part of the mission, ten times a second.

learn -> spin -> wait -> follow -> wait ... with hold (another robot in the way),
recover (blocked or an edge ahead) and look (at a look target: face the frontier the planner
cannot reach and hold still). The Mission decides targets and paths; this drives.
In a dry run nothing is driven: the robot can be pushed by hand and arrivals still count.
"""
from __future__ import annotations

import math
import threading
import time

from follow import FollowConfig, pure_pursuit, wrap
from safety import Guard

STEP_S = 0.1
LEARN_TIMEOUT_S = 3.0       # CliffDetector learns the floor while standing still
SPIN_RADS = 0.5
SPIN_STEP_DEG = 30.0        # turn this far, then stand still so the frames are sharp
SPIN_PAUSE_S = 0.4
SPIN_TOTAL_DEG = 380.0      # a full turn and a little overlap
SPIN_TIMEOUT_S = 60.0
HOLD_M = 0.35               # closer than this to a robot with a lower chip ID: wait for it
HOLD_S = 5.0                # then ask for a new plan that goes round it
BACKUP_MPS = 0.04
BACKUP_M = 0.06             # never farther than the robot just drove forward: there are no rear sensors
MAX_FAILURES = 3
LOOK_ALIGN_DEG = 10.0       # a look target: turn until facing the frontier this closely...
LOOK_PAUSE_S = 1.0          # ...then stand still this long so every sensor gets sharp frames
LOOK_TURN_S = 8.0           # give up turning after this, and look from where it is


class Runner:
    def __init__(self, mission, robot, dry_run: bool):
        self.mission, self.robot, self.id = mission, robot, robot.id
        self.fleet = mission.fleet
        self.dry_run = dry_run
        self.guard = Guard(robot.profile)
        self.follow = FollowConfig()
        self.state, self.since, self.reason = "learn", time.monotonic(), ""
        self.running = True
        self.commanded = (0.0, 0.0)
        self.moving = False
        self.driven_m = self.forward_m = self.backed_m = 0.0
        self.last_xy = None
        self.failures = 0
        self.plan_seen = -1         # plan version when this robot last arrived, failed or gave way
        self.spun = self.step_from = 0.0
        self.last_heading = self.pause_until = None
        self.look_at = self.look_until = None
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def stop(self, reason: str = "stopped", state: str = "stopped"):
        if self.running:
            self.reason, self.state, self.running = reason, state, False
            self.mission.notify(self.id, "stopped")     # the others are reassigned without it

    def status(self) -> dict:
        return dict(state=self.state, reason=self.reason, driven_m=round(self.driven_m, 2), running=self.running)

    def enter(self, state: str):
        self.state, self.since = state, time.monotonic()

    def run(self):
        try:
            while self.running:
                if self.fleet.robots.get(self.id) is not self.robot:
                    self.stop("robot disconnected")
                    break
                self.drive(*self.step(time.monotonic()))
                time.sleep(STEP_S)
        except OSError as error:
            self.stop(f"link error: {error}")
        finally:
            if self.moving:
                try:
                    self.fleet.stop(self.id)
                except OSError:
                    pass

    def drive(self, forward: float, turn: float):
        half = self.robot.profile.track_width_m / 2
        self.commanded = (forward - turn * half, forward + turn * half)
        if self.dry_run or not self.running:
            return
        if forward or turn:
            self.moving = self.fleet.drive_speed(self.id, *self.commanded)
        elif self.moving:
            self.fleet.stop(self.id)
            self.moving = False

    def step(self, now: float) -> tuple[float, float]:
        pose = self.mission.world.pose(self.id)
        if pose is None:
            return 0.0, 0.0
        self.odometer(pose)
        check = None
        if not self.dry_run:
            check = self.guard.check(self.robot, self.commanded, now)
            if check["stop"]:
                self.stop(check["stop"])
                return 0.0, 0.0
        return getattr(self, "_" + self.state)(pose, check, now)

    def odometer(self, pose):
        if self.last_xy is not None:
            moved = math.hypot(pose[0] - self.last_xy[0], pose[1] - self.last_xy[1])
            self.driven_m += moved
            if sum(self.commanded) > 0:
                self.forward_m += moved
            elif sum(self.commanded) < 0:
                self.backed_m += moved
        self.last_xy = pose[:2]

    # ---- states: each returns (forward m/s, turn rad/s) ----
    def _learn(self, pose, check, now):
        if self.dry_run:
            self.mission.notify(self.id, "spun")
            self.enter("wait")
        elif not check["learning"] or now - self.since > LEARN_TIMEOUT_S:
            self.enter("spin")
        return 0.0, 0.0

    def _spin(self, pose, check, now):
        heading = self.mission.world.odometry_heading(self.id)
        if self.last_heading is not None:
            self.spun += abs(wrap(heading - self.last_heading))
        self.last_heading = heading
        if self.spun >= math.radians(SPIN_TOTAL_DEG):
            self.mission.notify(self.id, "spun")
            self.enter("wait")
            return 0.0, 0.0
        if now - self.since > SPIN_TIMEOUT_S:
            self.stop("the spin did not finish: check the wheels and odometry")
            self.mission.notify(self.id, "spun")
            return 0.0, 0.0
        if self.pause_until is not None:
            if now < self.pause_until:
                return 0.0, 0.0
            self.pause_until, self.step_from = None, self.spun
        if self.spun - self.step_from >= math.radians(SPIN_STEP_DEG):
            self.pause_until = now + SPIN_PAUSE_S
            return 0.0, 0.0
        return 0.0, SPIN_RADS

    def _wait(self, pose, check, now):
        plan = self.mission.plan
        if plan.version > self.plan_seen and self.id in plan.targets and plan.paths.get(self.id):
            self.forward_m = 0.0
            self.enter("follow")
        return 0.0, 0.0

    def _follow(self, pose, check, now):
        plan = self.mission.plan
        path = plan.paths.get(self.id)
        if self.id not in plan.targets or not path:
            self.enter("wait")
            return 0.0, 0.0
        if self.blocking_robot(pose):
            self.enter("hold")
            return 0.0, 0.0
        forward, turn, arrived = pure_pursuit(pose, path, self.follow)
        if arrived:
            self.failures, self.reason, self.plan_seen = 0, "", plan.version
            target = plan.targets.get(self.id)
            if target and target.look_at:
                self.look_at, self.look_until = target.look_at, None
                self.enter("look")
                return 0.0, 0.0
            self.mission.notify(self.id, "arrived")
            self.enter("wait")
            return 0.0, 0.0
        if check and forward > 0 and (check["blocked"] or check["cliff"]):
            self.reason = "edge ahead" if check["cliff"] else "obstacle ahead"
            self.backed_m = 0.0
            self.enter("recover")
            return 0.0, 0.0
        return forward, turn

    def _hold(self, pose, check, now):
        if not self.blocking_robot(pose):
            self.enter("follow")
        elif now - self.since > HOLD_S:
            self.plan_seen = self.mission.plan.version
            self.mission.notify(self.id, "blocked")
            self.enter("wait")
        return 0.0, 0.0

    def _look(self, pose, check, now):
        """At a spot near frontier the planner cannot reach: face it, then hold still while the map updates."""
        if self.look_until is None:
            error = wrap(math.atan2(self.look_at[1] - pose[1], self.look_at[0] - pose[0]) - pose[2])
            if not self.dry_run and abs(error) > math.radians(LOOK_ALIGN_DEG) and now - self.since < LOOK_TURN_S:
                return 0.0, math.copysign(SPIN_RADS, error)
            self.look_until = now + LOOK_PAUSE_S
        if now < self.look_until:
            return 0.0, 0.0
        self.plan_seen = self.mission.plan.version
        self.mission.notify(self.id, "looked", self.look_at)
        self.enter("wait")
        return 0.0, 0.0

    def _recover(self, pose, check, now):
        if self.backed_m < min(BACKUP_M, self.forward_m) and now - self.since < 4.0:
            return -BACKUP_MPS, 0.0
        self.failures += 1
        self.plan_seen = self.mission.plan.version
        target = self.mission.plan.targets.get(self.id)
        if target and target.look_at:
            self.mission.notify(self.id, "look failed", target.look_at)
        else:
            self.mission.notify(self.id, "failed", target.xy if target else None)
        if self.failures >= MAX_FAILURES:
            self.stop(f"{self.reason}, {MAX_FAILURES} times in a row")
        else:
            self.enter("wait")
        return 0.0, 0.0

    def blocking_robot(self, pose) -> bool:
        """Another robot is close and has priority (lower chip ID)."""
        for other, xy in self.mission.world.poses().items():
            if other < self.id and math.hypot(xy[0] - pose[0], xy[1] - pose[1]) < HOLD_M:
                return True
        return False
