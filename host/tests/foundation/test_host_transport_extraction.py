"""Transport characterization through real loopback and fake application handles."""
from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import fields
import inspect
from pathlib import Path
import subprocess
import sys
import time

import pytest

HOST = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HOST))
import fleet_protocol as wire
from fleet_navigation import Profile, Waypoint
from fleet_server import DEMO_TOKEN, FleetServer, Session
from rrv2.registry import RobotRegistry, TransportSession
from rrv2.transport import ConnectionServer, TransportHooks
from rrv2.protocol.contracts import Frame


async def until(predicate):
    async with asyncio.timeout(3):
        while not predicate():
            await asyncio.sleep(.005)


def hello(robot=1, session=10, seq=1, uptime=100, token=DEMO_TOKEN):
    return wire.Packet(wire.HELLO, robot, session, seq, uptime,
                       wire.HELLO_DATA.pack(0, token.encode(), b"fake"))


class FakeWriter:
    def __init__(self):
        self.trace = []
        self.session = None

    def get_extra_info(self, name):
        return self if name == "socket" else ("127.0.0.1", 1234)

    def setsockopt(self, *args):
        self.trace.append("nodelay")

    def write(self, data):
        self.trace.append(("write", data[wire.HEADER.size]))

    async def drain(self):
        self.trace.append("drain")

    def close(self):
        self.trace.append(("close", self.session.connected if self.session else None))

    async def wait_closed(self):
        self.trace.append("wait_closed")


def link(robot=1, **values):
    return TransportSession(robot, 10, FakeWriter(), object(), 0, "fake", "127.0.0.1", 1, 100, **values)


def deadline_expectations(module):
    version = getattr(module, 'HOST_DEADLINES_VERSION', 0)
    assert type(version) is int and version in (0, 1), 'unknown host deadline policy'
    return ([2.0, 1.0, 1.0], [.2, .2, .3]) if version == 0 else ([5.0, 1.0, 1.0], [5.0, 5.0, .3])


def test_legacy_session_constructor_all_positional_and_keyword_arguments():
    # This is the pre-extraction constructor order, including optional arguments.
    names = ("robot_id session_id writer profile capabilities firmware peer rx_seq uptime_ms "
             "ready connected last_state_at last_tof_at tofs tof_at last_drive_at tx_seq pending "
             "state tof imu imu_yaw imu_gap_s yaw_rate last_imu_at imu_count goal explorer "
             "resume_explore resume_sensors explore_faulted map status last_command speed_mode "
             "sensors_on sensors_control last_change trajectory samples packets sequence_gaps controller").split()
    values = [1, 10, FakeWriter(), Profile(), 0, "fake", "127.0.0.1", 1, 100]
    values.extend(object() for _ in names[9:])
    positional = Session(*values)
    keyword = Session(**dict(zip(names, values)))
    mixed = Session(*values[:16], **dict(zip(names[16:], values[16:])))
    for instance in (positional, keyword, mixed):
        assert isinstance(instance, TransportSession)
        assert instance.key == "000000000001"
        for name, value in zip(names, values):
            assert getattr(instance, name) is value
    assert list(inspect.signature(Session).parameters) == names
    assert Session.__match_args__ == tuple(names)
    with pytest.raises(TypeError):
        Session(*values, ready=True)
    with pytest.raises(TypeError):
        Session(*values, object())
    first = Session(*values[:9])
    second = Session(*values[:9])
    assert first.pending == second.pending == {}
    assert first.pending is not second.pending
    assert first.tofs is not second.tofs and first.trajectory is not second.trajectory


def test_registry_duplicate_capacity_and_bounded_disconnected_history():
    registry = RobotRegistry(2)
    first, second = link(1), link(2)
    registry.register(first)
    with pytest.raises(wire.WireError, match="duplicate active"):
        registry.admit(1)
    assert registry.sessions[first.key] is first
    registry.register(second)
    with pytest.raises(wire.WireError, match="fleet is full"):
        registry.admit(3)
    first.connected = False
    assert registry.admit(1) is first
    for robot in range(3, 17):
        old = link(robot, connected=False)
        registry.register(old)
    assert len(registry.sessions) == 16
    assert registry.admit(17) is None
    assert first.key not in registry.sessions  # insertion-oldest disconnected entry
    assert registry.sessions[second.key] is second
    registry.register(link(17))
    assert len(registry.sessions) == 16


