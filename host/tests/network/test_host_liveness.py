"""Real transport/runtime, deterministic policy collaborators and synthetic peers."""
import asyncio
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
import sys
import time
from types import SimpleNamespace
import pytest

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'host/tests/contracts'))
from test_negotiated_runtime import connect, finish_upgrade, V
from peers import Peer, Writer, until
import fleet_protocol as wire
from rrv2.runtime.server import FleetServer, DEMO_TOKEN
from rrv2.runtime.session import Session
from rrv2.config import Profile
from rrv2.protocol.types import Ok, Error, Code, Revision
from rrv2.protocol.features import AuthorityRequest, RequestMeta, SampleStamp, Disposition, Action
from rrv2.protocol.feature_wire import encode_measurement, MEASUREMENT
from rrv2.protocol.negotiation import PolicyOptions
from rrv2.protocol.session import SessionPolicy
from rrv2.protocol.contracts import KEEPALIVE_CAPABILITY, KEEPALIVE_FEATURE, Frame
from rrv2.transport import server as transport

P=Peer()
IMU=wire.IMU_DATA.pack(1,0,0,0,1,0,0,0,0,0,0,3)
STATE=wire.STATE_DATA.pack(0,0,0,0,-50,0,10000,0)


async def legacy(server,robot=1,caps=8):
    p=Peer(robot_id=robot)
    r,w=asyncio.StreamReader(),Writer()
    task=asyncio.create_task(server._accept(r,w))
    r.feed_data(p.hello(DEMO_TOKEN.encode(),caps).encode())
    await until(lambda:len(w.frames)==1)
    r.feed_data(p.ack(2,1).encode())
    s=server.sessions[wire.robot_key(robot)]
    await until(lambda:s.ready)
    return r,w,task,s


async def finish(server,*peers):
    for r,w,t,s in peers:
        if w.gate:w.gate.set()
        r.feed_eof()
    await asyncio.gather(*(p[2] for p in peers))
    await server.close()
    assert not server.transport._slots and not server.transport._links


def test_three_second_fragment_survives_polls_other_peer_continues(tmp_path):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        a=await legacy(server);b=await legacy(server,2)
        try:
            r,w,t,s=a
            before=server.transport.freshness(s).value
            raw=P.frame(wire.IMU,3,IMU).encode()
            r.feed_data(raw[:29])
            for seq in range(3,34):
                b[0].feed_data(Peer(robot_id=2).frame(wire.IMU,seq,IMU).encode())
                await asyncio.sleep(.1)
            assert s.connected and not w.closed and s.imu_count==0
            assert server.transport.freshness(s).value.last_rx_ns==before.last_rx_ns
            r.feed_data(raw[29:])
            await until(lambda:s.imu_count==1)
            f=server.transport.freshness(s).value
            assert f.last_imu_ns==f.last_rx_ns and f.last_state_ns is None
            assert s.uptime_ms==100 and s.last_state_at==0 and b[3].imu_count==31
            with pytest.raises(ValueError,match='fresh telemetry'):server._can_move(s)
            with pytest.raises(FrozenInstanceError):f.last_state_ns=1
        finally:await finish(server,a,b)
    asyncio.run(run())


def test_three_second_write_receives_imu_and_ack_fault_is_not_death(tmp_path):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        a=await legacy(server);b=await legacy(server,2)
        r,w,t,s=a
        try:
            w.gate=asyncio.Event()
            operation=asyncio.create_task(server._send(s,wire.SENSORS,1))
            await until(lambda:len(w.frames)==2)
            for seq in range(3,34):
                r.feed_data(P.frame(wire.IMU,seq,IMU).encode())
                b[0].feed_data(Peer(robot_id=2).frame(wire.IMU,seq,IMU).encode())
                await asyncio.sleep(.1)
            assert not operation.done() and not w.closed and s.imu_count==31
            assert s.control.acknowledgment_fault and s.last_state_at==0
            assert len(w.frames)==2  # bounded STOP waits before reservation
            await server._send(b[3],wire.STOP)
            assert b[1].frames[-1].payload[0]==wire.STOP
            w.gate.set();await operation
            await until(lambda:len(w.frames)==3)
            r.feed_data(P.ack(34,w.frames[1].seq).encode()+P.ack(35,w.frames[2].seq).encode())
            await until(lambda:not s.pending)
            assert s.connected and not w.closed and s.control.acknowledgment_fault
            assert len([f for f in w.frames if f.payload[0]==wire.STOP])==1
        finally:await finish(server,a,b)
    asyncio.run(run())


