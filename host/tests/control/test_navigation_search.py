from dataclasses import replace
import asyncio
import hashlib
import json
import math
import os
import time

import pytest

from rrv2.navigation.planning_values import (
    CapturedMap, FootprintPolicy, MapIdentity, OriginScope, RouteProposal, SearchLimits,
    SearchRequest, SearchResult, TransformProof, proof_digest,
)
from rrv2.navigation.search import search
from rrv2.navigation.search_worker import SearchWorker, WorkerLimits
from rrv2.protocol.map_query import Query
from rrv2.protocol.types import Code, Identity, Ok, Pose2, Revision


def request(cells=None, *, width=20, height=20, start=(.25, .25), goal=(1.75, .25),
            radius=.01, conflicts=None, proofs=(), now=1000, limits=SearchLimits(), origin=(0., 0.)):
    raw = bytes(width * height) if cells is None else bytes(cells)
    manifest = b'synthetic historical manifest with explicit test bounds'
    identity = MapIdentity('test', 1, b's' * 32, hashlib.sha256(manifest).digest(), proof_digest(proofs))
    captured = CapturedMap(identity, Query('world', 1, *origin, width, height, .1), raw,
        bytes(width * height) if conflicts is None else bytes(conflicts), manifest, proofs)
    scope = OriginScope(b'r' * 16, 1, 3, 2, 1, Revision(1, 1, b'h' * 32))
    return SearchRequest(b'j' * 16, Identity(1, 2, 3), scope, b'c' * 32, captured,
        Pose2(start[0] + origin[0], start[1] + origin[1], 0.),
        Pose2(goal[0] + origin[0], goal[1] + origin[1], 0.),
        FootprintPolicy(radius, 0., 0., 0., b'p' * 32), now, limits)


def assert_clear(proposal, job):
    grid = job.captured.query
    for a, b in zip(proposal.points, proposal.points[1:]):
        steps = max(1, math.ceil(math.hypot(b.x_m - a.x_m, b.y_m - a.y_m) / .005))
        for step in range(steps + 1):
            x, y = a.x_m + (b.x_m - a.x_m) * step / steps, a.y_m + (b.y_m - a.y_m) * step / steps
            for index, occupancy in enumerate(job.captured.cells):
                if occupancy < 50 and not job.captured.conflicts[index]:
                    continue
                left, bottom = index % grid.width * .1, index // grid.width * .1
                dx, dy = max(left - x, 0., x - left - .1), max(bottom - y, 0., y - bottom - .1)
                assert math.hypot(dx, dy) >= job.footprint.inflation_m


def test_search_returns_only_a_correlated_historical_proposal():
    job = request()
    result = search(job, now_ns=1000)
    assert result.code is None
    assert type(result.proposal) is RouteProposal
    assert result.proposal.request_id == job.request_id
    assert result.proposal.request_digest == job.digest
    assert result.proposal.capture_key == job.capture_key
    assert result.proposal.map == job.captured.identity
    assert result.proposal.points[0] == job.start
    assert result.proposal.points[-1] == job.goal
    assert result.proposal.length_m == pytest.approx(1.5)
    assert SearchRequest.read(job.encode()) == job
    assert SearchResult.read(result.encode()) == result
    assert search(job, now_ns=1000) == result


def test_detour_and_simplification_clear_the_actual_obstacle():
    cells = bytearray(400)
    for y in range(14):
        cells[y * 20 + 10] = 100
    job = request(cells)
    result = search(job, now_ns=1000)
    assert result.code is None
    assert max(p.y_m for p in result.proposal.points) >= 1.5
    assert result.proposal.length_m > 2.5
    assert_clear(result.proposal, job)


@pytest.mark.parametrize('obstacle', (100, 255))
def test_occupied_or_unknown_disconnected_regions_have_no_route(obstacle):
    cells = bytearray(400)
    for y in range(20):
        cells[y * 20 + 10] = obstacle
    result = search(request(cells), now_ns=1000)
    assert result.code == Code.NOT_READY
    assert result.reason == 'no_path'
    assert result.proposal is None


