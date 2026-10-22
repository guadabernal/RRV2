import asyncio
from dataclasses import replace
import json
import os
from pathlib import Path

import pytest

from rrv2.mapping.submaps import Submaps
from rrv2.protocol.types import Error, Ok
from rrv2.storage.recorder import Recorder
from rrv2.storage.replay import import_jsonl, replay
from rrv2.storage.store import DurableStore, HistoryReader
from test_durable_store import event, observation


def imu_observation(number, boot):
    import fleet_protocol as wire
    value = observation(number, kind='state', boot=boot)
    return replace(value, id=replace(value.id, stream='imu'), kind='imu',
                   payload=wire.IMU_DATA.pack(number, 0., 0., 0., 1., 0., 0., 0., 0., 0., 9.8, 3))


def test_admission_waits_for_durable_open_and_empty_close(tmp_path):
    async def run():
        recorder = Recorder(tmp_path)
        assert type(recorder.write('one', 'too_early')) is Error
        assert recorder.count == 0
        assert type(await recorder.astart()) is Ok
        with HistoryReader(recorder.path) as reader:
            assert reader.completeness['state'] == 'open'
        assert type(recorder.write('one', 'ready')) is Ok
        assert type(await recorder.flush()) is Ok
        assert (await recorder.aclose()).settled
        empty = Recorder(tmp_path)
        assert (await empty.aclose()).settled
        with HistoryReader(empty.path) as reader:
            assert reader.completeness['state'] == 'complete'
            assert list(reader.events()) == []
    asyncio.run(run())


def test_failed_start_never_admits_or_reports_complete(tmp_path):
    async def run():
        parent = tmp_path / 'file'
        parent.write_bytes(b'occupied')
        recorder = Recorder(parent)
        assert type(await recorder.astart(timeout=.5)) is Error
        assert type(recorder.write('one', 'lost')) is Error
        assert recorder.count == 0
        assert (await recorder.aclose()).settled
        assert recorder.worker.process.exitcode is not None
        assert not recorder.path.exists()
    asyncio.run(run())


def test_native_gap_intervals_checkpoint_and_legacy_ordinals():
    maps = Submaps()
    maps.apply(observation(10, kind='state', boot=2))
    maps.apply(observation(14, kind='state', boot=2))
    assert maps.loss_count == 0
    restored = Submaps.restore(maps.checkpoint().state)
    assert restored.checkpoint() == maps.checkpoint()
    restored.apply(observation(500, kind='state', boot=3))
    assert restored.loss_count == 0
    legacy = Submaps()
    legacy.apply(observation(1, kind='state'))
    legacy.apply(observation(10, kind='state'))
    assert legacy.loss_count == 0
    imu = Submaps()
    imu.apply(imu_observation(10, 2))
    imu.apply(imu_observation(14, 2))
    assert imu.loss_count == 3 and imu.losses[-1][0] == 'source_gap'


def test_explicit_recorded_state_gap_remains_unprojected_in_canonical_replay(tmp_path):
    import fleet_protocol as wire
    store = DurableStore(tmp_path)
    value = replace(observation(21, kind='state', boot=2), gap=True,
                    payload=wire.STATE_DATA.pack(0, 0, 0, 0, -50, 3, 100000, 0))
    try:
        store.commit(event(value))
        store.commit(dict(kind='status', admission_loss=0, writer_loss=0))
        with HistoryReader(tmp_path) as reader:
            saved = next(record['observation'] for _, record in reader.events()
                         if record['kind'] == 'observation')
        assert saved['gap'] and saved['received_ns'] == value.received_ns
        reconstructed = replay(tmp_path, value.id.robot, canonical=True)
        assert reconstructed.live is None
        assert any(reason == 'unprojected' for reason, _ in reconstructed.losses)
    finally:
        store.close()


