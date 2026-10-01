"""Actual mapping admission/application; synthetic geometry, no timing or survey proof."""
from copy import deepcopy
import json
import math

import numpy as np
import pytest

from rrv2.mapping.live_map import LiveMap, MapConfig
from rrv2.mapping.state import MappingState, MappingWork
from rrv2.protocol.types import Code, Error, Ok
from test_geometry import frame, snapshot


def owner(calibrated=False):
    value = MappingState()
    if calibrated:
        value.bind_config(snapshot())
    else:
        value.initialize(True)
    value.map.cfg.match = False
    value.map.cfg.keep_hits = True
    value.map.hits = []
    value.map.add_pose(50, 0, 0, 0)
    value.map.add_pose(150, .1, 0, 0)
    return value


@pytest.mark.parametrize('calibrated', [False, True])
def test_paused_work_retains_original_data_and_pose_without_rewinding_latest(calibrated):
    value = owner(calibrated)
    raw = frame(zone=36)
    result = value.admit_frame(raw, 100, 1, True)
    assert type(result) is Ok and type(result.value) is MappingWork
    assert value.tof == raw and value.tof is not raw and value.map.frames == 0
    saved = deepcopy(value.tof)
    raw['dist'][36][0] = 900
    later = frame(zone=36, raw=800); later['esp_millis'] = 110
    assert type(value.admit_frame(later, 110, 2, True)) is Ok
    value.map.add_pose(200, 99, 99, 1)
    value.map.odom_at = lambda _: pytest.fail('deferred work reread newer pose')
    assert value.apply_frame(result.value) == Ok(None)
    reference = owner(calibrated)
    reference.map.add_frame(saved, 100)
    np.testing.assert_array_equal(value.map.grid, reference.map.grid)
    assert value.map.hits == reference.map.hits
    assert value.tof == later and value.last_tof_at == 2
    assert value.apply_frame(result.value) == Error(Code.STALE)


@pytest.mark.parametrize('calibrated', [False, True, None])
def test_synchronous_adapter_preserves_existing_results_and_clamped_pose(calibrated):
    value = owner(calibrated) if calibrated is not None else MappingState()
    reference = owner(calibrated).map if calibrated is not None else None
    if value.map:
        value.map.poses.clear(); value.map.add_pose(80, 1, 2, .1)
        reference.poses.clear(); reference.add_pose(80, 1, 2, .1)
        reference.add_frame(frame(zone=36), 100)
    raw = frame(zone=36)
    assert value.receive_frame(raw, 100, 1, True) is None
    assert value.tof is raw and value.tof_at == {0: 1} and value.last_tof_at == 1
    if reference:
        np.testing.assert_array_equal(value.map.grid, reference.grid)
        assert value.map.frames == reference.frames
        assert value.admit_frame(raw, 100, 2, True) == Error(Code.NOT_READY)
    else:
        assert value.admit_frame(raw, 100, 2, True) == Ok(None)


@pytest.mark.parametrize('problem', ['missing','single','before','after','gap','backward','duplicate','nan','unanchored','wrap'])
def test_missing_genuine_alignment_keeps_observation_without_projection(problem):
    value = owner(); at = 100; anchored = True
    if problem == 'missing': value.map.poses.clear()
    elif problem == 'single': value.map.poses.pop()
    elif problem == 'before': at = 49
    elif problem == 'after': at = 151
    elif problem == 'gap': value.map.poses[-1] = (400, 1, 0, 0)
    elif problem == 'backward': value.map.poses.append((90, 1, 0, 0))
    elif problem == 'duplicate': value.map.poses.append(value.map.poses[-1])
    elif problem == 'nan': value.map.poses[-1] = (150, math.nan, 0, 0)
    elif problem == 'unanchored': anchored = False
    else: value.map.poses[0] = (2**32-1, 0, 0, 0)
    raw = frame(); raw['esp_millis'] = at
    assert value.admit_frame(raw, at, 1, anchored) == Error(Code.NOT_READY)
    assert value.tof == raw and value.last_tof_at == 1 and value.map.frames == 0


