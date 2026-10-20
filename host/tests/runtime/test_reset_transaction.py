"""Transaction fault tests. Native end-to-end evidence is a separate peer suite."""
import asyncio
from dataclasses import replace
from types import SimpleNamespace

import pytest

from rrv2.protocol.lifecycle import LifecycleEvent, LifecycleRequest, RequestId, ZERO_ID
from rrv2.protocol.types import Code, Error, Ok, ResetBarrier
from rrv2.runtime.lifecycle import Lifecycle
from rrv2.storage.recorder import Recorder
from test_origin_publication import fixture


async def configured(tmp_path):
    owner, peer, session, evidence = fixture()
    owner.server.recorder = Recorder(tmp_path)
    assert type(await owner.server.recorder.astart()) is Ok
    owner.server._services = SimpleNamespace(publish=lambda *_, **__: None)
    assert await owner.start() == Ok(None)
    assert type(await owner.publish(peer, evidence)) is Ok
    authority = owner.server.control.authority
    raw = SimpleNamespace(revision=evidence.revision, acquired_us=1001,
        received_ns=authority._now(), pwm_left=0, pwm_right=0)
    authority.bind(peer.source.identity, session, evidence.revision, None, lambda: True, lambda: raw)
    async def stopped(_):
        raw.received_ns = authority._now()
        barrier = ResetBarrier(1, evidence.revision)
        authority._peers[1].barrier = barrier
        authority._peers[1].stop_us = 1000
        return Ok(barrier)
    owner.stopped = stopped
    return owner, peer, session, evidence


@pytest.mark.parametrize('phase', ['prepare', 'stop', 'journal', 'send', 'native', 'host'])
def test_reset_faults_never_report_success_or_reuse_operation(tmp_path, phase):
    async def run():
        owner, peer, session, evidence = await configured(tmp_path)
        sends = []
        original = peer.origin
        journal = owner.server.recorder.reset_journal
        async def exchange(request, timeout=1):
            saved = await journal('read')
            assert any(r['operation'] == request.id.value.hex() and r['body'] for r in saved.value)
            sends.append(request)
            if phase == 'send': return Error(Code.TIMEOUT)
            if phase == 'native':
                return Ok(LifecycleEvent(peer.source.identity, 'reset', request.id,
                    result=replace(evidence, code=Code.FAILED, epoch=2, completed_us=0)))
            peer.evidence = replace(evidence, epoch=2, began_us=1200, completed_us=1300)
            return Ok(LifecycleEvent(peer.source.identity, 'reset', request.id, result=peer.evidence))
        peer.exchange = exchange
        if phase == 'prepare':
            def fail(*_): raise ValueError('allocation')
            session.mapping.prepare_reset = fail
        elif phase == 'stop':
            async def fail(*_): return Error(Code.NOT_READY)
            owner.stopped = fail
        elif phase == 'journal':
            async def fail(*_, **__): return Error(Code.FAILED)
            owner.server.recorder.reset_journal = fail
        elif phase == 'host':
            async def fail(*_): return SimpleNamespace(settled=False)
            session.mapping.retire_origin = fail
        try:
            result = await owner.begin(1)
            assert type(result) is Ok and result.value.status == 'pending' and not peer.open
            operation = next(iter(owner.operations.values()))
            await operation.task
            assert operation.result.operation_id == result.value.operation_id
            assert operation.result.status in ('failed', 'ambiguous')
            assert peer.origin is original and not peer.open
            assert len(sends) == (0 if phase in ('prepare', 'stop', 'journal') else 1)
            assert not owner.server.control.authority._peers[1].grant
        finally:
            await owner.close()
            assert (await owner.server.recorder.aclose()).settled
    asyncio.run(run())


def test_possible_send_cancellation_survives_restart_without_reset_retry(tmp_path):
    async def run():
        owner, peer, session, evidence = await configured(tmp_path)
        sent = asyncio.Event()
        async def exchange(*_, **__):
            sent.set()
            await asyncio.Future()
        peer.exchange = exchange
        result = await owner.begin(1)
        op = owner.unresolved(1)
        await sent.wait()
        op.task.cancel()
        await op.task
        assert op.result.status == 'ambiguous' and op.result.operation_id == result.value.operation_id
        await owner.close()
        assert (await owner.server.recorder.aclose()).settled
        owner2, peer2, _, _ = fixture()
        owner2.server.recorder = Recorder(tmp_path)
        assert type(await owner2.server.recorder.astart()) is Ok
        assert await owner2.start() == Ok(None)
        recovered = owner2.unresolved(1)
        assert recovered.source == op.source and recovered.request == op.request
        requests = []
        async def unknown(request, timeout=1):
            requests.append(request)
            return Ok(LifecycleEvent(peer2.source.identity, 'status', request.id, request.lookup,
                                     current_epoch=2, phase='complete'))
        peer2.exchange = unknown
        try:
            assert type(await owner2.status(1, recovered.result.operation_id)) is Ok
            await recovered.task
            assert recovered.result.status == 'ambiguous'
            assert len(requests) == 1 and requests[0].action == 'status'
            assert requests[0].id != requests[0].lookup == recovered.request.id
            assert peer2.origin is None and not peer2.open
        finally:
            await owner2.close()
            assert (await owner2.server.recorder.aclose()).settled
    asyncio.run(run())


