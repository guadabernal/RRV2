import asyncio
from collections import OrderedDict
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from test_runtime_evidence import coverage_owner
from rrv2.navigation.coordination import Authorization, CentralCoordinator, CoordinatorIdentity, ReservationSpace
from rrv2.navigation.service import Operation, RuntimeService
from rrv2.protocol import navigation as n
from rrv2.protocol.types import Code, Error, Ok, Pose2


@pytest.mark.parametrize('statuses', [('uncertain',), ('uncertain', 'ready'), ('ready', 'uncertain'),
                                     ('ready',), ('ready', 'ready')])
def test_coverage_requires_ready_acquisition_brackets(tmp_path, statuses):
    owner, timing, origin, policy, envelope, stamp, state, _, _ = coverage_owner(tmp_path)
    history = owner._runtime_history
    original = tuple(history.values)
    history.values.clear()
    if len(statuses) == 1:
        history.add(replace(original[0], stamp=replace(original[0].stamp, acquired_us=stamp.acquired_us),
                            status=statuses[0]))
    else:
        for estimate, status in zip(original, statuses):
            history.add(replace(estimate, status=status))
    state(3, 1_003_000)
    assert history.values[-1].status == 'ready'
    assert history.at(stamp) == Pose2(0., 0., 0.)
    result = owner.current_coverage(envelope, policy.maps[0], policy.robots[0][1], timing,
                                    origin, 1_003_000_000)
    if 'uncertain' in statuses:
        assert result == Error(Code.NOT_READY)
    else:
        assert type(result) is Ok
        assert result.value.sources == ((0, stamp),)
        assert result.value.sources[0][1] is stamp
        assert result.value.valid_until_ns == 1_101_000_000


