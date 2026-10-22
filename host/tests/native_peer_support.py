import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


def build_native_peer(driver_name, build, *, timeout=45, navigation=False):
    if driver_name not in ('bno085', 'wt901') or type(timeout) is not int or not 1 <= timeout <= 45:
        raise ValueError('a supported synthetic IMU and bounded compiler timeout are required')
    sensor = load('capture_sensor', 'host/tests/foundation/test_sensor_extraction.py')
    network = load('capture_network', 'host/tests/foundation/test_native_network_binding.py')
    control = load('capture_control', 'host/tests/control/test_config_activation.py')
    motor = load('capture_motor', 'host/tests/foundation/test_motor_extraction.py')
    build = Path(build).resolve()
    build.mkdir(parents=True, exist_ok=False)
    arduino = sensor.ARDUINO.replace('bool open = true;', 'void begin(int){} void setTxTimeoutMs(int){} bool open = true;')
    arduino = arduino.replace('assert(stack==8192&&pri==1&&core==1&&fake::tasks().size()<4);', 'assert(stack>0&&pri>0&&core>=0&&fake::tasks().size()<4);')
    arduino = arduino.replace('const char *,int stack', 'const char *name,int stack').replace(' assert(stack>0', ' if(!strcmp(name,"imu"))return pdPASS;\n assert(stack>0')
    arduino += '\n#include <cmath>\n#include <cstdarg>\n#define PI 3.14159265358979323846\n#define INPUT 0\n#define IRAM_ATTR\n#define CHANGE 3\n#define configASSERT(x) assert(x)\n'
    arduino += motor.ARDUINO[motor.ARDUINO.index('using SemaphoreHandle_t'):motor.ARDUINO.index('uint32_t millis();')]
    arduino += motor.ARDUINO[motor.ARDUINO.index('int digitalPinToInterrupt'):]
    arduino += '\nextern uint32_t forcedRandom;inline uint32_t esp_random(){static uint32_t n=100;return forcedRandom?++forcedRandom:++n;}\ninline unsigned uxQueueMessagesWaiting(QueueHandle_t q){return static_cast<fake::Queue *>(q)->items.size();}\n'
    arduino += 'struct Esp {uint64_t getEfuseMac(){extern uint64_t fakeRobot;return fakeRobot;} uint32_t getFlashChipSize(){return 16777216;} uint32_t getPsramSize(){return 0;} uint32_t getFreeHeap(){return 200000;} uint32_t getMinFreeHeap(){return 180000;}};extern Esp ESP;\n'
    wifi = network.WIFI.replace('void persistent(bool)', 'struct Text {const char*c_str(){return "synthetic";}};struct Ip {Text toString(){return {};}};Text SSID(){return {};} Ip localIP(){return {};} int getTxPower(){return 44;}\n void persistent(bool)')
    spark = sensor.SPARK.replace('VL53L5CX_ResultsData *)', 'VL53L5CX_ResultsData *data)').replace('return readOk;', 'extern uint16_t fakeRanges[3][64];for(unsigned i=0;i<64;++i){data->nb_target_detected[i]=fakeRanges[id][i]?1:0;data->distance_mm[i*VL53L5CX_NB_TARGET_PER_ZONE]=fakeRanges[id][i];data->target_status[i*VL53L5CX_NB_TARGET_PER_ZONE]=5;}return readOk;').replace('record("read");', 'record("read");extern bool parkedRead;while(parkedRead)fake::yield();')
    spark = spark.replace('bool isDataReady() { record("ready"); return ready; }', 'uint32_t readyAt=0;bool isDataReady(){if(!readyAt)readyAt=nowMs+id*1000/frequency/3;if(!ready||int32_t(nowMs-readyAt)<0)return false;readyAt=nowMs+1000/frequency;return true;}')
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
        'esp_timer.h': motor.TIMER + '\nextern uint32_t nowMs;\nextern uint64_t nativeMicros();inline int64_t esp_timer_get_time(){return int64_t(nativeMicros());}\n',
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
    source = control.NATIVE_CONFIGURATION_CALLER.split('static void poll()')[0]
    source = source.replace('SerialPort Serial;', 'SerialType Serial;\nstd::vector<std::string> events;TwoWire Wire,Wire1;void(*taskFn)(void*)=nullptr;bool parkedRead=false,parkedImu=false;uint32_t forcedRandom=0;')
    source = source.replace('uint32_t millis(){return nowMs;}\nvoid pinMode(int,int){}void digitalWrite(int,int){}int digitalRead(int){return 0;}\n', '')
    source = source.replace('#include "local_safety_snapshots.h"', '')
    source = source.replace('void sendFrame(const uint8_t*,size_t){}', 'void sendFrame(const uint8_t*,size_t);')
    source=source.replace('static std::deque<uint8_t> incoming;', 'static size_t sendLimit=10000;static std::deque<uint8_t> incoming;').replace('auto*b=static_cast<const uint8_t*>(p);output.insert', 'if(!sendLimit){errno=EAGAIN;return -1;}n=std::min(n,std::min(sendLimit,size_t(8192)-output.size()));if(!n){errno=EAGAIN;return -1;}auto*b=static_cast<const uint8_t*>(p);output.insert')
    source += '''
namespace usb {void sendFrame(const uint8_t*,size_t){}uint8_t commandedLedDuty(){return 0;}void captureFrameLed(uint8_t&a,uint8_t&b,uint8_t&c){a=b=c=0;}
 protocol::Result bindSensorCommands(const SensorCommandAdapter&){return {protocol::Code::ok};}}
namespace tofm {
volatile uint32_t uploadStartedMs=0;
Fleet::Fleet(){for(int i=0;i<N;++i){sensor[i].id=i;bus[i]=&Wire;}}
void busRecover(int,int,Print*){}const char*resultName(Result){return "OK";}bool anySensor(Fleet&){return true;}
Result assignAll(Fleet&f,Print&,uint32_t,bool){for(int i=0;i<N;++i)f.present[i]=true;return OK;}}
extern void driverObservation();
'''
    source=source.replace('namespace estimation {void begin(){}void service(){}protocol::Result requestReset(){return {protocol::Code::unsupported};}}', '')
    if navigation:
        begin = source.index('namespace navigation {')
        end = source.index('\n}', begin) + 2
        source = source[:begin] + source[end:]
    source=source.replace('int esp_timer_create(const esp_timer_create_args_t*,esp_timer_handle_t*p){*p=(void*)1;return 0;}', 'static void(*fakeMotorTimer)(void*)=nullptr;int esp_timer_create(const esp_timer_create_args_t*args,esp_timer_handle_t*p){fakeMotorTimer=args->callback;*p=(void*)1;return 0;}')
    source += (ROOT / 'host/tests/native_peer_harness.cpp').read_text()
    (build / 'composed.cpp').write_text(source)
    driver = '#include "Arduino.h"\n#include "Wire.h"\n#include "' + str(ROOT / ('src/sensors/imu_' + driver_name + '.cpp')) + '"\n'
    if driver_name == 'wt901':
        driver += 'void driverObservation(){imu::configured=true;Wire1.found=true;imu::poll(Wire1,100000);}\n'
    else:
        driver += 'void driverObservation(){imu::isOnline=true;uint8_t ch=0;auto before=sensors::capture::begin();size_t n=imu::exchange(nullptr,ch);imu::parseInputReports(imu::rx,n,before);}\n'
    (build / 'driver.cpp').write_text(driver)
    sources = [ROOT / 'src/control' / n for n in ['configuration.cpp','config_validation.cpp','config_storage.cpp','motors.cpp','service.cpp','arbiter.cpp', 'build_facts.cpp','local.cpp','local_safety.cpp','explorer.cpp']]
    sensor_source=ROOT/'src/sensors/service.cpp'
    control_source=build/'control.cpp'
    control_source.write_text('#include "'+str(ROOT/'src/control/service.cpp')+'"\nuint8_t nativeMode(){return uint8_t(control::arbiter.mode());}\nuint64_t nativePermit(){return control::safetyPermit.valid_until;}\n')
    sources=[control_source if source==ROOT/'src/control/service.cpp' else source for source in sources]
    sources += [ROOT/'src/estimation/service.cpp', ROOT/'src/estimation/local_grid.cpp', ROOT/'src/navigation/owner.cpp']
    if navigation:
        sources.append(ROOT/'src/navigation/service.cpp')
    local_source=build/'local.cpp'
    local_source.write_text('#include "'+str(ROOT/'src/control/local.cpp')+'"\nuint8_t nativeReason(){return uint8_t(control::state.evidence.reason); }\n')
    sources=[local_source if source==ROOT/'src/control/local.cpp' else source for source in sources]
    motor_source=build/'motors.cpp'
    motor_source.write_text('#include "'+str(ROOT/'src/control/motors.cpp')+'"\nvoid nativeEncoders(int32_t left,int32_t right){control::encL.count=left;control::encR.count=right;}\nuint32_t nativeMotorDeadline(){return control::motStopAt[0];}\n')
    sources=[motor_source if source==ROOT/'src/control/motors.cpp' else source for source in sources]
    sources += [sensor_source, ROOT / 'src/network/diagnostics.cpp', build / 'driver.cpp', build / 'composed.cpp']
    command = [shutil.which('clang++') or shutil.which('g++'), '-std=c++11', '-pthread', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-deprecated-declarations', '-Wno-mismatched-tags', '-Wno-unused-but-set-variable', '-fsanitize=address,undefined', '-fno-omit-frame-pointer', '-DRRV2_PROTOCOL_MODE=2', '-DVL53L5CX_NB_TARGET_PER_ZONE=2', '-DCAMERA_OV=0', '-I', str(build), '-I', str(ROOT/'include'), '-I', str(ROOT/'src')]
    if driver_name == 'wt901':
        command += ['-DRRV2_IMU_WT901']
    binary = build/'capture'
    if sys.platform!='darwin':
        command += ['-lcrypto']
    result = subprocess.run([*command, *map(str,sources), '-o', str(binary)],capture_output=True,text=True,timeout=timeout)
    assert result.returncode == 0, result.stderr
    document = control.document('plus-' + driver_name)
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
    return binary, path
