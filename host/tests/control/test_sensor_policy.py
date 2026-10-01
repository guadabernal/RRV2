"""Actual acquisition/control paths with synthetic sessions; no physical claims."""
import asyncio
import time
import pytest
import fleet_protocol as wire
from rrv2.config import Profile
from rrv2.protocol.types import Ok, Error, Code
from rrv2.runtime.server import FleetServer, DEMO_TOKEN
from rrv2.runtime.session import Session


class Writer:
    def __init__(self): self.frames=[];self.closed=False
    def write(self, value): self.frames.append(value)
    async def drain(self): pass
    def close(self): self.closed=True
    async def wait_closed(self): pass


def robot(server):
    s=Session(1,7,Writer(),Profile(calibrated=True),15,'fake','fake',1,100,ready=True)
    s.last_state_at=time.monotonic()
    server.sessions[s.key]=s
    return s


def test_independent_mapping_and_recording_survive_motion_stop_and_each_release(tmp_path):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);s=robot(server);sent=[]
        async def send(handle,op,*args,**kwargs):sent.append((op,args))
        server._send=send
        try:
            assert await server.control.set_demand(s.key,1,'mapping',1000)==Ok(None)
            assert await server.control.set_demand(s.key,2,'recording',1000)==Ok(None)
            await server.halt(s)
            assert s.sensors_on and [op for op,_ in sent]==[wire.SENSORS,wire.STOP]
            assert await server.control.release_demand(s.key,1)==Ok(None) and s.sensors_on
            assert await server.control.release_demand(s.key,2)==Ok(None) and not s.sensors_on
            assert sent[-1]==(wire.SENSORS,(0,))
        finally:
            server.control.demands.retire(server._control_handle(s))
            await server.close()
    asyncio.run(run())


def test_demand_bounds_and_expiry_do_not_depend_on_motion_controller(tmp_path):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);s=robot(server)
        async def send(*args,**kwargs):pass
        server._send=send
        try:
            assert await server.control.set_demand(s.key,1,'mapping',5001)==Error(Code.INVALID)
            assert await server.control.set_demand(s.key,1,'mapping',100,min_rate_hz=1)==Error(Code.NOT_READY)
            for consumer in range(1,9):
                assert await server.control.set_demand(s.key,consumer,'mapping',100)==Ok(None)
            assert await server.control.set_demand(s.key,9,'viewer',100)==Error(Code.FULL)
            s.control.acknowledgment_fault=True
            await asyncio.sleep(.16)
            assert not s.sensors_on and not server.control.demands.peers
            assert s.control.controller is None and not s.writer.closed
        finally:
            server.control.demands.retire(server._control_handle(s))
            await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('bad', [0, -1, 2**64, True, '1'])
def test_invalid_consumer_rejects_without_projection(tmp_path,bad):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);s=robot(server)
        assert await server.control.set_demand(s.key,bad,'mapping',100)==Error(Code.INVALID)
        assert await server.control.release_demand(s.key,bad)==Error(Code.INVALID)
        assert not s.writer.frames and not server.control.demands.peers
        await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('action',['cancel','replace','stop'])
def test_demand_inflight_and_never_started_expiry_task_are_captured(tmp_path,action):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);s=robot(server)
        entered=asyncio.Event();gate=asyncio.Event();sent=[]
        async def send(handle,op,*args,**kwargs):
            sent.append((handle.control,op,args))
            if op==wire.SENSORS:entered.set();await gate.wait()
        server._send=send
        task=asyncio.create_task(server.control.set_demand(s.key,1,'mapping',200))
        await entered.wait()
        assert await server.control.set_demand(s.key,2,'recording',200)==Error(Code.BUSY)
        if action=='cancel':
            task.cancel()
            with pytest.raises(asyncio.CancelledError):await task
        elif action=='replace':
            successor=robot(server)
            gate.set();assert await task==Error(Code.STALE)
            assert not successor.sensors_on and not successor.writer.frames
        else:
            # STOP retires only mission input while the demand write is pending.
            await server.halt(s)
            gate.set();assert await task==Ok(None)
            assert s.sensors_on
        gate.set()
        server.control.demands.retire(server._control_handle(s))
        await asyncio.sleep(0)
        assert not server.control.demands.peers
        await server.close()
    asyncio.run(run())


import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys
ROOT=Path(__file__).resolve().parents[3]


