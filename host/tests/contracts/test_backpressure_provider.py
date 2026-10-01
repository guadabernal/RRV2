"""Actual runtime/transport composition with a paused bounded consumer collaborator.

No unmerged queue, scheduler, thread, blocking-work isolation or throughput claim.
"""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
import gc
import json
import sys
import time
import weakref

import pytest
import fleet_protocol as wire
from rrv2.api.client import ServiceEvent
from rrv2.config import Profile
from rrv2.mapping.live_map import LiveMap, MapConfig
from rrv2.protocol.negotiation import PolicyOptions
from rrv2.protocol.types import Code, Error, Ok, Submit
from rrv2.runtime import launcher
from rrv2.runtime.server import FleetServer, DEMO_TOKEN
from rrv2.runtime.services import Services, consumer_bytes, service_value, CONSUMER_OVERHEAD
from rrv2.runtime.session import Session
from rrv2.simulation.robot import SimRobot
from test_negotiated_runtime import connect, finish_upgrade, Writer, P, until


class Paused:
    """Explicit item/byte accounting includes queued and delivering work."""
    def __init__(self, items=8, bytes_=8*(65536+2048)):
        self.items, self.limit, self.bytes, self.entries = items, bytes_, 0, []

    def __call__(self, session, *, topic, received_ns, value, deliver):
        size = consumer_bytes(value)
        if len(self.entries) >= self.items or self.bytes+size > self.limit:
            return Submit(False,0,1,Code.FULL)
        self.entries.append((topic,received_ns,value,deliver,size))
        self.bytes += size
        return Submit(True,0,0,None)

    def pop(self):
        entry = self.entries[0]
        try:
            return entry[3](entry[2])
        finally:
            self.bytes -= entry[4]
            self.entries.pop(0)


async def legacy(server):
    reader,writer,task = await connect(server,upgrade=False)
    s = server.sessions[wire.robot_key(1)]
    reader.feed_data(P.ack(2,1).encode())
    await until(lambda:s.ready)
    return s,reader,writer,task


@pytest.mark.parametrize('capacity', [1,4,8,16])
def test_actual_constructor_capacity(tmp_path,capacity):
    server = FleetServer(DEMO_TOKEN,capture_dir=tmp_path,max_robots=capacity)
    try:
        assert server.registry.max_robots == capacity
    finally: server.recorder.close()


@pytest.mark.parametrize('capacity', [True,False,0,17,4.0,'4',None])
def test_capacity_exact_integer(tmp_path,capacity):
    with pytest.raises(ValueError): FleetServer(DEMO_TOKEN,capture_dir=tmp_path,max_robots=capacity)


@pytest.mark.parametrize('capacity', [4,8,16])
def test_cli_capacity_and_demo_selection(monkeypatch,capacity):
    seen=[]
    async def run(args): seen.append(args); return 0
    monkeypatch.setattr(launcher,'run',run)
    monkeypatch.setattr(sys,'argv',['fleet','--demo','--headless','--max-robots',str(capacity),'--robots',str(capacity)])
    assert launcher.main() == 0
    assert (seen[0].max_robots,seen[0].robots) == (capacity,capacity)


def test_cli_defaults(monkeypatch):
    seen=[]
    async def run(args): seen.append(args); return 0
    monkeypatch.setattr(launcher,'run',run)
    monkeypatch.setattr(sys,'argv',['fleet','--demo','--headless'])
    assert launcher.main() == 0 and (seen[0].max_robots,seen[0].robots)==(4,2)


@pytest.mark.parametrize('args',[['--max-robots','0'],['--max-robots','17'],['--max-robots','4.0'],
                                  ['--robots','17'],['--max-robots','4','--robots','8']])
def test_cli_rejects_bad_capacity(monkeypatch,args):
    monkeypatch.setattr(sys,'argv',['fleet','--demo','--headless',*args])
    with pytest.raises(SystemExit) as exc: launcher.main()
    assert exc.value.code == 2


