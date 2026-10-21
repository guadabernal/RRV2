import asyncio
from dataclasses import asdict, replace
import multiprocessing
from pathlib import Path

import pytest

from rrv2.mapping.shared import SharedMaps
from rrv2.protocol.map_query import Query
from rrv2.protocol.types import Ok
from rrv2.storage.recorder import Recorder
from rrv2.storage.shared import read_revisions
from test_shared_maps import finish_revision
from rrv2.storage.store import DurableStore, usage
from test_shared_maps import (KEY, GEOMETRY, build, capture, crash_revision, event,
                             membership, observation, until, workspace)


@pytest.mark.parametrize('fault', [None, 'before_file', 'file', 'fsync', 'rename',
                                  'manifest', 'index', 'commit', 'receipt'])
def test_recovery_revalidates_conflicts_after_interrupted_replacement(tmp_path, fault):
    source = capture(tmp_path / 'source', [observation(1)])
    selected = workspace(tmp_path, [source])
    first = build(selected)
    with_store = DurableStore(selected.directory)
    finish_revision(with_store, asdict(first))
    with_store.close()
    replacement = build(selected, 2)
    store = DurableStore(source.directory)
    assert store.commit(event(observation(1, distance=800)))['status'] == 'conflict'
    store.close()
    if fault:
        child = multiprocessing.get_context('spawn').Process(
            target=crash_revision, args=(selected.directory, replacement, fault))
        child.start()
        child.join(10)
        assert child.exitcode == 73
    retained = read_revisions(selected.directory, selected.name)[0]
    async def scenario():
        recorder = Recorder(tmp_path / 'capture')
        assert type(await recorder.astart()) is Ok
        shared = SharedMaps(recorder, selected)
        shared.start()
        try:
            revision = await until(lambda: shared.published)
            assert revision.number > retained.number
            assert set(revision.occupancy) == {255}
            assert [row[2] for row in membership(selected, revision)] == ['conflict']
            query = Query(revision.frame, revision.number, -1., -1., 64, 64, .05)
            await until(lambda: type(shared.query('occupancy', KEY, query)) is Ok)
            assert set(shared.query('occupancy', KEY, query).value.cells) == {255}
        finally:
            assert (await shared.close()).settled
            assert (await recorder.aclose()).settled
    asyncio.run(scenario())


@pytest.mark.parametrize('field', ['gap', 'pose', 'frame', 'geometry'])
def test_projection_conflict_membership_is_independent_of_source_order(tmp_path, field):
    from rrv2.mapping.values import ObservationId
    from rrv2.simulation.robot import SimRobot, demo_profiles
    from rrv2.runtime.server import DEMO_TOKEN
    native = replace(observation(1), id=ObservationId(1, 71, 'tof:0', 1),
        payload=b'\0' + SimRobot(1, demo_profiles(1)[KEY], DEMO_TOKEN)._tof(0))
    geometry = (dict(GEOMETRY[0], rows=8),)
    altered = replace(native, **({'gap': True} if field == 'gap' else
        {'pose': (.2, 0., 0.)} if field == 'pose' else
        {'frame': 'odom/other'} if field == 'frame' else {}))
    other_geometry = (dict(geometry[0], origin=(.1, 0., 0.)),) if field == 'geometry' else geometry
    first = capture(tmp_path / 'first', [native], 'first', geometry)
    second = capture(tmp_path / 'second', [altered], 'second', other_geometry)
    a = workspace(tmp_path / 'a', [first, second])
    b = workspace(tmp_path / 'b', [second, first])
    left, right = build(a), build(b)
    assert left.occupancy == right.occupancy == bytes([255]) * 4096
    assert membership(a, left) == membership(b, right)
    assert [row[2] for row in membership(a, left)] == ['projection_conflict']
    assert native.content_hash == altered.content_hash


