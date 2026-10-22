import asyncio
from dataclasses import asdict, replace
import hashlib
import json
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace

import gtsam
import numpy as np
import pytest

from rrv2.mapping.graph import Anchor, Constraint, Node, Snapshot
from rrv2.mapping.shared import SharedMaps
from rrv2.mapping.shared_values import Alignment, Source
from rrv2.protocol.types import Error, Ok, Code
from rrv2.runtime.server import DEMO_TOKEN
from rrv2.simulation.robot import SimRobot, demo_profiles
from rrv2.storage.codec import decode, encode
from rrv2.storage.coverage import Pending as SourcePending
from rrv2.storage.store import HistoryReader
from test_shared_maps import cell, event, membership, observation, until, workspace
from test_shared_parent_progress import pending

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'control'))
from test_client_api import Rig, TOKEN

COV = ((.0001, .00002, 0.), (.00002, .0004, .00001), (0., .00001, .0001))


def save(name, value):
    output = os.environ.get('RRV2_GATE_OUTPUT')
    if output:
        (Path(output) / name).write_text(json.dumps(value, indent=2, default=str))


async def accepted(call, deadline):
    while time.monotonic() < deadline:
        result = call()
        if type(result) is Ok:
            return result
        assert result == Error(Code.NOT_READY), result
        await asyncio.sleep(.01)
    raise AssertionError('public source response deadline exhausted')


