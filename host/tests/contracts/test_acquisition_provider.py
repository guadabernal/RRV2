"""Actual USB/app provider with explicit synthetic owner, not sensor-worker proof."""
from pathlib import Path
import importlib.util
import shutil
import subprocess
import pytest

ROOT=Path(__file__).resolve().parents[3]
spec=importlib.util.spec_from_file_location('acquisition_adapters',ROOT/'host/tests/foundation/test_firmware_adapters.py')
adapters=importlib.util.module_from_spec(spec);spec.loader.exec_module(adapters)

OWNER=r'''
#include <deque>
struct Command { uint64_t ordinal; std::string verb,args; };
std::deque<Command> commands;
std::deque<usb::SensorCommandReply> replies;
uint64_t ownerOrdinal=1;
unsigned submissions=0,takes=0;
protocol::Code admission=protocol::Code::ok;
bool malformedResult=false,reenter=false;
protocol::Result submit(const char *verb,const char *args) {
 assert(!criticalDepth());++submissions;
 if(reenter) usb::pollCommands();
 if(malformedResult)return {protocol::Code::ok,{"invalid",7}};
 if(admission!=protocol::Code::ok)return {admission};
 assert(commands.size()+replies.size()<4);
 assert(strlen(verb)+(args?strlen(args)+1:0)<=96);
 commands.push_back({ownerOrdinal++,verb,args?args:""});
 return {protocol::Code::ok};
}
bool take(usb::SensorCommandReply &out) {
 assert(!criticalDepth());++takes;
 if(replies.empty())return false;
 out=replies.front();replies.pop_front();return true;
}
namespace sensors {
protocol::Result submitUsbCommand(const char *v,const char *a){return submit(v,a);}
bool takeUsbReply(usb::SensorCommandReply &out){return take(out);}
}
void complete(bool success=true) {
 assert(!commands.empty());auto c=commands.front();commands.pop_front();
 usb::SensorCommandReply r;r.ordinal=c.ordinal;r.success=success;
 snprintf(r.text,sizeof(r.text),"%s %s %s",success?"ACK":"ERR",c.verb.c_str(),c.args.c_str());
 // Explicit synthetic applied/readback collaborator: real sensor owns validation.
 if(success&&c.verb=="FREQ")config.freq_hz=uint8_t(atoi(c.args.c_str()));
 replies.push_back(r);
}
void input(const std::string &line){Serial.input=line;usb::pollCommands();}
void noDriver(){for(auto &e:events)assert(e!="dance-stop"&&e!="dance-start"&&e.rfind("hold:",0)!=0);}
int main(int argc,char **argv){
 assert(argc==2);std::string mode=argv[1];usb::initializeLed();
 if(mode=="app") {
  app::setup();events.clear();Serial.writes.clear();input("TAG Mixed Case\n");
#if defined(RRV2_SENSOR_COMMAND_QUEUE_API) && RRV2_SENSOR_COMMAND_QUEUE_API==1
  assert(submissions==1&&commands.size()==1&&Serial.writes.empty());
  assert(commands.front().args=="Mixed Case");complete();usb::pollCommands();assert(Serial.writes.size()==1);
#else
  assert(submissions==0&&commands.empty()&&config.tag_len==10&&Serial.writes.size()==1);
#endif
  noDriver();return 0;
 }
 if(mode=="badbind"){
  assert(usb::bindSensorCommands({nullptr,take}).code==protocol::Code::invalid);
  assert(usb::bindSensorCommands({submit,take}).code==protocol::Code::conflict);
  input("FREQ 7\n");assert(submissions==0&&config.freq_hz==10);noDriver();dump();return 0;
 }
 assert(usb::bindSensorCommands({submit,take}).ok());
 assert(usb::bindSensorCommands({submit,take}).code==protocol::Code::conflict);
 if(mode=="delayed") {
  input("FREQ 7\nTAG Mixed Case\n");assert(Serial.writes.empty()&&config.freq_hz==10);
  assert(commands[0].verb=="FREQ"&&commands[0].args=="7"&&commands[1].args=="Mixed Case");
  input("PING\nCFG\n");assert(submissions==2&&config.freq_hz==10);
  complete();usb::pollCommands();assert(config.freq_hz==7);complete(false);usb::pollCommands();input("CFG\n");
 } else if(mode=="full") {
  input("TAG a\nTAG b\nTAG c\nTAG d\nTAG e\n");assert(submissions==4&&commands.size()==4&&Serial.writes.size()==1);
  for(int i=0;i<4;++i)complete();unsigned before=takes;usb::pollCommands();assert(takes-before==4);
  input("TAG f\n");assert(commands.front().ordinal==5);complete();usb::pollCommands();input("CFG\n");
 } else if(mode=="verbs") {
  for(auto v:{"SHARP","ORDER","MODE","INTEG","FREQ","RES","TAG","START","STOP","IMURST"}){
   input(std::string(v)+" invalid Mixed\n");assert(commands.size()==1&&commands.front().args=="invalid Mixed");
   complete(false);usb::pollCommands();
  }
  assert(submissions==10);input("MOT STOP\nENC\nLED OFF\n");assert(submissions==10);
 } else if(mode=="rejection") {
  for(auto c:{protocol::Code::full,protocol::Code::busy,protocol::Code::closed,protocol::Code::failed}){
   admission=c;input("FREQ 7\n");assert(commands.empty());
  }
  admission=protocol::Code::ok;input("FREQ 7\n");assert(commands.front().ordinal==1);complete();usb::pollCommands();input("CFG\n");
 } else if(mode=="exhaustion") {
  ownerOrdinal=UINT64_MAX;input("TAG final\nTAG rejected\n");assert(submissions==1&&commands.size()==1);
  complete();usb::pollCommands();input("TAG still-rejected\nCFG\n");assert(submissions==1&&replies.empty());
 } else if(mode=="result"||mode=="reentrant") {
  malformedResult=mode=="result";reenter=mode=="reentrant";
  input("FREQ 7\n");malformedResult=false;reenter=false;input("FREQ 8\nCFG\n");assert(submissions==1);
 } else if(mode=="maxline") {
  input("TAG "+std::string(92,'X')+"\n");assert(commands.front().args.size()==92);complete(false);usb::pollCommands();
  input("TAG "+std::string(93,'X')+"\nPING\n");assert(submissions==1);
 } else {
  if(mode!="unsolicited")input("TAG a\nTAG a\n");
  usb::SensorCommandReply r;r.ordinal=1;r.success=true;strcpy(r.text,"ACK TAG a");
  if(mode=="duplicate") {complete();usb::pollCommands();}
  else if(mode=="order")r.ordinal=2;
  else if(mode=="unterminated")memset(r.text,'a',sizeof(r.text));
  else if(mode=="prefix")strcpy(r.text,"ERR claimed success");
  else if(mode=="newline")strcpy(r.text,"ACK TAG a\nACK TAG b");
  else assert(mode=="unsolicited");
  replies.push_back(r);usb::pollCommands();unsigned before=submissions;
  input("FREQ 7\nCFG\n");assert(submissions==before&&config.freq_hz==10);
 }
 noDriver();assert(!criticalDepth());dump();
}
'''


