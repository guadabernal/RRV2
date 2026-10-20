"""Real host executor with substituted protocol/owner implementations, no devices."""
import asyncio
from dataclasses import replace, FrozenInstanceError
import json
from pathlib import Path
import sys

import pytest
from capture_support import capture_text

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import fleet_protocol as wire
from fleet_server import FleetServer, Session, Profile, DEMO_TOKEN
from rrv2.protocol import session as protocol
from rrv2.protocol.contracts import Frame, Offer, HEADER, decode_frame
from rrv2.protocol.features import (Action, Disposition, FeatureHooks, ConfigRequest,
    AuthorityRequest, WireReservation, CommandResult, ConfigResult, Sample, Estimate,
    Event, Metric, RequestMeta, FeatureReplyBuffer)
from rrv2.protocol.types import (Ok, Error, Code, Identity, LegacyIdentity, Stamp,
                                Revision, Pose2, Velocity)
from rrv2.simulation.robot import SimRobot


TOKEN = DEMO_TOKEN.encode()
ID = Identity(1, 99, 10)
META = RequestMeta(ID, 4)
REV = Revision(1, 1, bytes([1]) * 32)


def frame(kind, seq=1, payload=b'', *, version=1, robot=1, session=10, boot=0):
    return Frame(kind, robot, session, seq, 100, payload, version, boot)


def hello(token=TOKEN):
    return frame(wire.HELLO, payload=wire.HELLO_DATA.pack(3, token, b'fake'))


def ack(seq, command):
    return frame(wire.ACK, seq, wire.ACK_DATA.pack(command, 0))


def command(seq, op):
    return frame(wire.COMMAND, seq, wire.COMMAND_DATA.pack(op, 0, 0, 300, bytes(32)))


class Writer:
    def __init__(self):
        self.frames = []
        self.trace = []
        self.gate = None
        self.fail = False
        self.closed = False

    def get_extra_info(self, name):
        return self if name == 'socket' else ('127.0.0.1', 1234)

    def setsockopt(self, *args):
        self.trace.append('nodelay')

    def write(self, data):
        self.frames.append(decode_frame(data, allow_v2=True))
        self.trace.append(('write', self.frames[-1].seq))

    async def drain(self):
        self.trace.append('drain enter')
        if self.gate:
            await self.gate.wait()
        if self.fail:
            raise OSError('private details must not be recorded ' + DEMO_TOKEN)
        self.trace.append('drain exit')

    def close(self):
        self.closed = True
        self.trace.append('close')

    async def wait_closed(self):
        self.trace.append('wait closed')


async def until(predicate):
    async with asyncio.timeout(3):
        while not predicate():
            await asyncio.sleep(.001)


def install(monkeypatch, policy_type):
    policies = []
    def factory(credentials):
        result = policy_type(credentials)
        policies.append(result)
        return result
    monkeypatch.setattr(protocol, 'create_policy', factory)
    return policies


class Deferred(protocol.SessionPolicy):
    def __init__(self, credentials):
        super().__init__(credentials)
        self.contexts = []
        self.closed = 0

    def begin(self, context):
        self.contexts.append(context)
        return Disposition('negotiating', (Action('defer_start'),), False)

    def received(self, context, incoming):
        self.contexts.append(context)
        if incoming.kind == wire.LOG:
            return Disposition('active', (Action('resume_start'),), False)
        return Disposition('negotiating')

    def tick(self, context):
        return Disposition('negotiating')

    def close(self):
        self.closed += 1


