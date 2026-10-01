"""Public navigation models with local immutable numeric-query collaborators."""
from dataclasses import FrozenInstanceError, replace
import hashlib
import json
from pathlib import Path
import sys
import pytest

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'host'))
from rrv2.config.snapshot import ConfigSnapshot
from rrv2.config.schema import canonical_bytes
from rrv2.navigation.goals import Goal,Zone,GoalCatalog,ordered_goals,MAX_GOALS,MAX_ZONES,MAX_BYTES
from rrv2.navigation.planner import create_planner,ReadinessPolicy
from rrv2.protocol.features import Estimate
from rrv2.protocol.map_query import MapQueryPort,Readiness,Occupancy,Query
from rrv2.protocol.types import Identity,Stamp,Revision,Pose2,Velocity,Ok,Error,Code

FRAME='odom/000000000001/1'
NOW=1_000_000_000


def configuration():
    doc=json.loads((ROOT/'host/tests/fixtures/config/plus-bno085.resolved.json').read_text())
    doc['calibration']['evidence']={'status':'validated','reference':'synthetic-test-only'}
    raw=canonical_bytes(doc)
    return ConfigSnapshot(1,Revision(1,doc['calibration']['revision'],hashlib.sha256(raw).digest()),raw,doc,'active')


def estimate(config,**changes):
    value=Estimate(Stamp(Identity(1,2,3),'state',1,1000,1,NOW,None,100,config.revision),1,
                   Pose2(0.,0.,0.),Velocity(0.,0.),(.0001,0.,0.,0.,.0001,0.,0.,0.,.001),'ready')
    return replace(value,**changes)


def goal(**changes):
    return replace(Goal('goal',1,1,FRAME,Pose2(.5,.5,0.),.02,1),**changes)


def zone(**changes):
    return replace(Zone('zone',1,20,True,FRAME,((0.,0.),(.1,0.),(.1,.1),(0.,.1))),**changes)


class Map:
    def __init__(self):
        self.status=Readiness(True,None,7,FRAME,10)
        self.cell=0;self.transform=8;self.requests=[];self.effect=None
        self.port=MapQueryPort(self.readiness,self.occupancy,lambda *_:Error(Code.UNSUPPORTED))
    def readiness(self,key):
        assert key=='000000000001'
        return Ok(self.status)
    def occupancy(self,key,request):
        self.requests.append(request)
        if self.effect:
            result=self.effect(request)
            if result is not None:return result
        return Ok(Occupancy(request,bytes([self.cell])*(request.width*request.height),self.transform))


def synthetic_age_bound(stamp,now):
    # Explicit fake alignment: device1000us was host NOW, with the specified
    # synthetic uncertainty. This is not inferred from a packet's receipt.
    if stamp.uncertainty_us is None:return Error(Code.NOT_READY)
    return Ok(max(0,now-(NOW+(stamp.acquired_us-1000)*1000))+stamp.uncertainty_us*1000)


def ready(tmp_path,policy=ReadinessPolicy()):
    c=configuration();m=Map();catalog=GoalCatalog(tmp_path/'goals.json');clock=[NOW]
    planner=create_planner(c,m.port,policy=policy,catalog=catalog,now_ns=lambda:clock[0],acquisition_age_ns=synthetic_age_bound)
    assert planner.set_goal(goal())==Ok(None)
    assert planner.observe(estimate(c))==Ok(None)
    return planner,m,catalog,clock


@pytest.mark.parametrize('field,value',[('id',''),('revision',0),('revision',True),('robot_id',0),('frame',''),
    ('tolerance_m',0),('tolerance_m',float('inf')),('reset_epoch',-1),('target',Pose2(1e300,0,0))])
def test_invalid_goals(field,value):
    with pytest.raises(ValueError):goal(**{field:value})


@pytest.mark.parametrize('polygon',[((0,0),(1,0)),((0,0),(1,0),(2,0)),((0,0),(1,0),(1,1),(0,0)),
    ((0,0),(1,1),(0,1),(1,0)),((0,0),(2,0),(1,0),(1,1)),((0,0),(1,0),(1,1),(0,1),(1,0)),
    ((0,0),(float('nan'),0),(1,1)),((0,0),(1e300,0),(1,1))])