def compile_provider(build, declaration=None, exhaustion=False, led=False, inherited=False):
    build.mkdir(exist_ok=True)
    spark=adapters._fakes.SPARK
    files={'Arduino.h':adapters.ARDUINO.replace('writes.emplace_back(p, p+n);','assert(!criticalDepth()); writes.emplace_back(p, p+n);'),
        'Wire.h':adapters._fakes.WIRE.replace('struct TwoWire {','class TwoWire { public:'),
        'SparkFun_VL53L5CX_Library.h':spark,'WiFi.h':adapters.WIFI,'board_config.h':adapters.BOARD,
        'esp_system.h':adapters.RESET,'esp_arduino_version.h':'#define ESP_ARDUINO_VERSION_MAJOR 2\n',
        'esp_timer.h':'#pragma once\n#include "Arduino.h"\ninline int64_t esp_timer_get_time(){return int64_t(nowMs)*1000;}\n',
        'fleet_config.h':'#pragma once\n#define RRV2_OTA_PASSWORD ""\n',
        'harness.cpp':adapters.HARNESS.split('int main(int argc, char **argv)')[0]+OWNER}
    if led:
        files['board_config.h']=adapters.BOARD.replace('#define LED_GATE_PIN -1','#define LED_GATE_PIN 1')
        files['esp_arduino_version.h']='#define ESP_ARDUINO_VERSION_MAJOR 3\n'
        files['Arduino.h']+=LED_SDK
        files['harness.cpp']=adapters.HARNESS.split('int main(int argc, char **argv)')[0]+OWNER.split('int main(int argc,char **argv)')[0]+LED_MAIN
    (build/'sensors').mkdir()
    selector=''
    if inherited:selector+='#undef RRV2_SENSOR_COMMAND_QUEUE_API\n#define RRV2_SENSOR_COMMAND_QUEUE_API 1\n'
    # Control every synthetic case after the real header, including absence.
    # A separate actual case deliberately preserves the real public declaration.
    if declaration!='actual':
        selector+='#undef RRV2_SENSOR_COMMAND_QUEUE_API\n'
        if declaration is not None:selector+='#define RRV2_SENSOR_COMMAND_QUEUE_API '+str(declaration)+'\n'
    files['sensors/service.h']=('#pragma once\n#include "'+str(ROOT/'include/sensors/service.h')+'"\n#include "protocol/usb.h"\n'+selector+
        'namespace sensors { protocol::Result submitUsbCommand(const char *,const char *); bool takeUsbReply(usb::SensorCommandReply &); }\n')
    for name,contents in files.items():(build/name).write_text(contents)
    usb=ROOT/'src/protocol/usb.cpp'
    if exhaustion:
        usb=build/'usb.cpp';usb.write_text((ROOT/'src/protocol/usb.cpp').read_text().replace('nextOrdinal = 1,','nextOrdinal = UINT64_MAX,'))
    binary=build/'provider'
    result=subprocess.run([shutil.which('clang++') or shutil.which('g++'),'-std=c++11','-Wall','-Wextra','-Werror','-Wno-unused-function',
        '-DCAMERA_OV=0','-DRRV2_ACQUISITION_CUSTOM_OWNER=1','-I',str(build),'-I',str(ROOT/'include'),'-I',str(ROOT/'src'),str(usb),str(ROOT/'src/app/runtime.cpp'),
        str(ROOT/'src/camera/camera_stream.cpp'),str(build/'harness.cpp'),'-o',str(binary)],capture_output=True,text=True)
    return result,binary