DEMAND_RATE_APPLICATION = r'''
#if defined(RRV2_SENSOR_COMMAND_QUEUE_API) && RRV2_SENSOR_COMMAND_QUEUE_API==1
  assert(submitUsbCommand("FREQ","7").ok());ownerStep();
  usb::SensorCommandReply applied;assert(takeUsbReply(applied)&&applied.success);
  assert(configuration().freq_hz==7);
#else
  configuration().freq_hz=7;
#endif
'''


@pytest.fixture(scope='module')
def demand_sensor_binary(tmp_path_factory):
    spec=importlib.util.spec_from_file_location('owned_sensor_sdk',ROOT/'host/tests/foundation/test_sensor_extraction.py')
    sdk=importlib.util.module_from_spec(spec);spec.loader.exec_module(sdk)
    sdk.NETWORK=sdk.NETWORK.replace('inline bool fleetCurrentSession(protocol::Identity &, uint64_t &) { return false; }', '''
extern bool remoteConnected;extern protocol::Identity remoteIdentity;extern uint64_t remoteGeneration;
inline bool fleetCurrentSession(protocol::Identity &id,uint64_t &generation) {
 if(!remoteConnected)return false;id=remoteIdentity;generation=remoteGeneration;return true;
}''')
    sdk.TIMER='#pragma once\n#include <stdint.h>\nextern int64_t clockUs;\ninline int64_t esp_timer_get_time(){return clockUs;}\n'
    source='#include \"sensors/demand.h\"\n'+sdk.HARNESS.replace('int main(int argc,char **argv)', 'int legacy_main(int argc,char **argv)')
    source+='''
bool remoteConnected=true;protocol::Identity remoteIdentity={1,2,3};uint64_t remoteGeneration=1;
int64_t clockUs=100000;
int main(int argc,char **argv) {
 assert(argc==2);std::string scenario=argv[1];start();Serial.open=false;
 using namespace sensors;using protocol::Code;
 auto at=uint64_t(clockUs);assert(!collecting());
 if(scenario=="local") {
  for(unsigned i=1;i<=8;++i)assert(setDemand({i,DemandKind::mapping,at+1000000,10}).ok());
  assert(setDemand({9,DemandKind::viewer,at+1000000,0}).code==Code::full);
  assert(setDemand({8,DemandKind::recording,at+2000000,10}).ok());
  for(unsigned i=1;i<=7;++i)releaseDemand(i);
  assert(collecting());clockUs+=2000000;assert(!collecting());
 } else if(scenario=="bounds") {
  assert(setDemand({0,DemandKind::mapping,at+1,0}).code==Code::invalid);
  assert(setDemand({1,DemandKind(99),at+1,0}).code==Code::invalid);
  assert(setDemand({1,DemandKind::mapping,at,0}).code==Code::invalid);
  assert(setDemand({1,DemandKind::mapping,at+5000001,0}).code==Code::invalid);
  assert(setDemand({1,DemandKind::mapping,at+5000000,11}).code==Code::invalid);
RATE_APPLICATION
  assert(setDemand({1,DemandKind::mapping,at+5000000,8}).code==Code::invalid);
  assert(setDemand({1,DemandKind::mapping,at+5000000,7}).ok());
  releaseDemand(1);clockUs=-1;
  assert(setDemand({1,DemandKind::mapping,UINT64_MAX,0}).code==Code::invalid);
 } else if(scenario=="remote") {
  assert(remoteDemand(remoteIdentity,true,0).code==Code::invalid);
  assert(remoteDemand(remoteIdentity,false,1).code==Code::invalid);
  assert(remoteDemand(remoteIdentity,true,5001).code==Code::invalid);
  assert(remoteDemand({1,2,4},true,100).code==Code::stale);
  assert(remoteDemand(remoteIdentity,true,5000).ok());assert(collecting());
  assert(setDemand({1,DemandKind::safety,at+5000000,10}).ok());
  ++remoteGeneration;assert(collecting()); // local demand survives repeated wire IDs
  releaseDemand(1);assert(!collecting());
  assert(remoteDemand(remoteIdentity,true,1).ok());clockUs+=1000;assert(!collecting());
  assert(remoteDemand(remoteIdentity,true,5000).ok());remoteConnected=false;assert(!collecting());
  remoteConnected=true;assert(!collecting()); // reappearance cannot resurrect demand
 } else if(scenario=="power") {
#if defined(RRV2_SENSOR_COMMAND_QUEUE_API) && RRV2_SENSOR_COMMAND_QUEUE_API==1
  assert(setDemand({1,DemandKind::recording,at+5000000,10}).ok());::power();
  demand=true;::power();demand=false;::power();assert(!has("sleep:0"));
  releaseDemand(1);::power();nowMs+=999;::power();assert(!has("sleep:0"));
  ++nowMs;::power();assert(has("sleep:0"));
  Serial.open=true;assert(collecting());Serial.open=false;
  assert(remoteDemand(remoteIdentity,true,5000).ok());updating=true;remoteConnected=false;
  ::power();assert(!demand_detail::table().generation);
#else
  assert(setDemand({1,DemandKind::recording,at+5000000,10}).ok());serviceSensorPower();
  demand=true;serviceSensorPower();demand=false;serviceSensorPower();assert(!has("sleep:0"));
  releaseDemand(1);serviceSensorPower();nowMs+=999;serviceSensorPower();assert(!has("sleep:0"));
  ++nowMs;serviceSensorPower();assert(has("sleep:0"));
  Serial.open=true;assert(collecting());Serial.open=false;
  assert(remoteDemand(remoteIdentity,true,5000).ok());updating=true;remoteConnected=false;
  serviceSensorPower();assert(!demand_detail::table().generation);
#endif
 } else assert(false);
 return 0;
}
'''
    source=source.replace('RATE_APPLICATION',DEMAND_RATE_APPLICATION)
    return sdk.compile_native(tmp_path_factory.mktemp('demand-sensors'),'service',source,'src/sensors/service.cpp',[])


