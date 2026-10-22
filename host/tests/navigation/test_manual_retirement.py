import asyncio
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from test_runtime_coordination import fleet
from rrv2.navigation.service import Retirement
from rrv2.protocol import navigation as n
from rrv2.protocol.types import Code, Error, Ok, Pose2
from rrv2.runtime.navigation import Binding


def owned(service, op):
    control = object()
    op.binding.peer.session.control = control
    return control


@pytest.mark.parametrize('stage', ['before_assignment', 'assigned_bind', 'anchor'])
def test_takeover_joins_provider_and_concurrent_cancel_close(tmp_path, monkeypatch, stage):
    service, op, _, _, requests, _, _, _, _ = fleet(tmp_path, monkeypatch)
    control = owned(service, op)
    async def run():
        entered, release = asyncio.Event(), asyncio.Event()
        original_send = service.runtime.send
        assignment = []
        async def send(binding, request, assigned):
            if request.subtype == 4:
                return await original_send(binding, request, assigned)
            if stage != 'before_assignment':
                assignment.append(assigned(None))
            entered.set()
            await release.wait()
            if stage == 'before_assignment':
                assignment.append(assigned(None))
                return assignment[-1]
            return Ok(None)
        service.runtime.send = send
        body = n.Inspect()
        subtype = 5
        if stage == 'assigned_bind':
            body = n.Bind(op.id, op.binding.source.revision, 1, 1, 1, 1, 7,
                op.binding.source.revision.active_hash, service.coordinator.identity.instance, 1, n.Mode.PATH)
            subtype, op.key = 0, None
        if stage == 'anchor':
            body = n.Anchor(op.key, op.binding.source.revision, 1, 1, 1)
            subtype = 1
        op.task = asyncio.create_task(service._exchange(op, 15, subtype, body))
        await entered.wait()
        request_id = next(iter(service.pending))
        raw = op.wire_requests[request_id]
        service.retire_control(object())
        assert op.retirement is None
        service.retire_control(control)
        settlement = op.settlement
        service.retire_control(control)
        assert op.settlement is settlement
        assert service.begin(1, b'n'*16, {}, Pose2(0., 0., 0.)) == Error(Code.BUSY)
        cancel = asyncio.create_task(service.cancel(1, op.id))
        closing = asyncio.create_task(service.close())
        await asyncio.sleep(0)
        assert service.closed and not closing.done() and not cancel.done()
        assert request_id in service.pending and op.wire_requests[request_id] == raw
        assert not op.task.done()
        assert service.begin(1, b'n'*16, {}, Pose2(0., 0., 0.)) == Error(Code.CLOSED)
        release.set()
        await asyncio.wait_for(asyncio.gather(cancel, closing), 2)
        assert op.task.done() and op.settlement.done() and not service.pending
        assert op.phase == ('ambiguous' if stage == 'assigned_bind' else 'held')
        assert op.reason == 'manual_takeover'
        if stage == 'before_assignment':
            assert assignment == [Error(Code.STALE)]
        else:
            assert assignment == [Ok(None)] and op.possible_send
        assert sum(r.subtype == 4 for r in requests) <= 1
        assert service.worker.inventory['children'] == 0
    asyncio.run(run())


def test_planning_and_waiting_retirement_preserve_occupancy(tmp_path, monkeypatch):
    service, op, bound, authorization, requests, _, clock, _, _ = fleet(
        tmp_path, monkeypatch, position=Pose2(.02, 0., 0.))
    control = owned(service, op)
    async def run():
        op.task = asyncio.create_task(service._segment(op, bound, authorization, Pose2(.02, 0., 0.)))
        await asyncio.sleep(.015)
        assert op.phase == 'waiting'
        occupancy = service.coordinator.inventory['occupied_cells']
        service.retire_control(control)
        assert service.coordinator.status(op.intent, clock[0]).value.phase == 'cancelled'
        assert service.coordinator.inventory['occupied_cells'] == occupancy
        assert not service._coordination_current(op, authorization)
        await op.settlement
        assert op.task.done() and op.phase == 'held'
        assert not any(r.kind == 17 or r.subtype == 2 for r in requests)
        await service.close()
    asyncio.run(run())


def test_assignment_excludes_manual_robot_but_keeps_occupancy(tmp_path, monkeypatch):
    service, op, _, _, _, _, _, second, _ = fleet(tmp_path, monkeypatch)
    service.runtime.navigation_busy = lambda binding: binding is op.binding
    service.runtime.planning = lambda binding: Ok((op.search.captured, op.map_revision, op.certificate))
    before = service.coordinator.inventory['occupied_cells']
    result = service.assign((1, 2), ('path',))
    assert result == Ok({'robot_id': '2'})
    assert service.coordinator.inventory['occupied_cells'] == before
    assert set(service.authorizations) == {1, 2}
    assert service.assign((1,), ('path',)) == Error(Code.BUSY)


def test_binding_history_cannot_be_revived_by_current_source():
    origin, config = object(), object()
    policy = NS(expires_ns=10**30)
    peer = NS(current=lambda: True, open=True, origin=origin, session=NS(config_snapshot=config))
    op = NS(retirement=None)
    captured = Binding(peer, origin, None, config, NS(policy=policy), policy,
                       operation_current=lambda: op.retirement is None)
    assert captured.current()
    op.retirement = Retirement('manual_takeover', Code.STALE)
    assert not captured.current() and captured.current_source()
    assert replace(captured, operation_current=None).current()
    assert not captured.current()
