#!/usr/bin/env python3
"""LAN fleet server, capture recorder and waypoint controller (1–4 robots).

Run `python host/fleet_server.py --demo` for the native live GUI with two
simulated TCP robots, or see docs/WIFI_FLEET.md for physical robots.
"""
from __future__ import annotations

import argparse
import asyncio
from collections import deque
from copy import copy, deepcopy
from types import MappingProxyType
from dataclasses import asdict, dataclass, field
from functools import wraps
import inspect
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import time
import uuid

import fleet_protocol as wire
from rrv2.registry import RobotRegistry, TransportSession
from rrv2.transport import ConnectionServer, TransportHooks
from rrv2.config import ExploreConfig, Profile, config_for, load_profiles
from rrv2.control.exploration import Explorer, sector_ranges_mm
from rrv2.control.commands import OP_NAMES, command_payload
from rrv2.control.handles import ControlHandle
from rrv2.control.mission import MissionControl
from rrv2.control.state import ControlState
from rrv2.estimation.state import EstimationState
from rrv2.estimation.odometry import PoseReader
from fleet_map import LiveMap, MapConfig
from rrv2.control.channels import counts_per_second, to_channels, to_chassis
from rrv2.estimation import Odometry, yaw_from_quat
from rrv2.navigation import Waypoint, guide, wheel_speeds

DEMO_TOKEN = "0" * 32
ROOT = Path(__file__).resolve().parents[1]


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
class Session(TransportSession[Profile]):
    """Legacy constructor/attribute facade over explicit domain owners.

    Declarations retain dataclass introspection and constructor compatibility;
    descriptors below route storage to control/estimation. Mapping moves in T02f.
    Domain services receive handles, never this broad compatibility facade.
    """
    odom: Odometry = field(init=False)
    last_state_at: float = 0
    last_tof_at: float = 0
    tofs: dict = field(default_factory=dict)          # sensor index -> latest decoded frame
    tof_at: dict = field(default_factory=dict)        # sensor index -> monotonic time
    last_drive_at: float = 0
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
    explore_faulted: ExploreConfig | None = None   # an exploration ended by a link fault: resume it if the robot is right back
    map: LiveMap | None = None
    status: str = "handshake"
    last_command: str = ""
    speed_mode: bool = False     # firmware accepted this profile's CONFIG; guide with DRIVE_SPEED
    sensors_on: bool = False     # the robot has been asked to run its sensors (idle otherwise)
    sensors_control: bool = True # firmware understands SENSORS (older builds stream whenever connected)
    last_change: list = field(default_factory=lambda: [time.monotonic()] * 2)
    trajectory: deque = field(default_factory=lambda: deque(maxlen=300))
    samples: deque = field(default_factory=lambda: deque(maxlen=40))
    controller: asyncio.Task | None = None

    def __post_init__(self):
        self.odom = Odometry(self.profile)
        if self.profile.calibrated:
            self.map = LiveMap(MapConfig())


# Preserve the legacy dataclass positional constructor while fields move to owners.
_SESSION_ARGUMENTS = (
    'robot_id', 'session_id', 'writer', 'profile', 'capabilities', 'firmware', 'peer', 'rx_seq',
    'uptime_ms', 'ready', 'connected', 'last_state_at', 'last_tof_at', 'tofs', 'tof_at',
    'last_drive_at', 'tx_seq', 'pending', 'state', 'tof', 'imu', 'imu_yaw', 'imu_gap_s',
    'yaw_rate', 'last_imu_at', 'imu_count', 'goal', 'explorer', 'resume_explore',
    'resume_sensors', 'explore_faulted', 'map', 'status', 'last_command', 'speed_mode',
    'sensors_on', 'sensors_control', 'last_change', 'trajectory', 'samples', 'packets',
    'sequence_gaps', 'controller',
)
_session_init = Session.__init__
_session_signature = inspect.signature(_session_init)