def test_deferred_welcome_and_config_effects_resume_once(tmp_path, monkeypatch):
    async def run():
        policies = install(monkeypatch, Deferred)
        server = FleetServer(DEMO_TOKEN, {wire.robot_key(1): Profile(calibrated=True)}, tmp_path)
        reader, writer = asyncio.StreamReader(), Writer()
        prepared = server.transport.hooks.prepare_session
        def prepare(s, old, first):
            result = prepared(s, old, first)
            s.resume_sensors = True
            s.resume_explore = object()
            return result
        server.transport.hooks.prepare_session = prepare
        resumed = []
        async def resume(s, config):
            resumed.append(config)
        monkeypatch.setattr(server.control, '_resume_explore', resume)
        task = asyncio.create_task(server._accept(reader, writer))
        try:
            reader.feed_data(hello().encode())
            await until(lambda: len(writer.frames) == 1)
            s = server.sessions[wire.robot_key(1)]
            assert writer.frames[0].payload[0] == wire.WELCOME
            assert s.controller is None and not s.ready
            reader.feed_data(ack(2, 1).encode())
            await until(lambda: len(getattr(s, '_protocol_acks', [])) == 1)
            assert not s.ready and not s.sensors_on and len(writer.frames) == 1
            reader.feed_data(frame(wire.LOG, 3).encode())
            await until(lambda: len(writer.frames) == 3)
            assert [x.payload[0] for x in writer.frames] == [wire.WELCOME, wire.SENSORS, wire.CONFIG]
            assert s.ready and s.controller is not None and s.sensors_on
            await server._protocol_effect(s, 'defer_start')
            reader.feed_data(ack(4, 3).encode())
            await until(lambda: len(s._protocol_acks) == 1)
            assert not s.speed_mode and resumed == []
            reader.feed_data(frame(wire.LOG, 5).encode() + frame(wire.LOG, 6).encode())
            await until(lambda: len(resumed) == 1)
            assert s.speed_mode and len(writer.frames) == 3
            assert all(c.authenticated and c.identity == LegacyIdentity(1, 10) for c in policies[0].contexts)
            assert all(DEMO_TOKEN not in repr(c) for c in policies[0].contexts)
        finally:
            reader.feed_eof()
            await task
            await server.close()
        assert policies[0].closed == 1 and not server.transport._policies
    asyncio.run(run())


def test_ordered_send_drain_and_ack_bookkeeping(tmp_path, monkeypatch):
    class Sends(Deferred):
        def received(self, context, incoming):
            if incoming.kind == wire.ACK and incoming.payload[:4] == (1).to_bytes(4, 'little'):
                return Disposition('negotiating', (Action('send', command(2, wire.STOP)),
                                                   Action('send', frame(wire.LOG, 3, b'barrier'))))
            return super().received(context, incoming)
    async def run():
        install(monkeypatch, Sends)
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        reader, writer = asyncio.StreamReader(), Writer()
        task = asyncio.create_task(server._accept(reader, writer))
        try:
            reader.feed_data(hello().encode())
            await until(lambda: len(writer.frames) == 1)
            writer.gate = asyncio.Event()
            reader.feed_data(ack(2, 1).encode())
            await until(lambda: len(writer.frames) == 2)
            s = server.sessions[wire.robot_key(1)]
            assert s.pending[2][0] == wire.STOP
            assert len(writer.frames) == 2  # second action waits for the first drain
            writer.gate.set()
            await until(lambda: len(writer.frames) == 3)
            assert writer.frames[1].payload[5:] == TOKEN
            assert s.tx_seq == 3
            reader.feed_data(ack(3, 2).encode() + frame(wire.LOG, 4).encode())
            await until(lambda: s.ready)
            assert 2 not in s.pending and [f.seq for f in writer.frames] == [1, 2, 3]
        finally:
            if writer.gate:
                writer.gate.set()
            reader.feed_eof()
            await task
            await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('failure', ['write', 'select', 'owner'])
