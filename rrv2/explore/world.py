"""Every robot's map, all in one shared frame, fed by the robot link.

Each robot keeps its own Mapper (odometry and evidence map), the same one a replay of the capture
uses (dust/analysis/replay.py). It is started at the robot's start pose, which puts every robot in
the shared frame, and the shared map takes every robot's frames in the order they were taken
(rrv2/sensing/mapper.py `team`).
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import threading

import numpy as np

from rrv2.sensing.mapping import FREE, OCC, SUSPECT, UNKNOWN, MapConfig, png_bytes, state_rgb
from rrv2.sensing.mapper import Mapper, feed, shared_states, team

MAP_SIZE_M = 8.0
EXTENT_MARGIN_M = 0.4
TRAIL_EVERY = 5         # trail points sent to the page: one pose in this many
HAZARD_M = 0.6          # the guard is told about obstacle points this near the robot...
TWIST_MS = 300          # a robot's motion is measured over its poses of this long
FRESH_MS = 1000         # ...all of them from the last second, older ones only where the map has not seen through since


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
        self.maps: dict[str, Mapper] = {}
        self.radii: dict[str, float] = {}
        self.widths: dict[str, float] = {}
        self.start_poses: dict[str, tuple] = {}
        self.judged = (None, None)      # the shared states, and the logs' lengths they were worked out at

    def shared(self):
        """(states, nearest range) of the shared map; worked out again only when a map has changed."""
        key = tuple((rid, len(m.live.log)) for rid, m in self.maps.items())
        if self.judged[0] != key:
            self.judged = (key, shared_states(self.maps))
        return self.judged[1]

    def begin(self, start_poses: dict[str, tuple]):
        """Fresh maps for these robots, each starting at its pose (x, y, heading) in the shared frame."""
        with self.lock:
            self.start_poses = dict(start_poses)
            self.maps = team(start_poses, self.cfg)
            self.radii = {rid: m.profile.footprint_radius_m for rid, m in self.maps.items()}
            self.widths = {rid: m.profile.half_width_m for rid, m in self.maps.items()}

    def reset(self):
        with self.lock:
            self.maps, self.start_poses = {}, {}

    def feed(self, robot, kind: int, data: dict, uptime_ms: int, host_s: float | None = None):
        """Fleet's on_packet: runs in that robot's link thread. `host_s`: when the packet arrived, as the capture has it."""
        with self.lock:
            feed(self.maps, robot.id, kind, data, uptime_ms, host_s)

    def look(self, robot_id: str, at=None):
        """The robot has stopped to look, at the thing at `at` if given: its next few frames go into the
        map although it is not moving."""
        with self.lock:
            if robot_id in self.maps:
                self.maps[robot_id].live.look(at)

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
            return mapper.live.pose if mapper else None

    def poses(self) -> dict:
        with self.lock:
            return {rid: tuple(m.live.pose) for rid, m in self.maps.items()}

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
        """The robot is tilted (dust/analysis/replay.py TILT_DEG): its floor readings mean nothing."""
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
            fresh = [p for t, p in mapper.recent if (newest - t) & 0xFFFFFFFF <= FRESH_MS]
            old = [p for t, p in mapper.recent if (newest - t) & 0xFFFFFFFF > FRESH_MS]
            live = mapper.live
            if old:
                old = np.vstack(old)
                ix, iy, ok = live._cells(old[:, 0], old[:, 1])
                state = self.shared()[0]
                fresh.append(old[ok][state[iy[ok], ix[ok]] != FREE])
            points = np.vstack(fresh)
            return points[np.hypot(points[:, 0] - live.pose[0], points[:, 1] - live.pose[1]) <= HAZARD_M]

    def others(self, robot_id: str) -> dict:
        """The other robots of the mission, for the guard (safety.py peer_points): robot ID -> (pose,
        (forward m/s, turn rad/s) over its last TWIST_MS of poses, profile, metres its pose has lost).
        A robot that has stopped, or gone silent, stays where it was last known to be, moving as it last was."""
        with self.lock:
            out = {}
            for rid, mapper in self.maps.items():
                if rid == robot_id:
                    continue
                poses, twist = mapper.live.poses, (0.0, 0.0)     # not heard from yet: standing on its start
                if poses:
                    t1, x1, y1, h1 = poses[-1]
                    t0, x0, y0, h0 = next((p for p in reversed(poses) if t1 - p[0] >= TWIST_MS), poses[0])
                    dt = (t1 - t0) / 1000
                    if dt >= 0.1:
                        twist = (((x1 - x0) * math.cos(h0) + (y1 - y0) * math.sin(h0)) / dt, math.atan2(math.sin(h1 - h0), math.cos(h1 - h0)) / dt)
                out[rid] = (tuple(mapper.live.pose), twist, mapper.profile, mapper.odometry.lost_m)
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
            x, y, h = live.pose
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
            touched = [t for t in (live.touched for live in lives.values()) if t[2] >= 0]
            poses = {rid: tuple(live.pose) for rid, live in lives.items()}
            trails = {rid: list(live.path)[::TRAIL_EVERY] for rid, live in lives.items()}
            radii, widths = dict(self.radii), dict(self.widths)
            lost = {rid: m.odometry.lost_m for rid, m in self.maps.items()}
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
                state = self.maps[robot_id].live.states()
            else:
                return None
        c, o, n = self.cfg.cell_m, -self.cfg.size_m / 2, state.shape[0]
        x0, x1, y0, y1 = (min(n, max(0, round((v - o) / c))) for v in extent)
        if x1 <= x0 or y1 <= y0:
            return None
        return png_bytes(state_rgb(state[y0:y1, x0:x1])[::-1])
