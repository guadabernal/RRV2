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
#include <mutex>
struct portMUX_TYPE { std::mutex mutex; int held=0; };
#define portMUX_INITIALIZER_UNLOCKED {}
inline int &criticalDepth() { static thread_local int value=0; return value; }
inline void portENTER_CRITICAL(portMUX_TYPE *mux) { mux->mutex.lock(); assert(!mux->held); ++mux->held; ++criticalDepth(); }
inline void portEXIT_CRITICAL(portMUX_TYPE *mux) { assert(mux->held==1); --mux->held; --criticalDepth(); mux->mutex.unlock(); }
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
// Deterministic SDK scheduler: only an explicitly advanced task runs. A yield
// parks the actual task stack; no restarting function/hidden second owner.
#include <condition_variable>
#include <thread>
#include <memory>
#include <deque>
#include <array>
using BaseType_t=int; using UBaseType_t=unsigned; using TickType_t=uint32_t;
#define pdFALSE 0
#define pdPASS 1
#define pdMS_TO_TICKS(value) (value)
#define portMAX_DELAY 0xffffffffu
namespace fake {
struct Task;
inline Task *&current(){static thread_local Task *value=nullptr;return value;}
struct Exit {};
struct Task {
 void (*fn)(void *); void *arg; std::thread thread; std::mutex mutex;
 std::condition_variable cv; bool permit=false,parked=false,done=false,stop=false;
 Task(void (*f)(void *),void *a):fn(f),arg(a){}
 ~Task(){ {std::lock_guard<std::mutex> lock(mutex);stop=true;permit=true;cv.notify_all();} if(thread.joinable())thread.join(); }
};
inline std::vector<std::unique_ptr<Task>> &tasks(){static std::vector<std::unique_ptr<Task>> value;return value;}
inline void yield(){
 Task *task=current();if(!task)return;
 std::unique_lock<std::mutex> lock(task->mutex);task->parked=true;task->cv.notify_all();
 task->cv.wait(lock,[&]{return task->permit;});task->permit=false;task->parked=false;
 if(task->stop)throw Exit{};
}
inline void step(unsigned count=1){
 assert(!current());
 for(unsigned i=0;i<count;++i)for(auto &entry:tasks()){
  Task *task=entry.get();std::unique_lock<std::mutex> lock(task->mutex);
  if(task->done)continue;
  if(!task->thread.joinable())task->thread=std::thread([task]{
   current()=task;try{task->fn(task->arg);}catch(const Exit &){}
   std::lock_guard<std::mutex> lock(task->mutex);task->done=true;task->cv.notify_all();current()=nullptr;
  });
  else {task->permit=true;task->parked=false;task->cv.notify_all();}
  assert(task->cv.wait_for(lock,std::chrono::seconds(2),[&]{return task->parked||task->done;}));
 }
}
struct Queue { size_t capacity,size;std::deque<std::vector<uint8_t>> items;std::mutex mutex; };
inline std::vector<std::unique_ptr<Queue>> &queues(){static std::vector<std::unique_ptr<Queue>> value;return value;}
}
inline void vTaskDelay(TickType_t){fake::yield();}
inline TaskHandle_t xTaskGetCurrentTaskHandle(){return fake::current();}
inline QueueHandle_t xQueueCreate(int count,int size){
 assert(count>0&&count<=48&&size>0&&size<=1024&&fake::queues().size()<8);
 std::unique_ptr<fake::Queue> q(new fake::Queue);q->capacity=count;q->size=size;
 auto result=q.get();fake::queues().push_back(std::move(q));return result;
}
inline int xQueueSend(QueueHandle_t handle,const void *data,int wait){
 assert(wait==0);auto q=static_cast<fake::Queue *>(handle);std::lock_guard<std::mutex> lock(q->mutex);
 if(q->items.size()==q->capacity)return pdFALSE;
 auto p=static_cast<const uint8_t *>(data);q->items.emplace_back(p,p+q->size);return pdTRUE;
}
inline int xQueueReceive(QueueHandle_t handle,void *out,int wait){
 assert(wait==0);auto q=static_cast<fake::Queue *>(handle);std::lock_guard<std::mutex> lock(q->mutex);
 if(q->items.empty())return pdFALSE;memcpy(out,q->items.front().data(),q->size);q->items.pop_front();return pdTRUE;
}
extern void (*taskFn)(void *);
inline int xTaskCreatePinnedToCore(void (*fn)(void *),const char *,int stack,void *arg,int pri,TaskHandle_t *handle,int core){
 assert(stack==8192&&pri==1&&core==1&&fake::tasks().size()<4);
 std::unique_ptr<fake::Task> task(new fake::Task(fn,arg));taskFn=fn;*handle=task.get();
 fake::tasks().push_back(std::move(task));events.push_back("task");return pdPASS;
}
inline void vTaskDelete(TaskHandle_t handle){
 if(handle){events.push_back("delete");auto task=static_cast<fake::Task *>(handle);assert(!task->thread.joinable());}
 else if(fake::current())throw fake::Exit{};
}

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
 bool setIntegrationTime(uint32_t value) { integration=value; return true; }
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
# This declaration is read after the real service header, never supplied by a test
# to select production behavior. Standalone helper tests supply synthetic headers.
ACQUISITION_EXPECTATIONS = r'''
#include <type_traits>
#ifdef RRV2_SENSOR_COMMAND_QUEUE_API
static_assert(std::is_same<decltype(RRV2_SENSOR_COMMAND_QUEUE_API),int>::value,"integer acquisition API required");
static_assert(RRV2_SENSOR_COMMAND_QUEUE_API==0||RRV2_SENSOR_COMMAND_QUEUE_API==1,"unknown acquisition API");
constexpr int acquisitionVersion=RRV2_SENSOR_COMMAND_QUEUE_API;
#else
constexpr int acquisitionVersion=0;
#endif
template<class MarkNotReady,class Start>
inline void prepareNoReadyAcquisition(int version,MarkNotReady mark,Start start){
 assert(version==0||version==1);
 if(version==1)mark();
 start();
 if(version==0)mark();
}
inline void assertImuDelivery(int version,uint32_t latest,bool emitted32,bool emitted35){
 assert(version==0||version==1);
 if(version==0)assert(latest==32&&emitted32&&!emitted35);
 else assert(latest==35&&!emitted32&&emitted35);
}
inline void assertLiveOwnerTimeout(int version,bool deleted,bool recovered,bool busRebegun,bool online){
 assert(version==0||version==1);
 if(version==1)assert(!deleted&&!recovered&&!busRebegun&&!online);
 else assert(deleted&&recovered&&busRebegun&&!online);
}
'''

