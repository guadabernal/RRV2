"""Find a robot's IMU yaw sign from its wheels, without touching the robot.

    RRV2_FLEET_TOKEN=... python host/bench/yaw_sign.py --robot ccac39d9b4dc --write

Wakes the sensors, checks the IMU sits flat (gravity on its Z axis), then drives
the RIGHT wheel alone forward for a moment, which turns the chassis LEFT, and
drives it back so the robot ends where it started. The encoder heading (its
signs are calibrated) says which way the chassis turned; the IMU yaw's sign
relative to that is the profile's imu_yaw_sign. --write stores it.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fleet_protocol as wire  # noqa: E402
from fleet_navigation import counts_per_second  # noqa: E402
from fleet_server import ROOT, FleetServer, load_profiles  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--robot", required=True)
ap.add_argument("--speed", type=float, default=0.08, help="right wheel speed, m/s")
ap.add_argument("--seconds", type=float, default=1.0, help="each half of the there-and-back arc")
ap.add_argument("--write", action="store_true", help="store imu_yaw_sign in the profile file")
ap.add_argument("--bind", default="192.168.8.2")
ap.add_argument("--port", type=int, default=7447)
ap.add_argument("--config", type=Path, default=ROOT / "configs" / "fleet.local.json")
ap.add_argument("--capture-dir", type=Path, default=ROOT / "data")
ap.add_argument("--wait", type=float, default=40)
ap.add_argument("--token", default=os.getenv("RRV2_FLEET_TOKEN", ""))
a = ap.parse_args()


def wrap(x):
    return math.atan2(math.sin(x), math.cos(x))


async def drive(server, s, left_mps, right_mps, seconds):
    l, r = counts_per_second(s.profile, left_mps, right_mps)
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        if not s.pending:
            await server._send(s, wire.DRIVE_SPEED, l, r, purpose="yaw sign")
        await asyncio.sleep(.1)
    await server._send(s, wire.STOP, purpose="yaw sign")


async def main():
    server = FleetServer(a.token, load_profiles(a.config), a.capture_dir)
    await server.start(a.bind, a.port)
    key = a.robot.lower()
    t0 = time.monotonic()
    while True:
        s = server.sessions.get(key)
        if s and s.ready and s.state and s.speed_mode:
            break
        if time.monotonic() - t0 > a.wait:
            print("robot not ready (needs a calibrated profile with speed control)"); await server.close(); return 1
        await asyncio.sleep(.1)
    await server.sensors([key], True)
    t0 = time.monotonic()
    while s.imu is None or time.monotonic() - s.last_imu_at > .3:
        if time.monotonic() - t0 > 6:
            print("no IMU stream from this robot"); await server.sensors([key], False); await server.close(); return 1
        await asyncio.sleep(.1)
    await asyncio.sleep(1.0)
    ax, ay, az = s.imu["accel_ms2"]
    flat = abs(az) > 8.5
    print(f"IMU gravity on its axes: x {ax:+.1f} y {ay:+.1f} z {az:+.1f} m/s2 -> {'flat' if flat else 'NOT flat (tilted %.0f deg)' % math.degrees(math.acos(max(-1, min(1, abs(az) / 9.81))))}")
    if not flat:
        print("mount the module flat (label up or down) before trusting its yaw"); await server.sensors([key], False); await server.close(); return 2
    yaw0, enc0 = s.imu_yaw, s.odom.enc_heading_rad
    print(f"driving the right wheel forward {a.seconds:.1f} s (chassis turns left), then back...")
    await drive(server, s, 0.0, a.speed, a.seconds)
    await asyncio.sleep(.6)
    d_imu, d_enc = wrap(s.imu_yaw - yaw0), wrap(s.odom.enc_heading_rad - enc0)
    await drive(server, s, 0.0, -a.speed, a.seconds)
    await asyncio.sleep(.6)
    back_imu, back_enc = wrap(s.imu_yaw - yaw0), wrap(s.odom.enc_heading_rad - enc0)
    print(f"first half: encoders say {math.degrees(d_enc):+.1f} deg, IMU yaw moved {math.degrees(d_imu):+.1f} deg")
    print(f"after the return: encoders {math.degrees(back_enc):+.1f} deg, IMU {math.degrees(back_imu):+.1f} deg from the start")
    result = 0
    if abs(math.degrees(d_enc)) < 5 or abs(math.degrees(d_imu)) < 5:
        print("too little rotation to judge; check the wheels turned"); result = 3
    else:
        sign = 1 if (d_imu > 0) == (d_enc > 0) else -1
        agree = abs(abs(d_imu) - abs(d_enc)) / abs(d_enc)
        print(f"imu_yaw_sign = {sign:+d}  (magnitudes agree within {100 * agree:.0f} %; the encoder heading uses the profile's track width)")
        if a.write:
            cfg = json.loads(a.config.read_text())
            cfg["robots"][key]["imu_yaw_sign"] = sign
            cfg["robots"][key]["imu_heading"] = True
            a.config.write_text(json.dumps(cfg, indent=2) + "\n")
            print(f"written to {a.config}")
    await server.sensors([key], False)
    await server.close()
    return result


sys.exit(asyncio.run(main()))
