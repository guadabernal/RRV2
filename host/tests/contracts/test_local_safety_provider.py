"""SDK and synthetic public-observation compatibility; no unfinished safety owner."""
from pathlib import Path
import ast
import importlib.util
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT/'host'), str(ROOT/'host/tests/control')]
import test_config_activation as config


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT/path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


def function(source, signature):
    start = source.index(signature)
    at = source.index('{', start); depth = 1; end = at+1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}'); end += 1
    return source[start:end]


def compile_cpp(build, source, *extras):
    path = build/'test.cpp'; path.write_text(source)
    binary = build/'test'
    result = subprocess.run([shutil.which('clang++') or shutil.which('g++'), '-std=c++11',
        '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined', '-fno-omit-frame-pointer',
        '-I', str(build), '-I', str(ROOT/'include'), str(path), *map(str, extras), '-o', str(binary)],
        capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return binary


@pytest.fixture(params=['motor', 'config', 'caller', 'acquisition'])
def semaphore_binary(request, tmp_path):
    motor = module('local_motor_sdk', 'host/tests/foundation/test_motor_extraction.py')
    source = {'motor': lambda: (ROOT/'host/tests/foundation/motor_harness.cpp').read_text(),
              'config': lambda: (ROOT/'host/tests/control/config_harness.cpp').read_text(),
              'caller': lambda: config.NATIVE_CONFIGURATION_CALLER,
              'acquisition': lambda: module('local_acquisition_sdk', 'host/tests/control/test_acquisition_configuration.py').INTEGRATED_MAIN}[request.param]()
    declaration = motor.ARDUINO
    if request.param == 'acquisition':
        tree = ast.parse((ROOT/'host/tests/control/test_acquisition_configuration.py').read_text())
        strings = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and type(n.value) is str
                   and 'int xSemaphoreTake(SemaphoreHandle_t,uint32_t);' in n.value]
        assert len(strings) == 1
        declaration += strings[0]
    (tmp_path/'Arduino.h').write_text(declaration)
    take = function(source, 'int xSemaphoreTake(')
    give = function(source, 'void xSemaphoreGive(')
    foundation = request.param == 'motor'
    code = '''#include "Arduino.h"
#include <type_traits>
#include <cstring>
static bool locked=false;static int locks=0,unlocks=0,motorLock=0;
namespace fake {static bool task=false;bool current(){return task;}}
'''+take+'\n'+give+r'''
static_assert(std::is_same<decltype(xSemaphoreTake(nullptr,0)),int>::value,"integral SDK result");
int main(int argc,char **argv){
 assert(argc==2);const char *mode=argv[1];
 const auto mutex=MUTEX;
 if(!strcmp(mode,"mutex")){xSemaphoreTake(nullptr,0);return 0;}
 if(!strcmp(mode,"wait")){xSemaphoreTake(mutex,1);return 0;}
 if(!strcmp(mode,"task")){fake::task=true;xSemaphoreTake(mutex,0);return 0;}
 assert(xSemaphoreTake(mutex,0)==1);assert(HELD);
 const int beforeLocks=locks,beforeUnlocks=unlocks,beforeMotor=motorLock;
 if(!strcmp(mode,"blocking")){xSemaphoreTake(mutex,portMAX_DELAY);return 0;}
 if(!strcmp(mode,"task-held")){fake::task=true;xSemaphoreTake(mutex,0);return 0;}
 assert(xSemaphoreTake(mutex,0)==0);assert(HELD);
 assert(locks==beforeLocks&&unlocks==beforeUnlocks&&motorLock==beforeMotor);
 xSemaphoreGive(mutex);assert(!(HELD));
 assert(xSemaphoreTake(mutex,portMAX_DELAY)==1);assert(HELD);xSemaphoreGive(mutex);
 assert(!(HELD)&&locks==unlocks);return 0;
}
'''
    code = code.replace('MUTEX', 'static_cast<void*>(&locked)' if foundation else 'static_cast<void*>(reinterpret_cast<void*>(1))')
    code = code.replace('HELD', 'locked' if foundation else 'motorLock==1')
    # Globals unused by each exact fake are referenced without changing its body.
    code = code.replace('assert(argc==2);', 'assert(argc==2);(void)locked;(void)locks;(void)unlocks;(void)motorLock;')
    return compile_cpp(tmp_path, code), request.param


