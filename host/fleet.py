"""PC side of the robot link. Python standard library only.

Robots dial in over TCP; Fleet welcomes them, keeps the latest reading of every
sensor, and sends drive commands. Packets are listed in firmware/include/packets.h;
change both files together. The firmware stops the motors by itself when a drive
lease runs out, so a dead PC or a lost link cannot leave a robot driving.
"""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
import json
import math
from pathlib import Path
import socket
import struct
import threading
import time

from host.profiles import Profile, profile_for

ROOT = Path(__file__).resolve().parents[1]      # the repository

PORT = 7447
VERSION = 1
HEADER = struct.Struct("<2sBBHQIII")
HELLO_DATA = struct.Struct("<I32s48s")
STATE_DATA = struct.Struct("<iibbbBII")
ACK_DATA = struct.Struct("<IB")
COMMAND_DATA = struct.Struct("<BbbH32s")
SPEED_DATA = struct.Struct("<BhhH32s")
CONFIG_DATA = struct.Struct("<B32sbbbbfffB")
IMU_DATA = struct.Struct("<I10fB")
TOF_HEADER = struct.Struct("<BBIIbBBBBBBBBBBB")
TOF_ZONE = struct.Struct("<IIB")
TOF_TARGET = struct.Struct("<IHhBB")
HELLO, STATE, TOF, ACK, COMMAND, LOG, IMU = range(1, 8)
WELCOME, DRIVE, STOP, DRIVE_SPEED, CONFIG, SENSORS = range(6)
MOTORS, ENCODERS, TOF_SENSOR, IMU_SENSOR = 1, 2, 4, 8
ACK_NAMES = {1: "invalid", 2: "expired", 3: "unauthorized", 4: "motors unavailable"}
MAX_PAYLOAD = 4096

LEASE_MS = 300          # the firmware accepts 50..350
DRIVE_HOLD_S = 0.3      # drive() must be repeated within this or the robot gets a STOP
TICK_S = 0.1
KEEPALIVE_S = 1.0       # the firmware drops the link after 5 s of silence
READ_TIMEOUT_S = 3.0
ACTIVE_S = 1.0          # a sensor counts as active if it reported this recently
MAX_PWM = 85            # raw drive only
MAX_SPEED_MPS = 0.15    # any wheel, under the speed loop
KFF, KP, KI = 0.02, 0.01, 0.05
LOG_LINES = 50


class WireError(ValueError):
    pass


def unpack_state(payload: bytes) -> dict:
    if len(payload) != STATE_DATA.size:
        raise WireError("invalid state size")
    left, right, pwm_l, pwm_r, rssi, flags, heap, tof_seq = STATE_DATA.unpack(payload)
    return dict(encoder_left=left, encoder_right=right, pwm_left=pwm_l, pwm_right=pwm_r, rssi_dbm=rssi,
                sensor_online=bool(flags & 1), streaming=bool(flags & 2), free_heap_bytes=heap, tof_seq=tof_seq)


def unpack_imu(payload: bytes) -> dict:
    if len(payload) != IMU_DATA.size:
        raise WireError("invalid IMU size")
    seq, *values, accuracy = IMU_DATA.unpack(payload)
    return dict(seq=seq, quat=values[:4], gyro_rads=values[4:7], accel_ms2=values[7:10], accuracy=accuracy)


def unpack_tof(payload: bytes) -> dict:
    """Sensor index, then the ranging frame encoded in firmware/src/sensors.cpp. Per-target fields are [zone][target]."""
    if len(payload) < 1 + TOF_HEADER.size:
        raise WireError("short ToF frame")
    head = TOF_HEADER.unpack_from(payload, 1)
    seq, millis, zones, targets, tag_size = head[2], head[3], head[5], head[6], head[15]
    start = 1 + TOF_HEADER.size + tag_size
    target_start = start + zones * TOF_ZONE.size
    if zones not in (16, 64) or targets < 1 or len(payload) != target_start + zones * targets * TOF_TARGET.size:
        raise WireError("invalid ToF frame size")
    amb, spads, ntgt = zip(*TOF_ZONE.iter_unpack(payload[start:target_start]))
    rows = list(TOF_TARGET.iter_unpack(payload[target_start:]))
    field = lambda i: [[row[i] for row in rows[z * targets:(z + 1) * targets]] for z in range(zones)]  # noqa: E731
    return dict(sensor=payload[0], seq=seq, esp_millis=millis, ranging_hz=head[14], resolution=zones,
                targets_per_zone=targets, amb=list(amb), spads=list(spads), ntgt=list(ntgt), sig=field(0),
                sigma=field(1), dist=field(2), status=field(3), refl=field(4))


