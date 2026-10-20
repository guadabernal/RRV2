"""Applied acquisition configuration: real projection/arbiter/worker, fake hardware."""
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[3]


def module(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


@pytest.fixture(scope='module')
def projection_binary(tmp_path_factory):
    baseline = module('configuration_baseline', 'host/tests/control/test_config_activation.py')
    binary = baseline.sdk_binary.__wrapped__(tmp_path_factory)
    build = binary.parent
    original = (ROOT / 'host/tests/control/config_harness.cpp').read_text().replace('int main(', 'int historical_main(').replace('std::cout<<mode<<" passed\\n";', 'std::cout<<mode<<" passed\\n";return 0;')
    source = build / 'projection.cpp'
    source.write_text(original + '\n#include "' + str(ROOT / 'src/control/service.cpp') + '"\n' + r'''
#include <iomanip>
int main(int argc,char **argv){
 if(argc==4){
  std::ifstream file(argv[2],std::ios::binary);std::string raw((std::istreambuf_iterator<char>(file)),{});
  std::string variant=argv[3];const bool cam=variant=="rrv2_cam",plus=variant=="rrv2"||variant=="rrv2_wt901";
  Build build={argv[3],"synthetic-v1","synthetic-build-only","synthetic-build-only",plus?(variant=="rrv2"?"bno085":"wt901"):"none",cam?"ov3660":"none",plus?16777216u:8388608u,plus?0u:8388608u,65536,plus?0u:1048576u};
  DocumentValidation validation(build);Snapshot copy={};copy.robot_id=1;copy.revision={3,1,{}};
  assert(raw.size()<=sizeof(copy.canonical));copy.size=raw.size();memcpy(copy.canonical,raw.data(),raw.size());
  assert(validation.digest(copy.canonical,copy.size,copy.revision.active_hash));LocalConfig out;out.robot_id=456;
  const auto result=validation.project(copy,out);std::cout<<unsigned(result.code)<<"\n";
  if(!result.ok()){assert(out.robot_id==456);return 0;}
  std::cout<<std::setprecision(17)<<out.robot_id<<" "<<out.track_width_m<<" "<<out.tof_hz<<" "<<out.local_grid_bytes<<" "<<out.obstacle_freshness_ms<<" "<<out.swap_sides<<"\n";
  for(auto &w:out.wheels)std::cout<<w.diameter_m<<" "<<w.counts_per_rev<<" "<<int(w.encoder_sign)<<"\n";
  for(unsigned i=0;i<out.tof_count;++i){const auto &t=out.tof[i];
   std::cout<<unsigned(t.sensor_id)<<" "<<t.revision<<" "<<unsigned(t.rows)<<" "<<unsigned(t.columns)<<" "<<unsigned(t.exclude_bottom_rows)<<" "<<t.horizontal_is_row<<" "<<int(t.horizontal_sign)<<" "<<int(t.vertical_sign);
   for(double v:t.translation_m)std::cout<<" "<<v;for(double v:t.rotation_xyzw)std::cout<<" "<<v;
   std::cout<<" "<<t.horizontal_fov_rad<<" "<<t.vertical_fov_rad<<" "<<t.min_range_m<<" "<<t.max_range_m<<" "<<t.range_scale<<" "<<t.range_offset_m<<"\n";
  }return 0;
 }
 assert(argc==2);LocalConfig absent;absent.robot_id=456;
 assert(control::readLocalConfig(absent).code==Code::not_ready&&absent.robot_id==456);
 assert(sdkTest("service",argv[1])==0);
 LocalConfig actual;assert(control::readLocalConfig(actual).ok());
 assert(actual.robot_id==1&&actual.tof_count==3&&actual.tof[0].sensor_id==0&&actual.tof[2].sensor_id==2);
 assert(actual.wheels[0].diameter_m==0.065&&actual.wheels[1].counts_per_rev==1440);
 assert(actual.tof[0].rotation_xyzw[2]==0.21643961393810288&&actual.tof[0].rows==8);
 LocalConfig repeated;assert(control::readLocalConfig(repeated).ok()&&equal(actual,repeated));
 // Production project validates full document plus its digest, failure unchanged.
 Snapshot copy=*control::activeConfiguration();DocumentValidation validation(control::configuration::buildFacts());
 LocalConfig sentinel;sentinel.robot_id=456;
 copy.revision.active_hash.bytes[0]^=1;assert(validation.project(copy,sentinel).code==Code::invalid&&sentinel.robot_id==456);
 copy=*control::activeConfiguration();copy.canonical[0]='[';
 assert(!validation.project(copy,sentinel).ok()&&sentinel.robot_id==456);
 ResetBarrier barrier={};assert(control::beginReset(barrier).ok());assert(control::validateReset(barrier).ok());
 assert(control::finishReset(barrier,actual.revision).ok());assert(!control::validateReset(barrier).ok());
 assert(control::readLocalConfig(repeated).ok()&&equal(actual,repeated));
 return 0;
}
''')
    command = [shutil.which('clang++') or shutil.which('g++'), '-std=c++11', '-Wall', '-Wextra', '-Werror',
               '-Wno-deprecated-declarations', '-fsanitize=address,undefined', '-fno-omit-frame-pointer',
               '-DRRV2_CONFIG_SDK_TEST', '-I', str(build), '-I', str(ROOT / 'include')]
    command += [str(ROOT / 'src/control' / s) for s in
                ['configuration.cpp', 'config_validation.cpp', 'config_storage.cpp', 'motors.cpp', 'arbiter.cpp', 'build_facts.cpp']]
    target = build / 'projection'
    command += [str(source), str(build / 'network_stub.cpp')]
    if sys.platform != 'darwin':
        command += ['-lcrypto']
    result = subprocess.run(command + ['-o', str(target)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return target, binary, baseline


def test_actual_control_projection_and_proof(projection_binary, tmp_path):
    target, baseline_binary, baseline = projection_binary
    baseline.test_actual_control_service_persistence_and_motor_barrier(baseline_binary, tmp_path)
    result = subprocess.run([str(target), str(tmp_path / 'configuration.json')], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize('variant,build', [('plus-bno085', 'rrv2'), ('plus-wt901', 'rrv2_wt901'),
                                         ('cam', 'rrv2_cam'), ('cam-nocam', 'rrv2_cam_nocam')])
def test_exact_detached_geometry(projection_binary, tmp_path, variant, build):
    target, _, baseline = projection_binary
    value = baseline.document(variant)
    value['calibration']['drive']['left'].update(diameter_m=0.06512345678901234, encoder_sign=-1)
    tof = [v for v in value['calibration']['sensors'] if v['kind'] == 'tof']
    tof[1]['tof'].update(rows=4, columns=4, exclude_bottom_rows=1, horizontal_axis='column', horizontal_sign=-1,
                         range_scale=1.0123456789012345, range_offset_m=-0.00234567890123456)
    tof[1]['revision'] = 9
    value['calibration']['sensors'].reverse()
    path = tmp_path / 'geometry.json'
    path.write_bytes(baseline.canonical_bytes(value))
    result = subprocess.run([str(target), 'project', str(path), build], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    rows = [[float(n) for n in row.split()] for row in result.stdout.splitlines()]
    assert rows[0] == [0]
    drive, policy = value['calibration']['drive'], value['policy']
    assert rows[1] == [1, drive['track_width_m'], policy['streams']['tof_hz'], policy['memory']['local_grid_bytes'],
                       policy['motion']['obstacle_freshness_ms'], 0]
    for actual, side in zip(rows[2:4], ['left', 'right']):
        assert actual == [drive[side][key] for key in ['diameter_m', 'counts_per_rev', 'encoder_sign']]
    assert len(rows[4:]) == len(tof)
    for actual, sensor in zip(rows[4:], sorted(tof, key=lambda v: v['id'])):
        model, transform = sensor['tof'], sensor['base_from_sensor']
        assert actual == [ord(sensor['id']) - ord('A'), sensor['revision'], model['rows'], model['columns'],
                          model['exclude_bottom_rows'], int(model['horizontal_axis'] == 'row'),
                          model['horizontal_sign'], model['vertical_sign'], *transform['translation_m'],
                          *transform['rotation_xyzw'], *[model[k] for k in ['horizontal_fov_rad', 'vertical_fov_rad',
                          'min_range_m', 'max_range_m', 'range_scale', 'range_offset_m']]]


@pytest.mark.parametrize('change', [lambda d: d.pop('calibration'),
    lambda d: d['calibration']['drive'].update(swap_sides=True),
    lambda d: d['calibration']['sensors'][0]['evidence'].update(status='unvalidated'),
    lambda d: d['calibration']['sensors'][0]['base_from_sensor'].update(rotation_xyzw=[0, 0, 0, 0]),
    lambda d: d['compiled'].update(pin_map_revision='unrelated'),
    lambda d: d['calibration'].update(revision=2)])
def test_projection_rejection_unchanged(projection_binary, tmp_path, change):
    target, _, baseline = projection_binary
    value = baseline.document('plus-bno085'); change(value)
    path = tmp_path / 'invalid.json'; path.write_bytes(baseline.canonical_bytes(value))
    result = subprocess.run([str(target), 'project', str(path), 'rrv2'], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert int(result.stdout) in (1, 2)


@pytest.fixture(scope='module')
def application_binary(tmp_path_factory):
    sdk = module('application_sdk', 'host/tests/foundation/test_sensor_extraction.py')
    # Accepted SDK external mode requires the four explicit control definitions
    # below. The canonical sensorFleetFake alias needs no local source rewrite.
    sdk.HARNESS = sdk.HARNESS.replace('int main(', 'int historical_main(')
    sdk.HARNESS = sdk.HARNESS.replace('std::cout<<scenario<<" passed\\n";', 'std::cout<<scenario<<" passed\\n";return 0;')
    sdk.SPARK = sdk.SPARK.replace('struct SparkFun_VL53L5CX {', 'extern void checkDriver(); extern bool holdConfig,failConfig; extern int failReadbackSlot,failSetterSlot,wrongReadbackSlot;\nstruct SparkFun_VL53L5CX {')
    sdk.SPARK = sdk.SPARK.replace('void record(const char *action) {', 'void record(const char *action) { checkDriver();')
    sdk.SPARK = sdk.SPARK.replace('resolution=v; return true;', 'checkDriver();resolution=v;return !failConfig;')
    sdk.SPARK = sdk.SPARK.replace('frequency=v; return true;', 'checkDriver();while(holdConfig)fake::yield();frequency=v;return !failConfig&&id!=failSetterSlot;')
    sdk.SPARK = sdk.SPARK.replace('return frequency;', 'checkDriver();return (failConfig||id==failReadbackSlot)?0:(id==wrongReadbackSlot?frequency+1:frequency);')
    source = sdk.HARNESS + r'''
#include "control/arbiter.h"
#include "control/service.h"
bool holdConfig=false,failConfig=false;int failReadbackSlot=-1,failSetterSlot=-1,wrongReadbackSlot=-1;
static control::configuration::LocalConfig activeConfig;
static control::Arbiter authority;
static bool activeAvailable=true;
static unsigned finishes=0;
namespace control {
 protocol::Result readLocalConfig(configuration::LocalConfig &out){assert(!fake::current());if(!activeAvailable)return {protocol::Code::not_ready};out=activeConfig;return {protocol::Code::ok};}
 bool readRevision(protocol::Revision &out){assert(!fake::current());if(!activeAvailable)return false;out=activeConfig.revision;return true;}
 protocol::Result validateReset(const protocol::ResetBarrier &v){assert(!fake::current());return authority.validate_reset(v,true);}
 protocol::Result finishReset(const protocol::ResetBarrier &v,const protocol::Revision &r){assert(!fake::current());++finishes;return authority.finish_reset(v,r,true);}
}
''' + '\n#include "' + str(ROOT / 'src/control/arbiter.cpp') + '"\n#include "' + str(ROOT / 'src/sensors/service.cpp') + '"\n' + APPLICATION_MAIN
    build = tmp_path_factory.mktemp('application-owner')
    empty = build / 'empty.cpp'
    empty.write_text('')
    return sdk.compile_native(build, 'application', source, str(empty),
                              ['-DRRV2_SENSOR_TEST_EXTERNAL_CONTROL=1', '-fsanitize=address,undefined', '-fno-omit-frame-pointer'])


APPLICATION_MAIN = r'''
void checkDriver(){
 assert(fake::current());
 sensors::TryGuard publication(sensors::publicationLock),config(sensors::configLock);
 assert(publication.held&&config.held); // no driver under publication/proof lock
}
static void projection(){
 activeConfig={};activeConfig.robot_id=1;activeConfig.revision={1,1,{}};activeConfig.revision.active_hash.bytes[0]=1;
 activeConfig.tof_count=3;activeConfig.tof_hz=7;activeConfig.local_grid_bytes=4096;activeConfig.obstacle_freshness_ms=300;
 for(unsigned i=0;i<3;++i){auto &t=activeConfig.tof[i];t.sensor_id=i;t.rows=t.columns=i==1?4:8;t.revision=i+1;t.translation_m[0]=double(i)/10;t.rotation_xyzw[3]=1;}
 authority.configure(activeConfig.revision,300,300);
}
static protocol::ResetBarrier barrier(){protocol::ResetBarrier b={};assert(authority.begin_reset(true,b).ok());return b;}
int main(int argc,char **argv){
 assert(argc==2);std::string mode=argv[1];using namespace sensors;using protocol::Code;
 projection();bind({logger,::ack,banner,usbFrame,led});begin();fake::step();
 if(mode=="tag"){
  assert(submitUsbCommand("TAG","RetainedCase").ok());fake::step();usb::SensorCommandReply reply;assert(takeUsbReply(reply)&&reply.success);
 }
 if(mode=="demand"){
  assert(setDemand({77,DemandKind::mapping,uint64_t(esp_timer_get_time())+1000000,0}).ok());
 }
 ConfigSnapshot config={activeConfig};auto b=barrier();
 if(mode=="unsupported"){activeConfig.tof_hz=7.5;config.local=activeConfig;assert(configure(config,b).code==Code::unsupported);return 0;}
 if(mode=="zero"){activeConfig.tof_hz=0;config.local=activeConfig;assert(configure(config,b).code==Code::unsupported);return 0;}
 if(mode=="missing"){presentCache.store(3);assert(configure(config,b).code==Code::not_ready);return 0;}
 if(mode=="forged"){config.local.tof[0].translation_m[0]=123;assert(configure(config,b).code==Code::stale);assert(application.state==0);return 0;}
 if(mode=="barrier"){++b.id;assert(!configure(config,b).ok());assert(application.state==0);return 0;}
 if(mode=="ordinal_last")nextApplication=UINT64_MAX;
 if(mode=="mutation_exhausted"){mutationSerial.store(UINT32_MAX);assert(configure(config,b).code==Code::full);return 0;}
 if(mode=="exhausted"){nextApplication=0;assert(configure(config,b).code==Code::full);return 0;}
 if(mode=="generation"){generation=UINT64_MAX;invalidPublication.store(true);assert(publishBoundary());}
 if(mode=="ota") {ownerInput.updating=true;input.updating=true;}
 assert(configure(config,b).code==Code::busy);assert(configure(config,b).code==Code::busy);
 if(mode=="pending_usb")assert(submitUsbCommand("FREQ","6").ok());
 if(mode=="pending_recovery")assert(requestRecovery(0).accepted);
 auto other=b;++other.id;assert(configure(config,other).code==Code::busy);
 if(mode=="copied"){config.local.tof_hz=99;config.local.tof[0].rows=4;}
 holdConfig=mode=="stop"||mode=="replacement"||mode=="timeout"||mode=="delay";
 if(mode=="readback")failReadbackSlot=0;
 if(mode=="readback_aux")failReadbackSlot=2;
 if(mode=="wrong_readback")wrongReadbackSlot=1;
 if(mode=="setter0"||mode=="setter1"||mode=="setter2")failSetterSlot=mode.back()-'0';
 if(mode=="start")tofFleet.sensor[1].startOk=false;
 if(mode=="stop_failure")tofFleet.sensor[1].stopOk=false;
 if(mode=="power_failure")tofFleet.sensor[1].powerOk=false;
 fake::step();
 if(mode=="ota"){
  assert(application.state==1&&configure(config,b).code==Code::busy);
  ownerInput.updating=false;input.updating=false;fake::step();
 }
 if(mode=="pending_usb"||mode=="pending_recovery"){
  serviceTofBringUp();assert(configure(config,b).code==Code::stale);assert(finishes==1);
  assert(application.state==3);assert(!calibratedRevision.present);return 0;
 }
 if(holdConfig){
  assert(application.state==2);SensorSnapshot snap;assert(!snapshot(snap));assert(configure(config,b).code==Code::busy);
  if(mode=="stop")authority.stop();
  if(mode=="replacement"){++activeConfig.revision.config_epoch;authority.configure(activeConfig.revision);}
  if(mode=="timeout")nowMs+=6000;
  if(mode!="delay"){serviceTofBringUp();assert(configure(config,b).code==(mode=="timeout"?Code::timeout:Code::stale));}
  holdConfig=false;fake::step();
 }
 if(mode=="clock_back"){
  nowMs=1;serviceTofBringUp();assert(configure(config,b).code==Code::timeout);assert(finishes==1&&!calibratedRevision.present);return 0;
 }
 if(mode=="copied")config.local=activeConfig;
 if(mode=="unobserved"){
  authority.stop();auto replacement=barrier();assert(configure(config,replacement).code==Code::busy);
  assert(configure(config,b).code==Code::stale); // exact old result must drain
  assert(configure(config,replacement).code==Code::busy);fake::step();
  assert(configure(config,replacement).ok());assert(control::validateReset(replacement).ok());return 0;
 }
 if(mode=="stop"||mode=="replacement"||mode=="timeout"){
  assert(configure(config,b).code==(mode=="timeout"?Code::timeout:Code::stale));
  SensorSnapshot snap;assert(snapshot(snap)&&!snap.revision.present);assert(finishes==(mode=="timeout"?1u:0u));return 0;
 }
 if(mode=="readback"||mode=="generation"||mode=="readback_aux"||mode=="wrong_readback"||mode=="setter0"||mode=="setter1"||mode=="setter2"||mode=="start"||mode=="stop_failure"||mode=="power_failure"){
  assert(!calibratedRevision.present&&!onlineCache.load()&&appliedRate.load()==0);
  assert(configure(config,b).code==Code::failed);serviceTofBringUp();assert(finishes==1);assert(!control::validateReset(b).ok());return 0;
 }
 if(mode=="contention"){
  assert(!publicationLock.test_and_set());assert(configure(config,b).code==Code::busy);assert(!calibratedRevision.present);publicationLock.clear();
 }
 assert(configure(config,b).ok());assert(finishes==0&&control::validateReset(b).ok());
 if(mode=="tag")assert(!strcmp(cfg.tag,"RetainedCase")&&!strcmp(tofConfig[0].tag,"RetainedCase"));
 assert(tofConfig[0].freq_hz==7&&tofConfig[1].resolution==16&&tofConfig[2].resolution==64);
 assert(control::finishReset(b,activeConfig.revision).ok());assert(!control::validateReset(b).ok());
 if(mode=="ordinal_last"){
  assert(application.ordinal==UINT64_MAX&&nextApplication==0);
  auto next=barrier();assert(configure(config,next).code==Code::full);assert(configure(config,b).ok());return 0;
 }
 static uint8_t backing[kSnapshotCapacity];SensorSnapshot snap;snap.storage=backing;snap.capacity=sizeof(backing);
 assert(snapshot(snap)&&snap.revision.present);const auto applied=snap.configuration_generation;
 assert(configure(config,b).ok());serviceTofBringUp();assert(snapshot(snap)&&snap.revision.present);
 if(mode=="demand")assert(demandWanted()&&demand_detail::table().entries[0].consumer_id==77);
 if(mode=="cached_config"){
  ++activeConfig.revision.config_epoch;assert(!publicationLock.test_and_set());
  assert(configure(config,b).code==Code::stale);publicationLock.clear();serviceTofBringUp();
  assert(snapshot(snap)&&!snap.revision.present);return 0;
 }
 if(mode=="usb"){
  assert(submitUsbCommand("FREQ","6").ok());fake::step();assert(snapshot(snap)&&!snap.revision.present&&snap.configuration_generation!=applied);
  assert(configure(config,b).code==Code::stale);
 }else if(mode=="recovery"){
  assert(requestRecovery(0).accepted);fake::step(2);assert(snapshot(snap)&&!snap.revision.present&&snap.configuration_generation!=applied);
 }else{
  uint32_t profile=0;sensors::acquire(profile);nowMs+=10;fake::step();assert(snapshot(snap)&&snap.revision.present);
  assert(snap.sample_count>=3);
  for(size_t i=0;i<snap.sample_count;++i){const auto &sample=snap.samples[i];assert(sample.acquired_us>0);
   if(sample.kind==SampleKind::tof){assert(sample.payload.data[11]==(sample.sensor_id==1?16:64));assert(sample.payload.data[20]==7);}
  }
  if(mode=="detached"){
   static uint8_t second[kSnapshotCapacity];SensorSnapshot independent;independent.storage=second;independent.capacity=sizeof(second);
   assert(snapshot(independent)&&independent.sample_count==snap.sample_count);
   assert(independent.samples[0].payload.data!=snap.samples[0].payload.data);
   const auto byte=second[0];backing[0]^=255;assert(second[0]==byte);
   SensorSnapshot sentinel=independent;sentinel.capacity=0;const SensorSnapshot before=sentinel;
   assert(!snapshot(sentinel)&&!memcmp(&sentinel,&before,sizeof(sentinel))&&second[0]==byte);
  }
 }
 return 0;
}
'''


@pytest.mark.parametrize('scenario', ['positive', 'delay', 'stop', 'replacement', 'timeout', 'readback',
                                     'unsupported', 'zero', 'missing', 'forged', 'barrier', 'exhausted', 'usb', 'recovery',
                                     'ota', 'tag', 'pending_usb', 'pending_recovery', 'generation', 'readback_aux',
                                     'wrong_readback', 'setter0', 'setter1', 'setter2', 'start', 'stop_failure', 'power_failure',
                                     'copied', 'unobserved', 'contention', 'detached', 'demand', 'clock_back', 'cached_config',
                                     'ordinal_last', 'mutation_exhausted'])
def test_actual_application_owner(application_binary, scenario):
    result = subprocess.run([str(application_binary), scenario], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr


@pytest.fixture(scope='module')
def integrated_binary(tmp_path_factory, projection_binary):
    """Real configuration/NVS/control/motors + acquisition worker in one process."""
    sdk = module('integrated_sensor_sdk', 'host/tests/foundation/test_sensor_extraction.py')
    build = tmp_path_factory.mktemp('integrated-application')
    baseline_build = projection_binary[1].parent
    (build / 'mbedtls').mkdir()
    for name in ['nvs.h', 'nvs_flash.h', 'esp_partition.h', 'mbedtls/sha256.h']:
        (build / name).write_text((baseline_build / name).read_text())
    motor = module('integrated_motor_sdk', 'host/tests/foundation/test_motor_extraction.py')
    sdk.ARDUINO += r'''
#define IRAM_ATTR
#define INPUT 0
#define CHANGE 3
#define configASSERT(x) assert(x)
using SemaphoreHandle_t=void *;
SemaphoreHandle_t xSemaphoreCreateMutex();
int xSemaphoreTake(SemaphoreHandle_t,uint32_t);
void xSemaphoreGive(SemaphoreHandle_t);
int digitalPinToInterrupt(int);void attachInterrupt(int,void(*)(),int);
void noInterrupts();void interrupts();
void ledcSetup(int,int,int);void ledcAttachPin(int,int);void ledcWrite(int,uint32_t);
struct Esp {uint64_t getEfuseMac(){return 1;}uint32_t getFlashChipSize(){return 16777216;}uint32_t getPsramSize(){return 0;}};
extern Esp ESP;
'''
    sdk.TIMER += motor.TIMER
    sdk.NETWORK += '\n#include "protocol/features.h"\nstruct FleetSpeedConfig {int8_t motorSign[2],encSign[2];float kff,kp,ki;uint8_t minPwm;};\n'
    sdk.SPARK = sdk.SPARK.replace('struct SparkFun_VL53L5CX {', 'extern bool integratedHold;\nstruct SparkFun_VL53L5CX {')
    sdk.SPARK = sdk.SPARK.replace('frequency=v; return true;', 'assert(fake::current());while(integratedHold)fake::yield();frequency=v;return true;')
    source = sdk.HARNESS
    source = source.replace('int main(', 'int historical_main(')
    source = source.replace('std::cout<<scenario<<" passed\\n";', 'std::cout<<scenario<<" passed\\n";return 0;')
    source += INTEGRATED_MAIN
    extra = [str(ROOT / 'src/control' / s) for s in ['configuration.cpp', 'config_validation.cpp',
                                                    'config_storage.cpp', 'motors.cpp', 'service.cpp', 'arbiter.cpp', 'build_facts.cpp']]
    if sys.platform != 'darwin':
        extra += ['-lcrypto']
    # Both namespaces consume the same declared board facts and public APIs.
    return sdk.compile_native(build, 'integrated', source, 'src/sensors/service.cpp',
                              ['-DRRV2_SENSOR_TEST_EXTERNAL_CONTROL=1', '-DRRV2_HAS_MOTORS=1', '-DRRV2_HAS_ENCODERS=1', '-fsanitize=address,undefined',
                               '-fno-omit-frame-pointer', *extra])


INTEGRATED_MAIN = r'''
#include "control/config_validation.h"
#include "control/service.h"
#include "control/motors.h"
#include "nvs.h"
#include <esp_timer.h>
#include <fstream>
std::map<std::string,std::vector<uint8_t>> flash;
size_t existingEntries=24;bool sdkFailCommit=false,sdkCorruptRead=false,integratedHold=false;
static bool forbidAllocation=false;
void *operator new(size_t n){assert(!forbidAllocation);if(void *p=malloc(n))return p;throw std::bad_alloc();}
void *operator new[](size_t n){return ::operator new(n);}
void operator delete(void *p)noexcept{free(p);}void operator delete[](void *p)noexcept{free(p);}
static protocol::Result checkedConfigure(const sensors::ConfigSnapshot &c,const protocol::ResetBarrier &b){
 forbidAllocation=true;const auto result=sensors::configure(c,b);forbidAllocation=false;return result;
}
Esp ESP;int motorLock=0;uint32_t pwm[4]={};
SemaphoreHandle_t xSemaphoreCreateMutex(){return (void*)1;}
int xSemaphoreTake(SemaphoreHandle_t mutex,uint32_t wait){
 assert(!fake::current()&&mutex==(void*)1&&(wait==0||wait==portMAX_DELAY));
 if(!wait&&motorLock)return 0;
 assert(!motorLock);++motorLock;return 1;
}
void xSemaphoreGive(SemaphoreHandle_t){assert(!fake::current()&&motorLock);--motorLock;}
int digitalPinToInterrupt(int i){return i;}void attachInterrupt(int,void(*)(),int){}
void noInterrupts(){}void interrupts(){}void ledcSetup(int,int,int){}void ledcAttachPin(int,int){}
void ledcWrite(int pin,uint32_t v){assert(!fake::current()&&pin>=0&&pin<4);pwm[pin]=v;}
int esp_timer_create(const esp_timer_create_args_t*,esp_timer_handle_t *p){*p=(void*)1;return 0;}
int esp_timer_start_periodic(esp_timer_handle_t,uint64_t){return 0;}
static void activate(const char *path,uint64_t transaction){
 using namespace protocol;
 std::ifstream file(path,std::ios::binary);std::string raw((std::istreambuf_iterator<char>(file)),{});
 control::configuration::DocumentValidation digest({});Hash hash={};
 assert(digest.digest(reinterpret_cast<const uint8_t*>(raw.data()),raw.size(),hash));
 FeatureRequest request={};request.kind=RequestKind::config;auto &r=request.config;r.meta={{1,99,10},1};r.transaction_id=transaction;
 FeatureReplyBuffer out;
 auto send=[&](ConfigAction action){r.action=action;assert(control::dispatchFeature(request,out).ok());return out.count?int(out.events[0].config.result):-1;};
 r.hash=hash;r.schema_version=1;r.total_bytes=raw.size();assert(send(ConfigAction::begin)==-1);
 r.schema_version=r.total_bytes=0;r.hash={};
 for(size_t offset=0;offset<raw.size();){size_t n=std::min(size_t(4051),raw.size()-offset);r.offset=offset;r.data={reinterpret_cast<const uint8_t*>(raw.data()+offset),n};assert(send(ConfigAction::chunk)==-1);offset+=n;}
 r.offset=0;r.data={};r.hash=hash;assert(send(ConfigAction::commit)==config_wire::durable_active);
}
int main(int argc,char **argv){
 assert(argc==4);const std::string mode=argv[1];using protocol::Code;
 control::createMotorMutex();control::beginMotors();control::bindFeatureEmitter(nullptr);activate(argv[2],1);
 sensors::bind({logger,::ack,banner,usbFrame,led});sensors::begin();fake::step();
 sensors::ConfigSnapshot config;forbidAllocation=true;assert(control::readLocalConfig(config.local).ok());forbidAllocation=false;
 protocol::ResetBarrier reset={};assert(control::beginReset(reset).ok());
 integratedHold=mode!="positive";assert(checkedConfigure(config,reset).code==Code::busy);fake::step();
 if(integratedHold){
  // A live I2C call never owns the motor or publication locks.
  protocol::StateSample state={};assert(control::captureState(state));assert(!state.pwm_left&&!state.pwm_right);
  if(mode=="stop")control::stopAllMotors();
  if(mode=="config")activate(argv[3],2);
  if(mode=="timeout")nowMs+=6000;
  if(mode!="delay")sensors::serviceTofBringUp();
  integratedHold=false;fake::step();
 }
 const auto result=checkedConfigure(config,reset);
 static uint8_t backing[sensors::kSnapshotCapacity];sensors::SensorSnapshot snap;snap.storage=backing;snap.capacity=sizeof(backing);
 assert(sensors::snapshot(snap));
 if(mode=="stop"||mode=="config"||mode=="timeout"){
  assert(result.code==(mode=="timeout"?Code::timeout:Code::stale)&&!snap.revision.present);
  assert(!control::validateReset(reset).ok());
  protocol::ResetBarrier next={};assert(control::beginReset(next).ok());return 0;
 }
 assert(result.ok()&&snap.revision.present&&control::validateReset(reset).ok());
 assert(control::finishReset(reset,config.local.revision).ok());assert(!control::validateReset(reset).ok());
 sensors::serviceTofBringUp();assert(sensors::snapshot(snap)&&snap.revision.present);
 assert(checkedConfigure(config,reset).ok()); // committed proof need not retain consumed barrier
 activate(argv[3],2);sensors::serviceTofBringUp();assert(sensors::snapshot(snap)&&!snap.revision.present);
 control::configuration::LocalConfig changed;assert(control::readLocalConfig(changed).ok());
 assert(changed.revision.config_epoch==2&&changed.tof_hz==6);
 assert(checkedConfigure(config,reset).code==Code::stale);
 return 0;
}
'''


@pytest.mark.parametrize('scenario', ['positive', 'delay', 'stop', 'config', 'timeout'])
def test_real_control_and_acquisition(integrated_binary, projection_binary, tmp_path, scenario):
    _, baseline_binary, baseline = projection_binary
    baseline.test_actual_control_service_persistence_and_motor_barrier(baseline_binary, tmp_path)
    path = tmp_path / 'configuration.json'
    changed = json.loads(path.read_bytes()); changed['policy']['streams']['tof_hz'] = 6
    replacement = tmp_path / 'replacement.json'; replacement.write_bytes(baseline.canonical_bytes(changed))
    result = subprocess.run([str(integrated_binary), scenario, str(path), str(replacement)], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
