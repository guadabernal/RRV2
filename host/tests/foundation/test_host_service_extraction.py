"""Service ownership, embedded client/launcher compatibility and inline ordering."""
from __future__ import annotations

import asyncio
from dataclasses import FrozenInstanceError, fields
import importlib
import inspect
import json
from pathlib import Path
import queue
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest
from capture_support import exported_text, capture_text

HOST = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HOST))
import fleet_protocol as wire
import fleet_server
from fleet_server import DEMO_TOKEN, FleetServer, Session
from rrv2.config import Profile
from rrv2.mapping.state import MappingState
from rrv2.runtime import launcher
from rrv2.storage.recorder import Recorder


class Writer:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


@pytest.fixture
def fleet(tmp_path):
    server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
    yield server
    server.recorder.close()


def robot(server, calibrated=True):
    s = Session(1, 7, Writer(), Profile(name="Robot 1", calibrated=calibrated, camera_url="http://camera/"),
                wire.MOTORS | wire.ENCODERS | wire.TOF_SENSOR, "fake", "127.0.0.1", 1, 100, ready=True)
    server.sessions[s.key] = s
    return s


def test_legacy_exports_are_identical_and_domains_import_without_runtime_or_clients():
    for legacy, module, names in [
        ("fleet_map", "rrv2.mapping.live_map", ["LiveMap", "MapConfig", "replay", "frame_points", "png_bytes", "SENSOR_MOUNT_DEG"]),
        ("fleet_sim", "rrv2.simulation.robot", ["SimRobot", "demo_profiles"]),
        ("fleet_gui", "rrv2.clients.dashboard.tk_dashboard", ["Dashboard", "launch"]),
        ("fleet_web", "rrv2.clients.web.server", ["WebServer", "PAGE"]),
        ("fleet_server", "rrv2.runtime.server", ["FleetServer", "Session", "Recorder"]),
        ("fleet_server", "rrv2.runtime.launcher", ["run", "main"]),
    ]:
        old, new = importlib.import_module(legacy), importlib.import_module(module)
        for name in names:
            assert getattr(old, name) is getattr(new, name)
    code = '''import sys
import rrv2.mapping.state, rrv2.storage.recorder, rrv2.simulation.robot
assert not any(n.startswith(("rrv2.runtime", "rrv2.clients", "rrv2.control", "rrv2.transport", "rrv2.registry")) for n in sys.modules)
assert not any(n in sys.modules for n in ("fleet_server", "fleet_map", "fleet_gui", "fleet_web", "tkinter"))
'''
    subprocess.run([sys.executable, "-B", "-c", code], cwd=HOST, check=True)
    subprocess.run([sys.executable, "-B", "-c", 'import fleet_server, sys; assert "tkinter" not in sys.modules; assert "rrv2.clients.web.server" not in sys.modules'], cwd=HOST, check=True)


def test_mapping_state_facade_constructor_and_reconnect_reset_identity(fleet):
    s = robot(fleet)
    for f in fields(MappingState):
        assert getattr(s, f.name) is getattr(s.mapping, f.name)
        assert f.name not in s.__dict__
    old_map, old_path = s.map, s.trajectory
    s.trajectory.append((1, 2))
    s.tofs[0] = {"dist": [[400]]}
    s.tof_at[0] = 123
    new = MappingState()
    new.carry_from(s.mapping)
    assert new.map is old_map and new.trajectory is old_path
    assert new.tofs == {} and new.tof_at == {}
    new.reset(True)
    assert new.map is not old_map and new.trajectory is old_path and not old_path
    assert s.tofs[0] == {"dist": [[400]]}  # reset does not clear latest observations
    new.reset(False)
    assert new.map is None
    # Legacy uncalibrated constructor accepts an explicit map; calibrated replaces it.
    sentinel = object()
    other = Session(2, 1, Writer(), Profile(), 0, "fake", "127.0.0.1", 1, 0, map=sentinel)
    assert other.map is sentinel
    other = Session(2, 1, Writer(), Profile(calibrated=True), 0, "fake", "127.0.0.1", 1, 0, map=sentinel)
    assert other.map is not sentinel