def clocked(monkeypatch):
    clock=SimpleNamespace(ns=time.monotonic_ns())
    monkeypatch.setattr(transport,'time',SimpleNamespace(monotonic=time.monotonic,monotonic_ns=lambda:clock.ns))
    monkeypatch.setattr(transport,'HEARTBEAT_SECONDS',.01)
    return clock


@pytest.mark.parametrize('version,capable',[(1,True),(1,False),(2,True),(2,False)])
def test_capability_scheduler_idle_windows_and_no_state_or_owner_effect(tmp_path,monkeypatch,version,capable):
    async def run():
        clock=clocked(monkeypatch)
        mask=3|(KEEPALIVE_FEATURE if capable else 0)
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,
            protocol_options=PolicyOptions('prefer_v2',mask) if version==2 else None)
        if version==1:
            peer=await legacy(server,caps=KEEPALIVE_CAPABILITY if capable else 0)
        else:
            r,w,t=await connect(server)
            s=await finish_upgrade(server,r,w,features=mask)
            peer=(r,w,t,s)
        r,w,t,s=peer;p=P if version==1 else V
        try:
            initial=len(w.frames);original_uptime=s.uptime_ms;state_time=s.last_state_at
            seq=8 if version==2 else 3
            for _ in range(31):
                clock.ns+=1_000_000_000
                if capable:
                    await until(lambda:len(w.frames)>initial)
                    frame=w.frames[-1];initial=len(w.frames)
                    assert frame.kind==wire.COMMAND and frame.payload[0]==wire.WELCOME and frame.uptime_ms==0
                    assert frame.payload[33:]==bytes(60) if version==2 else frame.payload[1:5]==bytes(4)
                    r.feed_data(p.ack(seq,frame.seq).encode())
                else:
                    # Complete authenticated LOG keeps this peer live, but no
                    # speculative heartbeat may be sent without capability.
                    r.feed_data(p.frame(wire.LOG,seq,b'alive').encode())
                seq+=1
                await until(lambda:s.rx_seq==seq-1)
                await asyncio.sleep(.012)
                assert not w.closed and s.uptime_ms==original_uptime and s.last_state_at==state_time
            if not capable:assert len(w.frames)==initial
            assert not s.pending and (s.ready if version==1 else not s.ready)
        finally:await finish(server,peer)
    asyncio.run(run())


def test_lost_heartbeat_late_ack_and_silent_timeout_cause(tmp_path,monkeypatch):
    async def run():
        clock=clocked(monkeypatch);server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        peer=await legacy(server,caps=KEEPALIVE_CAPABILITY);r,w,t,s=peer
        epoch=server.transport.diagnostic_epoch(s)
        try:
            clock.ns+=1_000_000_000;await until(lambda:len(w.frames)==2)
            first=w.frames[-1]
            clock.ns+=4_000_000_000;await asyncio.sleep(.04)
            assert len(w.frames)==2
            clock.ns+=1_000_000_000;await until(lambda:len(w.frames)==3)
            second=w.frames[-1]
            r.feed_data(P.ack(3,first.seq).encode());await until(lambda:s.rx_seq==3)
            await asyncio.sleep(.03);assert len(w.frames)==3
            r.feed_data(P.ack(4,second.seq).encode());await until(lambda:s.rx_seq==4)
            assert not s.pending and s.uptime_ms==100 and s.last_state_at==0
            clock.ns+=10_000_000_000
            await until(lambda:w.closed)
            r.feed_eof();await t
            events=server.transport.diagnostics.host_replay(epoch,0,100).value[0]
            assert events[-1].reason==3
            assert any('peer silence timeout' in message for message in server.events)
            assert not s.connected
        finally:await finish(server,peer)
    asyncio.run(run())


