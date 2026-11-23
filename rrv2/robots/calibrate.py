"""Check a robot's ToF mounts and odometry against captures, with no tape measure.

    python rrv2/robots/calibrate.py dust/data/runs/*.jsonl.gz

It only reports; put what you accept into rrv2/robots/profiles.py and docs/robots.md. Per robot:

- ToF mounts. On a level floor the zones that look down see the floor, so their points must
  lie at z = 0. A reading counts as floor when the zones above it, looking the same way, see
  nothing as near (a wall's foot reads the same depth all the way up). For each sensor it
  prints where the floor lies with the profile's mount, and the pitch and roll that would put
  it at z = 0 (the height is taken as given: one floor cannot tell a higher sensor from one
  tilted up). It also prints how many frames rrv2/explore/ would read as "the floor drops away"
  (rrv2/sensing/cloud.py), which on a floor without edges is wrong. Yaw is not checked: the floor
  says nothing about it.
- Turning. Heading comes from the IMU. The encoders see the same turn scaled by the track
  width, plus a curve the wheels make on their own as they creep on the floor: IMU turn =
  a x encoder turn + k x distance, fitted over the capture. `a` gives the track width that would
  make them agree and its sign checks `imu_yaw_sign`; `k` is the curve, which changes with the
  floor (0 to 18 degrees per metre so far) and is why the encoders are never used for heading.
- Distance. Driving at anything, the range straight ahead shrinks by the distance driven, and
  changes with the heading by an amount that depends on what is ahead; both are fitted on each
  nearly straight stretch. The first checks wheel diameter and counts per turn.

Only frames taken within a few seconds of the wheels turning are used: a robot being carried
or set down sees things no calibration explains. Needs numpy and scipy.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import replace
import glob
import math
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from rrv2.link.capture import load  # noqa: E402
from rrv2.sensing.cloud import DROP, clouds_from_packet  # noqa: E402
from rrv2.sensing.odometry import count_delta, wrap, yaw_from_quat  # noqa: E402
from rrv2.sensing.pointcloud import MIN_MM, WEIGHTS, capture_ms, zone_rays  # noqa: E402
from rrv2.robots.profiles import profile_for  # noqa: E402
from rrv2.link.fleet import IMU, STATE, TOF  # noqa: E402
from rrv2.sensing.mapper import IMU_FRESH_MS  # noqa: E402

FLOOR_DOWN_DEG = 12.0       # zones looking down more than this are floor zones
BEHIND = 1.3                # a floor reading: the zones above it see nothing nearer than this many times as far
MIN_FRAMES = 30
STRAIGHT_DEG = 3.0          # a straight run: the heading stays within this...
STRAIGHT_M = 0.06           # ...over at least this much travel
AHEAD_MM = (80, 600)        # ranges used for the distance check
DRIVING_MS = 3000           # a frame counts if the wheels turned within this long of it


def depths(frame) -> np.ndarray:
    """Nearest usable depth per zone in mm; nan where there is none."""
    out = np.full(len(frame["dist"]), np.nan)
    for zone, (d, s) in enumerate(zip(frame["dist"], frame["status"])):
        d, s = (d, s) if isinstance(d, (list, tuple)) else ([d], [s])
        usable = [v for v, code in zip(d, s) if code in WEIGHTS and v >= MIN_MM]
        if usable:
            out[zone] = min(usable)
    return out


def fit_mount(mount, zones, depth_m):
    """Pitch and roll (degrees) that put these zones' points nearest z = 0, and the rms height left (m)."""
    def heights(pitch, roll):
        rays = zone_rays(replace(mount, pitch_deg=float(pitch), roll_deg=float(roll)), 8)
        return np.array([mount.z_m + d * rays[z][0][2] for z, d in zip(zones, depth_m)])
    p = np.array([mount.pitch_deg, mount.roll_deg])
    for _ in range(8):      # Gauss-Newton with numeric slopes
        r = heights(*p)
        J = np.stack([(heights(p[0] + 0.1, p[1]) - r) / 0.1, (heights(p[0], p[1] + 0.1) - r) / 0.1], axis=1)
        p = p - np.linalg.lstsq(J, r, rcond=None)[0]
    return p[0], p[1], float(np.sqrt(np.mean(heights(*p) ** 2)))


