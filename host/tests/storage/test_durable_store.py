import asyncio
from dataclasses import replace
import multiprocessing
import os
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mapping'))
from test_bounded_submaps import observation
from rrv2.mapping.submaps import Submaps
from rrv2.storage.store import DurableStore, HistoryReader, chunk, unchunk, usage
from rrv2.storage.accounting import Budget
from rrv2.storage.ownership import mutating
from rrv2.storage.recorder import Recorder
from rrv2.storage.replay import replay, import_jsonl
from rrv2.protocol.types import Ok, Error


def event(value, historical=False):
    return dict(kind='observation', observation=value.value(), geometry=(),
                delivery=dict(session=2**64 - 1, generation=17, arrival_ns=2**64 - 1, historical=historical))


def crash_write(path, stage, checkpoint):
    store = DurableStore(path, fault=stage)
    store.commit(checkpoint)


def test_lossless_identity_duplicate_delivery_and_conflict(tmp_path):
    store = DurableStore(tmp_path)
    value = observation(2**32 - 1)
    value = replace(value, serialized_ms=1, id=replace(value.id, sequence=2**64 - 1))
    assert store.commit(event(value))['inserted']
    assert not store.commit(event(replace(value, received_ns=8), True))['inserted']
    assert store.commit(event(replace(value, payload=b'changed')))['status'] == 'conflict'
    assert store.db.execute('SELECT count(*) FROM events').fetchone()[0] == 1
    assert store.db.execute('SELECT count FROM deliveries').fetchone()[0] == 2
    with HistoryReader(tmp_path) as reader:
        rows = list(reader.events())
    assert rows[0][1]['observation']['id']['sequence'] == 2**64 - 1
    assert rows[0][1]['observation']['received_ns'] == 987654321
    store.close()


def test_native_redelivery_without_host_pose_preserves_original_evidence(tmp_path):
    store = DurableStore(tmp_path)
    value = observation(1, boot=17)
    original = store.commit(event(value))
    replayed = replace(value, frame=None, pose=None, received_ns=9, origin_session=4, gap=True)
    assert store.commit(event(replayed, True)) == dict(status='ok', ordinal=original['ordinal'], inserted=False, changed=True)
    with HistoryReader(tmp_path) as reader:
        retained = list(reader.events())[0][1]
        stored = retained['observation']
    assert stored['pose'] == value.pose and stored['frame'] == value.frame
    assert stored['received_ns'] == value.received_ns and not stored['gap']
    assert stored['origin_session'] == 4
    assert retained['projection_conflict'] and len(retained['projections']) == 2
    assert store.db.execute('SELECT count FROM conflicts').fetchone() == (1,)
    assert store.db.execute('SELECT mutation FROM capture_epochs WHERE epoch=?', (store.epoch,)).fetchone() == (1,)
    assert store.db.execute('SELECT count(*) FROM events').fetchone() == (1,)
    assert store.db.execute('SELECT count FROM deliveries').fetchone() == (2,)
    store.close()


@pytest.mark.parametrize('first_live', [False, True])
def test_native_redelivery_missing_derivation_is_not_gap_evidence(tmp_path, first_live):
    store = DurableStore(tmp_path)
    try:
        value = replace(observation(1, boot=17), acquired_us=123000, origin_session=4)
        raw = replace(value, frame=None, pose=None, received_ns=None, origin_session=None, gap=False)
        live, replayed = event(value), event(raw, True)
        first, second = (live, replayed) if first_live else (replayed, live)
        inserted = store.commit(first)
        assert store.commit(second) == dict(status='ok', ordinal=inserted['ordinal'],
                                            inserted=False, changed=not first_live)
        before = store.db.execute('SELECT mutation FROM capture_epochs WHERE epoch=?', (store.epoch,)).fetchone()
        assert store.commit(second) == dict(status='ok', ordinal=inserted['ordinal'], inserted=False, changed=False)
        assert store.db.execute('SELECT mutation FROM capture_epochs WHERE epoch=?', (store.epoch,)).fetchone() == before
        with HistoryReader(tmp_path) as reader:
            rows = list(reader.events())
        assert len(rows) == 1
        retained = rows[0][1]
        stored = retained['observation']
        assert stored['pose'] == value.pose and stored['frame'] == value.frame and not stored['gap']
        assert stored['received_ns'] == value.received_ns and stored['acquired_us'] == value.acquired_us
        assert stored['origin_session'] == 4 and not retained.get('projection_conflict', False)
        assert store.db.execute('SELECT count(*) FROM conflicts').fetchone() == (0,)
        assert store.db.execute('SELECT count FROM deliveries').fetchone() == (3,)
    finally:
        store.close()