@pytest.mark.parametrize('robots', [4, 8, 16])
@pytest.mark.parametrize('continuous', [False, True], ids=['eight_rounds', 'continuous'])
def test_single_recorder_live_graph(tmp_path, monkeypatch, robots, continuous):
    monkeypatch.setenv('RRV2_CLIENT_API', '1')
    monkeypatch.setenv('RRV2_CLIENT_TOKEN', TOKEN)
    monkeypatch.setenv('RRV2_CLIENT_PORT', '0')

    async def scenario():
        rig = Rig(tmp_path / 'capture')
        recorder = rig.server.recorder
        receipts, publications, stops, requests = [], [], [], []
        original_submit = recorder.submit
        shared = None
        def submit(value, callback=None, **options):
            record = dict(at=time.monotonic(), kind=value['kind'],
                          request_sha256=hashlib.sha256(encode(value, 4 * 1024 * 1024, 32768)).hexdigest(),
                          phase=None if shared is None else shared.phase,
                          pending_sources=sum(item.source for item in recorder.pending.values()))
            if value['kind'] in ('shared_revision', 'history_barrier'):
                record['request'] = value
                if shared is not None:
                    record['current_workspace'] = asdict(shared.workspace)
                requests.append(record)
            def received(result):
                record.update(received_at=time.monotonic(), receipt=result)
                if callback is not None:
                    callback(result)
            result = original_submit(value, received, **options)
            record['admission'] = result
            return result
        recorder.submit = submit
        async def insert(value, sequence, robot):
            future = asyncio.get_running_loop().create_future()
            ticket = recorder.submit(value, future.set_result)
            assert type(ticket) is Ok, ticket
            record = dict(sequence=sequence, robot=robot, ticket=ticket.value,
                          admitted_at=time.monotonic(), pending_sources=sum(p.source for p in recorder.pending.values()),
                          phase=None if shared is None else shared.phase,
                          publications=0 if shared is None else shared.publications,
                          input_sha256=hashlib.sha256(encode(value)).hexdigest())
            receipts.append(record)
            receipt = await asyncio.wait_for(future, 2)
            record.update(received_at=time.monotonic(), receipt=receipt)
            assert receipt['status'] == 'ok' and receipt['inserted'], receipt
            return receipt['ordinal']
        robot_task = public_task = None
        public_graphs = []
        public_attempts = []
        async def observe_graph():
            while True:
                if shared.published is not None and shared.published.graph:
                    result = shared.graph_catalog()
                    current = dict(phase=shared.phase, dirty=shared.dirty, result=repr(result),
                                   revision=shared.published.number)
                    if not public_attempts or current != public_attempts[-1]['state']:
                        public_attempts.append(dict(at=time.monotonic(), state=current))
                    if type(result) is Ok:
                        public_graphs.append(dict(at=time.monotonic(), catalog=result.value,
                                                  number=shared.published.number))
                await asyncio.sleep(.005)
        try:
            assert type(await recorder.astart()) is Ok
            for robot in range(1, robots + 1):
                watermark = await insert(event(replace(observation(1, robot), pose=(.025, .025, 0.))), 1, robot)
            source = Source('live', str(recorder.path), recorder.coverage.head.source, watermark)
            selection = workspace(tmp_path, (source,), transforms=tuple(
                Alignment(robot, f'odom/r{robot}', 'relative/study', (0., (robot - 1) * .4, 0.), 'synthetic')
                for robot in range(1, robots + 1)))
            shared = rig.server.shared_maps = SharedMaps(recorder, selection)
            await rig.start()
            robot = SimRobot(2, demo_profiles(2)['000000000002'], DEMO_TOKEN)
            robot_task = asyncio.create_task(robot.run('127.0.0.1', rig.server.port))
            await until(lambda: len(rig.server.sessions) == 2 and all(s.state for s in rig.server.sessions.values()))
            client = await rig.client()
            original = await until(lambda: shared.published if shared.published and shared.phase == 'idle' and not shared.dirty else None)
            assert original.membership_count == robots
            nodes = tuple(Node(*node) for node in original.nodes)
            by_robot = {node.robot: node for node in nodes}
            first = by_robot[1]
            snapshot = Snapshot(original.graph_source, shared.generation, nodes, tuple(
                Constraint(f'edge{robot}', first.key, by_robot[robot].key, first.revision,
                           by_robot[robot].revision, (0., 0., 0.), COV, 'synthetic', kind='odometry')
                for robot in range(2, robots + 1)), (
                Anchor(first.key, selection.frame, (0., 0., 0.), COV, 'synthetic', 'synthetic'),))
            assert await accepted(lambda: shared.optimize(snapshot), time.monotonic() + 15) == Ok(None)
            await until(lambda: shared.query_lease is None)
            started = time.monotonic()
            producer_deadline = started + 30
            public_task = asyncio.create_task(observe_graph())
            sequence = 2
            graph_time = None
            while sequence <= 9 or continuous and (not public_graphs or not any(
                    row['received_at'] > public_graphs[0]['at'] for row in receipts)):
                assert time.monotonic() < producer_deadline, shared.inventory
                for robot in range(1, robots + 1):
                    watermark = await insert(event(observation(sequence, robot, x=sequence * .05)), sequence, robot)
                    assert shared.notice(source.name, watermark) == Ok(None)
                await asyncio.sleep(.1)
                if shared.published and shared.published.graph:
                    graph_time = graph_time or time.monotonic()
                    publications.append(dict(at=time.monotonic(), number=shared.published.number,
                        membership=shared.published.membership_count, sources=shared.published.sources,
                        graph_sha256=hashlib.sha256(shared.published.graph).hexdigest(),
                        writer_state=recorder.coverage.state, writer_closed=recorder.closed))
                assert shared.inventory['children'] <= 1
                before = [s.packets for s in rig.server.sessions.values()]
                start = time.monotonic()
                assert await client.stop(1) == Ok(None)
                await until(lambda: all(not s.pending for s in rig.server.sessions.values()), 1)
                await until(lambda: all(s.packets > count for s, count in zip(rig.server.sessions.values(), before)), 1)
                stops.append(time.monotonic() - start)
                assert type(await client.list_robots()) is Ok
                sequence += 1
            producer_finished = time.monotonic()
            expected = robots * (sequence - 1)
            final = await until(lambda: shared.published if shared.published and shared.published.membership_count == expected else None, 20)
            evidence = decode(final.graph)
            save('result.json', dict(robots=robots, continuous=continuous, rounds=sequence - 2,
                graph_time=graph_time, producer_finished=producer_finished, publications=publications,
                public_graphs=public_graphs,
                failures=shared.failures, inventory=shared.inventory, final=asdict(final),
                pending_sources=sum(p.source for p in recorder.pending.values()), stops=stops))
            assert final.graph
            assert shared.failures == 0, shared.inventory
            identities = {}
            for request in requests:
                if request['kind'] == 'shared_revision':
                    number = request['request']['revision']['number']
                    identities.setdefault(number, set()).add(request['request_sha256'])
                    assert [s['watermark'] for s in request['request']['workspace']['sources']] == [s[2] for s in request['request']['revision']['sources']]
            assert all(len(values) == 1 for values in identities.values())
            assert len(receipts) == expected
            assert any(row['phase'] != 'idle' for row in receipts if row['sequence'] > 1)
            assert publications, 'no nonempty new graph became visible during acquisition'
            assert any(item['at'] < producer_finished for item in public_graphs), 'no public graph authority during acquisition'
            assert any(row['received_at'] > public_graphs[0]['at'] and row['receipt']['inserted'] for row in receipts)
            assert any(row['received_at'] > graph_time and row['receipt']['inserted'] for row in receipts)
            assert all(not item['writer_closed'] and item['writer_state'] == 'healthy' for item in publications)
            assert cell(final, .5, .4) == 255
            assert len(evidence['result']['poses']) == robots
            assert evidence['snapshot']['source'] == snapshot.source
            assert len(membership(selection, final)) == expected
            assert len({member[0] for member in membership(selection, final)}) == expected
        finally:
            if public_task is not None:
                public_task.cancel()
                await asyncio.gather(public_task, return_exceptions=True)
            save('public_graphs.json', public_graphs)
            save('public_attempts.json', public_attempts)
            if rig.tasks:
                await rig.close()
            else:
                await recorder.aclose()
            if robot_task is not None:
                robot_task.cancel()
                await asyncio.gather(robot_task, return_exceptions=True)
            save('receipts.json', receipts)
            save('requests.json', requests)
            save('close.json', dict(result=rig.server.close_result if rig.tasks else None,
                coverage=recorder.coverage.state, loss=recorder.admission_loss,
                dropped=recorder.dropped, pending=len(recorder.pending)))
            with HistoryReader(recorder.path) as reader:
                save('final_source.json', dict(completeness=reader.completeness, watermark=reader.watermark, source_watermark=reader.source_watermark))
                assert reader.completeness == dict(state='complete', admission_loss=0, writer_loss=0)
            assert recorder.coverage.state == 'sealed'
            assert recorder.admission_loss == recorder.dropped == 0
    asyncio.run(scenario())


