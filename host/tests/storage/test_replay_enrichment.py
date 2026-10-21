from dataclasses import replace
import hashlib
import math
import json

import pytest
import fleet_protocol as wire
from rrv2.mapping.values import Observation, ObservationId
from rrv2.mapping.projection import LIVE, name
from rrv2.mapping.historical import Historical
from rrv2.mapping.submaps import Submaps
from rrv2.storage.codec import encode
from rrv2.storage.store import DurableStore, HistoryReader
from rrv2.storage.replay import ReplayJob

REVISION = (1, 1, b'r'*32)
DRIVE = dict(left=dict(encoder_sign=1, motor_sign=1, diameter_m=1/math.pi, counts_per_rev=1000),
             right=dict(encoder_sign=1, motor_sign=1, diameter_m=1/math.pi, counts_per_rev=1000),
             track_width_m=.2, swap_sides=False, wheel_speed_at_full_pwm_mps=1., imu_yaw_sign=1)
CANONICAL = json.dumps(dict(calibration=dict(revision=1, drive=DRIVE)), sort_keys=True).encode()
REVISION = (1, 1, hashlib.sha256(CANONICAL).digest())
CALIBRATION = dict(revision=REVISION, drive=DRIVE, canonical=CANONICAL)


def state(number, *, count=None, origin=False):
    count = (number-1)*100 if count is None else count
    signed = (count+2**31) % 2**32-2**31
    value = Observation(ObservationId(1, 2, 'state', number*2), REVISION, None,
        'odom/original' if origin else None, number*100000, None, 10 if origin else None,
        (0., 0., 0.) if origin else None, wire.STATE_DATA.pack(signed, signed, 0, 0, -20, 3, 50000, 0),
        'state', native_epoch=3)
    definition = dict(algorithm=LIVE, origin=value.id.key, calibration=CALIBRATION,
                      frame=value.frame, parameters=()) if origin else None
    if definition:
        value = replace(value, projection=name(definition), serialized_ms=0)
    return dict(kind='observation', observation=value.value(), geometry=(),
                delivery=dict(session=5, generation=6, arrival_ns=7, historical=not origin),
                calibration=CALIBRATION if origin else None, projection_definition=definition)


def test_source_enrichment_orders_and_retained_named_projection_conflicts(tmp_path):
    for first_live in (False, True):
        store = DurableStore(tmp_path / str(first_live))
        live = state(1, origin=True)
        raw = state(1)
        raw['observation']['sensor_generation'] = 4
        first, second = (live, raw) if first_live else (raw, live)
        inserted = store.commit(first)
        updated = store.commit(second)
        assert inserted['inserted'] and not updated['inserted'] and updated['changed']
        assert store.db.execute('SELECT count(*) FROM events').fetchone() == (1,)
        assert store.db.execute('SELECT count FROM deliveries').fetchone() == (2,)
        with HistoryReader(store.directory) as reader:
            stored = next(reader.events())[1]
        observation = Observation.read(stored['observation'])
        assert observation.received_ns == 10 and observation.serialized_ms == 0
        assert observation.pose == (0., 0., 0.) and observation.sensor_generation == 4
        alternative = dict(live)
        definition = dict(live['projection_definition'], parameters=('alternate',))
        alternative['projection_definition'] = definition
        alternative['observation'] = replace(Observation.read(live['observation']),
            pose=(1., 0., 0.), projection=name(definition)).value()
        assert store.commit(alternative)['status'] == 'ok'
        assert store.db.execute('SELECT count(*) FROM conflicts').fetchone() == (0,)
        alternative['observation']['pose'] = (2., 0., 0.)
        assert store.commit(alternative)['changed']
        assert store.db.execute('SELECT count FROM conflicts').fetchone() == (1,)
        changed = dict(raw, observation=dict(raw['observation'], acquired_us=200000))
        assert store.commit(changed)['status'] == 'conflict'
        store.close()


def test_legacy_hash_is_not_reinterpreted(tmp_path):
    old = replace(Observation.read(state(1)['observation']), format_version=1)
    assert 'format_version' not in old.value()
    assert Observation.read(old.value()).content_hash == old.content_hash
    store = DurableStore(tmp_path)
    first = dict(state(1), observation=old.value())
    store.commit(first)
    store.commit(state(1, origin=True))
    assert store.db.execute('SELECT 1 FROM compatible_digests WHERE digest=?', (old.content_hash,)).fetchone()
    store.close()


