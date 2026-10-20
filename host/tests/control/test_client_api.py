"""Authenticated loopback clients using actual runtime/control/protocol owners.

Synthetic robot packets only; no hardware or physical-readiness claim.
"""
import asyncio
from dataclasses import replace
import hashlib
import json
import subprocess
from pathlib import Path
import struct
import sys
import time
from types import SimpleNamespace

import pytest

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'host/tests/contracts'))
sys.path.insert(0,str(ROOT/'host/tests/control'))
sys.path.insert(0,str(ROOT/'host/tests/network'))
from test_negotiated_runtime import FleetServer,DEMO_TOKEN,PolicyOptions,connect as robot_connect,finish_upgrade,P,V,until
from test_config_activation import candidate_for
from rrv2.api import service
from rrv2.api.remote import connect,Endpoint
from rrv2.api.framing import encode,read,MAX_REQUEST
from rrv2.api.client import RuntimePorts,ServiceEvent
from rrv2.control.client_commands import Binding,ClientOperation,validated_candidate
from rrv2.config import runtime as config_runtime
from rrv2.protocol import feature_wire,config_transaction
from rrv2.protocol.features import SampleStamp,ConfigResult,RequestMeta,Event,Metric,CommandResult
from rrv2.protocol.types import Ok,Error,Code,Revision,Velocity
from rrv2.protocol.types import Identity,Stamp
from rrv2.protocol.features import Sample
from rrv2.api.observations import from_sample
from rrv2.runtime.services import Services
from rrv2.simulation.robot import SimRobot
import fleet_protocol as wire

TOKEN='client-test-credential-not-operational'


def test_public_v2_sensor_observations_keep_identity_and_tof_streams(tmp_path,configured_env):
    async def run():
        rig=await Rig(tmp_path).start()
        try:
            rig.tasks[1].cancel()
            await asyncio.gather(rig.tasks[1],return_exceptions=True)
            client=await rig.client()
            subscription=await client.subscribe(1,['state','imu','tof'])
            assert isinstance(subscription,Ok)
            acquisition=2**53+1
            rig.feed(2,feature_wire.encode_measurement(2,bytes(20),
                     SampleStamp(acquisition,2**53+6,rig.revision)))
            imu=wire.IMU_DATA.pack(7,0.,0.,0.,1.,1.,2.,3.,4.,5.,6.,3)
            rig.feed(7,feature_wire.encode_measurement(7,imu,SampleStamp(acquisition,2**53+7,rig.revision)))
            simulator=SimRobot(1,rig.session.profile,DEMO_TOKEN)
            expected_tof={}
            for sensor in range(3):
                payload=bytes([sensor])+simulator._tof(sensor)
                expected_tof[sensor]=wire.unpack_tof(payload)
                rig.feed(3,feature_wire.encode_measurement(3,payload,
                         SampleStamp(acquisition,2**53+sensor+8,rig.revision)))
            observed={}
            for _ in range(5):
                result=await asyncio.wait_for(client.next_event(),2)
                assert isinstance(result,Ok)
                data=result.value['snapshot']['data']
                observed[data['stream']]=data
                assert data['schema']=='rrv2.observation.v1'
                assert data['provenance']['source']=='v2'
                assert data['provenance']['robot_id']=='1'
                assert data['provenance']['boot_id']==str(V.boot_id)
                assert data['provenance']['received_ns'].isdigit()
                assert result.value['snapshot']['received_ns']==data['provenance']['received_ns']
            assert set(observed)=={'state','imu','tof:0','tof:1','tof:2'}
            assert observed['state']['provenance']['acquisition_id']==str(2**53+1)
            assert observed['state']['measurement']==wire.unpack_state(bytes(20))
            assert observed['imu']['provenance']['acquired_us']==str(2**53+7)
            assert observed['imu']['measurement']==wire.unpack_imu(imu)
            for sensor in range(3):
                assert observed[f'tof:{sensor}']['sensor_id']==sensor
                assert observed[f'tof:{sensor}']['measurement']==expected_tof[sensor]
        finally:
            await rig.close()
    asyncio.run(run())


def test_public_legacy_observation_keeps_exact_receipt_and_unknown_acquisition(tmp_path,configured_env):
    async def once(path):
        server=FleetServer(DEMO_TOKEN,capture_dir=path,protocol_options=PolicyOptions('legacy'))
        await server.start('127.0.0.1',0)
        api=next(s for s in server._services._started if isinstance(s,service.RuntimeService))
        reader,writer,task=await robot_connect(server,upgrade=False)
        client=None
        try:
            reader.feed_data(P.ack(2,1).encode())
            await until(lambda:server.sessions[wire.robot_key(1)].ready)
            client=(await connect(api.endpoint,TOKEN)).value
            assert isinstance(await client.subscribe(1,['state']),Ok)
            receipts=[]
            original=server.transport.dispatch
            async def observed(session,packet,*,received_ns=None):
                if packet.kind==wire.STATE:
                    receipts.append(received_ns)
                return await original(session,packet,received_ns=received_ns)
            server.transport.dispatch=observed
            reader.feed_data(P.frame(wire.STATE,3,wire.STATE_DATA.pack(1,2,0,0,-30,3,12000,4)).encode())
            event=(await asyncio.wait_for(client.next_event(),2)).value
            data=event['snapshot']['data']
            assert data['provenance']['source']=='legacy'
            assert data['provenance']['legacy_wire_seq']==3
            assert data['provenance']['received_ns']==str(receipts[0])
            assert event['snapshot']['received_ns']==str(receipts[0])
            assert data['provenance']['boot_id'] is None
            assert data['provenance']['acquisition_id'] is None
            assert data['provenance']['acquired_us'] is None
            assert data['provenance']['config_epoch'] is None
            assert data['measurement']['encoder_left']==1
            return data
        finally:
            if client is not None:
                await client.close()
            reader.feed_eof();await task;await server.close()
    async def run():
        first=await once(tmp_path/'first')
        second=await once(tmp_path/'second')
        assert first['generation']==second['generation']
        assert first['provenance']['session_id']==second['provenance']['session_id']
        assert first['host_scope']!=second['host_scope']
    asyncio.run(run())


