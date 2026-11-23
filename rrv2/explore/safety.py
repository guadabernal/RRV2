"""Checks that run every step, whatever the plan says.

- Stale data and stalled wheels (Safety). And a stale IMU: without it the pose
  stands still while the robot does not. Stale data is a reason to stand still and wait, not to
  stop for good: the link stalls for a second now and then (the runner decides how long to wait).
- Something in the way: any obstacle point the robot's outline is closing on and would touch,
  moving as it is told to (ahead, back, on an arc, or turning on the spot, where the long tail
  sweeps round), from every zone of every sensor and from what it saw in the last 30 s
  (World.hazards), so a thing that has slipped out of the sensors' view beside the robot still
  stops it. The robot hit a wall end exactly that way on 2026-11-10.
- Another robot in the way, in every state alike: its outline where its pose has it, grown by
  what is not known about where the two robots are (PEER_M and what either pose has lost), and
  swept on as far as it would still travel if told to stop now. The map leaves other robots out
  (rrv2/sensing/mapper.py), so the points above never show one; and a robot behind is in no sensor's view.
- Tilt: a robot tilted more than a few degrees has floor readings that mean nothing, so the edge
  detector is not asked. Tilted for more than a moment, it is against something (the runner asks
  World.leaning); a tilt that passes was a bump under a wheel.
- An edge of the floor ahead (CliffDetector), on a level robot.

The outline is the profile's (rrv2/robots/profiles.py `outline_m`: the chassis' reach in evenly spaced
directions, from the CAD), or the footprint circle for a robot without one.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

VALID_STATUS = (5, 9)        # VL53L5CX per-zone target status values that carry a usable range


@dataclass
class SensorConfig:
    """Which sensor looks where, how its zones are laid out, and the edge-of-floor detector's settings."""
    sensor_left: int = 0         # sensor index (0 = A, 1 = B, 2 = C) pointing left, -1 for none
    sensor_center: int = 1       # sensor index pointing straight ahead
    sensor_right: int = 2        # sensor index pointing right
    rows_horizontal: bool = True     # zone row*8+col: `row` runs horizontally
    left_is_high_index: bool = True  # the horizontal index increases toward the robot's left
    floor_zones: int = 3             # vertical positions at the bottom of each grid that see the floor (12-28 cm ahead)
    clear_mm: int = 200          # something in a sector nearer than this: its floor row sees that thing's base, no verdict
    # The bottom `floor_zones` positions of each grid look at the floor; a zone that suddenly reads
    # much farther, or no target, has lost the floor.
    cliff_rows: int = 1              # bottom positions used, nearest first: the far floor rows swing as the chassis pitches
    cliff_margin_mm: int = 100       # a floor zone reading this much beyond its learned range has no floor under it
    cliff_frames: int = 2            # consecutive frames a sector must show it before it counts
    cliff_min_zones: int = 2         # floor zones in a sector that must agree
    cliff_learn_s: float = 1.0       # the robot stands still this long at start to learn the floor ranges
    cliff_floor_max_mm: int = 350    # no floor zone can see the floor farther than this (mount geometry); longer = not floor


def config_for(profile) -> SensorConfig:
    """The sensor layout of a robot profile: a sensor more than 10 degrees off straight ahead is a side one."""
    mounts = profile.tof_mount_deg
    pick = lambda test: next((i for i, angle in mounts.items() if test(angle)), -1)  # noqa: E731
    return SensorConfig(sensor_left=pick(lambda a: a > 10), sensor_center=pick(lambda a: abs(a) <= 10),
                        sensor_right=pick(lambda a: a < -10))


@dataclass
class SafetyConfig:
    state_stale_s: float = 0.4      # encoders older than this: the position is unknown
    tof_stale_s: float = 0.5        # a used ToF sensor older than this: the robot is blind
    stall_s: float = 2.0            # a wheel commanded to move but not moving for this long
    stall_fraction: float = 0.2     # "not moving" is under this share of the command
    stall_min_mps: float = 0.03     # slower commands are not judged: the inner wheel of an arc


