"""Independent structural records and actual runtime persistence/reset guards."""
import asyncio
from dataclasses import FrozenInstanceError, replace
import json
from pathlib import Path
import sys
import pytest
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'host/tests/contracts'))
from test_negotiated_runtime import (FleetServer,DEMO_TOKEN,PolicyOptions,connect,finish_upgrade,V,Session,Writer,Profile)
from test_config_publication import snapshot
from rrv2.protocol.types import Identity,LegacyIdentity,Revision,Stamp,ResetBarrier,Code,Error,Ok
from rrv2.protocol.features import Record
from rrv2.estimation.state import EstimationState
from rrv2.mapping.state import MappingState
from rrv2.config import runtime as config_runtime
sys.path.insert(0,str(ROOT/"host/tests"))
from capture_support import capture_text


def record(identity=V.identity):
    revision=Revision(1,2,bytes([3])*32) if type(identity) is Identity else None
    stamp=Stamp(identity,'state',7 if type(identity) is Identity else 0,
                800 if type(identity) is Identity else None,45,900,None,None,revision)
    return Record(identity,stamp,'observation',b'{"redacted":true}',revision,4)


def test_reset_barrier_and_record_are_structural_immutable_values():
    barrier=ResetBarrier(1,Revision(0,0,bytes(32)))
    with pytest.raises(FrozenInstanceError):barrier.id=2
    for value in (0,-1,True,2**64):
        with pytest.raises(ValueError):ResetBarrier(value,barrier.old_revision)
    with pytest.raises(ValueError):ResetBarrier(1,None)
    assert ResetBarrier(2**64-1,Revision(2**32-1,2**32-1,bytes([255])*32)).id==2**64-1
    value=record()
    assert value.payload==b'{"redacted":true}'
    with pytest.raises(FrozenInstanceError):value.reset_epoch=5
    for change in ({'identity':Identity(1,99,11)},{'revision':None},{'event':'é'},
                   {'payload':bytearray(b'x')},{'payload':b'x'*65537},{'reset_epoch':True}):
        with pytest.raises(ValueError):replace(value,**change)
    assert len(replace(value,payload=bytes(65536)).payload)==65536
    legacy=record(LegacyIdentity(1,10))
    assert legacy.stamp.acquired_us is legacy.stamp.utc_ns is legacy.revision is None


@pytest.mark.parametrize('negotiated',[False,True])
def test_optional_fake_owners_write_exact_actual_jsonl_envelope(tmp_path,monkeypatch,negotiated):
    bound=[]
    def bind(owner,write):bound.append((owner,write))
    monkeypatch.setattr(EstimationState,'bind_record_sink',bind,raising=False)
    monkeypatch.setattr(MappingState,'bind_record_sink',bind,raising=False)
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2'))
        r,w,t=await connect(server,upgrade=negotiated)
        try:
            s=await finish_upgrade(server,r,w) if negotiated else next(iter(server.sessions.values()))
            assert len(bound)==2 and {id(owner) for owner,_ in bound}=={id(s.estimation),id(s.mapping)}
            original=record(V.identity if negotiated else LegacyIdentity(1,10))
            count=server.recorder.count
            assert bound[0][1](original)==Ok(None)
            assert server.recorder.count==count+1
            row=json.loads((await capture_text(server.recorder)).splitlines()[-1])
            value=row['record']
            assert row['event']=='record' and row['session_id']==10
            assert value['identity']==value['stamp']['identity']
            assert value['identity']['kind']==('connected' if negotiated else 'legacy')
            assert value['stamp']['acquired_us']==original.stamp.acquired_us
            assert value['stamp']['received_ns']==original.stamp.received_ns
            assert value['stamp']['serialized_ms']==45 and value['stamp']['acquisition_id']==original.stamp.acquisition_id
            assert value['stamp']['utc_ns'] is value['stamp']['uncertainty_us'] is None
            assert value['revision']==value['stamp']['revision']
            assert value['payload_hex']==original.payload.hex() and value['event']==original.event and value['reset_epoch']==4
            if negotiated:assert value['revision']['active_hash']==original.revision.active_hash.hex()
            else:assert 'boot_id' not in value['identity'] and value['revision'] is None
            with pytest.raises(FrozenInstanceError):original.payload=b'change'
        finally:
            r.feed_eof();await t;await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('case',['identity','legacy_on_v2','disconnected','replaced','closed','malformed','invalid','writer'])
