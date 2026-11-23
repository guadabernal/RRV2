"""One robot's pose and map, fed one packet at a time: the only way packets become a map.

The website's mission (rrv2/explore/world.py) and dust/analysis/replay.py feed the same Mapper the same
packets in the same order, so a replay rebuilds exactly the map the mission planned on.

Pose: encoder distance along the IMU heading (rrv2/sensing/odometry.py), with:
- tilt: tilted more than TILT_DEG from level is contact; the pose holds still and the frames are set
  aside. A tilt shorter than LEAN_MS is a bump under a wheel, and the robot drives on;
- stuck: the wheels turn and the IMU or the range straight ahead says the robot does not;
- a check twice a second while driving: the clean returns of the last 2 s are slid over where older
  clean returns fell, and the pose is moved part of the way when they fit clearly better. Heading
  stays the IMU's. After a tilt the pose is looked for a little farther ahead.

Several robots (`team`): each has its Mapper, and the frames their maps take also go, in the order
they were taken, into one map they share (rrv2/sensing/mapping.py). Each robot's clock is matched
to the PC's by the packet that took least time to arrive.

Where each robot was put down is known roughly (`placement="approximate"`), or not at all
("unknown": every robot then starts at its own origin). One pose graph for the team
(rrv2/sensing/slam.py) joins the robots' maps where their clean returns say they overlap, and
corrects each robot's pose over the whole run, not only where it started: in run 11_19_1924 ccac's
heading drifted as it drove, which no one shift and turn of its whole map can take out (the graph
took it out from a wrong start and from none, and only 1.4 of its 5 degrees from the start poses
entered: dust/data/notes.md). The lowest robot ID's first pose is the origin of the shared
frame; nothing takes its later poses as right. A map not yet joined stays the robot's own: the
shared map holds only the maps joined to the lowest ID's. `slam_snapshot`, `slam_solve` and
`slam_adopt` keep the slow solve apart from the packets; in a replay `slam_place` makes the
corrections the capture recorded, without solving.

The graph's step from one pose to the next is this file's pose, the scan fixes above included: the
graph does not see the wheels and the scans apart, and its uncertainties come from noise assumed,
not measured.

The earlier way, one fitted shift and turn per robot's map (`align`, `due`, `adopt`, `place`, with
rrv2/sensing/align.py), is kept to compare against (`dust/analysis/replay.py --align`): a team made
with `placement="legacy"` uses it.
"""
from __future__ import annotations

from collections import deque
import math

import numpy as np
from scipy import ndimage