def test_workspace_quota_covers_history_scratch_and_staging(tmp_path):
    source = capture(tmp_path / 'source', [observation(1)])
    selected = workspace(tmp_path, [source])
    quota = 512 * 1024
    async def scenario():
        recorder = Recorder(tmp_path / 'capture', quota_bytes=quota)
        assert type(await recorder.astart()) is Ok
        shared = SharedMaps(recorder, selected)
        shared.start()
        samples = []
        running = True
        async def sample():
            while running:
                if Path(selected.directory).exists():
                    samples.append(usage(selected.directory))
                await asyncio.sleep(.001)
        sampling = asyncio.create_task(sample())
        try:
            first = await until(lambda: shared.published)
            for number in range(2, 5):
                shared.notice(source.name, source.watermark, retracted=True)
                await until(lambda: shared.published and shared.published.number >= number)
            previous = shared.published
            def append():
                store = DurableStore(source.directory)
                try:
                    for number in range(2, 701):
                        result = store.commit(event(observation(number)))
                    return result['ordinal']
                finally:
                    store.close()
            watermark = await asyncio.to_thread(append)
            shared.notice(source.name, watermark)
            await until(lambda: shared.error == 'full')
            await until(lambda: not (Path(selected.directory) / '.shared-build.sqlite').exists())
            assert shared.published is previous
            assert shared.published.number > first.number
            query = Query(previous.frame, previous.number, -1., -1., 64, 64, .05)
            await until(lambda: type(shared.query('occupancy', KEY, query)) is Ok)
            assert shared.query('occupancy', KEY, query).value.cells == previous.occupancy
            assert max(samples) <= quota
            print(dict(quota=quota, peak=max(samples), samples=len(samples), revisions=previous.number))
        finally:
            running = False
            await sampling
            assert (await shared.close()).settled
            assert (await recorder.aclose()).settled
    asyncio.run(scenario())


@pytest.mark.parametrize('kind', ['shared_membership', 'shared_revision'])
def test_delayed_writer_callback_cannot_restore_retracted_evidence(tmp_path, kind):
    source = capture(tmp_path / 'source', [observation(1)])
    selected = workspace(tmp_path, [source])
    async def scenario():
        recorder = Recorder(tmp_path / 'capture')
        assert type(await recorder.astart()) is Ok
        submit = recorder.submit
        held = []
        def delayed(value, callback=None, **kwargs):
            if value['kind'] == kind and not held:
                return submit(value, lambda result: held.append((callback, result)), **kwargs)
            return submit(value, callback, **kwargs)
        recorder.submit = delayed
        shared = SharedMaps(recorder, selected)
        shared.start()
        try:
            await until(lambda: held)
            store = DurableStore(source.directory)
            assert store.commit(event(observation(1, distance=800)))['status'] == 'conflict'
            store.close()
            shared.notice(source.name, source.watermark, retracted=True)
            callback, value = held[0]
            callback(value)
            assert shared.published is None
            revision = await until(lambda: shared.published)
            assert set(revision.occupancy) == {255}
            assert [row[2] for row in membership(selected, revision)] == ['conflict']
        finally:
            assert (await shared.close()).settled
            assert (await recorder.aclose()).settled
    asyncio.run(scenario())


@pytest.mark.parametrize('invalid_fallback', [False, True])
def test_recovery_fallback_requires_eligible_source_evidence(tmp_path, invalid_fallback):
    source = capture(tmp_path / 'source', [observation(1)])
    selected = workspace(tmp_path, [source])
    first = build(selected)
    store = DurableStore(selected.directory)
    finish_revision(store, asdict(first))
    store.close()
    source_store = DurableStore(source.directory)
    watermark = source_store.commit(event(observation(2)))['ordinal']
    source_store.close()
    selected = replace(selected, sources=(replace(source, watermark=watermark),))
    second = build(selected, 2)
    store = DurableStore(selected.directory)
    finish_revision(store, asdict(second))
    chunk = store.db.execute('SELECT c.path FROM shared_membership m JOIN chunks c ON c.hash=m.chunk '
                            'WHERE m.digest=?', (second.membership_pages[0],)).fetchone()[0]
    store.close()
    (Path(selected.directory) / chunk).write_bytes(b'corrupt')
    source_store = DurableStore(source.directory)
    source_store.commit(event(observation(1 if invalid_fallback else 2, distance=800)))
    source_store.close()
    async def scenario():
        recorder = Recorder(tmp_path / 'capture')
        assert type(await recorder.astart()) is Ok
        shared = SharedMaps(recorder, selected)
        shared.start()
        try:
            restored = await until(lambda: shared.published)
            if invalid_fallback:
                assert restored.number > 2
                assert [row[2] for row in membership(selected, restored)] == ['conflict', 'integrated']
            else:
                assert restored == first
        finally:
            assert (await shared.close()).settled
            assert (await recorder.aclose()).settled
    asyncio.run(scenario())


