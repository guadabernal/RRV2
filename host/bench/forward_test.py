"""Closed-loop straight-line test: one robot drives a set distance forward through
the fleet server's waypoint controller (profile signs, per-wheel counts, wheel-speed
commands, odometry and heading correction), then reports pose and encoder deltas.

    RRV2_FLEET_TOKEN=... python host/bench/forward_test.py --robot ccac39d9b4dc --distance 0.5
"""
from __future__ import annotations

import argparse
import asyncio
import math
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fleet_server import ROOT, FleetServer, load_profiles  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--robot", required=True, help="chip id (hex) to drive")
ap.add_argument("--distance", type=float, default=0.5, help="metres along the current heading")
ap.add_argument("--bind", default="192.168.8.2")
ap.add_argument("--port", type=int, default=7447)
ap.add_argument("--config", type=Path, default=ROOT / "configs" / "fleet.local.json")
ap.add_argument("--capture-dir", type=Path, default=ROOT / "data")
ap.add_argument("--wait", type=float, default=40, help="seconds to wait for the robot")
ap.add_argument("--token", default=os.getenv("RRV2_FLEET_TOKEN", ""))
ap.add_argument("--no-imu", action="store_true", help="steer on the encoder heading only for this run")
a = ap.parse_args()


async def main():
    profiles = load_profiles(a.config)
    if a.no_imu:
        from dataclasses import replace
        profiles = {k: replace(v, imu_heading=False) for k, v in profiles.items()}
    server = FleetServer(a.token, profiles, a.capture_dir)
    await server.start(a.bind, a.port)
    key = a.robot.lower()
    t0 = time.monotonic()
    print("waiting for the robot...")
    while True:
        s = server.sessions.get(key)
        if s and s.ready and s.state and (s.speed_mode or not s.profile.speed_control):
            break
        if time.monotonic() - t0 > a.wait:
            print("robot not ready:", [(k, v.status) for k, v in server.sessions.items()])
            await server.close()
            return 1
        await asyncio.sleep(.1)
    await asyncio.sleep(.3)   # a few state packets so odometry has a baseline
    imu_on = bool(s.capabilities & 8)
    print(f"robot {key} fw={s.firmware} profile={s.profile.name!r} calibrated={s.profile.calibrated} "
          f"speed_mode={s.speed_mode} swap_sides={s.profile.swap_sides} imu={'online' if imu_on else 'OFFLINE'} "
          f"imu_heading={'on' if s.profile.imu_heading and imu_on else 'off (encoders)'}")
    e0 = (s.state["encoder_left"], s.state["encoder_right"])
    x0, y0, h0, he0 = s.odom.pose.x_m, s.odom.pose.y_m, s.odom.pose.heading_rad, s.odom.enc_heading_rad
    started = time.monotonic()
    while True:   # a fresh session can drop and reconnect in its first second: follow it and retry briefly
        s = server.sessions.get(key) or s
        try:
            await server.forward([key], a.distance)
            break
        except ValueError as exc:
            if time.monotonic() - started > 6 or "telemetry" not in str(exc):
                raise
            await asyncio.sleep(.2)
    started = time.monotonic()
    e0 = (s.state["encoder_left"], s.state["encoder_right"])
    x0, y0, h0, he0 = s.odom.pose.x_m, s.odom.pose.y_m, s.odom.pose.heading_rad, s.odom.enc_heading_rad
    last = 0.0
    while s.goal and s.goal.status in ("moving", "stopping"):
        await asyncio.sleep(.05)
        if time.monotonic() - last >= .5:
            last = time.monotonic()
            p = s.odom.pose
            print(f"  +{last - started:4.1f}s x={p.x_m - x0:+.3f} y={p.y_m - y0:+.3f} heading={math.degrees(p.heading_rad - h0):+5.1f}deg "
                  f"(encoders {math.degrees(s.odom.enc_heading_rad - he0):+5.1f}) error={s.goal.error(p):.3f} "
                  f"pwm={s.state['pwm_left']}/{s.state['pwm_right']} {s.last_command}")
        if time.monotonic() - started > s.profile.waypoint_timeout_s + 5:
            break
    await asyncio.sleep(.3)
    p = s.odom.pose
    e1 = (s.state["encoder_left"], s.state["encoder_right"])
    print(f"result: {s.goal.status} {s.goal.reason!r} after {time.monotonic() - started:.1f}s | odometry x={p.x_m - x0:+.3f} y={p.y_m - y0:+.3f} m "
          f"heading={math.degrees(p.heading_rad - h0):+.1f}deg (encoders {math.degrees(s.odom.enc_heading_rad - he0):+.1f}) | "
          f"heading steps imu {s.odom.imu_steps} / encoders {s.odom.encoder_steps} | encoders dL={e1[0] - e0[0]:+d} dR={e1[1] - e0[1]:+d} | "
          f"final pwm {s.state['pwm_left']}/{s.state['pwm_right']}")
    for line in list(server.events)[-8:]:
        print("  event:", line)
    print("capture:", server.recorder.path)
    await server.close()
    return 0 if s.goal.status == "reached" else 2


sys.exit(asyncio.run(main()))
