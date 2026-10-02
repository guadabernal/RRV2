"""Public M19 reads on actual runtime/loopback transport; no endpoint or hardware."""
import asyncio
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
import sys
import time

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT/'host'), str(ROOT/'host/tests/fixtures/wire'), str(ROOT/'host/tests/control')]
import fleet_protocol as wire
from peers import Peer, until
from rrv2.api.client import RuntimePorts
from rrv2.config import Profile
from rrv2.config import runtime as config_runtime
from rrv2.protocol import config_transaction, feature_wire
from rrv2.protocol.contracts import HEADER, BOOT, decode_frame
from rrv2.protocol.features import ConfigResult, RequestMeta, SampleStamp
from rrv2.protocol.negotiation import PolicyOptions
from rrv2.protocol.types import Code, Error, Ok, Identity, LegacyIdentity, Revision
from rrv2.runtime.paths import DEMO_TOKEN
from rrv2.runtime.server import FleetServer
from rrv2.transport.diagnostics import Diagnostics, HostEpoch, Limits
from test_config_activation import candidate_for

P, V = Peer(), Peer(version=2)


def services(monkeypatch, *, fail=False):
    captured, calls = [], []
    from rrv2.navigation import service as nav
    from rrv2.camera import service as camera
    from rrv2.api import service as api
    for index, owner in enumerate((nav, camera, api)):
        def factory(ports, index=index):
            captured.append(ports)
            class Service:
                async def start(self):
                    calls.append(('start', index))
                    if fail and index == 1:
                        raise RuntimeError('synthetic partial startup')
                async def close(self): calls.append(('close', index))
            return Service()
        monkeypatch.setattr(owner, 'create_runtime_service', factory)
    return captured, calls


async def packet(reader):
    async with asyncio.timeout(2):
        prefix = await reader.readexactly(HEADER.size)
        _, version, _, size, *_ = HEADER.unpack(prefix)
        assert size <= 4096
        raw = prefix + await reader.readexactly(size + (BOOT.size if version == 2 else 0))
        return decode_frame(raw, allow_v2=True)


async def connect(server, *, upgrade=True):
    reader, writer = await asyncio.open_connection('127.0.0.1', server.transport.listener.sockets[0].getsockname()[1])
    writer.write(P.hello(DEMO_TOKEN.encode(), upgrade=upgrade).encode())
    await writer.drain()
    assert (await packet(reader)).payload[0] == wire.WELCOME
    return reader, writer


async def upgrade(server, reader, writer, features=3):
    writer.write(P.ack(2, 1).encode()); await writer.drain()
    assert (await packet(reader)).payload[0] == wire.STOP
    writer.write(P.frame(2, 3, bytes(20)).encode()+P.ack(4, 2).encode()); await writer.drain()
    assert (await packet(reader)).payload[0] == 6
    writer.write(P.ack(5, 3).encode()+V.offer(6, features).encode()); await writer.drain()
    assert (await packet(reader)).version == 2
    # Receipt, not offer/confirm transmission, makes identity available.
    assert server._client_read_ports().list_robots().value[0].identity is None
    writer.write(V.ack(7, 4).encode()); await writer.drain()
    await until(lambda: server.transport.negotiated_identity(server.sessions[wire.robot_key(1)]) == V.identity)


def test_old_ports_are_positional_and_absent():
    assert RuntimePorts(None, None, None, None).reads is None
    assert RuntimePorts(None, None, None, None, 'map').reads is None


