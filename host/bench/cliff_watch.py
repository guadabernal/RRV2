"""Watch the edge-of-ground detector live on one robot without driving it.

    RRV2_FLEET_TOKEN=... python host/bench/cliff_watch.py --robot 70b48b0af6e8 --sensors 1,0,-1 --seconds 60

Wakes the robot's sensors, learns the floor ranges for a second (keep the robot
still), then prints each sensor's floor-row status twice a second. Slide the
robot towards a table edge by hand, or lift its front: the flagged sectors and
the 'cliff' events show what the explorer would react to.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fleet_explore import CliffDetector, ExploreConfig, floor_zones_mm  # noqa: E402
from fleet_server import ROOT, FleetServer, load_profiles  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--robot", required=True)
ap.add_argument("--seconds", type=float, default=60)
ap.add_argument("--sensors", help="sensor indices centre,left,right (0=A 1=B 2=C, -1 = none); default: the profile's tof_center/left/right")
ap.add_argument("--margin-mm", type=int, default=100)
ap.add_argument("--rows", type=int, default=1, help="bottom floor positions used (1 = nearest only)")
ap.add_argument("--bind", default="192.168.8.2")
ap.add_argument("--port", type=int, default=7447)
ap.add_argument("--config", type=Path, default=ROOT / "configs" / "fleet.local.json")
ap.add_argument("--capture-dir", type=Path, default=ROOT / "data")
ap.add_argument("--wait", type=float, default=40)
ap.add_argument("--token", default=os.getenv("RRV2_FLEET_TOKEN", ""))
a = ap.parse_args()


def describe(frame, cfg, det, role):
    """Per sector: median floor range now / learned, and how many zones lost the floor."""
    parts = []
    zones = floor_zones_mm(frame, cfg, cfg.cliff_rows) if frame else {}
    for sector, name in ((0, "L"), (1, "M"), (2, "R")):
        cells = zones.get(sector, [])
        now = sorted(d for _, d in cells if d is not None)
        base = sorted(det.baseline[role].get(z) for z, _ in cells if det.baseline[role].get(z) is not None)
        lost = sum(1 for z, d in cells if det.baseline[role].get(z) is not None and (d is None or d > det.baseline[role][z] + cfg.cliff_margin_mm))
        med = lambda v: f"{v[len(v) // 2]:3.0f}" if v else "---"
        flag = "!" if det.flags[role][sector] else " "
        parts.append(f"{name}{flag}{med(now)}/{med(base)}({lost})")
    return " ".join(parts)


async def main():
    profiles = load_profiles(a.config)
    prof = profiles.get(a.robot.lower())
    if a.sensors:
        centre, left, right = (int(x) for x in a.sensors.split(","))
    elif prof is not None:
        centre, left, right = prof.tof_center, prof.tof_left, prof.tof_right
    else:
        centre, left, right = 1, 0, 2
    cfg = ExploreConfig(sensor_center=centre, sensor_left=left, sensor_right=right, cliff_margin_mm=a.margin_mm, cliff_rows=a.rows)
    server = FleetServer(a.token, profiles, a.capture_dir)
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
    await server.sensors([key], True)
    need = [i for i in (centre, left, right) if i >= 0]
    t0 = time.monotonic()
    while not all(i in s.tofs for i in need):
        if time.monotonic() - t0 > 10:
            print(f"no frames from every sensor in 10 s (have {sorted(s.tofs)}, need {need})"); await server.sensors([key], False); await server.close(); return 1
        await asyncio.sleep(.1)
    det = CliffDetector(cfg)
    print(f"robot {key}: learning the floor for {cfg.cliff_learn_s:.1f} s, keep it still...")
    print("columns per sensor: sector L/M/R  now/learned mm (zones lost)   '!' = flagged")
    started = time.monotonic(); last = 0.0
    while time.monotonic() - started < a.seconds:
        await asyncio.sleep(.05)
        cur = server.sessions.get(key)
        if cur is not None and cur is not s:
            s = cur; await server.sensors([key], True)
        frames = dict(left=s.tofs.get(left) if left >= 0 else None, center=s.tofs.get(centre), right=s.tofs.get(right) if right >= 0 else None)
        v = det.update(frames, time.monotonic())
        while det.log:
            print("  >>", det.log.pop(0))
        if time.monotonic() - last >= .5:
            last = time.monotonic()
            if v["learning"]:
                print(f"  +{last - started:4.1f}s learning")
                continue
            status = "".join((("L" if v["left"] else "-"), ("F" if v["front"] else "-"), ("R" if v["right"] else "-")))
            cols = " | ".join(f"{role}: {describe(frames[role], cfg, det, role)}" for role in ("left", "center", "right") if det.usable[role])
            print(f"  +{last - started:4.1f}s cliff {status} floor_ok={'yes' if v['floor_ok'] else 'NO '}  {cols}")
    print(f"done: {det.events} cliff events")
    await server.sensors([key], False)
    await server.close()
    return 0


sys.exit(asyncio.run(main()))
