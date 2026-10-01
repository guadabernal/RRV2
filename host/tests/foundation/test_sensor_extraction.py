"""Run the production sensor service/ToF driver with deterministic fake hardware."""
from pathlib import Path
import shutil
import struct
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[3]
ARDUINO = r'''
#pragma once
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <assert.h>
#include <vector>
#include <string>
#define OUTPUT 1
struct portMUX_TYPE { int held=0; };
#define portMUX_INITIALIZER_UNLOCKED {}
inline int &criticalDepth() { static int value=0; return value; }
inline void portENTER_CRITICAL(portMUX_TYPE *mux) { assert(!mux->held); ++mux->held; ++criticalDepth(); }
inline void portEXIT_CRITICAL(portMUX_TYPE *mux) { assert(mux->held==1); --mux->held; --criticalDepth(); }
#define INPUT_PULLUP 2
#define OUTPUT_OPEN_DRAIN 3
#define HIGH 1
#define LOW 0
#define pdTRUE 1
using QueueHandle_t = void *;
using TaskHandle_t = void *;
extern uint32_t nowMs;
extern std::vector<std::string> events;
inline uint32_t millis() { return nowMs; }
inline uint32_t micros() { return nowMs * 1000; }
inline void delay(uint32_t ms) { nowMs += ms; }
inline void delayMicroseconds(uint32_t) {}
inline void pinMode(int, int) {}
inline void digitalWrite(int pin, int value) { events.push_back("gpio:"+std::to_string(pin)+":"+std::to_string(value)); }
inline int digitalRead(int) { return HIGH; }
struct Print {
 virtual size_t write(uint8_t) { return 1; }
 template<class... T> void printf(const char *, T...) {}
 void println(const char * = "") {}
 void print(const char *) {}
};
struct SerialType { bool open = true; explicit operator bool() const { return open; } };
extern SerialType Serial;
inline QueueHandle_t xQueueCreate(int count, int size) { assert(count == 48 && size == 120); return (void *)1; }
inline int xQueueSend(QueueHandle_t, void *, int) { return 1; }
inline int xQueueReceive(QueueHandle_t, void *, int) { return 0; }
extern void (*taskFn)(void *);
inline void xTaskCreatePinnedToCore(void (*fn)(void *), const char *, int stack, void *, int pri, TaskHandle_t *handle, int core) {
 assert(stack == 8192 && pri == 1 && core == 1); taskFn = fn; *handle = (void *)2; events.push_back("task");
}
inline void vTaskDelete(TaskHandle_t handle) { if (handle) events.push_back("delete"); }
'''
WIRE = r'''
#pragma once
#include "Arduino.h"
struct TwoWire {
 int id; uint8_t address = 0; bool found = false;
 TwoWire(int n = 0): id(n) {}
 void begin(int, int, uint32_t = 0) { events.push_back("bus-begin"); }
 void end() {}
 void setTimeOut(int) {}
 void setClock(uint32_t hz) { events.push_back("clock:"+std::to_string(hz)); }
 void beginTransmission(uint8_t a) { address = a; }
 int endTransmission(bool = true) { events.push_back("probe:"+std::to_string(id)+":"+std::to_string(address)); return found ? 0 : 1; }
 void write(uint8_t) {}
 int requestFrom(int, int n) { return n; }
 int read() { return 0; }
};
extern TwoWire Wire, Wire1;
'''
SPARK = r'''
#pragma once
#include "Wire.h"
#define VL53L5CX_RESOLUTION_8X8 64
#define VL53L5CX_RESOLUTION_4X4 16
#ifndef VL53L5CX_NB_TARGET_PER_ZONE
#define VL53L5CX_NB_TARGET_PER_ZONE 1
#endif
#define VL53L5CX_DISABLE_MOTION_INDICATOR
#define RRV2_HAS_TOF 1
enum class SF_VL53L5CX_TARGET_ORDER { CLOSEST, STRONGEST };
enum class SF_VL53L5CX_RANGING_MODE { CONTINUOUS, AUTONOMOUS };
enum class SF_VL53L5CX_POWER_MODE { SLEEP, WAKEUP };
struct VL53L5CX_ResultsData {
 uint32_t ambient_per_spad[64] = {}, nb_spads_enabled[64] = {};
 uint8_t nb_target_detected[64] = {};
 uint32_t signal_per_spad[128] = {};
 uint16_t range_sigma_mm[128] = {};
 int16_t distance_mm[128] = {};
 uint8_t target_status[128] = {}, reflectance[128] = {};
};
struct SparkFun_VL53L5CX {
 int id = 0; bool ready = true, readOk = true, startOk = true, stopOk = true, powerOk = true;
 uint8_t resolution = 64, frequency = 10, sharpener = 5;
 uint32_t integration = 5;
 SF_VL53L5CX_TARGET_ORDER target = SF_VL53L5CX_TARGET_ORDER::STRONGEST;
 SF_VL53L5CX_RANGING_MODE mode = SF_VL53L5CX_RANGING_MODE::CONTINUOUS;
 void record(const char *action) { events.push_back(std::string(action)+":"+std::to_string(id)); }
 bool setResolution(uint8_t v) { resolution=v; return true; }
 bool setRangingFrequency(uint8_t v) { frequency=v; return true; }
 bool setSharpenerPercent(uint8_t v) { sharpener=v; return true; }
 bool setTargetOrder(SF_VL53L5CX_TARGET_ORDER v) { target=v; return true; }
 bool setRangingMode(SF_VL53L5CX_RANGING_MODE v) { mode=v; return true; }
 uint8_t getResolution() { return resolution; }
 uint8_t getRangingFrequency() { return frequency; }
 uint8_t getSharpenerPercent() { return sharpener; }
 SF_VL53L5CX_TARGET_ORDER getTargetOrder() { return target; }
 SF_VL53L5CX_RANGING_MODE getRangingMode() { return mode; }
 uint32_t getIntegrationTime() { return integration; }
 bool startRanging() { record("start"); return startOk; }
 bool stopRanging() { record("stop"); return stopOk; }
 bool setPowerMode(SF_VL53L5CX_POWER_MODE v) { record(v == SF_VL53L5CX_POWER_MODE::SLEEP ? "sleep" : "wake"); return powerOk; }
 bool isDataReady() { record("ready"); return ready; }
 bool getRangingData(VL53L5CX_ResultsData *) { record("read"); return readOk; }
 bool begin(uint8_t, TwoWire &) { return true; }
 void setWireMaxPacketSize(int) {}
 bool setAddress(uint8_t) { return true; }
 bool isConnected() { return true; }
};
'''
TIMER = '#pragma once\n#include "Arduino.h"\ninline int64_t esp_timer_get_time(){return int64_t(millis())*1000;}\n'
NETWORK = r'''
#pragma once
#include "Arduino.h"
#include "protocol/types.h"
#define FLEET_CAP_IMU 1
inline bool fleetCurrentSession(protocol::Identity &, uint64_t &) { return false; }
bool fleetSensorsWanted();
bool fleetUpdating();
bool fleetOwnsMotors();
void fleetStopSession();
void fleetSetCapability(uint32_t, bool);
void fleetSendTof(uint8_t, const uint8_t *, size_t);
void fleetSendImu(uint32_t, const float *, const float *, const float *, uint8_t);
'''
HARNESS = r'''
#include "sensors/service.h"
#include <algorithm>
#include <iostream>
#include <cstdarg>
uint32_t nowMs = 100;
std::vector<std::string> events;
SerialType Serial;
TwoWire Wire(0), Wire1(1);
void (*taskFn)(void *) = nullptr;
bool demand = false, updating = false, owns = false, imuOnline = false;
bool discover = true;
int mask = 7, banners = 0, assignments = 0;
uint32_t assignedTimeout = 0;
tofm::Fleet *fleet = nullptr;
std::vector<std::vector<uint8_t>> samples;
std::vector<int> positions;
std::vector<imu::Sample> imuSamples;
bool fleetSensorsWanted() { return demand; }
bool fleetUpdating() { return updating; }
bool fleetOwnsMotors() { return owns; }
void fleetStopSession() { events.push_back("session-stop"); }
void fleetSetCapability(uint32_t cap, bool on) { assert(cap == 1); events.push_back(on ? "imu-on" : "imu-off"); }
void fleetSendTof(uint8_t position, const uint8_t *p, size_t n) { positions.push_back(position); samples.emplace_back(p,p+n); events.push_back("fleet:"+std::to_string(position)); }
void fleetSendImu(uint32_t seq, const float *, const float *, const float *, uint8_t) { events.push_back("imu:"+std::to_string(seq)); }
namespace tofm {
volatile uint32_t uploadStartedMs = 0;
Fleet::Fleet() { for (int i=0;i<N;++i) { sensor[i].id=i; bus[i]=&Wire; } }
void busRecover(int, int, Print *) { events.push_back("recover"); }
const char *resultName(Result) { return "OK"; }
bool anySensor(Fleet &) { events.push_back("discover"); return discover; }
Result assignAll(Fleet &f, Print &, uint32_t timeout, bool continued) {
 assert(continued); fleet=&f; ++assignments; assignedTimeout=timeout;
 for (int i=0;i<N;++i) f.present[i] = mask & (1<<i);
 return mask==7 ? OK : SENSOR_MISSING;
}
}
namespace imu {
bool begin(uint16_t rate) { assert(rate == 10); return true; }
bool online() { return imuOnline; }
void setRate(uint16_t rate) { events.push_back("rate:"+std::to_string(rate)); }
const char *takeLog() { return nullptr; }
void poll(TwoWire &, uint32_t) {}
size_t drain(Sample *out, size_t max) { size_t n=std::min(max,imuSamples.size()); std::copy_n(imuSamples.begin(),n,out); imuSamples.erase(imuSamples.begin(),imuSamples.begin()+n); return n; }
}
void logger(const char *fmt, ...) { char buf[512]; va_list args; va_start(args,fmt); vsnprintf(buf,sizeof(buf),fmt,args); va_end(args); events.push_back(std::string("log:")+buf); }
void ack(const char *s) { events.push_back(s); }
void banner() { ++banners; events.push_back("banner"); }
void usb(const uint8_t *, size_t) { events.push_back("usb"); }
void led(uint8_t &state, uint8_t &transition) { state=1; transition=1; events.push_back("led"); }
void start(bool finish=true) {
 sensors::bind({logger, ack, banner, usb, led}); sensors::begin();
 assert(taskFn); if(finish) { taskFn(nullptr); sensors::serviceTofBringUp(); assert(sensors::online()); }
 events.clear();
}
bool has(const std::string &s) { return std::find(events.begin(),events.end(),s)!=events.end(); }
size_t index(const std::string &s) { auto it=std::find(events.begin(),events.end(),s); assert(it!=events.end()); return it-events.begin(); }
uint32_t u32(const std::vector<uint8_t> &p, int at) { return uint32_t(p[at]) | uint32_t(p[at+1])<<8 | uint32_t(p[at+2])<<16 | uint32_t(p[at+3])<<24; }
int main(int argc,char **argv) {
 assert(argc>=2); std::string scenario=argv[1];
 if(scenario=="payload") {
  auto &c=sensors::configuration(); c.resolution=atoi(argv[2]); c.tag_len=3; memcpy(c.tag,"a\0z",3); c.led_duty_cmd=197; c.sharpener=13; c.target_order=0; c.ranging_mode=1; c.integration_ms=23; c.freq_hz=17;
  VL53L5CX_ResultsData d;
  for(int z=0;z<64;++z) { d.ambient_per_spad[z]=0xf0000000+z; d.nb_spads_enabled[z]=0x01020304+z; d.nb_target_detected[z]=z%3; }
  for(int i=0;i<128;++i) { d.signal_per_spad[i]=0x80000000+i; d.range_sigma_mm[i]=65535-i; d.distance_mm[i]=-300+i; d.target_status[i]=i%14; d.reflectance[i]=255-i; }
  nowMs=0xfedcba98; uint8_t out[sensors::kFrameRawMax]; size_t n=sensors::buildRangingPayload(out,d,0x89abcdef,1,1);
  for(size_t i=0;i<n;++i) printf("%02x",out[i]); puts(""); return 0;
 }
 if(scenario=="demand") {
  for(int bits=0;bits<8;++bits) { demand=bits&1; Serial.open=bits&2; sensors::configuration().streaming=bits&4; assert(sensors::collecting()==bool((bits&1)||((bits&2)&&(bits&4)))); }
 } else if(scenario=="power") {
  start(); Serial.open=false;
  sensors::serviceSensorPower(); assert(events.empty()); nowMs+=999; sensors::serviceSensorPower(); assert(events.empty()); ++nowMs;
  sensors::serviceSensorPower(); assert(has("rate:250"));
  for(int i=0;i<tofm::N;++i) assert(index("stop:"+std::to_string(i))<index("sleep:"+std::to_string(i)));
  events.clear(); demand=true; updating=true; sensors::serviceSensorPower(); assert(events.empty()); updating=false; sensors::serviceSensorPower(); assert(has("rate:10"));
  for(int i=0;i<tofm::N;++i) assert(index("wake:"+std::to_string(i))<index("start:"+std::to_string(i)));
  events.clear(); demand=false; nowMs=0xfffffff0; sensors::serviceSensorPower(); nowMs=983; sensors::serviceSensorPower(); assert(events.empty()); nowMs=984; sensors::serviceSensorPower(); assert(has("rate:250"));
 } else if(scenario=="busy_power") {
  start(false); Serial.open=false; sensors::serviceSensorPower(); nowMs+=2000; sensors::serviceSensorPower(); assert(events.empty());
 } else if(scenario=="wake_failure") {
  start(); Serial.open=false; sensors::serviceSensorPower(); nowMs+=1000; sensors::serviceSensorPower();
  for(int i=0;i<tofm::N;++i) fleet->sensor[i].powerOk=false;
  demand=true; events.clear(); sensors::serviceSensorPower(); assert(!sensors::online()); assert(!has("start:0")); assert(has("rate:10"));
 } else if(scenario=="acquisition" || scenario=="partial") {
  if(scenario=="partial") mask=2; start(); uint32_t profile=0;
  sensors::acquire(profile); assert(positions== (mask==2?std::vector<int>{1}:std::vector<int>{1,2,0}));
  for(auto &p:samples) { assert(u32(p,2)==0); assert(u32(p,6)==100); }
  if(mask==7) { assert(index("led")<index("usb")); assert(index("usb")<index("fleet:0")); assert(samples.back()[13]==1 && samples.back()[15]==1); }
  size_t first=samples.size(); sensors::acquire(profile); assert(samples.size()==first); ++nowMs; sensors::acquire(profile); assert(samples.size()==first);
  ++nowMs; Serial.open=false; sensors::acquire(profile); assert(samples.size()==first*2); assert(u32(samples.back(),2)==1);
  sensors::configuration().streaming=false; nowMs+=2; sensors::acquire(profile); assert(samples.size()==first*2);
  sensors::configuration().streaming=true; for(int i=0;i<tofm::N;++i) fleet->sensor[i].ready=false;
  nowMs+=2; sensors::acquire(profile); assert(samples.size()==first*2);
 } else if(scenario=="recovery") {
  start(false); nowMs=40100; sensors::serviceTofBringUp(); assert(!has("delete")); ++nowMs; sensors::serviceTofBringUp();
  assert(index("delete")<index("recover")); assert(index("recover")<index("bus-begin")); assert(index("bus-begin")<index("banner"));
  events.clear(); sensors::retryTofIfAbsent(); assert(index("discover")<index("session-stop")); assert(index("session-stop")<index("task"));
  taskFn(nullptr); assert(assignedTimeout==500); sensors::serviceTofBringUp(); assert(sensors::online());
 } else if(scenario=="upload_timeout") {
  start(false); tofm::uploadStartedMs=100; nowMs=20100; sensors::serviceTofBringUp(); assert(!has("delete")); ++nowMs; sensors::serviceTofBringUp(); assert(has("delete")); assert(tofm::uploadStartedMs==0);
 } else if(scenario=="imu") {
  start(); imuOnline=true; for(int i=0;i<35;++i) { imu::Sample s; s.seq=i+1; s.ms=i+99; imuSamples.push_back(s); }
  sensors::pollImu(); assert(has("imu-on")); assert(has("imu:32") && !has("imu:33")); assert(sensors::lastImu().seq==32 && sensors::lastImu().ms==130);
  events.clear(); sensors::pollImu(); assert(!has("imu-on") && has("imu:35")); imuOnline=false; sensors::pollImu(); assert(has("imu-off"));
 } else { assert(false); }
 std::cout<<scenario<<" passed\n";
}
'''
TOPOLOGY = r'''
#include "tof_multi.h"
#include "sensors/tof_multi.h"
#include "imu_bno085.h"
#include "sensors/imu_bno085.h"
#include <iostream>
uint32_t nowMs=1; std::vector<std::string> events; SerialType Serial;
TwoWire Wire(0), Wire1(1); void (*taskFn)(void *)=nullptr;
int main() {
 tofm::Fleet f;
#if defined(TOF_TOPOLOGY_PER_BUS)
 assert(tofm::N==2 && tofm::ADDR[0]==0x29 && tofm::ADDR[1]==0x29);
 assert(f.bus[0]==&Wire && f.bus[1]==&Wire1);
 Wire1.found=true; assert(tofm::anySensor(f));
 assert(events.front()=="gpio:9:1"); assert(events.back()=="probe:1:41");
#elif defined(TOF_TOPOLOGY_ONE_LPN)
 assert(tofm::N==2 && tofm::ADDR[0]==0x2a && tofm::ADDR[1]==0x2b);
 assert(f.bus[0]==&Wire && f.bus[1]==&Wire);
 assert(!tofm::anySensor(f)); assert(events.front()=="gpio:9:1"); assert(events.back()=="probe:0:43");
#else
 assert(tofm::N==3 && tofm::ADDR[2]==0x2c);
 for(auto b:f.bus) assert(b==&Wire);
 assert(!tofm::anySensor(f)); assert(f.sel==tofm::SEL_A);
 assert(events[0]=="gpio:9:0"); assert(events[1]=="gpio:10:1");
 assert(events[2]=="gpio:9:1" && events[3]=="gpio:10:1");
 assert(events[events.size()-2]=="gpio:9:0" && events.back()=="gpio:10:0");
#endif
 std::cout<<"topology passed\n";
}
'''


