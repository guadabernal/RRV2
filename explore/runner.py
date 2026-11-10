"""One robot's part of the mission, ten times a second.

learn -> spin -> wait -> follow -> look -> wait ... with hold (another robot in the way) and
recover (blocked or an edge ahead). The Mission decides targets and paths; this drives.

Reaching the spot is not arriving. In look the robot turns to face what the target is for (the
unknown side of a frontier, or the narrow opening of a look target), stands still, and waits
until the map has taken fresh frames from that view: the map normally drops frames from a
robot that is not moving, so it is told to take these (World.look). Only then does the target
count as arrived at or looked at; if the robot cannot face it or the frames never come, it failed.
The spin's pauses take their frames the same way.

In a dry run nothing is driven: push the robot to the spot and turn it to face the target by hand.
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
SPIN_STEP_DEG = 30.0        # turn this far, then stand still and take sharp frames
SPIN_TOTAL_DEG = 380.0      # a full turn and a little overlap
SPIN_TIMEOUT_S = 60.0
HOLD_M = 0.35               # closer than this to a robot with a lower chip ID: wait for it
HOLD_S = 5.0                # then ask for a new plan that goes round it
BACKUP_MPS = 0.04
BACKUP_M = 0.06             # never farther than the robot just drove forward: there are no rear sensors
MAX_FAILURES = 3
LOOK_ALIGN_DEG = 10.0       # on arrival: turn until facing the target's unknown side this closely...
LOOK_TURN_S = 8.0           # ...giving up after this
LOOK_SETTLE_S = 0.3         # then stand still this long before the frames count...
LOOK_FRAMES_S = 2.0         # ...and wait at most this long for the map to take them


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
        self.last_heading = None
        self.pausing = False        # the spin: standing still between steps
        self.target = None          # what the robot is looking for, in the look state
        self.looking = None         # stand_and_look: None, "settle" or "frames"...
        self.look_time = 0.0        # ...and when that step ends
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
        if self.pausing:
            if self.stand_and_look(now) is None:
                return 0.0, 0.0
            self.pausing, self.step_from = False, self.spun
        if self.spun - self.step_from >= math.radians(SPIN_STEP_DEG):
            self.pausing = True
            return 0.0, 0.0
        return 0.0, SPIN_RADS

    def stand_and_look(self, now):
        """Call every step while standing still. After a moment to settle, the map takes fresh frames
        from here. None while that goes on, then True, or False if the frames never came."""
        world = self.mission.world
        if self.looking is None:
            self.looking, self.look_time = "settle", now + LOOK_SETTLE_S
        if self.looking == "settle":
            if now < self.look_time:
                return None
            world.look(self.id)
            self.mission.record(look=self.id)       # a replay lets the same frames in (analysis/replay.py)
            self.looking, self.look_time = "frames", now + LOOK_FRAMES_S
        left = world.looking(self.id)
        if left and now < self.look_time:
            return None
        self.looking = None
        return not left

    def _wait(self, pose, check, now):
        plan = self.mission.plan
        if plan.version > self.plan_seen and self.id in plan.targets and plan.paths.get(self.id):
            self.forward_m, self.reason = 0.0, ""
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
        if arrived:                 # at the spot: now face what the target is for and look
            self.plan_seen, self.target, self.looking = plan.version, plan.targets[self.id], None
            self.enter("look")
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
        """At the target's spot: face its unknown side (or the narrow opening), then stand still until
        the map has fresh frames of it. A target sent by hand has nothing to face."""
        target = self.target
        aim = target.look_at or target.face
        current = self.mission.plan.targets.get(self.id)
        if self.looking is None and (current is None or math.dist(current.xy, target.xy) > 0.01):
            self.reason = ""        # the plan moved on while it was turning: nothing to look at here any more
            self.enter("wait")
            return 0.0, 0.0
        if aim and self.looking is None:
            error = wrap(math.atan2(aim[1] - pose[1], aim[0] - pose[0]) - pose[2])
            if abs(error) > math.radians(LOOK_ALIGN_DEG):
                if self.dry_run:
                    self.reason = "turn it by hand to face the target"
                    return 0.0, 0.0
                if now - self.since < LOOK_TURN_S:
                    return 0.0, math.copysign(SPIN_RADS, error)
                self.reason = "could not turn to face the target"
                return self.failed()
        seen = self.stand_and_look(now) if aim else True
        if seen is None:
            return 0.0, 0.0
        if not seen:
            self.reason = "no fresh frames while looking"
            return self.failed()
        self.failures, self.reason = 0, ""
        if target.look_at:
            self.mission.notify(self.id, "looked", target.look_at)
        else:
            self.mission.notify(self.id, "arrived", target.xy if aim else None)
        self.enter("wait")
        return 0.0, 0.0

    def _recover(self, pose, check, now):
        if self.backed_m < min(BACKUP_M, self.forward_m) and now - self.since < 4.0:
            return -BACKUP_MPS, 0.0
        self.target = self.mission.plan.targets.get(self.id)
        return self.failed()

    def failed(self):
        """The target was not reached or not seen: tell the Mission, and stop after too many in a row."""
        self.failures += 1
        self.plan_seen = self.mission.plan.version
        target = self.target
        if target and target.look_at:
            self.mission.notify(self.id, "look failed", target.look_at)
        else:       # a target sent by hand carries no place: it is not a frontier to try again
            self.mission.notify(self.id, "failed", target.xy if target and target.utility is not None else None)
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
