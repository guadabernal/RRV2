"""Headless maze exploration for one robot with a live status line.

    RRV2_FLEET_TOKEN=... python host/bench/explore.py --robot ccac39d9b4dc --seconds 120

Ctrl-C stops the robot and closes the capture. Every ToF frame, command and pose
is recorded under the capture directory.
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
from fleet_explore import ExploreConfig  # noqa: E402
from fleet_server import ROOT, FleetServer, load_profiles  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--robot", required=True)
ap.add_argument("--seconds", type=float, default=120)
ap.add_argument("--cruise", type=float, default=0.10, help="forward speed, m/s")
ap.add_argument("--stop-mm", type=int, default=70, help="front range that triggers a back-up and turn")
ap.add_argument("--side-stop-mm", type=int, default=50)
ap.add_argument("--clear-mm", type=int, default=200)
ap.add_argument("--backup-m", type=float, default=0.10)
ap.add_argument("--sensors", help="sensor indices centre,left,right (0=A 1=B 2=C, -1 = none); default: the profile's tof_center/left/right")
ap.add_argument("--no-cliff", action="store_true", help="switch off edge-of-ground detection (on by default)")
ap.add_argument("--cliff-margin-mm", type=int, default=100)
ap.add_argument("--seed", type=int)
ap.add_argument("--bind", default="192.168.8.2")
ap.add_argument("--port", type=int, default=7447)
ap.add_argument("--config", type=Path, default=ROOT / "configs" / "fleet.local.json")
ap.add_argument("--capture-dir", type=Path, default=ROOT / "data")
ap.add_argument("--wait", type=float, default=40)
ap.add_argument("--token", default=os.getenv("RRV2_FLEET_TOKEN", ""))
ap.add_argument("--web", type=int, help="also serve the live map page on this HTTP port")
ap.add_argument("--map-every", type=float, default=5.0, help="write the live map PNG this often, seconds (0 = only at the end)")
a = ap.parse_args()


async def main():
    profiles = load_profiles(a.config)
    prof = profiles.get(a.robot.lower())
    if a.sensors:
        centre, left, right = (int(x) for x in a.sensors.split(","))
    elif prof is not None:
        centre, left, right = prof.tof_center, prof.tof_left, prof.tof_right
    else:
        centre, left, right = 1, 0, 2
    cfg = ExploreConfig(sensor_center=centre, sensor_left=left, sensor_right=right, cruise_mps=a.cruise,
                        stop_mm=a.stop_mm, side_stop_mm=a.side_stop_mm, clear_mm=a.clear_mm, backup_m=a.backup_m, seed=a.seed,
                        cliff_detect=not a.no_cliff, cliff_margin_mm=a.cliff_margin_mm)
    server = FleetServer(a.token, profiles, a.capture_dir)
    await server.start(a.bind, a.port)
    web = None
    if a.web:
        from fleet_web import WebServer
        web = WebServer(server, a.bind, a.web)
        await web.start()
        print("live map page:", web.address)
    key = a.robot.lower()
    map_path = a.capture_dir / "maps" / (server.recorder.path.stem + "_live.png")

    def write_map(s_):
        if s_.map and s_.map.rays:
            map_path.parent.mkdir(parents=True, exist_ok=True)
            map_path.write_bytes(s_.map.render_png())
    t0 = time.monotonic()
    print("waiting for the robot and fresh frames from its three sensors...")
    while True:
        s = server.sessions.get(key)
        if s and s.ready and s.state and s.speed_mode and all(i in s.tofs for i in (centre, left, right) if i >= 0):
            break
        if time.monotonic() - t0 > a.wait:
            print("robot not ready:", [(k, v.status, sorted(v.tofs)) for k, v in server.sessions.items()])
            await server.close()
            return 1
        await asyncio.sleep(.1)
    await asyncio.sleep(.5)
    print(f"robot {key} fw={s.firmware} imu={'online' if s.capabilities & 8 else 'OFFLINE (encoder heading)'} "
          f"sensors centre/left/right = {centre}/{left}/{right}")
    await server.explore([key], cfg)
    started = time.monotonic()
    frames = {i: 0 for i in range(3)}
    last_print = 0.0
    last_map = time.monotonic()
    try:
        while time.monotonic() - started < a.seconds:
            await asyncio.sleep(.1)
            current = server.sessions.get(key)
            if current is not None and current is not s:
                print("  (robot reconnected; exploration ended)")
                break
            if s.explorer is None:
                break
            if a.map_every and time.monotonic() - last_map >= a.map_every:
                last_map = time.monotonic()
                write_map(s)
            if time.monotonic() - last_print >= .5:
                last_print = time.monotonic()
                ex = s.explorer
                r = {k: " ---" if v is None else f"{v:4d}" for k, v in ex.ranges.items()}
                p = s.odom.pose
                c = ex.cliff.verdict() if ex.cliff else None
                cl = ("  cliff " + ("L" if c["left"] else "-") + ("F" if c["front"] else "-") + ("R" if c["right"] else "-") + ("" if c["floor_ok"] else " NOFLOOR")) if c and c["active"] else ("  cliff:learning" if c and c["learning"] else "")
                print(f"  +{last_print - started:5.1f}s {ex.state:8s} mm L{r['left']} FL{r['front_left']} F{r['front']} FR{r['front_right']} R{r['right']}{cl}  x={p.x_m:+.2f} y={p.y_m:+.2f} "
                      f"heading={math.degrees(p.heading_rad):+6.1f}  turns={ex.turns} backups={ex.backups}  {s.last_command}")
    except (KeyboardInterrupt, asyncio.CancelledError):
        print("interrupted")
    await server.stop([key])
    await asyncio.sleep(.3)
    path = list(s.trajectory)
    travelled = sum(math.hypot(b[0] - a_[0], b[1] - a_[1]) for a_, b in zip(path, path[1:]))
    print(f"result: {s.status}; explored {time.monotonic() - started:.0f} s, about {travelled:.2f} m along the odometry path")
    for line in list(server.events)[-6:]:
        print("  event:", line)
    print("capture:", server.recorder.path)
    write_map(s)
    if s.map:
        m = s.map.snapshot()
        print(f"map: {m['frames']} frames, {m['rays']} rays, {m['matches']} scan-match corrections -> {map_path}")
    if web:
        await web.close()
    await server.close()
    return 0


sys.exit(asyncio.run(main()))