def compile_native(build, name, source, production, defines):
    compiler = shutil.which("clang++") or shutil.which("g++")
    assert compiler, "Native C++ compiler required for sensor characterization"
    for file, content in {"Arduino.h": ARDUINO, "Wire.h": WIRE,
                          "SparkFun_VL53L5CX_Library.h": SPARK,
                          "fleet_network.h": NETWORK,
                          "esp_timer.h": TIMER,
                          "esp32-hal-i2c.h": '#include "Arduino.h"\ninline void i2cDeinit(int) {}',
                          "board_config.h": '#pragma once\n#include "boards/plus.h"\n'}.items():
        (build / file).write_text(content)
    if name.startswith("topology"):
        board = ('#pragma once\n#define TOF_TOPOLOGY_PER_BUS 1\n#define TOF_COUNT 2\n#define TOF_ENABLE_PIN 9\n'
                 if name.endswith("per_bus") else
                 '#pragma once\n#include "boards/' + ("cam" if name.endswith("cam") else "plus") + '.h"\n')
        (build / "board_config.h").write_text(board)
    cpp = build / (name + ".cpp")
    cpp.write_text(source)
    binary = build / name
    result = subprocess.run([compiler, "-std=c++11", "-Wall", "-Wextra",
                             "-I", str(build), "-I", str(ROOT / "include"),
                             *defines, str(ROOT / production), str(cpp),
                             "-o", str(binary)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return binary


@pytest.fixture(scope="module", params=[1, 2])
def sensor_binary(request, tmp_path_factory):
    build = tmp_path_factory.mktemp("sensor-native")
    binary = compile_native(build, "service", HARNESS, "src/sensors/service.cpp",
                            [f"-DVL53L5CX_NB_TARGET_PER_ZONE={request.param}"])
    return binary, request.param


@pytest.mark.parametrize("resolution", [16, 64])
def test_sample_envelope(sensor_binary, resolution):
    binary, targets = sensor_binary
    result = subprocess.run([str(binary), "payload", str(resolution)], check=True,
                            capture_output=True, text=True)
    expected = struct.pack("<BBIIB11B", 1, 1, 0x89ABCDEF, 0xFEDCBA98, 128,
                           resolution, targets, 1, 197, 1, 13, 0, 1, 23, 17, 3) + b"a\0z"
    for z in range(resolution):
        expected += struct.pack("<IIB", 0xF0000000+z, 0x01020304+z, z % 3)
    for i in range(resolution * targets):
        expected += struct.pack("<IHhBB", 0x80000000+i, 65535-i, -300+i, i % 14, 255-i)
    assert bytes.fromhex(result.stdout.strip()) == expected


@pytest.mark.parametrize("scenario", ["demand", "power", "busy_power", "wake_failure",
                                     "acquisition", "partial", "recovery", "upload_timeout", "imu"])
def test_sensor_service(sensor_binary, scenario):
    result = subprocess.run([str(sensor_binary[0]), scenario], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == scenario + " passed"


@pytest.mark.parametrize("topology", ["plus", "cam", "per_bus"])
def test_driver_topology(tmp_path, topology):
    binary = compile_native(tmp_path, "topology_"+topology, TOPOLOGY,
                            "src/sensors/tof_multi.cpp", [])
    result = subprocess.run([str(binary)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "topology passed"


def test_additive_sdk_timer_and_absent_current_session(tmp_path):
    # Exercise the shared fake itself without relying on future acquisition code.
    (tmp_path / 'Arduino.h').write_text(ARDUINO)
    (tmp_path / 'fleet_network.h').write_text(NETWORK)
    (tmp_path / 'esp_timer.h').write_text(TIMER)
    source = tmp_path / 'adapter.cpp'
    source.write_text('''#include "fleet_network.h"
#include "esp_timer.h"
#include <cassert>
uint32_t nowMs=123;
int main(){
 protocol::Identity id={1,2,3};uint64_t generation=91;
 assert(esp_timer_get_time()==123000);nowMs=0xffffffff;
 assert(esp_timer_get_time()==int64_t(0xffffffff)*1000);
 assert(!fleetCurrentSession(id,generation));
 assert(id.robot_id==1&&id.boot_id==2&&id.session_id==3&&generation==91);
}
''')
    binary = tmp_path / 'adapter'
    result = subprocess.run([shutil.which('clang++') or shutil.which('g++'), '-std=c++11',
        '-I', str(tmp_path), '-I', str(ROOT/'include'), str(source), '-o', str(binary)],
        capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    subprocess.run([str(binary)], check=True)