@pytest.mark.parametrize('scenario',['local','bounds','remote','power'])
def test_actual_native_sensor_demands(demand_sensor_binary,scenario):
    subprocess.run([str(demand_sensor_binary),scenario],check=True,capture_output=True,text=True,timeout=10)


sys.path.insert(0,str(ROOT/'host/tests/control'))
import test_config_activation as config_tests
sdk_binary=config_tests.sdk_binary
actual_configuration_caller=config_tests.actual_configuration_caller


@pytest.fixture(scope='module')
def native_demand_caller(actual_configuration_caller,tmp_path_factory):
    build=tmp_path_factory.mktemp('demand-native-caller')
    for path in actual_configuration_caller.parent.rglob('*.h'):
        target=build/path.relative_to(actual_configuration_caller.parent)
        target.parent.mkdir(parents=True,exist_ok=True);target.write_text(path.read_text())
    timer=build/'esp_timer.h'
    timer.write_text('#include "Arduino.h"\n'+timer.read_text().replace('return 123456;', 'return int64_t(millis())*1000;'))
    source=config_tests.NATIVE_CONFIGURATION_CALLER
    source=source.replace('#include "esp_timer.h"','#include "esp_timer.h"\n#include "sensors/demand.h"')
    source=source.replace('o.supported=3','o.supported=271').replace('selected.supported==3','selected.supported==271')
    marker='assert(!deferred&&policy.version()==2);nowMs+=101;poll();'
    source=source.replace(marker,marker+'''
 {using namespace sensors;
 const uint64_t at=uint64_t(esp_timer_get_time());
 assert(setDemand({8,DemandKind::recording,at+5000000,0}).ok());
 auto count=frames().size();uint8_t request[96]={};request[0]=fleet::SENSORS;
 memcpy(request+1,RRV2_FLEET_TOKEN,32);request[93]=1;fleet::put(request+94,1000,2);
 typed(5,5,request,sizeof(request));poll();
 auto sent=frames();assert(sent.size()==count+1 && sent.back().kind==fleet::ACK && !sent.back().payload[4]);
 assert(demand_detail::table().generation && demandWanted());
 assert(!control::motorPercent(true)&&!control::motorPercent(false));
 control::stopAllMotors();assert(demandWanted());
 request[33]=1;typed(5,6,request,sizeof(request));poll();sent=frames();assert(sent.back().payload[4]!=0);
 request[33]=0;fleet::put(request+94,5001,2);typed(5,7,request,sizeof(request));poll();assert(frames().back().payload[4]!=0);
 nowMs+=1000;assert(demandWanted());assert(!demand_detail::table().generation); // local recording remains
 releaseDemand(8);assert(!demandWanted());
 fleet::put(request+94,5000,2);typed(5,8,request,sizeof(request));poll();assert(demandWanted());
 fleetStopSession();assert(!demandWanted());
 return 0;}
''')
    path=build/'caller.cpp';path.write_text(source);binary=build/'caller'
    sources=['configuration.cpp','config_validation.cpp','config_storage.cpp','motors.cpp','service.cpp','arbiter.cpp']
    result=subprocess.run([shutil.which('clang++') or shutil.which('g++'),'-std=c++11','-O1',
        '-Wall','-Wextra','-Werror','-Wno-deprecated-declarations','-fsanitize=address,undefined',
        '-DRRV2_PROTOCOL_MODE=1','-DCAMERA_OV=0','-I',str(build),'-I',str(ROOT/'include'),'-I',str(ROOT/'src'),str(path),
        *(str(ROOT/'src/control'/name) for name in sources),str(ROOT/'src/network/diagnostics.cpp'),
        *([] if sys.platform=='darwin' else ['-lcrypto']),'-o',str(binary)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    return binary


def test_actual_native_app_sensors_are_independent_and_generation_scoped(native_demand_caller):
    result=subprocess.run([str(native_demand_caller),'/dev/null'],capture_output=True,text=True,timeout=10)
    assert result.returncode==0,result.stderr


@pytest.mark.parametrize('failure',['error','cancel'])
def test_failed_demand_does_not_suppress_retry_wire_request(tmp_path,failure):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);s=robot(server);sent=[]
        async def bad(handle,op,*args,**kwargs):
            sent.append((op,args))
            if failure=='cancel':raise asyncio.CancelledError()
            raise OSError('synthetic send failure')
        server._send=bad
        with pytest.raises(asyncio.CancelledError if failure=='cancel' else OSError):
            await server.control.set_demand(s.key,1,'mapping',1000)
        assert not s.sensors_on and not server.control.demands.peers[s.key].entries
        async def good(handle,op,*args,**kwargs):sent.append((op,args))
        server._send=good
        assert await server.control.set_demand(s.key,1,'mapping',1000)==Ok(None)
        assert sent==[(wire.SENSORS,(1,)),(wire.SENSORS,(1,))]
        assert await server.control.release_demand(s.key,1)==Ok(None)
        assert sent[-1]==(wire.SENSORS,(0,)) and not s.sensors_on
        await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('explicit',[False,True])
def test_heterogeneous_profiles_keep_their_own_defaults(tmp_path,explicit):
    from rrv2.config import ExploreConfig
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);a=robot(server)
        a.profile=Profile(calibrated=True,tof_left=0,tof_center=-1,tof_right=1)
        b=Session(2,8,Writer(),Profile(calibrated=True),15,'fake','fake',1,100,ready=True)
        server.sessions[b.key]=b
        for s in (a,b):
            s.speed_mode=True;s.last_state_at=time.monotonic();s.tof_at={i:time.monotonic() for i in range(3)}
        async def send(*args,**kwargs):pass
        server._send=send
        override=ExploreConfig(sensor_left=0,sensor_center=-1,sensor_right=1) if explicit else None
        await server.explore([a.key,b.key],override)
        assert (a.explorer.cfg.sensor_left,a.explorer.cfg.sensor_center,a.explorer.cfg.sensor_right)==(0,-1,1)
        assert (b.explorer.cfg.sensor_left,b.explorer.cfg.sensor_center,b.explorer.cfg.sensor_right)==((0,-1,1) if explicit else (0,1,2))
        assert (a.explorer.cfg is b.explorer.cfg)==explicit
        await server.close()
    asyncio.run(run())