def test_advanced_notice_keeps_publication_request_fixed(pending):
    owner = pending.owner
    request = encode(owner.recorder.calls[-1][0], 4 * 1024 * 1024, 32768)
    for watermark in (2, 4, 8):
        assert owner.notice('source', watermark) == Ok(None)
        owner.recorder.calls[-1][1](dict(status='ok', progress=True))
        assert encode(owner.recorder.calls[-1][0], 4 * 1024 * 1024, 32768) == request
        assert owner.workspace.sources[0].watermark == watermark
        assert owner.dirty
    pending.assert_no_authority()


@pytest.mark.parametrize('pending', ['revision'], indirect=True)
@pytest.mark.parametrize('committed', [False, True])
@pytest.mark.parametrize('outcome', ['append', 'mutation', 'replacement', 'expiry', 'retire'])
def test_commit_receipt_waits_for_source_settlement(pending, committed, outcome, tmp_path):
    owner = pending.owner
    callback = owner.recorder.calls[-1][1]
    original = encode(owner.recorder.calls[-1][0], 4 * 1024 * 1024, 32768)
    owner.recorder.coverage.pending[99] = SourcePending(None, True, 'observation')
    receipt = dict(status='ok', progress=True, committed=committed,
                   digest=pending.revision.digest,
                   prefixes=tuple(prefix.value() for prefix in owner.prefixes))
    callback(receipt)
    assert owner.commit_receipt is not None
    asyncio.run(owner._tick())
    assert len(owner.recorder.calls) == 1 and owner.failures == 0
    assert owner.commit_started == 100.
    pending.assert_no_authority()

    if outcome == 'mutation':
        owner.recorder.coverage.received(dict(healthy=True, prefix=replace(
            owner.recorder.coverage.head, mutation=1).value()))
    elif outcome == 'replacement':
        source = tmp_path / 'source'
        source.rename(tmp_path / 'old-source')
        source.mkdir()
    elif outcome == 'expiry':
        pending.clock[0] = 130.000001
    elif outcome == 'retire':
        owner.retire()
        assert owner.commit_receipt is None
        callback(receipt)
        assert len(owner.recorder.calls) == 1
        return
    if outcome != 'expiry':
        owner.recorder.coverage.pending.clear()
    if outcome == 'append':
        owner.recorder.coverage.received(dict(healthy=True, prefix=replace(
            owner.recorder.coverage.head, through=2).value()))
    asyncio.run(owner._tick())
    assert owner.commit_receipt is None
    assert owner.commit_started == 100.
    if outcome == 'append':
        assert len(owner.recorder.calls) == 2
        assert encode(owner.recorder.calls[-1][0], 4 * 1024 * 1024, 32768) == original
        owner.recorder.calls[-1][1](dict(receipt, progress=False))
        assert owner.phase == 'published'
    else:
        assert len(owner.recorder.calls) == 1
        assert owner.phase in ('aborting', 'commit_timeout')
        if committed:
            assert owner.reconcile_needed
    pending.assert_no_authority()