def test_actual_command_opcode_before_reservation_and_omitted_compatibility(tmp_path):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        s,r,w,t=await legacy(server)
        old_slot,old_begin=server.transport.command_slot,server.transport.begin_command
        trace=[]; records=[]
        original_record=server.recorder.write
        def record(*args,**kwargs): records.append((args,kwargs)); original_record(*args,**kwargs)
        server.recorder.write=record
        @asynccontextmanager
        async def slot(candidate,*,command_op=None):
            trace.append(('slot',command_op,candidate.tx_seq,len(candidate.pending),len(records)))
            if command_op == wire.DRIVE: raise ConnectionError('synthetic admission full')
            async with old_slot(candidate,command_op=command_op): yield
        def begin(candidate,*,command_op=None):
            trace.append(('begin',command_op,candidate.tx_seq,len(candidate.pending),len(records)))
            return old_begin(candidate,command_op=command_op)
        server.transport.command_slot,server.transport.begin_command=slot,begin
        try:
            before=(s.tx_seq,dict(s.pending),len(w.frames),s.last_command)
            with pytest.raises(ConnectionError): await server._send(s,wire.DRIVE)
            assert (s.tx_seq,dict(s.pending),len(w.frames),s.last_command)==before and not records
            await server._send(s,wire.STOP)
            assert [row[:2] for row in trace]==[('slot',wire.DRIVE),('slot',wire.STOP),('begin',wire.STOP),('slot',None)]
            assert trace[2][2:]==(before[0],len(before[1]),0)
            assert w.frames[-1].payload[0]==wire.STOP
            # Both exact new and omitted calls retain the actual inert provider semantics.
            async with old_slot(s):
                seq=s.tx_seq; old_begin(s); assert s.tx_seq==seq+1
            async with old_slot(s,command_op=wire.STOP):
                seq=s.tx_seq; old_begin(s,command_op=wire.STOP); assert s.tx_seq==seq+1
        finally:
            server.transport.command_slot,server.transport.begin_command=old_slot,old_begin
            r.feed_eof();await t;await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('upgrade',[False,True])
def test_actual_generation_and_original_detached_service_delivery(tmp_path,upgrade):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,
                           protocol_options=PolicyOptions('prefer_v2') if upgrade else None)
        if upgrade:
            r,w,t=await connect(server);s=await finish_upgrade(server,r,w)
        else:s,r,w,t=await legacy(server)
        queue=Paused();server.transport.submit_consumer=queue
        one=[];two=[]
        server._services.subscribe('one',('tof',),one.append)
        server._services.subscribe('two',('tof',),two.append)
        data={'dist':[[500]],'sensor':0}
        try:
            assert type(server.transport.connection_generation(s)) is Ok
            server._publish_optional(s,'tof',data,received_ns=123)
            data['dist'][0][0]=900
            assert not one and not two and len(queue.entries)==2
            assert [e[0] for e in queue.entries]==['service:1:tof','service:2:tof']
            assert queue.bytes==sum(2048+len(e[2][1]) for e in queue.entries)
            callbacks=[e[3] for e in queue.entries]
            assert all(not hasattr(cb,'__dict__') for cb in callbacks)
            assert all(type(cb.session) is weakref.ReferenceType and type(cb.owner) is weakref.ReferenceType for cb in callbacks)
            assert all(not isinstance(getattr(cb,n), (Session,dict,list,bytes)) or n=='digest'
                       for cb in callbacks for n in cb.__slots__)
            assert queue.pop()==Ok(None) and queue.pop()==Ok(None) and queue.bytes==0
            assert one==two and one[0].received_ns==123 and one[0].data['dist'][0][0]==500
            assert callbacks[0](service_value(one[0],1))==Error(Code.STALE)
            assert not w.closed
        finally:r.feed_eof();await t;await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('fence',['cancel','close','disconnect','writer','replacement','mapping','config','reset'])
def test_actual_delivery_context_fences(tmp_path,fence):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);s,r,w,t=await legacy(server)
        queue=Paused();server.transport.submit_consumer=queue;seen=[]
        cancel=server._services.subscribe('test',('state',),seen.append)
        try:
            server._publish_optional(s,'state',{'left_count':0},received_ns=1)
            assert len(queue.entries)==1
            if fence=='cancel':cancel()
            elif fence=='close':await server._services.close()
            elif fence=='disconnect':s.connected=False
            elif fence=='writer':w.close()
            elif fence=='replacement':
                replacement=Session(1,s.session_id,Writer(),Profile(),3,'new','fake',0,0)
                server.registry.register(replacement)
            elif fence=='mapping':
                # Services are independent of a map-owner replacement; this remains valid.
                from rrv2.mapping.state import MappingState
                s.mapping=MappingState()
            elif fence=='config':
                from test_geometry import snapshot
                s._config_snapshot=snapshot()
            else:server._control_handle(s).reset()
            result=queue.pop()
            if fence=='mapping':assert result==Ok(None) and len(seen)==1
            else:assert type(result) is Error and not seen
        finally:r.feed_eof();await t;await server.close()
    asyncio.run(run())