@wraps(_session_init)
def _legacy_session_init(self, *args, **kwargs):
    if len(args) > len(_SESSION_ARGUMENTS):
        raise TypeError("too many positional arguments for Session")
    for name, value in zip(_SESSION_ARGUMENTS, args):
        if name in kwargs:
            raise TypeError(f"Session got multiple values for argument {name!r}")
        kwargs[name] = value
    _session_init(self, **kwargs)


_legacy_session_init.__signature__ = _session_signature.replace(parameters=[
    _session_signature.parameters[name] for name in ("self", *_SESSION_ARGUMENTS)])
Session.__init__ = _legacy_session_init
Session.__match_args__ = _SESSION_ARGUMENTS


# Retain the legacy dataclass surface while each domain stores its own fields.
# Generated __init__ assigns these descriptors in its original order, so lazily
# allocate empty owners rather than running new defaults (notably the clock).
def _domain_attribute(owner, owner_type, name):
    def get(self):
        return getattr(self.__dict__[owner], name)

    def set_value(self, value):
        if owner not in self.__dict__:
            self.__dict__[owner] = owner_type.__new__(owner_type)
        setattr(self.__dict__[owner], name, value)

    return property(get, set_value)


for _owner, _type in (("control", ControlState), ("estimation", EstimationState)):
    for _name in _type.__dataclass_fields__:
        setattr(Session, _name, _domain_attribute(_owner, _type, _name))


