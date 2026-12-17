"""Every robot's map, in one shared frame once they are joined, fed by the robot link.

Each robot keeps its own Mapper (odometry and evidence map), the same one a replay of the capture
uses (dust/analysis/replay.py), and the shared map takes every robot's frames in the order they
were taken (rrv2/sensing/team.py).

Where a robot was put down is known roughly (the start poses the page was given) or not at all
(each robot then starts at the origin of a map of its own). `align`, called by the mission as it
goes, solves the pose graph (rrv2/sensing/slam.py) and takes its corrections: where each robot's
map lies among the others' and how its pose drifted, as a correction for every moment of the run.
Until two robots' maps are joined they are separate components: the shared map holds only the
lowest robot ID's, and no robot is sent anywhere, only spun (`motion_ready`). Everything this hands
out (poses, trails, hazards, start poses) is laid by the correction for the moment it was seen.

The solve, and making the maps again with its corrections, can take seconds: they run in a process
of their own (graphwork.py), or at least outside the map lock. Changing over to the new maps holds the lock for a moment, so the robots are stopped first (`on_pause`, under
`command_lock`, which every wheel command is sent under) and nothing is sent until it is done.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import threading
import time

import numpy as np

from rrv2.explore.graphwork import WAIT_S
from rrv2.link.fleet import IMU, STATE
from rrv2.sensing import locate
from rrv2.sensing.align import moved
from rrv2.sensing.mapping import FREE, OCC, SUSPECT, UNKNOWN, MapConfig, png_bytes, state_rgb
from rrv2.sensing.mapper import Mapper, up_in_board
from rrv2.sensing.odometry import Heading, wrap, yaw_from_quat
from rrv2.sensing.team import (ALIGN_S, feed, shared_changes, shared_states, team, slam_snapshot, slam_solve, slam_make, slam_adopt,
                               robot_states)

MAP_SIZE_M = 8.0
ALIGN_SHARE = 4.0       # ...nor sooner after the last solve began than this many times what it took, so packets and plans keep their share
EXTENT_MARGIN_M = 0.4
TRAIL_EVERY = 5         # trail points sent to the page: one pose in this many
HAZARD_M = 0.6          # the guard is told about obstacle points this near the robot...
TWIST_MS = 300          # a robot's motion is measured over its poses of this long
FRESH_MS = 1000         # ...all of them from the last second, older ones only where the map has not seen through since
POSE_RADIUS_SIGMA = 2.45  # another robot is kept clear of by this many standard deviations of where it is: 95% of a round spread


@dataclass(frozen=True)
class Snapshot:
    """A copy of the shared map and the robots' poses, safe to use without the lock."""
    state: np.ndarray               # FREE / UNKNOWN / OCC / SUSPECT (rrv2/sensing/mapping.py)
    near: np.ndarray                # nearest range each cell's returns came from, metres
    origin: float
    cell_m: float
    max_range_m: float
    touched: tuple | None           # (ix0, iy0, ix1, iy1) inclusive, over every robot's map
    poses: dict                     # robot id -> (x, y, heading), shared frame
    radii: dict                     # robot id -> footprint radius: the circle the robot turns in
    widths: dict                    # robot id -> half its width: the room it needs on each side to drive on
    lost: dict                      # robot id -> metres its wheels turned that its pose did not follow
    trails: dict                    # robot id -> [(x, y), ...]
    extent: tuple                   # (x0, x1, y0, y1) metres the page draws
    known_m2: float


