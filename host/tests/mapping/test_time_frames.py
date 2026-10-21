"""Synthetic time/frame evidence through owner services and real runtime capture.

No physical calibration, synchronized clocks, survey alignment or motion proof.
"""
import asyncio
from dataclasses import replace
import json
import math
from pathlib import Path
import struct
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT/'host'))
sys.path.insert(0, str(ROOT/'host/tests/contracts'))
from test_geometry import snapshot, document, flat_sensor
from test_negotiated_runtime import FleetServer, DEMO_TOKEN, PolicyOptions, connect, finish_upgrade, V
from peers import until
import fleet_protocol as wire
import protocol
from rrv2.config import runtime as config_runtime
sys.path.insert(0, str(ROOT/"host/tests"))
from capture_support import capture_text
from rrv2.estimation.service import create_estimator
from rrv2.estimation import service
from rrv2.mapping.state import MappingState
from rrv2.mapping.time_frames import PoseHistory
from rrv2.protocol.features import Sample, SampleStamp
from rrv2.protocol.feature_wire import encode_measurement
from rrv2.protocol.types import Code, Error, Identity, LegacyIdentity, Ok, Pose2, ResetBarrier, Stamp


def sample(cfg, number=1, us=1000000, counts=0, *, identity=V.identity, kind='state', raw_ms=12, yaw=0.):
    if kind == 'state':
        payload = wire.STATE_DATA.pack(counts, counts, 0, 0, -50, 3, 100000, 0)
    elif kind == 'imu':
        payload = wire.IMU_DATA.pack(number, 0, 0, math.sin(yaw/2), math.cos(yaw/2), 0, 0, 0, 0, 0, 0, 3)
    else:
        zones = np.zeros(64, dtype=protocol.ZONE_DTYPE)
        targets = np.zeros(64, dtype=protocol.TARGET_DTYPE)
        zones['ntgt'] = 1
        targets['dist'], targets['status'] = 500, 5
        payload = bytes([0]) + protocol.HEADER_STRUCT.pack(1, 1, number, 0xffffffff, 20, 64, 1, 0, 0, 0, 0, 0, 0, 5, 15, 0) + zones.tobytes() + targets.tobytes()
    return Sample(Stamp(identity, 'tof:0' if kind == 'tof' else kind, number,
                        us, raw_ms, 123456789, None, None, cfg.revision), 0, kind, payload)


def advance(estimator, cfg, **kwargs):
    result = estimator.observe(sample(cfg, **kwargs))
    assert type(result) is Ok, result
    return result.value


def test_first_observation_snapshot_and_detached_unknown_origin():
    cfg = snapshot(); estimator = create_estimator(cfg)
    assert estimator.snapshot() is None
    first = advance(estimator, cfg)
    second = advance(estimator, cfg, number=2, us=1100000, counts=100)
    assert first.pose == Pose2(0.,0.,0.) and second.pose.x_m > 0
    assert first.stamp.received_ns == 123456789 and first.stamp.utc_ns is None
    assert second.status == 'uncertain' and second.covariance[0] > 0
    assert estimator.snapshot() is second


@pytest.mark.parametrize('delta',[0, -1, -(2**31), 2**31, 2**31+1])
def test_legacy_half_range_rejects_without_mutation(delta):
    cfg = snapshot(); estimator = create_estimator(cfg)
    original = sample(cfg, identity=LegacyIdentity(1,10), us=None, raw_ms=2**31)
    first = estimator.observe(original)
    raw = (2**31+delta) & 0xffffffff
    incoming = sample(cfg, identity=LegacyIdentity(1,10), us=None, raw_ms=raw, counts=1)
    assert estimator.observe(incoming) == Error(Code.INVALID if delta == 0 else Code.STALE)
    assert estimator.snapshot() is first.value


def test_legacy_wrap_extends_serialization_without_inventing_acquisition():
    cfg = snapshot(); estimator = create_estimator(cfg); records=[]
    estimator.bind_record_sink(lambda value: records.append(value) or Ok(None))
    advance(estimator,cfg,identity=LegacyIdentity(1,10),us=None,raw_ms=0xfffffff0)
    result=advance(estimator,cfg,number=2,identity=LegacyIdentity(1,10),us=None,raw_ms=84,counts=100)
    assert result.pose.x_m > 0 and result.status == 'uncertain'
    assert records[-1].stamp.acquired_us is None and type(records[-1].identity) is LegacyIdentity
    payload=json.loads(records[-1].payload)
    assert payload['extended_time_us'] == (2**32+84)*1000
    assert payload['time_domain'].startswith('legacy-serialization')


def test_typed_uptime_wrap_is_irrelevant_and_encoder_wrap_is_small_motion():
    cfg=snapshot(); est=create_estimator(cfg)
    advance(est,cfg,counts=2**31-50,raw_ms=0xfffffff0)
    value=advance(est,cfg,number=2,us=1100000,counts=-2**31+50,raw_ms=84)
    assert value.pose.x_m == pytest.approx(100*math.pi*.065/1440)
    assert value.status=='uncertain'


@pytest.mark.parametrize('change', [{'number':1,'counts':1}, {'number':0}, {'number':2,'us':999999},
                                   {'number':2,'us':1000000}, {'identity':Identity(2,99,10)}])
def test_conflicts_stale_time_identity_rejected(change):
    cfg=snapshot(); est=create_estimator(cfg); initial=sample(cfg)
    first=est.observe(initial)
    assert est.observe(initial)==first
    if change.get('number')==0:
        # Older valid acquisition after a later admitted observation.
        advance(est,cfg,number=2,us=1100000)
        incoming=initial
        # Retained identical duplicate remains idempotent.
        assert est.observe(incoming)==first
        return
    result=est.observe(sample(cfg,**change))
    assert type(result) is Error and est.snapshot() is first.value


@pytest.mark.parametrize('case',['long','sparse_jump','jump'])
def test_gap_reanchors_without_integrating_unknown_motion(case):
    cfg=snapshot(); est=create_estimator(cfg); records=[]
    est.bind_record_sink(lambda value: records.append(value) or Ok(None))
    before=advance(est,cfg)
    n=4 if case=='sparse_jump' else 2
    time=6000000 if case=='long' else 1100000
    gap=advance(est,cfg,number=n,us=time,counts=100000)
    assert gap.status=='gap' and gap.pose==before.pose and gap.velocity.v_mps==0
    assert gap.covariance[0]>=1
    after=advance(est,cfg,number=n+1,us=time+100000,counts=100100)
    assert after.pose.x_m==pytest.approx(100*math.pi*.065/1440) and after.status=='uncertain'
    detail=json.loads(records[-2].payload)
    assert detail['unknown_motion'] is True
    assert detail['acquisition_loss'] is None
    assert detail['reason'] == ('interval' if case == 'long' else 'encoder-jump')