def test_upstream_loss_is_counted_once_and_returned_without_following_sample(tmp_path,configured_env):
    class Handle:
        def cancel(self):pass
    async def run():
        rig=await Rig(tmp_path).start()
        try:
            rig.tasks[1].cancel()
            await asyncio.gather(rig.tasks[1],return_exceptions=True)
            client=await rig.client()
            subscription=(await client.subscribe(1,['state','imu'])).value
            await until(lambda:not rig.server.transport.consumers._contexts)
            scheduled=[]
            queue=rig.server.transport.consumers
            queue.max_items=1
            queue._schedule=lambda callback,*args: scheduled.append((callback,args)) or Handle()
            for acquisition in (100,101):
                rig.feed(2,feature_wire.encode_measurement(2,bytes(20),
                         SampleStamp(acquisition,10_000_000+acquisition*1000,rig.revision)))
            imu=wire.IMU_DATA.pack(1,0.,0.,0.,1.,0.,0.,0.,0.,0.,0.,3)
            rig.feed(7,feature_wire.encode_measurement(7,imu,
                     SampleStamp(100,100000,rig.revision)))
            await until(lambda:len(rig.server._services._sensor_loss)>=2)
            queue.retire(rig.session)
            result=await client.unsubscribe(subscription)
            assert isinstance(result,Ok)
            upstream=result.value['loss']['upstream']
            assert upstream[next(k for k in upstream if k.endswith(':state'))]['replaced']=='1'
            assert upstream[next(k for k in upstream if k.endswith(':state'))]['retired']=='1'
            assert upstream[next(k for k in upstream if k.endswith(':imu'))]['rejected']=='1'
            assert not client.events
        finally:
            await rig.close()
    asyncio.run(run())


class Rig:
    def __init__(self,path):
        self.peer=V
        self.candidate=candidate_for(1)
        self.server=FleetServer(DEMO_TOKEN,capture_dir=path,protocol_options=PolicyOptions('prefer_v2',271))
        self.seq=7;self.acquisition=0;self.event=0;self.epoch=0;self.owner=0
        self.revision=Revision(0,0,bytes(32));self.active=Revision(1,1,self.candidate.revision.active_hash)
        self.commit_code=0;self.hold_result=False;self.hold_state=False;self.commands=[];self.clients=[]
        self.closed=False;self.links=[];self.tasks=[];self.transactions=[];self.hold_authority=False

    async def start(self):
        await self.server.start('127.0.0.1',0)
        self.api=next(s for s in self.server._services._started if isinstance(s,service.RuntimeService))
        self.r,self.w,self.connection=await robot_connect(self.server)
        self.links.append((self.r,self.w,self.connection))
        self.session=await finish_upgrade(self.server,self.r,self.w,features=271)
        self.index=len(self.w.frames)
        self.tasks=[asyncio.create_task(self.pump()),asyncio.create_task(self.states())]
        await until(lambda:self.server.control.configurations.raw_state(self.peer.identity) is not None)
        return self

    def feed(self,kind,payload):
        self.seq+=1;self.r.feed_data(self.peer.frame(kind,self.seq,payload).encode())

    def state(self):
        self.acquisition+=1
        self.feed(2,feature_wire.encode_measurement(2,bytes(20),SampleStamp(self.acquisition,self.device_us(),self.revision)))

    def device_us(self):return 100000+self.acquisition*20000

    def ack(self,seq,status=0):
        kind,payload=feature_wire.encode_event(CommandResult(RequestMeta(self.peer.identity,seq),status));self.feed(kind,payload)

    def health(self,seq,reason,owner,epoch,lease=300):
        self.event+=1;t=self.device_us()
        event=Event(self.peer.identity,self.event,t,None,None,5,reason,0,None,0,
                    tuple(Metric(i,v) for i,v in ((11,owner),(12,epoch),(13,t+lease*1000 if owner else 0),(14,seq),(15,self.revision.config_epoch),(16,0))))
        kind,payload=feature_wire.encode_event(event);self.feed(kind,payload)

    async def pump(self):
        while not self.closed:
            while self.index<len(self.w.frames):
                frame=self.w.frames[self.index];self.index+=1
                if frame.version!=2:continue
                if frame.kind==9:
                    request=config_transaction.decode_request(frame,self.peer.identity,lambda _:True)
                    self.transactions.append(request)
                    if request.action=='commit' and not self.hold_result:
                        revision=self.active if not self.commit_code else Revision(0,0,bytes(32))
                        result=ConfigResult(RequestMeta(self.peer.identity,frame.seq),request.transaction_id,self.commit_code,revision,request.hash)
                        self.feed(9,config_transaction.encode_result(result))
                        if not self.commit_code and not self.hold_state:self.revision=revision;self.state()
                elif frame.kind in (5,10):
                    request=feature_wire.decode_request(frame,self.peer.identity,lambda _:True);self.commands.append(request)
                    self.ack(frame.seq)
                    if frame.kind==10:
                        if request.action=='acquire':self.epoch+=1;self.owner=request.owner_id
                        if not self.hold_authority:self.health(frame.seq,9,self.owner,self.epoch,request.lease_ms)
                    elif request.opcode=='stop':
                        self.owner=0;self.health(frame.seq,2,0,0);self.state()
            await asyncio.sleep(.001)

    async def states(self):
        while not self.closed:
            self.state();await asyncio.sleep(.02)

    async def client(self):
        result=await connect(self.api.endpoint,TOKEN);assert isinstance(result,Ok)
        self.clients.append(result.value);return result.value

    async def configure(self,client,transaction=1):
        result=await client.configure(1,self.candidate.canonical,self.candidate.revision.active_hash,transaction=transaction)
        assert isinstance(result,Ok),result
        for _ in range(100):
            status=await client.configuration_result(transaction)
            if isinstance(status,Ok) and status.value:return status
            await asyncio.sleep(.005)
        pytest.fail(f'configuration did not activate: {status}')

    async def close(self):
        await asyncio.gather(*(c.close() for c in self.clients))
        await until(lambda:not self.api.clients)
        self.closed=True
        for t in self.tasks:t.cancel()
        await asyncio.gather(*self.tasks,return_exceptions=True)
        for r,w,t in self.links:r.feed_eof()
        await asyncio.gather(*(t for r,w,t in self.links),return_exceptions=True)
        await self.server.close()


