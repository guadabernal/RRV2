"""The team: phases, and the coordinator that turns the shared map into targets and paths.

Three modes. Exploring on its own: idle -> spin (every robot turns once in place) -> explore -> home
-> done, or stopped at any time; the rest of this is about that. On a route (route.py): idle ->
route -> done, each robot driving its set course from its start in the route; the robots still map
as they go, and the mission ends when every robot has finished or stopped, saying which and why.
By hand (manual): the robots are driven from the page with the arrow keys, nothing plans or guards, and
the run is mapped and recorded like any other until it is stopped. A robot taken over by hand in the
middle of exploring leaves the mission, and when the last one has, the run carries on by hand rather
than end: the map and the capture are kept.
Where a robot is put down is known only roughly, or not at all (the page's starting poses: rough
estimates, or unknown). As the robots spin and explore, a pose graph (World.align,
rrv2/sensing/slam.py) works out where each robot's map lies among the others' and how each pose
drifted, and the shared map is made again; every correction goes into the capture. Until the maps
are joined, each robot is on a map of its own: the robots spin, and then wait, none driving to a
target. Nothing yet sends a robot to find overlap, so views that share nothing distinctive leave
them waiting. Start poses, targets and home are in the shared frame as it stands.

Twice a second (sooner when a robot reports something) the coordinator takes the shared
map, works out where every robot may go and what that costs (grid.py), finds the frontiers it
can reach, and publishes a new Plan. Targets are reassigned with Burgard's Algorithm 1 (or 2)
when a robot arrives, fails, is blocked, joins or drops out, and otherwise every REALLOCATE_S
or REALLOCATE_M of travel, as in the paper. Between reassignments only the paths are refreshed.

Doubt makes work. Frontier a robot could reach only if something doubtful turned out in its
favour (a suspect cell being nothing, a passage having the room it seems to) is not explored
and not given up. On the way to it there is a first place where a robot may not be, and one
thing that leaves that place too little room: a suspect cell, or an occupied one seen only from
far. That thing is the doubt's gate (or, if no robot can get a view of it, a point a little
farther along the way). A robot with nothing surer to do goes to a spot it can reach near the
gate, near enough for its zones to be small there, faces it and looks (runner.py). The map decides what the
look showed: if the doubt was nothing the gate moves on or opens, and the next look starts from
there. A gate that has not moved is looked at once more, from another side, whatever the first
look showed: an edge that fooled one view rarely fools one from elsewhere (and the map takes
doubtful returns from two sides for a thing that is there). With no other side to stand on, the
robot stands clearly nearer, where its zones are smaller. After that the gate is reported as
unresolved. With nowhere else to stand, it is reported as that. A look counts against a gate
only if a new view reached it (from another side, or clearly nearer: inspections.py) and it opened
up no more ground near the gate, then or since; ground another robot opens elsewhere does not
count. Cells that were cleared and turn suspect again are new work. Each look goes into the
capture with what it showed; a gate looked at enough is reported as unresolved, never as cleared.

A spot within LOOK_NEAR_M of the gate is taken if there is one. On 2026-11-16 a look from 25 cm
drew a line of doubt across the opening it was sent to look into (rrv2/sensing/cloud.py), the second
look was taken from the same spot, and the first, which had opened up ground, was counted as
failed when the new doubt took that ground away again: the robot went home with half the maze unseen.

A robot keeps its body off ground the map has not seen (grid.py), so it cannot stand on a
frontier: it stands a little back from it, where it has room to turn, and faces it.

Another robot in the way is traffic, not the map. What a robot can reach is worked out twice:
with the others where they stand, for its path now, and without them, for what there is to
explore. Frontier past a robot that stands in a passage stays frontier, is nobody's doubt to look
at, and keeps the mission going until someone can get to it; a robot whose path is taken waits
(runner.py `_hold`) with nothing counted against its target. Two robots each given a target get
different ones, far enough apart for both to stand (allocate.py).

A robot that stands in another's way and is going nowhere itself is sent aside (`make_way`): to
the nearest spot it can reach and turn in, clear of the way the other would take. A robot with
nothing to do always moves for one that has; of two held up by each other, the one with the
higher chip ID moves, or the other if that one has nowhere to go. With nowhere for either, both
wait, and after JAM_S the mission says what was left past them and goes home: nothing here plans
who uses a passage first, or backs a robot out of one it should not have entered.

A look once begun is finished: the gate is whatever the map makes it at each tick, and it hops
between the suspect cells of one passage as the map fills in. A robot sent after each hop
crosses the arena for nothing (35 s of run 11_11_1643). So it carries on
to the thing it was sent to look at for as long as that thing is still there.

A wall seen only from far is drawn with holes. The free cells beside a hole are frontier no
robot can stand near, so nothing would ever send one there. Each such place gets one look from
nearby, like a gate; what is still open after that is reported.

Doubt that hides nothing is looked at last. A wall seen from far leaves suspect cells beside it that
close no frontier, so they are nobody's gate: in run 11_19_1924 a robot on its way to look at some
was left standing 30 cm short of them. A robot with no frontier, gate or hole to go to looks at each
stretch of them from near, at most MAX_LOOKS new views each. Stretches of fewer than DOUBT_CELLS
cells are not worth a trip each and are not looked at. Whatever doubt is left, looked at or not, is
reported, and the run is not complete while any is, frontier or not. The map is checked again once
the robots are home: in run 11_19_1924 most of the doubt at the end of ccac's corridor was drawn on
the way home.

When nothing is left to try the robots drive home: back to where each started, facing the way
it faced. A run that ends on its start mark shows how far the pose has drifted, with a ruler.

Unless the run is to keep moving (`patrol`, asked at Start: a run that is for watching IR emitters come on,
which may well begin after the map is done). Then a robot with nothing left to explore is sent to the place
it can stand that is farthest from where it has been lately, and from there to the next, until it is
stopped: it keeps seeing the space from new sides. Whatever turns up to explore meanwhile comes first.

A target is a place and a way to face: a robot has arrived when it stands there, faces the
unknown side (or the doubtful thing) and the map has taken fresh frames from that view. A
target that failed is tried again after a wait, and the mission does not end while one is
waiting. It ends when nothing is left to try, and says what stayed unresolved and why: frontier
left (`frontier_complete`), doubt left (`verification_complete`), maps never joined
(`localization_ready`). `complete` is all three.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
import threading
import time
import traceback

import numpy as np
from scipy import ndimage

from rrv2.explore.allocate import burgard_alg1, burgard_alg2
from rrv2.link.capture import PROJECTS, ROOT
from rrv2.sensing.mapper import POSES
from rrv2.sensing.mapping import FREE, OCC, SUSPECT
from rrv2.sensing.odometry import wrap
from rrv2.sensing.pointcloud import ZONE_SPREAD
from rrv2.explore.frontiers import Tried, clusters, frontier_mask, unknown_side, viewpoint
from rrv2.explore.inspections import InspectionMemory, committed_inspections, local_reach
from rrv2.explore.grid import SPARE_M, TRACK_M, costmap, descend, in_the_way, need, passable, plan_grid, reach_out, shortcut, start_cell, taken, value_iteration
from rrv2.explore.route import assign, load
from rrv2.explore.irhold import MIN_RISE, IrHold
from rrv2.sensing.beacons import Patterns
from rrv2.explore.runner import Runner
from rrv2.explore.safety import PEER_M, STOP_MARGIN_M

TICK_S = 0.5
REALLOCATE_S = 3.0
REALLOCATE_M = 0.3
SPIN_WAIT_S = 70.0          # start exploring even if a robot never reports its spin finished
DONE_AFTER_S = 2.0          # nothing left to try for this long (the plan has settled): the mission ends
JAM_S = 30.0                # frontier left only past a robot that stands in the way and cannot move, for this long: reported, and home
ASIDE_M = 0.06              # a spot out of another's way is this much farther from it than it need be: a robot stops within 4 cm of a spot
START_SPACING_M = 0.30      # default start poses: a row along -y, all facing +x
LOOKED_M = 0.10             # a gate this close to one looked at before is that gate again...
GROWTH_M2 = 0.01            # ...unless the ground a robot can reach has grown this much since: then the look did some good
MAX_LOOKS = 2               # looks at one gate, from different places, before its doubt is reported as unresolved
LOOK_APART_DEG = 25.0       # how different the side of the next look must be...
LOOK_NEARER = 0.7           # ...or, with no other side to stand on, how much nearer it must stand (share of the distance before)
LOOK_FROM_M = 0.10          # stand at least this far short of a gate to look at it...
LOOK_NEAR_M = 0.15          # ...and no farther than this, where there is such a spot: a zone is 1.5 cm across there
CHANGED_CELLS = 5           # something that appeared goes into the capture again when it has grown, or shrunk, by this many cells
STAND_BACK_M = 0.06         # frontier this near to where a robot may be is in its reach: it stands back and looks
HOLE_M = 0.25               # one look at a wall's holes serves the holes this near it: about what a look from 15 cm takes in
DOUBT_CELLS = 5             # suspect cells that hide nothing are looked at in stretches of at least this many: 10 cm of wall. In
                            # run 11_19_1924 that is 6 of the 12 stretches of three or more, and 116 of their 136 cells
SENSOR_FOV_RAD = math.radians(95.0)   # the three forward ToF sensors; allocation coverage is directional
HOME_S = 120.0              # going home takes no longer than this
TIGHT_AHEAD_M = 0.25        # a robot goes slowly when its path within this distance has little room to spare
FAILED_M = 0.2              # frontier this close to a target that failed waits with it
ARRIVED_M = 0.1             # a target this close to one already arrived at is the same place again
FACE_M = 0.3                # on arrival, face the unknown cells within this distance of the target
PATROL_KEPT = 6             # keeping on the move: the next place is the farthest from the last this many, and from where the robot is...
PATROL_MIN_M = 0.15         # ...and not worth the trip when it is nearer than this to them
# Room a path keeps between the circles two robots turn in: what the guard asks for between them (safety.py), and straying.
# The circles, not the widths: a robot told to turn on the spot beside another must have the room, or the guard holds
# both for good.
PASS_M = PEER_M + STOP_MARGIN_M + TRACK_M
COLORS = ["#2a78d6", "#1baf7a", "#6250d6", "#e87ba4"]     # the robots on the page, as in the figures (dust/analysis/replay.py ROBOT_COLORS)


def middle_cell(group):
    """The cell of a frontier cluster nearest its centroid."""
    r, c = np.mean(group, axis=0)
    return min(group, key=lambda cell: (cell[0] - r) ** 2 + (cell[1] - c) ** 2)


@dataclass(frozen=True)
class Target:
    xy: tuple
    utility: float | None       # None: sent by hand (click to go), or a look target
    cost: float | None
    look_at: tuple | None = None    # set: go to xy, then face this gate (where a doubt begins) and look
    face: tuple | None = None       # a frontier target: the unknown side, to face on arrival
    home: bool = False              # the robot's start pose: stand on it exactly and face the way it faced
    aside: bool = False             # out of another robot's way (`make_way`)


@dataclass(frozen=True)
class Plan:
    version: int = 0
    reason: str = ""
    frontiers: list = field(default_factory=list)     # clusters of (x, y)
    targets: dict = field(default_factory=dict)       # robot id -> Target
    paths: dict = field(default_factory=dict)         # robot id -> [(x, y), ...] from the robot to its target
    blocked: list = field(default_factory=list)       # frontier clusters of (x, y) behind something doubtful
    tight: dict = field(default_factory=dict)         # robot id -> its path ahead has little room to spare


@dataclass
class Look:
    """A look a robot has had at a doubtful thing."""
    xy: tuple
    side: float             # the direction it was looked at from: radians, from the thing to the robot...
    far_m: float            # ...and how far off the robot stood
    reach: int              # locally reachable cells near this task when the robot was sent
    good: bool = False      # it opened up more ground, then or since: it does not count against the gate
    observed: object = None  # generation-scoped, target-reaching view in InspectionMemory


class Mission:
    def __init__(self, fleet, world, ir: IrHold | None = None, vine=None):
        self.fleet, self.world = fleet, world
        self.ir = ir or IrHold()        # fed every packet by the server; runners turn to an emitter by it
        self.ir.heading = world.odometry_heading
        self.vine = vine                # vinewatch.VineWatch: places the LEDs as a run goes on, when the robots are told their words
        self.ir_track = dict(watch_s=10.0, approach_m=0.0, lost_s=8.0)     # tracking an emitter: how long to watch, how near to go, how long dark is gone
        self.by_hand = False            # the robots are driven from the page: nothing plans
        self.paused = False             # the robots stand where they are until the page says to go on (`pause`)
        self.patrol = False             # with nothing left to explore the robots keep moving, not go home
        self.patrolled = {}             # robot id -> the places it has been sent to since, in order
        self.experiment = None          # what the run is for, as the page said at Start
        self.world.on_pause = self.pause_for_mapping
        self.lock = threading.Lock()
        self.phase, self.reason = "idle", ""
        self.recording = None       # the capture the latest start went into, relative to the repository
        self.plan = Plan()
        self.runners: dict[str, Runner] = {}
        self.events, self.gotos, self.spun = [], {}, set()
        self.looked = []            # every Look a robot has had
        self.inspections = InspectionMemory()   # every view that reached something doubtful (inspections.py)
        self.inspection_frame_shift = 0.0       # how far map corrections have moved things since the views were had
        self.inspection_components = {}         # robot id -> which joined map it was on then
        self.homing, self.outcome = {}, None    # robot id -> home (True), cannot get there (False), on its way (None); how exploring ended
        self.home_frontiers, self.home_doubt = set(), set()     # frontier and suspect cells when the robots set off home
        self.reach_at = {}          # robot id -> cells reachable when it was sent to look
        self.new_tries()
        self.dry_run, self.algorithm = False, 1
        self.route = None           # on a route: its name, and robot id -> its entry
        self.started = self.allocated = 0.0
        self.empty_since = None     # when the last reachable frontier disappeared
        self.jam_since = None       # since when the only frontier left has been past a robot nobody can move
        self.allocated_at = {}      # robot id -> position at the last reallocation
        self.spare = set()          # robots the last reallocation had no target for
        self.wake = threading.Event()
        threading.Thread(target=self.loop, daemon=True).start()

    def pause_for_mapping(self):
        """Stop leased wheel commands before a shared map rebuild can block the world lock."""
        for rid, runner in list(self.runners.items()):
            runner.commanded = (0.0, 0.0)
            runner.brake = True
            if runner.running and not self.dry_run:
                try:
                    self.fleet.stop(rid)
                except OSError:
                    pass  # the firmware's command lease remains the independent stop

    # ---- commands from the page ----
    def start(self, robot_ids, start_poses: dict, dry_run=False, algorithm=1, route: str | None = None,
              placement: str = "approximate", project: str = "dust",
              ir_min_rise: float = MIN_RISE, ir_mode: str = "off", beacons: dict | None = None,
              ir_track: dict | None = None, manual: bool = False, experiment: dict | None = None, patrol: bool = False,
              layout: dict | None = None):
        """Explore, or with `route` (project/name) drive that route; its starts replace `start_poses`; or with
        `manual` map while the robots are driven by hand from the page.
        Always recorded: into the server's capture with --record, else a new one in `project`/data/runs/.
        `ir_mode` (irhold.py): "track", a robot that sees an IR emitter turns to put it straight ahead, watches, and
        carries on (`ir_track`: watch_s, approach_m, lost_s). `beacons`: the LEDs' code book, all the robots are told of them
        (`name`, `bit_ms`, `words`: LED -> its word as text): each light is read by it, with no clock shared (rrv2/sensing/beacons.py).
        `experiment`: a label and a note for the capture. `patrol`: with nothing left to explore the robots keep
        moving round the map until they are stopped, not go home. `layout`: the vine's, for its LEDs' order and spacing."""
        robots = [self.fleet.robots.get(rid) for rid in robot_ids]
        if not robot_ids or None in robots:
            raise ValueError("pick connected robots to start")
        entries = assign(load(route), robot_ids) if route and not manual else None
        if entries and placement == "unknown":
            raise ValueError("a route needs approximate start poses to locate its waypoints")
        track = dict(self.ir_track, **{k: float(v) for k, v in (ir_track or {}).items() if k in ("watch_s", "approach_m", "lost_s")})
        if not (1.0 <= track["watch_s"] <= 60.0 and 0.0 <= track["approach_m"] <= 1.0 and track["lost_s"] >= 0.0):
            raise ValueError("watch an emitter for 1 to 60 s, and approach it to no more than 1 m (0: stay)")
        if not dry_run and not manual:
            lazy = [r.profile.name for r in robots if not r.profile.calibrated]
            if lazy:
                raise ValueError(f"not calibrated, so they may only dry run: {', '.join(lazy)} (rrv2/robots/profiles.py)")
        if project not in PROJECTS:
            raise ValueError(f"record to one of {', '.join(PROJECTS)}")
        self.stop(reason="restarted")
        book = None
        if beacons and beacons.get("words"):
            book = Patterns.of_words({int(led): str(word) for led, word in beacons["words"].items()}, float(beacons["bit_ms"]) / 1000, str(beacons.get("name", "")))
            beacons = dict(name=book.name, bit_ms=round(1000 * book.bit_s), words={str(led): word for led, word in book.words.items()})
        else:
            beacons = None
        self.ir.configure("off" if manual else ir_mode, ir_min_rise, book)
        self.ir_track, self.experiment = track, experiment or None
        self.recording = self.fleet.begin_run(project).relative_to(ROOT).as_posix()
        defaults = self.default_start_poses(robot_ids)
        poses = {rid: tuple(float(v) for v in start_poses.get(rid, defaults[rid])) for rid in robot_ids}
        if entries:
            poses = {rid: e["start"] for rid, e in entries.items()}
        if self.vine is not None:
            self.vine.clear()
        self.world.begin(poses, placement=placement)
        with self.lock:
            self.phase, self.reason = "manual" if manual else "route" if entries else "spin", ""
            self.by_hand, self.paused, self.changed_cells = bool(manual), False, 0
            self.patrol, self.patrolled = bool(patrol) and not manual and not entries, {}
            self.route = (route, entries) if entries else None
            self.dry_run, self.algorithm = bool(dry_run), 2 if int(algorithm) == 2 else 1
            self.plan = Plan()
            self.new_tries()
            self.events, self.gotos, self.spun, self.looked, self.reach_at = [], {}, set(), [], {}
            self.inspections = InspectionMemory()
            self.inspection_frame_shift, self.inspection_components = 0.0, {}
            self.homing, self.outcome = {}, None
            self.home_frontiers, self.home_doubt = set(), set()
            self.started, self.allocated, self.allocated_at, self.spare = time.monotonic(), 0.0, {}, set()
            self.empty_since = self.jam_since = None
            self.runners = {} if manual else {r.id: Runner(self, r, self.dry_run, entries[r.id]["waypoints"] if entries else None)
                                              for r in robots}
        ir = dict(poses=POSES, gyro_bias=self.world.gyro_bias(), ir_mode=self.ir.mode, ir_min_rise=float(ir_min_rise), **(dict(beacons=beacons) if beacons else {}),
                  **(dict(keep_moving=True) if self.patrol else {}),
                  **(dict(ir_track_settings=track) if self.ir.mode == "track" else {}), **(dict(experiment=experiment) if experiment else {}))
        if manual:
            self.record(phase="manual", robots=list(robot_ids), start_poses=poses, placement=placement, **ir)
        elif entries:
            self.record(phase="route", robots=list(robot_ids), start_poses=poses, dry_run=self.dry_run, route=route,
                        waypoints={rid: e["waypoints"] for rid, e in entries.items()}, **ir)
        else:
            self.record(phase="spin", robots=list(robot_ids), start_poses=poses, dry_run=self.dry_run,
                        algorithm=self.algorithm, placement=placement, **ir)
        if self.vine is not None and book is not None:
            self.vine.start(book, layout)
        self.wake.set()

    def take_over(self, robot_id: str):
        """The robot is being driven by hand from the page: it leaves the mission. When no robot is left in
        it, the run carries on by hand, mapped and recorded, until it is stopped."""
        runner = self.runners.get(robot_id)
        if not (runner and runner.running):
            return
        if self.phase in ("spin", "explore", "home", "route") and not any(r.running for rid, r in self.runners.items() if rid != robot_id):
            self.by_hand = True         # before the runner stops: the coordinator must not see an empty mission and end it
            self.record(hand=robot_id, action="took over", was=self.phase)
            self.phase, self.reason, self.paused = "manual", "taken over by hand", False
        runner.stop("manual control")

    def new_tries(self):
        self.failed = Tried()               # frontier targets a robot could not reach or see from
        self.visited = Tried(max_tries=2)   # ...and ones it arrived at and looked from, should the frontier stay
        self.look_tries = Tried()           # looks at doubtful things that failed

    def stop(self, robot_id: str | None = None, reason: str = "stopped"):
        """One robot, or every robot (connected or not in the mission) for None."""
        for rid in [robot_id] if robot_id else list(self.runners):
            if rid in self.runners:
                self.runners[rid].stop(reason)
        for robot in self.fleet.active():
            if robot_id in (None, robot.id):
                self.fleet.stop(robot.id)
        if robot_id is None and self.phase in ("spin", "explore", "home", "route", "manual"):
            self.finish("stopped", reason)
        self.wake.set()

    def reset(self):
        self.stop(reason="reset")
        self.world.reset()
        with self.lock:
            self.phase, self.reason, self.plan, self.runners, self.route = "idle", "", Plan(), {}, None

    def pause(self, on: bool):
        """The robots exploring stand still, to let someone reach in, or go on from there on a new plan. Only the
        wheels stop: the sensors, the map, the LEDs and the recording carry on."""
        if self.phase != "explore":
            raise ValueError("only robots that are exploring can be paused, once they have looked around")
        if on == self.paused:
            return
        if on:
            with self.world.command_lock:
                self.paused = True
                self.pause_for_mapping()
        else:
            with self.lock:
                self.empty_since = self.jam_since = None
                self.paused = False
        self.record(paused=on)
        if not on:
            for rid, runner in list(self.runners.items()):
                if runner.running:
                    self.notify(rid, "resumed")

    def goto(self, robot_id: str, xy):
        if robot_id not in self.runners or not self.runners[robot_id].running:
            raise ValueError("that robot is not in a running mission")
        if self.phase == "route":
            raise ValueError("a robot on a route drives only the route")
        with self.lock:
            self.gotos[robot_id] = tuple(xy)
        self.notify(robot_id, "goto")

    def notify(self, robot_id: str, event: str, xy=None, revision=None):
        """From the runners: spun, arrived and failed (xy = the target; none when sent by hand), looked
        (xy = what it looked at and from which side) and look failed (xy = what it meant to look at),
        blocked, stopped; and goto."""
        with self.lock:
            self.events.append((robot_id, event, xy, self.world.revision if revision is None else revision))
        self.wake.set()

    def finish(self, phase: str, reason: str, **outcome):
        self.phase, self.reason, self.by_hand, self.paused = phase, reason, False, False
        for runner in self.runners.values():
            runner.stop(reason, "done" if phase == "done" else "stopped")
        self.record(phase=phase, reason=reason, **outcome)
        self.ir.configure("off", self.ir.min_rise)
        if self.vine is not None:
            self.vine.stop()
        self.fleet.end_run()

    def watch_changes(self):
        """What has appeared since the place was first seen goes into the capture when it has grown."""
        found = self.world.changes()
        cells = sum(len(c["cells"]) for c in found)
        if abs(cells - self.changed_cells) >= CHANGED_CELLS or (cells > 0) != (self.changed_cells > 0):
            self.changed_cells = cells
            self.record(changes=[dict(cells=len(c["cells"]), since=round(c["since"], 1), last=round(c["last"], 1), front=[round(float(v), 3) for v in c["front"]]) for c in found])

    def keep_moving(self, grid, snap, stand, runners) -> bool:
        """Nothing is left to explore and the run is to go on: each robot with nothing to do is sent, as if by
        hand, to the place it can stand and turn that is farthest from where it has been sent lately and from
        where it is. False when no robot has anywhere worth going: then the mission ends as it would."""
        sent = False
        for rid in sorted(runners):
            with self.lock:         # a place it was sent to and could not be given a way to: another, then
                self.gotos.pop(rid, None)
            rows, cols = np.nonzero(np.isfinite(stand[rid])) if rid in stand else ((), ())
            if not len(rows):
                continue
            places = np.column_stack(grid.xy(rows, cols))
            been = np.array(self.patrolled.setdefault(rid, [])[-PATROL_KEPT:] + [tuple(snap.poses[rid][:2])])
            far = np.linalg.norm(places[:, None] - been[None], axis=2).min(axis=1)
            best = int(np.argmax(far))
            if far[best] < PATROL_MIN_M:
                continue
            to = (float(places[best][0]), float(places[best][1]))
            self.patrolled[rid].append(to)
            with self.lock:
                self.gotos[rid] = to
            self.record(patrol=rid, to=[round(v, 3) for v in to])
            sent = True
        if sent:
            self.empty_since = self.jam_since = None
            self.wake.set()
        return sent

    def default_start_poses(self, robot_ids) -> dict:
        return {rid: (0.0, -START_SPACING_M * k, 0.0) for k, rid in enumerate(sorted(robot_ids))}

    # ---- the coordinator ----
    def loop(self):
        while True:
            self.wake.wait(TICK_S)
            self.wake.clear()
            try:
                self.tick()
            except Exception:       # keep coordinating; the runners stop on their own checks
                traceback.print_exc()

    def tick(self):
        if self.paused and any(r.running for r in list(self.runners.values())):
            self.watch_changes()
            return                      # nothing is planned: what the robots say meanwhile waits
        with self.lock:
            pending, self.events = self.events, []
        # An arrival or a look is judged on the map it was checked against: a solve can finish between
        # two ticks, and what a robot reached on the map before a correction says nothing about the map since.
        revision = self.world.revision
        events = [(rid, event, xy) for rid, event, xy, at in pending
                  if event not in ("looked", "look failed", "arrived", "failed") or at == revision]
        if self.phase in ("spin", "explore", "home", "route", "manual"):
            self.watch_changes()
        if self.phase not in ("spin", "explore", "home", "route"):
            return
        laid = self.world.align()
        if laid:
            self.record(slam=laid)
            if laid.get("geometry_changed", True):
                # The map moved: every path is planned again, and what was just reached counts for nothing.
                # Views had before still count, and a robot on its way to look carries on, while the moves
                # since add up to less than a cell at the map's corner and no robot changed which map it is
                # on; past that, the views and tries are forgotten (an update of uncertainty alone changes nothing).
                components = {rid: data.get("component") for rid, data in laid.get("robots", {}).items()}
                corner = math.sqrt(2) * self.world.cfg.size_m / 2
                self.inspection_frame_shift += (laid.get("max_position_change_m", math.inf)
                                                + corner * laid.get("max_heading_change_rad", 0.0))
                moved = (self.inspection_frame_shift >= self.world.cfg.cell_m
                         or bool(self.inspection_components and components != self.inspection_components))
                kept = {} if moved else {rid: target for rid, target in self.plan.targets.items() if target.look_at}
                self.plan = Plan(self.plan.version + 1, "map corrected; rebuilding paths", targets=kept)
                self.allocated_at, self.gotos = {}, {}
                if moved:
                    self.looked, self.reach_at = [], {}
                    self.inspections = InspectionMemory()
                    self.new_tries()
                    self.inspection_frame_shift = 0.0
                self.inspection_components = components
                self.empty_since = self.jam_since = None
                events = [(rid, event, xy) for rid, event, xy in events
                          if event not in ("looked", "look failed", "arrived", "failed")]
        if self.phase == "route":
            self.on_route()
            return
        now = time.monotonic()
        just_looked = []
        for rid, event, xy in events:
            if event == "spun":
                self.spun.add(rid)
            if event == "failed" and xy:
                self.failed.add(xy, now, FAILED_M)
            if event == "arrived" and xy:           # it looked from there: frontier still there is not worth a third look
                self.visited.add(xy, now, ARRIVED_M, failed=False)
            if event in ("arrived", "failed") and not xy:
                self.gotos.pop(rid, None)
            if event == "looked" and xy:            # judged below, from the map the look has changed
                just_looked.append((rid, xy))
            if event == "look failed" and xy:       # not looked at: try again later
                self.look_tries.add(xy, now, LOOKED_M)
        runners = {rid: r for rid, r in self.runners.items() if r.running}
        if not runners:
            if not self.by_hand:        # taken over by hand meanwhile: the run carries on
                self.finish("stopped", "every robot has stopped")
            return
        if self.phase == "home":
            self.go_home(runners, events, now)
            return
        reason = next((f"{e}:{rid[:4]}" for rid, e, _ in events if e != "spun"), "")
        if self.phase == "spin":
            if not (set(runners) <= self.spun or now - self.started > SPIN_WAIT_S):
                return
            self.phase, reason = "explore", "spin finished"
            self.record(phase="explore")
        if not self.world.localization_status().get("ready", False):
            self.reason = "waiting for map overlap to establish relative poses"
            self.plan = Plan(self.plan.version + 1, self.reason)
            self.empty_since = self.jam_since = None
            return
        self.reason = ""
        snap = self.world.snapshot()
        grid = plan_grid(snap) if snap else None
        if grid is None:
            return
        self.inspections.update(grid)
        self.failed.reopen_changed(grid)
        self.visited.reopen_changed(grid)
        self.look_tries.reopen_changed(grid)
        # Where each robot may go, what it costs, and where it might go if every doubt went its way. Twice:
        # now, with the other robots where they stand (`costs`: its paths), and by the map alone (`open_costs`:
        # what there is to explore). A robot in a passage is not a wall across it.
        costs, open_costs, clears, stand, might = {}, {}, {}, {}, np.zeros(grid.state.shape, bool)
        for rid in runners:
            others = [(x, y, snap.radii[o]) for o, (x, y, _) in snap.poses.items() if o != rid]
            by_map, maybe = passable(grid, snap.widths[rid], snap.lost[rid])
            here = grid.cell(*snap.poses[rid][:2])
            clear = by_map & ~taken(grid, snap.radii[rid], others, PASS_M, here)
            costs[rid] = value_iteration(costmap(grid, clear, snap.widths[rid], snap.lost[rid]), start_cell(clear, here))
            open_costs[rid] = costs[rid] if not others else value_iteration(
                costmap(grid, by_map, snap.widths[rid], snap.lost[rid]), start_cell(by_map, here))
            clears[rid] = clear
            # ...and where it may stand and turn to face something: where the circle round its whole body fits.
            stand[rid] = np.where(grid.room >= need(grid, snap.radii[rid], snap.lost[rid]), costs[rid], np.inf)
            might |= maybe
        reachable = np.logical_or.reduce([np.isfinite(V) for V in open_costs.values()])
        back = round(STAND_BACK_M / grid.cell_m)
        near_costs = {rid: reach_out(V, back) for rid, V in costs.items()}
        in_reach = np.logical_or.reduce([np.isfinite(reach_out(V, back)) for V in open_costs.values()])
        beyond = value_iteration(np.where(might, 1.0, np.inf), reachable)   # steps past what a robot can reach, over what it might
        wide = np.isfinite(beyond)
        # Frontier: free or suspect cells that touch the unknown, anywhere a robot might get to. A group
        # is judged whole (one too small for a robot is left), then split: the cells a robot can get
        # to within STAND_BACK_M of are targets; a group with none it can still try lies behind a doubt.
        front = frontier_mask(grid.state, wide, (FREE, SUSPECT))
        min_cells = max(2, round(2 * max(snap.widths.values()) / grid.cell_m))
        whole = clusters(front, min_cells)
        groups = [g for g in ([c for c in g if in_reach[c]] for g in whole) if g]
        mask = np.zeros(grid.state.shape, bool)
        for g in groups:
            mask[tuple(np.array(g).T)] = True
        tried = {c: self.visited.state(grid.xy(*c), now) or self.failed.state(grid.xy(*c), now) for g in groups for c in g}
        candidates = [c for c, state in tried.items() if state is None]
        shut_in = [c for c in candidates if not any(np.isfinite(V[c]) for V in near_costs.values())]   # ...that no robot can get to just now
        jammed = len(shut_in)
        # ...and the gate of each such group: the first place on the way to it where a robot may not be.
        hidden = [g for g in whole if all(tried.get(c, "closed") == "closed" for c in g)]
        gates = {}                  # gate cell -> frontier cells behind it
        view_cells = (TRACK_M + grid.cell_m / 2) / ZONE_SPREAD / grid.cell_m    # near enough that a zone is no wider than the margin
        for g in hidden:
            way = descend(beyond, middle_cell(g)) or []         # from the last place a robot can reach, to the group
            gate = None
            if len(way) > 1:        # the thing that leaves too little room there, or failing a view of it, the way itself
                ahead = way[min(len(way) - 1, 1 + round(LOOK_FROM_M / grid.cell_m))]
                gate = next((k for k in (in_the_way(grid, way[1]), ahead) if k and any(
                    viewpoint([k], costs[rid], grid.occupied, LOOK_FROM_M / grid.cell_m, view_cells) for rid in runners)), ahead)
            if gate is not None:
                same = next((k for k in gates if math.dist(k, gate) * grid.cell_m < LOOKED_M), gate)
                gates[same] = gates.get(same, 0) + len(g)
        growth = GROWTH_M2 / grid.cell_m ** 2
        for rid, (x, y, side, reached) in just_looked:      # what did the look show?
            before = self.reach_at.pop(rid, 0)
            reach_cells = local_reach(grid, reachable, (x, y))
            r, c = grid.cell(x, y)
            there = grid.state[max(0, r - 1):r + 2, max(0, c - 1):c + 2]
            outcome = ("not seen: no view reached it" if not reached else "opened: more ground in reach" if reach_cells >= before + growth
                       else "confirmed: something is there" if (there == OCC).any() else "cleared: nothing there"
                       if not (there == SUSPECT).any() else "still doubtful")
            self.record(looked=rid, at=(round(x, 3), round(y, 3)), side_deg=round(math.degrees(side)), outcome=outcome)
            far_m = math.dist(snap.poses.get(rid, (x, y))[:2], (x, y))
            counted = self.inspections.record(grid, (x, y), side, far_m, reached,
                                               math.radians(LOOK_APART_DEG), LOOK_NEARER)
            if counted:
                self.looked.append(Look((x, y), side, far_m, before,
                                        observed=self.inspections.views[-1]))
            elif not reached:                               # no look at all: try again later
                self.look_tries.add((x, y), now, LOOKED_M)
            else:
                self.record(inspection_not_counted=rid, at=(x, y), reason="same view as before")
                self.look_tries.add((x, y), now, LOOKED_M)
        for look in self.looked:
            look.good |= local_reach(grid, reachable, look.xy) >= look.reach + growth
        valid_looks = [look for look in self.looked if look.observed is None or self.inspections.valid(look.observed)]
        had = {k: [look for look in valid_looks if math.dist(grid.xy(*k), look.xy) < LOOKED_M] for k in gates}
        sides = {k: [(look.side, look.far_m / grid.cell_m) for look in had[k]] for k in gates}      # where each gate has been looked at from
        settled = [k for k in gates if sum(not look.good for look in had[k]) >= MAX_LOOKS]         # looked at enough: unresolved
        unlooked = [(k, self.look_tries.state(grid.xy(*k), now)) for k in gates if k not in settled]
        # Frontier no robot could ever stand near: mostly free cells beside holes in a wall seen only from
        # far. Each such place gets one look from nearby, and counts for what it hides like a gate.
        shut = clusters(frontier_mask(grid.state, ~wide), min_cells)
        holes = {}
        for g in shut:          # a stretch at least two robots wide, with no look yet within what one look takes in
            k = middle_cell(g)
            near = any(math.dist(grid.xy(*k), look.xy) < HOLE_M for look in valid_looks) or any(
                math.dist(k, q) * grid.cell_m < HOLE_M for q in list(gates) + list(holes))
            if len(g) >= 2 * min_cells and not near:
                holes[k] = len(g)
                sides[k] = []
        unlooked += [(k, self.look_tries.state(grid.xy(*k), now)) for k in holes]
        hides = {**gates, **holes}

        def still_there(xy):    # the thing a robot was sent to look at is still a thing
            r, c = grid.cell(*xy)
            return grid.inside((r, c)) and bool(np.isin(grid.state[max(0, r - 1):r + 2, max(0, c - 1):c + 2], (OCC, SUSPECT)).any())

        def spot(rid, k):       # where to look at gate k from: somewhere the robot can turn, if there is such a place
            return next((cell for V in (stand[rid], costs[rid]) for cell in [viewpoint(
                [k], V, grid.occupied, LOOK_FROM_M / grid.cell_m, view_cells, sides[k], math.radians(LOOK_APART_DEG),
                LOOK_NEARER, LOOK_NEAR_M / grid.cell_m)] if cell), None)

        # A gate looked at before needs another place to stand: the same view again says the same again.
        one_sided = [k for k, state in unlooked if state is None and sides[k] and not any(spot(rid, k) for rid in runners)]
        looks = [k for k, state in unlooked if state is None and k not in one_sided]
        waiting = sum(state == "waiting" for state in tried.values()) + sum(hides[k] for k, state in unlooked if state == "waiting")
        # Verification is work even when there is no unknown cell beyond it. Only target-reaching
        # distinct views of this generation of doubt consume its observation budget. In particular,
        # looking at one point does not count as observing a whole nearby wall or a later ghost wall.
        inspection_counts = self.inspections.counts(grid)
        open_doubt = (grid.state == SUSPECT) & (inspection_counts < MAX_LOOKS)
        leftover, unviewed = {}, 0          # middle cell of a stretch to look at -> its cells; cells of the stretches nobody can look at
        for g in clusters(open_doubt, DOUBT_CELLS):
            k = middle_cell(g)
            if any(math.dist(k, q) * grid.cell_m < LOOKED_M for q in hides):    # a gate's or a hole's own doubt: looked at as that
                continue
            sides[k] = [(view.side, view.far_m / grid.cell_m)
                        for view in self.inspections.near(grid.xy(*k), LOOKED_M)]
            retry = self.look_tries.state(grid.xy(*k), now)
            if retry == "waiting":
                waiting += len(g)
            if retry is None and any(spot(rid, k) for rid in runners):
                leftover[k] = len(g)
            else:
                unviewed += len(g)
        if not shut_in:
            hides.update(leftover)
            looks += leftover

        committed = committed_inspections(self.plan, self.reach_at, runners, grid, costs,
                                         self.look_tries, now, still_there)
        targets = {rid: t for rid, t in self.plan.targets.items()
                   if rid in runners and (t.utility is not None or t.look_at is not None)}
        if not reason:
            if now - self.allocated >= REALLOCATE_S:
                reason = "timer"
            elif any(math.dist(snap.poses[rid][:2], self.allocated_at.get(rid, snap.poses[rid][:2])) >= REALLOCATE_M
                     for rid in runners):
                reason = "travelled"
            elif (candidates or looks) and any(rid not in targets for rid in runners if rid not in self.gotos and rid not in self.spare):
                reason = "robot without target"     # one the last reallocation had nothing for waits for the next
            elif candidates and any(t.look_at for t in targets.values()):
                reason = "frontier now reachable"
            elif any(t.look_at and not still_there(t.look_at) and all(math.dist(t.look_at, grid.xy(*k)) >= LOOKED_M for k in hides)
                     for t in targets.values()):
                reason = "doubt moved on"       # what the robot was going to look at has cleared as it drove, and no gate is near it
            elif any(t.look_at is None and (not grid.inside(grid.cell(*t.xy)) or not mask[grid.cell(*t.xy)])
                     for t in targets.values()):
                reason = "target explored"
        if reason:
            # A valid stop/turn/measure sequence is committed. A shrinking frontier, an empty
            # global gates dictionary, or a different robot finding a frontier cannot cancel it.
            targets = dict(committed)
            available = {rid: r for rid, r in runners.items() if rid not in committed}
            targets.update(self.allocate(grid, near_costs, groups, candidates, available))
            self.allocated = now
            self.allocated_at = {rid: snap.poses[rid][:2] for rid in runners}
            self.spare = {rid for rid in runners if rid not in targets}
        for rid, xy in self.gotos.items():
            if rid in costs:
                cell = grid.cell(*xy)
                cost = float(costs[rid][cell]) if grid.inside(cell) else math.inf
                targets[rid] = Target(xy, None, round(cost, 3) if math.isfinite(cost) else None)
        looks = [k for k in looks if not any(t.look_at and math.dist(grid.xy(*k), t.look_at) < LOOKED_M
                                              for t in targets.values())]
        # A robot with nothing surer to do looks at a gate, from a new side if it has been looked at before.
        for rid in sorted(runners):
            if rid in targets or rid in self.gotos:
                continue
            # On its way to look at something that is still there, or still a gate: the same thing from the
            # same spot, not a slightly better one. A spot or a gate that shifts as the map fills in is never
            # arrived at (the runs of 2026-11-11).
            old = self.plan.targets.get(rid)
            if old and old.look_at and rid in self.reach_at:
                gate = next((k for k in looks if math.dist(grid.xy(*k), old.look_at) < LOOKED_M), None)
                cell = grid.cell(*old.xy)
                trying = self.look_tries.state(old.look_at, now) is None        # not a look that has just failed
                if trying and (gate or still_there(old.look_at)) and grid.inside(cell) and np.isfinite(costs[rid][cell]):
                    if gate:
                        looks.remove(gate)
                    targets[rid] = old
                    continue
            spots = [(cell, k) for k in looks for cell in [spot(rid, k)] if cell]
            if spots:       # the gate that hides the most for the least travel; doubt left over only when there is no gate
                cell, gate = min(spots, key=lambda s: (s[1] in leftover, (1.0 + costs[rid][s[0]]) / hides[s[1]]))
                looks.remove(gate)
                targets[rid] = Target(grid.xy(*cell), None, round(float(costs[rid][cell]), 3), grid.xy(*gate))
                self.reach_at[rid] = local_reach(grid, reachable, grid.xy(*gate))

        # Frontier nobody can get to just now, for a robot standing in the way: it goes to a robot with nothing
        # to do that could get there by the map, and the one in the way is sent aside for it (`make_way`).
        idle = {rid: runners[rid] for rid in runners if rid not in targets and rid not in self.gotos}
        if idle and shut_in:
            targets.update(self.allocate(grid, {rid: reach_out(open_costs[rid], back) for rid in idle}, groups, shut_in, idle))
        paths, tight, held = {}, {}, {}
        for rid, target in list(targets.items()):
            # To the target itself, or as near it as the robot may stand and turn (failing that, as near as it may be).
            there = grid.cell(*target.xy)
            end = start_cell(np.isfinite(stand[rid]), there, 5)
            cells = descend(costs[rid], end) or descend(costs[rid], start_cell(clears[rid], there, 4))
            if cells is None:
                del targets[rid]          # unreachable now; the next tick reassigns
                way = descend(open_costs[rid], start_cell(np.isfinite(open_costs[rid]), there, 5))
                if way:                   # ...but for a robot in the way
                    held[rid] = way
                continue
            paths[rid], tight[rid] = self.path(grid, snap, rid, clears[rid], cells, target.xy if cells[-1] == there else grid.xy(*cells[-1]))
        self.make_way(grid, snap, runners, held, targets, paths, tight, costs, stand, clears)

        kept = [rid for rid in held if rid not in self.gotos]      # robots kept from their work by a robot in the way
        busy = candidates or targets or kept        # something to try, or a robot on its way or kept from it
        self.reason = (f"waiting for a robot to move: it stands in the way to {jammed} frontier cells" if jammed and not paths
                       else "waiting for a robot to move out of another's way" if kept and not paths
                       else "" if busy or not waiting else f"waiting to try {waiting} frontier cells again: the last try failed")
        self.empty_since = None if busy or waiting else self.empty_since or now
        # Work is left only past a robot in the way, and no robot is moving, to it or out of the way: said, not waited out for ever.
        self.jam_since = (self.jam_since or now) if (kept or jammed) and not paths and not waiting else None
        if self.phase == "explore" and ((self.empty_since and now - self.empty_since >= DONE_AFTER_S)
                                        or (self.jam_since and now - self.jam_since >= JAM_S)) \
                and not (self.patrol and self.keep_moving(grid, snap, stand, runners)):
            real = [k for k in settled if grid.occupied[k]]         # the thing is there; what is unsure is the room beside it
            left = {f"behind something doubtful, looked at {MAX_LOOKS} times and still doubtful": sum(gates[k] for k in settled if k not in real),
                    f"past something looked at {MAX_LOOKS} times and found to be there, with too little room beside it to be sure of":
                        sum(gates[k] for k in real),
                    "behind something doubtful, looked at from the only place there is to stand": sum(gates[k] for k in one_sided),
                    "behind something doubtful it could not get a look at": sum(gates[k] for k, _ in unlooked if k in gates and k not in one_sided),
                    "given up after repeated tries": sum(state == "closed" for state in tried.values()),
                    "past a robot standing in the way, with nowhere for it or the others to move": jammed if self.jam_since else 0,
                    "with no way to them that a robot could fit through": sum(len(g) for g in shut),
                    "in groups smaller than the robot": int(front.sum()) - sum(len(g) for g in whole)}
            remaining_doubt = int((grid.state == SUSPECT).sum())
            doubt = {"remaining suspect cells": remaining_doubt} if remaining_doubt else {}
            parts = [f"{n} {what}" for what, n in left.items() if n]
            unsure = [f"{n} {what}" for what, n in doubt.items() if n]
            self.outcome = (("exploration paused with frontier cells unresolved: " + "; ".join(parts) if parts
                             else "frontier exploration exhausted" if remaining_doubt else "complete: no frontier or suspect cells left")
                            + ("; map verification incomplete: " + "; ".join(unsure) if unsure else ""),
                            dict(complete=not parts and not remaining_doubt, frontier_complete=not parts,
                                 verification_complete=not remaining_doubt,
                                 unresolved={what: n for what, n in left.items() if n}, doubt=doubt,
                                 inspection=dict(at_observation_budget=int(((grid.state == SUSPECT) &
                                                                          (inspection_counts >= MAX_LOOKS)).sum()),
                                                 without_new_viewpoint=unviewed)))
            all_front = frontier_mask(grid.state, np.ones(grid.state.shape, bool), (FREE, SUSPECT))
            self.home_frontiers = set(self.inspections.keys(grid, *np.nonzero(all_front)))
            self.home_doubt = set(self.inspections.keys(grid, *np.nonzero(grid.state == SUSPECT)))
            self.phase, self.reason, self.homing, self.home_since = "home", self.outcome[0], dict.fromkeys(runners), now
            self.record(phase="home", reason=self.reason, **self.outcome[1])
            self.plan = Plan(self.plan.version + 1, "going home")
            return
        frontiers = [[grid.xy(*c) for c in g] for g in groups]
        self.plan = Plan(self.plan.version + 1, reason or self.plan.reason, frontiers, targets, paths,
                         [[grid.xy(*c) for c in g] for g in hidden], tight)
        if reason:
            self.record(plan=self.plan.version, reason=reason,
                        targets={rid: dict(xy=t.xy, utility=t.utility, cost=t.cost, look_at=t.look_at, face=t.face, aside=t.aside)
                                 for rid, t in targets.items()},
                        paths={rid: [(round(x, 3), round(y, 3)) for x, y in path] for rid, path in paths.items()})

    @staticmethod
    def path(grid, snap, rid, clear, cells, end):
        """(the path along `cells` to the point `end`, whether its first stretch is tight). Where there
        is little room to spare the path keeps to the cells with the most room; elsewhere it is cut to
        its corners."""
        snug = grid.room < need(grid, snap.widths[rid], snap.lost[rid]) + SPARE_M / 2
        corners = shortcut(cells, ~clear | snug)
        return ([snap.poses[rid][:2]] + [grid.xy(*c) for c in corners[1:-1]] + [end],
                bool(snug[tuple(np.array(cells[:max(1, round(TIGHT_AHEAD_M / grid.cell_m))]).T)].any()))

    def make_way(self, grid, snap, runners, held, targets, paths, tight, costs, stand, clears):
        """Send aside the robots that stand in another's way and are going nowhere themselves.
        `held`: robot id -> the cells of the way it would take with no robot standing in it. A robot in
        that way with a path of its own will be out of it; one without gets a target clear of the
        way, where it can turn. Lower chip IDs first: of two held up by each other the higher moves,
        unless it has nowhere to go."""
        nowhere = set()
        for rid in sorted(held):
            on_way = np.zeros(grid.state.shape, bool)
            on_way[tuple(np.array(held[rid]).T)] = True
            far = ndimage.distance_transform_edt(~on_way) * grid.cell_m    # metres from the way
            for other in sorted(runners, reverse=True):
                keep = snap.radii[rid] + snap.radii[other] + PASS_M
                at = grid.cell(*snap.poses[other][:2])
                if other == rid or other in paths or not grid.inside(at) or far[at] > keep:
                    continue        # not in the way, or on its way out of it
                if other in held and other < rid and rid not in nowhere:
                    continue        # it has the right of way: this robot moves for it, unless it has nowhere to go
                # A spot once chosen is kept while it will do: one that shifts with the map is never arrived at.
                old = self.plan.targets.get(other)
                spots = np.where(far > keep + ASIDE_M, stand[other], np.inf)
                if not np.isfinite(spots).any():        # nowhere clear with room to turn: anywhere clear
                    spots = np.where(far > keep + ASIDE_M, costs[other], np.inf)
                spot = grid.cell(*old.xy) if old and old.aside and grid.inside(grid.cell(*old.xy)) and np.isfinite(spots[grid.cell(*old.xy)]) \
                    else np.unravel_index(int(np.argmin(spots)), spots.shape)
                cells = descend(costs[other], spot) if np.isfinite(spots[spot]) else None
                if cells is None:
                    nowhere.add(other)
                    continue
                spot = (int(spot[0]), int(spot[1]))
                targets[other] = Target(grid.xy(*spot), None, round(float(costs[other][spot]), 3), aside=True)
                paths[other], tight[other] = self.path(grid, snap, other, clears[other], cells, grid.xy(*spot))

    def go_home(self, runners, events, now):
        """Nothing is left to explore: each robot drives back to where it started and faces the way it
        faced, over ground that is clear or that it has driven before. The mission is done when every
        robot is home or cannot get there; the last record says where each believes it stands, for
        comparing with where it really does. A robot in another's way home moves aside for it (`make_way`)."""
        snap = self.world.snapshot()
        grid = plan_grid(snap) if snap else None
        for rid, event, _ in events:
            was = self.plan.targets.get(rid)
            if rid not in self.homing or (was and was.aside):
                continue
            if event == "arrived":      # at home: arriving at a spot out of another's way is not that, whatever the plan says by now
                if snap is not None and math.dist(snap.poses[rid][:2], self.world.start_poses[rid][:2]) < ARRIVED_M:
                    self.homing[rid] = True
            elif event == "failed":
                self.homing[rid] = False
        targets, paths, tight, held, costs, stand, clears = {}, {}, {}, {}, {}, {}, {}
        for rid in runners:
            if grid is None or self.homing.get(rid) is not None:
                continue
            x, y, heading = self.world.start_poses[rid]
            others = [(ox, oy, snap.radii[o]) for o, (ox, oy, _) in snap.poses.items() if o != rid]
            by_map, _ = passable(grid, snap.widths[rid], snap.lost[rid])
            # Where the robot has driven it can drive again, whatever the map has come to doubt there since:
            # a pose that has slipped draws a passage narrower on the way back. The guard still has the last word.
            trail = np.zeros(grid.state.shape, bool)
            for cell in {grid.cell(px, py) for px, py in snap.trails.get(rid, [])}:
                if grid.inside(cell):
                    trail[max(0, cell[0] - 1):cell[0] + 2, max(0, cell[1] - 1):cell[1] + 2] = True
            by_map = by_map | (trail & ~grid.occupied)
            here = grid.cell(*snap.poses[rid][:2])

            def way(clear):     # (V, the cell to end on, the cells there) over `clear`; no cells: no way
                V = value_iteration(costmap(grid, clear, snap.widths[rid], snap.lost[rid]), start_cell(clear, here))
                there = start_cell(clear, grid.cell(x, y), 3)
                return V, there, descend(V, there)

            clear = by_map & ~taken(grid, snap.radii[rid], others, PASS_M, here)
            V, there, cells = way(clear)
            costs[rid], clears[rid] = V, clear
            stand[rid] = np.where(grid.room >= need(grid, snap.radii[rid], snap.lost[rid]), V, np.inf)
            if cells is None:
                by_map_way = way(by_map)[2] if others else None
                if by_map_way is None:
                    self.homing[rid] = False        # no way home by the map
                else:
                    held[rid] = by_map_way          # only a robot in the way: it moves aside, or this one waits for it
                continue
            targets[rid] = Target((x, y), None, round(float(V[there]), 3),
                                  face=(x + 100.0 * math.cos(heading), y + 100.0 * math.sin(heading)), home=True)    # far off: a heading, not a point
            paths[rid], tight[rid] = self.path(grid, snap, rid, clear, cells, (x, y))
        if grid is not None:
            self.make_way(grid, snap, costs, held, targets, paths, tight, costs, stand, clears)
        if all(self.homing.get(rid) is not None for rid in runners) or now - self.home_since > HOME_S:
            final_update = self.world.align(finalize=True)
            if final_update:
                self.record(slam=final_update)
                snap = self.world.snapshot()
                grid = plan_grid(snap) if snap else None
            # Mapping continues during the return spin. In 11_19_1924 most of the final
            # hallway doubt arrived here, after the exploration decision was already made.
            # Do not perpetually restart missions, but never publish the old complete flag.
            if grid is not None:
                self.inspections.update(grid)
                remaining = set(self.inspections.keys(grid, *np.nonzero(grid.state == SUSPECT)))
                final_front = frontier_mask(grid.state, np.ones(grid.state.shape, bool), (FREE, SUSPECT))
                new_front = set(self.inspections.keys(grid, *np.nonzero(final_front))) - self.home_frontiers
                late_doubt = len(remaining - self.home_doubt)
                details = dict(self.outcome[1])
                details.update(verification_complete=not remaining,
                               frontier_complete=bool(details.get("frontier_complete", details.get("complete"))) and not new_front,
                               doubt={"remaining suspect cells": len(remaining)} if remaining else {},
                               return_audit=dict(new_suspect_cells=late_doubt, new_frontier_cells=len(new_front)))
                details["localization_ready"] = bool(self.world.localization_status().get("ready", False))
                details["complete"] = (details["frontier_complete"] and details["verification_complete"]
                                       and details["localization_ready"])
                summary = self.outcome[0]
                if remaining or new_front:
                    summary = ("returned with map verification unresolved: "
                               f"{len(remaining)} suspect cells ({late_doubt} new during return), "
                               f"{len(new_front)} new frontier cells; further inspection required")
                elif details["complete"]:
                    summary = "complete: no frontier or suspect cells left"
                elif not details["localization_ready"]:
                    summary = "returned with relative robot poses unresolved"
                self.outcome = (summary, details)
            ends = {}
            for rid, (x, y, heading) in (snap.poses if snap else {}).items():
                sx, sy, sh = self.world.start_poses[rid]
                turned = math.degrees(wrap(heading - sh))
                ends[rid] = dict(home=bool(self.homing.get(rid)), pose=(round(x, 3), round(y, 3), round(math.degrees(heading), 1)),
                                 off_mm=round(1000 * math.hypot(x - sx, y - sy)), off_deg=round(turned, 1))
            said = ", ".join(f"{rid[:4]} home" if e["home"] else f"{rid[:4]} not home" for rid, e in ends.items())
            self.finish("done", f"{self.outcome[0]}; {said}", **self.outcome[1], home=ends)
            return
        new = {rid: t.aside for rid, t in targets.items()} != {rid: t.aside for rid, t in self.plan.targets.items()}
        self.plan = Plan(self.plan.version + 1, "going home", [], targets, paths, [], tight)
        if new:
            self.record(plan=self.plan.version, reason="going home",
                        targets={rid: dict(xy=t.xy, utility=None, cost=t.cost, look_at=None, face=t.face, aside=t.aside) for rid, t in targets.items()},
                        paths={rid: [(round(x, 3), round(y, 3)) for x, y in path] for rid, path in paths.items()})

    def on_route(self):
        """Each robot drives its route by itself (runner.py); this shows where each is headed, and
        ends the mission when no robot is driving."""
        if self.by_hand:
            return
        if not any(r.running for r in self.runners.values()):
            ends = {rid: dict(finished=r.state == "done", reason=r.reason, reached=r.leg, of=len(r.route)) for rid, r in self.runners.items()}
            said = ", ".join(f"{rid[:4]} finished" if e["finished"] else f"{rid[:4]} stopped: {e['reason']}" for rid, e in ends.items())
            self.finish("done" if all(e["finished"] for e in ends.values()) else "stopped", said, route=self.route[0], ends=ends)
            return
        self.reason = ("" if self.world.localization_status().get("ready", False)
                       else "collecting initial views; waiting for distinctive overlap to locate route robots")
        poses = self.world.poses()
        targets, paths = {}, {}
        for rid, r in self.runners.items():
            ahead = r.route[r.leg:] if r.running else []
            if ahead and rid in poses:
                targets[rid] = Target(ahead[0], None, None)
                paths[rid] = [tuple(poses[rid][:2])] + ahead
        self.plan = Plan(self.plan.version + 1, "route", [], targets, paths, [], {})

    def allocate(self, grid, costs, groups, candidates, runners) -> dict:
        if not runners:
            return {}
        free = {rid: costs[rid] for rid in runners if rid not in self.gotos}
        range_cells = self.world.cfg.max_range_m / grid.cell_m
        # Two robots' targets are far enough apart for both to stand and turn there, with room to spare.
        apart = (2 * max(r.robot.profile.footprint_radius_m for r in runners.values()) + SPARE_M) / grid.cell_m
        faces = {c: unknown_side(grid.state, c, FACE_M / grid.cell_m) for c in candidates}
        headings = {c: math.atan2(side[0] - c[0], side[1] - c[1]) for c, side in faces.items() if side}
        if self.algorithm == 2:
            allowed = set(candidates)
            centres = [c for c in map(middle_cell, groups) if c in allowed]
            choices = burgard_alg2(centres, free, grid.occupied, range_cells, apart, headings, SENSOR_FOV_RAD)
        else:
            choices = burgard_alg1(candidates, free, grid.occupied, range_cells, apart, headings, SENSOR_FOV_RAD)
        out = {}
        for rid, c in choices.items():
            side = faces.get(c.cell)
            out[rid] = Target(grid.xy(*c.cell), round(c.utility, 3), round(c.cost, 3), face=side and grid.xy(*side))
        return out

    # ---- for the page and the capture ----
    def status(self) -> dict:
        snap = self.world.snapshot()
        plan = self.plan
        connected = {r.id: r for r in self.fleet.active()}
        ids = sorted(set(connected) | set(self.runners))
        defaults = self.default_start_poses(ids)
        robots = []
        for k, rid in enumerate(ids):
            robot, runner = connected.get(rid), self.runners.get(rid)
            target, path = plan.targets.get(rid), plan.paths.get(rid)
            robots.append(dict(
                id=rid, name=robot.profile.name if robot else rid, color=COLORS[k % len(COLORS)],
                connected=robot is not None, calibrated=bool(robot and robot.profile.calibrated),
                radius=robot.profile.footprint_radius_m if robot else 0.08,
                **(runner.status() if runner else dict(state="idle", reason="", driven_m=0, running=False)),
                start_pose=self.world.start_poses.get(rid, defaults[rid]),
                pose=snap.poses.get(rid) if snap else None, trail=snap.trails.get(rid, []) if snap else [],
                target=target and dict(xy=target.xy, utility=target.utility, cost=target.cost, look_at=target.look_at,
                                       face=target.face, home=target.home, aside=target.aside),
                path=path or [], log=robot.logs[-1] if robot and robot.logs else ""))
        route = self.route and dict(name=self.route[0], robots={rid: dict(start=e["start"], waypoints=e["waypoints"])
                                                                 for rid, e in self.route[1].items()})
        session = self.fleet.capture and self.fleet.capture.path.relative_to(ROOT).parts[0]
        return dict(phase=self.phase, paused=self.paused, reason=self.reason, dry_run=self.dry_run, algorithm=self.algorithm, route=route,
                    recording=self.recording, session_project=session, ir_mode=self.ir.mode,
                    ir_reading=self.ir.patterns is not None, experiment=self.experiment,
                    patrolling=bool(self.patrol and self.patrolled and self.phase == "explore"),
                    elapsed_s=round(time.monotonic() - self.started, 1) if self.started else 0,
                    known_m2=round(snap.known_m2, 2) if snap else 0, extent=snap.extent if snap else None,
                    max_range_m=self.world.cfg.max_range_m, frontiers=plan.frontiers, blocked=plan.blocked,
                    plan=dict(version=plan.version, reason=plan.reason), robots=robots,
                    vine=self.vine.status() if self.vine is not None else None,
                    changes=[dict(cells=np.round(c["cells"], 3).tolist(), since_s=round(time.time() - c["since"]), last_s=round(time.time() - c["last"]),
                                  front=np.round(c["front"], 3).tolist()) for c in self.world.changes()],
                    localization=self.world.localization_status())

    def record(self, **fields):
        self.fleet.write(event="mission", **fields)