def test_failed_action_stops_closes_never_resumes(tmp_path, monkeypatch, failure):
    class Fails(Deferred):
        def received(self, context, incoming):
            if incoming.kind == wire.LOG:
                action = Action('send', frame(wire.LOG, 2)) if failure == 'write' else (
                    Action('set_version', frame(8, 2, Offer(2, 2, 0).encode(), version=2, boot=99))
                    if failure == 'select' else Action('deliver', event=CommandResult(META, 0)))
                return Disposition('negotiating', (action, Action('resume_start')), False)
            return super().received(context, incoming)
    async def run():
        install(monkeypatch, Fails)
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        reader, writer = asyncio.StreamReader(), Writer()
        effects = []
        actual = server.transport.hooks.effect
        async def effect(s, kind):
            effects.append(kind)
            await actual(s, kind)
        server.transport.hooks.effect = effect
        task = asyncio.create_task(server._accept(reader, writer))
        reader.feed_data(hello().encode())
        await until(lambda: len(writer.frames) == 1)
        s = server.sessions[wire.robot_key(1)]
        if failure == 'write':
            writer.fail = True
        if failure == 'owner':
            # A malformed callback output must fail before a later resume.
            server.transport._policies[id(s)][1] = ID
            async def invalid(event):
                return object()
            server.control.receive_feature = invalid
            # Deliver under a v1 header deliberately retained by this test policy.
            server.transport._policies[id(s)][1] = LegacyIdentity(1, 10)
            async def invalid_received(event):
                raise ValueError(DEMO_TOKEN)
            server.transport._policies[id(s)][0].features = FeatureHooks(received=invalid_received)
        reader.feed_data(frame(wire.LOG, 2).encode())
        await task
        assert effects == ['defer_start', 'stop']
        assert s.controller is None and not s.ready and writer.closed
        assert not any(DEMO_TOKEN in text for text in server.events)
        await server.close()
    asyncio.run(run())


class Selected(protocol.SessionPolicy):
    """Opt-in fake, demonstrating T21b replaces only a protocol-owned factory."""
    def begin(self, context):
        return Disposition('negotiating', (Action('defer_start'),), False)

    def header_size(self, prefix):
        magic, version, kind, size, robot, session, *_ = HEADER.unpack(prefix)
        if version == 1:
            return super().header_size(prefix)
        assert self.awaiting_v2 or self.version == 2
        assert magic == b'RR' and kind <= 12 and size <= 4096 and robot and session
        return Ok(34)

    def decode(self, raw):
        return Ok(decode_frame(raw, allow_v2=getattr(self, 'awaiting_v2', False) or self.version == 2))

    def received(self, context, incoming):
        if incoming.kind == wire.ACK and incoming.version == 1:
            self.awaiting_v2 = True
            return Disposition('negotiating', dispatch_legacy=False)
        if incoming.kind == 8:
            return Disposition('active', (Action('set_version', incoming),), False)
        return Disposition('active', dispatch_legacy=False)

    def select_version(self, incoming):
        self.version = 2
        self._selected_identity = Identity(incoming.robot_id, incoming.boot_id, incoming.session_id)
        return Ok(None)

    def active_identity(self):
        return getattr(self, '_selected_identity', None) if self.version == 2 else None

    def encode(self, outgoing):
        if self.version == 1:
            return super().encode(outgoing)
        # A legacy disconnect STOP is intentionally unsupported by this fake.
        return Ok(outgoing.encode()) if outgoing.version == 2 else Error(Code.UNSUPPORTED)

    def tick(self, context):
        return Disposition('negotiating' if self.version == 1 else 'active')


async def selected_connection(server, reader, writer):
    task = asyncio.create_task(server._accept(reader, writer))
    reader.feed_data(hello().encode())
    await until(lambda: len(writer.frames) == 1)
    reader.feed_data(ack(2, 1).encode())
    negotiate = frame(8, 3, Offer(2, 2, 0).encode(), version=2, boot=99)
    reader.feed_data(negotiate.encode())
    s = server.sessions[wire.robot_key(1)]
    await until(lambda: server.transport._policies[id(s)][1] == ID)
    return task, s


@pytest.mark.parametrize('bad_identity', ['robot', 'session', 'boot', 'replay'])
def test_selected_parser_rejects_identity_and_replay(tmp_path, monkeypatch, bad_identity):
    async def run():
        policies = install(monkeypatch, Selected)
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        reader, writer = asyncio.StreamReader(), Writer()
        task, s = await selected_connection(server, reader, writer)
        invalid = frame(wire.LOG, 4, version=2, boot=99)
        invalid = replace(invalid, **{'robot': {'robot_id': 2}, 'session': {'session_id': 11},
                                      'boot': {'boot_id': 100}, 'replay': {'seq': 3}}[bad_identity])
        reader.feed_data(invalid.encode())
        await task
        assert not s.connected and writer.closed and policies[0].version == 2
        await server.close()
    asyncio.run(run())


