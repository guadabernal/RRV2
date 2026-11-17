"""Rebuild the map of a capture in data/, exactly as it was built live, and report on the run.

    python analysis/replay.py data/explore_20261110T234807Z.jsonl.gz

The live mission (explore/) and this replay feed the same Mapper the same packets in the same
order, so the map here is the map the mission planned on, as long as the code and
analysis/profiles.py have not changed since (the capture records the code version and each robot's
calibration; a different calibration is reported). A capture from explore/ holds one mission per
Start: the last one is replayed, up to where it ended, unless --mission picks another or --all
carries on to the end of the capture. Every robot starts at the start pose the mission recorded.
Captures without a mission (test/run.py --record) are replayed whole, every robot at the origin.

The report, per robot:
- what went into the map and what it holds;
- pose trouble: time without the IMU, and tilts (the robot against something), with how far the
  wheels turned meanwhile;
- how well the map agrees with itself: obstacle points seen at least 10 s apart that lie within
  0.1 m of each other should be the same thing, so their distance is the drift. No shape is assumed.
- whether placing frames a little earlier or later would sharpen the map (POSE_LAG_MS).
From an explore/ capture it also lists what each robot did and why: its states with their reasons
and the guard's verdicts, as recorded.

Outputs, next to the capture unless --out is given: <name>_map.png (the shared map with each
robot's path: black occupied, orange suspect, white free, grey unknown), <name>_hits.png (obstacle
points) and <name>_map.npz (the states, and per robot the path and the `observations`: which frames
went into the map and the pose each was placed at). Needs numpy and matplotlib.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
from collections import deque
import gzip
import json
import math
import subprocess
from pathlib import Path
import sys

import numpy as np
from scipy import ndimage

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analysis.cloud import HIT, clouds_from_packet  # noqa: E402
from analysis.mapping import FREE, OCC, SUSPECT, LiveMap, MapConfig, column_states, state_rgb  # noqa: E402
from analysis.odometry import Odometry, yaw_from_quat  # noqa: E402
from analysis.profiles import profile_for  # noqa: E402

STATE, TOF, IMU = 2, 3, 7
IMU_FRESH_MS = 200
OTHER_MARGIN_M = 0.03   # points this close to another robot are that robot, not a wall
REST_SAMPLES = 50       # IMU samples, standing still, that say which way is up when the robot stands on the floor
REST_DEG = 0.3          # ...if they agree with each other this well
TILT_DEG = 4.0          # tilted this far from that: against something. Driving alone tilts it 1.3 degrees at most
RETHINK_MS = 5000       # "tilted" and standing still for this long before it has ever driven: it is the idea of level that was wrong
HAZARD_S = 30.0         # how long obstacle points are remembered for the guard after they leave the view
STUCK_MS = 3000         # over this long...
STUCK_DEG = 30.0        # ...the wheels claim at least this much turn...
STUCK_SHARE = 0.2       # ...and the IMU saw less than this share of it: the wheels turn and the robot does not.
                        # On the slippery run of 2026-11-11 the IMU saw 0.68 of the wheels' turn (median) and
                        # never under 0.2 for a second; stuck, on 2026-11-12, it saw 0.00 to 0.05 for 47 s
AHEAD_MS = 2000         # over this long, with under AHEAD_TURN_DEG of turn...
AHEAD_M = 0.04          # ...the wheels claim at least this far forward...
AHEAD_SHARE = 0.25      # ...and the range straight ahead moved by less than this share of it, all the while: the robot
                        # is not moving. Driving, the range shrinks by 0.96 of the claim (median; never under 0.7 on 2026-11-11)
AHEAD_TURN_DEG = 10.0
AHEAD_ZONE_DEG = 9.0    # "straight ahead": the forward sensor's zones within this of its axis...
AHEAD_RANGE_M = 0.4     # ...with something nearer than this in them all the while: farther off the range is too noisy to say
AHEAD_HELD_M = 0.01     # stuck that way, it stays stuck until the range ahead changes by this much
LEAN_MS = 600           # tilted for this long: leaning on something. Shorter: a bump under a wheel, which passes
FIX_MS = 500            # how often the pose is checked against what the robot sees...
SEEN_MS = 2000          # ...by sliding the clean returns of this long...
FIX_OLD_MS = 2500       # ...over the places where clean returns first fell longer ago than this
FIX_CELL_M = 0.01       # the older ones are kept on a grid this fine...
FIX_NEAR_M = 0.8        # ...from returns no farther off than this, where the range is good to a centimetre
FIX_SIGMA_M = 0.015     # a return this far from any older one counts for little
FIX_POINTS = 150        # with fewer returns than this, or fewer older cells near them, nothing is checked
FIX_MOST_M = 0.04       # a check looks no farther from the pose than this...
FIX_SHARE = 0.6         # ...nor farther than this share of what the wheels turned since the last check, plus a centimetre
FIX_FIT = 0.35          # a move is believed when the returns then fit this well...
FIX_GAIN = 0.03         # ...and this much better than where the pose is
FIX_TIE = 0.01          # places that fit within this of the best are as good as it: the nearest of them is taken
FIX_PART = 0.4          # the pose is moved this much of the way: the next checks do the rest. Moving it all the way
                        # at once, even on a much better fit, made the maps of the recorded runs worse
FIX_TURN_DEG = 8.0      # no check while the robot has turned more than this since the last one
ASTRAY_MOST_M = 0.15    # after a tilt the pose is looked for up to this far ahead of where it stood...
ASTRAY_FIT = 0.45       # ...and taken where the returns fit this well...
ASTRAY_TRIES = 10       # ...within this many checks


def up_in_board(quat) -> np.ndarray:
    """Straight up, in the IMU board's axes."""
    i, j, k, w = quat
    return np.array([2 * (i * k - w * j), 2 * (j * k + w * i), 1 - 2 * (i * i + j * j)])