def test_invalid_zone_geometry(polygon):
    with pytest.raises(ValueError):zone(polygon=polygon)


def test_models_are_frozen_and_priorities_never_imply_safety(tmp_path):
    z=zone();g=goal(target=Pose2(.05,.05,0))
    with pytest.raises(FrozenInstanceError):g.revision=2
    with pytest.raises(FrozenInstanceError):z.priority=0
    assert z.contains(0,0) and z.contains(.05,.05) and not z.contains(.5,.5)
    low=goal(id='low',robot_id=2);tie=replace(g,id='tie',robot_id=2)
    assert ordered_goals((low,tie,g),(z,))==(g,tie,low)
    planner,m,catalog,_=ready(tmp_path)
    assert catalog.put(zone(id='low',priority=1,polygon=((1.,1.),(1.1,1.),(1.1,1.1))))==Ok(None)
    assert catalog.put(z)==Ok(None)
    assert planner.readiness(1).ready
    assert m.requests[0].x0_m<m.requests[1].x0_m  # highest priority queried first
    m.cell=100
    assert not planner.readiness(1).ready  # priority never overrides an obstacle


@pytest.mark.parametrize('case,code',[
    ('missing_goal',Code.NOT_READY),('missing_estimate',Code.NOT_READY),('world',Code.NOT_READY),
    ('reset',Code.STALE),('gap',Code.NOT_READY),('uncertain',Code.NOT_READY),('covariance',Code.NOT_READY),
    ('old',Code.STALE),('future',Code.STALE),('unknown_time',Code.NOT_READY),('revision',Code.NOT_READY),
    ('map_frame',Code.NOT_READY),('map_old',Code.STALE),('map_unknown',Code.NOT_READY)])
def test_readiness_fail_closed(tmp_path,case,code):
    p,m,catalog,clock=ready(tmp_path);e=estimate(p.config)
    if case=='missing_goal':p=create_planner(p.config,m.port,catalog=catalog,now_ns=lambda:NOW,acquisition_age_ns=synthetic_age_bound);p.observe(e)
    elif case=='missing_estimate':p=create_planner(p.config,m.port,catalog=catalog,now_ns=lambda:NOW,acquisition_age_ns=synthetic_age_bound);p.set_goal(goal())
    elif case=='world':p.set_goal(goal(revision=2,frame='world'))
    elif case=='reset':p.set_goal(goal(revision=2,reset_epoch=2))
    elif case in ('gap','uncertain'):p.observe(replace(e,stamp=replace(e.stamp,acquisition_id=2,acquired_us=1001),status=case))
    elif case=='covariance':p.observe(replace(e,stamp=replace(e.stamp,acquisition_id=2,acquired_us=1001),covariance=(.01,0,0,0,.01,0,0,0,.01)))
    elif case=='old':clock[0]+=351_000_000
    elif case=='future':clock[0]-=1
    elif case=='unknown_time':p.observe(replace(e,stamp=replace(e.stamp,acquisition_id=2,acquired_us=1001,uncertainty_us=None)))
    elif case=='revision':p.observe(replace(e,stamp=replace(e.stamp,acquisition_id=2,acquired_us=1001,revision=Revision(2,1,bytes(32)))))
    elif case=='map_frame':m.status=replace(m.status,frame='world')
    elif case=='map_old':m.status=replace(m.status,age_ms=1001)
    elif case=='map_unknown':m.status=Readiness(False,Code.NOT_READY,7,FRAME,10)
    assert p.readiness(1).reason==code
    assert not m.requests