@pytest.mark.parametrize('scenario', ['success', 'mutex', 'wait', 'blocking'])
def test_exact_sdk_definitions(semaphore_binary, scenario):
    binary, _ = semaphore_binary
    result = subprocess.run([str(binary), scenario], capture_output=True, text=True, timeout=5)
    assert (result.returncode == 0) == (scenario == 'success'), result.stderr


@pytest.mark.parametrize("semaphore_binary", ["acquisition"], indirect=True)
def test_acquisition_thread_assertion_precedes_even_failed_attempt(semaphore_binary):
    binary, name = semaphore_binary
    assert name == "acquisition"
    for mode in ('task', 'task-held'):
        assert subprocess.run([str(binary), mode], capture_output=True, timeout=5).returncode != 0


@pytest.mark.parametrize('marker', [None, '0', '1', '', 'true', 'false', '2', '-1', '1u', '1+0', '(1)', '01', '0x1'])
def test_strict_actual_header_selector(tmp_path, marker):
    (tmp_path/'control').mkdir()
    header = '#include "'+str(ROOT/'include/control/service.h')+'"\n#undef RRV2_CONTROL_LOCAL_API\n'
    if marker is not None: header += '#define RRV2_CONTROL_LOCAL_API '+marker+'\n'
    header += 'namespace control {protocol::Result startLocal();void serviceLocal();protocol::Result transportRetired();}\n'
    (tmp_path/'control/service.h').write_text(header)
    if marker in (None, '0', '1'):
        version = config.local_api_version(tmp_path)
        assert version == (marker == '1')
        names = [Path(p).name for p in config.local_caller_sources(version)]
        assert names == ['configuration.cpp','config_validation.cpp','config_storage.cpp','motors.cpp','service.cpp','arbiter.cpp'] + (
            ['local.cpp','local_safety.cpp','explorer.cpp','local_grid.cpp'] if version else [])
    else:
        with pytest.raises(AssertionError): config.local_api_version(tmp_path)


@pytest.mark.parametrize('missing', ['startLocal', 'serviceLocal', 'transportRetired'])
def test_partial_marker_one_is_rejected(tmp_path, missing):
    (tmp_path/'control').mkdir()
    declarations = {'startLocal':'protocol::Result startLocal();', 'serviceLocal':'void serviceLocal();',
                    'transportRetired':'protocol::Result transportRetired();'}
    (tmp_path/'control/service.h').write_text('#include "protocol/features.h"\n#define RRV2_CONTROL_LOCAL_API 1\nnamespace control {'+
        ''.join(value for key,value in declarations.items() if key != missing)+'}\n')
    with pytest.raises(AssertionError): config.local_api_version(tmp_path)


