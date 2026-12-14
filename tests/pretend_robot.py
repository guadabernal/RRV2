"""A pretend robot, for rehearsing a vine experiment with no robot, no vine and no Mega.

    python web/server.py --emitter sim            (in one terminal)
    python tests/pretend_robot.py [--port 7447] [--web http://127.0.0.1:8000] [--leds 6] [--id 68b639d9b4dc]

It dials the server as a robot does and lives in the arena of shape/analysis/synthetic.py: 1.5 x 1.2 m of
walls with a vine across the middle, IR LEDs along the vine's sides. It drives as it is told (wheel speeds,
the lease, STOP), and sends what a robot sends: encoders, IMU, and ToF frames cast against the walls, the
floor and the vine, their ambient lit by whichever LEDs the server's emitter has on (asked over the web port
ten times a second). At the start it saves the vine's layout, true places included, through the page's
/api/vine, so the run's capture holds the answer: shape/data/vine.json is overwritten.

It takes the chip ID of a calibrated robot (68b6 by default) so that a mission will drive it: do not run it
with that robot switched on, and delete the rehearsal's captures afterwards. Nothing stops it driving through
the vine or a wall but the mission's own guard. Needs numpy and scipy.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import socket
import struct
import sys
import threading
import time
import urllib.request

import numpy as np
from scipy.spatial.transform import Rotation

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "shape" / "analysis")]
from rrv2.link import fleet as wire  # noqa: E402
from rrv2.robots.profiles import profile_for  # noqa: E402
from rrv2.sensing.pointcloud import FOV_DEG, rotation, zone_rays  # noqa: E402
import synthetic  # noqa: E402

START = (*synthetic.LOOP[0], 0.0)       # where it is put down, in the arena; the mission calls this the origin
STEP_S = 0.005


class Pretend:
    def __init__(self, a):
        self.id, self.profile, self.web = a.id, profile_for(a.id), a.web.rstrip("/")
        self.rng = np.random.default_rng(1)
        path = synthetic.vine_path()
        self.world = synthetic.World(path)
        length = float(np.hypot(*np.diff(path, axis=0).T).sum())
        s = np.linspace(0.07, length - 0.07, a.leds)
        sides = np.where(np.arange(a.leds) % 2 == 0, 1.0, -1.0)
        centre, normal = synthetic.along(path, s)
        xy = centre + (sides * (synthetic.TUBE_R + 0.003))[:, None] * normal
        self.led_at = np.column_stack([xy, np.full(a.leds, synthetic.TUBE_R)])
        self.led_out = np.column_stack([sides[:, None] * normal, np.zeros(a.leds)])
        self.layout = dict(name="pretend", material="fabric", diameter_m=2 * synthetic.TUBE_R, note="tests/pretend_robot.py",
                           leds=[dict(id=k, channel=k, s_m=round(float(s[k]), 4), side="left" if sides[k] > 0 else "right",
                                      height_m=synthetic.TUBE_R, xy=[round(float(v - o), 4) for v, o in zip(xy[k], START)])
                                 for k in range(a.leds)],
                           path=[[round(float(p[0] - START[0]), 4), round(float(p[1] - START[1]), 4)] for p in path[::8]])
        self.pose = list(START)
        self.driven = [0.0, 0.0]            # each wheel's travel, forward, metres
        self.want, self.lease_until = (0.0, 0.0), 0.0
        self.lit = []                       # the LEDs the emitter has on
        self.token, self.sock, self.lock = b"pretend".ljust(32, b"\0"), None, threading.Lock()
        self.session, self.seq, self.born, self.frames = int(time.time()) & 0xffffffff, 0, time.monotonic(), 0

    def ms(self) -> int:
        return int(1000 * (time.monotonic() - self.born)) + 60000

    def send(self, kind: int, payload: bytes):
        with self.lock:
            self.seq += 1
            self.sock.sendall(wire.HEADER.pack(b"RR", wire.VERSION, kind, len(payload), int(self.id, 16), self.session, self.seq, self.ms()) + payload)

    def listen(self):
        """The PC's commands: wheel speeds with a lease, STOP, and the rest, which a pretend robot can ignore."""
        metres = math.pi * self.profile.wheel_diameter_m
        while True:
            *_, size, _, _, _, _ = wire.HEADER.unpack(wire.read_exact(self.sock, wire.HEADER.size))
            payload = wire.read_exact(self.sock, size)
            if payload[0] == wire.DRIVE_SPEED and size == wire.SPEED_DATA.size:
                _, left, right, lease, _ = wire.SPEED_DATA.unpack(payload)
                if self.profile.swap_sides:
                    left, right = right, left
                self.want = (left / self.profile.counts_per_rev_left * metres, right / self.profile.counts_per_rev_right * metres)
                self.lease_until = time.monotonic() + lease / 1000
            elif payload[0] in (wire.STOP, wire.DRIVE):
                self.want = (0.0, 0.0)

    def watch_emitter(self):
        while True:
            try:
                with urllib.request.urlopen(self.web + "/api/emitter", timeout=1) as reply:
                    self.lit = json.load(reply)["on"]
            except (OSError, ValueError, KeyError):
                self.lit = []
            time.sleep(0.1)

    def tof(self, sensor: int, seq: int) -> bytes:
        mount = self.profile.tof_mounts[sensor]
        x, y, heading = self.pose
        c, sn = math.cos(heading), math.sin(heading)
        eye = np.array([x + c * mount.x_m - sn * mount.y_m, y + sn * mount.x_m + c * mount.y_m, mount.z_m])
        v = np.array([ray for ray, _ in zone_rays(mount, 8)])
        world_v = np.stack([c * v[:, 0] - sn * v[:, 1], sn * v[:, 0] + c * v[:, 1], v[:, 2]], axis=1)
        scale = np.linalg.norm(v, axis=1)
        reach = self.world.cast(np.repeat(eye[None], 64, axis=0), world_v / scale[:, None])
        depth = reach / scale * 1000 * (1 + self.rng.normal(0, 0.006, 64)) + self.rng.normal(0, 1.5, 64)
        amb = 12 + 8 * self.rng.random(64) + self.rng.normal(0, 3, 64) + 250 * np.exp(-reach / 0.08)
        R, step = np.array(rotation(mount)), math.radians(FOV_DEG / 8)
        rows, cols = np.divmod(np.arange(64), 8)
        light = np.zeros(64)
        for k in self.lit:
            if k >= len(self.led_at):
                continue
            to = self.led_at[k] - eye
            far = float(np.linalg.norm(to))
            seen = self.world.cast(eye[None], (to / far)[None], np.array([far]))[0] >= far - 0.004
            facing = max(0.0, float(-(to / far) @ self.led_out[k]))
            body = np.array([c * to[0] + sn * to[1], -sn * to[0] + c * to[1], to[2]]) @ R
            if not seen or body[0] <= 0.01:
                continue
            row, col = math.atan2(body[1], body[0]) / step + 3.5, 3.5 - math.atan2(body[2], body[0]) / step
            light += synthetic.LED_KCPS_M2 * facing / far ** 2 * np.exp(-((rows - row) ** 2 + (cols - col) ** 2) / (2 * synthetic.BLOB_ZONES ** 2))
        blind = (light > 1000) & (self.rng.random(64) < 0.4)
        head = wire.TOF_HEADER.pack(0, 0, seq, self.ms(), 0, 64, 1, 0, 0, 0, 0, 0, 0, 0, 10, 0)
        zones = b"".join(wire.TOF_ZONE.pack(int(max(0, a)), 3840, 0 if b else 1) for a, b in zip(amb + light, blind))
        targets = b"".join(wire.TOF_TARGET.pack(200, 2, int(min(max(d, 0), 30000)), 255 if b else 5, 40) for d, b in zip(depth, blind))
        return bytes([sensor]) + head + zones + targets

    def run(self, port: int):
        try:
            request = urllib.request.Request(self.web + "/api/vine", json.dumps(dict(layout=self.layout)).encode(),
                                             {"Content-Type": "application/json"})
            urllib.request.urlopen(request, timeout=2).read()
            print("the vine's layout, true places included, is saved through the page")
        except OSError as error:
            print(f"could not save the vine's layout ({error}): is the server at {self.web}?")
        self.sock = socket.create_connection(("127.0.0.1", port))
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.send(wire.HELLO, wire.HELLO_DATA.pack(15, self.token, b"pretend robot".ljust(48, b"\0")))
        threading.Thread(target=self.listen, daemon=True).start()
        threading.Thread(target=self.watch_emitter, daemon=True).start()
        p, metres = self.profile, math.pi * self.profile.wheel_diameter_m
        board = Rotation.from_matrix([[0, 0, 1], [1, 0, 0], [0, 1, 0]])     # the IMU board on edge: its x, y, z are the robot's left, up, forward
        speed, imu_seq, now = [0.0, 0.0], 0, time.monotonic()
        due = dict(state=now, imu=now)      # 20 Hz, 50 Hz
        threading.Thread(target=self.range, daemon=True).start()
        print(f"{p.name} (pretend) connected; LEDs at", [led["xy"] for led in self.layout["leds"]])
        while True:
            time.sleep(STEP_S)
            before, now = now, time.monotonic()
            dt = min(0.5, now - before)     # a busy PC holds this loop up: the robot it pretends to be drove on meanwhile
            want = self.want if now < self.lease_until else (0.0, 0.0)         # the lease ran out: the wheels stop by themselves
            for i in (0, 1):                # the speed loop gets there in a few hundredths of a second
                speed[i] += (want[i] - speed[i]) * min(1.0, dt / 0.03)
                self.driven[i] += speed[i] * dt
            forward, rate = (speed[0] + speed[1]) / 2, (speed[1] - speed[0]) / p.track_width_m
            self.pose[0] += forward * dt * math.cos(self.pose[2])
            self.pose[1] += forward * dt * math.sin(self.pose[2])
            self.pose[2] += rate * dt
            if now >= due["state"]:
                due["state"] += 0.05
                counts = [int(round(d / metres * cpr)) * sign for d, cpr, sign in
                          zip(self.driven, (p.counts_per_rev_left, p.counts_per_rev_right), (p.encoder_sign_left, p.encoder_sign_right))]
                if p.swap_sides:
                    counts.reverse()
                self.send(wire.STATE, wire.STATE_DATA.pack(counts[0], counts[1], 0, 0, -50, 3, 240000, self.frames))
            if now >= due["imu"]:
                due["imu"] += 0.02
                imu_seq += 1
                quat = (Rotation.from_euler("z", p.imu_yaw_sign * self.pose[2]) * board).as_quat()
                gyro, accel = self.rng.normal(0, 0.002, 3) + [0, rate, 0], self.rng.normal(0, 0.03, 3) + [0, 9.81, 0]
                self.send(wire.IMU, wire.IMU_DATA.pack(imu_seq, *quat, *gyro, *accel, 3))

    def range(self):
        """The ToF frames, in a thread of their own: each sensor ten times a second, one after the other."""
        due = [time.monotonic() + 0.033 * k for k in (1, 2, 3)]
        while True:
            sensor = min((0, 1, 2), key=lambda k: due[k])
            time.sleep(max(0.0, due[sensor] - time.monotonic()))
            due[sensor] = max(due[sensor] + 0.1, time.monotonic() - 0.1)       # behind by more than a frame: skip, do not bunch
            self.frames += 1
            try:
                self.send(wire.TOF, self.tof(sensor, self.frames))
            except OSError:
                return


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=wire.PORT, help="the port robots dial")
    ap.add_argument("--web", default="http://127.0.0.1:8000", help="the page's address, to ask which LEDs are on")
    ap.add_argument("--leds", type=int, default=6)
    ap.add_argument("--id", default="68b639d9b4dc", help="the chip ID it takes: a calibrated robot's, so a mission drives it")
    a = ap.parse_args()
    try:
        Pretend(a).run(a.port)
    except (OSError, ConnectionError) as error:
        raise SystemExit(f"link closed: {error}")


if __name__ == "__main__":
    main()