def test_transport_imports_and_fields_are_independent_of_application_domains():
    result = subprocess.run([sys.executable, "-B", "-c", """
import sys
from rrv2.registry import TransportSession
from rrv2.transport import ConnectionServer
assert not any(name in sys.modules for name in
               ('fleet_server', 'fleet_navigation', 'fleet_map', 'fleet_explore', 'fleet_gui'))
"""], cwd=HOST, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert {f.name for f in fields(TransportSession)} == {
        "robot_id", "session_id", "writer", "profile", "capabilities", "firmware", "peer",
        "rx_seq", "uptime_ms", "ready", "connected", "tx_seq", "pending", "packets", "sequence_gaps"}


def test_loopback_registration_auth_duplicate_and_teardown(tmp_path):
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        await server.start("127.0.0.1", 0)
        writers = []
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
            writers.append(writer)
            writer.write(hello().encode())
            welcome = await wire.read_packet(reader)
            assert welcome.payload == wire.COMMAND_DATA.pack(wire.WELCOME, 0, 0, 300, DEMO_TOKEN.encode())
            original = server.sessions[wire.robot_key(1)]
            writer.write(wire.Packet(wire.ACK, 1, 10, 2, 110, wire.ACK_DATA.pack(welcome.seq, 0)).encode())
            await until(lambda: original.ready)
            for packet, reason in [(hello(session=11), "duplicate active"),
                                   (hello(robot=2, token="f" * 32), "invalid fleet token")]:
                rejected, outgoing = await asyncio.open_connection("127.0.0.1", server.port)
                writers.append(outgoing)
                outgoing.write(packet.encode())
                assert await asyncio.wait_for(rejected.read(), 2) == b""
                assert any(reason in event for event in server.events)
                assert server.sessions[original.key] is original and original.connected
            assert len(server.sessions) == 1
            writer.close()
            await writer.wait_closed()
            await until(lambda: not original.connected and not server.handlers)
            assert original.status == "offline" and not original.ready
            assert original.controller.done()
            assert server.sessions[original.key] is original
        finally:
            for writer in writers:
                writer.close()
            await server.close()
            await server.close()  # idempotent shutdown
        assert server.recorder.file.closed
    asyncio.run(run())


def test_independent_loopback_dispatch_with_opaque_application_callbacks():
    async def run():
        registry = RobotRegistry(4)
        gated, release = asyncio.Event(), asyncio.Event()
        received, lifecycle, errors = [], [], []
        async def log(s, packet, now):
            assert now > 0
            if s.robot_id == 1:
                gated.set()
                await release.wait()
            return {"text": packet.payload.decode()}
        def create(first, writer, capabilities, firmware):
            return TransportSession(first.robot_id, first.session_id, writer, object(), capabilities,
                                    firmware, "127.0.0.1", first.seq, first.uptime_ms)
        async def started(s):
            lifecycle.append(("started", s.robot_id))
        async def disconnected(s):
            s.connected = False
            lifecycle.append(("offline", s.robot_id))
        async def stop():
            lifecycle.append(("stop", None))
        hooks = TransportHooks(create, lambda s, old, first: False,
                               lambda s, first, carried: lifecycle.append(("registered", s.robot_id)),
                               started, disconnected, lambda s, exc: errors.append(exc),
                               {wire.LOG: log}, lambda s, p, data: received.append((s.robot_id, data)),
                               stop, lambda: lifecycle.append(("closed", None)))
        server = ConnectionServer(DEMO_TOKEN.encode(), registry, hooks)
        await server.start("127.0.0.1", 0)
        writers = []
        try:
            for robot in (1, 2):
                _, writer = await asyncio.open_connection("127.0.0.1", server.port)
                writers.append(writer)
                writer.write(hello(robot).encode())
            await until(lambda: len(registry.sessions) == 2)
            writers[0].write(wire.Packet(wire.LOG, 1, 10, 4, 900, b"one").encode())
            await asyncio.wait_for(gated.wait(), 2)
            writers[1].write(wire.Packet(wire.LOG, 2, 10, 2, 999, b"two").encode())
            await until(lambda: received == [(2, {"text": "two"})])
            a, b = registry.sessions.values()
            assert a.sequence_gaps == 2 and b.sequence_gaps == 0
            assert a.packets == b.packets == 1
            assert a.uptime_ms == b.uptime_ms == 100  # LOG cannot refresh command STATE uptime
            release.set()
            await until(lambda: len(received) == 2)
            assert received[1] == (1, {"text": "one"})
            assert lifecycle[:4] == [("registered", 1), ("started", 1), ("registered", 2), ("started", 2)]
        finally:
            release.set()
            for writer in writers:
                writer.close()
            await server.close()
        assert not server.handlers and all(not s.connected for s in registry.sessions.values())
        assert lifecycle[-1] == ("closed", None)
    asyncio.run(run())


@pytest.mark.parametrize("bad", [wire.Packet(wire.LOG, 2, 10, 3, 100),
                                 wire.Packet(wire.LOG, 1, 11, 3, 100),
                                 wire.Packet(wire.LOG, 1, 10, 2, 100),
                                 wire.Packet(wire.COMMAND, 1, 10, 3, 100)])
def test_fake_connection_identity_sequence_and_teardown_order(tmp_path, monkeypatch, bad):
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        writer = FakeWriter()
        packets = deque([hello(), wire.Packet(wire.ACK, 1, 10, 2, 110, wire.ACK_DATA.pack(1, 0)), bad])
        reads, deadlines = [], []
        actual_wait_for = asyncio.wait_for
        async def wait_for(awaitable, timeout):
            deadlines.append(timeout)
            return await actual_wait_for(awaitable, timeout)
        async def read_frame(reader, policy, timeout=2.0, on_timeout=None):
            reads.append(timeout)
            await asyncio.sleep(0)  # real read_packet awaits I/O, allowing the controller to start
            packet = packets.popleft()
            return Frame(packet.kind, packet.robot_id, packet.session_id, packet.seq, packet.uptime_ms, packet.payload)
        async def controller(s):
            writer.session = s
            s.goal = Waypoint(.5, 0, time.monotonic())
            s.goal.status = "moving"
            try:
                await asyncio.Future()
            finally:
                writer.trace.append(("controller cancelled", s.connected, s.ready))
        server._controller = controller
        monkeypatch.setattr(server.transport, "read_frame", read_frame)
        monkeypatch.setattr(asyncio, "wait_for", wait_for)
        try:
            await server._accept(None, writer)
            s = server.sessions[wire.robot_key(1)]
            from rrv2.transport import server as transport_module
            expected_reads, expected_deadlines = deadline_expectations(transport_module)
            assert reads == expected_reads
            assert deadlines == expected_deadlines
            assert writer.trace == ["nodelay", ("write", wire.WELCOME), "drain",
                                    ("controller cancelled", True, True),
                                    ("write", wire.STOP), "drain", ("close", False), "wait_closed"]
            assert s.goal.status == "fault" and s.goal.reason == "connection lost"
            assert s.status == "offline" and not s.ready and not s.connected
            assert not server.handlers
            assert "connection closed:" in server.events[-2]
            assert "offline;" in server.events[-1]
        finally:
            await server.close()
    asyncio.run(run())


@pytest.mark.parametrize("age,uptime,carry", [(59, 100, True), (60, 100, False), (1, 99, False)])
def test_application_reconnect_carryover_boundaries(tmp_path, monkeypatch, age, uptime, carry):
    server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
    try:
        profile = Profile(calibrated=True)
        old = Session(1, 10, FakeWriter(), profile, 0, "fake", "loopback", 1, 100)
        old.connected = False
        old.last_state_at = 1000 - age
        old.sensors_on = True
        old.odom.previous = (10, 10, 100)
        old.odom.previous_yaw = .5
        old.trajectory.append((1, 2))
        old.explore_faulted = object()
        old.goal = Waypoint(.5, 0, 100)
        new = Session(1, 11, FakeWriter(), profile, 0, "fake", "loopback", 1, uptime)
        monkeypatch.setattr(time, "monotonic", lambda: 1000)
        assert bool(server._prepare_session(new, old, hello(session=11, uptime=uptime))) is carry
        assert (new.odom is old.odom) is carry
        assert (new.map is old.map) is carry
        assert (new.trajectory is old.trajectory) is carry
        assert new.resume_sensors is carry
        assert new.resume_explore is (old.explore_faulted if carry else None)
        assert new.goal is None
        if carry:
            assert new.odom.previous is None and new.odom.previous_yaw is None
    finally:
        server.recorder.close()


def test_command_backlog_sequence_wrap_and_write_timeout(tmp_path):
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        s = Session(1, 10, FakeWriter(), Profile(), 0, "fake", "loopback", 1, 100)
        try:
            s.tx_seq = 0xFFFFFFFF
            await server._send(s, wire.STOP)
            assert s.tx_seq == 0 and s.pending[0][0] == wire.STOP
            s.pending.update({i: (wire.STOP, 0, "test") for i in range(8)})
            with pytest.raises(ConnectionError, match="backlog"):
                await server._send(s, wire.STOP)
            assert s.tx_seq == 0
            s.pending.clear()
            async def stalled_drain():
                await asyncio.Future()
            s.writer.drain = stalled_drain
            with pytest.raises(asyncio.TimeoutError):
                await server._send(s, wire.STOP)
            assert s.tx_seq == 1 and 1 in s.pending
            s.connected = False
            with pytest.raises(ConnectionError, match="disconnected"):
                await server._send(s, wire.STOP)
        finally:
            await server.close()
    asyncio.run(run())
