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

The vine experiments (shape/README.md): an Arduino Mega on this PC's USB switches the vine's IR LEDs
(--emitter: its port, "auto" to find it, "sim" for a pretend one, "none"; rrv2/emitters/link.py). The Shape
tab sets its wiring, plays a flashing scheme and holds the vine's layout; a Start can arm a scheme to begin a
set time into the run. Every change of the LEDs goes into the run's capture, and into the emitter's own log
in shape/data/emitter/. Explore can also be started "by hand": the robots are driven with the arrow keys,
mapped and recorded as any run.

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
from rrv2.emitters import schemes  # noqa: E402
from rrv2.emitters.link import Emitter, EmitterError  # noqa: E402
from rrv2.explore.irhold import MIN_RISE, MODES, IrHold  # noqa: E402
from rrv2.explore.mission import Mission  # noqa: E402
from rrv2.explore.route import routes  # noqa: E402
from rrv2.explore.world import World  # noqa: E402

PAGES = {"/": ("index.html", "text/html; charset=utf-8"), "/test.js": ("test.js", "text/javascript"),
         "/explore.js": ("explore.js", "text/javascript"), "/shape.js": ("shape.js", "text/javascript"),
         "/vine.js": ("vine.js", "text/javascript"),
         "/style.css": ("style.css", "text/css")}
TOF_DIR = ROOT / "shape" / "data" / "tof"
VINE = ROOT / "shape" / "data" / "vine.json"        # the vine's layout: which LED is where along it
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


def vine_layout(data) -> dict:
    """The vine's layout as the page gave it, checked: `leds`, each with the `channel` the emitter driver knows
    it by (its place in the chain), and what is known of where it is: `s_m` along the vine from its base, the
    `side` it is on, its `height_m`, and `xy` if measured (the frame the map is in: the robot's start is the
    origin, facing +x). `path`: the vine's centreline, if measured. A ValueError says what is wrong."""
    if not isinstance(data, dict) or not isinstance(data.get("leds"), list):
        raise ValueError('the layout is a JSON object with "leds": a list')

    def place(value, what):
        if value is None:
            return None
        if not (isinstance(value, list) and len(value) == 2 and all(isinstance(v, (int, float)) and math.isfinite(v) for v in value)):
            raise ValueError(f"{what} is [x, y] in metres, or null")
        return [float(value[0]), float(value[1])]

    leds = []
    for i, led in enumerate(data["leds"]):
        if not isinstance(led, dict):
            raise ValueError("each LED is an object")
        channel = led.get("channel", led.get("id", i))
        if not isinstance(channel, int) or not 0 <= channel < schemes.MAX_LEDS:
            raise ValueError(f"LED {i}: channel is its place in the chain, 0 to {schemes.MAX_LEDS - 1}")
        leds.append(dict(id=led.get("id", channel), channel=channel, s_m=number(led, "s_m"), side=str(led.get("side", ""))[:20],
                         height_m=number(led, "height_m"), xy=place(led.get("xy"), f"LED {i}: xy")))
    if len({led["channel"] for led in leds}) != len(leds):
        raise ValueError("two LEDs on one channel")
    path = data.get("path")
    if path is not None:
        if not isinstance(path, list):
            raise ValueError("path is a list of [x, y], or null")
        path = [place(p, "a point of the path") for p in path]
    return dict(name=str(data.get("name", ""))[:80], material=str(data.get("material", ""))[:40], diameter_m=number(data, "diameter_m"),
                leds=leds, path=path, note=str(data.get("note", ""))[:400])