def actor(tmp_path, monkeypatch, fault):
    owner, timing, origin, policy, _, _, state, current, _ = coverage_owner(tmp_path)
    clock = [1_002_000_000]
    monkeypatch.setattr('rrv2.navigation.service.time.monotonic_ns', lambda: clock[0])
    config = NS(resolved={'policy': {'motion': {'state_freshness_ms': 350, 'max_speed_mps': .1},
        'navigation': {'anchor_us': 350000, 'endpoint_yaw_rad': .1},
        'controller': {'waypoint_tolerance_m': .01}}})
    binding = NS(identity=timing.source.identity, source=origin, configuration=config,
        current=lambda: current[0], current_source=lambda: current[0], public=lambda: {})
    binding.peer = NS(timing=timing, session=NS(mapping=owner))
    runtime = NS(policy=policy, server=NS(sessions={}), map_current=lambda _: current[0],
        estimate=lambda _: Ok(owner._runtime_history.values[-1]),
        transform=lambda _, pose: pose,
        coverage=lambda *args: Ok(NS(valid_until_ns=1_200_000_000)))
    async def associate(*args):
        return runtime.estimate(binding)
    runtime.associate_anchor = associate
    service = RuntimeService(NS(navigation=runtime))
    service.coordinator = CentralCoordinator(CoordinatorIdentity(b'c'*16, 1),
        ReservationSpace('world', b'p'*32, 20, 20, -.5, -.5, .05))
    authorization = Authorization(service.coordinator.identity, binding.identity, origin, 1, b'a'*16, timing)
    footprint = NS(inflation_m=.01)
    certificate = NS(pose=Pose2(0., 0., 0.))
    occupancy = service._occupancy(binding, certificate, footprint, service.coordinator.space)
    assert type(occupancy) is Ok
    assert type(service.coordinator.authorize(authorization, occupancy.value, ('path',), clock[0])) is Ok
    service.authorizations[1] = authorization
    key = n.Key(b'o'*16, 1, 2)
    bound = n.Bound(key, 1, 1, 1, 1)
    op = Operation(key.operation_id, 1, b'body', binding, key=key, native_link=1,
        wire_requests=OrderedDict(), certificate=certificate, map_revision=NS(workspace='study', number=1),
        search=NS(footprint=footprint, capture_key=b'k'*32,
            captured=NS(identity=NS(selection=b's'*32, manifest=b'm'*32, transforms=b'p'*32),
                query=NS(frame='world', width=20, height=20, x0_m=-.5, y0_m=-.5, resolution_m=.05))))
    requests, received = [], []
    segments = []
    async def send(_, request, assigned):
        assert assigned(None) == Ok(None)
        requests.append(request)
        if request.subtype == 1 and request.kind == 15:
            estimate = owner._runtime_history.values[-1]
            body = n.Anchored(key, b'b'*16, origin.revision, 1, 1, 1,
                origin.host_origin_generation, origin.host_odom_epoch, estimate.stamp.acquisition_id,
                estimate.stamp.acquired_us, 1002, bytes(20), n.Pose(0., 0., 0.))
        else:
            if request.kind == 15 and request.subtype == 2:
                segments.append(request.body)
            segment = segments[-1] if segments else request.body
            deadline = segment.deadline_us if segments else segment.expires_us
            body = n.Status(key, binding.identity.session_id, n.Phase.TRACKING, n.Reason.NONE,
                segment.index, segment.grant_id, deadline)
            if request.kind == 15 and request.subtype == 3:
                clock[0] += 1_000_000
                body = replace(body, phase=n.Phase.COMPLETE, state_id=owner._runtime_history.values[-1].stamp.acquisition_id+1,
                    acquired_us=clock[0]//1000, pose=segments[-1].vertices[-1].pose)
                if fault == 'index': body = replace(body, index=body.index+1)
                if fault == 'grant': body = replace(body, grant_id=b'x'*16)
                if fault == 'deadline': body = replace(body, deadline_us=body.deadline_us+1)
                if fault == 'old_session': body = replace(body, original_session=99)
                if fault == 'old_link': request = replace(request, header=replace(request.header, native_link=2))
                if fault == 'replaced': current[0] = False
                if fault == 'stale': clock[0] += 351_000_000
                if fault == 'delayed': clock[0] = deadline*1000+1
                if fault == 'endpoint': body = replace(body, pose=n.Pose(1., 0., 0.))
        receipt = None if fault == 'missing_receipt' and request.subtype == 3 else clock[0]
        event = n.Event(request.kind, 128+request.subtype, request.header, None, n.Reason.NONE, body, receipt)
        result = await service.receive_feature(event)
        received.append(result)
        return result
    runtime.send = send
    return service, op, bound, authorization, requests, received, state, clock


@pytest.mark.parametrize('fault', ['index', 'grant', 'deadline', 'old_session', 'old_link', 'replaced',
                                  'stale', 'delayed', 'missing_receipt', 'endpoint'])
def test_segment_rejects_unmatched_or_stale_completion(tmp_path, monkeypatch, fault):
    service, op, bound, authorization, requests, received, _, _ = actor(tmp_path, monkeypatch, fault)
    async def run():
        result = await service._segment(op, bound, authorization, Pose2(.02, 0., 0.))
        assert result == Error(Code.STALE)
        assert op.index == 0
        assert service.coordinator.inventory['grants'] == 1
        assert op.possible_send
        assert not service.pending
        assert len({r.header.request_id for r in requests}) == len(requests)
    asyncio.run(run())


def test_successive_segments_keep_independent_query_correlation(tmp_path, monkeypatch):
    service, op, bound, authorization, requests, received, state, clock = actor(tmp_path, monkeypatch, None)
    async def run():
        for index in range(2):
            assert await service._segment(op, bound, authorization, Pose2(.02, 0., 0.)) == Ok(None)
            assert op.index == index+1
            assert service.coordinator.inventory['grants'] == 0
            clock[0] += 1_000_000
            state(20+index, clock[0]//1000)
        segments = [r for r in requests if (r.kind, r.subtype) == (15, 2)]
        queries = [r for r in requests if (r.kind, r.subtype) == (15, 3)]
        assert [r.body.index for r in segments] == [0, 1]
        assert segments[0].body.grant_id != segments[1].body.grant_id
        assert len({r.header.request_id for r in requests}) == len(requests)
        assert all(r.header.request_id != op.id for r in queries)
        assert not service.pending
    asyncio.run(run())
