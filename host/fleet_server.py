#!/usr/bin/env python3
"""LAN fleet server, capture recorder and waypoint controller (1–4 robots).

Run `python host/fleet_server.py --demo` for the native live GUI with two
simulated TCP robots, or see docs/WIFI_FLEET.md for physical robots.
"""
from __future__ import annotations

import argparse
import asyncio
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hmac
import json
import math
import os
from pathlib import Path
import re
import socket
import time
import uuid

import fleet_protocol as wire
from fleet_explore import ExploreConfig, Explorer, config_for, sector_ranges_mm
from fleet_map import LiveMap, MapConfig
from fleet_navigation import counts_per_second, to_channels, to_chassis, wheel_speeds, yaw_from_quat, Odometry, Profile, Waypoint, guide

DEMO_TOKEN = "0" * 32
ROOT = Path(__file__).resolve().parents[1]


def load_profiles(path: Path | None) -> dict[str, Profile]:
    if path is None:
        return {}
    data = json.loads(path.read_text())
    if not isinstance(data, dict) or set(data) != {"robots"} or not isinstance(data["robots"], dict):
        raise ValueError("fleet config must contain a robots object")
    profiles = {}
    for key, values in data["robots"].items():
        if not re.fullmatch(r"[0-9a-fA-F]{12,16}", key) or int(key, 16) == 0:
            raise ValueError(f"replace {key!r} with the chip ID shown in the GUI or USB banner")
        normalized = wire.robot_key(int(key, 16))
        if normalized in profiles:
            raise ValueError(f"duplicate robot ID {key}")
        profiles[normalized] = Profile(**values)
    return profiles


OP_NAMES = ("WELCOME", "DRIVE", "STOP", "DRIVE_SPEED", "CONFIG", "SENSORS")


class Recorder:
    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.path = directory / f"fleet_{stamp}_{uuid.uuid4().hex[:8]}.jsonl"
        self.file = self.path.open("x", encoding="utf-8")
        self.count = 0

    def write(self, robot_id: str, event: str, **data):
        record = dict(host_time=time.time(), robot_id=robot_id, event=event, **data)
        self.file.write(json.dumps(record, allow_nan=False, separators=(",", ":")) + "\n")
        self.file.flush()
        self.count += 1

    def close(self):
        self.file.close()


@dataclass
class Session:
    robot_id: int
    session_id: int
    writer: asyncio.StreamWriter
    profile: Profile
    capabilities: int
    firmware: str
    peer: str
    rx_seq: int
    uptime_ms: int
    odom: Odometry = field(init=False)
    ready: bool = False
    connected: bool = True
    last_state_at: float = 0
    last_tof_at: float = 0
    tofs: dict = field(default_factory=dict)          # sensor index -> latest decoded frame
    tof_at: dict = field(default_factory=dict)        # sensor index -> monotonic time
    last_drive_at: float = 0
    tx_seq: int = 0
    pending: dict = field(default_factory=dict)
    state: dict = field(default_factory=dict)
    tof: dict | None = None
    imu: dict | None = None
    imu_yaw: float | None = None
    imu_gap_s: float = 1.0       # smoothed interval between IMU packets; the heading is fused only at full rate
    yaw_rate: float = 0.0        # chassis turn rate from consecutive IMU yaws, rad/s, left positive (0 without a fresh IMU)
    last_imu_at: float = 0
    imu_count: int = 0
    goal: Waypoint | None = None
    explorer: Explorer | None = None
    resume_explore: ExploreConfig | None = None   # exploration to restart once this reconnected session is ready
    resume_sensors: bool = False   # the previous session had the sensors running: ask again once welcomed
    manual: dict | None = None   # WASD drive: forward m/s, turn rad/s, keep-alive deadline; expires by itself
    map: LiveMap | None = None
    status: str = "handshake"
    last_command: str = ""
    speed_mode: bool = False     # firmware accepted this profile's CONFIG; guide with DRIVE_SPEED
    sensors_on: bool = False     # the robot has been asked to run its sensors (idle otherwise)
    sensors_control: bool = True # firmware understands SENSORS (older builds stream whenever connected)
    last_change: list = field(default_factory=lambda: [time.monotonic()] * 2)
    trajectory: deque = field(default_factory=lambda: deque(maxlen=300))
    samples: deque = field(default_factory=lambda: deque(maxlen=40))
    packets: int = 0
    sequence_gaps: int = 0
    controller: asyncio.Task | None = None

    def __post_init__(self):
        self.odom = Odometry(self.profile)
        if self.profile.calibrated:
            self.map = LiveMap(MapConfig())

    @property
    def key(self):
        return wire.robot_key(self.robot_id)


