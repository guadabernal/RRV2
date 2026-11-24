"""The RRV2 website: one page, three tabs. Plug the PC into the router, power the robots, then:

    python web/server.py [--record dust|shape]    and open http://127.0.0.1:8000

Test tab: which robots are connected, what every sensor reads, a point cloud view, arrow-key
driving, and ToF recordings to shape/data/tof/ (shape/analysis/tof.py draws one).
Explore tab: Start, and the connected robots map the space together, or drive a route from a
project's routes/ folder. Shape tab: the angle test, stand trials of an IR emitter at 5 cm and
10 cm, each recorded with where the emitter was; the page shows how brightly each sensor sees it meanwhile. --record
writes everything the robots send, with the mission's decisions, to that project's data/runs/
(plain --record: dust) for the whole session. Without it, every Explore start is still recorded, from
Start to the mission's end, in a capture of its own in the project picked under "record to". With
"freeze for IR" ticked, a robot that sees an IR emitter pulse stands still until none has pulsed for 10 s.
Needs numpy and scipy.

The page is served to this PC only, since it can drive robots.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
import json
import math
from pathlib import Path
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, TextIO
from urllib.parse import parse_qs, urlparse

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from rrv2.link.capture import PROJECTS, ROOT, code_version, new_path, runs_dir  # noqa: E402
from rrv2.link.fleet import PORT, TOF, Fleet  # noqa: E402
from rrv2.sensing.pointcloud import frame_cloud, rotation  # noqa: E402
from rrv2.explore.irhold import MIN_RISE, IrHold  # noqa: E402
from rrv2.explore.mission import Mission  # noqa: E402
from rrv2.explore.route import routes  # noqa: E402
from rrv2.explore.world import World  # noqa: E402

PAGES = {"/": ("index.html", "text/html; charset=utf-8"), "/test.js": ("test.js", "text/javascript"),
         "/explore.js": ("explore.js", "text/javascript"), "/shape.js": ("shape.js", "text/javascript"),
         "/style.css": ("style.css", "text/css")}
TOF_DIR = ROOT / "shape" / "data" / "tof"
FORWARD_MPS = 0.05      # driving by hand: both wheels, straight lines
TURN_MPS = 0.03         # each wheel, opposed, turning on the spot
RAW_PWM = 80            # robots without the speed loop
DIRECTIONS = {"forward": (1, 1, FORWARD_MPS), "back": (-1, -1, FORWARD_MPS), "left": (-1, 1, TURN_MPS), "right": (1, -1, TURN_MPS)}
CAMERA_STREAM = "http://{address}:81/stream"     # served by the robot itself (firmware/src/camera_stream.cpp)
TOF_COLUMNS = ["host_time_s", "robot_id", "sensor", "frame_seq", "esp_millis", "uptime_ms", "resolution", "zone",
               "ambient_kcps_per_spad", "spads_enabled", "targets_detected", "target", "distance_mm", "status",
               "signal_kcps_per_spad", "sigma_mm", "reflectance_pct"]


def move(fleet: Fleet, robot_id: str, direction: str) -> bool:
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


def cloud(robot, now: float) -> dict:
    """The latest frame of every ToF sensor as body-frame points (rrv2/sensing/pointcloud.py), in mm."""
    p = robot.profile
    mm = lambda v: [round(1000 * c) for c in v]  # noqa: E731
    sensors = []
    for i, (frame, at) in sorted(dict(robot.tof).items()):
        mount = p.tof_mounts.get(i)
        c = frame_cloud(p, frame) or dict(points=[], weights=[], open_dirs=[])
        sensors.append(dict(sensor=i, label=label(i), seq=frame["seq"], age_s=round(now - at, 2),
                            origin=mm((mount.x_m, mount.y_m, mount.z_m)) if mount else None,
                            axis=[round(r[0], 3) for r in rotation(mount)] if mount else None,
                            points=[mm(q) for q in c["points"]], weights=c["weights"],
                            open=[[round(v, 3) for v in d] for d in c["open_dirs"]]))
    return dict(robot=robot.id, radius_mm=round(1000 * p.footprint_radius_m), height_mm=round(1000 * p.height_m),
                sensors=sensors)


@dataclass
class Recording:
    path: Path
    file: TextIO
    writer: Any
    frames: int = 0


class TofLog:
    """The Test tab's ToF recording: every ToF frame of one robot to shape/data/tof/<M_D_HHMM>.csv, a row per
    zone and target, from Start to Stop. Frames arrive on each robot's link thread."""

    def __init__(self):
        self.lock = threading.Lock()
        self.active: dict[str, Recording] = {}
        self.finished: dict[str, Recording] = {}     # the last one per robot, so the page can say where it went

    def on_packet(self, robot, kind, frame, uptime):
        if kind != TOF:
            return
        now = f"{time.time():.6f}"
        name = label(frame["sensor"])
        with self.lock:
            rec = self.active.get(robot.id)
            if rec is None:
                return
            for z in range(frame["resolution"]):
                for t in range(frame["targets_per_zone"]):
                    rec.writer.writerow([now, robot.id, name, frame["seq"], frame["esp_millis"], uptime,
                                         frame["resolution"], z, frame["amb"][z], frame["spads"][z],
                                         frame["ntgt"][z], t, frame["dist"][z][t], frame["status"][z][t],
                                         frame["sig"][z][t], frame["sigma"][z][t], frame["refl"][z][t]])
            rec.file.flush()
            rec.frames += 1

    def start(self, robot_id: str):
        with self.lock:
            if robot_id in self.active:
                return
            path = new_path(TOF_DIR, ".csv")
            file = path.open("w", newline="", encoding="utf-8")
            writer = csv.writer(file)
            writer.writerow(TOF_COLUMNS)
            self.active[robot_id] = Recording(path, file, writer)
        print(f"ToF recording started: {path.relative_to(ROOT)}", flush=True)

    def stop(self, robot_id: str):
        with self.lock:
            rec = self.active.pop(robot_id, None)
            if rec is None:
                return
            rec.file.close()
            self.finished[robot_id] = rec
        print(f"ToF recording stopped: {rec.path.relative_to(ROOT)}, {rec.frames} frames", flush=True)

    def status(self, robot_id: str) -> dict:
        with self.lock:
            rec = self.active.get(robot_id) or self.finished.get(robot_id)
            return dict(recording=robot_id in self.active, path=rec.path.relative_to(ROOT).as_posix() if rec else None,
                        frames=rec.frames if rec else 0)

    def close(self):
        for robot_id in list(self.active):
            self.stop(robot_id)


