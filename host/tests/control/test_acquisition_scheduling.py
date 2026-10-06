"""Actual acquisition owner with deterministic parked SDK tasks; no hardware proof."""
from pathlib import Path
import importlib.util
import subprocess
import pytest
ROOT=Path(__file__).resolve().parents[3]

@pytest.fixture(scope='module', params=[1,2])
def acquisition_binary(tmp_path_factory, request):
    spec=importlib.util.spec_from_file_location('acquisition_sdk',ROOT/'host/tests/foundation/test_sensor_extraction.py')
    sdk=importlib.util.module_from_spec(spec);spec.loader.exec_module(sdk)
    # Shared SDK must supply all public IMU collaborators (REQ-T11b-4).
    sdk.HARNESS=sdk.HARNESS.replace('int main(int argc,char **argv)', 'int legacy_main(int argc,char **argv)')
    sdk.HARNESS=sdk.HARNESS.replace('std::cout<<scenario<<" passed\\n";', 'std::cout<<scenario<<" passed\\n"; return 0;')
    sdk.SPARK=sdk.SPARK.replace('struct SparkFun_VL53L5CX {', 'static bool pauseReads=false,pauseConfig=false,invalidReadback=false,failSetter=false; static uint32_t readDelay=0; static uint8_t auxFrequency=0;\nstruct SparkFun_VL53L5CX {')
    sdk.SPARK=sdk.SPARK.replace('record("read"); return readOk;', 'record("read");while(pauseReads)fake::yield();nowMs+=readDelay;return readOk;')
    sdk.SPARK=sdk.SPARK.replace('return frequency;', 'while(pauseConfig)fake::yield();return invalidReadback?0:(id&&auxFrequency?auxFrequency:frequency);')
    sdk.SPARK=sdk.SPARK.replace('frequency=v; return true;', 'assert(fake::current());frequency=v; return !failSetter;')
    sdk.HARNESS=sdk.HARNESS.replace('namespace tofm {', 'bool pauseRecovery=false;\nnamespace tofm {')
    sdk.HARNESS=sdk.HARNESS.replace('assert(continued); sensorFleetFake=&f;', 'assert(fake::current());while(pauseRecovery)fake::yield();assert(continued); sensorFleetFake=&f;')
    sdk.SPARK=sdk.SPARK.replace('void record(const char *action) {', 'void record(const char *action) { assert(fake::current());')
    build=tmp_path_factory.mktemp('acquisition-owner')
    # Compile the real source in this TU so boundary/exhaustion probes can seed
    # actual counters without a production test switch or billions of captures.
    source=sdk.HARNESS+'\n#include "'+str(ROOT/'src/sensors/service.cpp')+'"\n'+(ROOT/'host/tests/control/acquisition_harness.cpp').read_text()
    empty=build/'empty.cpp';empty.write_text('')
    return sdk.compile_native(build,'owner',source,str(empty),[f'-DVL53L5CX_NB_TARGET_PER_ZONE={request.param}'])

@pytest.mark.parametrize('scenario',['health_only','demand','power','busy_power','wake_failure','acquisition','partial','recovery','upload_timeout','imu',
                                     'snapshot','capacity','commands','queue','contention','ids','led_boundary','imu_boundary','readback','setter_failure','delayed_read','delayed_config','delayed_recovery','generation_limit','ordinal_limit','clock','health','ttl','command_validation','recovery_ids','readers','idle_config','imu_rejected','imu_pending_boundary','wake_rate','deferred_recovery','tags','malformed_command','applied_rates'])
def test_actual_acquisition_owner(acquisition_binary,scenario):
    subprocess.run([str(acquisition_binary),scenario],check=True,capture_output=True,text=True,timeout=15)

DRIVER_SPI = r'''
#pragma once
#define FSPI 0
#define MSBFIRST 1
#define SPI_MODE3 3
struct SPISettings { SPISettings(unsigned,int,int){} };
struct SPIClass { explicit SPIClass(int){} void begin(int,int,int,int){} void setDataMode(int){}
 void beginTransaction(SPISettings){} unsigned char transfer(unsigned char){return 0;}
 void transferBytes(unsigned char *,unsigned char *out,unsigned n){memset(out,0,n);} void endTransaction(){} };
'''

@pytest.fixture(scope='module', params=['bno085','wt901'])
def actual_imu_driver(request,tmp_path_factory):
    spec=importlib.util.spec_from_file_location('driver_sdk',ROOT/'host/tests/foundation/test_sensor_extraction.py')
    sdk=importlib.util.module_from_spec(spec);spec.loader.exec_module(sdk)
    sdk.ARDUINO += '\n#include <atomic>\n#include <cstdarg>\n#include <cmath>\n#define PI 3.14159265358979323846\ninline unsigned uxQueueMessagesWaiting(QueueHandle_t q){return static_cast<fake::Queue *>(q)->items.size();}\n'
    sdk.TIMER='#pragma once\n#include <stdint.h>\nextern int64_t driverClock;\ninline int64_t esp_timer_get_time(){return driverClock;}\n'
    sdk.WIRE=sdk.WIRE.replace(' int requestFrom(int, int n) { return n; }',' int available(){return 0;}\n int requestFrom(int, int n) { extern int64_t driverClock;extern int readDelayUs;driverClock+=readDelayUs;return n; }')
    sdk.WIRE=sdk.WIRE.replace('int read() { return 0; }','int read() { extern int readByte;return readByte; }')
    build=tmp_path_factory.mktemp('driver-'+request.param);(build/'SPI.h').write_text(DRIVER_SPI)
    production=ROOT/('src/sensors/imu_'+request.param+'.cpp')
    source=r'''
#include "Arduino.h"
#include "Wire.h"
uint32_t nowMs=100;int64_t driverClock=100000;int readDelayUs=0,readByte=0;
std::vector<std::string> events;SerialType Serial;TwoWire Wire,Wire1;void (*taskFn)(void *)=nullptr;
#include "PRODUCTION"
void observation(){
#ifdef RRV2_IMU_WT901
 imu::configured=true;Wire.found=true;nowMs+=20;imu::poll(Wire,1000000);
#else
 uint8_t rv[12]={8,0,3,0,0,0,0,0,0,0,0,64};rv[4]=readByte;imu::parseInputReports(rv,sizeof(rv));
#endif
}
int main(int argc,char **argv){
 assert(argc==2);std::string scenario=argv[1];
 using namespace imu;
 observation();assert(sample.acquisition_id==1&&sample.acquired_us==100000);
 if(scenario=="concurrent"){
  std::atomic<bool> done(false);std::thread reader([&]{Sample v;while(!done.load()){latest(v);assert(v.acquisition_id&&v.acquired_us==99999+v.acquisition_id);stats();}});
  for(int i=0;i<500;++i){++driverClock;observation();}done.store(true);reader.join();return 0;
 }
 if(scenario=="reject_zero")driverClock=0;
 else if(scenario=="reject_backward")driverClock=99999;
 else if(scenario=="exhausted")nextAcquisition=0;
 else if(scenario=="last_id")nextAcquisition=UINT64_MAX;
 else if(scenario=="completion")readDelayUs=7000;
 readByte=19;
 if(scenario=="ring"){
  for(int i=0;i<40;++i){++driverClock;observation();}
  Sample all[40];size_t n=drain(all,40);assert(n==RING);for(size_t i=1;i<n;++i)assert(all[i].acquisition_id==all[i-1].acquisition_id+1);
  Sample newest;assert(latest(newest)&&newest.acquisition_id==41);assert(!latest(newest));return 0;
 }
 observation();Sample latestValue,ringValues[4];assert(latest(latestValue));size_t count=drain(ringValues,4);
 if(scenario=="last_id"){
  assert(latestValue.acquisition_id==UINT64_MAX&&nextAcquisition==0&&count==2);++driverClock;observation();assert(!latest(latestValue));assert(drain(ringValues,4)==0);
 }else if(scenario=="completion"){
#ifdef RRV2_IMU_WT901
  assert(latestValue.acquired_us==107000);
#else
  assert(latestValue.acquired_us==100000);
#endif
  assert(latestValue.acquisition_id==2&&count==2);
 }else{
  assert(count==1&&latestValue.acquisition_id==1&&latestValue.acquired_us==100000);
  assert(memcmp(latestValue.q,ringValues[0].q,sizeof(latestValue.q))==0);
  assert(memcmp(latestValue.accel,ringValues[0].accel,sizeof(latestValue.accel))==0);
  assert(latestValue.accuracy==ringValues[0].accuracy&&nextAcquisition==(scenario=="exhausted"?0:2));
 }
 // Delayed readers preserve driver time and cannot mutate the cache.
 driverClock+=100000;latestValue.q[0]=99;Sample retained;latest(retained);assert(retained.q[0]!=99);
 assert(retained.acquired_us==ringValues[count-1].acquired_us);
}
'''.replace('PRODUCTION',str(production))
    empty=build/'empty.cpp';empty.write_text('')
    defines=['-DRRV2_IMU_WT901'] if request.param=='wt901' else []
    return sdk.compile_native(build,'actual_driver',source,str(empty),defines)