@pytest.fixture(scope='module')
def provider(tmp_path_factory):
    result,binary=compile_provider(tmp_path_factory.mktemp('acquisition-provider'))
    assert result.returncode==0,result.stderr
    return binary


def run(binary,mode):
    result=subprocess.run([str(binary),mode],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    return adapters.frames(result.stdout)


@pytest.mark.parametrize('mode',['delayed','full','verbs','rejection','badbind','result','reentrant','maxline',
                                 'unsolicited','duplicate','order','unterminated','prefix','newline'])
def test_actual_usb_synthetic_owner_admission_and_completion(provider,mode):
    frames=run(provider,mode)
    if mode=='delayed':
        assert frames[:2][0]==b'\x03ACK PONG' and b'freq=10' in frames[1] and b'cmd_seq=2' in frames[1]
        assert frames[2:4]==[b'\x03ACK FREQ 7',b'\x03ERR TAG Mixed Case']
        assert b'freq=7' in frames[-1] and b'cmd_seq=4' in frames[-1]
    elif mode=='full':
        assert frames[0]==b'\x03ERR sensor command queue full'
        assert frames[1:6]==[b'\x03ACK TAG '+x for x in (b'a',b'b',b'c',b'd',b'f')]
        assert b'cmd_seq=6' in frames[-1]
    elif mode in ('unsolicited','order','unterminated','prefix','newline','result','reentrant'):
        assert not any(f.startswith(b'\x03ACK TAG') or f.startswith(b'\x03ACK FREQ') for f in frames)
        assert b'cmd_seq=1' in frames[-1]
    elif mode=='duplicate':
        assert frames.count(b'\x03ACK TAG a')==1 and b'cmd_seq=2' in frames[-1]
    elif mode=='rejection':
        assert frames[:4]==[b'\x03ERR sensor command not admitted']*4
        assert frames[4]==b'\x03ACK FREQ 7' and b'cmd_seq=2' in frames[-1]
    elif mode=='maxline':assert frames[-2:]==[b'\x03ERR command line too long',b'\x03ACK PONG']


@pytest.mark.parametrize('declaration',[None,0,1,'true','false',-1,2,'1.0','unknown','1U'])
def test_actual_app_uses_strict_public_sensor_declaration(tmp_path,declaration):
    result,binary=compile_provider(tmp_path,declaration)
    if declaration in (None,0,1) and type(declaration) in (int,type(None)):
        assert result.returncode==0,result.stderr
        run(binary,'app')
    else:assert result.returncode!=0


def test_exhausted_admission_still_drains_final_reserved_completion(tmp_path):
    result,binary=compile_provider(tmp_path,exhaustion=True)
    assert result.returncode==0,result.stderr
    frames=run(binary,'exhaustion')
    assert frames[:3]==[b'\x03ERR sensor command ordinals exhausted',b'\x03ACK TAG final',b'\x03ERR sensor command ordinals exhausted']
    assert b'cmd_seq=2' in frames[-1]


LED_SDK=r'''
#include <atomic>
#include <thread>
inline bool &ledFails(){static bool v=false;return v;}
inline int &physicalWrites(){static int v=0;return v;}
inline bool ledcAttach(int,int,int){assert(!criticalDepth());return true;}
inline bool ledcWrite(int,uint8_t){assert(!criticalDepth());++physicalWrites();return !ledFails();}
inline void ledcDetach(int){assert(!criticalDepth());}
'''
LED_MAIN=r'''
#include <type_traits>
static_assert(std::is_same<decltype(&usb::commandedLedDuty),uint8_t (*)()>::value,"public duty ABI");
void auxiliaryReads(uint8_t expected){
 const auto priorEvents=events;const auto priorFrames=Serial.writes;
 unsigned char mirror[sizeof(config)];memcpy(mirror,&config,sizeof(config));
 const auto time=nowMs;const int writes=physicalWrites();
 // Actual caller thread reads only the synchronized cache; no loop mirror read.
 std::thread worker([&]{for(int i=0;i<1000;++i){assert(usb::commandedLedDuty()==expected);assert(!criticalDepth());}});
 worker.join();
 assert(events==priorEvents&&Serial.writes==priorFrames&&physicalWrites()==writes);
 assert(memcmp(mirror,&config,sizeof(config))==0&&nowMs==time&&!criticalDepth());
}
void auxiliary(bool bound){
 auxiliaryReads(255);
 input("LED ON\nLED BLINK 1\n");
 int writes=physicalWrites();auxiliaryReads(255);
 usb::pollCommands();assert(physicalWrites()==writes); // no auxiliary blink request
 uint8_t state,transition,duty;
 usb::captureFrameLed(state,transition,duty);
 assert(state==1&&transition==1&&duty==255); // original transition survives reads
 assert(physicalWrites()==writes+(bound?0:1));
 auxiliaryReads(255);
 usb::pollCommands();assert(physicalWrites()==writes+1); // bound request survives reads
 auxiliaryReads(255);
 usb::pollCommands();assert(physicalWrites()==writes+1); // reads never add a request
 usb::captureFrameLed(state,transition,duty);
 assert(state==0&&transition==1&&duty==255);
 input("LED BLINK 0\nLED OFF\nLED DUTY 255\n");
 auxiliaryReads(255);usb::captureFrameLed(state,transition,duty);assert(state==0&&duty==255);
 // Retained primary triple and auxiliary frame byte cannot change after capture.
 const uint8_t retainedA[]={state,transition,duty};
 const uint8_t retainedB[]={0,0,usb::commandedLedDuty()};
 input("LED DUTY 17\n");auxiliaryReads(17);
 usb::captureFrameLed(state,transition,duty);assert(state==0&&transition==0&&duty==17);
 assert(retainedA[0]==0&&retainedA[2]==255);
 assert(retainedB[0]==0&&retainedB[1]==0&&retainedB[2]==255);
}
int main(int argc,char **argv){
 assert(argc==2);std::string mode=argv[1];bool bound=mode=="bound"||mode=="auxiliary-bound";
 assert(usb::commandedLedDuty()==255);usb::initializeLed();
 if(bound)assert(usb::bindSensorCommands({submit,take}).ok());
 if(mode=="auxiliary-bound"||mode=="auxiliary-legacy"){auxiliary(bound);return 0;}
 input("LED OFF\nLED DUTY 255\nLED BLINK 1\n");Serial.writes.clear();events.clear();int writes=physicalWrites();
 uint8_t state=9,transition=9,duty=0;
 usb::captureFrameLed(state,transition,duty);assert(duty==255);
 assert(state==0&&transition==0);
 if(!bound){assert(physicalWrites()==writes+1);usb::captureFrameLed(state,transition);assert(state==1&&transition==1);return 0;}
 assert(physicalWrites()==writes&&Serial.writes.empty()&&events.empty());
 for(int i=0;i<1000;++i){usb::captureFrameLed(state,transition);assert(state==0&&transition==0);}
 usb::pollCommands();assert(physicalWrites()==writes+1);
 usb::captureFrameLed(state,transition);assert(state==1&&transition==1);
 usb::captureFrameLed(state,transition);assert(state==1&&transition==0);
 uint8_t retainedState=state,retainedTransition=transition,retainedDuty=duty;
 input("LED DUTY 17\n");usb::captureFrameLed(state,transition,duty);assert(duty==17);
 assert(retainedState==1&&retainedTransition==0&&retainedDuty==255);
 // Restore while disabling blink; no requested duty can rewrite retained capture.
 input("LED BLINK 0\nLED DUTY 255\nLED BLINK 1\n");
 usb::captureFrameLed(state,transition,duty);assert(state==0&&duty==255);
 writes=physicalWrites();
 // A main command cancels pending toggle intent before the next loop pump.
 input("LED BLINK 0\n");assert(physicalWrites()==writes);
 usb::captureFrameLed(state,transition,duty);assert(state==0&&duty==255);
 input("LED BLINK 1\n");usb::captureFrameLed(state,transition);ledFails()=true;
 Serial.writes.clear();events.clear();usb::pollCommands();
 assert(!config.led_blink&&!config.led_on&&!events.empty());
 usb::captureFrameLed(state,transition);assert(state==0);
 // Interleave actual capture calls with loop commands under the tiny cache lock.
 ledFails()=false;std::atomic<bool> stop(false);
 std::thread worker([&]{while(!stop.load()){uint8_t a,b,d;usb::captureFrameLed(a,b,d);assert(a<=1&&b<=1&&(d==17||d==255));const auto auxiliaryDuty=usb::commandedLedDuty();assert(auxiliaryDuty==17||auxiliaryDuty==255);assert(!criticalDepth());}});
 for(int i=0;i<1000;++i)input("LED DUTY 17\nLED OFF\n");
 stop=true;worker.join();assert(!criticalDepth());
}
'''


@pytest.mark.parametrize('mode',['legacy','bound'])
def test_capture_led_cache_before_blink_and_main_failure_reporting(tmp_path,mode):
    result,binary=compile_provider(tmp_path,led=True)
    assert result.returncode==0,result.stderr
    run(binary,mode)


@pytest.mark.parametrize('mode',['auxiliary-legacy','auxiliary-bound'])
def test_auxiliary_duty_reads_preserve_primary_transition_and_blink(tmp_path,mode):
    result,binary=compile_provider(tmp_path,led=True)
    assert result.returncode==0,result.stderr
    run(binary,mode)


@pytest.mark.parametrize('declaration',[None,0,1,'true',2,-1,'1.0','unknown','1U'])
def test_acquisition_fixture_strict_declarations_and_timeout_branches(tmp_path,declaration):
    source=tmp_path/'selector.cpp'
    prefix='' if declaration is None else '#define RRV2_SENSOR_COMMAND_QUEUE_API '+str(declaration)+'\n'
    source.write_text('#include <cassert>\n#include <cstdint>\n'+prefix+adapters._fakes.ACQUISITION_EXPECTATIONS+
        '\nint main(){assertLiveOwnerTimeout(0,true,true,true,false);assertLiveOwnerTimeout(1,false,false,false,false);assertImuDelivery(0,32,true,false);assertImuDelivery(1,35,false,true);}')
    binary=tmp_path/'selector'
    result=subprocess.run([shutil.which('clang++') or shutil.which('g++'),'-std=c++11',str(source),'-o',str(binary)],capture_output=True,text=True)
    if declaration in (None,0,1) and type(declaration) in (int,type(None)):
        assert result.returncode==0,result.stderr;subprocess.run([str(binary)],check=True)
    else:assert result.returncode!=0


@pytest.mark.parametrize('facts',['true,false,false,false','false,true,false,false','false,false,true,false','false,false,false,true'])
def test_worker_timeout_expectation_rejects_kill_reinit_or_success(tmp_path,facts):
    source=tmp_path/'reject.cpp';source.write_text('#include <cassert>\n#include <cstdint>\n'+adapters._fakes.ACQUISITION_EXPECTATIONS+
        '\nint main(){assertLiveOwnerTimeout(1,'+facts+');}')
    binary=tmp_path/'reject'
    subprocess.run([shutil.which('clang++') or shutil.which('g++'),'-std=c++11',str(source),'-o',str(binary)],check=True)
    assert subprocess.run([str(binary)],capture_output=True).returncode!=0


def test_sdk_copies_bounded_queue_and_steps_actual_task_stack(tmp_path):
    (tmp_path/'Arduino.h').write_text(adapters._fakes.ARDUINO)
    source=tmp_path/'scheduler.cpp';source.write_text(r'''
#include "Arduino.h"
uint32_t nowMs=1;std::vector<std::string> events;SerialType Serial;void (*taskFn)(void *)=nullptr;
int calls=0;void worker(void *){int local=0;for(;;){assert(fake::current());calls=++local;vTaskDelay(1);}}
int main(){
 auto q=xQueueCreate(4,sizeof(int));int value=7,out=0;
 for(int i=0;i<4;++i){value=i;assert(xQueueSend(q,&value,0));}value=99;assert(!xQueueSend(q,&value,0));
 for(int i=0;i<4;++i){assert(xQueueReceive(q,&out,0)&&out==i);}assert(!xQueueReceive(q,&out,0));
 TaskHandle_t task;assert(xTaskCreatePinnedToCore(worker,"test",8192,nullptr,1,&task,1)==pdPASS);
 assert(calls==0);fake::step();assert(calls==1);fake::step(3);assert(calls==4);
 assert(events==std::vector<std::string>{"task"});
}
''')
    binary=tmp_path/'scheduler'
    result=subprocess.run([shutil.which('clang++') or shutil.which('g++'),'-std=c++11','-pthread','-I',str(tmp_path),str(source),'-o',str(binary)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    subprocess.run([str(binary)],check=True,timeout=10)


@pytest.mark.parametrize('facts',['32,true,false','35,true,true','35,false,false','0,false,true'])
def test_worker_imu_expectation_rejects_stale_or_unproven_delivery(tmp_path,facts):
    source=tmp_path/'reject.cpp';source.write_text('#include <cassert>\n#include <cstdint>\n'+adapters._fakes.ACQUISITION_EXPECTATIONS+
        '\nint main(){assertImuDelivery(1,'+facts+');}')
    binary=tmp_path/'reject'
    subprocess.run([shutil.which('clang++') or shutil.which('g++'),'-std=c++11',str(source),'-o',str(binary)],check=True)
    assert subprocess.run([str(binary)],capture_output=True).returncode!=0


@pytest.mark.parametrize('declaration',[None,0,1])
def test_controlled_app_declaration_after_future_real_header(tmp_path,declaration):
    result,binary=compile_provider(tmp_path,declaration,inherited=True)
    assert result.returncode==0,result.stderr
    run(binary,'app')


def test_actual_app_preserves_real_public_header_declaration(tmp_path):
    result,binary=compile_provider(tmp_path,'actual')
    assert result.returncode==0,result.stderr
    run(binary,'app')


def test_not_ready_is_installed_before_worker_start_can_acquire(tmp_path):
    source=tmp_path/'order.cpp';source.write_text('#include <cassert>\n#include <cstdint>\n#include <vector>\n'+adapters._fakes.ACQUISITION_EXPECTATIONS+r'''
int main(){
 for(int version:{0,1}){
  bool ready=true;unsigned emissions=0;std::vector<int> order;
  prepareNoReadyAcquisition(version,[&]{ready=false;order.push_back(1);},[&]{
   order.push_back(2);if(version==1&&ready)++emissions;
  });
  assert(emissions==0&&!ready);
  assert(order==(version==0?std::vector<int>{2,1}:std::vector<int>{1,2}));
 }
}
''')
    binary=tmp_path/'order'
    subprocess.run([shutil.which('clang++') or shutil.which('g++'),'-std=c++11',str(source),'-o',str(binary)],check=True)
    subprocess.run([str(binary)],check=True)


def test_shared_sensor_fake_integration_setter_signature_and_readback(tmp_path):
    for name,text in {'Arduino.h':adapters._fakes.ARDUINO,'Wire.h':adapters._fakes.WIRE,
                      'SparkFun_VL53L5CX_Library.h':adapters._fakes.SPARK}.items():
        (tmp_path/name).write_text(text)
    source=tmp_path/'setter.cpp';source.write_text(r'''
#include "SparkFun_VL53L5CX_Library.h"
#include <type_traits>
uint32_t nowMs=0;std::vector<std::string> events;SerialType Serial;TwoWire Wire,Wire1;void (*taskFn)(void *)=nullptr;
static_assert(std::is_same<decltype(&SparkFun_VL53L5CX::setIntegrationTime),bool (SparkFun_VL53L5CX::*)(uint32_t)>::value,"SDK signature");
int main(){SparkFun_VL53L5CX sensor;assert(sensor.getIntegrationTime()==5);assert(sensor.setIntegrationTime(23));assert(sensor.getIntegrationTime()==23);}
''')
    binary=tmp_path/'setter'
    subprocess.run([shutil.which('clang++') or shutil.which('g++'),'-std=c++11','-I',str(tmp_path),str(source),'-o',str(binary)],check=True)
    subprocess.run([str(binary)],check=True)


@pytest.fixture(scope='module')
def imu_diagnostic_fake_binary(tmp_path_factory):
    # Existing actual-source fixture and public header; no unmerged sensor owner.
    source=adapters._fakes.HARNESS.replace('int main(int argc,char **argv)',
                                          'int legacy_main(int argc,char **argv)')+r'''
static_assert(std::is_same<decltype(&imu::hold),void (*)(int)>::value,"public hold ABI");
static_assert(std::is_same<decltype(&imu::intLevel),int (*)()>::value,"public INT ABI");
void observe(void *){
 assert(imu::intLevel()==1);
 imu::hold(0);imu::hold(1);imu::hold(-1);
 assert(imu::intLevel()==1);
 imuIntLevel=0;assert(imu::intLevel()==0);
 imuIntLevel=-1;assert(imu::intLevel()==-1);
}
int main(int argc,char **argv){
 assert(argc==2);nowMs=321;imuOnline=true;
 imu::Sample sample;sample.seq=91;sample.ms=123;sample.accuracy=2;sample.q[0]=.5f;imuSamples.push_back(sample);
 bool worker=std::string(argv[1])=="worker";
 if(worker){TaskHandle_t handle;xTaskCreatePinnedToCore(observe,"diagnostic",8192,nullptr,1,&handle,1);events.clear();}
 size_t tasks=fake::tasks().size(),queues=fake::queues().size();
 if(worker)fake::step();else observe(nullptr);
 assert((events==std::vector<std::string>{"hold:0","hold:1","hold:-1"}));
 assert(nowMs==321&&imuOnline&&imuSamples.size()==1);
 assert(imuSamples[0].seq==91&&imuSamples[0].ms==123&&imuSamples[0].accuracy==2&&imuSamples[0].q[0]==.5f);
 assert(samples.empty()&&positions.empty()&&assignments==0&&banners==0&&sensorFleetFake==nullptr);
 assert(fake::tasks().size()==tasks&&fake::queues().size()==queues);
 assert(!criticalDepth());
}
'''
    return adapters._fakes.compile_native(tmp_path_factory.mktemp('imu-diagnostic-fake'),
        'imu_diagnostics',source,'src/sensors/service.cpp',[])


@pytest.mark.parametrize('caller',['loop','worker'])
def test_existing_imu_diagnostics_fake_signatures_observations_and_no_effects(imu_diagnostic_fake_binary,caller):
    subprocess.run([str(imu_diagnostic_fake_binary),caller],check=True,timeout=10)


@pytest.mark.parametrize('caller',['loop','worker'])
def test_sensor_usb_fake_duty_accessor_matches_capture_without_effects(tmp_path,caller):
    source=adapters._fakes.HARNESS.replace('int main(int argc,char **argv)',
                                          'int legacy_main(int argc,char **argv)')+r'''
static_assert(std::is_same<decltype(&usb::commandedLedDuty),uint8_t (*)()>::value,"public duty ABI");
void auxiliaryObservation(void *){
 for(int i=0;i<100;++i)assert(usb::commandedLedDuty()==capturedLedDuty);
}
int main(int argc,char **argv){
 assert(argc==2);assert(usb::commandedLedDuty()==255);
 const bool worker=std::string(argv[1])=="worker";
 for(uint8_t expected:{uint8_t(255),uint8_t(17),uint8_t(0)}){
  capturedLedDuty=expected;nowMs=123;
  if(worker){TaskHandle_t h;xTaskCreatePinnedToCore(auxiliaryObservation,"observe",8192,nullptr,1,&h,1);}
  events.clear();auto tasks=fake::tasks().size(),queues=fake::queues().size();
  if(worker)fake::step();else auxiliaryObservation(nullptr);
  assert(events.empty()&&nowMs==123&&samples.empty()&&positions.empty());
  assert(fake::tasks().size()==tasks&&fake::queues().size()==queues&&!criticalDepth());
  uint8_t state,transition,duty;usb::captureFrameLed(state,transition,duty);
  assert(state==1&&transition==1&&duty==expected&&events==std::vector<std::string>{"led"});
 }
}
'''
    binary=adapters._fakes.compile_native(tmp_path,'auxiliary_duty',source,'src/sensors/service.cpp',[])
    subprocess.run([str(binary),caller],check=True,timeout=10)