def label(sensor: int) -> str:
    return "ABC"[sensor] if sensor < 3 else str(sensor)


def number(data: dict, key: str, default=None):
    """A finite number from the Shape tab's form, or `default` when the field is left empty."""
    value = data.get(key)
    if value is None or value == "":
        return default
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{key} must be a number")
    return value


class Trials:
    """The Shape tab's angle test: stand trials of an IR emitter at 5 cm and 10 cm. A trial is a capture of its
    own in shape/data/runs/, from Start trial to End trial (or a stretch of the session's, with --record shape),
    marked with what was where: the robot and sensor, and where the stand held the emitter. While one is open
    the page shows how brightly each ToF sensor of its robot sees the emitter, and over how many zones;
    shape/analysis/stand.py works on the captures afterwards. Frames arrive on each robot's link thread."""

    def __init__(self):
        self.lock = threading.Lock()
        self.fleet = None               # writes the trials: into the session's capture, or one of each trial's own
        self.session = None             # the project the session records to (--record), if any
        self.recording = None           # the capture the latest trial went into, relative to the repository
        self.open: dict | None = None
        self.started = 0.0              # time.monotonic() when the open trial started
        self.seen: dict = {}            # sensor -> [frames, each zone's least ambient, and its most], for the open trial
        self.done: list = []            # trials ended since the server started, oldest first
        self.count = 0

    def on_packet(self, robot, kind, frame, uptime):
        if kind != TOF or frame.get("resolution") != 64:
            return
        with self.lock:
            trial = self.open
            if trial is None or robot.id != trial["robot_id"]:
                return
            amb = np.asarray(frame["amb"], float)
            seen = self.seen.setdefault(frame["sensor"], [0, amb, amb])
            seen[:] = seen[0] + 1, np.minimum(seen[1], amb), np.maximum(seen[2], amb)

    def _seen(self) -> dict:
        """Sensor -> frames, the emitter's peak over the zone's dark level (kcps/SPAD), and the zones it lights
        (a quarter of the peak or more). Under the lock."""
        out = {}
        for sensor, (frames, least, most) in sorted(self.seen.items()):
            lit = most - least
            out[label(sensor)] = dict(frames=frames, peak=round(float(lit.max())),
                                      zones=int((lit >= 0.25 * lit.max()).sum()) if lit.max() > 0 else 0)
        return out

    def start(self, data: dict, robot):
        """Opens a trial from the Shape tab's form; a ValueError says what is wrong with it."""
        if self.session not in (None, "shape"):
            raise ValueError(f"this session records to {self.session}: start the server without --record, or with --record shape")
        if data.get("sensor") not in ("A", "B", "C"):
            raise ValueError("sensor must be A, B or C")
        role = data.get("role", "training")
        if role not in ("training", "validation"):
            raise ValueError("role must be training or validation")
        distance, azimuth = number(data, "distance_m"), number(data, "azimuth_deg")
        if distance is None or azimuth is None:
            raise ValueError("say where the stand holds the emitter: the distance and the azimuth")
        trial = dict(robot_id=robot.id, session_id=robot.session, sensor="ABC".index(data["sensor"]),
                     distance_m=distance, azimuth_deg=azimuth, elevation_deg=number(data, "elevation_deg", 0.0),
                     angle_sigma_deg=number(data, "angle_sigma_deg"), role=role, single_emitter=True,
                     note=str(data.get("note", ""))[:200])
        with self.lock:
            if self.open:
                raise ValueError("end the open trial first")
            self.count += 1
            self.open = dict(trial=self.count, **trial)
            self.started, self.seen = time.monotonic(), {}
            self.recording = self.fleet.begin_run("shape").relative_to(ROOT).as_posix()
            self._write(event="trial", action="start", **self.open)

    def end(self, why: str = ""):
        with self.lock:
            trial = self.open
            if trial is None:
                return
            seen = self._seen()
            self._write(event="trial", action="end", trial=trial["trial"], robot_id=trial["robot_id"],
                        seen=seen, **({"why": why} if why else {}))
            self.fleet.end_run()
            self.done.append(dict(trial, seconds=round(time.monotonic() - self.started, 1), seen=seen))
            self.open, self.seen = None, {}

    def _write(self, **record):
        """Into the capture, and out to the file now: a stopped server must not lose a trial."""
        self.fleet.write(**record)
        for capture in (self.fleet.capture, self.fleet.run):
            if capture:
                capture.flush()

    def status(self) -> dict:
        with self.lock:
            return dict(recording=self.recording, blocked=self.session not in (None, "shape") and self.session,
                        open=dict(self.open, seconds=round(time.monotonic() - self.started, 1)) if self.open else None,
                        seen=self._seen(), done=self.done[-40:])


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    mission: Mission = None
    tof_log: TofLog = None
    trials: Trials = None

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
        path, query = url.path, parse_qs(url.query)
        arg = lambda name: query.get(name, [""])[0]  # noqa: E731
        fleet = self.mission.fleet
        if path in PAGES:
            name, kind = PAGES[path]
            self.reply((HERE / name).read_bytes(), kind)
        elif path == "/api/state":
            now = time.monotonic()
            robots = fleet.active()
            summaries = [r.summary(now) for r in robots]
            for robot, summary in zip(robots, summaries):
                summary["camera"] = CAMERA_STREAM.format(address=robot.address[0]) if robot.profile.has_camera else None
            detail = next((r.detail(now) for r in robots if r.id == arg("robot")), None)
            self.reply_json(dict(robots=summaries, detail=detail))
        elif path == "/api/cloud":
            robot = fleet.robots.get(arg("robot"))
            self.reply_json(cloud(robot, time.monotonic()) if robot else {}, status=200 if robot else 404)
        elif path == "/api/tof_record":
            self.reply_json(self.tof_log.status(arg("robot")))
        elif path == "/api/mission":
            self.reply_json(self.mission.status())
        elif path == "/api/trial":
            self.reply_json(self.trials.status())
        elif path == "/api/routes":         # every project's routes, read afresh
            self.reply_json(routes())
        elif path.startswith("/api/map/") and path.endswith(".png"):
            name = path[len("/api/map/"):-len(".png")]
            try:
                extent = [float(v) for v in arg("extent").split(",")]
            except ValueError:
                extent = []
            png = self.mission.world.png(None if name == "shared" else name, extent) if len(extent) == 4 else None
            self.reply(png or b"", "image/png", 200 if png else 404)
        else:
            self.reply(b"{}", status=404)

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        # A JSON content type makes browsers preflight, so another site cannot post here.
        if self.headers.get("Content-Type") != "application/json":
            self.reply(b"{}", status=404)
            return
        try:
            data = json.loads(body or b"{}")
        except ValueError:
            data = None
        if not isinstance(data, dict):
            self.reply_json(dict(error="expected a JSON object"), 400)
            return
        path = urlparse(self.path).path
        mission = self.mission
        try:
            if path == "/api/drive":        # driving by hand takes the robot out of the mission
                runner = mission.runners.get(data.get("robot"))
                if runner and runner.running:
                    runner.stop("manual control")
                self.reply_json(dict(ok=move(mission.fleet, data["robot"], data["direction"])))
                return
            if path == "/api/tof_record":
                robot_id, on = data["robot"], bool(data["on"])
                ok = not on or robot_id in mission.fleet.robots      # only a connected robot can start one
                if ok:
                    (self.tof_log.start if on else self.tof_log.stop)(robot_id)
                self.reply_json(dict(ok=ok, **self.tof_log.status(robot_id)))
                return
            if path == "/api/trial":        # Start trial opens one from the form; End trial closes it
                if data.get("action") == "end":
                    self.trials.end()
                else:
                    robot = next((r for r in mission.fleet.active() if r.id == data.get("robot")), None)
                    if robot is None:
                        raise ValueError("pick a connected robot")
                    if any(runner.running for runner in mission.runners.values()):
                        raise ValueError("stop the mission first: a stand trial needs the robot still, and a capture of its own")
                    self.trials.start(data, robot)
                self.reply_json(dict(ok=True, **self.trials.status()))
                return
            action, _, robot_id = path[len("/api/"):].partition("/") if path.startswith("/api/") else ("", "", "")
            if action == "start":
                self.trials.end("explore started")      # a stand trial's capture ends where a mission's begins
                robots = data.get("robots") or [r.id for r in mission.fleet.active()]
                # Two or more robots on their marks: the maps lie where the marks say. One alone, or robots
                # put down anywhere: the pose graph lays the maps.
                placement = data.get("placement", "approximate" if data.get("route") else "unknown")
                if data.get("on_marks") and len(robots) > 1 and not data.get("route"):
                    placement = "legacy"
                mission.start(robots, {} if placement == "legacy" else data.get("start_poses") or {},
                              data.get("dry_run", False), data.get("algorithm", 1), data.get("route") or None,
                              placement=placement,
                              project=data.get("project", "dust"),
                              ir_hold=bool(data.get("ir_hold", False)) and data.get("project") == "shape",
                              ir_min_rise=float(data.get("ir_min_rise", MIN_RISE)))
            elif action == "stop":
                mission.stop(robot_id or None)
                if not robot_id:            # STOP ALL also stops robots driven by hand
                    for robot in mission.fleet.active():
                        mission.fleet.stop(robot.id)
                    mission.reset()         # ...and clears the maps: the next Start begins afresh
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


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8000, help="web page port")
    ap.add_argument("--robot-port", type=int, default=PORT, help="port the robots dial")
    ap.add_argument("--record", nargs="?", const="dust", choices=PROJECTS, metavar="PROJECT",
                    help="write a capture to <PROJECT>/data/runs/: dust (the default) or shape")
    a = ap.parse_args()
    world, tof_log, trials, ir = World(), TofLog(), Trials(), IrHold()

    def on_packet(robot, kind, data, uptime, arrived):
        world.feed(robot, kind, data, uptime, arrived)
        ir.feed(robot, kind, data)
        tof_log.on_packet(robot, kind, data, uptime)
        trials.on_packet(robot, kind, data, uptime)

    capture = new_path(runs_dir(a.record), ".jsonl") if a.record else None
    try:
        fleet = Fleet(a.robot_port, capture=capture, on_packet=on_packet)
    except OSError as error:
        raise SystemExit(f"cannot listen for robots on port {a.robot_port} ({error}): is another server running?")
    if fleet.capture:       # which code made the decisions in this capture
        fleet.capture.write(event="host", code=code_version())
        print(f"recording to {capture.relative_to(ROOT)}")
    trials.fleet, trials.session = fleet, a.record
    Handler.mission, Handler.tof_log, Handler.trials = Mission(fleet, world, ir), tof_log, trials
    server = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    server.daemon_threads = True
    addresses = sorted({info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)})
    print(f"robots dial port {fleet.port} on one of: {', '.join(addresses)}")
    print(f"open http://127.0.0.1:{a.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        Handler.mission.stop(reason="server closed")
        trials.end("server closed")
        fleet.close()
        tof_log.close()


if __name__ == "__main__":
    main()
