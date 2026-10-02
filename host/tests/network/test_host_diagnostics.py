"""Host-clock observations through the actual transport, plus inert native seam."""
import asyncio
from dataclasses import FrozenInstanceError, fields, is_dataclass, replace
import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

HOST = Path(__file__).resolve().parents[2]
ROOT = HOST.parent
sys.path.insert(0, str(HOST))
import fleet_protocol as wire
from fleet_server import FleetServer, DEMO_TOKEN
from rrv2.registry import RobotRegistry, TransportSession
from rrv2.transport import ConnectionServer, TransportHooks
from rrv2.transport import diagnostics as d
from rrv2.protocol import session as policy
from rrv2.protocol.contracts import Frame
from rrv2.protocol.types import Identity, LegacyIdentity, Ok, Error, Code


class Clock:
    def __init__(self, ns=1_000_000_000): self.ns = ns
    def __call__(self): return self.ns
    def advance(self, ns): self.ns += ns


def opened(limits=d.Limits()):
    clock = Clock()
    store = d.Diagnostics(limits, clock=clock)
    epoch = store.open(LegacyIdentity(1, 10)).value
    return store, epoch, clock


def health(store, epoch): return store.host_snapshot(epoch).value


def test_gaps_rates_and_latency_are_host_clock_not_device_time():
    store, epoch, clock = opened()
    assert health(store, epoch).rx_bytes_per_s is None
    store.received(epoch, 0xFFFFFFFE, 26)
    store.received(epoch, 1, 34)
    for seq in [1, 0, 0x80000001]:
        assert store.received(epoch, seq, 4000) == Error(Code.STALE)
    w = store.begin_write(epoch, 50, 9).value
    store.handed(w)
    assert store.handed(w) == Error(Code.STALE)
    clock.advance(50_000_000)
    store.received(epoch, 2, 31, 9)
    store.received(epoch, 3, 31, 9)
    h = health(store, epoch)
    assert (h.packet_count, h.sequence_gaps, h.rx_bytes, h.tx_bytes) == (4, 2, 122, 50)
    assert (h.ack_count, h.ack_unknown, h.last_ack_latency_ns, h.max_ack_latency_ns) == (1, 1, 50_000_000, 50_000_000)
    assert (h.rx_bytes_per_s, h.tx_bytes_per_s) == (2440, 1000)
    assert h.oldest_queue_age_ns == 50_000_000 and h.queue_bytes == 50
    assert not hasattr(h.epoch.identity, 'boot_id')
    store.end_write(w)
    assert health(store, epoch).oldest_queue_age_ns is None
    assert h.queue_bytes == 50  # detached
    with pytest.raises(FrozenInstanceError): h.packet_count = 999


def test_reset_keeps_live_queue_but_fences_correlations_and_old_completions():
    store, epoch, clock = opened()
    store.received(epoch, 100, 26)
    w = store.begin_write(epoch, 80, 100).value
    store.handed(w)
    clock.advance(20)
    before = store.host_replay(epoch, 0, 100).value[0]
    assert isinstance(store.reset(epoch), Ok)
    h = health(store, epoch)
    assert h.measurement_epoch == 2 and h.packet_count == h.tx_bytes == 0
    assert h.queue_bytes == h.queue_high_water_bytes == 80 and h.oldest_queue_age_ns == 20
    assert h.ack_correlation_lost == 1
    assert store.handed(w) == Error(Code.STALE)
    store.end_write(w, failed=True)
    assert health(store, epoch).queue_bytes == 0
    store.received(epoch, 1, 31, 100)
    reused = store.begin_write(epoch, 80, 100).value
    store.received(epoch, 2, 31, 100)
    assert health(store, epoch).ack_count == 0 and health(store, epoch).ack_unknown == 2
    store.end_write(reused)
    events, _ = store.host_replay(epoch, 0, 100).value
    assert events[:len(before)] == before
    assert all(e.measurement_epoch == 1 for e in before)
    assert all(a.event_id < b.event_id for a, b in zip(events, events[1:]))
    assert events[-1].measurement_epoch == 2