def test_typed_tof_sensor_clock_uses_public_stamp_size_not_id_bytes(tmp_path):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2',1))
        r,w,t=await connect(server);s=await finish_upgrade(server,r,w,features=1)
        try:
            body=bytearray(1+22+16*19);body[0]=2;body[1]=body[2]=1;body[12]=16;body[13]=1
            revision=Revision(1,1,bytes([1])*32)
            # Acquisition-ID low byte1, old incorrect offset28 byte1, sensor2.
            payload=encode_measurement(wire.TOF,bytes(body),SampleStamp(257,1,revision))
            assert MEASUREMENT.size==56 and payload[0]==1 and payload[28]==1 and payload[56]==2
            r.feed_data(V.frame(wire.TOF,8,payload).encode())
            await until(lambda:s.rx_seq==8)
            await asyncio.sleep(.01)
            f=server.transport.freshness(s).value
            assert f.last_tof_ns[0:2]==(None,None) and f.last_tof_ns[2] is not None
            assert f.last_state_ns is None and f.last_imu_ns is None
        finally:await finish(server,(r,w,t,s))
    asyncio.run(run())


async def controlled(server, *, mixed=False):
    from rrv2.protocol.negotiation import NegotiatedPolicy
    from rrv2.protocol.features import CommandResult
    from rrv2.transport import ConnectionServer
    policies=[]
    class Policy(NegotiatedPolicy):
        def __init__(self,credentials):
            super().__init__(credentials,PolicyOptions('prefer_v2',15))
            self.entered=asyncio.Event();self.release=asyncio.Event()
            self.pause=False;self.failure=False;self.last_encoded=0;self.generated=0
        async def encode(self,frame):
            if self.pause and frame.kind==10:
                self.pause=False;self.entered.set();await self.release.wait()
                if self.failure:raise OSError('private failure details')
            result=super().encode(frame)
            if isinstance(result,Ok):self.last_encoded=frame.seq
            return result
        def received(self,context,frame):
            result=super().received(context,frame)
            if frame.kind==wire.LOG and result.mode=='active':
                self.generated+=1
                outgoing=V.frame(wire.LOG,self.last_encoded+1,b'policy reply')
                actions=(Action('send',outgoing),)
                if mixed:actions+=(Action('deliver',event=CommandResult(RequestMeta(V.identity,777),0)),)
                if mixed == 'later-send':actions+=(Action('send',V.frame(wire.LOG,self.last_encoded+2,b'later reply')),)
                return Disposition('active',actions,False)
            return result
    def factory(credentials):
        value=Policy(credentials);policies.append(value);return value
    server.transport=ConnectionServer(server.token,server.registry,server.transport.hooks,policy_factory=factory)
    r,w,t=await connect(server);s=await finish_upgrade(server,r,w,features=15)
    return (r,w,t,s),policies[0]


def authority_request():
    return AuthorityRequest(RequestMeta(V.identity,123),'acquire',55,0,1,300,bytes([1])*32)


