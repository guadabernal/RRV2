"""Print one sensor's 8x8 range grid live, to find the grid's orientation on the robot.

    RRV2_FLEET_TOKEN=... python host/bench/tof_grid.py --robot ccac39d9b4dc --sensor 1 --seconds 30

Each printed grid is zone index = row*8 + col, top row = zones 0-7. Hold an object
over part of the sensor's view and see which zones drop.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fleet_server import ROOT, FleetServer, load_profiles  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--robot", required=True)
ap.add_argument("--sensor", type=int, default=1, help="0=A 1=B 2=C")
ap.add_argument("--seconds", type=float, default=30)
ap.add_argument("--every", type=float, default=1.0)
ap.add_argument("--bind", default="192.168.8.2")
ap.add_argument("--port", type=int, default=7447)
ap.add_argument("--config", type=Path, default=ROOT / "configs" / "fleet.local.json")
ap.add_argument("--capture-dir", type=Path, default=ROOT / "data")
ap.add_argument("--token", default=os.getenv("RRV2_FLEET_TOKEN", ""))
a = ap.parse_args()


async def main():
    server = FleetServer(a.token, load_profiles(a.config), a.capture_dir)
    await server.start(a.bind, a.port)
    key = a.robot.lower()
    t0 = time.monotonic()
    while not (server.sessions.get(key) and a.sensor in server.sessions[key].tofs):
        if time.monotonic() - t0 > 40:
            print("no frames from that sensor"); await server.close(); return 1
        await asyncio.sleep(.1)
    started = time.monotonic()
    while time.monotonic() - started < a.seconds:
        await asyncio.sleep(a.every)
        s = server.sessions.get(key)
        f = s.tofs.get(a.sensor) if s else None
        if not f:
            print("  (no frame)"); continue
        print(f"t+{time.monotonic() - started:4.1f}s sensor {'ABC'[a.sensor]}  (rows = zones 0-7, 8-15, ...; '----' = no target)")
        for row in range(8):
            cells = []
            for col in range(8):
                z = row * 8 + col
                d, st = f["dist"][z][0], f["status"][z][0]
                cells.append(f"{d:4d}" if st in (5, 9) and d > 0 else "----")
            print("   " + " ".join(cells))
    await server.close()
    return 0


sys.exit(asyncio.run(main()))