@pytest.mark.parametrize('pending', ['revision'], indirect=True)
def test_commit_wait_preserves_query_retirement_priority(pending, monkeypatch):
    owner = pending.owner
    owner.recorder.coverage.pending[99] = SourcePending(None, True, 'observation')
    owner.recorder.calls[-1][1](dict(status='ok', progress=True))
    saved = owner.commit_receipt
    cancelled = []
    lease = SimpleNamespace(child_pending=False, cancel=lambda: cancelled.append(True))
    owner.query_lease = lease
    monkeypatch.setattr(owner, '_lease_current', lambda value: False)
    def release(value):
        assert value is lease
        owner.query_lease = None
    monkeypatch.setattr(owner, '_query_step', release)
    asyncio.run(owner._tick())
    assert cancelled and owner.query_lease is None
    assert owner.commit_receipt is saved and len(owner.recorder.calls) == 1


@pytest.mark.parametrize('pending', ['revision'], indirect=True)
@pytest.mark.parametrize('stale', [False, True])
def test_publication_gives_one_query_turn_before_dirty_rebuild(pending, monkeypatch, stale):
    from rrv2.mapping import shared as module
    owner = pending.owner
    owner._publish(pending.revision, owner.dependencies)
    assert owner.publications == 1
    owner.phase, owner.dirty = 'idle', True
    owner.graph_request = ('graph', pending.revision.number)
    owner.graph_deadline = 130.
    calls = []
    lease = object()
    monkeypatch.setattr(module, 'QueryLease', lambda *args: lease)
    def queried(value):
        assert value is lease
        calls.append(value)
        owner.query_lease = None
    monkeypatch.setattr(owner, '_query_step', queried)
    if stale:
        owner.recorder.coverage.head = replace(owner.recorder.coverage.head, epoch='c' * 32)
    asyncio.run(owner._tick())
    assert len(calls) == (0 if stale else 1)
    assert not owner.query_turn
    if stale:
        assert owner.graph_request is None and owner.error == 'source_manifest_unavailable'
    else:
        asyncio.run(owner._tick())
        assert len(calls) == 1 and owner.phase == 'aborting'