def test_reconnect_and_upgrade_epochs_never_relabel_history():
    store, epoch, clock = opened()
    w = store.begin_write(epoch, 30, 1).value
    store.disconnect(epoch)
    newer = store.open(epoch.identity).value
    assert newer.identity == epoch.identity and newer.generation > epoch.generation
    store.end_write(w, failed=True)
    assert health(store, newer).ack_correlation_lost == 0
    assert store.received(epoch, 2, 31, 1) == Error(Code.STALE)
    store.disconnect(newer)
    upgraded = store.open(Identity(1, 456, 10)).value
    assert upgraded.generation > newer.generation
    assert all(e.epoch == epoch for e in store.host_replay(epoch, 0, 100).value[0])
    assert health(store, upgraded).packet_count == 0


@pytest.mark.parametrize('bad', [-1, True, d.U64 + 1, 0.1, 'secret'])
def test_bad_clock_never_creates_negative_or_cross_epoch_measurements(bad):
    store, epoch, clock = opened()
    w = store.begin_write(epoch, 50, 1).value
    original = health(store, epoch)
    clock.ns = bad
    assert store.received(epoch, 2, 31, 1) == Error(Code.INVALID)
    assert store.host_snapshot(epoch) == Error(Code.INVALID)
    assert store.end_write(w) == Error(Code.INVALID)
    clock.ns = original.observed_ns
    assert health(store, epoch) == original


def test_backward_clock_and_numeric_exhaustion():
    store, epoch, clock = opened()
    original = health(store, epoch)
    clock.ns -= 1
    assert store.reset(epoch) == Error(Code.INVALID)
    clock.ns += 1
    assert health(store, epoch) == original
    state = store._states[epoch]
    state.next_event = d.U64
    assert store.received(epoch, 1, 26) == Error(Code.FULL)
    assert store.begin_write(epoch, 30, 1) == Error(Code.FULL)
    assert store.reset(epoch) == Error(Code.FULL)
    assert health(store, epoch) == original
    store._generation = d.U64
    assert store.open(LegacyIdentity(2, 20)) == Error(Code.FULL)


def test_counters_saturate_and_failed_write_is_not_a_delivery():
    store, epoch, clock = opened()
    state = store._states[epoch]
    state.health = replace(state.health, rx_bytes=d.U64 - 1, tx_bytes=d.U64 - 1, packet_count=d.U64, ack_correlation_lost=d.U64)
    store.received(epoch, 1, 31)
    w = store.begin_write(epoch, 100, 1).value
    store.handed(w)
    store.end_write(w, failed=True)
    h = health(store, epoch)
    assert h.packet_count == h.rx_bytes == h.tx_bytes == h.ack_correlation_lost == d.U64
    assert h.queue_bytes == 0 and h.ack_count == 0
    assert store.end_write(w) == Error(Code.STALE)


def test_correlation_capacity_duplicate_sequence_and_reset_loss_are_bounded():
    store, epoch, clock = opened()
    for i in range(10):
        w = store.begin_write(epoch, 40, i).value
        store.end_write(w)
    assert len(store._states[epoch].correlations) == 8
    assert health(store, epoch).ack_correlation_lost == 2
    w = store.begin_write(epoch, 40, 1).value
    store.end_write(w)
    assert health(store, epoch).ack_correlation_lost == 4  # reused plus retired original
    store.received(epoch, 1, 31, 1)
    assert health(store, epoch).ack_unknown == 1
    store.reset(epoch)
    assert health(store, epoch).ack_correlation_lost == 7