from rrv2.sensing import align as fitting
from rrv2.sensing.cloud import HIT, clouds_from_packet
from rrv2.sensing.mapping import FREE, LiveMap, MapConfig
from rrv2.sensing.odometry import Odometry, yaw_from_quat
from rrv2.robots.profiles import profile_for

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
REBOOT_S = 10.0         # a robot's clock this far behind where it was has started again
PLACED = (0.10, math.radians(10.0))     # how well a robot is put down by hand: one standard deviation, metres and radians
ALIGN_S = 3.0           # how often the maps are fitted to each other again (the pose graph, or the earlier rigid fit)
ALIGN_DRIFT_DPS = 0.05  # a heading may have drifted this fast since the robot started (ccac: 5 degrees in the 100 s of run 11_19_1924)
ALIGN_BETTER = 0.95     # a new fit is taken when it is this much surer than the one the map is laid by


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
        self.clock = None                       # PC time less the robot's uptime, seconds: the least any packet has shown
        self.returns = []                       # (K, 3) x, y and the direction looked along, of each frame's clean returns, in its map
        self.seen_ms = None                     # uptime of the first and the latest of them
        self.gauge = False                      # the robot whose placing is taken at its word: the others are laid against it
        self.fit = self.laid = None             # (align.Fit, seconds into its run) as last worked out, and as its map is laid by
        self.unsure = None                      # how unsure the heading it is laid by: the fit's own doubt and the drift by then, radians
        self.slam = None                        # the team's pose graph (slam.Backend); None: the earlier rigid fit
        self.component = robot_id               # which joined map this robot is on: its own until joined
        self.cross_covariances = {}             # robot ID -> the graph's cross covariance of this pose and that robot's
        self._corrected_map = None              # (revision, log entries in it, LiveMap): this map remade by its corrections

    def feed(self, kind: int, data: dict, uptime_ms: int, others=(), host_s: float | None = None):
        """`others` are ((x, y, heading), radius) of the other robots in this map's frame. `host_s`:
        when the PC got the packet, by which the robots' frames are put in order in the map they share."""
        live = self.live
        if host_s is not None:      # delays only ever add, so the least difference seen is the clocks' own
            offset = host_s - uptime_ms / 1000
            if self.clock is None or offset < self.clock or offset > self.clock + REBOOT_S:
                self.clock = offset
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
                live.add_cloud(cloud, keep, (self.clock or 0.0) + cloud.t_ms / 1000)
                good = keep & (cloud.kind == HIT) & ~cloud.doubt & ~cloud.slant
                good &= np.hypot(*(cloud.points[:, :2] - cloud.origin[:2]).T) <= FIX_NEAR_M
                then = live.odom_at(cloud.t_ms)         # where the robot was when the frame was taken, as the map places it
                if then is not None and good.any():
                    at = live.in_map(*then)
                    points, eye = live.to_world(cloud.points[good], at), live.to_world(cloud.origin[None], at)[0]
                    self._seen(uptime_ms, points)
                    self.returns.append(np.column_stack([points, np.arctan2(points[:, 1] - eye[1], points[:, 0] - eye[0])]))
                    self.seen_ms = (self.seen_ms[0] if self.seen_ms else uptime_ms, uptime_ms)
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


def team(start_poses: dict[str, tuple], cfg: MapConfig | None = None, placement: str = "approximate") -> dict[str, Mapper]:
    """A Mapper per robot, each starting at its pose (x, y, heading) in the frame they share. More than
    one robot: every frame and disc that goes into a robot's map also goes into one more map, the
    shared one, in the order the frames were taken. A robot alone needs none: its map is the shared map."""
    if placement == "unknown":
        start_poses = {rid: (0.0, 0.0, 0.0) for rid in start_poses}
    shared = LiveMap(cfg) if len(start_poses) > 1 else None
    mappers = {rid: Mapper(rid, cfg, pose) for rid, pose in start_poses.items()}
    for number, mapper in enumerate(mappers.values()):
        mapper.live.also, mapper.live.who = shared, number
    if mappers:
        mappers[min(mappers)].gauge = True
    if placement != "legacy":
        from rrv2.sensing.slam import Backend
        backend = Backend(placement)
        for rid, mapper in mappers.items():
            mapper.slam = backend
            mapper.live.fuse = mapper.gauge
            mapper.live.initial_covariance = (np.zeros((3, 3)) if mapper.gauge else
                np.diag([0.10 ** 2, 0.10 ** 2, math.radians(10) ** 2]) if placement == "approximate" else
                np.diag([math.inf, math.inf, math.inf]))
    else:
        for mapper in mappers.values():
            mapper.component = min(mappers)
    return mappers


def feed(mappers: dict[str, Mapper], robot_id: str, kind: int, data: dict, uptime_ms: int, host_s: float | None = None):
    """One packet into its robot's map, the robots sharing a frame. rrv2/explore/world.py and replay() both call this."""
    mapper = mappers.get(robot_id)
    if mapper is not None:
        others = [(mapper.live.own(m.live.shared(m.live.pose)), m.profile.footprint_radius_m)
                  for rid, m in mappers.items() if rid != robot_id and
                  (mapper.slam is None or _can_mask_peer(mapper, m))]
        mapper.feed(kind, data, uptime_ms, others if kind == TOF else (), host_s)


