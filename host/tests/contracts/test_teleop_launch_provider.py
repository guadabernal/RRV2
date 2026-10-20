"""Headless mode selection through the existing runtime, never robot hardware."""
import asyncio
from pathlib import Path
import os
import re
import signal
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT/'host'), str(ROOT/'host/tests/fixtures/wire')]
import fleet_protocol as wire
from peers import Peer, until
from rrv2.protocol.contracts import HEADER, BOOT, decode_frame, decode_offer
from rrv2.protocol.negotiation import PolicyOptions, dependencies
from rrv2.protocol.types import Code, Error
from rrv2.runtime import launcher
from rrv2.runtime.paths import DEMO_TOKEN

P, V = Peer(), Peer(version=2)
FEATURES = sum(1 << bit for bit in (0, 1, 2, 3, 8, 9, 11))


def args(tmp_path, **extra):
    return SimpleNamespace(demo=False, robots=1, max_robots=4, token=DEMO_TOKEN,
        config=None, capture_dir=tmp_path, bind='127.0.0.1', port=0, web=None,
        sensors=False, test_forward=False, **extra)


@pytest.mark.parametrize('mode', ['prefer-v2', 'require-v2'])
def test_exact_optional_preset(mode, tmp_path):
    option = launcher._protocol_options(args(tmp_path, protocol=mode))
    assert option == PolicyOptions(mode.replace('-', '_'), FEATURES, 0)
    assert dependencies(option.supported) and option.supported == 2831
    assert not option.supported & sum(1 << bit for bit in (4, 5, 6, 7))


@pytest.mark.parametrize('explicit', [False, True])
def test_old_four_positional_constructor_and_namespace(monkeypatch, tmp_path, explicit):
    calls = []
    class LegacyServer:
        def __init__(self, token, profiles, capture_dir, max_robots, *, capture_quota_bytes):
            assert capture_quota_bytes == 1024**3
            calls.append((token, profiles, capture_dir, max_robots))
            self.address = 'fake'; self.recorder = SimpleNamespace(path=capture_dir)
        async def start(self, bind, port): calls.append(('start', bind, port))
        async def close(self): calls.append(('close',))
    monkeypatch.setattr(launcher, 'FleetServer', LegacyServer)
    options = args(tmp_path, **({'protocol': 'legacy'} if explicit else {}))
    async def scenario():
        shutdown = asyncio.Event(); shutdown.set()
        assert await launcher.run(options, shutdown=shutdown) == 0
    asyncio.run(scenario())
    assert calls == [(DEMO_TOKEN, {}, tmp_path, 4), ('start', '127.0.0.1', 0), ('close',)]


@pytest.mark.parametrize('mode', ['v2', 'prefer_v2', '', None, True, 1, []])
def test_invalid_programmatic_mode_precedes_profiles_and_listen(monkeypatch, tmp_path, mode):
    monkeypatch.setattr(launcher, 'load_profiles', lambda _: pytest.fail('profiles touched'))
    monkeypatch.setattr(launcher, 'FleetServer', lambda *a, **k: pytest.fail('server constructed'))
    with pytest.raises(ValueError, match='protocol must be'):
        asyncio.run(launcher.run(args(tmp_path, protocol=mode)))
    assert not list(tmp_path.iterdir())


async def packet(reader):
    async with asyncio.timeout(3):
        prefix = await reader.readexactly(HEADER.size)
        _, version, _, size, *_ = HEADER.unpack(prefix)
        assert size <= 4096
        return decode_frame(prefix + await reader.readexactly(size+(BOOT.size if version == 2 else 0)), allow_v2=True)


async def exchange(reader, writer, features):
    sent = []
    async def receive():
        value = await packet(reader); sent.append(value); return value
    async def send(*frames):
        writer.write(b''.join(frame.encode() for frame in frames)); await writer.drain()
    await send(P.hello(DEMO_TOKEN.encode(), upgrade=True))
    assert (await receive()).payload[0] == wire.WELCOME
    await send(P.ack(2, 1))
    assert (await receive()).payload[0] == wire.STOP
    await send(P.frame(wire.STATE, 3, bytes(20)), P.ack(4, 2))
    assert (await receive()).payload[0] == 6  # explicit upgrade only
    await send(P.ack(5, 3), V.offer(6, features))
    confirm = await receive()
    assert confirm.version == 2 and confirm.kind == 8
    offer = decode_offer(confirm.payload)
    assert offer.supported == features and offer.required == 0
    await send(V.ack(7, 4))
    return sent