def test_sparse_shared_state_ids_preserve_cumulative_encoder_motion_and_original_stamp():
    cfg = snapshot()
    dense, sparse = create_estimator(cfg), create_estimator(cfg)
    records = []
    sparse.bind_record_sink(lambda value: records.append(value) or Ok(None))
    original = None
    for index, sparse_id in enumerate((21, 29, 36, 43)):
        tick = 1_000_000 + index*50_000
        for estimator in (dense, sparse):
            estimator.observe(sample(cfg, kind='imu', number=index+1, us=tick-1_000))
        a = dense.observe(sample(cfg, number=index+1, us=tick, counts=index*20)).value
        original = sample(cfg, number=sparse_id, us=tick, counts=index*20)
        b = sparse.observe(original).value
        assert a.pose == b.pose and a.velocity == b.velocity and a.covariance == b.covariance
        assert b.stamp is original.stamp and b.status == ('uncertain' if index == 0 else 'ready')
    assert b.pose.x_m == pytest.approx(60*math.pi*.065/1440)
    assert all(json.loads(record.payload)['acquisition_loss'] is None for record in records)
    repeated = replace(original, stamp=replace(original.stamp, received_ns=2**64-1))
    assert sparse.observe(repeated) == Ok(b) and sparse.snapshot().stamp is original.stamp
    assert sparse.observe(replace(original, payload=sample(cfg, counts=61).payload)) == Error(Code.INVALID)
    assert sparse.observe(sample(cfg, number=44, us=original.stamp.acquired_us, counts=61)) == Error(Code.STALE)


@pytest.mark.parametrize('identity',[Identity(1,100,10), Identity(1,99,11)])
def test_boot_or_connection_change_creates_discontinuous_origin(identity):
    cfg=snapshot(); est=create_estimator(cfg)
    advance(est,cfg); previous=advance(est,cfg,number=2,us=1100000,counts=100)
    reboot=advance(est,cfg,identity=identity,us=1,counts=999)
    assert reboot.odom_epoch>previous.odom_epoch and reboot.pose==Pose2(0.,0.,0.)
    assert reboot.status=='uncertain'
    assert est.observe(sample(cfg,number=3,us=1200000))==Error(Code.STALE)
    assert create_estimator(cfg).epoch>reboot.odom_epoch


def test_imu_gap_uses_encoder_heading_without_fusing_delayed_rotation():
    cfg=snapshot(); est=create_estimator(cfg)
    assert est.observe(sample(cfg,kind='imu'))==Error(Code.NOT_READY)
    advance(est,cfg)
    est.observe(sample(cfg,kind='imu',number=2,us=1050000,yaw=.05))
    fused=advance(est,cfg,number=2,us=1100000,counts=100)
    assert fused.pose.yaw_rad==pytest.approx(.05,abs=1e-7)
    delayed=advance(est,cfg,number=3,us=1300000,counts=200)
    assert delayed.pose.yaw_rad==fused.pose.yaw_rad and delayed.covariance[8]>fused.covariance[8]
    assert est.observe(sample(cfg,kind='imu',number=3,us=1049999,yaw=1))==Error(Code.STALE)


@pytest.mark.parametrize('time',[999999,1200001,1400000])
def test_interpolation_never_clamps_outside_history(time):
    cfg=snapshot(); est=create_estimator(cfg); history=PoseHistory()
    history.add(advance(est,cfg)); history.add(advance(est,cfg,number=2,us=1200000,counts=100))
    assert history.at(sample(cfg,kind='tof',us=time).stamp) is None
    inside=history.at(sample(cfg,kind='tof',us=1100000).stamp)
    assert inside.x_m==pytest.approx(50*math.pi*.065/1440)


