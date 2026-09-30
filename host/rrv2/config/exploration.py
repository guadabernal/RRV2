"""Legacy exploration configuration and profile sensor selection."""
from __future__ import annotations

from dataclasses import dataclass
import math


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


def config_for(profile, **overrides) -> "ExploreConfig":
    """An ExploreConfig with the sensor layout taken from a robot profile."""
    fields = dict(sensor_left=profile.tof_left, sensor_center=profile.tof_center, sensor_right=profile.tof_right)
    fields.update(overrides)
    return ExploreConfig(**fields)