def test_conflicts_block_even_free_occupancy():
    conflicts = bytearray(400)
    for y in range(20):
        conflicts[y * 20 + 10] = 1
    assert search(request(conflicts=conflicts), now_ns=1000).reason == 'no_path'


def test_heterogeneous_footprints_and_localization_error_change_passage():
    cells = bytearray([100] * 400)
    for y in range(7, 14):
        cells[y * 20:(y + 1) * 20] = bytes(20)
    narrow = request(cells, start=(.25, 1.05), goal=(1.75, 1.05))
    assert search(narrow, now_ns=1000).code is None
    wide = replace(narrow, footprint=replace(narrow.footprint, radius_m=.3))
    assert search(wide, now_ns=1000).reason == 'blocked_endpoint'
    uncertain = replace(narrow, footprint=replace(narrow.footprint, position_error_m=.3))
    assert search(uncertain, now_ns=1000).reason == 'blocked_endpoint'
    stopping = replace(narrow, footprint=replace(narrow.footprint, stopping_m=.3))
    assert search(stopping, now_ns=1000).reason == 'blocked_endpoint'


def test_diagonally_touching_rooms_do_not_allow_corner_cutting():
    cells = bytearray([100] * 400)
    for y in range(1, 9):
        for x in range(1, 9):
            cells[y * 20 + x] = 0
    for y in range(9, 18):
        for x in range(9, 18):
            cells[y * 20 + x] = 0
    assert search(request(cells, start=(.45, .45), goal=(1.45, 1.45)), now_ns=1000).reason == 'no_path'


def test_complete_map_and_proof_identity_survives_and_replacement_changes_job():
    proof = TransformProof('map/1', 'world', 1, Pose2(0., 0., 0.), .01, .02, b'synthetic-error-proof')
    job = request(proofs=(proof,))
    assert SearchRequest.read(job.encode()).captured.transforms == (proof,)
    replacement = replace(proof, generation=2, evidence=b'replaced-proof')
    changed = request(proofs=(replacement,))
    assert job.digest != changed.digest
    assert job.captured.identity.transforms != changed.captured.identity.transforms
    with pytest.raises(ValueError):
        replace(job.captured, transforms=(replacement,))
    with pytest.raises(ValueError):
        replace(job.captured, manifest=b'changed')
    with pytest.raises(ValueError):
        replace(job.captured, manifest=b'x' * 262145)
    with pytest.raises(ValueError):
        replace(proof, evidence=b'x' * 4097)


@pytest.mark.parametrize('limits,reason', (
    (SearchLimits(cells=10), 'cell_limit'),
    (SearchLimits(expansions=1), 'search_limit'),
    (SearchLimits(waypoints=1), 'path_limit'),
))
def test_limits_refuse_without_a_partial_route(limits, reason):
    result = search(request(limits=limits), now_ns=1000)
    assert result.code == Code.FULL
    assert result.reason == reason
    assert result.proposal is None


def test_time_budget_and_stale_capture_refuse():
    tick = iter(range(0, 100000, 1000))
    result = search(request(limits=SearchLimits(timeout_ns=100)), now_ns=1000, clock=lambda: next(tick))
    assert result.code == Code.TIMEOUT
    assert search(request(), now_ns=999).reason == 'stale_query'
    assert search(request(), now_ns=2000000000).reason == 'stale_query'
    assert search(request(goal=(2.1, .25)), now_ns=1000).reason == 'region_limit'


def test_yaw_uncertainty_refuses_the_independent_complete_segment_collision():
    cells = bytearray(400)
    cells[210] = 100
    proof = TransformProof('map/1', 'world', 1, Pose2(0., 0., 0.), 0., .5, b'yaw-bound')
    job = request(cells, start=(.3, .45), goal=(1.7, .45), proofs=(proof,))
    x = 1.05 * (math.cos(-.5) - math.sin(-.5))
    inverse = (x * math.cos(.5) - .45 * math.sin(.5), x * math.sin(.5) + .45 * math.cos(.5))
    assert all(1.0 < v < 1.1 for v in inverse)
    outcome = search(job, now_ns=1000)
    assert outcome.code is Code.NOT_READY and outcome.proposal is None


@pytest.mark.parametrize('translation', (1e30, -1e30, float(2**100), -float(2**100)))
def test_cancelling_translations_refuse_the_independent_complete_segment_collision(translation):
    cells = bytearray(400)
    cells[210] = 100
    outer = TransformProof('map', 'world', 1, Pose2(translation, 0., 0.), 0., 0., b'outer')
    inner = TransformProof('odom', 'map', 1, Pose2(-translation, 0., 0.), 0., .001, b'inner')
    job = request(cells, start=(.3, .45), goal=(1.7, .45), origin=(-1000., 0.), proofs=(inner, outer))
    co, si = math.cos(.0006), math.sin(.0006)
    x = co * -998.95 - si * 1.05
    inverse = (co * x + si * .45, -si * x + co * .45)
    assert -999. < inverse[0] < -998.9 and 1. < inverse[1] < 1.1
    outcome = search(job, now_ns=1000)
    assert outcome.code is Code.NOT_READY and outcome.proposal is None


def segment_distance(a, b, c, d):
    def cross(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    def point_distance(p, q, r):
        dx, dy = r[0] - q[0], r[1] - q[1]
        length = dx * dx + dy * dy
        t = max(0., min(1., ((p[0] - q[0]) * dx + (p[1] - q[1]) * dy) / length)) if length else 0.
        return math.hypot(p[0] - q[0] - t * dx, p[1] - q[1] - t * dy)

    if (cross(a, b, c) * cross(a, b, d) < 0 and cross(c, d, a) * cross(c, d, b) < 0):
        return 0.
    return min(point_distance(a, c, d), point_distance(b, c, d),
               point_distance(c, a, b), point_distance(d, a, b))


@pytest.mark.parametrize('origin', ((0., 0.), (100., -50.)))
@pytest.mark.parametrize('chained', (False, True))
@pytest.mark.parametrize('yaw', (0., .01))
def test_supported_uncertainty_preserves_routes_clear_of_full_transformed_cells(origin, chained, yaw):
    outer = TransformProof('map/1', 'world', 1, Pose2(origin[0] + .4, origin[1] - .3, .4),
                           .005, yaw, b'outer')
    inner = TransformProof('odom/1', 'map/1', 1, Pose2(.5, -.4, -.2), .005, yaw, b'inner')
    chain = (inner, outer) if chained else (outer,)
    cells = bytearray(400)
    cells[210] = 100
    job = request(cells, start=(.3, .45), goal=(1.7, .45), proofs=chain, origin=origin)
    outcome = search(job, now_ns=1000)
    assert outcome.proposal is not None
    assert search(job, now_ns=1000) == outcome
    if chained:
        reversed_job = request(cells, start=(.3, .45), goal=(1.7, .45), proofs=chain[::-1], origin=origin)
        assert search(reversed_job, now_ns=1000).proposal.points == outcome.proposal.points
    nominal = [(origin[0] + x, origin[1] + y) for x, y in ((1., 1.), (1.1, 1.), (1.1, 1.1), (1., 1.1))]
    for sign in (-1, 1):
        actual = nominal
        for proof in chain[::-1]:
            c, s = math.cos(proof.pose.yaw_rad), math.sin(proof.pose.yaw_rad)
            actual = [(c * (x - proof.pose.x_m) + s * (y - proof.pose.y_m),
                       -s * (x - proof.pose.x_m) + c * (y - proof.pose.y_m)) for x, y in actual]
        for proof in chain:
            c = math.cos(proof.pose.yaw_rad + sign * proof.yaw_error_rad)
            s = math.sin(proof.pose.yaw_rad + sign * proof.yaw_error_rad)
            actual = [(c * x - s * y + proof.pose.x_m + sign * proof.position_error_m,
                       s * x + c * y + proof.pose.y_m) for x, y in actual]
        for point in outcome.proposal.points:
            assert any((d[0] - c[0]) * (point.y_m - c[1]) -
                       (d[1] - c[1]) * (point.x_m - c[0]) < 0
                       for c, d in zip(actual, actual[1:] + actual[:1]))
        for a, b in zip(outcome.proposal.points, outcome.proposal.points[1:]):
            for c, d in zip(actual, actual[1:] + actual[:1]):
                assert segment_distance((a.x_m, a.y_m), (b.x_m, b.y_m), c, d) >= job.footprint.inflation_m


@pytest.mark.parametrize('edges', (
    (('map/1', 'other'),),
    (('map/1', 'world'), ('map/2', 'world')),
    (('map/1', 'world'), ('world', 'map/1')),
    (('map/1', 'world'), ('map/1', 'other')),
))
def test_unsupported_proof_composition_refuses(edges):
    proofs = tuple(TransformProof(a, b, 1, Pose2(0., 0., 0.), 0., .01, b'proof') for a, b in edges)
    outcome = search(request(proofs=proofs), now_ns=1000)
    assert outcome.reason == 'transform_uncertainty' and outcome.proposal is None
    assert SearchResult.read(outcome.encode()) == outcome


@pytest.mark.parametrize('pose,position,yaw', (
    (Pose2(0., 0., 0.), 0., 1000000.),
    (Pose2(0., 0., 0.), 1000000., 0.),
    (Pose2(1e308, 1e308, 1e308), 0., 1.),
))
def test_finite_extreme_transform_bounds_refuse_without_a_route(pose, position, yaw):
    proof = TransformProof('map/1', 'world', 1, pose, position, yaw, b'extreme')
    outcome = search(request(proofs=(proof,)), now_ns=1000)
    assert outcome.code is Code.NOT_READY and outcome.proposal is None


def test_yaw_bound_covers_the_complete_query_and_translated_rotation_origin():
    proof = TransformProof('map/1', 'world', 1, Pose2(0., 0., 0.), 0., .05, b'whole-query')
    assert search(request(proofs=(proof,)), now_ns=1000).proposal is not None
    assert search(request(width=100, proofs=(proof,)), now_ns=1000).proposal is None
    far_origin = replace(proof, pose=Pose2(-100., 0., 0.), yaw_error_rad=.005)
    assert search(request(proofs=(far_origin,)), now_ns=1000).proposal is None


def test_chained_correlated_uncertainties_are_added_conservatively():
    outer = TransformProof('map/1', 'world', 1, Pose2(0., 0., 0.), .05, .02, b'outer')
    inner = TransformProof('odom/1', 'map/1', 1, Pose2(0., 0., 0.), .05, .02, b'inner')
    assert search(request(proofs=(outer,)), now_ns=1000).proposal is not None
    assert search(request(proofs=(inner, outer)), now_ns=1000).proposal is None


@pytest.mark.parametrize('sign', (-1, 1))
@pytest.mark.parametrize('yaw', (0., .0001))
def test_maximum_length_rotated_chain_preserves_clear_complete_segments(sign, yaw):
    origin = (100., -50.)
    proofs = tuple(TransformProof(f'frame/{i}', 'world' if not i else f'frame/{i - 1}', 1,
        Pose2(origin[0] + .4, origin[1] - .3, .4) if not i else Pose2(sign * .02, -sign * .03, sign * .2),
        .000001, yaw, b'small-error') for i in range(64))
    cells = bytearray(400)
    cells[210] = 100
    job = request(cells, start=(.3, .45), goal=(1.7, .45), origin=origin, proofs=proofs)
    outcome = search(job, now_ns=1000)
    assert outcome.proposal is not None
    assert outcome.expanded <= job.limits.expansions
    assert len(outcome.proposal.points) <= job.limits.waypoints
    nominal = [(origin[0] + x, origin[1] + y) for x, y in ((1., 1.), (1.1, 1.), (1.1, 1.1), (1., 1.1))]
    for error_sign in (-1, 1):
        actual = nominal
        for proof in proofs:
            c, s = math.cos(proof.pose.yaw_rad), math.sin(proof.pose.yaw_rad)
            actual = [(c * (x - proof.pose.x_m) + s * (y - proof.pose.y_m),
                       -s * (x - proof.pose.x_m) + c * (y - proof.pose.y_m)) for x, y in actual]
        for proof in reversed(proofs):
            c, s = math.cos(proof.pose.yaw_rad + error_sign * yaw), math.sin(proof.pose.yaw_rad + error_sign * yaw)
            actual = [(c * x - s * y + proof.pose.x_m + error_sign * proof.position_error_m,
                       s * x + c * y + proof.pose.y_m) for x, y in actual]
        for point in outcome.proposal.points:
            assert any((d[0] - c[0]) * (point.y_m - c[1]) -
                       (d[1] - c[1]) * (point.x_m - c[0]) < 0
                       for c, d in zip(actual, actual[1:] + actual[:1]))
        for a, b in zip(outcome.proposal.points, outcome.proposal.points[1:]):
            for c, d in zip(actual, actual[1:] + actual[:1]):
                assert segment_distance((a.x_m, a.y_m), (b.x_m, b.y_m), c, d) >= job.footprint.inflation_m


@pytest.mark.parametrize('translation', (-1e308, 1e308))
@pytest.mark.parametrize('yaw', (0., math.ulp(0.), 1e-320))
def test_extreme_translations_preserve_zero_and_subnormal_error_routes(translation, yaw):
    proofs = (TransformProof('map', 'world', 1, Pose2(translation, translation, 1e308), 0., yaw, b'outer'),
              TransformProof('odom', 'map', 1, Pose2(-translation, -translation, -1e308), 0., yaw, b'inner'))
    cells = bytearray(400)
    cells[210] = 100
    job = request(cells, proofs=proofs)
    outcome = search(job, now_ns=1000)
    assert outcome.proposal is not None
    assert_clear(outcome.proposal, job)


def test_finite_chain_with_unrepresentable_displacement_refuses():
    proofs = tuple(TransformProof(f'frame/{i}', 'world' if not i else f'frame/{i - 1}', 1,
        Pose2(1e308, -1e308, 1e308), 0., 1., b'overflow') for i in range(64))
    outcome = search(request(proofs=proofs), now_ns=1000)
    assert outcome.code is Code.NOT_READY and outcome.reason == 'transform_uncertainty'
    assert outcome.proposal is None and outcome.expanded == 0


@pytest.mark.parametrize('origin', ((-1000000., -1000000.), (999744., 999744.)))
def test_complete_maximum_query_domain_drives_uncertainty_refusal(origin):
    base = request(width=256, height=256, start=(3.25, 3.25), goal=(5.75, 3.25), origin=origin,
                   limits=SearchLimits(timeout_ns=1000000000))
    captured = replace(base.captured, query=replace(base.captured.query, resolution_m=1.))
    control = replace(base, captured=captured)
    assert search(control, now_ns=1000).proposal is not None
    proof = TransformProof('map', 'world', 1, Pose2(*origin, .4), 0., .02, b'full-domain')
    captured = replace(captured, transforms=(proof,),
        identity=replace(captured.identity, transforms=proof_digest((proof,))))
    outcome = search(replace(base, captured=captured), now_ns=1000)
    assert outcome.code is Code.NOT_READY and outcome.proposal is None


@pytest.mark.parametrize('origin', ((-1000000., -1000000.), (999999., 999999.)))
def test_small_cells_at_large_origins_preserve_useful_routes(origin):
    proof = TransformProof('map', 'world', 1, Pose2(*origin, -.7), math.ulp(0.), .0001, b'small-cells')
    base = request(width=256, height=20, start=(.025, .025), goal=(.075, .025), origin=origin,
                   radius=.0001, proofs=(proof,))
    captured = replace(base.captured, query=replace(base.captured.query, resolution_m=.005))
    outcome = search(replace(base, captured=captured), now_ns=1000)
    assert outcome.proposal is not None
    assert outcome.proposal.points[0] == base.start and outcome.proposal.points[-1] == base.goal


class SleepingChild:
    def __init__(self, options):
        pass

    def __call__(self, raw):
        time.sleep(5)
        return b''


class SpinningChild:
    def __init__(self, options):
        pass

    def __call__(self, raw):
        while True:
            pass


class OversizedChild:
    def __init__(self, options):
        pass

    def __call__(self, raw):
        return b'x' * 262144


def assert_pid_absent(pid):
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_search_worker_runs_real_child_and_correlates_result(tmp_path):
    async def scenario():
        results = []
        owner = SearchWorker(results.append)
        job = request(now=time.monotonic_ns(), limits=SearchLimits(max_age_ns=10000000000))
        try:
            assert type(owner.submit(job)) is Ok
            pid = owner.inventory['pid']
            assert type(owner.submit(job)) is Ok
            assert owner.inventory['children'] == 1
            deadline = time.monotonic() + 10
            while not results and time.monotonic() < deadline:
                await asyncio.sleep(.01)
            assert len(results) == 1
            assert results[0].proposal.request_digest == job.digest
        finally:
            assert (await owner.close()).settled
        assert owner.inventory['children'] == 0
        assert owner.inventory['pid'] == pid and owner.inventory['exitcode'] is not None
        assert_pid_absent(pid)
        (tmp_path / 'process.json').write_text(json.dumps(dict(owner.inventory, pid_absent=True)))
    asyncio.run(scenario())


@pytest.mark.parametrize('factory', (SleepingChild, SpinningChild))
def test_search_worker_timeout_preserves_parent_progress_and_settles(factory, tmp_path):
    async def scenario():
        results = []
        owner = SearchWorker(results.append, limits=WorkerLimits(timeout_s=.05), factory=factory)
        ticks = 0
        try:
            assert type(owner.submit(request(now=time.monotonic_ns()))) is Ok
            pid = owner.inventory['pid']
            deadline = time.monotonic() + 10
            while not results and time.monotonic() < deadline:
                ticks += 1
                await asyncio.sleep(.005)
                assert owner.inventory['children'] <= 1
                assert owner.inventory['pid'] == pid
            assert ticks >= 3
            assert results[0].reason == 'worker_failed'
            assert owner.submit(request(now=time.monotonic_ns())).code == Code.CLOSED
        finally:
            assert (await owner.close()).settled
        assert owner.inventory['children'] == 0
        assert owner.inventory['pid'] == pid and owner.inventory['exitcode'] is not None
        assert_pid_absent(pid)
        (tmp_path / 'process.json').write_text(json.dumps(dict(owner.inventory, parent_ticks=ticks, pid_absent=True)))
    asyncio.run(scenario())


def test_search_worker_keeps_cancelled_jobs_in_bounded_inventory_until_settled(tmp_path):
    async def scenario():
        results = []
        owner = SearchWorker(results.append, limits=WorkerLimits(requests=1), factory=SleepingChild)
        job = request(now=time.monotonic_ns())
        try:
            assert type(owner.submit(job)) is Ok
            pid = owner.inventory['pid']
            assert type(owner.cancel(job.request_id)) is Ok
            assert owner.inventory['pending'] == 1
            assert owner.inventory['cancelled'] == 1
            other = replace(job, source=Identity(2, 2, 3), request_id=b'k' * 16)
            assert owner.submit(other).code == Code.FULL
        finally:
            assert (await owner.close()).settled
        assert results[0].reason == 'cancelled'
        assert owner.inventory['pending'] == 0
        assert owner.inventory['pid'] == pid and owner.inventory['exitcode'] is not None
        assert_pid_absent(pid)
        (tmp_path / 'process.json').write_text(json.dumps(dict(owner.inventory, pid_absent=True)))
    asyncio.run(scenario())


def test_search_worker_rejects_actual_hostile_reply_before_payload_buffering(tmp_path):
    async def scenario():
        results = []
        owner = SearchWorker(results.append, factory=OversizedChild)
        peak = 0
        try:
            assert type(owner.submit(request(now=time.monotonic_ns()))) is Ok
            pid = owner.inventory['pid']
            deadline = time.monotonic() + 4
            while not results and time.monotonic() < deadline:
                peak = max(peak, owner.inventory['worker']['result_bytes'])
                await asyncio.sleep(.0005)
            assert results and results[0].reason == 'worker_failed'
            assert owner.failed and owner.inventory['pid'] == pid
            assert peak <= 4
            assert owner.submit(request(now=time.monotonic_ns())).code is Code.CLOSED
        finally:
            assert (await owner.close()).settled
        assert owner.inventory['children'] == owner.inventory['pending'] == 0
        assert not owner.inventory['retiring']
        assert_pid_absent(pid)
        (tmp_path / 'process.json').write_text(json.dumps(dict(owner.inventory,
            peak_result_buffer_bytes=peak, supplied_reply_bytes=262144, pid_absent=True)))
    asyncio.run(scenario())