def test_paused_actual_mapping_keeps_latest_raw_state_ack_and_other_connection(tmp_path):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);s,r,w,t=await legacy(server)
        queue=Paused();server.transport.submit_consumer=queue
        from peers import Peer
        peer=Peer(robot_id=2,session_id=20)
        r2,w2=asyncio.StreamReader(),Writer()
        t2=asyncio.create_task(server._accept(r2,w2))
        r2.feed_data(peer.hello(DEMO_TOKEN.encode()).encode())
        await until(lambda:len(w2.frames)==1)
        other=server.sessions[wire.robot_key(2)]
        r2.feed_data(peer.ack(2,1).encode())
        await until(lambda:other.ready)
        s.capabilities |= wire.TOF_SENSOR
        s.mapping.map=LiveMap(MapConfig(match=False))
        s.map.add_pose(50,0,0,0);s.map.add_pose(150,.1,0,0)
        s.odom.previous=(0,0,0)
        sim=SimRobot(1,Profile(),DEMO_TOKEN);sim.uptime=lambda:100
        packet=wire.Packet(wire.TOF,1,s.session_id,3,100,bytes([0])+sim._tof())
        seen=[];server._services.subscribe('test',('tof',),seen.append)
        try:
            data=await server._receive_tof(s,packet,1)
            server._record_received(s,packet,data)
            assert s.tofs[0]==data and s.last_tof_at==1 and s.map.frames==0 and not seen
            assert [e[0] for e in queue.entries]==['mapping:tof','service:1:tof']
            assert queue.entries[0][1]==queue.entries[1][1]==10**9
            state=wire.Packet(wire.STATE,2,20,2,100,wire.STATE_DATA.pack(0,0,0,0,-30,0,10000,0))
            r2.feed_data(peer.frame(wire.STATE,3,state.payload).encode())
            await until(lambda:bool(other.state))
            assert other.state['encoder_left']==0 and other.last_state_at>0
            await server._send(s,wire.STOP)
            seq=s.tx_seq
            await server._receive_ack(s,wire.Packet(wire.ACK,1,s.session_id,4,100,wire.ACK_DATA.pack(seq,0)),2)
            assert seq not in s.pending and not w.closed and not other.writer.closed
            assert queue.pop()==Ok(None) and s.map.frames==1
            assert queue.pop()==Ok(None) and seen[0].received_ns==10**9
        finally:
            r.feed_eof();r2.feed_eof();await asyncio.gather(t,t2);await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('mode',['full','bad_result','exception','inline','async','tamper'])
def test_optional_rejection_never_closes_peer_or_runs_hidden_callback(tmp_path,mode):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);s,r,w,t=await legacy(server)
        seen=[];server._services.subscribe('test',('state',),seen.append);saved=[]
        def submit(candidate,**kw):
            saved.append(kw)
            if mode=='full':return Submit(False,0,1,Code.FULL)
            if mode=='bad_result':return True
            if mode=='exception':raise RuntimeError('synthetic')
            if mode=='inline':assert kw['deliver'](kw['value'])==Error(Code.BUSY);return Submit(False,0,1,Code.BUSY)
            if mode=='async':
                async def later():return Submit(True,0,0,None)
                return later()
            return Submit(True,0,0,None)
        server.transport.submit_consumer=submit
        try:
            server._publish_optional(s,'state',{'left_count':0},received_ns=1)
            assert not seen and not w.closed and len(saved)==1
            entry=saved[0]
            if mode=='tamper':
                assert entry['deliver'](('service',entry['value'][1]+b' '))==Error(Code.INVALID)
                assert entry['deliver'](entry['value'])==Ok(None) and len(seen)==1
            else:
                assert entry['deliver'](entry['value'])==Error(Code.BUSY)
                assert server.consumer_dropped==server._services.delivery_dropped==1
            assert len(server._services._listeners['test'])==1
        finally:r.feed_eof();await t;await server.close()
    asyncio.run(run())


def test_absent_optional_port_remains_inline_and_critical_events_never_queued(tmp_path):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);s,r,w,t=await legacy(server)
        server.transport.submit_consumer = None
        seen=[];server._services.subscribe('test',('state','reset'),seen.append)
        try:
            server._publish_optional(s,'state',{'left_count':0})
            assert len(seen)==1
            queue=Paused();server.transport.submit_consumer=queue
            server._publish_optional(s,'reset',{'session_id':s.session_id})
            assert len(seen)==2 and not queue.entries
        finally:r.feed_eof();await t;await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('value',[('bad',b'{}'),['service',b'{}'],('service',bytearray(b'{}')),
                                   ('service',b''),('service',b'x'*65537),('service',b'{}',0)])