def odometry_steps(profile, records):
    """Per encoder report: (uptime ms, turn by the encoders, turn by the IMU or nan, signed distance)."""
    p, steps = profile, []
    metres = math.pi * p.wheel_diameter_m
    counts = yaw = yaw_ms = last_yaw = None
    for r in records:
        if r["kind"] == IMU:
            yaw, yaw_ms = yaw_from_quat(*r["data"]["quat"]), r["uptime_ms"]
        elif r["kind"] == STATE:
            now = (r["data"]["encoder_left"], r["data"]["encoder_right"])
            fresh = yaw if yaw_ms is not None and r["uptime_ms"] - yaw_ms < IMU_FRESH_MS else None
            if counts is not None:
                dl = count_delta(now[0], counts[0]) * p.encoder_sign_left * metres / p.counts_per_rev_left
                dr = count_delta(now[1], counts[1]) * p.encoder_sign_right * metres / p.counts_per_rev_right
                turn = p.imu_yaw_sign * wrap(fresh - last_yaw) if fresh is not None and last_yaw is not None else math.nan
                steps.append((r["uptime_ms"], (dr - dl) / p.track_width_m, turn, (dl + dr) / 2))
            counts, last_yaw = now, fresh
    return np.array(steps).reshape(-1, 4)


def driving(steps, ms) -> np.ndarray:
    """Which of the times `ms` lie within DRIVING_MS of the wheels turning."""
    moving = steps[steps[:, 3] != 0, 0]
    if not len(moving):
        return np.zeros(len(ms), bool)
    i = np.clip(np.searchsorted(moving, ms), 1, len(moving) - 1)
    return np.minimum(abs(moving[i] - ms), abs(moving[i - 1] - ms)) <= DRIVING_MS


def straight_runs(profile, frames, steps):
    """[(range shrunk per metre of odometry, metres)] for each nearly straight run toward something in range."""
    ahead = min(profile.tof_mounts, key=lambda i: abs(profile.tof_mounts[i].yaw_deg))
    centre = [z for z, (v, _) in enumerate(zone_rays(profile.tof_mounts[ahead], 8))
              if abs(math.degrees(math.atan2(v[1], v[0]))) < 4 and abs(math.degrees(math.asin(v[2] / math.hypot(*v)))) < 8]
    seen = []
    for f in frames.get(ahead, []):
        d = depths(f)[centre]
        if np.isfinite(d).sum() >= 2 and AHEAD_MM[0] < np.nanmedian(d) < AHEAD_MM[1]:
            seen.append((capture_ms(f), np.nanmedian(d) / 1000))
    runs = []
    if seen and len(steps):
        seen = np.array(seen)
        turn = np.where(np.isnan(steps[:, 2]), 0.0, steps[:, 2])
        s = np.interp(seen[:, 0], steps[:, 0], np.cumsum(steps[:, 3]))
        h = np.interp(seen[:, 0], steps[:, 0], np.cumsum(turn))
        i = 0
        while i < len(seen):
            j = i
            while (j + 1 < len(seen) and abs(h[j + 1] - h[i]) < math.radians(STRAIGHT_DEG) and s[j + 1] >= s[j] - 1e-4
                   and abs(seen[j + 1, 1] - seen[j, 1]) < 0.03):
                j += 1
            if s[j] - s[i] >= STRAIGHT_M and j - i >= 8:
                k = slice(i, j + 1)     # range = c - slope x distance + g x heading: the last term soaks up the curve
                fit = np.linalg.lstsq(np.stack([np.ones(j + 1 - i), s[k] - s[i], h[k] - h[i]], axis=1), seen[k, 1], rcond=None)[0]
                runs.append((-fit[1], s[j] - s[i]))
            i = j + 1
    return runs