@pytest.mark.parametrize('outcome',['success','failure','cancel'])
def test_paused_seal_policy_reply_and_queued_sender_share_reservation(tmp_path,outcome):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        peer,policy=await controlled(server);r,w,t,s=peer
        sends=[]
        try:
            policy.pause=True;policy.failure=outcome=='failure';w.gate=asyncio.Event()
            send=server.control.feature_sender(V.identity)
            a=asyncio.create_task(send(authority_request(),assigned=lambda m:Ok(None)));sends.append(a)
            await policy.entered.wait()
            r.feed_data(V.frame(wire.LOG,8,b'trigger').encode())
            await until(lambda:server.transport._slots[id(s)].readers>0)
            original_slot=server.transport._slots[id(s)]
            b=asyncio.create_task(send(authority_request(),assigned=lambda m:Ok(None)));sends.append(b)
            await asyncio.sleep(.01)
            assert not policy.generated and len(w.frames)==4 and not b.done()
            if outcome=='cancel':a.cancel()
            else:policy.release.set()
            if outcome=='success':
                await until(lambda:policy.generated==1)
                assert server.transport._slots[id(s)] is original_slot and len(w.frames)==5
                w.gate.set();assert await asyncio.gather(a,b)==[Ok(None),Ok(None)]
                assert [f.seq for f in w.frames[-3:]]==[5,6,7]
                assert [f.kind for f in w.frames[-3:]]==[10,wire.LOG,10]
            else:
                w.gate.set()
                results=await asyncio.gather(a,b,return_exceptions=True)
                assert isinstance(results[0],asyncio.CancelledError) if outcome=='cancel' else isinstance(results[0],Error)
                await until(lambda:w.closed)
                assert len(w.frames)==4 and not policy.generated
            assert server.transport._slots.get(id(s)) in (None,original_slot)
        finally:
            policy.release.set();w.gate.set()
            await asyncio.gather(*sends,return_exceptions=True)
            await finish(server,peer)
    asyncio.run(run())


def test_mixed_policy_send_delivery_may_await_another_task_reply(tmp_path):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        peer,policy=await controlled(server,mixed=True);r,w,t,s=peer
        delivered=asyncio.Event()
        async def receive(event):
            result=await asyncio.create_task(server.control.feature_sender(V.identity)(authority_request()))
            assert result==Ok(None);delivered.set();return Ok(None)
        server.control.receive_feature=receive
        try:
            r.feed_data(V.frame(wire.LOG,8,b'trigger').encode())
            await asyncio.wait_for(delivered.wait(),1)
            assert [f.seq for f in w.frames[-2:]]==[5,6]
            assert not w.closed
        finally:await finish(server,peer)
    asyncio.run(run())


def test_bounded_contenders_cancel_before_reservation_and_replacement(tmp_path):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        peer,policy=await controlled(server);r,w,t,s=peer
        jobs=[];assigned=[]
        try:
            w.gate=asyncio.Event();send=server.control.feature_sender(V.identity)
            jobs=[asyncio.create_task(send(authority_request(),assigned=lambda m:assigned.append(m) or Ok(None))) for _ in range(20)]
            await until(lambda:len(assigned)==1 and sum(j.done() for j in jobs)==13)
            assert server.transport._slots[id(s)].contenders==7
            assert all(j.result()==Error(Code.BUSY) for j in jobs if j.done())
            jobs[1].cancel()
            with pytest.raises(asyncio.CancelledError):await jobs[1]
            assert len(assigned)==1 and s.tx_seq==5
            replacement=Session(1,10,Writer(),Profile(),3,'replacement','fake',1,0)
            server.registry.register(replacement)
            w.gate.set();await asyncio.gather(*jobs,return_exceptions=True)
            assert len(assigned)==1 and w.closed and not replacement.writer.closed
            assert server.transport.freshness(s)==Error(Code.STALE)
        finally:
            w.gate.set();await asyncio.gather(*jobs,return_exceptions=True)
            await finish(server,peer)
    asyncio.run(run())