def _can_mask_peer(ego: Mapper, peer: Mapper) -> bool:
    """Require a small *relative point* uncertainty before deleting a return.

    Ego yaw uncertainty moves a peer at a distance even when both centre
    position marginals are small. Without a calibrated cross-covariance model
    for masking, 2(C_ego + C_peer) bounds every possible cross correlation.
    Retaining a possible robot as an obstacle is safer than erasing a wall.
    """
    if ego.component != peer.component:
        return False
    a, b = ego.live.covariance_at(), peer.live.covariance_at()
    if not np.isfinite(a).all() or not np.isfinite(b).all():
        return False
    if max(np.diag(a)[:2]) >= 0.02 ** 2 or max(np.diag(b)[:2]) >= 0.02 ** 2:
        return False
    if min(np.linalg.eigvalsh(a).min(), np.linalg.eigvalsh(b).min()) < -1e-10:
        return False
    own, other = ego.live.shared(ego.live.pose), peer.live.shared(peer.live.pose)
    dx, dy = other[0] - own[0], other[1] - own[1]
    jac = np.array([[-1.0, 0.0, dy], [0.0, -1.0, -dx]])
    bound = 2.0 * (jac @ a @ jac.T + b[:2, :2])
    return float(np.linalg.eigvalsh(bound).max()) < 0.02 ** 2


def shared_states(mappers: dict[str, Mapper]):
    """The shared map of a `team`. Returns (states, nearest range each cell's returns came from)."""
    lives = [m.live for m in mappers.values()]
    if len(lives) == 1 and len(lives[0].corrections):
        return robot_states(next(iter(mappers.values())))
    shared = lives[0] if len(lives) == 1 else lives[0].also
    if shared is None:
        raise ValueError("several robots' maps with no shared map: make them with team()")
    return shared.states(), shared.near


def evidence(mapper: Mapper):
    """What a robot's map is compared by (rrv2/sensing/align.py): (its clean returns (N, 3), the centres (K, 2)
    of the cells it holds free), in the frame the team shares, laid as the map is now."""
    live = mapper.live
    if len(live.corrections):
        marks = []
        for entry in live.log:
            if entry[0] != "frame":
                continue
            _, pose, cloud, keep, _ = entry
            good = (cloud.kind[keep] == HIT) & ~cloud.doubt[keep]
            if cloud.slant is not None:
                good &= ~cloud.slant[keep]
            points = cloud.points[keep][good]
            good_near = np.linalg.norm(points[:, :2] - cloud.origin[:2], axis=1) <= FIX_NEAR_M
            points = points[good_near]
            if not len(points):
                continue
            p = live.shared(pose, cloud.t_ms)
            xy, eye = live.to_world(points, p), live.to_world(cloud.origin[None], p)[0]
            marks.append(np.c_[xy, np.arctan2(xy[:, 1] - eye[1], xy[:, 0] - eye[0])])
        marks = fitting.thin(np.vstack(marks)) if marks else np.zeros((0, 3))
        state, _ = robot_states(mapper)
        iy, ix = np.nonzero(state == FREE)
        free = np.stack([live.origin + (ix + 0.5) * live.cfg.cell_m, live.origin + (iy + 0.5) * live.cfg.cell_m], axis=1)
        return marks, free
    marks = fitting.thin(np.vstack(mapper.returns)) if mapper.returns else np.zeros((0, 3))
    iy, ix = np.nonzero(live.states() == FREE)
    free = np.stack([live.origin + (ix + 0.5) * live.cfg.cell_m, live.origin + (iy + 0.5) * live.cfg.cell_m], axis=1)
    if live.anchor is not None:
        marks, free = fitting.moved(live.anchor, marks), fitting.moved(live.anchor, free)
    return marks, free


def drifted(mapper: Mapper) -> float:
    """How far a robot's heading may have drifted since its first clean return, radians."""
    return math.radians(ALIGN_DRIFT_DPS) * ((mapper.seen_ms[1] - mapper.seen_ms[0]) & 0xFFFFFFFF) / 1000 if mapper.seen_ms else 0.0


def due(mappers: dict[str, Mapper]) -> dict:
    """What `align` needs: robot ID -> (evidence, whether the others may be laid against it). Empty when no
    fit could still be better than the one a map is laid by: the drift alone is by now more than its doubt."""
    if not any(not m.gauge and (m.unsure is None or drifted(m) < m.unsure) for m in mappers.values()):
        return {}
    return {rid: (evidence(m), m.gauge or m.laid is not None, m.gauge) for rid, m in mappers.items()}


