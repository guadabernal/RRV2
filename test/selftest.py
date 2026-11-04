"""Checks the fleet, test page and analysis end to end against pretend robots. No hardware.

    python test/selftest.py

The map step needs numpy and is skipped without it.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "main" / "host"))
sys.path.insert(0, str(HERE))
import fleet as host  # noqa: E402
from fake_robot import FakeRobot  # noqa: E402
from run import serve  # noqa: E402

ONE, CAM = "ccac39d9b4dc", "70b48b0af6e8"


def wait_for(check, what: str, timeout: float = 4.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError(f"timed out: {what}")


def main():
    with tempfile.TemporaryDirectory() as folder:
        capture = Path(folder) / "capture.jsonl"
        fleet = host.Fleet(0, "127.0.0.1", capture=capture)
        server = serve(fleet, 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_address[1]}"

        def state(robot=""):
            return json.load(urlopen(f"{url}/api/state?robot={robot}"))

        def post(robot, direction, kind="application/json"):
            data = json.dumps(dict(robot=robot, direction=direction)).encode()
            return json.load(urlopen(Request(f"{url}/api/drive", data, {"Content-Type": kind})))

        one = FakeRobot(ONE, fleet.port, swap_sides=True)
        cam = FakeRobot(CAM, fleet.port, tof_mount_deg=(-35.0, 35.0), imu=False)

        assert b"Waiting for robots" in urlopen(url).read()
        wait_for(lambda: len(state()["robots"]) == 2, "both robots listed")
        print("ok   robots listed")

        def active(robot):
            summary = next(r for r in state()["robots"] if r["id"] == robot)
            return {s["key"]: s["active"] for s in summary["sensors"]}

        wait_for(lambda: all(active(ONE).values()), "robot 1 sensors active")
        assert active(ONE).keys() == {"tof0", "tof1", "tof2", "imu", "encoders"}
        wait_for(lambda: all(active(CAM).values()), "robot 4 sensors active")
        assert active(CAM).keys() == {"tof0", "tof1", "encoders"}
        print("ok   each robot shows its own sensors")

        detail = wait_for(lambda: state(ONE)["detail"].get("tof1"), "ToF frame")
        assert len(detail["dist"]) == 64 and 5 in detail["status"] and min(d for d in detail["dist"] if d > 0) > 100
        imu = state(ONE)["detail"]["imu"]
        assert len(imu["quat"]) == 4 and abs(imu["accel_ms2"][2] - 9.81) < 0.01
        print("ok   ToF and IMU decode")

        # Robot 1 has swapped sides: chassis left must reach the driver's right channel.
        start = state(ONE)["detail"]["state"]
        for _ in range(10):
            assert post(ONE, "left")["ok"]
            time.sleep(0.1)
        assert one.pwm == [25, -25], one.pwm
        moved = state(ONE)["detail"]["state"]
        assert moved["encoder_left"] < start["encoder_left"] and moved["encoder_right"] > start["encoder_right"], moved
        assert one.heading > 0.5, one.heading    # counter-clockwise, seen from above
        print("ok   turning left runs the wheels the right way, with sides swapped")

        post(ONE, "forward")
        assert wait_for(lambda: one.pwm == [30, 30], "driving")
        began = time.monotonic()
        wait_for(lambda: one.pwm == [0, 0], "stop when the page goes quiet", 1.0)
        print(f"ok   robot stops {time.monotonic() - began:.2f} s after the page stops asking")

        post(ONE, "forward")
        wait_for(lambda: one.pwm != [0, 0], "driving")
        post(ONE, "stop")
        wait_for(lambda: one.pwm == [0, 0], "stop command", 0.3)
        print("ok   stop works at once")

        try:
            post(ONE, "forward", "text/plain")
            raise AssertionError("post without a JSON content type was accepted")
        except HTTPError as error:
            assert error.code == 404
        assert not post("000000000000", "forward")["ok"]
        print("ok   bad drive requests refused")

        for _ in range(30):
            post(ONE, "forward")
            time.sleep(0.1)
        cam.close()
        wait_for(lambda: len(state()["robots"]) == 1, "lost robot removed")
        print("ok   a robot that drops off disappears")

        one.close()
        fleet.close()
        server.shutdown()
        server.server_close()

        records = [json.loads(line) for line in capture.read_text().splitlines()]
        assert {r["event"] for r in records} == {"hello", "rx", "tx"}
        try:
            import numpy  # noqa: F401
        except ImportError:
            print("skip map: numpy not installed")
            return
        from analysis.mapping import MapConfig
        from analysis.replay import replay
        live = replay([r for r in records if r["robot_id"] == ONE], MapConfig(match=False, keep_hits=True))
        assert live.rays > 500 and len(live.path) > 20, live.snapshot()
        print(f"ok   capture replays into a map ({live.frames} frames, {live.rays} rays)")
    print("all passed")


if __name__ == "__main__":
    main()