@pytest.fixture
def configured_env(monkeypatch):
    monkeypatch.setenv('RRV2_CLIENT_API','1');monkeypatch.setenv('RRV2_CLIENT_TOKEN',TOKEN);monkeypatch.setenv('RRV2_CLIENT_PORT','0')
    monkeypatch.setattr(config_runtime,'snapshot_for',lambda _:candidate_for(1))


def test_actual_loopback_configuration_manual_clients_and_persistence(tmp_path,configured_env):
    async def run():
        rig=await Rig(tmp_path).start()
        try:
            a,b=await rig.client(),await rig.client()
            assert await connect(rig.api.endpoint,'wrong')==Error(Code.UNAUTHORIZED)
            robots=await a.list_robots();assert isinstance(robots,Ok) and len(robots.value)==1
            assert robots.value[0]['identity']['boot_id']==V.boot_id
            revision=await rig.configure(a)
            assert revision.value['active_hash']==rig.candidate.revision.active_hash.hex()
            assert (await a.list_robots()).value[0]['revision']==revision.value
            grant=await a.acquire(1);assert isinstance(grant,Ok),grant
            assert await b.acquire(1)==Error(Code.BUSY)
            assert await b.drive(1,grant.value,Velocity(.03,0))==Error(Code.UNAUTHORIZED)
            await asyncio.sleep(.025)
            assert await a.drive(1,grant.value,Velocity(.03,0))==Ok(None)
            request=next(x for x in reversed(rig.commands) if getattr(x,'opcode',None)=='drive_speed')
            wheel=rig.candidate.resolved['calibration']['drive']['left']
            assert request.left==round(.03*wheel['counts_per_rev']/(3.141592653589793*wheel['diameter_m']))
            assert await a.demand(1,1000)==Ok(None)
            assert await b.demand(1,1000)==Ok(None)
            assert len(rig.server.control.demands.peers[rig.session.key].entries)==2
            await a.close();await until(lambda:len(rig.api.clients)==1)
            assert len(rig.server.control.demands.peers[rig.session.key].entries)==1
            assert rig.server.control.authority.snapshot(V.identity)==Ok(('idle',None))
            assert not rig.w.closed and len(rig.server.sessions)==1 and rig.api.listener.is_serving()
            assert await b.reset(1)==Error(Code.UNSUPPORTED)
            c=await rig.client();assert len((await c.list_robots()).value)==1
        finally:await rig.close()
    asyncio.run(run())


@pytest.mark.parametrize('mode',['heartbeat','takeover','invalid','diagnostics','subscriptions'])
def test_actual_client_lifecycle_reads_and_bounds(tmp_path,configured_env,mode):
    async def run():
        rig=await Rig(tmp_path).start()
        try:
            a,b=await rig.client(),await rig.client();await rig.configure(a)
            if mode=='heartbeat':
                assert isinstance(await a.acquire(1),Ok)
                a.heartbeat_task.cancel();await asyncio.gather(a.heartbeat_task,return_exceptions=True)
                await until(lambda:a.closed)
                await until(lambda:len(rig.api.clients)==1)
                assert rig.server.control.authority.snapshot(V.identity)==Ok(('idle',None))
                assert not rig.w.closed
            elif mode=='takeover':
                old=await a.acquire(1);new=await b.acquire(1,takeover=True)
                assert isinstance(new,Ok) and new.value.epoch>old.value.epoch
                await a.close();await until(lambda:len(rig.api.clients)==1)
                assert rig.server.control.authority.snapshot(V.identity).value[1]==new.value.grant
            elif mode=='invalid':
                assert await a.request('drive',robot_id=1,epoch=1,left=100)==Error(Code.UNAUTHORIZED)
                assert await a.configure(1,b'{}',bytes(32))==Error(Code.INVALID)
                assert await a.configure(1,rig.candidate.canonical,b'1'*32)==Error(Code.INVALID)
                assert await a.request('acquire',robot_id=True,lease_ms=300,takeover=False)==Error(Code.INVALID)
                assert await a.request('subscribe',robot_id=1,topics=['camera'])==Error(Code.INVALID)
                assert isinstance(await a.subscribe(1,['state']),Ok)
                assert await a.request('waypoint',robot_id=1)==Error(Code.UNSUPPORTED)
            elif mode=='diagnostics':
                epochs=await a.diagnostic_epochs();assert isinstance(epochs,Ok) and epochs.value
                epoch=epochs.value[-1]['generation']
                assert isinstance(await a.diagnostic_snapshot(epoch),Ok)
                replay=await a.diagnostic_replay(epoch);assert isinstance(replay,Ok)
                for event in replay.value[0]:assert event['epoch']==epochs.value[-1]
                assert await a.diagnostic_replay(epoch,0,129)==Error(Code.INVALID)
                assert isinstance(await a.diagnostic_usage(),Ok)
            else:
                for _ in range(8):assert isinstance(await a.subscribe(1,['health']),Ok)
                assert await a.subscribe(1,['health'])==Error(Code.FULL)
                assert isinstance(await b.subscribe(1,['health']),Ok)
                assert isinstance(await a.acquire(1),Ok)
                event=await asyncio.wait_for(b.next_event(),1)
                assert isinstance(event,Ok) and event.value['snapshot']['robot_key']==rig.session.key
                assert len(a.events)<=64 and a.event_bytes<=262144
        finally:await rig.close()
    asyncio.run(run())