def test_historical_travel_rollover_checkpoint_and_tail(tmp_path):
    history = Historical()
    checkpoint = None
    for number in range(1, 91):
        item = state(number, count=2**31-1000+(number-1)*100, origin=number == 1)
        history.consume(number, item)
        if number == 45:
            checkpoint = history.checkpoint()
            recovered = Historical(Submaps.restore(checkpoint.state))
            assert recovered.checkpoint() == checkpoint
        elif number > 45:
            recovered.consume(number, item)
    assert history.pose == pytest.approx((8.9, 0., 0.), abs=1e-12)
    assert history.maps.ordinal > 1
    assert history.checkpoint() == recovered.checkpoint()
    assert not any(reason == 'source_gap' for reason, _ in history.maps.losses)
    unknown = Historical()
    for number in (1, 2, 3):
        unknown.consume(number, state(number))
    assert unknown.pose is None and unknown.maps.snapshot() is None
    history.consume(91, state(100))
    assert history.unknown


def test_bounded_canonical_job_and_durable_projection_enrichment(tmp_path):
    store = DurableStore(tmp_path)
    for number in (3, 1, 2):
        store.commit(state(number, origin=number == 1))
    job = ReplayJob(tmp_path, 1)
    projected = []
    while not job.done:
        projected.extend(job.advance(1))
    assert job.reconstruction.pose == pytest.approx((.2, 0., 0.))
    mutation = store.coverage()['prefix']['mutation']
    for value in projected:
        assert store.commit(value)['status'] == 'ok'
    assert store.coverage()['prefix']['mutation'] == mutation
    with HistoryReader(tmp_path) as reader:
        saved = [v for _, v in reader.events(canonical=True)]
        observations = [Observation.read(v['observation']) for v in saved]
    assert all(v.get('calibration') is None for v in saved[1:])
    assert [o.pose[0] for o in observations] == pytest.approx([0., .1, .2])
    assert store.db.execute('SELECT sum(count) FROM deliveries').fetchone() == (3,)
    store.close()


@pytest.mark.parametrize('field,value', [
    ('anchor', (100000, 0, 0, 'bad')), ('anchor', ('bad', 0, 0, None)),
    ('pose', (float('nan'), 0., 0.)), ('pose', (0., 0.)),
    ('floors', (('state', ('bad', 1)),)), ('floors', (('state', (1, 1)), ('state', (2, 2)))),
    ('definition', {}), ('calibration', {}), ('pending', ((1, {}),)),
    ('gaps', ((b'bad', {}),)), ('segment', (1, 2, None, 'bad')),
])
def test_malformed_inner_history_checkpoint_refuses(field, value):
    from rrv2.storage.codec import decode
    from rrv2.mapping.values import STATE_BYTES
    history = Historical()
    history.consume(1, state(1, origin=True))
    checkpoint = history.checkpoint()
    bad = decode(checkpoint.state, STATE_BYTES, 32768)
    bad['historical'][field] = value
    with pytest.raises((ValueError, KeyError, TypeError)):
        Submaps.restore(encode(bad, STATE_BYTES, 32768))


def test_native_gap_blocks_unsupported_interval_and_recovers_matching_evidence(tmp_path):
    from dataclasses import asdict
    from rrv2.protocol.replay import Source, ReplayGap, encode as replay_bytes
    from rrv2.protocol.types import Identity, Revision
    source = Source(1, 2, 2, revision=Revision(*REVISION), native_epoch=3)
    gap = ReplayGap(Identity(1, 2, 5), source, 3, 3, 150000, 150000, 1, 90, 4)
    saved = dict(kind='retention_gap', payload=replay_bytes(gap), identity=asdict(gap.delivery), delivery={})
    store = DurableStore(tmp_path)
    store.commit(state(1, origin=True)); store.commit(state(2)); store.commit(saved)
    assert not store.commit(saved)['changed']
    job = ReplayJob(tmp_path, 1)
    while not job.done:
        job.advance(1)
    assert job.reconstruction.unknown
    recovered = Historical(Submaps.restore(job.reconstruction.checkpoint().state))
    assert recovered.unknown and len(recovered.gaps) == 1
    midpoint = state(1)
    value = Observation.read(midpoint['observation'])
    midpoint['observation'] = replace(value, id=replace(value.id, sequence=3), acquired_us=150000,
        payload=wire.STATE_DATA.pack(50, 50, 0, 0, -20, 3, 50000, 0)).value()
    store.commit(midpoint)
    job = ReplayJob(tmp_path, 1)
    while not job.done:
        job.advance(1)
    assert not job.reconstruction.unknown and not job.reconstruction.gaps
    assert job.reconstruction.pose == pytest.approx((.1, 0., 0.))
    store.close()