@pytest.mark.parametrize('fault,reason',[('eof',5),('write',8),('timeout',3),('replacement',5)])
def test_disconnect_diagnostics_keep_original_cause_and_generation(tmp_path,monkeypatch,fault,reason):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        peer=await legacy(server);r,w,t,s=peer
        epoch=server.transport.diagnostic_epoch(s)
        try:
            if fault=='eof':r.feed_eof()
            elif fault=='replacement':
                replacement=Session(1,10,Writer(),Profile(),0,'replacement','fake',1,0)
                server.registry.register(replacement)
                server.transport._disconnect_cause(s,3,'late old timeout')
                assert not replacement.writer.closed
                r.feed_eof()
            else:
                if fault=='write':
                    async def drain():raise OSError('sensitive low-level exception')
                    w.drain=drain
                else:
                    monkeypatch.setattr(transport,'WRITE_SECONDS',.05)
                    w.gate=asyncio.Event()
                with pytest.raises((OSError,TimeoutError)):
                    await server._send(s,wire.STOP)
                r.feed_eof()
            await t
            events=server.transport.diagnostics.host_replay(epoch,0,100).value[0]
            assert events[-1].reason==reason and events[-1].epoch==epoch
            assert all('sensitive' not in event for event in server.events)
        finally:await finish(server,peer)
    asyncio.run(run())


def test_silent_peer_default_ten_seconds_and_stalled_writer_default_five(tmp_path):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        silent=await legacy(server);slow=await legacy(server,2)
        start=time.monotonic();w=slow[1];w.gate=asyncio.Event()
        operation=asyncio.create_task(server._send(slow[3],wire.SENSORS,1))
        try:
            await asyncio.sleep(3.05)
            assert not silent[1].closed and not w.closed and not operation.done()
            with pytest.raises(TimeoutError):await operation
            assert 4.9<=time.monotonic()-start<6.5 and w.closed
            async with asyncio.timeout(7):
                while not silent[1].closed:await asyncio.sleep(.01)
            assert 9.8<=time.monotonic()-start<11.5
        finally:await finish(server,silent,slow)
    asyncio.run(run())


def test_policy_evaluation_timeout_is_distinct_from_ordinary_disconnect(tmp_path,monkeypatch):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        peer,policy=await controlled(server);r,w,t,s=peer
        epoch=server.transport.diagnostic_epoch(s)
        async def blocked(context,frame):await asyncio.Future()
        policy.received=blocked
        try:
            monkeypatch.setattr(transport,'WRITE_SECONDS',.04)
            r.feed_data(V.frame(wire.LOG,8,b'trigger').encode())
            await until(lambda:w.closed);r.feed_eof();await t
            assert server.transport.diagnostics.host_replay(epoch,0,100).value[0][-1].reason==3
            assert any('policy operation timeout' in e for e in server.events)
            assert not any('peer silence' in e for e in server.events)
        finally:await finish(server,peer)
    asyncio.run(run())


@pytest.mark.parametrize("maintenance",[True,False])
def test_negotiation_total_budget_prevents_late_drain_activation(tmp_path,monkeypatch,maintenance):
    async def run():
        clock=clocked(monkeypatch)
        if not maintenance:monkeypatch.setattr(transport,'HEARTBEAT_SECONDS',100)
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2'))
        r,w,t=await connect(server);s=server.sessions[wire.robot_key(1)]
        epoch=server.transport.diagnostic_epoch(s)
        try:
            # Four seconds of the existing total budget elapsed before STOP.
            clock.ns+=4_000_000_000;w.gate=asyncio.Event()
            r.feed_data(P.ack(2,1).encode());await until(lambda:len(w.frames)==2)
            clock.ns+=1_000_000_000
            if not maintenance:w.gate.set()  # deadline checked before next timer tick
            await until(lambda:w.closed)
            assert not s.ready and s._protocol_deferred
            assert server.transport.negotiated_identity(s) is None
            w.gate.set();r.feed_eof();await t
            assert not s.ready and server.transport.negotiated_identity(s) is None
            assert server.transport.diagnostics.host_replay(epoch,0,100).value[0][-1].reason==3
        finally:await finish(server,(r,w,t,s))
    asyncio.run(run())


