"""The map: what each small volume of space has been seen to hold, and how well.

A LiveMap is fed Clouds (rrv2/sensing/cloud.py) and the robot's odometry. The pose of a frame is the
odometry (encoder distance along IMU heading, with the scan fixes of rrv2/sensing/mapper.py) at its
capture time, from the start pose on. Nothing here matches scans: rrv2/sensing/matching.py does.

Evidence is kept per cell (2 cm square) and per height bin (2 cm) from the floor to the top of the
robot, so a low thing under a clear view above it stays in the map:
- `hit`: returns that would stop the robot there. A zone is `ZONE_SPREAD` of its range wide, so a
  return's weight of one is spread across that width: from 0.15 m it marks one cell, from 0.6 m a
  smear of three, a third each. One near return, or a few far ones, make a cell occupied.
- `doubt`: the same for doubtful returns (zones astride an edge). An edge that fools one view lies
  along that view's line of sight, and a thing is there from anywhere: so doubtful returns count
  like hits once they have come from two views well apart (`views`), and not before. Any number
  from one place only says the same thing again.
- `views`: the directions, in sixteenths of a turn, a cell's returns were seen from.
- `passes`: zones that saw through the cell, on the way to something farther. A zone is a cone:
  every cell across it is passed, with the same one-over-its-width weight a return there would get,
  times the return's own weight. A doubtful return at a depth step clears only up to the nearer
  side of the step (Cloud.clear).
- `since`: passes since the cell's last return of either kind. A return on a cell that has been
  seen through since its last one starts that cell's doubt and views afresh.
- `drop`, `floor`, `floor_since`, per cell: the floor seen missing, seen, and seen since.

What the planner is told about a cell (`states`), from the bins a robot would occupy:
- OCC: hits outweigh a share of the passes, or the floor is missing. Slow to overturn.
- SUSPECT: some return, not enough to be OCC, and not yet seen through since by twice its own
  weight. A robot does not drive into it; a couple of clear views from near overturn it, and a
  single one overturns the faint mark a far, noisy return leaves beside a wall.
- FREE: seen through at the height of a robot's body, nothing there. A view that passed above
  the body says nothing about what stands below it. The floor is taken to carry on under free
  space; a thing lower than the lowest view through a far cell is found when the robot is near.
  UNKNOWN: nothing seen.
Nothing is decided for good: every state follows from the counts, and the counts keep changing.

Things that move (a vine that grows, or steers): a return where the map has seen nothing but free space, on its
cell and all round it, up to its height, is something that has appeared (`new_at`: when). The passes from before
say nothing of it, so it is mapped at once and not outvoted by them; it is not taken for a fixed part of the place
until it has stood there `settle_s` (`unsettled`: rrv2/sensing/mapper.py finds the robot by fixed walls only). What
has been looked through `gone_passes` times since its last return has gone, and is forgotten (`went_at`, `gone`).
`appeared` gives the patches of new things that are there now. A robot standing still adds no frames but for what is
new in them.

Which frames go in: a sensor adds a frame only after the robot has moved or turned a little since
that sensor's last one (a keyframe), so a parked robot does not pile the same view up. `look()`
lets a robot that stands still on purpose add a few more. Every frame that goes in is kept in `log`
with the pose it was placed at, in order with the discs cleared under the robot, so the map can be
made again from the log when the poses are corrected (rrv2/sensing/team.py `slam_place`).

Several robots: each keeps its own map, and every frame and disc that goes into one also goes
into the map they share (`also`; rrv2/sensing/team.py `team`), in the order the frames were taken.
Adding the robots' maps up afterwards does not do: `since` is passes since that robot's own last
return, so one robot's old passes would clear another's new return. In the shared map a pass
counts toward `since` only when it is known to have come after the cell's last return: by the
same robot, or by another more than ORDER_S later by the clock they share. Two views that cannot
be put in order leave the doubt standing.

A robot's own map is as its odometry drew it. Where it lies in the team's frame is a correction
that can differ over the run (`corrections`: time, x, y, turn, from the pose graph in
rrv2/sensing/slam.py); `shared(pose, ms)` lays a pose by the correction for that moment, so a
frame from the start of a run is not moved by how the heading has drifted since. What goes into
the shared map goes in so laid, and only once the robot's map is joined to the team's (`fuse`).
The log keeps when each frame and disc was taken, so the maps can be made again when the
corrections change (rrv2/sensing/team.py `slam_place`). `anchor` is where the map starts in the
shared frame: the first correction, or the one shift and turn of the earlier rigid fit
(rrv2/sensing/align.py), kept for comparison. The states are what the
evidence says given the poses; they are not probabilities, and do not allow for a pose being wrong.
"""
from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass, replace
import math
import struct
import zlib

import numpy as np

from rrv2.sensing.cloud import DROP, FLOOR, HIT, OVER
from rrv2.sensing.odometry import wrap
from rrv2.sensing.pointcloud import ZONE_SPREAD

