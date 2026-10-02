"""Actual native safety/authority code with synthetic observations; no hardware proof."""
from pathlib import Path
import shutil
import subprocess
import pytest

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope='module')
def safety_binary(tmp_path_factory):
    binary = tmp_path_factory.mktemp('local-safety') / 'safety'
    command = [shutil.which('clang++') or shutil.which('g++'), '-std=c++11', '-O1',
               '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
               '-fno-omit-frame-pointer', '-I', str(ROOT/'include')]
    command += [str(ROOT/path) for path in [
        'host/tests/control/safety_harness.cpp', 'src/control/local_safety.cpp',
        'src/control/arbiter.cpp', 'src/estimation/local_grid.cpp']]
    result = subprocess.run(command + ['-o', str(binary)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return binary


@pytest.mark.parametrize('scenario', ['local-authority', 'positive', 'stale', 'future',
    'generation', 'revision', 'gap', 'cliff', 'unknown', 'obstacle', 'reverse', 'sparse', 'cold-shape', 'boot', 'odomrevision', 'duplicatehealth', 'gridstale', 'gridfuture'])
def test_actual_safety_and_authority(safety_binary, scenario):
    result = subprocess.run([str(safety_binary), scenario], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.fixture(scope='module')
def cold_service(tmp_path_factory):
    """Real sensor/config/motor/estimator/local owners; synthetic driver bytes only."""
    import importlib.util
    spec = importlib.util.spec_from_file_location('safety_application_provider', ROOT/'host/tests/control/test_acquisition_configuration.py')
    provider = importlib.util.module_from_spec(spec); spec.loader.exec_module(provider)
    projection = provider.projection_binary.__wrapped__(tmp_path_factory)
    original = provider.module
    def adapt(name, relative):
        value = original(name, relative)
        if relative == 'host/tests/foundation/test_sensor_extraction.py':
            value.ARDUINO = value.ARDUINO.replace('struct SerialType { bool open = true; explicit operator bool() const { return open; } };', '''struct SerialType { bool open=true;std::string input;
              explicit operator bool() const{return open;}
              int available(){return input.size();} int read(){const auto c=input.front();input.erase(0,1);return c;}
              size_t write(const uint8_t*,size_t n){return n;} };''')
            value.NETWORK += '\nconst char *fleetRobotId(); void fleetSendLog(const char*);\n'
            begin=value.HARNESS.index('namespace usb {')
            end=value.HARNESS.index('void ownerStep()',begin)
            value.HARNESS=value.HARNESS[:begin]+value.HARNESS[end:]
            value.SPARK = value.SPARK.replace('struct SparkFun_VL53L5CX {', 'void safetyFrame(unsigned,VL53L5CX_ResultsData*);\nstruct SparkFun_VL53L5CX {')
            value.SPARK = value.SPARK.replace('bool getRangingData(VL53L5CX_ResultsData *) { record("read"); return readOk; }',
                'bool getRangingData(VL53L5CX_ResultsData *out) { record("read"); if(readOk)safetyFrame(id,out);return readOk; }')
            compile_native = value.compile_native
            def compile_safety(build, name, source, actual, flags):
                (build/'WiFi.h').write_text('#pragma once\n')
                (build/'fleet_config.h').write_text('#pragma once\n#define RRV2_OTA_PASSWORD ""\n')
                (build/'esp_arduino_version.h').write_text('#define ESP_ARDUINO_VERSION_MAJOR 2\n')
                adapter=original('safety_usb_adapter','host/tests/foundation/test_firmware_adapters.py')
                (build/'esp_system.h').write_text(adapter.RESET)
                return compile_native(build, name, source, actual, [*flags,
                    *(str(ROOT/'src/control'/n) for n in ['local.cpp','local_safety.cpp','explorer.cpp']),
                    str(ROOT/'src/estimation/local_grid.cpp'),str(ROOT/'src/navigation/service.cpp'),str(ROOT/'src/protocol/usb.cpp'),'-DCAMERA_OV=0'])
            value.compile_native = compile_safety
        return value
    provider.module = adapt
    prefix = provider.INTEGRATED_MAIN.split('int main(int argc')[0]
    prefix = prefix.replace('int esp_timer_create(const esp_timer_create_args_t*,esp_timer_handle_t *p){*p=(void*)1;return 0;}',
        'static void(*safetyTimer)(void*)=nullptr;int esp_timer_create(const esp_timer_create_args_t *args,esp_timer_handle_t *p){safetyTimer=args->callback;*p=(void*)1;return 0;}')
    provider.INTEGRATED_MAIN = prefix + COLD_MAIN
    return provider.integrated_binary.__wrapped__(tmp_path_factory, projection), projection


COLD_MAIN = r'''
#include "network/diagnostics.h"
#include "control/local_safety.h"
#include "navigation/service.h"
#include <cmath>
const char *fleetRobotId(){return "000000000001";}
void fleetSendLog(const char*){}
namespace imu {Stats stats(){return {};}bool latest(Sample &){return false;}}
namespace diagnostics { Health snapshot(){Health h{};h.identity.kind=protocol::IdentityKind::boot;h.identity.boot={1,99};return h;} }
#include "''' + str(ROOT/'src/estimation/service.cpp') + r'''"
static bool cliffScene=false;
void safetyFrame(unsigned slot,VL53L5CX_ResultsData *out) {
 (void)slot; // Checked-in Plus sensors differ only by yaw: identical floor ranges.
 for(unsigned z=0;z<64;++z){const double el=(double(z%8)-3.5)*.7853981633974483/8;
  double range=el<0?.045/-sin(el):1.;
  if(range>1.2)range=1.;
  out->nb_target_detected[z]=1;out->distance_mm[z]=int16_t(lround(range*1000));out->target_status[z]=cliffScene?0:5;
 }
}
static void stepSafety(unsigned dt=20,bool local=true) {
 nowMs+=dt;sensors::serviceTofBringUp();sensors::serviceSensorPower();uint32_t e=0;sensors::acquire(e);fake::step();
 forbidAllocation=true;estimation::service();if(local)control::serviceLocal();forbidAllocation=false;
}
static void stopped(){assert(!control::motorPercent(true)&&!control::motorPercent(false));}
static protocol::FeatureRequest remoteDrive() {
 using namespace protocol;const auto revision=control::activeConfiguration()->revision;
 FeatureRequest request{};request.kind=RequestKind::authority;request.selected_features=15;
 request.authority={{{1,99,10},7},AuthorityAction::acquire,77,0,revision.config_epoch,100,revision.active_hash};
 FeatureReplyBuffer reply;assert(control::dispatchFeature(request,reply).ok()&&reply.count==2&&!reply.events[0].command.result);
 uint64_t epoch=0;for(size_t i=0;i<reply.events[1].diagnostic.metric_count;++i)if(reply.events[1].diagnostic.metrics[i].id==12)epoch=reply.events[1].diagnostic.metrics[i].bits;
 assert(epoch);++nowMs;StateSample sample;assert(control::captureState(sample));
 request.kind=RequestKind::motion;request.motion={{{1,99,10},8},MotionOpcode::drive_speed,77,epoch,revision.config_epoch,sample.stamp.acquisition_id,revision.active_hash,100,100,100,false};
 return request;
}
int main(int argc,char **argv){
 assert(argc==4);(void)checkedConfigure;const std::string mode=argv[1];
 control::createMotorMutex();control::beginMotors();control::bindFeatureEmitter(nullptr);
 sensors::bind({logger,::ack,banner,usbFrame,led});sensors::begin();fake::step();estimation::begin();
 assert(!control::startLocal().ok());stopped();
 assert(usb::bindLocalControl(control::startLocal).ok());usb::initializeLed();
 // No serial stream or remote consumer: the real owner reaches idle before
 // config/grid activation. Mapping must provide its own acquisition demand.
 Serial.open=false;for(unsigned i=0;i<65;++i)stepSafety();
 assert(!sensors::collecting()&&!sensors::demandWanted());stopped();
 activate(argv[2],1);
 assert(!control::startLocal().ok());stopped();
 for(unsigned i=0;i<40;++i)stepSafety();
 int8_t cells[576];estimation::GridSnapshot grid;grid.cells=cells;grid.capacity=sizeof(cells);
 assert(estimation::snapshot(grid));bool unknown=false;for(auto c:cells)unknown|=c<0;assert(unknown);
 // Demand was admitted by the actual configured grid activation, before start.
 assert(sensors::demandWanted());
 control::configuration::LocalConfig geometry;assert(control::readLocalConfig(geometry).ok());
 control::configuration::SafetyConfig policy;assert(control::local::readPolicy(policy).ok());
 uint8_t backing[10000];sensors::SensorSnapshot ss;ss.storage=backing;ss.capacity=sizeof(backing);assert(sensors::snapshot(ss));
 estimation::DecodedTof decoded;control::local::Evidence evidence;control::local::Reason why;
 const bool inspected=control::local::inspect(policy,geometry,ss,grid,uint64_t(nowMs)*1000,decoded,evidence);
 const bool swept=control::local::corridor(policy,grid,{policy.max_speed_mps,0},double(policy.watchdog_ms)/1000,why);
 fprintf(stderr,"inspect %d reason %d sweep %d reason %d now %u grid %llu gen %llu\n",inspected,int(evidence.reason),swept,int(why),nowMs,(unsigned long long)grid.odom_epoch,(unsigned long long)grid.generation);
 if(!swept){for(unsigned row=9;row<15;++row){for(unsigned col=9;col<17;++col)fprintf(stderr,"%4d",cells[row*24+col]);fprintf(stderr,"\n");}}
 if(mode=="default-unavailable"){assert(!swept&&!control::startLocal().ok());stopped();return 0;}
 if(mode=="remote-busy-veto"||mode=="remote-retire"||mode=="remote-expiry"||mode=="remote-reverse"||mode=="remote-reset"||mode=="abandon-reset"||mode=="reserved") {
  if(mode=="remote-reset"||mode=="abandon-reset") {
    protocol::ResetBarrier barrier;assert(control::beginReset(barrier).ok());
    if(mode=="remote-reset")assert(control::finishReset(barrier,geometry.revision).ok());
    else control::stopAllMotors();
  }
  if(mode=="reserved") {protocol::WireReservation request{};protocol::FeatureReplyBuffer reply;
    assert(navigation::dispatchFeature(request,reply).code==protocol::Code::unsupported);stopped();return 0;}
  auto request=remoteDrive();protocol::FeatureReplyBuffer reply;
  if(mode=="remote-reverse")request.motion.left=request.motion.right=-100;
  assert(control::dispatchFeature(request,reply).ok());
  if(mode=="remote-reset"||mode=="abandon-reset"||mode=="remote-reverse") {
    assert(reply.events[0].command.result);safetyTimer(nullptr);stopped();return 0;
  }
  assert(!reply.events[0].command.result);safetyTimer(nullptr);assert(control::motorPercent(true)>0);
  if(mode=="remote-busy-veto") {
    motorLock=1;control::serviceLocal();assert(motorLock==1);motorLock=0;
    assert(control::dispatchFeature(request,reply).ok()&&reply.events[0].command.result);stopped();return 0;
  }
  if(mode=="remote-retire")assert(control::transportRetired().ok());else {nowMs+=101;safetyTimer(nullptr);}
  stopped();assert(control::dispatchFeature(request,reply).ok()&&reply.events[0].command.result);return 0;
 }
 if(mode=="contention") {motorLock=1;uint64_t epoch=99;assert(control::local::safetyEpoch(epoch).code==protocol::Code::busy&&epoch==99);
   assert(control::local::publishPermit({}).code==protocol::Code::busy&&motorLock==1);
   assert(control::tryStopMotors().code==protocol::Code::busy&&motorLock==1);motorLock=0;}
 if(mode=="usb-start"||mode=="usb-stop"){Serial.open=true;Serial.input="LOCAL START\n";usb::pollCommands();}
 else assert(control::startLocal().ok());
 for(unsigned i=0;i<4;++i){stepSafety();assert(safetyTimer);safetyTimer(nullptr);}
 if(mode=="slow-acceleration") {stopped();control::stopAllMotors();return 0;}
 assert(control::motorPercent(true)>0&&control::motorPercent(false)>0);
 if(mode=="successor"||mode=="busy-successor"||mode=="busy-global") {
   control::stopAllMotors();auto request=remoteDrive();protocol::FeatureReplyBuffer reply;
   assert(control::dispatchFeature(request,reply).ok()&&!reply.events[0].command.result);safetyTimer(nullptr);assert(control::motorPercent(true)>0);
   if(mode!="successor")motorLock=1;
   control::serviceLocal();
   if(mode=="busy-global")control::serviceLocal(); // stronger global veto must survive occupied local mailbox
   motorLock=0;safetyTimer(nullptr);
   if(mode=="busy-global")stopped();else assert(control::motorPercent(true)>0);
   control::stopAllMotors();return 0;
 }
 if(mode=="busy-cliff") {cliffScene=true;nowMs+=3;fake::step();motorLock=1;control::serviceLocal();assert(motorLock==1);
   motorLock=0;safetyTimer(nullptr);stopped();return 0;}
 if(mode=="pwm-limit"){assert(control::motorPercent(true)<=7&&control::motorPercent(false)<=7);}
 if(mode=="clock-regression"){nowMs-=100;control::serviceLocal();stopped();nowMs+=100;stepSafety();stopped();}
 if(mode=="generation-change") {assert(sensors::submitUsbCommand("TAG","Changed").ok());fake::step();
   usb::SensorCommandReply reply;assert(sensors::takeUsbReply(reply)&&reply.success);control::serviceLocal();stopped();}
 if(mode=="usb-stop"){Serial.input="LOCAL STOP\n";usb::pollCommands();stopped();}
 if(mode=="cold"){assert(control::transportRetired().ok());stepSafety();safetyTimer(nullptr);assert(control::motorPercent(true)>0);}
 if(mode=="policy-stop"){assert(control::transportRetired().ok());stopped();}
 if(mode=="controller"){nowMs+=101;safetyTimer(nullptr);stopped();stepSafety();stopped();}
 if(mode=="stale"){nowMs+=201;control::serviceLocal();safetyTimer(nullptr);stopped();}
 if(mode=="cliff"){cliffScene=true;for(unsigned i=0;i<8;++i){stepSafety();safetyTimer(nullptr);}stopped();}
 if(mode=="stall"||mode=="stall-restart-timer"||mode=="stall-restart-service"){
   for(unsigned i=0;i<170;++i){stepSafety(10);safetyTimer(nullptr);}stopped();
   if(mode!="stall"){
     assert(control::startLocal().ok());
     if(mode=="stall-restart-timer"){safetyTimer(nullptr);stopped();}
     stepSafety();safetyTimer(nullptr);assert(control::motorPercent(true)>0&&control::motorPercent(false)>0);
   }
 }
 if(mode=="restart"){control::stopAllMotors();stopped();stepSafety();assert(control::startLocal().ok());}
 if(mode=="reset") {
  control::stopAllMotors();protocol::ResetBarrier barrier;assert(control::beginReset(barrier).ok());
  assert(control::finishReset(barrier,control::activeConfiguration()->revision).ok());
  // Same config, young old grid: no new epoch/anchor and no republished permit.
  control::serviceLocal();assert(!control::startLocal().ok());stopped();
 }
 control::stopAllMotors();stopped();
 printf("cold real grid safety passed\n");
}
'''


@pytest.mark.parametrize('scenario', ['default-unavailable','cold','policy-stop','controller','stale','cliff','stall','restart','reset','contention','remote-retire','remote-expiry','remote-reverse','remote-reset','abandon-reset','reserved','usb-start','usb-stop','slow-acceleration','pwm-limit','clock-regression','generation-change','successor','busy-successor','busy-global','busy-cliff','remote-busy-veto','stall-restart-timer','stall-restart-service'])
def test_actual_cold_grid_and_safety(cold_service, tmp_path, scenario):
    import json
    binary, projection = cold_service
    _, sdk, baseline = projection
    baseline.test_actual_control_service_persistence_and_motor_barrier(sdk, tmp_path)
    path = tmp_path/'configuration.json'
    doc = json.loads(path.read_bytes())
    if scenario != 'default-unavailable':
        import math
        # Explicit synthetic calibrated coverage, not a default hardware claim.
        for sensor in doc['calibration']['sensors']:
            if sensor['kind'] == 'tof' and sensor['id'] in ('A','C'):
                yaw = math.pi/3 * (1 if sensor['id'] == 'A' else -1)
                sensor['base_from_sensor']['rotation_xyzw'] = [0,0,math.sin(yaw/2),math.cos(yaw/2)]
    doc['policy']['motion']['disconnected_policy'] = 'stop' if scenario == 'policy-stop' else 'local_safe'
    if scenario == 'slow-acceleration':
        doc['policy']['motion']['max_acceleration_mps2'] = .01
    if scenario == 'pwm-limit':
        doc['policy']['motion']['min_pwm'] = 0
        doc['policy']['motion']['max_pwm'] = 7
    path.write_bytes(baseline.canonical_bytes(doc))
    result = subprocess.run([str(binary), scenario, str(path), str(path)], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr


@pytest.fixture(scope='module')
def caller_binary(tmp_path_factory):
    import importlib.util
    import sys
    spec = importlib.util.spec_from_file_location('safety_caller_provider', ROOT/'host/tests/control/test_config_activation.py')
    provider = importlib.util.module_from_spec(spec); spec.loader.exec_module(provider)
    sdk = provider.sdk_binary.__wrapped__(tmp_path_factory)
    caller = provider.actual_configuration_caller.__wrapped__(sdk, tmp_path_factory)
    build = tmp_path_factory.mktemp('actual-safety-caller')
    for header in caller.parent.rglob('*.h'):
        target = build/header.relative_to(caller.parent);target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(header.read_text())
    timer = build/'esp_timer.h'
    timer.write_text('#include "Arduino.h"\n'+timer.read_text().replace('return 123456;', 'return int64_t(millis())*1000;'))
    snapshot_header=build/'local_safety_snapshots.h'
    snapshot_source=snapshot_header.read_text()
    snapshot_source = snapshot_source.replace('static bool available=false;', 'static bool available=false;static bool shrinkEnvelope=false,horizonScene=false;static uint64_t poseAgeUs=0;')
    snapshot_source = snapshot_source.replace('std::memset(out.cells,0,cells);out=next;',
        'std::memset(out.cells,0,cells);if(shrinkEnvelope)out.cells[12*24+10]=-1;if(horizonScene){out.cells[12*24+14]=100;next.estimate.pose.x_m=.079;next.estimate.observation.acquired_us-=poseAgeUs;next.estimate.age_us={true,poseAgeUs};}out=next;')
    snapshot_header.write_text(snapshot_source)
    source = provider.NATIVE_CONFIGURATION_CALLER
    source = source.replace('uint32_t nowMs=100;', 'bool inputEof=false;uint32_t nowMs=100;')
    source = source.replace('if(incoming.empty()){errno=EAGAIN;return -1;}', 'if(inputEof)return 0;if(incoming.empty()){errno=EAGAIN;return -1;}')
    source = source.replace('int esp_timer_create(const esp_timer_create_args_t*,esp_timer_handle_t*p){*p=(void*)1;return 0;}',
        'static void(*realTimer)(void*)=nullptr;int esp_timer_create(const esp_timer_create_args_t *a,esp_timer_handle_t*p){realTimer=a->callback;*p=(void*)1;return 0;}')
    source = source.replace('assert(argc==2);', 'assert(argc==3);std::string scenario=argv[2];')
    source = source.replace('int main(', '#include \"'+str(ROOT/'src/control/motors.cpp')+'\"\nint main(')
    source = source.rsplit('}', 1)[0] + CALLER_MAIN + '\n}\n'
    (build/'caller.cpp').write_text(source)
    result = subprocess.run([shutil.which('clang++'), '-std=c++11','-O1','-Wall','-Wextra','-Werror',
        '-Wno-deprecated-declarations','-fsanitize=address,undefined','-DRRV2_PROTOCOL_MODE=1','-DCAMERA_OV=0',
        '-I',str(build),'-I',str(ROOT/'include'),'-I',str(ROOT/'src'),str(build/'caller.cpp'),
        *(p for p in provider.local_caller_sources(1) if p != str(ROOT/"src/control/motors.cpp")),str(ROOT/'src/network/diagnostics.cpp'),
        *([] if sys.platform == 'darwin' else ['-lcrypto']),'-o',str(build/'caller')],capture_output=True,text=True)
    assert result.returncode == 0,result.stderr
    return build/'caller',sdk,provider


CALLER_MAIN = r'''
 // Real app setup has bound this captured USB start callback and real network
 // retirement. Synthetic public observations are explicit, never actual grid proof.
 assert(usb::localStart);assert(!control::motorPercent(true)&&!control::motorPercent(false));
 control::configuration::LocalConfig geometry;assert(control::readLocalConfig(geometry).ok());
 auto observation=[&](){assert(safety_fixture::enable(geometry,{1,bootId},uint64_t(nowMs)*1000,3,uint64_t(nowMs)));};
 const bool horizonTest=scenario=="horizon-fresh"||scenario=="horizon-aged"||scenario=="horizon-expired";
 safety_fixture::horizonScene=horizonTest;
 safety_fixture::poseAgeUs=scenario=="horizon-aged"?60000:scenario=="horizon-expired"?110000:0;
 const uint32_t observedAt=nowMs;
 observation();app::loop();assert(!control::motorPercent(true)&&!control::motorPercent(false));
 if(scenario=="slew"||scenario=="envelope-shrink"||horizonTest) {
   using namespace protocol;
   FeatureRequest r{};r.kind=RequestKind::authority;r.selected_features=15;
   r.authority={{{1,bootId,guard.session},50},AuthorityAction::acquire,77,0,geometry.revision.config_epoch,100,geometry.revision.active_hash};
   if(horizonTest)r.authority.lease_ms=250;
   FeatureReplyBuffer response;assert(control::dispatchFeature(r,response).ok()&&!response.events[0].command.result);
   uint64_t epoch=0;for(size_t i=0;i<response.events[1].diagnostic.metric_count;++i)if(response.events[1].diagnostic.metrics[i].id==12)epoch=response.events[1].diagnostic.metrics[i].bits;
   const double metres=3.141592653589793*geometry.wheels[0].diameter_m/geometry.wheels[0].counts_per_rev;
   StateSample observed;++nowMs;assert(control::captureState(observed));r.kind=RequestKind::motion;
   r.motion={{{1,bootId,guard.session},51},MotionOpcode::drive_speed,77,epoch,geometry.revision.config_epoch,observed.stamp.acquisition_id,geometry.revision.active_hash,int16_t(.18/metres),int16_t(.18/metres),100,false};
   if(horizonTest){
     r.motion.lease_ms=250;assert(control::dispatchFeature(r,response).ok());
     if(scenario=="horizon-expired"){assert(response.events[0].command.result);return 0;}
     assert(!response.events[0].command.result);realTimer(nullptr);assert(control::motorPercent(true)>0);
     const auto deadline=observedAt+100-uint32_t(safety_fixture::poseAgeUs/1000);
     assert(control::motStopAt[0]==deadline&&control::motStopAt[1]==deadline);
     nowMs=deadline;realTimer(nullptr);assert(!control::motorPercent(true)&&!control::motorPercent(false));return 0;
   }
   assert(control::dispatchFeature(r,response).ok()&&!response.events[0].command.result);
   for(unsigned i=0;i<6;++i){nowMs+=10;realTimer(nullptr);}
   assert(control::limitedCps[0]*metres>.17&&control::limitedCps[1]*metres>.17);
   ++nowMs;assert(control::captureState(observed));r.motion.observed_state_id=observed.stamp.acquisition_id;r.motion.meta.command_seq++;
   r.motion.left=0;r.motion.right=int16_t(.02/metres);
   assert(control::dispatchFeature(r,response).ok()&&!response.events[0].command.result);
   for(unsigned i=0;i<3;++i){nowMs+=5;realTimer(nullptr);
     const double l=control::limitedCps[1]*metres,right=control::limitedCps[0]*metres;
     assert(l>0&&fabs(right-l)<=.020001&&fabs(right-l)/geometry.track_width_m<=1.000001);
   }
   if(scenario=="envelope-shrink") {
     // New straight target does not erase residual curved slew. Losing the turn
     // envelope must veto that residual motion, even though straight is clear.
     ++nowMs;assert(control::captureState(observed));r.motion.observed_state_id=observed.stamp.acquisition_id;r.motion.meta.command_seq++;
     r.motion.left=r.motion.right=int16_t(.08/metres);
     assert(control::dispatchFeature(r,response).ok()&&!response.events[0].command.result);
     safety_fixture::shrinkEnvelope=true;observation();control::serviceLocal();
     assert(!control::motorPercent(true)&&!control::motorPercent(false));
   }
   control::stopAllMotors();assert(!control::limitedCps[0]&&!control::limitedCps[1]);return 0;
 }
 assert(usb::localStart().ok());
 for(unsigned i=0;i<5;++i){nowMs+=20;observation();app::loop();assert(realTimer);realTimer(nullptr);}
 assert(control::motorPercent(true)>0&&control::motorPercent(false)>0);
 // A staged remote document cannot survive ordinary retirement even when
 // explicitly authorized local_safe exploration does survive.
 protocol::FeatureRequest staged{};staged.kind=protocol::RequestKind::config;
 staged.config.meta={{1,bootId,guard.session},100};staged.config.transaction_id=2;
 staged.config.action=protocol::ConfigAction::begin;staged.config.total_bytes=doc.size();staged.config.schema_version=1;staged.config.hash=hash;
 protocol::FeatureReplyBuffer reply;assert(control::dispatchFeature(staged,reply).ok()&&!reply.count);
 if(scenario=="loss"||scenario=="stop-policy") {inputEof=true;poll();assert(sock<0);}
 else if(scenario=="explicit-stop")fleetStopSession();
 else if(scenario=="crash"){nowMs+=101;realTimer(nullptr);}
 else assert(false);
 if(scenario=="loss"){
   assert(control::motorPercent(true)>0);nowMs+=20;observation();app::loop();realTimer(nullptr);assert(control::motorPercent(true)>0);
 } else {assert(!control::motorPercent(true)&&!control::motorPercent(false));nowMs+=20;observation();app::loop();assert(!control::motorPercent(true));}
 if(scenario!="crash") {
   staged.config.action=protocol::ConfigAction::commit;staged.config.total_bytes=staged.config.schema_version=0;
   assert(control::dispatchFeature(staged,reply).ok()&&reply.count==1&&reply.events[0].config.result==protocol::config_wire::aborted);
 }
 control::stopAllMotors();
'''


@pytest.mark.parametrize('scenario',['loss','stop-policy','explicit-stop','crash','slew','envelope-shrink','horizon-fresh','horizon-aged','horizon-expired'])
def test_real_app_start_and_network_retirement(caller_binary,tmp_path,scenario):
    import json
    binary,sdk,provider=caller_binary
    provider.test_actual_control_service_persistence_and_motor_barrier(sdk,tmp_path)
    path=tmp_path/'configuration.json';doc=json.loads(path.read_bytes())
    doc['policy']['motion']['disconnected_policy']='stop' if scenario=='stop-policy' else 'local_safe'
    if scenario in ('slew','envelope-shrink','horizon-fresh','horizon-aged','horizon-expired'):
        doc['policy']['motion']['max_speed_mps']=.2
        doc['policy']['motion']['max_acceleration_mps2']=3
    if scenario.startswith('horizon-'):
        doc['policy']['motion']['stop_margin_m']=0
    path.write_bytes(provider.canonical_bytes(doc))
    result=subprocess.run([str(binary),str(path),scenario],capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr
