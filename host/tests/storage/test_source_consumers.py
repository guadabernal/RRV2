from dataclasses import asdict, replace
import asyncio
import json
import multiprocessing.process
import os
from collections import deque
from types import SimpleNamespace
import time

import pytest

from rrv2.mapping.fusion import Build
from rrv2.mapping.shared_values import Alignment, Limits, Source, Workspace
from rrv2.storage.codec import decode, encode
from rrv2.storage.shared import SharedStore
from rrv2.storage.store import DurableStore, StoreWorker
from test_committed_publication import charged_work


class LocalTransport:
    def __init__(self, owner, callback, *, incarnation=b'i' * 16):
        self.owner, self.result = owner, callback
        self.source_incarnation = incarnation
        self.queue = deque()
        self.ready = True
        self.failed = self.retired = False
        self.process = SimpleNamespace(exitcode=None, pid=123)

    def submit(self, raw):
        from rrv2.protocol.types import Ok
        self.queue.append((raw, None))
        return Ok(None)

    def submit_source(self, raw, binding):
        from rrv2.protocol.types import Ok
        self.queue.append((raw, binding))
        return Ok(None)

    def pump(self, work=None):
        if not self.queue:
            return
        raw, binding = self.queue.popleft()
        if binding is None:
            result = self.owner(raw)
        else:
            proof = self.owner.query_authority
            action = lambda: self.owner.source_call(raw, binding, self.source_incarnation)
            if work is not None and (proof is None or proof.state != 'complete'):
                result = work.run('conditional_child_source', action)
                assert self.owner.last_source_budget.used >= work.requests[-1]['total']
            else:
                result = action()
            proof = self.owner.query_authority
            assert proof is None or not proof.locks and (proof.db is None or not proof.db.in_transaction)
        self.result(result)


def local_shared(tmp_path, count, candidate=None):
    from rrv2.mapping.shared import SharedMaps, SharedWorker
    from rrv2.storage.recorder import Recorder
    workspace, revision = built(tmp_path, count) if candidate is None else candidate
    owner = StoreWorker(dict(directory=tmp_path / 'current'))
    owner.shared = SharedStore(workspace.directory, owner.store.quota)
    result = request(owner, dict(kind='shared_revision', directory=workspace.directory,
        workspace=asdict(workspace), revision=asdict(revision), deadline=time.monotonic() + 30))
    assert result['committed'] and not result.get('progress')
    recorder = Recorder(tmp_path / 'recorder')
    recorder.count = owner.last_ticket
    recorder.worker = LocalTransport(owner, recorder._received)
    recorder._begin_open()
    recorder.worker.pump()
    shared = SharedMaps(recorder, workspace)
    child = SharedWorker(dict(limits=asdict(Limits())))
    child.revisions[revision.number] = revision
    shared.worker = LocalTransport(child, None)
    shared.worker.result = lambda raw, worker=shared.worker: shared._received(raw, worker)
    shared.phase, shared.dirty = 'idle', False
    shared.reconcile_needed = False
    shared._publish(revision)
    return owner, recorder, shared, child


async def source_ready(shared, recorder, work):
    for _ in range(1024):
        lease = shared.query_lease
        if lease is not None and lease.state == 'ready':
            return lease
        if lease is not None and lease.state in ('acquiring', 'draining'):
            work.run('parent_source_' + lease.state, lambda: shared._query_step(lease))
            assert lease.budget.used >= work.requests[-1]['total']
        else:
            await shared._tick()
        recorder.worker.pump()
        shared.worker.pump(work)
    pytest.fail('source query did not finish within finite phase allowance')


@pytest.mark.parametrize('count', (1, 16))
def test_actual_parent_cache_query_holds_sources_and_orders_writer_barrier(tmp_path, monkeypatch, count):
    from rrv2.protocol.map_query import Query
    from rrv2.protocol.types import Code, Error, Ok
    work = charged_work(monkeypatch)
    owner, recorder, shared, child = local_shared(tmp_path, count)
    prepared = request(owner, dict(kind='shared_prepare', directory=shared.workspace.directory,
                                  attempt='a' * 32, dependencies=()))
    recorder.count = owner.last_ticket
    publication = prepared['publication']
    query = Query(shared.published.frame, shared.published.number, 0., 0., 1, 1, .05)
    async def scenario():
        assert type(recorder.submit(dict(kind='shared_abandon', directory=shared.workspace.directory,
                                        attempt=publication['attempt']))) is Ok
        assert shared.query('occupancy', '000000000001', query) == Error(Code.NOT_READY)
        await shared._tick()
        lease = shared.query_lease
        assert lease.state == 'barrier' and not lease.sources.locks
        recorder.worker.pump()
        assert owner.shared.db.execute('SELECT state FROM shared_attempts WHERE id=?',
            (publication['attempt']['attempt'],)).fetchone() == ('abandoned',)
        assert lease.state == 'barrier' and not lease.sources.locks
        recorder.worker.pump()
        assert lease.state == 'acquiring'
        lease = await source_ready(shared, recorder, work)
        assert len(lease.sources.locks) == count and child.query_authority is None
        with pytest.raises(BlockingIOError):
            DurableStore(shared.workspace.sources[0].directory)
        answer = shared.query('occupancy', '000000000001', query)
        assert type(answer) is Ok and answer.value.cells == shared.published.occupancy
        assert lease.state == 'draining' and len(lease.sources.locks) == count
        while shared.query_lease is not None:
            work.run('parent_release', lambda: shared._query_step(lease))
            assert lease.budget.used >= work.requests[-1]['total']
        assert not lease.sources.locks and lease.sources.db is None
        assert shared.query('occupancy', '000000000001', query) == Error(Code.NOT_READY)
        second = await source_ready(shared, recorder, work)
        assert second.operation != lease.operation and second.deadline > lease.deadline
        assert type(shared.query('occupancy', '000000000001', query)) is Ok
        while shared.query_lease is not None:
            work.run('parent_cached_release', lambda: shared._query_step(second))
        assert decode(child(encode(dict(kind='query', number=query.revision,
            query_kind='occupancy', request=asdict(query)))))['status'] == 'failed'
    try:
        asyncio.run(scenario())
    finally:
        work.save(tmp_path / 'query-work.json')
        if child.query_authority is not None:
            from rrv2.storage.accounting import Budget
            child.query_authority.cancel()
            child.query_authority.drain(Budget())
        if shared.query_lease is not None:
            shared.job = None
            shared.query_lease.child_pending = False
            shared.query_lease.cancel()
            for _ in range(4):
                if shared.query_lease is None:
                    break
                shared._query_step(shared.query_lease)
            assert shared.query_lease is None
        owner.shared.close()
        owner.store.close()


def test_initial_publication_through_queued_actual_workers(tmp_path, monkeypatch):
    import traceback
    from test_historical_work_bounds import Work
    from rrv2.mapping.shared import SharedMaps, SharedWorker
    from rrv2.storage import shared as storage_shared
    from rrv2.storage.recorder import Recorder
    workspace, _ = built(tmp_path)
    owner = StoreWorker(dict(directory=tmp_path / 'current'))
    recorder = Recorder(tmp_path / 'recorder')
    recorder.worker = LocalTransport(owner, recorder._received)
    recorder._begin_open()
    recorder.worker.pump()
    shared = SharedMaps(recorder, workspace)
    child = SharedWorker(dict(limits=asdict(Limits())))
    shared.worker = LocalTransport(child, None)
    shared.worker.result = lambda raw, worker=shared.worker: shared._received(raw, worker)
    original = storage_shared.commit_revision
    failures = []
    def commit(*args, **kwargs):
        try:
            return original(*args, **kwargs)
        except Exception:
            failures.append(traceback.format_exc())
            raise
    monkeypatch.setattr(storage_shared, 'commit_revision', commit)
    work = Work(monkeypatch, source_io=True)
    async def scenario():
        for _ in range(1024):
            await shared._tick()
            if recorder.worker.queue:
                recorder.worker.pump()
                assert owner.last_budget.used >= work.requests[-1]['total']
            shared.worker.pump()
            if shared.published is not None:
                return
            assert shared.error is None, '\n'.join(failures) or shared.error
        pytest.fail('initial publication exceeded finite phase allowance')
    try:
        asyncio.run(scenario())
    finally:
        (tmp_path / 'writer-errors.json').write_text(json.dumps(failures))
        work.save(tmp_path / 'initial-publication-work.json')
        if owner.shared is not None:
            owner.shared.close()
        owner.store.close()