@pytest.mark.parametrize('unknown', ['deny','allow'])
def test_unknown_policy_clearance_and_critical_override(tmp_path,unknown):
    p,m,catalog,_=ready(tmp_path,ReadinessPolicy(unknown_space=unknown));m.cell=255
    assert p.readiness(1).ready==(unknown=='allow')
    m.cell=0;assert p.readiness(1).ready
    margin=p.config.resolved['calibration']['footprint']['radius_m']+p.config.resolved['policy']['motion']['stop_margin_m']+.01
    assert m.requests[-1].x0_m==pytest.approx(.5-margin-.02)
    assert catalog.put(zone())==Ok(None);m.cell=255
    assert p.readiness(1).reason==Code.NOT_READY
    m.cell=50;assert p.readiness(1).reason==Code.NOT_READY


def test_revision_and_frame_changes_never_reuse_readiness(tmp_path):
    p,m,catalog,_=ready(tmp_path);assert p.readiness(1).ready
    assert catalog.put(goal(revision=2,target=Pose2(.1,.2,0)))==Ok(None)
    assert p.readiness(1).reason==Code.STALE
    assert p.set_goal(goal(revision=2,target=Pose2(.1,.2,0)))==Ok(None)
    e=estimate(p.config)
    assert p.observe(replace(e,stamp=replace(e.stamp,identity=Identity(1,2,4))))==Error(Code.STALE)
    assert p.readiness(1).reason==Code.NOT_READY
    assert p.observe(e)==Error(Code.STALE)  # retired binding cannot republish localization
    assert p.observe(replace(e,stamp=replace(e.stamp,acquisition_id=9,acquired_us=1008)))==Error(Code.STALE)
    assert p.readiness(1).reason==Code.NOT_READY


@pytest.mark.parametrize('case',['exception','awaitable','bad','echo','transform','map_change','catalog_change','slow','reentrant'])
def test_query_failures_and_callback_fences(tmp_path,case):
    p,m,catalog,clock=ready(tmp_path)
    def effect(request):
        if case=='exception':raise RuntimeError('private detail')
        if case=='awaitable':
            async def bad():raise AssertionError('must not execute')
            return bad()
        if case=='bad':return object()
        if case=='echo':return Ok(Occupancy(replace(request,revision=8),bytes(request.width*request.height),8))
        if case=='transform':m.transform+=1
        if case=='map_change':m.status=replace(m.status,revision=8)
        if case=='catalog_change':assert catalog.put(goal(revision=2))==Ok(None)
        if case=='slow':clock[0]+=400_000_000
        if case=='reentrant':
            assert p.readiness(1).reason==Code.BUSY
            assert p.set_goal(goal(revision=2))==Error(Code.BUSY)
    m.effect=effect
    result=p.readiness(1)
    assert result.ready==(case=='reentrant')
    if not result.ready:assert result.reason in (Code.FAILED,Code.STALE)


def test_bounds_unknown_mapping_and_no_path_or_transport(tmp_path):
    p,m,catalog,_=ready(tmp_path,ReadinessPolicy(max_cells=1))
    assert p.readiness(1).reason==Code.FULL and not m.requests
    port=MapQueryPort(*(lambda *_:Error(Code.UNSUPPORTED) for _ in range(3)))
    p=create_planner(p.config,port,catalog=catalog,now_ns=lambda:NOW,acquisition_age_ns=synthetic_age_bound)
    p.set_goal(goal());p.observe(estimate(p.config))
    assert p.readiness(1).reason==Code.UNSUPPORTED
    assert p.plan(goal(),estimate(p.config))==Error(Code.UNSUPPORTED)
    assert not hasattr(p,'send') and not hasattr(p,'transport')


def test_catalog_atomic_identity_revision_restart_and_bounds(tmp_path):
    path=tmp_path/'goals.json';store=GoalCatalog(path)
    assert store.put(goal())==Ok(None)
    original=path.read_bytes();assert store.put(goal())==Ok(None) and path.read_bytes()==original
    assert store.put(goal(target=Pose2(1,1,0)))==Error(Code.CONFLICT)
    assert store.put(goal(revision=2))==Ok(None)
    reopened=GoalCatalog(path);assert reopened.snapshot()==store.snapshot()
    assert reopened.put(goal())==Error(Code.STALE)
    for i in range(MAX_GOALS-1):assert reopened.put(goal(id=f'g{i}'))==Ok(None)
    assert reopened.put(goal(id='overflow'))==Error(Code.FULL)
    for i in range(MAX_ZONES):assert reopened.put(zone(id=f'z{i}'))==Ok(None)
    assert reopened.put(zone(id='overflow'))==Error(Code.FULL)
    assert GoalCatalog(path).snapshot()==reopened.snapshot()


