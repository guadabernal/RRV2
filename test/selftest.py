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

ONE, TWO, THREE, CAM = "ccac39d9b4dc", "68b639d9b4dc", "f0b239d9b4dc", "70b48b0af6e8"


def wait_for(check, what: str, timeout: float = 4.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError(f"timed out: {what}")


def main():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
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

        assert one.config == dict(motor=(1, 1), encoder=(1, 1), gains=one.config["gains"], min_pwm=20), one.config
        print("ok   speed loop configured on connect")

        # Robot 1 has swapped sides: chassis left must reach the driver's right channel.
        start = state(ONE)["detail"]["state"]
        for _ in range(10):
            assert post(ONE, "left")["ok"]
            time.sleep(0.1)
        assert one.speed[0] > 0 > one.speed[1], one.speed
        moved = state(ONE)["detail"]["state"]
        assert moved["encoder_left"] < start["encoder_left"] and moved["encoder_right"] > start["encoder_right"], moved
        assert one.heading > 0.5, one.heading    # counter-clockwise, seen from above
        print("ok   turning left runs the wheels the right way, with sides swapped")

        post(ONE, "forward")
        assert wait_for(lambda: one.speed[0] > 0.04, "driving")
        began = time.monotonic()
        wait_for(lambda: one.speed == [0.0, 0.0], "stop when the page goes quiet", 1.0)
        print(f"ok   robot stops {time.monotonic() - began:.2f} s after the page stops asking")

        post(ONE, "forward")
        wait_for(lambda: any(one.speed), "driving")
        post(ONE, "stop")
        wait_for(lambda: one.speed == [0.0, 0.0], "stop command", 0.3)
        print("ok   stop works at once")

        # The wheels need about 80% raw to start, so a raw robot must be sent that much.
        three = FakeRobot(THREE, fleet.port)
        wait_for(lambda: three.welcomed and state(THREE)["detail"], "robot 3")
        wait_for(lambda: state(THREE)["detail"]["state"], "robot 3 state")
        assert three.config is None
        post(THREE, "forward")
        assert wait_for(lambda: three.speed[0] > 0, "raw drive moves the wheels")
        post(THREE, "stop")
        three.close()
        wait_for(lambda: len(state()["robots"]) == 2, "robot 3 gone")
        print("ok   a robot with a dead encoder drives on raw PWM high enough to start")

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
    website()
    print("all passed")


def website():
    """Start exploring from the website on a table with an edge, then check the maps."""
    sys.path[:0] = [str(HERE.parent / "main" / "host" / "website"), str(HERE.parent / "main")]
    import server as web
    site = web.Site()
    site.fleet = host.Fleet(0, "127.0.0.1", on_packet=site.on_packet)
    http = web.serve(site, 0)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{http.server_address[1]}"

    def get(path):
        return urlopen(url + path).read()

    def post(path):
        return json.load(urlopen(Request(url + path, b"{}", {"Content-Type": "application/json"})))

    two = FakeRobot(TWO, site.fleet.port, table_edge=0.5)
    cam = FakeRobot(CAM, site.fleet.port, tof_mount_deg=(-35.0, 35.0), imu=False)
    wait_for(lambda: len(json.loads(get("/robots"))) == 2 and two.sensors_on, "website robots")
    assert b"RRV2 fleet" in get("/")
    robots = {r["id"]: r for r in json.loads(get("/robots"))}
    assert robots[CAM]["camera"] == "http://127.0.0.1:81/stream" and robots[TWO]["camera"] is None
    try:
        post(f"/explore/{CAM}")
        raise AssertionError("an uncalibrated robot was allowed to drive itself")
    except HTTPError as error:
        assert error.code == 409
    print("ok   website lists robots; an uncalibrated robot cannot Start")

    time.sleep(0.5)
    assert post(f"/explore/{TWO}")["ok"]

    def explored():
        return next(r for r in json.loads(get("/robots")) if r["id"] == TWO)["explore"]

    wait_for(lambda: explored()["cliffs"] >= 1, "explorer backs away from the table edge", 25)
    edge = two.x
    wait_for(lambda: explored()["turns"] >= 2, "explorer keeps going", 120)   # one crossing of the box takes about 20 s
    status = explored()
    assert status["running"] and not two.fell, (status, two.x)
    print(f"ok   explorer turned back at the table edge (x={edge:.2f} m of 0.50), {status['turns']} turns, never fell")

    assert get(f"/map/{TWO}.png")[:4] == b"\x89PNG" and get("/merged.png")[:4] == b"\x89PNG"
    assert post("/stop")["ok"]
    wait_for(lambda: two.speed == [0.0, 0.0] and not explored()["running"], "STOP ALL", 1.0)
    print("ok   maps served, STOP ALL ends the run")

    from merged_maps.merge import merge
    with site.lock:
        live = site.mappers[TWO].live
    alone = merge({TWO: live}, {})
    moved = merge({TWO: live}, {TWO: (1.0, 0.5, 1.5708)})
    both = merge({TWO: live, "other": live}, {TWO: (0.0, 0.0, 0.0), "other": (0.0, 0.0, 0.0)})
    assert abs(both.grid.sum() - 2 * alone.grid.sum()) < 1e-2 * abs(alone.grid.sum()), "overlapping maps should add"
    assert alone.touched != moved.touched and moved.touched[2] > alone.touched[2] - 200
    print("ok   merged map places and adds robots' maps")

    two.close()
    cam.close()
    site.fleet.close()
    http.shutdown()
    http.server_close()


if __name__ == "__main__":
    main()