@pytest.mark.parametrize('pending', ['revision'], indirect=True)
def test_new_publication_retires_queued_graph_request_for_previous_revision(pending):
    owner = pending.owner
    owner._publish(pending.revision, owner.dependencies)
    owner.graph_request = ('graph', pending.revision.number)
    owner.graph_deadline = 130.
    newer = replace(pending.revision, number=pending.revision.number + 1)
    owner._publish(newer, owner.dependencies)
    assert owner.published is newer and owner.previous is pending.revision
    assert owner.graph_request is None and owner.graph_deadline == 130.
    assert owner.query_turn


@pytest.mark.parametrize('pending', ['revision'], indirect=True)
@pytest.mark.parametrize('expired', [False, True])
def test_initial_raw_source_commit_waits_without_admission_or_new_deadline(pending, expired):
    owner = pending.owner
    owner.dependencies = ()
    owner.recorder.calls.clear()
    owner.recorder.coverage.pending[99] = SourcePending(None, True, 'observation')
    pending.start()
    assert owner.commit_receipt is not None and owner.commit_receipt[0] is None
    asyncio.run(owner._tick())
    assert owner.recorder.calls == [] and owner.commit_started == 100.
    if expired:
        pending.clock[0] = 130.000001
    else:
        owner.recorder.coverage.pending.clear()
    asyncio.run(owner._tick())
    assert owner.commit_receipt is None
    assert owner.commit_started == 100.
    if expired:
        assert owner.recorder.calls == [] and owner.phase == 'aborting'
        assert owner.error == 'commit_deadline'
    else:
        assert len(owner.recorder.calls) == 1
        assert owner.recorder.calls[0][0]['deadline'] == 130.
    pending.assert_no_authority()


def test_previous_active_revision_occupancy_survives_publication(tmp_path):
    from rrv2.protocol.map_query import Query
    from rrv2.storage.recorder import Recorder

    async def scenario():
        recorder = Recorder(tmp_path / 'capture')
        shared = None
        async def insert(sequence):
            future = asyncio.get_running_loop().create_future()
            assert type(recorder.submit(event(observation(sequence)), future.set_result)) is Ok
            receipt = await asyncio.wait_for(future, 2)
            assert receipt['status'] == 'ok' and receipt['inserted']
            return receipt['ordinal']
        try:
            assert type(await recorder.astart()) is Ok
            watermark = await insert(1)
            source = Source('live', str(recorder.path), recorder.coverage.head.source, watermark)
            shared = SharedMaps(recorder, workspace(tmp_path, (source,)))
            shared.start()
            first = await until(lambda: shared.published if shared.phase == 'idle' else None)
            watermark = await insert(2)
            assert shared.notice('live', watermark) == Ok(None)
            await until(lambda: shared.phase == 'building')
            assert shared.graph_catalog() == Error(Code.NOT_READY)
            query = Query(first.frame, first.number, *first.region)
            assert shared.query('occupancy', '000000000001', query) == Error(Code.NOT_READY)
            latest = await until(lambda: shared.published if shared.published.membership_count == 2 else None)
            assert shared.previous is first and latest is not first
            assert shared.graph_request is None
            answer = await accepted(lambda: shared.query('occupancy', '000000000001', query),
                                    time.monotonic() + 2)
            assert answer.value.cells == first.occupancy
            assert recorder.coverage.accepts(shared.grants[first.number][1][0])
        finally:
            if shared is not None:
                assert (await shared.close()).settled
            closed = await recorder.aclose()
            assert closed.settled and recorder.coverage.state == 'sealed'
            assert recorder.admission_loss == recorder.dropped == 0
    asyncio.run(scenario())


