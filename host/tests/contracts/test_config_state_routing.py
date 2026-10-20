"""Raw configuration STATE admission remains distinct from calibrated estimation."""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace, FrozenInstanceError
import pytest
from test_negotiated_runtime import (Peer, Writer, Session, Profile, FleetServer,
    DEMO_TOKEN, PolicyOptions, connect, finish_upgrade, V, until)
from rrv2.protocol.types import Identity, Revision, Ok, Error, Code, Pose2, Velocity
from rrv2.protocol.features import SampleStamp, Estimate
from rrv2.protocol import feature_wire

ZERO = Revision(0, 0, bytes(32))
ACTIVE = Revision(5, 7, bytes([9])*32)


def state_frame(revision=ACTIVE, acquisition=1, identity=V.identity):
    payload = feature_wire.encode_measurement(2, bytes(20), SampleStamp(acquisition, 123456, revision))
    return replace(V.frame(2, 7+acquisition, payload), robot_id=identity.robot_id,
                   boot_id=identity.boot_id, session_id=identity.session_id)


def state(revision=ACTIVE, identity=V.identity):
    return feature_wire.decode_event(state_frame(revision, identity=identity), identity, 1000000)


def estimate(sample):
    return Estimate(sample.stamp, 1, Pose2(0., 0., 0.), Velocity(0., 0.),
                    (1., 0., 0., 0., 1., 0., 0., 0., 1.), 'ready')


@asynccontextmanager
async def current_server(tmp_path):
    server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path, protocol_options=PolicyOptions('prefer_v2', 3))
    reader, writer, task = await connect(server)
    initial = next(iter(server.sessions.values()))
    assert server._control_handle(initial).read('protocol_identity') is None
    try:
        session = await finish_upgrade(server, reader, writer, features=3)
        assert server._control_handle(session).read('protocol_identity') == V.identity
        yield server, session, reader, writer
    finally:
        reader.feed_eof()
        await task
        await server.close()


def test_actual_wire_raw_and_active_state_reaches_control_without_estimate(tmp_path):
    async def run():
        async with current_server(tmp_path) as (server, s, reader, writer):
            observed = []
            old_state, old_time = dict(s.state), s.last_state_at
            async def receive(value):
                assert server._control_handle(s).read('protocol_identity') == value.stamp.identity
                observed.append(value)
                return Ok(None)
            server.control.receive_feature = receive
            for n, revision in enumerate((ZERO, ACTIVE), 1):
                reader.feed_data(state_frame(revision, n).encode())
                await until(lambda: len(observed) == n)
                assert observed[-1].stamp.revision == revision
                assert observed[-1].stamp.received_ns is not None
                assert observed[-1].stamp.identity == V.identity
            assert not writer.closed and not s.ready
            assert s.estimation.snapshot_estimate() is None
            assert s.state == old_state and s.last_state_at == old_time
            identity = server._control_handle(s).read('protocol_identity')
            with pytest.raises(FrozenInstanceError): identity.boot_id = 2
    asyncio.run(run())


