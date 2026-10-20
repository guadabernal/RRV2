"""Real native software evidence; all sensor and calibration inputs are synthetic."""
import asyncio
from collections import deque
from dataclasses import asdict
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import signal
import sys
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_peer_support import build_native_peer
from native_peer_driver import floor_ranges
from rrv2.api.remote import connect
from rrv2.config.schema import canonical_bytes
from rrv2.protocol.features import ConfigRequest
from rrv2.protocol.lifecycle import LifecycleEvent, LifecycleRequest
from rrv2.protocol.negotiation import PolicyOptions
from rrv2.protocol.types import Code, Error, Ok
from rrv2.runtime.server import FleetServer
from rrv2.runtime.timing import TimingPolicy
from rrv2.simulation.native import NativePeer
from rrv2.simulation.proxy import FaultProxy
from rrv2.simulation.faults import Faults

TOKEN = 'synthetic-host-lifecycle-client-0000'
POLICY = TimingPolicy('synthetic-steady-clock-1000ns/us-plusminus-1ns',
                      Fraction(999), Fraction(1001), 5_000_000_000, 1, 0, 1_000_000)


@pytest.fixture(scope='module', params=['bno085', 'wt901'])
def native(request, tmp_path_factory):
    return build_native_peer(request.param, tmp_path_factory.mktemp('native-host') / request.param)


async def until(predicate, timeout=4):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(.005)
    return predicate()


def configuration(path):
    document = json.loads(path.read_bytes())
    def synthetic_evidence(value):
        if isinstance(value, dict):
            if 'status' in value and 'reference' in value:
                value.update(status='validated', reference='synthetic-native-software-test')
            for child in value.values():
                synthetic_evidence(child)
        elif isinstance(value, list):
            for child in value:
                synthetic_evidence(child)
    synthetic_evidence(document)
    return canonical_bytes(document)


def server_at(directory, policy):
    server = FleetServer('0'*32, capture_dir=directory, timing_policy=policy,
                         protocol_options=PolicyOptions('require_v2', 15 | (1 << 11)))
    sent = deque(maxlen=256)
    submit = server.transport.submit_feature
    async def observe(session, value, **kwargs):
        sent.append(value)
        return await submit(session, value, **kwargs)
    server.transport.submit_feature = observe
    return server, sent


async def client_for(server):
    endpoint = next(s.endpoint for s in server._services._started if hasattr(s, 'endpoint'))
    result = await connect(endpoint, TOKEN)
    assert type(result) is Ok
    return result.value


async def completed(client, operation, timeout=4):
    async with asyncio.timeout(timeout):
        while True:
            result = await client.reset_status(1, operation)
            assert type(result) is Ok
            if result.value['status'] in ('complete', 'failed'):
                return result.value
            await asyncio.sleep(.04)


