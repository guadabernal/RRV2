"""Authority tests use real owners/policies and synthetic peers only."""
import asyncio
from dataclasses import replace
from pathlib import Path
import shutil
import subprocess
import sys
import pytest
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'host'))
from rrv2.control.authority import Authority
from rrv2.control.configuration import RawState
from rrv2.protocol.types import Identity,Revision,Grant,ResetBarrier,Error,Code,Ok
from rrv2.protocol.features import RequestMeta,Event,Metric,CommandResult

IDENTITY=Identity(1,9,10)
REVISION=Revision(1,2,bytes([3])*32)


def test_native_arbiter_boundaries(tmp_path):
    binary=tmp_path/'authority'
    result=subprocess.run([shutil.which('clang++') or shutil.which('g++'),'-std=c++11','-Wall','-Wextra','-Werror',
        '-fsanitize=address,undefined','-I',str(ROOT/'include'),str(ROOT/'src/control/arbiter.cpp'),
        str(ROOT/'host/tests/control/authority_harness.cpp'),'-o',str(binary)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    subprocess.run([str(binary)],check=True,capture_output=True,text=True)

class Peer:
    def __init__(self):
        self.now=1_000_000_000;self.current=True;self.sent=[];self.seq=20;self.event=0;self.epoch=0
        self.core=Authority(now_ns=lambda:self.now)
        self.raw=RawState(IDENTITY,1,1000,self.now,REVISION,0,0)
        self.gate=None;self.respond=True;self.ack_only=False;self.failure=False
        assert self.core.bind(IDENTITY,self,REVISION,self.send,lambda:self.current,lambda:self.raw,
                              lease_ms=100,freshness_ms=50)==Ok(None)
    def health(self,request,reason,epoch=0):
        self.event+=1
        return Event(IDENTITY,self.event,1000,None,None,5,reason,0,None,0,
            tuple(Metric(i,v) for i,v in ((11,getattr(request,'owner_id',0)),(12,epoch),
                (13,1000+getattr(request,'lease_ms',0)*1000),(14,self.seq),(15,1),(16,0))))
    async def send(self,request,*,assigned):
        self.seq+=1;assert assigned(RequestMeta(IDENTITY,self.seq))==Ok(None)
        self.sent.append(request)
        if self.respond:
            assert self.core.receive(CommandResult(RequestMeta(IDENTITY,self.seq),0))==Ok(None)
            if not self.ack_only and getattr(request,'action',None) in ('acquire','renew'):
                if request.action=='acquire':self.epoch+=1
                assert self.core.receive(self.health(request,9,self.epoch))==Ok(None)
            elif getattr(request,'opcode',None)=='stop' and not self.ack_only:
                assert self.core.receive(self.health(request,2))==Ok(None)
        if self.gate:await self.gate.wait()
        if self.failure:raise OSError('private failure')
        return Ok(None)


def test_host_correlated_grant_conflict_takeover_and_expiry():
    async def run():
        p=Peer();a=p.core
        result=await a.acquire(IDENTITY,7,'waypoint',100);assert isinstance(result,Ok)
        first=result.value;assert a.snapshot(IDENTITY)==Ok(('waypoint',first))
        assert await a.acquire(IDENTITY,8,'manual',100)==Error(Code.BUSY)
        second=await a.acquire(IDENTITY,8,'manual',100,takeover=True)
        assert isinstance(second,Ok) and second.value.epoch>first.epoch
        assert [getattr(r,'opcode',getattr(r,'action',None)) for r in p.sent]==['acquire','stop','acquire']
        assert await a.drive(IDENTITY,7,first.epoch,10,10,100)==Error(Code.STALE)
        assert await a.drive(IDENTITY,8,second.value.epoch,10,10,100)==Ok(None)
        p.now+=100_000_000
        assert a.snapshot(IDENTITY)==Ok(('idle',None))
        assert await a.drive(IDENTITY,8,second.value.epoch,10,10,100)==Error(Code.STALE)
    asyncio.run(run())

@pytest.mark.parametrize('case',['ack','lost','failure','cancel','replacement'])
def test_host_no_grant_from_ack_or_failed_delayed_send(case):
    async def run():
        p=Peer()
        if case=='ack':p.ack_only=True
        if case=='lost':p.respond=False
        if case=='failure':p.failure=True
        if case in ('cancel','replacement'):p.gate=asyncio.Event()
        task=asyncio.create_task(p.core.acquire(IDENTITY,7,'manual',100))
        if p.gate:
            while not p.sent:await asyncio.sleep(0)
            if case=='cancel':
                task.cancel()
                with pytest.raises(asyncio.CancelledError):await task
            else:
                p.current=False;p.gate.set();assert await task==Error(Code.STALE)
        else:assert isinstance(await task,Error)
        assert p.core.snapshot(IDENTITY) in (Ok(('idle',None)),Error(Code.STALE))
    asyncio.run(run())


def test_host_configured_limits_and_reset_proof():
    async def run():
        p=Peer();a=p.core
        assert await a.acquire(IDENTITY,7,'manual',101)==Error(Code.INVALID)
        grant=(await a.acquire(IDENTITY,7,'calibration',100)).value
        p.now+=50_000_001
        assert await a.drive(IDENTITY,7,grant.epoch,10,10,100)==Error(Code.NOT_READY)
        p.raw=replace(p.raw,received_ns=p.now,acquisition_id=2,acquired_us=1001)
        barrier=await a.begin_reset(IDENTITY);assert isinstance(barrier,Ok)
        assert a.validate_reset(IDENTITY,barrier.value)==Ok(None)
        assert a.validate_reset(IDENTITY,ResetBarrier(barrier.value.id+1,REVISION))==Error(Code.STALE)
        assert a.finish_reset(IDENTITY,barrier.value)==Ok(None)
        assert a.validate_reset(IDENTITY,barrier.value)==Error(Code.STALE)
        second=await a.begin_reset(IDENTITY);assert second.value.id>barrier.value.id
        await a.stop(IDENTITY);assert a.validate_reset(IDENTITY,second.value)==Error(Code.STALE)
    asyncio.run(run())


import test_config_activation as configuration_tests
sdk_binary=configuration_tests.sdk_binary
actual_configuration_caller=configuration_tests.actual_configuration_caller

@pytest.fixture(scope='module')
def actual_authority_caller(actual_configuration_caller,tmp_path_factory):
    build=tmp_path_factory.mktemp('authority-native')
    # Public generated SDK fixtures only; no environment or secret copying.
    source_dir=actual_configuration_caller.parent
    for path in source_dir.rglob('*'):
        if path.is_file() and path.suffix=='.h':
            target=build/path.relative_to(source_dir);target.parent.mkdir(parents=True,exist_ok=True)
            target.write_text(path.read_text())
    timer=build/'esp_timer.h'
    timer.write_text('#include \"Arduino.h\"\n'+timer.read_text().replace('return 123456;', 'return int64_t(millis())*1000;'))
    config=build/'fleet_config.h'
    config.write_text(config.read_text().replace('#define RRV2_OTA_PASSWORD ""', '#define RRV2_OTA_PASSWORD "rrv2-build-check-only"'))
    ota=build/'ArduinoOTA.h'
    ota.write_text(ota.read_text().replace('template<class T> void onStart(T) {}',
        'void (*start)()=nullptr; template<class T> void onStart(T value) {start=value;}'))
    source=configuration_tests.NATIVE_CONFIGURATION_CALLER
    source=source.replace('uint32_t nowMs=100;', 'static uint64_t testedFeatures=15;uint32_t nowMs=100;')
    source=source.replace('o.supported=3','o.supported=testedFeatures').replace('selected.supported==3','selected.supported==testedFeatures')
    source=source.replace('assert(argc==2);', '''assert(argc==3);
    std::string scenario=argv[2];
    if(scenario=="early0")testedFeatures=0;
    if(scenario=="early3"||scenario=="subset3")testedFeatures=3;
    protocol::FeatureRequest absent={};absent.kind=protocol::RequestKind::motion;absent.motion.opcode=protocol::MotionOpcode::stop;
    protocol::FeatureReplyBuffer absentReplies;control::bindAuthority({});
    assert(control::dispatchMotorAuthority(absent,absentReplies).code==protocol::Code::not_ready);
    protocol::ResetBarrier absentBarrier={};assert(control::beginReset(absentBarrier).code==protocol::Code::not_ready);
    control::createMotorMutex();control::AuthorityHooks incomplete={};
    incomplete.request=[](const protocol::FeatureRequest&,protocol::FeatureReplyBuffer&,bool,uint64_t,control::MotorDecision&){return protocol::Result{protocol::Code::ok};};
    control::bindAuthority(incomplete);assert(control::dispatchMotorAuthority(absent,absentReplies).code==protocol::Code::not_ready);

    ''')
    source=source.replace('assert(!deferred&&policy.version()==2);', '''assert(!deferred&&policy.version()==2);
    if(scenario.find("early")==0){
      const size_t before=frames().size();uint8_t stop[93]={};stop[0]=2;memcpy(stop+1,RRV2_FLEET_TOKEN,32);
      typed(5,5,stop,sizeof(stop));for(unsigned i=0;i<8&&actionsPending;++i)poll();
      auto sent=frames();assert(sock>=0&&!control::activeConfiguration());
      assert(sent.size()==before+((testedFeatures&8)?2:1));
      assert(sent[before].kind==4&&fleet::get(sent[before].payload,4)==5&&sent[before].payload[4]==0);
      if(testedFeatures&8){assert(sent[before+1].kind==11&&sent[before+1].payload[1]==2);assert(fleet::get(sent[before+1].payload+61,8)==5);}
      assert(!control::motorPercent(true)&&!control::motorPercent(false));return 0;
    }
    ''')
    source=source.replace('int esp_timer_create(const esp_timer_create_args_t*,esp_timer_handle_t*p){*p=(void*)1;return 0;}',
        'void (*motorTick)(void*)=nullptr; int esp_timer_create(const esp_timer_create_args_t*args,esp_timer_handle_t*p){motorTick=args->callback;*p=(void*)1;return 0;}')
    source=source.rsplit('}',1)[0]+'\n#define RRV2_AUTHORITY_IN_MAIN\n#include "'+str(ROOT/'host/tests/control/authority_harness.cpp')+'"\n}\n'
    path=build/'caller.cpp';path.write_text(source)
    binary=build/'caller'
    sources=['configuration.cpp','config_validation.cpp','config_storage.cpp','motors.cpp','service.cpp','arbiter.cpp']
    result=subprocess.run([shutil.which('clang++') or shutil.which('g++'),'-std=c++11','-O1',
        '-Wall','-Wextra','-Werror','-Wno-deprecated-declarations','-fsanitize=address,undefined',
        '-DRRV2_PROTOCOL_MODE=1','-DCAMERA_OV=0','-I',str(build),'-I',str(ROOT/'include'),'-I',str(ROOT/'src'),str(path),
        *(str(ROOT/'src/control'/name) for name in sources),str(ROOT/'src/network/diagnostics.cpp'),
        *([] if sys.platform=='darwin' else ['-lcrypto']),'-o',str(binary)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    return binary

@pytest.mark.parametrize('reason',['local','usb','ota','network','watchdog','typed'])
def test_actual_native_app_negotiates_grants_and_stop_invalidates(actual_authority_caller,sdk_binary,tmp_path,reason):
    configuration_tests.test_actual_control_service_persistence_and_motor_barrier(sdk_binary,tmp_path)
    result=subprocess.run([str(actual_authority_caller),str(tmp_path/'configuration.json'),reason],capture_output=True,text=True)
    assert result.returncode==0,result.stderr

sys.path.insert(0,str(ROOT/'host/tests/contracts'))
from test_negotiated_runtime import FleetServer,DEMO_TOKEN,PolicyOptions,connect,finish_upgrade,V,until
from rrv2.protocol import feature_wire,config_transaction
from rrv2.protocol.features import SampleStamp,ConfigResult
from rrv2.control.mission import ServiceCommand
from rrv2.config import runtime as config_runtime
import time

@pytest.mark.parametrize('case',['grant','early_drain','delayed_drain','nack','takeover','reset','reset_first'])
def test_actual_host_configured_authority_caller(tmp_path,monkeypatch,case):
    candidate=configuration_tests.candidate_for(1)
    monkeypatch.setattr(config_runtime,'snapshot_for',lambda _:candidate)
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2',15))
        r,w,t=await connect(server)
        try:
            s=await finish_upgrade(server,r,w,features=15)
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
            async def ack(command,status=0):
                nonlocal seq
                seq+=1;kind,payload=feature_wire.encode_event(CommandResult(RequestMeta(V.identity,command),status))
                r.feed_data(V.frame(kind,seq,payload).encode());await asyncio.sleep(.001)
            async def health(command,reason=9,owner=7,epoch=1):
                nonlocal seq,event_id
                seq+=1;event_id+=1
                event=Event(V.identity,event_id,100000,None,None,5,reason,0,None,0,
                    tuple(Metric(i,value) for i,value in ((11,owner),(12,epoch),(13,400000),(14,command),(15,1),(16,0))))
                kind,payload=feature_wire.encode_event(event);r.feed_data(V.frame(kind,seq,payload).encode())
                await asyncio.sleep(.001)
            def command(kind,payload):return ServiceCommand(s.key,kind,1,payload)
            async def next_frame(task,kind):
                count=len(w.frames)
                await until(lambda:len(w.frames)>count or task.done())
                assert not w.closed and not task.done()
                assert w.frames[-1].kind==kind
                return w.frames[-1]
            await state()
            assert await server.control.service_command(command('configure',{'action':'begin'}))==Ok(None)
            seq+=1
            result=ConfigResult(RequestMeta(V.identity,seq),1,0,revision,candidate.revision.active_hash)
            r.feed_data(V.frame(9,seq,config_transaction.encode_result(result)).encode())
            await state(True);await until(lambda:s.config_snapshot.readiness=='active')
            if case=='reset_first':
                task=asyncio.create_task(server.control.service_command(command('reset',{'action':'begin'})))
                frame=await next_frame(task,5);await ack(frame.seq);assert not task.done()
                await health(frame.seq,2,0,0);await state(True)
                barrier=await task;assert isinstance(barrier,Ok)
                assert server.control.authority.validate_reset(V.identity,barrier.value)==Ok(None)
                assert not any(f.kind==10 for f in w.frames)
                assert not w.closed and s.connected;return
            task=asyncio.create_task(server.control.service_command(command('acquire',{'owner_id':7,'mode':'waypoint'})))
            if case in ('early_drain','delayed_drain'):w.gate=asyncio.Event()
            if case=='delayed_drain':
                # Public fake writer models an admitted three-second drain.
                # Existing production transport still owns its .2s deadline;
                # this collaborator deliberately completes that cancellation
                # later, independently of unmerged T07b timing changes.
                async def admitted_drain():
                    try:await w.gate.wait()
                    except asyncio.CancelledError:await w.gate.wait()
                w.drain=admitted_drain
            frame=await next_frame(task,10)
            await ack(frame.seq)
            assert not task.done() and server.control.authority.snapshot(V.identity).value[1] is None
            if case=='nack':
                await ack(frame.seq,3);assert isinstance(await task,Error)
                assert not w.closed and s.connected
                return
            if case=='delayed_drain':
                started=time.monotonic()
                assert await task==Error(Code.TIMEOUT)
                core=server.control.authority
                assert core.snapshot(V.identity)==Ok(('idle',None))
                stop_tasks=[asyncio.create_task(core.stop(V.identity)) for _ in range(40)]
                assert all(result==Error(Code.TIMEOUT) for result in await asyncio.gather(*stop_tasks))
                assert len(core._sends)==len(core._stops)==1
                while time.monotonic()-started<3:
                    await state(True);await asyncio.sleep(.05)
                await health(frame.seq)  # stale grant cannot revive the local owner
                assert core.snapshot(V.identity)==Ok(('idle',None))
                assert not w.closed and s.connected and w.frames[-1] is frame
                assert await core.drive(V.identity,7,1,1,1)==Error(Code.STALE)
                w.gate.set()
                await until(lambda:w.frames[-1].kind==5)
                stop_frame=w.frames[-1]
                await health(stop_frame.seq,2,0,0)
                await until(lambda:not core._sends and not core._stops)
                assert sum(f.kind==5 and f.version==2 for f in w.frames)==1
                assert s.connected and not w.closed
                return
            await health(frame.seq)
            if case=='early_drain':
                assert not task.done();w.gate.set()
            result=await task;assert isinstance(result,Ok) and result.value.epoch==1
            assert server.control.authority.snapshot(V.identity)==Ok(('waypoint',result.value))
            await state(True)
            drive=asyncio.create_task(server.control.service_command(command('drive',{'owner_id':7,'epoch':1,'left':100,'right':100})))
            frame=await next_frame(drive,5)
            request=feature_wire.decode_request(frame,V.identity,lambda _:True)
            assert request.opcode=='drive_speed' and request.observed_state_id==acquisition
            await ack(frame.seq);assert await drive==Ok(None)
            if case in ('takeover','reset'):
                if case=='takeover':
                    task=asyncio.create_task(server.control.service_command(command('acquire',{'owner_id':8,'mode':'manual','takeover':True})))
                else:task=asyncio.create_task(server.control.service_command(command('reset',{'action':'begin'})))
                frame=await next_frame(task,5);assert feature_wire.decode_request(frame,V.identity,lambda _:True).opcode=='stop'
                await ack(frame.seq);assert not task.done()
                await health(frame.seq,2,0,0)
                if case=='takeover':
                    await until(lambda:w.frames[-1].kind==10)
                    assert not task.done();await health(w.frames[-1].seq,9,8,2)
                    acquired=await task;assert acquired.value.epoch==2
                    assert server.control.authority.snapshot(V.identity).value[0]=='manual'
                    assert await server.control.service_command(command('drive',{'owner_id':7,'epoch':1,'left':1,'right':1}))==Error(Code.STALE)
                else:
                    await state(True);barrier=await task;assert isinstance(barrier,Ok)
                    assert server.control.authority.validate_reset(V.identity,barrier.value)==Ok(None)
                    assert server.control.authority.finish_reset(V.identity,barrier.value)==Ok(None)
                    assert server.control.authority.validate_reset(V.identity,barrier.value)==Error(Code.STALE)
            assert s.connected and not w.closed
        finally:
            if w.gate:w.gate.set()
            r.feed_eof();await t;await server.close()
    asyncio.run(run())


def test_actual_legacy_ack_fault_does_not_kill_live_transport(tmp_path):
    from test_negotiated_runtime import P,Writer
    import fleet_protocol as wire
    from test_host_transport_migration import (host_deadlines_version, assert_ack_fault_held,
        assert_ack_fault_stop, assert_ack_peer_idle)
    version=host_deadlines_version()
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path)
        r,w=asyncio.StreamReader(),Writer()
        task=asyncio.create_task(server._accept(r,w))
        gate=asyncio.Event()
        try:
            r.feed_data(P.hello(DEMO_TOKEN.encode(),capabilities=3|wire.IMU_SENSOR).encode())
            await until(lambda:len(w.frames)==1)
            r.feed_data(P.ack(2,1).encode())
            s=server.sessions[wire.robot_key(1)]
            await until(lambda:s.ready)
            async def admitted_drain():
                if version == 1:
                    await gate.wait()  # five-second write remains cancellation-responsive
                else:
                    # Original fixture admits the legacy short-timeout cancellation.
                    try:await gate.wait()
                    except asyncio.CancelledError:await gate.wait()
            w.drain=admitted_drain
            operation=asyncio.create_task(server._send(s,wire.CONFIG,purpose='delayed profile'))
            await until(lambda:len(w.frames)==2)
            command=w.frames[-1];sent=s.pending[command.seq][1];initial_seq=s.tx_seq
            seq=2;started=time.monotonic()
            while time.monotonic()-started<3:
                seq+=1;r.feed_data(P.frame(2,seq,bytes(20)).encode())
                seq+=1;r.feed_data(P.frame(7,seq,wire.IMU_DATA.pack(seq,0,0,0,1,0,0,0,0,0,0,3)).encode())
                await asyncio.sleep(.05)
            assert server.sessions[s.key] is s
            assert_ack_fault_held(version,s,w,command,sent,started=started,initial_seq=initial_seq)
            gate.set();await operation
            await until(lambda:s.controller.done())
            stop=assert_ack_fault_stop(s,w,command,sent)
            seq+=1;r.feed_data(P.ack(seq,command.seq).encode())
            await until(lambda:command.seq not in s.pending)
            assert set(s.pending)=={stop.seq} and s.pending[stop.seq][0]==wire.STOP
            assert s.control.acknowledgment_fault
            assert not s.speed_mode and s.status=='fault' and s.resume_explore is None
            final_ack_at=time.monotonic()
            seq+=1;r.feed_data(P.ack(seq,stop.seq).encode())
            await until(lambda:not s.pending)
            await asyncio.sleep(.12)
            assert len(w.frames)==3 and s.connected and not w.closed
            assert server.sessions[s.key] is s and s.control.acknowledgment_fault
            assert s.status=='fault' and not s.speed_mode and s.resume_explore is None
            with pytest.raises(ValueError,match='acknowledgment fault'):
                server.control._can_move(server._control_handle(s))
            # Transport's independent silence policy remains effective.
            await assert_ack_peer_idle(version,w,started=final_ack_at)
            assert len(w.frames)==3
        finally:
            gate.set();r.feed_eof();await task;await server.close()
    asyncio.run(run())


def test_authority_old_send_failure_and_stop_spam_do_not_mutate_replacement():
    async def run():
        p=Peer();p.gate=asyncio.Event();p.respond=False;p.failure=True
        core=p.core
        operation=asyncio.create_task(core.acquire(IDENTITY,7,'manual',100))
        while not p.sent:await asyncio.sleep(0)
        assert await operation==Error(Code.TIMEOUT)
        stops=[asyncio.create_task(core.stop(IDENTITY)) for _ in range(40)]
        assert all(isinstance(result,Error) for result in await asyncio.gather(*stops))
        assert len(core._sends)==len(core._stops)==1
        p.current=False
        successor=Peer();successor.core=core
        assert core.bind(IDENTITY,successor,REVISION,successor.send,lambda:successor.current,lambda:successor.raw,
                         lease_ms=100,freshness_ms=50)==Ok(None)
        grant=await core.acquire(IDENTITY,9,'manual',100);assert isinstance(grant,Ok)
        p.gate.set()
        await until(lambda:not core._sends and not core._stops)
        assert core.snapshot(IDENTITY)==Ok(('manual',grant.value))
        assert len(p.sent)==1 and len(successor.sent)==1
    asyncio.run(run())


@pytest.mark.parametrize('scenario',['early0','early3','early15','subset3','pregrant'])
def test_actual_native_stop_subset_and_before_first_grant(actual_authority_caller,sdk_binary,tmp_path,scenario):
    configuration_tests.test_actual_control_service_persistence_and_motor_barrier(sdk_binary,tmp_path)
    result=subprocess.run([str(actual_authority_caller),str(tmp_path/'configuration.json'),scenario],capture_output=True,text=True)
    assert result.returncode==0,result.stderr


def test_ack_only_stop_is_not_reset_or_takeover_proof():
    async def run():
        p=Peer();p.ack_only=True
        assert await p.core.stop(IDENTITY)==Ok(None)
        assert await p.core.begin_reset(IDENTITY)==Error(Code.TIMEOUT)
        assert p.core._peers[1].barrier is None and p.core._peers[1].stop_us is None
        await until(lambda:not p.core._stops and not p.core._sends)
        p.ack_only=False
        grant=await p.core.acquire(IDENTITY,7,'waypoint',100);assert isinstance(grant,Ok)
        p.ack_only=True
        assert await p.core.acquire(IDENTITY,8,'manual',100,takeover=True)==Error(Code.TIMEOUT)
        assert p.core.snapshot(IDENTITY)==Ok(('idle',None))
        assert len([r for r in p.sent if getattr(r,'action',None)=='acquire'])==1
    asyncio.run(run())


def test_pending_ordinary_stop_cannot_be_promoted_to_stopped_proof():
    async def run():
        p=Peer();p.respond=False;p.gate=asyncio.Event()
        operation=asyncio.create_task(p.core.stop(IDENTITY))
        while not p.sent:await asyncio.sleep(0)
        old_seq=p.seq
        assert await p.core.begin_reset(IDENTITY)==Error(Code.BUSY)
        p.core.receive(CommandResult(RequestMeta(IDENTITY,old_seq),0));p.gate.set()
        assert await operation==Ok(None)
        proof=asyncio.create_task(p.core.begin_reset(IDENTITY))
        while len(p.sent)<2:await asyncio.sleep(0)
        # Earlier normal STOP evidence is never relabelled as this proof request.
        old=p.health(p.sent[0],2);old=replace(old,metrics=tuple(Metric(m.id,old_seq if m.id==14 else m.value) for m in old.metrics))
        assert p.core.receive(old)==Ok(None)
        assert await proof==Error(Code.TIMEOUT)
        assert p.core._peers[1].barrier is None
    asyncio.run(run())


@pytest.mark.parametrize('features',[0,3,15])
@pytest.mark.parametrize('configured',[False,True])
def test_actual_host_stop_before_active_config_and_first_binding(tmp_path,monkeypatch,features,configured):
    if configured:monkeypatch.setattr(config_runtime,'snapshot_for',lambda _:configuration_tests.candidate_for(1))
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2',features))
        r,w,t=await connect(server)
        try:
            s=await finish_upgrade(server,r,w,features=features)
            assert not server.control.authority._peers
            command=ServiceCommand(s.key,'stop',1,{'action':'begin'})
            task=asyncio.create_task(server.control.service_command(command))
            await until(lambda:len(w.frames)==5 or task.done());assert not task.done()
            stop=w.frames[-1];assert feature_wire.decode_request(stop,V.identity,lambda _:True).opcode=='stop'
            r.feed_data(V.ack(8,stop.seq).encode());assert await task==Ok(None)
            assert not w.closed and s.connected and not s.ready and s.status=='paused'
            assert server.control.authority._peers[1].stop_us is None
            reset=ServiceCommand(s.key,'reset',2,{'action':'begin'})
            assert await server.control.service_command(reset)==Error(Code.NOT_READY)
        finally:r.feed_eof();await t;await server.close()
    asyncio.run(run())


@pytest.mark.parametrize('entry',['halt','stop'])
def test_actual_manual_stop_timeout_keeps_link_and_coalesces_drain(tmp_path,entry):
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2',15))
        r,w,t=await connect(server);gate=asyncio.Event()
        try:
            s=await finish_upgrade(server,r,w,features=15)
            async def admitted_drain():
                try:await gate.wait()
                except asyncio.CancelledError:await gate.wait()
            w.drain=admitted_drain
            if entry=='halt':result=await server.control.halt(server._control_handle(s));assert result==Error(Code.TIMEOUT)
            else:await server.control.stop([s.key])
            assert not w.closed and s.connected and s.status=='fault'
            core=server.control.authority;stop=w.frames[-1]
            assert stop.kind==5 and stop.payload[0]==2
            await asyncio.gather(*(server.control.stop([s.key]) for _ in range(40)))
            assert len(core._sends)==1 and not w.closed and len(w.frames)==5
            seq=7;start=time.monotonic()
            while time.monotonic()-start<3:
                seq+=1;payload=feature_wire.encode_measurement(7,bytes(45),SampleStamp(seq,seq*1000,Revision(0,0,bytes(32))))
                r.feed_data(V.frame(7,seq,payload).encode());await asyncio.sleep(.05)
            gate.set();await until(lambda:not core._sends and not core._stops)
            seq+=1;r.feed_data(V.ack(seq,stop.seq).encode());await asyncio.sleep(.01)
            assert not w.closed and s.connected and s.status=='fault' and core.snapshot(V.identity)==Ok(('idle',None))
            assert len(w.frames)==5
        finally:gate.set();r.feed_eof();await t;await server.close()
    asyncio.run(run())


def test_actual_old_stop_ack_and_halt_cannot_touch_reused_identity_successor(tmp_path):
    from test_negotiated_runtime import Writer,Session,Profile
    async def run():
        server=FleetServer(DEMO_TOKEN,capture_dir=tmp_path,protocol_options=PolicyOptions('prefer_v2',15))
        r,w,t=await connect(server);gate=asyncio.Event()
        try:
            s=await finish_upgrade(server,r,w,features=15);old=server._control_handle(s)
            async def admitted_drain():
                try:await gate.wait()
                except asyncio.CancelledError:await gate.wait()
            w.drain=admitted_drain
            assert await server.control.halt(old)==Error(Code.TIMEOUT)
            frame=w.frames[-1]
            successor=Session(1,10,Writer(),Profile(),3,'replacement','fake',1,0)
            server.registry.register(successor)
            core=server.control.authority
            assert core.bind(V.identity,successor.control,REVISION,
                lambda *args,**kwargs:None,lambda:True,lambda:None)==Ok(None)
            current=core._peers[1];current.mode='manual'
            assert await server.control.halt(old)==Error(Code.STALE)
            assert current.mode=='manual' and not successor.writer.closed
            r.feed_data(V.ack(8,frame.seq).encode());gate.set()
            await until(lambda:w.closed and not core._sends and not core._stops)
            assert core._peers[1] is current and current.mode=='manual'
            assert not successor.writer.closed and not successor.writer.frames
        finally:gate.set();r.feed_eof();await t;await server.close()
    asyncio.run(run())
