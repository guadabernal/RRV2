"""Actual app, network, control, sensor owner and IMU drivers with fake SDKs."""
import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys
import pytest

ROOT = Path(__file__).resolve().parents[3]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


@pytest.fixture(scope='module', params=[('bno085',0),('bno085',1),('bno085',2),('wt901',0),('wt901',1),('wt901',2)])
def composed(request, tmp_path_factory):
    return build_composed(*request.param, tmp_path_factory)


def build_composed(driver_name, mode, tmp_path_factory, *, lifecycle=False, runtime_source=None, harness_source=None):
    sensor = load('capture_sensor', 'host/tests/foundation/test_sensor_extraction.py')
    network = load('capture_network', 'host/tests/foundation/test_native_network_binding.py')
    control = load('capture_control', 'host/tests/control/test_config_activation.py')
    motor = load('capture_motor', 'host/tests/foundation/test_motor_extraction.py')
    build = tmp_path_factory.mktemp('capture-' + driver_name)
    arduino = sensor.ARDUINO.replace('bool open = true;', 'void begin(int){} void setTxTimeoutMs(int){} bool open = true;')
    arduino = arduino.replace('assert(stack==8192&&pri==1&&core==1&&fake::tasks().size()<4);', 'assert(stack>0&&pri>0&&core>=0&&fake::tasks().size()<4);')
    arduino = arduino.replace('const char *,int stack', 'const char *name,int stack').replace(' assert(stack>0', ' if(!strcmp(name,"imu"))return pdPASS;\n assert(stack>0')
    arduino += '\n#include <cmath>\n#include <cstdarg>\n#define PI 3.14159265358979323846\n#define INPUT 0\n#define IRAM_ATTR\n#define CHANGE 3\n#define configASSERT(x) assert(x)\n'
    arduino += motor.ARDUINO[motor.ARDUINO.index('using SemaphoreHandle_t'):motor.ARDUINO.index('uint32_t millis();')]
    arduino += motor.ARDUINO[motor.ARDUINO.index('int digitalPinToInterrupt'):]
    arduino += '\nextern uint32_t forcedRandom;inline uint32_t esp_random(){static uint32_t n=100;return forcedRandom?forcedRandom:++n;}\ninline unsigned uxQueueMessagesWaiting(QueueHandle_t q){return static_cast<fake::Queue *>(q)->items.size();}\n'
    arduino += 'struct Esp {uint64_t getEfuseMac(){return 1;} uint32_t getFlashChipSize(){return 16777216;} uint32_t getPsramSize(){return 0;} uint32_t getFreeHeap(){return 200000;} uint32_t getMinFreeHeap(){return 180000;}};extern Esp ESP;\n'
    wifi = network.WIFI.replace('void persistent(bool)', 'struct Text {const char*c_str(){return "synthetic";}};struct Ip {Text toString(){return {};}};Text SSID(){return {};} Ip localIP(){return {};} int getTxPower(){return 44;}\n void persistent(bool)')
    spark = sensor.SPARK.replace('record("read"); return readOk;', 'record("read");extern bool parkedRead;while(parkedRead)fake::yield();return readOk;')
    wire = sensor.WIRE.replace(' int read() { return 0; }', ' int available(){return 0;}\n int read(){return 0;}')
    wire = wire.replace('int requestFrom(int, int n) { return n; }', 'int requestFrom(int, int n) {extern bool parkedImu;while(parkedImu)fake::yield();return n;}')
    spi = '''#pragma once
#define FSPI 0
#define MSBFIRST 1
#define SPI_MODE3 3
extern bool parkedImu;
struct SPISettings{SPISettings(unsigned,int,int){}};
struct SPIClass{explicit SPIClass(int){}void begin(int,int,int,int){}void setDataMode(int){}
 void beginTransaction(SPISettings){} unsigned at=0;unsigned char transfer(unsigned char){const unsigned char h[]={36,0,3,0};return h[(at++)%4];}
 void transferBytes(unsigned char*,unsigned char*out,unsigned n){while(parkedImu)fake::yield();memset(out,0,n);out[0]=1;out[10]=2;out[20]=8;out[22]=3;out[31]=64;}void endTransaction(){}};
'''
    crypto = '#pragma once\n#include <CommonCrypto/CommonDigest.h>\ninline int mbedtls_sha256_ret(const uint8_t*p,size_t n,uint8_t*out,int mode){return !mode&&CC_SHA256(p,n,out)?0:-1;}\n'
    if sys.platform!='darwin':
        crypto='#pragma once\n#include <openssl/sha.h>\ninline int mbedtls_sha256_ret(const uint8_t*p,size_t n,uint8_t*out,int mode){return !mode&&SHA256(p,n,out)?0:-1;}\n'
    files = {'Arduino.h': arduino, 'Wire.h': wire, 'SparkFun_VL53L5CX_Library.h': spark,
        'SPI.h': spi, 'WiFi.h': wifi, 'ArduinoOTA.h': network.OTA, 'esp_wifi.h': network.ESP_WIFI,
        'fleet_config.h': network.CONFIG, 'lwip/sockets.h': network.SOCKETS,
        'board_config.h': '#pragma once\n#define RRV2_BOARD_PLUS\n#define RRV2_HAS_MOTORS 1\n#define RRV2_HAS_ENCODERS 1\n#include "boards/plus.h"\n',
        'esp_timer.h': motor.TIMER + '\nextern uint32_t nowMs;\ninline int64_t esp_timer_get_time(){return int64_t(nowMs)*1000;}\n',
        'esp_system.h': '#pragma once\nenum esp_reset_reason_t { ESP_RST_UNKNOWN, ESP_RST_POWERON, ESP_RST_EXT, ESP_RST_SW, ESP_RST_PANIC, ESP_RST_INT_WDT, ESP_RST_TASK_WDT, ESP_RST_WDT, ESP_RST_DEEPSLEEP, ESP_RST_BROWNOUT, ESP_RST_SDIO };\ninline esp_reset_reason_t esp_reset_reason(){return ESP_RST_POWERON;}\n',
        'freertos/FreeRTOS.h': '#pragma once\ninline bool xPortInIsrContext(){return false;}\n',
        'nvs.h': '#pragma once\n#include <assert.h>\n' + control.SDK_NVS,
        'nvs_flash.h': '#include "nvs.h"\n', 'esp_partition.h': control.SDK_PARTITION,
        'mbedtls/sha256.h': crypto,
        'camera_stream.h': '#pragma once\nnamespace camera{inline bool boot(){return false;}inline const char*sensorName(){return "fake";}inline void service(){}}\n'}
    for name, content in files.items():
        path = build / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    network_source = (ROOT / 'src/network/fleet_network.cpp').read_text()
    network_source = network_source.replace('protocol::SessionPolicy policy({authenticate, seal});', r'''bool retireOnSeal=false,failOnSeal=false;uint32_t retiredSequence=0;
bool selectionSeal(const fleet_contract::Frame &frame,fleet_contract::Frame &out){
 if(retireOnSeal&&(frame.kind==fleet::TOF||frame.kind==fleet::IMU)){
  retireOnSeal=false;retiredSequence=frame.seq;sensors::capture::retire();
 }
 if(failOnSeal)return false;
 return seal(frame,out);
}
protocol::SessionPolicy policy({authenticate, selectionSeal});''')
    (build / 'network').mkdir()
    (build / 'network/fleet_network.cpp').write_text(network_source)
    source = control.NATIVE_CONFIGURATION_CALLER.split('int main(int argc')[0]
    if runtime_source is not None:
        source = source.replace('#include "app/runtime.cpp"', f'#include "{runtime_source}"')
    source = source.replace('SerialPort Serial;', 'SerialType Serial;\nstd::vector<std::string> events;TwoWire Wire,Wire1;void(*taskFn)(void*)=nullptr;bool parkedRead=false,parkedImu=false;uint32_t forcedRandom=0;')
    source = source.replace('uint32_t millis(){return nowMs;}\nvoid pinMode(int,int){}void digitalWrite(int,int){}int digitalRead(int){return 0;}\n', '')
    source = source.replace('#include "local_safety_snapshots.h"', '')
    source = source.replace('void sendFrame(const uint8_t*,size_t){}', 'void sendFrame(const uint8_t*,size_t);')
    source=source.replace('static std::deque<uint8_t> incoming;', 'static size_t sendLimit=10000;static std::deque<uint8_t> incoming;').replace('auto*b=static_cast<const uint8_t*>(p);output.insert', 'if(!sendLimit){errno=EAGAIN;return -1;}n=std::min(n,sendLimit);auto*b=static_cast<const uint8_t*>(p);output.insert')
    source += '''
namespace control {protocol::Result startLocal(){return {protocol::Code::not_ready};}void serviceLocal(){}}
namespace usb {bool replacement=false;void sendFrame(const uint8_t*,size_t){if(replacement){replacement=false;nowMs+=10;fake::step();}}uint8_t commandedLedDuty(){return 0;}void captureFrameLed(uint8_t&a,uint8_t&b,uint8_t&c){a=b=c=0;}
 protocol::Result bindSensorCommands(const SensorCommandAdapter&){return {protocol::Code::ok};}}
namespace tofm {
volatile uint32_t uploadStartedMs=0;
Fleet::Fleet(){for(int i=0;i<N;++i){sensor[i].id=i;bus[i]=&Wire;}}
void busRecover(int,int,Print*){}const char*resultName(Result){return "OK";}bool anySensor(Fleet&){return true;}
Result assignAll(Fleet&f,Print&,uint32_t,bool){for(int i=0;i<N;++i)f.present[i]=true;return OK;}}
extern void driverObservation();
'''
    if lifecycle:
        source='#include <atomic>\n#include "protocol/features.h"\n#include "sensors/capture.h"\n#define private public\n#include "control/lifecycle.h"\n#undef private\n'+source
        source=source.replace('o.supported=3;', 'o.supported=15|fleet_contract::LIFECYCLE_FEATURE;')
        source=source.replace('namespace estimation {void begin(){}void service(){}protocol::Result requestReset(){return {protocol::Code::unsupported};}}', '')
    source += harness_source if harness_source is not None else (ROOT / ('host/tests/control/native_lifecycle_harness.cpp' if lifecycle else 'host/tests/control/native_capture_harness.cpp')).read_text()
    (build / 'composed.cpp').write_text(source)
    driver = '#include "Arduino.h"\n#include "Wire.h"\n#include "' + str(ROOT / ('src/sensors/imu_' + driver_name + '.cpp')) + '"\n'
    if driver_name == 'wt901':
        driver += 'void suspendDriverPoll(){imu::lastPollMs=nowMs;}void exhaustDriver(){imu::nextAcquisition=0;}void driverObservation(){imu::configured=true;Wire1.found=true;nowMs+=20;imu::poll(Wire1,100000);}\n'
    else:
        driver += 'void suspendDriverPoll(){}void exhaustDriver(){imu::nextAcquisition=0;}void driverObservation(){imu::isOnline=true;uint8_t ch=0;auto before=sensors::capture::begin();size_t n=imu::exchange(nullptr,ch);imu::parseInputReports(imu::rx,n,before);}\n'
    (build / 'driver.cpp').write_text(driver)
    sources = [ROOT / 'src/control' / n for n in ['configuration.cpp','config_validation.cpp','config_storage.cpp','motors.cpp','service.cpp','arbiter.cpp', 'build_facts.cpp']]
    sensor_source=build/'sensor.cpp'
    sensor_source.write_text('#include "'+str(ROOT/'src/sensors/service.cpp')+'"\nvoid seedWrap(){sensors::wireSeq[0]=UINT32_MAX;}void exhaustTof(){sensors::acquisitionIds[0]=UINT64_MAX;}\n')
    if lifecycle:
        control_source=build/'control.cpp'
        control_source.write_text('#include "'+str(ROOT/'src/control/service.cpp')+'"\nvoid exhaustState(){control::acquisition=UINT64_MAX;}\n')
        sources=[control_source if source==ROOT/'src/control/service.cpp' else source for source in sources]
        sources += [ROOT/'src/estimation/service.cpp', ROOT/'src/estimation/local_grid.cpp']
    sources += [sensor_source, ROOT / 'src/network/diagnostics.cpp', build / 'driver.cpp', build / 'composed.cpp']
    command = [shutil.which('clang++') or shutil.which('g++'), '-std=c++11', '-pthread', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-deprecated-declarations', '-Wno-mismatched-tags', '-Wno-unused-but-set-variable', '-fsanitize=address,undefined', '-fno-omit-frame-pointer', '-DRRV2_PROTOCOL_MODE='+str(mode), '-DCAMERA_OV=0', '-I', str(build), '-I', str(ROOT/'include'), '-I', str(ROOT/'src')]
    if driver_name == 'wt901':
        command += ['-DRRV2_IMU_WT901']
    binary = build/'capture'
    if sys.platform!='darwin':
        command += ['-lcrypto']
    result = subprocess.run([*command, *map(str,sources), '-o', str(binary)],capture_output=True,text=True,timeout=30)
    assert result.returncode == 0, result.stderr
    document = control.document('plus-' + driver_name)
    for sensor_config in document['calibration']['sensors']:
        if sensor_config['kind']=='tof':
            sensor_config['tof'].update(rows=4,columns=4)
    def word_hash(words):
        result=2166136261
        for word in words:
            for byte in int(word).to_bytes(4,'little'):
                result=((result^byte)*16777619)&0xffffffff
        return result
    pins=[5,6,3,4,1,43,2,44,8,7,41,42,3,9,10] + ([] if driver_name=='wt901' else [13,12,11,38,39,40])
    layout=[0x9000,0x5000,0xe000,0x2000,0x10000,0x640000,0x650000,0x640000,0xc90000,0x360000,0xff0000,0x10000]
    document['compiled'].update(manifest_revision='rrv2-control-v1',pin_map_revision=f'pins-v1-{word_hash(pins):08x}',flash_layout_revision=f'layout-v1-{word_hash(layout):08x}')
    path=build/'configuration.json'
    path.write_bytes(control.canonical_bytes(document))
    document['calibration']['revision']+=1
    (build/'replacement.json').write_bytes(control.canonical_bytes(document))
    return binary,path,mode


@pytest.mark.parametrize('scenario',['fresh','replacement','reset','reconnect','disconnected','preconfiguration','parked','parked_imu','pending_reset','selection_retirement','selection_failure','active_config','selected_config','configuration','parked_reconnect','wrap','exhausted','legacy'])
def test_composed_capture(composed, scenario):
    if (composed[2]==0)!=(scenario=='legacy'):
        pytest.skip('The default mode exercises legacy delivery; opt-ins exercise v2.')
    result=subprocess.run([str(composed[0]),str(composed[1]),scenario,str(composed[1].with_name('replacement.json'))],capture_output=True,text=True,timeout=15)
    assert result.returncode==0,result.stderr


def test_capture_broker_interleavings(tmp_path):
    source=tmp_path/'broker.cpp'
    source.write_text(r'''
#include <atomic>
#include <thread>
#include <cassert>
#include "protocol/types.h"
#define private public
#include "sensors/capture.h"
#undef private
int main(){
 using namespace sensors::capture;
 Context context;context.identity={1,2,3};context.connection=4;context.reset=5;context.generation=6;
 Broker b;auto stale=b.proof();b.retire();assert(!b.publish(stale,context));assert(!b.begin().serial);
 assert(b.publish(b.proof(),context));auto ticket=b.begin();assert(ticket.serial&&b.resolve(ticket,context));
 b.lock.store(1);assert(!b.resolve(ticket,context));b.retire();assert(!b.begin().serial);b.lock.store(0);
 assert(!b.resolve(ticket,context));assert(b.publish(b.proof(),context));assert(b.begin().serial!=ticket.serial);
 auto different=context;++different.connection;assert(!b.resolve(b.begin(),different));
 for(unsigned i=0;i<1000;++i)assert(b.commitSelection(b.begin().serial));
 assert(!b.commitSelection(0)&&!b.commitSelection(b.proof()+2));
 auto selected=b.begin().serial;b.retire();assert(!b.commitSelection(selected));assert(b.publish(b.proof(),context));
 b.state.store(0x7ffffffe);b.retire();assert(!b.begin().serial&&!b.publish(b.proof(),context));
 for(unsigned i=0;i<1000;++i){
  Broker race;const auto before=race.proof();std::atomic<bool> go(false);
  std::thread writer([&]{while(!go.load()){}race.publish(before,context);});
  go.store(true);race.retire();writer.join();assert(!race.begin().serial);assert(!race.publish(before,context));
 }
}
''')
    binary=tmp_path/'broker'
    result=subprocess.run([shutil.which('clang++') or shutil.which('g++'),'-std=c++11','-pthread','-fsanitize=address,undefined','-I',str(ROOT/'include'),str(source),'-o',str(binary)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    subprocess.run([str(binary)],check=True,timeout=15)