def check(robot_id: str, captures) -> None:
    """`captures`: one list of this robot's packets per capture file."""
    profile = profile_for(robot_id)
    frames, steps, runs = defaultdict(list), [], []
    for records in captures:
        s = odometry_steps(profile, records)
        tof = [r["data"] for r in records if r["kind"] == TOF and len(r["data"]["dist"]) == 64]
        mine = defaultdict(list)
        for f, used in zip(tof, driving(s, np.array([f["esp_millis"] for f in tof], float))):
            if used:
                mine[f["sensor"]].append(f)
        runs += straight_runs(profile, mine, s)
        steps.append(s)
        for sensor, f in mine.items():
            frames[sensor] += f
    steps = np.vstack(steps)
    print(f"\n{profile.name} ({robot_id}), calibration {profile.version}")

    print("  ToF mounts (where each sensor puts the floor):")
    for sensor, mount in sorted(profile.tof_mounts.items()):
        rays = zone_rays(mount, 8)
        down = np.array([-math.degrees(math.asin(v[2] / math.hypot(*v))) for v, _ in rays])
        floor, level = down > FLOOR_DOWN_DEG, down < FLOOR_DOWN_DEG / 2
        label = "ABC"[sensor] if sensor < 3 else sensor
        if not frames.get(sensor) or not floor.any():
            print(f"    {label}: no frames or no floor zones")
            continue
        data = np.array([depths(f) for f in frames[sensor]])
        drops = np.mean([bool((c.kind == DROP).any()) for f in frames[sensor] for c in clouds_from_packet(profile, TOF, f)])
        side = np.array([math.degrees(math.atan2(v[1], v[0])) for v, _ in rays])
        zones, depth_m = [], []
        for z in np.nonzero(floor)[0]:
            above = level & (abs(side - side[z]) < 3)
            nearest = np.nanmin(np.where(np.isfinite(data[:, above]), data[:, above], np.inf), axis=1)
            seen = data[nearest > BEHIND * data[:, z] + 30, z]
            if len(seen) >= MIN_FRAMES:
                zones.append(z)
                depth_m.append(np.median(seen) / 1000)
        if len(zones) < 4:
            print(f"    {label}: too little floor seen; drive it across a clear floor ({100 * drops:.0f}% of frames read a drop)")
            continue
        z_now = np.array([mount.z_m + d * rays[z][0][2] for z, d in zip(zones, depth_m)])
        pitch, roll, rms = fit_mount(mount, zones, depth_m)
        print(f"    {label}: floor at z = {1000 * np.median(z_now):+.0f} mm (worst {1000 * z_now[np.argmax(abs(z_now))]:+.0f}) over "
              f"{len(zones)} zones; pitch {mount.pitch_deg:+.1f} roll {mount.roll_deg:+.1f} in the profile, {pitch:+.1f} and "
              f"{roll:+.1f} would leave {1000 * rms:.0f} mm rms; {100 * drops:.0f}% of frames read a drop")

    used = ~np.isnan(steps[:, 2]) & ((steps[:, 1] != 0) | (steps[:, 3] != 0)) & (abs(steps[:, 2]) < 0.2)
    enc, imu, dist = steps[used, 1], steps[used, 2], steps[used, 3]
    if abs(imu).sum() > math.radians(90):
        (a, k), *_ = np.linalg.lstsq(np.stack([enc, dist], axis=1), imu, rcond=None)
        hard = abs(enc) > 0.01          # steps that are mostly turn
        agree = np.mean(np.sign(enc[hard]) == np.sign(imu[hard])) if hard.any() else 1.0
        print(f"  Turning: {math.degrees(abs(imu).sum()):.0f} deg by the IMU over {abs(dist).sum():.2f} m; track "
              f"{1000 * profile.track_width_m:.1f} mm in the profile, {1000 * profile.track_width_m / a:.1f} would make the encoders "
              f"agree; on its own the robot curves {abs(math.degrees(k)):.1f} deg per metre to the {'left' if k > 0 else 'right'} "
              f"on this floor; turns in the same direction {100 * agree:.0f}% of the time"
              + ("" if agree > 0.8 else "  <-- check imu_yaw_sign and the encoder signs"))
    elif abs(dist).sum() > 0.5:        # a straight drive: too little turning for the track, enough travel for the curve
        k = (imu - enc).sum() / dist.sum()
        print(f"  Turning: under 90 degrees turned, so the track is not checked; over {abs(dist).sum():.2f} m the robot curved "
              f"{abs(math.degrees(k)):.1f} deg per metre to the {'left' if k > 0 else 'right'} beyond what the encoders counted")
    else:
        print("  Turning: under 90 degrees turned, not checked")

    if runs:
        slopes, metres = np.array(runs).T
        order = np.argsort(slopes)
        middle = slopes[order][np.searchsorted(np.cumsum(metres[order]), metres.sum() / 2)]
        print(f"  Distance: the range ahead shrank {middle:.2f} m per metre of odometry (median of {len(runs)} straight runs, "
              f"{metres.sum():.2f} m, from {slopes.min():.2f} to {slopes.max():.2f}); 1.00 is right, more means the wheels "
              "are larger or the counts per turn fewer than the profile says")
    else:
        print("  Distance: no straight run toward something in range, not checked")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("captures", nargs="+", help="capture files (.jsonl or .jsonl.gz); wildcards are fine")
    ap.add_argument("--robot", help="chip id; default: every robot in the captures")
    a = ap.parse_args()
    paths = [Path(p) for pattern in a.captures for p in (sorted(glob.glob(pattern)) or [pattern])]
    by_robot = defaultdict(list)
    for path in paths:
        mine = defaultdict(list)
        for r in load(path):
            if r.get("event") == "rx" and r["kind"] in (STATE, TOF, IMU) and a.robot in (None, r["robot_id"]):
                mine[r["robot_id"]].append(r)
        for robot_id, records in mine.items():
            by_robot[robot_id].append(records)
    if not by_robot:
        raise SystemExit("no robot packets in these captures")
    print(f"{len(paths)} capture(s)")
    for robot_id, captures in sorted(by_robot.items()):
        check(robot_id, captures)


if __name__ == "__main__":
    main()
