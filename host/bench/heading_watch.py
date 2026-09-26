"""Watch one robot's headings while it is moved by hand: IMU yaw, the fused odometry
heading and the encoder-only heading, side by side. Use it to check `imu_yaw_sign`:
turn the robot left and all three must increase together.

    RRV2_FLEET_TOKEN=... python host/bench/heading_watch.py --robot ccac39d9b4dc --seconds 40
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
ap.add_argument("--robot", required=True)
ap.add_argument("--seconds", type=float, default=40)
ap.add_argument("--bind", default="192.168.8.2")
ap.add_argument("--port", type=int, default=7447)
ap.add_argument("--config", type=Path, default=ROOT / "configs" / "fleet.local.json")
ap.add_argument("--capture-dir", type=Path, default=ROOT / "data")
ap.add_argument("--wait", type=float, default=40)
ap.add_argument("--token", default=os.getenv("RRV2_FLEET_TOKEN", ""))
a = ap.parse_args()


async def main():
    server = FleetServer(a.token, load_profiles(a.config), a.capture_dir)
    await server.start(a.bind, a.port)
    key = a.robot.lower()
    t0 = time.monotonic()
    while True:
        s = server.sessions.get(key)
        if s and s.ready and s.state:
            break
        if time.monotonic() - t0 > a.wait:
            print("robot not ready"); await server.close(); return 1
        await asyncio.sleep(.1)
    await asyncio.sleep(.5)
    await server.sensors([key], True)          # wake the sensors: the IMU is at its keep-alive rate while idle
    await asyncio.sleep(1.0)
    print(f"robot {key} fw={s.firmware} imu={'online' if s.capabilities & 8 else 'OFFLINE'} "
          f"imu_heading={s.profile.imu_heading} imu_yaw_sign={s.profile.imu_yaw_sign}")
    print("   t   imu yaw   fused heading   encoder heading   encoders L/R   imu pkts   (imu roll / pitch)")
    yaw0 = None
    started = time.monotonic()
    while time.monotonic() - started < a.seconds:
        await asyncio.sleep(.5)
        current = server.sessions.get(key)
        if current is not None and current is not s:   # the robot reconnected: follow the new session
            s = current
            yaw0 = None
            print(f"  (reconnected; session {s.session_id}, imu={'online' if s.capabilities & 8 else 'OFFLINE'})")
        yaw = s.imu_yaw
        if yaw is not None and yaw0 is None:
            yaw0 = yaw
        rel = math.degrees((yaw - yaw0 + math.pi) % (2 * math.pi) - math.pi) if yaw is not None else float("nan")
        rp = ""
        if s.imu:
            i, j, k, w = s.imu["quat"]
            roll = math.degrees(math.atan2(2 * (w * i + j * k), 1 - 2 * (i * i + j * j)))
            pitch = math.degrees(math.asin(max(-1, min(1, 2 * (w * j - k * i)))))
            rp = f"   ({roll:+6.1f} / {pitch:+6.1f})"
        print(f"{time.monotonic() - started:5.1f}  {rel:+7.1f}   {math.degrees(s.odom.pose.heading_rad):+7.1f}         "
              f"{math.degrees(s.odom.enc_heading_rad):+7.1f}         {s.state['encoder_left']:+7d}/{s.state['encoder_right']:+7d}   {s.imu_count}{rp}")
    print(f"heading steps: imu {s.odom.imu_steps} / encoders {s.odom.encoder_steps}")
    await server.sensors([key], False)
    await server.close()
    return 0


sys.exit(asyncio.run(main()))