def test_spawned_private_query_rejects_dead_incarnation_and_reproves_cache(tmp_path, monkeypatch):
    from rrv2.mapping.shared import SharedMaps
    from rrv2.protocol.map_query import Query
    from rrv2.protocol.types import Code, Error, Ok
    from rrv2.storage.recorder import Recorder
    from test_shared_maps import until
    workspace, _ = built(tmp_path)
    events = deque(maxlen=128)
    mapped = SharedMaps._received
    captured = Recorder._received
    def mapped_result(owner, raw, sender=None):
        reply = decode(raw, 1024 * 1024, 32768)
        kind = None if owner.job is None else owner.job[0]
        result = mapped(owner, raw, sender)
        events.append(dict(owner='shared', kind=kind, status=reply.get('status'),
                           phase=owner.phase, error=owner.error, value=repr(reply.get('value'))[:256]))
        return result
    def captured_result(owner, raw):
        reply = decode(raw, 1024 * 1024, 32768)
        pending = owner.pending.get(reply['ticket'])
        result = captured(owner, raw)
        events.append(dict(owner='writer', kind=None if pending is None else pending.kind,
                           status=reply.get('status'), progress=reply.get('progress')))
        return result
    monkeypatch.setattr(SharedMaps, '_received', mapped_result)
    monkeypatch.setattr(Recorder, '_received', captured_result)
    starts = []
    registry = tmp_path.parent / 'process-starts'
    registry.mkdir(exist_ok=True)
    original = multiprocessing.process.BaseProcess.start
    def started(process):
        result = original(process)
        starts.append(process)
        (registry / (str(process.pid) + '.json')).write_text(json.dumps(dict(pid=process.pid)))
        return result
    monkeypatch.setattr(multiprocessing.process.BaseProcess, 'start', started)
    async def scenario():
        recorder = Recorder(tmp_path / 'capture')
        shared = None
        try:
            assert type(await recorder.astart()) is Ok
            shared = SharedMaps(recorder, workspace)
            shared.start()
            revision = await until(lambda: shared.published)
            query = Query(revision.frame, revision.number, 0., 0., 1, 1, .05)
            assert shared.query('occupancy', '000000000001', query) == Error(Code.NOT_READY)
            first = await until(lambda: shared.query_lease if shared.query_lease is not None
                                and shared.query_lease.state == 'ready' else None)
            old = shared.worker
            assert len(first.sources.locks) == 1
            old.process.kill()
            await until(lambda: old.process.exitcode is not None, 2)
            assert shared.query('occupancy', '000000000001', query) == Error(Code.NOT_READY)
            await until(lambda: first.sources.state == 'closed', 2)
            await until(lambda: shared.worker is not old and shared.phase == 'idle', 8)
            assert shared.worker.source_incarnation != old.source_incarnation
            assert shared.query('occupancy', '000000000001', query) == Error(Code.NOT_READY)
            second = await until(lambda: shared.query_lease if shared.query_lease is not None
                                 and shared.query_lease.state == 'ready' else None)
            assert second.operation != first.operation and second.worker is shared.worker
            answer = shared.query('occupancy', '000000000001', query)
            assert type(answer) is Ok and answer.value.cells == revision.occupancy
            assert second.sources.locks
            await until(lambda: second.sources.state == 'closed', 2)
        finally:
            (tmp_path / 'parent-trace.json').write_text(json.dumps(dict(events=list(events),
                phase=None if shared is None else shared.phase,
                error=None if shared is None else shared.error,
                job=None if shared is None else repr(shared.job))))
            if shared is not None:
                assert (await shared.close()).settled
            assert (await recorder.aclose()).settled
    try:
        asyncio.run(scenario())
    finally:
        records = []
        for process in starts:
            try:
                os.kill(process.pid, 0)
                present = True
            except ProcessLookupError:
                present = False
            records.append(dict(pid=process.pid, exitcode=process.exitcode, present=present))
        path = tmp_path.parent / 'process-settlement.json'
        previous = json.loads(path.read_text()) if path.exists() else []
        path.write_text(json.dumps(previous + records))
        assert records and all(not value['present'] and value['exitcode'] is not None for value in records)


@pytest.mark.parametrize('cause', ('deadline', 'stale_reply'))
def test_cached_query_refuses_expired_or_stale_proof_and_drains(tmp_path, monkeypatch, cause):
    import rrv2.mapping.shared as module
    from rrv2.protocol.map_query import Query
    from rrv2.protocol.types import Code, Error
    work = charged_work(monkeypatch)
    owner, recorder, shared, child = local_shared(tmp_path, 1)
    query = Query(shared.published.frame, shared.published.number, 0., 0., 1, 1, .05)
    async def scenario():
        assert shared.query('occupancy', '000000000001', query) == Error(Code.NOT_READY)
        original_deadline = shared.queries['occupancy', query][1]
        lease = await source_ready(shared, recorder, work)
        assert lease.deadline == lease.binding['deadline'] == original_deadline
        assert ('occupancy', query) in shared.cache
        if cause == 'deadline':
            monkeypatch.setattr(module, 'time', SimpleNamespace(monotonic=lambda: original_deadline + 1))
        else:
            shared._source_received(dict(status='ok', source_proven=True, source_binding=b'x' * 32),
                                    'source_query', shared.worker)
        assert shared.query('occupancy', '000000000001', query) == Error(Code.NOT_READY)
        for _ in range(4):
            if shared.query_lease is None:
                break
            work.run('refused_query_drain', lambda: shared._query_step(lease))
            assert lease.budget.used >= work.requests[-1]['total']
        assert shared.query_lease is None and not lease.sources.locks
        assert lease.deadline == original_deadline and child.query_authority is None
    try:
        asyncio.run(scenario())
    finally:
        work.save(tmp_path / 'refusal-work.json')
        owner.shared.close()
        owner.store.close()


