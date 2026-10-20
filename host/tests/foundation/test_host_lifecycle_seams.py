"""Inert gate replacement factories and immutable owner inputs; no hardware."""
import asyncio
from dataclasses import FrozenInstanceError, fields
import hashlib
import inspect
import json
from pathlib import Path
import sys
import time

import pytest

HOST = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HOST))
import fleet_protocol as wire
from rrv2.api.client import RuntimePorts, ServiceEvent
from rrv2.config import Profile
from rrv2.config import runtime as config_runtime
from rrv2.config.schema import canonical_bytes
from rrv2.config.snapshot import ConfigSnapshot
from rrv2.control.mission import ServiceCommand
from rrv2.estimation.state import EstimationState
from rrv2.mapping.state import MappingState
from rrv2.protocol.types import Code, Error, Ok, Revision, freeze_json
from rrv2.runtime.server import FleetServer
from rrv2.runtime.session import Session
from rrv2.runtime.services import Services
from rrv2.runtime.paths import DEMO_TOKEN
from rrv2.storage.recorder import Recorder


class Writer:
    def __init__(self):
        self.trace = []

    def write(self, data):
        self.trace.append(data)

    async def drain(self):
        pass

    def close(self):
        self.trace.append('close')


def snapshot(epoch=0):
    doc = json.loads((HOST / 'tests/fixtures/config/plus-bno085.resolved.json').read_text())
    raw = canonical_bytes(doc)
    return ConfigSnapshot(int(doc['identity']['robot_key'], 16),
                          Revision(epoch, doc['calibration']['revision'], hashlib.sha256(raw).digest()),
                          raw, doc, 'active' if epoch else 'validated')


def session(robot=1):
    return Session(robot, 10, Writer(), Profile(), wire.MOTORS | wire.ENCODERS,
                   'fake', 'loopback', 1, 100)


def test_json_detached_bounded_finite_cycles_and_exact_u64():
    original = {'values': [2**64 - 1, {'x': 1.5}]}
    frozen = freeze_json(original)
    original['values'][1]['x'] = 9
    assert frozen['values'] == (2**64 - 1, {'x': 1.5})
    with pytest.raises(TypeError):
        frozen['values'][1]['x'] = 2
    cycle = []; cycle.append(cycle)
    deep = 0
    for _ in range(34):
        deep = [deep]
    for bad in (cycle, deep, float('nan'), float('inf'), object(), {1: 0}, 2**64, '\ud800'):
        with pytest.raises(ValueError):
            freeze_json(bad)
    assert freeze_json({'a': 1}, 7) == {'a': 1}
    with pytest.raises(ValueError):
        freeze_json({'a': 1}, 6)
    with pytest.raises(ValueError):
        freeze_json('a' * 65536)


@pytest.mark.parametrize('epoch,calibration,digest', [(True, 0, b'0'*32), (-1, 0, b'0'*32),
    (2**32, 0, b'0'*32), (0, 2**32, b'0'*32), (0, 0, bytearray(32)), (0, 0, b'')])
def test_revision_rejects_bad_values(epoch, calibration, digest):
    with pytest.raises(ValueError):
        Revision(epoch, calibration, digest)


def test_snapshot_identity_immutability_before_initialization(monkeypatch):
    cfg = snapshot()
    assert type(cfg.revision) is Revision
    with pytest.raises(FrozenInstanceError):
        cfg.robot_id = 1
    with pytest.raises(TypeError):
        cfg.resolved['calibration']['revision'] = 99
    calls = []
    monkeypatch.setattr(config_runtime, 'snapshot_for', lambda profile: cfg)
    original = MappingState.initialize
    def initialize(owner, calibrated):
        assert owner.config_snapshot is cfg
        calls.append('map')
        return original(owner, calibrated)
    monkeypatch.setattr(MappingState, 'initialize', initialize)
    monkeypatch.setattr(time, 'monotonic', lambda: calls.append('clock') or 100)
    s = session(cfg.robot_id)
    assert s.config_snapshot is s.estimation.config_snapshot is s.mapping.config_snapshot is cfg
    assert calls == ['clock', 'map']  # no new Session defaults or clock work
    assert 'config_snapshot' not in {f.name for f in fields(Session)}
    assert 'config_snapshot' not in inspect.signature(Session).parameters
    with pytest.raises(ValueError):
        session(cfg.robot_id + 1)


