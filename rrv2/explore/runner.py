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
says where it could not. It waits up to ROUTE_HOLD_S for a robot in its way to get out of it.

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

A robot whose wheels turn while it does not move is stuck, whatever the reason (rrv2/sensing/mapper.py `_stuck`).
Its pose stands still meanwhile, and it backs out and tries again as from a contact; three times
running and it stops and says so. On 2026-11-12 nothing noticed for 130 s.

In recover the robot backs straight out, over ground the map knows to be free and no farther
than ESCAPE_M (it has no rear sensors), and asks for a new plan. How far it has backed is the
larger of what the pose says and what the wheels turned: a tilted robot's pose stands still
(rrv2/sensing/mapper.py), and the wheels cannot have carried it farther than they turned. Blocked
twice on the way to the same target, the target has failed.

The states say how the robot should move; drive() gets the wheels there gently. A wheel's speed
changes by at most ACCEL_MPS2 when speeding up and DECEL_MPS2 when slowing down, because a jump in
the command is what makes the wheels slip: on 2026-11-11 they turned twice what the robot did
in the 0.3 s after each jump and 1.6 times after that (run 11_10_2329). Only a stop
the guard asks for is not eased. Before any move, the guard is asked whether the robot's outline
has room for it (safety.py): driving on, backing out, and turning on the spot, where the tail
sweeps a wider circle than the wheels.

What is sent is what the guard has passed. Where the wheels can get there gently they are sent the
motion asked for, only slower or faster (`shaped`): the same turn for the same travel, so the
robot starts along its arc and stops along it. Where they cannot (told to turn on the spot while
driving on, the eased wheels drive on for a moment) each wheel is eased by itself, and that
in-between motion is put to the guard as well: with no room for it, the robot stops instead.

Other robots are in the guard's way in every state (safety.py `peer_points`): following, turning
to look, the spin, backing out, a route. Something in the way is backed away from and counts
against the target; a robot in the way is waited for (hold), with nothing counted against the
target. Two robots in each other's way do not both go round at once: the one with the higher chip
ID asks for a plan round the other after HOLD_S, the other only after three times that.

A robot that sees an IR emitter, with tracking asked at Start (irhold.py), turns on the spot until the emitter is straight ahead,
in the middle of the forward sensor's view (within TRACK_CENTRED_DEG), watches it from there for the time
asked at Start, and carries on. The way to the emitter is kept as a heading by the IMU and renewed by every
frame that shows it lit, so the robot keeps turning through the dark of a flashing scheme. With an approach
distance asked, it then creeps forward until what is ahead is that near, as far as the guard lets it. A
track ends when it has watched, when nothing has been lit for TRACK_LOST_S, or after TRACK_MOST_S whatever
happens; then no pulse starts another for TRACK_REST_S, so the robot gets on with the map, and an emitter
already watched is not turned to again from much the same side (TRACK_SAME_DEG). Each track goes into the
capture: where the robot stood, which way the emitter was, and how far off the thing straight ahead was.