def sample(kind='state', sensor=0):
    stamp = Stamp(ID, f'tof:{sensor}' if kind == 'tof' else kind, 7, 123456, 55, 98765, None, 4, REV)
    payload = (bytes(20) if kind == 'state' else bytes(45) if kind == 'imu'
               else bytes([sensor]) + SimRobot(1, Profile(), DEMO_TOKEN)._tof(sensor))
    return Sample(stamp, sensor, kind, payload)


def estimate(s):
    return Estimate(s.stamp, 2, Pose2(1., 2., .5), Velocity(.2, .3), (1., 0., 0., 0., 1., 0., 0., 0., 1.), 'ready')


def test_typed_delivery_routes_owners_and_detached_estimate(tmp_path, monkeypatch):
    state, imu, tof = sample(), sample('imu'), sample('tof', 2)
    health = Event(ID, 1, 99, 100, None, 1, 1, 2, None, 0, (Metric(16, 2),))
    authority = Event(ID, 2, 101, 102, None, 5, 9, 0, None, 0,
                      tuple(Metric(i, v) for i, v in ((11, 2), (12, 3), (13, 200), (14, 4), (15, 1), (16, 0))))
    reservation = WireReservation(META, 'request', 1, 0, 2, 0, 'path', ('zone',))
    config = ConfigResult(META, 1, 0, REV, REV.active_hash)
    values = (state, imu, tof, CommandResult(META, 0), config, reservation, health, authority)
    class Delivery(Selected):
        def received(self, context, incoming):
            if incoming.kind == wire.LOG:
                return Disposition('active', tuple(Action('deliver', event=e) for e in values), False)
            return super().received(context, incoming)
    async def run():
        install(monkeypatch, Delivery)
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        server.transport.submit_consumer = None
        await server.start('127.0.0.1', 0)
        reader, writer = asyncio.StreamReader(), Writer()
        task, s = await selected_connection(server, reader, writer)
        from test_host_lifecycle_seams import snapshot
        cfg = snapshot(1)
        s.bind_config(cfg)
        with pytest.raises(TypeError):
            cfg.resolved['policy']['network']['connect_timeout_ms'] = 1
        calls, subscribed = [], []
        current_estimate = estimate(state)
        def estimation(value):
            calls.append(('estimation', value, s.estimation.config_snapshot))
            return Ok(current_estimate)
        def mapping(value, pose):
            calls.append(('mapping', value, pose, s.mapping.config_snapshot))
            return Ok(None)
        async def control(value):
            calls.append(('control', value))
            return Ok(None)
        async def navigation(value):
            calls.append(('navigation', value))
            return Ok(None)
        s.estimation.receive_feature = estimation
        s.estimation.snapshot_estimate = lambda: current_estimate
        s.mapping.receive_feature = mapping
        server.control.receive_feature = control
        server._services._navigation.receive_feature = navigation
        server._services.subscribe('fake', ('health',), subscribed.append)
        reader.feed_data(frame(wire.LOG, 4, version=2, boot=99).encode())
        await until(lambda: len(subscribed) == 2)
        assert [v[0] for v in calls] == ['control', 'estimation', 'mapping', 'estimation', 'mapping', 'control', 'control', 'navigation', 'control']
        assert calls[0][1] is calls[1][1] is calls[2][1] is state and calls[2][2] is current_estimate
        assert calls[4][1] is tof and calls[4][2] is current_estimate
        assert calls[1][2] is calls[2][3] is calls[4][3] is s.config_snapshot
        with pytest.raises(FrozenInstanceError):
            current_estimate.pose.x_m = 42
        assert calls[-1] == ('control', authority)
        assert subscribed[0].data['event_id'] == 1
        assert subscribed[0].data['identity'] == dict(robot_id=1, boot_id=99, session_id=10)
        assert subscribed[0].data['received_ns'] == 100 and subscribed[0].data['utc_ns'] is None
        reader.feed_eof()
        await task
        await server.close()
        captures = (await capture_text(server.recorder))
        assert '"health"' in captures and DEMO_TOKEN not in captures
    asyncio.run(run())


