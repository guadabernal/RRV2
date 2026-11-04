"""The small HTTP API shared by the test page, the website and the Tk teleop window."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import time
from urllib.parse import parse_qs, urlparse

FORWARD_MPS = 0.05      # both wheels, straight lines
TURN_MPS = 0.03         # each wheel, opposed, turning on the spot
RAW_PWM = 80            # robots without the speed loop; the previous robots' wheels did not start below about this
DIRECTIONS = {"forward": (1, 1, FORWARD_MPS), "back": (-1, -1, FORWARD_MPS), "left": (-1, 1, TURN_MPS), "right": (1, -1, TURN_MPS)}


def move(fleet, robot_id: str, direction: str) -> bool:
    """One gentle drive command, or a stop for anything that is not a direction."""
    robot = fleet.robots.get(robot_id)
    if robot is None:
        return False
    if direction not in DIRECTIONS:
        fleet.stop(robot_id)
        return True
    left, right, speed = DIRECTIONS[direction]
    if robot.profile.speed_control:
        return fleet.drive_speed(robot_id, left * speed, right * speed)
    return fleet.drive(robot_id, left * RAW_PWM, right * RAW_PWM)


class Handler(BaseHTTPRequestHandler):
    """Subclass and set `fleet`; override `get` and `post` to add routes."""
    protocol_version = "HTTP/1.1"
    fleet = None

    def log_message(self, *args):
        pass

    def reply(self, body: bytes, kind: str = "application/json", status: int = 200):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def reply_json(self, value, status: int = 200):
        self.reply(json.dumps(value).encode(), status=status)

    def do_GET(self):
        url = urlparse(self.path)
        self.get(url.path, parse_qs(url.query))

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        # A JSON content type makes browsers preflight, so another site cannot post here.
        if self.headers.get("Content-Type") != "application/json":
            self.reply(b"{}", status=404)
            return
        self.post(urlparse(self.path).path, body)

    def get(self, path: str, query: dict):
        if path == "/api/state":
            now = time.monotonic()
            robots = self.fleet.active()
            wanted = query.get("robot", [None])[0]
            detail = next((r.detail(now) for r in robots if r.id == wanted), None)
            self.reply_json(dict(robots=[r.summary(now) for r in robots], detail=detail))
        else:
            self.reply(b"{}", status=404)

    def post(self, path: str, body: bytes):
        if path != "/api/drive":
            self.reply(b"{}", status=404)
            return
        try:
            request = json.loads(body)
            ok = move(self.fleet, request["robot"], request["direction"])
        except (KeyError, TypeError, ValueError, OSError):
            ok = False
        self.reply_json(dict(ok=ok))


def server(handler, port: int) -> ThreadingHTTPServer:
    """Served to this PC only: these pages can drive robots."""
    result = ThreadingHTTPServer(("127.0.0.1", port), handler)
    result.daemon_threads = True
    return result
