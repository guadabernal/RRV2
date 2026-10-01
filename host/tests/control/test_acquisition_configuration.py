"""Applied acquisition configuration: real projection/arbiter/worker, fake hardware."""
import importlib.util
from pathlib import Path
import re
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
int main(int argc,char **argv){
 assert(argc==2);LocalConfig absent;absent.robot_id=456;
 assert(control::readLocalConfig(absent).code==Code::not_ready&&absent.robot_id==456);
 assert(sdkTest("service",argv[1])==0);
 LocalConfig actual;assert(control::readLocalConfig(actual).ok());
 assert(actual.robot_id==1&&actual.tof_count==3&&actual.tof[0].sensor_id==0&&actual.tof[2].sensor_id==2);
 assert(actual.wheels[0].diameter_m==0.065&&actual.wheels[1].counts_per_rev==1440);
 assert(actual.tof[0].rotation_xyzw[2]==0.21643961393810288&&actual.tof[0].rows==8);
 LocalConfig repeated;assert(control::readLocalConfig(repeated).ok()&&equal(actual,repeated));
 // Production project validates full document plus its digest, failure unchanged.
 Snapshot copy=*control::activeConfiguration();DocumentValidation validation(control::build());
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
                ['configuration.cpp', 'config_validation.cpp', 'config_storage.cpp', 'motors.cpp', 'arbiter.cpp']]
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


@pytest.fixture(scope='module')
def application_binary(tmp_path_factory):
    sdk = module('application_sdk', 'host/tests/foundation/test_sensor_extraction.py')
    # Independent owned harness supplies explicit control collaborators. Shared
    # legacy fixtures still require the separately requested additive provider.
    sdk.HARNESS = re.sub(r'\bfleet\b', 'fakeSensorFleet', sdk.HARNESS)
    sdk.HARNESS = sdk.HARNESS.replace('int main(', 'int historical_main(')
    sdk.HARNESS = sdk.HARNESS.replace('std::cout<<scenario<<" passed\\n";', 'std::cout<<scenario<<" passed\\n";return 0;')
    sdk.SPARK = sdk.SPARK.replace('struct SparkFun_VL53L5CX {', 'extern void checkDriver(); extern bool holdConfig,failConfig;\nstruct SparkFun_VL53L5CX {')
    sdk.SPARK = sdk.SPARK.replace('void record(const char *action) {', 'void record(const char *action) { checkDriver();')
    sdk.SPARK = sdk.SPARK.replace('resolution=v; return true;', 'checkDriver();resolution=v;return !failConfig;')
    sdk.SPARK = sdk.SPARK.replace('frequency=v; return true;', 'checkDriver();while(holdConfig)fake::yield();frequency=v;return !failConfig;')
    sdk.SPARK = sdk.SPARK.replace('return frequency;', 'checkDriver();return failConfig?0:frequency;')
    source = sdk.HARNESS + r'''
#include "control/arbiter.h"
#include "control/service.h"
bool holdConfig=false,failConfig=false;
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
    return sdk.compile_native(build, 'application', source, str(empty), [])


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
 ConfigSnapshot config={activeConfig};auto b=barrier();
 if(mode=="unsupported"){activeConfig.tof_hz=7.5;config.local=activeConfig;assert(configure(config,b).code==Code::unsupported);return 0;}
 if(mode=="zero"){activeConfig.tof_hz=0;config.local=activeConfig;assert(configure(config,b).code==Code::unsupported);return 0;}
 if(mode=="missing"){presentCache.store(3);assert(configure(config,b).code==Code::not_ready);return 0;}
 if(mode=="forged"){config.local.tof[0].translation_m[0]=123;assert(configure(config,b).code==Code::stale);assert(application.state==0);return 0;}
 if(mode=="barrier"){++b.id;assert(!configure(config,b).ok());assert(application.state==0);return 0;}
 if(mode=="exhausted"){nextApplication=0;assert(configure(config,b).code==Code::full);return 0;}
 if(mode=="generation"){generation=UINT64_MAX;invalidPublication.store(true);assert(publishBoundary());}
 if(mode=="ota") {ownerInput.updating=true;input.updating=true;}
 assert(configure(config,b).code==Code::busy);assert(configure(config,b).code==Code::busy);
 if(mode=="pending_usb")assert(submitUsbCommand("FREQ","6").ok());
 if(mode=="pending_recovery")assert(requestRecovery(0).accepted);
 auto other=b;++other.id;assert(configure(config,other).code==Code::busy);
 holdConfig=mode=="stop"||mode=="replacement"||mode=="timeout"||mode=="delay";
 failConfig=mode=="readback";fake::step();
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
 if(mode=="stop"||mode=="replacement"||mode=="timeout"){
  assert(configure(config,b).code==(mode=="timeout"?Code::timeout:Code::stale));
  SensorSnapshot snap;assert(snapshot(snap)&&!snap.revision.present);assert(finishes==(mode=="timeout"?1u:0u));return 0;
 }
 if(mode=="readback"||mode=="generation"){
  assert(configure(config,b).code==Code::failed);serviceTofBringUp();assert(finishes==1);assert(!control::validateReset(b).ok());return 0;
 }
 assert(configure(config,b).ok());assert(finishes==0&&control::validateReset(b).ok());
 if(mode=="tag")assert(!strcmp(cfg.tag,"RetainedCase")&&!strcmp(tofConfig[0].tag,"RetainedCase"));
 assert(tofConfig[0].freq_hz==7&&tofConfig[1].resolution==16&&tofConfig[2].resolution==64);
 assert(control::finishReset(b,activeConfig.revision).ok());assert(!control::validateReset(b).ok());
 static uint8_t backing[kSnapshotCapacity];SensorSnapshot snap;snap.storage=backing;snap.capacity=sizeof(backing);
 assert(snapshot(snap)&&snap.revision.present);const auto applied=snap.configuration_generation;
 assert(configure(config,b).ok());serviceTofBringUp();assert(snapshot(snap)&&snap.revision.present);
 if(mode=="usb"){
  assert(submitUsbCommand("FREQ","6").ok());fake::step();assert(snapshot(snap)&&!snap.revision.present&&snap.configuration_generation!=applied);
  assert(configure(config,b).code==Code::stale);
 }else if(mode=="recovery"){
  assert(requestRecovery(0).accepted);fake::step(2);assert(snapshot(snap)&&!snap.revision.present&&snap.configuration_generation!=applied);
 }else{
  uint32_t profile=0;sensors::acquire(profile);nowMs+=10;fake::step();assert(snapshot(snap)&&snap.revision.present);
  for(size_t i=0;i<snap.sample_count;++i)assert(snap.samples[i].acquired_us>0);
 }
 return 0;
}
'''


@pytest.mark.parametrize('scenario', ['positive', 'delay', 'stop', 'replacement', 'timeout', 'readback',
                                     'unsupported', 'zero', 'missing', 'forged', 'barrier', 'exhausted', 'usb', 'recovery',
                                     'ota', 'tag', 'pending_usb', 'pending_recovery', 'generation'])
def test_actual_application_owner(application_binary, scenario):
    result = subprocess.run([str(application_binary), scenario], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