def test_valid_receipt_precedes_three_second_policy_reply_drain(tmp_path,monkeypatch):
    async def run():
        clock=clocked(monkeypatch)
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        peer,policy=await controlled(server);r,w,t,s=peer
        try:
            before=server.transport.freshness(s).value
            clock.ns+=9_000_000_000
            received=clock.ns;w.gate=asyncio.Event()
            r.feed_data(V.frame(wire.LOG,8,b'trigger').encode())
            await until(lambda:len(w.frames)==5)
            assert server.transport.freshness(s).value.last_rx_ns==received
            clock.ns+=3_000_000_000
            await asyncio.sleep(.03)  # maintenance runs beyond old silence deadline
            assert not w.closed and s.connected
            assert server.transport.freshness(s).value.last_state_ns==before.last_state_ns
            w.gate.set()
            await until(lambda:not server.transport._slots.get(id(s)))
            assert server.transport.freshness(s).value.last_rx_ns==received
        finally:await finish(server,peer)
    asyncio.run(run())


@pytest.mark.parametrize('version',[1,2])
def test_malformed_receipt_does_not_refresh_link_proof(tmp_path,monkeypatch,version):
    async def run():
        clock=clocked(monkeypatch)
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        if version==1:peer=await legacy(server)
        else:peer,policy=await controlled(server)
        r,w,t,s=peer;link=server.transport._links[id(s)];original=link.last_rx_ns
        try:
            clock.ns+=9_000_000_000
            r.feed_data((P if version==1 else V).frame(wire.STATE,8,b'invalid').encode())
            await until(lambda:w.closed)
            assert link.last_rx_ns==original
        finally:await finish(server,peer)
    asyncio.run(run())


def test_mixed_batch_later_send_rejects_nested_senders_without_overtaking(tmp_path):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        peer,policy=await controlled(server,mixed='later-send');r,w,t,s=peer
        delivered=asyncio.Event();assigned=[]
        async def receive(event):
            send=server.control.feature_sender(V.identity)
            assert [f.seq for f in w.frames[-1:]]==[5]
            results=await asyncio.gather(*(send(authority_request(),assigned=lambda m:assigned.append(m) or Ok(None)) for _ in range(20)))
            assert results==[Error(Code.BUSY)]*20 and not assigned
            # Same-task recursion is rejected before reservation as well.
            assert await send(authority_request())==Error(Code.BUSY)
            delivered.set();return Ok(None)
        server.control.receive_feature=receive
        try:
            r.feed_data(V.frame(wire.LOG,8,b'trigger').encode())
            await asyncio.wait_for(delivered.wait(),1)
            await until(lambda:len(w.frames)==6)
            assert [f.seq for f in w.frames[-2:]]==[5,6] and not w.closed
            assert await server.control.feature_sender(V.identity)(authority_request())==Ok(None)
            assert w.frames[-1].seq==7
        finally:await finish(server,peer)
    asyncio.run(run())


def test_delayed_policy_receipt_cannot_refresh_replacement_or_retired_link(tmp_path,monkeypatch):
    async def run():
        clock=clocked(monkeypatch)
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        peer,policy=await controlled(server);r,w,t,s=peer
        link=server.transport._links[id(s)];original=link.last_rx_ns
        entered,release=asyncio.Event(),asyncio.Event()
        received=policy.received
        async def delayed(context,frame):
            result=received(context,frame)
            entered.set();await release.wait();return result
        policy.received=delayed
        try:
            clock.ns+=9_000_000_000
            r.feed_data(V.frame(wire.LOG,8,b'trigger').encode())
            await entered.wait()
            replacement=Session(1,10,Writer(),Profile(),3,'replacement','fake',1,0)
            server.registry.register(replacement)
            release.set();await until(lambda:w.closed)
            assert link.last_rx_ns==original and not replacement.writer.closed
            assert server.transport.freshness(s)==Error(Code.STALE)
        finally:
            release.set();await finish(server,peer)
    asyncio.run(run())
