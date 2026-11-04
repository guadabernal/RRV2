"""A pretend robot that speaks the real TCP protocol, for trying the test page without
hardware. It drives around a 2 x 1.5 m box; ToF, IMU and encoders follow its motion.
It also obeys the firmware's rules: drive leases, stale commands, STOP on bad packets.
"""
from __future__ import annotations

import math
import socket
import struct
import threading
import time

from fleet import (ACK, ACK_DATA, COMMAND, COMMAND_DATA, DRIVE, HEADER, HELLO, HELLO_DATA, IMU, IMU_DATA, LOG, SENSORS,
                   STATE, STATE_DATA, STOP, TOF, TOF_HEADER, TOF_TARGET, TOF_ZONE, VERSION, WELCOME, read_exact)

BOX_X, BOX_Y = 1.0, 0.75     # half sizes in metres
FOV = math.radians(45)
SPEED_AT_100 = 0.4           # m/s
TRACK = 0.06
COUNTS_PER_M = 3100 / (math.pi * 0.062)
MAX_COMMAND_AGE_MS = 500


def wall_distance(x, y, angle):
    """Distance from (x, y) along `angle` to the walls of the box."""
    dx, dy = math.cos(angle), math.sin(angle)
    tx = (BOX_X * math.copysign(1, dx) - x) / dx if abs(dx) > 1e-9 else math.inf
    ty = (BOX_Y * math.copysign(1, dy) - y) / dy if abs(dy) > 1e-9 else math.inf
    return min(tx, ty)


class FakeRobot:
    def __init__(self, chip_id: str, port: int, host: str = "127.0.0.1", tof_mount_deg=(25.0, 0.0, -25.0), imu=True,
                 swap_sides=False):
        self.number = int(chip_id, 16)
        self.host, self.port, self.mounts, self.has_imu, self.swap_sides = host, port, tof_mount_deg, imu, swap_sides
        self.session = 0x1234
        self.token = b"0123456789abcdef0123456789abcdef"
        self.running = True
        self.sensors_on = False
        self.welcomed = False
        self.pwm = [0, 0]
        self.lease_until = 0.0
        self.x = self.y = self.heading = 0.0
        self.encoder = [0.0, 0.0]
        self.seq = self.tof_seq = self.imu_seq = 0
        self.started = time.monotonic()
        self.sock = None
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def uptime(self) -> int:
        return int((time.monotonic() - self.started) * 1000)

    def send(self, kind: int, payload: bytes):
        self.seq += 1
        self.sock.sendall(HEADER.pack(b"RR", VERSION, kind, len(payload), self.number, self.session, self.seq,
                                      self.uptime()) + payload)

    def close(self):
        self.running = False
        if self.sock:
            self.sock.close()

    def run(self):
        self.sock = socket.create_connection((self.host, self.port))
        caps = 1 | 2 | 4 | (8 if self.has_imu else 0)
        self.send(HELLO, HELLO_DATA.pack(caps, self.token, b"fake robot"))
        threading.Thread(target=self.listen, daemon=True).start()
        last, last_tof, last_imu = time.monotonic(), 0.0, 0.0
        try:
            while self.running:
                time.sleep(0.05)
                now = time.monotonic()
                self.step(now - last, now)
                last = now
                if not self.welcomed:
                    continue
                self.send(STATE, STATE_DATA.pack(int(self.encoder[0]), int(self.encoder[1]), self.pwm[0], self.pwm[1],
                                                 -48, 3 if self.sensors_on else 1, 200000, self.tof_seq))
                if self.sensors_on and self.has_imu and now - last_imu >= 0.02:
                    last_imu = now
                    self.send_imu()
                if self.sensors_on and now - last_tof >= 0.1:
                    last_tof = now
                    for sensor in range(len(self.mounts)):
                        self.send(TOF, self.tof_frame(sensor))
        except OSError:
            pass

    def listen(self):
        try:
            while self.running:
                head = HEADER.unpack(read_exact(self.sock, HEADER.size))
                _, _, kind, size, _, _, seq, uptime = head
                payload = read_exact(self.sock, size)
                if kind == COMMAND:
                    self.command(seq, uptime, payload)
        except (OSError, struct.error):
            self.pwm = [0, 0]

    def command(self, seq, uptime, payload):
        op, left, right, lease, token = COMMAND_DATA.unpack(payload)
        result = 0
        if token != self.token:
            result = 3
        elif op == WELCOME:
            self.welcomed = True
            self.pwm = [0, 0]
        elif op == SENSORS:
            self.sensors_on = bool(left)
        elif op == DRIVE:
            if not 50 <= lease <= 350 or abs(left) > 100 or abs(right) > 100:
                result = 1
            elif (self.uptime() - uptime) & 0xFFFFFFFF > MAX_COMMAND_AGE_MS:
                result = 2
            else:
                self.pwm, self.lease_until = [left, right], time.monotonic() + lease / 1000
        elif op == STOP:
            self.pwm = [0, 0]
        else:
            result = 1
        if result:
            self.pwm = [0, 0]
        self.send(ACK, ACK_DATA.pack(seq, result))

    def step(self, dt: float, now: float):
        if now >= self.lease_until:
            self.pwm = [0, 0]
        channels = [p / 100 * SPEED_AT_100 for p in self.pwm]
        left, right = reversed(channels) if self.swap_sides else channels
        forward, turn = (left + right) / 2, (right - left) / TRACK
        self.heading += turn * dt
        x = self.x + forward * dt * math.cos(self.heading)
        y = self.y + forward * dt * math.sin(self.heading)
        if abs(x) < BOX_X - 0.08 and abs(y) < BOX_Y - 0.08:
            self.x, self.y = x, y
        self.encoder[0] += channels[0] * dt * COUNTS_PER_M
        self.encoder[1] += channels[1] * dt * COUNTS_PER_M

    def send_imu(self):
        self.imu_seq += 1
        half = self.heading / 2
        quat = (0.0, 0.0, math.sin(half), math.cos(half))
        left, right = reversed(self.pwm) if self.swap_sides else self.pwm
        gyro_z = (right - left) / 100 * SPEED_AT_100 / TRACK
        self.send(IMU, IMU_DATA.pack(self.imu_seq, *quat, 0.0, 0.0, gyro_z, 0.0, 0.0, 9.81, 3))

    def tof_frame(self, sensor: int) -> bytes:
        """Same layout as encodeFrame in main/src/sensors.cpp, with rows running horizontally."""
        self.tof_seq += 1
        n = 8
        mount = math.radians(self.mounts[sensor])
        head = TOF_HEADER.pack(1, 1, self.tof_seq, self.uptime(), -128, n * n, 1, 0, 0, 0, 5, 1, 0, 0, 10, 0)
        zones, targets = b"", b""
        for zone in range(n * n):
            row, col = divmod(zone, n)
            azimuth = (row - (n - 1) / 2) * FOV / n
            elevation = ((n - 1) / 2 - col) * FOV / n
            distance = wall_distance(self.x, self.y, self.heading + mount + azimuth) / max(0.3, math.cos(elevation))
            valid = col < n - 3 and distance < 3.5
            zones += TOF_ZONE.pack(10, 1000, 1 if valid else 0)
            targets += TOF_TARGET.pack(500, 5, int(distance * 1000), 5 if valid else 255, 40)
        return bytes([sensor]) + head + zones + targets
