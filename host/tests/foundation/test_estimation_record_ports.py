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
            row=json.loads(server.recorder.path.read_text().splitlines()[-1])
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