def test_actual_bound_loopback_transition_replacement_history_and_closure(tmp_path, monkeypatch):
    captured, calls = services(monkeypatch)
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path, protocol_options=PolicyOptions('prefer_v2', 3),
                             profiles={wire.robot_key(1): Profile(name='https://u:p@example/'+DEMO_TOKEN)})
        await server.start('127.0.0.1', 0)
        reads = captured[-1].reads
        assert all(port.reads == reads for port in captured)
        assert reads.list_robots() == Ok(())
        reader, writer = await connect(server)
        try:
            initial = reads.list_robots().value[0]
            assert initial.identity == P.identity and initial.generation > 0
            assert initial.connected and not initial.ready and initial.revision is None
            assert DEMO_TOKEN not in initial.name and 'u:p@' not in initial.name
            assert len(initial.name.encode()) <= 128
            with pytest.raises(FrozenInstanceError): initial.connected = False
            legacy_epochs = reads.diagnostic_epochs().value
            assert len(legacy_epochs) == 1 and legacy_epochs[0].identity == P.identity
            await upgrade(server, reader, writer)
            confirmed = reads.list_robots().value[0]
            assert confirmed.identity == V.identity and not confirmed.ready and confirmed.revision is None
            assert initial.identity == P.identity  # detached original result
            old_epochs = reads.diagnostic_epochs().value
            assert [e.identity for e in old_epochs] == [P.identity, V.identity]
            old_health = reads.diagnostic_snapshot(old_epochs[-1]).value
            assert old_health.connected
            writer.close(); await writer.wait_closed()
            await until(lambda: not reads.list_robots().value[0].connected)
            # Same robot/session/boot IDs; public generation must distinguish successor.
            reader2, writer2 = await connect(server)
            try:
                successor = reads.list_robots().value[0]
                assert successor.identity == P.identity and successor.generation > confirmed.generation
                assert successor.revision is None and not successor.ready
                assert not reads.diagnostic_snapshot(old_epochs[-1]).value.connected
                assert old_health.connected and old_health.epoch == old_epochs[-1]
                assert reads.diagnostic_replay(old_epochs[-1], 0, 128).value[0][-1].epoch == old_epochs[-1]
                writer2.close(); await writer2.wait_closed()
                await until(lambda: not reads.list_robots().value[0].connected)
                offline = reads.list_robots().value[0]
                assert offline.identity is None and offline.revision is None and not offline.ready
            finally:
                writer2.close(); await writer2.wait_closed()
        finally:
            writer.close(); await writer.wait_closed(); await server.close()
        for result in (reads.list_robots(), reads.diagnostic_epochs(), reads.diagnostic_usage(),
                       reads.diagnostic_snapshot(old_epochs[-1]), reads.diagnostic_replay(old_epochs[-1], 0, 1)):
            assert result == Error(Code.CLOSED)
        assert calls[-3:] == [('close', 2), ('close', 1), ('close', 0)]
    asyncio.run(run())


def test_partial_startup_closes_captured_read_ports(tmp_path, monkeypatch):
    captured, calls = services(monkeypatch, fail=True)
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        with pytest.raises(RuntimeError, match='synthetic partial'):
            await server.start('127.0.0.1', 0)
        assert calls == [('start', 0), ('start', 1), ('close', 1), ('close', 0)]
        assert all(p.reads.list_robots() == Error(Code.CLOSED) for p in captured)
        assert captured[0].reads.diagnostic_epochs() == Error(Code.CLOSED)
    asyncio.run(run())


@pytest.mark.parametrize('failure', [None, 'rejected', 'preflight'])
def test_committed_revision_requires_actual_transaction_publication(tmp_path, monkeypatch, failure):
    captured, _ = services(monkeypatch)
    candidate = candidate_for()
    monkeypatch.setattr(config_runtime, 'snapshot_for', lambda _: candidate)
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path, protocol_options=PolicyOptions('prefer_v2', 3))
        await server.start('127.0.0.1', 0)
        reads = captured[-1].reads
        reader, writer = await connect(server)
        try:
            await upgrade(server, reader, writer)
            session = server.sessions[wire.robot_key(1)]
            assert reads.list_robots().value[0].configuration == 'validated'
            assert reads.list_robots().value[0].revision is None
            revision = replace(candidate.revision, config_epoch=7)
            # Even a labelled active/staged value alone is not committed owner proof.
            for readiness in ('staged', 'active'):
                session.bind_config(replace(candidate, revision=revision, readiness=readiness))
                assert reads.list_robots().value[0].revision is None
            session.bind_config(candidate)
            seq, acquisition = 7, 0
            async def state(rev):
                nonlocal seq, acquisition
                seq += 1; acquisition += 1
                payload = feature_wire.encode_measurement(2, bytes(20), SampleStamp(acquisition, acquisition*1000, rev))
                writer.write(V.frame(2, seq, payload).encode()); await writer.drain()
                await until(lambda: server.control.configurations.raw_state(V.identity) is not None
                            and server.control.configurations.raw_state(V.identity).acquisition_id == acquisition)
            await state(Revision(0, 0, bytes(32)))
            assert await server.control.configure(session.key, session.session_id, 1) == Ok(None)
            for _ in range(3): assert (await packet(reader)).kind == 9
            assert reads.list_robots().value[0].revision is None
            if failure == 'preflight':
                def bad(_): raise ValueError('synthetic preparation failure')
                monkeypatch.setattr(session.mapping, 'prepare_config', bad)
            seq += 1
            result = ConfigResult(RequestMeta(V.identity, seq), 1, 4 if failure == 'rejected' else 0,
                                  Revision(0, 0, bytes(32)) if failure == 'rejected' else revision,
                                  candidate.revision.active_hash)
            writer.write(V.frame(9, seq, config_transaction.encode_result(result)).encode()); await writer.drain()
            await state(revision)
            await asyncio.sleep(.01)
            summary = reads.list_robots().value[0]
            if failure:
                assert summary.revision is None and session.config_snapshot is candidate
            else:
                assert summary.revision == revision and summary.configuration == 'active'
                assert not summary.ready  # publication is not arming
                server.control.configurations.invalidate(V.identity)
                assert reads.list_robots().value[0].revision is None
                assert summary.revision == revision
        finally:
            writer.close(); await writer.wait_closed(); await server.close()
    asyncio.run(run())