def test_export_round_trip_preserves_observations_and_archives_checkpoints(tmp_path):
    import fleet_protocol as wire
    source = DurableStore(tmp_path / 'source')
    maps = Submaps()
    originals = []
    for number in range(1, 4):
        value = replace(observation(number, number * .05, kind='state', boot=2**64 - 1),
                        acquired_us=2**64 - 10 + number, received_ns=2**64 - 1,
                        origin_session=2**64 - 1, utc_ns=2**64 - 1,
                        payload=wire.STATE_DATA.pack(0, 0, 0, 0, -50, 3, 100000, 0))
        if number == 3:
            value = replace(value, id=replace(value.id, sequence=2**64 - 1))
        originals.append(event(value))
        ordinal = source.commit(originals[-1])['ordinal']
        maps.apply(value, watermark=ordinal)
    checkpoint = maps.checkpoint()
    source.commit(dict(kind='checkpoint', robot=str(value.id.robot), watermark=checkpoint.watermark,
                       state=checkpoint.state, checksum=checkpoint.checksum))
    source.commit(dict(kind='status', admission_loss=0, writer_loss=0))
    exported = tmp_path / 'source.jsonl'
    with HistoryReader(source.directory) as reader:
        reader.export_jsonl(exported)
        with pytest.raises(FileExistsError):
            reader.export_jsonl(exported)
    destination = DurableStore(tmp_path / 'destination')
    destination.commit(dict(kind='event', record={'before': True}))
    imported_source = import_jsonl(destination, exported)
    assert import_jsonl(destination, exported) == imported_source
    with HistoryReader(destination.directory) as reader:
        rows = [row for _, row in reader.events()]
        observed = [row for row in rows if row['kind'] == 'observation']
        assert observed == originals
        archived = [row for row in rows if row['kind'] == 'source_checkpoint']
        assert len(archived) == 1
        assert archived[0]['state'] == checkpoint.state
        assert archived[0]['watermark'] == checkpoint.watermark
        assert reader.checkpoint(value.id.robot) == (0, None)
    assert replay(source.directory, value.id.robot).snapshot() == replay(
        destination.directory, value.id.robot).snapshot()
    source.close()
    destination.close()


def test_partial_import_exposes_progress_and_incompleteness(tmp_path):
    path = tmp_path / 'legacy.jsonl'
    path.write_text(''.join(json.dumps(dict(event='note', data=os.urandom(20000).hex())) + '\n'
                            for _ in range(25)))
    store = DurableStore(tmp_path / 'destination', quota=512 * 1024)
    with pytest.raises(ValueError) as failed:
        import_jsonl(store, path, source='e' * 32)
    assert 0 < failed.value.committed < 25
    assert failed.value.status == 'full'
    with HistoryReader(store.directory) as reader:
        assert len(list(reader.events())) == failed.value.committed
        assert reader.completeness['state'] == 'incomplete'
    store.close()


@pytest.mark.parametrize('damage', ['missing_header', 'missing_footer', 'corrupt_footer',
                                  'corrupt_chunk', 'open', 'incomplete'])
def test_damaged_or_incomplete_export_never_imports_complete(tmp_path, damage):
    source = DurableStore(tmp_path / 'source')
    source.commit(event(observation(1)))
    if damage != 'open':
        source.commit(dict(kind='status', admission_loss=int(damage == 'incomplete'), writer_loss=0))
    if damage == 'corrupt_chunk':
        next(source.directory.glob('*.chunk')).write_bytes(b'broken')
    path = tmp_path / 'capture.jsonl'
    with HistoryReader(source.directory) as reader:
        reader.export_jsonl(path)
    lines = path.read_text().splitlines()
    if damage == 'missing_header':
        path.write_text('\n'.join(lines[1:]) + '\n')
    elif damage == 'missing_footer':
        path.write_text('\n'.join(lines[:-1]) + '\n')
    elif damage == 'corrupt_footer':
        row = json.loads(lines[-1])
        row['sha256'] = '0' * 64
        path.write_text('\n'.join(lines[:-1] + [json.dumps(row)]) + '\n')
    destination = DurableStore(tmp_path / 'destination')
    if damage in ('missing_header', 'missing_footer', 'corrupt_footer'):
        with pytest.raises(ValueError):
            import_jsonl(destination, path)
    else:
        import_jsonl(destination, path)
    with HistoryReader(destination.directory) as reader:
        assert reader.completeness['state'] != 'complete'
    source.close()
    destination.close()


def test_canonical_rebuild_resolves_native_gap(tmp_path):
    store = DurableStore(tmp_path)
    for number in (1, 3):
        store.commit(event(imu_observation(number, 10)))
    store.commit(dict(kind='status', admission_loss=0, writer_loss=0))
    assert replay(tmp_path, observation(1).id.robot, canonical=True).loss_count == 1
    store.commit(event(imu_observation(2, 10), historical=True))
    rebuilt = replay(tmp_path, observation(1).id.robot, canonical=True)
    assert rebuilt.loss_count == 0 and rebuilt.number == 3
    store.close()


@pytest.mark.parametrize('damage', ['malformed', 'disk'])
def test_import_failure_retains_durable_prefix(tmp_path, damage):
    path = tmp_path / 'legacy.jsonl'
    path.write_text('{"event":"note","data":"first"}\n' +
                    ('{' if damage == 'malformed' else '{"event":"note","data":"second"}\n'))
    store = DurableStore(tmp_path / 'destination')
    original = store.commit
    def commit(value, **kwargs):
        if damage == 'disk' and value.get('record', {}).get('data') == 'second':
            store.fault = 'disk_full'
        return original(value, **kwargs)
    store.commit = commit
    with pytest.raises(ValueError) as failed:
        import_jsonl(store, path)
    assert failed.value.committed == failed.value.inserted == 1
    assert failed.value.line == 2
    with HistoryReader(store.directory) as reader:
        assert reader.completeness['state'] == 'incomplete'
        assert [row['record']['data'] for _, row in reader.events()] == ['first']
    store.close()


