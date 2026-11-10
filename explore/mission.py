"""The team: phases, and the coordinator that turns the shared map into targets and paths.

idle -> spin (every robot turns once in place) -> explore -> done, or stopped at any time.
Twice a second (sooner when a robot reports something) the coordinator takes the shared
map, works out every robot's travel costs and the reachable frontiers, and publishes a new
Plan. Targets are reassigned with Burgard's Algorithm 1 (or 2) when a robot arrives, fails,
is blocked, joins or drops out, and otherwise every REALLOCATE_S or REALLOCATE_M of travel,
as in the paper. Between reassignments only the paths are refreshed.

Frontier behind an opening too narrow for the padded robot is not explored space: a robot with
nothing reachable is sent to the reachable spot nearest it to look closer, since a sharper view
often shows the opening is wider.

A target is a place and a way to face: a robot has arrived when it stands there, faces the
unknown side (or the narrow opening) and the map has taken fresh frames from that view
(runner.py). A target that failed is tried again after a wait, and the mission does not end
while one is waiting. It ends when nothing is left to try, and says what stayed unresolved:
frontier behind narrow openings, frontier given up after repeated tries, and frontier groups
smaller than the robot.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
import threading
import time
import traceback

import numpy as np

from allocate import burgard_alg1, burgard_alg2
from frontiers import Tried, clusters, frontier_mask, nearest_reachable, unknown_side
from grid import costmap, descend, plan_grid, shortcut, value_iteration
from runner import Runner

TICK_S = 0.5
REALLOCATE_S = 3.0
REALLOCATE_M = 0.3
SPIN_WAIT_S = 70.0          # start exploring even if a robot never reports its spin finished
DONE_AFTER_S = 2.0          # nothing left to try for this long (the plan has settled): the mission ends
START_SPACING_M = 0.30      # default start poses: a row along -y, all facing +x
LOOKED_M = 0.2              # an unreachable frontier group counts as looked at if its centre is this close to one
FAILED_M = 0.2              # frontier this close to a target that failed waits with it
ARRIVED_M = 0.1             # a target this close to one already arrived at is the same place again
FACE_M = 0.3                # on arrival, face the unknown cells within this distance of the target
COLORS = ["#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#42d4f4"]


def middle_cell(group):
    """The cell of a frontier cluster nearest its centroid."""
    r, c = np.mean(group, axis=0)
    return min(group, key=lambda cell: (cell[0] - r) ** 2 + (cell[1] - c) ** 2)


@dataclass(frozen=True)
class Target:
    xy: tuple
    utility: float | None       # None: sent by hand (click to go), or a look target
    cost: float | None
    look_at: tuple | None = None    # set: go to xy, then face this unreachable frontier and look
    face: tuple | None = None       # a frontier target: the unknown side, to face on arrival


@dataclass(frozen=True)
class Plan:
    version: int = 0
    reason: str = ""
    frontiers: list = field(default_factory=list)     # clusters of (x, y)
    targets: dict = field(default_factory=dict)       # robot id -> Target
    paths: dict = field(default_factory=dict)         # robot id -> [(x, y), ...] from the robot to its target
    blocked: list = field(default_factory=list)       # frontier clusters of (x, y) behind openings too narrow to plan through


class Mission:
    def __init__(self, fleet, world):
        self.fleet, self.world = fleet, world
        self.lock = threading.Lock()
        self.phase, self.reason = "idle", ""
        self.plan = Plan()
        self.runners: dict[str, Runner] = {}
        self.events, self.gotos, self.spun = [], {}, set()
        self.looked = []            # (x, y) of unreachable frontier groups already looked at closely
        self.new_tries()
        self.dry_run, self.algorithm = False, 1
        self.started = self.allocated = 0.0
        self.empty_since = None     # when the last reachable frontier disappeared
        self.allocated_at = {}      # robot id -> position at the last reallocation
        self.wake = threading.Event()
        threading.Thread(target=self.loop, daemon=True).start()

    # ---- commands from the page ----
    def start(self, robot_ids, start_poses: dict, dry_run=False, algorithm=1):
        robots = [self.fleet.robots.get(rid) for rid in robot_ids]
        if not robot_ids or None in robots:
            raise ValueError("pick connected robots to start")
        if not dry_run:
            lazy = [r.profile.name for r in robots if not r.profile.calibrated]
            if lazy:
                raise ValueError(f"not calibrated, so they may only dry run: {', '.join(lazy)} (analysis/profiles.py)")
        self.stop(reason="restarted")
        defaults = self.default_start_poses(robot_ids)
        poses = {rid: tuple(float(v) for v in start_poses.get(rid, defaults[rid])) for rid in robot_ids}
        self.world.begin(poses)
        with self.lock:
            self.phase, self.reason = "spin", ""
            self.dry_run, self.algorithm = bool(dry_run), 2 if int(algorithm) == 2 else 1
            self.plan = Plan()
            self.new_tries()
            self.events, self.gotos, self.spun, self.looked = [], {}, set(), []
            self.started, self.allocated, self.allocated_at = time.monotonic(), 0.0, {}
            self.empty_since = None
            self.runners = {r.id: Runner(self, r, self.dry_run) for r in robots}
        self.record(phase="spin", robots=list(robot_ids), start_poses=poses, dry_run=self.dry_run, algorithm=self.algorithm)
        self.wake.set()

    def new_tries(self):
        self.failed = Tried()               # frontier targets a robot could not reach or see from
        self.visited = Tried(max_tries=2)   # ...and ones it arrived at and looked from, should the frontier stay
        self.look_tries = Tried()           # looks at narrow openings that failed

    def stop(self, robot_id: str | None = None, reason: str = "stopped"):
        """One robot, or every robot (connected or not in the mission) for None."""
        for rid in [robot_id] if robot_id else list(self.runners):
            if rid in self.runners:
                self.runners[rid].stop(reason)
        for robot in self.fleet.active():
            if robot_id in (None, robot.id):
                self.fleet.stop(robot.id)
        if robot_id is None and self.phase in ("spin", "explore"):
            self.finish("stopped", reason)
        self.wake.set()

    def reset(self):
        self.stop(reason="reset")
        self.world.reset()
        with self.lock:
            self.phase, self.reason, self.plan, self.runners = "idle", "", Plan(), {}

    def goto(self, robot_id: str, xy):
        if robot_id not in self.runners or not self.runners[robot_id].running:
            raise ValueError("that robot is not in a running mission")
        with self.lock:
            self.gotos[robot_id] = tuple(xy)
        self.notify(robot_id, "goto")

    def notify(self, robot_id: str, event: str, xy=None):
        """From the runners: spun, arrived and failed (xy = the target; none when sent by hand), looked and
        look failed (xy = what it looked at), blocked, stopped; and goto."""
        with self.lock:
            self.events.append((robot_id, event, xy))
        self.wake.set()

    def finish(self, phase: str, reason: str):
        self.phase, self.reason = phase, reason
        for runner in self.runners.values():
            runner.stop(reason, "done" if phase == "done" else "stopped")
        self.record(phase=phase, reason=reason)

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
        with self.lock:
            events, self.events = self.events, []
        if self.phase not in ("spin", "explore"):
            return
        now = time.monotonic()
        for rid, event, xy in events:
            if event == "spun":
                self.spun.add(rid)
            if event == "failed" and xy:
                self.failed.add(xy, now, FAILED_M)
            if event == "arrived" and xy:           # it looked from there: frontier still there is not worth a third look
                self.visited.add(xy, now, ARRIVED_M, failed=False)
            if event in ("arrived", "failed") and not xy:
                self.gotos.pop(rid, None)
            if event == "looked" and xy:
                self.looked.append(tuple(xy))
            if event == "look failed" and xy:       # not looked at: try again later
                self.look_tries.add(xy, now, LOOKED_M)
        runners = {rid: r for rid, r in self.runners.items() if r.running}
        if not runners:
            self.finish("stopped", "every robot has stopped")
            return
        reason = next((f"{e}:{rid[:4]}" for rid, e, _ in events if e != "spun"), "")
        if self.phase == "spin":
            if not (set(runners) <= self.spun or now - self.started > SPIN_WAIT_S):
                return
            self.phase, reason = "explore", "spin finished"
            self.record(phase="explore")
        snap = self.world.snapshot()
        grid = plan_grid(snap) if snap else None
        if grid is None:
            return
        costs = {}
        for rid in runners:
            others = [(x, y, snap.radii[o]) for o, (x, y, _) in snap.poses.items() if o != rid]
            step = costmap(grid, snap.radii[rid], others)
            costs[rid] = value_iteration(step, grid.cell(*snap.poses[rid][:2]))
        reachable = np.zeros(grid.state.shape, bool)
        for V in costs.values():
            reachable |= np.isfinite(V)
        mask = frontier_mask(grid.state, reachable)
        min_cells = max(2, round(2 * max(snap.radii.values()) / grid.cell_m))
        groups = clusters(mask, min_cells)
        tried = {c: self.visited.state(grid.xy(*c), now) or self.failed.state(grid.xy(*c), now) for g in groups for c in g}
        candidates = [c for c, state in tried.items() if state is None]
        narrow = clusters(frontier_mask(grid.state, ~reachable), min_cells)     # frontier no robot can plan into
        unlooked = [(g, self.look_tries.state(grid.xy(*middle_cell(g)), now)) for g in narrow
                    if not any(math.dist(grid.xy(*middle_cell(g)), p) < LOOKED_M for p in self.looked)]
        looks = [g for g, state in unlooked if state is None]
        waiting = sum(state == "waiting" for state in tried.values()) + sum(len(g) for g, state in unlooked if state == "waiting")
        range_cells = self.world.cfg.max_range_m / grid.cell_m

        targets = {rid: t for rid, t in self.plan.targets.items()
                   if rid in runners and (t.utility is not None or t.look_at is not None)}
        if not reason:
            if now - self.allocated >= REALLOCATE_S:
                reason = "timer"
            elif any(math.dist(snap.poses[rid][:2], self.allocated_at.get(rid, snap.poses[rid][:2])) >= REALLOCATE_M
                     for rid in runners):
                reason = "travelled"
            elif (candidates or looks) and any(rid not in targets for rid in runners if rid not in self.gotos):
                reason = "robot without target"
            elif candidates and any(t.look_at for t in targets.values()):
                reason = "frontier now reachable"
            elif any(t.look_at is None and (not grid.inside(grid.cell(*t.xy)) or not mask[grid.cell(*t.xy)])
                     for t in targets.values()):
                reason = "target explored"
        if reason:
            targets = self.allocate(grid, costs, groups, candidates, runners)
            self.allocated = now
            self.allocated_at = {rid: snap.poses[rid][:2] for rid in runners}
        for rid, xy in self.gotos.items():
            if rid in costs:
                cell = grid.cell(*xy)
                cost = float(costs[rid][cell]) if grid.inside(cell) else math.inf
                targets[rid] = Target(xy, None, round(cost, 3) if math.isfinite(cost) else None)
        for rid in sorted(runners):     # nothing reachable for this robot: go and look closer at a narrow opening
            if rid in targets or rid in self.gotos or not looks:
                continue
            spots = [(spot[0], g) for g in looks for spot in [nearest_reachable(g, costs[rid], range_cells)] if spot]
            if spots:
                cell, group = min(spots, key=lambda s: costs[rid][s[0]])
                looks.remove(group)
                targets[rid] = Target(grid.xy(*cell), None, round(float(costs[rid][cell]), 3), grid.xy(*middle_cell(group)))

        paths = {}
        for rid, target in list(targets.items()):
            cells = descend(costs[rid], grid.cell(*target.xy))
            if cells is None:
                del targets[rid]          # unreachable now; the next tick reassigns
                continue
            corners = shortcut(cells, ~np.isfinite(costmap(grid, snap.radii[rid])))
            paths[rid] = [snap.poses[rid][:2]] + [grid.xy(*c) for c in corners[1:-1]] + [target.xy]

        busy = candidates or targets        # something to try, or a robot on its way
        self.reason = "" if busy or not waiting else f"waiting to try {waiting} frontier cells again: the last try failed"
        self.empty_since = None if busy or waiting else self.empty_since or now
        if self.phase == "explore" and self.empty_since and now - self.empty_since >= DONE_AFTER_S:
            cells = lambda found: sum(len(g) for g in found)  # noqa: E731
            left = {"behind openings too narrow for the robot, looked at from close by": cells(narrow) - cells(g for g, _ in unlooked),
                    "behind openings it could not get a look at": cells(g for g, _ in unlooked),
                    "given up after repeated tries": sum(state == "closed" for state in tried.values()),
                    "in groups smaller than the robot": int(mask.sum()) - cells(groups)}
            parts = [f"{n} {what}" for what, n in left.items() if n]
            self.finish("done", "explored, with frontier cells unresolved: " + "; ".join(parts) if parts
                        else "complete: no frontier left")
        frontiers = [[grid.xy(*c) for c in g] for g in groups]
        self.plan = Plan(self.plan.version + 1, reason or self.plan.reason, frontiers, targets, paths,
                         [[grid.xy(*c) for c in g] for g in narrow])
        if reason:
            self.record(plan=self.plan.version, reason=reason,
                        targets={rid: dict(xy=t.xy, utility=t.utility, cost=t.cost, look_at=t.look_at, face=t.face)
                                 for rid, t in targets.items()})

    def allocate(self, grid, costs, groups, candidates, runners) -> dict:
        free = {rid: costs[rid] for rid in runners if rid not in self.gotos}
        range_cells = self.world.cfg.max_range_m / grid.cell_m
        if self.algorithm == 2:
            allowed = set(candidates)
            centres = [c for c in map(middle_cell, groups) if c in allowed]
            choices = burgard_alg2(centres, free, grid.occupied, range_cells)
        else:
            choices = burgard_alg1(candidates, free, grid.occupied, range_cells)
        out = {}
        for rid, c in choices.items():
            side = unknown_side(grid.state, c.cell, FACE_M / grid.cell_m)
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
                                       face=target.face),
                path=path or [], log=robot.logs[-1] if robot and robot.logs else ""))
        return dict(phase=self.phase, reason=self.reason, dry_run=self.dry_run, algorithm=self.algorithm,
                    elapsed_s=round(time.monotonic() - self.started, 1) if self.started else 0,
                    known_m2=round(snap.known_m2, 2) if snap else 0, extent=snap.extent if snap else None,
                    max_range_m=self.world.cfg.max_range_m, frontiers=plan.frontiers, blocked=plan.blocked,
                    plan=dict(version=plan.version, reason=plan.reason), robots=robots)

    def record(self, **fields):
        if self.fleet.capture:
            self.fleet.capture.write(event="mission", **fields)
