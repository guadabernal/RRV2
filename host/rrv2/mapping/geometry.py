"""Bounded calibrated ToF projection, independent of occupancy accumulation.

Coordinates follow contracts/interfaces/config.md. The current 2-D mapper treats
base z=0 as its floor plane; an origin above it rejects hits on/below that plane.
Projection can be evaluated offline from staged synthetic config, but does not
establish activation, physical calibration evidence or motion readiness.
"""
from dataclasses import dataclass
import math

from rrv2.config.loader import TOF_SLOTS
from rrv2.config.snapshot import ConfigSnapshot, check_snapshot

VALID_WEIGHT = {5: 1.0, 9: 0.5}


@dataclass(frozen=True)
class Ray:
    zone: int
    origin: tuple[float, float, float]
    hit: tuple[float, float, float]
    weight: float


@dataclass(frozen=True)
class SensorGeometry:
    sensor_id: str
    slot: int
    origin: tuple[float, float, float]
    rotation: tuple[tuple[float, float, float], ...]
    rows: int
    horizontal_axis: str
    horizontal_sign: int
    vertical_sign: int
    horizontal_fov_rad: float
    vertical_fov_rad: float
    min_range_m: float
    max_range_m: float
    range_scale: float
    range_offset_m: float
    exclude_bottom_rows: int


@dataclass(frozen=True)
class Geometry:
    snapshot: ConfigSnapshot
    sensors: tuple[SensorGeometry, ...]

    def project(self, frame: dict) -> tuple[Ray, ...]:
        """Project at most 64 first-target zones into base, rejecting malformed frames.

        Unknown/absent sensors and grid-shape mismatches raise ValueError. Invalid
        individual zones (status, nonfinite/nonpositive range, malformed targets)
        contribute no ray. No fallback geometry or target from another zone is used.
        """
        if type(frame) is not dict:
            raise ValueError('invalid ToF frame')
        slot = frame.get('sensor')
        sensor = next((s for s in self.sensors if type(slot) is int and s.slot == slot), None)
        if sensor is None:
            raise ValueError('missing sensor calibration')
        n = sensor.rows
        dist, status = frame.get('dist'), frame.get('status')
        if (type(dist) not in (list, tuple) or type(status) not in (list, tuple)
                or len(dist) != n*n or len(status) != n*n):
            raise ValueError('ToF grid does not match calibration')
        rays = []
        for zone, (raw, st) in enumerate(zip(dist, status)):
            if type(raw) in (list, tuple) or type(st) in (list, tuple):
                if (type(raw) not in (list, tuple) or type(st) not in (list, tuple)
                        or not raw or len(raw) != len(st) or len(raw) > 4):
                    continue
                raw, st = raw[0], st[0]
            if (type(raw) not in (int, float) or not 0 < raw <= 65535 or not math.isfinite(raw)
                    or type(st) is not int or st not in VALID_WEIGHT):
                continue
            distance = raw / 1000 * sensor.range_scale + sensor.range_offset_m
            if not sensor.min_range_m <= distance <= sensor.max_range_m or distance <= 0:
                continue
            row, col = divmod(zone, n)
            h, v = (row, col) if sensor.horizontal_axis == 'row' else (col, row)
            # Lowest-elevation bands follow the calibrated sign, not memory order.
            bottom = v if sensor.vertical_sign > 0 else n-1-v
            if bottom < sensor.exclude_bottom_rows:
                continue
            az = (h-(n-1)/2) * sensor.horizontal_sign * sensor.horizontal_fov_rad/n
            el = (v-(n-1)/2) * sensor.vertical_sign * sensor.vertical_fov_rad/n
            direction = (math.cos(el)*math.cos(az), math.cos(el)*math.sin(az), math.sin(el))
            rotated = tuple(sum(a*b for a, b in zip(row, direction)) for row in sensor.rotation)
            hit = tuple(o + distance*d for o, d in zip(sensor.origin, rotated))
            if sensor.origin[2] > 0 and hit[2] <= 0:
                continue
            rays.append(Ray(zone, sensor.origin, hit, VALID_WEIGHT[st]))
        return tuple(rays)


def geometry_from_snapshot(snapshot: ConfigSnapshot) -> Geometry:
    """Require a complete validated snapshot; never infer calibration from a flag."""
    check_snapshot(snapshot)
    if snapshot is None:
        raise ValueError('complete sensor calibration required')
    sensors = []
    for sensor in snapshot.resolved['calibration']['sensors']:
        if sensor['kind'] != 'tof':
            continue
        if sensor['id'] not in TOF_SLOTS:
            raise ValueError('unsupported calibrated wire sensor identity')
        x, y, z, w = sensor['base_from_sensor']['rotation_xyzw']
        rotation = ((1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)),
                    (2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)),
                    (2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)))
        tof = sensor['tof']
        sensors.append(SensorGeometry(sensor['id'], TOF_SLOTS[sensor['id']],
                                      tuple(sensor['base_from_sensor']['translation_m']), rotation,
                                      **{name: tof[name] for name in SensorGeometry.__dataclass_fields__
                                         if name not in ('sensor_id', 'slot', 'origin', 'rotation')}))
    if not sensors:
        raise ValueError('complete sensor calibration required')
    return Geometry(snapshot, tuple(sensors))