def test_snapshot_rejects_wrong_document_hash_identity_and_active_revision():
    cfg = snapshot()
    for values in ({'robot_id': cfg.robot_id + 1}, {'canonical': b'{}'},
                   {'revision': Revision(0, 1, b'0'*32)}, {'readiness': 'active'},
                   {'resolved': {}}, {'readiness': 'invented'}):
        args = {name: getattr(cfg, name) for name in ('robot_id', 'revision', 'canonical', 'resolved', 'readiness')}
        args.update(values)
        with pytest.raises(ValueError):
            ConfigSnapshot(**args)


def test_atomic_stopped_config_activation_and_generation_fencing(tmp_path, monkeypatch):
    first, second = snapshot(), snapshot(1)
    monkeypatch.setattr(config_runtime, 'snapshot_for', lambda p: first)
    server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
    s = session(first.robot_id)
    server.registry.register(s)
    monkeypatch.setattr(config_runtime, 'snapshot_for', lambda p: second)
    try:
        assert server._control_handle(s).config_snapshot is first
        assert server.activate_config(s.key, 11) == Error(Code.STALE)
        assert server.activate_config(s.key, 10) == Error(Code.NOT_READY)
        s.ready, s.last_state_at = True, time.monotonic()
        for data in ({}, {'pwm_left': 0}, {'pwm_left': False, 'pwm_right': 0},
                     {'pwm_left': 1, 'pwm_right': 0}):
            s.state = data
            assert server.activate_config(s.key, 10) == Error(Code.NOT_READY)
        s.state = dict(pwm_left=0, pwm_right=0)
        s.last_state_at -= 1
        assert server.activate_config(s.key, 10) == Error(Code.NOT_READY)
        s.last_state_at = time.monotonic()
        s.pending[1] = (wire.STOP, 0, '')
        assert server.activate_config(s.key, 10) == Error(Code.NOT_READY)
        s.pending.clear()
        original = s.mapping.prepare_config
        def reject(cfg):
            raise ValueError('fake preflight rejection')
        monkeypatch.setattr(s.mapping, 'prepare_config', reject)
        with pytest.raises(ValueError):
            server.activate_config(s.key, 10)
        assert s.config_snapshot is s.estimation.config_snapshot is s.mapping.config_snapshot is first
        monkeypatch.setattr(s.mapping, 'prepare_config', original)
        assert server.activate_config(s.key, 10) == Ok(None)
        assert s.config_snapshot is s.estimation.config_snapshot is s.mapping.config_snapshot is second
        assert server._control_handle(s).config_snapshot is second
        # Lookup may replace the connection synchronously: old callback cannot publish.
        handle = server._control_handle(s)
        def replace(p):
            server.sessions[s.key] = object()
            return first
        monkeypatch.setattr(config_runtime, 'snapshot_for', replace)
        assert handle.activate_config() == Error(Code.STALE)
    finally:
        server.recorder.close()


def test_inline_subscriptions_bounds_detachment_fault_isolation_and_no_default_work(monkeypatch):
    failures, received = [], []
    services = Services(failures.append)
    monkeypatch.setattr(time, 'monotonic_ns', lambda: pytest.fail('unused clock'))
    services.publish('state', '000000000001', lambda: pytest.fail('unused data'))
    a = [services.subscribe('a', ('state',), received.append) for _ in range(8)]
    with pytest.raises(ValueError):
        services.subscribe('a', ('imu',), received.append)
    services.subscribe('b', ('state',), lambda event: (_ for _ in ()).throw(ValueError('secret')))
    services.subscribe('b', ('state',), received.append)
    monkeypatch.setattr(time, 'monotonic_ns', lambda: 123)
    data = {'nested': [1, 2]}
    services.publish('state', '000000000001', lambda: data)
    data['nested'][0] = 9
    assert len(received) == 9 and received[0].data['nested'] == (1, 2)
    assert failures == ['service subscriber failed; subscription cancelled']
    assert 'secret' not in str(failures)
    for cancel in a:
        cancel(); cancel()
    received.clear()
    services.publish('state', '000000000001', lambda: {'x': 'a' * 65536})
    assert received == [] and failures[-1] == 'service event rejected'
    services.publish('state', '000000000001', lambda: {})
    assert len(received) == 1
    asyncio.run(services.close())
    services.publish('state', '000000000001', lambda: pytest.fail('closed data'))
    with pytest.raises(RuntimeError):
        services.subscribe('a', ('state',), received.append)


