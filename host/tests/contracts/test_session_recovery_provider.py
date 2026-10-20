"""Independent recovery composition; no T08b replacement implementation imported."""
import asyncio
from dataclasses import replace
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import time

import pytest
import fleet_protocol as wire
from rrv2.api.client import ServiceEvent
from rrv2.config import Profile, ExploreConfig
from rrv2.protocol.types import Code, Error, Ok, Identity, LegacyIdentity, freeze_json
from rrv2.runtime.server import FleetServer, DEMO_TOKEN
from rrv2.runtime.session import Session
from rrv2.transport.liveness import Freshness
from test_negotiated_runtime import Writer, connect, until, finish_upgrade, V
from rrv2.protocol.negotiation import PolicyOptions
from capture_support import capture_text

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location('recovery_fleet_fixture', ROOT/'host/tests/test_fleet.py')
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


@pytest.fixture
def server(tmp_path):
    value = FleetServer(DEMO_TOKEN, capture_dir=tmp_path)
    yield value
    value.recorder.close()


def session(sid=8):
    return Session(1, sid, Writer(), Profile(calibrated=True), wire.MOTORS|wire.ENCODERS,
                   'synthetic', '127.0.0.1', 1, 10)


def identity_record(identity):
    value = dict(kind='legacy', robot_id=identity.robot_id, session_id=identity.session_id)
    if type(identity) is Identity:
        value.update(kind='v2', boot_id=identity.boot_id)
    return value


def evidence(identity=LegacyIdentity(1,8), previous=None, generation=2):
    relation = ('same_boot' if identity.boot_id == previous.boot_id else 'changed_boot') \
        if type(identity) is Identity and type(previous) is Identity else 'unverified'
    return dict(event='session_recovery', identity=identity_record(identity),
                previous_identity=None if previous is None else identity_record(previous),
                generation=generation, previous_generation=None if previous is None else 1,
                boot_relation=relation, continuity='fresh', received_ns=time.monotonic_ns())


def hello(s):
    return wire.Packet(wire.HELLO,s.robot_id,s.session_id,1,s.uptime_ms)


def public_observations(server, s, identity, generation=2):
    # Explicit public transport collaborator, not a synthetic replacement engine.
    def freshness(candidate):
        if server.sessions.get(candidate.key) is not candidate or candidate is not s or not s.connected:
            return Error(Code.STALE)
        return Ok(Freshness(identity,generation,time.monotonic_ns(),0,None,None,(None,None,None)))
    server.transport.freshness = freshness
    server.transport.connection_generation = lambda candidate: (Ok(generation)
        if server.sessions.get(candidate.key) is candidate and candidate is s else Error(Code.STALE))


@pytest.mark.parametrize('current,previous', [
    (LegacyIdentity(1,8),LegacyIdentity(1,7)), (Identity(1,99,8),Identity(1,99,7)),
    (Identity(1,100,8),Identity(1,99,7)), (Identity(1,99,8),LegacyIdentity(1,7)),
    (LegacyIdentity(1,8),Identity(1,99,7))])
def test_actual_fresh_candidate_never_carries_positive_state(server,current,previous):
    old,s = session(7),session()
    old.connected=False; old.uptime_ms=2**32-2; s.uptime_ms=1
    old.odom.pose.x_m=4; old.map.rays=12; old.trajectory.append((4,0))
    old.resume_explore=ExploreConfig();old.resume_sensors=True;old.goal=object();old.explorer=object()
    old._config_snapshot=SimpleNamespace(readiness='active')
    server.registry.register(old)
    server.transport.connection_generation=lambda captured: Ok(1) if captured is old else Error(Code.STALE)
    before=(old.odom,old.map,old.trajectory,old.goal,old.explorer,old.resume_explore,old.config_snapshot)
    data=evidence(current,previous)
    assert server.transport.hooks.prepare_recovery(s,old,hello(s),data)==Ok(None)
    assert (old.odom,old.map,old.trajectory,old.goal,old.explorer,old.resume_explore,old.config_snapshot)==before
    assert old.odom.pose.x_m==4 and old.map.rays==12 and list(old.trajectory)==[(4,0)]
    assert s.odom is not old.odom and s.map is not old.map and s.trajectory is not old.trajectory
    assert s.odom.pose.x_m==0 and s.map.rays==0 and not s.trajectory
    assert not s.ready and not s.speed_mode and s.controller is None
    assert s.goal is s.explorer is s.resume_explore is None and not s.resume_sensors
    assert s.config_snapshot is None and not s.writer.frames and not old.writer.frames
    data['identity']['robot_id']=2
    assert s._recovery_event.data['identity']['robot_id']==1  # detached input
    with pytest.raises(TypeError):s._recovery_event.data['identity']['robot_id']=2


