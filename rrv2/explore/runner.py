"""One robot's part of the mission, twenty times a second.

learn -> spin -> wait -> follow -> look -> wait ... with hold (another robot in the way) and
recover (something in the way, an edge ahead, or the robot tilted against something). The
Mission decides targets and paths; this drives.

On a route (route.py) it is learn -> route -> done instead: each leg a straight line from the
waypoint before, driven through without stopping. Pure pursuit is given one leg at a time, so it
cannot cut a corner; at a waypoint more than 15 degrees off the new leg it turns in place until within 5. A robot
counts a waypoint reached when it is within ROUTE_ARRIVE_M of it or has passed it, and records how
far off the leg it was there. It goes round nothing: something in the way, an edge, a tilt or
stuck wheels stop it where it is, with the reason, so every run either drives the same course or
says where it could not. It waits up to ROUTE_HOLD_S for a robot with priority to get out of the way.

Reaching the spot is not arriving. In look the robot turns to face what the target is for (the
unknown side of a frontier, or the doubtful thing of a look target), stands still, and waits
until the map has taken fresh frames from that view: the map normally drops frames from a
robot that is not moving, so it is told to take these (World.look). Only then does the target
count as arrived at or looked at; if the robot cannot face it or the frames never come, it failed.
The spin's pauses take their frames the same way.

A turn on the spot is asked for as a rate, and what counts is the rate the robot turns at, which
the IMU knows. When the robot turns at under TURN_LOW of what was asked, the wheels are driven
faster, up to TURN_MOST times, and eased back when it turns faster than asked. On 2026-11-12 the
wheels turned at the 12.5 mm/s asked and the robot hardly turned; at twice that, from the test
page, it turned.

A tilt is a contact only when it lasts: a wheel going over something small tilts the robot for
a moment, and the robot drives on. Its pose stands still while it is tilted and is found again
from what it sees once it is level (rrv2/sensing/mapper.py `_fix`).

A robot whose wheels turn while it does not move is stuck, whatever the reason (dust/analysis/replay.py).
Its pose stands still meanwhile, and it backs out and tries again as from a contact; three times
running and it stops and says so. On 2026-11-12 nothing noticed for 130 s.

In recover the robot backs straight out, over ground the map knows to be free and no farther
than ESCAPE_M (it has no rear sensors), and asks for a new plan. How far it has backed is the
larger of what the pose says and what the wheels turned: a tilted robot's pose stands still
(dust/analysis/replay.py), and the wheels cannot have carried it farther than they turned. Blocked
twice on the way to the same target, the target has failed.

The states say how the robot should move; drive() gets the wheels there gently. A wheel's speed
changes by at most ACCEL_MPS2 when speeding up and DECEL_MPS2 when slowing down, because a jump in
the command is what makes the wheels slip: on 2026-11-11 they turned twice what the robot did
in the 0.3 s after each jump and 1.6 times after that (run 11_10_2329). Only a stop
the guard asks for is not eased. Before any move, the guard is asked whether the robot's outline
has room for it (safety.py): driving on, backing out, and turning on the spot, where the tail
sweeps a wider circle than the wheels.

When nothing is heard from the robot (encoders, a sensor or the IMU gone stale) it stands still and
waits up to LINK_WAIT_S for the link to come back, and then carries on where it was: on 2026-11-16
every packet stopped for a second, twice, and the mission ended there. The firmware stops the
wheels by itself 300 ms after the last command it heard.

Every change of state, with its reason, and every change in what the guard says goes into the
capture, so a replay can tell why the robot did what it did (dust/analysis/replay.py).

In a dry run nothing is driven: push the robot to the spot and turn it to face the target by hand.
"""
from __future__ import annotations

import math
import threading
import time

from rrv2.explore.follow import FollowConfig, pure_pursuit
from rrv2.explore.route import foot, progress
from rrv2.sensing.odometry import wrap
from rrv2.explore.safety import Guard