def test_map_frame_failure_preserves_legacy_partial_update_order():
    state = MappingState()
    old = {"sensor": 0, "dist": [[100]]}
    new = {"sensor": 0, "dist": [[200]]}
    state.tof, state.tofs[0], state.tof_at[0], state.last_tof_at = old, old, 4, 4
    calls = []

    def fail(frame, uptime):
        calls.append((frame, uptime, state.tofs[0], state.tof_at[0], state.tof))
        raise ValueError("map rejected frame")

    state.map = SimpleNamespace(add_frame=fail)
    with pytest.raises(ValueError, match="map rejected"):
        state.receive_frame(new, 90, 5, True)
    assert calls == [(new, 90, new, 4, old)]
    assert state.last_tof_at == 4 and state.tof is old
    state.receive_frame(new, 90, 5, False)
    assert state.tof is new and state.tof_at[0] == state.last_tof_at == 5
    frame_b = {"sensor": 1}
    state.receive_frame(frame_b, 100, 6, False)
    assert state.tof is new and state.last_tof_at == 6 and state.tofs[1] is frame_b


def test_unbound_mapping_has_no_synchronous_fallback_and_control_receives_state(fleet):
    s = robot(fleet)
    calls = []

    def add_pose(ms, x, y, heading):
        calls.append(("map", ms, s.state.copy(), s.uptime_ms, s.last_state_at, list(s.trajectory)))

    async def state_received(handle, data):
        calls.append(("control", s.uptime_ms, s.last_state_at, list(s.trajectory)))

    s.map = SimpleNamespace(add_pose=add_pose)
    fleet.control.state_received = state_received
    data = wire.STATE_DATA.pack(0, 0, 0, 0, -42, 3, 180000, 0)
    asyncio.run(fleet._receive_state(s, wire.Packet(wire.STATE, 1, 7, 2, 150, data), 20))
    assert calls == [("control", 150, 20, [])]


def test_recorder_receipts_export_finite_values_and_error_count(tmp_path, monkeypatch):
    import rrv2.storage.recorder as module
    from rrv2.protocol.types import Ok, Error
    monkeypatch.setattr(module.time, "time", lambda: 123.5)
    async def run():
        rec = Recorder(tmp_path / "new")
        try:
            assert type(await rec.astart()) is Ok
            assert type(rec.write("000000000001", "rx", session_id=7, pose={"x_m": 0.0}, values=[1, 2])) is Ok
            row = json.loads(await capture_text(rec))
            assert row == dict(host_time=123.5, robot_id="000000000001", event="rx",
                               session_id=7, pose={"x_m":0.0}, values=[1,2])
            assert rec.count == rec.durable_count == 1
            assert type(rec.write("one", "invalid", value=float("nan"))) is Error
            assert rec.count == 1 and rec.dropped == 1
            assert len(exported_text(rec).splitlines()) == 1
        finally:
            result = await rec.aclose()
        assert rec.file.closed and result.settled
    asyncio.run(run())


def test_client_adapter_hides_domain_mutation_and_preserves_snapshot_shape(fleet):
    s = robot(fleet)
    s.tofs[0] = {"dist": [[500]], "status": [[5]]}
    api = fleet.client_api
    assert not hasattr(api, "sessions") and not hasattr(api, "transport")
    view = api.robot(s.key)
    assert view.key == s.key and view.camera_url == "http://camera/"
    assert not hasattr(view, "odom") and not hasattr(view.map, "grid")
    assert view.map.snapshot() == s.map.snapshot()
    assert view.map.render_png() == s.map.render_png()
    with pytest.raises(FrozenInstanceError):
        view.map = None
    snap = api.snapshot()
    assert set(snap) == {"address", "capture", "records", "durable_records", "recording_loss", "robots", "events"}
    assert set(snap["robots"][0]) == {
        "robot_id", "session_id", "name", "peer", "firmware", "connected", "ready", "calibrated", "capabilities",
        "age_s", "tof_age_s", "status", "state", "tof", "tofs", "tof_ages_s", "imu", "imu_age_s", "imu_count",
        "pose", "heading_enc_rad", "heading_imu_steps", "heading_encoder_steps", "goal", "goal_error_m", "profile",
        "trajectory", "explore", "map", "sensors_on", "last_command", "speed_mode", "state_hz", "packets", "sequence_gaps",
    }
    snap["robots"][0]["tofs"][0]["dist"][0][0] = 1
    assert s.tofs[0]["dist"] == [[500]]
    with pytest.raises(KeyError):
        api.robot("unknown")