class Safety:
    def __init__(self, profile, cfg: SafetyConfig | None = None):
        self.profile = profile
        self.cfg = cfg or SafetyConfig()
        self.previous = None
        self.stalled_since = {}

    def wheel_speeds(self, state: dict, now: float):
        """Measured chassis wheel speeds in m/s since the last call, or None on the first."""
        counts = state["encoder_left"], state["encoder_right"]
        previous, self.previous = self.previous, (now, counts)
        if previous is None or now <= previous[0]:
            return None
        p = self.profile
        metres = math.pi * p.wheel_diameter_m / (now - previous[0])
        return ((counts[0] - previous[1][0]) * p.encoder_sign_left * metres / p.counts_per_rev_left,
                (counts[1] - previous[1][1]) * p.encoder_sign_right * metres / p.counts_per_rev_right)

    def check(self, state: dict | None, state_age: float, tof_ages, commanded, now: float) -> str | None:
        """`commanded` is the (left, right) speed in m/s sent last. Returns why to stop, or None."""
        cfg = self.cfg
        if state is None or state_age > cfg.state_stale_s:
            return "encoder data stale"
        if any(age > cfg.tof_stale_s for age in tof_ages):
            return "ToF data stale"
        measured = self.wheel_speeds(state, now)
        if measured is None:
            return None
        for name, target, actual in zip(("left", "right"), commanded, measured):
            moving = abs(target) < cfg.stall_min_mps or actual * target > 0 and abs(actual) >= cfg.stall_fraction * abs(target)
            if moving:
                self.stalled_since.pop(name, None)
            elif now - self.stalled_since.setdefault(name, now) >= cfg.stall_s:
                return f"{name} wheel stalled"
        return None