def test_active_prefix_append_keeps_existing_membership_but_mutation_refuses(tmp_path):
    from rrv2.mapping.fusion import Eligibility
    from rrv2.storage.coverage import Prefix
    from rrv2.storage.shared import commit_page
    from test_shared_maps import event, observation, workspace
    source = DurableStore(tmp_path / 'source')
    try:
        first = source.commit(event(observation(1)))
        selected = Source('active', str(source.directory), source.source, first['ordinal'])
        selection = workspace(tmp_path, (selected,))
        prefix = Prefix.read(source.coverage()['prefix'])
        build = Build(selection, 1, Limits(), prefixes=(prefix,))
        try:
            for _ in range(1024):
                result = build.advance()
                if type(result) is tuple:
                    store = DurableStore(selection.directory)
                    try:
                        commit_page(store, result)
                    finally:
                        store.close()
                elif result is not None:
                    revision = result
                    break
            else:
                pytest.fail('active source build did not finish')
        finally:
            build.close()
        source.commit(event(observation(2, x=.1)))
        advanced = Prefix.read(source.coverage()['prefix'])
        assert advanced.through > prefix.through and advanced.mutation == prefix.mutation
        check = Eligibility(selection, revision, prefixes=(advanced,))
        try:
            for _ in range(1024):
                result = check.advance()
                if result is not None:
                    assert result is True
                    break
            else:
                pytest.fail('active eligibility did not finish')
            assert not check.authority.locks and check.authority.db is None
        finally:
            check.close()
        source.commit(event(observation(1, distance=700)))
        changed = Prefix.read(source.coverage()['prefix'])
        assert changed.mutation > advanced.mutation
        with pytest.raises(ValueError):
            Eligibility(selection, revision, prefixes=(changed,))
    finally:
        source.close()


def test_graph_catalog_and_optimization_each_hold_fresh_source_proof(tmp_path, monkeypatch):
    from rrv2.mapping.graph import Node, Snapshot
    from rrv2.protocol.types import Code, Error, Ok
    from test_shared_maps import build, capture, observation, workspace
    selected = workspace(tmp_path, (capture(tmp_path / 'source', [observation(1)]),))
    revision = build(selected)
    assert revision.nodes
    work = charged_work(monkeypatch)
    owner, recorder, shared, child = local_shared(tmp_path, 1, (selected, revision))
    async def scenario():
        assert shared.graph_catalog() == Error(Code.NOT_READY)
        catalog_lease = await source_ready(shared, recorder, work)
        catalog = shared.graph_catalog()
        assert type(catalog) is Ok and catalog.value['nodes'] == revision.nodes
        assert catalog_lease.sources.locks and catalog_lease.state == 'draining'
        while shared.query_lease is not None:
            work.run('graph_release', lambda: shared._query_step(catalog_lease))
        snapshot = Snapshot(catalog.value['source'], catalog.value['generation'],
                            tuple(Node(*node) for node in catalog.value['nodes']))
        assert shared.optimize(snapshot) == Error(Code.NOT_READY)
        plan_lease = await source_ready(shared, recorder, work)
        assert plan_lease.operation != catalog_lease.operation and child.query_authority is None
        assert type(shared.optimize(snapshot)) is Ok
        assert plan_lease.sources.locks and shared.workspace.graph_plan
        with pytest.raises(BlockingIOError):
            DurableStore(selected.sources[0].directory)
        while shared.query_lease is not None:
            work.run('optimization_release', lambda: shared._query_step(plan_lease))
        assert not plan_lease.sources.locks and plan_lease.sources.db is None
    try:
        asyncio.run(scenario())
    finally:
        work.save(tmp_path / 'graph-work.json')
        owner.shared.close()
        owner.store.close()