def test_closed_envelope_rejects_arbitrary_values(value):
    with pytest.raises(ValueError):consumer_bytes(value)


def test_max_envelope_and_service_cancelled_pending_subscription():
    assert consumer_bytes(('mapping',b'x'*65536))==65536+2048
    errors=[];services=Services(errors.append);seen=[];pending=[]
    cancel=services.subscribe('owner',('state',),seen.append)
    def submit(value,ident):pending.append((value,ident));return Submit(True,0,0,None)
    services.publish('state',None,lambda:{'x':1},received_ns=7,submit=submit)
    cancel()
    services.subscribe('owner',('state',),seen.append)
    assert services.deliver_consumer(*pending[0])==Error(Code.STALE) and not seen
    assert services._subscription_id==2
    for _ in range(7):services.subscribe('owner',('state',),seen.append)
    with pytest.raises(ValueError):services.subscribe('owner',('state',),seen.append)


def test_health_control_precedes_optional_notification(tmp_path):
    from rrv2.protocol.features import Event
    from test_negotiated_runtime import V
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2'))
        r,w,t=await connect(server);s=await finish_upgrade(server,r,w)
        queue=Paused();trace=[]
        def submit(candidate,**kwargs):trace.append('admit');return queue(candidate,**kwargs)
        server.transport.submit_consumer=submit
        server._services.subscribe('test',('health',),lambda event:trace.append(('callback',event.received_ns)))
        async def control(event):trace.append('control');return Error(Code.NOT_READY)
        server.control.receive_feature=control
        event=Event(V.identity,1,100,123,None,5,9,0,None,0,())
        try:
            assert await server._receive_feature(s,event)==Error(Code.NOT_READY)
            assert trace==['control','admit'] and not s.ready
            assert queue.pop()==Ok(None) and trace[-1]==('callback',123)
        finally:r.feed_eof();await t;await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('budget', ['items','bytes'])
def test_bounded_rejection_preserves_other_subscriber_and_inflight_charge(tmp_path,budget):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);s,r,w,t=await legacy(server)
        queue=Paused(items=1 if budget=='items' else 8,bytes_=100000 if budget=='items' else 4096)
        server.transport.submit_consumer=queue;seen=[];charged=[]
        server._services.subscribe('one',('state',),lambda event:(charged.append(queue.bytes),seen.append(event)))
        server._services.subscribe('two',('state',),lambda event:seen.append(event))
        try:
            server._publish_optional(s,'state',{'encoder_left':0},received_ns=1)
            assert len(queue.entries)==1 and server.consumer_dropped==1
            assert server._services.delivery_dropped==1 and not w.closed
            expected=queue.bytes
            assert queue.pop()==Ok(None) and charged==[expected] and queue.bytes==0
            assert len(seen)==1
        finally:r.feed_eof();await t;await server.close()
    asyncio.run(run())


def test_retained_guard_has_no_strong_session_owner_or_payload(tmp_path):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);s,r,w,t=await legacy(server)
        queue=Paused();server.transport.submit_consumer=queue
        server._services.subscribe('one',('state',),lambda event:None)
        server._publish_optional(s,'state',{'encoder_left':0},received_ns=1)
        guard=queue.entries[0][3];ref=weakref.ref(s)
        r.feed_eof();await t;await server.close()
        server.sessions.clear();del s;gc.collect()
        assert ref() is None and guard.current() is False
        assert queue.pop()==Error(Code.STALE)
    asyncio.run(run())


def test_generation_result_type_and_value_are_strict_on_admission_and_delivery(tmp_path):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);s,r,w,t=await legacy(server)
        queue=Paused();server.transport.submit_consumer=queue
        server._services.subscribe('one',('state',),lambda event:pytest.fail('stale generation delivered'))
        query=server.transport.connection_generation
        try:
            original=query(s)
            server._publish_optional(s,'state',{'encoder_left':0},received_ns=1)
            assert len(queue.entries)==1 and original==Ok(1)
            server.transport.connection_generation=lambda candidate:Ok(True)
            assert queue.pop()==Error(Code.STALE)
            for evidence in (1,Ok(True),Ok(0),Ok(2**64),Error(Code.STALE),None):
                server.transport.connection_generation=lambda candidate,evidence=evidence:evidence
                server._publish_optional(s,'state',{'encoder_left':0},received_ns=1)
                assert not queue.entries
        finally:
            server.transport.connection_generation=query
            r.feed_eof();await t;await server.close()
    asyncio.run(run())