sys.path.insert(0,str(ROOT/'host/tests/contracts'))
from test_negotiated_runtime import connect,finish_upgrade,V
from peers import until
from rrv2.protocol.negotiation import PolicyOptions
from rrv2.protocol.feature_wire import decode_request
from rrv2.control.mission import ServiceCommand


@pytest.mark.parametrize('supported',[True,False])
def test_actual_host_typed_projection_is_bounded_without_authority(tmp_path,supported):
    async def run():
        mask=257 if supported else 1
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2',mask))
        r,w,t=await connect(server);s=await finish_upgrade(server,r,w,features=mask)
        before=len(w.frames);state_at=s.last_state_at
        try:
            result=await server.control.service_command(ServiceCommand(s.key,'demand',1,
                dict(action='set',consumer_id=4,kind='mapping',ttl_ms=1000)))
            if not supported:
                assert result==Error(Code.UNSUPPORTED) and len(w.frames)==before
                assert not server.control.demands.peers
                return
            assert result==Ok(None) and not s.ready
            request=decode_request(w.frames[-1],V.identity,lambda _:True)
            assert request.opcode=='sensors' and request.demand and 1<=request.lease_ms<=1000
            assert request.owner_id==request.authority_epoch==request.config_epoch==request.observed_state_id==0
            assert request.active_hash==bytes(32) and request.left==request.right==0
            assert not s.goal and not s.explorer and s.last_state_at==state_at
            assert await server.control.release_demand(s.key,4)==Ok(None)
            request=decode_request(w.frames[-1],V.identity,lambda _:True)
            assert not request.demand and request.lease_ms==0
        finally:
            r.feed_eof();await t;await server.close()
            assert not server.control.demands.peers
    asyncio.run(run())