@pytest.mark.parametrize('change', ('mutation', 'through', 'replacement', 'alias', 'seventeenth'))
def test_actual_publication_refuses_changed_source_identity(tmp_path, monkeypatch, change):
    import shutil
    import sqlite3
    from pathlib import Path
    from rrv2.storage.shared import read_revisions
    workspace, revision = built(tmp_path)
    directory = Path(workspace.sources[0].directory)
    manifest = asdict(workspace)
    if change in ('mutation', 'through'):
        with sqlite3.connect(directory / 'capture.sqlite') as db:
            db.execute('UPDATE capture_epochs SET ' + change + '=' + change + '+1')
        db.close()
    elif change in ('replacement', 'alias'):
        saved = tmp_path / 'original'
        directory.rename(saved)
        if change == 'replacement':
            shutil.copytree(saved, directory)
        else:
            directory.symlink_to(saved, target_is_directory=True)
    else:
        manifest['sources'] = tuple(dict(manifest['sources'][0], name='s' + str(i)) for i in range(17))
    work = charged_work(monkeypatch)
    owner = StoreWorker(dict(directory=tmp_path / 'current'))
    owner.shared = SharedStore(workspace.directory, owner.store.quota)
    try:
        result = request(owner, dict(kind='shared_revision', directory=workspace.directory,
            workspace=manifest, revision=asdict(revision), deadline=time.monotonic() + 30))
        assert result['status'] == 'failed'
        assert read_revisions(workspace.directory, workspace.name) == ()
        proof = owner.shared.revision_cursor['authority']
        assert proof is None or proof.state == 'closed' and not proof.locks and proof.db is None
    finally:
        work.save(tmp_path / 'identity-work.json')
        owner.shared.close()
        owner.store.close()


@pytest.mark.parametrize('damage', ('none', 'page', 'unused_reference'))
def test_actual_build_authenticates_historical_pages_and_unused_references(tmp_path, monkeypatch, damage):
    from rrv2.storage.bundles import BundleReader, file_name
    from test_historical_bundle_inventory import seed, install
    from test_historical_bundles import request as raw_request
    from test_shared_maps import workspace
    source = StoreWorker(dict(directory=tmp_path / 'external'))
    seed(source)
    reference, _, _, _ = install(source, 'retained')
    page_digest = source.store.db.execute('SELECT p.digest FROM historical_pages p '
        'JOIN historical_bundles b ON b.owner=p.owner WHERE b.digest=? AND p.slot=0',
        (reference.digest,)).fetchone()[0]
    raw_request(source, dict(kind='status', admission_loss=0, writer_loss=0))
    selected = workspace(tmp_path, (Source('source', str(source.store.directory), source.store.source,
                                         reference.source_cut.through),))
    references = (reference.value(),)
    if damage == 'unused_reference':
        references += (replace(reference, digest=b'x' * 32, robot=2).value(),)
    dependency = dict(directory=str(source.store.directory), storage=source.store.storage,
                      capture=source.store.source, bundles=references)
    source.store.close()
    if damage == 'page':
        from pathlib import Path
        path = Path(dependency['directory']) / file_name('page', page_digest)
        assert path.is_file()
        path.write_bytes(b'corrupt historical page')
    page_calls = []
    original = BundleReader._page
    def page(reader, index):
        page_calls.append(index)
        return original(reader, index)
    monkeypatch.setattr(BundleReader, '_page', page)
    candidate = Build(selected, 1, Limits(), dependencies=(dependency,))
    try:
        failed = False
        for _ in range(1024):
            try:
                result = candidate.advance()
            except ValueError:
                failed = True
                break
            assert candidate.authority.db is None or not candidate.authority.db.in_transaction
            if result is not None and type(result) is not tuple:
                break
        else:
            pytest.fail('historical consumer did not settle')
        assert failed == (damage != 'none')
        assert bool(page_calls) == (damage != 'unused_reference')
        assert candidate.authority.state == 'closed' and not candidate.authority.locks
    finally:
        candidate.close()


