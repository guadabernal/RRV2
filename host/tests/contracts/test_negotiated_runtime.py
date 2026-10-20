"""Actual FleetServer/transport with explicit policy selection and fake peers."""
import asyncio
from pathlib import Path
import sys
import time
import pytest
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'host'));sys.path.insert(0,str(ROOT/'host/tests/fixtures/wire'))
from peers import Peer,Writer,until
from rrv2.runtime.server import FleetServer
from rrv2.runtime.session import Session
from rrv2.runtime.paths import DEMO_TOKEN
from rrv2.config import Profile,ExploreConfig
from rrv2.protocol.negotiation import PolicyOptions
from rrv2.protocol.types import Error,Code,Ok,Revision
from rrv2.protocol.features import Disposition,SampleStamp
from rrv2.protocol import feature_wire
import fleet_protocol as wire
P=Peer();V=Peer(version=2)

async def connect(server,upgrade=True):
    assert type(await server.recorder.astart()) is Ok
    reader,writer=asyncio.StreamReader(),Writer()
    task=asyncio.create_task(server._accept(reader,writer))
    reader.feed_data(P.hello(DEMO_TOKEN.encode(),upgrade=upgrade).encode())
    await until(lambda:len(writer.frames)==1 or writer.closed)
    return reader,writer,task

async def finish_upgrade(server,reader,writer,*,fragment=False,features=0):
    s=server.sessions[wire.robot_key(1)]
    assert s.controller is None and not s.ready
    assert server.transport.negotiated_identity(s) is None
    s.resume_explore=ExploreConfig();s.resume_sensors=True
    reader.feed_data(P.ack(2,1).encode())
    await until(lambda:len(writer.frames)==2)
    assert writer.frames[-1].payload[0]==wire.STOP
    reader.feed_data(P.frame(2,3,bytes(20)).encode()+P.ack(4,2).encode())
    await until(lambda:len(writer.frames)==3)
    assert writer.frames[-1].payload[0]==6
    raw=P.ack(5,3).encode()+V.offer(6,features).encode()
    if fragment:
        reader.feed_data(raw[:-10]);await asyncio.sleep(.01)
        assert len(writer.frames)==3
        reader.feed_data(raw[-10:])
    else:reader.feed_data(raw)
    await until(lambda:len(writer.frames)==4)
    assert writer.frames[-1].kind==8 and writer.frames[-1].version==2
    assert server.transport.negotiated_identity(s) is None
    reader.feed_data(V.ack(7,4).encode())
    await until(lambda:server.transport.negotiated_identity(s)==V.identity)
    assert not s.ready and not s._protocol_deferred and s.controller is None
    assert s._protocol_acks==[] and s.resume_explore is None and not s.resume_sensors
    assert [f.payload[0] for f in writer.frames if f.kind==5]==[0,2,6]
    return s

@pytest.mark.parametrize('fragment',[False,True])
def test_real_stopped_exchange_disarmed_release_and_future_owner_readiness(tmp_path,fragment):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2'))
        # Diagnostics capacity does not determine whether negotiation can complete.
        server.transport.diagnostics.open=lambda _:Error(Code.FULL)
        reader,writer,task=await connect(server)
        try:
            s=await finish_upgrade(server,reader,writer,fragment=fragment)
            server._control_handle(s).mark_ready()
            assert server._control_handle(s).ready and s.controller is None
            # Repeated release cannot erase a later owner's ready state.
            await server._protocol_effect(s,'resume_start')
            assert s.ready
            s._protocol_deferred=True
            replacement=Session(1,11,Writer(),Profile(),3,'new','fake',1,1)
            server.registry.register(replacement)
            assert server.transport.negotiated_identity(s) is None
            await server._protocol_effect(s,'resume_start')
            assert s._protocol_deferred and not replacement.ready
        finally:
            reader.feed_eof();await task;await server.close()
    asyncio.run(run())

