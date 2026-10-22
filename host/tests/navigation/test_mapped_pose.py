import asyncio
from dataclasses import replace
import json
import hashlib
import math
from pathlib import Path
import sys
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'runtime'))
from test_origin_publication import fixture
from test_runtime_evidence import CLOCK, evidence_document
from test_shared_maps import capture, observation, workspace
from test_navigation_supervisor import published
import fleet_protocol as wire
from rrv2.api.remote import connect
from rrv2.config.schema import canonical_bytes
from rrv2.control.state import ControlState
from rrv2.navigation.evidence import CertificateSource
from rrv2.navigation.planning_values import OriginScope
from rrv2.protocol.features import Sample
from rrv2.protocol.types import Code, Error, Ok, Pose2, Stamp, thaw_json
from rrv2.runtime.server import FleetServer
from rrv2.runtime.paths import DEMO_TOKEN

TOKEN = 'synthetic-mapped-pose-test-token-00'


async def setup(tmp_path, monkeypatch, source_values=None):
    source = capture(tmp_path/'source', [observation(1)] if source_values is None else source_values)
    server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path/'capture',
        shared_workspace=workspace(tmp_path, [source]), timing_policy=CLOCK)
    try:
        owner, peer, session, evidence = fixture()
        session.control = ControlState()
        doc = thaw_json(session.config_snapshot.resolved)
        doc['policy']['navigation'] = dict(position_error=[.001, .001, .001],
            yaw_error=[.001, .001, .001], wire_error=[.0001, .0001], braking_mps2=.5,
            response_us=10000, anchor_us=350000, deviation_m=.1, endpoint_yaw_rad=.1,
            travel_m=1, local_ms=500, isolated=True, evidence=dict(status='validated', reference='synthetic'))
        canonical = canonical_bytes(doc)
        session.config_snapshot = replace(session.config_snapshot, resolved=doc, canonical=canonical,
            revision=replace(session.config_snapshot.revision, active_hash=hashlib.sha256(canonical).digest()))
        session.estimation.bind_config(session.config_snapshot)
        session.mapping.bind_config(session.config_snapshot)
        session.mapping.configure_runtime(None, None)
        evidence = replace(evidence, revision=session.config_snapshot.revision)
        peer.evidence = evidence
        owner.origin_generation = 2**53+3
        assert type(await owner.publish(peer, evidence)) is Ok
        await server.start('127.0.0.1', 0)
        await published(server)
        server.sessions[session.key] = session
        server.lifecycle.peers[1] = peer
        monkeypatch.setattr(server.transport, 'negotiated_features', lambda s: (1<<6)|(1<<7))
        base = time.monotonic_ns()
        native = 2**53+10000
        assert peer.timing.add(base, base, native, native, 1) == Ok(None)
        sequence = [2**53+10]
        def state():
            now = time.monotonic_ns()
            tick = native + (now-base)//1000
            sequence[0] += 1
            imu_stamp = Stamp(peer.source.identity, 'imu', sequence[0], tick, 0, now, None, None, evidence.revision, 1)
            imu = Sample(imu_stamp, 0, 'imu', wire.IMU_DATA.pack(0, 0., 0., 0., 1., 0., 0., 0., 0., 0., 9.8, 0))
            session.estimation.receive_feature(imu)
            stamp = replace(imu_stamp, stream='state')
            sample = Sample(stamp, 0, 'state', wire.STATE_DATA.pack(0, 0, 0, 0, -40, 3, 10000, 0))
            result = session.estimation.receive_feature(sample)
            assert type(result) is Ok, result
            assert peer.observe_state(session.estimation.snapshot_estimate()) == Ok(None)
            return session.estimation.snapshot_estimate()
        state()
        await asyncio.sleep(.002)
        assert state().status == 'ready'
        origin = peer.origin
        scope = OriginScope(bytes.fromhex(peer.source.runtime), peer.source.generation,
            origin.host_origin_generation, origin.host_odom_epoch, origin.native.epoch, evidence.revision)
        frame = f'odom/{session.mapping._source}/{origin.host_odom_epoch}'
        value = evidence_document(evidence.revision, frame='odom/r1', digest=server.shared_maps.published.digest.hex(), utc=time.time_ns())
        value['expires_utc_ns'] = str(time.time_ns()+60_000_000_000)
        live = dict(value['maps'][0], source_frame=frame,
            source=CertificateSource('live', frame, identity=peer.source.identity, origin=scope).public(),
            pose=dict(x_m=.2, y_m=.3, yaw_rad=math.pi/2))
        value['maps'].append(live)
        path = tmp_path/'physical.json'
        path.write_text(json.dumps(value))
        target = server.navigation_evidence_status()
        assert type(target) is Ok, target
        assert type(server.reload_navigation_evidence(path, expected=target.value['target']['token'])) is Ok
        endpoint = next(s.endpoint for s in server._services._started if hasattr(s, 'endpoint'))
        client = (await connect(endpoint, TOKEN)).value
        return server, peer, state, client
    except BaseException:
        server.sessions.clear()
        if server.recorder.worker is not None:
            await server.close()
        raise