FREE, UNKNOWN, OCC, SUSPECT = range(4)
BIN_M = 0.02            # height of one bin; bin 0 is the floor's own 2 cm and holds no obstacles
NEWS_MS, NEWS_POINTS = 500, 3       # a robot standing still puts in what is new no oftener than this, and not fewer returns of it than this
NEW_CELLS, NEW_SOLID = 16, 6        # `appeared`: the least cells of something new, and the least of them occupied
ORDER_S = 0.1           # two robots' views taken within this of each other cannot be put in order: a range is an
                        # average over the 100 ms it was measured in, and the robots' clocks are matched to a few ms
SHADE = {FREE: 235, UNKNOWN: 128, OCC: 0, SUSPECT: 80}      # grey level of each state in pictures


@dataclass
class MapConfig:
    cell_m: float = 0.02
    size_m: float = 6.0                # square map centred on the origin
    top_m: float = 0.12                # evidence is kept up to this height: above the tallest robot plus clearance
    free_below_m: float = 0.08         # only passes below this height make a column free: higher ones went over a robot's body
    apart: int = 2                     # views this many sixteenths of a turn apart (over 22.5 degrees) are two views
    max_range_m: float = 1.2
    occupied: float = 1.0              # hit weight, less `pass_share` of the passes, that makes a cell occupied
    pass_share: float = 1 / 6          # six passes undo one hit
    clear_passes: float = 2.0          # pass weight since a cell's last return that clears a suspect cell, or twice
                                       # what the cell's returns weigh if that is less: a faint far return clears easily
    new_passes: float = 10.0           # a return where the map has seen this much pass no higher than it, and nothing ever, is a thing that has appeared
    settle_s: float = 20.0             # ...and is taken for a fixed part of the place once it has stood there this long
    gone_passes: float = 12.0          # pass weight since a cell's last return that says what was there has gone
    free_passes: float = 1.0           # pass weight that makes an empty cell free
    keyframe_m: float = 0.02           # integrate frames only after this much travel...
    keyframe_deg: float = 2.0          # ...or this much turn since the last integration
    look_frames: int = 3               # frames each sensor adds from one spot when the robot stops to look
    keep_hits: bool = False            # remember every obstacle point and every pose (offline reports)


def two_views(views: np.ndarray, apart: int) -> np.ndarray:
    """Where the views a cell was seen from (bits, one per sixteenth of a turn) do not all fit
    within `apart` neighbouring sixteenths: it was seen from two places well apart."""
    together = np.zeros(views.shape, bool)
    for k in range(16):
        window = sum(1 << ((k + j) % 16) for j in range(apart))
        together |= (views & ~np.uint16(window)) == 0
    return ~together


def column_states(cfg: MapConfig, hit, doubt, passes, since, drop, floor, floor_since, views) -> np.ndarray:
    """(n, n) FREE / UNKNOWN / OCC / SUSPECT from the evidence arrays (see the module text)."""
    band = slice(1, None)
    seen = hit + doubt
    counted = np.where(two_views(views, cfg.apart), seen, hit)
    solid = (counted - cfg.pass_share * passes >= cfg.occupied)[band]
    unsure = ((seen > 0) & (since < np.minimum(cfg.clear_passes, 2 * seen)))[band] & ~solid
    no_floor = (drop - cfg.pass_share * floor >= 1) & (floor_since < cfg.clear_passes)
    state = np.full(drop.shape, UNKNOWN, np.uint8)
    state[passes[1:int(math.ceil(cfg.free_below_m / BIN_M))].sum(axis=0) >= cfg.free_passes] = FREE
    state[unsure.any(axis=0)] = SUSPECT
    state[solid.any(axis=0) | no_floor] = OCC
    return state


