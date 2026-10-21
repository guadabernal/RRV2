"""Complementary stationary sensor rays retain independent keyframe admission."""
from dataclasses import asdict
import math

from rrv2.mapping.geometry import SensorGeometry
from rrv2.mapping.submaps import Submaps
from rrv2.mapping.values import Observation, ObservationId
from rrv2.storage.codec import encode


def geometry():
    sensors = []
    for slot in range(3):
        angle = slot * 2 * math.pi / 3
        c, s = math.cos(angle), math.sin(angle)
        sensors.append(asdict(SensorGeometry(str(slot), slot, (0., 0., 0.),
            ((c, -s, 0.), (s, c, 0.), (0., 0., 1.)), 1, 'row', 1, 1,
            .5, .5, .01, 1.2, 1., 0., 0)))
    return tuple(sensors)


def observation(slot, sequence, milliseconds, x=0.):
    return Observation(ObservationId(1, None, f'tof:{slot}', sequence, 'a'*32),
        None, None, 'odom/synthetic', None, milliseconds, 123456789,
        (x, 0., 0.), encode(dict(sensor=slot, dist=((500,),), status=((5,),))), 'tof')


def test_stationary_complementary_sensors_integrate_once_each():
    outcomes = []
    maps = Submaps(lambda *value: outcomes.append(value))
    sensors = geometry()
    for index, slot in enumerate((2, 0, 1)):
        assert maps.apply(observation(slot, 1, 100 * (index + 1)), sensors) == 'applied'
    assert [value[1] for value in outcomes] == ['integrated'] * 3
    endpoints = {(round(value[6][0][2], 3), round(value[6][0][3], 3)) for value in outcomes}
    assert len(endpoints) == 3
    for index, slot in enumerate((2, 0, 1)):
        maps.apply(observation(slot, 2, 400 + 100 * index), sensors)
    assert [value[1] for value in outcomes[3:]] == ['keyframe_skip'] * 3


def test_sensor_keyframes_keep_travel_and_turn_thresholds():
    from dataclasses import replace
    outcomes = []
    maps = Submaps(lambda *value: outcomes.append(value))
    sensors = geometry()
    samples = (observation(0, 1, 100), observation(0, 2, 200, .019),
               observation(0, 3, 300, .021),
               replace(observation(0, 4, 400, .021), pose=(.021, 0., math.radians(1.9))),
               replace(observation(0, 5, 500, .021), pose=(.021, 0., math.radians(2.1))))
    for sample in samples:
        maps.apply(sample, sensors)
    assert [row[1] for row in outcomes] == ['integrated', 'keyframe_skip',
        'integrated', 'keyframe_skip', 'integrated']


def test_mixed_batch_integrates_only_new_sensor_and_freeze_keeps_keys():
    outcomes = []
    maps = Submaps(lambda *value: outcomes.append(value))
    sensors = geometry()
    maps.apply(observation(0, 1, 100), sensors)
    maps.apply(observation(0, 2, 150), sensors)
    maps.apply(observation(1, 1, 200), sensors)
    assert [row[1] for row in outcomes] == ['integrated', 'keyframe_skip', 'integrated']
    assert maps.live.rays == 2
    before = dict(maps.live.keyframes)
    maps.live.cfg.freeze = True
    maps.apply(observation(2, 1, 300), sensors)
    assert outcomes[-1][1] == 'frozen' and maps.live.keyframes == before
    maps.live.cfg.freeze = False
    maps.apply(observation(2, 2, 400), sensors)
    assert outcomes[-1][1] == 'integrated' and len(maps.live.keyframes) == 3


def test_sensor_checkpoint_round_trip_and_legacy_suppression():
    from rrv2.mapping.submaps import map_state, restore_map
    outcomes = []
    maps = Submaps(lambda *value: outcomes.append(value))
    sensors = geometry()
    maps.apply(observation(0, 1, 100), sensors)
    checkpoint = maps.checkpoint()
    restored = Submaps.restore(checkpoint.state)
    assert restored.checkpoint().state == checkpoint.state
    assert restored.live.keyframes == {0: (0., 0., 0.)}
    rays = restored.live.rays
    restored.apply(observation(1, 1, 200), sensors)
    assert restored.live.rays == rays + 1 and set(restored.live.keyframes) == {0, 1}
    restored.apply(observation(0, 2, 300), sensors)
    assert restored.live.rays == rays + 1 and restored.live.skipped == 1
    legacy = map_state(maps.live)
    del legacy['keyframes']
    assert restore_map(legacy).keyframes == {slot: (0., 0., 0.) for slot in range(3)}


def test_sensor_checkpoint_rejects_unbounded_or_invalid_keys():
    import pytest
    from rrv2.mapping.submaps import map_state, restore_map
    maps = Submaps()
    maps.apply(observation(0, 1, 100), geometry())
    value = map_state(maps.live)
    for keys in (((0, (0., 0., 0.)),) * 4, ((3, (0., 0., 0.)),),
                 ((1, (0., 0., 0.)), (0, (0., 0., 0.))),
                 ((0, (float('nan'), 0., 0.)),), ((0, (0., 0.)),)):
        with pytest.raises(ValueError, match='sensor keyframes'):
            restore_map(dict(value, keyframes=keys))


def test_old_global_checkpoint_is_rejected_and_raw_source_rebuilt(tmp_path):
    import hashlib
    import pytest
    from rrv2.mapping.values import STATE_BYTES
    from rrv2.storage.codec import decode
    from rrv2.storage.replay import replay
    from rrv2.storage.store import DurableStore, HistoryReader
    sensors = geometry()
    old_prefix = Submaps()
    store = DurableStore(tmp_path)
    try:
        for index, slot in enumerate((2, 0, 1)):
            sample = observation(slot, index + 1, (index + 1) * 100)
            ordinal = store.commit(dict(kind='observation', observation=sample.value(),
                                        geometry=sensors, delivery=dict(session=1, generation=1,
                                            arrival_ns=sample.received_ns, historical=True)))['ordinal']
            if index == 0:
                old_prefix.apply(sample, sensors, ordinal)
        old = decode(old_prefix.checkpoint().state, STATE_BYTES, 32768)
        old['algorithm'] = 'rrv2-submaps-2'
        old['watermark'] = ordinal
        del old['live']['keyframes']
        raw = encode(old, STATE_BYTES, 32768)
        with pytest.raises(ValueError, match='incompatible checkpoint'):
            Submaps.restore(raw)
        store.commit(dict(kind='checkpoint', robot='1', watermark=ordinal,
                          state=raw, checksum=hashlib.sha256(raw).digest()))
        store.commit(dict(kind='status', admission_loss=0, writer_loss=0))
        with HistoryReader(tmp_path) as reader:
            assert reader.checkpoint(1) == (0, None)
            assert any(reason == 'invalid_checkpoint' for _, reason in reader.losses)
        rebuilt = replay(tmp_path, 1, canonical=True)
        fallback = replay(tmp_path, 1)
        assert rebuilt.live.rays == fallback.live.rays == 3
        assert set(rebuilt.live.keyframes) == set(fallback.live.keyframes) == {0, 1, 2}
        assert rebuilt.live.grid.tobytes() == fallback.live.grid.tobytes()
        assert decode(rebuilt.checkpoint().state, STATE_BYTES, 32768)['algorithm'] == 'rrv2-submaps-3'
        current = decode(rebuilt.checkpoint().state, STATE_BYTES, 32768)
        del current['live']['keyframes']
        with pytest.raises(ValueError, match='missing sensor keyframes'):
            Submaps.restore(encode(current, STATE_BYTES, 32768))
    finally:
        store.close()