async def close(server, client):
    await client.close()
    import multiprocessing
    children = tuple(multiprocessing.active_children())
    services = tuple(server._services._started)
    server.sessions.clear()
    assert (await server.close()).settled
    assert server.recorder.worker.process.exitcode is not None
    assert server.shared_maps.inventory['children'] == 0
    pending = [str(task.get_coro()) for task in asyncio.all_tasks()
               if task is not asyncio.current_task() and not task.done()]
    print(json.dumps(dict(settlement=dict(recorder_pid=server.recorder.worker.process.pid,
        recorder_exit=server.recorder.worker.process.exitcode, shared=server.shared_maps.inventory,
        children=[dict(pid=p.pid, exit=p.exitcode) for p in children],
        searches=[s.worker.inventory for s in services if hasattr(s, 'operations') and hasattr(s, 'worker')],
        pending_tasks=pending))))
    assert all(p.exitcode is not None and not p.is_alive() for p in children)
    assert not pending


def environment(monkeypatch):
    monkeypatch.setenv('RRV2_CLIENT_API', '1')
    monkeypatch.setenv('RRV2_CLIENT_TOKEN', TOKEN)
    monkeypatch.setenv('RRV2_CLIENT_PORT', '0')


def test_public_exact_original_pose_age_and_new_state_race(tmp_path, monkeypatch):
    environment(monkeypatch)
    async def run():
        server, peer, state, client = await setup(tmp_path, monkeypatch)
        try:
            first = await client.navigation_readiness(1)
            assert type(first) is Ok and first.value['ready'], first
            pose = first.value['mapped_pose']
            assert pose['pose'] == dict(x_m=.2, y_m=.3, yaw_rad=math.pi/2)
            assert int(pose['stamp']['acquisition_id']) > 2**53
            assert int(pose['stamp']['acquired_us']) > 2**53
            assert int(pose['context']['source']['host_origin_generation']) > 2**53
            await asyncio.sleep(.003)
            second = (await client.navigation_readiness(1)).value['mapped_pose']
            assert second['identity'] == pose['identity']
            assert int(second['acquisition_age_upper_ns']) > int(pose['acquisition_age_upper_ns'])
            assert second['valid_until_ns'] == pose['valid_until_ns']
            state()
            goal = Pose2(.2, .4, math.pi/2)
            held = await client.navigate(1, 'a'*32, first.value['source'], goal, expected_context=first.value['context'])
            assert type(held) is Ok and held.value['phase'] == 'held' and held.value['code'] == 'stale'
            assert not held.value['possible_send']
            actor = next(s for s in server._services._started if hasattr(s, 'operations') and hasattr(s, 'worker'))
            assert actor.operations[bytes.fromhex('a'*32)].search is None
            assert await client.navigate(1, 'a'*32, first.value['source'], goal, expected_context=first.value['context']) == held
            current = (await client.navigation_readiness(1)).value
            assert await client.navigate(1, 'a'*32, current['source'], goal, expected_context=current['context']) == Error(Code.CONFLICT)
        finally:
            await close(server, client)
    asyncio.run(run())


def test_public_readiness_withholds_context_until_authority_available(tmp_path, monkeypatch):
    environment(monkeypatch)
    async def run():
        server, peer, state, client = await setup(tmp_path, monkeypatch)
        try:
            ready = (await client.navigation_readiness(1)).value
            assert ready['ready'] and ready['context'] is not None
            busy = [True]
            def navigation_busy(identity, control):
                assert identity == peer.source.identity and control is peer.session.control
                return busy[0]
            monkeypatch.setattr(server.control, 'navigation_busy', navigation_busy)
            blocked = (await client.navigation_readiness(1)).value
            assert blocked == dict(source=ready['source'], ready=False, reason='busy',
                                   context=None, mapped_pose=None, map=ready['map'])
            assert await client.navigate(1, 'e'*32, ready['source'], Pose2(.2, .4, math.pi/2),
                expected_context=ready['context']) == Error(Code.BUSY)
            busy[0] = False
            current = (await client.navigation_readiness(1)).value
            assert current['ready'] and current['reason'] is None
            assert current['context'] == ready['context']
            assert current['mapped_pose']['stamp'] == ready['mapped_pose']['stamp']
        finally:
            await close(server, client)
    asyncio.run(run())


