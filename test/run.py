"""Robot test page. Plug the PC into the router, power the robots, then:

    python test/run.py    and open http://127.0.0.1:8000

Standard library only. The page is served to this PC only; see test/README.md.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import socket
import sys
import threading
import time
from typing import Any, TextIO

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "main" / "host"))
import api  # noqa: E402
from fleet import PORT, ROOT, TOF, Fleet  # noqa: E402

TOF_COLUMNS = ["host_time_s", "robot_id", "sensor", "frame_seq", "esp_millis", "uptime_ms", "resolution", "zone",
               "ambient_kcps_per_spad", "spads_enabled", "targets_detected", "target", "distance_mm", "status",
               "signal_kcps_per_spad", "sigma_mm", "reflectance_pct"]


@dataclass
class Recording:
    path: Path
    file: TextIO
    writer: Any
    frames: int = 0


class TofLog:
    """The page's ToF recording: every ToF frame of one robot to data/tof_<robot>_<UTC>.csv, a row per zone
    and target, from Start to Stop. Fleet's on_packet: frames arrive on each robot's link thread."""

    def __init__(self):
        self.lock = threading.Lock()
        self.active: dict[str, Recording] = {}
        self.finished: dict[str, Recording] = {}     # the last one per robot, so the page can say where it went

    def on_packet(self, robot, kind, frame, uptime):
        if kind != TOF:
            return
        now = f"{time.time():.6f}"
        label = "ABC"[frame["sensor"]] if frame["sensor"] < 3 else str(frame["sensor"])
        with self.lock:
            rec = self.active.get(robot.id)
            if rec is None:
                return
            for z in range(frame["resolution"]):
                for t in range(frame["targets_per_zone"]):
                    rec.writer.writerow([now, robot.id, label, frame["seq"], frame["esp_millis"], uptime,
                                         frame["resolution"], z, frame["amb"][z], frame["spads"][z],
                                         frame["ntgt"][z], t, frame["dist"][z][t], frame["status"][z][t],
                                         frame["sig"][z][t], frame["sigma"][z][t], frame["refl"][z][t]])
            rec.file.flush()
            rec.frames += 1

    def start(self, robot_id: str):
        with self.lock:
            if robot_id in self.active:
                return
            path = ROOT / "data" / f"tof_{robot_id[:4]}_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.csv"
            path.parent.mkdir(exist_ok=True)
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
            return dict(recording=robot_id in self.active, path=str(rec.path.relative_to(ROOT)) if rec else None,
                        frames=rec.frames if rec else 0)

    def close(self):
        for robot_id in list(self.active):
            self.stop(robot_id)


def serve(fleet: Fleet, port: int, tof_log: TofLog):
    page = (HERE / "index.html").read_bytes()

    class Handler(api.Handler):
        def get(self, path, query):
            if path == "/":
                self.reply(page, "text/html; charset=utf-8")
            elif path == "/api/tof_record":
                self.reply_json(tof_log.status(query.get("robot", [""])[0]))
            else:
                super().get(path, query)

        def post(self, path, body):
            if path != "/api/tof_record":
                super().post(path, body)
                return
            try:
                request = json.loads(body)
                robot_id, on = request["robot"], bool(request["on"])
            except (KeyError, TypeError, ValueError):
                self.reply_json(dict(ok=False), status=400)
                return
            ok = not on or robot_id in fleet.robots      # only a connected robot can start one
            if ok:
                (tof_log.start if on else tof_log.stop)(robot_id)
            self.reply_json(dict(ok=ok, **tof_log.status(robot_id)))

    Handler.fleet = fleet
    return api.server(Handler, port)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8000, help="web page port")
    ap.add_argument("--robot-port", type=int, default=PORT, help="port the robots dial")
    ap.add_argument("--record", action="store_true", help="also write a capture to data/")
    a = ap.parse_args()
    capture = ROOT / "data" / f"fleet_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.jsonl" if a.record else None
    tof_log = TofLog()
    fleet = Fleet(a.robot_port, capture=capture, on_packet=tof_log.on_packet)
    addresses = sorted({info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)})
    print(f"robots dial port {fleet.port} on one of: {', '.join(addresses)}")
    print(f"open http://127.0.0.1:{a.port}", flush=True)
    server = serve(fleet, a.port, tof_log)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        fleet.close()
        tof_log.close()


if __name__ == "__main__":
    main()