def install_factories(monkeypatch, trace, fail=None, close_fail=None):
    from rrv2.navigation import service as navigation
    from rrv2.camera import service as camera
    from rrv2.api import service as api
    ports = []
    for name, module in [('nav', navigation), ('cam', camera), ('api', api)]:
        def factory(port, name=name):
            assert isinstance(port, RuntimePorts)
            assert set(port.__dataclass_fields__) == {'client', 'config', 'command', 'subscribe', 'map_query', 'reads', 'loss'}
            assert callable(port.loss)
            from rrv2.api.client import ClientReads
            assert type(port.reads) is ClientReads
            from rrv2.protocol.map_query import MapQueryPort
            assert type(port.map_query) is MapQueryPort
            ports.append(port)
            trace.append('factory-' + name)
            if fail == 'factory-' + name:
                raise ValueError('startup failed')
            class Fake:
                async def start(self):
                    trace.append('start-' + name)
                    port.subscribe(('registry', 'state', 'imu', 'tof', 'config', 'reset'), lambda e: trace.append(e))
                    if fail == name:
                        raise ValueError('startup failed')
                async def close(self):
                    trace.append('close-' + name)
                    if close_fail == name:
                        raise ValueError('close failed')
            return Fake()
        monkeypatch.setattr(module, 'create_runtime_service', factory)
    return ports


def test_factories_reachable_after_listener_reverse_close_before_awaited_recorder(tmp_path, monkeypatch):
    async def run():
        trace = []
        ports = install_factories(monkeypatch, trace)
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        original = server.transport.start
        async def start(*args):
            await original(*args)
            trace.append('listener')
        monkeypatch.setattr(server.transport, 'start', start)
        await server.start('127.0.0.1', 0)
        release, draining = asyncio.Event(), asyncio.Event()
        async def drain():
            trace.append('drain')
            draining.set()
            await release.wait()
            server.recorder.close()
        monkeypatch.setattr(server.recorder, 'aclose', drain)
        assert trace[:3] == ['listener', 'factory-nav', 'start-nav']
        assert len(ports) == 3
        assert await ports[0].client.stop() == Error(Code.INVALID)
        for kind in ('acquire','renew','release','drive','stop','reset','demand','configure','waypoint','reserve'):
            command = ServiceCommand('000000000001', kind, 2**64-1, {})
            assert await ports[0].command(command) == Error(Code.UNSUPPORTED)
        task = asyncio.create_task(server.close())
        await draining.wait()
        assert trace[-4:] == ['close-api','close-cam','close-nav','drain']
        assert not task.done() and not server.recorder.file.closed
        release.set()
        await task
        await server.close()
        assert server.recorder.file.closed
    asyncio.run(run())


@pytest.mark.parametrize('failure,closed', [('nav',['nav']), ('cam',['cam','nav']),
                                          ('api',['api','cam','nav']), ('factory-cam',['nav'])])
def test_partial_start_failure_cleans_listener_services_and_recorder(tmp_path, monkeypatch, failure, closed):
    async def run():
        trace = []
        install_factories(monkeypatch, trace, fail=failure, close_fail=closed[0])
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        with pytest.raises(ValueError, match='startup failed'):
            await server.start('127.0.0.1', 0)
        assert [x[6:] for x in trace if x.startswith('close-')] == closed
        assert server.recorder.file.closed and not server.listener.is_serving()
        assert not server._services._listeners
    asyncio.run(run())


def test_recorder_aclose_has_no_suspension_and_propagates_legacy_exception(tmp_path):
    recorder = Recorder(tmp_path)
    coroutine = recorder.aclose()
    with pytest.raises(StopIteration):
        coroutine.send(None)
    assert recorder.file.closed
    failure = OSError('legacy')
    recorder.close = lambda: (_ for _ in ()).throw(failure)
    with pytest.raises(OSError) as caught:
        asyncio.run(recorder.aclose())
    assert caught.value is failure