@pytest.mark.parametrize('mode',['nack','lost_result','lost_state'])
def test_actual_configuration_ticket_failure_retry(tmp_path,configured_env,mode):
    async def run():
        rig=await Rig(tmp_path).start()
        try:
            a=await rig.client()
            rig.commit_code=4 if mode=='nack' else 0
            rig.hold_result=mode=='lost_result';rig.hold_state=mode=='lost_state'
            core=rig.server.control.configurations;core._timeout_s=.08
            assert isinstance(await a.configure(1,rig.candidate.canonical,rig.candidate.revision.active_hash),Ok)
            await asyncio.sleep(.1)
            status=await a.configuration_result(1)
            assert status==Error(Code.BUSY if mode=='nack' else Code.TIMEOUT)
            transaction=rig.transactions[-1].transaction_id
            rig.commit_code=0;rig.hold_result=rig.hold_state=False
            if mode=='nack':
                assert await a.configure(1,rig.candidate.canonical,rig.candidate.revision.active_hash)==Error(Code.BUSY)
                await rig.configure(a,2)
            else:
                await rig.configure(a)
                assert rig.transactions[-1].transaction_id==transaction
                assert [r.action for r in rig.transactions if r.transaction_id==transaction].count('begin')==1
            assert not rig.w.closed
        finally:await rig.close()
    asyncio.run(run())


@pytest.mark.parametrize('frame',[struct.pack('!I',MAX_REQUEST+1),struct.pack('!I',2)+b'[]',encode({'id':True,'op':'list_robots','args':{}})])
def test_malformed_authenticated_client_is_closed_without_robot_effects(tmp_path,configured_env,frame):
    async def run():
        rig=await Rig(tmp_path).start()
        try:
            host,port=rig.api.endpoint.address.split(':');r,w=await asyncio.open_connection(host,int(port))
            w.write(encode(dict(id=0,op='auth',args=dict(credential=TOKEN))));await w.drain();assert (await read(r))['ok']
            before=len(rig.commands);w.write(frame);await w.drain()
            assert await asyncio.wait_for(r.read(),1)==b''
            assert len(rig.commands)==before and not rig.w.closed
            w.close();await w.wait_closed()
        finally:await rig.close()
    asyncio.run(run())


def test_default_inert_and_strict_activation(monkeypatch):
    ports=RuntimePorts(None,None,None,None)
    monkeypatch.delenv('RRV2_CLIENT_API',raising=False)
    api=service.create_runtime_service(ports)
    assert api.settings is None
    async def run():assert await api.start() is None;await api.close()
    asyncio.run(run())
    monkeypatch.setenv('RRV2_CLIENT_API','true')
    with pytest.raises(ValueError):service.create_runtime_service(ports)
    monkeypatch.setenv('RRV2_CLIENT_API','1');monkeypatch.delenv('RRV2_CLIENT_TOKEN',raising=False)
    with pytest.raises(ValueError):service.create_runtime_service(ports)


def test_control_bindings_reclaim_churn_and_reject_scalar_payloads():
    from rrv2.control.client_commands import ClientCommands
    from rrv2.protocol.types import Identity
    async def run():
        owner=SimpleNamespace(closing=False,sessions={})
        boundary=ClientCommands(owner);old=None
        for robot in range(1,40):
            key=f'{robot:012x}';control=object()
            owner.sessions.clear();owner.sessions[key]=SimpleNamespace(connected=True,protocol_identity=Identity(robot,9,10),control=control)
            bound=await boundary.execute(ClientOperation(key,'capture',{}));assert isinstance(bound,Ok)
            assert len(boundary.bindings)==1
            assert await boundary.execute(ClientOperation(key,'stop',None,bound.value))==Error(Code.INVALID)
            if old:assert not boundary.current(old)
            old=bound.value
        owner.sessions[key].control=object()
        new=await boundary.execute(ClientOperation(key,'capture',{}))
        assert new.value.identity==old.identity and new.value.serial>old.serial
        assert await boundary.execute(ClientOperation(key,'stop',{'action':'begin'},old))==Error(Code.STALE)
    asyncio.run(run())


def test_silent_after_auth_reply_deadline_and_reserved_stop(monkeypatch):
    from rrv2.api import remote
    monkeypatch.setattr(remote,'REPLY_TIMEOUT',.12)
    async def run():
        accepted=[];finished=asyncio.Event()
        async def silent(r,w):
            try:
                await read(r);w.write(encode(dict(id=0,ok=True,value=dict(heartbeat_s=.6),code=None)));await w.drain()
                while True:accepted.append(await read(r))
            except asyncio.IncompleteReadError:pass
            finally:w.close();await w.wait_closed();finished.set()
        server=await asyncio.start_server(silent,'127.0.0.1',0)
        client=(await connect(Endpoint('rrv2-json',f'127.0.0.1:{server.sockets[0].getsockname()[1]}'),TOKEN)).value
        try:
            pending=asyncio.create_task(client.list_robots())
            await until(lambda:any(x['op']=='list_robots' for x in accepted))
            assert await client.list_robots()==Error(Code.BUSY)
            stop=asyncio.create_task(client.stop(1))
            await until(lambda:any(x['op']=='stop' for x in accepted))
            assert await pending==Error(Code.TIMEOUT)
            assert await stop in (Error(Code.CLOSED),Error(Code.TIMEOUT))
            assert client.closed and not client.pending
        finally:
            await client.close();server.close();await server.wait_closed();await finished.wait()
    asyncio.run(run())


