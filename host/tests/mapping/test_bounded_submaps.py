from dataclasses import replace
import numpy as np
import pytest

from rrv2.mapping.submaps import Submaps
from rrv2.mapping.values import Observation, ObservationId
from rrv2.storage.codec import encode, decode

SOURCE = 'a' * 32


def observation(number, x=0., *, kind='tof', frame='odom/test', boot=None):
    value = dict(sensor=0, esp_millis=number * 100,
                 dist=[[500] for _ in range(64)], status=[[5] for _ in range(64)])
    return Observation(ObservationId(2**64 - 1, boot, 'tof:0' if kind == 'tof' else 'state', number,
                                     SOURCE if boot is None else None),
        None, None, frame, None, (number * 100) % 2**32, 987654321,
        (x, 0., 0.), encode(value) if kind == 'tof' else b'', kind)


def test_twenty_metre_travel_has_bounded_grids_and_no_duplicate_overlap():
    maps = Submaps()
    seen = {}
    for number in range(1, 202):
        value = observation(number, (number - 1) * .1)
        assert maps.apply(value) == 'applied'
        for submap in (*maps.sealed, maps.snapshot()):
            seen[submap.ordinal] = submap
        assert len(maps.sealed) <= 2 and len(maps.live.poses) <= 128
        assert maps.live.n <= 512 and maps.live.hits is None
        assert len(maps.recent) <= 128 and len(maps.cursors) <= 16
    assert maps.ordinal > 10
    assert maps.snapshot().origin[0] > 18
    assert np.frombuffer(maps.snapshot().grid, dtype='<f4').max() > 0
    assert sum(item.observations for item in seen.values()) == 201
    before = maps.snapshot()
    assert maps.apply(value) == 'duplicate'
    assert maps.snapshot() == before
    assert maps.lost_sealed > 0 and all(item.world_from_map is None for item in seen.values())


def test_checkpoint_resumes_complete_algorithm_state_byte_exactly():
    maps = Submaps()
    for number in range(1, 31):
        maps.apply(observation(number, number * .025), watermark=number)
    checkpoint = maps.checkpoint()
    restored = Submaps.restore(checkpoint.state)
    assert restored.checkpoint() == checkpoint
    for number in range(31, 70):
        value = observation(number, number * .025)
        assert maps.apply(value, watermark=number) == restored.apply(value, watermark=number)
    assert maps.checkpoint() == restored.checkpoint()
    assert maps.snapshot().grid == restored.snapshot().grid
    assert maps.snapshot().observed == restored.snapshot().observed


@pytest.mark.parametrize('change', [dict(frame='odom/new'), dict(reset=1),
    dict(revision=(1, 2, bytes(32))), dict(frame=None), dict(gap=True)])
def test_unknown_or_changed_frames_close_the_segment(change):
    maps = Submaps()
    maps.apply(observation(1))
    old = maps.snapshot()
    maps.apply(replace(observation(2), **change))
    assert maps.sealed[0] == old
    assert old.world_from_map is None
    if change.get('gap'):
        assert maps.live is None and maps.losses[-1][0] == 'unprojected'


def test_bounded_codec_rejects_before_large_or_recursive_copy():
    for value in (b'x' * 65537, {'x': [0] * 1000000}, float('nan'), 2**64):
        with pytest.raises(ValueError):
            encode(value)
    raw = encode((2**64 - 1, -2**63, b'payload'))
    assert decode(raw) == (2**64 - 1, -2**63, b'payload')
    with pytest.raises(ValueError):
        decode(raw + b'x')