def test_diagnostic_inventory_retention_budgets_and_invalid_inputs(tmp_path):
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
        d = Diagnostics(Limits(max_items=32, max_bytes=1024*1024), clock=lambda: 100)
        server.transport.diagnostics = d
        reads = server._client_read_ports()
        epochs = []
        for index in range(20):
            epoch = d.open(LegacyIdentity(1, index+1)).value
            epochs.append(epoch)
            d.disconnect(epoch)
        retained = reads.diagnostic_epochs().value
        assert type(retained) is tuple and len(retained) == 16 and retained == tuple(epochs[-16:])
        assert reads.diagnostic_snapshot(epochs[0]) == Error(Code.STALE)
        assert reads.diagnostic_usage().value.evicted_epochs == 4
        epoch = d.open(Identity(1, 99, 9)).value
        for _ in range(140): assert d.reset(epoch) == Ok(None)
        events, loss = reads.diagnostic_replay(epoch, 0, 128).value
        assert 0 < len(events) <= 128 and loss.count > 0 and loss.reason == Code.FULL
        assert all(e.epoch == epoch and len(e.metrics) <= 16 for e in events)
        for handle in (None, {}, 1, 'epoch'):
            assert reads.diagnostic_snapshot(handle) == Error(Code.INVALID)
        assert reads.diagnostic_snapshot(HostEpoch(Identity(1, 99, 9), 100)) == Error(Code.NOT_READY)
        for after, limit in ((-1, 1), (True, 1), (2**64, 1), (0, 129), (0, True), (0, -1)):
            assert reads.diagnostic_replay(epoch, after, limit) == Error(Code.INVALID)
        assert reads.diagnostic_replay(epoch, 0, 0).value[0] == ()
        with pytest.raises(FrozenInstanceError): events[0].event_id = 0
        await server.close()
        assert d.host_epochs() == Error(Code.CLOSED)
    asyncio.run(run())


@pytest.mark.parametrize('capacity', [4, 8, 16])
def test_discovery_is_bounded_by_actual_admission(tmp_path, monkeypatch, capacity):
    captured, _ = services(monkeypatch)
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path, max_robots=capacity)
        await server.start('127.0.0.1', 0)
        reads = captured[-1].reads
        writers = []
        try:
            for robot in range(1, capacity+1):
                reader, writer = await asyncio.open_connection('127.0.0.1', server.transport.listener.sockets[0].getsockname()[1])
                writers.append(writer)
                peer = Peer(robot_id=robot)
                writer.write(peer.hello(DEMO_TOKEN.encode()).encode()); await writer.drain()
                assert (await packet(reader)).payload[0] == wire.WELCOME
            summaries = reads.list_robots().value
            assert type(summaries) is tuple and len(summaries) == capacity
            assert [v.robot_id for v in summaries] == list(range(1, capacity+1))
            assert len({v.generation for v in summaries}) == capacity
            assert all(type(v.identity) is LegacyIdentity and v.revision is None for v in summaries)
            reader, writer = await asyncio.open_connection('127.0.0.1', server.transport.listener.sockets[0].getsockname()[1])
            writers.append(writer)
            writer.write(Peer(robot_id=capacity+1).hello(DEMO_TOKEN.encode()).encode()); await writer.drain()
            assert await asyncio.wait_for(reader.read(), 2) == b''
            assert reads.list_robots().value == summaries
        finally:
            for writer in writers: writer.close()
            await asyncio.gather(*(w.wait_closed() for w in writers))
            await server.close()
    asyncio.run(run())


def test_legacy_ready_and_missing_transport_proof_are_separate(tmp_path, monkeypatch):
    captured, _ = services(monkeypatch)
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path, protocol_options=PolicyOptions('prefer_v2'))
        await server.start('127.0.0.1', 0)
        reads = captured[-1].reads
        reader, writer = await connect(server, upgrade=False)
        try:
            writer.write(P.ack(2, 1).encode()); await writer.drain()
            await until(lambda: reads.list_robots().value[0].ready)
            summary = reads.list_robots().value[0]
            assert summary.identity == P.identity and summary.revision is None
            # Pure owner composition can exist without any admitted transport proof.
            from rrv2.runtime.session import Session
            from peers import Writer
            orphan = Session(2, 10, Writer(), Profile(name='é'*500), 3, 'fake', 'fake', 1, 1)
            server.registry.register(orphan)
            unknown = reads.list_robots().value[1]
            assert unknown.identity is None and unknown.generation is None and not unknown.ready
            assert not unknown.connected and len(unknown.name.encode()) <= 128
        finally:
            writer.close(); await writer.wait_closed(); await server.close()
    asyncio.run(run())
