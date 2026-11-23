"""The RRV2 website: one page, two tabs. Plug the PC into the router, power the robots, then:

    python web/server.py [--record dust|shape]    and open http://127.0.0.1:8000

Test tab: which robots are connected, what every sensor reads, a point cloud view, arrow-key
driving, and ToF recordings to shape/data/tof/, which /tof_led.html (the IR-LED test viewer) loads.
Explore tab: Start, and the connected robots map the space together, or drive a route from a
project's routes/ folder. Shape tab: stand trials of the IR emitters, each marked in the shape
capture with where the emitter was, and what the pulse decoder sees while one is open. --record
writes everything the robots send, with the mission's decisions, to that project's data/runs/
(plain --record: dust). Needs numpy and scipy.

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
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, TextIO
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from rrv2.link.capture import PROJECTS, ROOT, new_path, runs_dir  # noqa: E402
from rrv2.link.fleet import PORT, TOF, Fleet  # noqa: E402
from rrv2.sensing.ir import AmbientDecoder, trial_config  # noqa: E402
from rrv2.sensing.pointcloud import frame_cloud, rotation  # noqa: E402
from rrv2.explore.mission import Mission  # noqa: E402
from rrv2.explore.route import routes  # noqa: E402
from rrv2.explore.world import World  # noqa: E402

PAGES = {"/": ("index.html", "text/html; charset=utf-8"), "/test.js": ("test.js", "text/javascript"),
         "/explore.js": ("explore.js", "text/javascript"), "/shape.js": ("shape.js", "text/javascript"),
         "/style.css": ("style.css", "text/css"),
         "/tof_led.html": ("tof_led.html", "text/html; charset=utf-8")}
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
    """The Shape tab's stand trials. A trial marks a stretch of the shape capture (--record shape) with what
    was where: the robot and sensor, the emitter's period, and where the stand held it. While one is open, each
    ToF sensor of its robot runs the pulse decoder (rrv2/sensing/ir.py) so the page can say what it sees;
    shape/analysis/stand.py decodes the capture again afterwards. Frames arrive on each robot's link thread."""

    def __init__(self):
        self.lock = threading.Lock()
        self.capture = None             # the fleet's capture, when the server records to shape/
        self.open: dict | None = None
        self.started = 0.0              # time.monotonic() when the open trial started
        self.decoders: dict = {}        # sensor -> its decoder, for the open trial
        self.seen: dict = {}            # sensor -> what its decoder last said
        self.done: list = []            # trials ended since the server started, oldest first
        self.count = 0

    def on_packet(self, robot, kind, frame, uptime):
        if kind != TOF or frame.get("resolution") != 64:
            return
        with self.lock:
            trial = self.open
            if trial is None or robot.id != trial["robot_id"]:
                return
            sensor = frame["sensor"]
            if sensor not in self.decoders:
                self.decoders[sensor] = AmbientDecoder(trial_config(trial["slot_ms"], trial["periods"], trial["min_rise"]))
            out = self.decoders[sensor].feed(frame)
            seen = self.seen.setdefault(sensor, dict(frames=0, confirmed=set()))
            seen["frames"] += 1
            seen["lit"] = out["quality"].get("illuminated_zones", 0)
            seen["tracks"] = [dict(state=t["state"], period=t["period_slots"], edges=t["edge_count"], zones=len(t["zones"]),
                                   broad="broad_spatial_footprint" in t["quality"]) for t in out["tracks"]]
            seen["confirmed"].update(t["period_slots"] for t in out["tracks"] if t["state"] == "confirmed")

    def start(self, data: dict, robot):
        """Opens a trial from the Shape tab's form; a ValueError says what is wrong with it."""
        if self.capture is None:
            raise ValueError("trials are kept in the shape capture: start the server with --record shape")
        if data.get("sensor") not in ("A", "B", "C"):
            raise ValueError("sensor must be A, B or C")
        period = number(data, "period_slots")
        periods = sorted({int(p) for p in data.get("periods") or range(2, 22)})
        slot_ms, min_rise = number(data, "slot_ms", 300.0), number(data, "min_rise", 50.0)
        if period is None or period != int(period) or int(period) not in periods:
            raise ValueError("the emitter's period must be a whole number of slots among the decoder's periods")
        trial_config(slot_ms, periods, min_rise)        # settings the decoder cannot run raise ValueError here
        role = data.get("role", "training")
        if role not in ("training", "validation"):
            raise ValueError("role must be training or validation")
        trial = dict(robot_id=robot.id, session_id=robot.session, sensor="ABC".index(data["sensor"]),
                     period_slots=int(period), slot_ms=slot_ms, periods=periods, min_rise=min_rise,
                     distance_m=number(data, "distance_m"), azimuth_deg=number(data, "azimuth_deg"),
                     elevation_deg=number(data, "elevation_deg"), angle_sigma_deg=number(data, "angle_sigma_deg"),
                     role=role, single_emitter=bool(data.get("single_emitter")), note=str(data.get("note", ""))[:200])
        with self.lock:
            if self.open:
                raise ValueError("end the open trial first")
            self.count += 1
            self.open = dict(trial=self.count, **trial)
            self.started, self.decoders, self.seen = time.monotonic(), {}, {}
            self.capture.write(event="trial", action="start", **self.open)
            self.capture.flush()

    def end(self, why: str = ""):
        with self.lock:
            trial = self.open
            if trial is None:
                return
            confirmed = {label(s): sorted(v["confirmed"]) for s, v in sorted(self.seen.items())}
            self.capture.write(event="trial", action="end", trial=trial["trial"], robot_id=trial["robot_id"],
                               confirmed=confirmed, **({"why": why} if why else {}))
            self.capture.flush()
            self.done.append(dict(trial, seconds=round(time.monotonic() - self.started, 1), confirmed=confirmed))
            self.open, self.decoders, self.seen = None, {}, {}

    def status(self) -> dict:
        with self.lock:
            seen = {label(s): dict(frames=v["frames"], lit=v.get("lit", 0), confirmed=sorted(v["confirmed"]),
                                   tracks=sorted(v.get("tracks", []), key=lambda t: -t["zones"])[:6])
                    for s, v in sorted(self.seen.items())}
            return dict(recording=self.capture.path.relative_to(ROOT).as_posix() if self.capture else None,
                        open=dict(self.open, seconds=round(time.monotonic() - self.started, 1)) if self.open else None,
                        seen=seen, done=self.done[-40:])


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
        elif path == "/api/tof_files":      # the ToF recordings, newest first
            files = sorted(TOF_DIR.glob("*.csv"), key=lambda f: f.stat().st_mtime, reverse=True)
            self.reply_json([dict(name=f.name, mb=f.stat().st_size / 1e6) for f in files])
        elif path == "/api/tof_file":       # one of them, by name only
            name = arg("name")
            file = TOF_DIR / name
            if name == Path(name).name and name.endswith(".csv") and file.is_file():
                self.reply(file.read_bytes(), "text/csv; charset=utf-8")
            else:
                self.reply(b"{}", status=404)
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
                    runner = mission.runners.get(robot.id)
                    if runner and runner.running:
                        raise ValueError("stop the mission first: a stand trial needs the robot still")
                    self.trials.start(data, robot)
                self.reply_json(dict(ok=True, **self.trials.status()))
                return
            action, _, robot_id = path[len("/api/"):].partition("/") if path.startswith("/api/") else ("", "", "")
            if action == "start":
                robots = data.get("robots") or [r.id for r in mission.fleet.active()]
                mission.start(robots, data.get("start_poses") or {}, data.get("dry_run", False), data.get("algorithm", 1),
                              data.get("route") or None,
                              placement=data.get("placement", "approximate" if data.get("route") else "unknown"))
            elif action == "stop":
                mission.stop(robot_id or None)
                if not robot_id:            # STOP ALL also stops robots driven by hand
                    for robot in mission.fleet.active():
                        mission.fleet.stop(robot.id)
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