def read_vine() -> dict | None:
    try:
        return vine_layout(json.loads(VINE.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None


def leds_of(spec, count: int) -> list[int]:
    """Which LEDs: a list, "all", or text such as "0-4, 7"."""
    if isinstance(spec, list):
        return [int(v) for v in spec]
    text = str(spec if spec is not None else "all").strip().lower()
    if text in ("", "all"):
        if not count:
            raise ValueError("connect the emitter first, or say which LEDs")
        return list(range(count))
    leds = []
    for part in text.replace(";", ",").split(","):
        first, dash, last = part.strip().partition("-")
        leds += list(range(int(first), int(last) + 1)) if dash else [int(first)]
    return leds


def make_scheme(spec: dict, emitter: Emitter) -> dict:
    """A flashing scheme from the page's form: its `name`, its `leds` and its timings."""
    if not isinstance(spec, dict):
        raise ValueError("no scheme given")
    params = {key: spec[key] for key in schemes.DEFAULTS if spec.get(key) not in (None, "")}
    return schemes.build(str(spec.get("name")), leds_of(spec.get("leds"), emitter.leds), **params)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    mission: Mission = None
    tof_log: TofLog = None
    trials: Trials = None
    emitter: Emitter = None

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
        elif path == "/api/emitter":
            self.reply_json(dict(self.emitter.status(), schemes=list(schemes.NAMES), defaults=schemes.DEFAULTS, vine=read_vine(),
                                 vine_file=VINE.relative_to(ROOT).as_posix()))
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
            if path == "/api/drive":        # driving by hand takes the robot out of the mission; the run carries on by hand
                mission.take_over(data.get("robot"))
                self.reply_json(dict(ok=move(mission.fleet, data["robot"], data["direction"])))
                return
            if path == "/api/emitter":      # the Shape tab's emitter panel
                emitter, action = self.emitter, data.get("action")
                if action == "connect":
                    emitter.connect(data.get("port") or "auto")
                elif action == "disconnect":
                    emitter.disconnect("from the page")
                elif action == "setup":
                    emitter.setup(data.get("driver") or {})
                elif action == "play":
                    emitter.play(make_scheme(data.get("scheme"), emitter))
                elif action == "stop":
                    emitter.stop()
                elif action == "set":
                    emitter.set(leds_of(data.get("on", []), emitter.leds))
                elif action == "toggle":
                    emitter.set(set(emitter.status()["on"]) ^ {int(data["led"])})
                else:
                    raise ValueError("connect, disconnect, setup, play, stop, set or toggle")
                self.reply_json(dict(ok=True))
                return
            if path == "/api/vine":         # the vine's layout, kept in shape/data/vine.json and written into every run
                layout = vine_layout(data.get("layout"))
                VINE.parent.mkdir(parents=True, exist_ok=True)
                VINE.write_text(json.dumps(layout, indent=1) + "\n", encoding="utf-8")
                self.reply_json(dict(ok=True, vine=layout))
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
                shape = data.get("project") == "shape"      # dust runs have no emitters
                ir_mode = data.get("ir_mode") or ("freeze" if data.get("ir_hold") else "off")
                if ir_mode not in MODES:
                    raise ValueError(f"what to do about IR is one of {', '.join(MODES)}")
                flash = data.get("emitter") if shape else None      # {"scheme": {...}, "after_s": 180}: flash from then on
                scheme = make_scheme(flash.get("scheme"), self.emitter) if flash else None
                if scheme and not self.emitter.status()["connected"]:
                    raise ValueError("the emitter is not connected: connect it on the Shape tab, or start without flashing")
                experiment = data.get("experiment") if isinstance(data.get("experiment"), dict) else None
                if experiment:
                    experiment = dict(label=str(experiment.get("label", ""))[:80], note=str(experiment.get("note", ""))[:400])
                track = dict(lost_s=min(15.0, max(8.0, schemes.dark_s(scheme) + 2.0)) if scheme else 8.0)
                for key, field in (("watch_s", "ir_watch_s"), ("approach_m", "ir_approach_m")):
                    if data.get(field) not in (None, ""):
                        track[key] = float(data[field])
                mission.start(robots, data.get("start_poses") or {}, data.get("dry_run", False), data.get("algorithm", 1),
                              data.get("route") or None,
                              placement=data.get("placement", "approximate" if data.get("route") else "unknown"),
                              project=data.get("project", "dust"),
                              ir_mode=ir_mode if shape else "off", ir_gate=bool(data.get("ir_gate", False)),
                              ir_min_rise=float(data.get("ir_min_rise", MIN_RISE)), ir_track=track,
                              manual=data.get("mode") == "manual", experiment=experiment,
                              patrol=bool(data.get("keep_moving", False)))
                if scheme:
                    self.emitter.arm(scheme, float(flash.get("after_s") or 0.0), reason="Start")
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
        except (KeyError, TypeError, ValueError, OSError, EmitterError) as error:
            self.reply_json(dict(error=str(error)), 409)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8000, help="web page port")
    ap.add_argument("--robot-port", type=int, default=PORT, help="port the robots dial")
    ap.add_argument("--record", nargs="?", const="dust", choices=PROJECTS, metavar="PROJECT",
                    help="write a capture to <PROJECT>/data/runs/: dust (the default) or shape")
    ap.add_argument("--emitter", default="auto", metavar="PORT",
                    help="the IR emitter driver's serial port (COM5, /dev/ttyACM0), auto to find a Mega (the default), "
                         "sim for a pretend one, none to leave it")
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
    emitter = Emitter(sink=fleet.write)
    ir.emitter = emitter

    def on_run(what):       # the top and the end of every run's capture
        if what == "begin":
            emitter.snapshot()
            layout = read_vine()
            if layout:
                fleet.write(event="vine", layout=layout)
        else:
            emitter.run_ended()

    fleet.run_hooks.append(on_run)
    if a.emitter != "none":
        try:
            emitter.connect(a.emitter)
            print(f"IR emitter driver on {emitter.port}: {emitter.firmware}, {emitter.leds} LEDs")
        except EmitterError as error:
            print(f"no IR emitter driver ({error}); connect it from the Shape tab when it is plugged in")
    Handler.mission, Handler.tof_log, Handler.trials, Handler.emitter = Mission(fleet, world, ir), tof_log, trials, emitter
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
        emitter.close()
        tof_log.close()


if __name__ == "__main__":
    main()