def align(given: dict) -> dict:
    """Where each robot's map lies in the shared frame, fitted against everything the robots laid in it
    already have seen (`given`: from `due`). Returns robot ID -> align.Fit for those there was enough to
    fit; a Fit's `move` is on top of how the map lies now. Slow (a second): call it without the lock."""
    fits = {}
    for rid, (ours, _, gauge) in sorted(given.items()):
        rest = [e for other, (e, laid, _) in given.items() if other != rid and laid]
        if not gauge and rest:
            fits[rid] = fitting.estimate((np.vstack([e[0] for e in rest]), np.vstack([e[1] for e in rest])), ours, PLACED)
    return {rid: fit for rid, fit in fits.items() if fit is not None}


def adopt(mappers: dict[str, Mapper], fits: dict) -> dict:
    """Lay each map by its fit if the fit is sure, and surer than the one the map is laid by, counting what
    the heading may have drifted by since the robot started. Returns robot ID -> its map's anchor, for the
    maps moved: what the capture records and `place` takes."""
    anchors = {}
    for rid, fit in fits.items():
        m = mappers[rid]
        age = ((m.seen_ms[1] - m.seen_ms[0]) & 0xFFFFFFFF) / 1000 if m.seen_ms else 0.0
        m.fit, unsure = (fit, age), math.hypot(fit.sigma[2], drifted(m))
        if fit.sure and (m.unsure is None or unsure < ALIGN_BETTER * m.unsure):
            anchors[rid], m.laid, m.unsure = fitting.then(fit.move, m.live.anchor or (0.0, 0.0, 0.0)), (fit, age), unsure
    if anchors:
        place(mappers, anchors)
    return anchors


def place(mappers: dict[str, Mapper], anchors: dict):
    """Lay each robot's map in the shared frame by its anchor (robot ID -> (x, y, turn), on top of where it was
    placed by hand), and make the shared map again from every robot's log, in the order the frames were taken."""
    for rid, anchor in anchors.items():
        mappers[rid].live.anchor = tuple(float(v) for v in anchor)
    lives = [m.live for m in mappers.values()]
    old = lives[0].also
    if old is None:
        return
    shared = LiveMap(old.cfg)
    entries = []
    for live in lives:
        when = -math.inf
        for k, entry in enumerate(live.log):        # a disc goes in with the frame before it
            when = entry[4] if entry[0] == "frame" else when
            entries.append((when, live.who, k, live, entry))
    for _, _, _, live, entry in sorted(entries, key=lambda e: e[:3]):
        if entry[0] == "frame":
            shared._integrate(live.shared(entry[1], entry[2].t_ms), entry[2], entry[3], live.who, entry[4])
        else:
            shared._disc(*live.shared((entry[1], entry[2], 0.0), entry[4])[:2], entry[3])
    for live in lives:
        live.also = shared


def slam_snapshot(mappers: dict[str, Mapper], finalize: bool = False):
    """What `slam_solve` needs, taken under World's lock: the logs as they stand (entries are never changed,
    only added). `finalize`: the run is over, so its last unfinished stretch counts too. None without a graph."""
    if not mappers:
        return None
    backend = next(iter(mappers.values())).slam
    if backend is None:
        return None
    robots = {rid: {"log": tuple(m.live.log), "latest_ms": m.live.poses[-1][0] if m.live.poses else 0.0,
                    "start": m.live.start, "finalize": finalize} for rid, m in mappers.items()}
    return backend, robots


def slam_solve(snapshot):
    """Solve the pose graph for a `slam_snapshot`. Slow (up to seconds): call it without the lock."""
    return snapshot[0].solve(snapshot[1]) if snapshot is not None else {}


def slam_adopt(mappers: dict[str, Mapper], solution: dict):
    """Take a solve's corrections (`slam_place`), and return them: what the capture records."""
    if solution:
        slam_place(mappers, solution)
    return solution