@pytest.mark.parametrize('stage,committed', [('file',False), ('fsync',False), ('rename',False),
    ('index',False), ('checkpoint',False), ('commit',True), ('receipt',True)])
def test_actual_process_crash_keeps_last_complete_checkpoint(tmp_path, stage, committed):
    store = DurableStore(tmp_path)
    maps = Submaps()
    maps.apply(observation(1), watermark=1)
    first = store.commit(event(observation(1)))
    cp = maps.checkpoint()
    base = dict(kind='checkpoint', robot=str(observation(1).id.robot), watermark=first['ordinal'],
                state=cp.state, checksum=cp.checksum)
    store.commit(base)
    maps.apply(observation(2, .1), watermark=2)
    cp = maps.checkpoint()
    later = dict(base, watermark=2, state=cp.state, checksum=cp.checksum)
    store.close()
    process = multiprocessing.get_context('spawn').Process(target=crash_write, args=(str(tmp_path), stage, later))
    process.start()
    process.join(5)
    assert process.exitcode == 73
    with HistoryReader(tmp_path) as reader:
        watermark, state = reader.checkpoint(base['robot'])
        assert reader.completeness['state'] == 'open'
        assert watermark == (2 if committed else 1)
        assert state == (later['state'] if committed else base['state'])
    assert usage(tmp_path) > 0


def test_missing_corrupt_checkpoint_falls_back_and_reports_gap(tmp_path):
    store = DurableStore(tmp_path)
    maps = Submaps()
    checkpoints = []
    for n in (1, 2, 3):
        ordinal = store.commit(event(observation(n, n * .1)))['ordinal']
        maps.apply(observation(n, n * .1), watermark=ordinal)
        cp = maps.checkpoint()
        result = store.commit(dict(kind='checkpoint', robot=str(observation(1).id.robot),
                                  watermark=ordinal, state=cp.state, checksum=cp.checksum))
        name = store.db.execute('SELECT c.path FROM events e JOIN chunks c ON e.chunk=c.hash WHERE e.ordinal=?',
                                (result['ordinal'],)).fetchone()[0]
        checkpoints.append(name)
    (tmp_path / checkpoints[-1]).write_bytes(b'corrupt')
    (tmp_path / checkpoints[-2]).unlink()
    with HistoryReader(tmp_path) as reader:
        assert reader.checkpoint(str(observation(1).id.robot))[0] == 1
        assert len(reader.losses) == 2
    store.close()


def test_retry_of_committed_checkpoint_is_idempotent(tmp_path):
    store = DurableStore(tmp_path)
    maps = Submaps()
    maps.apply(observation(1), watermark=1)
    cp = maps.checkpoint()
    value = dict(kind='checkpoint', robot=str(observation(1).id.robot), watermark=1,
                 state=cp.state, checksum=cp.checksum)
    first = store.commit(value)
    assert store.commit(dict(value, ticket=99)) == dict(status='ok', ordinal=first['ordinal'], inserted=False)
    assert store.db.execute('SELECT count(*) FROM checkpoints').fetchone()[0] == 1
    store.close()