def test_actual_negative_gap_survives_unverified_recovery(server):
    old,s=session(7),session();server.registry.register(old)
    data=dict(encoder_left=0,encoder_right=0,pwm_left=0,pwm_right=0)
    assert old.estimation.observe_legacy_state(old.profile,True,data,100,1)==Ok(None)
    assert old.estimation.observe_legacy_state(old.profile,True,data,2201,3.101)==Error(Code.NOT_READY)
    assert old.estimation.legacy_motion_unknown
    assert server._prepare_recovery(s,old,hello(s),evidence(previous=LegacyIdentity(1,7)))==Ok(None)
    assert s.estimation.legacy_motion_unknown and old.estimation.legacy_motion_unknown
    assert s.odom is not old.odom and s.map is not old.map and not s.ready


@pytest.mark.parametrize('change', ['extra','missing','large','event','continuity','identity','boot',
    'generation_zero','generation_bool','generation_overflow','prior_zero','prior_equal',
    'relation','time_negative','time_bool','old_absent','hello','alias','active','controller'])
def test_preparation_rejects_without_mutating_predecessor(server,change):
    old,s=session(7),session();server.registry.register(old)
    data=evidence(previous=LegacyIdentity(1,7));first=hello(s)
    old.odom.pose.x_m=3;old.map.rays=4
    if change=='extra':data['extra']=0
    elif change=='missing':del data['continuity']
    elif change=='large':data['event']='x'*1025
    elif change=='event':data['event']='boot'
    elif change=='continuity':data['continuity']='carried'
    elif change=='identity':data['identity']['session_id']=9
    elif change=='boot':data['identity']['boot_id']=99
    elif change=='generation_zero':data['generation']=0
    elif change=='generation_bool':data['generation']=True
    elif change=='generation_overflow':data['generation']=2**64
    elif change=='prior_zero':data['previous_generation']=0
    elif change=='prior_equal':data['previous_generation']=2
    elif change=='relation':data['boot_relation']='same_boot'
    elif change=='time_negative':data['received_ns']=-1
    elif change=='time_bool':data['received_ns']=True
    elif change=='old_absent':data['previous_identity']=None;data['previous_generation']=None
    elif change=='hello':first=replace(first,kind=wire.STATE)
    elif change=='alias':s.estimation=old.estimation
    elif change=='active':s._config_snapshot=SimpleNamespace(readiness='active')
    else:s.controller=object()
    assert isinstance(server._prepare_recovery(s,old,first,data),Error)
    assert server.sessions[old.key] is old and old.connected and not old.writer.closed
    assert old.odom.pose.x_m==3 and old.map.rays==4 and not old.writer.frames
    assert not hasattr(s,'_recovery_event')


def prepared(server, identity=Identity(1,99,8)):
    s=session();data=freeze_json(evidence(identity))
    assert server._prepare_recovery(s,None,hello(s),data)==Ok(None)
    server.registry.register(s);public_observations(server,s,identity)
    return s,data


@pytest.mark.parametrize('ports',[False,True])
def test_recovered_actual_dispatch_frozen_optional_consumers_and_one_event(server,ports):
    async def run():
        try:
            assert type(await server.recorder.astart()) is Ok
            s,data=prepared(server);seen=[];published=[]
            server._services.subscribe('proof',('registry',),published.append)
            if ports:
                def receive(event):
                    assert type(event) is ServiceEvent and event.topic=='registry' and event.received_ns==data['received_ns']
                    with pytest.raises(TypeError):event.data['generation']=5
                    with pytest.raises(TypeError):event.data['identity']['robot_id']=2
                    seen.append(event);return Ok(None)
                server.control.recovered=receive;s.estimation.recovered=receive
            assert server.transport.hooks.recovered(s,data)==Ok(None)
            assert len(seen)==(2 if ports else 0) and len(published)==1
            assert published[0].data==data and not s.ready and s.controller is None and not s.writer.frames
            assert s.goal is s.explorer is s.resume_explore is None
            with pytest.raises(TypeError):published[0].data['identity']['robot_id']=2
            assert server._recovered(s,data)==Error(Code.STALE) and len(published)==1
            records=[json.loads(row) for row in (await capture_text(server.recorder)).splitlines()]
            assert [r['event'] for r in records]==['session_recovery']
            assert {key:records[0][key] for key in data}==data
            assert server.recorder.durable_count==1
        finally:
            result=await server.recorder.aclose()
            assert result.settled and not result.unsettled
            assert server.recorder.worker.process.exitcode is not None
            assert server.recorder.worker.task.done()
    asyncio.run(run())