With the LEDs' code book given at Start the light is read while it is watched (irhold.py, with no clock shared
with the emitter). A track then ends once its LED is read and has been watched a whole word, not after the whole watch, and a
light that has been watched long enough to read and follows no LED's pattern is left. An LED once read is
turned to again only along a bearing TRACK_SAME_DEG or more from those it was watched along: what places an
LED is seeing it from different sides, not many frames from one. How far off it is comes from how bright it
looks (TRACK_RISE_AT_1M) where that is nearer than the range ahead: the ToF ranges through a clear vine.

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
from rrv2.explore.safety import Guard, peer_points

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
HOLD_S = 5.0                # a robot with a lower chip ID in the way for this long: ask for a plan that goes round it
HOLD_LAST = 3               # ...and this many times as long for one with a higher chip ID, which goes round first
BACKUP_MPS = 0.04
INCH_M = 0.03               # ...or, with no known room behind, this far forward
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
TRACK_RADS = 0.4            # turning to an IR emitter: slower than the spin, the view must not smear
TRACK_CENTRED_DEG = 4.0     # the emitter this near straight ahead is centred: under a zone (5.6 degrees)
TRACK_FRESH_S = 1.0         # a pulse this recent starts a track
TRACK_LOST_S = 8.0          # nothing lit for this long: the emitter has stopped, or something is in the way
TRACK_MOST_S = 45.0         # a track takes no longer than this, whatever it sees
TRACK_REST_S = 12.0         # after a track no pulse starts another for this long
TRACK_STUCK_S = 4.0         # no room to turn to it for this long: leave it
TRACK_SPOT_M = 0.12         # a pulse from within this of an emitter already watched is that emitter...
TRACK_SAME_DEG = 40.0       # ...and is passed over when seen from within this of a side it was watched from
TRACK_NAMED_S = 2.0         # an LED that has been read is watched this long, centred and still, for its bearing, and a whole word at
                            # least: in less, the light of six LEDs flashing at once cannot be shared out among them (leds.py `_unmix`:
                            # 2 s of 300 ms bits is enough one time in four, 3 s nearly always, a word always). Then the robot goes on
TRACK_RISE_AT_1M = 100.0    # kcps/SPAD an LED puts in the zone that looks at it from 1 m, falling as the square of the distance
                            # (12_14 runs, shape/data/notes.md): how far off a watched LED is, where the ToF ranges through the vine
TRACK_CREEP_MPS = 0.03      # approaching it, when asked
TRACK_FAR_M = 1.5           # an emitter is not looked for farther off than this when matching it to one watched


def eased(now: float, to: float) -> float:
    """One step of a wheel's speed from `now` toward `to`, m/s."""
    if now * to < 0 or abs(to) < abs(now):      # slowing down: to the new speed, or to a stop before turning the other way
        return math.copysign(max(abs(to) if now * to > 0 else 0.0, abs(now) - DECEL_MPS2 * STEP_S), now)
    return math.copysign(min(abs(to), abs(now) + ACCEL_MPS2 * STEP_S), to)