def test_queued_typed_demand_expired_before_assignment_never_writes(tmp_path):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2',257))
        r,w,t=await connect(server);s=await finish_upgrade(server,r,w,features=257)
        gate=asyncio.Event();entered=asyncio.Event()
        async def occupy():
            async with server.transport.command_slot(s):entered.set();await gate.wait()
        blocker=asyncio.create_task(occupy());await entered.wait();before=len(w.frames)
        demand=asyncio.create_task(server.control.set_demand(s.key,4,'mapping',30))
        await asyncio.sleep(.05);gate.set();await blocker
        try:
            assert await demand==Error(Code.STALE) and len(w.frames)==before
            assert not s.sensors_on and not server.control.demands.peers and not w.closed
        finally:
            r.feed_eof();await t;await server.close()
    asyncio.run(run())


def test_old_expiry_task_cannot_retire_recreated_same_session_owner(tmp_path):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);s=robot(server)
        async def send(*args,**kwargs):pass
        server._send=send
        assert await server.control.set_demand(s.key,1,'mapping',1000)==Ok(None)
        old=server.control.demands.peers[s.key]
        await asyncio.sleep(0)  # old expiry loop has started
        assert await server.control.release_demand(s.key,1)==Ok(None)
        assert await server.control.set_demand(s.key,2,'recording',1000)==Ok(None)
        new=server.control.demands.peers[s.key]
        assert new is not old
        await asyncio.sleep(0);await asyncio.sleep(0)
        assert server.control.demands.peers[s.key] is new and new.entries and s.sensors_on
        server.control.demands.retire(server._control_handle(s));await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('case',['transient','replace','close'])
def test_expiry_reconciles_temporary_failure_with_bounded_captured_retries(tmp_path,case):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);s=robot(server);off=[]
        async def send(handle,op,*args,**kwargs):
            if op==wire.SENSORS and args==(0,):
                off.append(handle.control)
                if case!='transient' or len(off)==1:raise ConnectionError('temporary admission full')
        server._send=send
        assert await server.control.set_demand(s.key,1,'mapping',70)==Ok(None)
        peer=server.control.demands.peers[s.key]
        await asyncio.sleep(.45)
        if case=='transient':
            assert len(off)==2 and not s.sensors_on and not server.control.demands.peers
            assert peer.task.done()
        else:
            assert 2<=len(off)<=5 and s.sensors_on and peer.uncertain and not peer.entries
            assert not peer.task.done() and len(server.control.demands.peers)==1
            count=len(off)
            if case=='replace':
                successor=robot(server)
                await asyncio.sleep(.15)
                assert len(off)==count and not successor.sensors_on and not successor.writer.frames
                assert peer.task.done() and not server.control.demands.peers
            else:
                await server.close();await until(lambda:peer.task.done())
                assert len(off)==count
                assert peer.task.done() and not server.control.demands.peers
        await server.close()
    asyncio.run(run())


def test_desired_configuration_rate_is_not_applied_acquisition_evidence(tmp_path):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);s=robot(server)
        s.bind_config(config_tests.candidate_for(1))
        assert s.config_snapshot.resolved['policy']['streams']['tof_hz']>0
        assert await server.control.set_demand(s.key,1,'mapping',100,min_rate_hz=1)==Error(Code.NOT_READY)
        assert not s.writer.frames and not server.control.demands.peers
        await server.close()
    asyncio.run(run())