@pytest.mark.parametrize('case',['wrong_identity','wrong_generation','replacement','retired',
    'callback_replace','callback_generation','exception','malformed','noncallable','async','async_object','typed_error'])
def test_recovered_rejects_stale_or_invalid_callback_without_later_publication(server,case):
    s,data=prepared(server);seen=[];published=[];coroutines=[]
    server._services.subscribe('proof',('registry',),published.append)
    s.estimation.recovered=lambda event:seen.append('estimation') or Ok(None)
    def callback(event):
        seen.append('control')
        if case=='callback_replace':server.registry.register(session())
        elif case=='callback_generation':public_observations(server,s,Identity(1,99,8),3)
        elif case=='exception':raise RuntimeError('private callback failure')
        elif case=='malformed':return None
        elif case=='typed_error':return Error(Code.NOT_READY)
        return Ok(None)
    server.control.recovered=callback
    if case=='wrong_identity':public_observations(server,s,Identity(1,100,8))
    elif case=='wrong_generation':public_observations(server,s,Identity(1,99,8),3)
    elif case=='replacement':server.registry.register(session())
    elif case=='retired':server.sessions.clear()
    elif case=='noncallable':server.control.recovered=None
    elif case in ('async','async_object'):
        async def result():pytest.fail('async owner must not execute')
        def async_callback(event):
            value=result();coroutines.append(value);return value
        if case=='async':server.control.recovered=async_callback
        else:
            class AsyncPort:
                def __call__(self,event):return async_callback(event)
            server.control.recovered=AsyncPort()
    result=server._recovered(s,data)
    assert isinstance(result,Error) and 'estimation' not in seen and not published
    assert all(c.cr_frame is None for c in coroutines)
    assert server.recorder.count==0 and not s.writer.frames and not s.ready


def test_recovered_captures_estimation_owner_before_first_callback(server):
    s,data=prepared(server);seen=[];captured=s.estimation
    captured.recovered=lambda e:seen.append('captured') or Ok(None)
    def replace_owner(event):
        s.estimation=SimpleNamespace(recovered=lambda e:pytest.fail('new owner notification'))
        return Ok(None)
    server.control.recovered=replace_owner
    assert server._recovered(s,data)==Ok(None) and seen==['captured']


@pytest.mark.parametrize('replaced',[False,True])
def test_actual_retained_generation_cleanup_query_and_offline_fence(tmp_path,replaced):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        r,w,t=await connect(server,upgrade=False)
        s=server.sessions[wire.robot_key(1)];generation=server.transport.connection_generation(s)
        assert isinstance(generation,Ok) and 0<generation.value<2**64
        published=[];server._services.subscribe('proof',('registry',),published.append)
        entered=asyncio.Event();release=asyncio.Event()
        original=server.control.disconnect
        async def cleanup(handle):
            entered.set();await release.wait();await original(handle)
        server.control.disconnect=cleanup
        r.feed_eof();await entered.wait()
        # Real finalization retains its binding while the captured owner awaits.
        s.connected=False;w.close()
        assert server.transport.connection_generation(s)==generation
        if replaced:server.registry.register(session(10))  # same wire ID, different captured object
        release.set();await t
        offline=[event for event in published if event.data.get('connected') is False]
        assert len(offline)==(0 if replaced else 1)
        assert server.transport.connection_generation(s)==Error(Code.STALE)
        assert not server.transport._links and not server.transport._policies
        await server._disconnect(s)
        assert len(published)==len(offline)  # no duplicate event after retirement
        await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('version',[0,1])
def test_quick_reconnect_expectations_both_versions(version):
    first=SimpleNamespace(map=SimpleNamespace(rays=2),odom=SimpleNamespace(pose=SimpleNamespace(x_m=1)),trajectory=[])
    second=SimpleNamespace(map=first.map if version==0 else object(),odom=first.odom if version==0 else object(),
        trajectory=[],goal=None,explorer=object() if version==0 else None,resume_explore=None,
        explore_faulted=None,resume_sensors=False,session_id=9)
    robot=SimpleNamespace(pwm=[0,0],commands=[])
    asyncio.run(fixture.assert_quick_reconnect(version,first,second,robot,['resumed'] if version==0 else [],1,1))