# These public loop-side collaborators deliberately cannot prove configuration
# or stopped authority. External selection affects only these four definitions.
CONTROL_UNAVAILABLE = r'''
#include "protocol/types.h"
#include <type_traits>
#define SENSOR_EXTERNAL_STRING_INNER(value) #value
#define SENSOR_EXTERNAL_STRING(value) SENSOR_EXTERNAL_STRING_INNER(value)
#ifdef RRV2_SENSOR_TEST_EXTERNAL_CONTROL
static_assert(sizeof(SENSOR_EXTERNAL_STRING(RRV2_SENSOR_TEST_EXTERNAL_CONTROL))==2 &&
              (SENSOR_EXTERNAL_STRING(RRV2_SENSOR_TEST_EXTERNAL_CONTROL)[0]=='0'||SENSOR_EXTERNAL_STRING(RRV2_SENSOR_TEST_EXTERNAL_CONTROL)[0]=='1'),
              "literal 0 or 1 required");
static_assert(std::is_same<decltype(RRV2_SENSOR_TEST_EXTERNAL_CONTROL),int>::value,
              "integer external control selector required");
static_assert(RRV2_SENSOR_TEST_EXTERNAL_CONTROL==0||RRV2_SENSOR_TEST_EXTERNAL_CONTROL==1,
              "unknown external control selector");
#endif
namespace control {
namespace configuration { struct LocalConfig; }
#if !defined(RRV2_SENSOR_TEST_EXTERNAL_CONTROL) || RRV2_SENSOR_TEST_EXTERNAL_CONTROL == 0
protocol::Result readLocalConfig(configuration::LocalConfig &) { return {protocol::Code::not_ready}; }
bool readRevision(protocol::Revision &) { return false; }
protocol::Result validateReset(const protocol::ResetBarrier &) { return {protocol::Code::not_ready}; }
protocol::Result finishReset(const protocol::ResetBarrier &,const protocol::Revision &) { return {protocol::Code::not_ready}; }
#endif
}
'''