def owned_size(obj, seen=None):
    """Measure reachable retained data, excluding code/types/dependency handles."""
    seen = seen or set()
    if id(obj) in seen: return 0
    seen.add(id(obj))
    n = sys.getsizeof(obj)
    if isinstance(obj, dict): return n + sum(owned_size(k, seen) + owned_size(v, seen) for k, v in obj.items())
    if isinstance(obj, (tuple, list, set)): return n + sum(owned_size(v, seen) for v in obj)
    if is_dataclass(obj): return n + sum(owned_size(getattr(obj, f.name), seen) for f in fields(obj))
    return n


def test_whole_service_limits_loss_replay_and_epoch_eviction():
    limits = d.Limits(8, 32768)
    store, epoch, clock = opened(limits)
    for seq in range(100):
        store.received(epoch, seq, 26)
        assert store.usage().items <= limits.max_items and store.usage().bytes <= limits.max_bytes
        assert owned_size(store._states) + sys.getsizeof(store) < store.usage().bytes
    events, loss = store.host_replay(epoch, 0, 10000).value
    assert len(events) <= 6 and loss.first_id == 1 and loss.last_id == events[0].event_id - 1
    assert loss.topic == 'host-diagnostics' and loss.count == loss.last_id
    assert store.host_replay(epoch, events[-1].event_id, 1).value == ((), None)
    dropped = health(store, epoch).retention_dropped
    store.reset(epoch)
    assert health(store, epoch).retention_dropped >= dropped
    store.disconnect(epoch)
    for i in range(2, 30):
        result = store.open(LegacyIdentity(i, 10))
        assert isinstance(result, Ok)
        store.disconnect(result.value)
    assert store.usage().evicted_epochs > 0
    assert store.host_snapshot(epoch) == Error(Code.STALE)


def test_tiny_limits_tracking_rejection_and_redacted_closed_vocabulary():
    with pytest.raises(ValueError): d.Diagnostics(d.Limits(1, 1))
    store, epoch, clock = opened(d.Limits(1, 8192))
    assert store.host_replay(epoch, 0, 10).value[1].count == 1
    assert store.begin_write(epoch, 26, 1) == Error(Code.FULL)
    assert store.usage().write_observation_lost == 1 and health(store, epoch).ack_correlation_lost == 1
    for metrics in [((d.HostField.rx_bytes, 'token'),), ((1, 23),), ((d.HostField.rx_bytes, -1),)]:
        with pytest.raises(ValueError): d.HostEvent(epoch, 1, 1, 1, 0, 0, d.HostSource.transport, metrics)
    with pytest.raises(ValueError): d.HostEvent(epoch, 1, 1, 1, 0, 0, 'endpoint', ())
    assert 'credential' not in repr(store.host_replay(epoch, 0, 10))


def test_explicit_probe_lifecycle_fake_wake_lateness_no_catch_up():
    async def run():
        clock = Clock()
        wakes = asyncio.Queue()
        async def sleep(seconds):
            await wakes.get()
        store = d.Diagnostics(d.Limits(), clock=clock, sleep=sleep)
        epoch = store.open(LegacyIdentity(1, 1)).value
        assert store._probe is None
        assert isinstance(store.start_probe(100_000_000), Ok)
        task = store._probe
        store.start_probe()
        assert store._probe is task
        await asyncio.sleep(0)
        clock.advance(350_000_000); wakes.put_nowait(None)
        await asyncio.sleep(0)
        assert health(store, epoch).last_loop_delay_ns == 250_000_000
        count = len(store.host_replay(epoch, 0, 100).value[0])
        await asyncio.sleep(0)
        assert len(store.host_replay(epoch, 0, 100).value[0]) == count
        await store.stop_probe(); assert task.done()
        await store.close(); await store.close()
        assert store.start_probe() == Error(Code.CLOSED)
        assert store.host_snapshot(epoch) == Error(Code.CLOSED)
        assert store.host_replay(epoch, 0, 1) == Error(Code.CLOSED)
    asyncio.run(run())