@pytest.mark.parametrize('bad',['map','odom','trajectory','goal','explorer','resume','drive','pwm'])
def test_fresh_reconnect_expectation_rejects_carry_or_redrive(bad):
    first=SimpleNamespace(map=object(),odom=object(),trajectory=[])
    second=SimpleNamespace(map=object(),odom=object(),trajectory=[],goal=None,explorer=None,
        resume_explore=None,explore_faulted=None,resume_sensors=False,session_id=9)
    robot=SimpleNamespace(pwm=[0,0],commands=[])
    if bad in ('map','odom','trajectory'):setattr(second,bad,getattr(first,bad))
    elif bad in ('goal','explorer'):setattr(second,bad,object())
    elif bad=='resume':second.resume_explore=object()
    elif bad=='drive':robot.commands=[(1,9,wire.DRIVE_SPEED,10,10,0)]
    else:robot.pwm=[1,1]
    with pytest.raises(AssertionError):
        asyncio.run(fixture.assert_quick_reconnect(1,first,second,robot,[],0,0))


@pytest.mark.parametrize('case',['valid','boot','kind','generation'])
def test_preparation_checks_actual_current_negotiated_predecessor(tmp_path,case):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2'))
        r,w,t=await connect(server)
        try:
            old=await finish_upgrade(server,r,w);candidate=session(11)
            prior=server.transport.freshness(old)
            assert isinstance(prior,Ok) and prior.value.identity==V.identity
            data=evidence(Identity(1,V.identity.boot_id,11),V.identity,prior.value.generation+1)
            data['previous_generation']=prior.value.generation
            if case=='boot':
                data['previous_identity']['boot_id']+=1;data['boot_relation']='changed_boot'
            elif case=='kind':
                data['previous_identity']=identity_record(LegacyIdentity(1,old.session_id))
                data['boot_relation']='unverified'
            elif case=='generation':
                data['previous_generation']+=1;data['generation']+=1
            owners=(old.control,old.estimation,old.mapping)
            result=server._prepare_recovery(candidate,old,hello(candidate),data)
            assert result==(Ok(None) if case=='valid' else Error(Code.STALE))
            assert server.sessions[old.key] is old and old.connected and not w.closed
            assert (old.control,old.estimation,old.mapping)==owners
        finally:
            r.feed_eof();await t;await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('case',['failed','disconnected','closing','zero','bool','overflow','missing_binding','missing_link','unregistered'])
def test_retained_generation_query_limits(tmp_path,case):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        r,w,t=await connect(server,upgrade=False)
        s=server.sessions[wire.robot_key(1)];transport=server.transport
        binding=transport._policies[id(s)];link=transport._links[id(s)]
        expected=transport.connection_generation(s);generation=link.generation
        try:
            if case=='failed':transport._policies[id(s)]=(binding[0],binding[1],True)
            elif case=='disconnected':s.connected=False
            elif case=='closing':w.close()
            elif case=='zero':link.generation=0
            elif case=='bool':link.generation=True
            elif case=='overflow':link.generation=2**64
            elif case=='missing_binding':transport._policies.pop(id(s))
            elif case=='missing_link':transport._links.pop(id(s))
            else:server.sessions.clear()
            assert transport.connection_generation(s)==(expected if case in ('failed','disconnected','closing') else Error(Code.STALE))
        finally:
            transport._policies[id(s)]=binding;transport._links[id(s)]=link
            link.generation=generation;server.registry.register(s);s.connected=True
            r.feed_eof();await t;await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('calibrated',[False,True])
@pytest.mark.parametrize('alias',[None,'control','estimation','mapping','odom','trajectory','map'])
def test_recovery_optional_absent_map_is_not_a_shared_owner(server,calibrated,alias):
    old=Session(1,7,Writer(),Profile(calibrated=calibrated),0,'synthetic','127.0.0.1',1,10)
    new=Session(1,8,Writer(),Profile(calibrated=calibrated),0,'synthetic','127.0.0.1',1,10)
    server.registry.register(old)
    if alias is not None:setattr(new,alias,getattr(old,alias))
    result=server._prepare_recovery(new,old,hello(new),evidence(previous=LegacyIdentity(1,7)))
    allowed=alias is None or alias=='map' and not calibrated
    assert result==(Ok(None) if allowed else Error(Code.INVALID))
    assert server.sessions[old.key] is old and old.connected and not old.writer.closed
    if not calibrated:assert new.map is old.map is None
    elif alias is None:assert new.map is not old.map
    assert not new.ready and new.controller is None and not new.writer.frames