@pytest.mark.parametrize('pending', ['revision'], indirect=True)
@pytest.mark.parametrize('outcome', ['append', 'expiry', 'mutation', 'close'])
def test_pending_query_keeps_original_opportunity(pending, monkeypatch, outcome):
    from rrv2.mapping import shared as module
    owner = pending.owner
    owner._publish(pending.revision, owner.dependencies)
    owner.phase, owner.dirty = 'idle', True
    owner.graph_request = ('graph', pending.revision.number)
    owner.graph_deadline = 130.
    owner.recorder.coverage.pending[99] = SourcePending(None, True, 'observation')
    calls = []
    lease = object()
    monkeypatch.setattr(module, 'QueryLease', lambda *args: lease)
    monkeypatch.setattr(owner, '_query_step', lambda value: calls.append(value))
    for now in (100., 110., 129.):
        pending.clock[0] = now
        asyncio.run(owner._tick())
        assert owner.graph_request == ('graph', pending.revision.number)
        assert owner.graph_deadline == 130. and not calls
        assert owner.graph_catalog() == Error(Code.NOT_READY)
    if outcome == 'close':
        assert asyncio.run(owner.close()).settled
        assert owner.closed and not owner.worker.process.exitcode
        return
    if outcome == 'expiry':
        pending.clock[0] = 130.
    elif outcome == 'mutation':
        owner.recorder.coverage.head = replace(owner.recorder.coverage.head, mutation=1)
    else:
        owner.recorder.coverage.pending.clear()
    asyncio.run(owner._tick())
    assert owner.graph_deadline == 130. and not owner.query_turn
    if outcome == 'append':
        assert calls == [lease]
    else:
        assert not calls and owner.graph_request is None
        asyncio.run(owner._tick())
        assert owner.phase == 'aborting'


def test_actual_pending_source_preserves_public_query_then_rebuild(tmp_path):
    from rrv2.storage.recorder import Recorder

    async def scenario():
        recorder = Recorder(tmp_path / 'capture')
        shared = None
        try:
            assert type(await recorder.astart()) is Ok
            future = asyncio.get_running_loop().create_future()
            assert type(recorder.submit(event(observation(1)), future.set_result)) is Ok
            first_receipt = await asyncio.wait_for(future, 2)
            source = Source('live', str(recorder.path), recorder.coverage.head.source, first_receipt['ordinal'])
            shared = SharedMaps(recorder, workspace(tmp_path, (source,)))
            shared.start()
            first = await until(lambda: shared.published if shared.phase == 'idle' and shared.worker.ready
                and shared.job is None and not shared.reconcile_needed and not shared.reconcile_pending else None)
            shared.task.cancel()
            await shared.task
            shared.task = None
            assert shared.graph_catalog() == Error(Code.NOT_READY)
            deadline = shared.graph_deadline
            future = asyncio.get_running_loop().create_future()
            ticket = recorder.submit(event(observation(2, x=.1)), future.set_result)
            assert type(ticket) is Ok
            assert recorder.pending[ticket.value].source
            prefix = shared.grants[first.number][1][0]
            assert recorder.coverage.matches(prefix) and not recorder.coverage.accepts(prefix)
            shared.dirty = True
            assert shared.worker.ready and shared.job is None
            assert not shared.reconcile_needed and not shared.reconcile_pending
            await shared._tick()
            assert shared.graph_request == ('graph', first.number)
            assert shared.query_lease is None and shared.query_turn
            receipt = await asyncio.wait_for(future, 2)
            assert receipt['status'] == 'ok' and receipt['inserted']
            assert shared.notice('live', receipt['ordinal']) == Ok(None)
            shared.start()
            answer = await accepted(shared.graph_catalog, time.monotonic() + 2)
            assert answer.value['source'] == first.graph_source
            assert shared.graph_deadline == deadline
            final = await until(lambda: shared.published if shared.published.membership_count == 2 else None)
            assert len(membership(shared.workspace, final)) == 2
        finally:
            if shared is not None:
                assert (await shared.close()).settled
            assert (await recorder.aclose()).settled
            assert recorder.coverage.state == 'sealed'
            assert recorder.admission_loss == recorder.dropped == 0
    asyncio.run(scenario())