def shaped(now: tuple, to: tuple) -> tuple:
    """One step of the two wheels' speeds from `now` toward `to`, m/s. The motion asked for, slower or
    faster as the wheels' easing allows (both wheels in the proportion of `to`), where there is such
    a step; to a stop, both wheels together in the proportion they have. Otherwise each wheel is
    eased by itself, and what the robot does meanwhile is neither motion: drive() asks the guard."""
    up, down = ACCEL_MPS2 * STEP_S, DECEL_MPS2 * STEP_S
    if not any(to):
        top = max(abs(now[0]), abs(now[1]))
        k = max(0.0, 1 - down / top) if top else 0.0
        return now[0] * k, now[1] * k
    least, most = 0.0, math.inf      # the multiples of `to` both wheels can be at next step
    for n, t in zip(now, to):
        a, b = (max(0.0, n - down), n + up) if n > 0 else (n - up, min(0.0, n + down)) if n < 0 else (-up, up)
        if t:
            least, most = max(least, min(a / t, b / t)), min(most, max(a / t, b / t))
        elif not a <= 0 <= b:
            least, most = 1.0, 0.0
    if least <= most:
        k = min(max(1.0, least), most)
        return to[0] * k, to[1] * k
    return eased(now[0], to[0]), eased(now[1], to[1])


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
        self.follow_look = FollowConfig(arrive_m=0.04)      # a spot to look from, or out of another's way, is chosen for where it is: stand on it
        self.follow_home = FollowConfig(arrive_m=0.02)      # home is the start mark itself
        self.state, self.since, self.reason = "learn", time.monotonic(), ""
        self.running = True
        self.commanded = (0.0, 0.0)     # the wheel speeds sent last
        self.brake = False              # the guard wants the robot stopped: this step's stop is not eased
        self.in_way = False             # the guard said no to the last move asked of it: something in the way...
        self.by_robot = None            # ...or another robot: its ID
        self.peer_block_kind = None     # nominal physical clearance, or only its localization envelope
        self.refused = False            # the eased wheel speeds had no room, and a stop was sent instead
        self.pose = None                # where the robot is, this step
        self.map_revision = mission.world.revision
        self.motion_revision = self.map_revision
        self.peers = {}                 # robot ID -> points round where it could be, this step
        self.peer_states, self.nominal_peers = {}, {}
        self.held = None                # since when another robot has kept it from turning to look
        self.turning = False            # the follower is in the middle of a turn in place
        self.long_way = 0.0             # ...the long way round, this way (+1: left), the short way having no room; 0: not
        self.boost = 1.0                # how much faster than asked turns on the spot are being driven
        self.headings = []              # (time, heading by the IMU) over the turn on the spot now under way
        self.moving = False
        self.driven_m = 0.0
        self.last_xy = None
        self.hazards = ()           # obstacle points near the robot, this step
        self.said = None            # what the guard said last, as recorded
        self.silent = None          # since when nothing has been heard from the robot
        self.tracking = None        # turning to an IR emitter and watching it: what the track knows
        self.track_rest = 0.0       # no new track before this time
        self.track_spots = []       # emitters watched: (x, y, [sides it was watched from, radians])
        self.track_leds = {}        # LEDs read while watched: LED -> the bearings (world) it was watched along
        self.failures = 0
        self.escapes, self.escape_xy = 0, None      # times it backed out on the way to the target at escape_xy
        self.back_from, self.back_room, self.back_wheels, self.back_way = None, 0.0, 0.0, -1.0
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
            if self.tracking:
                self.end_track(time.monotonic(), reason, self.pose)
            self.mission.record(runner=self.id, state=state, reason=reason)
            self.mission.notify(self.id, "stopped")     # the others are reassigned without it

    def waiting(self, otherwise: str = "waiting: another robot in the way") -> str:
        return "waiting: peer localization uncertainty" if self.peer_block_kind == "localization uncertainty" else otherwise

    def status(self) -> dict:
        reason = self.waiting() if self.running and (self.peer_block_kind == "localization uncertainty" or self.by_robot) \
            else self.reason
        if self.running and self.tracking:
            reason = "watching an IR emitter" if self.tracking["centred"] else "turning to an IR emitter"
        return dict(state=self.state, reason=reason, driven_m=round(self.driven_m, 2), running=self.running,
                    peer_hold=self.peer_block_kind, peer_blocker=self.by_robot, leds_read=sorted(self.track_leds),
                    **(dict(leg=self.leg, legs=len(self.route)) if self.route is not None else {}))

    def enter(self, state: str):
        self.state, self.since, self.turning, self.long_way = state, time.monotonic(), False, 0.0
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
        """Serialize the final guard/check/send against map-rebuild STOP commands."""
        with self.mission.world.command_lock:
            self._drive_locked(forward, turn)

    def _drive_locked(self, forward: float, turn: float):
        """Wheel speeds for this motion (m/s, rad/s), eased from the ones sent last, and put to the guard
        as they will be sent: with no room for that motion, a stop is sent instead."""
        # A solve can finish between step() and drive(). Never send a command that was checked
        # with a pose from the previous map revision. The next step obtains a coherent view.
        if self.mission.paused or self.mission.world.updating or self.motion_revision != self.mission.world.revision:
            forward, turn, self.brake = 0.0, 0.0, True
        if (forward or (turn and self.state not in ("learn", "spin"))) and not self.mission.world.motion_ready():
            forward, turn, self.brake = 0.0, 0.0, True
        if turn and not forward and not self.dry_run:
            turn = self.sure_turn(turn)
        else:
            self.headings = []
        half = self.robot.profile.track_width_m / 2
        want = (forward - turn * half, forward + turn * half)
        sent = (0.0, 0.0) if self.brake else shaped(self.commanded, want)
        if any(sent) and not self.dry_run and self.pose is not None:
            move = (sent[0] + sent[1]) / 2, (sent[1] - sent[0]) / (2 * half)
            if self.blocked(self.pose, *move):
                sent, self.refused = (0.0, 0.0), True
        self.commanded = sent
        self.brake = False
        if self.dry_run or not self.running:
            return
        if any(self.commanded):
            self.moving = self.fleet.drive_speed(self.id, *self.commanded)
        elif self.moving:
            self.fleet.stop(self.id)
            self.moving = False

    def blocked(self, pose, forward: float, turn: float) -> bool:
        """The robot's outline has no room to move like this: something is in the way, or (`by_robot`)
        only another robot is."""
        self.in_way = not self.dry_run and self.guard.blocked(pose, self.hazards, forward, turn)
        self.by_robot = None if self.dry_run or self.in_way else next(
            (rid for rid in sorted(self.peers) if self.guard.robot_in_way(pose, self.peers[rid], forward, turn)), None)
        self.peer_block_kind = None
        if self.by_robot:
            self.peer_block_kind = "physical clearance"
            other = self.peer_states.get(self.by_robot)
            if other is not None:
                # The expanded region still controls motion. A nominal comparison is only
                # diagnostic, and only costs work when that conservative guard has blocked.
                if self.by_robot not in self.nominal_peers:
                    nominal = (*other[:3], 0.0)
                    self.nominal_peers[self.by_robot] = peer_points(
                        [nominal], ego_pose=pose, ego_radius_m=self.peer_radius)
                if not self.guard.robot_in_way(pose, self.nominal_peers[self.by_robot], forward, turn):
                    self.peer_block_kind = "localization uncertainty"
        return self.in_way or bool(self.by_robot)

    def see_robots(self):
        """Where the other robots are, for the guard."""
        world = self.mission.world
        lost = world.lost(self.id)  # World.others already supplies pairwise relative pose uncertainty
        # Guard.outside uses supporting planes; include their possible polygon corners as
        # well as the physical turning radius when bounding all stopping/turning sweeps.
        self.peer_radius = max(self.robot.profile.footprint_radius_m,
                               float(self.guard.reach.max()) / math.cos(math.pi / len(self.guard.reach)))
        self.peer_states, self.nominal_peers = world.others(self.id), {}
        self.peers = {rid: peer_points([other], lost, ego_pose=self.pose, ego_radius_m=self.peer_radius)
                      for rid, other in self.peer_states.items()}

    def step(self, now: float) -> tuple[float, float]:
        world = self.mission.world
        if world.updating:
            self.brake = True
            return 0.0, 0.0
        revision = world.revision
        pose = world.pose(self.id)
        if pose is None or not self.running:
            return 0.0, 0.0
        self.motion_revision = revision
        if revision != self.map_revision:
            self.map_revision = revision
            self.last_xy = None             # a map correction is not physical travel
            self.target, self.looking = None, None
            self.hazards, self.peers = (), {}
            self.peer_states, self.nominal_peers, self.peer_block_kind = {}, {}, None
            self.brake = True
            if self.state not in ("learn", "spin"):
                self.plan_seen = self.mission.plan.version
                self.enter("wait")
            return 0.0, 0.0
        if self.last_xy is not None:
            self.driven_m += math.hypot(pose[0] - self.last_xy[0], pose[1] - self.last_xy[1])
        self.last_xy, self.pose = pose[:2], pose
        if self.mission.paused:
            return self.paused(pose, now)
        check = None
        if not self.dry_run:
            self.hazards = world.hazards(self.id)
            self.see_robots()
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
        self.in_way, self.by_robot, self.peer_block_kind = False, None, None
        if self.tracking and (self.mission.ir.mode != "track" or world.leaning(self.id)):
            self.end_track(now, "tilted: against something" if self.mission.ir.mode == "track" else "tracking turned off", pose)
        elif check and self.mission.ir.mode == "track" and not world.leaning(self.id):
            move = self.track(pose, check, now)
            if move is not None:
                self.say("tracking IR" + (", no room to turn" if self.in_way or self.by_robot else ""))
                return move
        if self.state not in ("learn", "spin") and not world.motion_ready():
            self.say("waiting: relative robot poses are not established")
            self.brake = True
            return 0.0, 0.0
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
                                              ("blocked", self.in_way),
                                              ("peer localization uncertainty", self.peer_block_kind == "localization uncertainty"),
                                              ("robot in the way", bool(self.by_robot) and self.peer_block_kind != "localization uncertainty"),
                                              ("eased motion refused", self.refused), ("stuck", stuck)) if v) or "clear")
            self.refused = False
        return move

    def paused(self, pose, now):
        """Standing still until the mission goes on (Mission.pause): then it waits for a new plan, and what it was doing
        is not counted as failed."""
        if self.tracking:
            self.end_track(now, "paused", pose)
        if self.state in ("learn", "spin"):     # not yet exploring: its time does not run
            self.since, self.look_time = self.since + STEP_S, self.look_time + STEP_S
        elif self.reason != "paused":
            self.target, self.looking, self.held, self.hold_since = None, None, None, None
            self.plan_seen, self.reason = self.mission.plan.version, "paused"
            self.enter("wait")
        self.brake = True
        return 0.0, 0.0

    def track(self, pose, check, now):
        """Turning to an IR emitter and watching it (irhold.py): the move to make, or None when there is
        nothing to track and the robot should carry on."""
        ir, t = self.mission.ir, self.tracking
        sight = ir.sight(self.id)
        heading = self.mission.world.odometry_heading(self.id)
        if t is None:
            pulse = ir.last_pulse(self.id)
            if (pulse is None or now - pulse > TRACK_FRESH_S or now < self.track_rest or self.state in ("learn", "recover")
                    or sight is None or sight["target"] is None or now - sight["at"] > TRACK_FRESH_S or heading is None):
                return None
            along = self.track_leds.get(sight.get("led"), ())
            if self.watched(pose, sight["bearing"]) or any(abs(wrap(sight["target"] - b)) < math.radians(TRACK_SAME_DEG) for b in along):
                self.track_rest = now + 2.0         # the same emitter from the same side: not again for a moment
                return None
            t = self.tracking = dict(since=now, seen=sight["at"], target=sight["target"], centred=None, stuck=None,
                                     sensor=sight["sensor"], peak=sight["peak"], ranges=[], peaks=[], led=None, verdict=None)
            self.mission.record(ir_track=self.id, action="start", sensor=sight["sensor"], zone=sight["zone"],
                                bearing_deg=round(math.degrees(sight["bearing"]), 1), peak=round(sight["peak"]),
                                pose=[round(v, 3) for v in pose])
        if sight and sight["at"] > t["seen"] and sight["target"] is not None:
            t["seen"], t["target"], t["peak"] = sight["at"], sight["target"], max(t["peak"], sight["peak"])
            t["verdict"] = sight.get("verdict")
            if sight.get("led") is not None:
                t["led"] = sight["led"]
            if t["centred"]:
                t["peaks"].append(sight["peak"])
        settings = self.mission.ir_track
        if now - t["since"] > TRACK_MOST_S:
            return self.end_track(now, f"not done in {TRACK_MOST_S:.0f} s", pose)
        if now - t["seen"] > max(TRACK_LOST_S, settings["lost_s"]):
            return self.end_track(now, "nothing lit any more", pose)
        if t["centred"] and now - t["centred"] >= settings["watch_s"]:
            return self.end_track(now, "watched", pose)
        if t["centred"] and t["led"] is not None and now - t["centred"] >= max(TRACK_NAMED_S, ir.word_s()):
            return self.end_track(now, "read", pose)
        if t["centred"] and ir.read_s() and now - t["centred"] >= ir.read_s() and t["verdict"] in ("steady", "follows no pattern"):
            return self.end_track(now, "follows no LED's pattern", pose)
        error = wrap(t["target"] - heading) if heading is not None else 0.0
        if abs(error) > math.radians(TRACK_CENTRED_DEG * (2 if t["centred"] else 1)):      # once centred, a zone's jitter does not turn it
            turn = math.copysign(TRACK_RADS, error)
            if self.blocked(pose, 0.0, turn):
                self.brake, t["stuck"] = True, t["stuck"] or now
                if now - t["stuck"] > TRACK_STUCK_S:
                    return self.end_track(now, "no room to turn to it", pose)
                return 0.0, 0.0
            t["stuck"] = None
            return 0.0, turn
        if t["centred"] is None:
            t["centred"] = now
            self.mission.record(ir_track=self.id, action="centred", after_s=round(now - t["since"], 1),
                                pose=[round(v, 3) for v in pose], ahead_m=self.ahead())
        ahead = self.ahead()
        if ahead is not None:
            t["ranges"].append(ahead)
        if settings["approach_m"] and ahead is not None and ahead > settings["approach_m"] \
                and not check["cliff"] and not self.blocked(pose, TRACK_CREEP_MPS, 0.0):
            t["centred"] = now          # the watch starts where the approach ends
            return TRACK_CREEP_MPS, 0.0
        return 0.0, 0.0

    def ahead(self) -> float | None:
        """How far off the thing straight ahead is, metres from the robot's centre: the middle zones of the
        forward sensor, the nearest half of their good ranges. An emitter's own zone often has no range
        while it is lit, so its neighbours and its dark frames say."""
        frame = self.robot.tof.get(1)
        mount = self.robot.profile.tof_mounts.get(1)
        if frame is None or mount is None or frame[0].get("resolution") != 64:
            return None
        dist, status = frame[0]["dist"], frame[0]["status"]
        good = sorted(dist[z][0] for z in (8 * r + c for r in (2, 3, 4, 5) for c in (2, 3, 4, 5)) if status[z][0] in (5, 6, 9) and dist[z][0] >= 20)
        if len(good) < 3:
            return None
        return round(mount.x_m + good[len(good) // 4] / 1000, 3)

    def watched(self, pose, way: float) -> bool:
        """The light `way` off the robot's front comes from an emitter already watched from about this side."""
        toward = pose[2] + way
        for x, y, sides in self.track_spots:
            far = math.hypot(x - pose[0], y - pose[1])
            if far > TRACK_FAR_M or abs(wrap(math.atan2(y - pose[1], x - pose[0]) - toward)) > math.atan2(TRACK_SPOT_M, max(far, 0.05)):
                continue
            side = math.atan2(pose[1] - y, pose[0] - x)
            if any(abs(wrap(side - s)) < math.radians(TRACK_SAME_DEG) for s in sides):
                return True
        return False

    def end_track(self, now: float, reason: str, pose):
        """Into the capture: how the track went and where the emitter seems to be; then the robot carries on,
        the track not counted against what it was doing."""
        t, self.tracking = self.tracking, None
        self.track_rest = now + TRACK_REST_S
        took = now - t["since"]
        self.since, self.look_time = self.since + took, self.look_time + took
        self.looking, self.last_heading, self.turning = None, None, False      # a look or a spin step starts over from this heading
        ranges, peaks, spot, bright = sorted(t["ranges"]), sorted(t["peaks"]), None, None
        if peaks:
            bright = round(math.sqrt(TRACK_RISE_AT_1M / peaks[len(peaks) // 2]), 3)
        if t["led"] is not None and t["centred"] and pose is not None:
            self.track_leds.setdefault(t["led"], []).append(pose[2])
        if t["centred"] and (ranges or bright) and pose is not None:
            # The ToF ranges through a clear vine to the wall behind as often as not: an LED is no farther than its brightness says.
            far = min(v for v in (ranges[len(ranges) // 2] if ranges else None, bright) if v is not None)
            spot = (pose[0] + far * math.cos(pose[2]), pose[1] + far * math.sin(pose[2]))
            side = math.atan2(pose[1] - spot[1], pose[0] - spot[0])
            known = next((s for s in self.track_spots if math.dist(s[:2], spot) < TRACK_SPOT_M), None)
            if known:
                known[2].append(side)
            else:
                self.track_spots.append((spot[0], spot[1], [side]))
        self.mission.record(ir_track=self.id, action="end", reason=reason, took_s=round(took, 1), centred=bool(t["centred"]),
                            watched_s=round(now - t["centred"], 1) if t["centred"] else 0.0, peak=round(t["peak"]),
                            pose=pose and [round(v, 3) for v in pose], ahead_m=ranges[len(ranges) // 2] if ranges else None,
                            bright_m=bright, led=t["led"], spot=spot and [round(v, 3) for v in spot])
        self.brake = True
        return 0.0, 0.0

    def say(self, said: str):
        """What the guard says, into the capture whenever it changes."""
        if said != self.said:
            self.said = said
            self.mission.record(guard=self.id, verdict=said)

    # ---- states: each returns (forward m/s, turn rad/s) ----
    def _learn(self, pose, check, now):
        if self.route is not None:
            if self.dry_run or not check["learning"] or now - self.since > LEARN_TIMEOUT_S:
                self.enter("route" if self.mission.world.motion_ready() else "spin")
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
            self.enter("route" if self.route is not None and self.mission.world.motion_ready() else "wait")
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
            self.reason = ("peer localization uncertainty prevents a complete turn" if self.peer_block_kind == "localization uncertainty"
                           else "another robot too near to turn all the way round" if self.by_robot else "no room to turn all the way round")
            self.brake = True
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
            self.mission.record(look=self.id, look_at=at)  # retain the target as well as the forced frames for replay
            self.looking, self.look_time = "frames", now + LOOK_FRAMES_S
        left = world.looking(self.id)
        if left and now < self.look_time:
            return None
        self.looking = None
        return not left

    def _wait(self, pose, check, now):
        if self.route is not None:
            if self.mission.world.motion_ready():
                self.reason = ""
                self.enter("route")
            return 0.0, 0.0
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
        forward, turn, arrived = self.pursue(pose, plan, target, path)
        self.turning = bool(turn) and not forward
        if not self.turning:
            self.long_way = 0.0
        elif self.long_way:                 # already going the long way round: on, until it faces where it is to go
            turn = math.copysign(turn, self.long_way)
        elif self.blocked(pose, 0.0, turn) and not self.by_robot and not self.blocked(pose, 0.0, -turn):
            self.long_way, turn = -math.copysign(1.0, turn), -turn      # no room to turn the short way, and there is the other
        if arrived:                 # at the spot: now face what the target is for and look
            self.plan_seen, self.target, self.looking = plan.version, target, None
            self.enter("look")
            return 0.0, 0.0
        if check and forward > 0 and check["cliff"]:
            self.reason = "edge ahead"
            return self.back_out(pose)
        if self.blocked(pose, forward, turn):
            if self.by_robot:       # not a thing to back away from, and nothing against the target: wait for it
                self.reason = self.waiting()
                self.brake = True
                self.enter("hold")
                return 0.0, 0.0
            self.reason = "something in the way" if forward else "no room to turn"
            return self.back_out(pose)
        return forward, turn

    def pursue(self, pose, plan, target, path):
        """(forward, turn, arrived): how the follower would move along the plan's path now."""
        clear = None if self.dry_run else lambda aim: self.guard.clear_to(pose, self.hazards, aim)
        return pure_pursuit(pose, path, self.follow_home if target.home else self.follow_look if target.look_at or target.aside else self.follow,
                            plan.tight.get(self.id, False), clear, self.turning)

    def _hold(self, pose, check, now):
        """Another robot is where this one would move next. Stand until it is not, then drive on; after
        HOLD_S ask for a plan that goes round it, or after HOLD_LAST times that if this robot has the
        lower chip ID: of two in each other's way, one goes round first."""
        plan = self.mission.plan
        path = plan.paths.get(self.id)
        if self.id not in plan.targets or not path:
            self.enter("wait")
            return 0.0, 0.0
        forward, turn, _ = self.pursue(pose, plan, plan.targets[self.id], path)
        if not (self.blocked(pose, forward, turn) and self.by_robot):
            self.in_way = False     # something else in the way is for follow to deal with
            self.reason = ""
            self.enter("follow")
        else:
            self.reason = self.waiting()
            if now - self.since > HOLD_S * (1 if self.by_robot < self.id else HOLD_LAST):
                self.plan_seen = plan.version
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
                    self.brake = True
                    if not self.by_robot:
                        self.reason = "no room to turn to face the target"
                        return self.failed()
                    # Another robot where the tail would sweep: wait for it, the turn's time not running; then a new plan.
                    self.reason = self.waiting("waiting: another robot prevents this turn")
                    self.held, self.since = self.held or now, self.since + STEP_S
                    if now - self.held > HOLD_S:
                        self.held, self.plan_seen = None, self.mission.plan.version
                        self.mission.notify(self.id, "blocked")
                        self.enter("wait")
                    return 0.0, 0.0
                self.held = None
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
            self.mission.notify(self.id, "looked", (*target.look_at, from_side, self.mission.world.look_reached(self.id)),
                                revision=self.motion_revision)
        else:
            self.mission.notify(self.id, "arrived", target.xy if aim else None, revision=self.motion_revision)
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
        clear = None if self.dry_run else lambda aim: self.guard.clear_to(pose, self.hazards, aim)
        forward, turn, _ = pure_pursuit(pose, [foot(pose, a, b), b], self.follow_route, False, clear, self.turning)
        if self.blocked(pose, forward, turn) and self.by_robot:
            self.hold_since, self.brake = self.hold_since or now, True
            if now - self.hold_since > ROUTE_HOLD_S:
                why = "peer localization uncertainty" if self.peer_block_kind == "localization uncertainty" else "another robot in the way"
                return self.route_stop(f"{why} for {ROUTE_HOLD_S:.0f} s")
            self.reason = self.waiting("giving way to another robot")
            return 0.0, 0.0
        self.hold_since, self.reason = None, ""
        self.turning = bool(turn) and not forward
        if check and forward > 0 and check["cliff"]:
            return self.route_stop("edge ahead")
        if self.in_way:
            return self.route_stop("something in the way" if forward else "no room to turn")
        return forward, turn

    def route_stop(self, why: str):
        """Off the route: stop here, saying why and where."""
        self.brake = True
        self.stop(f"{why}, on the way to waypoint {self.leg + 1} of {len(self.route)}")
        return 0.0, 0.0

    def back_out(self, pose):
        """Start backing out of where the robot is, as far as the map knows the ground behind is free; with none behind,
        a little forward, if that is clear."""
        self.back_from, self.brake = pose[:2], True
        self.back_wheels = self.mission.world.wheel_travel(self.id)
        self.back_room, self.back_way = 0.0 if self.dry_run else self.mission.world.room_behind(self.id, ESCAPE_M), -1.0
        if not self.dry_run and self.back_room < 0.02 and not self.blocked(pose, BACKUP_MPS, 0.0):
            self.back_room, self.back_way = INCH_M, 1.0
        self.enter("recover")
        return 0.0, 0.0

    def _recover(self, pose, check, now):
        backed = max(math.hypot(pose[0] - self.back_from[0], pose[1] - self.back_from[1]),
                     self.mission.world.wheel_travel(self.id) - self.back_wheels)
        in_time = now - self.since < self.back_room / BACKUP_MPS + ESCAPE_SPARE_S
        edge = self.back_way > 0 and check and check["cliff"]
        if backed < self.back_room and in_time and not edge and not self.blocked(pose, self.back_way * BACKUP_MPS, 0.0):
            return self.back_way * BACKUP_MPS, 0.0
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
            self.mission.notify(self.id, "look failed", target.look_at, revision=self.motion_revision)
        else:       # a target sent by hand carries no place: it is not a frontier to try again
            self.mission.notify(self.id, "failed", target.xy if target and target.utility is not None else None,
                                revision=self.motion_revision)
        if self.failures >= MAX_FAILURES:
            self.stop(f"{self.reason}, {MAX_FAILURES} times in a row")
        else:
            self.enter("wait")
        return 0.0, 0.0