class Writer:
    def __init__(self):
        self.data = []; self.gate = None; self.failed = False; self.closed = False
    def write(self, raw):
        if self.failed: raise OSError('SECRET_UNREDACTED_EXCEPTION')
        self.data.append(raw)
    async def drain(self):
        if self.gate is not None: await self.gate.wait()
    def close(self): self.closed = True
    async def wait_closed(self): pass
    def get_extra_info(self, name): return self if name == 'socket' else ('127.0.0.1', 1234)
    def setsockopt(self, *args): pass


async def noop(*args): pass


def make_server(clock=None, **kwargs):
    received = []
    async def packet(s, frame, now): return {}
    def create(first, writer, capabilities, build):
        return TransportSession(first.robot_id, first.session_id, writer, None, capabilities, build, '', first.seq, first.uptime_ms)
    async def disconnect(s): s.connected = False
    hooks = TransportHooks(create, lambda *a: False, lambda *a: None, noop, disconnect,
                           lambda *a: None, {wire.STATE: packet, wire.ACK: packet}, lambda *a: received.append(a), noop, lambda: None)
    server = ConnectionServer(DEMO_TOKEN.encode(), RobotRegistry(4), hooks, **kwargs)
    if clock is not None: server.diagnostics = d.Diagnostics(d.Limits(), clock=clock)
    return server


def session(server, robot=1, sid=10):
    s = TransportSession(robot, sid, Writer(), None, 0, '', '', 0, 0)
    server.registry.register(s)
    server._open_diagnostics(s, LegacyIdentity(robot, sid))
    return s


def command(s, seq=1):
    return wire.Packet(wire.COMMAND, s.robot_id, s.session_id, seq, 0, wire.COMMAND_DATA.pack(wire.STOP, 0, 0, 0, DEMO_TOKEN.encode()))


def hello(robot=1, sid=10):
    return wire.Packet(wire.HELLO, robot, sid, 1, 4294967295, wire.HELLO_DATA.pack(0, DEMO_TOKEN.encode(), b'fake')).encode()


def test_stalled_writer_other_peer_ack_receipt_and_probe_continue():
    async def run():
        clock = Clock(); server = make_server(clock)
        slow, fast = session(server), session(server, 2)
        slow.writer.gate = asyncio.Event()
        a = server.diagnostic_epoch(slow); b = server.diagnostic_epoch(fast)
        pending = asyncio.create_task(server.write_command(slow, command(slow)))
        await asyncio.sleep(0)
        await server.write_command(fast, command(fast))
        clock.advance(50_000_000)
        ack = Frame(wire.ACK, fast.robot_id, fast.session_id, 1, 0, wire.ACK_DATA.pack(1, 0))
        server._observe_frame(fast, ack)
        server.diagnostics.probe_sample(clock.ns - 10_000_000)
        assert not pending.done()
        assert health(server.diagnostics, b).ack_count == 1
        assert health(server.diagnostics, b).last_ack_latency_ns == 50_000_000
        assert health(server.diagnostics, b).last_loop_delay_ns == 10_000_000
        assert health(server.diagnostics, a).oldest_queue_age_ns == 50_000_000
        slow.writer.gate.set(); await pending
        assert health(server.diagnostics, a).queue_bytes == 0
        await server.close()
    asyncio.run(run())