def test_quota_preserves_committed_history_and_counts_orphans(tmp_path):
    store = DurableStore(tmp_path, quota=1024 * 1024)
    first = store.commit(event(observation(1)))
    (tmp_path / 'orphan.tmp').write_bytes(bytes(600000))
    with pytest.raises(OverflowError, match='reconciliation'):
        store.commit(dict(kind='event', record=dict(data=os.urandom(200000))))
    try:
        with mutating(store):
            for _ in range(64):
                store.budget = Budget()
                progress = store.footprint.refresh()
                store.budget.receipt()
                assert store.budget.used <= 32
                if not progress:
                    break
            else:
                pytest.fail('bounded quota reconciliation did not finish')
    finally:
        store.budget = None
    assert store.measure() == usage(tmp_path)
    result = store.commit(dict(kind='event', record=dict(data=os.urandom(200000))))
    assert result['status'] == 'full'
    assert store.commit(dict(kind='status', admission_loss=0, writer_loss=1))['status'] == 'ok'
    with HistoryReader(tmp_path) as reader:
        assert list(reader.events())[0][0] == first['ordinal']
        assert reader.completeness['state'] == 'incomplete'
    store.close()


def test_late_canonical_replay_is_new_and_checkpoint_tail_matches(tmp_path):
    store = DurableStore(tmp_path)
    maps = Submaps()
    for n in range(1, 11):
        ordinal = store.commit(event(observation(n, n * .05)))['ordinal']
        maps.apply(observation(n, n * .05), watermark=ordinal)
    cp = maps.checkpoint()
    store.commit(dict(kind='checkpoint', robot=str(observation(1).id.robot), watermark=cp.watermark,
                      state=cp.state, checksum=cp.checksum))
    for n in range(11, 21):
        store.commit(event(observation(n, n * .05)))
    restored = replay(tmp_path, observation(1).id.robot)
    zero = replay(tmp_path, observation(1).id.robot, use_checkpoint=False)
    assert restored.snapshot() == zero.snapshot()
    before = restored.snapshot()
    late = replace(observation(0, -.1), serialized_ms=1)
    store.commit(event(late, True))
    historical = replay(tmp_path, late.id.robot, canonical=True)
    assert historical.number == 21 and historical.snapshot() != before
    assert restored.snapshot() == before
    store.close()


def test_writer_disk_failure_isolated_and_close_settled(tmp_path):
    async def run():
        recorder = Recorder(tmp_path, fault='disk_full')
        assert type(await recorder.astart()) is Ok
        assert type(recorder.write('one', 'event', data='owned')) is Ok
        assert type(await recorder.flush()) is Error
        assert recorder.durable_count == 0 and recorder.dropped == 1
        result = await recorder.aclose()
        assert result.settled and recorder.worker.process.exitcode is not None
        with HistoryReader(recorder.path) as reader:
            assert reader.completeness == dict(state='incomplete', admission_loss=0, writer_loss=1)
    asyncio.run(run())


def test_compressed_chunk_rejects_truncation_trailing_data_and_bombs():
    raw = chunk(b'hello')
    assert unchunk(raw) == b'hello'
    for bad in (raw[:-1], raw + b'x', raw[:8] + b'\x02' + raw[9:]):
        with pytest.raises(ValueError):
            unchunk(bad)


def test_sealed_history_survives_resident_eviction_and_pages(tmp_path):
    store = DurableStore(tmp_path)
    maps = Submaps()
    sealed = {}
    for n in range(1, 18):
        value = observation(n, n * 2.)
        ordinal = store.commit(event(value))['ordinal']
        maps.apply(value, watermark=ordinal)
        cp = maps.checkpoint()
        store.commit(dict(kind='checkpoint', robot=str(value.id.robot), watermark=ordinal,
                          state=cp.state, checksum=cp.checksum))
        sealed.update((item.ordinal, item.digest) for item in maps.sealed)
        maps.sealed.clear()
    assert len(sealed) > 10
    with HistoryReader(tmp_path) as reader:
        cursor, found = 0, {}
        while True:
            next_cursor, page = reader.submaps(value.id.robot, after=cursor, limit=3)
            assert len(page) <= 3
            if next_cursor == cursor:
                break
            found.update((item.ordinal, item.digest) for item in page)
            cursor = next_cursor
        assert found == sealed and not reader.losses
    store.close()