@pytest.mark.parametrize('where', ['hello', 'command'])
def test_authentication_precedes_replacement_transition_and_owner(tmp_path, monkeypatch, where):
    class Tracks(Selected):
        calls = []
        def begin(self, context):
            self.calls.append('begin')
            return super().begin(context)
        def received(self, context, incoming):
            self.calls.append('received')
            return super().received(context, incoming)
    async def run():
        install(monkeypatch, Tracks)
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        reader, writer = asyncio.StreamReader(), Writer()
        task, original = await selected_connection(server, reader, writer)
        before = list(Tracks.calls)
        if where == 'hello':
            other_reader, other_writer = asyncio.StreamReader(), Writer()
            other_reader.feed_data(hello(b'f' * 32).encode())
            other_reader.feed_eof()
            await server._accept(other_reader, other_writer)
            assert other_writer.closed and not other_writer.frames
            assert server.sessions[original.key] is original and original.connected
        else:
            payload = bytes([wire.STOP]) + b'f' * 32 + bytes(60)
            reader.feed_data(frame(wire.COMMAND, 4, payload, version=2, boot=99).encode())
            await task
        assert Tracks.calls == before
        reader.feed_eof()
        await task
        await server.close()
    asyncio.run(run())


def test_dispatch_requests_reach_exact_owner_and_bad_results_close(tmp_path, monkeypatch):
    requests = (ConfigRequest(META, 'begin', 1, 100, 1, REV.active_hash),
                AuthorityRequest(META, 'acquire', 5, 0, 1, 300, REV.active_hash),
                WireReservation(META, 'request', 1, 0, 2, 0, 'path', ('zone',)))
    class Dispatches(Selected):
        async def dispatch(self, request):
            callback = self.features.navigation if isinstance(request, WireReservation) else self.features.control
            return await callback(request)
        async def received(self, context, incoming):
            if incoming.kind == wire.LOG:
                for request in requests:
                    result = await self.dispatch(request)
                    assert isinstance(result, Ok)
                    FeatureReplyBuffer(result.value)
                return Disposition('active', dispatch_legacy=False)
            return super().received(context, incoming)
    async def run():
        install(monkeypatch, Dispatches)
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        await server.start('127.0.0.1', 0)
        calls = []
        async def control(value):
            calls.append(('control', value))
            return Ok((CommandResult(value.meta, 0),))
        async def navigation(value):
            calls.append(('navigation', value))
            return Ok((value,))
        server.control.dispatch_feature = control
        server._services._navigation.dispatch_feature = navigation
        reader, writer = asyncio.StreamReader(), Writer()
        task, s = await selected_connection(server, reader, writer)
        reader.feed_data(frame(wire.LOG, 4, version=2, boot=99).encode())
        await until(lambda: len(calls) == 3)
        assert calls == [('control', requests[0]), ('control', requests[1]), ('navigation', requests[2])]
        # Callback publication still validates fixed count/encoded byte bounds.
        async def invalid(value):
            return Ok(tuple(CommandResult(value.meta, 0) for _ in range(9)))
        server.transport._policies[id(s)][0].features = replace(
            server.transport._policies[id(s)][0].features,
            control=lambda value: server.transport._feature_call(s, invalid, value, replies=True))
        reader.feed_data(frame(wire.LOG, 5, version=2, boot=99).encode())
        await task
        assert writer.closed and not s.connected
        await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('suspend', ['request', 'bytes'])