STEP_S = 0.05
ACCEL_MPS2 = 0.10           # a wheel speeds up no faster than this: 0.6 s to cruising speed...
DECEL_MPS2 = 0.25           # ...and slows down no faster than this, unless the guard stops it
LEARN_TIMEOUT_S = 3.0       # CliffDetector learns the floor while standing still
LINK_WAIT_S = 5.0           # nothing heard from the robot: stand still this long before giving up
SPIN_RADS = 0.5             # slow: the wheels held this well on 2026-11-10
TURN_LOW, TURN_HIGH = 0.7, 1.1      # a turn on the spot at under / over this share of the rate asked: drive the wheels faster / slower
TURN_MOST = 2.5             # ...up to this many times the rate asked...
TURN_GAIN = 0.75            # ...changing by this much of it a second
TURN_SEEN_S = 0.5           # the rate the robot turns at is taken over this long
SPIN_STEP_DEG = 60.0        # turn this far, then stand still and take sharp frames: every stop and start is a chance to slip
SPIN_TOTAL_DEG = 380.0      # a full turn and a little overlap
SPIN_TIMEOUT_S = 60.0
HOLD_M = 0.35               # closer than this to a robot with a lower chip ID: wait for it
HOLD_S = 5.0                # then ask for a new plan that goes round it
BACKUP_MPS = 0.04
ESCAPE_M = 0.15             # back out at most this far
ESCAPE_SPARE_S = 1.5        # ...and for no longer than that takes at BACKUP_MPS, plus this for easing in and out
MAX_ESCAPES = 2             # blocked this many times on the way to one target: the target has failed
MAX_FAILURES = 3
LOOK_ALIGN_DEG = 10.0       # on arrival: turn until facing the target's unknown side this closely...
HOME_ALIGN_DEG = 3.0        # ...and at home, the way the robot faced at the start this closely
LOOK_TURN_S = 8.0           # ...giving up after this
LOOK_SETTLE_S = 0.5         # then stand still this long (the wheels ease to a stop first) before the frames count...
LOOK_FRAMES_S = 2.0         # ...and wait at most this long for the map to take them
ROUTE_ARRIVE_M = 0.01       # a waypoint this near, or passed, is reached
ROUTE_HOLD_S = 10.0         # on a route, give way to another robot this long, then stop


def eased(now: float, to: float) -> float:
    """One step of a wheel's speed from `now` toward `to`, m/s."""
    if now * to < 0 or abs(to) < abs(now):      # slowing down: to the new speed, or to a stop before turning the other way
        return math.copysign(max(abs(to) if now * to > 0 else 0.0, abs(now) - DECEL_MPS2 * STEP_S), now)
    return math.copysign(min(abs(to), abs(now) + ACCEL_MPS2 * STEP_S), to)