class LiveMap:
    def __init__(self, cfg: MapConfig | None = None, start=(0.0, 0.0, 0.0)):
        """`start` is the robot's pose (x, y, heading) in the map's frame when its odometry begins."""
        self.cfg = cfg or MapConfig()
        self.n = int(round(self.cfg.size_m / self.cfg.cell_m))
        self.nz = int(math.ceil(self.cfg.top_m / BIN_M))
        self.origin = -self.cfg.size_m / 2
        self.start = tuple(start)                         # map = R(heading) * odom + (x, y)
        self.poses = deque(maxlen=600)                    # odometry (ms, x, y, heading)
        self.path = deque(maxlen=8000)                    # (x, y) in the map
        self.path_ms = deque(maxlen=8000)                 # matching capture times for revisable trajectories
        self.pose = tuple(start)                          # latest pose in the map
        self.last_seq = {}                                # sensor -> seq of its newest frame: a repeat is dropped
        self.look_left = {}                               # sensor -> frames it may still add standing still
        self.look_at, self.look_reached = None, False     # what the last look was for, and whether a view reached it
        self.keyframes = {}                               # sensor -> pose of its last integrated frame
        self.observations = []                            # (sensor, seq, t_ms, x, y, heading) of every frame integrated
        self.log = []                                     # ("frame", pose, Cloud, rows, when) and ("disc", x, y, radius, odometry ms), in order
        self.last_disc, self.news_ms = None, {}           # news_ms: sensor -> when a still robot last put in something new
        self.frames = self.rays = self.skipped = 0
        self.also, self.who = None, 0                     # the map shared with other robots, and this robot's number in it
        self.anchor = None                                # the move (x, y, turn) that lays this map in the shared frame; None: as placed
        self.corrections = np.zeros((0, 4))               # (odometry ms, x, y, turn): how this map lies in the team's frame, over time
        self.correction_covariances = np.zeros((0, 3, 3)) # ...how sure each of those is
        self.correction_raw_poses = np.zeros((0, 3))      # ...the pose in this map at each, and as the graph has it
        self.correction_graph_poses = np.zeros((0, 3))
        self.initial_covariance = np.zeros((3, 3))        # how sure where the robot was put down is: infinite for unknown
        self.revision = 0                                 # of the corrections: goes up each time they change
        self.fuse = True                                  # this map goes into the shared one: false until it is joined
        self.hits = [] if self.cfg.keep_hits else None    # (x, y, t_ms) of every obstacle point integrated
        self.track = [] if self.cfg.keep_hits else None   # every odometry pose, for placing frames again
        self._clear()

    def _clear(self):
        shape = (self.nz, self.n, self.n)
        self.hit, self.doubt = np.zeros(shape, np.float32), np.zeros(shape, np.float32)
        self.passes, self.since = np.zeros(shape, np.float32), np.zeros(shape, np.float32)
        self.drop, self.floor = np.zeros(shape[1:], np.float32), np.zeros(shape[1:], np.float32)
        self.floor_since = np.zeros(shape[1:], np.float32)
        self.views = np.zeros(shape, np.uint16)
        self.near = np.full(shape[1:], np.inf, np.float32)        # nearest range the returns now on the cell came from
        self.new_at = np.full(shape[1:], np.inf)        # when something appeared on the cell, where the map had been free (`_appeared`); inf: nothing has
        self.went_at = np.full(shape[1:], np.inf)       # when what was on the cell was last found gone
        self.seen_at = None     # a map several robots add to: when and by which of them each voxel last had a return, and
                                # each cell last had the floor missing (`_stamps`)
        self.touched = [self.n, self.n, -1, -1]                   # min ix, min iy, max ix, max iy

    # ---- poses ----
    def in_map(self, x: float, y: float, heading: float):
        tx, ty, th = self.start
        c, s = math.cos(th), math.sin(th)
        return c * x - s * y + tx, s * x + c * y + ty, heading + th

    def add_pose(self, ms: int, x: float, y: float, heading: float):
        self.poses.append((float(ms), x, y, heading))
        if self.track is not None:
            self.track.append((float(ms), x, y, heading))
        self.pose = self.in_map(x, y, heading)
        self.path.append(self.pose[:2])
        self.path_ms.append(float(ms))

    def transform_at(self, ms=None):
        """The correction (x, y, turn) at odometry time `ms` (None: now), between the two either side of it;
        before the first, the first (ms=0 is where the robot started: home), after the last, the last."""
        knots = self.corrections
        if not len(knots):
            return self.anchor or (0.0, 0.0, 0.0)
        ms = (self.poses[-1][0] if self.poses else knots[-1, 0]) if ms is None else ms
        return tuple(float(np.interp(ms, knots[:, 0], values)) for values in
                     (knots[:, 1], knots[:, 2], np.unwrap(knots[:, 3])))

    def shared(self, pose, ms=None):
        """A pose (x, y, heading) of this map, in the frame the team shares, as laid at time `ms` (None: now)."""
        ax, ay, ath = self.transform_at(ms)
        c, s = math.cos(ath), math.sin(ath)
        return c * pose[0] - s * pose[1] + ax, s * pose[0] + c * pose[1] + ay, pose[2] + ath

    def own(self, pose, ms=None):
        """A pose in the shared frame, in this map."""
        ax, ay, ath = self.transform_at(ms)
        c, s = math.cos(ath), math.sin(ath)
        return c * (pose[0] - ax) + s * (pose[1] - ay), -s * (pose[0] - ax) + c * (pose[1] - ay), pose[2] - ath

    def shared_path(self):
        """The trail in the team's frame, each point laid by the correction for when it was driven: [(x, y), ...]."""
        if not len(self.path):
            return []
        (x, y), knots = np.array(self.path, float).T, self.corrections
        if len(knots):
            ax, ay, turn = (np.interp(np.array(self.path_ms), knots[:, 0], v) for v in (knots[:, 1], knots[:, 2], np.unwrap(knots[:, 3])))
        else:
            ax, ay, turn = self.anchor or (0.0, 0.0, 0.0)
        c, sn = np.cos(turn), np.sin(turn)
        return list(zip((c * x - sn * y + ax).tolist(), (sn * x + c * y + ay).tolist()))

    def covariance_at(self, ms=None, pose=None):
        """How unsure the pose at time `ms` (None: now) is, in the team's frame: the graph's covariance at the
        nearest correction, plus slip with the distance driven and heading drift with the time since.
        Those come from noise assumed, not measured. Before the map is joined: how sure its placing was."""
        if not self.fuse or not len(self.corrections):
            return self.initial_covariance.copy()
        times = self.corrections[:, 0]
        latest = ms is None
        ms = (self.poses[-1][0] if self.poses else times[-1]) if latest else ms
        values = self.correction_covariances
        node = int(np.argmin(np.abs(times - ms)))
        cov = values[node].copy()
        distance = 0.0
        if len(self.correction_raw_poses) == len(times):
            if pose is None:
                pose = (self.pose if latest else self.start if ms <= 0 else
                        tuple(float(np.interp(ms, times, self.correction_raw_poses[:, j])) for j in range(3)))
            query = self.shared(pose, ms)
            offset = np.asarray(query[:2]) - self.correction_graph_poses[node, :2]
            jac = np.eye(3)
            jac[:2, 2] = (-offset[1], offset[0])
            cov = jac @ cov @ jac.T
            distance = float(np.linalg.norm(np.asarray(pose[:2]) - self.correction_raw_poses[node, :2]))
        dt = abs(ms - times[node]) / 1000 if ms > 0 else 0.0
        # Heading uncertainty translates into position uncertainty through the
        # lever arm above. Additional slip grows with travel, not wall-clock
        # waiting at a stationary point.
        return cov + np.diag([(0.05 * distance) ** 2, (0.05 * distance) ** 2, math.radians(0.20 * dt) ** 2])

    def nudge(self, dx: float, dy: float, turn: float = 0.0):
        """The robot is (dx, dy), and turned by `turn`, from where its odometry had it; the poses still remembered are
        moved with it, turned about where it stands."""
        if self.poses:
            _, x0, y0, _ = self.poses[-1]
            c, s = math.cos(turn), math.sin(turn)
            self.poses = deque(((t, x0 + c * (x - x0) - s * (y - y0) + dx, y0 + s * (x - x0) + c * (y - y0) + dy, h + turn) for t, x, y, h in self.poses),
                               maxlen=self.poses.maxlen)
        if self.poses:
            self.pose = self.in_map(*self.poses[-1][1:])

    def odom_at(self, ms: float, poses=None):
        poses = self.poses if poses is None else poses
        if not poses:
            return None
        if len(poses) == 1:
            return poses[0][1:]
        t = np.fromiter((p[0] for p in poses), float)
        x = np.fromiter((p[1] for p in poses), float)
        y = np.fromiter((p[2] for p in poses), float)
        h = np.unwrap(np.fromiter((p[3] for p in poses), float))
        ms = min(max(ms, t[0]), t[-1])
        return float(np.interp(ms, t, x)), float(np.interp(ms, t, y)), float(np.interp(ms, t, h))

    # ---- frames ----
    def add_cloud(self, cloud, keep=None, at: float = 0.0):
        """`keep` is a boolean mask over the cloud's points, for callers that drop some (points on another robot).
        `at`: when the frame was taken, seconds by a clock every robot shares; only the shared map uses it."""
        odom = self.odom_at(cloud.t_ms)
        if odom is None or self.last_seq.get(cloud.sensor) == cloud.seq:
            return
        self.last_seq[cloud.sensor] = cloud.seq
        self.frames += 1
        # Each sensor contributes once per pose region; repeated samples must not pile up.
        # A robot that stopped to look is the exception, for `look_frames` frames.
        cfg, sensor = self.cfg, cloud.sensor
        pose, previous = self.in_map(*odom), self.keyframes.get(sensor)
        if previous is not None and not self.look_left.get(sensor):
            moved = math.hypot(pose[0] - previous[0], pose[1] - previous[1])
            turned = abs(wrap(pose[2] - previous[2]))
            if moved < cfg.keyframe_m and turned < math.radians(cfg.keyframe_deg):
                # Standing still, only what is new goes in: something is moving in front of the robot.
                news = self._news(cloud, pose, keep) if cloud.t_ms - self.news_ms.get(sensor, -math.inf) >= NEWS_MS else None
                if news is None or news.sum() < NEWS_POINTS:
                    self.skipped += 1
                    return
                keep, self.news_ms[sensor] = news, cloud.t_ms
        self.keyframes[sensor] = pose
        self.observations.append((sensor, cloud.seq, cloud.t_ms, *pose))
        cloud = replace(cloud, frame=None)      # the log keeps the points, not the raw frame
        keep = slice(None) if keep is None else keep
        if self.look_left.get(sensor):
            self.look_left[sensor] -= 1
            if self.look_at is not None and not self.look_reached:      # did a view of this frame reach what the look is for?
                tip, eye = self.to_world(cloud.points[keep], pose), self.to_world(cloud.origin[None], pose)[0]
                ray, to = tip - eye, np.array(self.look_at) - eye
                along = np.clip(ray @ to / np.maximum((ray ** 2).sum(axis=1), 1e-9), 0.0, 1.0)
                miss = np.hypot(*(along[:, None] * ray - to).T)
                # A projected ray above/below the chassis, or beyond the near
                # side of a depth step, is not a verification of this cell.
                z = cloud.origin[2] + along * (cloud.points[keep, 2] - cloud.origin[2])
                clear = cloud.clear[keep]
                body_ray = (z >= BIN_M) & (z < cfg.free_below_m) & (along <= clear)
                endpoint = (cloud.kind[keep] == HIT) & (np.hypot(*(tip - np.array(self.look_at)).T) <= cfg.cell_m)
                self.look_reached = bool(((miss <= cfg.cell_m + ZONE_SPREAD * along * np.hypot(*ray.T) / 2)
                                          & (body_ray | endpoint)).any())
        self.log.append(("frame", pose, cloud, keep, at))
        self._integrate(pose, cloud, keep, at=cloud.t_ms / 1000)
        if self.also is not None and self.fuse:
            self.also._integrate(self.shared(pose, cloud.t_ms), cloud, keep, self.who, at)

    def look(self, at=None):
        """The robot has stopped to look: let each sensor add `look_frames` more frames from where it
        stands. `looking()` counts down to 0 as they go in. `at` (x, y): what the look is for;
        `look_reached` then says whether a view of any of those frames passed over it or ended on it."""
        self.look_left = dict.fromkeys(self.last_seq, self.cfg.look_frames)
        self.look_at, self.look_reached = at, False

    def looking(self) -> int:
        return sum(self.look_left.values())

    def to_world(self, points: np.ndarray, pose=None) -> np.ndarray:
        """Body-frame (N, 2+) points at `pose`, or at the robot's latest pose: (N, 2)."""
        x, y, h = pose or self.pose
        c, s = math.cos(h), math.sin(h)
        return np.stack([x + c * points[:, 0] - s * points[:, 1], y + s * points[:, 0] + c * points[:, 1]], axis=1)

    def _cells(self, x, y):
        ix = np.floor((x - self.origin) / self.cfg.cell_m).astype(int)
        iy = np.floor((y - self.origin) / self.cfg.cell_m).astype(int)
        ok = (ix >= 0) & (ix < self.n) & (iy >= 0) & (iy < self.n)
        return ix, iy, ok

    def _touch(self, ix, iy):
        if len(ix):
            self.touched = [min(self.touched[0], int(ix.min())), min(self.touched[1], int(iy.min())),
                            max(self.touched[2], int(ix.max())), max(self.touched[3], int(iy.max()))]

    def _stamps(self):
        if self.seen_at is None:
            shape = self.hit.shape
            self.seen_at = (np.full(shape, -np.inf), np.full(shape, -1, np.int8), np.full(shape[1:], -np.inf), np.full(shape[1:], -1, np.int8))
        return self.seen_at

    @staticmethod
    def _after(when, by, who, at) -> np.ndarray:
        """Which of these cells' last returns (`when`, `by`) a view by robot `who` at `at` is known to have come after."""
        return (by == who) | (at > when + ORDER_S)

    def _integrate(self, pose, cloud, keep, who=None, at: float = 0.0):
        """One frame's evidence into the arrays. `who` (and `at`) only in a map several robots add to:
        which of them took the frame, and when by the clock they share."""
        cfg, cell = self.cfg, self.cfg.cell_m
        hit_at, hit_by, drop_at, drop_by = self._stamps() if who is not None else (None,) * 4
        points, kind = cloud.points[keep], cloud.kind[keep]
        if not len(points):
            return
        xy = self.to_world(points, pose)
        ox, oy = self.to_world(cloud.origin[None], pose)[0]
        oz = float(cloud.origin[2])
        d = np.stack([xy[:, 0] - ox, xy[:, 1] - oy, points[:, 2] - oz], axis=1)
        length = np.maximum(np.linalg.norm(d, axis=1), 1e-6)
        flat = np.hypot(d[:, 0], d[:, 1])
        unit = d / length[:, None]

        # Free space: along every ray that crossed the robot's height, up to one zone's width short
        # of its return (the return could lie anywhere in the zone), and no farther than the range.
        ray = np.isin(kind, (HIT, FLOOR, OVER))
        sure = length if cloud.clear is None else length * cloud.clear[keep]
        free = np.maximum(0.0, sure - np.maximum(cell, ZONE_SPREAD * sure))
        free = np.minimum(free, cfg.max_range_m * length / np.maximum(flat, 1e-6))
        steps = np.where(ray, np.ceil(free / cell), 0).astype(int)
        side = np.stack([-d[:, 1], d[:, 0]], axis=1) / np.maximum(flat, 1e-6)[:, None]      # across each ray, on the floor
        if steps.sum():
            # The zone is a cone, not a line: at each step along it, every cell across its width is
            # passed, each with the weight a cell has in a zone that wide.
            ray_id = np.repeat(np.arange(len(points)), steps)
            rho = (np.arange(steps.sum()) - np.repeat(np.cumsum(steps) - steps, steps) + 0.5) * cell
            across = np.clip(np.rint(ZONE_SPREAD * rho / cell), 1, 8).astype(int)
            iz = np.floor((oz + unit[ray_id, 2] * rho) / BIN_M).astype(int)
            inside = (iz >= 0) & (iz < self.nz) & (rho < free[ray_id])
            keys, weights = [], []
            for j in range(int(across.max())):
                m = inside & (across > j)
                off = (j - (across[m] - 1) / 2) * cell
                ix, iy, ok = self._cells(ox + unit[ray_id[m], 0] * rho[m] + side[ray_id[m], 0] * off,
                                         oy + unit[ray_id[m], 1] * rho[m] + side[ray_id[m], 1] * off)
                keys.append(ray_id[m][ok] * self.hit.size + (iz[m][ok] * self.n + iy[ok]) * self.n + ix[ok])
                weights.append(cloud.weight[keep][ray_id[m][ok]] / across[m][ok])
                self._touch(ix[ok], iy[ok])
            keys, first = np.unique(np.concatenate(keys), return_index=True)        # once per ray and cell
            voxel, weight = keys % self.hit.size, np.concatenate(weights)[first].astype(np.float32)
            np.add.at(self.passes.reshape(-1), voxel, weight)
            if who is not None:
                weight = weight * self._after(hit_at.reshape(-1)[voxel], hit_by.reshape(-1)[voxel], who, at)
            np.add.at(self.since.reshape(-1), voxel, weight)

        # Returns the robot would touch: spread across the zone's width at that range.
        thing = kind == HIT
        if thing.any():
            fresh = self._appeared(xy[thing], points[thing, 2])
            if fresh.any():
                ix, iy, _ = self._cells(*xy[thing][fresh].T)
                ry, rx, free, _ = self._round(iy, ix, points[thing, 2][fresh])      # a return is a cell or three wide: the free cells round it are marked with it
                self.new_at[ry[free], rx[free]] = np.minimum(self.new_at[ry[free], rx[free]], at)
                sure = free & ~cloud.doubt[keep][thing][fresh][:, None]
                iy, ix = ry[sure], rx[sure]                 # what is there now was not when the rays passed: they say nothing of it
                self.passes[:, iy, ix], self.since[:, iy, ix] = 0, 0
            width = np.clip(np.rint(ZONE_SPREAD * length[thing] / cell), 1, 8).astype(int)
            side = side[thing]
            iz = np.floor(points[thing, 2] / BIN_M).astype(int)
            share = (cloud.weight[keep][thing] / width).astype(np.float32)
            doubt, reach = cloud.doubt[keep][thing], length[thing].astype(np.float32)
            view = np.uint16(1) << (np.floor(np.arctan2(-d[thing, 1], -d[thing, 0]) / (math.pi / 8)).astype(int) % 16).astype(np.uint16)
            for j in range(int(width.max())):
                m = width > j
                off = (j - (width[m] - 1) / 2) * cell
                ix, iy, ok = self._cells(xy[thing][m, 0] + side[m, 0] * off, xy[thing][m, 1] + side[m, 1] * off)
                ok &= (iz[m] >= 1) & (iz[m] < self.nz)
                where = (iz[m][ok], iy[ok], ix[ok])
                # What was here before has been seen through since: its doubt and its views are gone,
                # and with nothing left on the cell, so is the range it was seen from.
                was = self.hit[where] + self.doubt[where]
                gone = tuple(w[(was > 0) & (self.since[where] >= np.minimum(cfg.clear_passes, 2 * was))] for w in where)
                self.doubt[gone], self.views[gone] = 0, 0
                self.near[iy[ok], ix[ok]] = np.where(self._held(iy[ok], ix[ok]), self.near[iy[ok], ix[ok]], np.inf)
                np.bitwise_or.at(self.views, where, view[m][ok])
                clean = ~doubt[m][ok]
                np.add.at(self.hit, tuple(w[clean] for w in where), share[m][ok][clean])
                np.add.at(self.doubt, tuple(w[~clean] for w in where), share[m][ok][~clean])
                self.since[where] = 0
                if who is not None:     # a late-arriving older return still resets `since`, and leaves the newer stamp
                    newer = tuple(w[at >= hit_at[where]] for w in where)
                    hit_at[newer], hit_by[newer] = at, who
                np.minimum.at(self.near, (iy[ok], ix[ok]), reach[m][ok])
                self._touch(ix[ok], iy[ok])
            self.rays += int(thing.sum())
            if self.hits is not None:
                self.hits.extend((px, py, cloud.t_ms) for px, py in xy[thing].tolist())

        # What was there and has been looked through many times since has gone.
        if steps.sum():
            there = np.unique(voxel)
            flat_hit, flat_doubt, flat_since = (a.reshape(-1) for a in (self.hit, self.doubt, self.since))
            gone = there[(flat_hit[there] + flat_doubt[there] > 0) & (flat_since[there] >= cfg.gone_passes)]
            if len(gone):
                flat_hit[gone], flat_doubt[gone], self.views.reshape(-1)[gone] = 0, 0, 0
                iy, ix = np.divmod(gone % (self.n * self.n), self.n)
                empty = (self.hit[:, iy, ix] + self.doubt[:, iy, ix]).sum(axis=0) == 0
                self.near[iy[empty], ix[empty]], self.new_at[iy[empty], ix[empty]], self.went_at[iy[empty], ix[empty]] = np.inf, np.inf, at

        # The floor: seen where a floor return lands, missing where a steep zone should have met it.
        floor = kind == FLOOR
        ix, iy, ok = self._cells(xy[floor, 0], xy[floor, 1])
        np.add.at(self.floor, (iy[ok], ix[ok]), 1)
        np.add.at(self.floor_since, (iy[ok], ix[ok]), 1 if who is None else self._after(drop_at[iy[ok], ix[ok]], drop_by[iy[ok], ix[ok]], who, at))
        drop = (kind == DROP) & (unit[:, 2] < -1e-6)
        reach = oz / -unit[drop, 2]
        ix, iy, ok = self._cells(ox + unit[drop, 0] * reach, oy + unit[drop, 1] * reach)
        np.add.at(self.drop, (iy[ok], ix[ok]), 1)
        self.floor_since[iy[ok], ix[ok]] = 0
        if who is not None:
            newer = at >= drop_at[iy[ok], ix[ok]]
            drop_at[iy[ok][newer], ix[ok][newer]], drop_by[iy[ok][newer], ix[ok][newer]] = at, who
        self._touch(ix[ok], iy[ok])

    def _appeared(self, xy: np.ndarray, z: np.ndarray) -> np.ndarray:
        """Which returns (K, 2), `z` high, lie where the map has been free up to that height and held nothing: on the cell
        itself, and on every cell round it but for what has appeared there too. A fixed wall has cells round it nothing
        ever passed, and a low thing has been passed over, not through."""
        ix, iy, ok = self._cells(xy[:, 0], xy[:, 1])
        ok &= (ix > 0) & (ix < self.n - 1) & (iy > 0) & (iy < self.n - 1)
        out = np.zeros(len(xy), bool)
        if not ok.any():
            return out
        _, _, free, new = self._round(iy[ok], ix[ok], z[ok])
        out[ok] = (free | new)[:, 4] & (free | new).all(axis=1) & free.any(axis=1)
        return out

    def _round(self, iy, ix, z) -> tuple:
        """The nine cells on and round each of these: (rows, columns, seen free and holding nothing, marked new), (K, 9) each."""
        dy, dx = (v.reshape(-1) for v in np.mgrid[-1:2, -1:2])
        ry, rx = iy[:, None] + dy, ix[:, None] + dx
        held = (self.hit[:, ry, rx] + self.doubt[:, ry, rx]).sum(axis=0) > 0
        low = np.arange(self.nz)[:, None, None] <= np.clip((z / BIN_M).astype(int), 1, 3)[None, :, None]      # no higher than the return
        low[0] = False
        return ry, rx, ((self.passes[:, ry, rx] * low).sum(axis=0) >= self.cfg.new_passes) & ~held, np.isfinite(self.new_at[ry, rx])

    def appeared(self, states: np.ndarray | None = None) -> np.ndarray:
        """(n, n) int: what has appeared since the place was first seen, and is there now: 0 nowhere, else the number of
        the patch a cell is in. A patch is at least NEW_CELLS cells together, NEW_SOLID of them occupied: less is a stray return."""
        from scipy import ndimage
        states = self.states() if states is None else states
        patch, n = ndimage.label(np.isfinite(self.new_at) & np.isin(states, (OCC, SUSPECT)), structure=np.ones((3, 3)))
        if not n:
            return patch
        every, solid = np.bincount(patch.ravel(), minlength=n + 1), np.bincount(patch.ravel(), (states == OCC).ravel(), n + 1)
        real = (every >= NEW_CELLS) & (solid >= NEW_SOLID)
        real[0] = False
        return (np.cumsum(real) * real)[patch]

    def _news(self, cloud, pose, keep=None) -> np.ndarray:
        """(N,) bool: the clean returns of a frame that show something new, or something that has appeared and is not yet sure."""
        good = (cloud.kind == HIT) & ~cloud.doubt
        if keep is not None:
            good &= keep
        if good.any():
            xy = self.to_world(cloud.points[good], pose)
            ix, iy, ok = self._cells(xy[:, 0], xy[:, 1])
            news = self._appeared(xy, cloud.points[good, 2])
            news[ok] |= np.isfinite(self.new_at[iy[ok], ix[ok]]) & (self.hit[1:, iy[ok], ix[ok]].max(axis=0) < self.cfg.occupied)
            good[good] = news
        return good

    def gone(self) -> np.ndarray:
        """(K, 2) map points: the middles of the cells where something was and has gone, with nothing left on them or beside them."""
        iy, ix = np.nonzero(np.isfinite(self.went_at))
        inside = (ix > 0) & (ix < self.n - 1) & (iy > 0) & (iy < self.n - 1)
        iy, ix = iy[inside], ix[inside]
        dy, dx = (v.reshape(-1) for v in np.mgrid[-1:2, -1:2])
        ry, rx = iy[:, None] + dy, ix[:, None] + dx
        bare = (self.hit[:, ry, rx] + self.doubt[:, ry, rx]).sum(axis=(0, 2)) == 0
        return np.column_stack([ix[bare], iy[bare]]) * self.cfg.cell_m + self.origin + self.cfg.cell_m / 2

    def unsettled(self, xy: np.ndarray, now: float) -> np.ndarray:
        """Which points lie on something that appeared less than `settle_s` ago: it may be moving still, and is not yet
        a part of the place to find oneself by. (A return in the open that has only just appeared is not said to be one:
        a pose a few centimetres off puts the returns of a wall there too, and those are what puts it right.)"""
        ix, iy, ok = self._cells(xy[:, 0], xy[:, 1])
        out = np.zeros(len(xy), bool)
        since = self.new_at[iy[ok], ix[ok]]
        out[ok] = np.isfinite(since) & (since > now - self.cfg.settle_s)
        return out

    def _held(self, iy, ix) -> np.ndarray:
        """Which of these cells still hold a return that counts: occupied or suspect at some height."""
        cfg = self.cfg
        hit, seen = self.hit[:, iy, ix], self.hit[:, iy, ix] + self.doubt[:, iy, ix]
        unsure = (seen > 0) & (self.since[:, iy, ix] < np.minimum(cfg.clear_passes, 2 * seen))
        return (unsure | (hit - cfg.pass_share * self.passes[:, iy, ix] >= cfg.occupied)).any(axis=0)

    def clear_disc(self, x: float, y: float, radius: float):
        """The robot is standing here, so nothing else is: whatever the cells under it held is forgotten."""
        if self.last_disc and math.hypot(x - self.last_disc[0], y - self.last_disc[1]) < self.cfg.cell_m / 2:
            return
        self.last_disc = (x, y)
        ms = self.poses[-1][0] if self.poses else 0.0
        self.log.append(("disc", x, y, radius, ms))
        self._disc(x, y, radius)
        if self.also is not None and self.fuse:
            self.also._disc(*self.shared((x, y, 0.0), ms)[:2], radius)

    def _disc(self, x, y, radius):
        cell = self.cfg.cell_m
        ix, iy = int((x - self.origin) / cell), int((y - self.origin) / cell)
        r = int(math.ceil(radius / cell))
        x0, x1, y0, y1 = max(0, ix - r), min(self.n, ix + r + 1), max(0, iy - r), min(self.n, iy + r + 1)
        if x0 >= x1 or y0 >= y1:
            return
        rows, cols = np.ogrid[y0:y1, x0:x1]
        disc = (rows - iy) ** 2 + (cols - ix) ** 2 <= (radius / cell) ** 2
        for a in (self.hit, self.doubt, self.views):
            a[:, y0:y1, x0:x1][:, disc] = 0
        self.near[y0:y1, x0:x1][disc] = np.inf
        self.drop[y0:y1, x0:x1][disc] = 0
        for a, least in ((self.passes, self.cfg.free_passes), (self.since, self.cfg.clear_passes)):
            block = a[1:, y0:y1, x0:x1]
            block[:, disc] = np.maximum(block[:, disc], least)
        self._touch(np.array([x0, x1 - 1]), np.array([y0, y1 - 1]))

    # ---- output ----
    def states(self) -> np.ndarray:
        """(n, n) FREE / UNKNOWN / OCC / SUSPECT: worked out where something has been seen, unknown everywhere else."""
        out = np.full((self.n, self.n), UNKNOWN, np.uint8)
        x0, y0, x1, y1 = self.touched
        if x1 >= x0:
            part = (slice(y0, y1 + 1), slice(x0, x1 + 1))
            out[part] = column_states(self.cfg, *(a[(..., *part)] for a in (self.hit, self.doubt, self.passes, self.since, self.drop, self.floor, self.floor_since, self.views)))
        return out

    def extent(self):
        """(x0, x1, y0, y1) in metres of the touched area with a margin, or the whole map."""
        if self.touched[2] < 0:
            return (self.origin, -self.origin, self.origin, -self.origin)
        m = int(0.15 / self.cfg.cell_m)
        x0, y0 = max(0, self.touched[0] - m), max(0, self.touched[1] - m)
        x1, y1 = min(self.n, self.touched[2] + m + 1), min(self.n, self.touched[3] + m + 1)
        c, o = self.cfg.cell_m, self.origin
        return (o + x0 * c, o + x1 * c, o + y0 * c, o + y1 * c)

    def snapshot(self) -> dict:
        x0, x1, y0, y1 = self.extent()
        counts = np.bincount(self.states().reshape(-1), minlength=4)
        return dict(frames=self.frames, integrated=len(self.observations), rays=self.rays, skipped=self.skipped,
                    occupied=int(counts[OCC]), suspect=int(counts[SUSPECT]), free=int(counts[FREE]),
                    no_floor=int(((self.drop - self.cfg.pass_share * self.floor >= 1)
                                  & (self.floor_since < self.cfg.clear_passes)).sum()),
                    pose=dict(x_m=self.pose[0], y_m=self.pose[1], heading_rad=self.pose[2]),
                    extent_m=[x0, x1, y0, y1], cell_m=self.cfg.cell_m, config=asdict(self.cfg))


def state_rgb(state: np.ndarray) -> np.ndarray:
    """(h, w, 3) picture of a state array: white free, black occupied, orange suspect, grey unknown."""
    rgb = np.repeat(np.array([SHADE[k] for k in range(4)], np.uint8)[state][..., None], 3, axis=2)
    rgb[state == SUSPECT] = (240, 150, 30)
    return rgb


def png_bytes(rgb: np.ndarray) -> bytes:
    h, w, _ = rgb.shape
    raw = b"".join(b"\x00" + np.ascontiguousarray(rgb[i]).tobytes() for i in range(h))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 3)) + chunk(b"IEND", b""))