def test_outbound_capture_fences_replaced_session_after_last_await(tmp_path, monkeypatch, suspend):
    class Outbound(Selected):
        def __init__(self, credentials):
            super().__init__(credentials)
            self.entered = asyncio.Event()
            self.release = asyncio.Event()
        async def encode_request(self, value):
            assert value.meta.identity == ID
            if suspend == 'request':
                self.entered.set()
                await self.release.wait()
            return Ok(frame(wire.LOG, value.meta.command_seq, b'encoded typed request', version=2, boot=99))
        async def encode_event(self, value):
            return await self.encode_request(value)
        async def encode(self, value):
            if value.version == 2 and suspend == 'bytes':
                self.entered.set()
                await self.release.wait()
            return super().encode(value)
    async def run():
        policies = install(monkeypatch, Outbound)
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        reader, writer = asyncio.StreamReader(), Writer()
        task, original = await selected_connection(server, reader, writer)
        send = server.control.feature_sender(ID)
        request = ConfigRequest(META, 'abort', 1)
        sending = asyncio.create_task(send(request))
        await policies[0].entered.wait()
        replacement = Session(1, 11, Writer(), Profile(), 3, 'fake', 'local', 1, 100)
        server.registry.register(replacement)
        policies[0].release.set()
        assert await sending == Error(Code.STALE)
        assert await send(CommandResult(META, 0), completion=True) == Error(Code.STALE)
        assert len(writer.frames) == 1 and replacement.writer.frames == []
        reader.feed_eof()
        await task
        await server.close()
    asyncio.run(run())


def test_outbound_typed_request_and_completion_use_policy(tmp_path, monkeypatch):
    class Outbound(Selected):
        def encode_request(self, value):
            assert isinstance(value, ConfigRequest)
            return Ok(frame(wire.LOG, value.meta.command_seq, b'request', version=2, boot=99))
        def encode_event(self, value):
            assert isinstance(value, CommandResult)
            return Ok(frame(wire.LOG, value.meta.command_seq, b'completion', version=2, boot=99))
    async def run():
        install(monkeypatch, Outbound)
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        reader, writer = asyncio.StreamReader(), Writer()
        task, s = await selected_connection(server, reader, writer)
        send = server.control.feature_sender(ID)
        assert await send(ConfigRequest(META, 'abort', 1)) == Ok(None)
        assert await send(CommandResult(RequestMeta(ID, 5), 0), completion=True) == Ok(None)
        assert [f.payload for f in writer.frames[1:]] == [b'request', b'completion']
        assert [f.version for f in writer.frames[1:]] == [2, 2]
        reader.feed_eof()
        await task
        await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('bad', ['truncated', 'oversize', 'version', 'kind', 'identity'])
def test_real_reader_rejects_malformed_without_owner_calls(tmp_path, monkeypatch, bad):
    policies = install(monkeypatch, Deferred)
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        reader, writer = asyncio.StreamReader(), Writer()
        raw = hello().encode()
        if bad == 'truncated':
            raw = raw[:-1]
        else:
            header = list(HEADER.unpack(raw[:26]))
            header[{'oversize': 3, 'version': 1, 'kind': 2, 'identity': 4}[bad]] = {
                'oversize': 4097, 'version': 2, 'kind': 9, 'identity': 0}[bad]
            raw = HEADER.pack(*header)
        reader.feed_data(raw)
        reader.feed_eof()
        await server._accept(reader, writer)
        assert not server.sessions and writer.closed and not writer.frames
        assert not policies[0].contexts and policies[0].closed == 1
        await server.close()
    asyncio.run(run())


def test_fragmented_coalesced_frames_and_tick_keep_partial_bytes(tmp_path, monkeypatch):
    class Deadline(Deferred):
        def __init__(self, credentials):
            super().__init__(credentials)
            self.ticks = 0
        def tick(self, context):
            self.ticks += 1
            assert context.connect_timeout_ms == 5000
            return Disposition('negotiating')
    async def run():
        policies = install(monkeypatch, Deadline)
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        reader, writer = asyncio.StreamReader(), Writer()
        task = asyncio.create_task(server._accept(reader, writer))
        raw = hello().encode()
        reader.feed_data(raw[:3])
        await asyncio.sleep(0)
        reader.feed_data(raw[3:27])
        await asyncio.sleep(0)
        reader.feed_data(raw[27:])
        await until(lambda: len(writer.frames) == 1)
        payload = ack(2, 1).encode()
        reader.feed_data(payload[:28])  # header and only part of the ACK body
        await until(lambda: policies[0].ticks >= 2)  # pending read ticks after one second
        reader.feed_data(payload[28:] + frame(wire.LOG, 3).encode())
        s = server.sessions[wire.robot_key(1)]
        await until(lambda: s.ready)
        assert s.packets == 2 and s.sequence_gaps == 0
        reader.feed_eof()
        await task
        await server.close()
    asyncio.run(run())