def test_finite_replay_then_live_enrichment_and_origin_retirement(tmp_path):
    import asyncio
    from rrv2.mapping.state import MappingState
    from rrv2.mapping.values import Delivery
    from rrv2.protocol.types import Identity, Ok
    from rrv2.storage.recorder import Recorder
    from rrv2.workers import MapperSlots
    async def until(predicate):
        async with asyncio.timeout(4):
            while not predicate():
                await asyncio.sleep(.005)
    async def run():
        recorder, slots = Recorder(tmp_path), MapperSlots(1)
        assert type(await recorder.astart()) is Ok
        mapping = MappingState()
        mapping.configure_runtime(slots, recorder)
        mapping.bind_runtime(Identity(1, 2, 5), 6, lambda: True)
        mapping._calibration = lambda revision: CALIBRATION
        try:
            for number in (1, 2):
                assert type(mapping.receive_replay(Observation.read(state(number)['observation']),
                    Delivery(5, 6, 7, True))) is Ok
            await until(lambda: type(mapping.revision(historical=True)) is Ok)
            assert mapping.revision(historical=True).value.root == b''
            live = state(1, origin=True)
            mapping._projection_definition = live['projection_definition']
            assert type(mapping._admit(Observation.read(live['observation']), Delivery(5, 6, 8))) is Ok
            await until(lambda: mapping.revision(historical=True).value.root != b'')
            assert type(await recorder.flush()) is Ok
            with HistoryReader(recorder.path) as reader:
                values = [Observation.read(v['observation']) for _, v in reader.events() if v['kind']=='observation']
            assert sorted(o.pose[0] for o in values) == pytest.approx([0., .1])
            mapping._start_history()
            old = mapping._worker
            assert mapping._history_active
            assert (await mapping.retire_origin()).settled
            assert not mapping._history_active and not mapping._history_dirty
            assert old.process.exitcode is not None
            mapping._history_revision = None
            assert type(mapping.receive_replay(Observation.read(state(3)['observation']), Delivery(5, 6, 9, True))) is Ok
            await until(lambda: type(mapping.revision(historical=True)) is Ok)
            assert mapping.revision(historical=True).value.root
        finally:
            mapping.retire_runtime()
            assert (await slots.close()).settled
            assert (await recorder.aclose()).settled
    asyncio.run(run())


def test_capture_commit_does_not_wait_for_historical_snapshot(tmp_path):
    import time
    store = DurableStore(tmp_path)
    store.commit(state(1, origin=True))
    with HistoryReader(tmp_path) as reader:
        began = time.monotonic()
        assert store.commit(state(2))['inserted']
        assert time.monotonic() - began < 1
        assert store.db.execute('PRAGMA busy_timeout').fetchone() == (5000,)
        assert len(list(reader.events())) == 1
    store.close()


@pytest.mark.parametrize('kind', ['status', 'delivery', 'enrichment', 'observation'])
def test_held_snapshot_bounds_wal_and_reopens_committed_prefix(tmp_path, kind):
    from rrv2.storage.store import usage
    store = DurableStore(tmp_path, quota=512*1024)
    original = state(1, origin=True)
    store.commit(original)
    accepted = 0
    with HistoryReader(tmp_path) as reader:
        for number in range(1, 1025):
            value = (dict(kind='status', admission_loss=number, writer_loss=0) if kind=='status'
                     else original if kind=='delivery' else state(number+1))
            if kind=='enrichment':
                value = dict(original)
                definition = dict(original['projection_definition'], parameters=(number,))
                value['projection_definition'] = definition
                value['observation'] = replace(Observation.read(original['observation']),
                    projection=name(definition)).value()
                if number > 8:
                    value = dict(original, delivery=dict(original['delivery'], arrival_ns=number))
            receipt = store.commit(value)
            assert usage(tmp_path) <= store.quota
            if receipt['status'] == 'full':
                break
            assert receipt['status'] == 'ok'
            accepted += 1
        else:
            pytest.fail('held snapshot never reached bounded quota refusal')
        assert accepted and reader.watermark == 1
        assert (tmp_path/'capture.sqlite-wal').exists() and (tmp_path/'capture.sqlite-shm').exists()
        count = store.db.execute('SELECT count(*) FROM events').fetchone()[0]
    store.close()
    reopened = DurableStore(tmp_path, quota=512*1024)
    assert reopened.db.execute('SELECT count(*) FROM events').fetchone()[0] == count
    assert reopened.commit(dict(kind='status', admission_loss=accepted, writer_loss=0))['status'] == 'ok'
    reopened.close()


