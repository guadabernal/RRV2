import asyncio
from collections import deque
from dataclasses import asdict, replace
import hashlib
import json
from pathlib import Path
import time

import pytest

from test_host_lifecycle_native import native, until, configuration, client_for, TOKEN, POLICY
from native_peer_driver import floor_ranges
from rrv2.config.schema import canonical_bytes
from rrv2.protocol.negotiation import PolicyOptions
from rrv2.protocol.replay import ReplayObservation, ReplayGap
from rrv2.protocol.types import Ok, Error, Code
from rrv2.runtime.server import FleetServer
from rrv2.simulation.native import NativePeer
from rrv2.mapping.values import Observation
from rrv2.storage.store import HistoryReader
from rrv2.storage.replay import ReplayJob


@pytest.mark.parametrize('exhausted', [False, True], ids=['retained', 'exhausted'])
def test_real_native_outage_to_durable_historical_map(native, tmp_path, monkeypatch, exhausted):
    monkeypatch.setenv('RRV2_CLIENT_API', '1')
    monkeypatch.setenv('RRV2_CLIENT_TOKEN', TOKEN)
    monkeypatch.setenv('RRV2_CLIENT_PORT', '0')
    mapping_results = deque(maxlen=64)
    startup = []
    startup_tail = deque(maxlen=32)
    trace_phase = ['startup']
    pipe_arrived = [False]
    initial_read_cancelled = [False]
    actual_create = asyncio.create_subprocess_exec
    actual_pipe = asyncio.subprocess.SubprocessStreamProtocol.pipe_data_received
    def trace(event, **value):
        if trace_phase[0] == 'running':
            return
        row = dict(event=event, ns=time.monotonic_ns(), phase=trace_phase[0], **value)
        if len(startup) < 32:
            startup.append(row)
        else:
            startup_tail.append(row)
    def observed_pipe(protocol, fd, data):
        pipe_arrived[0] = True
        trace('pipe_arrival', fd=fd, bytes=len(data))
        return actual_pipe(protocol, fd, data)
    async def observed_create(*args, **kwargs):
        trace('subprocess_begin')
        process = await actual_create(*args, **kwargs)
        trace('subprocess_return', pid=process.pid)
        read = process.stdout.readexactly
        async def observed_read(size):
            trace('read_begin', bytes=size)
            try:
                result = await read(size)
                trace('read_return', bytes=size)
                return result
            except BaseException as error:
                if trace_phase[0] == 'startup' and isinstance(error, asyncio.CancelledError):
                    initial_read_cancelled[0] = True
                trace('read_error', type=type(error).__name__)
                raise
        process.stdout.readexactly = observed_read
        return process
    monkeypatch.setattr(asyncio, 'create_subprocess_exec', observed_create)
    monkeypatch.setattr(asyncio.subprocess.SubprocessStreamProtocol, 'pipe_data_received', observed_pipe)
    from rrv2.mapping.runtime import RuntimeMapping
    from rrv2.mapping.worker import decode_result
    mapped = RuntimeMapping._mapping_result
    def observed_result(mapping, raw):
        value = decode_result(raw)
        mapping_results.append((value.get('status'), value.get('fence'), mapping._fence, mapping._current(), value.get('watermark')))
        return mapped(mapping, raw)
    monkeypatch.setattr(RuntimeMapping, '_mapping_result', observed_result)
    async def run():
        server = FleetServer('0'*32, capture_dir=tmp_path, timing_policy=POLICY,
            protocol_options=PolicyOptions('require_v2', 15 | (1 << 5) | (1 << 10) | (1 << 11)))
        child = NativePeer(native[0], deadline=time.monotonic()+40)
        shutdown = child._shutdown
        async def diagnosed_shutdown():
            if (trace_phase[0] == 'startup' and initial_read_cancelled[0] and not pipe_arrived[0]
                    and child._child is not None and child._child.returncode is None):
                sampler = None
                end = min(time.monotonic()+1.5, child.deadline-2)
                trace('stack_capture_begin', pid=child._child.pid)
                try:
                    with (tmp_path/'startup-stack.log').open('wb') as log:
                        sampler = await actual_create('/usr/bin/sample', str(child._child.pid), '1', '1',
                            '-file', str(tmp_path/'startup-stack.txt'), stdout=log, stderr=log)
                        await asyncio.wait_for(sampler.wait(), max(.001, end-time.monotonic()-.2))
                except (OSError, TimeoutError) as error:
                    trace('stack_capture_error', type=type(error).__name__)
                finally:
                    if sampler is not None:
                        if sampler.returncode is None:
                            sampler.kill()
                        await asyncio.wait_for(sampler.wait(), max(.001, end-time.monotonic()))
                    trace('stack_capture_end', returncode=None if sampler is None else sampler.returncode)
            await shutdown()
        child._shutdown = diagnosed_shutdown
        replay = deque(maxlen=4096)
        live_states = {}
        receive = server._receive_feature
        async def observed(session, value):
            from rrv2.protocol.features import Sample
            if type(value) is Sample and value.kind == 'state':
                live_states[value.stamp.acquisition_id] = value.payload
                if len(live_states) > 128:
                    del live_states[next(iter(live_states))]
            if type(value) in (ReplayObservation, ReplayGap):
                replay.append(value)
            return await receive(session, value)
        server._receive_feature = observed
        client = None
        failures = []
        error = server.transport.hooks.error
        def observed_error(session, failure):
            failures.append(dict(session=None if session is None else session.session_id,
                                 type=type(failure).__name__, message=str(failure)))
            error(session, failure)
        server.transport.hooks = replace(server.transport.hooks, error=observed_error)
        evidence = {}
        try:
            await server.start('127.0.0.1', 0)
            await child.start('127.0.0.1', server.port)
            trace('native_started')
            trace_phase[0] = 'running'
            await until(lambda: server.lifecycle.peers)
            peer = server.lifecycle.peers[1]
            await until(lambda: server.control.configurations.stopped(peer.source.identity))
            client = await client_for(server)
            for sensor in range(3):
                await child.inject_tof(sensor, floor_ranges())
            document = json.loads(configuration(native[1]))
            document['policy']['memory']['observation_buffer_bytes'] = 24576
            document['policy']['streams']['tof_hz'] = 3
            canonical = canonical_bytes(document)
            assert type(await client.configure(1, canonical, hashlib.sha256(canonical).digest())) is Ok
            await until(lambda: peer.open and peer.pose_stamps)
            await until(lambda: any(type(v) is ReplayObservation for v in replay))
            await asyncio.sleep(.1)
            assert type(await server.recorder.flush()) is Ok
            before = await child.observe()
            original = peer.pose_stamps[-1]
            await child.disconnect()
            detached = await child.observe()
            for count in (range(40, 4001, 40) if exhausted else (200, 400, 600)):
                await child.inject_encoders(count, count)
                await asyncio.sleep(.03 if exhausted else .12)
            await until(lambda: not server.transport._retiring)
            await child.reconnect('127.0.0.1', server.port)
            await until(lambda: server.lifecycle.peers.get(1) is not peer)
            current = server.lifecycle.peers[1]
            after = await child.observe()
            assert after.boot_id == before.boot_id and after.session_id != before.session_id
            assert after.native_epoch == before.native_epoch
            if exhausted:
                await until(lambda: any(type(v) is ReplayGap and v.source.kind == 2
                    and v.first_us is not None and v.last_us >= detached.native_ms*1000
                    and v.first_us <= after.native_ms*1000 for v in replay))
                assert type(await server.recorder.flush()) is Ok
                with HistoryReader(server.recorder.path) as reader:
                    target = reader.source_watermark
                await until(lambda: type(current.session.mapping.revision(historical=True)) is Ok
                    and current.session.mapping.revision(historical=True).value.source_watermark >= target)
                assert type(await server.recorder.flush()) is Ok
                with HistoryReader(server.recorder.path) as reader:
                    values = [v for _, v in reader.events()]
                gaps = [v for v in values if v['kind'] == 'retention_gap']
                states = [v['observation'] for v in values if v['kind'] == 'observation'
                    and v['observation']['kind'] == 'state' and v['observation']['acquired_us'] is not None
                    and detached.native_ms*1000 <= v['observation']['acquired_us'] <= after.native_ms*1000]
                first_loss = min(v.first_us for v in replay if type(v) is ReplayGap and v.source.kind == 2
                    and v.first_us is not None and v.last_us >= detached.native_ms*1000
                    and v.first_us <= after.native_ms*1000)
                unsupported = [v for v in states if v['acquired_us'] >= first_loss]
                assert gaps and unsupported and all(v['pose'] is None for v in unsupported)
                job = ReplayJob(server.recorder.path, 1)
                try:
                    while not job.done:
                        job.advance()
                    assert job.reconstruction.unknown
                    assert any(reason == 'native_retention' for reason, _ in job.reconstruction.maps.losses)
                finally:
                    job.close()
                assert not current.open and current.session.estimation.snapshot_estimate() is None
                evidence.update(exhausted=True, budget=24576, durable_gaps=len(gaps),
                    unprojected_offline_states=len(unsupported), first_loss_us=first_loss, target_watermark=target)
                return
            await until(lambda: {v.source.kind for v in replay if type(v) is ReplayObservation
                and detached.native_ms*1000 <= v.acquired_us <= after.native_ms*1000
                and v.delivery.session_id == after.session_id} >= {2, 3, 7})
            last_tof = max(v.acquired_us for v in replay if type(v) is ReplayObservation
                and v.source.kind==3 and detached.native_ms*1000 <= v.acquired_us <= after.native_ms*1000)
            await until(lambda: any(type(v) is ReplayObservation and v.source.kind==2
                and v.acquired_us > last_tof and v.delivery.session_id == after.session_id for v in replay))
            assert type(await server.recorder.flush()) is Ok
            with HistoryReader(server.recorder.path) as reader:
                records = [value for _, value in reader.events() if value['kind'] == 'observation']
                target_watermark = reader.source_watermark
                evidence["target_watermark"] = target_watermark
            offline = [value for value in records if value['observation']['received_ns'] is None
                       and detached.native_ms*1000 <= value['observation']['acquired_us'] <= after.native_ms*1000]
            assert {value['observation']['kind'] for value in offline} >= {'state', 'imu', 'tof'}
            assert all(len(v['observation']['payload']) == 1911 for v in offline if v['observation']['kind']=='tof')
            assert any(value['delivery']['historical'] for value in offline)
            offline_keys = {Observation.read(value['observation']).id for value in offline}
            evidence['retained_window'] = dict(budget=24576, fixed=3552,
                start_us=detached.native_ms*1000, end_us=after.native_ms*1000,
                records=len(offline), charged_record_bytes=sum((40+len(v['observation']['payload'])+7)//8*8 for v in offline),
                streams={kind: sum(v['observation']['kind'] == kind for v in offline) for kind in ('state','imu','tof')})
            assert not current.open and current.session.estimation.snapshot_estimate() is None
            await until(lambda: type(current.session.mapping.revision(historical=True)) is Ok
                        and current.session.mapping.revision(historical=True).value.source_watermark >= target_watermark)
            assert type(await server.recorder.flush()) is Ok
            with HistoryReader(server.recorder.path) as reader:
                saved = [value for _, value in reader.events() if value['kind']=='observation']
                capture, watermark = reader.db.execute('SELECT source FROM capture_identity').fetchone()[0], reader.watermark
            mapped_tof = [Observation.read(v['observation']) for v in saved
                if Observation.read(v['observation']).id in offline_keys and v['observation']['kind']=='tof'
                and v['observation']['pose'] is not None]
            assert mapped_tof and all(v.frame is not None and v.projection is not None for v in mapped_tof)
            matched = [v for v in replay if type(v) is ReplayObservation and v.source.kind==2
                       and v.acquisition_id in live_states]
            assert matched and all(v.payload == live_states[v.acquisition_id] for v in matched)
            stale = next(v for v in replay if v.delivery.session_id == before.session_id)
            assert await server._receive_feature(current.session, stale) == Error(Code.STALE)
            assert await server._receive_feature(peer.session, stale) == Error(Code.STALE)
            async def forbidden(value):
                pytest.fail('stale delivery reached owner')
            assert await server.transport._feature_call(current.session, forbidden, stale) == Error(Code.STALE)
            evidence.update(mapped_offline_tof=len(mapped_tof), coherent_state_copies=len(matched))
            mapped_state = [Observation.read(v['observation']) for v in saved if v['observation']['kind']=='state'
                and Observation.read(v['observation']).id in offline_keys and v['observation']['pose'] is not None]
            assert any(v.pose[0] > 0 for v in mapped_state)
            evidence.update(offline=len(offline), projected_states=len(mapped_state), replay_records=len(replay),
                            native=asdict(after), target_watermark=target_watermark)
        finally:
            trace_phase[0] = 'cleanup'
            trace('cleanup_begin')
            evidence['mapping_results'] = list(mapping_results)
            evidence['gap_deliveries'] = [dict(serial=v.serial, kind=v.source.kind,
                first=v.first, last=v.last, first_us=v.first_us, last_us=v.last_us,
                count=v.count, conservative=v.conservative, native_epoch=v.source.native_epoch)
                for v in tuple(replay)[-128:] if type(v) is ReplayGap][-32:]
            evidence['mappers'] = [dict(failed=w.failed, retired=w.retired, exit=w.process.exitcode,
                ready=w.ready, inventory=w.inventory) for w in server._mapper_slots.workers]
            evidence['historical_revisions'] = [(p.session.mapping.revision(historical=True).value.source_watermark if type(p.session.mapping.revision(historical=True)) is Ok else None) for p in server.lifecycle.peers.values()]
            evidence['mapping_state'] = [dict(fence=p.session.mapping._fence,
                active=p.session.mapping._history_active, dirty=p.session.mapping._history_dirty,
                losses=list(p.session.mapping._runtime_losses)) for p in server.lifecycle.peers.values()]
            if client is not None:
                await client.close()
            await child.close()
            await server.close()
            trace('cleanup_end')
            evidence['startup_timing'] = startup + list(startup_tail)
            evidence['transport_failures'] = failures
            evidence['settled'] = server.close_result.settled
            evidence['child'] = asdict(child.snapshot())
            evidence['stderr'] = child.stderr.decode(errors='replace')
            (tmp_path/'outage-evidence.json').write_text(json.dumps(evidence, default=str, indent=2))
            assert server.close_result.settled
            if evidence.get('exhausted'):
                assert child.snapshot().child_returncode == 0 and not child.stderr
                assert child.snapshot().owned_tasks == 0
        assert server.close_result.settled
        job = ReplayJob(server.recorder.path, 1)
        try:
            while not job.done:
                job.advance()
        finally:
            job.close()
        assert job.reconstruction.maps.ordinal > 0
        from rrv2.mapping.shared_values import Alignment, Source, Workspace
        from rrv2.storage.shared import read_membership
        selection = Workspace('outage', str(tmp_path/'shared'),
            (Source('retained', str(server.recorder.path), capture, watermark),),
            tuple(Alignment(1, frame, 'relative/outage', (0., 0., 0.), 'explicit-test-origin')
                  for frame in sorted({v.frame for v in mapped_tof})),
            'relative/outage', -1., -1., 64, 64, .05)
        historical = FleetServer('0'*32, capture_dir=tmp_path/'historical-service', shared_workspace=selection)
        try:
            await historical.start('127.0.0.1', 0)
            await until(lambda: historical.shared_maps.published is not None)
            revision = historical.shared_maps.published
            members = [member for page in read_membership(selection.directory, revision) for member in page]
            keys = {v.id.key for v in mapped_tof}
            evidence['offline_members'] = [(Observation.read(v['observation']).id.stream,
                Observation.read(v['observation']).id.sequence, v['observation']['pose'],
                next((m[2] for m in members if m[0] == Observation.read(v['observation']).id.key), None))
                for v in saved if Observation.read(v['observation']).id.key in keys]
            assert any(member[0] in keys and member[2]=='integrated' for member in members)
            assert any(cell != 255 for cell in revision.occupancy)
            assert revision.sources[0][2] == watermark
            ready = historical.shared_maps.readiness('000000000001')
            assert type(ready) is Ok and ready.value.historical and not ready.value.ready
            evidence.update(shared_revision=revision.number, shared_members=len(members),
                            shared_source_watermark=watermark)
        finally:
            await historical.close()
            evidence['shared_settled'] = historical.close_result.settled
            (tmp_path/'outage-evidence.json').write_text(json.dumps(evidence, default=str, indent=2))
        assert historical.close_result.settled
        assert child.snapshot().child_returncode == 0 and not child.stderr
        assert child.snapshot().owned_tasks == 0
    asyncio.run(run())