class World:
    def __init__(self, cfg: MapConfig | None = None, graph=None):
        """`graph`: a graphwork.GraphWorker, to solve the pose graph in a process of its own; None: solved here."""
        self.cfg = cfg or MapConfig(size_m=MAP_SIZE_M)
        self.graph = graph
        self.lock = threading.Lock()
        # Command send and the transition into a rebuild share this lock. It is
        # separate from the map lock so stopping never waits for ray integration.
        self.command_lock = threading.RLock()
        self.maps: dict[str, Mapper] = {}
        self.radii: dict[str, float] = {}
        self.widths: dict[str, float] = {}
        self.resting: dict[str, Heading] = {}   # robot -> its gyro, watched whether or not there is a run
        self.counts: dict[str, tuple] = {}      # robot -> (its encoder counts, uptime they last changed)
        self.placed: dict[str, tuple] = {}      # where each robot was put down, as the page said
        self.made = (None, None)        # the shared states as the robots made them, and the logs' lengths they were worked out at
        self.judged = (None, None)      # ...and with the vine laid over them
        self.changed = (None, [])       # ...and what has appeared on them
        self.aligned = 0.0              # when the maps were last fitted to each other
        self.align_s = 0.0              # ...and how long that took
        self.revision = 0               # goes up each time the maps are moved: what was checked before is stale
        self.placement = "approximate"  # the start poses are rough estimates, or "unknown"
        self.updating = False           # the shared map is being made again: no wheel command is sent
        self.on_pause = None            # stops every robot: set by the mission
        self.vine = None                # (the shared map's cells under the vine's tube, those seen only through it): `lay_vine`
        self.vined = 0                  # goes up each time that changes

    def shared(self):
        """(states, nearest range) of the shared map, with the vine laid over it where it has been found; worked
        out again only when a map, or the vine, has changed."""
        key = tuple((rid, len(m.live.log), m.live.anchor, m.live.revision) for rid, m in self.maps.items())
        if self.made[0] != key:
            self.made = (key, shared_states(self.maps))
        if self.judged[0] != (self.vined, key):
            states, near = self.made[1]
            if self.vine is not None:
                tube, let_go = self.vine
                states, near = states.copy(), near.copy()
                flat = states.reshape(-1)
                flat[let_go[np.isin(flat[let_go], (OCC, SUSPECT))]] = UNKNOWN
                flat[tube] = OCC
                near.reshape(-1)[tube] = 0.0        # where the tube is does not rest on how far off a wall was seen from
            self.judged = ((self.vined, key), (states, near))
        return self.judged[1]

    def changes(self) -> list:
        """What has appeared since the place was first seen (team.shared_changes), worked out again only when the map has changed."""
        with self.lock:
            if not any(m.live.poses for m in self.maps.values()):
                return []
            self.shared()
            if self.changed[0] != self.made[0]:
                self.changed = (self.made[0], shared_changes(self.maps, self.made[1][0]))
            return self.changed[1]

    def lay_vine(self, tube, let_go, moves: dict | None = None):
        """The vine as the LEDs place it (vinewatch.py), over the shared map until the next call: its tube's cells are
        occupied, and those that hold only what was seen through it are unknown again. `moves`: robot -> where the LEDs
        put its map on the shared one, for the pose graph to try."""
        with self.lock:
            if not self.maps:
                return
            self.vine, self.vined = (np.asarray(tube, int), np.asarray(let_go, int)), self.vined + 1
            backend = next(iter(self.maps.values())).slam
            if backend is not None:
                backend.proposed = dict(moves or {})

    def views(self) -> list | None:
        """Every map as it is now, without the vine, for locate.Locator."""
        with self.lock:
            if not any(m.live.poses for m in self.maps.values()):
                return None
            self.shared()
            return locate.views(self.maps, self.made[1][0])

    def framed(self, robot_id: str, data: dict):
        with self.lock:
            mapper = self.maps.get(robot_id)
            return locate.framed(mapper, data) if mapper else None

    def begin(self, start_poses: dict[str, tuple], placement: str = "approximate"):
        """Fresh maps for these robots, each starting at its pose (x, y, heading) in the shared frame."""
        with self.lock:
            if placement not in ("approximate", "unknown"):
                raise ValueError("placement must be approximate or unknown")
            self.placed = dict(start_poses)
            self.placement = placement
            self.maps = team(start_poses, self.cfg, placement=placement)
            for rid, m in self.maps.items():        # what its gyro reads at rest, learned while it waited for this
                known = self.resting.get(rid)
                if known is not None:
                    m.heading.bias, m.heading.doubt = known.bias, known.doubt
            if self.graph is not None and start_poses:
                self.graph.begin(dict(start_poses), self.cfg, placement)
            self.radii = {rid: m.profile.footprint_radius_m for rid, m in self.maps.items()}
            self.widths = {rid: m.profile.half_width_m for rid, m in self.maps.items()}
            self.made, self.judged, self.changed, self.aligned, self.vine = (None, None), (None, None), (None, []), 0.0, None
            self.revision += 1

    def reset(self):
        with self.lock:
            self.maps, self.placed, self.vine = {}, {}, None
            self.made, self.judged, self.changed = (None, None), (None, None), (None, [])
            self.revision += 1

    @property
    def start_poses(self) -> dict:
        """Where each robot started, in the shared frame as its map is laid now."""
        with self.lock:
            return {rid: self.maps[rid].live.shared(self.maps[rid].live.start, ms=0) if rid in self.maps else pose
                    for rid, pose in self.placed.items()}

    def align(self, finalize: bool = False) -> dict:
        """Solve the pose graph, if it is time to (or `finalize`: once more at the end, with the last
        part of every run), and take its corrections. Returns what the capture needs to make the same
        moves in a replay ({} for none). With a `graph` the solve goes on in its process and this returns
        at once: the corrections are taken by the first call after they are there."""
        now = time.monotonic()
        with self.lock:
            maps = self.maps
        if not maps:
            return {}
        if self.graph is not None and (self.graph.alive or self.graph.waiting):
            return self._align_apart(maps, now, finalize)
        if not finalize and now - self.aligned < max(ALIGN_S, ALIGN_SHARE * self.align_s):
            return {}
        self.aligned = now
        with self.lock:
            given = slam_snapshot(maps, finalize=finalize)
        solution = slam_solve(given) if given is not None else None
        made = None
        if solution and solution.get("geometry_changed", True):
            with self.lock:     # made from the logs as they stand, without the lock, while the robots drive on
                logs = {rid: list(m.live.log) for rid, m in maps.items()}
            made = slam_make(maps, solution, logs)
        self.align_s = time.monotonic() - now
        return self._take(maps, solution, made)

    def _align_apart(self, maps, now: float, finalize: bool) -> dict:
        graph, event = self.graph, {}
        if graph.waiting:
            found = graph.answer(WAIT_S if finalize else 0.0)
            if found is None:
                if not graph.alive:         # it died: from here on World solves for itself
                    graph.waiting = False
                return {}
            event = self._take(maps, *found)
            if not finalize:                # at the end one more solve follows, whose corrections stand for these too
                return event
        if not finalize and now - self.aligned < ALIGN_S:
            return {}
        self.aligned = now
        with self.lock:
            if maps is not self.maps:
                return {}
            fresh, proposed = graph.fresh(maps), dict(next(iter(maps.values())).slam.proposed)
        graph.ask(fresh, proposed, finalize)
        if finalize:
            found = graph.answer(WAIT_S)
            return (self._take(maps, *found) if found is not None else {}) or event
        return {}

    def _take(self, maps, solution: dict, made) -> dict:
        """Lay the maps by a solve's corrections. One for a mission since restarted is thrown away."""
        if not solution:
            return {}
        if not solution.get("geometry_changed", True):     # only the uncertainty changed: nothing to remake
            with self.lock:
                return slam_adopt(maps, solution) if maps is self.maps else {}
        # What was logged while the solve ran goes into the new maps without the lock, twice over, so that little is left for under it.
        for _ in range(2 if made is not None else 0):
            with self.lock:
                logs = {rid: list(m.live.log) for rid, m in maps.items()}
            made = slam_make(maps, solution, logs, made)
        # The link keeps renewing the last wheel command on its own: stop the robots before the map lock
        # is held for the change over, as a runner waiting on that lock could not.
        try:
            with self.command_lock:
                self.updating = True
                if self.on_pause is not None:
                    self.on_pause()
            with self.lock:
                event = slam_adopt(maps, solution, made) if maps is self.maps else {}
                if event:
                    self.revision += 1
                    self.made, self.judged, self.changed = (None, None), (None, None), (None, [])
                return event
        finally:
            with self.command_lock:
                self.updating = False

    def _covariance(self, mapper):
        return np.asarray(mapper.live.covariance_at(), dtype=float)

    def _relative_covariance(self, own, other):
        """Covariance of where `other` is as seen from `own` (x, y in own's frame, heading).

        What both share (a shift or turn of the whole team frame) cancels: two robots sure of each
        other are not kept apart by how unsure the frame is. Without the graph's cross terms for the
        pair, twice the sum is taken, which holds whatever they are. Infinite when it cannot be known.
        """
        ca, cb = self._covariance(own), self._covariance(other)
        if not (np.isfinite(ca).all() and np.isfinite(cb).all()):
            return np.diag([math.inf] * 3)
        a, b = own.live.shared(own.live.pose), other.live.shared(other.live.pose)
        c, s = math.cos(a[2]), math.sin(a[2])
        dx, dy = b[0] - a[0], b[1] - a[1]
        qx, qy = c * dx + s * dy, -s * dx + c * dy
        ha = np.array([[-c, -s, qy], [s, -c, -qx], [0.0, 0.0, -1.0]])
        hb = np.array([[c, s, 0.0], [-s, c, 0.0], [0.0, 0.0, 1.0]])
        stored = own.cross_covariances.get(other.id)
        cross = np.asarray(stored, float) if stored is not None else None
        def transport(mapper):
            jac = np.eye(3)
            if len(mapper.live.correction_graph_poses):
                now = mapper.live.shared(mapper.live.pose)
                offset = np.asarray(now[:2]) - mapper.live.correction_graph_poses[-1, :2]
                jac[:2, 2] = (-offset[1], offset[0])
            return jac
        cov = ha @ ca @ ha.T + hb @ cb @ hb.T
        if cross is None:
            cov *= 2  # Cov(u+v) <= 2(Cov(u)+Cov(v)) for arbitrary unknown correlation
        else:
            cross = transport(own) @ cross @ transport(other).T
            cov += ha @ cross @ hb.T + hb @ cross.T @ ha.T
        cov = (cov + cov.T) / 2
        eigenvalues, vectors = np.linalg.eigh(cov)
        # Floating point cancellation may leave tiny negative eigenvalues. A material
        # negative value means inconsistent covariance metadata: hold motion instead.
        if eigenvalues.min() < -1e-7:
            return np.diag([math.inf] * 3)
        return (vectors * np.maximum(eigenvalues, 0.0)) @ vectors.T

    def _relative_radius(self, own, other):
        cov = self._relative_covariance(own, other)
        if not np.isfinite(cov).all():
            return math.inf
        # The peer is guarded as a circumscribed disk, so its heading uncertainty
        # already fits inside that shape; do not add it to the radius a second time.
        return POSE_RADIUS_SIGMA * math.sqrt(max(0.0, float(np.linalg.eigvalsh(cov[:2, :2]).max())))

    def _joined(self) -> bool:
        """Every robot on one joined map, with a finite uncertainty for each pose and each pair. Under the lock."""
        maps = list(self.maps.values())
        return (bool(maps) and len({m.component for m in maps}) == 1
                and all(np.isfinite(self._covariance(m)).all() for m in maps)
                and all(np.isfinite(self._relative_covariance(a, b)).all()
                        for i, a in enumerate(maps) for b in maps[i + 1:]))

    def localization_status(self) -> dict:
        """For the page and the mission: whether the maps are joined, and each robot's map and uncertainty."""
        with self.lock:
            robots = {}
            for rid, mapper in self.maps.items():
                # A robot alone is as sure as its last check against the walls left it; among others, as the pose graph has it.
                cov = mapper.doubt if len(self.maps) == 1 else self._covariance(mapper)
                finite = np.isfinite(cov).all()
                robots[rid] = dict(component=mapper.component,
                    covariance=cov.tolist() if finite else None,
                    position_sigma_m=math.sqrt(max(0.0, float(np.linalg.eigvalsh(cov[:2, :2]).max()))) if finite else None,
                    heading_sigma_deg=math.degrees(math.sqrt(max(0.0, float(cov[2, 2])))) if finite else None)
            ready = self._joined()
            return dict(ready=ready, placement=self.placement, revision=self.revision, robots=robots,
                        reason="relative poses established" if ready else "waiting for distinctive map overlap")

    def motion_ready(self) -> bool:
        """A robot may be sent somewhere: the maps are joined and not being made again."""
        with self.lock:
            return not self.updating and self._joined()

    def feed(self, robot, kind: int, data: dict, uptime_ms: int, host_s: float | None = None):
        """Fleet's on_packet: runs in that robot's link thread. `host_s`: when the packet arrived, as the capture has it."""
        with self.lock:
            self._rest(robot.id, kind, data, uptime_ms)
            feed(self.maps, robot.id, kind, data, uptime_ms, host_s)

    def _rest(self, robot_id: str, kind: int, data: dict, uptime_ms: int):
        """Every connected robot's gyro is watched, run or no run: the longer it has stood, the better its bias is known at Start."""
        if kind == STATE:
            counts = (data["encoder_left"], data["encoder_right"])
            if self.counts.get(robot_id, (None,))[0] != counts:
                self.counts[robot_id] = (counts, uptime_ms)
        elif kind == IMU and robot_id in self.counts and data.get("gyro_rads") is not None:
            known = self.resting.get(robot_id)
            if known is None or known.ms is None or (uptime_ms - known.ms) & 0xFFFFFFFF > 60000:     # new here, or its clock began again
                known = self.resting[robot_id] = Heading()
            known.feed(uptime_ms, yaw_from_quat(*data["quat"]), float(np.dot(data["gyro_rads"], up_in_board(data["quat"]))),
                       (uptime_ms - self.counts[robot_id][1]) & 0xFFFFFFFF)

    def gyro_bias(self) -> dict:
        """Robot -> (what its gyro reads at rest, rad/s, and the variance of that) as its map began with: what a replay needs to begin alike."""
        with self.lock:
            return {rid: (m.heading.bias, m.heading.doubt) for rid, m in self.maps.items()}

    def look(self, robot_id: str, at=None):
        """The robot has stopped to look, at the thing at `at` if given: its next few frames go into the
        map although it is not moving."""
        with self.lock:
            if robot_id in self.maps:
                live = self.maps[robot_id].live
                live.look(at and live.own((*at, 0.0))[:2])

    def look_reached(self, robot_id: str) -> bool:
        """A view of the frames of the robot's last look passed over what it was for, or ended on it."""
        with self.lock:
            return robot_id in self.maps and self.maps[robot_id].live.look_reached

    def looking(self, robot_id: str) -> int:
        """Frames still to come from that look; 0 when they are all in the map."""
        with self.lock:
            mapper = self.maps.get(robot_id)
            return mapper.live.looking() if mapper else 0

    def pose(self, robot_id: str):
        with self.lock:
            mapper = self.maps.get(robot_id)
            return mapper.live.shared(mapper.live.pose) if mapper else None

    def poses(self) -> dict:
        with self.lock:
            return {rid: m.live.shared(m.live.pose) for rid, m in self.maps.items()}

    def odometry_heading(self, robot_id: str):
        with self.lock:
            mapper = self.maps.get(robot_id)
            return mapper.odometry.pose.heading_rad if mapper else None

    def wheel_travel(self, robot_id: str) -> float:
        """Everything the robot's wheels have turned, metres: it cannot have moved farther."""
        with self.lock:
            mapper = self.maps.get(robot_id)
            return mapper.odometry.wheels_m if mapper else 0.0

    def stuck(self, robot_id: str, clear: bool = False) -> bool:
        """The robot's wheels are turning and it is not moving (rrv2/sensing/mapper.py `_stuck`).
        `clear`: it is about to try something else, so judge it afresh from now."""
        with self.lock:
            mapper = self.maps.get(robot_id)
            was = bool(mapper and mapper.stuck)
            if mapper and clear:
                mapper.unstick()
            return was

    def tilted(self, robot_id: str) -> bool:
        """The robot is tilted (rrv2/sensing/mapper.py TILT_DEG): its floor readings mean nothing."""
        with self.lock:
            mapper = self.maps.get(robot_id)
            return bool(mapper and mapper.tilted)

    def leaning(self, robot_id: str) -> bool:
        """The robot has been tilted for a while: it is against something, not over a bump (LEAN_MS)."""
        with self.lock:
            mapper = self.maps.get(robot_id)
            return bool(mapper and mapper.leaning)

    def hazards(self, robot_id: str) -> np.ndarray:
        """(K, 2) obstacle points near the robot, in the shared frame, for its guard: everything it
        saw in the last second, doubtful or not, and what it saw in the 30 s before that wherever
        the map has not since been seen through. That is how a thing that has left the sensors' view
        is still there to the robot."""
        with self.lock:
            mapper = self.maps.get(robot_id)
            if mapper is None or not mapper.recent:
                return np.zeros((0, 2))
            newest = mapper.recent[-1][0]
            live = mapper.live
            fresh, old = [], []
            for stamp, raw in mapper.recent:
                # Each observation follows its capture-time correction; using the latest correction
                # for every old point would recreate the very trajectory distortion SLAM removes.
                laid = moved(live.shared((0.0, 0.0, 0.0), ms=stamp), raw)
                (fresh if (int(newest - stamp) & 0xFFFFFFFF) <= FRESH_MS else old).append(laid)
            fresh = np.vstack(fresh) if fresh else np.zeros((0, 2))
            old = np.vstack(old) if old else np.zeros((0, 2))
            if len(old):
                ix, iy, ok = live._cells(old[:, 0], old[:, 1])
                # Only a registered shared map can clear remembered observations from this robot.
                if len({m.component for m in self.maps.values()}) == 1:
                    state = self.shared()[0]
                    old = old[ok][state[iy[ok], ix[ok]] != FREE]
            points = np.vstack([fresh, old])
            x, y, _ = live.shared(live.pose)
            return points[np.hypot(points[:, 0] - x, points[:, 1] - y) <= HAZARD_M]

    def others(self, robot_id: str) -> dict:
        """The other robots of the mission, for the guard (safety.py peer_points): robot ID -> (pose,
        (forward m/s, turn rad/s) over its last TWIST_MS of poses, profile, metres its pose has lost).
        A robot that has stopped, or gone silent, stays where it was last known to be, moving as it last was."""
        with self.lock:
            out = {}
            own = self.maps.get(robot_id)
            for rid, mapper in self.maps.items():
                if rid == robot_id or own is None or mapper.component != own.component:
                    continue
                poses, twist = mapper.live.poses, (0.0, 0.0)     # not heard from yet: standing on its start
                if poses:
                    t1, x1, y1, h1 = poses[-1]
                    t0, x0, y0, h0 = next((p for p in reversed(poses) if t1 - p[0] >= TWIST_MS), poses[0])
                    dt = (t1 - t0) / 1000
                    if dt >= 0.1:
                        twist = (((x1 - x0) * math.cos(h0) + (y1 - y0) * math.sin(h0)) / dt, wrap(h1 - h0) / dt)
                out[rid] = (mapper.live.shared(mapper.live.pose), twist, mapper.profile,
                            mapper.odometry.lost_m + self._relative_radius(own, mapper))
            return out

    def lost(self, robot_id: str) -> float:
        """Metres the robot's wheels turned that its pose did not follow."""
        with self.lock:
            mapper = self.maps.get(robot_id)
            return mapper.odometry.lost_m if mapper else 0.0

    def room_behind(self, robot_id: str, most_m: float) -> float:
        """How far straight back the robot may go, up to `most_m`: over ground the map knows to be free
        across the robot's width behind its tail, with nothing known beside the tail either (the map
        need not have seen the ground the robot stands over)."""
        with self.lock:
            mapper = self.maps.get(robot_id)
            if mapper is None:
                return 0.0
            live, state, p = mapper.live, self.shared()[0], mapper.profile
            x, y, h = live.shared(live.pose)
            c, w = live.cfg.cell_m, p.half_width_m
            rear = p.outline_m[len(p.outline_m) // 2] if p.outline_m else p.footprint_radius_m
            across = np.linspace(-w, w, 2 * math.ceil(2 * w / c) + 1)

            def strip(d):       # the map across the robot's width, this far behind its centre
                ix = ((x - d * math.cos(h) - across * math.sin(h) - live.origin) / c).astype(int)
                iy = ((y - d * math.sin(h) + across * math.cos(h) - live.origin) / c).astype(int)
                inside = (ix >= 0) & (ix < live.n) & (iy >= 0) & (iy < live.n)
                return state[iy[inside], ix[inside]] if inside.all() else np.array([OCC])

            if any(np.isin(strip(d), (OCC, SUSPECT)).any() for d in np.arange(c, rear + c, c)):
                return 0.0
            back = 0.0
            while back + c <= most_m and (strip(rear + back + c) == FREE).all():
                back += c
            return back

    def snapshot(self) -> Snapshot | None:
        with self.lock:
            if not self.maps:
                return None
            lives = {rid: m.live for rid, m in self.maps.items()}
            state, near = self.shared()
            first = next(iter(lives.values()))
            touched = [t for t in (live.touched for live in ([first.also] if first.also else lives.values())) if t[2] >= 0]
            reference = self.maps[min(self.maps)].component
            # Individual panels use the same display extent. Include disconnected local
            # bounds for display only; their evidence still does not enter the shared grid.
            touched += [m.live.touched for m in self.maps.values()
                        if m.component != reference and m.live.touched[2] >= 0]
            poses = {rid: live.shared(live.pose) for rid, live in lives.items()}
            trails = {rid: list(live.shared_path())[::TRAIL_EVERY] for rid, live in lives.items()}
            radii, widths = dict(self.radii), dict(self.widths)
            # A global pose marginal cannot be added to clearance against the robot's own map:
            # the pose and the wall share transform error. Keep the existing local tracking,
            # ranging and observed-lost-travel margins. Peer uncertainty is handled separately.
            lost = {rid: m.odometry.lost_m for rid, m in self.maps.items()}
            near = near.copy()
        c, o = self.cfg.cell_m, -self.cfg.size_m / 2
        box = (min(t[0] for t in touched), min(t[1] for t in touched),
               max(t[2] for t in touched), max(t[3] for t in touched)) if touched else None
        xs = [p[0] for p in poses.values()] + ([o + box[0] * c, o + (box[2] + 1) * c] if box else [])
        ys = [p[1] for p in poses.values()] + ([o + box[1] * c, o + (box[3] + 1) * c] if box else [])
        m = EXTENT_MARGIN_M
        extent = (max(o, min(xs) - m), min(-o, max(xs) + m), max(o, min(ys) - m), min(-o, max(ys) + m))
        known = float((state != UNKNOWN).sum()) * c * c
        return Snapshot(state, near, o, c, self.cfg.max_range_m, box, poses, radii, widths, lost, trails, extent, known)

    def png(self, robot_id: str | None, extent) -> bytes | None:
        """One robot's map (or the shared one for None) cropped to `extent`: white free, black
        occupied, orange suspect, grey unknown."""
        with self.lock:
            if robot_id is None:
                if not self.maps:
                    return None
                state = self.shared()[0]
            elif robot_id in self.maps:
                state = robot_states(self.maps[robot_id])[0]
            else:
                return None
        c, o, n = self.cfg.cell_m, -self.cfg.size_m / 2, state.shape[0]
        x0, x1, y0, y1 = (min(n, max(0, round((v - o) / c))) for v in extent)
        if x1 <= x0 or y1 <= y0:
            return None
        return png_bytes(state_rgb(state[y0:y1, x0:x1])[::-1])