def test_late_gap_invalidates_materialized_projection(tmp_path):
    from dataclasses import asdict
    from rrv2.protocol.replay import Source, ReplayGap, encode as replay_bytes
    from rrv2.protocol.types import Identity, Revision
    store = DurableStore(tmp_path)
    store.commit(state(1, origin=True)); store.commit(state(2))
    job = ReplayJob(tmp_path, 1)
    while not job.done:
        for item in job.advance():
            store.commit(item)
    gap = ReplayGap(Identity(1, 2, 5), Source(1, 2, 2, revision=Revision(*REVISION), native_epoch=3),
                    3, 3, 150000, 150000, 1, 90, 4)
    store.commit(dict(kind='retention_gap', payload=replay_bytes(gap), identity=asdict(gap.delivery), delivery={}))
    job = ReplayJob(tmp_path, 1)
    invalidations = []
    while not job.done:
        for item in job.advance():
            if item['observation']['gap']:
                invalidations.append(item)
            store.commit(item)
    assert job.reconstruction.unknown and invalidations
    assert store.db.execute('SELECT sum(conflicts) FROM source_evidence').fetchone()[0] > 0
    assert store.db.execute('SELECT count(*) FROM conflicts').fetchone()[0] == 1
    store.close()


def crash_replay_write(path, stage, value):
    store = DurableStore(path, fault=stage)
    store.commit(value)


@pytest.mark.parametrize('stage,committed', [('file', False), ('fsync', False),
    ('rename', False), ('index', False), ('commit', True), ('receipt', True)])
@pytest.mark.parametrize('kind', ['enrichment', 'checkpoint'])
def test_interrupted_historical_commit_recovers_deterministic_tail(tmp_path, stage, committed, kind):
    import multiprocessing
    from rrv2.storage.replay import replay
    store = DurableStore(tmp_path)
    first = state(1, origin=kind=='checkpoint')
    first_ordinal = store.commit(first)['ordinal']
    history = Historical()
    history.consume(first_ordinal, first)
    checkpoint = history.checkpoint()
    store.commit(dict(kind='checkpoint', robot='1', watermark=checkpoint.watermark,
        state=checkpoint.state, checksum=checkpoint.checksum))
    second = state(2)
    second_ordinal = store.commit(second)['ordinal']
    history.consume(second_ordinal, second)
    checkpoint = history.checkpoint()
    value = (state(1, origin=True) if kind=='enrichment' else dict(kind='checkpoint', robot='1',
        watermark=checkpoint.watermark, state=checkpoint.state, checksum=checkpoint.checksum))
    store.close()
    process = multiprocessing.get_context('spawn').Process(target=crash_replay_write,
        args=(str(tmp_path), stage, value))
    process.start(); process.join(5)
    assert process.exitcode == 73
    recovered = replay(tmp_path, 1)
    complete = replay(tmp_path, 1, use_checkpoint=False)
    assert recovered.checkpoint() == complete.checkpoint()
    historical = Historical(recovered)
    assert historical.pose == (pytest.approx((.1, 0., 0.)) if kind=='checkpoint' or committed else None)
    with HistoryReader(tmp_path) as reader:
        observations = [Observation.read(v['observation']) for _, v in reader.events() if v['kind']=='observation']
    if kind=='enrichment':
        assert observations[0].received_ns == (10 if committed else None)
        assert observations[0].pose == ((0., 0., 0.) if committed else None)


def test_repeated_prefix_reuses_named_projection_and_excludes_derived_watermark(tmp_path):
    store = DurableStore(tmp_path)
    source = store.commit(state(1, origin=True))['ordinal']
    job = ReplayJob(tmp_path, 1)
    try:
        projected = []
        while not job.done:
            projected.extend(job.advance())
        assert len(projected) == 1
        for value in projected:
            assert store.commit(value)['changed']
        checkpoint = job.reconstruction.checkpoint()
    finally:
        job.close()
    receipt = store.commit(dict(kind='checkpoint', robot='1', watermark=checkpoint.watermark,
        state=checkpoint.state, checksum=checkpoint.checksum))
    assert receipt['ordinal'] > source
    with HistoryReader(tmp_path) as reader:
        assert reader.source_watermark == source < reader.watermark
    job = ReplayJob(tmp_path, 1)
    try:
        while not job.done:
            assert job.advance() == ()
        assert job.reconstruction.maps.watermark == source
    finally:
        job.close()
    store.close()