@pytest.mark.parametrize('interval',[250001,500000,500001,3000000])
def test_interpolation_rejects_large_span_or_gap(interval):
    cfg=snapshot(); est=create_estimator(cfg); history=PoseHistory()
    history.add(advance(est,cfg)); history.add(advance(est,cfg,number=2,us=1000000+interval,counts=100))
    assert history.at(sample(cfg,kind='tof',us=1000000+interval//2).stamp) is None


def test_interpolation_heading_shortest_arc_identity_and_retention():
    cfg=snapshot(); est=create_estimator(cfg); history=PoseHistory()
    a=advance(est,cfg);b=advance(est,cfg,number=2,us=1100000)
    history.add(replace(a,pose=Pose2(0.,0.,math.pi-.1)))
    history.add(replace(b,pose=Pose2(1.,0.,-math.pi+.1)))
    p=history.at(sample(cfg,kind='tof',us=1050000).stamp)
    assert abs(p.yaw_rad)==pytest.approx(math.pi) and p.x_m==.5
    assert history.at(sample(cfg,kind='tof',us=1050000,identity=Identity(1,100,10)).stamp) is None
    for n in range(3,140):history.add(advance(est,cfg,number=n,us=1000000+n*100000))
    assert len(history.values)==128 and history.dropped==(11,11)
    assert len(est._retained)==128 and est.retained_bytes<=65536
    assert est.observe(sample(cfg))==Error(Code.STALE)


@pytest.mark.parametrize('proof', [None, lambda _:Error(Code.UNAUTHORIZED), lambda _:True,
                                   lambda _:Ok(1), lambda _: (_ for _ in ()).throw(RuntimeError('private'))])
def test_reset_proof_failure_leaves_every_owned_state_unchanged(proof):
    cfg=snapshot(); est=create_estimator(cfg,validate_reset=proof); advance(est,cfg)
    before=est.__dict__.copy()
    result=est.reset(ResetBarrier(1,cfg.revision),Pose2(2.,3.,.4))
    assert type(result) is Error and est.__dict__==before


def test_reset_is_atomic_nonreentrant_consumed_and_does_not_invent_stamp():
    cfg=snapshot(); nested=[]; barrier=ResetBarrier(1,cfg.revision)
    def proof(value):
        nested.append(est.observe(sample(cfg)))
        nested.append(est.reset(value,Pose2(0.,0.,0.)))
        return Ok(None)
    est=create_estimator(cfg,validate_reset=proof); old=advance(est,cfg)
    assert est.reset(barrier,Pose2(2.,3.,.4))==Ok(None)
    assert nested==[Error(Code.BUSY),Error(Code.BUSY)] and est.snapshot() is None
    assert est.epoch>old.odom_epoch
    current=advance(est,cfg,number=2,us=1200000)
    assert current.pose==Pose2(2.,3.,.4)
    assert est.reset(barrier,Pose2(0.,0.,0.))==Error(Code.STALE)
    newer=snapshot(epoch=2)
    assert est.activate(newer,ResetBarrier(2,cfg.revision))==Ok(None)
    assert est.config is newer and est.snapshot() is None
    assert est.observe(sample(cfg))==Error(Code.STALE)


def test_awaitable_proof_is_closed_and_epoch_exhaustion_fails_closed(monkeypatch):
    cfg=snapshot()
    async def proof(_):return Ok(None)
    est=create_estimator(cfg,validate_reset=proof)
    assert est.reset(ResetBarrier(1,cfg.revision),Pose2(0.,0.,0.))==Error(Code.FAILED)
    advance(est,cfg);before=est.snapshot()
    monkeypatch.setattr(service,'_next_epoch',2**64-1)
    assert est.observe(sample(cfg,identity=Identity(1,100,10)))==Error(Code.FULL)
    assert est.snapshot() is before
    with pytest.raises(OverflowError):create_estimator(cfg)


def test_map_correction_does_not_feed_back_into_local_odom_or_sensor_transform():
    doc=document();flat_sensor(doc);cfg=snapshot(doc)
    est=create_estimator(cfg);mapping=MappingState();mapping.bind_config(cfg)
    for n in (1,2):
        raw=sample(cfg,number=n,us=n*100000,counts=(n-1)*100)
        assert mapping.receive_feature_offline(raw,est.observe(raw).value)==Ok(None)
    old=est.snapshot();mapping.map.corr=(3.,4.,.2)
    third=sample(cfg,number=3,us=300000,counts=200)
    value=est.observe(third).value
    assert mapping.receive_feature_offline(third,value)==Ok(None)
    assert value.pose.x_m==pytest.approx(2*old.pose.x_m)
    frames=mapping.frame_snapshot()
    assert frames.world_from_map is None and frames.map_from_odom==Pose2(3.,4.,.2)
    assert frames.odom_from_base is value.pose and frames.base_from_sensors[0][0]=='sensor/000000000001/A'
    assert mapping.map.pose[0]>3 and value.pose.x_m<.1
    frame=sample(cfg,kind='tof',us=250000)
    assert mapping.receive_feature_offline(frame,value)==Ok(None)
    count=mapping.map.frames
    assert count==1 and mapping.receive_feature_offline(frame,value)==Ok(None) and mapping.map.frames==count
    assert mapping.receive_feature_offline(sample(cfg,kind='tof',number=2,us=400000),value)==Error(Code.NOT_READY)


@pytest.mark.parametrize('case',['sink-error','sink-raise','sink-invalid'])
def test_record_failure_is_explicit_not_durability_or_estimation_failure(case):
    cfg=snapshot();est=create_estimator(cfg)
    def write(_):
        if case=='sink-raise':raise OSError('private')
        return Error(Code.CLOSED) if case=='sink-error' else True
    est.bind_record_sink(write)
    value=advance(est,cfg)
    assert est.snapshot() is value and type(est.record_result) is Error


def test_real_runtime_measurement_and_captured_jsonl_provenance(tmp_path,monkeypatch):
    cfg=snapshot();monkeypatch.setattr(config_runtime,'snapshot_for',lambda _:cfg)
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2',1))
        r,w,t=await connect(server)
        try:
            session=await finish_upgrade(server,r,w,features=1)
            for seq,number,us,counts in ((8,1,1000000,0),(9,2,1100000,100),(10,5,6000000,100000)):
                payload=sample(cfg,number,us,counts).payload
                r.feed_data(V.frame(2,seq,encode_measurement(2,payload,SampleStamp(number,us,cfg.revision)),uptime=0xffffffff).encode())
                await until(lambda: session.estimation.snapshot_estimate() is not None and session.estimation.snapshot_estimate().stamp.acquisition_id==number)
            assert session.estimation.snapshot_estimate().status=='gap'
            rows=[row['record'] for row in map(json.loads,(await capture_text(server.recorder)).splitlines()) if row.get('event')=='record']
            assert len(rows)==3 and {row['event'] for row in rows}=={'estimate'}
            from rrv2.storage.store import HistoryReader
            with HistoryReader(server.recorder.path) as history:
                mapped = [value['observation'] for _, value in history.events() if value['kind']=='observation']
            assert len(mapped)==3 and mapped[-1]['gap']
            assert all(value['reset'] is None and value['acquired_us'] is not None for value in mapped)
            for row in rows:
                assert row['identity']==dict(kind='connected',robot_id=1,boot_id=99,session_id=10)
                assert row['stamp']['serialized_ms']==0xffffffff and row['stamp']['received_ns']>0
                assert row['stamp']['utc_ns'] is row['stamp']['uncertainty_us'] is None
                assert row['revision']['active_hash']==cfg.revision.active_hash.hex()
                detail=json.loads(bytes.fromhex(row['payload_hex']))
                assert detail['source_namespace'] and detail['frames']['odom'].endswith(str(row['reset_epoch']))
            assert json.loads(bytes.fromhex(rows[-1]['payload_hex']))['acquisition_loss'] is None
            assert json.loads(bytes.fromhex(rows[-1]['payload_hex']))['reason'] == 'interval'
            # Existing legacy odometry was never used as negotiated continuity evidence.
            assert session.odom.previous is None
        finally:r.feed_eof();await t;await server.close()
    asyncio.run(run())


def test_gap_disables_projection_until_a_distinct_origin_even_after_reanchor():
    cfg=snapshot();est=create_estimator(cfg);mapping=MappingState();mapping.bind_config(cfg)
    for n,us,count in ((1,1000000,0),(2,6000000,100),(3,6100000,110),(4,6200000,120)):
        raw=sample(cfg,n,us,count);value=est.observe(raw).value
        assert mapping.receive_feature_offline(raw,value)==Ok(None)
    assert mapping.receive_feature_offline(sample(cfg,kind='tof',us=6150000),value)==Error(Code.NOT_READY)
    assert mapping.map.frames==0
    reboot=sample(cfg,identity=Identity(1,100,10),us=1)
    estimate=est.observe(reboot).value
    assert mapping.receive_feature_offline(reboot,estimate)==Ok(None)
    assert mapping.receive_feature_offline(sample(cfg,identity=reboot.stamp.identity,kind='tof',us=1),estimate)==Ok(None)


def test_recorded_retention_intervals_and_idempotent_reception_metadata():
    cfg=snapshot();est=create_estimator(cfg);mapping=MappingState();mapping.bind_config(cfg);records=[]
    est.bind_record_sink(lambda value:records.append(value) or Ok(None))
    for number in range(1,131):
        incoming=sample(cfg,number,1000000+number*10000,number)
        value=est.observe(incoming).value
        assert mapping.receive_feature_offline(incoming,value)==Ok(None)
    loss=json.loads(records[-1].payload)['retention_loss']
    assert loss==[dict(identity=dict(robot_id=1,boot_id=99,session_id=10),stream='state',first=2,last=2)]
    count=len(mapping.trajectory)
    replay=replace(incoming,stamp=replace(incoming.stamp,received_ns=999999999,serialized_ms=999))
    assert est.observe(replay)==Ok(value)
    assert mapping.receive_feature_offline(replay,value)==Ok(None) and len(mapping.trajectory)==count


def test_bad_config_reset_preflight_and_barrier_capacity_do_not_call_proof():
    cfg=snapshot();calls=[];est=create_estimator(cfg,validate_reset=lambda b:calls.append(b) or Ok(None))
    initial=advance(est,cfg)
    assert est.activate(None,ResetBarrier(1,cfg.revision))==Error(Code.INVALID)
    assert est.reset(ResetBarrier(1,snapshot(epoch=2).revision),Pose2(0.,0.,0.))==Error(Code.STALE)
    assert not calls and est.snapshot() is initial
    est._consumed=set(range(1,129))
    assert est.reset(ResetBarrier(129,cfg.revision),Pose2(0.,0.,0.))==Error(Code.FULL)
    assert not calls


def test_legacy_carry_is_discarded_by_actual_typed_owner_on_first_observation():
    cfg=snapshot();old=MappingState();new=MappingState()
    old.bind_config(cfg);new.bind_config(cfg)
    old.map.corr=(4.,5.,.3);old.map.grid[1,1]=8;old.trajectory.append((4,5))
    new.carry_from(old)
    assert new.map is old.map
    est=create_estimator(cfg);incoming=sample(cfg)
    assert new.receive_feature_offline(incoming,est.observe(incoming).value)==Ok(None)
    assert new.map is not old.map and new.map.corr==(0.,0.,0.)
    assert new.map.grid[1,1]==0 and tuple(new.trajectory)==((0.,0.),)


def test_reset_preserves_replay_fence_while_removing_old_sample_snapshot():
    cfg=snapshot();est=create_estimator(cfg,validate_reset=lambda _:Ok(None))
    advance(est,cfg,number=10)
    assert est.reset(ResetBarrier(1,cfg.revision),Pose2(3.,4.,.5))==Ok(None)
    assert est.snapshot() is None
    assert est.observe(sample(cfg,number=10))==Error(Code.STALE)
    value=advance(est,cfg,number=11,us=1100000)
    assert value.pose==Pose2(3.,4.,.5)


@pytest.mark.parametrize('change',[{'us':None},{'cfg_staged':True},{'wrong_revision':True}])
def test_missing_acquisition_inactive_or_revision_mismatch_fail_closed(change):
    cfg=snapshot();est=create_estimator(snapshot(active=False) if change.get('cfg_staged') else cfg)
    incoming=sample(snapshot(epoch=2) if change.get('wrong_revision') else cfg,us=change.get('us',1000000))
    assert type(est.observe(incoming)) is Error and est.snapshot() is None


def test_source_retention_capacity_rejects_new_boot_without_reusing_namespace():
    cfg=snapshot();est=create_estimator(cfg)
    for boot in range(1,65):value=advance(est,cfg,identity=Identity(1,boot,10))
    assert est.observe(sample(cfg,identity=Identity(1,65,10)))==Error(Code.FULL)
    assert est.snapshot() is value


def test_real_runtime_local_ready_does_not_claim_world_alignment(tmp_path,monkeypatch):
    cfg=snapshot();monkeypatch.setattr(config_runtime,'snapshot_for',lambda _:cfg)
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2',1))
        r,w,t=await connect(server)
        try:
            session=await finish_upgrade(server,r,w,features=1)
            for seq,kind,n,us,count in ((8,'imu',1,1000000,0),(9,'state',1,1000000,0),
                                       (10,'imu',2,1050000,0),(11,'state',2,1100000,100)):
                value=sample(cfg,n,us,count,kind=kind)
                kind_id=7 if kind=='imu' else 2
                r.feed_data(V.frame(kind_id,seq,encode_measurement(kind_id,value.payload,SampleStamp(n,us,cfg.revision))).encode())
            await until(lambda: session.estimation.snapshot_estimate() is not None and session.estimation.snapshot_estimate().stamp.acquisition_id==2)
            assert session.estimation.snapshot_estimate().status=='ready'
            assert session.mapping.frame_snapshot() is None
            assert session.mapping._runtime_history.values[-1].status == 'ready'
            rows=[row['record'] for row in map(json.loads,(await capture_text(server.recorder)).splitlines()) if row.get('event')=='record']
            evidence=json.loads(bytes.fromhex(rows[-1]['payload_hex']))
            assert evidence['status']=='ready' and evidence['world_alignment']=='unknown'
            assert not session.ready  # estimate readiness is not motion authorization
        finally:r.feed_eof();await t;await server.close()
    asyncio.run(run())


def test_config_publication_prepares_new_origin_not_old_pose_continuity():
    from rrv2.estimation.state import EstimationState
    from rrv2.estimation.odometry import Odometry
    from rrv2.config import Profile
    owner=EstimationState(Odometry(Profile()))
    cfg=snapshot();owner.bind_config(cfg)
    owner.receive_feature(sample(cfg));prior=owner.receive_feature(sample(cfg,2,1100000,100)).value
    staged=snapshot(active=False,epoch=2);owner.bind_config(staged)
    assert owner.snapshot_estimate() is None
    assert owner.receive_feature(sample(staged))==Error(Code.NOT_READY)
    active=snapshot(epoch=2);commit=owner.prepare_config(active)
    assert owner.config_snapshot is staged
    commit()
    first=owner.receive_feature(sample(active,3,1200000,200)).value
    assert first.pose==Pose2(0.,0.,0.) and first.odom_epoch>prior.odom_epoch and first.status=='uncertain'


def test_old_mapper_epoch_cannot_erase_current_map_or_history():
    cfg=snapshot();est=create_estimator(cfg);mapping=MappingState();mapping.bind_config(cfg)
    old=sample(cfg);a=est.observe(old).value;mapping.receive_feature_offline(old,a)
    new=sample(cfg,identity=Identity(1,100,10));b=est.observe(new).value;mapping.receive_feature_offline(new,b)
    current=mapping.map
    assert mapping.receive_feature_offline(old,a)==Error(Code.STALE)
    assert mapping.map is current and mapping.frame_snapshot().odom.endswith(str(b.odom_epoch))


def populated_mapping():
    cfg=snapshot();est=create_estimator(cfg);mapping=MappingState();mapping.bind_config(cfg)
    incoming=sample(cfg);estimate=est.observe(incoming).value
    assert mapping.receive_feature_offline(incoming,estimate)==Ok(None)
    return cfg,est,mapping,incoming,estimate


def assert_no_typed_mapping(mapping):
    assert mapping.frame_snapshot() is None and mapping._history is None
    assert mapping._typed_generation is None and mapping._observations=={}
    assert not mapping._alignment_lost


@pytest.mark.parametrize('replacement',['active','staged','absent','reset'])
def test_mapping_publication_or_reset_retires_all_old_typed_metadata(replacement):
    cfg,est,mapping,incoming,estimate=populated_mapping()
    if replacement=='reset':mapping.reset(False)
    else:
        new=snapshot(epoch=2) if replacement=='active' else snapshot(active=False) if replacement=='staged' else None
        before=mapping.__dict__.copy();commit=mapping.prepare_config(new)
        assert mapping.__dict__==before
        commit()
    assert_no_typed_mapping(mapping)
    assert mapping._retired_epoch==estimate.odom_epoch and not mapping.trajectory
    if replacement in ('reset','active'):
        active=mapping.config_snapshot
        # Even re-publication of the prior revision cannot reopen retired epochs.
        assert mapping.receive_feature_offline(sample(active),replace(estimate,stamp=sample(active).stamp))==Error(Code.STALE)
        fresh=create_estimator(active);new_sample=sample(active)
        assert mapping.receive_feature_offline(new_sample,fresh.observe(new_sample).value)==Ok(None)
        assert mapping.frame_snapshot().odom.endswith(str(fresh.epoch))


@pytest.mark.parametrize('operation',['publication','reset'])
@pytest.mark.parametrize('fault',['geometry','allocation'])
def test_failed_mapping_preflight_preserves_snapshots_history_and_trajectory(monkeypatch,operation,fault):
    import rrv2.mapping.state as module
    cfg,est,mapping,incoming,estimate=populated_mapping()
    before=mapping.__dict__.copy();trajectory=tuple(mapping.trajectory);history=tuple(mapping._history.values)
    def fail(*a,**kw):raise MemoryError('synthetic preflight')
    monkeypatch.setattr(module,'geometry_from_snapshot' if fault=='geometry' else 'LiveMap',fail)
    with pytest.raises(MemoryError):
        if operation=='publication':mapping.prepare_config(snapshot(epoch=2))
        else:mapping.reset(False)
    assert mapping.__dict__==before
    assert tuple(mapping.trajectory)==trajectory and tuple(mapping._history.values)==history
    assert mapping.frame_snapshot() is before['_frames']


def test_identical_snapshot_binding_preserves_current_typed_state():
    cfg,est,mapping,_,_=populated_mapping();before=mapping.__dict__.copy()
    mapping.bind_config(cfg)
    assert mapping.__dict__==before


def test_actual_runtime_publication_clears_frames_before_fresh_observation(tmp_path,monkeypatch):
    cfg=snapshot();new=snapshot(epoch=2)
    monkeypatch.setattr(config_runtime,'snapshot_for',lambda _:cfg)
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2',1))
        r,w,t=await connect(server)
        try:
            s=await finish_upgrade(server,r,w,features=1)
            async def state(seq,n,config):
                value=sample(config,n,1000000+n*100000,n*100)
                r.feed_data(V.frame(2,seq,encode_measurement(2,value.payload,SampleStamp(n,value.stamp.acquired_us,config.revision))).encode())
                await until(lambda:s.estimation.snapshot_estimate() is not None and s.estimation.snapshot_estimate().stamp.acquisition_id==n)
            await state(8,1,cfg);old=s.estimation.snapshot_estimate();old_frames=s.mapping.frame_snapshot()
            # Failure in mapping preparation leaves estimator publication untouched.
            import rrv2.mapping.state as module
            real=module.geometry_from_snapshot
            def fail(*a,**kw):raise MemoryError('synthetic allocation')
            monkeypatch.setattr(module,'geometry_from_snapshot',fail)
            assert server._control_handle(s).activate_config(new,V.identity)==Error(Code.FAILED)
            assert s.config_snapshot is cfg and s.estimation.snapshot_estimate() is old
            assert s.mapping.frame_snapshot() is old_frames
            monkeypatch.setattr(module,'geometry_from_snapshot',real)
            assert server._control_handle(s).activate_config(new,V.identity)==Ok(None)
            assert s.estimation.snapshot_estimate() is None
            assert_no_typed_mapping(s.mapping)
            await state(9,2,new)
            current=s.estimation.snapshot_estimate()
            assert current.pose==Pose2(0.,0.,0.) and current.odom_epoch>old.odom_epoch
            assert s.mapping._runtime_generation[2] == current.odom_epoch
            assert s.mapping.frame_snapshot() is None
            assert not s.ready and s.controller is None
        finally:r.feed_eof();await t;await server.close()
    asyncio.run(run())


def test_real_runtime_tof_without_history_then_valid_projection_keeps_connection(tmp_path,monkeypatch):
    cfg=snapshot();monkeypatch.setattr(config_runtime,'snapshot_for',lambda _:cfg)
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2',1))
        r,w,t=await connect(server)
        try:
            s=await finish_upgrade(server,r,w,features=1)
            seq=7
            async def send(value):
                nonlocal seq
                seq+=1;kind=3 if value.kind=='tof' else 2
                r.feed_data(V.frame(kind,seq,encode_measurement(kind,value.payload,SampleStamp(value.stamp.acquisition_id,value.stamp.acquired_us,cfg.revision))).encode())
                await until(lambda:w.closed or s.rx_seq==seq)
                assert not w.closed
            await send(sample(cfg,kind='tof',us=900000))
            assert s.estimation.snapshot_estimate() is None and s.mapping.frame_snapshot() is None
            await send(sample(cfg,number=1,us=1000000))
            await send(sample(cfg,number=2,us=1200000,counts=100))
            await send(sample(cfg,kind='tof',number=2,us=950000))
            await until(lambda:s.mapping.map is not None)
            assert s.mapping.map.snapshot()['frames']==0
            await send(sample(cfg,kind='tof',number=3,us=1100000))
            await until(lambda:s.mapping.map.snapshot()['frames']==1)
            assert s.mapping.revision().value.submap.world_from_map is None
            assert not s.ready
        finally:r.feed_eof();await t;await server.close()
    asyncio.run(run())

# M1: actual legacy owner and composition; no fake localization-quality owner.
from dataclasses import asdict
import time
from rrv2.config import Profile, ExploreConfig
from rrv2.estimation.odometry import Odometry
from rrv2.estimation.state import EstimationState
from rrv2.runtime.session import Session
from rrv2.navigation import Waypoint
from rrv2.control.exploration import Explorer
from peers import Peer, Writer


def legacy_data(count=0, pwm=0):
    return dict(encoder_left=count, encoder_right=count, pwm_left=pwm, pwm_right=pwm)


@pytest.mark.parametrize('start', [100, 0xfffff800])
def test_m1_gap_preserves_pose_and_requires_reset_plus_new_anchor(start):
    p=Profile(calibrated=True); state=EstimationState(Odometry(p))
    assert state.observe_legacy_state(p,True,legacy_data(),start,1)==Ok(None)
    assert state.observe_legacy_state(p,True,legacy_data(10),(start+100)&0xffffffff,1.1)==Ok(None)
    pose=asdict(state.odom.pose); steps=(state.odom.encoder_steps,state.odom.imu_steps)
    for delta,count in [(3100,100),(3200,110),(3300,120)]:
        assert state.observe_legacy_state(p,True,legacy_data(count),(start+delta)&0xffffffff,2)==Error(Code.NOT_READY)
        assert asdict(state.odom.pose)==pose and (state.odom.encoder_steps,state.odom.imu_steps)==steps
        assert state.odom.previous_yaw is None
    state.inherit_legacy_gap(False); assert state.legacy_motion_unknown
    commit=state.prepare_legacy_reset(p)
    assert asdict(state.odom.pose)==pose
    commit(); assert state.legacy_motion_unknown and state.odom.previous is None
    assert state.observe_legacy_state(p,True,legacy_data(120),(start+3300)&0xffffffff,3)==Error(Code.INVALID)
    assert state.legacy_motion_unknown and state.odom.previous is None
    assert state.observe_legacy_state(p,True,legacy_data(130),(start+3400)&0xffffffff,3.1)==Ok(None)
    assert not state.legacy_motion_unknown and asdict(state.odom.pose)==dict(x_m=0.,y_m=0.,heading_rad=0.)


@pytest.mark.parametrize('delta,count', [(0,0),(-1,0),(2**31,0),(2**31+1,0),(3000,2**30),(100,2**30)])
def test_m1_rejected_gap_candidate_is_atomic_and_direct_odometry_remains_strict(delta,count):
    p=Profile(calibrated=True); state=EstimationState(Odometry(p))
    state.observe_legacy_state(p,True,legacy_data(),100,1)
    before=dict(state.odom.__dict__)
    assert state.observe_legacy_state(p,True,legacy_data(count),(100+delta)&0xffffffff,2)==Error(Code.INVALID)
    assert state.odom.__dict__==before and not state.legacy_motion_unknown
    with pytest.raises(ValueError): state.odom.update(0,0,3100)
    assert state.odom.__dict__==before


@pytest.mark.parametrize('calibrated,encoders', [(False,True),(True,False),(False,False)])
def test_m1_non_odometry_legacy_paths_keep_timestamp_compatibility(calibrated,encoders):
    p=Profile(calibrated=calibrated); state=EstimationState(Odometry(p))
    for stamp in [100,100,99,0xffffffff,0]:
        assert state.observe_legacy_state(p,encoders,legacy_data(),stamp,1)==Ok(None)
        assert state.odom.previous is None and not state.legacy_motion_unknown
    state.inherit_legacy_gap(True)
    assert state.observe_legacy_state(p,encoders,legacy_data(),0,2)==Error(Code.NOT_READY)
    state.prepare_legacy_reset(p)()
    assert state.observe_legacy_state(p,encoders,legacy_data(),0,3)==Error(Code.NOT_READY)


@pytest.fixture
def legacy_runtime(tmp_path):
    server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
    s=Session(1,7,Writer(),Profile(calibrated=True),15,'fake','127.0.0.1',1,100,ready=True,speed_mode=True)
    server.sessions[s.key]=s
    yield server,s
    server.recorder.close()


async def legacy_state(server,s,uptime=100,count=0,pwm=0):
    packet=wire.Packet(wire.STATE,s.robot_id,s.session_id,5,uptime,
                       wire.STATE_DATA.pack(count,count,pwm,pwm,-50,0,10000,0))
    result=await server._receive_state(s,packet,time.monotonic())
    server._record_received(s,packet,result)
    return result


@pytest.mark.parametrize('motion',['waypoint','explore','stopping','idle'])
def test_m1_real_runtime_gap_keeps_raw_telemetry_faults_once_and_blocks_projection(legacy_runtime,motion):
    async def run():
        server,s=legacy_runtime; commands=[]
        async def send(handle,op,*args,**kwargs): commands.append(op)
        server._send=send
        await legacy_state(server,s,100); await legacy_state(server,s,200,10)
        if motion=='explore':s.explorer=Explorer(ExploreConfig(),.14)
        elif motion!='idle':s.goal=Waypoint(.5,0,time.monotonic(),status='stopping' if motion=='stopping' else 'moving')
        s.resume_explore=ExploreConfig();s.explore_faulted=ExploreConfig();s.resume_sensors=True
        before=asdict(s.odom.pose); trajectory=list(s.trajectory); history=list(s.map.poses)
        await legacy_state(server,s,3200,100)
        for stamp in [3300,3400]:
            await legacy_state(server,s,stamp,110)
            frame=sample(snapshot(),kind='imu',yaw=.4).payload
            await server._receive_imu(s,wire.Packet(wire.IMU,1,7,8,stamp,frame),time.monotonic())
            frame=sample(snapshot(),kind='tof').payload
            await server._receive_tof(s,wire.Packet(wire.TOF,1,7,9,stamp,frame),time.monotonic())
        assert s.connected and s.ready and s.uptime_ms==3400 and s.state['encoder_left']==110
        assert s.last_state_at>0 and s.imu_count==2 and s.tofs
        assert s.estimation.legacy_motion_unknown and asdict(s.odom.pose)==before
        assert list(s.trajectory)==trajectory and list(s.map.poses)==history and s.map.frames==0
        assert commands.count(wire.STOP)==(0 if motion=='idle' else 1)
        assert s.status=='fault' and not s.control.acknowledgment_fault
        assert s.explorer is None and s.resume_explore is None and s.explore_faulted is None and not s.resume_sensors
        if s.goal:assert s.goal.status=='fault'
        for action in [lambda:server.waypoint(s.key,.5,0),lambda:server.explore([s.key])]:
            with pytest.raises(ValueError,match='unknown displacement'):await action()
        view=server.snapshot()['robots'][0]
        assert view['pose'] is None and view['goal_error_m'] is None and view['odometry_status']=='unknown-displacement'
    asyncio.run(run())


def test_m1_real_reset_atomic_failure_fresh_stopped_restore_and_new_anchor(legacy_runtime,monkeypatch):
    async def run():
        server,s=legacy_runtime
        await legacy_state(server,s); await legacy_state(server,s,3100,100)
        original=(s.odom,s.map,s.trajectory,getattr(s,'_map_query_generation',None))
        for failure in ['moving','stale','outputs','pending','allocation']:
            s.goal=None;s.state['pwm_left']=0;s.pending.clear();s.last_state_at=time.monotonic()
            if failure=='moving':s.goal=Waypoint(.5,0,time.monotonic())
            if failure=='stale':s.last_state_at-=1
            if failure=='outputs':s.state['pwm_left']=1
            if failure=='pending':s.pending[1]=(wire.STOP,time.monotonic(),'')
            with monkeypatch.context() as patch:
                if failure=='allocation':
                    def fail(*args):raise MemoryError('synthetic')
                    patch.setattr(s.mapping,'prepare_reset',fail)
                with pytest.raises((ValueError,MemoryError)):await server.reset_map(s.key)
            assert (s.odom,s.map,s.trajectory,getattr(s,'_map_query_generation',None))==original
            assert s.estimation.legacy_motion_unknown
        s.goal=None;s.pending.clear();s.last_state_at=time.monotonic()
        await server.reset_map(s.key)
        assert s.odom is not original[0] and s.map is not original[1] and s.trajectory is not original[2]
        assert not s.trajectory and s.odom.previous is None and s.estimation.legacy_motion_unknown
        with pytest.raises(ValueError,match='unknown displacement'):await server.waypoint(s.key,.5,0)
        await server._receive_imu(s,wire.Packet(wire.IMU,1,7,9,3200,sample(snapshot(),kind='imu').payload),time.monotonic())
        assert s.estimation.legacy_motion_unknown
        await legacy_state(server,s,3200,110)
        assert not s.estimation.legacy_motion_unknown and asdict(s.odom.pose)==dict(x_m=0.,y_m=0.,heading_rad=0.)
        assert s.goal is None and s.explorer is None and not s.resume_explore
        server.control._can_move(server._control_handle(s))
    asyncio.run(run())


@pytest.mark.parametrize('reused', [True,False])
def test_m1_reconnect_inherits_negative_quality_and_old_callbacks_cannot_start_successor(legacy_runtime,reused):
    async def run():
        server,old=legacy_runtime
        await legacy_state(server,old);await legacy_state(server,old,3100,100)
        handle=server._control_handle(old);old.connected=False
        old.resume_explore=old.explore_faulted=ExploreConfig();old.resume_sensors=True
        new=Session(1,7 if reused else 8,Writer(),old.profile,15,'fake','127.0.0.1',1,3200,ready=True,speed_mode=True)
        assert server._prepare_session(new,old,wire.Packet(wire.HELLO,1,new.session_id,1,3200,b''))
        server.registry.register(new)
        assert new.estimation.legacy_motion_unknown and new.resume_explore is None
        await legacy_state(server,new,3300,110)
        assert new.estimation.legacy_motion_unknown
        await server.control._resume_explore(handle,ExploreConfig())
        await server.control.state_received(handle,legacy_data())
        await server.control.acknowledged(handle,1,0,wire.CONFIG,'profile')
        with pytest.raises(ValueError,match='stale'):handle.reset()
        assert new.explorer is None and new.goal is None and new.estimation.legacy_motion_unknown
        assert not new.writer.frames and not new.writer.closed
    asyncio.run(run())


@pytest.mark.parametrize('kind',['waypoint','explore'])
@pytest.mark.parametrize('change',['gap','replacement','gap_reset_anchor'])
def test_m1_admission_rechecks_quality_and_generation_after_sensor_await(legacy_runtime,kind,change):
    async def run():
        server,s=legacy_runtime
        await legacy_state(server,s);s.tof_at={i:time.monotonic() for i in range(3)}
        entered=asyncio.Event();gate=asyncio.Event()
        async def send(handle,op,*args,**kwargs):
            if op==wire.SENSORS:entered.set();await gate.wait()
        server._send=send
        task=asyncio.create_task(server.waypoint(s.key,.5,0) if kind=='waypoint' else server.explore([s.key]))
        await entered.wait()
        if change=='replacement':
            new=Session(1,7,Writer(),s.profile,15,'new','fake',1,100,ready=True,speed_mode=True)
            server.registry.register(new)
        else:
            await legacy_state(server,s,3100,100)
            if change=='gap_reset_anchor':
                if _t05b_pending_reset_contract(type(server.control)):
                    def snapshot():
                        return (s.odom,s.map,s.trajectory,tuple(s.trajectory),asdict(s.odom.pose),
                                s.goal,s.explorer,s.status,s.sensors_on,tuple(s.writer.frames),
                                s.estimation.legacy_motion_unknown,s.control.localization_token)
                    before=snapshot();error=None
                    try:await server.reset_map(s.key)
                    except ValueError as exc:error=exc
                    _t05b_reset_expectation(True,error,before,snapshot())
                else:
                    await server.reset_map(s.key);await legacy_state(server,s,3200,110)
                    assert not s.estimation.legacy_motion_unknown
        gate.set()
        with pytest.raises(ValueError):await task
        if change=='gap_reset_anchor' and _t05b_pending_reset_contract(type(server.control)):
            assert s.goal is None and s.explorer is None and s.estimation.legacy_motion_unknown
            await server.reset_map(s.key);await legacy_state(server,s,3200,110)
            assert not s.estimation.legacy_motion_unknown
            await asyncio.sleep(0)  # completion cannot revive the retired preflight
        assert s.goal is None and s.explorer is None
        current=server.sessions[s.key]
        assert current.goal is None and current.explorer is None
    asyncio.run(run())


def test_m1_scheduled_resume_captured_before_first_gap_cannot_run_after_recovery(legacy_runtime,monkeypatch):
    async def run():
        server,s=legacy_runtime;await legacy_state(server,s)
        s.resume_explore=ExploreConfig();scheduled=[]
        with monkeypatch.context() as patch:
            patch.setattr('rrv2.control.mission.asyncio.create_task',lambda coroutine:scheduled.append(coroutine))
            await server.control.acknowledged(server._control_handle(s),1,0,wire.CONFIG,'profile')
        assert len(scheduled)==1 and s.control.localization_token is None
        await legacy_state(server,s,3100,100)
        await server.reset_map(s.key);await legacy_state(server,s,3200,110)
        assert not s.estimation.legacy_motion_unknown
        await scheduled[0]
        assert s.explorer is None and not s.writer.frames and not s.writer.closed
    asyncio.run(run())


@pytest.mark.parametrize('mode',['controller','explore_step'])
def test_m1_active_control_checks_quality_even_before_next_state_callback(legacy_runtime,mode):
    async def run():
        server,s=legacy_runtime;await legacy_state(server,s)
        commands=[]
        async def send(handle,op,*args,**kwargs):commands.append(op)
        server._send=send
        s.estimation.inherit_legacy_gap(True)
        if mode=='controller':s.goal=Waypoint(.5,0,time.monotonic())
        else:s.explorer=Explorer(ExploreConfig(),.14)
        task=asyncio.create_task(server._controller(s))
        try:
            if mode=='explore_step':await server._explore_step(s,time.monotonic())
            await asyncio.sleep(.16)
            assert commands.count(wire.STOP)==1 and not any(op in (wire.DRIVE,wire.DRIVE_SPEED) for op in commands)
            assert not s.writer.closed and s.status=='fault' and s.explorer is None
        finally:task.cancel();await asyncio.gather(task,return_exceptions=True)
    asyncio.run(run())


@pytest.mark.parametrize('field,value',[('encoder_left',True),('encoder_right',2**31),('pwm_left',None)])
def test_m1_malformed_state_shape_cannot_latch_or_reanchor(field,value):
    p=Profile(calibrated=True);state=EstimationState(Odometry(p))
    state.observe_legacy_state(p,True,legacy_data(),100,1)
    data=legacy_data();data[field]=value
    assert state.observe_legacy_state(p,True,data,3100,2)==Error(Code.INVALID)
    assert state.odom.previous==(0,0,100) and not state.legacy_motion_unknown


def test_m1_real_transport_live_imu_three_second_state_gap_and_invalid_followup(tmp_path):
    async def run():
        p=Peer();profile=Profile(calibrated=True)
        server=FleetServer(DEMO_TOKEN,{wire.robot_key(1):profile},capture_dir=tmp_path)
        reader,writer=asyncio.StreamReader(),Writer();task=asyncio.create_task(server._accept(reader,writer))
        reader.feed_data(p.hello(DEMO_TOKEN.encode(),capabilities=15).encode())
        try:
            await until(lambda:len(writer.frames)==1)
            reader.feed_data(p.ack(2,1).encode());await until(lambda:len(writer.frames)==2)
            reader.feed_data(p.ack(3,2).encode()+p.frame(wire.STATE,4,wire.STATE_DATA.pack(0,0,0,0,-50,0,10000,0),100).encode())
            s=server.sessions[wire.robot_key(1)]
            await until(lambda:s.odom.previous is not None)
            seq=5;first_arrival=s.last_state_at
            for n in range(30):
                reader.feed_data(p.frame(wire.IMU,seq,sample(snapshot(),kind='imu').payload,100+n*100).encode())
                seq+=1;await asyncio.sleep(.1)
                assert not writer.closed and s.last_state_at==first_arrival
            reader.feed_data(p.frame(wire.STATE,seq,wire.STATE_DATA.pack(100,100,0,0,-50,0,10000,0),3100).encode());seq+=1
            await until(lambda:s.estimation.legacy_motion_unknown or writer.closed)
            assert not writer.closed and s.ready and s.uptime_ms==3100 and s.imu_count==30
            reader.feed_data(p.frame(wire.TOF,seq,sample(snapshot(),kind='tof').payload,3200).encode());seq+=1
            reader.feed_data(p.frame(wire.STATE,seq,wire.STATE_DATA.pack(110,110,0,0,-50,0,10000,0),3200).encode());seq+=1
            await until(lambda:s.uptime_ms==3200 or writer.closed)
            await until(lambda:s.map is not None)
            assert not writer.closed and s.map.snapshot()['frames']==0 and len(s.trajectory)==1
            rows=[json.loads(line) for line in (await capture_text(server.recorder)).splitlines()]
            after=[r for r in rows if r.get('event')=='rx' and r.get('uptime_ms',0)>=3100]
            assert after and all(r['pose'] is None and r['odometry_status']=='unknown-displacement' for r in after)
            before=s.odom.previous
            reader.feed_data(p.frame(wire.STATE,seq,wire.STATE_DATA.pack(2**30,2**30,0,0,-50,0,10000,0),3300).encode())
            await until(lambda:writer.closed)
            assert s.odom.previous==before and s.estimation.legacy_motion_unknown
        finally:reader.feed_eof();await task;await server.close()
    asyncio.run(run())


def test_m1_unknown_localization_does_not_disable_independent_ack_fault(legacy_runtime):
    async def run():
        server,s=legacy_runtime;await legacy_state(server,s);commands=[]
        async def send(handle,op,*args,**kwargs):commands.append(op)
        server._send=send;s.goal=Waypoint(.5,0,time.monotonic())
        await legacy_state(server,s,3100,100)
        s.pending[10]=(wire.CONFIG,time.monotonic()-2,'profile')
        await server._controller(s)
        assert s.control.acknowledgment_fault and s.estimation.legacy_motion_unknown
        assert commands.count(wire.STOP)==1 and s.status=='fault' and s.goal.status=='fault'
        assert not s.writer.closed and s.uptime_ms==3100
        assert s.resume_explore is None and s.explore_faulted is None
    asyncio.run(run())


def test_m1_explore_timeout_cleanup_never_targets_replacement(legacy_runtime,monkeypatch):
    async def run():
        server,s=legacy_runtime;await legacy_state(server,s)
        second=Session(2,7,Writer(),s.profile,15,'second','fake',1,100,ready=True,speed_mode=True)
        server.sessions[second.key]=second;await legacy_state(server,second)
        clock=[time.monotonic()];commands=[];replacement=[]
        from types import SimpleNamespace
        monkeypatch.setattr('rrv2.control.mission.time',SimpleNamespace(monotonic=lambda:clock[0]))
        real_sleep=asyncio.sleep
        async def tick(delay):clock[0]+=delay
        monkeypatch.setattr('rrv2.control.mission.asyncio',SimpleNamespace(**{**vars(asyncio), 'sleep':tick}))
        async def send(handle,op,*args,**kwargs):
            commands.append((handle.control,op,args))
            if handle.key==s.key and op==wire.SENSORS and args[0]==0:
                await real_sleep(0)
                new=Session(2,7,Writer(),s.profile,15,'new','fake',1,100,ready=True,speed_mode=True)
                new.sensors_on=True;replacement.append(new);server.registry.register(new)
        server._send=send
        with pytest.raises(ValueError,match='stale localization'):
            await server.explore([s.key,second.key])
        new=replacement[0]
        assert new.sensors_on and not new.writer.frames and new.goal is None and new.explorer is None
        assert not any(owner is new.control for owner,_,_ in commands)
        assert len(commands)==3 and second.sensors_on
    asyncio.run(run())


@pytest.mark.parametrize('change',['replacement','gap_reset_anchor'])
def test_m1_group_forward_retains_second_robot_generation_across_first_send(legacy_runtime,change):
    async def run():
        server,first=legacy_runtime;await legacy_state(server,first)
        second=Session(2,7,Writer(),first.profile,15,'second','fake',1,100,ready=True,speed_mode=True)
        server.sessions[second.key]=second;await legacy_state(server,second)
        entered=asyncio.Event();gate=asyncio.Event();commands=[]
        async def send(handle,op,*args,**kwargs):
            commands.append((handle.control,op))
            if handle.key==first.key and op==wire.SENSORS:
                entered.set();await gate.wait()
        server._send=send
        task=asyncio.create_task(server.forward([first.key,second.key]))
        await entered.wait()
        if change=='replacement':
            new=Session(2,7,Writer(),first.profile,15,'new','fake',1,100,ready=True,speed_mode=True)
            server.registry.register(new);await legacy_state(server,new)
        else:
            await legacy_state(server,second,3100,100)
            await server.reset_map(second.key);await legacy_state(server,second,3200,110)
            assert not second.estimation.legacy_motion_unknown
        gate.set()
        with pytest.raises(ValueError,match='stale localization'):await task
        current=server.sessions[second.key]
        assert first.goal.status=='moving'
        assert current.goal is None and current.explorer is None and not current.writer.frames
        assert commands==[(first.control,wire.SENSORS)]
    asyncio.run(run())


# Exact T05b successor migration: no other localization expectations change.
def _t05b_pending_reset_contract(owner):
    import inspect
    absent=object();method=inspect.getattr_static(owner,'set_demand',absent)
    if method is absent:return False
    assert inspect.isfunction(method) and inspect.iscoroutinefunction(method), 'invalid set_demand declaration'
    return True


def _t05b_reset_expectation(modern,error,before,after):
    if modern:
        assert isinstance(error,ValueError) and after==before
    else:
        assert error is None and after!=before


def test_t05b_pending_reset_declaration_and_both_exact_expectations():
    class Old:pass
    class New:
        async def set_demand(self):pass
    assert not _t05b_pending_reset_contract(Old)
    assert _t05b_pending_reset_contract(New)
    _t05b_reset_expectation(False,None,('old',),('new',))
    _t05b_reset_expectation(True,ValueError(),('old',),('old',))
    for modern,error,before,after in [(False,ValueError(),1,2),(False,None,1,1),
                                     (True,None,1,1),(True,ValueError(),1,2)]:
        with pytest.raises(AssertionError):_t05b_reset_expectation(modern,error,before,after)


@pytest.mark.parametrize('declaration',[None,False,1,lambda:None,property(lambda self:None),staticmethod(lambda:None)])
def test_t05b_pending_reset_rejects_malformed_declarations(declaration):
    class Bad:set_demand=declaration
    with pytest.raises(AssertionError):_t05b_pending_reset_contract(Bad)