def test_actual_accept_ack_is_observed_before_slow_application_handler():
    async def run():
        clock = Clock(); server = make_server(clock); reader = asyncio.StreamReader(); writer = Writer()
        arrived, release = asyncio.Event(), asyncio.Event()
        async def handler(s, frame, now):
            arrived.set(); await release.wait(); return {}
        server.hooks.packet_handlers[wire.ACK] = handler
        reader.feed_data(hello())
        task = asyncio.create_task(server.accept(reader, writer))
        while not server.registry.sessions: await asyncio.sleep(0)
        s = next(iter(server.registry.sessions.values())); epoch = server.diagnostic_epoch(s)
        await server.write_command(s, command(s))
        clock.advance(25_000_000)
        reader.feed_data(wire.Packet(wire.ACK, 1, 10, 3, 1, wire.ACK_DATA.pack(1, 0)).encode())
        await asyncio.wait_for(arrived.wait(), 1)
        h = health(server.diagnostics, epoch)
        assert h.packet_count == 1 and h.ack_count == 0  # handler has not accepted it yet
        clock.advance(100_000_000); release.set(); reader.feed_eof(); await task
        h = health(server.diagnostics, epoch)
        assert h.packet_count == 2 and h.sequence_gaps == 1 and h.last_ack_latency_ns == 25_000_000
        assert not health(server.diagnostics, epoch).connected
        await server.close()
    asyncio.run(run())


def test_actual_write_failure_timeout_cancel_reset_and_close_cleanup():
    async def run():
        clock = Clock(); server = make_server(clock); s = session(server); epoch = server.diagnostic_epoch(s)
        s.writer.failed = True
        with pytest.raises(OSError): await server.write_command(s, command(s))
        assert health(server.diagnostics, epoch).tx_bytes == 0
        assert health(server.diagnostics, epoch).ack_correlation_lost == 1
        s.writer.failed = False; s.writer.gate = asyncio.Event()
        pending = asyncio.create_task(server.write_command(s, command(s, 2)))
        await asyncio.sleep(0); server.diagnostics.reset(epoch); pending.cancel()
        with pytest.raises(asyncio.CancelledError): await pending
        assert health(server.diagnostics, epoch).queue_bytes == 0
        assert health(server.diagnostics, epoch).tx_bytes == 0
        with pytest.raises(asyncio.TimeoutError): await server.write_command(s, command(s, 3))
        assert health(server.diagnostics, epoch).queue_bytes == 0
        assert 'SECRET_UNREDACTED_EXCEPTION' not in repr(server.diagnostics.host_replay(epoch, 0, 100))
        async def broken(): raise RuntimeError('cleanup')
        server.hooks.stop = broken
        with pytest.raises(RuntimeError): await server.close()
        assert server.diagnostics.host_snapshot(epoch) == Error(Code.CLOSED)
    asyncio.run(run())


def test_policy_factories_are_instance_scoped_dynamic_default_and_credential_private(monkeypatch):
    async def run():
        original = policy.create_policy
        called = []
        def factory(label):
            def create(credentials):
                called.append(label)
                assert not hasattr(credentials, 'token')
                return original(credentials)
            return create
        one, two, default = make_server(policy_factory=factory('one')), make_server(policy_factory=factory('two')), make_server()
        monkeypatch.setattr(policy, 'create_policy', factory('default'))
        for server in [one, two, default]:
            reader = asyncio.StreamReader(); reader.feed_data(hello()); reader.feed_eof()
            await server.accept(reader, Writer())
            s = session(server, 2)
            await server.write_command(s, command(s))  # unbound fallback uses same factory
            await server.close()
        assert called == ['one', 'one', 'two', 'two', 'default', 'default']
    asyncio.run(run())


def test_server_start_probe_and_partial_start_failure_cleanup(monkeypatch):
    async def run():
        server = make_server()
        assert server.diagnostics._probe is None
        await server.start('127.0.0.1', 0)
        task = server.diagnostics._probe
        assert task is not None
        await server.close(); assert task.done()
        failed = make_server()
        monkeypatch.setattr(failed.diagnostics, 'start_probe', lambda: Error(Code.FAILED))
        with pytest.raises(wire.WireError): await failed.start('127.0.0.1', 0)
        assert not failed.listener.is_serving() and failed.diagnostics._probe is None
        await failed.close()
    asyncio.run(run())