@pytest.mark.parametrize('legacy', ('algorithm', 'source_facts'))
def test_legacy_publication_rebuild_keeps_monotonic_serial(tmp_path, monkeypatch, legacy):
    import hashlib
    from rrv2.mapping.shared import SharedMaps, SharedWorker
    from rrv2.storage.ownership import mutating
    from rrv2.storage.shared import read_revisions
    from test_historical_work_bounds import Work
    work = Work(monkeypatch, source_io=True)
    owner, recorder, old, _ = local_shared(tmp_path, 1)
    revision, workspace = old.published, old.workspace
    record = dict(owner.shared.revision_cursor['record'])
    record['revision'] = dict(record['revision'])
    expected = revision.digest
    if legacy == 'algorithm':
        record['revision']['algorithm'] = 'rrv2-shared-rays-1'
    else:
        record['revision'].pop('source_facts')
        expected = replace(revision, source_facts=()).digest
    record.pop('request_digest')
    record['request_digest'] = hashlib.sha256(encode(record, 4 * 1024 * 1024, 32768)).digest()
    with mutating(owner.shared):
        digest, path, size = DurableStore._write(owner.shared, encode(record, 4 * 1024 * 1024, 32768))
        owner.shared.db.execute('INSERT OR IGNORE INTO chunks VALUES (?,?,?)', (digest, path, size))
        owner.shared.db.execute('UPDATE shared_revisions SET digest=?,chunk=?,original=?',
            (expected, digest, encode((digest, path, size, record['request_digest']), 4096)))
        owner.shared.db.commit()
        owner.shared._checkpoint()
    old.closed = True
    shared = SharedMaps(recorder, workspace)
    child = SharedWorker(dict(limits=asdict(Limits())))
    shared.worker = LocalTransport(child, None)
    shared.worker.result = lambda raw, worker=shared.worker: shared._received(raw, worker)
    recovered = []
    original = shared._received
    def received(raw, sender):
        if shared.job is not None and shared.job[0] == 'recover_advance':
            value = decode(raw, 4 * 1024 * 1024, 32768).get('value')
            if value is not None and 'serial' in value:
                recovered.append(value)
        return original(raw, sender)
    shared.worker.result = lambda raw, worker=shared.worker: received(raw, worker)
    async def scenario():
        for _ in range(1024):
            await shared._tick()
            if recorder.worker.queue:
                recorder.worker.pump()
                assert owner.last_budget.used >= work.requests[-1]['total']
            shared.worker.pump()
            if shared.published is not None:
                break
        else:
            pytest.fail('legacy publication did not rebuild within finite allowance')
        assert recovered == [dict(revision=None, serial=revision.number)]
        assert shared.published.number == revision.number + 1
        assert shared.published.source_facts and shared.published.algorithm == 'rrv2-shared-rays-2'
        assert read_revisions(workspace.directory, workspace.name)[0] == shared.published
    try:
        asyncio.run(scenario())
    finally:
        work.save(tmp_path / 'legacy-recovery-work.json')
        owner.shared.close()
        owner.store.close()


def built(tmp_path, count=1):
    sources = []
    for index in range(count):
        store = DurableStore(tmp_path / ('source' + str(index)))
        store.commit(dict(kind='status', admission_loss=0, writer_loss=0))
        sources.append(Source('s' + str(index), str(store.directory), store.source, 0))
        store.close()
    workspace = Workspace('sources', str(tmp_path / 'shared'), tuple(sources),
        (Alignment(1, 'odom', 'shared', (0., 0., 0.), 'test'),), 'shared', width=1, height=1)
    build = Build(workspace, 1, Limits())
    try:
        for _ in range(1024):
            result = build.advance()
            if result is not None and type(result) is not tuple:
                return workspace, result
        raise AssertionError('empty source build did not finish')
    finally:
        build.close()


@pytest.mark.parametrize('count', (1, 16))
def test_shared_worker_build_uses_bounded_source_phases(tmp_path, monkeypatch, count):
    from rrv2.mapping.shared import SharedWorker
    from test_historical_work_bounds import Work
    workspace, _ = built(tmp_path, count)
    worker = SharedWorker(dict(limits=asdict(Limits())))
    work = Work(monkeypatch, source_io=True)
    assert decode(worker(encode(dict(kind='begin', workspace=asdict(workspace), number=2,
        scratch_bytes=1024 * 1024))))['status'] == 'ok'
    operation = worker.build
    phases = set()
    for _ in range(1024):
        phase = operation.authority.state
        action = lambda: decode(worker(encode(dict(kind='advance'))))
        if phase not in ('complete', 'closed'):
            result = work.run('shared_source_' + phase, action)
            assert operation.source_budget.used >= work.requests[-1]['total']
            phases.add(phase)
        else:
            result = action()
        assert operation.authority.db is None or not operation.authority.db.in_transaction
        assert len(operation.authority.locks) <= 16
        assert all(not hasattr(reader, 'db') for reader in operation.evidence.readers)
        assert result['status'] == 'ok'
        if result['value'] is not None:
            assert len(result['value']['revision']['source_facts']) == count
            break
    else:
        pytest.fail('bounded source build did not finish')
    assert {'resolving', 'acquiring', 'proving', 'committed_draining'} <= phases
    assert operation.authority.state == 'closed' and not operation.authority.locks
    work.save(tmp_path / 'reader-work.json')