def test_changed_graph_nodes_refresh_attempt_and_publish_all_640_members(tmp_path, monkeypatch):
    from rrv2.storage.recorder import Recorder

    async def scenario():
        recorder = Recorder(tmp_path / 'capture')
        shared = None
        inputs, rejections = [], []
        async def insert(sequence, robot):
            future = asyncio.get_running_loop().create_future()
            assert type(recorder.submit(event(observation(sequence, robot, x=sequence * .05)), future.set_result)) is Ok
            receipt = await asyncio.wait_for(future, 2)
            assert receipt['status'] == 'ok' and receipt['inserted']
            return receipt['ordinal']
        try:
            assert type(await recorder.astart()) is Ok
            for robot in range(1, 17):
                watermark = await insert(1, robot)
            source = Source('live', str(recorder.path), recorder.coverage.head.source, watermark)
            selection = workspace(tmp_path, (source,), transforms=tuple(
                Alignment(robot, f'odom/r{robot}', 'relative/study', (0., 0., 0.), 'synthetic')
                for robot in range(1, 17)))
            shared = SharedMaps(recorder, selection)
            submit, received = shared._submit, shared._received
            def record_submit(kind, **value):
                if kind in ('validate', 'select', 'begin'):
                    inputs.append((kind, value['workspace']['graph_plan'], shared.generation))
                return submit(kind, **value)
            def record_received(raw, sender=None):
                result = decode(raw, 4 * 1024 * 1024, 32768)
                if result.get('reason') == 'graph_node_set_changed':
                    rejections.append((len(inputs), shared.generation, shared.attempt.workspace.graph_plan))
                return received(raw, sender)
            monkeypatch.setattr(shared, '_submit', record_submit)
            monkeypatch.setattr(shared, '_received', record_received)
            shared.start()
            first = await until(lambda: shared.published if shared.phase == 'idle' else None)
            nodes = tuple(Node(*node) for node in first.nodes)
            anchor = nodes[0]
            snapshot = Snapshot(first.graph_source, shared.generation, nodes, tuple(
                Constraint(f'edge{i}', anchor.key, node.key, anchor.revision, node.revision,
                           (0., 0., 0.), COV, 'synthetic', kind='odometry')
                for i, node in enumerate(nodes[1:])), (
                Anchor(anchor.key, selection.frame, (0., 0., 0.), COV, 'synthetic', 'synthetic'),))
            assert await accepted(lambda: shared.optimize(snapshot), time.monotonic() + 15) == Ok(None)
            graph = await until(lambda: shared.published if shared.published.graph and not shared.dirty and shared.phase == 'idle' else None)
            assert graph.membership_count == 16
            shared.task.cancel()
            await shared.task
            shared.task = None
            for sequence in range(2, 41):
                for robot in range(1, 17):
                    watermark = await insert(sequence, robot)
            assert shared.notice('live', watermark) == Ok(None)
            shared.start()
            await until(lambda: rejections, 20)
            index, generation, rejected = rejections[0]
            assert rejected
            final = await until(lambda: shared.published if shared.published.membership_count == 640 else None, 20)
            later = inputs[index:]
            assert {kind for kind, _, _ in later} == {'validate', 'select', 'begin'}
            assert all(not plan and current == generation + 1 for _, plan, current in later)
            assert final.graph == b'' and shared.workspace.graph_plan == b''
            assert ('graph_unresolved', 'graph_node_set_changed') in final.diagnostics
            assert len(membership(shared.workspace, final)) == 640
            assert shared.failures == 1 and len(rejections) == 1
            save('fallback.json', dict(members=final.membership_count, rejections=len(rejections),
                later=[(kind, len(plan), current) for kind, plan, current in later]))
        finally:
            if shared is not None:
                assert (await shared.close()).settled
            assert (await recorder.aclose()).settled
            assert recorder.coverage.state == 'sealed'
            assert recorder.admission_loss == recorder.dropped == 0
    asyncio.run(scenario())