def test_record_sink_rejects_before_success_or_stale_write(tmp_path,monkeypatch,case):
    bound=[]
    monkeypatch.setattr(EstimationState,'bind_record_sink',lambda _,write:bound.append(write),raising=False)
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2'))
        r,w,t=await connect(server)
        try:
            s=await finish_upgrade(server,r,w)
            value=record();expected=Code.STALE
            if case=='identity':value=record(Identity(2,99,10))
            elif case=='legacy_on_v2':value=record(LegacyIdentity(1,10))
            elif case=='disconnected':s.connected=False
            elif case=='replaced':server.registry.register(Session(1,10,Writer(),Profile(),3,'replacement','fake',1,0))
            elif case=='closed':server._services._closed=True;expected=Code.CLOSED
            elif case=='malformed':value=object();expected=Code.INVALID
            elif case=='invalid':object.__setattr__(value,'payload',b'x'*65537);expected=Code.INVALID
            elif case=='writer':
                def fail(*args,**kwargs):raise OSError('private disk detail')
                monkeypatch.setattr(server.recorder,'write',fail);expected=Code.FAILED
            before=server.recorder.count
            assert bound[0](value)==Error(expected)
            assert server.recorder.count==before
        finally:
            monkeypatch.undo()
            r.feed_eof();await t;await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('readiness',['unconfigured','validated','active'])
def test_actual_reset_guard_precedes_map_odom_query_mutation(tmp_path,monkeypatch,readiness):
    config=None if readiness=='unconfigured' else snapshot(1 if readiness=='active' else 0)
    monkeypatch.setattr(config_runtime,'snapshot_for',lambda _:config)
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        r,w,t=await connect(server,upgrade=False)
        try:
            s=next(iter(server.sessions.values()))
            before=(s.odom,s.mapping.map,getattr(s,'_map_query_generation',None),server.recorder.count,tuple(server.events))
            if readiness=='active':
                with pytest.raises(ValueError,match='requires control proof'):
                    await server.control.reset_map(s.key)
                after=(s.odom,s.mapping.map,getattr(s,'_map_query_generation',None),server.recorder.count,tuple(server.events))
                assert after==before
                assert s.config_snapshot is config and s.estimation.config_snapshot is config
            else:
                await server.control.reset_map(s.key)
                assert s.odom is not before[0] and getattr(s,'_map_query_generation',None) is not before[2]
        finally:r.feed_eof();await t;await server.close()
    asyncio.run(run())


# Real transport delivery with independent estimation/mapping collaborators.
from rrv2.protocol.features import Estimate, SampleStamp
from rrv2.protocol.types import Pose2, Velocity
from rrv2.protocol import feature_wire
from test_negotiated_runtime import until
from peers import assert_estimation_lifecycle
from types import SimpleNamespace


def detached(stamp):
    return Estimate(stamp, 1, Pose2(0, 0, 0), Velocity(0, 0), (1.,0.,0.,0.,1.,0.,0.,0.,1.), 'uncertain')


def observation(kind, seq, acquisition=1, acquired=1000, revision=Revision(0,0,bytes(32))):
    if kind == 2: payload = bytes(20)
    elif kind == 7: payload = bytes(45)
    else:
        payload = bytearray(23+16*19)
        payload[1:3] = bytes([1,1]); payload[12:14] = bytes([16,1])
        payload = bytes(payload)
    return V.frame(kind, seq, feature_wire.encode_measurement(kind, payload, SampleStamp(acquisition, acquired, revision)))