HARNESS = r'''
#include "sensors/service.h"
#include "protocol/usb.h"
''' + ACQUISITION_EXPECTATIONS + CONTROL_UNAVAILABLE + r'''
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
int imuIntLevel = 1;  // configurable INT observation; no GPIO or reset effect
int mask = 7, banners = 0, assignments = 0;
uint32_t assignedTimeout = 0;
tofm::Fleet *sensorFleetFake = nullptr;
std::vector<std::vector<uint8_t>> samples;
std::vector<int> positions;
std::vector<imu::Sample> imuSamples;
bool fleetSensorsWanted() { return demand; }
bool fleetUpdating() { return updating; }
bool fleetOwnsMotors() { return owns; }
void fleetStopSession() { events.push_back("session-stop"); }
void fleetSetCapability(uint32_t cap, bool on) { assert(cap == 1); events.push_back(on ? "imu-on" : "imu-off"); }
void fleetSendTof(uint8_t position, const uint8_t *p, size_t n) { assert(!fake::current()&&!criticalDepth()); positions.push_back(position); samples.emplace_back(p,p+n); events.push_back("fleet:"+std::to_string(position)); }
void fleetSendImu(uint32_t seq, const float *, const float *, const float *, uint8_t) { assert(!fake::current()&&!criticalDepth()); events.push_back("imu:"+std::to_string(seq)); }
namespace tofm {
volatile uint32_t uploadStartedMs = 0;
Fleet::Fleet() { for (int i=0;i<N;++i) { sensor[i].id=i; bus[i]=&Wire; } }
void busRecover(int, int, Print *) { events.push_back("recover"); }
const char *resultName(Result) { return "OK"; }
bool anySensor(Fleet &) { events.push_back("discover"); return discover; }
Result assignAll(Fleet &f, Print &, uint32_t timeout, bool continued) {
 assert(continued); sensorFleetFake=&f; ++assignments; assignedTimeout=timeout;
 for (int i=0;i<N;++i) f.present[i] = mask & (1<<i);
 return mask==7 ? OK : SENSOR_MISSING;
}
}
namespace imu {
void hold(int level) { events.push_back("hold:"+std::to_string(level)); }
int intLevel() { return imuIntLevel; }
bool begin(uint16_t rate) { assert(rate == 10); return true; }
bool online() { return imuOnline; }
void setRate(uint16_t rate) { events.push_back("rate:"+std::to_string(rate)); }
const char *takeLog() { return nullptr; }
void poll(TwoWire &, uint32_t) {}
size_t drain(Sample *out, size_t max) { size_t n=std::min(max,imuSamples.size()); std::copy_n(imuSamples.begin(),n,out); imuSamples.erase(imuSamples.begin(),imuSamples.begin()+n); return n; }
}
void logger(const char *fmt, ...) { assert(!fake::current()&&!criticalDepth()); char buf[512]; va_list args; va_start(args,fmt); vsnprintf(buf,sizeof(buf),fmt,args); va_end(args); events.push_back(std::string("log:")+buf); }
void ack(const char *s) { assert(!fake::current()&&!criticalDepth()); events.push_back(s); }
void banner() { assert(!fake::current()&&!criticalDepth()); ++banners; events.push_back("banner"); }
void usbFrame(const uint8_t *, size_t) { assert(!fake::current()&&!criticalDepth()); events.push_back("usb"); }
void led(uint8_t &state, uint8_t &transition) { state=1; transition=1; events.push_back("led"); }
uint8_t capturedLedDuty=255;  // synthetic cache set only while the task is parked
namespace usb {
uint8_t commandedLedDuty(){return capturedLedDuty;}
// Synthetic acquisition callback only; real USB cache/concurrency is proved by
// test_acquisition_provider. No production driver calls or delayed field rewrite.
void captureFrameLed(uint8_t &state,uint8_t &transition,uint8_t &duty){
 led(state,transition);duty=capturedLedDuty;
}
}
void ownerStep(){if(acquisitionVersion==1)fake::step(16);}
void power(){sensors::serviceSensorPower();if(acquisitionVersion==1){ownerStep();sensors::serviceSensorPower();}}
void acquire(uint32_t &us){sensors::acquire(us);if(acquisitionVersion==1){ownerStep();sensors::acquire(us);}}
void pollImu(){sensors::pollImu();if(acquisitionVersion==1){ownerStep();sensors::pollImu();}}
void setStream(bool value){
#if defined(RRV2_SENSOR_COMMAND_QUEUE_API) && RRV2_SENSOR_COMMAND_QUEUE_API==1
 assert(sensors::submitUsbCommand(value?"START":"STOP",nullptr).ok());ownerStep();
 usb::SensorCommandReply reply;assert(sensors::takeUsbReply(reply)&&reply.success);
#else
 sensors::configuration().streaming=value;
#endif
}
void start(bool finish=true) {
 sensors::bind({logger, ack, banner, usbFrame, led}); sensors::begin();
 assert(taskFn); if(finish) { if(acquisitionVersion==1)ownerStep();else taskFn(nullptr); sensors::serviceTofBringUp(); assert(sensors::online()); }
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
  if(acquisitionVersion==1)start();
  for(int bits=0;bits<8;++bits) { demand=bits&1; Serial.open=bits&2; setStream(bits&4); assert(sensors::collecting()==bool((bits&1)||((bits&2)&&(bits&4)))); }
 } else if(scenario=="power") {
  start(); Serial.open=false;
  power(); assert(events.empty()); nowMs+=999; power(); assert(events.empty()); ++nowMs;
  power(); assert(has("rate:250"));
  for(int i=0;i<tofm::N;++i) assert(index("stop:"+std::to_string(i))<index("sleep:"+std::to_string(i)));
  events.clear(); demand=true; updating=true; power(); assert(events.empty()); updating=false; power(); assert(has("rate:10"));
  for(int i=0;i<tofm::N;++i) assert(index("wake:"+std::to_string(i))<index("start:"+std::to_string(i)));
  events.clear(); demand=false; nowMs=0xfffffff0; power(); nowMs=983; power(); assert(events.empty()); nowMs=984; power(); assert(has("rate:250"));
 } else if(scenario=="busy_power") {
  start(false); Serial.open=false; sensors::serviceSensorPower(); nowMs+=2000; sensors::serviceSensorPower(); assert(events.empty());
 } else if(scenario=="wake_failure") {
  start(); Serial.open=false; power(); nowMs+=1000; power();
  for(int i=0;i<tofm::N;++i) sensorFleetFake->sensor[i].powerOk=false;
  demand=true; events.clear(); power(); assert(!sensors::online()); assert(!has("start:0")); assert(has("rate:10"));
 } else if(scenario=="acquisition" || scenario=="partial") {
  if(scenario=="partial") mask=2; start(); uint32_t profile=0;
  acquire(profile); assert(positions== (mask==2?std::vector<int>{1}:std::vector<int>{1,2,0}));
  for(auto &p:samples) { assert(u32(p,2)==0); assert(u32(p,6)==100); }
  if(mask==7) { assert(index("led")<index("usb")); assert(index("usb")<index("fleet:0")); assert(samples.back()[13]==1 && samples.back()[15]==1); }
  size_t first=samples.size(); acquire(profile); assert(samples.size()==first); ++nowMs; acquire(profile); assert(samples.size()==first);
  ++nowMs; Serial.open=false; acquire(profile); assert(samples.size()==first*2); assert(u32(samples.back(),2)==1);
  setStream(false); nowMs+=2; acquire(profile); assert(samples.size()==first*2);
  prepareNoReadyAcquisition(acquisitionVersion,
    []{for(int i=0;i<tofm::N;++i)sensorFleetFake->sensor[i].ready=false;},[]{setStream(true);});
  nowMs+=2; acquire(profile); assert(samples.size()==first*2);
 } else if(scenario=="recovery") {
  if(acquisitionVersion==1){
   start(false);nowMs=40101;sensors::serviceTofBringUp();sensors::retryTofIfAbsent();
   assertLiveOwnerTimeout(1,has("delete"),has("recover"),has("bus-begin"),sensors::online());
   assert(assignments==0);ownerStep();sensors::serviceTofBringUp();assert(sensors::online());
   assert(std::count(events.begin(),events.end(),"task")==0);
  }else{
  start(false); nowMs=40100; sensors::serviceTofBringUp(); assert(!has("delete")); ++nowMs; sensors::serviceTofBringUp();
  assert(index("delete")<index("recover")); assert(index("recover")<index("bus-begin")); assert(index("bus-begin")<index("banner"));
  events.clear(); sensors::retryTofIfAbsent(); assert(index("discover")<index("session-stop")); assert(index("session-stop")<index("task"));
  taskFn(nullptr); assert(assignedTimeout==500); sensors::serviceTofBringUp(); assert(sensors::online());
  }
 } else if(scenario=="upload_timeout") {
  if(acquisitionVersion==1){
   start(false);tofm::uploadStartedMs=100;nowMs=20101;sensors::serviceTofBringUp();
   assertLiveOwnerTimeout(1,has("delete"),has("recover"),has("bus-begin"),sensors::online());
   assert(tofm::uploadStartedMs==100);
  }else{
  start(false); tofm::uploadStartedMs=100; nowMs=20100; sensors::serviceTofBringUp(); assert(!has("delete")); ++nowMs; sensors::serviceTofBringUp(); assert(has("delete")); assert(tofm::uploadStartedMs==0);
  }
 } else if(scenario=="imu") {
  start(); imuOnline=true; for(int i=0;i<35;++i) { imu::Sample s; s.seq=i+1; s.ms=i+99; imuSamples.push_back(s); }
  if(acquisitionVersion==1){
   pollImu();assert(has("imu-on"));assertImuDelivery(1,sensors::lastImu().seq,has("imu:32"),has("imu:35"));
   assert(sensors::lastImu().ms==133);
   events.clear();pollImu();assert(!has("imu-on")&&!has("imu:35"));
   imuOnline=false;pollImu();assert(has("imu-off"));
  }else{
   sensors::pollImu(); assert(has("imu-on")); assert(has("imu:32") && !has("imu:33")); assert(sensors::lastImu().seq==32 && sensors::lastImu().ms==130);
   events.clear(); sensors::pollImu(); assert(!has("imu-on") && has("imu:35")); imuOnline=false; sensors::pollImu(); assert(has("imu-off"));
  }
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
    (build / 'freertos').mkdir(exist_ok=True)
    for header in ('FreeRTOS.h','task.h','queue.h'):
        (build/'freertos'/header).write_text('#pragma once\n#include "Arduino.h"\n')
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
