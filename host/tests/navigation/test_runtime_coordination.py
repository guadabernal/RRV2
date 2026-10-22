import asyncio
from collections import OrderedDict
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from test_navigation_fences import actor
from rrv2.navigation.coordination import CentralCoordinator, CoordinatorIdentity, IntentKey, ReservationIntent
from rrv2.protocol import navigation as n
from rrv2.protocol.types import Code, Error, Ok, Pose2
from rrv2.runtime.timing import Source, Timing


def fleet(tmp_path, monkeypatch, *, position=Pose2(.3, .3, 0.)):
    service, op, bound, authorization, requests, received, state, clock = actor(tmp_path, monkeypatch, None)
    runtime = service.runtime
    original_estimate = runtime.estimate(op.binding).value
    identity = replace(op.binding.identity, robot_id=2)
    timing = Timing(Source('a'*32, 1, identity), op.binding.peer.timing.policy, lambda: True)
    timing.reset(op.binding.source.revision, 1)
    assert timing.add(1_000_000_000, 1_000_000_000, 1_000_000, 1_000_000, 1) == Ok(None)
    mapping = NS(_runtime_latest={})
    binding = NS(identity=identity, source=op.binding.source, configuration=op.binding.configuration,
        current=lambda: True, current_source=lambda: True, public=lambda: {'robot': 2},
        peer=NS(timing=timing, session=NS(mapping=mapping)))
    latest = [None]
    sequence = [2]
    def publish(pose=position, moving=False):
        sequence[0] += 1
        stamp = replace(original_estimate.stamp, identity=identity,
            acquisition_id=sequence[0], acquired_us=clock[0]//1000, received_ns=clock[0])
        latest[0] = replace(original_estimate, stamp=stamp, pose=pose)
        payload = bytearray(20)
        payload[8] = int(moving)
        mapping._runtime_latest['state'] = NS(stamp=stamp, payload=bytes(payload))
        return latest[0]
    publish()
    runtime.estimate = lambda b: Ok(latest[0] if b is binding else op.binding.peer.session.mapping._runtime_history.values[-1])
    runtime.capture = lambda robot: Ok(binding if robot == 2 else op.binding)
    runtime.certificate = lambda *args: op.certificate
    runtime.footprint = lambda *args: Ok(op.search.footprint)
    runtime.server = NS(sessions={1: NS(robot_id=1, connected=True), 2: NS(robot_id=2, connected=True)})
    space = service.coordinator.space
    op.search.captured.query = NS(frame=space.frame, width=space.width, height=space.height,
        x0_m=space.x0_m, y0_m=space.y0_m, resolution_m=space.resolution_m)
    op.search.captured.identity.transforms = space.proof
    service.authorizations[1] = authorization
    assert service._enroll(op.search.captured, op.map_revision) == Ok(None)
    op.search.request_id = b'r'*16
    service.operations[op.id] = op
    native_send = runtime.send
    async def send(binding, request, assigned):
        if (request.kind, request.subtype) == (15, 4):
            result = assigned(None)
            if type(result) is Error:
                return result
            requests.append(request)
            return await service.receive_feature(n.Event(15, 132, request.header, None, n.Reason.NONE,
                n.Status(request.body, binding.identity.session_id, n.Phase.CANCELLED, n.Reason.NONE), clock[0]))
        return await native_send(binding, request, assigned)
    runtime.send = send
    return service, op, bound, authorization, requests, state, clock, binding, publish


def test_existing_authorization_refreshes_moving_robot_and_disjoint_segment(tmp_path, monkeypatch):
    service, op, bound, authorization, requests, state, clock, binding, publish = fleet(tmp_path, monkeypatch)
    previous = service.authorizations[2]
    occupied = service._occupancy(binding, op.certificate, op.search.footprint, service.coordinator.space).value
    peer_intent = ReservationIntent(IntentKey(previous, b'v'*16), b'x'*32,
        occupied.envelope, occupied.envelope, 0, clock[0]+100_000_000, clock[0]+100_000_000, ('path',))
    assert service.coordinator.request(peer_intent, clock[0]).value.phase == 'granted'
    clock[0] += 1_000_000
    publish(moving=True)
    assert service._enroll(op.search.captured, op.map_revision) == Ok(None)
    assert service.authorizations[2] is previous
    evidence = service._occupancy(binding, op.certificate, op.search.footprint, service.coordinator.space)
    assert type(evidence) is Ok and not evidence.value.stopped
    assert evidence.value.stamp is binding.peer.session.mapping._runtime_latest['state'].stamp
    assert asyncio.run(service._segment(op, bound, authorization, Pose2(.02, 0., 0.))) == Ok(None)
    assert service.coordinator.status(peer_intent.key, clock[0]).value.phase == 'granted'
    clock[0] += 101_000_000
    publish()
    state(20, clock[0]//1000)
    key = n.Key(b'2'*16, 1, 2)
    second = replace(op, id=key.operation_id, robot=2, binding=binding, key=key,
        wire_requests=OrderedDict(), index=0, intent=None, grant=None, coordinator=None,
        permission_until_ns=0, possible_send=False)
    segment = []
    async def send_second(binding, request, assigned):
        assert assigned(None) == Ok(None)
        estimate = service.runtime.estimate(binding).value
        if (request.kind, request.subtype) == (15, 1):
            body = n.Anchored(key, b'b'*16, binding.source.revision, 1, 1, 1,
                binding.source.host_origin_generation, binding.source.host_odom_epoch,
                estimate.stamp.acquisition_id, estimate.stamp.acquired_us, 1002, bytes(20),
                n.Pose(.3, .3, 0.))
        else:
            if (request.kind, request.subtype) == (15, 2):
                segment.append(request.body)
            value = segment[-1] if segment else request.body
            body = n.Status(key, binding.identity.session_id, n.Phase.TRACKING, n.Reason.NONE,
                value.index, value.grant_id, value.deadline_us if segment else value.expires_us)
            if (request.kind, request.subtype) == (15, 3):
                clock[0] += 1_000_000
                body = replace(body, phase=n.Phase.COMPLETE, state_id=estimate.stamp.acquisition_id+1,
                    acquired_us=clock[0]//1000, pose=segment[-1].vertices[-1].pose)
        return await service.receive_feature(n.Event(request.kind, 128+request.subtype,
            request.header, None, n.Reason.NONE, body, clock[0]))
    async def associate(binding, event):
        return service.runtime.estimate(binding)
    service.runtime.send, service.runtime.associate_anchor = send_second, associate
    assert asyncio.run(service._segment(second, n.Bound(key, 1, 1, 1, 1), previous,
                                        Pose2(.32, .3, 0.))) == Ok(None)
    assert op.index == second.index == 1


def test_occupied_segment_keeps_one_waiting_ticket(tmp_path, monkeypatch):
    service, op, bound, authorization, requests, state, clock, binding, publish = fleet(
        tmp_path, monkeypatch, position=Pose2(.02, 0., 0.))
    async def run():
        task = asyncio.create_task(service._segment(op, bound, authorization, Pose2(.02, 0., 0.)))
        try:
            await asyncio.sleep(.025)
            assert not task.done()
            assert op.phase == 'waiting'
            key = op.intent
            assert service.coordinator.inventory['requests'] == 1
            await asyncio.sleep(.025)
            assert op.intent is key
            assert service.coordinator.inventory['requests'] == 1
            assert not any(r.kind == 17 or r.subtype == 2 for r in requests)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    asyncio.run(run())


def test_waiter_progresses_only_after_post_lease_stopped_evidence(tmp_path, monkeypatch):
    service, op, bound, authorization, requests, state, clock, binding, publish = fleet(
        tmp_path, monkeypatch, position=Pose2(.3, 0., 0.))
    coordinator = service.coordinator
    occupancy = service._occupancy(binding, op.certificate, op.search.footprint, coordinator.space).value
    corridor = service._envelope(coordinator.space, (Pose2(.15, 0., 0.), Pose2(.3, 0., 0.)), .01)
    lease_end = clock[0]+30_000_000
    peer = ReservationIntent(IntentKey(service.authorizations[2], b'v'*16), b'x'*32,
        corridor, occupancy.envelope, 0, lease_end, lease_end, ('path',))
    assert coordinator.request(peer, clock[0]).value.phase == 'granted'
    async def run():
        task = asyncio.create_task(service._segment(op, bound, authorization, Pose2(.2, 0., 0.)))
        try:
            await asyncio.sleep(.015)
            assert op.phase == 'waiting'
            key = op.intent
            clock[0] += 10_000_000
            publish(Pose2(.35, 0., 0.), moving=True)
            state(20, clock[0]//1000)
            await asyncio.sleep(.015)
            assert op.phase == 'waiting' and not requests
            clock[0] = lease_end-1_000_000
            publish(Pose2(.35, 0., 0.))
            await asyncio.sleep(.015)
            assert op.phase == 'waiting' and not requests
            clock[0] = lease_end+1_000_000
            publish(Pose2(.35, 0., 0.))
            state(21, clock[0]//1000)
            assert await asyncio.wait_for(task, .3) == Ok(None)
            assert op.intent is key and op.index == 1
            assert [r.subtype for r in requests if r.kind == 15] == [1, 2, 3]
            assert requests[0].body.key == op.key
            assert op.grant.expires_ns == lease_end-30_000_000+300_000_000
            assert coordinator.inventory['requests'] == 2
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    asyncio.run(run())


@pytest.mark.parametrize('fault', ['missing', 'stale', 'disconnected'])
def test_unavailable_peer_keeps_occupied_region_and_never_sends_motion(tmp_path, monkeypatch, fault):
    service, op, bound, authorization, requests, state, clock, binding, publish = fleet(
        tmp_path, monkeypatch, position=Pose2(.02, 0., 0.))
    before = service.coordinator.inventory['occupied_cells']
    async def run():
        task = asyncio.create_task(service._segment(op, bound, authorization, Pose2(.02, 0., 0.)))
        await asyncio.sleep(.015)
        if fault == 'missing':
            binding.peer.session.mapping._runtime_latest.clear()
        elif fault == 'stale':
            clock[0] += 351_000_000
            state(20, clock[0]//1000)
        else:
            service.runtime.server.sessions[2].connected = False
            clock[0] += 301_000_000
            state(20, clock[0]//1000)
        result = await asyncio.wait_for(task, .3)
        assert type(result) is Error
        await service._hold(op, 'segment_refused', result.code)
        assert service.coordinator.inventory['occupied_cells'] == before
        assert service.coordinator.status(op.intent, clock[0]).value.phase == 'cancelled'
        assert op.phase == 'held'
        assert not any(r.kind == 17 or r.subtype == 2 for r in requests)
        clock[0] += 1_000_000
        publish(Pose2(.3, .3, 0.))
        assert (await service.status(1, op.id, b'q'*16)).value['phase'] == 'held'
    asyncio.run(run())


@pytest.mark.parametrize('fault', ['source', 'configuration', 'map', 'coordinator', 'epoch'])
def test_waiting_replacement_drains_original_coordinator_without_restart(tmp_path, monkeypatch, fault):
    service, op, bound, authorization, requests, state, clock, binding, publish = fleet(
        tmp_path, monkeypatch, position=Pose2(.02, 0., 0.))
    original = service.coordinator
    async def run():
        task = asyncio.create_task(service._segment(op, bound, authorization, Pose2(.02, 0., 0.)))
        await asyncio.sleep(.015)
        assert op.phase == 'waiting'
        if fault in ('source', 'configuration'):
            op.binding.current = lambda: False
        elif fault == 'map':
            service.runtime.map_current = lambda _: False
        elif fault == 'epoch':
            original.fence(clock[0])
        else:
            service.coordinator = CentralCoordinator(CoordinatorIdentity(b'z'*16, 1), original.space)
        assert await asyncio.wait_for(task, .3) == Error(Code.STALE)
        await service._hold(op, 'segment_refused', Code.STALE)
        assert original.status(op.intent, clock[0]).value.phase in ('cancelled', 'held')
        assert original.inventory['grants'] == 0
        assert not any(r.kind == 17 or r.subtype == 2 for r in requests)
        assert op.phase == 'held'
    asyncio.run(run())


@pytest.mark.parametrize('action', ['cancel', 'close', 'cancel_unconfirmed'])
def test_waiting_is_active_and_cancellation_drains_even_without_native_confirmation(tmp_path, monkeypatch, action):
    service, op, bound, authorization, requests, state, clock, binding, publish = fleet(
        tmp_path, monkeypatch, position=Pose2(.02, 0., 0.))
    async def run():
        op.task = asyncio.create_task(service._segment(op, bound, authorization, Pose2(.02, 0., 0.)))
        await asyncio.sleep(.015)
        assert op.phase == 'waiting'
        assert service.begin(1, b'new-operation-id', {}, Pose2(.02, 0., 0.)) == Error(Code.BUSY)
        key = op.intent
        if action == 'cancel_unconfirmed':
            async def lost(binding, request, assigned):
                assert assigned(None) == Ok(None)
                return Error(Code.TIMEOUT)
            service.runtime.send = lost
        if action == 'close':
            await service.close()
            assert service.closed and service.worker.inventory['children'] == 0
        else:
            await service.cancel(1, op.id)
        assert op.task.done() and not service.pending
        assert service.coordinator.status(key, clock[0]).value.phase == 'cancelled'
        assert op.phase == ('ambiguous' if action == 'cancel_unconfirmed' else 'cancelled')
        assert not any(r.kind == 17 or r.subtype == 2 for r in requests)
    asyncio.run(run())


def test_selected_robot_must_still_be_stopped_after_grant(tmp_path, monkeypatch):
    service, op, bound, authorization, requests, state, clock, binding, publish = fleet(tmp_path, monkeypatch)
    associate = service.runtime.associate_anchor
    async def moved(*args):
        result = await associate(*args)
        latest = op.binding.peer.session.mapping._runtime_latest
        sample = latest['state']
        payload = bytearray(sample.payload)
        payload[8] = 1
        latest['state'] = replace(sample, payload=bytes(payload))
        return result
    service.runtime.associate_anchor = moved
    assert asyncio.run(service._segment(op, bound, authorization, Pose2(.02, 0., 0.))) == Error(Code.NOT_READY)
    assert not any(r.kind == 17 or r.subtype == 2 for r in requests)


@pytest.mark.parametrize('stage', [(17, 0), (15, 2)])
@pytest.mark.parametrize('fault', ['map', 'revoked', 'expired'])
def test_send_assignment_rechecks_reservation_and_original_deadline(tmp_path, monkeypatch, stage, fault):
    service, op, bound, authorization, requests, state, clock, binding, publish = fleet(tmp_path, monkeypatch)
    original = service.runtime.send
    async def delayed(binding, request, assigned):
        if (request.kind, request.subtype) == stage:
            await asyncio.sleep(0)
            if fault == 'map':
                service.runtime.map_current = lambda _: False
            elif fault == 'revoked':
                service.coordinator.cancel(op.intent, clock[0])
            else:
                clock[0] = op.permission_until_ns+1
            assert assigned(None) == Error(Code.STALE)
            return Error(Code.STALE)
        return await original(binding, request, assigned)
    service.runtime.send = delayed
    assert asyncio.run(service._segment(op, bound, authorization, Pose2(.02, 0., 0.))) == Error(Code.STALE)
    assert not any((r.kind, r.subtype) == stage for r in requests)


def test_peer_motion_during_anchor_revokes_grant_before_native_permission(tmp_path, monkeypatch):
    service, op, bound, authorization, requests, state, clock, binding, publish = fleet(tmp_path, monkeypatch)
    associate = service.runtime.associate_anchor
    async def moved(*args):
        result = await associate(*args)
        clock[0] += 1_000_000
        publish(Pose2(.02, 0., 0.), moving=True)
        return result
    service.runtime.associate_anchor = moved
    async def send(binding, request, assigned):
        result = assigned(None)
        if type(result) is Error:
            return result
        return await original(binding, request, assigned)
    original = service.runtime.send
    service.runtime.send = send
    assert asyncio.run(service._segment(op, bound, authorization, Pose2(.02, 0., 0.))) == Error(Code.STALE)
    assert service.coordinator.status(op.intent, clock[0]).value.reason == 'occupancy_changed'
    assert not any(r.kind == 17 or r.subtype == 2 for r in requests)