@pytest.fixture(scope='module')
def native_seam(tmp_path_factory):
    spec = importlib.util.spec_from_file_location('sdk_seam', HOST / 'tests/foundation/test_native_network_binding.py')
    sdk = importlib.util.module_from_spec(spec); spec.loader.exec_module(sdk)
    build = tmp_path_factory.mktemp('native-policy-selection')
    wifi = sdk.WIFI.replace('struct Wifi {', 'extern int startup;\nstruct Wifi {').replace('void persistent(bool) {}', 'void persistent(bool) { ++startup; }')
    files = {'Arduino.h': sdk.ARDUINO, 'WiFi.h': wifi, 'ArduinoOTA.h': sdk.OTA,
             'fleet_config.h': sdk.CONFIG, 'lwip/sockets.h': sdk.SOCKETS,
             'esp_timer.h': '#include "Arduino.h"\ninline int64_t esp_timer_get_time() { return int64_t(nowMs)*1000; }\n',
             'esp_system.h': '#pragma once\nenum esp_reset_reason_t { ESP_RST_UNKNOWN, ESP_RST_POWERON, ESP_RST_EXT, ESP_RST_SW, ESP_RST_PANIC, ESP_RST_INT_WDT, ESP_RST_TASK_WDT, ESP_RST_WDT, ESP_RST_DEEPSLEEP, ESP_RST_BROWNOUT, ESP_RST_SDIO };\ninline esp_reset_reason_t esp_reset_reason() { return ESP_RST_POWERON; }\n',
             'freertos/FreeRTOS.h': '#pragma once\ninline bool xPortInIsrContext() { return false; }\n',
             'protocol/session.h': (HOST / 'tests/foundation/native_network_policy.h').read_text().replace('REAL_SESSION_HEADER', str(ROOT / 'include/protocol/session.h'))}
    files['esp_wifi.h'] = sdk.ESP_WIFI
    for name, contents in files.items():
        path = build / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(contents)
    harness = build / 'seam.cpp'
    harness.write_text((HOST / 'tests/foundation/native_network_binding.cpp').read_text().split('int main(')[0] + r'''
int startup=0, configured=0;
bool allowed=true;
bool selectPolicy(protocol::SessionPolicy &p) {
  ++configured;
  assert(&p==&policy && p.version()==1 && p.receive_capacity()==76);
  assert(!startup && !bootId && sock<0 && !WiFi.eventCallback);
  assert(features.control==dispatchControl && controlFeature==controlRequest);
  return allowed;
}
int main(int argc,char **argv) {
  assert(argc==2);std::string mode=argv[1];
  protocol::FeatureHooks hooks;hooks.control=controlRequest;
  if(mode=="default")fleetBegin(drive,stopCallback,speed,configure,hooks);
  else if(mode=="null")fleetBegin(drive,stopCallback,speed,configure,hooks,nullptr);
  else { allowed=mode=="accept";fleetBegin(drive,stopCallback,speed,configure,hooks,selectPolicy); }
  if(mode=="reject") { assert(configured==1 && !enabled && !startup && !bootId && sock<0 && !WiFi.eventCallback);poll();assert(sock<0); }
  else { assert(enabled && startup==1 && bootId && WiFi.eventCallback);poll();assert(sock>=0 && policy.version()==1);assert(configured==(mode=="accept")); }
}
''')
    binary = build / 'seam'
    compiler = shutil.which('clang++') or shutil.which('g++')
    result = subprocess.run([compiler, '-std=c++11', '-DTEST_DEFAULT_POLICY', '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined', '-I', str(build), '-I', str(ROOT / 'include'), '-I', str(ROOT / 'src'), str(harness), str(ROOT / 'src/network/diagnostics.cpp'), '-o', str(binary)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return binary


@pytest.mark.parametrize('mode', ['default', 'null', 'accept', 'reject'])
def test_actual_native_policy_selection_callback(native_seam, mode):
    subprocess.run([str(native_seam), mode], check=True, capture_output=True, text=True)


def test_ack_receipt_before_drain_and_before_future_command_are_distinct():
    store, epoch, clock = opened()
    receipt = clock.ns
    clock.advance(10)
    w = store.begin_write(epoch, 37, 42).value
    store.handed(w)
    store.received(epoch, 1, 31, 42, observed_ns=receipt, measurement_epoch=1)
    assert health(store, epoch).ack_unknown == 1 and health(store, epoch).ack_count == 0
    clock.advance(15)
    store.received(epoch, 2, 31, 42)
    h = health(store, epoch)
    assert h.last_ack_latency_ns == 15 and h.queue_bytes == 37  # reply before drain is valid
    store.end_write(w)


@pytest.mark.parametrize('mode', ['payload', 'policy', 'reset'])
def test_actual_rejected_payload_policy_and_awaited_reset_do_not_advance_metrics(mode):
    async def run():
        from rrv2.protocol.features import Disposition
        class Rejecting(policy.SessionPolicy):
            def received(self, context, frame): return Disposition(mode='closed')
        clock = Clock()
        server = make_server(clock, policy_factory=Rejecting if mode == 'policy' else None)
        reader = asyncio.StreamReader(); writer = Writer()
        entered, release = asyncio.Event(), asyncio.Event()
        async def handler(s, frame, now):
            if mode == 'payload': raise wire.WireError('malformed payload')
            entered.set(); await release.wait(); return {}
        server.hooks.packet_handlers[wire.STATE] = handler
        reader.feed_data(hello())
        task = asyncio.create_task(server.accept(reader, writer))
        while not server.registry.sessions: await asyncio.sleep(0)
        s = next(iter(server.registry.sessions.values())); epoch = server.diagnostic_epoch(s)
        reader.feed_data(wire.Packet(wire.STATE, 1, 10, 100, 1, b'invalid-domain-data').encode())
        if mode == 'reset':
            await asyncio.wait_for(entered.wait(), 1)
            clock.advance(100); server.diagnostics.reset(epoch); release.set(); reader.feed_eof()
        await asyncio.wait_for(task, 1)
        h = health(server.diagnostics, epoch)
        assert h.packet_count == (0 if mode == 'reset' else 1)
        assert h.sequence_gaps == 0
        await server.close()
    asyncio.run(run())


def test_actual_unknown_ack_rejection_is_counted_without_rx_admission():
    async def run():
        clock = Clock(); server = make_server(clock); reader = asyncio.StreamReader(); writer = Writer()
        async def reject(s, frame, now): raise wire.WireError('ACK references an unknown command')
        server.hooks.packet_handlers[wire.ACK] = reject
        reader.feed_data(hello())
        task = asyncio.create_task(server.accept(reader, writer))
        while not server.registry.sessions: await asyncio.sleep(0)
        s = next(iter(server.registry.sessions.values())); epoch = server.diagnostic_epoch(s)
        reader.feed_data(wire.Packet(wire.ACK, 1, 10, 9, 0, wire.ACK_DATA.pack(999, 0)).encode())
        await asyncio.wait_for(task, 1)
        h = health(server.diagnostics, epoch)
        assert h.ack_unknown == 1 and h.packet_count == 1 and h.sequence_gaps == 0
        assert any(e.reason == 4 for e in server.diagnostics.host_replay(epoch, 0, 100).value[0])
        await server.close()
    asyncio.run(run())


def test_bound_listener_address_failure_is_closed_before_start_returns(monkeypatch):
    async def run():
        class Listener:
            closed = False
            waited = False
            @property
            def sockets(self): raise OSError('address unavailable')
            def close(self): self.closed = True
            async def wait_closed(self): self.waited = True
        listener = Listener()
        async def bind(*args, **kwargs): return listener
        monkeypatch.setattr(asyncio, 'start_server', bind)
        server = make_server()
        with pytest.raises(OSError): await server.start('127.0.0.1', 0)
        assert listener.closed and listener.waited and server.diagnostics._probe is None
        await server.close()
    asyncio.run(run())
