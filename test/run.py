"""Robot test page. Plug the PC into the router, power the robots, then:

    python test/run.py            and open http://127.0.0.1:8000
    python test/run.py --sim 2    the same page with pretend robots, no hardware

Standard library only. The page is served to this PC only; see test/README.md.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import sys
import time
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "main" / "host"))
sys.path.insert(0, str(HERE))
from fleet import PORT, ROOT, Fleet  # noqa: E402

DRIVE_PWM = 30      # straight lines; the wheels stall below about 20
TURN_PWM = 25       # turning on the spot, wheels opposed
DIRECTIONS = {"forward": (1, 1, DRIVE_PWM), "back": (-1, -1, DRIVE_PWM), "left": (-1, 1, TURN_PWM), "right": (1, -1, TURN_PWM)}


def make_handler(fleet: Fleet):
    page = (HERE / "index.html").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def reply(self, body: bytes, kind: str = "application/json", status: int = 200):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            url = urlparse(self.path)
            if url.path == "/":
                self.reply(page, "text/html; charset=utf-8")
            elif url.path == "/api/state":
                now = time.monotonic()
                robots = fleet.active()
                wanted = parse_qs(url.query).get("robot", [None])[0]
                detail = next((r.detail(now) for r in robots if r.id == wanted), None)
                self.reply(json.dumps(dict(robots=[r.summary(now) for r in robots], detail=detail)).encode())
            else:
                self.reply(b"{}", status=404)

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            # JSON content type makes browsers preflight, so another site cannot post here.
            if self.path != "/api/drive" or self.headers.get("Content-Type") != "application/json":
                self.reply(b"{}", status=404)
                return
            try:
                request = json.loads(body)
                robot, direction = request["robot"], request["direction"]
                if direction in DIRECTIONS:
                    left, right, pwm = DIRECTIONS[direction]
                    ok = fleet.drive(robot, left * pwm, right * pwm)
                else:
                    fleet.stop(robot)
                    ok = True
            except (KeyError, TypeError, ValueError, OSError):
                ok = False
            self.reply(json.dumps(dict(ok=ok)).encode())

    return Handler


def serve(fleet: Fleet, port: int) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(fleet))
    server.daemon_threads = True
    return server


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8000, help="web page port")
    ap.add_argument("--robot-port", type=int, default=PORT, help="port the robots dial")
    ap.add_argument("--sim", type=int, default=0, metavar="N", help="start N pretend robots (1-4)")
    ap.add_argument("--record", action="store_true", help="also write a capture to data/")
    a = ap.parse_args()
    capture = ROOT / "data" / f"fleet_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.jsonl" if a.record else None
    fleet = Fleet(a.robot_port, capture=capture)
    if a.sim:
        from analysis.profiles import PROFILES
        from fake_robot import FakeRobot
        for chip_id, profile in list(PROFILES.items())[:a.sim]:
            FakeRobot(chip_id, fleet.port, tof_mount_deg=list(profile.tof_mount_deg.values()), imu=profile.has_imu,
                      swap_sides=profile.swap_sides)
    addresses = sorted({info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)})
    print(f"robots dial port {fleet.port} on one of: {', '.join(addresses)}")
    print(f"open http://127.0.0.1:{a.port}", flush=True)
    server = serve(fleet, a.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        fleet.close()


if __name__ == "__main__":
    main()