def test_web_routes_bytes_schemas_commands_and_offline_profiles(fleet, monkeypatch):
    from fleet_web import PAGE, WebServer
    s = robot(fleet)
    fleet.profiles["000000000002"] = Profile(name="Offline")
    calls = []
    for name in ("explore", "stop", "reset_map", "reset_maps"):
        async def command(*args, name=name):
            calls.append((name, args))
        monkeypatch.setattr(fleet, name, command)
    monkeypatch.setattr(importlib.import_module("rrv2.clients.web.server").time, "time", lambda: 123.5)
    web = WebServer(fleet)
    assert web.fleet is not fleet and not hasattr(web.fleet, "sessions")

    async def scenario():
        assert await web._route("GET", "/") == (200, "text/html; charset=utf-8", PAGE.encode())
        status, ctype, body = await web._route("GET", "/robots")
        assert (status, ctype) == (200, "application/json")
        assert json.loads(body) == [
            dict(robot_id=s.key, name="Robot 1", connected=True, status="handshake", calibrated=True, explore=None, camera_url="http://camera/"),
            dict(robot_id="000000000002", name="Offline", connected=False, status="offline", calibrated=False, explore=None, camera_url=""),
        ]
        status, ctype, body = await web._route("GET", "/status/" + s.key.upper())
        result = json.loads(body)
        assert result["time"] == 123.5 and result["camera_url"] == "http://camera/"
        assert set(result) == {"robot_id", "name", "status", "connected", "age_s", "pose", "state", "explore", "last_command",
                               "capabilities", "imu_age_s", "calibrated", "sensors_on", "map", "camera_url", "time"}
        assert await web._route("GET", f"/map/{s.key}.png") == (200, "image/png", s.map.render_png())
        for path, expected in [(f"/explore/{s.key}", f"exploring: {s.key}"),
                               (f"/stop/{s.key}", f"stopped: {s.key}"),
                               (f"/reset/{s.key}", f"map reset: {s.key}"),
                               ("/reset", "maps reset"), ("/stop", "stopped all")]:
            assert await web._route("POST", path) == (200, "text/plain", expected.encode())
        assert calls == [("explore", ([s.key],)), ("stop", ([s.key],)), ("reset_map", (s.key,)), ("reset_maps", ()), ("stop", ())]
        assert await web._route("PUT", "/") == (405, "text/plain", b"method not allowed")
        assert await web._route("GET", "/missing") == (404, "text/plain", b"not found")
        s.map = None
        assert await web._route("GET", f"/map/{s.key}.png") == (404, "text/plain", b"no map: the profile is not calibrated")
        with pytest.raises(KeyError):
            await web._route("POST", "/stop/unknown")
    asyncio.run(scenario())


def test_web_http_loopback_and_conflict_response(fleet, monkeypatch):
    from fleet_web import WebServer
    s = robot(fleet)
    async def reject(keys):
        raise ValueError("not ready")
    monkeypatch.setattr(fleet, "explore", reject)

    async def scenario():
        web = WebServer(fleet.client_api, "127.0.0.1", 0)
        await web.start()
        try:
            for request, status, body in [
                (f"POST /explore/{s.key} HTTP/1.1\r\n\r\n", b"409 Conflict", b"not ready"),
                ("GET /status/unknown HTTP/1.1\r\n\r\n", b"404 Not Found", b"unknown robot"),
                ("broken\r\n\r\n", b"400 Bad Request", b"bad request"),
            ]:
                reader, writer = await asyncio.open_connection("127.0.0.1", web.port)
                writer.write(request.encode())
                await writer.drain()
                response = await reader.read()
                writer.close()
                await writer.wait_closed()
                assert response.startswith(b"HTTP/1.1 " + status + b"\r\n")
                assert response.endswith(b"\r\n\r\n" + body)
                assert b"Cache-Control: no-store\r\nConnection: close" in response
        finally:
            await web.close()
        assert not web.server.is_serving()
    asyncio.run(scenario())


def test_headless_launcher_real_simulator_capture_and_cleanup(tmp_path):
    args = SimpleNamespace(demo=True, robots=1, max_robots=4, token="", config=None,
                           capture_dir=tmp_path, bind="127.0.0.1", port=0, web=None, sensors=True, test_forward=False)
    shutdown = threading.Event()
    servers, snapshots = [], []
    def publish(snapshot):
        snapshots.append(snapshot)
        if snapshot["robots"] and len(snapshot["robots"][0]["tofs"]) == 3:
            shutdown.set()
    async def scenario():
        assert await asyncio.wait_for(launcher.run(args, publish, servers.append, shutdown), 10) == 0
        assert not [t for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done()]
    asyncio.run(scenario())
    server = servers[0]
    assert snapshots and server.recorder.file.closed and not server.listener.is_serving()
    records = [json.loads(line) for line in exported_text(server.recorder).splitlines()]
    assert records[0]["event"] == "hello"
    assert {r["kind"] for r in records if r.get("event") == "rx"} >= {wire.STATE, wire.TOF, wire.ACK}
    assert all(set(r["pose"]) == {"x_m", "y_m", "heading_rad"} for r in records if r.get("event") == "rx")
    assert DEMO_TOKEN not in exported_text(server.recorder)