@pytest.mark.parametrize('control_result,estimator_result,expected,route', [
    ('ok', 'unsupported', Ok(None), ['control', 'estimator']),
    ('unsupported', 'unsupported', Error(Code.UNSUPPORTED), ['control', 'estimator']),
    ('ok', 'error', Ok(None), ['control', 'estimator']),  # domain NOT_READY, receipt only
    ('unsupported', 'estimate', Ok(None), ['control', 'estimator', 'mapper']),
    ('ok', 'estimate', Ok(None), ['control', 'estimator', 'mapper']),
    ('ok', 'map_error', Ok(None), ['control', 'estimator', 'mapper']),  # no projection success
    ('error', 'estimate', Error(Code.BUSY), ['control']),
    ('none', 'estimate', Error(Code.FAILED), ['control']),
    ('truthy', 'estimate', Error(Code.FAILED), ['control']),
    ('value', 'estimate', Error(Code.FAILED), ['control']),
    ('raises', 'estimate', Error(Code.FAILED), ['control']),
])
def test_state_admission_return_semantics(tmp_path, control_result, estimator_result, expected, route):
    async def run():
        async with current_server(tmp_path) as (server, s, _, _):
            event = state(); calls = []; detached = estimate(event)
            async def receive(value):
                assert value is event; calls.append('control')
                if control_result == 'raises': raise ValueError('private callback details')
                return {'ok': Ok(None), 'unsupported': Error(Code.UNSUPPORTED), 'error': Error(Code.BUSY),
                        'none': None, 'truthy': True, 'value': Ok(1)}[control_result]
            def estimation(value):
                assert value is event; calls.append('estimator')
                return {'unsupported': Error(Code.UNSUPPORTED), 'error': Error(Code.NOT_READY),
                        'estimate': Ok(detached), 'map_error': Ok(detached)}[estimator_result]
            def mapping(value, pose):
                assert value is event and pose is detached; calls.append('mapper')
                return Error(Code.NOT_READY) if estimator_result == 'map_error' else Ok(None)
            server.control.receive_feature = receive
            s.estimation.receive_feature = estimation; s.mapping.receive_feature = mapping
            assert await server._receive_feature(s, event) == expected
            assert calls == route and not s.ready
    asyncio.run(run())


@pytest.mark.parametrize('case', ['robot', 'boot', 'session', 'replaced', 'disconnected', 'closed'])
def test_state_and_identity_reader_reject_obsolete_connection_before_dispatch(tmp_path, case):
    async def run():
        async with current_server(tmp_path) as (server, s, _, writer):
            handle = server._control_handle(s); event = state(); calls = []
            async def forbidden(_): calls.append('control'); return Ok(None)
            server.control.receive_feature = forbidden
            s.estimation.receive_feature = lambda _: calls.append('estimator')
            s.mapping.receive_feature = lambda *_: calls.append('mapper')
            if case in ('robot', 'boot', 'session'):
                identity = {'robot': Identity(2,99,10), 'boot': Identity(1,100,10), 'session': Identity(1,99,11)}[case]
                event = state(identity=identity)
            elif case == 'replaced':
                replacement = Session(1,10,Writer(),Profile(),3,'replacement','fake',1,0)
                server.registry.register(replacement)
                assert server._control_handle(replacement).read('protocol_identity') is None
                assert replacement.state == {}
            elif case == 'disconnected': s.connected = False
            else: writer.close()
            if case not in ('robot','boot','session'): assert handle.read('protocol_identity') is None
            assert await server._receive_feature(s, event) == Error(Code.STALE)
            assert calls == []
    asyncio.run(run())


@pytest.mark.parametrize('case', ['replaced', 'disconnected', 'closed'])
def test_suspended_state_owner_is_refenced_before_estimation_or_success(tmp_path, case):
    async def run():
        async with current_server(tmp_path) as (server, s, _, writer):
            handle = server._control_handle(s); event = state(); entered = asyncio.Event(); release = asyncio.Event()
            calls = []; old_state = dict(s.state)
            published = []
            server._publish_observation = lambda *args: published.append(args)
            async def receive(value):
                assert value is event and handle.read('protocol_identity') == V.identity
                entered.set(); await release.wait()
                # Owner callbacks must apply this same fence before their own mutation.
                assert handle.read('protocol_identity') is None
                return Ok(None)
            server.control.receive_feature = receive
            s.estimation.receive_feature = lambda _: calls.append('estimator')
            s.mapping.receive_feature = lambda *_: calls.append('mapper')
            task = asyncio.create_task(server._receive_feature(s, event))
            await entered.wait()
            replacement = None
            if case == 'replaced':
                replacement = Session(1,10,Writer(),Profile(),3,'replacement','fake',1,0)
                server.registry.register(replacement)
            elif case == 'disconnected': s.connected = False
            else: writer.close()
            release.set()
            assert await task == Error(Code.STALE)
            assert calls == [] and not published and s.state == old_state
            if replacement is not None:
                assert replacement.state == {} and replacement.estimation.snapshot_estimate() is None
                assert not replacement.ready
    asyncio.run(run())
