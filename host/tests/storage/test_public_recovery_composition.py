import asyncio
from dataclasses import asdict, replace
import hashlib
import multiprocessing
from pathlib import Path
import sys

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mapping'))
from test_shared_maps import GEOMETRY, KEY, build, capture, cell, event, membership, observation, response, until, workspace
from rrv2.api.remote import connect
from rrv2.mapping.shared_values import Alignment
from rrv2.mapping.submaps import Submaps
from rrv2.protocol.map_query import CostQuery, Query
from rrv2.protocol.types import Code, Error, Ok
from rrv2.runtime.server import DEMO_TOKEN, FleetServer
from rrv2.storage.replay import replay
from rrv2.storage.shared import commit_revision, read_revisions
from rrv2.storage.store import DurableStore, HistoryReader


def checkpoint(maps, robot):
    saved = maps.checkpoint()
    return dict(kind='checkpoint', robot=str(robot), watermark=saved.watermark,
                state=saved.state, checksum=saved.checksum)


def crash_checkpoint(directory, value, fault):
    store = DurableStore(directory, fault=fault)
    store.commit(value)


def publish(directory, selected, revision, fault=None):
    store = DurableStore(directory, fault=fault)
    try:
        for _ in range(128):
            receipt = commit_revision(store, asdict(revision), workspace=asdict(selected))
            assert receipt['status'] == 'ok', receipt
            if not receipt.get('progress'):
                assert receipt['committed']
                return
        raise AssertionError('finite sealed-source publication did not settle')
    finally:
        store.close()


def crashed(target, args):
    process = multiprocessing.get_context('spawn').Process(target=target, args=args)
    process.start()
    try:
        process.join(5)
        assert process.exitcode == 73
    finally:
        if process.is_alive():
            process.kill()
            process.join(2)
        assert not process.is_alive()
        process.close()


@pytest.mark.parametrize('fault,committed', [
    ('file', False), ('fsync', False), ('rename', False), ('index', False),
    ('checkpoint', False), ('commit', True), ('receipt', True)])
def test_public_live_checkpoint_and_durable_tail_after_crash(tmp_path, fault, committed):
    values = tuple(replace(observation(n, x=(n - 1) * .2), acquired_us=n * 100000,
                           received_ns=987654321 + n,
                           frame='odom/r1' if n < 3 else 'odom/next') for n in (1, 2, 3))
    store = DurableStore(tmp_path)
    maps = Submaps()
    ordinals = []
    try:
        for value in values:
            ordinal = store.commit(dict(event(value), delivery=dict(
                session=9, generation=2, arrival_ns=987654321 + value.id.sequence, historical=False)))['ordinal']
            ordinals.append(ordinal)
            maps.apply(value, GEOMETRY, ordinal)
            if value.id.sequence == 1:
                first = checkpoint(maps, 1)
                store.commit(first)
            elif value.id.sequence == 2:
                second = checkpoint(maps, 1)
    finally:
        store.close()
    assert ordinals == [1, 3, 4]
    crashed(crash_checkpoint, (str(tmp_path), second, fault))
    with HistoryReader(tmp_path) as reader:
        assert reader.checkpoint(1) == ((second['watermark'], second['state']) if committed
                                        else (first['watermark'], first['state']))
        rows = [(ordinal, row) for ordinal, row in reader.events() if row['kind'] == 'observation']
        assert [ordinal for ordinal, _ in rows] == ordinals
        assert [row['observation'] for _, row in rows] == [value.value() for value in values]
        assert all(row['geometry'] == GEOMETRY for _, row in rows)
        assert not reader.losses and reader.completeness['state'] == 'open'
    restored = replay(tmp_path, 1, canonical=False, use_checkpoint=True)
    full = replay(tmp_path, 1, canonical=False, use_checkpoint=False)
    assert restored.snapshot() == full.snapshot() == maps.snapshot()
    assert tuple(restored.sealed) == tuple(full.sealed) == tuple(maps.sealed)
    assert restored.segment == full.segment == values[-1].segment
    assert restored.live.pose == full.live.pose == (0., 0., 0.)
    assert restored.loss_count == full.loss_count == 1
    assert tuple(restored.losses) == tuple(full.losses) == (('capture_incomplete', 'open'),)
    assert restored.watermark == full.watermark == ordinals[-1]
    assert np.frombuffer(restored.snapshot().grid, dtype='<f4').max() > 0
    assert all(item.world_from_map is None for item in (*restored.sealed, restored.snapshot()))


def source_bytes(sources):
    return {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
            for source in sources for path in Path(source.directory).rglob('*') if path.is_file()}


@pytest.mark.parametrize('fault,committed', [
    ('before_file', False), ('file', False), ('fsync', False), ('rename', False),
    ('manifest', False), ('index', False), ('commit', True), ('receipt', True)])
def test_public_two_robot_revision_after_derived_writer_crash(tmp_path, monkeypatch, fault, committed):
    a = capture(tmp_path / 'a', [observation(1)], 'a')
    b = capture(tmp_path / 'b', [observation(1, robot=2), observation(2, robot=2, x=.5)], 'b')
    sources = (a, b)
    frozen = source_bytes(sources)
    transforms = (Alignment(1, 'odom/r1', 'relative/study', (0., 0., 0.), 'synthetic'),
                  Alignment(2, 'odom/r2', 'relative/study', (0., 1., 0.), 'synthetic'))
    selected = workspace(tmp_path, sources, transforms=transforms)
    earlier = replace(selected, sources=(a, replace(b, watermark=1)))
    first = build(earlier)
    publish(selected.directory, earlier, first)
    second = build(selected, 2)
    assert first.occupancy != second.occupancy
    assert (first.membership_count, second.membership_count) == (2, 3)
    assert cell(first, 1., 1.) == 255
    assert 50 < cell(second, 1., 1.) < 255
    assert 50 < cell(second, .5, 0.) < 255
    expected = second if committed else first
    expected_members = membership(selected, expected)
    crashed(publish, (selected.directory, selected, second, fault))
    assert read_revisions(selected.directory, selected.name)[0] == expected
    assert source_bytes(sources) == frozen
    monkeypatch.setenv('RRV2_CLIENT_API', '1')
    monkeypatch.setenv('RRV2_CLIENT_TOKEN', 'k' * 32)
    monkeypatch.setenv('RRV2_CLIENT_PORT', '0')

    async def scenario():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path / 'capture', shared_workspace=selected)
        await server.start('127.0.0.1', 0)
        remote = None
        try:
            recovered = await until(lambda: server.shared_maps.published)
            assert recovered == expected
            remote = (await connect(server._services._started[-1].endpoint, 'k' * 32)).value
            ready = (await remote.map_readiness(KEY)).value
            assert ready.available and ready.historical and not ready.ready
            assert (ready.frame, ready.revision) == (expected.frame, expected.number)
            assert ready.age_ms == 2**32 - 1
            query = Query(expected.frame, expected.number, -1., -1., 64, 64, .05)
            result = await response(lambda: remote.occupancy(KEY, query))
            assert type(result) is Ok and result.value.cells == expected.occupancy
            assert await remote.cost(KEY, CostQuery(query, .05)) == Error(Code.NOT_READY)
            assert membership(selected, recovered) == expected_members
            assert recovered.transforms == first.transforms == second.transforms
        finally:
            if remote is not None:
                await remote.close()
            assert (await server.close()).settled
            assert server.shared_maps.inventory['children'] == 0
            assert server.shared_maps.worker.process.exitcode is not None

    asyncio.run(scenario())
    assert source_bytes(sources) == frozen
