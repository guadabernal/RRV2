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

    def __post_init__(self):
        if len({self.sensor_center, self.sensor_left, self.sensor_right}) != 3 or \
                not all(0 <= i <= 2 for i in (self.sensor_center, self.sensor_left, self.sensor_right)):
            raise ValueError("sensor_center/left/right must be three different indices in 0..2")
        if type(self.rows_horizontal) is not bool or type(self.left_is_high_index) is not bool:
            raise ValueError("rows_horizontal/left_is_high_index must be booleans")
        for name, low, high in (("floor_zones", 0, 4), ("cruise_mps", .02, .3), ("stop_mm", 30, 2000),
                                ("side_stop_mm", 40, 2000), ("clear_mm", 40, 4000), ("backup_m", 0, .5),
                                ("backup_mps", .02, .3), ("turn_outer_mps", .02, .3), ("turn_inner_ratio", 0, .9),
                                ("turn_deg_min", 5, 180), ("turn_deg_max", 5, 180), ("turn_deg_limit", 10, 360),
                                ("steer_gain", 0, 5), ("steer_max_rads", 0, 2), ("stale_s", .1, 5)):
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

    def _enter(self, state: str, now: float):
        self.state, self.state_since = state, now

    def _arc(self) -> tuple[float, float]:
        outer = self.cfg.turn_outer_mps
        inner = outer * self.cfg.turn_inner_ratio
        return (outer + inner) / 2, self.turn_dir * (outer - inner) / self.track_m

    def _start_backup(self, side, position_m, now):
        self.block_side = side
        self.backup_from = position_m
        self.backups += 1
        self._enter("backing", now)
        return -self.cfg.backup_mps, 0.0

    def step(self, ranges: dict, ages, heading_rad: float, position_m, now: float) -> tuple[float, float]:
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
        ahead = min(r["front"], r["front_left"], r["front_right"])
        left_side, right_side = min(r["left"], r["front_left"]), min(r["right"], r["front_right"])
        blocked = ahead < cfg.stop_mm or r["left"] < cfg.side_stop_mm or r["right"] < cfg.side_stop_mm
        closer = "left" if left_side < right_side * .8 else "right" if right_side < left_side * .8 else None

        if self.state == "forward":
            if blocked:
                return self._start_backup(closer, position_m, now)
            # Ease off as the wall approaches and steer away from the closer side.
            ease = min(1.0, max(.4, (ahead - cfg.stop_mm) / (cfg.clear_mm - cfg.stop_mm)))
            asym = (right_side - left_side) / max(1.0, right_side + left_side)   # positive: left is closer
            turn = max(-cfg.steer_max_rads, min(cfg.steer_max_rads, -cfg.steer_gain * asym))
            return cfg.cruise_mps * ease, turn

        if self.state == "backing":
            moved = math.hypot(position_m[0] - self.backup_from[0], position_m[1] - self.backup_from[1])
            if moved < cfg.backup_m and now - self.state_since < 4.0:
                return -cfg.backup_mps, 0.0
            side = self.block_side or closer
            self.turn_dir = -1 if side == "left" else 1 if side == "right" else self.rng.choice((-1, 1))
            self.turn_target = math.radians(self.rng.uniform(cfg.turn_deg_min, cfg.turn_deg_max))
            self.turned = 0.0
            self.turns += 1
            self._enter("turning", now)
            return self._arc()

        if self.state == "turning":
            progress = self.turned * self.turn_dir
            clear = r["front"] >= cfg.clear_mm and ahead >= cfg.stop_mm and \
                r["left"] >= cfg.side_stop_mm and r["right"] >= cfg.side_stop_mm
            if progress >= self.turn_target and clear:
                self._enter("forward", now)
                return cfg.cruise_mps, 0.0
            into_wall = (left_side if self.turn_dir == 1 else right_side) < cfg.side_stop_mm
            if into_wall or progress >= math.radians(cfg.turn_deg_limit) or now - self.state_since > 8.0:
                # Arcing into something, or still boxed in: back up and go the other way.
                return self._start_backup("left" if self.turn_dir == 1 else "right", position_m, now)
            return self._arc()

        return 0.0, 0.0
