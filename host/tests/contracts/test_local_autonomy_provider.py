"""Real app/USB/network composition with synthetic owners, no local-safety proof."""
from pathlib import Path
import importlib.util
import shutil
import subprocess
import pytest

ROOT = Path(__file__).resolve().parents[3]


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


adapters = load('local_adapters', 'host/tests/foundation/test_firmware_adapters.py')
sdk = load('local_sdk', 'host/tests/foundation/test_native_network_binding.py')


def compile_cpp(build, files, sources, flags=()):
    build.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        path = build / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    compiler = shutil.which('clang++') or shutil.which('g++')
    assert compiler
    return subprocess.run([compiler, '-std=c++11', '-Wall', '-Wextra', '-Werror',
        '-Wno-unused-function', '-O1', '-g', '-fsanitize=address,undefined',
        '-fno-omit-frame-pointer', '-I', str(build), '-I', str(ROOT/'include'),
        '-I', str(ROOT/'src'), *flags, *map(str, sources), '-o', str(build/'test')],
        capture_output=True, text=True)


USB_OWNER = r'''
int starts=0,ticks=0,retireBindings=0;
protocol::Code startCode=protocol::Code::ok,bindCode=protocol::Code::ok;
bool malformed=false,reenter=false,retirePrebound=false;
namespace control {
protocol::Result startLocal(){++starts;if(reenter)usb::pollCommands();
 return malformed?protocol::Result{protocol::Code::ok,{"bad",3}}:protocol::Result{startCode};}
void serviceLocal(){++ticks;events.push_back("local-service");}
protocol::Result transportRetired(){return {protocol::Code::ok};}
}
protocol::Result fleetBindTransportRetirement(protocol::Result (*callback)()){
 assert(callback==control::transportRetired);++retireBindings;return {retirePrebound?protocol::Code::conflict:bindCode};
}
void input(const std::string &s){Serial.input=s;usb::pollCommands();}
int main(int argc,char **argv){
 assert(argc==2);std::string mode=argv[1];
 if(mode=="app" || mode=="app-usb-fail" || mode=="app-net-fail" || mode=="app-net-malformed" || mode=="app-usb-prebound" || mode=="app-net-prebound"){
#if defined(RRV2_CONTROL_LOCAL_API) && RRV2_CONTROL_LOCAL_API==1
  if(mode=="app-usb-prebound")assert(usb::bindLocalControl(control::startLocal).ok());
#endif
  if(mode=="app-net-prebound")retirePrebound=true;
  if(mode=="app-usb-fail")assert(usb::bindLocalControl(nullptr).code==protocol::Code::invalid);
  if(mode=="app-net-fail")bindCode=protocol::Code::busy;
  if(mode=="app-net-malformed")bindCode=static_cast<protocol::Code>(255);
  app::setup();assert(starts==0&&ticks==0);events.clear();Serial.writes.clear();app::loop();
#if defined(RRV2_CONTROL_LOCAL_API) && RRV2_CONTROL_LOCAL_API==1
  assert(retireBindings==1);
  if(mode=="app"){
   assert(ticks==1);auto n=events.size();assert(n>=3);
   assert(events[n-3]=="estimation-service"&&events[n-2]=="local-service"&&events[n-1]=="navigation-service");
   input("LOCAL START\n");assert(starts==1);
  } else {assert(ticks==0);input("LOCAL START\n");assert(starts==0);}
#else
  assert(retireBindings==0&&ticks==0);input("LOCAL START\n");assert(starts==0);
#endif
  input("LOCAL STOP\n");assert(events[events.size()-2]=="stop-motors"&&events.back()=="stop-session");
  dump();return 0;
 }
 if(mode=="late") {usb::pollCommands();assert(usb::bindLocalControl(control::startLocal).code==protocol::Code::conflict);}
 else if(mode=="badbind") {assert(usb::bindLocalControl(nullptr).code==protocol::Code::invalid);
  assert(usb::bindLocalControl(control::startLocal).code==protocol::Code::conflict);}
 else if(mode!="absent") {assert(usb::bindLocalControl(control::startLocal).ok());
  if(mode=="rebind")assert(usb::bindLocalControl(control::startLocal).code==protocol::Code::conflict);}
 if(mode=="errors") {
  for(auto code:{protocol::Code::unsupported,protocol::Code::busy,protocol::Code::not_ready,protocol::Code::failed}){
   startCode=code;input("LOCAL START\n");assert(events[events.size()-2]=="stop-motors"&&events.back()=="stop-session");}
  assert(starts==4);
 } else if(mode=="malformed"||mode=="reentrant") {
  malformed=mode=="malformed";reenter=mode=="reentrant";input("LOCAL START\n");
  malformed=reenter=false;input("LOCAL START\n");assert(starts==1);
 } else if(mode=="syntax") {
  input("LOCAL\nLOCAL START extra\nLOCAL STOP extra\nLOCAL START\t\nLOCAL START"+std::string(1,'\0')+"x\n");
  input("LOCAL "+std::string(100,'X')+"START\n");assert(starts==0);
  input("local start  \r\n");assert(starts==1);
 } else if(mode=="ota") {updating=true;input("LOCAL START\n");assert(starts==0);}
 else {input("LOCAL START\n");assert(starts==(mode=="ok"?1:0));}
 const int before=starts;input("LOCAL STOP\nMOT STOP\n");assert(starts==before);
 assert(events[events.size()-4]=="stop-motors"&&events[events.size()-3]=="stop-session");
 assert(events[events.size()-2]=="stop-motors"&&events.back()=="stop-session");dump();
}
'''