def _replay_corrected(live, target, who=None, start=0):
    """Put a map's log from entry `start` on into `target`, each entry laid by its own correction."""
    for e in live.log[start:]:
        if e[0] == "frame":
            target._integrate(live.shared(e[1], e[2].t_ms), e[2], e[3], who, e[4])
        else:
            target._disc(*live.shared((e[1], e[2], 0.0), e[4])[:2], e[3])


def robot_states(mapper: Mapper):
    """(states, nearest range) of one robot's own map, laid as its corrected trail is: remade from its log
    when the corrections change, and added to as the log grows. The map itself when there is nothing to correct."""
    live = mapper.live
    if ((not len(live.corrections) or np.all(np.abs(live.corrections[:, 1:]) < 1e-12)) and
            (live.anchor is None or np.all(np.abs(live.anchor) < 1e-12))):
        return live.states(), live.near
    key = (live.revision, live.anchor)
    cached = mapper._corrected_map
    if cached is None or cached[0] != key:
        rendered = LiveMap(live.cfg)
        _replay_corrected(live, rendered)
    else:
        rendered = cached[2]
        _replay_corrected(live, rendered, start=cached[1])
    mapper._corrected_map = key, len(live.log), rendered
    return rendered.states(), rendered.near


def slam_place(mappers: dict[str, Mapper], solution: dict):
    """Take a pose graph's corrections (from `slam_solve`, or as a capture recorded them), and make the
    shared map and each robot's own map again from the logs, every entry laid by its own correction."""
    if solution.get("version") != 1:
        raise ValueError("unsupported SLAM event version")
    for rid, result in solution.get("robots", {}).items():
        if rid not in mappers:
            continue
        m, live = mappers[rid], mappers[rid].live
        knots = np.asarray(result["knots"], float).reshape(-1, 4)
        covs = np.asarray(result["covariances"], float).reshape(-1, 3, 3)
        if len(knots) != len(covs) or not np.isfinite(knots).all() or not np.isfinite(covs).all():
            raise ValueError("invalid temporal pose corrections")
        live.corrections, live.correction_covariances = knots, covs
        live.correction_raw_poses = np.asarray(result.get("raw_poses", []), float).reshape(-1, 3)
        live.correction_graph_poses = np.asarray(result.get("graph_poses", []), float).reshape(-1, 3)
        live.revision = int(solution["revision"])
        live.anchor = tuple(knots[0, 1:]) if len(knots) else None
        m.component = str(result["component"])
        m.cross_covariances = solution.get("cross_covariances", {}).get(rid, {})
    if not mappers:
        return
    root = min(mappers)
    reference = mappers[root].component
    if not solution.get("geometry_changed", True):
        # Only the uncertainties changed: every entry already lies where it should. Nothing is made again
        # (a moving robot is not held up for it); the remade maps are kept as they are.
        for m in mappers.values():
            if m._corrected_map:
                m._corrected_map = (m.live.revision, m.live.anchor), *m._corrected_map[1:]
        return
    shared = LiveMap(mappers[root].live.cfg)
    individual = {rid: LiveMap(m.live.cfg) for rid, m in mappers.items()}
    entries = []
    for rid, m in mappers.items():
        live = m.live
        live.fuse = m.component == reference        # only maps joined to the lowest ID's go into the shared map
        if not live.fuse:
            continue
        when = -math.inf
        for k, e in enumerate(live.log):            # a disc goes in with the frame before it
            when = e[4] if e[0] == "frame" else when
            entries.append((when, live.who, k, rid, e))
    for _, _, _, rid, e in sorted(entries, key=lambda item: item[:3]):
        live = mappers[rid].live
        if e[0] == "frame":
            corrected = live.shared(e[1], e[2].t_ms)
            shared._integrate(corrected, e[2], e[3], live.who, e[4])
            individual[rid]._integrate(corrected, e[2], e[3])
        else:
            corrected = live.shared((e[1], e[2], 0.0), e[4])
            shared._disc(*corrected[:2], e[3])
            individual[rid]._disc(*corrected[:2], e[3])
    for rid, m in mappers.items():
        m.live.also = shared
        if not m.live.fuse:
            _replay_corrected(m.live, individual[rid])
        m._corrected_map = (m.live.revision, m.live.anchor), len(m.live.log), individual[rid]