def test_negotiation_deadline_closes_while_read_pending(tmp_path, monkeypatch):
    class Deadline(Deferred):
        def begin(self, context):
            self.deadline = context.now_us + 500_000
            return super().begin(context)
        def tick(self, context):
            if context.now_us >= self.deadline:
                return Disposition('closed', (Action('stop'), Action('close')), False)
            return Disposition('negotiating')
    async def run():
        policies = install(monkeypatch, Deadline)
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        reader, writer = asyncio.StreamReader(), Writer()
        reader.feed_data(hello().encode())
        await asyncio.wait_for(server._accept(reader, writer), 2)
        assert writer.closed and policies[0].closed == 1
        assert not server.sessions[wire.robot_key(1)].ready
        await server.close()
    asyncio.run(run())


def test_disconnect_and_policy_cleanup_failure_still_closes(tmp_path, monkeypatch):
    class Cleanup(Deferred):
        def close(self):
            self.closed += 1
            raise RuntimeError(DEMO_TOKEN)
    async def run():
        policies = install(monkeypatch, Cleanup)
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        async def disconnect(s):
            s.connected = False
            raise RuntimeError(DEMO_TOKEN)
        server.transport.hooks.disconnect = disconnect
        reader, writer = asyncio.StreamReader(), Writer()
        reader.feed_data(hello().encode())
        reader.feed_eof()
        await server._accept(reader, writer)
        assert writer.closed and writer.trace[-1] == 'wait closed'
        assert policies[0].closed == 1 and not server.transport.handlers and not server.transport._policies
        assert not any(DEMO_TOKEN in event for event in server.events)
        await server.close()
    asyncio.run(run())


def test_full_stopped_upgrade_uses_policy_sequences_and_keeps_motion_gated(tmp_path, monkeypatch):
    class Handshake(Selected):
        # This older adapter pins legacy resume semantics. Real negotiated
        # completion/disarmed release is exercised by the contracts caller tests.
        def active_identity(self):
            return None

        last_tx = 0
        def encode(self, outgoing):
            self.last_tx = outgoing.seq
            if self.version == 2 and outgoing.version == 1:
                if outgoing.kind != wire.COMMAND or outgoing.payload[0] != wire.STOP:
                    return Error(Code.UNSUPPORTED)
                outgoing = replace(outgoing, version=2, boot_id=99,
                                   payload=bytes([wire.STOP]) + bytes(92))
            return protocol.SessionPolicy.encode(self, outgoing)
        def received(self, context, incoming):
            if incoming.kind == wire.ACK:
                seq, result = wire.ACK_DATA.unpack(incoming.payload)
                assert result == 0
                if seq == 1:
                    return Disposition('negotiating', (Action('stop'),))
                if seq == 2:
                    assert context.stopped
                    offer = frame(wire.COMMAND, self.last_tx + 1,
                                  bytes([6]) + bytes(32) + Offer(2, 2, 0).encode())
                    return Disposition('negotiating', (Action('send', offer),))
                if seq == 3:
                    self.awaiting_v2 = True
                    return Disposition('negotiating', dispatch_legacy=False)
                if seq == 4:
                    return Disposition('active', (Action('resume_start'), Action('resume_start')), False)
            if incoming.kind == 8:
                return Disposition('negotiating', (Action('set_version', incoming),
                    Action('send', replace(incoming, seq=self.last_tx + 1))), False)
            return Disposition('negotiating')
    async def run():
        policies = install(monkeypatch, Handshake)
        profile = Profile(calibrated=True, speed_control=False)
        server = FleetServer(DEMO_TOKEN, {wire.robot_key(1): profile}, tmp_path)
        reader, writer = asyncio.StreamReader(), Writer()
        task = asyncio.create_task(server._accept(reader, writer))
        reader.feed_data(hello().encode())
        await until(lambda: len(writer.frames) == 1)
        s = server.sessions[wire.robot_key(1)]
        reader.feed_data(ack(2, 1).encode())
        await until(lambda: len(writer.frames) == 2)
        assert not s.ready and s.controller is None
        state = wire.STATE_DATA.pack(0, 0, 0, 0, -50, 0, 100000, 0)
        reader.feed_data(frame(wire.STATE, 3, state).encode() + ack(4, 2).encode())
        await until(lambda: len(writer.frames) == 3)
        assert not s.ready and s.controller is None
        with pytest.raises(ValueError, match='waiting for fresh telemetry'):
            server._can_move(s)
        assert writer.frames[2].payload[0] == 6 and writer.frames[2].payload[1:33] == TOKEN
        reader.feed_data(ack(5, 3).encode())
        reader.feed_data(frame(8, 6, Offer(2, 2, 0).encode(), version=2, boot=99).encode())
        await until(lambda: len(writer.frames) == 4)
        assert writer.frames[3].version == 2 and writer.frames[3].seq == 4
        reader.feed_data(replace(ack(7, 4), version=2, boot_id=99).encode())
        await until(lambda: s.ready)
        assert s.controller is not None and s._protocol_acks == []
        assert [f.seq for f in writer.frames] == [1, 2, 3, 4]
        assert sum(f.version == 1 and f.kind == wire.COMMAND and f.payload[0] == wire.WELCOME
                   for f in writer.frames) == 1
        reader.feed_eof()
        await task
        assert writer.frames[-1].version == 2 and writer.frames[-1].payload[0] == wire.STOP
        assert writer.frames[-1].payload[1:33] == TOKEN
        await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('value', [None, object(), Ok(None)])