class FleetServer:
    def __init__(self, token: str, profiles: dict[str, Profile] | None = None,
                 capture_dir: Path = ROOT / "data", max_robots: int = 4):
        if not re.fullmatch(r"[0-9a-fA-F]{32}", token):
            raise ValueError("RRV2_FLEET_TOKEN must be exactly 32 hex characters")
        if not 1 <= max_robots <= 4:
            raise ValueError("max_robots must be between 1 and 4")
        self.token = token.encode("ascii")
        self.profiles = profiles or {}
        self.max_robots = max_robots
        self.sessions: dict[str, Session] = {}
        self.recorder = Recorder(capture_dir)
        self.events = deque(maxlen=40)
        self.listener = None
        self.handlers = set()
        self.closing = False
        self.address = ""

    async def start(self, bind: str = "0.0.0.0", port: int = 7447):
        self.listener = await asyncio.start_server(self._accept, bind, port, limit=8192, backlog=8)
        self.port = self.listener.sockets[0].getsockname()[1]
        self.address = f"{bind}:{self.port}"

    def event(self, session: Session, text: str):
        self.events.append(f"{session.profile.name} [{session.key}]: {text}")
        self.recorder.write(session.key, "event", session_id=session.session_id, text=text)

    async def _send(self, s: Session, op: int, left=0, right=0, purpose=""):
        if not s.connected:
            raise ConnectionError("robot disconnected")
        if len(s.pending) >= 8:
            raise ConnectionError("command acknowledgment backlog")
        s.tx_seq = (s.tx_seq + 1) & 0xFFFFFFFF
        p = s.profile
        # Chassis sides -> driver channels, for the drive commands only (SENSORS carries a flag in byte 1).
        ch_left, ch_right = to_channels(p, left, right) if op in (wire.DRIVE, wire.DRIVE_SPEED) else (left, right)
        if op == wire.DRIVE_SPEED:
            payload = wire.pack_speed(ch_left, ch_right, 300, self.token)
        elif op == wire.CONFIG:
            motor = to_channels(p, p.motor_sign_left, p.motor_sign_right)
            enc = to_channels(p, p.encoder_sign_left, p.encoder_sign_right)
            payload = wire.pack_config(self.token, *motor, *enc, p.kff, p.kp, p.ki, p.min_pwm)
        else:
            payload = wire.COMMAND_DATA.pack(op, ch_left, ch_right, 300, self.token)
        packet = wire.Packet(wire.COMMAND, s.robot_id, s.session_id, s.tx_seq, s.uptime_ms, payload)
        s.pending[s.tx_seq] = (op, time.monotonic(), purpose)
        s.last_command = f"{OP_NAMES[op]} #{s.tx_seq} ({left}, {right}) — waiting for ACK"
        # Tokens are never written to disk or displayed in snapshots.
        self.recorder.write(s.key, "tx", session_id=s.session_id, seq=s.tx_seq,
                            uptime_ms=s.uptime_ms, op=op, left=left, right=right,
                            unit="cps" if op == wire.DRIVE_SPEED else "pwm", lease_ms=300, purpose=purpose)
        s.writer.write(packet.encode())
        await asyncio.wait_for(s.writer.drain(), .2)

    async def _accept(self, reader, writer):
        task = asyncio.current_task()
        s = None
        if self.closing or len(self.handlers) >= 8:
            writer.close()
            return
        self.handlers.add(task)
        try:
            first = await wire.read_packet(reader)
            if first.kind != wire.HELLO or len(first.payload) != wire.HELLO_DATA.size:
                raise wire.WireError("expected HELLO")
            capabilities, token, firmware = wire.HELLO_DATA.unpack(first.payload)
            if not hmac.compare_digest(token, self.token):
                raise wire.WireError("invalid fleet token")
            key = wire.robot_key(first.robot_id)
            if key in self.sessions and self.sessions[key].connected:
                raise wire.WireError(f"duplicate active robot ID {key}")
            if sum(x.connected for x in self.sessions.values()) >= self.max_robots:
                raise wire.WireError("fleet is full")
            # Keep bounded history even if many previously unknown IDs connect.
            if len(self.sessions) >= 16 and key not in self.sessions:
                oldest = next((k for k, value in self.sessions.items() if not value.connected), None)
                if oldest:
                    del self.sessions[oldest]
            old = self.sessions.get(key)
            s = Session(first.robot_id, first.session_id, writer,
                        self.profiles.get(key, Profile(name=f"Robot {key[-6:]}")), capabilities,
                        firmware.rstrip(b"\0").decode("utf-8", errors="replace"),
                        writer.get_extra_info("peername")[0], first.seq, first.uptime_ms)
            # A robot back within a minute without rebooting (its uptime kept counting) has
            # not moved much: the lease stopped its motors. Its odometry, map and exploration
            # carry over, so a Wi-Fi hiccup does not end a run or wipe a map.
            carried = old is not None and not old.connected and old.last_state_at and \
                time.monotonic() - old.last_state_at < 60 and first.uptime_ms >= old.uptime_ms
            if carried:
                s.odom, s.map, s.trajectory = old.odom, old.map, old.trajectory
                s.odom.previous = s.odom.previous_yaw = None   # re-anchor on the first packet: the gap is longer than one step
                s.resume_explore = old.explorer.cfg if old.explorer else None
                s.resume_sensors = old.sensors_on
            self.sessions[key] = s
            writer.get_extra_info("socket").setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.recorder.write(key, "hello", session_id=s.session_id, seq=first.seq,
                                uptime_ms=first.uptime_ms, capabilities=capabilities,
                                firmware=s.firmware, peer=s.peer, profile=asdict(s.profile))
            self.event(s, "reconnected; odometry and map carried over" + (", exploration resuming" if s.resume_explore else "")
                       if carried else "connected; local odometry origin reset")
            await self._send(s, wire.WELCOME)
            s.controller = asyncio.create_task(self._controller(s))
            while not self.closing:
                packet = await wire.read_packet(reader, 1.0)
                if packet.robot_id != s.robot_id or packet.session_id != s.session_id:
                    raise wire.WireError("packet identity/session changed")
                if not wire.newer(packet.seq, s.rx_seq):
                    raise wire.WireError("replayed/out-of-order packet")
                gap = ((packet.seq - s.rx_seq) & 0xFFFFFFFF) - 1
                s.sequence_gaps += gap
                s.rx_seq = packet.seq
                s.packets += 1
                await self._receive(s, packet)
        except (OSError, ValueError, asyncio.TimeoutError, asyncio.IncompleteReadError) as exc:
            if s:
                self.event(s, f"connection closed: {str(exc) or type(exc).__name__}")
            else:
                self.events.append(f"Connection rejected: {str(exc) or type(exc).__name__}")
        finally:
            if s:
                if s.controller:
                    s.controller.cancel()
                    await asyncio.gather(s.controller, return_exceptions=True)
                if s.connected:
                    try:
                        await self._send(s, wire.STOP, purpose="disconnect")
                    except (OSError, ValueError, asyncio.TimeoutError):
                        pass
                s.connected = s.ready = False
                s.status = "offline"
                if s.goal and s.goal.status in ("moving", "stopping"):
                    s.goal.status, s.goal.reason = "fault", "connection lost"
                self.event(s, "offline; a waypoint will not resume, an exploration resumes if the robot is back within a minute")
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), .3)
            except (OSError, asyncio.TimeoutError):
                pass
            self.handlers.discard(task)

    async def _receive(self, s: Session, packet: wire.Packet):
        now = time.monotonic()
        data = {}
        if packet.kind == wire.STATE:
            if not s.ready:
                raise wire.WireError("state before welcome ACK")
            data = to_chassis(s.profile, wire.unpack_state(packet.payload))   # chassis order from here on
            for i, name in enumerate(("encoder_left", "encoder_right")):
                if s.state.get(name) != data[name]:
                    s.last_change[i] = now
            if s.profile.calibrated and s.capabilities & wire.ENCODERS:
                # Fuse the gyro heading only from a running stream (BNO085 100 Hz, WT901 ~30 Hz over Wi-Fi):
                # the 4 Hz idle keep-alive lags too much to steer on.
                fresh = s.imu_yaw is not None and now - s.last_imu_at < .25 and s.imu_gap_s < .12
                s.odom.update(data["encoder_left"], data["encoder_right"], packet.uptime_ms, s.imu_yaw if fresh else None)
                if s.map:
                    s.map.add_pose(packet.uptime_ms, s.odom.pose.x_m, s.odom.pose.y_m, s.odom.pose.heading_rad)
            s.state = data
            s.uptime_ms = packet.uptime_ms  # command freshness is anchored to actual state samples
            s.last_state_at = now
            s.samples.append(now)
            s.trajectory.append((s.odom.pose.x_m, s.odom.pose.y_m))
            if s.goal and s.goal.status == "stopping" and not any(data[k] for k in ("pwm_left", "pwm_right")):
                if not any(op == wire.STOP for op, _, _ in s.pending.values()):
                    s.goal.status = "reached" if s.goal.error(s.odom.pose) <= s.profile.waypoint_tolerance_m else "fault"
                    s.goal.reason = "" if s.goal.status == "reached" else "coasted outside waypoint tolerance"
                    s.status = s.goal.status
                    self.event(s, f"waypoint {s.goal.status}; error {s.goal.error(s.odom.pose):.3f} m")
                    await self.set_sensors(s, False)
        elif packet.kind == wire.TOF:
            if not s.ready or not s.capabilities & wire.TOF_SENSOR:
                raise wire.WireError("unadvertised ToF stream")
            data = wire.unpack_tof(packet.payload)
            s.tofs[data["sensor"]] = data
            if s.map and s.odom.previous is not None:
                s.map.add_frame(data, packet.uptime_ms)
            s.tof_at[data["sensor"]] = now
            if data["sensor"] == 0:
                s.tof = data
            s.last_tof_at = now
        elif packet.kind == wire.IMU:
            if not s.ready or not s.capabilities & wire.IMU_SENSOR:
                raise wire.WireError("unadvertised IMU stream")
            data = wire.unpack_imu(packet.payload)
            s.imu = data
            prev_yaw, prev_at = s.imu_yaw, s.last_imu_at
            s.imu_yaw = yaw_from_quat(*data["quat"])
            if s.last_imu_at:
                s.imu_gap_s = .8 * s.imu_gap_s + .2 * min(1.0, now - s.last_imu_at)
                dt = now - prev_at
                if prev_yaw is not None and .005 < dt < .3:
                    rate = s.profile.imu_yaw_sign * math.atan2(math.sin(s.imu_yaw - prev_yaw), math.cos(s.imu_yaw - prev_yaw)) / dt
                    s.yaw_rate = .6 * s.yaw_rate + .4 * rate
            s.last_imu_at = now
            s.imu_count += 1
        elif packet.kind == wire.ACK:
            if len(packet.payload) != wire.ACK_DATA.size:
                raise wire.WireError("invalid ACK length")
            command_seq, result = wire.ACK_DATA.unpack(packet.payload)
            data = dict(command_seq=command_seq, result=result)
            pending = s.pending.pop(command_seq, None)
            if pending is None:
                raise wire.WireError("ACK references an unknown command")
            op, _, purpose = pending
            s.last_command = f"{OP_NAMES[op]} #{command_seq} — {'ACK' if result == 0 else 'ERROR ' + str(result)}"
            if result:
                if op == wire.SENSORS:
                    s.sensors_control = False
                    self.event(s, f"firmware without sensor control (code {result}); its sensors run while connected")
                elif op == wire.CONFIG:
                    s.speed_mode = False
                    self.event(s, f"firmware rejected the speed profile (code {result}); guiding with raw PWM")
                elif op in (wire.DRIVE, wire.DRIVE_SPEED):
                    await self.halt(s, f"drive rejected by firmware (code {result})", "fault")
                else:
                    raise wire.WireError(f"command {command_seq} rejected: {result}")
            elif op == wire.WELCOME:
                s.ready = True
                s.status = "idle" if s.profile.calibrated else "needs calibration"
                if s.resume_sensors:
                    s.resume_sensors = False
                    await self.set_sensors(s, True)
                if s.profile.calibrated and s.profile.speed_control and \
                        s.capabilities & (wire.MOTORS | wire.ENCODERS) == (wire.MOTORS | wire.ENCODERS):
                    await self._send(s, wire.CONFIG, purpose="profile")
            elif op == wire.CONFIG:
                s.speed_mode = True
                self.event(s, "wheel-speed control configured from the profile")
                if s.resume_explore is not None:
                    cfg, s.resume_explore = s.resume_explore, None
                    asyncio.create_task(self._resume_explore(s, cfg))
        elif packet.kind == wire.LOG:
            data = dict(text=packet.payload.decode("utf-8", errors="replace"))
            self.events.append(f"{s.key}: {data['text']}")
        else:
            raise wire.WireError("unexpected device packet type")
        self.recorder.write(s.key, "rx", session_id=s.session_id, seq=packet.seq,
                            uptime_ms=packet.uptime_ms, kind=packet.kind, data=data,
                            pose=asdict(s.odom.pose) if s.profile.calibrated else None)

    def _can_move(self, s: Session):
        if not s.connected or not s.ready or time.monotonic() - s.last_state_at > .35:
            raise ValueError(f"{s.key}: waiting for fresh telemetry")
        if not s.profile.calibrated:
            raise ValueError(f"{s.key}: calibrate the profile before moving")
        if s.capabilities & (wire.MOTORS | wire.ENCODERS) != (wire.MOTORS | wire.ENCODERS):
            raise ValueError(f"{s.key}: motors and encoders are required for waypoint control")
        if s.goal and s.goal.status in ("moving", "stopping"):
            raise ValueError(f"{s.key}: already executing a waypoint")
        if s.explorer:
            raise ValueError(f"{s.key}: already exploring")
        if s.pending:
            raise ValueError(f"{s.key}: waiting for command acknowledgment")

    def _explore_inputs(self, s: Session, cfg: ExploreConfig, now: float):
        idx = [i for i in (cfg.sensor_left, cfg.sensor_center, cfg.sensor_right) if i >= 0]   # -1 = the robot has no such sensor
        frames = dict(left=s.tofs.get(cfg.sensor_left) if cfg.sensor_left >= 0 else None,
                      center=s.tofs.get(cfg.sensor_center),
                      right=s.tofs.get(cfg.sensor_right) if cfg.sensor_right >= 0 else None)
        left = sector_ranges_mm(frames["left"], cfg)
        centre = sector_ranges_mm(frames["center"], cfg)
        right = sector_ranges_mm(frames["right"], cfg)
        if cfg.sensor_center >= 0:
            ranges = dict(front=centre[1], front_left=left[1], front_right=right[1], left=left[0], right=right[2])
        else:
            # Two angled sensors only: straight ahead is covered by their inner thirds.
            inner = [v for v in (left[2], right[0]) if v is not None]
            ranges = dict(front=min(inner) if inner else None, front_left=left[1], front_right=right[1], left=left[0], right=right[2])
        ages = tuple(now - s.tof_at[i] if i in s.tof_at else float("inf") for i in idx)
        return ranges, ages, frames

    async def explore(self, keys: list[str], config: ExploreConfig | None = None):
        """Random maze exploration on the front ToF sensors (layout from the profile); STOP ends it."""
        cfg = config
        if not keys or len(keys) != len(set(keys)):
            raise ValueError("select unique robots")
        for key in keys:
            s = self.sessions[key]
            if cfg is None:
                cfg = config_for(s.profile)
            self._can_move(s)
            if not s.capabilities & wire.TOF_SENSOR:
                raise ValueError(f"{s.key}: exploration needs the ToF sensors")
            if not s.speed_mode:
                raise ValueError(f"{s.key}: exploration needs the firmware wheel-speed loop (profile speed_control)")
        for key in keys:
            await self.set_sensors(self.sessions[key], True)
        deadline = time.monotonic() + 4.0
        while True:   # the sensors wake from sleep in a few hundred ms; wait for a fresh frame from each
            now = time.monotonic()
            stale = [k for k in keys if any(age > cfg.stale_s for age in self._explore_inputs(self.sessions[k], cfg, now)[1])]
            if not stale:
                break
            if now > deadline:
                for k in keys:
                    await self.set_sensors(self.sessions[k], False)
                raise ValueError(f"{stale[0]}: no fresh frame from every sensor the explorer uses")
            await asyncio.sleep(.1)
        now = time.monotonic()
        for key in keys:
            s = self.sessions[key]
            s.goal = None
            s.explorer = Explorer(cfg, s.profile.track_width_m, now)
            s.last_change = [now] * 2
            s.status = "exploring"
            self.event(s, "exploring: random forward / back-up / gentle turn on the front ToF sensors")
            self.recorder.write(s.key, "explore", session_id=s.session_id, config=asdict(cfg))

    async def waypoint(self, key: str, x_m: float, y_m: float):
        s = self.sessions[key]
        self._can_move(s)
        pose = s.odom.pose
        if not all(math.isfinite(v) for v in (x_m, y_m)) or not .03 <= math.hypot(x_m - pose.x_m, y_m - pose.y_m) <= 2:
            raise ValueError("waypoint must be finite and 0.03–2 m from the current local pose")
        await self.set_sensors(s, True)
        s.goal = Waypoint(x_m, y_m, time.monotonic())
        s.goal.initial_distance_m = s.goal.error(pose)
        s.last_change = [time.monotonic()] * 2
        s.status = "moving"
        self.event(s, f"waypoint accepted: ({x_m:.3f}, {y_m:.3f}) m in this robot's local frame")
        self.recorder.write(s.key, "waypoint", session_id=s.session_id, target=asdict(s.goal))

    async def forward(self, keys: list[str], distance: float = .5):
        # Preflight all selected robots before starting any of them.
        if not keys or len(keys) != len(set(keys)) or not .03 <= distance <= 2:
            raise ValueError("select unique robots and a distance of 0.03–2 m")
        for key in keys:
            self._can_move(self.sessions[key])
        for key in keys:
            pose = self.sessions[key].odom.pose
            await self.waypoint(key, pose.x_m + distance * math.cos(pose.heading_rad),
                                pose.y_m + distance * math.sin(pose.heading_rad))

    async def set_sensors(self, s: Session, on: bool):
        """Ask the robot to run (True) or idle (False) its ToF sensors and full-rate IMU."""
        if not s.connected or not s.ready or s.sensors_on == on or not s.sensors_control:
            return
        s.sensors_on = on
        await self._send(s, wire.SENSORS, 1 if on else 0, purpose="sensors on" if on else "sensors off")

    async def sensors(self, keys: list[str] | None, on: bool):
        for s in [s for k, s in self.sessions.items() if s.connected and (keys is None or k in keys)]:
            await self.set_sensors(s, on)

    async def reset_maps(self):
        """Fleet-wide restart of the mapping: every connected robot gets a new map and origin."""
        for key, s in list(self.sessions.items()):
            if s.connected:
                await self.reset_map(key)

    async def reset_map(self, key: str):
        """Start mapping from zero: new map, odometry origin at the robot's current position and heading."""
        s = self.sessions[key]
        s.odom = Odometry(s.profile)
        s.trajectory.clear()
        s.map = LiveMap(MapConfig()) if s.profile.calibrated else None
        self.event(s, "map and odometry origin reset")
        self.recorder.write(s.key, "reset", session_id=s.session_id)

    async def manual(self, key: str, forward: float, turn: float):
        """Manual (WASD) drive: hold `forward` m/s and `turn` rad/s (left positive) for 0.4 s,
        renewed by the next call; zero speeds stop. Any waypoint or exploration is ended
        first. Uncalibrated robots are driven with raw PWM from the profile's signs."""
        s = self.sessions[key]
        if not s.connected or not s.ready:
            raise ValueError(f"{s.key}: not connected")
        if not s.capabilities & wire.MOTORS:
            raise ValueError(f"{s.key}: no motors")
        if not all(math.isfinite(v) for v in (forward, turn)) or abs(forward) > .3 or abs(turn) > 3:
            raise ValueError("manual speeds out of range")
        if s.goal and s.goal.status in ("moving", "stopping") or s.explorer:
            await self.halt(s, "manual control taken", "stopped")
        if forward == 0 and turn == 0:
            if s.manual:
                s.manual = None
                await self._send(s, wire.STOP, purpose="manual stop")
            return
        first = s.manual is None
        s.manual = dict(forward=forward, turn=turn, until=time.monotonic() + .4)
        if first:
            s.status = "manual"
            self.event(s, "manual (WASD) control")
            await self.set_sensors(s, True)

    async def _manual_step(self, s: Session, now: float):
        m = s.manual
        if now > m["until"] or now - s.last_state_at > .35:
            s.manual = None
            s.status = "idle" if s.profile.calibrated else "needs calibration"
            await self._send(s, wire.STOP, purpose="manual expired")
            await self.set_sensors(s, False)
            return
        if now - s.last_drive_at < .1 or s.pending:
            return
        p, half = s.profile, s.profile.track_width_m / 2
        vl, vr = m["forward"] - m["turn"] * half, m["forward"] + m["turn"] * half
        if s.speed_mode:
            left, right = counts_per_second(p, vl, vr)
            await self._send(s, wire.DRIVE_SPEED, left, right, purpose="manual")
        else:
            # Raw PWM for a robot without a loaded speed profile: scale by the profile's speed
            # constant, keep the wheels above the stiction floor, apply the motor signs here.
            def pwm(v):
                if v == 0:
                    return 0
                duty = min(p.max_pwm, max(p.min_pwm + 20, round(abs(v) / p.wheel_speed_at_full_pwm_mps * 100)))
                return duty if v > 0 else -duty
            await self._send(s, wire.DRIVE, p.motor_sign_left * pwm(vl), p.motor_sign_right * pwm(vr), purpose="manual")
        s.last_drive_at = now

    async def halt(self, s: Session, reason="operator stop", status="stopped"):
        s.manual = None
        if s.goal:
            s.goal.status, s.goal.reason = status, reason
        if s.explorer:
            ex = s.explorer
            s.explorer = None
            reason = f"{reason} (explored {time.monotonic() - ex.started:.0f} s: {ex.turns} turns, {ex.backups} back-ups, {ex.cliffs} cliffs)"
            self.recorder.write(s.key, "explore_end", session_id=s.session_id, reason=reason, turns=ex.turns, backups=ex.backups)
        s.status = status
        self.event(s, reason)
        if s.connected:
            await self._send(s, wire.STOP, purpose=status)
            await self.set_sensors(s, False)

    async def stop(self, keys: list[str] | None = None):
        selected = [s for k, s in self.sessions.items() if s.connected and (keys is None or k in keys)]
        results = await asyncio.gather(*(self.halt(s) for s in selected), return_exceptions=True)
        for s, result in zip(selected, results):
            if isinstance(result, BaseException):
                s.writer.close()  # Firmware lease also expires if STOP cannot be delivered.

    async def _controller(self, s: Session):
        try:
            while s.connected and not self.closing:
                await asyncio.sleep(.05)
                now = time.monotonic()
                if any(now - sent > .4 for _, sent, _ in s.pending.values()):
                    await self.halt(s, "command acknowledgment timeout", "fault")
                    s.writer.close()
                    return
                if s.manual:
                    await self._manual_step(s, now)
                    continue
                if s.explorer:
                    await self._explore_step(s, now)
                    continue
                goal = s.goal
                if not goal or goal.status not in ("moving", "stopping"):
                    continue
                if now - s.last_state_at > .35:
                    await self.halt(s, "telemetry timeout", "fault")
                elif now - goal.started_at > s.profile.waypoint_timeout_s:
                    await self.halt(s, "waypoint timeout; check wheel calibration", "fault")
                elif goal.error(s.odom.pose) > goal.initial_distance_m + .15:
                    await self.halt(s, "moving away from waypoint; check motor/encoder signs", "fault")
                elif goal.status == "moving":
                    if s.speed_mode:
                        rate = s.yaw_rate if (s.imu_yaw is not None and now - s.last_imu_at < .25) else 0.0
                        left, right = counts_per_second(s.profile, *wheel_speeds(s.profile, s.odom.pose, goal, rate))
                    else:
                        left, right = guide(s.profile, s.odom.pose, goal)
                    if not left and not right:
                        goal.status = s.status = "stopping"
                        await self._send(s, wire.STOP, purpose="reached")
                    elif any(abs(s.state.get(name, 0)) >= max(1, s.profile.min_pwm) and
                             now - s.last_change[i] > s.profile.stall_timeout_s
                             for i, name in enumerate(("pwm_left", "pwm_right"))):
                        await self.halt(s, "wheel stalled or encoder not reporting", "fault")
                    elif now - s.last_drive_at >= .1 and not s.pending:
                        await self._send(s, wire.DRIVE_SPEED if s.speed_mode else wire.DRIVE, left, right)
                        s.last_drive_at = now
        except (OSError, ValueError, asyncio.TimeoutError) as exc:
            self.event(s, f"controller stopped: {str(exc) or type(exc).__name__}")
            s.writer.close()

    async def _resume_explore(self, s: Session, cfg: ExploreConfig):
        try:
            for _ in range(30):                       # fresh state first (the explorer's preflight needs it)
                if s.state and time.monotonic() - s.last_state_at < .35:
                    break
                await asyncio.sleep(.1)
            await self.explore([s.key], cfg)
            self.event(s, "exploration resumed after the reconnect")
        except (ValueError, OSError, asyncio.TimeoutError) as exc:
            self.event(s, f"exploration not resumed: {exc}")

    async def _explore_step(self, s: Session, now: float):
        ex = s.explorer
        if now - s.last_state_at > .35:
            await self.halt(s, "telemetry timeout", "fault")
        elif any(abs(s.state.get(name, 0)) >= max(1, s.profile.min_pwm) and
                 now - s.last_change[i] > s.profile.stall_timeout_s
                 for i, name in enumerate(("pwm_left", "pwm_right"))):
            await self.halt(s, "wheel stalled or encoder not reporting", "fault")
        elif now - s.last_drive_at >= .1 and not s.pending:
            ranges, ages, frames = self._explore_inputs(s, ex.cfg, now)
            pose = s.odom.pose
            v, w = ex.step(ranges, ages, pose.heading_rad, (pose.x_m, pose.y_m), now, frames)
            if ex.cliff:
                while ex.cliff.log:
                    self.event(s, ex.cliff.log.pop(0))
            if ex.state == "stopped":
                await self.halt(s, f"exploration stopped: {ex.reason}", "fault")
                return
            half = s.profile.track_width_m / 2
            left, right = counts_per_second(s.profile, v - w * half, v + w * half)
            await self._send(s, wire.DRIVE_SPEED, left, right, purpose=ex.state)
            s.last_drive_at = now

    def snapshot(self) -> dict:
        now = time.monotonic()
        robots = []
        for s in self.sessions.values():
            rate = (len(s.samples) - 1) / (s.samples[-1] - s.samples[0]) if len(s.samples) > 1 else 0
            robots.append(dict(robot_id=s.key, session_id=s.session_id, name=s.profile.name,
                               peer=s.peer, firmware=s.firmware, connected=s.connected, ready=s.ready,
                               calibrated=s.profile.calibrated, capabilities=s.capabilities,
                               age_s=now - s.last_state_at if s.last_state_at else None,
                               tof_age_s=now - s.last_tof_at if s.last_tof_at else None,
                               status=s.status, state=s.state.copy(), tof=s.tof,
                               tofs=dict(s.tofs), tof_ages_s={k: now - v for k, v in s.tof_at.items()},
                               imu=s.imu, imu_age_s=now - s.last_imu_at if s.last_imu_at else None, imu_count=s.imu_count,
                               pose=asdict(s.odom.pose) if s.profile.calibrated else None,
                               heading_enc_rad=s.odom.enc_heading_rad, heading_imu_steps=s.odom.imu_steps,
                               heading_encoder_steps=s.odom.encoder_steps,
                               goal=asdict(s.goal) if s.goal else None,
                               goal_error_m=s.goal.error(s.odom.pose) if s.goal else None,
                               profile=asdict(s.profile), trajectory=list(s.trajectory),
                               explore=dict(state=s.explorer.state, turns=s.explorer.turns, backups=s.explorer.backups,
                                            cliffs=s.explorer.cliffs, ranges_mm=dict(s.explorer.ranges),
                                            cliff=s.explorer.cliff.snapshot() if s.explorer.cliff else None) if s.explorer else None,
                               map=s.map.snapshot() if s.map else None, sensors_on=s.sensors_on, manual=s.manual is not None,
                               last_command=s.last_command, speed_mode=s.speed_mode, state_hz=rate, packets=s.packets,
                               sequence_gaps=s.sequence_gaps))
        return dict(address=self.address, capture=str(self.recorder.path),
                    records=self.recorder.count, robots=robots, events=list(self.events))

    async def close(self):
        if self.closing:
            return
        self.closing = True
        if self.listener:
            self.listener.close()
            await self.listener.wait_closed()
        await self.stop()
        for s in self.sessions.values():
            s.writer.close()
        if self.handlers:
            await asyncio.gather(*list(self.handlers), return_exceptions=True)
        self.recorder.close()


