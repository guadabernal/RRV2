"""Synthetic calibrated rays and actual map/configuration boundaries; no physical claims."""
from dataclasses import FrozenInstanceError
import hashlib
import json
import math
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from rrv2.config.schema import canonical_bytes
from rrv2.config.snapshot import ConfigSnapshot
from rrv2.mapping.geometry import geometry_from_snapshot
from rrv2.mapping.live_map import LiveMap, MapConfig
from rrv2.mapping.state import MappingState
from rrv2.protocol.types import Revision

FIXTURES = Path(__file__).resolve().parents[1] / 'fixtures/config'


def document(layout='plus-bno085'):
    return json.loads((FIXTURES / f'{layout}.resolved.json').read_text())


def snapshot(doc=None, *, active=True, epoch=1):
    doc = document() if doc is None else doc
    raw = canonical_bytes(doc)
    return ConfigSnapshot(int(doc['identity']['robot_key'], 16),
                          Revision(epoch if active else 0, doc['calibration']['revision'], hashlib.sha256(raw).digest()),
                          raw, doc, 'active' if active else 'staged')


def sensor(doc, slot=0):
    return [s for s in doc['calibration']['sensors'] if s['kind'] == 'tof'][slot]


def flat_sensor(doc, slot=0, *, rows=8, origin=(0, 0, 0), quaternion=(0, 0, 0, 1)):
    s = sensor(doc, slot)
    s['base_from_sensor'] = dict(translation_m=list(origin), rotation_xyzw=list(quaternion))
    s['tof'].update(rows=rows, columns=rows, exclude_bottom_rows=0)
    return s


def frame(slot=0, zone=0, raw=500, status=5, n=8):
    dist, statuses = [[0] for _ in range(n*n)], [[0] for _ in range(n*n)]
    dist[zone], statuses[zone] = [raw], [status]
    return dict(sensor=slot, dist=dist, status=statuses, esp_millis=100)


def ray(doc, **values):
    rays = geometry_from_snapshot(snapshot(doc)).project(frame(**values))
    assert len(rays) == 1
    return rays[0]


@pytest.mark.parametrize('layout,angles', [('plus-bno085', (25, 0, -25)), ('cam', (-35, 35))])
def test_layout_sensor_identity_and_declared_yaw(layout, angles):
    doc = document(layout)
    for slot, angle in enumerate(angles):
        s = sensor(doc, slot)
        s['tof']['exclude_bottom_rows'] = 0
        s['base_from_sensor']['translation_m'] = [0, 0, 0]
        projected = ray(doc, slot=slot, zone=4*8+4)
        az = math.radians(angle) + .5*s['tof']['horizontal_fov_rad']/8
        el = .5*s['tof']['vertical_fov_rad']/8
        np.testing.assert_allclose(projected.hit, [.5*math.cos(el)*math.cos(az), .5*math.cos(el)*math.sin(az), .5*math.sin(el)], atol=1e-12)
    if layout == 'cam':
        assert 'center' not in doc['calibration']['sensor_roles']
        with pytest.raises(ValueError, match='missing sensor calibration'):
            geometry_from_snapshot(snapshot(doc)).project(frame(slot=2))


@pytest.mark.parametrize('rows',[4,8])
@pytest.mark.parametrize('axis',['row','column'])
@pytest.mark.parametrize('h_sign',[-1,1])
@pytest.mark.parametrize('v_sign',[-1,1])
def test_rotated_grid_same_physical_ray(rows, axis, h_sign, v_sign):
    doc = document()
    s = flat_sensor(doc, rows=rows)
    s['tof'].update(horizontal_axis=axis, horizontal_sign=h_sign, vertical_sign=v_sign,
                    horizontal_fov_rad=.8, vertical_fov_rad=.4)
    h = rows-1 if h_sign == 1 else 0
    v = rows-1 if v_sign == 1 else 0
    row, col = (h,v) if axis == 'row' else (v,h)
    projected = ray(doc, zone=row*rows+col, n=rows)
    az, el = (rows-1)/2*.8/rows, (rows-1)/2*.4/rows
    np.testing.assert_allclose(projected.hit, [.5*math.cos(el)*math.cos(az), .5*math.cos(el)*math.sin(az), .5*math.sin(el)], atol=1e-12)


def test_quaternion_rotation_full_offsets_and_world_pose():
    doc = document()
    # 90 degree roll: y -> z, z -> -y; then yaw is applied by the map pose.
    flat_sensor(doc, origin=(.2,-.1,.4), quaternion=(math.sqrt(.5),0,0,math.sqrt(.5)))
    projected = ray(doc, zone=36)
    angle = math.pi/4/16
    direction = (.5*math.cos(angle)**2, -.5*math.sin(angle), .5*math.cos(angle)*math.sin(angle))
    expected = np.array((.2,-.1,.4)) + direction
    np.testing.assert_allclose(projected.origin, [.2,-.1,.4])
    np.testing.assert_allclose(projected.hit, expected, atol=1e-12)
    live = LiveMap(MapConfig(match=False, keep_hits=True), geometry=geometry_from_snapshot(snapshot(doc)))
    live.add_pose(100,1,2,math.pi/2)
    live.add_frame(frame(zone=36),100)
    assert live.rays == 1
    np.testing.assert_allclose(live.hits, [[1-expected[1],2+expected[0]]], atol=1e-12)