def test_invalid_estimator_output_closes_before_later_resume(tmp_path, monkeypatch, value):
    class Invalid(Selected):
        def received(self, context, incoming):
            if incoming.kind == wire.LOG:
                return Disposition('active', (Action('deliver', event=sample()), Action('resume_start')), False)
            return super().received(context, incoming)
    async def run():
        install(monkeypatch, Invalid)
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        reader, writer = asyncio.StreamReader(), Writer()
        task, s = await selected_connection(server, reader, writer)
        s.estimation.receive_feature = lambda _: value
        reader.feed_data(frame(wire.LOG, 4, version=2, boot=99).encode())
        await task
        assert not s.ready and s.controller is None and writer.closed
        await server.close()
    asyncio.run(run())


def test_tof_without_estimate_and_inert_default_owners(tmp_path, monkeypatch):
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        s = Session(1, 10, Writer(), Profile(), 3, 'fake', 'local', 1, 100)
        assert s.estimation.receive_feature(sample()) == Error(Code.UNSUPPORTED)
        assert s.estimation.snapshot_estimate() is None
        assert s.mapping.receive_feature(sample(), None) == Error(Code.NOT_READY)
        assert await server.control.receive_feature(CommandResult(META, 0)) == Error(Code.UNSUPPORTED)
        assert await server.control.dispatch_feature(ConfigRequest(META, 'abort', 1)) == Error(Code.UNSUPPORTED)
        calls = []
        def mapping(value, pose):
            calls.append((value, pose))
            return Ok(None)
        s.mapping.receive_feature = mapping
        tof = sample('tof', 1)
        assert await server._receive_feature(s, tof) == Error(Code.STALE)
        assert not calls
        policy = protocol.create_policy(server.transport._credentials())
        assert policy.dispatch(ConfigRequest(META, 'abort', 1)) == Error(Code.UNSUPPORTED)
        assert policy.encode_request(ConfigRequest(META, 'abort', 1)) == Error(Code.UNSUPPORTED)
        assert policy.encode_event(CommandResult(META, 0)) == Error(Code.UNSUPPORTED)
        assert policy.encode_measurement(wire.STATE, bytes(20), None) == Error(Code.UNSUPPORTED)
        install(monkeypatch, Selected)
        reader, writer = asyncio.StreamReader(), Writer()
        task, current = await selected_connection(server, reader, writer)
        current.mapping.receive_feature = mapping
        try:
            assert current.estimation.snapshot_estimate() is None
            assert await server._receive_feature(current, tof) == Ok(None)
            assert calls == [(tof, None)]
        finally:
            reader.feed_eof()
            await task
            await server.close()
    asyncio.run(run())