def test_jsonl_import_same_source_is_idempotent(tmp_path):
    source = tmp_path / 'old.jsonl'
    source.write_text('{"robot_id":"000000000001","event":"rx","kind":2,"uptime_ms":1,"data":{}}\n'
                      '{"robot_id":"000000000001","event":"note","data":"original"}\n')
    store = DurableStore(tmp_path / 'capture')
    identity = 'a' * 32
    assert import_jsonl(store, source, source=identity) == identity
    assert import_jsonl(store, source, source=identity) == identity
    with HistoryReader(store.directory) as reader:
        rows = list(reader.events())
    assert len(rows) == 2
    assert rows[0][1]['observation']['id']['legacy_source'] == identity
    assert store.db.execute('SELECT count FROM deliveries').fetchone()[0] == 1
    store.close()


def test_cancelled_close_still_settles_child_and_revokes_admission(tmp_path):
    async def run():
        recorder = Recorder(tmp_path, fault='slow')
        assert type(await recorder.astart()) is Ok
        assert type(recorder.write('one', 'event', data='owned')) is Ok
        closing = asyncio.create_task(recorder.aclose())
        await asyncio.sleep(0)
        closing.cancel()
        with pytest.raises(asyncio.CancelledError):
            await closing
        assert type(recorder.write('one', 'later')) is Error
        result = await recorder.aclose()
        assert result.settled and recorder.worker.process.exitcode is not None
        assert result.discarded >= 1
        with HistoryReader(recorder.path) as reader:
            assert reader.completeness['state'] == 'open'
    asyncio.run(run())


def test_durable_completeness_requires_final_loss_status(tmp_path):
    async def run():
        recorder = Recorder(tmp_path)
        assert type(await recorder.astart()) is Ok
        assert type(recorder.write('one', 'event', payload=b'original')) is Ok
        assert type(await recorder.flush()) is Ok
        with HistoryReader(recorder.path) as reader:
            assert reader.completeness['state'] == 'open'
        assert type(recorder.write('one', 'oversize', payload=b'x' * 65537)) is Error
        assert (await recorder.aclose()).settled
        with HistoryReader(recorder.path) as reader:
            assert reader.completeness == dict(state='incomplete', admission_loss=1, writer_loss=0)
            assert len(list(reader.events())) == 1
        complete = Recorder(tmp_path)
        assert type(await complete.astart()) is Ok
        complete.write('one', 'event')
        assert type(await complete.flush()) is Ok
        assert (await complete.aclose()).settled
        with HistoryReader(complete.path) as reader:
            assert reader.completeness == dict(state='complete', admission_loss=0, writer_loss=0)
    asyncio.run(run())


@pytest.mark.parametrize('zero', [False, True])
def test_short_chunk_writes_complete_or_leave_no_committed_index(tmp_path, monkeypatch, zero):
    store = DurableStore(tmp_path)
    original = Path.open
    class ShortWriter:
        def __init__(self, stream):
            self.stream = stream
        def __enter__(self):
            return self
        def __exit__(self, *args):
            self.stream.close()
        def write(self, value):
            return 0 if zero else self.stream.write(value[:max(1, len(value) // 2)])
        def flush(self):
            return self.stream.flush()
        def fileno(self):
            return self.stream.fileno()
    def opened(path, mode='r', *args, **kwargs):
        stream = original(path, mode, *args, **kwargs)
        return ShortWriter(stream) if path.suffix == '.tmp' and mode == 'wb' else stream
    monkeypatch.setattr(Path, 'open', opened)
    if zero:
        with pytest.raises(OSError, match='short chunk write'):
            store.commit(event(observation(1)))
        assert store.db.execute('SELECT count(*) FROM events').fetchone()[0] == 0
    else:
        assert store.commit(event(observation(1)))['inserted']
        with HistoryReader(tmp_path) as reader:
            assert len(list(reader.events())) == 1 and not reader.losses
    store.close()