@pytest.mark.parametrize('change', [
    lambda f: f.update(sensor=True), lambda f: f.update(sensor=3),
    lambda f: f.update(esp_millis=-1), lambda f: f.update(esp_millis=True),
    lambda f: f['dist'].__setitem__(0, 'bad'), lambda f: f['dist'].__setitem__(0, [True]),
    lambda f: f['dist'].__setitem__(0, [math.nan]), lambda f: f['dist'].__setitem__(0, [32768]),
    lambda f: f['dist'].__setitem__(0, []), lambda f: f['dist'].__setitem__(0, [1,2]),
    lambda f: f['status'].__setitem__(0, [True]), lambda f: f['status'].__setitem__(0, [256]),
    lambda f: f['status'].__setitem__(0, [5,5]), lambda f: f['status'].pop(),
    lambda f: f.update(resolution=16), lambda f: f.update(targets_per_zone=2),
    lambda f: f.update(sig=[[0]]), lambda f: f.update(amb=['bad']*64),
    lambda f: f.update(extra=object()), lambda f: f.update(extra='x'*65536)])
def test_malformed_decoded_shape_rejected_before_safety_mutation(change):
    value = owner(); value.receive_frame(frame(raw=750), 100, .5, False)
    before = deepcopy((value.tofs, value.tof_at, value.tof, value.last_tof_at))
    raw = frame(); change(raw)
    assert value.admit_frame(raw, 100, 1, True) == Error(Code.INVALID)
    assert (value.tofs, value.tof_at, value.tof, value.last_tof_at) == before
    assert value.map.frames == 0


@pytest.mark.parametrize('now', [-1, True, math.nan, math.inf, 2**64, '1'])
def test_bad_receipt_cannot_publish(now):
    value = owner()
    assert value.admit_frame(frame(), 100, now, True) == Error(Code.INVALID)
    assert not value.tofs and value.last_tof_at == 0


@pytest.mark.parametrize('raw,status', [(-32768,255),(0,0),(32767,9),(-1,5)])
def test_valid_wire_bad_measurements_are_observations(raw,status):
    value = owner()
    assert type(value.admit_frame(frame(raw=raw,status=status),100,1,True)) is Ok
    assert value.tof['dist'][0] == [raw] and value.tof['status'][0] == [status]


@pytest.mark.parametrize('change', ['reset','prepared_reset','map','grid','settings','geometry','config'])
def test_context_retirement_rejects_old_work(change):
    value = owner(); work = value.admit_frame(frame(),100,1,True).value
    if change == 'reset': value.reset(True)
    elif change == 'prepared_reset': value.prepare_reset(True)()
    elif change == 'map': value.map = LiveMap()
    elif change == 'grid': value.map.grid = value.map.grid.copy()
    elif change == 'settings': value.map.cfg.max_range_m += .1
    elif change == 'geometry': value.map.geometry = owner(True).map.geometry
    else: value.bind_config(snapshot())
    assert value.apply_frame(work) == Error(Code.STALE)
    assert value.map.frames == 0


def test_order_integrity_and_bounded_exhaustion():
    value = owner()
    first = value.admit_frame(frame(),100,1,True).value
    second = value.admit_frame(frame(),100,2,True).value
    assert value.apply_frame(second) == Ok(None)
    assert value.apply_frame(first) == Error(Code.STALE)
    other = owner(); other.admit_frame(frame(),100,1,True)
    assert other.apply_frame(first) == Error(Code.INVALID)
    changed = json.loads(first.payload); changed['body']['pose'][0] = 100
    assert value.apply_frame(MappingWork(json.dumps(changed).encode())) == Error(Code.INVALID)
    value._work_ordinal = 2**64-1
    assert value.admit_frame(frame(),100,3,True) == Error(Code.FULL)
    assert value.tof_at[0] == 3
    assert value.admit_frame(frame(),100,2,True) == Error(Code.STALE)
    with pytest.raises(ValueError): MappingWork(b'x'*65537)


def test_retired_map_not_retained_by_work_or_context():
    import gc
    import weakref
    value=owner();work=value.admit_frame(frame(),100,1,True).value
    old=weakref.ref(value.map)
    value.reset(True);gc.collect()
    assert old() is None
    assert value.apply_frame(work)==Error(Code.STALE)


def test_captured_turn_classification_does_not_read_latest_history():
    value=owner();value.map.cfg.match=True
    work=value.admit_frame(frame(zone=36),100,1,True).value
    value.map.add_pose(160,0,0,3)
    seen=[]
    value.map._match_and_integrate=lambda at,*,steady:seen.append((at,steady))
    assert value.apply_frame(work)==Ok(None)
    assert seen==[(100,True)]


def test_collected_calibrated_geometry_removal_never_falls_back_to_legacy():
    import gc
    import weakref
    value=owner(True)
    work=value.admit_frame(frame(zone=36),100,1,True).value
    old=weakref.ref(value.map.geometry)
    value.map.geometry=None;gc.collect()
    assert old() is None
    assert value.apply_frame(work)==Error(Code.STALE)
    assert value.map.frames==value.map.rays==0 and not value.map.pending