def test_shared_worker_abort_drains_sixteen_sources_before_ack(tmp_path, monkeypatch):
    from rrv2.mapping.shared import SharedWorker
    from test_historical_work_bounds import Work
    workspace, _ = built(tmp_path, 16)
    worker = SharedWorker(dict(limits=asdict(Limits())))
    worker.recovery_workspace = workspace
    worker(encode(dict(kind='begin', workspace=asdict(workspace), number=2, scratch_bytes=1024 * 1024)))
    operation = worker.build
    for _ in range(1024):
        if operation.authority.state == 'complete':
            break
        assert decode(worker(encode(dict(kind='advance'))))['status'] == 'ok'
    assert len(operation.authority.locks) == 16
    work = Work(monkeypatch, source_io=True)
    phases = 0
    while operation.authority.state != 'closed':
        result = work.run('source_abort', lambda: decode(worker(encode(dict(kind='abort')))))
        assert result['source_progress']
        assert operation.source_budget.used >= work.requests[-1]['total']
        phases += 1
        assert phases <= 4
    assert phases > 1 and not operation.authority.locks and operation.authority.db is None
    result = decode(worker(encode(dict(kind='abort'))))
    assert result['status'] == 'ok' and not result.get('source_progress')
    assert worker.build is None
    work.save(tmp_path / 'abort-work.json')


def request(owner, payload, limit=512):
    for _ in range(limit):
        result = decode(owner(encode(dict(payload, ticket=owner.last_ticket + 1), 1024 * 1024, 32768)))
        if result['status'] != 'ok' or not result.get('progress'):
            return result
    raise AssertionError('source publication exceeded finite source-path proof allowance')


@pytest.mark.parametrize('count', (1, 16))
def test_actual_build_and_store_prove_all_raw_only_sources(tmp_path, monkeypatch, count):
    workspace, revision = built(tmp_path, count)
    assert len(revision.source_facts) == count
    work = charged_work(monkeypatch)
    owner = StoreWorker(dict(directory=tmp_path / 'current'))
    owner.shared = SharedStore(workspace.directory, owner.store.quota)
    payload = dict(kind='shared_revision', directory=workspace.directory, workspace=asdict(workspace),
                   revision=asdict(revision), deadline=time.monotonic() + 30)
    try:
        first = request(owner, payload)
        assert first['status'] == 'ok' and first['committed'] and not first.get('progress')
        proof = owner.shared.revision_cursor['authority']
        assert proof.state == 'closed' and not proof.locks and proof.db is None
        owner.shared.revision_cursor = None
        retry = request(owner, payload)
        assert {k: v for k, v in retry.items() if k not in ('ticket', 'coverage')} == {
            k: v for k, v in first.items() if k not in ('ticket', 'coverage')}
        assert owner.shared.revision_cursor['authority'] is not proof
    finally:
        work.save(tmp_path / 'source-work.json')
        owner.shared.close()
        owner.store.close()


def test_changed_raw_only_source_refuses_before_install_and_releases(tmp_path, monkeypatch):
    workspace, revision = built(tmp_path)
    changed = DurableStore(workspace.sources[0].directory)
    changed.commit(dict(kind='status', admission_loss=0, writer_loss=0))
    changed.close()
    work = charged_work(monkeypatch)
    owner = StoreWorker(dict(directory=tmp_path / 'current'))
    owner.shared = SharedStore(workspace.directory, owner.store.quota)
    try:
        result = request(owner, dict(kind='shared_revision', directory=workspace.directory,
            workspace=asdict(workspace), revision=asdict(revision), deadline=time.monotonic() + 30))
        assert result['status'] == 'failed'
        assert owner.shared.db.execute('SELECT number FROM shared_head').fetchone() is None
        proof = owner.shared.revision_cursor['authority']
        assert proof.state == 'closed' and not proof.locks and proof.db is None
    finally:
        work.save(tmp_path / 'source-work.json')
        owner.shared.close()
        owner.store.close()


@pytest.mark.parametrize('phase', ('source_proof', 'authority', 'source_drain'))
def test_publication_cancel_drains_before_terminal_result(tmp_path, monkeypatch, phase):
    workspace, revision = built(tmp_path)
    work = charged_work(monkeypatch)
    owner = StoreWorker(dict(directory=tmp_path / 'current'))
    owner.shared = SharedStore(workspace.directory, owner.store.quota)
    payload = dict(kind='shared_revision', directory=workspace.directory, workspace=asdict(workspace),
                   revision=asdict(revision), deadline=time.monotonic() + 30)
    try:
        for _ in range(64):
            result = decode(owner(encode(dict(payload, ticket=owner.last_ticket + 1))))
            cursor = owner.shared.revision_cursor
            if cursor['phase'] == phase and cursor['authority'].locks:
                break
        else:
            raise AssertionError('did not reach held source publication phase')
        proof = cursor['authority']
        for _ in range(8):
            result = decode(owner(encode(dict(kind='shared_reconcile', directory=workspace.directory,
                                              ticket=owner.last_ticket + 1))))
            assert result['status'] == 'ok'
            if not proof.locks and proof.db is None:
                break
        assert proof.state == 'closed' and not proof.locks and proof.db is None
        result = request(owner, payload)
        if phase == 'source_drain':
            assert result['committed'] and result['status'] == 'ok'
        else:
            assert result['status'] == 'failed'
            assert owner.shared.db.execute('SELECT number FROM shared_head').fetchone() is None
    finally:
        work.save(tmp_path / 'source-work.json')
        owner.shared.close()
        owner.store.close()