@pytest.mark.parametrize('mode', ['prefer-v2', 'require-v2'])
@pytest.mark.parametrize('features', [FEATURES, 1])
def test_actual_launcher_loopback_negotiates_without_grant_or_motion(tmp_path, mode, features):
    async def scenario():
        ready = asyncio.Future(); shutdown = asyncio.Event()
        task = asyncio.create_task(launcher.run(args(tmp_path, protocol=mode), ready=ready.set_result, shutdown=shutdown))
        server = await asyncio.wait_for(ready, 3)
        reader, writer = await asyncio.open_connection('127.0.0.1', server.port)
        try:
            frames = await exchange(reader, writer, features)
            session = server.sessions[wire.robot_key(1)]
            await until(lambda: server.transport.negotiated_identity(session) == V.identity)
            assert server._control_handle(session).protocol_identity == V.identity
            assert not session.ready and session.controller is None
            assert session.config_snapshot is None or session.config_snapshot.readiness != 'active'
            assert isinstance(server.control.configurations.status(V.identity), Error)
            assert server.control._authority_binding(session.key) == Error(Code.NOT_READY)
            assert [f.payload[0] for f in frames if f.kind == wire.COMMAND] == [wire.WELCOME, wire.STOP, 6]
            if features & (1 << 11):
                status = await packet(reader)
                assert status.kind == 14 and status.payload[0] == 2
            # Origin discovery is the only automatic request.
            with pytest.raises(TimeoutError):
                async with asyncio.timeout(.15): await packet(reader)
        finally:
            writer.close(); await writer.wait_closed(); shutdown.set()
            assert await asyncio.wait_for(task, 3) == 0
        assert not server.transport.listener.is_serving()
    asyncio.run(scenario())


@pytest.mark.parametrize('flags', [
    ['--protocol', 'v2'], ['--demo', '--protocol', 'prefer-v2'],
    ['--demo', '--protocol', 'require-v2'],
])
def test_actual_cli_rejects_invalid_or_unsupported_demo_before_listen(tmp_path, flags):
    import subprocess
    env = dict(os.environ, RRV2_FLEET_TOKEN=DEMO_TOKEN)
    result = subprocess.run([sys.executable, '-B', str(ROOT/'host/fleet_server.py'),
        '--headless', '--capture-dir', str(tmp_path/'capture'), *flags],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=5)
    assert result.returncode == 2 and 'Fleet listening' not in result.stdout
    assert not (tmp_path/'capture').exists()
    assert DEMO_TOKEN not in result.stderr
    if '--demo' in flags: assert '--demo supports only --protocol legacy' in result.stderr


@pytest.mark.parametrize('entry', ['installed', 'shim'])
def test_actual_headless_entrypoint_delivers_protocol_option(tmp_path, entry):
    async def scenario():
        command = ([str(Path(sys.executable).parent/'rrv2-fleet')] if entry == 'installed'
                   else [sys.executable, '-B', str(ROOT/'host/fleet_server.py')])
        proc = await asyncio.create_subprocess_exec(*command, '--headless', '--protocol', 'require-v2',
            '--bind', '127.0.0.1', '--port', '0', '--capture-dir', str(tmp_path/'capture'),
            cwd=tmp_path, env=dict(os.environ, RRV2_FLEET_TOKEN=DEMO_TOKEN),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        writer = None
        try:
            line = (await asyncio.wait_for(proc.stdout.readline(), 5)).decode()
            match = re.search(r"Fleet listening on 127\.0\.0\.1:(\d+);", line)
            assert match, line
            reader, writer = await asyncio.open_connection('127.0.0.1', int(match[1]))
            await exchange(reader, writer, FEATURES)
            status = await packet(reader)
            assert status.kind == 14 and status.payload[0] == 2
            with pytest.raises(TimeoutError):
                async with asyncio.timeout(.15): await packet(reader)
        finally:
            if writer is not None: writer.close(); await writer.wait_closed()
            if proc.returncode is None: proc.send_signal(signal.SIGINT)
            try: stdout, stderr = await asyncio.wait_for(proc.communicate(), 5)
            except TimeoutError:
                proc.kill(); await proc.communicate(); raise
        assert proc.returncode == 0, stderr.decode()
        assert DEMO_TOKEN.encode() not in stdout+stderr
    asyncio.run(scenario())


@pytest.mark.parametrize('mode', ['prefer-v2', 'require-v2'])
def test_launch_old_peer_fallback_or_rejection(tmp_path, mode):
    async def scenario():
        ready = asyncio.Future(); shutdown = asyncio.Event()
        task = asyncio.create_task(launcher.run(args(tmp_path, protocol=mode), ready=ready.set_result, shutdown=shutdown))
        server = await asyncio.wait_for(ready, 3)
        reader, writer = await asyncio.open_connection('127.0.0.1', server.port)
        try:
            writer.write(P.hello(DEMO_TOKEN.encode(), upgrade=False).encode()); await writer.drain()
            if mode == 'require-v2':
                # A policy close need not flush its queued stop to an incompatible peer.
                raw = await asyncio.wait_for(reader.read(), 2)
                if raw:
                    frame = decode_frame(raw)
                    assert frame.version == 1 and frame.payload[0] == wire.STOP
                assert all(server.transport.negotiated_identity(s) is None for s in server.sessions.values())
            else:
                frame = await packet(reader)
                assert frame.version == 1 and frame.payload[0] == wire.WELCOME
                writer.write(P.ack(2, frame.seq).encode()); await writer.drain()
                await until(lambda: server.sessions[wire.robot_key(1)].ready)
                assert server.transport.negotiated_identity(server.sessions[wire.robot_key(1)]) is None
        finally:
            writer.close(); await writer.wait_closed(); shutdown.set()
            assert await asyncio.wait_for(task, 3) == 0
    asyncio.run(scenario())