def sector_ranges_mm(frame: dict | None, cfg: SensorConfig) -> tuple[int | None, int | None, int | None]:
    """(left third, middle third, right third) of one sensor's view, floor zones excluded.

    Each value is the second-smallest valid range in its sector, so a thin
    obstacle counts and a single bad zone does not. None means no target."""
    if not frame:
        return None, None, None
    dist, status = frame["dist"], frame["status"]
    n = int(round(math.sqrt(len(dist))))
    if n * n != len(dist) or n == 0:
        return None, None, None
    floor = min(cfg.floor_zones, n - 1)
    sectors = ([], [], [])                      # left, middle, right as seen by the robot
    for z in range(n * n):
        row, col = divmod(z, n)
        horizontal, vertical = (row, col) if cfg.rows_horizontal else (col, row)
        if vertical >= n - floor:               # bottom of the view: the floor
            continue
        d, st = dist[z], status[z]
        d, st = (d[0], st[0]) if isinstance(d, list) else (d, st)
        if st not in VALID_STATUS or d <= 0:
            continue
        third = min(2, horizontal * 3 // n)     # 0..2 along the horizontal index
        sector = 2 - third if cfg.left_is_high_index else third
        sectors[sector].append(int(d))
    out = []
    for values in sectors:
        values.sort()
        out.append(values[min(1, len(values) - 1)] if values else None)
    return tuple(out)


def floor_zones_mm(frame: dict | None, cfg: SensorConfig, rows: int | None = None) -> dict:
    """The floor-looking zones of one sensor: {sector: [(zone id, range mm or None), ...]} for the
    left / middle / right thirds of the view, bottom `rows` positions only (default: all
    `floor_zones`, exactly the zones sector_ranges_mm() drops; the detector uses `cliff_rows`)."""
    out = {0: [], 1: [], 2: []}
    if not frame:
        return out
    dist, status = frame["dist"], frame["status"]
    n = int(round(math.sqrt(len(dist))))
    if n * n != len(dist) or n == 0:
        return out
    floor = min(cfg.floor_zones if rows is None else min(rows, cfg.floor_zones), n - 1)
    for z in range(n * n):
        row, col = divmod(z, n)
        horizontal, vertical = (row, col) if cfg.rows_horizontal else (col, row)
        if vertical < n - floor:
            continue
        d, st = dist[z], status[z]
        d, st = (d[0], st[0]) if isinstance(d, list) else (d, st)
        third = min(2, horizontal * 3 // n)
        sector = 2 - third if cfg.left_is_high_index else third
        out[sector].append((z, int(d) if st in VALID_STATUS and d > 0 else None))
    return out


class CliffDetector:
    """Edge-of-ground detection from the floor rows of the front ToF sensors.

    Learns each floor zone's floor range while the robot stands still, then flags a
    sector of a sensor when `cliff_min_zones` of its floor zones read more than
    `cliff_margin_mm` beyond it, or no target at all, for `cliff_frames` frames in a
    row. The floor range of a zone is the farthest it reads while there is floor
    (anything standing on the floor reads shorter), so the baseline is the largest
    plausible reading (at most `cliff_floor_max_mm`) seen while learning, and it
    keeps creeping up afterwards whenever a zone reads a little farther than it
    but still within the margin: a wall in view at start therefore cannot leave a
    too-short baseline behind. Zones that never saw the floor while learning are
    ignored; a sensor with too few usable zones takes no part; with no usable
    sensor the detector is inactive (logged) and exploration behaves as before.
    A sector with an obstacle inside `clear_mm` gives no verdict: near a wall the
    floor row reads the wall's base or saturates, which is not a cliff."""

    ROLES = ("left", "center", "right")

    def __init__(self, cfg: SensorConfig):
        self.cfg = cfg
        self.samples = {r: {} for r in self.ROLES}      # role -> zone -> [ranges] while learning
        self.baseline = {r: {} for r in self.ROLES}     # role -> zone -> normal range mm
        self.learned_max = {r: {} for r in self.ROLES}  # the baseline may creep a little above what was learned, no more
        self.usable = {r: False for r in self.ROLES}
        self.streak = {}                                # (role, sector) -> consecutive flagged frames
        self.flags = {r: [False, False, False] for r in self.ROLES}
        self.floor_seen = {r: True for r in self.ROLES}
        self.last_seq = {}
        self.learn_started = None
        self.learned = False
        self.active = False
        self.events = 0
        self.log = []

    def _learn(self, role, zones, now):
        if self.learn_started is None:
            self.learn_started = now
        for sector in zones.values():
            for z, d in sector:
                if d is not None:
                    self.samples[role].setdefault(z, []).append(d)
        if now - self.learn_started >= self.cfg.cliff_learn_s:
            for r in self.ROLES:
                for z, v in self.samples[r].items():
                    ok = [d for d in v if d <= self.cfg.cliff_floor_max_mm]
                    if len(ok) >= 3:
                        self.baseline[r][z] = max(ok)
                        self.learned_max[r][z] = max(ok)
                self.usable[r] = len(self.baseline[r]) >= self.cfg.cliff_min_zones
            self.learned = True
            self.active = any(self.usable.values())
            desc = ", ".join(f"{r} {len(self.baseline[r])} zones" for r in self.ROLES if self.usable[r])
            self.log.append(f"cliff detection {'active: ' + desc if self.active else 'INACTIVE: no sensor saw the floor while learning'}")

    def update(self, frames: dict, now: float) -> dict:
        """frames: {role: decoded ToF frame or None}. Returns the current verdict."""
        for role, frame in frames.items():
            if frame is None:
                continue
            seq = frame.get("seq")
            if seq is not None and self.last_seq.get(role) == seq:
                continue                                  # same frame as last time
            self.last_seq[role] = seq
            zones = floor_zones_mm(frame, self.cfg, self.cfg.cliff_rows)
            if not self.learned:
                self._learn(role, zones, now)
                continue
            if not self.usable[role]:
                continue
            walls = sector_ranges_mm(frame, self.cfg)
            seen = 0
            for sector, cells in zones.items():
                if walls[sector] is not None and walls[sector] < self.cfg.clear_mm:
                    # Something stands within the clear distance in this sector: the floor row is
                    # looking at its base or saturating on it, not at the floor. No verdict here.
                    self.streak[(role, sector)] = 0
                    self.flags[role][sector] = False
                    seen += self.cfg.cliff_min_zones
                    continue
                missing = 0
                for z, d in cells:
                    base = self.baseline[role].get(z)
                    if base is None:
                        continue
                    if d is None or d > base + self.cfg.cliff_margin_mm:
                        missing += 1
                    else:
                        seen += 1
                        if d > base:   # a little farther than known, still floor: the floor range creeps up, within limits
                            cap = min(self.cfg.cliff_floor_max_mm, self.learned_max[role][z] + self.cfg.cliff_margin_mm * 0.4)
                            self.baseline[role][z] = min(cap, base + 0.3 * (d - base))
                key = (role, sector)
                if missing >= self.cfg.cliff_min_zones:
                    self.streak[key] = self.streak.get(key, 0) + 1
                else:
                    self.streak[key] = 0
                flagged = self.streak[key] >= self.cfg.cliff_frames
                if flagged and not self.flags[role][sector]:
                    self.events += 1
                    self.log.append(f"cliff: {role} sensor, {('left', 'middle', 'right')[sector]} of its view lost the floor")
                self.flags[role][sector] = flagged
            self.floor_seen[role] = seen >= self.cfg.cliff_min_zones
        return self.verdict()

    def verdict(self) -> dict:
        f = self.flags
        left = any(f["left"]) or f["center"][0]
        right = any(f["right"]) or f["center"][2]
        front = f["center"][1] or f["left"][2] or f["right"][0]
        floor_ok = all(self.floor_seen[r] for r in self.ROLES if self.usable[r])
        return dict(active=self.active, learning=not self.learned, left=left, front=front, right=right,
                    any=left or front or right, floor_ok=floor_ok)

    def snapshot(self) -> dict:
        v = self.verdict()
        v.update(events=self.events, usable={r: self.usable[r] for r in self.ROLES},
                 flags={r: list(self.flags[r]) for r in self.ROLES})
        return v


IMU_STALE_S = 0.5       # no IMU sample for this long stops a robot that has one
STOP_MARGIN_M = 0.01    # something that would come this close to the outline...
AHEAD_M = 0.04          # ...within this much more travel (a lease that runs out lets a robot go 18 mm at 0.06 m/s, and stopped
                        # from 40 to 60 mm/s the robots went 2 to 4 mm more: 9 stops in the runs up to 2026-11-16)...
TURN_AHEAD = math.radians(20)   # ...or this much more turning, whichever comes first, stops the robot
SWEEP_M, SWEEP_RAD = 0.01, math.radians(4)  # the motion is checked in steps no longer than these
MIN_POINTS = 2          # ...if at least this many points say so
INSIDE_M = 0.02         # a remembered point this far inside the outline is where the robot now stands: forgotten
PEER_M = 0.03           # another robot may be this far from where the shared frame has it, besides how unsure the two are of each other (World.others)
PEER_STILL = (0.005, 0.05)      # a robot moving and turning slower than this (m/s, rad/s) is standing


def stop_time(forward: float, turn: float, reach_m: float = AHEAD_M) -> float:
    """How long a robot moving like this goes on for, seconds, if stopped now: `reach_m` of travel or
    TURN_AHEAD of turning, whichever comes first."""
    return min(reach_m / abs(forward) if forward else math.inf, TURN_AHEAD / abs(turn) if turn else math.inf)


def along(pose, forward: float, turn: float, t: float) -> tuple:
    """Where a robot at `pose` is after moving at `forward` m/s and `turn` rad/s for `t` seconds."""
    x, y, heading = pose
    a = turn * t
    if abs(a) < 1e-6:
        return x + forward * t * math.cos(heading), y + forward * t * math.sin(heading), heading
    r = forward / turn
    return x + r * (math.sin(heading + a) - math.sin(heading)), y - r * (math.cos(heading + a) - math.cos(heading)), heading + a


def outline_points(profile, pose, grow: float = 0.0, between: int = 3) -> np.ndarray:
    """(K, 2) points round a robot's outline at `pose` in the shared frame, `grow` metres out from it,
    `between` of them from each of the profile's directions to the next: under a centimetre apart."""
    reach = np.array(profile.outline_m or (profile.footprint_radius_m,) * 16) + grow
    k = np.arange(len(reach) * between) / between
    r = np.interp(k, np.arange(len(reach) + 1), np.append(reach, reach[0]))
    angle = pose[2] + 2 * math.pi * k / len(reach)
    return np.stack([pose[0] + r * np.cos(angle), pose[1] + r * np.sin(angle)], axis=1)


def peer_points(others, lost_m: float = 0.0, *, ego_pose=None, ego_radius_m=None) -> np.ndarray:
    """(K, 2) points a robot must keep its outline off: the other robots. `others` are (pose,
    (forward, turn) as last measured, profile, metres its pose has lost) (World.others); `lost_m`
    is what this robot's own pose has lost.

    Supplying the ego pose and a radius enclosing its whole outline bounds rasterization to
    its entire stopping sweep (at most AHEAD_M of centre travel, with arbitrary turning).
    Covariance is never clipped. An envelope containing ego, or a nonfinite envelope, gives
    an immediate blocking point. The legacy no-ego call is retained for small finite disks;
    callers must supply ego geometry before asking to rasterize an unbounded/huge disk.
    """
    out = [np.zeros((0, 2))]
    spacing = min(SWEEP_M, STOP_MARGIN_M)  # nearest lattice point is closer than STOP_MARGIN_M
    pad = spacing / math.sqrt(2)
    if ego_pose is not None:
        ego = np.asarray(ego_pose[:2], float)
        if ego_radius_m is None or not math.isfinite(ego_radius_m) or ego_radius_m <= 0 or not np.isfinite(ego).all():
            raise ValueError("finite ego pose and enclosing body radius required for bounded peer geometry")
        window = ego_radius_m + AHEAD_M + STOP_MARGIN_M + 2 * spacing
    else:
        ego, window = None, None
    for pose, (forward, turn), profile, lost in others:
        grow = PEER_M + lost + lost_m
        if not math.isfinite(grow) or grow < 0 or not np.isfinite([*pose, forward, turn]).all():
            if ego is None:
                raise ValueError("ego geometry required for an unbounded peer envelope")
            return ego[None].copy()  # no finite separation can be certified: hold
        # A covariance envelope is a region, not just its boundary. Boundary samples alone miss
        # a collision when the entire ego robot lies inside a large uncertainty envelope.
        radius = profile.footprint_radius_m + grow + pad
        if abs(forward) < PEER_STILL[0] and abs(turn) < PEER_STILL[1]:
            sweep = [pose]
        else:       # moving: everywhere it reaches before it could stop
            t = stop_time(forward, turn)
            sweep = [along(pose, forward, turn, t * k / 2) for k in range(3)]
        for at in sweep:
            centre = np.asarray(at[:2], float)
            if ego is not None:
                distance = float(np.linalg.norm(centre - ego))
                if distance <= radius:
                    return ego[None].copy()
                if distance > radius + math.sqrt(2) * window + pad:
                    continue
                low, high = np.maximum(centre - radius, ego - window), np.minimum(centre + radius, ego + window)
            else:
                low, high = centre - radius, centre + radius
                if (2 * radius / spacing + 3) ** 2 > 40_000:
                    raise ValueError("ego geometry required to bound a large peer envelope")
            if (low > high).any():
                continue
            axes = [np.arange(math.floor(lo / spacing), math.ceil(hi / spacing) + 1) * spacing
                    for lo, hi in zip(low, high)]
            xx, yy = np.meshgrid(*axes)
            points = np.column_stack([xx.ravel(), yy.ravel()])
            out.append(points[((points - centre) ** 2).sum(axis=1) <= radius ** 2])
    return np.vstack(out)


class Guard:
    def __init__(self, profile):
        self.cfg = config_for(profile)
        self.safety = Safety(profile)
        self.cliff = CliffDetector(self.cfg)
        reach = profile.outline_m or (profile.footprint_radius_m,) * 16
        angles = 2 * math.pi * np.arange(len(reach)) / len(reach)
        self.normals, self.reach = np.stack([np.cos(angles), np.sin(angles)], axis=1), np.array(reach)
        self.roles = {role: i for role, i in (("left", self.cfg.sensor_left), ("center", self.cfg.sensor_center),
                                              ("right", self.cfg.sensor_right)) if i >= 0}

    def outside(self, points: np.ndarray) -> np.ndarray:
        """How far outside the outline each point is (robot's frame: x ahead, y left); negative inside."""
        return (points @ self.normals.T - self.reach).max(axis=1)

    def in_way(self, pose, hazards: np.ndarray, forward: float = 1.0, turn: float = 0.0, reach_m: float = AHEAD_M,
               inside_m: float = INSIDE_M) -> int:
        """How many obstacle points (shared frame) the outline would close on and come within the margin
        of, moving at `forward` m/s and `turn` rad/s (only their ratio and signs matter) for `reach_m`
        of travel or TURN_AHEAD of turning, whichever comes first. Points more than `inside_m` inside
        the outline are not counted."""
        if not len(hazards) or not (forward or turn):
            return 0
        x, y, heading = pose
        c, s = math.cos(heading), math.sin(heading)
        dx, dy = hazards[:, 0] - x, hazards[:, 1] - y
        body = np.stack([c * dx + s * dy, -s * dx + c * dy], axis=1)
        near = np.hypot(body[:, 0], body[:, 1]) < self.reach.max() + reach_m + 0.05     # the only points it could come to
        if not turn:
            near &= np.abs(body[:, 1]) < self.reach.max() + 0.02
        body = body[near]
        if not len(body):
            return 0
        time = stop_time(forward, turn, reach_m)
        steps = max(1, math.ceil(max(abs(forward) * time / SWEEP_M, abs(turn) * time / SWEEP_RAD)))
        now = self.outside(body)
        least = now.copy()
        for k in range(1, steps + 1):       # the points, seen from the robot as it moves along its arc
            t = time * k / steps
            a = turn * t
            mx, my = (forward * t, 0.0) if abs(a) < 1e-6 else (forward / turn * math.sin(a), forward / turn * (1 - math.cos(a)))
            px, py = body[:, 0] - mx, body[:, 1] - my
            ca, sa = math.cos(a), math.sin(a)
            np.minimum(least, self.outside(np.stack([ca * px + sa * py, -sa * px + ca * py], axis=1)), out=least)
        return int(((least < STOP_MARGIN_M) & (now - least > 0.002) & (now > -inside_m)).sum())

    def blocked(self, pose, hazards: np.ndarray, forward: float, turn: float) -> bool:
        """Something is in the way of moving like that."""
        return self.in_way(pose, hazards, forward, turn) >= MIN_POINTS

    def robot_in_way(self, pose, peers: np.ndarray, forward: float, turn: float) -> bool:
        """Another robot is in the way of moving like that (`peers` from peer_points). One point is
        enough, however deep in the outline: these are not noisy returns, and a robot is never where
        this one stands."""
        if not len(peers) or not (forward or turn):
            return False
        c, s = math.cos(pose[2]), math.sin(pose[2])
        d = peers - np.asarray(pose[:2])
        body = np.column_stack([c * d[:, 0] + s * d[:, 1], -s * d[:, 0] + c * d[:, 1]])
        if (self.outside(body) <= STOP_MARGIN_M).any():
            return True
        return self.in_way(pose, peers, forward, turn, inside_m=math.inf) >= 1

    def clear_to(self, pose, hazards: np.ndarray, aim) -> bool:
        """Nothing in the way of driving straight to `aim`, once the robot faces it."""
        facing = (pose[0], pose[1], math.atan2(aim[1] - pose[1], aim[0] - pose[0]))
        return self.in_way(facing, hazards, reach_m=math.hypot(aim[0] - pose[0], aim[1] - pose[1])) < MIN_POINTS

    def check(self, robot, pose, hazards: np.ndarray, tilted: bool, commanded, now: float) -> dict:
        """stop: why the robot must stop for good, or None; stale: what has not been heard from the
        robot for too long, or None; learning: the floor is still being learned; contact: tilted;
        cliff: the floor ends ahead."""
        ages = [now - robot.tof[i][1] if i in robot.tof else float("inf") for i in self.roles.values()]
        stop = self.safety.check(robot.state, now - robot.state_at, ages, commanded, now)
        if not stop and robot.profile.has_imu and now - robot.imu_at > IMU_STALE_S:
            stop = "IMU data stale"
        stale = stop if stop and stop.endswith("stale") else None
        if tilted:
            cliff = dict(self.cliff.verdict(), any=False)
        else:
            cliff = self.cliff.update({role: robot.tof[i][0] if i in robot.tof else None for role, i in self.roles.items()}, now)
        return dict(stop=None if stale else stop, stale=stale, learning=cliff["learning"], contact=tilted,
                    cliff=cliff["active"] and cliff["any"])
