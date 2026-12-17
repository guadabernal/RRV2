"""Point clouds: one ToF frame -> 3-D points in the robot's body frame.

Body frame, as in rrv2/sensing/odometry.py and rrv2/explore/: x forward, y left, z up, metres, origin on
the floor midway between the wheel contact points, so z = 0 is the floor under a level robot.
Where each sensor sits is its profile's `tof_mounts` (rrv2/robots/profiles.py).

How a VL53L5CX frame becomes points:
- 8 x 8 zones over 45 x 45 degrees, so zone centres are 45/8 degrees apart. Zone row*8+col: at
  roll 0 (the previous robots' mounting, as the Test tab draws it) `row` runs across with the
  index increasing to the left and `col` runs down.
- `dist` is the depth along the sensor's axis, not the length of the zone's ray: the chip converts
  so that a flat wall facing the sensor reads the same in every zone (ST). A zone at angles
  (left, up) therefore holds the point depth * (1, tan left, tan up) in the sensor frame.
- Status 5 is a good range, 6 and 9 are usable but weaker (ST); everything else is dropped, as are
  ranges under 20 mm. With several targets in a zone, which come strongest first, the strongest usable one is
  kept: on 12_15_1803, whose zones gave two, keeping the nearest instead made a fifth more cells doubtful (972
  against 818) and no more of the vine occupied (shape/analysis/targets.py --map).
- A zone with no target at all, looking between level and one zone up, saw nothing in range:
  its direction is an open direction. (No target looking down means no floor, so is not open.)
- The firmware stamps a frame after reading it, but the range is an average over the whole
  ranging period, so the capture time is about half a period plus the read earlier. Against
  that, the pose the frame is placed with runs late (the IMU's own filter, the packet's trip);
  POSE_LAG_MS is the shift that makes a map sharpest (dust/analysis/replay.py reports it per capture).
- Every point keeps its zone, so with the frame's sensor and `seq` it can be traced back to the
  raw return and its quality (`status`, `sigma`, `sig`, `refl`, `spads`, `amb` in the frame).

Standard library only. Directions are computed once
per mount.
"""
from __future__ import annotations

from functools import lru_cache
import math

FOV_DEG = 45.0
WEIGHTS = {5: 1.0, 6: 0.5, 9: 0.5}     # usable target status -> confidence
MIN_MM = 20
READ_MS = 15                           # reading the ~1.4 kB result at 1 MHz, before the firmware stamps it
READ_MORE_MS = 6                       # ...and each further target a zone is 0.64 kB more
POSE_LAG_MS = 40                       # measured on the maze run of 2026-11-10
ZONE_SPREAD = 2 * math.tan(math.radians(FOV_DEG / 8 / 2))    # a zone's width and height per metre of range (8 x 8)
DEFAULT_HZ = 10                        # firmware/src/sensors.cpp TOF_HZ, for captures without `ranging_hz`


def rotation(mount) -> tuple:
    """Sensor frame (x along its axis, y left, z up) to body frame: yaw, then pitch (down), then roll."""
    cy, sy = math.cos(math.radians(mount.yaw_deg)), math.sin(math.radians(mount.yaw_deg))
    cp, sp = math.cos(math.radians(mount.pitch_deg)), math.sin(math.radians(mount.pitch_deg))
    cr, sr = math.cos(math.radians(mount.roll_deg)), math.sin(math.radians(mount.roll_deg))
    return ((cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr),
            (sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr),
            (-sp, cp * sr, cp * cr))


@lru_cache(maxsize=32)
def zone_rays(mount, n: int) -> tuple:
    """Per zone: (v, open) where the point at depth d metres is mount position + d * v, and `open`
    is the zone's unit direction if it may report open space, else None."""
    R = rotation(mount)
    step = math.radians(FOV_DEG / n)
    rays = []
    for zone in range(n * n):
        row, col = divmod(zone, n)
        s = (1.0, math.tan((row - (n - 1) / 2) * step), math.tan(((n - 1) / 2 - col) * step))
        v = tuple(R[k][0] * s[0] + R[k][1] * s[1] + R[k][2] * s[2] for k in range(3))
        length = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2)
        up = math.asin(v[2] / length)
        rays.append((v, tuple(c / length for c in v) if 0 <= up <= step else None))
    return tuple(rays)


def capture_ms(frame) -> float:
    """Robot uptime of the pose that belongs to the frame: the middle of its measurement, less the pose's lag."""
    return frame["esp_millis"] - 500.0 / (frame.get("ranging_hz") or DEFAULT_HZ) - READ_MS - READ_MORE_MS * ((frame.get("targets_per_zone") or 1) - 1) + POSE_LAG_MS


def frame_cloud(profile, frame) -> dict | None:
    """One decoded ToF frame (rrv2/link/fleet.py unpack_tof) as body-frame points; see docs/structure.html.

    Returns None when the sensor has no mount or the frame holds nothing usable, else a dict:
    origin (x, y, z), points [(x, y, z)], weights [w], zones [zone of each point],
    open_dirs [(x, y, z) unit], t_ms."""
    mount = profile.tof_mounts.get(frame["sensor"])
    dist, status, counts = frame["dist"], frame["status"], frame.get("ntgt")
    n = int(round(math.sqrt(len(dist))))
    if mount is None or n == 0 or n * n != len(dist):
        return None
    origin = (mount.x_m, mount.y_m, mount.z_m)
    points, weights, zones, open_dirs = [], [], [], []
    for zone, (v, open_dir) in enumerate(zone_rays(mount, n)):
        depths, codes = dist[zone], status[zone]
        if not isinstance(depths, (list, tuple)):     # captures from older hosts: one target per zone
            depths, codes = [depths], [codes]
        usable = [(d, s) for d, s in zip(depths, codes) if s in WEIGHTS and d >= MIN_MM]
        if usable:
            d, s = usable[0]
            m = d / 1000.0
            points.append((origin[0] + m * v[0], origin[1] + m * v[1], origin[2] + m * v[2]))
            weights.append(WEIGHTS[s])
            zones.append(zone)
        elif open_dir and counts is not None and counts[zone] == 0:
            open_dirs.append(open_dir)
    if not points and not open_dirs:
        return None
    return dict(origin=origin, points=points, weights=weights, zones=zones, open_dirs=open_dirs, t_ms=capture_ms(frame))