@pytest.mark.parametrize('versioned', [False, True])
def test_oversize_input_is_bounded_before_json_decode(tmp_path, monkeypatch, versioned):
    from rrv2.storage.interchange import FORMAT, ROW_BYTES
    path = tmp_path / 'oversize.jsonl'
    header = json.dumps(dict(format=FORMAT, source='a' * 32, watermark='0')) + '\n'
    path.write_text((header if versioned else '') + ' ' * (ROW_BYTES + 100))
    original = Path.open
    reads = []
    class BoundedReader:
        def __init__(self, stream):
            self.stream = stream
        def __enter__(self):
            return self
        def __exit__(self, *args):
            self.stream.close()
        def readline(self, size=-1):
            assert 0 < size <= ROW_BYTES + 1
            raw = self.stream.readline(size)
            reads.append(len(raw))
            return raw
    def opened(file, mode='r', *args, **kwargs):
        stream = original(file, mode, *args, **kwargs)
        return BoundedReader(stream) if file == path and mode == 'rb' else stream
    store = DurableStore(tmp_path / 'destination')
    monkeypatch.setattr(Path, 'open', opened)
    with pytest.raises(ValueError) as failed:
        import_jsonl(store, path)
    assert failed.value.status == 'oversize JSONL row' and failed.value.committed == 0
    assert reads[-1] == (ROW_BYTES if versioned else 65536) + 1
    store.close()


def test_native_gap_inventory_is_bounded_and_survives_reset():
    maps = Submaps()
    for number in range(1, 401, 2):
        value = replace(imu_observation(number, 20), reset=number // 10)
        maps.apply(value)
        maps.sealed.clear()
    assert maps.loss_count == 199
    assert len(maps.losses) == 128
    restored = Submaps.restore(maps.checkpoint().state)
    assert restored.loss_count == 199 and len(restored.losses) == 128
    legacy = Submaps()
    legacy.apply(observation(1, kind='state'))
    legacy.apply(replace(observation(100, kind='state'), reset=1))
    assert legacy.loss_count == 0


def test_import_reports_unavailable_final_status(tmp_path):
    path = tmp_path / 'legacy.jsonl'
    path.write_text('{"event":"note","data":"retained"}\n')
    store = DurableStore(tmp_path / 'destination')
    original = store.commit
    store.commit = lambda value, **kwargs: (dict(status='full', ordinal=0, inserted=False)
                                  if value['kind'] == 'status' else original(value, **kwargs))
    with pytest.raises(ValueError) as failed:
        import_jsonl(store, path)
    assert failed.value.committed == 1 and failed.value.status == 'full'
    assert failed.value.__notes__ == ['incomplete status rejected: full']
    with HistoryReader(store.directory) as reader:
        assert reader.completeness['state'] == 'open'
        assert len(list(reader.events())) == 1
    store.close()


def test_legacy_source_identities_remain_distinct(tmp_path):
    path = tmp_path / 'legacy.jsonl'
    path.write_text('{"robot_id":"000000000001","event":"rx","kind":2,"uptime_ms":1,"data":{}}\n')
    store = DurableStore(tmp_path / 'destination')
    import_jsonl(store, path, source='a' * 32)
    import_jsonl(store, path, source='b' * 32)
    with HistoryReader(store.directory) as reader:
        assert {row['observation']['id']['legacy_source'] for _, row in reader.events()} == {'a' * 32, 'b' * 32}
    store.close()


def test_old_checkpoint_cannot_hide_native_gaps(tmp_path):
    import hashlib
    import fleet_protocol as wire
    from rrv2.mapping.values import STATE_BYTES
    from rrv2.storage.codec import decode, encode
    store = DurableStore(tmp_path)
    maps = Submaps()
    for number in (1, 3):
        value = replace(observation(number, kind='state', boot=12),
                        payload=wire.STATE_DATA.pack(0, 0, 0, 0, -50, 3, 100000, 0))
        ordinal = store.commit(event(value))['ordinal']
        maps.apply(value, watermark=ordinal)
    old = decode(maps.checkpoint().state, STATE_BYTES, 32768)
    old.update(algorithm='rrv2-submaps-1', losses=(), loss_count=0)
    raw = encode(old, STATE_BYTES, 32768)
    store.commit(dict(kind='checkpoint', robot=str(value.id.robot), watermark=ordinal,
                      state=raw, checksum=hashlib.sha256(raw).digest()))
    store.commit(dict(kind='status', admission_loss=0, writer_loss=0))
    recovered = replay(tmp_path, value.id.robot)
    assert recovered.number == 2
    assert not any(reason == 'source_gap' for reason, _ in recovered.losses)
    store.close()