def test_commit_drain_timeout_retains_native_transaction(tmp_path,configured_env):
    async def run():
        rig=await Rig(tmp_path).start()
        try:
            client=await rig.client();rig.hold_result=True
            rig.server.control.configurations._timeout_s=.06
            original=rig.w.drain;gate=asyncio.Event()
            async def drain():
                if rig.w.frames[-1].kind==9:
                    request=config_transaction.decode_request(rig.w.frames[-1],V.identity,lambda _:True)
                    if request.action=='commit':await gate.wait()
                await original()
            rig.w.drain=drain
            assert await client.configure(1,rig.candidate.canonical,rig.candidate.revision.active_hash)==Error(Code.TIMEOUT)
            assert await client.configuration_result(1)==Error(Code.TIMEOUT)
            tx=rig.transactions[-1].transaction_id
            assert not rig.w.closed
            gate.set();rig.hold_result=False
            await rig.configure(client)
            assert [r.transaction_id for r in rig.transactions if r.action=='commit']==[tx,tx]
        finally:await rig.close()
    asyncio.run(run())


def test_same_wire_replacement_stales_tickets_grants_and_old_cleanup(tmp_path,configured_env):
    from test_session_replacement import connect as replacement_connect,prove
    async def run():
        rig=await Rig(tmp_path).start()
        try:
            client=await rig.client();await rig.configure(client)
            grant=await client.acquire(1);assert isinstance(grant,Ok)
            assert await client.demand(1)==Ok(None)
            old=rig.session
            link=await replacement_connect(rig.server);rig.links.append(link)
            await prove(link,features=271)
            await until(lambda:rig.server.sessions[old.key] is not old)
            replacement=rig.server.sessions[old.key]
            assert rig.server.transport.negotiated_identity(replacement)==V.identity
            assert await client.configuration_result(1)==Error(Code.STALE)
            assert await client.drive(1,grant.value,Velocity(.03,0))==Error(Code.STALE)
            before=len(link[1].frames)
            await client.close();await until(lambda:not rig.api.clients)
            assert len(link[1].frames)==before and not link[1].closed
            assert replacement.controller is None
        finally:await rig.close()
    asyncio.run(run())


def test_actual_socket_robot_is_not_reconnected_by_clients(tmp_path,configured_env):
    from peers import Peer
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        await server.start('127.0.0.1',0)
        api=next(s for s in server._services._started if isinstance(s,service.RuntimeService))
        port=server.transport.port
        r,w=await asyncio.open_connection('127.0.0.1',port)
        try:
            w.write(Peer().hello(DEMO_TOKEN.encode(),upgrade=False).encode());await w.drain()
            await until(lambda:len(server.sessions)==1)
            session=next(iter(server.sessions.values()))
            a=(await connect(api.endpoint,TOKEN)).value;b=(await connect(api.endpoint,TOKEN)).value
            try:
                assert len((await a.list_robots()).value)==1
                assert len((await b.list_robots()).value)==1
                await a.close()
                assert next(iter(server.sessions.values())) is session and session.connected
                assert await b.acquire(1)==Error(Code.UNSUPPORTED)
            finally:await a.close();await b.close()
        finally:
            w.close();await w.wait_closed();await server.close()
    asyncio.run(run())


def test_fanout_bounded_slow_writer_and_reserved_replies():
    class Writer:
        def __init__(self):self.frames=[];self.gate=asyncio.Event();self.closed=False
        def write(self,body):self.frames.append(body)
        async def drain(self):await self.gate.wait()
        def close(self):self.closed=True;self.gate.set()
        async def wait_closed(self):pass
    async def run():
        api=service.RuntimeService(RuntimePorts(None,None,None,None),service.Settings(TOKEN,telemetry_bytes=4096))
        slow=service.Peer(api,None,Writer());fast=service.Peer(api,None,Writer());fast.writer.gate.set()
        for peer in (slow,fast):peer.authenticated=True;peer.subscriptions[1]=('000000000001',('config','health'))
        api.clients.update((slow,fast))
        tasks=[asyncio.create_task(p.output()) for p in (slow,fast)]
        try:
            api.publish(ServiceEvent('config','000000000001',1,{'sequence':1}))
            await until(lambda:len(slow.writer.frames)==1)
            active=slow.writer.frames[0]
            for i in range(2,200):
                api.publish(ServiceEvent('config','000000000001',i,{'sequence':i,'payload':'x'*1500}))
                api.publish(ServiceEvent('health','000000000001',i,{'sequence':i,'payload':'x'*1500}))
            slow.reply(2,Ok(None));fast.reply(2,Ok(None))
            await until(lambda:len(fast.writer.frames)>=2)
            assert len(slow.telemetry)<=2 and slow.telemetry_size<=4096 and slow.loss>=196
            assert slow.writer.frames==[active]
            slow.writer.gate.set();await until(lambda:len(slow.writer.frames)>=2)
            reply=json.loads(slow.writer.frames[1][4:]);assert reply['id']==2 and reply['ok']
            assert slow.writer.frames[0]==active
        finally:
            for peer in (slow,fast):peer.shutdown()
            await asyncio.gather(*tasks)
    asyncio.run(run())