@pytest.mark.parametrize('mode',['prefer_v2','require_v2'])
def test_real_old_peer_fallback_or_required_rejection(tmp_path,mode):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions(mode))
        reader,writer,task=await connect(server,upgrade=False)
        try:
            s=server.sessions[wire.robot_key(1)]
            if mode=='require_v2':
                assert writer.closed and all(f.version==1 and f.payload[0]==wire.STOP for f in writer.frames)
            else:
                reader.feed_data(P.ack(2,1).encode())
                await until(lambda:s.ready)
                assert all(f.version==1 for f in writer.frames)
                assert all(not f.payload or f.payload[0]!=6 for f in writer.frames)
                assert server.transport.negotiated_identity(s) is None
        finally:
            reader.feed_eof();await task;await server.close()
    asyncio.run(run())

def test_two_instances_and_closing_query_fences(tmp_path):
    async def run():
        new=FleetServer(DEMO_TOKEN,capture_dir=tmp_path/'new',protocol_options=PolicyOptions('prefer_v2'))
        old=FleetServer(DEMO_TOKEN,capture_dir=tmp_path/'old')
        r,w,t=await connect(new);r2,w2,t2=await connect(old)
        try:
            s=await finish_upgrade(new,r,w)
            s2=old.sessions[wire.robot_key(1)]
            assert old.transport.negotiated_identity(s) is None and old.transport.negotiated_identity(s2) is None
            assert w2.frames[0].version==1 and len(w2.frames)==1
            w.close();assert new.transport.negotiated_identity(s) is None
        finally:
            r.feed_eof();r2.feed_eof();await asyncio.gather(t,t2);await new.close();await old.close()
    asyncio.run(run())

def test_stalled_upgrade_write_never_releases_barrier(tmp_path):
    from test_host_transport_migration import host_deadlines_version, assert_stalled_upgrade
    version = host_deadlines_version()
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2'))
        reader,writer,task=await connect(server)
        try:
            writer.gate=asyncio.Event()
            started=time.monotonic()
            reader.feed_data(P.ack(2,1).encode())
            await until(lambda:len(writer.frames)==2)
            s=server.sessions[wire.robot_key(1)]
            reader.feed_data(P.ack(3,2).encode())
            assert not s.ready and s._protocol_deferred
            await assert_stalled_upgrade(version,writer,s,
                lambda:server.transport.negotiated_identity(s),until,started=started)
        finally:
            writer.gate.set();reader.feed_eof();await task;await server.close()
    asyncio.run(run())

def test_policy_preparation_preserves_exact_ingress_receipt(tmp_path):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2',1))
        reader,writer,task=await connect(server)
        release=asyncio.Event()
        try:
            s=await finish_upgrade(server,reader,writer,features=1)
            seen=[]; receipts=[]
            async def receive(_session,event):
                seen.append(event)
                return Ok(None)
            server._receive_feature=receive
            original=server.transport._policy_step
            async def observed_policy_step(session,callback,*args,receipt=None):
                if receipt is not None and args[0].version==2:
                    receipts.append(receipt[1])
                return await original(session,callback,*args,receipt=receipt)
            server.transport._policy_step=observed_policy_step
            async def hold(_context):
                await release.wait()
                return Disposition('active',(),False)
            holder=asyncio.create_task(server.transport._policy_step(s,hold))
            await until(lambda:server.transport._slots.get(id(s)) is not None and
                        server.transport._slots[id(s)].preparing is holder)
            payload=feature_wire.encode_measurement(2,bytes(20),SampleStamp(1,100,Revision(0,0,bytes(32))))
            reader.feed_data(V.frame(2,8,payload).encode())
            await until(lambda:len(receipts)==1)
            await asyncio.sleep(.01)
            released_at=time.monotonic_ns()
            release.set()
            await holder
            await until(lambda:len(seen)==1)
            assert seen[0].stamp.received_ns==receipts[0]
            assert seen[0].stamp.received_ns<released_at
        finally:
            release.set();reader.feed_eof();await task;await server.close()
    asyncio.run(run())