def usb_build(build, marker):
    header = f'#include "{ROOT / "include/control/service.h"}"\n#undef RRV2_CONTROL_LOCAL_API\n'
    if marker is not None:
        header += f'#define RRV2_CONTROL_LOCAL_API {marker}\n'
    header += 'namespace control { protocol::Result startLocal(); void serviceLocal(); protocol::Result transportRetired(); }\n'
    files = {'Arduino.h': adapters.ARDUINO, 'WiFi.h': adapters.WIFI,
        'Wire.h': adapters._fakes.WIRE.replace('struct TwoWire {','class TwoWire { public:'),
        'SparkFun_VL53L5CX_Library.h': adapters._fakes.SPARK,
        'board_config.h': adapters.BOARD, 'esp_system.h': adapters.RESET,
        'esp_timer.h':'#pragma once\n#include "Arduino.h"\ninline int64_t esp_timer_get_time(){return int64_t(nowMs)*1000;}\n',
        'esp_arduino_version.h': '#define ESP_ARDUINO_VERSION_MAJOR 2\n',
        'fleet_config.h': '#pragma once\n#define RRV2_OTA_PASSWORD ""\n',
        'control/service.h': '#pragma once\n'+header,
        'harness.cpp': adapters.HARNESS.split('int main(')[0]+USB_OWNER}
    result = compile_cpp(build, files, [ROOT/'src/protocol/usb.cpp', ROOT/'src/app/runtime.cpp',
        ROOT/'src/camera/camera_stream.cpp', build/'harness.cpp'],
        ['-DCAMERA_OV=0','-DVL53L5CX_NB_TARGET_PER_ZONE=1','-DRRV2_LOCAL_CUSTOM_OWNER'])
    return result


@pytest.fixture(scope='module', params=[None, '0', '1'])
def usb_binary(tmp_path_factory, request):
    build=tmp_path_factory.mktemp('local-usb')
    result=usb_build(build,request.param)
    assert result.returncode==0,result.stderr
    return build/'test',request.param


@pytest.mark.parametrize('mode',['app','app-usb-fail','app-net-fail','app-net-malformed','app-usb-prebound','app-net-prebound','absent',
    'badbind','late','rebind','ok','errors','syntax','malformed','reentrant','ota'])
def test_actual_usb_and_app(usb_binary,mode):
    binary,marker=usb_binary
    result=subprocess.run([str(binary),mode],check=True,capture_output=True,text=True)
    frames=adapters.frames(result.stdout)
    if mode.startswith('app'):
        assert frames[-1]==b'\x03ACK LOCAL STOP'
        assert (b'\x03ACK LOCAL START' in frames)==(marker=='1' and mode=='app')
    else:
        assert frames[-2:]==[b'\x03ACK LOCAL STOP',b'\x03ACK MOT STOP']
        if mode=='errors':
            assert frames[:4]==[f'\x03ERR LOCAL START code={c}'.encode() for c in [2,5,7,9]]
        if mode in ('malformed','reentrant'):
            assert frames[:2]==[b'\x03ERR LOCAL START code=1',b'\x03ERR LOCAL START code=9']
        if mode=='syntax':
            assert frames[:5]==[b'\x03ERR LOCAL takes START|STOP']*5
            assert frames[5:7]==[b'\x03ERR command line too long',b'\x03ACK LOCAL START']


