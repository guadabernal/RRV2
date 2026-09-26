"""Random maze exploration on three front-facing ToF sensors (host side).

The robot is a sphere with its VL53L5CX sensors on the front: A 25 degrees
left, B straight ahead, C 25 degrees right (verified on robot 1 against a
wall on 2026-09-23). As mounted, each 8x8 grid is rotated: zone index
row*8+col has `row` running horizontally with the index increasing to the
left and `col` running vertically with the bottom of the view last; the
bottom edge sees the floor at 13-16 cm. Each sensor contributes one
range, the median of the valid zones in the middle of its grid, so the floor
and the grid edges do not count as walls. The behaviour is deliberately
simple: drive forward, easing off and steering away from the closer wall;
when something is inside the stop distance, back up a little, then make a
gentle arc (one wheel slower than the other, never a pivot, to limit slip)
through a random angle away from the closer side, and carry on. Everything
it sees is streamed and recorded by the fleet server as usual.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import random

FAR_MM = 4000                # a zone with no target is treated as this far
VALID_STATUS = (5, 9)        # VL53L5CX per-zone target status values that carry a usable range


def wrap(angle: float) -> float:
    return math.atan2(math.sin(angle), math.cos(angle))


@dataclass
class ExploreConfig:
    sensor_left: int = 0         # sensor index (0 = A, 1 = B, 2 = C) pointing 25 degrees left
    sensor_center: int = 1       # sensor index pointing straight ahead
    sensor_right: int = 2        # sensor index pointing 25 degrees right
    rows_horizontal: bool = True     # zone row*8+col: `row` runs horizontally (robot 1 mounting)
    left_is_high_index: bool = True  # the horizontal index increases toward the robot's left
    floor_zones: int = 3             # vertical positions at the bottom of each grid to ignore (the floor shows at 12-28 cm in three)
    cruise_mps: float = 0.10
    stop_mm: int = 70            # a front sector inside this: stop, back up, turn (about 5 cm after the last command clears)
    side_stop_mm: int = 50       # a wall alongside inside this: same
    clear_mm: int = 200          # front range needed to resume after a turn; speed eases off below it
    backup_m: float = 0.10       # reverse this far before turning
    backup_mps: float = 0.06
    turn_outer_mps: float = 0.10 # outer wheel during the arc
    turn_inner_ratio: float = 0.1    # inner wheel as a fraction of the outer: 0 would pivot, 1 would go straight (radius about 4 cm)
    turn_deg_min: float = 50.0   # random turn angle range
    turn_deg_max: float = 110.0
    turn_deg_limit: float = 200.0    # still blocked after turning this far: back up again the other way
    steer_gain: float = 0.8      # forward steering away from the closer side, rad/s per unit asymmetry
    steer_max_rads: float = 0.4
    stale_s: float = 0.5         # a used sensor older than this stops the robot
    seed: int | None = None
    # Cliff (edge of the ground) detection on the floor rows of the same sensors. The
    # bottom `floor_zones` positions of each grid look at the floor 12-28 cm ahead;
    # a zone that suddenly reads much farther, or no target, has lost the floor.
    cliff_detect: bool = True
    cliff_rows: int = 1              # bottom positions used, nearest first: the far floor rows swing wildly as the chassis pitches
    cliff_margin_mm: int = 100       # a floor zone reading this much beyond its learned range has no floor under it
    cliff_frames: int = 2            # consecutive frames a sector must show it before it counts
    cliff_min_zones: int = 2         # floor zones in a sector that must agree
    cliff_learn_s: float = 1.0       # the robot stands still this long at start to learn the floor ranges
    cliff_floor_max_mm: int = 350    # no floor zone can see the floor farther than this (mount geometry); longer = not floor
    safe_backup: bool = True         # while cliff detection is active, never reverse farther than just driven forward (no rear sensors)

    def __post_init__(self):
        present = [i for i in (self.sensor_center, self.sensor_left, self.sensor_right) if i >= 0]
        if len(set(present)) != len(present) or not all(i <= 2 for i in present):
            raise ValueError("the sensor indices must be distinct values in 0..2 (-1 = no such sensor)")
        if self.sensor_center < 0 and (self.sensor_left < 0 or self.sensor_right < 0):
            raise ValueError("without a centre sensor both the left and the right sensor are needed")
        if type(self.rows_horizontal) is not bool or type(self.left_is_high_index) is not bool or \
                type(self.cliff_detect) is not bool or type(self.safe_backup) is not bool:
            raise ValueError("rows_horizontal/left_is_high_index/cliff_detect/safe_backup must be booleans")
        for name, low, high in (("floor_zones", 0, 4), ("cruise_mps", .02, .3), ("stop_mm", 30, 2000),
                                ("side_stop_mm", 40, 2000), ("clear_mm", 40, 4000), ("backup_m", 0, .5),
                                ("backup_mps", .02, .3), ("turn_outer_mps", .02, .3), ("turn_inner_ratio", 0, .9),
                                ("turn_deg_min", 5, 180), ("turn_deg_max", 5, 180), ("turn_deg_limit", 10, 360),
                                ("steer_gain", 0, 5), ("steer_max_rads", 0, 2), ("stale_s", .1, 5),
                                ("cliff_margin_mm", 10, 1000), ("cliff_frames", 1, 10), ("cliff_min_zones", 1, 8),
                                ("cliff_learn_s", .2, 10), ("cliff_floor_max_mm", 50, 2000), ("cliff_rows", 1, 4)):
            value = getattr(self, name)
            if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
                raise ValueError(f"invalid {name}: {value!r}")
        if self.turn_deg_min > self.turn_deg_max or self.clear_mm <= self.stop_mm:
            raise ValueError("need turn_deg_min <= turn_deg_max and clear_mm > stop_mm")


def zone_range_mm(frame: dict | None, block: int = 2) -> int | None:
    """Median range of the valid zones in the middle block of a decoded ToF frame (None: no target)."""
    if not frame:
        return None
    dist, status = frame["dist"], frame["status"]
    n = int(round(math.sqrt(len(dist))))
    if n * n != len(dist) or n == 0:
        return None
    block = max(1, min(block, n))
    start = (n - block) // 2
    values = []
    for row in range(start, start + block):
        for col in range(start, start + block):
            z = row * n + col
            d, st = dist[z], status[z]
            d, st = (d[0], st[0]) if isinstance(d, list) else (d, st)
            if st in VALID_STATUS and d > 0:
                values.append(int(d))
    if not values:
        return None
    values.sort()
    return values[len(values) // 2]


def sector_ranges_mm(frame: dict | None, cfg: ExploreConfig) -> tuple[int | None, int | None, int | None]:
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


def config_for(profile, **overrides) -> "ExploreConfig":
    """An ExploreConfig with the sensor layout taken from a robot profile."""
    fields = dict(sensor_left=profile.tof_left, sensor_center=profile.tof_center, sensor_right=profile.tof_right)
    fields.update(overrides)
    return ExploreConfig(**fields)


def floor_zones_mm(frame: dict | None, cfg: ExploreConfig, rows: int | None = None) -> dict:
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

    def __init__(self, cfg: ExploreConfig):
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


class Explorer:
    """State machine: forward -> backing -> turning -> forward ...; stopped on stale data.

    step() takes the ranges dict (front, front_left, front_right, left, right in
    mm; None = no target), the ages of the three sensors' frames, the fused
    heading, the odometry position and the time, and returns (forward m/s,
    turn rad/s) for the chassis, left turn positive."""

    KEYS = ("front", "front_left", "front_right", "left", "right")

    def __init__(self, cfg: ExploreConfig, track_m: float, now: float = 0.0):
        self.cfg = cfg
        self.track_m = track_m
        self.rng = random.Random(cfg.seed)
        self.state = "forward"
        self.reason = ""
        self.turns = 0
        self.backups = 0
        self.block_side = None          # "left" / "right" / None: which side was closer when blocked
        self.backup_from = None
        self.turn_dir = 0               # +1 left, -1 right
        self.turn_target = 0.0
        self.turned = 0.0
        self.last_heading = None
        self.ranges = {k: None for k in self.KEYS}
        self.started = now
        self.state_since = now
        self.cliff = CliffDetector(cfg) if cfg.cliff_detect else None
        self.cliffs = 0                       # back-ups caused by a cliff
        self.forward_since_turn_m = 0.0       # ground the robot has just driven over: how far it may reverse safely
        self.backup_target_m = cfg.backup_m
        self.pivot = False                    # turn in place instead of an arc (no safe ground to arc over)
        self.last_position = None
        self.no_floor_since = None

    def _enter(self, state: str, now: float):
        self.state, self.state_since = state, now

    def _arc(self) -> tuple[float, float]:
        outer = self.cfg.turn_outer_mps
        inner = -outer if self.pivot else outer * self.cfg.turn_inner_ratio
        return (outer + inner) / 2, self.turn_dir * (outer - inner) / self.track_m

    def _start_backup(self, side, position_m, now, cliff=False):
        self.block_side = side
        self.backup_from = position_m
        self.backups += 1
        if cliff:
            self.cliffs += 1
        # On ground with edges (cliff detection active) never reverse beyond what was just driven over.
        limit = self.cfg.safe_backup and self.cliff is not None and self.cliff.active
        self.backup_target_m = min(self.cfg.backup_m, self.forward_since_turn_m) if limit else self.cfg.backup_m
        self.pivot = cliff and self.backup_target_m < 0.02   # nothing known behind us: turn in place instead of arcing
        self._enter("backing", now)
        return (-self.cfg.backup_mps, 0.0) if self.backup_target_m >= 0.01 else self._begin_turn(now)

    def _begin_turn(self, now):
        side = self.block_side
        self.turn_dir = -1 if side == "left" else 1 if side == "right" else self.rng.choice((-1, 1))
        self.turn_target = math.radians(self.rng.uniform(self.cfg.turn_deg_min, self.cfg.turn_deg_max))
        self.turned = 0.0
        self.turns += 1
        self.forward_since_turn_m = 0.0
        self._enter("turning", now)
        return self._arc()

    def step(self, ranges: dict, ages, heading_rad: float, position_m, now: float, frames: dict | None = None) -> tuple[float, float]:
        cfg = self.cfg
        self.ranges = {k: ranges.get(k) for k in self.KEYS}
        if any(age > cfg.stale_s for age in ages):
            self.reason = "ToF data stale"
            self._enter("stopped", now)
        if self.state == "stopped":
            return 0.0, 0.0
        r = {k: FAR_MM if v is None else v for k, v in self.ranges.items()}
        if self.last_heading is not None:
            self.turned += wrap(heading_rad - self.last_heading)
        self.last_heading = heading_rad
        if self.last_position is not None and self.state == "forward":
            self.forward_since_turn_m += math.hypot(position_m[0] - self.last_position[0], position_m[1] - self.last_position[1])
        self.last_position = position_m
        cliff = self.cliff.update(frames, now) if (self.cliff and frames) else None
        if cliff and cliff["learning"]:
            return 0.0, 0.0                               # stand still while the floor ranges are learned
        ahead = min(r["front"], r["front_left"], r["front_right"])
        left_side, right_side = min(r["left"], r["front_left"]), min(r["right"], r["front_right"])
        blocked = ahead < cfg.stop_mm or r["left"] < cfg.side_stop_mm or r["right"] < cfg.side_stop_mm
        closer = "left" if left_side < right_side * .8 else "right" if right_side < left_side * .8 else None
        cliff_on = cliff is not None and cliff["active"]

        if self.state == "forward":
            if cliff_on and cliff["any"]:
                side = "left" if cliff["left"] and not cliff["right"] else "right" if cliff["right"] and not cliff["left"] else closer
                return self._start_backup(side, position_m, now, cliff=True)
            if cliff_on and not cliff["floor_ok"]:
                # No floor under the front sensors and no edge seen arriving: lifted, or a sensor fault. Hold.
                if self.no_floor_since is None:
                    self.no_floor_since = now
                elif now - self.no_floor_since > 2.0:
                    self.reason = "no floor seen ahead for 2 s"
                    self._enter("stopped", now)
                return 0.0, 0.0
            self.no_floor_since = None
            if blocked:
                return self._start_backup(closer, position_m, now)
            # Ease off as the wall approaches and steer away from the closer side.
            ease = min(1.0, max(.4, (ahead - cfg.stop_mm) / (cfg.clear_mm - cfg.stop_mm)))
            asym = (right_side - left_side) / max(1.0, right_side + left_side)   # positive: left is closer
            turn = max(-cfg.steer_max_rads, min(cfg.steer_max_rads, -cfg.steer_gain * asym))
            return cfg.cruise_mps * ease, turn

        if self.state == "backing":
            moved = math.hypot(position_m[0] - self.backup_from[0], position_m[1] - self.backup_from[1])
            if moved < self.backup_target_m and now - self.state_since < 4.0:
                return -cfg.backup_mps, 0.0
            if self.block_side is None:
                self.block_side = closer
            return self._begin_turn(now)

        if self.state == "turning":
            progress = self.turned * self.turn_dir
            clear = r["front"] >= cfg.clear_mm and ahead >= cfg.stop_mm and \
                r["left"] >= cfg.side_stop_mm and r["right"] >= cfg.side_stop_mm
            if cliff_on and (cliff["any"] or not cliff["floor_ok"]):
                clear = False
            if progress >= self.turn_target and clear:
                self.pivot = False
                self._enter("forward", now)
                return cfg.cruise_mps, 0.0
            into_wall = (left_side if self.turn_dir == 1 else right_side) < cfg.side_stop_mm
            into_cliff = cliff_on and (cliff["left"] if self.turn_dir == 1 else cliff["right"])
            if into_wall or into_cliff or progress >= math.radians(cfg.turn_deg_limit) or now - self.state_since > 8.0:
                # Arcing into something, or still boxed in: back up and go the other way.
                return self._start_backup("left" if self.turn_dir == 1 else "right", position_m, now, cliff=into_cliff)
            return self._arc()

        return 0.0, 0.0