def test_actual_host_correlated_takeover_preserves_independent_acquisition(tmp_path,monkeypatch):
    from rrv2.config import runtime as config_runtime
    from rrv2.protocol import feature_wire,config_transaction
    from rrv2.protocol.features import SampleStamp,ConfigResult,CommandResult,RequestMeta,Event,Metric
    from rrv2.protocol.types import Revision
    candidate=config_tests.candidate_for(1)
    monkeypatch.setattr(config_runtime,'snapshot_for',lambda _:candidate)
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2',271))
        r,w,t=await connect(server);s=await finish_upgrade(server,r,w,features=271)
        seq=7;acquisition=0;event_id=0
        revision=Revision(1,candidate.revision.calibration_revision,candidate.revision.active_hash)
        async def state(active=False):
            nonlocal seq,acquisition
            seq+=1;acquisition+=1
            payload=feature_wire.encode_measurement(2,bytes(20),SampleStamp(acquisition,100000+acquisition*1000,
                revision if active else Revision(0,0,bytes(32))))
            r.feed_data(V.frame(2,seq,payload).encode())
            await until(lambda:server.control.configurations.raw_state(V.identity) is not None
                and server.control.configurations.raw_state(V.identity).acquisition_id==acquisition)
        async def ack(command):
            nonlocal seq
            seq+=1;kind,payload=feature_wire.encode_event(CommandResult(RequestMeta(V.identity,command),0))
            r.feed_data(V.frame(kind,seq,payload).encode());await asyncio.sleep(.001)
        async def health(command,reason,owner,epoch):
            nonlocal seq,event_id
            seq+=1;event_id+=1
            event=Event(V.identity,event_id,100000,None,None,5,reason,0,None,0,
                tuple(Metric(i,value) for i,value in ((11,owner),(12,epoch),(13,400000),(14,command),(15,1),(16,0))))
            kind,payload=feature_wire.encode_event(event);r.feed_data(V.frame(kind,seq,payload).encode());await asyncio.sleep(.001)
        def command(kind,payload):return ServiceCommand(s.key,kind,1,payload)
        async def next_frame(task,kind,count):
            await until(lambda:len(w.frames)>count or task.done())
            assert not task.done() and not w.closed and w.frames[-1].kind==kind
            return w.frames[-1]
        try:
            await state()
            assert await server.control.service_command(command('configure',{'action':'begin'}))==Ok(None)
            seq+=1;result=ConfigResult(RequestMeta(V.identity,seq),1,0,revision,candidate.revision.active_hash)
            r.feed_data(V.frame(9,seq,config_transaction.encode_result(result)).encode())
            await state(True);await until(lambda:s.config_snapshot.readiness=='active')
            assert await server.control.set_demand(s.key,1,'mapping',5000)==Ok(None)
            demand_frame=w.frames[-1];assert decode_request(demand_frame,V.identity,lambda _:True).demand
            await ack(demand_frame.seq)
            count=len(w.frames)
            first=asyncio.create_task(server.control.service_command(command('acquire',{'owner_id':7,'mode':'waypoint'})))
            frame=await next_frame(first,10,count);await ack(frame.seq);assert not first.done()
            await health(frame.seq,9,7,1);assert (await first).value.epoch==1
            await state(True);count=len(w.frames)
            takeover=asyncio.create_task(server.control.service_command(command('acquire',{'owner_id':8,'mode':'manual','takeover':True})))
            stop=await next_frame(takeover,5,count);await ack(stop.seq);assert not takeover.done()
            assert len(w.frames)==count+1  # ordinary ACK cannot issue the replacement grant
            await health(stop.seq,2,0,0)
            frame=await next_frame(takeover,10,count+1);await ack(frame.seq);assert not takeover.done()
            await health(frame.seq,9,8,2);assert (await takeover).value.epoch==2
            assert s.sensors_on and set(server.control.demands.peers[s.key].entries)=={1}
            assert sum(f.kind==5 and f.payload[0]==wire.SENSORS for f in w.frames)==1
            assert not w.closed and s.connected
        finally:
            r.feed_eof();await t;await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('opcode,blocked',[(wire.WELCOME,False),(wire.SENSORS,False),(wire.STOP,True),(wire.DRIVE,True),(wire.DRIVE_SPEED,True),(wire.CONFIG,True)])
