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
    'generation', 'revision', 'gap', 'cliff', 'unknown', 'obstacle', 'reverse', 'sparse', 'cold-shape'])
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
            value.SPARK = value.SPARK.replace('struct SparkFun_VL53L5CX {', 'void safetyFrame(unsigned,VL53L5CX_ResultsData*);\nstruct SparkFun_VL53L5CX {')
            value.SPARK = value.SPARK.replace('bool getRangingData(VL53L5CX_ResultsData *) { record("read"); return readOk; }',
                'bool getRangingData(VL53L5CX_ResultsData *out) { record("read"); if(readOk)safetyFrame(id,out);return readOk; }')
            compile_native = value.compile_native
            def compile_safety(build, name, source, actual, flags):
                return compile_native(build, name, source, actual, [*flags,
                    *(str(ROOT/'src/control'/n) for n in ['local.cpp','local_safety.cpp','explorer.cpp']),
                    str(ROOT/'src/estimation/local_grid.cpp')])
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
#include <cmath>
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
int main(int argc,char **argv){
 assert(argc==4);(void)checkedConfigure;const std::string mode=argv[1];
 control::createMotorMutex();control::beginMotors();control::bindFeatureEmitter(nullptr);
 sensors::bind({logger,::ack,banner,usbFrame,led});sensors::begin();fake::step();estimation::begin();
 assert(!control::startLocal().ok());stopped();activate(argv[2],1);
 assert(!control::startLocal().ok());stopped();
 for(unsigned i=0;i<40;++i)stepSafety();
 int8_t cells[576];estimation::GridSnapshot grid;grid.cells=cells;grid.capacity=sizeof(cells);
 assert(estimation::snapshot(grid));bool unknown=false;for(auto c:cells)unknown|=c<0;assert(unknown);
 // Demand was admitted by the actual configured grid activation, before start.
 assert(sensors::demandWanted());assert(control::startLocal().ok());
 for(unsigned i=0;i<4;++i){stepSafety();assert(safetyTimer);safetyTimer(nullptr);}
 assert(control::motorPercent(true)>0&&control::motorPercent(false)>0);
 if(mode=="cold"){assert(control::transportRetired().ok());stepSafety();safetyTimer(nullptr);assert(control::motorPercent(true)>0);}
 if(mode=="policy-stop"){assert(control::transportRetired().ok());stopped();}
 if(mode=="controller"){nowMs+=101;safetyTimer(nullptr);stopped();stepSafety();stopped();}
 if(mode=="stale"){nowMs+=201;control::serviceLocal();safetyTimer(nullptr);stopped();}
 if(mode=="cliff"){cliffScene=true;for(unsigned i=0;i<8;++i){stepSafety();safetyTimer(nullptr);}stopped();}
 if(mode=="stall"){for(unsigned i=0;i<170;++i){stepSafety(10);safetyTimer(nullptr);}stopped();}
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


@pytest.mark.parametrize('scenario', ['cold','policy-stop','controller','stale','cliff','stall','restart','reset'])
def test_actual_cold_grid_and_safety(cold_service, tmp_path, scenario):
    import json
    binary, projection = cold_service
    _, sdk, baseline = projection
    baseline.test_actual_control_service_persistence_and_motor_barrier(sdk, tmp_path)
    path = tmp_path/'configuration.json'
    doc = json.loads(path.read_bytes())
    doc['policy']['motion']['disconnected_policy'] = 'stop' if scenario == 'policy-stop' else 'local_safe'
    path.write_bytes(baseline.canonical_bytes(doc))
    result = subprocess.run([str(binary), scenario, str(path), str(path)], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
