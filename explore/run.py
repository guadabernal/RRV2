"""Exploration website: Start, and the robots map the space together. See README.md.

    python explore/run.py    then open http://127.0.0.1:8080

Needs numpy. It takes the robot port, so it cannot run alongside test/run.py.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(HERE), str(ROOT), str(ROOT / "main"), str(ROOT / "main" / "host")]
import api  # noqa: E402
from fleet import PORT, Fleet  # noqa: E402
from mission import Mission  # noqa: E402
from world import World  # noqa: E402


def serve(mission: Mission, port: int):
    page = (HERE / "index.html").read_bytes()

    class Handler(api.Handler):
        fleet = mission.fleet

        def get(self, path, query):
            if path == "/":
                self.reply(page, "text/html; charset=utf-8")
            elif path == "/mission":
                self.reply_json(mission.status())
            elif path.startswith("/map/") and path.endswith(".png"):
                name = path[len("/map/"):-len(".png")]
                try:
                    extent = [float(v) for v in query["extent"][0].split(",")]
                except (KeyError, ValueError):
                    extent = []
                png = mission.world.png(None if name == "shared" else name, extent) if len(extent) == 4 else None
                self.reply(png or b"", "image/png", 200 if png else 404)
            else:
                super().get(path, query)

        def post(self, path, body):
            try:
                data = json.loads(body or b"{}")
            except ValueError:
                data = {}
            if path == "/api/drive":           # driving by hand takes the robot out of the mission
                runner = mission.runners.get(data.get("robot")) if isinstance(data, dict) else None
                if runner and runner.running:
                    runner.stop("manual control")
                super().post(path, body)
                return
            action, _, robot_id = path.strip("/").partition("/")
            try:
                if action == "start":
                    robots = data.get("robots") or [r.id for r in mission.fleet.active()]
                    mission.start(robots, data.get("start_poses") or {}, data.get("dry_run", False), data.get("algorithm", 1))
                elif action == "stop":
                    mission.stop(robot_id or None)
                elif action == "reset":
                    mission.reset()
                elif action == "goto" and robot_id:
                    mission.goto(robot_id, (float(data["x"]), float(data["y"])))
                else:
                    self.reply_json(dict(error="not found"), 404)
                    return
                self.reply_json(dict(ok=True))
            except (KeyError, TypeError, ValueError, OSError) as error:
                self.reply_json(dict(error=str(error)), 409)

    return api.server(Handler, port)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8080, help="web page port")
    ap.add_argument("--robot-port", type=int, default=PORT, help="port the robots dial")
    ap.add_argument("--record", action="store_true", help="also write a capture to data/, with the mission's decisions")
    a = ap.parse_args()
    capture = ROOT / "data" / f"explore_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.jsonl" if a.record else None
    world = World()
    try:
        fleet = Fleet(a.robot_port, capture=capture, on_packet=world.feed)
    except OSError as error:
        raise SystemExit(f"cannot listen for robots on port {a.robot_port} ({error}): is test/run.py running?")
    if fleet.capture:       # which code made the decisions in this capture
        try:
            code = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        except OSError:
            code = ""
        fleet.capture.write(event="host", code=code or "unknown")
    mission = Mission(fleet, world)
    server = serve(mission, a.port)
    print(f"robots dial port {fleet.port}; open http://127.0.0.1:{server.server_address[1]}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        mission.stop(reason="server closed")
        fleet.close()


if __name__ == "__main__":
    main()