def test_nonfatal_domain_observations_allow_later_state_and_projection(tmp_path, monkeypatch):
    initial=snapshot();monkeypatch.setattr(config_runtime,'snapshot_for',lambda _:initial)
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2',3))
        r,w,t=await connect(server)
        seen=[];mapped=[];accepted=[];raw=[];latest=None
        try:
            s=await finish_upgrade(server,r,w,features=3)
            original=server.control.receive_feature
            async def control(event):
                result=await original(event);raw.append((event,result));return result
            monkeypatch.setattr(server.control,'receive_feature',control)
            def estimate(event):
                nonlocal latest
                seen.append(event)
                if event.kind=='imu' or event.stamp.revision.config_epoch==0:return Error(Code.NOT_READY)
                latest=detached(event.stamp);return Ok(latest)
            def mapping(event,value):
                mapped.append((event,value))
                if event.kind=='tof' and (value is None or event.stamp.acquired_us!=3000):return Error(Code.NOT_READY)
                accepted.append((event,value));return Ok(None)
            monkeypatch.setattr(s.estimation,'receive_feature',estimate)
            monkeypatch.setattr(s.estimation,'snapshot_estimate',lambda:latest)
            monkeypatch.setattr(s.mapping,'receive_feature',mapping)
            async def send(frame,done):
                r.feed_data(frame.encode());await until(lambda:w.closed or done())
                await asyncio.sleep(.002);assert not w.closed and s.connected and not s.ready and s.controller is None
            await send(observation(7,8),lambda:len(seen)==1)
            assert latest is None and not mapped and not raw
            await send(observation(2,9),lambda:len(seen)==2)
            assert raw[-1][1]==Ok(None) and latest is None and not mapped
            assert server.control.configurations.raw_state(V.identity).acquisition_id==1
            await send(observation(3,10,1,500),lambda:len(mapped)==1)
            assert mapped[-1][1] is None and not accepted
            active=snapshot(1).revision
            await send(observation(2,11,2,2000,active),lambda:len(seen)==3)
            assert mapped[-1][1] is latest and len(accepted)==1
            await send(observation(3,12,2,500,active),lambda:len(mapped)==3)
            assert mapped[-1][1] is latest and len(accepted)==1
            await send(observation(2,13,3,3000,active),lambda:len(seen)==4)
            await send(observation(3,14,3,3000,active),lambda:len(mapped)==5)
            assert [event.kind for event,_ in accepted]==['state','state','tof']
            assert all(result==Ok(None) for _,result in raw)
            assert len(raw)==3 and s.config_snapshot is initial  # receipt did not activate or mark ready
            assert mapped[-1][1] is latest and latest.stamp.acquisition_id==3
        finally:r.feed_eof();await t;await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('owner',['estimation','mapping','mapping_state','control'])
@pytest.mark.parametrize('outcome',[Code.NOT_READY,Code.UNSUPPORTED,Code.STALE,Code.FAILED,'malformed','exception'])
def test_receipt_classification_preserves_other_owner_failures(tmp_path,monkeypatch,owner,outcome):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2',3))
        r,w,t=await connect(server);calls=[]
        try:
            s=await finish_upgrade(server,r,w,features=3)
            def result(*args):
                calls.append(args)
                if outcome=='exception':raise ValueError('synthetic')
                return object() if outcome=='malformed' else Error(outcome)
            async def control(event):return result(event)
            if owner=='control':monkeypatch.setattr(server.control,'receive_feature',control)
            elif owner=='mapping_state':
                monkeypatch.setattr(s.estimation,'receive_feature',lambda event:Ok(detached(event.stamp)))
                monkeypatch.setattr(s.mapping,'receive_feature',result)
            else:monkeypatch.setattr(getattr(s,owner),'receive_feature',result)
            kind=2 if owner in ('control','mapping_state') else 7 if owner=='estimation' else 3
            r.feed_data(observation(kind,8).encode())
            await until(lambda:bool(calls));await asyncio.sleep(.005)
            nonfatal=outcome==Code.UNSUPPORTED or (outcome==Code.NOT_READY and owner!='control')
            if nonfatal:assert not w.closed and s.connected
            else:await until(lambda:w.closed)
            assert len(calls)==1 and not s.ready
        finally:r.feed_eof();await t;await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('after_await',[False,True])
def test_raw_control_replacement_fence_prevents_notready_owner_delivery(tmp_path,monkeypatch,after_await):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2',3))
        r,w,t=await connect(server);entered=asyncio.Event();release=asyncio.Event();calls=[]
        try:
            s=await finish_upgrade(server,r,w,features=3)
            async def control(event):
                entered.set();await release.wait();return Ok(None)
            monkeypatch.setattr(server.control,'receive_feature',control)
            monkeypatch.setattr(s.estimation,'receive_feature',lambda event:calls.append(event) or Error(Code.NOT_READY))
            frame=observation(2,8)
            if after_await:r.feed_data(frame.encode());await entered.wait()
            successor=Session(1,10,Writer(),Profile(),3,'replacement','fake',1,0)
            server.registry.register(successor)
            if after_await:
                release.set();await until(lambda:w.closed)
            else:
                event=feature_wire.decode_event(frame,V.identity,received_ns=1)
                assert await server._receive_feature(s,event)==Error(Code.STALE)
                assert not entered.is_set()
            assert not calls and not successor.writer.closed and not successor.ready
        finally:release.set();r.feed_eof();await t;await server.close()
    asyncio.run(run())