@pytest.mark.parametrize('failure', [False, True], ids=['lost-completion', 'failed-pending-reset'])
def test_first_configuration_public_reset_and_same_native_restart(native, tmp_path, monkeypatch, failure):
    monkeypatch.setenv('RRV2_CLIENT_API', '1')
    monkeypatch.setenv('RRV2_CLIENT_TOKEN', TOKEN)
    monkeypatch.setenv('RRV2_CLIENT_PORT', '0')
    async def run():
        deadline = time.monotonic()+35
        policy = None if failure else POLICY
        server, sent = server_at(tmp_path, policy)
        proxy = FaultProxy(up=Faults(delay_ns=12_000_000), down=Faults(delay_ns=3_000_000), max_connections=1)
        child = NativePeer(native[0], deadline=deadline)
        client = None
        evidence = {'simulation_policy': None if policy is None else policy.evidence}
        try:
            await server.start('127.0.0.1', 0)
            await proxy.start('127.0.0.1', server.port)
            await child.start('127.0.0.1', proxy.port)
            await until(lambda: server.lifecycle.peers)
            peer = server.lifecycle.peers[1]
            await until(lambda: server.control.configurations.stopped(peer.source.identity))
            raw = server.control.configurations.raw_state(peer.source.identity)
            assert raw.revision.config_epoch == 0 and raw.revision.active_hash == bytes(32)
            assert peer.origin is None and not peer.open
            assert peer.session.estimation.snapshot_estimate() is None
            assert child.snapshot().native_epoch == 0
            client = await client_for(server)
            assert not (await client.list_robots()).value[0]['ready']
            for sensor in range(3):
                await child.inject_tof(sensor, floor_ranges())
            canonical = configuration(native[1])
            configured = await client.configure(1, canonical, hashlib.sha256(canonical).digest())
            assert type(configured) is Ok
            await until(lambda: peer.open and peer.pose_stamps)
            revision = peer.origin.native.revision
            assert revision.config_epoch == 1 and peer.origin.native.epoch == 1
            retained = peer.pose_stamps[-1]
            assert retained.acquisition_id > raw.acquisition_id and retained.acquired_us >= raw.acquired_us
            if policy is None:
                assert peer.origin.planner._acquisition_age(retained, time.monotonic_ns()) == Error(Code.NOT_READY)
            else:
                await until(lambda: peer.timing.anchors)
                retained = peer.pose_stamps[-1]
                now = time.monotonic_ns()
                age = peer.origin.planner._acquisition_age(retained, now)
                interval = peer.timing.interval(retained.acquired_us, now, receipt_ns=retained.received_ns)
                assert type(interval) is Ok
                clock = child.snapshot()
                elapsed_us = retained.acquired_us-clock.clock_base_us
                assert elapsed_us >= 0
                origin_bounds = (clock.host_launch_started_ns+elapsed_us*999,
                                 clock.host_first_reply_ns+elapsed_us*1001+1001)
                assert interval.value[0] <= origin_bounds[1] and interval.value[1] >= origin_bounds[0]
                await until(lambda: peer.pose_stamps[-1] is not retained)
                later_now = time.monotonic_ns()
                later = peer.origin.planner._acquisition_age(retained, later_now)
                assert type(age) is Ok and type(later) is Ok
                assert age.value >= now-retained.received_ns
                assert later.value >= later_now-retained.received_ns
                assert not peer.origin.planner.readiness(1).ready
                evidence['retained_state_age_ns'] = [age.value, later.value]
                evidence['independent_clock_origin_bounds_ns'] = origin_bounds
                evidence['time_exchange_interval_ns'] = interval.value
                await until(lambda: peer.session.mapping._worker is not None
                            and peer.session.mapping._worker.ready)
                old_worker = peer.session.mapping._worker
                os.kill(old_worker.process.pid, signal.SIGSTOP)
            result = await client.reset(1)
            assert type(result) is Ok and result.value['status'] == 'pending'
            if policy is not None:
                await until(lambda: old_worker.retired)
                assert old_worker.process.exitcode is None
                assert not (await client.list_robots()).value[0]['ready']
            done = await completed(client, result.value['operation_id'])
            assert done['status'] == 'complete' and done['native_epoch'] == 2
            if policy is not None:
                assert old_worker.process.exitcode in (-signal.SIGTERM, -signal.SIGKILL)
                evidence['retired_mapper_exit'] = old_worker.process.exitcode
            assert type(peer.acquisition_age_ns(retained, time.monotonic_ns())) is Error
            await until(lambda: peer.open and peer.pose_stamps)
            before = child.snapshot()
            if failure:
                await child.hold_tof(True)
                await asyncio.sleep(.12)
            else:
                receive = peer.receive
                def lose_result(event):
                    if type(event) is LifecycleEvent and event.kind == 'reset':
                        return Ok(None)
                    return receive(event)
                peer.receive = lose_result
            result = await client.reset(1)
            assert type(result) is Ok
            operation = result.value['operation_id']
            await until(lambda: child.snapshot().native_epoch == before.native_epoch+1)
            await until(lambda: peer.evidence is not None and peer.evidence.epoch == before.native_epoch+1)
            if not failure:
                await until(lambda: peer.evidence.completed_us)
            evidence['interrupted'] = asdict(peer.evidence)
            old_source = peer.source
            await child.set_output_limit(1)
            await asyncio.sleep(.02)
            await child.disconnect()
            await client.close(); client = None
            await proxy.close()
            await server.close()
            assert server.close_result.settled
            assert not peer.current() and type(peer.timing.acquisition_age_ns(retained, time.monotonic_ns())) is Error
            await child.hold_tof(False)
            await child.set_output_limit(8192)
            server, sent = server_at(tmp_path, policy)
            await server.start('127.0.0.1', 0)
            await child.reconnect('127.0.0.1', server.port)
            await until(lambda: server.lifecycle.peers)
            client = await client_for(server)
            done = await completed(client, operation)
            current = server.lifecycle.peers[1]
            assert current.source != old_source
            assert done['status'] == ('failed' if failure else 'complete')
            assert done['operation_id'] == operation
            assert len(sent) < sent.maxlen
            assert not any(type(request) is ConfigRequest or type(request) is LifecycleRequest
                           and request.action == 'reset' for request in sent)
            after = await child.observe()
            assert after.child_pid == before.child_pid and after.boot_id == before.boot_id
            assert after.session_id != before.session_id and after.native_epoch == before.native_epoch+1
            assert after.clock_base_us == before.clock_base_us
            assert after.clock_origin_steady_ns == before.clock_origin_steady_ns
            assert after.left_percent == after.right_percent == 0
            if failure:
                assert done['reason'] == 'failed' and done['native_epoch'] is None
                assert not current.open and current.origin is None
            else:
                configuration_peer = server.control.configurations._peers[1]
                assert configuration_peer.transaction is None and configuration_peer.recovered is not None
                assert configuration_peer.recovered.revision == revision
                assert current.open and current.origin.native.epoch == before.native_epoch+1
                assert server.control.authority._peers[1].grant is None
            evidence.update(result=done, native=asdict(after))
        finally:
            if client is not None:
                await client.close()
            await child.close(); await proxy.close(); await server.close()
            assert child.snapshot().child_returncode == 0 and not child.stderr
            assert child.snapshot().owned_tasks == 0 and child.snapshot().queued_bytes == 0
            assert proxy.connections == proxy.queued_bytes == 0 and server.close_result.settled
            assert time.monotonic() < deadline
            evidence['settled'] = asdict(child.snapshot())
            (tmp_path/'receipt.json').write_text(json.dumps(evidence, default=str, indent=2))
    asyncio.run(run())