def test_fresh_read_to_admission_with_ongoing_state_delivery(tmp_path, monkeypatch):
    environment(monkeypatch)
    async def run():
        server, peer, state, client = await setup(tmp_path, monkeypatch)
        async def produce():
            while True:
                await asyncio.sleep(.05)
                state()
        producer = asyncio.create_task(produce())
        try:
            await asyncio.sleep(.055)
            ready = await client.navigation_readiness(1)
            assert type(ready) is Ok and ready.value['ready'], ready
            p = ready.value['mapped_pose']['pose']
            goal = Pose2(p['x_m']+.01*math.cos(p['yaw_rad']), p['y_m']+.01*math.sin(p['yaw_rad']), p['yaw_rad'])
            result = await client.navigate(1, 'b'*32, ready.value['source'], goal, expected_context=ready.value['context'])
            assert type(result) is Ok and result.value['phase'] == 'planning', result
            actor = next(s for s in server._services._started if hasattr(s, 'operations') and hasattr(s, 'worker'))
            op = actor.operations[bytes.fromhex('b'*32)]
            assert op.search.start == Pose2(**p) and op.search.goal == goal
            assert actor.worker.inventory['children'] == 1
            async with asyncio.timeout(5):
                while op.phase == 'planning':
                    await asyncio.sleep(.01)
            assert not op.possible_send
        finally:
            producer.cancel()
            await asyncio.gather(producer, return_exceptions=True)
            await close(server, client)
    asyncio.run(run())


@pytest.mark.parametrize('replacement', ['policy', 'origin', 'map', 'expired', 'certificate', 'configuration', 'source'])
def test_public_context_replacement_is_retained_before_search(tmp_path, monkeypatch, replacement):
    environment(monkeypatch)
    async def run():
        server, peer, state, client = await setup(tmp_path, monkeypatch)
        try:
            ready = (await client.navigation_readiness(1)).value
            if replacement == 'policy':
                server.navigation_runtime.policy = replace(server.navigation_runtime.policy, digest=b'p'*32,
                    robots=tuple((k, replace(v, evidence=b'p'*32)) for k, v in server.navigation_runtime.policy.robots))
            elif replacement == 'origin':
                peer.origin = replace(peer.origin, host_origin_generation=peer.origin.host_origin_generation+1)
            elif replacement == 'source':
                peer.source = replace(peer.source, generation=peer.source.generation+1)
            elif replacement == 'configuration':
                peer.session.config_snapshot = replace(peer.session.config_snapshot,
                    revision=replace(peer.session.config_snapshot.revision, config_epoch=2))
            elif replacement == 'certificate':
                policy = server.navigation_runtime.policy
                server.navigation_runtime.policy = replace(policy, maps=tuple(
                    replace(c, position_error_m=.002) if c.source.kind == 'live' else c for c in policy.maps))
            elif replacement == 'map':
                selection = server.shared_maps.workspace
                assert server.shared_maps.select(replace(selection, alignments=(replace(selection.alignments[0], pose=(.1, 0., 0.)),))) == Ok(None)
            else:
                await asyncio.sleep(.36)
            result = await client.navigate(1, 'c'*32, ready['source'], Pose2(.2, .4, 0.), expected_context=ready['context'])
            assert type(result) is Ok and result.value['phase'] == 'held' and result.value['code'] == 'stale'
            assert not result.value['possible_send']
        finally:
            await close(server, client)
    asyncio.run(run())


@pytest.mark.parametrize('missing', ['receipt', 'timing', 'origin', 'features', 'policy', 'configuration'])
def test_public_missing_prerequisite_never_submits_motion(tmp_path, monkeypatch, missing):
    environment(monkeypatch)
    async def run():
        server, peer, state, client = await setup(tmp_path, monkeypatch)
        try:
            if missing == 'receipt':
                estimate = peer.origin.estimator.snapshot()
                peer.origin.estimator._snapshot = replace(estimate, stamp=replace(estimate.stamp, received_ns=None))
                peer.pose_stamps.append(peer.origin.estimator._snapshot.stamp)
            elif missing == 'timing':
                peer.timing.invalidate()
            elif missing == 'origin':
                peer.close_admission()
            elif missing == 'features':
                monkeypatch.setattr(server.transport, 'negotiated_features', lambda _: 0)
            elif missing == 'policy':
                server.navigation_runtime.policy = None
            else:
                peer.session.config_snapshot = replace(peer.session.config_snapshot, readiness='staged')
            result = await client.navigation_readiness(1)
            assert type(result) is Error or result.value['ready'] is False, result
            refused = await client.navigate(1, 'e'*32, {}, Pose2(0., 0., 0.))
            assert type(refused) is Ok and refused.value['phase'] == 'held'
            assert not refused.value['possible_send']
        finally:
            await close(server, client)
    asyncio.run(run())