def test_estimator_lifecycle_fixture_old_and_new_are_exact():
    config=snapshot(1)
    stamp=Stamp(V.identity,'state',3,3000,100,1,None,None,config.revision)
    value=detached(stamp)
    inert=SimpleNamespace(config_snapshot=config,snapshot_estimate=lambda:None)
    current=SimpleNamespace(config_snapshot=config,snapshot_estimate=lambda:value)
    for module in (SimpleNamespace(),SimpleNamespace(ESTIMATION_LIFECYCLE_VERSION=0)):
        assert_estimation_lifecycle(module,inert,config,V.identity,3,3000)
        with pytest.raises(AssertionError):assert_estimation_lifecycle(module,current,config,V.identity,3,3000)
    module=SimpleNamespace(ESTIMATION_LIFECYCLE_VERSION=1)
    assert_estimation_lifecycle(module,current,config,V.identity,3,3000)
    for field,changed in [('stamp',replace(stamp,identity=Identity(1,99,11))),('stamp',replace(stamp,revision=Revision(2,1,bytes(32)))),
                          ('stamp',replace(stamp,acquisition_id=2)),('stamp',replace(stamp,acquired_us=2999)),
                          ('stamp',replace(stamp,received_ns=None)),('status','ready'),('odom_epoch',0),
                          ('pose',Pose2(1,0,0)),('velocity',Velocity(1,0))]:
        bad=replace(value,**{field:changed})
        with pytest.raises(AssertionError):assert_estimation_lifecycle(module,SimpleNamespace(config_snapshot=config,snapshot_estimate=lambda:bad),config,V.identity,3,3000)
    with pytest.raises(AssertionError):assert_estimation_lifecycle(module,inert,config,V.identity,3,3000)
    with pytest.raises(AssertionError):assert_estimation_lifecycle(module,current,snapshot(1),V.identity,3,3000)
    for marker in (-1,2,True,None,'1'):
        with pytest.raises(AssertionError,match='unknown estimation lifecycle'):
            assert_estimation_lifecycle(SimpleNamespace(ESTIMATION_LIFECYCLE_VERSION=marker),inert,config,V.identity,3,3000)


def test_actual_runtime_record_serialization_is_in_writer_and_offline_sink_is_unchanged(tmp_path, monkeypatch):
    from rrv2.estimation import service
    from rrv2.mapping import state as map_state
    config = snapshot(1)
    monkeypatch.setattr(config_runtime, 'snapshot_for', lambda _: config)
    def no_parent_grid(*args, **kwargs):
        raise AssertionError('grid allocation entered transport session')
    monkeypatch.setattr(map_state, 'LiveMap', no_parent_grid)
    async def run():
        server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path,
                             protocol_options=PolicyOptions('prefer_v2', 3))
        r, w, task = await connect(server)
        try:
            session = await finish_upgrade(server, r, w, features=3)
            frame = observation(2, 8, 1, 1000, config.revision)
            original_json = service.json
            def forbidden(*args, **kwargs):
                raise AssertionError('JSON serialization entered transport estimator')
            monkeypatch.setattr(service, 'json', SimpleNamespace(dumps=forbidden))
            r.feed_data(frame.encode())
            await until(lambda: session.estimation.snapshot_estimate() is not None)
            assert session.estimation._estimator.record_result == Ok(None)
            rows = [json.loads(row) for row in (await capture_text(server.recorder)).splitlines()]
            records = [row['record'] for row in rows if row.get('event') == 'record']
            assert len(records) == 1
            persisted = records[0]
            assert persisted['stamp']['acquired_us'] == 1000
            assert persisted['stamp']['identity']['boot_id'] == V.identity.boot_id
            payload = json.loads(bytes.fromhex(persisted['payload_hex']))
            assert payload['status'] == 'uncertain' and payload['pose'] == {'x_m':0., 'y_m':0., 'yaw_rad':0.}
            monkeypatch.setattr(service, 'json', original_json)
            peer = service.create_estimator(config)
            received = []
            peer.bind_record_sink(lambda value: received.append(value) or Ok(None))
            sample = feature_wire.decode_event(frame, V.identity, received_ns=123)
            assert type(peer.observe(sample)) is Ok
            assert len(received) == 1 and type(received[0]) is Record
            assert received[0].stamp is sample.stamp
            peer_payload = json.loads(received[0].payload)
            assert peer_payload['pose'] == payload['pose'] and peer_payload['status'] == payload['status']
            assert received[0].reset_epoch == peer.epoch and received[0].revision == config.revision
        finally:
            r.feed_eof()
            await task
            await server.close()
    asyncio.run(run())