def test_sensor_peer_byte_eviction_is_in_terminal_loss():
    async def run():
        upstream=dict(replaced=0, evicted=0, rejected=0, stale=0, failed=0, retired=0)
        ports=RuntimePorts(None,None,None,None,loss=lambda:(('000000000001',1,'tof:2',upstream),))
        api=service.RuntimeService(ports,
                                   service.Settings(TOKEN,telemetry_bytes=2048))
        peer=service.Peer(api,None,None)
        peer.authenticated=True
        peer.subscriptions[1]=('000000000001',('tof',))
        for sensor in range(3):
            event=ServiceEvent('tof','000000000001',sensor+1,
                               dict(schema='rrv2.observation.v1',generation='1',
                                    stream=f'tof:{sensor}',measurement={'payload':'x'*300}))
            peer.publish(event)
        assert len(peer.telemetry)<=2 and peer.telemetry_size<=2048
        upstream['rejected']=1
        pending=next(value for value in peer.telemetry.values()
                     if type(value) is service.SensorPending)
        packet=peer._sensor_packet(pending)
        assert len(packet)<=pending.charge
        assert json.loads(packet[4:])['loss']['upstream']['rejected']=='1'
        result=await peer.dispatch('unsubscribe',{'subscription':1},0)
        assert isinstance(result,Ok)
        losses=result.value['loss']['peer']
        assert losses['1:tof:0']['evicted']=='1'
        assert not peer.telemetry
    asyncio.run(run())


def test_remote_sensor_queue_coalesces_by_generation_and_stream():
    from rrv2.api.remote import Client
    class Writer:
        def write(self,_):pass
        async def drain(self):pass
        def close(self):pass
        async def wait_closed(self):pass
    async def run():
        reader=asyncio.StreamReader()
        client=Client(reader,Writer(),100)
        try:
            def event(stream,ordinal):
                return dict(event='1',snapshot=dict(topic='tof',robot_key='000000000001',
                    received_ns=str(ordinal),data=dict(schema='rrv2.observation.v1',
                    generation='1',stream=stream,ordinal=str(ordinal))),
                    loss=dict(upstream={},peer={}))
            reader.feed_data(encode(event('tof:0',1))+encode(event('tof:1',1))+
                             encode(event('tof:0',2)))
            await until(lambda:len(client.events)==2 and
                        client.sensor_loss.get(('1','1','tof:0'),{}).get('replaced')==1)
            first=(await client.next_event()).value
            second=(await client.next_event()).value
            assert {first['snapshot']['data']['stream'],second['snapshot']['data']['stream']}=={'tof:0','tof:1'}
            replaced=first if first['snapshot']['data']['stream']=='tof:0' else second
            assert replaced['client_loss']['replaced']=='1'
            assert replaced['snapshot']['data']['ordinal']=='2'
            reader.feed_data(encode(event('tof:2',1)))
            await until(lambda:len(client.events)==1)
            unsubscribe=asyncio.create_task(client.unsubscribe(1))
            await until(lambda:client.serial==1)
            reader.feed_data(encode(dict(id=1,ok=True,value=None,code=None)))
            result=await unsubscribe
            assert result.value['loss']['client']['1:tof:2']['evicted']=='1'
            assert not client.events
        finally:
            await client.close()
    asyncio.run(run())


@pytest.mark.parametrize('disconnect',[False,True])
def test_remote_shutdown_releases_queued_sensor_state(disconnect):
    from rrv2.api.remote import Client
    class Writer:
        def write(self,_):pass
        async def drain(self):pass
        def close(self):pass
        async def wait_closed(self):pass
    async def run():
        reader=asyncio.StreamReader()
        client=Client(reader,Writer(),100)
        event=dict(event='1',snapshot=dict(topic='state',data=dict(
            schema='rrv2.observation.v1',generation='1',stream='state')))
        reader.feed_data(encode(event)+encode(event)+b''.join(
            encode(dict(event=str(index),snapshot=dict(topic='state',data=dict(
                schema='rrv2.observation.v1',generation=str(index),stream='state'))))
            for index in range(2,402)))
        await until(lambda:any(client.unattributed_sensor_loss.values()))
        assert client.events and client.event_bytes>0
        assert client.sensor_loss and client.archived_sensor_loss
        if disconnect:
            reader.feed_eof()
            await asyncio.wait_for(client.reader_task,1)
        else:
            await client.close()
        assert client.closed
        assert not client.events and client.event_bytes==0
        assert not client.sensor_loss and not client.archived_sensor_loss
        assert not any(client.unattributed_sensor_loss.values())
        assert await client.next_event()==Error(Code.CLOSED)
        await client.close()

        reader=asyncio.StreamReader()
        waiting=Client(reader,Writer(),100)
        blocked=asyncio.create_task(waiting.next_event())
        await asyncio.sleep(0)
        if disconnect:
            reader.feed_eof()
            await asyncio.wait_for(waiting.reader_task,1)
        else:
            await waiting.close()
        assert await asyncio.wait_for(blocked,1)==Error(Code.CLOSED)
        await waiting.close()
    asyncio.run(run())


def test_sensor_json_uint64s_survive_node_parse():
    high=2**53+123
    identity=Identity(high,high+1,10)
    stamp=Stamp(identity,'state',high+2,high+3,100,high+4,None,None,
                Revision(1,2,bytes(32)))
    observation=from_sample(Sample(stamp,0,'state',bytes(20)),'a'*32,high+5,high+6)
    event=ServiceEvent('state',observation.robot_key,high+4,observation.public())
    api=service.RuntimeService(RuntimePorts(None,None,None,None),service.Settings(TOKEN))
    peer=service.Peer(api,None,None)
    packet=peer._sensor_packet(service.SensorPending(high+7,event,0))
    script=('const v=JSON.parse(require("fs").readFileSync(0,"utf8"));'
            'const p=v.snapshot.data.provenance;'
            'if(typeof v.event!=="string"||typeof v.snapshot.received_ns!=="string"'
            '||p.robot_id!==process.argv[1]||p.boot_id!==process.argv[2]'
            '||p.acquisition_id!==process.argv[3]||p.acquired_us!==process.argv[4]'
            '||v.snapshot.data.generation!==process.argv[5]'
            '||v.snapshot.data.ordinal!==process.argv[6])process.exit(1)')
    result=subprocess.run(['node','-e',script,str(high),str(high+1),str(high+2),
                           str(high+3),str(high+5),str(high+6)],
                          input=packet[4:],capture_output=True)
    assert result.returncode==0,result.stderr.decode()
    missing=from_sample(Sample(replace(stamp,received_ns=None),0,'state',bytes(20)),
                        'a'*32,high+5,high+7)
    missing_event=ServiceEvent('state',missing.robot_key,None,missing.public())
    missing_packet=peer._sensor_packet(service.SensorPending(high+7,missing_event,0))
    missing_json=json.loads(missing_packet[4:])
    assert missing_json['snapshot']['received_ns'] is None
    assert missing_json['snapshot']['data']['provenance']['received_ns'] is None