@pytest.fixture(scope='module')
def observation_binary(tmp_path_factory):
    build = tmp_path_factory.mktemp('public-safety-observations')
    (build/'esp_timer.h').write_text('#pragma once\n#include <stdint.h>\nextern int64_t fakeNow;inline int64_t esp_timer_get_time(){return fakeNow;}\n')
    (build/'local_safety_snapshots.h').write_text(config.LOCAL_SAFETY_SNAPSHOTS)
    source = r'''
#include "local_safety_snapshots.h"
#include <cassert>
#include <string>
int64_t fakeNow=1000000;
static control::configuration::LocalConfig calibrated(){
 control::configuration::LocalConfig c={};c.robot_id=1;c.revision={7,9,{}};c.revision.active_hash.bytes[4]=5;
 c.local_grid_bytes=65536;c.tof_count=3;c.tof_hz=10;c.obstacle_freshness_ms=500;
 for(unsigned i=0;i<3;++i){auto &g=c.tof[i];g.sensor_id=i;g.rows=g.columns=8;g.revision=9;
  g.horizontal_is_row=true;g.horizontal_sign=g.vertical_sign=1;g.rotation_xyzw[3]=1;
  g.translation_m[2]=.045;g.horizontal_fov_rad=g.vertical_fov_rad=.7853981633974483;
  g.min_range_m=.01;g.max_range_m=1.2;g.range_scale=1;g.exclude_bottom_rows=3;}
 return c;
}
int main(int argc,char **argv){
 assert(argc==2);std::string mode=argv[1];auto c=calibrated();
 uint8_t sensorBytes[sensors::kSnapshotCapacity];memset(sensorBytes,0x5a,sizeof(sensorBytes));
 sensors::SensorSnapshot sensorsOut={};sensorsOut.storage=sensorBytes;sensorsOut.capacity=sizeof(sensorBytes);
 sensorsOut.configuration_generation=345;const auto oldSensors=sensorsOut;
 int8_t gridBytes[576+17];memset(gridBytes,42,sizeof(gridBytes));estimation::GridSnapshot grid={};
 grid.cells=gridBytes;grid.capacity=mode=="oversized"?sizeof(gridBytes):576;grid.grid_revision=678;const auto oldGrid=grid;
 if(mode=="missing"){
  assert(!sensors::snapshot(sensorsOut)&&!estimation::snapshot(grid));
  assert(!memcmp(&sensorsOut,&oldSensors,sizeof(sensorsOut))&&!memcmp(&grid,&oldGrid,sizeof(grid)));
  for(auto b:sensorBytes)assert(b==0x5a);for(auto b:gridBytes)assert(b==42);return 0;
 }
 if(mode=="invalid"){
  c.tof[1].sensor_id=0;assert(!safety_fixture::enable(c,{1,99},fakeNow,3,8));
  assert(!sensors::snapshot(sensorsOut)&&!estimation::snapshot(grid));
  assert(!memcmp(&sensorsOut,&oldSensors,sizeof(sensorsOut))&&!memcmp(&grid,&oldGrid,sizeof(grid)));
  for(auto b:sensorBytes)assert(b==0x5a);for(auto b:gridBytes)assert(b==42);return 0;
 }
 assert(safety_fixture::enable(c,{1,99},fakeNow,3,8));
 if(mode=="short"||mode=="null"||mode=="overlap"){
  if(mode=="short"){sensorsOut.capacity=1;grid.capacity=575;}
  if(mode=="null"){sensorsOut.storage=nullptr;grid.cells=nullptr;}
  if(mode=="overlap"){sensorsOut.storage=reinterpret_cast<uint8_t*>(&sensorsOut);grid.cells=reinterpret_cast<int8_t*>(&grid);}
  const auto a=sensorsOut;const auto b=grid;
  assert(!sensors::snapshot(sensorsOut)&&!estimation::snapshot(grid));
  assert(!memcmp(&a,&sensorsOut,sizeof(a))&&!memcmp(&b,&grid,sizeof(b)));
  for(auto x:sensorBytes)assert(x==0x5a);for(auto x:gridBytes)assert(x==42);return 0;
 }
 if(mode=="future_clock"||mode=="negative_clock"){
  fakeNow=mode=="negative_clock"?-1:999999;
  assert(!estimation::snapshot(grid));
  assert(!memcmp(&grid,&oldGrid,sizeof(grid)));for(auto b:gridBytes)assert(b==42);
  assert(sensors::snapshot(sensorsOut));
  for(unsigned i=0;i<sensorsOut.sample_count;++i)assert(sensorsOut.samples[i].acquired_us==1000000);
  return 0;
 }
 if(mode=="stale")fakeNow+=1000000;
 assert(sensors::snapshot(sensorsOut)&&estimation::snapshot(grid));
 assert(sensorsOut.configuration_generation==3&&sensorsOut.revision.present&&sensorsOut.revision.value.config_epoch==7);
 assert(sensorsOut.revision.value.calibration_revision==9&&sensorsOut.revision.value.active_hash.bytes[4]==5);
 assert(protocol::equal(sensorsOut.revision.value.active_hash,grid.revision.active_hash));
 assert(sensorsOut.sample_count==3&&sensorsOut.health_count==3);
 for(unsigned i=0;i<3;++i){const auto &sample=sensorsOut.samples[i];const auto &health=sensorsOut.health[i];
  assert(sample.sensor_id==i&&sample.acquisition_id==8&&sample.acquired_us==1000000&&!sample.stamp.present);
  assert(health.sensor_id==i&&health.state==sensors::SensorState::ready&&health.last_good_us.value==1000000);
  assert(sample.payload.data>=sensorBytes&&sample.payload.data+sample.payload.size<=sensorBytes+sizeof(sensorBytes));
  estimation::DecodedTof decoded={};assert(estimation::decodeTof(i,sample.payload,{{1,99},c.revision,3,8,1000000},decoded));
  assert(decoded.resolution==64&&decoded.targets_per_zone==1);unsigned floor=0;
  for(unsigned zone=0;zone<64;++zone){const double el=((zone%8)-3.5)*c.tof[i].vertical_fov_rad/8;
   assert(decoded.zones[zone].targets_detected==1&&decoded.zones[zone].targets[0].status==5);
   if(std::sin(el)<-.05){const double range=-.045/std::sin(el);
    if(range>=.01&&range<=1.2){++floor;assert(std::abs(.045+decoded.zones[zone].targets[0].distance_mm*.001*std::sin(el))<.001);}}
  }
  assert(floor>=2);
 }
 assert(grid.boot.robot_id==1&&grid.boot.boot_id==99&&grid.generation==3&&grid.odom_epoch==1&&grid.grid_revision==8);
 assert(grid.status==estimation::LocalStatus::ready&&grid.estimate.status==estimation::LocalStatus::ready);
 assert(grid.estimate.observation.acquisition_id==8&&grid.estimate.observation.acquired_us==1000000);
 for(unsigned i=0;i<3;++i)assert(grid.observations[i].present&&grid.observations[i].value.generation==3);
 assert(grid.acquired_us==1000000&&grid.oldest_us==1000000&&grid.age_us.present);
 assert(grid.age_us.value==(mode=="stale"?1000000:0));
 assert(grid.width==24&&grid.height==24&&grid.resolution_m==.1);
 for(unsigned i=0;i<sizeof(gridBytes);++i)assert(gridBytes[i]==(i<576?0:42));
 if(mode=="mismatch"){
  auto other=c;other.revision.config_epoch=9;assert(safety_fixture::enable(other,{1,123},fakeNow,4,9));
  estimation::GridSnapshot later={};int8_t laterBytes[576];later.cells=laterBytes;later.capacity=576;
  assert(estimation::snapshot(later));assert(later.revision.config_epoch==9&&later.boot.boot_id==123&&later.generation==4);
  assert(grid.revision.config_epoch==7&&grid.boot.boot_id==99&&grid.generation==3); // no retroactive rewriting
 }
 safety_fixture::disable();assert(!sensors::snapshot(sensorsOut)&&!estimation::snapshot(grid));return 0;
}
'''
    return compile_cpp(build, source, ROOT/'src/estimation/local_grid.cpp')