def read_exact(sock: socket.socket, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError("closed")
        data += chunk
    return bytes(data)


def read_packet(sock: socket.socket):
    magic, version, kind, size, robot_id, session, seq, uptime = HEADER.unpack(read_exact(sock, HEADER.size))
    if magic != b"RR" or version != VERSION or not HELLO <= kind <= IMU or size > MAX_PAYLOAD:
        raise WireError("invalid header")
    return kind, robot_id, session, seq, uptime, read_exact(sock, size)


def new_path(folder: Path, suffix: str) -> Path:
    """A new file in `folder` named by the local date and time, month_day_HHMM: 11_16_2140.jsonl.
    A second one in the same minute is 11_16_2140_2.jsonl, and so on."""
    now = datetime.now()
    stem = f"{now.month}_{now.day}_{now:%H%M}"
    folder.mkdir(parents=True, exist_ok=True)
    path, n = folder / f"{stem}{suffix}", 1
    while path.exists() or path.with_name(path.name + ".gz").exists():
        n += 1
        path = folder / f"{stem}_{n}{suffix}"
    return path


class Capture:
    """JSONL file in data/runs/; analysis/replay.py builds maps from these."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path, self.file, self.lock = path, path.open("a", encoding="utf-8"), threading.Lock()

    def write(self, **record):
        line = json.dumps(dict(host_time=time.time(), **record), separators=(",", ":"))
        with self.lock:
            self.file.write(line + "\n")

    def close(self):
        with self.lock:
            self.file.close()


class Robot:
    def __init__(self, sock, address, robot_id: int, session: int, payload: bytes, fleet):
        capabilities, self.token, build = HELLO_DATA.unpack(payload)
        self.sock, self.address, self.fleet = sock, address, fleet
        self.number, self.session, self.capabilities = robot_id, session, capabilities
        self.id = f"{robot_id:012x}"
        self.profile: Profile = profile_for(self.id)
        self.build = build.split(b"\0", 1)[0].decode("utf-8", "replace")
        self.lock = threading.Lock()
        self.seq = 0
        self.state_uptime = None
        self.state = None
        self.state_at = 0.0
        self.tof = {}        # sensor index -> (frame, time)
        self.imu = None
        self.imu_at = 0.0
        self.logs = []
        self.motion = None   # (op, left, right) in driver channels, repeated until drive_until
        self.drive_until = 0.0
        self.keepalive_at = 0.0

    def send(self, op: int, left: int = 0, right: int = 0, lease_ms: int = 0, uptime: int | None = None):
        data = SPEED_DATA if op == DRIVE_SPEED else COMMAND_DATA
        self.send_payload(data.pack(op, left, right, lease_ms, self.token), uptime)
        if self.fleet.capture:
            self.fleet.capture.write(robot_id=self.id, session_id=self.session, event="tx", op=op, left=left,
                                     right=right, lease_ms=lease_ms, seq=self.seq)

    def send_payload(self, command: bytes, uptime: int | None = None):
        with self.lock:
            self.seq += 1
            uptime = self.state_uptime or 0 if uptime is None else uptime
            header = HEADER.pack(b"RR", VERSION, COMMAND, len(command), self.number, self.session, self.seq, uptime)
            self.sock.sendall(header + command)

    def send_config(self):
        """The speed loop's signs and gains, in driver channel order. A reboot forgets them."""
        p = self.profile
        motor, encoder = (p.motor_sign_left, p.motor_sign_right), (p.encoder_sign_left, p.encoder_sign_right)
        if p.swap_sides:
            motor, encoder = motor[::-1], encoder[::-1]
        self.send_payload(CONFIG_DATA.pack(CONFIG, self.token, *motor, *encoder, KFF, KP, KI, p.min_pwm))

    def receive(self, kind: int, uptime: int, payload: bytes) -> dict | None:
        now = time.monotonic()
        if kind == STATE:
            state = unpack_state(payload)
            if self.profile.swap_sides:
                for a, b in (("encoder_left", "encoder_right"), ("pwm_left", "pwm_right")):
                    state[a], state[b] = state[b], state[a]
            self.state, self.state_at, self.state_uptime = state, now, uptime
            return state
        if kind == TOF:
            frame = unpack_tof(payload)
            self.tof[frame["sensor"]] = frame, now
            return frame
        if kind == IMU:
            self.imu, self.imu_at = unpack_imu(payload), now
            return self.imu
        if kind == LOG:
            self.add_log(payload.decode("utf-8", "replace"))
            return dict(text=self.logs[-1])
        if kind == ACK:
            seq, result = ACK_DATA.unpack(payload)
            if result:
                self.add_log(f"command {seq} refused: {ACK_NAMES.get(result, result)}")
            return dict(seq=seq, result=result)
        return None

    def add_log(self, text: str):
        self.logs = (self.logs + [text])[-LOG_LINES:]

    def tick(self, now: float):
        motion = self.motion     # read once: another thread may clear it
        if motion:
            if now < self.drive_until and self.state_uptime is not None:
                self.send(*motion, LEASE_MS)
            else:
                self.motion = None
                self.send(STOP)
        if now >= self.keepalive_at:
            self.keepalive_at = now + KEEPALIVE_S
            self.send(SENSORS, 1)

    def sensors(self, now: float) -> list[dict]:
        """Everything this robot should have, marked active if it is reporting."""
        items = [dict(key=f"tof{i}", label=f"ToF {'ABC'[i]}", active=i in self.tof and now - self.tof[i][1] < ACTIVE_S)
                 for i in sorted(set(self.profile.tof_mount_deg) | set(self.tof))]
        if self.profile.has_imu or self.imu:
            items.append(dict(key="imu", label="IMU", active=now - self.imu_at < ACTIVE_S))
        items.append(dict(key="encoders", label="Encoders", active=now - self.state_at < ACTIVE_S))
        return items

    def summary(self, now: float) -> dict:
        return dict(id=self.id, name=self.profile.name, address=self.address[0], build=self.build,
                    rssi_dbm=self.state and self.state["rssi_dbm"], sensors=self.sensors(now))

    def detail(self, now: float) -> dict:
        tof = {f"tof{i}": dict(resolution=frame["resolution"], dist=[z[0] for z in frame["dist"]],
                               status=[z[0] for z in frame["status"]], seq=frame["seq"])
               for i, (frame, _) in self.tof.items()}
        return dict(summary=self.summary(now), state=self.state, imu=self.imu, logs=self.logs, **tof)


class Fleet:
    def __init__(self, port: int = PORT, bind: str = "0.0.0.0", capture: Path | None = None, on_packet=None):
        self.robots: dict[str, Robot] = {}
        self.lock = threading.Lock()
        self.capture = Capture(capture) if capture else None
        self.on_packet = on_packet     # called as (robot, kind, data, uptime_ms) for every decoded packet
        self.running = True
        self.server = socket.create_server((bind, port))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()
        threading.Thread(target=self._control, daemon=True).start()

    def close(self):
        self.running = False
        for robot in self.active():
            try:
                robot.send(STOP)
            except OSError:
                pass
            robot.sock.close()
        self.server.close()
        if self.capture:
            self.capture.close()

    def active(self) -> list[Robot]:
        with self.lock:
            return sorted(self.robots.values(), key=lambda r: r.profile.name)

    def _move(self, robot: Robot, op: int, left: int, right: int):
        robot.motion = (op, right, left) if robot.profile.swap_sides else (op, left, right)
        robot.drive_until = time.monotonic() + DRIVE_HOLD_S
        robot.send(*robot.motion, LEASE_MS)

    def drive_speed(self, robot_id: str, left_mps: float, right_mps: float) -> bool:
        """Chassis wheel speeds through the firmware's speed loop. Repeat within DRIVE_HOLD_S to keep moving."""
        robot = self.robots.get(robot_id)
        if robot is None or robot.state_uptime is None:
            return False
        p = robot.profile
        cap = lambda mps: max(-MAX_SPEED_MPS, min(MAX_SPEED_MPS, mps))  # noqa: E731
        scale = 1 / (math.pi * p.wheel_diameter_m)
        self._move(robot, DRIVE_SPEED, round(cap(left_mps) * scale * p.counts_per_rev_left),
                   round(cap(right_mps) * scale * p.counts_per_rev_right))
        return True

    def drive(self, robot_id: str, left: int, right: int) -> bool:
        """Raw chassis PWM percent, for robots that cannot use the speed loop. Repeat within DRIVE_HOLD_S."""
        robot = self.robots.get(robot_id)
        if robot is None or robot.state_uptime is None:
            return False
        p = robot.profile
        self._move(robot, DRIVE, max(-MAX_PWM, min(MAX_PWM, int(left))) * p.motor_sign_left,
                   max(-MAX_PWM, min(MAX_PWM, int(right))) * p.motor_sign_right)
        return True

    def stop(self, robot_id: str):
        robot = self.robots.get(robot_id)
        if robot is not None:
            robot.motion = None
            robot.send(STOP)

    def _accept(self):
        while self.running:
            try:
                sock, address = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(sock, address), daemon=True).start()

    def _serve(self, sock: socket.socket, address):
        robot = None
        try:
            sock.settimeout(READ_TIMEOUT_S)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            kind, robot_id, session, _, uptime, payload = read_packet(sock)
            if kind != HELLO or len(payload) != HELLO_DATA.size:
                raise WireError("expected HELLO")
            robot = self._admit(sock, address, robot_id, session, payload, uptime)
            while self.running:
                kind, _, _, seq, uptime, payload = read_packet(sock)
                data = robot.receive(kind, uptime, payload)
                if self.capture and data is not None:
                    self.capture.write(robot_id=robot.id, session_id=session, event="rx", kind=kind, seq=seq,
                                       uptime_ms=uptime, data=data)
                if self.on_packet and data is not None:
                    self.on_packet(robot, kind, data, uptime)
        except (OSError, ValueError, struct.error) as error:
            print(f"{robot.profile.name if robot else address[0]}: link closed ({error})", flush=True)
        finally:
            sock.close()
            with self.lock:
                if robot and self.robots.get(robot.id) is robot:
                    del self.robots[robot.id]

    def _admit(self, sock, address, robot_id, session, payload, uptime) -> Robot:
        robot = Robot(sock, address, robot_id, session, payload, self)
        with self.lock:
            old = self.robots.get(robot.id)
            self.robots[robot.id] = robot    # a reboot reconnects before the old socket times out
        if old:
            old.sock.close()
        robot.send(WELCOME, uptime=uptime)
        if robot.profile.speed_control:
            robot.send_config()
        print(f"{robot.profile.name} connected from {address[0]} ({robot.build})", flush=True)
        if self.capture:
            self.capture.write(robot_id=robot.id, session_id=session, event="hello", build=robot.build,
                               capabilities=robot.capabilities, calibration=robot.profile.version,
                               profile=asdict(robot.profile))
        return robot

    def _control(self):
        while self.running:
            now = time.monotonic()
            for robot in self.active():
                try:
                    robot.tick(now)
                except OSError:
                    pass     # its reader thread sees the same failure and drops the robot
            time.sleep(TICK_S)