@pytest.mark.parametrize('stage',['write','replace','directory'])
def test_persistence_failure_is_old_or_new_complete_catalog(tmp_path,monkeypatch,stage):
    import rrv2.navigation.goals as module
    path=tmp_path/'goals.json';store=GoalCatalog(path);store.put(goal())
    old=path.read_bytes();original=module.os.fsync;calls=0
    def fail_sync(fd):
        nonlocal calls
        calls+=1
        if (stage=='write' and calls==1) or (stage=='directory' and calls==2):raise OSError('injected failure')
        return original(fd)
    if stage=='replace':monkeypatch.setattr(module.os,'replace',lambda *_:(_ for _ in ()).throw(OSError('injected failure')))
    else:monkeypatch.setattr(module.os,'fsync',fail_sync)
    assert store.put(goal(revision=2))==Error(Code.FAILED)
    recovered=GoalCatalog(path)
    if stage=='directory':
        assert store.snapshot()==Error(Code.FAILED)
        assert recovered.snapshot().value[0][0].revision==2
    else:
        assert path.read_bytes()==old and store.snapshot()==recovered.snapshot()
    assert not list(tmp_path.glob('.goals.json.*'))


@pytest.mark.parametrize('raw',[b'{',b'{"format":1,"format":1,"goals":[],"zones":[]}',b'[]',b'x'*(MAX_BYTES+1)])
def test_corrupt_or_oversize_catalog_fails_without_repair(tmp_path,raw):
    path=tmp_path/'goals.json';path.write_bytes(raw)
    with pytest.raises(ValueError):GoalCatalog(path)
    assert path.read_bytes()==raw


def test_uncertainty_combines_age_and_correlated_position(tmp_path):
    p,m,_,clock=ready(tmp_path);e=estimate(p.config)
    # Both independent axis variances pass, but their largest joint eigenvalue fails.
    covariance=(.002,.002,0,.002,.002,0,0,0,.001)
    assert p.observe(replace(e,stamp=replace(e.stamp,acquisition_id=2,acquired_us=1001),covariance=covariance))==Ok(None)
    assert p.readiness(1).reason==Code.NOT_READY
    assert p.observe(replace(e,stamp=replace(e.stamp,acquisition_id=3,acquired_us=1002,uncertainty_us=300003)))==Ok(None)
    clock[0]+=50_000_000
    assert p.readiness(1).reason==Code.STALE
    assert not m.requests


def test_active_calibrated_config_is_required(tmp_path):
    p,m,catalog,_=ready(tmp_path)
    staged=replace(p.config,readiness='staged')
    q=create_planner(staged,m.port,catalog=catalog,now_ns=lambda:NOW,acquisition_age_ns=synthetic_age_bound)
    q.set_goal(goal());q.observe(estimate(staged))
    assert q.readiness(1).reason==Code.NOT_READY
    doc=json.loads(p.config.canonical);doc['calibration']['evidence']['status']='unvalidated'
    raw=canonical_bytes(doc);unvalidated=ConfigSnapshot(1,replace(p.config.revision,active_hash=hashlib.sha256(raw).digest()),raw,doc,'active')
    q=create_planner(unvalidated,m.port,catalog=catalog,now_ns=lambda:NOW,acquisition_age_ns=synthetic_age_bound)
    q.set_goal(goal());q.observe(estimate(unvalidated))
    assert q.readiness(1).reason==Code.NOT_READY