def test_public_planning_cancel_retains_id_and_settles_search(tmp_path, monkeypatch):
    environment(monkeypatch)
    async def run():
        server, peer, state, client = await setup(tmp_path, monkeypatch)
        try:
            ready = (await client.navigation_readiness(1)).value
            goal = Pose2(.2, .4, math.pi/2)
            admitted = await client.navigate(1, 'd'*32, ready['source'], goal, expected_context=ready['context'])
            assert type(admitted) is Ok and admitted.value['phase'] == 'planning', admitted
            cancelled = await client.navigation_cancel(1, 'd'*32)
            assert type(cancelled) is Ok and cancelled.value['phase'] == 'cancelled', cancelled
            assert await client.navigate(1, 'd'*32, ready['source'], goal, expected_context=ready['context']) == cancelled
            status = await client.navigation_status(1, 'd'*32)
            assert status.value['phase'] == 'cancelled' and status.value['query_id'] != 'd'*32
            assert not status.value['possible_send']
            assert await client.navigation_cancel(1, 'f'*32) == Error(Code.STALE)
        finally:
            await close(server, client)
    asyncio.run(run())


def test_live_origin_reenrollment_refuses_replacement_and_malformed_source(tmp_path, monkeypatch):
    environment(monkeypatch)
    async def run():
        server, peer, state, client = await setup(tmp_path, monkeypatch)
        try:
            path = tmp_path/'physical.json'
            previous = server.navigation_runtime.policy
            peer.origin = replace(peer.origin, host_origin_generation=peer.origin.host_origin_generation+1)
            target = server.navigation_evidence_status().value['target']['token']
            refused = server.reenroll_navigation_unchanged(path, expected=target)
            assert refused == Error(Code.NOT_READY, 'physical_applicability_changed')
            assert server.navigation_runtime.policy is previous
            value = json.loads(path.read_text())
            value['maps'][1]['source']['identity'] = []
            path.write_text(json.dumps(value))
            assert server.reload_navigation_evidence(path, expected=target) == Error(Code.INVALID)
            assert server.navigation_runtime.policy is None
        finally:
            await close(server, client)
    asyncio.run(run())


@pytest.mark.parametrize('replacement', ['configuration', 'source'])
def test_public_replacement_while_actual_search_is_pending(tmp_path, monkeypatch, replacement):
    environment(monkeypatch)
    rays = [replace(observation(i+1, distance=1200), pose=(0., 0., 2*math.pi*i/180)) for i in range(180)]
    async def run():
        server, peer, state, client = await setup(tmp_path, monkeypatch, rays)
        try:
            ready = (await client.navigation_readiness(1)).value
            result = await client.navigate(1, '9'*32, ready['source'], Pose2(.2, .4, math.pi/2), expected_context=ready['context'])
            assert type(result) is Ok and result.value['phase'] == 'planning', result
            actor = next(s for s in server._services._started if hasattr(s, 'operations') and hasattr(s, 'worker'))
            op = actor.operations[bytes.fromhex('9'*32)]
            assert op.phase == 'planning' and actor.worker.worker.process.is_alive()
            if replacement == 'configuration':
                peer.session.config_snapshot = replace(peer.session.config_snapshot,
                    revision=replace(peer.session.config_snapshot.revision, config_epoch=2))
            else:
                peer.source = replace(peer.source, generation=peer.source.generation+1)
            async with asyncio.timeout(5):
                while op.phase == 'planning':
                    await asyncio.sleep(.005)
            status = await client.navigation_status(1, '9'*32)
            assert status.value['phase'] == 'held' and status.value['code'] == 'stale', status
            assert status.value['reason'] == 'source_replaced' and not status.value['possible_send']
            retained = await client.navigate(1, '9'*32, ready['source'], Pose2(.2, .4, math.pi/2), expected_context=ready['context'])
            assert retained.value['phase'] == 'held' and retained.value['code'] == 'stale'
            print(json.dumps(dict(replacement=replacement, result=status.value, search=actor.worker.inventory)))
        finally:
            await close(server, client)
    asyncio.run(run())
