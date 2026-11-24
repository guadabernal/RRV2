"""Every robot's map, in one shared frame once they are joined, fed by the robot link.

Each robot keeps its own Mapper (odometry and evidence map), the same one a replay of the capture
uses (dust/analysis/replay.py), and the shared map takes every robot's frames in the order they
were taken (rrv2/sensing/team.py).

Where a robot was put down is known roughly (the start poses the page was given) or not at all
(each robot then starts at the origin of a map of its own). `align`, called by the mission as it
goes, solves the pose graph (rrv2/sensing/slam.py) and takes its corrections: where each robot's
map lies among the others' and how its pose drifted, as a correction for every moment of the run.
Until two robots' maps are joined they are separate components, each in a frame of its own: the
shared map holds only the lowest robot ID's, and each robot goes by the map it is on (`components`,
`snapshot`). Everything this hands out (poses, trails, hazards, start poses) is laid by the correction
for the moment it was seen, in the frame of the robot's own joined map.

The solve runs on a thread of its own, outside the map lock, and can take seconds. Remaking the shared map with new
corrections holds the map lock, so the robots are stopped first (`on_pause`, under
`command_lock`, which every wheel command is sent under) and nothing is sent until it is done.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import threading
import time
import traceback

import numpy as np

from rrv2.sensing.align import moved
from rrv2.sensing.mapping import FREE, OCC, SUSPECT, UNKNOWN, MapConfig, png_bytes, state_rgb
from rrv2.sensing.mapper import Mapper
from rrv2.sensing.odometry import wrap
from rrv2.sensing.team import (ALIGN_S, feed, shared_states, team, slam_snapshot, slam_solve, slam_adopt,
                               robot_states)

MAP_SIZE_M = 8.0
EXTENT_MARGIN_M = 0.4
TRAIL_EVERY = 5         # trail points sent to the page: one pose in this many
HAZARD_M = 0.6          # the guard is told about obstacle points this near the robot...
TWIST_MS = 300          # a robot's motion is measured over its poses of this long
FRESH_MS = 1000         # ...all of them from the last second, older ones only where the map has not seen through since
SURER = np.array([1, 0, 3, 2])     # FREE, UNKNOWN, OCC, SUSPECT (mapping.py): which of two robots' states a cell takes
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
    def __init__(self, cfg: MapConfig | None = None):
        self.cfg = cfg or MapConfig(size_m=MAP_SIZE_M)
        self.lock = threading.Lock()
        # Command send and the transition into a rebuild share this lock. It is
        # separate from the map lock so stopping never waits for ray integration.
        self.command_lock = threading.RLock()
        self.maps: dict[str, Mapper] = {}
        self.radii: dict[str, float] = {}
        self.widths: dict[str, float] = {}
        self.placed: dict[str, tuple] = {}      # where each robot was put down, as the page said
        self.judged = {}                # joined map -> (the logs' lengths its states were worked out at, the states)
        self.aligned = 0.0              # when the last pose-graph solve was started
        self.solving = None             # the thread solving the pose graph
        self.solved = None              # (the maps it was for, its solution): a solve finished and not yet taken
        self.revision = 0               # goes up each time the maps are moved: what was checked before is stale
        self.placement = "approximate"  # the start poses are rough estimates, or "unknown"
        self.updating = False           # the shared map is being made again: no wheel command is sent
        self.on_pause = None            # stops every robot: set by the mission

    def shared(self, component: str | None = None):
        """(states, nearest range) of a joined map, the shared one for None; worked out again only when a
        map has changed. Under the lock. The shared map holds the maps joined to the lowest ID's. Any other
        robot's is its own, and of several joined apart from the lowest ID's, each cell is the surest any
        of them holds (occupied, then suspect, then free)."""
        root = self.maps[min(self.maps)].component
        component = None if component == root else component
        mine = self.maps if component is None else {rid: m for rid, m in self.maps.items() if m.component == component}
        key = tuple((rid, len(m.live.log), m.live.anchor, m.live.revision) for rid, m in mine.items())
        if self.judged.get(component, (None, None))[0] != key:
            if mine is self.maps:
                states = shared_states(self.maps)
            else:
                (state, near), *rest = [robot_states(m) for m in mine.values()]
                for other, other_near in rest:
                    surer = SURER[other] > SURER[state]
                    state, near = np.where(surer, other, state), np.minimum(near, other_near)
                states = state, near
            self.judged[component] = (key, states)
        return self.judged[component][1]

    def components(self) -> dict:
        """Joined map -> the robots on it, the lowest ID's (the shared map) first."""
        with self.lock:
            out = {}
            for rid in sorted(self.maps):
                out.setdefault(self.maps[rid].component, []).append(rid)
            return out

    def begin(self, start_poses: dict[str, tuple], placement: str = "approximate"):
        """Fresh maps for these robots, each starting at its pose (x, y, heading) in the shared frame. `placement`:
        how far the poses are to be trusted. "legacy": wholly, the maps lie where the robots were put down and no
        pose graph moves them (the first two-robot run, 11_19_1924, went so). "approximate" and "unknown": a pose
        graph lays the maps, from the poses as rough estimates or from none."""
        with self.lock:
            if placement not in ("approximate", "unknown", "legacy"):
                raise ValueError("placement must be approximate, unknown or legacy")
            self.placed = dict(start_poses)
            self.placement = placement
            self.maps = team(start_poses, self.cfg, placement=placement)
            self.radii = {rid: m.profile.footprint_radius_m for rid, m in self.maps.items()}
            self.widths = {rid: m.profile.half_width_m for rid, m in self.maps.items()}
            self.judged, self.aligned = {}, 0.0
            self.solving = self.solved = None       # a solve still running is for the maps before: left to end, and dropped
            self.revision += 1

    def reset(self):
        with self.lock:
            self.maps, self.placed = {}, {}
            self.judged = {}
            self.revision += 1

    @property
    def start_poses(self) -> dict:
        """Where each robot started, in the shared frame as its map is laid now."""
        with self.lock:
            return {rid: self.maps[rid].live.shared(self.maps[rid].live.start, ms=0) if rid in self.maps else pose
                    for rid, pose in self.placed.items()}

    def align(self, finalize: bool = False) -> dict:
        """Take the corrections of a pose-graph solve that has finished, and start the next when it is time to.
        Returns what the capture needs to make the same moves in a replay ({} for none). The solve runs on a
        thread of its own, so the mission goes on planning meanwhile: with the PC busy one took 81 s, and the
        robots stood through it (run 11_23_2326). `finalize`: the run is over, so wait for a solve with the last
        part of every run in it. A solve for a mission since restarted is thrown away."""
        if finalize:
            if self.solving:
                self.solving.join()
            self.solved = None
            with self.lock:
                maps = self.maps
                given = slam_snapshot(maps, finalize=True) if maps else None
            return self._adopt(maps, slam_solve(given) if given is not None else None)
        if self.solved is not None:
            (maps, solution), self.solved = self.solved, None
            return self._adopt(maps, solution)
        now = time.monotonic()
        if (self.solving and self.solving.is_alive()) or now - self.aligned < ALIGN_S:
            return {}
        self.aligned = now
        with self.lock:
            maps = self.maps
            given = slam_snapshot(maps) if maps else None
        if given is None:
            return {}

        def solve():
            try:
                solution = slam_solve(given)
                if maps is self.maps:
                    self.solved = (maps, solution)
            except Exception:       # no corrections this time; the next solve starts afresh from the logs
                traceback.print_exc()
        self.solving = threading.Thread(target=solve, daemon=True)
        self.solving.start()
        return {}

    def _adopt(self, maps, solution) -> dict:
        """Lay the maps by a solve's corrections, unless they are no longer the mission's maps."""
        if not solution or maps is not self.maps:
            return {}
        if not solution.get("geometry_changed", True):     # only the uncertainty changed: nothing to remake
            with self.lock:
                return slam_adopt(maps, solution) if maps is self.maps else {}
        # The link keeps renewing the last wheel command on its own: stop the robots before the map lock
        # is held for the remake, as a runner waiting on that lock could not.
        try:
            with self.command_lock:
                self.updating = True
                if self.on_pause is not None:
                    self.on_pause()
            with self.lock:
                event = slam_adopt(maps, solution) if maps is self.maps else {}
                if event:
                    self.revision += 1
                    self.judged = {}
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
                cov = self._covariance(mapper)
                finite = np.isfinite(cov).all()
                robots[rid] = dict(component=mapper.component,
                    covariance=cov.tolist() if finite else None,
                    position_sigma_m=math.sqrt(max(0.0, float(np.linalg.eigvalsh(cov[:2, :2]).max()))) if finite else None,
                    heading_sigma_deg=math.degrees(math.sqrt(max(0.0, float(cov[2, 2])))) if finite else None)
            ready = self._joined()
            return dict(ready=ready, placement=self.placement, revision=self.revision, robots=robots,
                        reason="relative poses established" if ready else "waiting for distinctive map overlap")

    def motion_ready(self) -> bool:
        """A robot may be sent along a route: the maps are joined and not being made again."""
        with self.lock:
            return not self.updating and self._joined()

    def feed(self, robot, kind: int, data: dict, uptime_ms: int, host_s: float | None = None):
        """Fleet's on_packet: runs in that robot's link thread. `host_s`: when the packet arrived, as the capture has it."""
        with self.lock:
            feed(self.maps, robot.id, kind, data, uptime_ms, host_s)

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
                state = self.shared(mapper.component)[0]       # the map the robot is on: it has seen through since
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
            live, state, p = mapper.live, self.shared(mapper.component)[0], mapper.profile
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

    def snapshot(self, component: str | None = None) -> Snapshot | None:
        """The shared map with every robot, for the page; or one joined map with the robots on it, for planning."""
        with self.lock:
            if not self.maps:
                return None
            reference = self.maps[min(self.maps)].component
            lives = {rid: m.live for rid, m in self.maps.items() if component in (None, m.component)}
            if not lives:
                return None
            state, near = self.shared(component)
            if component in (None, reference):
                first = next(iter(self.maps.values())).live
                touched = [t for t in (live.touched for live in ([first.also] if first.also else [first])) if t[2] >= 0]
            else:
                iy, ix = np.nonzero(state != UNKNOWN)
                touched = [(int(ix.min()), int(iy.min()), int(ix.max()), int(iy.max()))] if len(ix) else []
            if component is None:
                # Individual panels use the same display extent. Include disconnected local
                # bounds for display only; their evidence still does not enter the shared grid.
                touched += [m.live.touched for m in self.maps.values()
                            if m.component != reference and m.live.touched[2] >= 0]
            poses = {rid: live.shared(live.pose) for rid, live in lives.items()}
            trails = {rid: list(live.shared_path())[::TRAIL_EVERY] for rid, live in lives.items()}
            radii, widths = {rid: self.radii[rid] for rid in lives}, {rid: self.widths[rid] for rid in lives}
            # A global pose marginal cannot be added to clearance against the robot's own map:
            # the pose and the wall share transform error. Keep the existing local tracking,
            # ranging and observed-lost-travel margins. Peer uncertainty is handled separately.
            lost = {rid: self.maps[rid].odometry.lost_m for rid in lives}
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