class FleetServer:
    def __init__(self, token: str, profiles: dict[str, Profile] | None = None,
                 capture_dir: Path = ROOT / "data", max_robots: int = 4):
        if not re.fullmatch(r"[0-9a-fA-F]{32}", token):
            raise ValueError("RRV2_FLEET_TOKEN must be exactly 32 hex characters")
        if not 1 <= max_robots <= 4:
            raise ValueError("max_robots must be between 1 and 4")
        self.profiles = profiles or {}
        self.registry = RobotRegistry[Session](max_robots)
        self.recorder = Recorder(capture_dir)
        self.events = deque(maxlen=40)
        self.control = MissionControl(
            lambda: {key: self._control_handle(s) for key, s in self.sessions.items()},
            lambda: self.closing)
        self.transport = ConnectionServer(token.encode("ascii"), self.registry, TransportHooks(
            create_session=self._create_session, prepare_session=self._prepare_session,
            registered=self._registered, started=self._started, disconnect=self._disconnect,
            error=self._connection_error,
            packet_handlers={wire.STATE: self._receive_state, wire.TOF: self._receive_tof,
                             wire.IMU: self._receive_imu, wire.ACK: self._receive_ack,
                             wire.LOG: self._receive_log},
            received=self._record_received, stop=self.stop, closed=self.recorder.close))

    async def start(self, bind: str = "0.0.0.0", port: int = 7447):
        await self.transport.start(bind, port, self._accept)

    def event(self, session: Session, text: str):
        self.events.append(f"{session.profile.name} [{session.key}]: {text}")
        self.recorder.write(session.key, "event", session_id=session.session_id, text=text)

    async def _send(self, s: Session, op: int, left=0, right=0, purpose=""):
        self.transport.begin_command(s)
        payload = command_payload(s.profile, op, left, right, self.token)
        packet = wire.Packet(wire.COMMAND, s.robot_id, s.session_id, s.tx_seq, s.uptime_ms, payload)
        s.pending[s.tx_seq] = (op, time.monotonic(), purpose)
        s.last_command = f"{OP_NAMES[op]} #{s.tx_seq} ({left}, {right}) — waiting for ACK"
        # Tokens are never written to disk or displayed in snapshots.
        self.recorder.write(s.key, "tx", session_id=s.session_id, seq=s.tx_seq,
                            uptime_ms=s.uptime_ms, op=op, left=left, right=right,
                            unit="cps" if op == wire.DRIVE_SPEED else "pwm", lease_ms=300, purpose=purpose)
        await self.transport.write_command(s, packet)

    async def _accept(self, reader, writer):
        await self.transport.accept(reader, writer)

    def _create_session(self, first, writer, capabilities, firmware):
        key = wire.robot_key(first.robot_id)
        return Session(first.robot_id, first.session_id, writer,
                       self.profiles.get(key, Profile(name=f"Robot {key[-6:]}")), capabilities,
                       firmware, writer.get_extra_info("peername")[0], first.seq, first.uptime_ms)

    def _prepare_session(self, s, old, first):
        # A robot back within a minute without rebooting carries its map/exploration.
        # This policy belongs to the application, never the transport registry.
        carried = old is not None and not old.connected and old.last_state_at and \
            time.monotonic() - old.last_state_at < 60 and first.uptime_ms >= old.uptime_ms
        if carried:
            s.odom, s.map, s.trajectory = old.odom, old.map, old.trajectory
            s.odom.previous = s.odom.previous_yaw = None
            self.control.prepare_reconnect(self._control_handle(s), old.control)
        return carried

    def _registered(self, s, first, carried):
        self.recorder.write(s.key, "hello", session_id=s.session_id, seq=first.seq,
                            uptime_ms=first.uptime_ms, capabilities=s.capabilities,
                            firmware=s.firmware, peer=s.peer, profile=asdict(s.profile))
        self.event(s, "reconnected; odometry and map carried over" + (", exploration resuming" if s.resume_explore else "")
                   if carried else "connected; local odometry origin reset")

    async def _started(self, s):
        await self.control.started(self._control_handle(s), lambda: self._controller(s))

    def _connection_error(self, s, exc):
        if s:
            self.event(s, f"connection closed: {str(exc) or type(exc).__name__}")
        else:
            self.events.append(f"Connection rejected: {str(exc) or type(exc).__name__}")

    async def _disconnect(self, s):
        await self.control.disconnect(self._control_handle(s))

    async def _receive(self, s: Session, packet: wire.Packet):
        await self.transport.dispatch(s, packet)

    async def _receive_state(self, s: Session, packet: wire.Packet, now: float):
        if not s.ready:
            raise wire.WireError("state before welcome ACK")
        data = to_chassis(s.profile, wire.unpack_state(packet.payload))   # chassis order from here on
        self.control.observe_encoders(self._control_handle(s), data, now)
        s.estimation.update_odometry(s.profile, s.capabilities & wire.ENCODERS, data, packet.uptime_ms, now)
        if s.profile.calibrated and s.capabilities & wire.ENCODERS and s.map:
            s.map.add_pose(packet.uptime_ms, s.odom.pose.x_m, s.odom.pose.y_m, s.odom.pose.heading_rad)
        s.state = data
        s.uptime_ms = packet.uptime_ms  # command freshness is anchored to actual state samples
        s.estimation.record_arrival(now)
        s.trajectory.append((s.odom.pose.x_m, s.odom.pose.y_m))
        await self.control.state_received(self._control_handle(s), data)
        return data

    async def _receive_tof(self, s: Session, packet: wire.Packet, now: float):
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
        return data

    async def _receive_imu(self, s: Session, packet: wire.Packet, now: float):
        if not s.ready or not s.capabilities & wire.IMU_SENSOR:
            raise wire.WireError("unadvertised IMU stream")
        data = wire.unpack_imu(packet.payload)
        s.estimation.receive_imu(s.profile, data, now)
        return data

    async def _receive_ack(self, s: Session, packet: wire.Packet, now: float):
        if len(packet.payload) != wire.ACK_DATA.size:
            raise wire.WireError("invalid ACK length")
        command_seq, result = wire.ACK_DATA.unpack(packet.payload)
        data = dict(command_seq=command_seq, result=result)
        pending = s.pending.pop(command_seq, None)
        if pending is None:
            raise wire.WireError("ACK references an unknown command")
        op, _, purpose = pending
        await self.control.acknowledged(self._control_handle(s), command_seq, result, op, purpose)
        return data

    async def _receive_log(self, s: Session, packet: wire.Packet, now: float):
        data = dict(text=packet.payload.decode("utf-8", errors="replace"))
        self.events.append(f"{s.key}: {data['text']}")
        return data

    def _record_received(self, s: Session, packet: wire.Packet, data: dict):
        self.recorder.write(s.key, "rx", session_id=s.session_id, seq=packet.seq,
                            uptime_ms=packet.uptime_ms, kind=packet.kind, data=data,
                            pose=asdict(s.odom.pose) if s.profile.calibrated else None)

    def _can_move(self, s: Session):
        return self.control._can_move(self._control_handle(s))

    def _explore_inputs(self, s: Session, cfg: ExploreConfig, now: float):
        return self.control._explore_inputs(self._control_handle(s), cfg, now)

    async def explore(self, keys: list[str], config: ExploreConfig | None = None):
        return await self.control.explore(keys, config)

    async def waypoint(self, key: str, x_m: float, y_m: float):
        return await self.control.waypoint(key, x_m, y_m)

    async def forward(self, keys: list[str], distance: float = .5):
        return await self.control.forward(keys, distance)

    async def set_sensors(self, s: Session, on: bool):
        return await self.control.set_sensors(self._control_handle(s), on)

    async def sensors(self, keys: list[str] | None, on: bool):
        return await self.control.sensors(keys, on)

    async def reset_maps(self):
        return await self.control.reset_maps()

    async def reset_map(self, key: str):
        return await self.control.reset_map(key)

    async def halt(self, s: Session, reason="operator stop", status="stopped"):
        return await self.control.halt(self._control_handle(s), reason, status)

    async def stop(self, keys: list[str] | None = None):
        return await self.control.stop(keys)

    async def _controller(self, s: Session):
        return await self.control._controller(self._control_handle(s))

    async def _resume_explore(self, s: Session, cfg: ExploreConfig):
        return await self.control._resume_explore(self._control_handle(s), cfg)

    async def _explore_step(self, s: Session, now: float):
        return await self.control._explore_step(self._control_handle(s), now)

    def _control_handle(self, s: Session) -> ControlHandle:
        # Read just the requested input at each original read point. Lists in
        # decoded ToF frames remain lists, but are detached from mapping storage.
        readers = {
            "key": lambda: s.key, "session_id": lambda: s.session_id,
            "profile": lambda: copy(s.profile), "connected": lambda: s.connected,
            "ready": lambda: s.ready, "capabilities": lambda: s.capabilities,
            "pending": lambda: MappingProxyType(dict(s.pending)),
            "last_state_at": lambda: s.last_state_at,
            "state": lambda: MappingProxyType(dict(s.state)),
            "pose": lambda: PoseReader(s.odom.pose),
            "imu_yaw": lambda: s.imu_yaw, "yaw_rate": lambda: s.yaw_rate,
            "last_imu_at": lambda: s.last_imu_at,
            "tofs": lambda: MappingProxyType(deepcopy(s.tofs)),
            "tof_at": lambda: MappingProxyType(dict(s.tof_at)),
        }

        def reset():
            s.odom = Odometry(s.profile)
            s.trajectory.clear()
            s.map = LiveMap(MapConfig()) if s.profile.calibrated else None

        def disconnected():
            s.connected = s.ready = False

        return ControlHandle(
            s.control, lambda name: readers[name](), lambda *a, **kw: self._send(s, *a, **kw),
            lambda text: self.event(s, text),
            lambda event, **data: self.recorder.write(s.key, event, **data),
            reset, s.writer.close, lambda: setattr(s, "ready", True), disconnected)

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
                               map=s.map.snapshot() if s.map else None, sensors_on=s.sensors_on,
                               last_command=s.last_command, speed_mode=s.speed_mode, state_hz=rate, packets=s.packets,
                               sequence_gaps=s.sequence_gaps))
        return dict(address=self.address, capture=str(self.recorder.path),
                    records=self.recorder.count, robots=robots, events=list(self.events))

    async def close(self):
        await self.transport.close()


# Preserve the legacy public attributes as writable aliases to their single owner.
def _owned_attribute(owner, name):
    return property(lambda self: getattr(getattr(self, owner), name),
                    lambda self, value: setattr(getattr(self, owner), name, value))


for _name in ("sessions", "max_robots"):
    setattr(FleetServer, _name, _owned_attribute("registry", _name))
for _name in ("token", "listener", "handlers", "closing", "address", "port"):
    setattr(FleetServer, _name, _owned_attribute("transport", _name))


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