def code_version() -> str:
    try:
        return subprocess.run(["git", "describe", "--always", "--dirty"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    except OSError:
        return ""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8000, help="web page port")
    ap.add_argument("--robot-port", type=int, default=PORT, help="port the robots dial")
    ap.add_argument("--record", nargs="?", const="dust", choices=PROJECTS, metavar="PROJECT",
                    help="write a capture to <PROJECT>/data/runs/: dust (the default) or shape")
    a = ap.parse_args()
    world, tof_log, trials = World(), TofLog(), Trials()

    def on_packet(robot, kind, data, uptime, arrived):
        world.feed(robot, kind, data, uptime, arrived)
        tof_log.on_packet(robot, kind, data, uptime)
        trials.on_packet(robot, kind, data, uptime)

    capture = new_path(runs_dir(a.record), ".jsonl") if a.record else None
    try:
        fleet = Fleet(a.robot_port, capture=capture, on_packet=on_packet)
    except OSError as error:
        raise SystemExit(f"cannot listen for robots on port {a.robot_port} ({error}): is another server running?")
    if fleet.capture:       # which code made the decisions in this capture
        fleet.capture.write(event="host", code=code_version() or "unknown")
        print(f"recording to {capture.relative_to(ROOT)}")
    trials.capture = fleet.capture if a.record == "shape" else None
    Handler.mission, Handler.tof_log, Handler.trials = Mission(fleet, world), tof_log, trials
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