def test_reset_distinguishes_nonmotion_startup_and_acquisition_from_pending_control(tmp_path,opcode,blocked):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);s=robot(server)
        s.pending[1]=(opcode,time.monotonic(),'synthetic pending command')
        before=(s.odom,s.map,s.trajectory,s.goal,s.explorer,s.sensors_on,list(s.writer.frames))
        if blocked:
            with pytest.raises(ValueError,match='idle control'):await server.reset_map(s.key)
            assert (s.odom,s.map,s.trajectory,s.goal,s.explorer,s.sensors_on,list(s.writer.frames))==before
        else:
            await server.reset_map(s.key)
            assert s.odom is not before[0] and not s.goal and not s.explorer
        s.pending.clear();await server.close()
    asyncio.run(run())


def test_typed_expiry_retries_then_reclaims_after_success(tmp_path):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2',257))
        r,w,t=await connect(server);s=await finish_upgrade(server,r,w,features=257)
        sender=server.control.feature_sender(V.identity);off=[]
        async def temporary(request,*,assigned):
            if not request.demand:
                off.append(request)
                if len(off)==1:return Error(Code.BUSY)
            return await sender(request,assigned=assigned)
        server.control.bind_features(lambda identity:temporary)
        try:
            assert await server.control.set_demand(s.key,1,'mapping',70)==Ok(None)
            peer=server.control.demands.peers[s.key]
            await asyncio.sleep(.4)
            assert len(off)==2 and not peer.uncertain and peer.task.done()
            assert not s.sensors_on and not server.control.demands.peers
            count=len(w.frames);await asyncio.sleep(.15)
            assert len(w.frames)==count and len(off)==2 and not w.closed
        finally:
            r.feed_eof();await t;await server.close()
    asyncio.run(run())


def test_new_successful_short_demand_does_not_inherit_failed_off_backoff(tmp_path):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path);s=robot(server);off=[];fail=True
        async def send(handle,op,*args,**kwargs):
            if op==wire.SENSORS and args==(0,):
                off.append(time.monotonic())
                if fail:raise ConnectionError('temporary full')
        server._send=send
        assert await server.control.set_demand(s.key,1,'mapping',20)==Ok(None)
        await until(lambda:len(off)>=4)  # old book now has a400ms retry delay
        fail=False
        assert await server.control.set_demand(s.key,2,'mapping',20)==Ok(None)
        await asyncio.sleep(.15)
        assert not s.sensors_on and not server.control.demands.peers
        await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('declaration,valid,worker',[
    ('',True,False),('#define RRV2_SENSOR_COMMAND_QUEUE_API 0',True,False),
    ('#define RRV2_SENSOR_COMMAND_QUEUE_API 1',True,True),
    ('#define RRV2_SENSOR_COMMAND_QUEUE_API 2',False,False),
    ('#define RRV2_SENSOR_COMMAND_QUEUE_API true',False,False),
])
def test_demand_rate_fixture_strict_legacy_worker_selection(tmp_path,declaration,valid,worker):
    spec=importlib.util.spec_from_file_location('rate_selector_sdk',ROOT/'host/tests/foundation/test_sensor_extraction.py')
    sdk=importlib.util.module_from_spec(spec);spec.loader.exec_module(sdk)
    cpp=tmp_path/'selector.cpp'
    cpp.write_text('#include <cassert>\n#include <cstring>\n'+declaration+'\n'+sdk.ACQUISITION_EXPECTATIONS+r"""
struct Config { unsigned freq_hz=10; } config;
Config &configuration(){return config;} int submissions=0,steps=0,replies=0;
struct Result{bool ok(){return true;}};
namespace usb {struct SensorCommandReply {bool success=false;};}
Result submitUsbCommand(const char *verb,const char *args){assert(!strcmp(verb,"FREQ")&&!strcmp(args,"7"));++submissions;return {};}
void ownerStep(){assert(submissions==1);++steps;}
bool takeUsbReply(usb::SensorCommandReply &r){assert(steps==1);++replies;r.success=true;config.freq_hz=7;return true;}
int main(){
"""+DEMAND_RATE_APPLICATION+f'\nassert(config.freq_hz==7&&submissions=={int(worker)}&&steps=={int(worker)}&&replies=={int(worker)});}}')
    compiler=shutil.which('clang++') or shutil.which('g++');assert compiler
    result=subprocess.run([compiler,'-std=c++11',str(cpp),'-o',str(tmp_path/'selector')],capture_output=True,text=True)
    assert (result.returncode==0)==valid,result.stderr
    if valid:subprocess.run([str(tmp_path/'selector')],check=True,capture_output=True)