async def run(args, publish=None, ready=None, shutdown=None):
    from fleet_sim import SimRobot, demo_profiles
    profiles = demo_profiles(args.robots) if args.demo else load_profiles(args.config)
    server = FleetServer(DEMO_TOKEN if args.demo else args.token, profiles, args.capture_dir, args.max_robots)
    tasks = []
    result = 0
    web = None
    try:
        await server.start(args.bind or ("127.0.0.1" if args.demo else "0.0.0.0"), args.port)
        if ready:
            ready(server)
        print(f"Fleet listening on {server.address}; capture: {server.recorder.path}", flush=True)
        if getattr(args, "web", None):
            from fleet_web import WebServer
            web = WebServer(server, args.bind or "0.0.0.0", args.web)
            await web.start()
            print(f"Live map page at {web.address}", flush=True)
        keep_sensors = getattr(args, "sensors", False)
        if args.demo:
            for key, profile in profiles.items():
                simulator = SimRobot(int(key, 16), profile, DEMO_TOKEN, tof=key == next(iter(profiles)))
                tasks.append(asyncio.create_task(simulator.run("127.0.0.1", server.port)))
        started = time.monotonic()
        test_started = False
        while shutdown is None or not shutdown.is_set():
            await asyncio.sleep(.1)
            if publish:
                publish(server.snapshot())
            if keep_sensors:
                await server.sensors(None, True)
            if args.test_forward:
                connected = [s for s in server.sessions.values() if s.ready and s.state]
                if not test_started and len(connected) == args.robots:
                    await server.forward([s.key for s in connected])
                    test_started = True
                if test_started and all(s.goal and s.goal.status == "reached" for s in connected) and len(connected) == args.robots:
                    print(json.dumps({s.key: dict(status=s.goal.status, error_m=s.goal.error(s.odom.pose),
                                                   pose=asdict(s.odom.pose)) for s in connected}, indent=2), flush=True)
                    break
                if any(s.goal and s.goal.status == "fault" for s in server.sessions.values()) or time.monotonic() - started > 25:
                    print("Waypoint rehearsal failed; inspect the capture.", flush=True)
                    result = 1
                    break
    finally:
        if web:
            await web.close()
        await server.close()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="connect simulated robots over real loopback TCP")
    parser.add_argument("--robots", type=int, choices=range(1, 5), default=2, help="demo robot count")
    parser.add_argument("--max-robots", type=int, choices=range(1, 5), default=4)
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--test-forward", action="store_true", help="automated 0.5 m test; requires --demo --headless")
    parser.add_argument("--bind")
    parser.add_argument("--port", type=int, default=7447)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--token", default=os.getenv("RRV2_FLEET_TOKEN", ""), help="prefer the RRV2_FLEET_TOKEN environment variable")
    parser.add_argument("--capture-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--web", type=int, help="serve the live map page (map, camera, Explore/Stop) on this HTTP port")
    parser.add_argument("--sensors", action="store_true", help="keep every robot's sensors running while connected (default: idle until Start/forward)")
    args = parser.parse_args()
    if args.test_forward and not (args.demo and args.headless):
        parser.error("--test-forward requires --demo --headless")
    if args.demo and args.robots > args.max_robots:
        parser.error("--robots exceeds --max-robots")
    if not 0 <= args.port <= 65535:
        parser.error("port must be 0–65535")
    if not args.demo and not re.fullmatch(r"[0-9a-fA-F]{32}", args.token):
        parser.error("set RRV2_FLEET_TOKEN to match include/robot_local.h")
    try:
        if args.headless:
            return asyncio.run(run(args))
        from fleet_gui import launch
        return launch(args)
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError) as exc:
        parser.exit(1, f"fleet: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
