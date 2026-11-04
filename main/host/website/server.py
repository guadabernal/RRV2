"""Fleet website: every robot's live map, the merged map, the camera, and Start / Stop.

    python main/host/website/server.py          then open http://127.0.0.1:8080
    python main/host/website/server.py --sim 2  with pretend robots

Needs numpy. Start runs main/autonomy on that robot, which only calibrated robots may
do. It takes the robot port, so it cannot run alongside test/run.py.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1])]
import api  # noqa: E402
from autonomy.pilot import Pilot  # noqa: E402
from fleet import PORT, ROOT, Fleet  # noqa: E402
from merged_maps.merge import merge  # noqa: E402
from analysis.replay import Mapper  # noqa: E402

CAMERA_STREAM = "http://{address}:81/stream"     # served by the robot itself; see main/src/camera_stream.cpp


class Site:
    """The live maps and pilots behind the page."""

    def __init__(self):
        self.fleet = None
        self.mappers, self.pilots = {}, {}
        self.lock = threading.Lock()

    def on_packet(self, robot, kind, data, uptime_ms):
        with self.lock:
            if robot.id not in self.mappers:
                self.mappers[robot.id] = Mapper(robot.id)
            self.mappers[robot.id].feed(kind, data, uptime_ms)

    def pose(self, robot_id: str):
        with self.lock:
            return self.mappers[robot_id].odometry.pose

    def robots(self) -> list[dict]:
        out = []
        for robot in self.fleet.active():
            pilot = self.pilots.get(robot.id)
            with self.lock:
                mapper = self.mappers.get(robot.id)
                stats = mapper.live.snapshot() if mapper else None
            out.append(dict(id=robot.id, name=robot.profile.name, address=robot.address[0], calibrated=robot.profile.calibrated,
                            camera=CAMERA_STREAM.format(address=robot.address[0]) if robot.profile.has_camera else None,
                            explore=pilot.status() if pilot else None,
                            map=stats and dict(frames=stats["frames"], rays=stats["rays"], matches=stats["matches"]),
                            log=robot.logs[-1:] or [""]))
        return out

    def map_png(self, robot_id: str) -> bytes | None:
        with self.lock:
            mapper = self.mappers.get(robot_id)
            return mapper.live.render_png() if mapper else None

    def merged_png(self) -> bytes:
        with self.lock:
            return merge({key: m.live for key, m in self.mappers.items()}).render_png()

    def explore(self, robot_id: str):
        robot = self.fleet.robots.get(robot_id)
        if robot is None:
            raise ValueError("robot is not connected")
        if robot_id not in self.mappers:
            raise ValueError("no odometry yet")
        self.stop(robot_id)
        self.pilots[robot_id] = Pilot(self.fleet, robot, lambda: self.pose(robot_id))

    def stop(self, robot_id: str):
        pilot = self.pilots.get(robot_id)
        if pilot:
            pilot.stop()
            pilot.thread.join(1.0)
        self.fleet.stop(robot_id)

    def reset(self, robot_id: str):
        self.stop(robot_id)
        with self.lock:
            self.mappers.pop(robot_id, None)


def serve(site: Site, port: int):
    page = (HERE / "index.html").read_bytes()

    class Handler(api.Handler):
        fleet = site.fleet

        def get(self, path, query):
            if path == "/":
                self.reply(page, "text/html; charset=utf-8")
            elif path == "/robots":
                self.reply_json(site.robots())
            elif path == "/merged.png":
                self.reply(site.merged_png(), "image/png")
            elif path.startswith("/map/") and path.endswith(".png"):
                png = site.map_png(path[len("/map/"):-4])
                self.reply(png or b"", "image/png", 200 if png else 404)
            else:
                super().get(path, query)

        def post(self, path, body):
            action, _, robot_id = path.strip("/").partition("/")
            try:
                if action == "api":
                    if path == "/api/drive":     # someone took over by hand
                        for pilot in site.pilots.values():
                            pilot.stop("manual control")
                    super().post(path, body)
                    return
                targets = [robot_id] if robot_id else [r.id for r in site.fleet.active()]
                if action == "explore" and robot_id:
                    site.explore(robot_id)
                elif action == "stop":
                    for target in targets:
                        site.stop(target)
                elif action == "reset":
                    for target in targets:
                        site.reset(target)
                else:
                    self.reply_json(dict(error="not found"), 404)
                    return
                self.reply_json(dict(ok=True))
            except (ValueError, OSError) as error:
                self.reply_json(dict(error=str(error)), 409)

    return api.server(Handler, port)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8080, help="web page port")
    ap.add_argument("--robot-port", type=int, default=PORT, help="port the robots dial")
    ap.add_argument("--sim", type=int, default=0, metavar="N", help="start N pretend robots (1-4)")
    ap.add_argument("--record", action="store_true", help="also write a capture to data/")
    a = ap.parse_args()
    capture = ROOT / "data" / f"fleet_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.jsonl" if a.record else None
    site = Site()
    site.fleet = Fleet(a.robot_port, capture=capture, on_packet=site.on_packet)
    if a.sim:
        sys.path.insert(0, str(ROOT / "test"))
        from analysis.profiles import PROFILES
        from fake_robot import FakeRobot
        order = sorted(PROFILES, key=lambda key: not PROFILES[key].calibrated)   # one that can Start comes first
        for chip_id in order[:a.sim]:
            p = PROFILES[chip_id]
            FakeRobot(chip_id, site.fleet.port, tof_mount_deg=list(p.tof_mount_deg.values()), imu=p.has_imu, swap_sides=p.swap_sides)
    server = serve(site, a.port)
    print(f"open http://127.0.0.1:{server.server_address[1]}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for pilot in list(site.pilots.values()):
            pilot.stop()
        time.sleep(0.2)
        site.fleet.close()


if __name__ == "__main__":
    main()