def test_old_lookup_epoch_equality_does_not_establish_exact_completion(tmp_path):
    async def run():
        owner, peer, _, evidence = await configured(tmp_path)
        async def timeout(*_, **__): return Error(Code.TIMEOUT)
        peer.exchange = timeout
        result = await owner.begin(1)
        op = owner.unresolved(1)
        await op.task
        async def unknown(request, timeout=1):
            return Ok(LifecycleEvent(peer.source.identity, 'status', request.id, request.lookup,
                                     current_epoch=op.request.expected_epoch+1, phase='complete'))
        peer.exchange = unknown
        try:
            await owner.status(1, result.value.operation_id)
            await op.task
            assert op.result.status == 'ambiguous' and op.result.native_epoch is None
            assert not peer.open
        finally:
            await owner.close()
            assert (await owner.server.recorder.aclose()).settled
    asyncio.run(run())


def test_duplicate_late_and_wrong_lookup_responses_cannot_refresh_timing():
    async def run():
        owner, peer, _, evidence = fixture()
        peer.timing.reset(evidence.revision, 1)
        request = LifecycleRequest(peer.source.identity, 'time', RequestId(b'a'*16))
        future = asyncio.get_running_loop().create_future()
        peer.pending['time'] = request, future, 1_000_000
        event = LifecycleEvent(peer.source.identity, 'time', request.id,
            current_epoch=1, received_us=1000, admitted_us=1005, received_ns=1_010_000)
        assert peer.receive(replace(event, id=RequestId(b'b'*16))) == Ok(None)
        assert not peer.timing.anchors and not future.done()
        assert peer.receive(event) == Ok(None)
        assert future.result() == Ok(None)
        peer.pending.clear()
        assert peer.receive(replace(event, received_ns=1_100_000)) == Ok(None)
        assert len(peer.timing.anchors) == 1
        status = LifecycleRequest(peer.source.identity, 'status', RequestId(b'c'*16), lookup=request.id)
        peer.pending['operation'] = status, asyncio.get_running_loop().create_future(), 1_020_000
        wrong = LifecycleEvent(peer.source.identity, 'status', status.id, ZERO_ID,
            result=evidence, current_epoch=1, phase='complete')
        assert peer.receive(wrong) == Error(Code.INVALID)
    asyncio.run(run())


@pytest.mark.parametrize('phase', ['stop', 'journal', 'send', 'retire'])
@pytest.mark.parametrize('closing', [False, True])
def test_cancellation_preserves_identity_and_never_publishes_partial_origin(tmp_path, phase, closing):
    async def run():
        owner, peer, session, evidence = await configured(tmp_path)
        original = peer.origin
        entered = asyncio.Event()
        journal, stopped = owner.server.recorder.reset_journal, owner.stopped
        sends = []
        async def park():
            entered.set()
            await asyncio.Future()
        async def stop(p):
            if phase == 'stop': await park()
            return await stopped(p)
        async def persist(action, record=None):
            result = await journal(action, record)
            if phase == 'journal' and action == 'put' and record['status'] == 'pending':
                await park()
            return result
        async def exchange(request, timeout=1):
            sends.append(request)
            assert any(r['operation'] == request.id.value.hex() for r in (await journal('read')).value)
            if phase == 'send': await park()
            peer.evidence = replace(evidence, epoch=2, began_us=1200, completed_us=1300)
            return Ok(LifecycleEvent(peer.source.identity, 'reset', request.id, result=peer.evidence))
        async def retire():
            await park()
        owner.stopped, owner.server.recorder.reset_journal = stop, persist
        peer.exchange = exchange
        if phase == 'retire': session.mapping.retire_origin = retire
        result = await owner.begin(1)
        op = owner.unresolved(1)
        await entered.wait()
        if closing:
            await owner.close()
        else:
            op.task.cancel()
            await op.task
        assert op.result.operation_id == result.value.operation_id
        assert op.result.status == ('ambiguous' if phase in ('send', 'retire') else 'failed')
        assert peer.origin is original and not peer.open
        assert len(sends) == int(phase in ('send', 'retire'))
        saved = await journal('read')
        if phase != 'stop':
            assert any(r['operation'] == op.result.operation_id and r['body'] == op.record()['body']
                       for r in saved.value)
        await owner.close()
        assert (await owner.server.recorder.aclose()).settled
    asyncio.run(run())