@pytest.mark.parametrize('scenario',['reject_zero','reject_backward','exhausted','last_id','completion','ring','concurrent'])
def test_actual_driver_admission_cache_and_time(actual_imu_driver,scenario):
    subprocess.run([str(actual_imu_driver),scenario],check=True,capture_output=True,text=True,timeout=10)

@pytest.mark.parametrize('pattern',[1,2])
def test_actual_pin_pattern_does_not_start_bus(tmp_path,pattern):
    spec=importlib.util.spec_from_file_location('pattern_sdk',ROOT/'host/tests/foundation/test_sensor_extraction.py')
    sdk=importlib.util.module_from_spec(spec);spec.loader.exec_module(sdk)
    source=sdk.HARNESS.replace('int main(int argc,char **argv)','int legacy_main(int argc,char **argv)')+r'''
int main(){start(false);ownerStep();assert(assignments==0&&!sensors::online());assert(!has("bus-begin")&&!has("recover"));
 const int pins[]={I2C1_SCL_PIN,I2C1_SDA_PIN,TOF_SEL_A_PIN,TOF_SEL_B_PIN,I2C2_SDA_PIN,I2C2_SCL_PIN,IMU_SCK_PIN,IMU_MISO_PIN,IMU_MOSI_PIN,IMU_CS_PIN,IMU_INT_PIN,IMU_RST_PIN};
 const int values[]={0,1,1,0,1,0,1,0,1,0,1,0};
 for(unsigned i=0;i<12;++i)assert(has("gpio:"+std::to_string(pins[i])+":"+std::to_string(RRV2_PIN_PATTERN==2?!values[i]:values[i])));
 assert(sensors::submitUsbCommand("START",nullptr).code==protocol::Code::unsupported);assert(!sensors::requestRecovery(0).accepted);
}
'''
    binary=sdk.compile_native(tmp_path,'pattern',source,'src/sensors/service.cpp',['-DRRV2_PIN_PATTERN='+str(pattern)])
    subprocess.run([str(binary)],check=True,capture_output=True,text=True,timeout=10)

@pytest.mark.parametrize('failure',['queue','task'])
def test_actual_owner_allocation_failure_is_bounded(tmp_path,failure):
    spec=importlib.util.spec_from_file_location('allocation_sdk',ROOT/'host/tests/foundation/test_sensor_extraction.py')
    sdk=importlib.util.module_from_spec(spec);spec.loader.exec_module(sdk)
    sdk.ARDUINO=sdk.ARDUINO.replace('inline QueueHandle_t xQueueCreate(int count,int size){','inline QueueHandle_t xQueueCreate(int count,int size){\n extern int allocations;++allocations;'+('return nullptr;' if failure=='queue' else ''))
    if failure=='task':
        sdk.ARDUINO=sdk.ARDUINO.replace(' assert(stack==8192',' return pdFALSE;\n assert(stack==8192')
    source=sdk.HARNESS.replace('int main(int argc,char **argv)','int legacy_main(int argc,char **argv)')+r'''
int allocations=0;
int main(){for(unsigned i=0;i<100;++i)sensors::begin();assert(allocations==1&&fake::tasks().empty());
 assert(!sensors::online()&&sensors::submitUsbCommand("START",nullptr).code==protocol::Code::not_ready);
 assert(!sensors::requestRecovery(0).accepted);sensors::SensorSnapshot out;assert(!sensors::snapshot(out));}
'''
    binary=sdk.compile_native(tmp_path,'allocation',source,'src/sensors/service.cpp',[])
    subprocess.run([str(binary)],check=True,capture_output=True,text=True,timeout=10)