def test_pitch_floor_filter_uses_rotated_direction_and_sensor_height():
    doc = document()
    # Positive pitch rotates the sensor's forward vector down in the base frame.
    q=(0,math.sin(math.pi/8),0,math.cos(math.pi/8))
    flat_sensor(doc, origin=(.1,.2,.1), quaternion=q)
    g=geometry_from_snapshot(snapshot(doc))
    assert not g.project(frame(zone=36, raw=500))
    assert len(g.project(frame(zone=36,raw=50)))==1


@pytest.mark.parametrize('axis',['row','column'])
@pytest.mark.parametrize('sign',[-1,1])
def test_excluded_bottom_bands_follow_orientation(axis,sign):
    doc=document();s=flat_sensor(doc)
    s['tof'].update(horizontal_axis=axis,vertical_sign=sign,exclude_bottom_rows=2)
    g=geometry_from_snapshot(snapshot(doc))
    for v in range(8):
        row,col=(4,v) if axis=='row' else (v,4)
        excluded=v<2 if sign==1 else v>=6
        assert bool(g.project(frame(zone=row*8+col))) is not excluded


def test_range_correction_gates_and_status_weights():
    doc=document();s=flat_sensor(doc)
    s['tof'].update(range_scale=1.25,range_offset_m=-.125,min_range_m=.1875,max_range_m=.5)
    g=geometry_from_snapshot(snapshot(doc))
    for raw,expected in ((100,False),(250,True),(500,True),(900,False)):
        rays=g.project(frame(zone=36,raw=raw,status=9))
        assert bool(rays)==expected
        if expected:
            assert rays[0].weight==.5
            assert math.dist(rays[0].hit,rays[0].origin)==pytest.approx(raw/1000*1.25-.125)


@pytest.mark.parametrize('raw,status',[(0,5),(-1,5),(65536,5),(10**400,5),(float('nan'),5),(float('inf'),5),(True,5),('500',5),(500,False),(500,5.0),(500,0),(500,255)])
def test_invalid_zones_drop_without_fabricated_rays(raw,status):
    doc=document();flat_sensor(doc)
    assert geometry_from_snapshot(snapshot(doc)).project(frame(raw=raw,status=status))==()


@pytest.mark.parametrize('dist,status',[([],[]),([500],[]),([500,600],[5]),([500]*5,[5]*5),(500,[5]),([500],5)])
def test_malformed_target_arrays_are_invalid_zones(dist,status):
    doc=document();flat_sensor(doc);f=frame()
    f['dist'][0],f['status'][0]=dist,status
    assert geometry_from_snapshot(snapshot(doc)).project(f)==()


@pytest.mark.parametrize('slot',[True,-1,3,'0',None])
def test_unknown_sensor_never_falls_back_to_centre(slot):
    with pytest.raises(ValueError,match='missing sensor calibration'):
        geometry_from_snapshot(snapshot()).project(frame(slot=slot))


@pytest.mark.parametrize('change',[lambda f:f.pop('dist'), lambda f:f['status'].pop(), lambda f:f.update(dist=[500]*16),lambda f:f.update(status='bad')])
def test_grid_shape_is_required(change):
    f=frame();change(f)
    with pytest.raises(ValueError,match='grid'):
        geometry_from_snapshot(snapshot()).project(f)


def test_same_physical_ray_across_profiles_and_quaternion_sign():
    outputs=[]
    for layout,slot,sign in [('plus-bno085',2,1),('cam',1,-1)]:
        doc=document(layout)
        flat_sensor(doc,slot,origin=(.2,.1,.3),quaternion=(0,0,sign*math.sin(.3),sign*math.cos(.3)))
        outputs.append(ray(doc,slot=slot,zone=36))
    assert outputs[0]==outputs[1]


def test_missing_calibration_and_unknown_wire_identity_rejected():
    with pytest.raises(ValueError,match='calibration'):
        geometry_from_snapshot(None)
    with pytest.raises(ValueError):
        geometry_from_snapshot({})
    doc=document();sensor(doc).pop('base_from_sensor')
    with pytest.raises(ValueError):snapshot(doc)
    doc=document();sensor(doc)['id']='OTHER'
    doc['compiled']['sensors'][0]['id']='OTHER';doc['calibration']['sensor_roles']['left']='OTHER'
    with pytest.raises(ValueError,match='wire sensor identity'):
        geometry_from_snapshot(snapshot(doc))