@pytest.mark.parametrize('marker',['','2','-1','true','1u','1+0','(1)','01','"1"'])
def test_owner_declaration_is_exact_literal(tmp_path,marker):
    result=usb_build(tmp_path,marker)
    assert result.returncode!=0


NETWORK_OWNER=r'''
int notifications=0;protocol::Code retireCode=protocol::Code::ok;
bool badResult=false,reenterPoll=false,reenterBegin=false,explicitStop=false;
protocol::Result retired(){
 ++notifications;protocol::Identity identity{9,9,9};uint64_t generation=99;
 assert(!fleetCurrentSession(identity,generation)&&identity.robot_id==9&&generation==99);
 assert(sock<0&&!connectionGeneration&&!authenticated&&!guard.welcomed&&!fleetOwnsMotors());
 assert(!sensorsWanted&&!txSize&&!txSent&&!rxSize&&!actionsPending&&!drainBarrier);
 if(reenterPoll)poll();if(reenterBegin)fleetBegin(drive,stopCallback,speed,configure,features);if(explicitStop)fleetStopSession();
 return badResult?protocol::Result{protocol::Code::ok,{"bad",3}}:protocol::Result{retireCode};
}
int main(int argc,char **argv){
 assert(argc==2);std::string mode=argv[1];
 const bool bound=mode!="absent";
 if(mode=="badbind"){
  assert(fleetBindTransportRetirement(nullptr).code==protocol::Code::invalid);
  assert(fleetBindTransportRetirement(retired).code==protocol::Code::conflict);
 } else if(bound) {assert(fleetBindTransportRetirement(retired).ok());
  if(mode=="rebind")assert(fleetBindTransportRetirement(retired).code==protocol::Code::conflict);}
 if(mode=="connect-failure") {
  failConnect=true;fleetBegin(drive,stopCallback,speed,configure,protocol::FeatureHooks{});poll();
  assert(sock<0&&notifications==1&&!fake::stops);return 0;
 }
 start();
 if(mode=="latebind")assert(fleetBindTransportRetirement(retired).code==protocol::Code::conflict);
 if(mode=="handshake") {nowMs=handshakeAt+handshakeBudgetMs+1;poll();assert(sock<0&&notifications==1);return 0;}
 if(mode=="authenticated-stop") {
  welcome();const int n=fake::stops;feed(command(fleet::STOP,2));poll();
  assert(sock>=0&&fake::stops==n+1&&!notifications);return 0;
 }
 if(mode=="legacy-loss") {
  welcome();const int n=fake::stops;fake::recvEnd=true;poll();
  assert(sock<0&&notifications==1&&fake::stops==n);return 0;
 }
 upgrade();const uint64_t generation=connectionGeneration;
 protocol::Identity original;uint64_t serial=0;assert(fleetCurrentSession(original,serial)&&serial==generation);
 const int stops=fake::stops,drives=fake::drives;
 retireCode=mode=="error"?protocol::Code::failed:protocol::Code::ok;
 badResult=mode=="malformed";reenterPoll=mode=="reentrant";reenterBegin=mode=="restart";explicitStop=mode=="nested-stop";
 if(mode=="hard-stop")fleetStopSession();
 else if(mode=="ota")ArduinoOTA.startCallback();
 else if(mode=="auth") {feed(typed(fleet::COMMAND,10,false));poll();}
 else if(mode=="framing") {auto b=typed(fleet::COMMAND);b[0]='X';feed(b);poll();}
 else if(mode=="policy") {fake::badCapacity=true;poll();}
 else if(mode=="idle") {nowMs=lastPeerAt+fleet_deadlines::peer_silence_ms+1;poll();}
 else if(mode=="wifi") {WiFi.state=WL_DISCONNECTED;poll();}
 else if(mode=="send-error"||mode=="partial"||mode=="stall"){
  fleetSendLog("pending");nowMs+=30;
  if(mode=="partial"){fake::sendLimit=3;poll();assert(outgoing.sent>0);nowMs+=30;}
  if(mode=="stall"){fake::sendLimit=0;nowMs=sendProgressAt+fleet_deadlines::send_progress_ms+1;}
  else fake::sendError=true;
  poll();
 } else {fake::recvEnd=true;poll();}
 assert(sock<0&&!connectionGeneration&&fake::drives==drives);
 const bool hard=mode=="hard-stop"||mode=="ota"||mode=="auth"||mode=="framing"||mode=="policy";
 assert(notifications==(bound&&mode!="badbind"&&mode!="rebind"&&mode!="latebind"&&!hard?1:0));
 const bool stop=hard||mode=="absent"||mode=="badbind"||mode=="rebind"||mode=="latebind"||mode=="error"||mode=="malformed"||mode=="reentrant"||mode=="restart"||mode=="nested-stop";
 assert(stop?fake::stops>stops:fake::stops==stops);
 const int notified=notifications;disconnect();assert(notifications==notified);
 if(bound){const int n=fake::stops;fleetStopSession();assert(fake::stops==n+1&&notifications==notified);}
 if(mode=="reconnect"){
  fake::recvEnd=false;nowMs=retryAt;poll();assert(sock>=0&&connectionGeneration>generation);
  assert(notifications==1&&fake::drives==drives&&!fleetCurrentSession(original,serial));
 }
}
'''