class Runner:
    def __init__(self, mission, robot, dry_run: bool, route=None):
        self.mission, self.robot, self.id = mission, robot, robot.id
        self.route = route              # [(x, y), ...] to drive through, or None to explore
        self.leg, self.leg_from, self.hold_since = 0, None, None    # on a route: the waypoint driven to, where its leg starts
        self.follow_route = FollowConfig(arrive_m=ROUTE_ARRIVE_M, turn_in_place_deg=15.0, aligned_deg=5.0)   # on the line, not round it
        self.fleet = mission.fleet
        self.dry_run = dry_run
        self.guard = Guard(robot.profile)
        self.follow = FollowConfig()
        self.follow_look = FollowConfig(arrive_m=0.04)      # a spot to look from is chosen for its distance: stand on it
        self.follow_home = FollowConfig(arrive_m=0.02)      # home is the start mark itself
        self.state, self.since, self.reason = "learn", time.monotonic(), ""
        self.running = True
        self.commanded = (0.0, 0.0)     # the wheel speeds sent last
        self.brake = False              # the guard wants the robot stopped: this step's stop is not eased
        self.in_way = False             # the guard said no to the last move asked of it
        self.turning = False            # the follower is in the middle of a turn in place
        self.boost = 1.0                # how much faster than asked turns on the spot are being driven
        self.headings = []              # (time, heading by the IMU) over the turn on the spot now under way
        self.moving = False
        self.driven_m = 0.0
        self.last_xy = None
        self.hazards = ()           # obstacle points near the robot, this step
        self.said = None            # what the guard said last, as recorded
        self.silent = None          # since when nothing has been heard from the robot
        self.failures = 0
        self.escapes, self.escape_xy = 0, None      # times it backed out on the way to the target at escape_xy
        self.back_from, self.back_room, self.back_wheels = None, 0.0, 0.0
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
            self.mission.record(runner=self.id, state=state, reason=reason)
            self.mission.notify(self.id, "stopped")     # the others are reassigned without it

    def status(self) -> dict:
        return dict(state=self.state, reason=self.reason, driven_m=round(self.driven_m, 2), running=self.running,
                    **(dict(leg=self.leg, legs=len(self.route)) if self.route is not None else {}))

    def enter(self, state: str):
        self.state, self.since, self.turning = state, time.monotonic(), False
        self.mission.record(runner=self.id, state=state, reason=self.reason)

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

    def sure_turn(self, turn: float) -> float:
        """The rate to drive the wheels at so that the robot turns on the spot at `turn`, by what the
        IMU has seen of this turn so far."""
        now, heading = time.monotonic(), self.mission.world.odometry_heading(self.id)
        if heading is None or (self.headings and self.headings[-1][2] * turn < 0):
            self.headings = []                      # no IMU, or the turn has changed direction
        if heading is None:
            return turn
        self.headings.append((now, heading, turn))
        while now - self.headings[0][0] > TURN_SEEN_S:
            self.headings.pop(0)
        then, was, _ = self.headings[0]
        if now - then >= 0.8 * TURN_SEEN_S:
            share = wrap(heading - was) / (now - then) / turn
            if share < TURN_LOW:
                self.boost = min(TURN_MOST, self.boost + TURN_GAIN * STEP_S)
            elif share > TURN_HIGH:
                self.boost = max(1.0, self.boost - TURN_GAIN * STEP_S)
        return turn * self.boost

    def drive(self, forward: float, turn: float):
        """Wheel speeds for this motion (m/s, rad/s), eased from the ones sent last."""
        if turn and not forward and not self.dry_run:
            turn = self.sure_turn(turn)
        else:
            self.headings = []
        half = self.robot.profile.track_width_m / 2
        want = (forward - turn * half, forward + turn * half)
        self.commanded = (0.0, 0.0) if self.brake else tuple(eased(now, to) for now, to in zip(self.commanded, want))
        self.brake = False
        if self.dry_run or not self.running:
            return
        if any(self.commanded):
            self.moving = self.fleet.drive_speed(self.id, *self.commanded)
        elif self.moving:
            self.fleet.stop(self.id)
            self.moving = False

    def blocked(self, pose, forward: float, turn: float) -> bool:
        """The robot's outline has no room to move like this."""
        self.in_way = not self.dry_run and self.guard.blocked(pose, self.hazards, forward, turn)
        return self.in_way

    def step(self, now: float) -> tuple[float, float]:
        world = self.mission.world
        pose = world.pose(self.id)
        if pose is None or not self.running:
            return 0.0, 0.0
        if self.last_xy is not None:
            self.driven_m += math.hypot(pose[0] - self.last_xy[0], pose[1] - self.last_xy[1])
        self.last_xy = pose[:2]
        check = None
        if not self.dry_run:
            self.hazards = world.hazards(self.id)
            check = self.guard.check(self.robot, pose, self.hazards, world.tilted(self.id), self.commanded, now)
            if check["stop"]:
                self.stop(check["stop"])
                return 0.0, 0.0
            if check["stale"]:
                self.silent = self.silent or now
                if now - self.silent > LINK_WAIT_S:
                    self.stop(check["stale"])
                self.say("waiting: " + check["stale"])
                self.brake = True
                return 0.0, 0.0
            if self.silent:         # heard again: the wait is not counted against what the robot was doing
                self.since, self.look_time, self.silent = self.since + now - self.silent, self.look_time + now - self.silent, None
        self.in_way = False
        stuck = bool(check) and self.state in ("follow", "look", "route") and world.stuck(self.id)
        leaning = bool(check) and world.leaning(self.id)    # tilted for a while: a bump under a wheel passes, and is driven on over
        if self.state == "route" and (leaning or stuck):      # a route goes round nothing: stop where it is
            if stuck:
                world.stuck(self.id, clear=True)
            return self.route_stop("tilted: against something" if leaning else "the wheels turn and the robot does not")
        if leaning and self.state not in ("learn", "recover"):
            self.reason = "tilted: against something"
            move = self.back_out(pose)
        elif stuck:             # hung on something, or a wheel off the floor: back out the way it came and try again
            self.reason = "the wheels turn and the robot does not"
            world.stuck(self.id, clear=True)
            move = self.back_out(world.pose(self.id))
        else:
            state = getattr(self, "_" + self.state, None)       # None: stopped from another thread meanwhile
            move = state(pose, check, now) if state else (0.0, 0.0)
        if check:
            self.say(", ".join(k for k, v in (("contact", leaning), ("bump", check["contact"] and not leaning), ("cliff", check["cliff"]),
                                              ("blocked", self.in_way), ("stuck", stuck)) if v) or "clear")
        return move

    def say(self, said: str):
        """What the guard says, into the capture whenever it changes."""
        if said != self.said:
            self.said = said
            self.mission.record(guard=self.id, verdict=said)

    # ---- states: each returns (forward m/s, turn rad/s) ----
    def _learn(self, pose, check, now):
        if self.route is not None:
            if self.dry_run or not check["learning"] or now - self.since > LEARN_TIMEOUT_S:
                self.enter("route")
        elif self.dry_run:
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
        if self.blocked(pose, 0.0, SPIN_RADS):      # the tail would sweep into something: explore with what it has seen
            self.reason, self.brake = "no room to turn all the way round", True
            self.mission.notify(self.id, "spun")
            self.enter("wait")
            return 0.0, 0.0
        return 0.0, SPIN_RADS

    def stand_and_look(self, now, at=None):
        """Call every step while standing still. After a moment to settle, the map takes fresh frames
        from here (of the thing at `at`, if the look is for one). None while that goes on, then True,
        or False if the frames never came."""
        world = self.mission.world
        if self.looking is None:
            self.looking, self.look_time = "settle", now + LOOK_SETTLE_S
        if self.looking == "settle":
            if now < self.look_time:
                return None
            world.look(self.id, at)
            self.mission.record(look=self.id)       # a replay lets the same frames in (dust/analysis/replay.py)
            self.looking, self.look_time = "frames", now + LOOK_FRAMES_S
        left = world.looking(self.id)
        if left and now < self.look_time:
            return None
        self.looking = None
        return not left

    def _wait(self, pose, check, now):
        plan = self.mission.plan
        if plan.version > self.plan_seen and self.id in plan.targets and plan.paths.get(self.id):
            self.reason = ""
            self.enter("follow")
        return 0.0, 0.0

    def _follow(self, pose, check, now):
        plan = self.mission.plan
        path = plan.paths.get(self.id)
        if self.id not in plan.targets or not path:
            self.enter("wait")
            return 0.0, 0.0
        target = plan.targets[self.id]
        if self.escape_xy is None or math.dist(self.escape_xy, target.xy) > 0.01:
            self.escapes, self.escape_xy = 0, target.xy
        if self.blocking_robot(pose):
            self.enter("hold")
            return 0.0, 0.0
        clear = None if self.dry_run else lambda aim: self.guard.clear_to(pose, self.hazards, aim)
        forward, turn, arrived = pure_pursuit(pose, path, self.follow_home if target.home else self.follow_look if target.look_at else self.follow,
                                              plan.tight.get(self.id, False), clear, self.turning)
        self.turning = bool(turn) and not forward
        if arrived:                 # at the spot: now face what the target is for and look
            self.plan_seen, self.target, self.looking = plan.version, target, None
            self.enter("look")
            return 0.0, 0.0
        if check and forward > 0 and check["cliff"]:
            self.reason = "edge ahead"
            return self.back_out(pose)
        if self.blocked(pose, forward, turn):
            self.reason = "something in the way" if forward else "no room to turn"
            return self.back_out(pose)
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
        """At the target's spot: face its unknown side (or the doubtful thing), then stand still until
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
            if abs(error) > math.radians(HOME_ALIGN_DEG if target.home else LOOK_ALIGN_DEG):
                if self.dry_run:
                    self.reason = "turn it by hand to face the target"
                    return 0.0, 0.0
                turn = math.copysign(SPIN_RADS, error)
                if self.blocked(pose, 0.0, turn):
                    self.reason, self.brake = "no room to turn to face the target", True
                    return self.failed()
                if now - self.since < LOOK_TURN_S:
                    return 0.0, turn
                self.reason = "could not turn to face the target"
                return self.failed()
        seen = self.stand_and_look(now, target.look_at) if aim else True
        if seen is None:
            return 0.0, 0.0
        if not seen:
            self.reason = "no fresh frames while looking"
            return self.failed()
        self.failures, self.reason = 0, ""
        if target.look_at:          # with the side it was looked at from, so the next look can take another, and whether a view reached it
            from_side = math.atan2(pose[1] - target.look_at[1], pose[0] - target.look_at[0])
            self.mission.notify(self.id, "looked", (*target.look_at, from_side, self.mission.world.look_reached(self.id)))
        else:
            self.mission.notify(self.id, "arrived", target.xy if aim else None)
        self.enter("wait")
        return 0.0, 0.0

    def _route(self, pose, check, now):
        """Drive the route's legs in turn. A waypoint reached, it goes into the capture with how far
        left of the leg the robot was there (negative: right)."""
        if self.leg_from is None:
            self.leg_from = self.mission.world.start_poses[self.id][:2]
        a, b = self.leg_from, self.route[self.leg]
        past, left = progress(pose, a, b)
        if math.dist(pose[:2], b) < ROUTE_ARRIVE_M or past >= 0:
            self.mission.record(waypoint=self.id, reached=self.leg + 1, of=len(self.route),
                                at=(round(pose[0], 3), round(pose[1], 3)), off_mm=round(1000 * left))
            self.leg, self.leg_from, self.turning = self.leg + 1, b, False
            if self.leg == len(self.route):
                self.brake = True
                self.stop("route finished", "done")
                return 0.0, 0.0
            a, b = b, self.route[self.leg]
        if self.blocking_robot(pose):
            self.hold_since = self.hold_since or now
            if now - self.hold_since > ROUTE_HOLD_S:
                return self.route_stop(f"another robot in the way for {ROUTE_HOLD_S:.0f} s")
            self.reason = "giving way to another robot"
            return 0.0, 0.0
        self.hold_since, self.reason = None, ""
        clear = None if self.dry_run else lambda aim: self.guard.clear_to(pose, self.hazards, aim)
        forward, turn, _ = pure_pursuit(pose, [foot(pose, a, b), b], self.follow_route, False, clear, self.turning)
        self.turning = bool(turn) and not forward
        if check and forward > 0 and check["cliff"]:
            return self.route_stop("edge ahead")
        if self.blocked(pose, forward, turn):
            return self.route_stop("something in the way" if forward else "no room to turn")
        return forward, turn

    def route_stop(self, why: str):
        """Off the route: stop here, saying why and where."""
        self.brake = True
        self.stop(f"{why}, on the way to waypoint {self.leg + 1} of {len(self.route)}")
        return 0.0, 0.0

    def back_out(self, pose):
        """Start backing out of where the robot is, as far as the map knows the ground behind is free."""
        self.back_from, self.brake = pose[:2], True
        self.back_wheels = self.mission.world.wheel_travel(self.id)
        self.back_room = 0.0 if self.dry_run else self.mission.world.room_behind(self.id, ESCAPE_M)
        self.enter("recover")
        return 0.0, 0.0

    def _recover(self, pose, check, now):
        backed = max(math.hypot(pose[0] - self.back_from[0], pose[1] - self.back_from[1]),
                     self.mission.world.wheel_travel(self.id) - self.back_wheels)
        in_time = now - self.since < self.back_room / BACKUP_MPS + ESCAPE_SPARE_S
        if backed < self.back_room and in_time and not self.blocked(pose, -BACKUP_MPS, 0.0):
            return -BACKUP_MPS, 0.0
        self.escapes += 1
        self.target = self.mission.plan.targets.get(self.id)
        if self.escapes >= MAX_ESCAPES or self.back_room < 0.02 or (check and check["contact"]):
            return self.failed()
        self.plan_seen = self.mission.plan.version      # backed out: try again on a new plan
        self.mission.notify(self.id, "blocked")
        self.enter("wait")
        return 0.0, 0.0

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