def test_stopped_then_killed_child_keeps_reserved_workspace_capacity(tmp_path):
    import hashlib
    import os
    import signal
    from rrv2.mapping.values import ObservationId
    source = capture(tmp_path / 'source', [observation(1)])
    selected = workspace(tmp_path, [source])
    quota = 1024 * 1024
    async def scenario():
        recorder = Recorder(tmp_path / 'capture', quota_bytes=quota)
        assert type(await recorder.astart()) is Ok
        shared = SharedMaps(recorder, selected)
        shared.start()
        try:
            first = await until(lambda: shared.published)
            source_store = DurableStore(source.directory)
            watermark = source_store.commit(event(observation(2)))['ordinal']
            source_store.close()
            shared.notice(source.name, watermark)
            await until(lambda: shared.phase == 'building')
            child = shared.worker.process
            os.kill(child.pid, signal.SIGSTOP)
            peak = usage(selected.directory)
            template = membership(selected, first)[0]
            statuses = []
            for page in range(80):
                members = []
                for number in range(128 * page, 128 * (page + 1)):
                    key = ObservationId(1, None, 'tof:0', number, 'c' * 32).key
                    members.append((key, hashlib.sha256(key).digest(), *template[2:-1],
                                    hashlib.sha256(key[::-1]).digest()))
                ticket = recorder.submit(dict(kind='shared_membership', directory=selected.directory,
                                               members=tuple(sorted(members))), limit=256 * 1024)
                assert type(ticket) is Ok
                result = await until(lambda: recorder.results.get(ticket.value))
                statuses.append(result['status'])
                peak = max(peak, usage(selected.directory))
                if result['status'] == 'full':
                    break
            assert statuses[0] == 'ok' and statuses[-1] == 'full'
            assert peak <= quota
            child.kill()
            await until(lambda: child.exitcode is not None)
            await until(lambda: shared.worker is not None and shared.worker.process.pid != child.pid, 6)
            await until(lambda: shared.published)
            assert shared.inventory['children'] == 1
            assert shared.published.occupancy == first.occupancy
            assert usage(selected.directory) <= quota
            print(dict(stalled_scratch_quota=quota, peak=peak, staged=len(statuses), child_exit=child.exitcode))
        finally:
            assert (await shared.close()).settled
            assert (await recorder.aclose()).settled
    asyncio.run(scenario())


def test_expired_scratch_grant_cannot_start_a_later_build(tmp_path):
    import time
    source = capture(tmp_path / 'source', [observation(1)])
    selected = workspace(tmp_path, [source])
    async def scenario():
        recorder = Recorder(tmp_path / 'capture')
        assert type(await recorder.astart()) is Ok
        submit = recorder.submit
        held = []
        def delayed(value, callback=None, **kwargs):
            if value['kind'] == 'shared_budget':
                return submit(value, lambda result: held.append((callback, result)), **kwargs)
            return submit(value, callback, **kwargs)
        recorder.submit = delayed
        shared = SharedMaps(recorder, selected)
        shared.start()
        try:
            await until(lambda: len(held) == 1)
            shared.commit_started = time.monotonic() - 31
            await until(lambda: shared.phase == 'idle')
            shared.select(selected)
            await until(lambda: len(held) == 2)
            held[0][0](held[0][1])
            assert shared.phase == 'budget' and shared.published is None
            held[1][0](held[1][1])
            revision = await until(lambda: shared.published)
            assert revision.number == 2 and any(value != 255 for value in revision.occupancy)
        finally:
            assert (await shared.close()).settled
            assert (await recorder.aclose()).settled
    asyncio.run(scenario())