@pytest.mark.parametrize('case', ['missing','valid','invalid','short','null','overlap','stale','mismatch','future_clock','negative_clock','oversized'])
def test_public_snapshot_helper_and_actual_tof_decoder(observation_binary, case):
    result = subprocess.run([str(observation_binary), case], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stderr


def test_actual_generated_usb_binding_only_captures(tmp_path):
    source = config.NATIVE_CONFIGURATION_CALLER
    body = function(source, 'protocol::Result bindLocalControl(')
    code = '#include "protocol/usb.h"\n#include <cassert>\nnamespace usb {static protocol::Result (*localStart)()=nullptr;\n'+body+'}\n'+r'''
static int calls=0;static protocol::Result start(){++calls;return {protocol::Code::ok};}
int main(){assert(usb::bindLocalControl(nullptr).code==protocol::Code::invalid);
 assert(usb::bindLocalControl(start).ok());assert(calls==0&&usb::localStart==start);
 assert(usb::bindLocalControl(start).code==protocol::Code::conflict);assert(calls==0);}
'''
    binary = compile_cpp(tmp_path, code)
    subprocess.run([str(binary)], check=True, capture_output=True)


@pytest.mark.parametrize('marker', [None, '0', '1'])
def test_actual_authority_setup_branch_routes_only_declared_owner(tmp_path, marker):
    """Compile the real setup snippet; synthetic owner only records public reads."""
    harness = (ROOT/'host/tests/control/authority_harness.cpp').read_text()
    start = harness.index('#if defined(RRV2_CONTROL_LOCAL_API)')
    setup = harness[start:harness.index('#endif', start)+len('#endif')]
    (tmp_path/'local_safety_snapshots.h').write_text(config.LOCAL_SAFETY_SNAPSHOTS)
    (tmp_path/'esp_timer.h').write_text('#pragma once\n#include <stdint.h>\ninline int64_t esp_timer_get_time(){return 123000;}\n')
    source = '#include "control/service.h"\n#undef RRV2_CONTROL_LOCAL_API\n'
    if marker is not None: source += '#define RRV2_CONTROL_LOCAL_API '+marker+'\n'
    source += r'''
#include "local_safety_snapshots.h"
#include <cassert>
static unsigned reads=0,calls=0;
namespace control {
protocol::Result readLocalConfig(configuration::LocalConfig &c){
 ++reads;c={};c.robot_id=1;c.revision={7,2,{}};c.revision.active_hash.bytes[0]=5;
 c.local_grid_bytes=65536;c.tof_count=1;auto &g=c.tof[0];g.rows=g.columns=4;
 g.horizontal_sign=g.vertical_sign=1;g.rotation_xyzw[3]=1;g.horizontal_fov_rad=g.vertical_fov_rad=.7;
 g.min_range_m=.01;g.max_range_m=1.2;g.range_scale=1;g.translation_m[2]=.045;
 return {protocol::Code::ok};
}
void serviceLocal(){
 ++calls;uint8_t bytes[sensors::kSnapshotCapacity];sensors::SensorSnapshot s={};s.storage=bytes;s.capacity=sizeof(bytes);
 int8_t cells[24*24];estimation::GridSnapshot g={};g.cells=cells;g.capacity=sizeof(cells);
 assert(sensors::snapshot(s)&&estimation::snapshot(g));
 assert(s.revision.value.config_epoch==7&&g.revision.config_epoch==7&&g.boot.robot_id==1&&g.boot.boot_id==99);
 assert(s.samples[0].acquired_us==123000&&g.acquired_us==123000);
}
}
int main(){struct {uint64_t id;}guard={1};uint64_t bootId=99;uint32_t nowMs=123;
 (void)guard;(void)bootId;(void)nowMs;
'''+setup+'\n assert(reads==EXPECTED&&calls==EXPECTED);}\n'
    source = source.replace('EXPECTED', '1' if marker == '1' else '0')
    binary = compile_cpp(tmp_path, source, ROOT/'src/estimation/local_grid.cpp')
    subprocess.run([str(binary)], check=True, capture_output=True)


@pytest.mark.parametrize('marker', [None, '0', '1', '', 'true', '2', '1u', '1+0', '(1)', '01'])
def test_sensor_demand_caller_uses_actual_strict_source_selection(tmp_path, marker):
    """Execute the actual fixture assembly; only its final compiler is captured.

    The existing public-header probe still compiles/runs. No unfinished local
    implementation is imported, linked or replaced with a production stub.
    """
    from types import SimpleNamespace
    prerequisite = tmp_path/'prerequisite'
    (prerequisite/'control').mkdir(parents=True)
    header = '#include "protocol/features.h"\n'
    if marker is not None:
        header += '#define RRV2_CONTROL_LOCAL_API '+marker+'\n'
    header += 'namespace control {protocol::Result startLocal();void serviceLocal();protocol::Result transportRetired();}\n'
    (prerequisite/'control/service.h').write_text(header)
    (prerequisite/'esp_timer.h').write_text('inline long timer(){return 123456;}\n')
    build = tmp_path/'build'
    def mktemp(name):
        assert name == 'demand-native-caller'
        build.mkdir()
        return build
    calls = []
    def capture(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=0, stderr='')
    tree = ast.parse((ROOT/'host/tests/control/test_sensor_policy.py').read_text())
    fixture = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'native_demand_caller')
    fixture.decorator_list = []
    namespace = dict(config_tests=config, ROOT=ROOT, shutil=shutil, sys=sys,
                     subprocess=SimpleNamespace(run=capture))
    exec(compile(ast.Module(body=[fixture], type_ignores=[]), '<actual demand fixture>', 'exec'), namespace)
    invoke = lambda: namespace['native_demand_caller'](prerequisite/'caller', SimpleNamespace(mktemp=mktemp))
    if marker not in (None, '0', '1'):
        with pytest.raises(AssertionError):
            invoke()
        assert calls == []  # Never compile the caller after a rejected declaration.
        return
    assert invoke() == build/'caller'
    assert len(calls) == 1
    old = ['configuration.cpp','config_validation.cpp','config_storage.cpp','motors.cpp','service.cpp','arbiter.cpp']
    expected = [str(ROOT/'src/control'/name) for name in old]
    if marker == '1':
        expected += [str(ROOT/'src/control'/name) for name in ('local.cpp','local_safety.cpp','explorer.cpp')]
        expected += [str(ROOT/'src/estimation/local_grid.cpp')]
    assert [arg for arg in calls[0] if arg.endswith('.cpp')] == [
        str(build/'caller.cpp'), *expected, str(ROOT/'src/network/diagnostics.cpp')]
    assert '-DRRV2_PROTOCOL_MODE=1' in calls[0]
    assert '-fsanitize=address,undefined' in calls[0]
