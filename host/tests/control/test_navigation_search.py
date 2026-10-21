from dataclasses import replace
import asyncio
import hashlib
import json
import math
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
            radius=.01, conflicts=None, proofs=(), now=1000, limits=SearchLimits()):
    raw = bytes(width * height) if cells is None else bytes(cells)
    manifest = b'synthetic historical manifest with explicit test bounds'
    identity = MapIdentity('test', 1, b's' * 32, hashlib.sha256(manifest).digest(), proof_digest(proofs))
    captured = CapturedMap(identity, Query('world', 1, 0., 0., width, height, .1), raw,
        bytes(width * height) if conflicts is None else bytes(conflicts), manifest, proofs)
    origin = OriginScope(b'r' * 16, 1, 3, 2, 1, Revision(1, 1, b'h' * 32))
    return SearchRequest(b'j' * 16, Identity(1, 2, 3), origin, b'c' * 32, captured,
        Pose2(*start, 0.), Pose2(*goal, 0.), FootprintPolicy(radius, 0., 0., 0., b'p' * 32), now, limits)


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
        (tmp_path / 'process.json').write_text(json.dumps(owner.inventory))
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
        (tmp_path / 'process.json').write_text(json.dumps(dict(owner.inventory, parent_ticks=ticks)))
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
        (tmp_path / 'process.json').write_text(json.dumps(owner.inventory))
    asyncio.run(scenario())