@pytest.mark.parametrize("args,message", [
    (["--test-forward"], "--test-forward requires --demo --headless"),
    (["--demo", "--robots", "4", "--max-robots", "2"], "--robots exceeds --max-robots"),
    (["--demo", "--port", "65536"], "port must be 0–65535"),
    (["--token", "invalid"], "set RRV2_FLEET_TOKEN"),
])
def test_legacy_cli_validation_before_network(args, message, tmp_path):
    result = subprocess.run([sys.executable, "-B", str(HOST / "fleet_server.py"), *args], cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 2 and message in result.stderr
    assert not list(tmp_path.iterdir())


def test_launcher_defaults_and_headless_gui_dispatch(monkeypatch):
    import rrv2.clients.dashboard.tk_dashboard as gui
    calls = []
    async def run(args):
        calls.append(("headless", args.capture_dir))
        return 4
    monkeypatch.setattr(launcher, "run", run)
    monkeypatch.setattr(gui, "launch", lambda args: calls.append(("gui", args.capture_dir)) or 5)
    assert fleet_server.ROOT == HOST.parent
    assert inspect.signature(FleetServer).parameters["capture_dir"].default == HOST.parent / "data"
    monkeypatch.setattr(sys, "argv", ["fleet_server.py", "--demo", "--headless"])
    assert launcher.main() == 4
    monkeypatch.setattr(sys, "argv", ["fleet_server.py", "--demo"])
    assert launcher.main() == 5
    assert calls == [("headless", HOST.parent / "data"), ("gui", HOST.parent / "data")]


def test_tk_wrapper_checks_and_shutdown_without_display(monkeypatch):
    import rrv2.clients.dashboard.tk_dashboard as gui
    calls = []
    root = SimpleNamespace(mainloop=lambda: calls.append("mainloop"), destroy=lambda: calls.append("destroy"))
    app = SimpleNamespace(shutdown=SimpleNamespace(set=lambda: calls.append("shutdown")),
                          worker=SimpleNamespace(join=lambda timeout: calls.append(("join", timeout))), result=7)
    monkeypatch.setattr(gui.tk, "TkVersion", 8.6)
    monkeypatch.setattr(gui.tk, "Tk", lambda: calls.append("Tk") or root)
    monkeypatch.setattr(gui, "Dashboard", lambda r, a: calls.append(("Dashboard", r, a)) or app)
    args = object()
    assert gui.launch(args) == 7
    assert calls == ["Tk", ("Dashboard", root, args), "mainloop", "shutdown", ("join", 3), "destroy"]
    monkeypatch.setattr(gui.tk, "TkVersion", 8.5)
    with pytest.raises(ValueError, match="requires Tk 8.6"):
        gui.launch(args)
    assert calls[-1] == "destroy"
    monkeypatch.setattr(gui.tk, "TkVersion", 8.6)
    def unavailable():
        raise gui.tk.TclError("no display")
    monkeypatch.setattr(gui.tk, "Tk", unavailable)
    with pytest.raises(ValueError, match="Tk GUI unavailable: no display"):
        gui.launch(args)


def test_dashboard_worker_uses_client_adapter_and_latest_snapshot(monkeypatch):
    from rrv2.clients.dashboard.tk_dashboard import Dashboard
    dashboard = Dashboard.__new__(Dashboard)
    dashboard.args, dashboard.shutdown = object(), threading.Event()
    dashboard.messages, dashboard.frames = queue.Queue(), queue.Queue(maxsize=1)
    api = object()
    async def run(args, publish, ready, shutdown):
        assert args is dashboard.args and shutdown is dashboard.shutdown
        ready(SimpleNamespace(client_api=api))
        publish({"revision": 1})
        publish({"revision": 2})
        return 6
    monkeypatch.setattr(launcher, "run", run)
    dashboard._worker()
    assert dashboard.result == 6 and dashboard.server is api
    assert dashboard.frames.get_nowait() == {"revision": 2}
    assert dashboard.frames.empty() and dashboard.messages.empty()