def test_localization_reset_and_duplicate_ordering(tmp_path):
    p,m,_,_=ready(tmp_path);e=estimate(p.config)
    assert p.observe(replace(e,pose=Pose2(.1,0,0)))==Error(Code.CONFLICT)
    updated=replace(e,stamp=replace(e.stamp,acquisition_id=2,acquired_us=1001),odom_epoch=2)
    assert p.observe(updated)==Ok(None)
    assert p.observe(e)==Error(Code.STALE)
    assert not p.readiness(1).ready
    m.status=replace(m.status,frame='odom/000000000001/2')
    assert p.set_goal(goal(revision=2,frame=m.status.frame,reset_epoch=2))==Ok(None)
    assert p.readiness(1).ready


def test_adjacent_collinear_forward_polygon_and_noncritical_unknown(tmp_path):
    z=zone(polygon=((0.,0.),(.1,0.),(.2,0.),(.2,.2),(0.,.2)),critical=False)
    p,m,catalog,_=ready(tmp_path,ReadinessPolicy(unknown_space='allow'))
    assert catalog.put(z)==Ok(None)
    m.cell=255;assert p.readiness(1).ready and len(m.requests)==2
    with pytest.raises(ValueError):ordered_goals([goal()],())
    with pytest.raises(ValueError):ordered_goals(tuple(goal(id=f'g{i}') for i in range(MAX_GOALS+1)),())


def test_fresh_receipt_is_not_acquisition_age_evidence(tmp_path):
    p,m,catalog,_=ready(tmp_path)
    absent=create_planner(p.config,m.port,catalog=catalog,now_ns=lambda:NOW)
    absent.set_goal(goal());absent.observe(estimate(p.config))
    assert absent.readiness(1).reason==Code.NOT_READY
    # The arrival and explicit stamp uncertainty look fresh, but an independent
    # fake converter knows the acquisition is one second old.
    delayed=create_planner(p.config,m.port,catalog=catalog,now_ns=lambda:NOW,
                           acquisition_age_ns=lambda *_:Ok(1_000_000_000))
    delayed.set_goal(goal());delayed.observe(estimate(p.config))
    assert delayed.readiness(1).reason==Code.STALE
    assert not m.requests


@pytest.mark.parametrize('result',[Ok(-1),Ok(True),Error(Code.NOT_READY),object()])
def test_bad_or_unknown_acquisition_bound_fails_closed(tmp_path,result):
    p,m,catalog,_=ready(tmp_path)
    p=create_planner(p.config,m.port,catalog=catalog,now_ns=lambda:NOW,acquisition_age_ns=lambda *_:result)
    p.set_goal(goal());p.observe(estimate(p.config))
    assert p.readiness(1).reason in (Code.NOT_READY,Code.FAILED)
    assert not m.requests


def observation(config,stream,number,acquired_us,*,epoch=1,status='ready',x=.0):
    e=estimate(config)
    return replace(e,stamp=replace(e.stamp,stream=stream,acquisition_id=number,acquired_us=acquired_us,
                                  received_ns=NOW if acquired_us is None else NOW+(acquired_us-1000)*1000),
                   odom_epoch=epoch,status=status,pose=Pose2(x,0,0))


@pytest.mark.parametrize('imu_number',[2,100])
def test_stream_scoped_ids_accept_later_lower_or_equal_other_stream(tmp_path,imu_number):
    p,m,_,clock=ready(tmp_path);clock[0]+=10_000_000
    state=observation(p.config,'state',100,2000,x=.1)
    assert p.observe(state)==Ok(None)
    imu=observation(p.config,'imu',imu_number,3000,status='uncertain',x=.1)
    assert p.observe(imu)==Ok(None)  # no global ID stale/conflict
    assert p.readiness(1).reason==Code.NOT_READY
    latest=observation(p.config,'state',101,4000,x=.2)
    assert p.observe(latest)==Ok(None) and p.readiness(1).ready
    # Exact replay from the other stream is idempotent, not republication.
    assert p.observe(imu)==Ok(None) and p.readiness(1).ready
    radius=p.config.resolved['calibration']['footprint']['radius_m']+p.config.resolved['policy']['motion']['stop_margin_m']+.01
    assert m.requests[-2].x0_m==pytest.approx(.2-radius)