def test_unknown_geometry_enriches_without_projection_conflict():
    from rrv2.mapping.values import merge_projections
    absent = (None, None, None, False, ())
    known = (None, None, None, False, ('calibrated',))
    for first, second in ((absent, known), (known, absent)):
        assert merge_projections((first,), second) == ((known,), False)
    changed = (*known[:4], ('different',))
    assert merge_projections((known,), changed) == ((known, changed), True)


@pytest.mark.parametrize('evidence', ['complete', 'missing', 'corrupt', 'conflict', 'index', 'unknown', 'huge'])
def test_cumulative_eviction_requires_valid_complete_physical_coverage(tmp_path, evidence):
    from dataclasses import asdict
    from rrv2.protocol.replay import Source, ReplayGap, encode as replay_bytes
    from rrv2.protocol.types import Identity, Revision
    store = DurableStore(tmp_path)
    store.commit(state(1, origin=True)); store.commit(state(2))
    midpoint = state(1)
    item = Observation.read(midpoint['observation'])
    midpoint['observation'] = replace(item, id=replace(item.id, sequence=3), acquired_us=150000,
        payload=wire.STATE_DATA.pack(50, 50, 0, 0, -20, 3, 50000, 0)).value()
    if evidence != 'missing':
        store.commit(midpoint)
    else:
        for _ in range(4):
            store.commit(state(2))
    source = Source(1, 2, 2, revision=Revision(*REVISION), native_epoch=3)
    gap = ReplayGap(Identity(1, 2, 5), source, 2, 4, 100000, 200000, 3, 90, 5, True)
    if evidence == 'unknown':
        gap = replace(gap, first=None, last=None, first_us=None, last_us=None)
    if evidence == 'huge':
        gap = replace(gap, last=2**64-1)
    store.commit(dict(kind='retention_gap', payload=replay_bytes(gap), identity=asdict(gap.delivery), delivery={}))
    key = Observation.read(midpoint['observation']).id.key
    if evidence == 'corrupt':
        chunk = store.db.execute('SELECT c.path FROM events e JOIN chunks c ON c.hash=e.chunk WHERE e.key=?', (key,)).fetchone()[0]
        (tmp_path/chunk).write_bytes(b'corrupt')
    elif evidence == 'index':
        with store.db:
            store.db.execute('UPDATE events SET sequence=? WHERE key=?', ((99).to_bytes(8, 'big'), key))
    elif evidence == 'conflict':
        store.commit(dict(midpoint, observation=dict(midpoint['observation'], acquired_us=160000)))
    job = ReplayJob(tmp_path, 1)
    turns = 0
    try:
        while not job.done:
            job.advance(1)
            turns += 1
            assert turns <= 16
        assert job.reconstruction.unknown is (evidence != 'complete')
        assert bool(job.reconstruction.gaps) is (evidence != 'complete')
        assert any(reason == 'native_retention' for reason, _ in job.reconstruction.maps.losses)
        restored = Historical(Submaps.restore(job.reconstruction.checkpoint().state))
        assert restored.state() == job.reconstruction.state()
        with HistoryReader(tmp_path) as reader:
            assert sum(v['kind'] == 'retention_gap' for _, v in reader.events()) == 1
    finally:
        job.close(); store.close()


def test_cumulative_gap_dominance_preserves_unknown_scope_and_audit():
    from dataclasses import asdict
    from rrv2.protocol.replay import Source, ReplayGap, encode as replay_bytes
    from rrv2.protocol.types import Identity
    history = Historical()
    for n in range(1, 1001):
        gap = ReplayGap(Identity(1, 2, 5), Source(1, 2, 2), 2, n+2, 100000, (n+1)*100000, n, n, 5, True)
        history.add_gap(dict(payload=replay_bytes(gap), identity=asdict(gap.delivery)), 1)
    assert len(history.gaps) == 1 and not history.coverage_unknown
    assert history.maps.loss_count == 1000
    unknown = replace(gap, first=None, last=None, first_us=None, last_us=None, serial=1001)
    history.add_gap(dict(payload=replay_bytes(unknown), identity=asdict(unknown.delivery)), 1)
    history.add_gap(dict(payload=replay_bytes(gap), identity=asdict(gap.delivery)), 1)
    assert len(history.gaps) == 1 and history.gaps[0][0] == replay_bytes(unknown)
    assert Historical(Submaps.restore(history.checkpoint().state)).gaps == history.gaps