@pytest.fixture(scope='module')
def network_binary(tmp_path_factory):
    build=tmp_path_factory.mktemp('local-network')
    prefix=(ROOT/'host/tests/foundation/native_network_binding.cpp').read_text().split('// BEGIN queue completion expectations:')[0]
    prefix=prefix.replace('extern "C" int test_connect(int,const struct sockaddr*,socklen_t) { return 0; }',
        'bool failConnect=false; extern "C" int test_connect(int,const struct sockaddr*,socklen_t) { if(failConnect){errno=ECONNREFUSED;return -1;}return 0; }')
    ota=sdk.OTA.replace('template<class T> void onStart(T) {}',
        'void (*startCallback)()=nullptr; template<class T> void onStart(T f) { startCallback=f; }')
    files={'Arduino.h':sdk.ARDUINO,'WiFi.h':sdk.WIFI,'ArduinoOTA.h':ota,'esp_wifi.h':sdk.ESP_WIFI,
        'fleet_config.h':sdk.CONFIG.replace('#define RRV2_OTA_PASSWORD ""','#define RRV2_OTA_PASSWORD "dummy-build-only"'),
        'lwip/sockets.h':sdk.SOCKETS,
        'esp_timer.h':'#include "Arduino.h"\ninline int64_t esp_timer_get_time(){return int64_t(nowMs)*1000;}\n',
        'esp_system.h':'#pragma once\nenum esp_reset_reason_t { ESP_RST_UNKNOWN, ESP_RST_POWERON, ESP_RST_EXT, ESP_RST_SW, ESP_RST_PANIC, ESP_RST_INT_WDT, ESP_RST_TASK_WDT, ESP_RST_WDT, ESP_RST_DEEPSLEEP, ESP_RST_BROWNOUT, ESP_RST_SDIO };\ninline esp_reset_reason_t esp_reset_reason(){return ESP_RST_POWERON;}\n',
        'freertos/FreeRTOS.h':'#pragma once\ninline bool xPortInIsrContext(){return false;}\n',
        'protocol/session.h':(ROOT/'host/tests/foundation/native_network_policy.h').read_text().replace('REAL_SESSION_HEADER',str(ROOT/'include/protocol/session.h')),
        'harness.cpp':prefix+NETWORK_OWNER}
    result=compile_cpp(build,files,[build/'harness.cpp',ROOT/'src/network/diagnostics.cpp'])
    assert result.returncode==0,result.stderr
    return build/'test'


@pytest.mark.parametrize('mode',['absent','badbind','rebind','latebind','connect-failure','handshake','authenticated-stop','legacy-loss','eof','idle','wifi','send-error','partial','stall',
    'error','malformed','reentrant','restart','nested-stop','hard-stop','ota','auth','framing','policy','reconnect'])
def test_actual_network_retirement(network_binary,mode):
    subprocess.run([str(network_binary),mode],check=True,capture_output=True,text=True)