def test_service_loss_archive_bounds_robot_identity_churn():
    services=Services(lambda _:None)
    owner=object()
    unsubscribe=services.subscribe(owner,('state',),lambda _:None)
    subscription=services._subscription_id
    for robot in range(260):
        services.note_discard(subscription,1,f'{robot+1:012x}','state','rejected')
    assert len(services._sensor_loss)<=128
    assert len(services._archived_loss)<=128
    assert len(services._archive_overflow)==1
    rows=services.loss_snapshot(owner)
    assert sum(counts['rejected'] for _,_,_,counts in rows)==260
    assert any(robot is None for robot,_,_,_ in rows)
    unsubscribe()
    assert not services.loss_snapshot(owner)
    assert not services._archive_overflow


def test_late_consumer_discard_does_not_revive_retired_subscriptions():
    from rrv2.runtime.server import _ConsumerDelivery
    from rrv2.runtime.services import service_value
    from rrv2.transport.consumers import ConsumerQueues
    class Box:pass
    class Handle:
        def cancel(self):pass
    services=Services(lambda _:None)
    runtime=Box();runtime._services=services
    session=Box();session.config_snapshot=None;session.key='000000000001'
    owner=object()
    queue=ConsumerQueues(lambda _session,_generation:True,
                         schedule=lambda *_args:Handle())
    for generation in range(300):
        unsubscribe=services.subscribe(owner,('state',),lambda _:None)
        sid=services._subscription_id
        event=ServiceEvent('state',session.key,1,dict(
            schema='rrv2.observation.v1',stream='state',generation=str(generation)))
        value=service_value(event,sid)
        delivery=_ConsumerDelivery(runtime,session,services,value,generation,sid)
        stale_delivery=_ConsumerDelivery(runtime,session,services,value,generation,sid)
        assert queue.submit(session,generation,f'service:{sid}:state',1,value,delivery).accepted
        unsubscribe()
        queue.retire(session)
        stale_delivery.discard('stale')
        assert not services.loss_snapshot(owner)
    assert not services._listeners[owner]
    assert not services._sensor_loss
    assert not services._archived_loss
    assert not services._archive_overflow


def test_failed_service_listener_retires_its_loss():
    services=Services(lambda _:None)
    owner=object()
    def fail(_event):
        raise RuntimeError('listener failed')
    services.subscribe(owner,('state',),fail)
    sid=services._subscription_id
    services.note_discard(sid,1,'000000000001','state','rejected')
    services.publish('state','000000000001',lambda:{},received_ns=1)
    assert not services._listeners[owner]
    assert not services._sensor_loss
    services.note_discard(sid,1,'000000000001','state','retired')
    assert not services._sensor_loss


def test_remote_nonsensor_unsubscribe_keeps_none_result():
    from rrv2.api.remote import Client
    class Writer:
        def write(self,_):pass
        async def drain(self):pass
        def close(self):pass
        async def wait_closed(self):pass
    async def run():
        reader=asyncio.StreamReader()
        client=Client(reader,Writer(),100)
        try:
            task=asyncio.create_task(client.unsubscribe(7))
            await until(lambda:client.serial==1)
            reader.feed_data(encode(dict(id=1,ok=True,value=None,code=None)))
            assert await task==Ok(None)
        finally:
            await client.close()
    asyncio.run(run())


def test_client_capacity_partial_start_and_shutdown(tmp_path,monkeypatch):
    async def run():
        calls=[]
        def subscribe(topics,callback):calls.append(topics);return lambda:calls.append('closed')
        api=service.RuntimeService(RuntimePorts(None,None,None,subscribe),service.Settings(TOKEN,port=0,max_clients=1))
        endpoint=await api.start();a=(await connect(endpoint,TOKEN)).value
        try:
            assert isinstance(await connect(endpoint,TOKEN),Error)
            assert len(api.clients)==1 and len(calls)==1
            await asyncio.wait_for(api.close(),1);await until(lambda:a.closed)
        finally:await a.close();await api.close()
        assert calls[-1]=='closed'
        listener=await asyncio.start_server(lambda r,w:w.close(),'127.0.0.1',0)
        blocked=service.RuntimeService(RuntimePorts(None,None,None,subscribe),service.Settings(TOKEN,port=listener.sockets[0].getsockname()[1]))
        try:
            with pytest.raises(OSError):await blocked.start()
            assert calls[-1]=='closed' and blocked.unsubscribe is None
        finally:await blocked.close();listener.close();await listener.wait_closed()
    asyncio.run(run())


@pytest.mark.parametrize('mutation',['hash','notcanonical','identity','evidence','oversized'])
def test_canonical_input_rejects_before_ticket_retention(tmp_path,configured_env,mutation):
    async def run():
        rig=await Rig(tmp_path).start()
        try:
            client=await rig.client();raw=rig.candidate.canonical
            doc=json.loads(raw)
            if mutation=='notcanonical':raw=json.dumps(doc).encode()
            if mutation=='identity':doc['identity']['robot_key']='000000000002';raw=json.dumps(doc,separators=(',',':'),sort_keys=True).encode()
            if mutation=='evidence':doc['hardware_evidence']['status']='unvalidated';raw=json.dumps(doc,separators=(',',':'),sort_keys=True).encode()
            if mutation=='oversized':raw=b' '*4609
            digest=bytes(32) if mutation=='hash' else hashlib.sha256(raw).digest()
            result=await client.configure(1,raw,digest)
            assert isinstance(result,Error)
            assert all(not peer.tickets for peer in rig.api.clients)
            assert not rig.transactions
        finally:await rig.close()
    asyncio.run(run())