def test_older_high_id_other_stream_cannot_regress_pose_or_poison_ids(tmp_path):
    p,m,_,clock=ready(tmp_path);clock[0]+=10_000_000
    assert p.observe(observation(p.config,'state',100,3000,x=.2))==Ok(None)
    assert p.observe(observation(p.config,'imu',10000,2000,x=-1))==Error(Code.STALE)
    assert p.readiness(1).ready
    before=m.requests[-2]
    assert p.observe(observation(p.config,'imu',2,4000,x=.2,status='uncertain'))==Ok(None)
    assert p.readiness(1).reason==Code.NOT_READY
    assert p.observe(observation(p.config,'state',101,5000,x=.2))==Ok(None)
    assert p.readiness(1).ready and m.requests[-2]==before


@pytest.mark.parametrize('stream',['state','imu'])
def test_replay_conflict_time_and_id_fences_are_per_stream(tmp_path,stream):
    p,_,_,clock=ready(tmp_path);clock[0]+=10_000_000
    first=observation(p.config,stream,100,2000)
    assert p.observe(first)==Ok(None)
    assert p.observe(first)==Ok(None)
    assert p.observe(replace(first,pose=Pose2(.1,0,0)))==Error(Code.CONFLICT)
    assert p.observe(observation(p.config,stream,99,3000))==Error(Code.STALE)
    assert p.observe(observation(p.config,stream,101,1999))==Error(Code.STALE)
    assert p.observe(observation(p.config,stream,101,2000))==Error(Code.STALE)
    assert p.observe(observation(p.config,stream,101,3000))==Ok(None)


def test_cross_stream_equal_time_is_ambiguous_and_does_not_consume_id(tmp_path):
    p,_,_,clock=ready(tmp_path);clock[0]+=10_000_000
    assert p.observe(observation(p.config,'state',100,2000))==Ok(None)
    assert p.observe(observation(p.config,'imu',100,2000,status='uncertain'))==Error(Code.STALE)
    assert p.readiness(1).ready
    assert p.observe(observation(p.config,'imu',100,2001,status='uncertain'))==Ok(None)
    assert p.readiness(1).reason==Code.NOT_READY


@pytest.mark.parametrize('acquired_us',[None,1000,2000])
def test_new_epoch_fences_previous_origin_even_without_orderable_time(tmp_path,acquired_us):
    p,_,_,clock=ready(tmp_path);clock[0]+=10_000_000
    first=observation(p.config,'state',100,2000)
    assert p.observe(first)==Ok(None)
    pending=observation(p.config,'imu',2,acquired_us,epoch=2,status='uncertain')
    assert p.observe(pending)==Error(Code.NOT_READY if acquired_us is None else Code.STALE)
    assert p.readiness(1).reason==Code.NOT_READY
    assert p.observe(first)==Error(Code.STALE)
    assert p.observe(observation(p.config,'state',101,4000,epoch=1))==Error(Code.STALE)
    assert p.observe(observation(p.config,'state',101,4000,epoch=2))==Ok(None)
    assert not p.readiness(1).ready  # old goal/frame still invalid


def test_unknown_acquisition_time_cannot_refresh_pose_from_receipt(tmp_path):
    p,_,_,clock=ready(tmp_path);clock[0]+=10_000_000
    old=estimate(p.config)
    unknown=observation(p.config,'imu',2,None,status='uncertain')
    assert p.observe(unknown)==Error(Code.NOT_READY)
    assert p.readiness(1).reason==Code.NOT_READY
    assert p.observe(old)==Ok(None) and p.readiness(1).reason==Code.NOT_READY
    assert p.observe(observation(p.config,'state',2,2000))==Ok(None)
    assert p.readiness(1).ready
    assert p.observe(observation(p.config,'tof:0',999,3000))==Error(Code.UNSUPPORTED)
    assert p.readiness(1).ready