def test_successful_dispatch_and_reset_feed_factories_without_raw_credentials(tmp_path, monkeypatch):
    async def run():
        trace = []
        ports = install_factories(monkeypatch, trace)
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        server.transport.submit_consumer = None
        await server.start('127.0.0.1', 0)
        s = session()
        s.ready = True
        s.firmware = DEMO_TOKEN
        s.profile.camera_url = 'http://user:password@camera/'
        server.registry.register(s)
        try:
            hello = wire.Packet(wire.HELLO, 1, 10, 1, 100,
                wire.HELLO_DATA.pack(s.capabilities, DEMO_TOKEN.encode(), DEMO_TOKEN.encode()))
            server._registered(s, hello, False)
            raw = wire.STATE_DATA.pack(0, 0, 0, 0, -40, 3, 200000, 0)
            await server._receive(s, wire.Packet(wire.STATE, 1, 10, 2, 101, raw))
            await server.reset_map(s.key)
            await server._receive(s, wire.Packet(wire.LOG, 1, 10, 3, 102, DEMO_TOKEN.encode()))
            events = [e for e in trace if isinstance(e, ServiceEvent)]
            assert [e.topic for e in events] == ['registry']*3 + ['state']*2 + ['reset']*3
            assert all(DEMO_TOKEN not in str(e.data) for e in events)
            s.state['encoder_left'] = 999
            assert next(e for e in events if e.topic == 'state').data['encoder_left'] == 0
            view = ports[0].client.snapshot()
            assert DEMO_TOKEN not in str(view) and 'user:password' not in str(view)
            assert ports[0].client.robot(s.key).camera_url == 'http://[redacted]@camera/'
            assert ports[0].config(s.key) is s.config_snapshot is None
            # Failed decode has no successful dispatch notification.
            before = len(trace)
            with pytest.raises(ValueError):
                await server._receive(s, wire.Packet(wire.STATE, 1, 10, 4, 103, b''))
            assert len(trace) == before
        finally:
            await server.close()
    asyncio.run(run())


def test_async_subscriber_rejected_and_cancelled_before_next_event():
    failures, seen = [], []
    services = Services(failures.append)
    async def async_listener(event):
        pytest.fail('async subscriber must never run')
    services.subscribe('owner', ('state',), async_listener)
    services.subscribe('owner', ('state',), seen.append)
    services.publish('state', None, lambda: {})
    services.publish('state', None, lambda: {})
    assert len(seen) == 2 and len(failures) == 1


def test_transport_closed_sync_and_async_exception_identity(tmp_path):
    async def run():
        for asynchronous in (False, True):
            server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
            trace = []
            failure = OSError('legacy-close')
            async def stop():
                trace.append('stop')
            def sync_closed():
                trace.append('closed')
                raise failure
            async def async_closed():
                await asyncio.sleep(0)
                sync_closed()
            server.transport.hooks.stop = stop
            server.transport.hooks.closed = async_closed if asynchronous else sync_closed
            try:
                with pytest.raises(OSError) as caught:
                    await server.close()
                assert caught.value is failure and trace == ['stop', 'closed']
            finally:
                server.recorder.close()
    asyncio.run(run())


def test_service_close_releases_listener_even_when_cancel_handle_is_retained():
    import weakref
    services = Services(lambda message: None)
    class Listener:
        def __call__(self, event):
            pass
    listener = Listener()
    reference = weakref.ref(listener)
    cancel = services.subscribe('owner', ('state',), listener)
    subscription = services._subscription_id
    for robot in range(260):
        services.note_discard(subscription, 1, f'{robot + 1:012x}', 'state', 'rejected')
    assert len(services._sensor_loss) == len(services._archived_loss) == 128
    assert len(services._archive_overflow) == 1
    del listener
    assert reference() is not None
    asyncio.run(services.close())
    assert reference() is None
    assert not services._sensor_loss
    assert not services._archived_loss
    assert not services._archive_overflow
    services.note_discard(subscription, 1, '000000000001', 'state', 'retired')
    assert not services._sensor_loss
    assert not services._archived_loss
    assert not services._archive_overflow
    cancel(); cancel()