def test_reserved_stop_supersedes_pending_acquire_and_late_grant(tmp_path,configured_env):
    async def run():
        rig=await Rig(tmp_path).start()
        try:
            client=await rig.client();await rig.configure(client);rig.hold_authority=True
            acquire=asyncio.create_task(client.acquire(1))
            await until(lambda:any(getattr(c,'action',None)=='acquire' for c in rig.commands))
            request=next(c for c in reversed(rig.commands) if getattr(c,'action',None)=='acquire')
            assert await client.stop(1)==Ok(None)
            assert isinstance(await acquire,Error)
            rig.health(request.meta.command_seq,9,request.owner_id,rig.epoch)
            await asyncio.sleep(.02)
            assert rig.server.control.authority.snapshot(V.identity)==Ok(('idle',None))
            assert all(not p.grants for p in rig.api.clients)
            assert not client.closed and not rig.w.closed
        finally:await rig.close()
    asyncio.run(run())


def test_client_heartbeat_continues_during_slow_configuration(tmp_path,configured_env):
    async def run():
        rig=await Rig(tmp_path).start()
        try:
            client=await rig.client();original=rig.w.drain;held=False
            async def drain():
                nonlocal held
                if rig.w.frames[-1].kind==9 and not held:
                    held=True;await asyncio.sleep(.8)
                await original()
            rig.w.drain=drain
            await rig.configure(client)
            assert not client.closed and len(rig.api.clients)==1
            before=rig.server.control.configurations.raw_state(V.identity).acquisition_id
            mapping=rig.session.mapping;estimation=rig.session.estimation
            await client.close();await until(lambda:not rig.api.clients)
            await until(lambda:rig.server.control.configurations.raw_state(V.identity).acquisition_id>before)
            assert rig.session.mapping is mapping and rig.session.estimation is estimation
            assert rig.session.config_snapshot.readiness=='active' and not rig.w.closed
        finally:await rig.close()
    asyncio.run(run())


@pytest.mark.parametrize('boot', [V.boot_id, V.boot_id+1])
def test_complete_grant_handle_rejects_old_equal_epoch_after_reacquire(tmp_path,configured_env,boot):
    from test_session_replacement import connect as replacement_connect,prove
    from peers import Peer
    async def run():
        rig=await Rig(tmp_path).start()
        try:
            client=await rig.client();await rig.configure(client)
            old_grant=(await client.acquire(1)).value
            old=rig.session
            peer=Peer(boot_id=boot)
            link=await replacement_connect(rig.server,peer);rig.links.append(link)
            await prove(link,peer,features=271)
            await until(lambda:rig.server.sessions[old.key] is not old)
            for task in rig.tasks:task.cancel()
            await asyncio.gather(*rig.tasks,return_exceptions=True)
            rig.peer=replace(peer,version=2)
            rig.r,rig.w,rig.connection=link
            rig.session=rig.server.sessions[old.key]
            rig.seq=7;rig.index=len(rig.w.frames);rig.epoch=rig.owner=rig.event=rig.acquisition=0
            rig.revision=Revision(0,0,bytes(32))
            rig.tasks=[asyncio.create_task(rig.pump()),asyncio.create_task(rig.states())]
            await until(lambda:rig.server.control.configurations.raw_state(rig.peer.identity) is not None)
            await rig.configure(client,transaction=2)
            new_grant=(await client.acquire(1)).value
            assert old_grant.epoch==new_grant.epoch==1
            assert old_grant.handle!=new_grant.handle
            assert new_grant.identity==rig.peer.identity
            before=len(rig.commands)
            for stale in (old_grant,replace(new_grant,handle=old_grant.handle)):
                assert await client.drive(1,stale,Velocity(.03,0))==Error(Code.STALE)
                assert await client.renew(1,stale)==Error(Code.STALE)
                assert await client.release(1,stale)==Error(Code.STALE)
            # Complete evidence is checked even if a caller copies the current handle.
            altered=replace(new_grant,grant=replace(new_grant.grant,expires_us=new_grant.expires_us+1))
            assert await client.release(1,altered)==Error(Code.STALE)
            assert len(rig.commands)==before and not rig.w.closed
            assert rig.server.control.authority.snapshot(rig.peer.identity).value[1]==new_grant.grant
            renewed=await client.renew(1,new_grant);assert isinstance(renewed,Ok)
            assert renewed.value.handle==new_grant.handle
            await asyncio.sleep(.025)
            assert await client.drive(1,renewed.value,Velocity(.03,0))==Ok(None)
            assert await client.release(1,renewed.value)==Ok(None)
        finally:await rig.close()
    asyncio.run(run())


def test_authenticated_stop_bypasses_full_grant_inventory(tmp_path,configured_env):
    async def run():
        rig=await Rig(tmp_path).start()
        try:
            client=await rig.client();await rig.configure(client)
            assert isinstance(await client.acquire(1),Ok)
            endpoint=next(iter(rig.api.clients));saved=endpoint.grants.pop(1)
            # Bound-state injection: 16 retained entries, current target absent.
            endpoint.grants.update((robot,saved) for robot in range(2,18))
            assert await client.acquire(1)==Error(Code.FULL)
            before=len(rig.commands)
            assert await client.stop(1)==Ok(None)
            assert len(rig.commands)>before and rig.commands[-1].opcode=='stop'
            assert rig.server.control.authority.snapshot(V.identity)==Ok(('idle',None))
        finally:await rig.close()
    asyncio.run(run())