class Mapper:
    """One robot's odometry and map, fed one packet at a time: the only way packets become a map."""

    def __init__(self, robot_id: str, cfg: MapConfig | None = None, start=(0.0, 0.0, 0.0)):
        self.id, self.profile = robot_id, profile_for(robot_id)
        self.odometry = Odometry(self.profile)
        self.live = LiveMap(cfg, start)
        self.yaw = self.yaw_ms = None
        self.rest, self._rest = None, []        # up in the board's axes with the robot standing on the floor
        self.counts, self.still_ms = None, None # the encoder counts, and since when they have not changed
        self.driven = False                     # the wheels have turned since this map began
        self.axes = None                        # the robot's forward, left and up in the board's axes
        self.up = None                          # straight up in the robot's axes, when it is known and not level
        self.tilt_deg, self.tilted = 0.0, False
        self.tilts, self.tilt_frames = 0, 0     # times it tilted, and frames set aside while it was
        self.turns = deque()                    # (uptime ms, turn by the wheels, turn by the IMU) of the last STUCK_MS
        self.ahead = deque()                    # (uptime ms, range straight ahead, distance claimed, heading) of the last AHEAD_MS
        self.ahead_at = None                    # the range ahead that did not shrink, while the robot is stuck that way
        self.forward = min(self.profile.tof_mounts, key=lambda i: abs(self.profile.tof_mounts[i].yaw_deg))
        self.stuck, self.stucks, self.stuck_ms = False, 0, 0    # the wheels turn and the robot does not; times; ms in all
        self.recent = deque()                   # (uptime ms, (K, 2) map points): what the guard still remembers
        self.leaning, self.tilt_ms = False, 0   # tilted for LEAN_MS or more; since when it has been tilted
        size = int(round(self.live.cfg.size_m / FIX_CELL_M))
        self.marks = np.full((size, size), np.inf)      # uptime ms of the first clean return in each FIX_CELL_M cell
        self.seen = deque()                     # [uptime ms, (K, 2) map points]: the clean returns of the last SEEN_MS
        self.fix_ms, self.fix_wheels, self.fix_heading = 0, 0.0, 0.0   # when the pose was last checked, what the wheels had turned and the heading then
        self.fixes, self.fixed_m = 0, 0.0       # times the pose was moved by what the robot saw, and how far in all
        self.astray, self.astray_tries, self.lost_before = 0.0, 0, 0.0     # how far the pose may be behind after a tilt

    def feed(self, kind: int, data: dict, uptime_ms: int, others=()):
        """`others` are ((x, y, heading), radius) of the other robots in this map's frame."""
        live = self.live
        if kind == IMU:
            self.yaw, self.yaw_ms = yaw_from_quat(*data["quat"]), uptime_ms
            self._tilt(up_in_board(data["quat"]), uptime_ms)
        elif kind == STATE:
            counts = (data["encoder_left"], data["encoder_right"])
            if counts != self.counts or self.still_ms is None:
                self.driven |= self.counts is not None
                self.counts, self.still_ms, self._rest = counts, uptime_ms, []
            fresh = self.yaw_ms is not None and (uptime_ms - self.yaw_ms) & 0xFFFFFFFF < IMU_FRESH_MS
            self.odometry.update(data["encoder_left"], data["encoder_right"], self.yaw if fresh else None, hold=self.tilted, still=self.stuck)
            self._stuck(uptime_ms, fresh)
            p = self.odometry.pose
            live.add_pose(uptime_ms, p.x_m, p.y_m, p.heading_rad)
            self._fix(uptime_ms)
            live.clear_disc(live.pose[0], live.pose[1], self.profile.half_width_m)      # what the chassis covers however it is turned
        elif kind == TOF:
            if self.tilted:             # a tilted robot's cloud is not where the mounts say; it is set aside
                self.tilt_frames += 1
                return
            for cloud in clouds_from_packet(self.profile, kind, data, live.cfg.max_range_m, self.id, self.up):
                if cloud.sensor == self.forward:
                    self._ahead(cloud, uptime_ms)
                keep = np.ones(len(cloud.points), bool)
                world = live.to_world(cloud.points)
                for (x, y, _), radius in others:
                    keep &= np.hypot(world[:, 0] - x, world[:, 1] - y) > radius + OTHER_MARGIN_M
                live.add_cloud(cloud, keep)
                good = keep & (cloud.kind == HIT) & ~cloud.doubt & ~cloud.slant
                good &= np.hypot(*(cloud.points[:, :2] - cloud.origin[:2]).T) <= FIX_NEAR_M
                then = live.odom_at(cloud.t_ms)         # where the robot was when the frame was taken, as the map places it
                if then is not None and good.any():
                    self._seen(uptime_ms, live.to_world(cloud.points[good], live.in_map(*then)))
                self.recent.append((uptime_ms, world[keep & (cloud.kind == HIT)]))
                while self.recent and (uptime_ms - self.recent[0][0]) & 0xFFFFFFFF > HAZARD_S * 1000:
                    self.recent.popleft()

    def _stuck(self, uptime_ms, fresh):
        """The wheels turn and the robot does not: it is hung on something, pushing on something, or
        has a wheel off the floor. Two signs, either is enough. The wheels have turned the robot, by
        their own account, and the IMU saw next to none of it (wheels that slip in a turn still turn
        the robot some; these do not). Or the wheels have driven it forward and the range straight
        ahead has not shrunk (`_ahead`), which is all there is to go by when it is not turning."""
        o = self.odometry
        if fresh:
            self.turns.append((uptime_ms, *o.turned))
        while self.turns and (uptime_ms - self.turns[0][0]) & 0xFFFFFFFF > STUCK_MS:
            self.turns.popleft()
        wheels, imu = (sum(abs(t[i]) for t in self.turns) for i in (1, 2))
        stuck = (wheels >= math.radians(STUCK_DEG) and imu < STUCK_SHARE * wheels) or self.ahead_at is not None
        self.stucks += stuck and not self.stuck
        self.stuck_ms += 50 * stuck
        self.stuck = stuck

    def _seen(self, uptime_ms, points):
        """Clean returns of one frame, in the map: remembered for the next check of the pose, and
        marked where they fell for the checks after that."""
        if len(points):
            self.seen.append([uptime_ms, points])
        if len(points) and not self.stuck:      # a stuck robot's pose is not to be drawn from
            cell = np.floor((points - self.live.origin) / FIX_CELL_M).astype(int)
            cell = cell[((cell >= 0) & (cell < len(self.marks))).all(axis=1)]
            self.marks[cell[:, 1], cell[:, 0]] = np.minimum(self.marks[cell[:, 1], cell[:, 0]], uptime_ms)

    def _fix(self, uptime_ms):
        """Check the pose against what the robot sees. The clean returns of the last SEEN_MS are slid
        over the cells where older clean returns fell; if they fit clearly better a little way off,
        within what the wheels' travel allows, the pose is moved part of the way there. Heading is
        the IMU's and is left alone. Where the fit does not change with the slide (along a wall) the
        slide stays nought: the nearest of the equally good places is the one taken. After a tilt the
        search reaches ahead as far as the wheels turned while the pose stood still."""
        o, live = self.odometry, self.live
        if (uptime_ms - self.fix_ms) & 0xFFFFFFFF < FIX_MS or self.tilted:
            return
        self.fix_ms = uptime_ms
        while self.seen and (uptime_ms - self.seen[0][0]) & 0xFFFFFFFF > SEEN_MS:
            self.seen.popleft()
        turned = o.wheels_m - self.fix_wheels
        swung = abs(math.atan2(math.sin(o.pose.heading_rad - self.fix_heading), math.cos(o.pose.heading_rad - self.fix_heading)))
        self.fix_heading = o.pose.heading_rad
        if swung > math.radians(FIX_TURN_DEG):      # turning: what one sensor drew is now seen by another, and they do not
            self.seen.clear()                       # agree to the millimetre. The pose is checked when the robot drives on
            self.fix_wheels = o.wheels_m
            return
        if not self.seen or (turned < 0.005 and not self.astray):
            return
        points = np.vstack([p for _, p in self.seen])
        if len(points) < FIX_POINTS:
            return
        self.fix_wheels = o.wheels_m
        points = points[::max(1, len(points) // 800)]
        step = FIX_CELL_M / 2
        reach = min(FIX_MOST_M, FIX_SHARE * turned + 0.01)
        if self.astray:
            along = np.arange(-4, round(min(self.astray, ASTRAY_MOST_M) / step) + 5) * step
            across = np.arange(-4, 5) * step
        else:
            along = across = np.arange(-round(reach / step), round(reach / step) + 1) * step
        c, s = math.cos(live.pose[2]), math.sin(live.pose[2])
        a, b = (v.reshape(-1) for v in np.meshgrid(along, across, indexing="ij"))
        slides = np.stack([c * a - s * b, s * a + c * b], axis=1)
        # the cells of older returns round these points, as a field: 1 on a cell, falling off round it
        margin = float(np.abs(slides).max()) + 4 * FIX_SIGMA_M
        lo = np.maximum(0, np.floor((points.min(axis=0) - margin - live.origin) / FIX_CELL_M).astype(int))
        hi = np.minimum(len(self.marks), np.ceil((points.max(axis=0) + margin - live.origin) / FIX_CELL_M).astype(int))
        old = self.marks[lo[1]:hi[1], lo[0]:hi[0]] < uptime_ms - FIX_OLD_MS
        if old.sum() < FIX_POINTS // 3:
            self._astray_tried()
            return
        field = np.exp(-(ndimage.distance_transform_edt(~old) * FIX_CELL_M / FIX_SIGMA_M) ** 2 / 2)
        at = np.floor((points[None] + slides[:, None] - live.origin) / FIX_CELL_M).astype(int) - lo
        inside = ((at >= 0) & (at < np.array(old.shape)[::-1])).all(axis=2)
        fit = np.where(inside, field[np.clip(at[..., 1], 0, old.shape[0] - 1), np.clip(at[..., 0], 0, old.shape[1] - 1)], 0.0).mean(axis=1)
        far = np.hypot(*slides.T)
        here = int(np.argmin(far))
        good = np.nonzero(fit >= fit.max() - FIX_TIE)[0]
        best = int(good[np.argmin(far[good])])
        if self.astray:
            if fit[best] >= ASTRAY_FIT:
                self._nudge(slides[best])
                o.lost_m = max(0.0, o.lost_m - self.astray)
                self.astray = 0.0
            else:
                self._astray_tried()
        elif fit[best] >= FIX_FIT and fit[best] - fit[here] >= FIX_GAIN and far[best] >= step:
            self._nudge(FIX_PART * slides[best])

    def _astray_tried(self):
        self.astray_tries -= 1
        if self.astray_tries <= 0:      # no place found: the pose stays where it stood, and what was lost stays lost
            self.astray = 0.0

    def _nudge(self, move):
        """The robot is `move` (map frame) from where the pose has it."""
        o, live = self.odometry, self.live
        c, s = math.cos(live.start[2]), math.sin(live.start[2])
        dx, dy = c * move[0] + s * move[1], -s * move[0] + c * move[1]
        o.pose.x_m, o.pose.y_m = o.pose.x_m + dx, o.pose.y_m + dy
        live.nudge(dx, dy)
        for entry in self.seen:
            entry[1] = entry[1] + move
        self.fixes, self.fixed_m = self.fixes + 1, self.fixed_m + float(np.hypot(*move))

    def _ahead(self, cloud, uptime_ms):
        """One frame of the forward sensor: is the range straight ahead shrinking as the wheels say?"""
        ray = cloud.points[:, :2] - cloud.origin[:2]
        level = (cloud.kind == HIT) & ~cloud.doubt & (np.abs(np.degrees(np.arctan2(ray[:, 1], ray[:, 0]))) < AHEAD_ZONE_DEG)
        now = float(np.median(np.hypot(*ray[level].T))) if level.sum() >= 3 else None
        o = self.odometry
        self.ahead.append((uptime_ms, now, o.claimed_m, o.pose.heading_rad))
        while (uptime_ms - self.ahead[0][0]) & 0xFFFFFFFF > AHEAD_MS:
            self.ahead.popleft()
        then, was, claimed, heading = self.ahead[0]
        if self.ahead_at is not None:       # stuck: until the view ahead changes
            if now is None or abs(now - self.ahead_at) >= AHEAD_HELD_M:
                self.ahead_at = None
        elif now is not None and (uptime_ms - then) & 0xFFFFFFFF > 0.75 * AHEAD_MS:
            # The range held still through the whole stretch, not only at its two ends: when the view ahead
            # passes from one thing to another the ends can agree by chance. The middle reading of each
            # third of the stretch stands for that third.
            seen = [v[1] for v in self.ahead if v[1] is not None]
            thirds = [float(np.median(part)) for part in np.array_split(seen, 3)] if len(seen) >= 6 else []
            turned = abs(math.atan2(math.sin(o.pose.heading_rad - heading), math.cos(o.pose.heading_rad - heading)))
            forward = o.claimed_m - claimed
            # ...and from its first readings to its last the range shrank by little of what the pose moved.
            moved = max(0.0, float(np.median(seen[:3]) - np.median(seen[-3:]))) if thirds else 0.0
            steady = bool(thirds) and len(seen) >= 0.8 * len(self.ahead) and max(seen) < AHEAD_RANGE_M
            if steady and turned < math.radians(AHEAD_TURN_DEG) and forward >= AHEAD_M \
                    and max(max(thirds) - min(thirds), moved) < AHEAD_SHARE * forward:
                self.ahead_at = now

    def unstick(self):
        """The robot is about to try something else: judge it afresh."""
        self.turns.clear()
        self.ahead.clear()
        self.stuck, self.ahead_at = False, None

    def _tilt(self, up, uptime_ms):
        """Which way is up for a level robot is learned while it stands still, wheels and all, and
        learned again if it then seems tilted for a long time, but only until its wheels first turn: a
        robot can be set down crooked before it starts. Once it has driven, a tilt is contact until
        the tilt goes, however long the robot rests there: it can lean on a thing with its wheels still."""
        still = self.still_ms is not None and (
            self.rest is None or (self.tilted and not self.driven and uptime_ms - self.still_ms > RETHINK_MS))
        if still:
            self._rest.append(up)
            if len(self._rest) >= REST_SAMPLES:
                rest = np.mean(self._rest, axis=0)
                rest /= np.linalg.norm(rest)
                if np.degrees(np.arccos(np.clip(np.array(self._rest) @ rest, -1, 1))).max() <= REST_DEG:
                    self.rest = rest
                    if self.profile.imu_forward:
                        forward = np.array(self.profile.imu_forward, float)
                        forward -= forward @ rest * rest
                        forward /= np.linalg.norm(forward)
                        self.axes = np.stack([forward, np.cross(rest, forward), rest])
                self._rest = []
        if self.rest is None:
            return
        self.tilt_deg = math.degrees(math.acos(max(-1.0, min(1.0, float(up @ self.rest)))))
        self.tilts += self.tilt_deg > TILT_DEG and not self.tilted
        self._tilted(self.tilt_deg > TILT_DEG, uptime_ms)
        self.up = self.axes @ up if self.axes is not None else None

    def _tilted(self, tilted, uptime_ms):
        """The robot is, or is no longer, tilted. While it is, its pose stands still and its frames are
        set aside. A tilt that passes within LEAN_MS was a bump under a wheel; one that lasts is a
        robot leaning on something. Either way, once it is level again the pose is looked for ahead
        of where it stood, as far as the wheels turned meanwhile (`_fix`)."""
        if tilted and not self.tilted:
            self.tilt_ms, self.lost_before = uptime_ms, self.odometry.lost_m
        elif self.tilted and not tilted:
            self.astray, self.astray_tries = self.odometry.lost_m - self.lost_before, ASTRAY_TRIES
            self.seen.clear()
        self.tilted = tilted
        self.leaning = tilted and (uptime_ms - self.tilt_ms) & 0xFFFFFFFF >= LEAN_MS

    def hazards(self, radius_m: float) -> np.ndarray:
        """(K, 2) obstacle points of the last HAZARD_S within `radius_m` of the robot, in the map's frame."""
        if not self.recent:
            return np.zeros((0, 2))
        points = np.vstack([p for _, p in self.recent])
        return points[np.hypot(points[:, 0] - self.live.pose[0], points[:, 1] - self.live.pose[1]) <= radius_m]


def feed(mappers: dict[str, Mapper], robot_id: str, kind: int, data: dict, uptime_ms: int):
    """One packet into its robot's map, the robots sharing a frame. explore/world.py and replay() both call this."""
    mapper = mappers.get(robot_id)
    if mapper is not None:
        others = [(m.live.pose, m.profile.footprint_radius_m) for rid, m in mappers.items() if rid != robot_id]
        mapper.feed(kind, data, uptime_ms, others if kind == TOF else ())


def shared_states(mappers: dict[str, Mapper]):
    """The shared map: the robots' evidence added up, then judged as one map. Returns (states,
    nearest range each cell's returns came from)."""
    lives = [m.live for m in mappers.values()]
    total = lambda name: sum(getattr(live, name) for live in lives)  # noqa: E731
    states = column_states(lives[0].cfg, *(total(name) for name in ("hit", "doubt", "passes", "since", "drop", "floor", "floor_since")),
                           np.bitwise_or.reduce([live.views for live in lives]))
    return states, np.minimum.reduce([live.near for live in lives])


def load(path: Path):
    """The records of a capture, .jsonl or .jsonl.gz, in file order."""
    with (gzip.open(path, "rt", encoding="utf-8") if path.suffix == ".gz" else path.open(encoding="utf-8")) as fh:
        for line in fh:
            if line.strip():
                yield json.loads(line)


def missions(records) -> list[list[dict]]:
    """Split a capture at each mission start. Without one, the whole capture is one piece."""
    pieces, head = [], []
    for r in records:
        if r.get("event") == "mission" and r.get("phase") == "spin":
            pieces.append([r])
        elif pieces:
            pieces[-1].append(r)
        else:
            head.append(r)
    return pieces or [head]


def replay(records, cfg: MapConfig | None = None, to_end: bool = True) -> dict[str, Mapper]:
    """Rebuild every robot's map from the records of one mission (or of a capture without one),
    stopping where the mission ended unless `to_end`."""
    records = list(records)
    start = records[0] if records and records[0].get("event") == "mission" else {}
    poses = start.get("start_poses") or {r["robot_id"]: (0.0, 0.0, 0.0) for r in records if r.get("event") == "rx"}
    mappers = {rid: Mapper(rid, cfg, pose) for rid, pose in poses.items()}
    for r in records:
        if r.get("event") == "rx":
            feed(mappers, r["robot_id"], r["kind"], r["data"], r["uptime_ms"])
        elif r.get("event") == "mission" and r.get("look") in mappers:
            mappers[r["look"]].live.look()      # the robot stopped to look here (explore/runner.py)
        elif r.get("event") == "mission" and r.get("phase") in ("done", "stopped") and not to_end:
            break
    return mappers


# ---- the report ----
def sharpness(points: np.ndarray) -> float:
    """1 cm cells per 1000 obstacle points: the lower, the sharper the map."""
    return 1000 * len(np.unique(np.floor(points[:, :2] / 0.01).astype(int), axis=0)) / max(1, len(points))


def agreement(points: np.ndarray, apart_ms: float = 10000.0, within_m: float = 0.1):
    """Obstacle points (x, y, t_ms) seen `apart_ms` apart and lying within `within_m` of each other
    are taken to be the same thing; their distance is how far the map has drifted between visits.
    Returns (median m, 90th percentile m, share of the later points that had an earlier one near)."""
    window = np.floor((points[:, 2] - points[:, 2].min()) / (apart_ms / 2)).astype(int)
    found, tried = [], 0
    for w in range(2, window.max() + 1):
        later = points[window == w, :2]
        earlier = np.unique(np.round(points[window <= w - 2, :2] / 0.005), axis=0) * 0.005
        if not len(later) or not len(earlier):
            continue
        later = later[:: max(1, len(later) // 1500)]
        tried += len(later)
        for i in range(0, len(later), 200):
            d = np.hypot(later[i:i + 200, None, 0] - earlier[None, :, 0], later[i:i + 200, None, 1] - earlier[None, :, 1]).min(axis=1)
            found.append(d[d < within_m])
    d = np.concatenate(found) if found else np.zeros(0)
    return (float(np.median(d)), float(np.percentile(d, 90)), len(d) / tried) if len(d) else None


def report(mapper: Mapper) -> list[str]:
    live, lines = mapper.live, []
    s = live.snapshot()
    lines.append(f"{s['frames']} frames, {s['integrated']} in the map; cells: {s['occupied']} occupied ({s['no_floor']} of them missing "
                 f"floor), {s['suspect']} suspect, {s['free']} free")
    trouble = []
    if mapper.odometry.lost_m:
        trouble.append(f"the wheels turned {1000 * mapper.odometry.lost_m:.0f} mm that the pose did not follow (no IMU, or tilted)")
    if mapper.odometry.slip_m > 0.005:
        trouble.append(f"the wheels slipped {1000 * mapper.odometry.slip_m:.0f} mm that was seen and left out, "
                       f"{100 * mapper.odometry.slip_m / (mapper.odometry.moved_m + mapper.odometry.slip_m):.0f}% of their travel")
    if mapper.fixes:
        trouble.append(f"moved {mapper.fixes} time(s) to fit what the robot saw, {1000 * mapper.fixed_m:.0f} mm in all")
    if mapper.stucks:
        trouble.append(f"the wheels turned and the robot did not {mapper.stucks} time(s), {mapper.stuck_ms / 1000:.0f} s in all")
    if mapper.tilts:
        trouble.append(f"tilted more than {TILT_DEG:.0f} deg {mapper.tilts} time(s), {mapper.tilt_frames} frames set aside")
    lines.append("pose: " + ("; ".join(trouble) if trouble else "no trouble"))
    if live.hits:
        points = np.array(live.hits)
        seen = agreement(points)
        lines.append(f"map: {sharpness(points):.1f} cells per 1000 obstacle points" + (
            f"; things seen again 10 s or more later lie {1000 * seen[0]:.0f} mm away (median; 90% within {1000 * seen[1]:.0f} mm; "
            f"{100 * seen[2]:.0f}% of points were seen again)" if seen else "; nothing was seen twice 10 s apart"))
        # would the frames sit better a little earlier or later?
        track = np.array(live.track)
        t, heading = track[:, 0], np.unwrap(track[:, 3])
        scores = {}
        for dt in (-40, -20, 0, 20, 40):
            placed = []
            for entry in live.log:
                if entry[0] == "frame":
                    cloud = entry[2]
                    body = cloud.points[entry[3]][cloud.kind[entry[3]] == HIT]
                    if len(body):
                        at = cloud.t_ms + dt
                        pose = live.in_map(float(np.interp(at, t, track[:, 1])), float(np.interp(at, t, track[:, 2])), float(np.interp(at, t, heading)))
                        placed.append(live.to_world(body, pose))
            scores[dt] = sharpness(np.vstack(placed)) if placed else 0.0
        best = min(scores, key=scores.get)
        lines.append("frame timing: " + ("as sharp as it gets" if scores[best] > 0.99 * scores[0] else
                                         f"{best:+d} ms would be sharper ({scores[best]:.1f} against {scores[0]:.1f}): POSE_LAG_MS in analysis/pointcloud.py"))
    return lines


def story(records, t0: float) -> list[str]:
    """What each robot did and why, from the mission's records."""
    lines = []
    for r in records:
        if r.get("event") != "mission":
            continue
        t = r["host_time"] - t0
        if "runner" in r:
            lines.append(f"{t:7.1f} s  {r['runner'][:4]} {r['state']}" + (f": {r['reason']}" if r.get("reason") else ""))
        elif "guard" in r:
            lines.append(f"{t:7.1f} s  {r['guard'][:4]} guard: {r['verdict']}")
        elif "phase" in r:
            lines.append(f"{t:7.1f} s  mission {r['phase']}" + (f": {r['reason']}" if r.get("reason") else ""))
    return lines


def render(mappers: dict[str, Mapper], out_png: Path, hits_png: Path, title: str):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    lives = [m.live for m in mappers.values()]
    extents = np.array([live.extent() for live in lives if live.touched[2] >= 0] or [lives[0].extent()])
    x0, y0, x1, y1 = extents[:, 0].min(), extents[:, 2].min(), extents[:, 1].max(), extents[:, 3].max()
    c, o = lives[0].cfg.cell_m, lives[0].origin
    ix0, ix1, iy0, iy1 = (int(round((v - o) / c)) for v in (x0, x1, y0, y1))
    picture = state_rgb(shared_states(mappers)[0][iy0:iy1, ix0:ix1])
    ratio = (y1 - y0) / max(1e-6, x1 - x0)
    for png, hits in ((out_png, False), (hits_png, True)):
        fig, ax = plt.subplots(figsize=(9, 9 * ratio))
        if hits:
            pts = np.array([p for live in lives for p in live.hits or []] or [(np.nan, np.nan, 0)])
            ax.scatter(pts[:, 0], pts[:, 1], s=1, color="black", alpha=.25)
        else:
            ax.imshow(picture, origin="lower", extent=(x0, x1, y0, y1), interpolation="nearest")
        for (rid, mapper), color in zip(mappers.items(), ("tab:red", "tab:blue", "tab:green", "tab:purple")):
            path = np.array(mapper.live.path) if mapper.live.path else np.zeros((1, 2))
            ax.plot(path[:, 0], path[:, 1], color=color, linewidth=1.2, label=mapper.profile.name)
            ax.plot(path[0, 0], path[0, 1], "o", color=color, markersize=7)
            ax.plot(path[-1, 0], path[-1, 1], "s", color=color, markersize=7)
        ax.set_xlim(x0, x1); ax.set_ylim(y0, y1); ax.set_aspect("equal"); ax.grid(alpha=.15)
        ax.set_xlabel("x (m)"); ax.set_ylabel("y (m)")
        ax.set_title(title + (" (obstacle points)" if hits else ": black occupied, orange suspect") + "; circle start, square end")
        ax.legend(loc="upper right")
        fig.tight_layout(); fig.savefig(png, dpi=150); plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("capture", type=Path)
    ap.add_argument("--mission", type=int, help="which Start in the capture, from 1; default: the last")
    ap.add_argument("--all", action="store_true", help="carry on after the mission ended, to the end of the capture")
    ap.add_argument("--out", type=Path, help="output directory (default: next to the capture)")
    ap.add_argument("--suffix", default="", help="added to the output file names")
    a = ap.parse_args()
    records = list(load(a.capture))
    pieces = missions(records)
    piece = pieces[(a.mission or len(pieces)) - 1]
    # The live maps are explore/world.py's: 8 m, everything else the defaults.
    mappers = replay(piece, MapConfig(size_m=8.0, keep_hits=True), to_end=a.all)
    if not any(m.live.rays for m in mappers.values()):
        raise SystemExit("no usable ToF zones with a pose in this capture")
    recorded = {r["robot_id"]: r.get("calibration") for r in records if r.get("event") == "hello"}
    code = next((r["code"] for r in records if r.get("event") == "host"), None)
    try:        # which code is drawing this map now: not always the code that drove the robot
        here = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=Path(__file__).parent, capture_output=True, text=True).stdout.strip()
    except OSError:
        here = ""
    print(f"recorded by code {code or 'unknown'}, replayed by code {here or 'unknown'}")
    print(f"mission {pieces.index(piece) + 1} of {len(pieces)}" if piece[0].get("event") == "mission" else "no mission in this capture")
    for rid, m in mappers.items():
        was = recorded.get(rid)
        print(f"{m.profile.name}, calibration {m.profile.version}"
              + ("" if was in (None, m.profile.version) else f" (it ran with {was}: the map differs from the live one)"))
        for line in report(m):
            print("  " + line)
    for line in story(piece, piece[0].get("host_time", 0.0)):
        print(line)
    out = a.out or a.capture.parent
    out.mkdir(parents=True, exist_ok=True)
    stem = a.capture.name.split(".")[0] + a.suffix
    render(mappers, out / f"{stem}_map.png", out / f"{stem}_hits.png", stem)
    first = next(iter(mappers.values())).live
    states = shared_states(mappers)[0]
    # With what made it: a map differs with the code, the profile and the settings as much as with the run.
    np.savez_compressed(out / f"{stem}_map.npz", states=states, free=FREE, occupied=OCC, suspect=SUSPECT,
                        cell_m=first.cfg.cell_m, origin=first.origin,
                        capture=a.capture.name, mission=pieces.index(piece) + 1, recorded_by=code or "unknown", replayed_by=here or "unknown",
                        profiles=json.dumps({rid: m.profile.version for rid, m in mappers.items()}), config=json.dumps(asdict(first.cfg)),
                        **{f"path_{rid}": np.array(m.live.path) for rid, m in mappers.items()},
                        **{f"observations_{rid}": np.array(m.live.observations) for rid, m in mappers.items()})
    print("wrote", out / f"{stem}_map.png", "and", out / f"{stem}_hits.png", "and", out / f"{stem}_map.npz")


if __name__ == "__main__":
    main()