def test_current_head_conflict_drains_source_proof(tmp_path, monkeypatch):
    workspace, revision = built(tmp_path)
    work = charged_work(monkeypatch)
    owner = StoreWorker(dict(directory=tmp_path / 'current'))
    owner.shared = SharedStore(workspace.directory, owner.store.quota)
    payload = dict(kind='shared_revision', directory=workspace.directory, workspace=asdict(workspace),
                   revision=asdict(replace(revision, number=2)), deadline=time.monotonic() + 30)
    try:
        assert request(owner, payload)['committed']
        payload['revision'] = asdict(revision)
        result = request(owner, payload)
        assert result['status'] == 'conflict'
        proof = owner.shared.revision_cursor['authority']
        assert proof.state == 'closed' and not proof.locks and proof.db is None
        assert request(owner, payload)['status'] == 'conflict'
    finally:
        work.save(tmp_path / 'source-work.json')
        owner.shared.close()
        owner.store.close()


def test_matching_external_pin_reproves_source_and_drains(tmp_path, monkeypatch):
    from test_historical_bundle_inventory import seed, install
    from test_historical_bundles import request as raw_request
    from test_shared_publication_lifecycle import prepare
    source = StoreWorker(dict(directory=tmp_path / 'external'))
    seed(source)
    reference, _, _, _ = install(source, 'retained')
    raw_request(source, dict(kind='status', admission_loss=0, writer_loss=0))
    dependency = dict(directory=str(source.store.directory), storage=source.store.storage,
                      capture=source.store.source, bundles=(reference.value(),))
    source.store.close()
    work = charged_work(monkeypatch)
    owner = StoreWorker(dict(directory=tmp_path / 'current'))
    owner.shared = SharedStore(tmp_path / 'shared', owner.store.quota)
    try:
        publication = prepare(owner, (dependency,))
        payload = dict(kind='shared_pin', directory=str(owner.shared.directory), publication=publication,
                       slot=0, deadline=time.monotonic() + 30)
        result = request(owner, payload)
        assert result['status'] == 'ok' and result['pinned'] == 0
        assert owner.shared.publications.pin_authority is None
        assert request(owner, payload)['pinned'] == 0
        changed = DurableStore(dependency['directory'])
        changed.commit(dict(kind='status', admission_loss=0, writer_loss=0))
        changed.close()
        assert request(owner, payload)['status'] == 'failed'
        assert owner.shared.publications.pin_authority is None
        assert owner.shared.db.execute('SELECT digest FROM shared_attempt_edges').fetchall() == [(reference.digest,)]
    finally:
        work.save(tmp_path / 'source-work.json')
        owner.shared.close()
        owner.store.close()


def test_predecessor_manifest_without_optional_facts_keeps_original_receipt(tmp_path, monkeypatch):
    import hashlib
    from rrv2.storage.ownership import mutating
    from test_shared_publication_lifecycle import fixture, revision as active_revision, close
    owner, _, _, _ = fixture(tmp_path)
    work = charged_work(monkeypatch)
    payload = dict(kind='shared_revision', directory=str(owner.shared.directory),
                   revision=asdict(active_revision(owner, 1)))
    try:
        first = request(owner, payload)
        record = dict(owner.shared.revision_cursor['record'])
        record['revision'] = dict(record['revision'])
        record['revision'].pop('source_facts')
        record.pop('request_digest')
        record['request_digest'] = hashlib.sha256(encode(record, 4 * 1024 * 1024, 32768)).digest()
        with mutating(owner.shared):
            digest, path, size = DurableStore._write(owner.shared, encode(record, 4 * 1024 * 1024, 32768))
            owner.shared.db.execute('INSERT OR IGNORE INTO chunks VALUES (?,?,?)', (digest, path, size))
            owner.shared.db.execute('UPDATE shared_revisions SET chunk=?,original=?',
                (digest, encode((digest, path, size, record['request_digest']), 4096)))
            owner.shared.db.commit()
            owner.shared._checkpoint()
        owner.shared.revision_cursor = None
        result = request(owner, payload)
        assert result['status'] == 'ok' and result['committed'] and result['inserted']
        assert result['digest'] == first['digest']
        assert result['request'] == record['request_digest']
    finally:
        work.save(tmp_path / 'source-work.json')
        close(owner)