def test_geometry_snapshot_and_rays_detached_immutable():
    doc=document();flat_sensor(doc)
    config=snapshot(doc);g=geometry_from_snapshot(config);r=g.project(frame(zone=36))[0]
    doc['calibration']['sensors'][0]['base_from_sensor']['translation_m'][0]=1
    assert r.origin==(0,0,0)
    with pytest.raises(FrozenInstanceError):r.weight=0
    with pytest.raises(FrozenInstanceError):g.sensors=()
    with pytest.raises(TypeError):config.resolved['calibration']['revision']=99


def configured_state(config):
    state=MappingState();state.bind_config(config);state.initialize(False)
    return state


def test_staged_config_is_not_live_readiness_and_activation_replaces_legacy():
    state=MappingState();state.initialize(True);legacy=state.map
    assert legacy.snapshot()['geometry']['mode']=='legacy-unverified'
    staged=snapshot(active=False);commit=state.prepare_config(staged)
    assert state.map is legacy and state.config_snapshot is None
    commit();assert state.map is None and state.config_snapshot is staged
    state.initialize(True);assert state.map is None
    active=snapshot();state.bind_config(active)
    assert state.map.geometry.snapshot is active and state.map is not legacy
    pose=SimpleNamespace(x_m=0,y_m=0,heading_rad=0)
    state.observe_pose(100,False,True,pose)
    state.receive_frame(frame(zone=36),100,2,True)
    assert state.map.frames==1 and state.map.rays>0
    assert state.map.snapshot()['geometry']['physical_validation']=='not-established'


def test_config_change_prepare_failure_reset_and_removal_never_fallback():
    state=configured_state(snapshot());old=state.map
    old.pending['sentinel']='old'
    doc=document();sensor(doc)['base_from_sensor']['translation_m'][0]=.4
    other=snapshot(doc,epoch=2);commit=state.prepare_config(other)
    assert state.map is old and old.pending
    with pytest.raises(ValueError):state.prepare_config({})
    assert state.map is old
    commit();assert state.map is not old and not state.map.pending
    assert state.map.geometry.snapshot is other
    replacement=state.map;state.reset(False)
    assert state.map is not replacement and state.map.geometry.snapshot is other
    state.bind_config(None);assert state.map is None
    state.initialize(True);state.reset(True)
    assert state.map is None  # configured -> missing cannot opt itself into legacy


def test_reconnect_carry_requires_same_identity_hash_epoch_and_active_geometry():
    config=snapshot();old=configured_state(config);old.trajectory.append((1,2))
    same=configured_state(snapshot());same.carry_from(old)
    assert same.map is old.map and same.trajectory is old.trajectory
    doc=document();sensor(doc)['tof']['horizontal_sign']=-1
    for other in (snapshot(doc),snapshot(epoch=2),snapshot(active=False)):
        new=configured_state(other);current=new.map;new.carry_from(old)
        assert new.map is current and new.trajectory is not old.trajectory
    legacy=MappingState();legacy.initialize(True);legacy.carry_from(old)
    assert legacy.map is not old.map
    configured=configured_state(config);current=configured.map;configured.carry_from(legacy)
    assert configured.map is current


def test_invalid_frame_cannot_mutate_accumulation_or_use_legacy_defaults():
    config=snapshot(document('cam'));state=configured_state(config)
    state.map.add_pose(100,0,0,0)
    before=state.map.grid.copy()
    state.receive_frame(frame(slot=2),100,3,True)
    assert state.map.frames==state.map.rays==0 and state.map.projection_rejected==1
    assert not state.map.pending
    np.testing.assert_array_equal(state.map.grid,before)
    assert state.tof_at[2]==3  # latest transport observation is distinct from accepted map geometry


def test_prepare_allocation_failure_does_not_publish_or_clear_old_map(monkeypatch):
    import rrv2.mapping.state as module
    state=configured_state(snapshot());state.trajectory.append((1,2))
    original_map,original_snapshot,original_path=state.map,state.config_snapshot,state.trajectory
    def fail(*args,**kwargs):
        raise MemoryError('injected allocation failure')
    monkeypatch.setattr(module,'LiveMap',fail)
    with pytest.raises(MemoryError):state.prepare_config(snapshot(epoch=2))
    assert state.map is original_map and state.config_snapshot is original_snapshot
    assert state.trajectory is original_path and list(original_path)==[(1,2)]


def test_other_robot_cannot_inherit_map_and_projection_is_bounded():
    previous=configured_state(snapshot())
    doc=document();doc['identity']['robot_key']='000000000002'
    current=configured_state(snapshot(doc));retained=current.map
    current.carry_from(previous)
    assert current.map is retained and current.map is not previous.map
    flat_sensor(doc)
    g=geometry_from_snapshot(snapshot(doc))
    full=dict(sensor=0,dist=[[500]]*64,status=[[5]]*64)
    result=g.project(full)
    assert len(result)==64 and len({r.zone for r in result})==64
    assert g.project(full)==result
