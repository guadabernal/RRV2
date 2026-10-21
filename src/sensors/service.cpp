#include "sensors/retention.h"
#include "sensors/service.h"
#include "sensors/demand.h"
#include "control/service.h"
#include "fleet_network.h"
#include <atomic>
#include <cstdarg>
#include <ctype.h>
#include <stdlib.h>
#include <esp_timer.h>

#ifndef I2C_HZ
#define I2C_HZ 1000000UL
#endif
#define I2C_HZ_FALLBACK 400000UL
#define IMU_REPORT_MS 10
#define IMU_IDLE_REPORT_MS 250
#define FRAME_RANGING 1
#define PROTOCOL_VERSION 1
namespace sensors {
static Hooks hooks;
static tofm::Fleet tofFleet;
static SparkFun_VL53L5CX &tof = tofFleet.sensor[0];
static Config cfg, reported; // worker state versus loop-only completed mirror
static VL53L5CX_ResultsData results;
static bool tofOk=false, imuOk=false, sensorsActive=true;
static bool ranging[tofm::N]={};
static uint16_t configuredRates[tofm::N]={};
static uint32_t configuredRate(){
  uint32_t rate=0;for(auto value:configuredRates)if(value&&(!rate||value<rate))rate=value;
  return tofOk?rate:0;
}
static uint32_t idleSince=0,lastPoll=0,lastRetry=0,i2cHz=I2C_HZ;
static uint32_t wireSeq[4]={};
static uint64_t acquisitionIds[4]={},lastSampleUs[4]={},generation=1,generationStartedUs=0;
static std::atomic<bool> begun(false),onlineCache(false),imuOnlineCache(false),bannerPending(false);
static std::atomic<uint32_t> sequenceCache(0),busCache(I2C_HZ),presentCache(0),appliedRate(0);
static TaskHandle_t ownerTask=nullptr;
static QueueHandle_t logQueue=nullptr;
// Byte atomic_flag becomes a retry loop on Xtensa. Each guard acquisition
// instead performs one aligned word CAS; failed guards never release the lock.
struct TryLock {
  std::atomic<uint32_t> value{0};
  bool test_and_set(std::memory_order order=std::memory_order_seq_cst) {
    uint32_t expected=0;
    return !value.compare_exchange_strong(expected,1,order,std::memory_order_relaxed);
  }
  void clear(std::memory_order order=std::memory_order_seq_cst) { value.store(0,order); }
};
static_assert(__atomic_always_lock_free(sizeof(uint32_t),nullptr),"snapshot guard CAS must be lock-free");
static_assert(sizeof(TryLock)==sizeof(uint32_t),"four fixed word guards");
struct TryGuard {
  TryLock &flag; bool held;
  explicit TryGuard(TryLock &f):flag(f),held(!f.test_and_set(std::memory_order_acquire)){}
  ~TryGuard(){if(held)flag.clear(std::memory_order_release);}
};
static TryLock publicationLock,inputLock,commandLock;
struct Input { bool valid=false,usb=false,legacy=false,updating=false,acquire=false; uint64_t independentUntil=0; };
static Input input,ownerInput;
struct Slot { uint8_t bytes[kFrameRawMax]; size_t size=0; SensorSample sample; SensorHealth health; uint32_t seq=0; };
static Slot slots[4];
// Fixed owner backing (four complete payloads), independent of reader count.
static_assert(sizeof(slots)<=20*1024,"snapshot publication memory budget");
static Config completedConfig;
static uint64_t publishedGeneration=0;
static protocol::Optional<protocol::Revision> calibratedRevision={};
static TryLock configLock;
struct Application {
  ConfigSnapshot config;
  protocol::ResetBarrier barrier={};
  uint64_t ordinal=0,deadline=0,generation=0,admittedGeneration=0;
  uint32_t mutation=0;
  uint8_t state=0; // empty/queued/running/worker-complete
  protocol::Code workerResult=protocol::Code::busy,terminal=protocol::Code::busy;
  bool observed=false,cleanup=false;
};
static Application application;
static uint64_t nextApplication=1;
static std::atomic<uint32_t> mutationSerial(0);
static void invalidateApplication(){
  capture::retire();retention::retire();
  const uint32_t old=mutationSerial.load();if(old!=UINT32_MAX)mutationSerial.store(old+1);
} // loop-only admission serial; saturates, never aliases an old request

static_assert(sizeof(Application)<=1024,"reserved configuration application budget");
static bool sameRevision(const protocol::Revision &a,const protocol::Revision &b){
  return a.config_epoch==b.config_epoch&&a.calibration_revision==b.calibration_revision&&protocol::equal(a.active_hash,b.active_hash);
}
static bool sameBarrier(const protocol::ResetBarrier &a,const protocol::ResetBarrier &b){
  return a.id==b.id&&sameRevision(a.old_revision,b.old_revision);
}
static void reconcileApplication();
static void processApplication();
static std::atomic<bool> invalidPublication(true);
static uint32_t failures[4]={},losses[4]={};
static uint64_t sentIds[4]={}; // loop-owned delivery cursors
static imu::Sample imuLast,imuPublished;
static std::atomic<bool> imuPending(false);
static std::atomic<uint8_t> recoveryRequested(0);
static void increment(uint32_t &v){if(v!=UINT32_MAX)++v;}
static void queueLog(const char *fmt,...){
  if(!logQueue)return;char line[120];va_list ap;va_start(ap,fmt);vsnprintf(line,sizeof(line),fmt,ap);va_end(ap);
  xQueueSend(logQueue,line,0);
}
struct QueuedLog:Print { char line[120];size_t n=0;
  size_t write(uint8_t c) override {if(c=='\n'){line[n]=0;queueLog("%s",line);n=0;}else if(n+1<sizeof(line))line[n++]=char(c);return 1;}
};
static QueuedLog driverLog;
struct Command { char verb[8]={},args[97]={}; bool hasArgs=false; uint64_t ordinal=0;
  usb::SensorCommandReply reply;Config config;uint8_t state=0; // free/queued/running/done
};
static Command commands[4];
static_assert(sizeof(commands)<=4*1024,"reserved command/result memory budget");
static uint8_t commandHead=0,commandCount=0;
static uint64_t nextOrdinal=1;
static bool ordinalsExhausted=false;
static usb::SensorCommandReply *currentReply=nullptr;
static void commandError(const char *s){if(currentReply){snprintf(currentReply->text,sizeof(currentReply->text),"%s",s);currentReply->success=false;}}
static void ack(const char *s){commandError(s);}
static void ackOk(const char *s){commandError(s);currentReply->success=true;}
static inline void putU8(uint8_t *p,size_t &o,uint8_t v){p[o++]=v;}
static inline void putU16(uint8_t *p,size_t &o,uint16_t v){p[o++]=v;p[o++]=v>>8;}
static inline void putI16(uint8_t *p,size_t &o,int16_t v){putU16(p,o,uint16_t(v));}
static inline void putU32(uint8_t *p,size_t &o,uint32_t v){for(unsigned i=0;i<4;++i)p[o++]=uint8_t(v>>(8*i));}
static size_t buildPayload(const Config &cfg, uint8_t *p, const VL53L5CX_ResultsData &d, uint32_t seq,
                                  uint8_t ledState, uint8_t ledTransition) {
  size_t o = 0;

  // header — layout per PROTOCOL.md §3.1
  putU8(p, o, FRAME_RANGING);
  putU8(p, o, PROTOCOL_VERSION);
  putU32(p, o, seq);
  putU32(p, o, millis());
  putU8(p, o, (uint8_t)(int8_t)-128);  // silicon_temp sentinel: not exposed by the SparkFun wrapper's bundled ULD
  putU8(p, o, cfg.resolution);
  putU8(p, o, (uint8_t)VL53L5CX_NB_TARGET_PER_ZONE);
  putU8(p, o, ledState);               // actual drive during this frame
  putU8(p, o, cfg.led_duty_cmd);       // commanded duty (remembered across LED OFF)
  putU8(p, o, ledTransition);
  putU8(p, o, cfg.sharpener);
  putU8(p, o, cfg.target_order);
  putU8(p, o, cfg.ranging_mode);
  putU8(p, o, cfg.integration_ms);
  putU8(p, o, cfg.freq_hz);
  putU8(p, o, cfg.tag_len);
  memcpy(p + o, cfg.tag, cfg.tag_len);
  o += cfg.tag_len;

  // zone block — native zone order, raw indices (host applies orientation)
  const uint8_t Z = cfg.resolution;
  for (uint8_t z = 0; z < Z; z++) {
    putU32(p, o, d.ambient_per_spad[z]);
    putU32(p, o, d.nb_spads_enabled[z]);
    putU8(p, o, d.nb_target_detected[z]);
  }

  // zone-target block — zone-major, target-minor (ST ULD array layout)
  for (uint8_t z = 0; z < Z; z++) {
    for (uint8_t t = 0; t < VL53L5CX_NB_TARGET_PER_ZONE; t++) {
      const uint16_t i = (uint16_t)z * VL53L5CX_NB_TARGET_PER_ZONE + t;
      putU32(p, o, d.signal_per_spad[i]);
      putU16(p, o, d.range_sigma_mm[i]);
      putI16(p, o, d.distance_mm[i]);
      putU8(p, o, d.target_status[i]);
      putU8(p, o, d.reflectance[i]);
    }
  }

  return o;
}

static bool applySensorConfigTo(SparkFun_VL53L5CX &tof) {
  bool ok = true;
  if (!tof.setResolution(cfg.resolution)) { queueLog("cfg: setResolution(%u) FAILED", cfg.resolution); ok = false; }
  if (!tof.setRangingFrequency(cfg.freq_hz)) { queueLog("cfg: setRangingFrequency(%u) FAILED", cfg.freq_hz); ok = false; }
  if (!tof.setRangingMode(cfg.ranging_mode ? SF_VL53L5CX_RANGING_MODE::AUTONOMOUS
                                           : SF_VL53L5CX_RANGING_MODE::CONTINUOUS)) {
    queueLog("cfg: setRangingMode FAILED"); ok = false;
  }
  if (!tof.setSharpenerPercent(cfg.sharpener)) { queueLog("cfg: setSharpenerPercent(%u) FAILED", cfg.sharpener); ok = false; }
  if (!tof.setTargetOrder(cfg.target_order ? SF_VL53L5CX_TARGET_ORDER::STRONGEST
                                           : SF_VL53L5CX_TARGET_ORDER::CLOSEST)) {
    queueLog("cfg: setTargetOrder FAILED"); ok = false;
  }
  return ok;
}

// Read the sensor's actual accepted values back into cfg so the banner, every
// frame header, and every ACK report silicon truth, not intent. Ranging must
// be stopped when this is called.
//
// Read-backs are RANGE-CHECKED before caching: on a transient I2C fault the
// SparkFun getters return 0 / enum ERROR, and caching garbage would poison
// later validation math (a cached freq_hz=0 would make integCeiling() divide
// by zero and panic-reboot the board). Invalid read-backs keep the previous
// cached value and log loudly.
static bool readConfig(SparkFun_VL53L5CX &tof,Config &applied) {
  Config next=applied;
  const uint8_t resolution=tof.getResolution(),freq=tof.getRangingFrequency(),sharp=tof.getSharpenerPercent();
  const auto order=tof.getTargetOrder();const auto mode=tof.getRangingMode();
  const uint32_t integration=tof.getIntegrationTime();
  if((resolution!=16&&resolution!=64)||!freq||freq>(resolution==64?15:60)||sharp>99||
     (order!=SF_VL53L5CX_TARGET_ORDER::CLOSEST&&order!=SF_VL53L5CX_TARGET_ORDER::STRONGEST)||
     (mode!=SF_VL53L5CX_RANGING_MODE::CONTINUOUS&&mode!=SF_VL53L5CX_RANGING_MODE::AUTONOMOUS)||
     integration<2||integration>1000){queueLog("cfg: invalid readback; sensor configuration unavailable");return false;}
  next.resolution=resolution;next.freq_hz=freq;next.sharpener=sharp;
  next.target_order=order==SF_VL53L5CX_TARGET_ORDER::STRONGEST;
  next.ranging_mode=mode==SF_VL53L5CX_RANGING_MODE::AUTONOMOUS;
  next.integration_ms=uint8_t(integration>255?255:integration);applied=next;return true;
}
static bool refreshConfigFromSensor(){return readConfig(tof,cfg);}
static bool commandTouched=false;

// -- the config dance ------------------------------------------------------
static bool ownerStop() {
  if (!tofOk || !tofFleet.present[0]) { commandError("ERR sensor offline"); return false; }
  commandTouched=true;
  if (!tof.stopRanging()) {
    queueLog("cfg: stopRanging FAILED — configuration aborted");
    commandError("ERR stopRanging failed; configuration not applied");
    return false;
  }
  return true;
}

// Refresh + restart. Returns false when ranging could not be restarted, in
// which case the sensor is marked offline (visible via BANNER: sensor_online=0)
// — the host is never left silently waiting for frames that won't come.
static bool ownerStart() {
  const bool valid=refreshConfigFromSensor();
  const bool started=tof.startRanging();
  const bool idleRestored=sensorsActive||(started&&tof.stopRanging()&&tof.setPowerMode(SF_VL53L5CX_POWER_MODE::SLEEP));
  ranging[0]=valid&&started&&sensorsActive;
  configuredRates[0]=valid&&started&&idleRestored?cfg.freq_hz:0;
  if (!valid || !started || !idleRestored) {
    tofOk = false;
    queueLog("cfg: startRanging FAILED after config change — sensor OFFLINE (BANNER shows sensor_online=0)");
    return false;
  }
  return true;
}

#define CMD_LINE_MAX 96
#define TAG_MAX 32
#include "commands.inc"

static void copyMirror(const Config &value){
  const bool on=reported.led_on,blink=reported.led_blink;const uint8_t duty=reported.led_duty_cmd;
  reported=value;reported.led_on=on;reported.led_blink=blink;reported.led_duty_cmd=duty;
}
static void markBoundary(){
  capture::retire();retention::retire();
  const int64_t at=esp_timer_get_time();
  generationStartedUs=at>0?uint64_t(at):UINT64_MAX;
}
static bool publishBoundary(){
  TryGuard guard(publicationLock);if(!guard.held)return false;
  for(unsigned i=0;i<4;++i){slots[i].size=0;slots[i].health.kind=i==3?SampleKind::imu:SampleKind::tof;
    slots[i].health.sensor_id=i==3?0:uint8_t(i);slots[i].health.last_good_us={};
    slots[i].health.failures=failures[i];
    slots[i].health.state=(i==3?imuOk:(i<tofm::N&&tofFleet.present[i]))?(i!=3&&(!tofOk||(sensorsActive&&!ranging[i]))?SensorState::failed:SensorState::starting):SensorState::absent;
  }
  imuPending.store(false);imuPublished={};
  publishedGeneration=generation;completedConfig=cfg;calibratedRevision={};
  invalidPublication.store(false,std::memory_order_release);return true;
}
static bool readSnapshot(SensorSnapshot &out,bool healthOnly){
  if((out.capacity&&!out.storage)||out.capacity>SIZE_MAX-size_t(reinterpret_cast<uintptr_t>(out.storage)))return false;
  const uintptr_t begin=reinterpret_cast<uintptr_t>(out.storage),end=begin+out.capacity;
  const uintptr_t object=reinterpret_cast<uintptr_t>(&out);
  if(out.capacity&&begin<object+sizeof(out)&&end>object)return false;
  TryGuard guard(publicationLock);if(!guard.held||invalidPublication.load(std::memory_order_acquire)||!publishedGeneration)return false;
  size_t bytes=0;for(const auto &s:slots)bytes+=s.size;
  if(!healthOnly&&(bytes>out.capacity||(bytes&&!out.storage)))return false;
  SensorSnapshot next;next.storage=out.storage;next.capacity=out.capacity;next.configuration_generation=publishedGeneration;next.revision=calibratedRevision;
  size_t at=0;const int64_t now=esp_timer_get_time();
  for(unsigned i=0;i<4;++i){
    if(i>=tofm::N&&i!=3)continue;
    next.health[next.health_count]=slots[i].health;
    auto &h=next.health[next.health_count++];
    if(h.state==SensorState::ready&&h.last_good_us.present&&
       (now<0||uint64_t(now)<h.last_good_us.value||uint64_t(now)-h.last_good_us.value>500000))h.state=SensorState::stale;
    if(healthOnly||!slots[i].size)continue;
    auto &sample=next.samples[next.sample_count++];sample=slots[i].sample;
    memcpy(out.storage+at,slots[i].bytes,slots[i].size);
    sample.payload={out.storage+at,slots[i].size};at+=slots[i].size;
  }
  out=next;return true;
}
bool snapshot(SensorSnapshot &out){return readSnapshot(out,false);}
bool snapshotHealth(SensorSnapshot &out){return readSnapshot(out,true);}
// All calls into control below are loop-only; publication readers/worker never
// access the control arbiter, engine or parser workspace.
static void reconcileApplication(){
  using protocol::Code;
  {TryGuard publication(publicationLock);if(publication.held&&calibratedRevision.present){
    protocol::Revision current={};
    if(!control::readRevision(current)||!sameRevision(current,calibratedRevision.value))calibratedRevision={};
  }}
  protocol::ResetBarrier cleanup={};
  {TryGuard guard(configLock);if(!guard.held||!application.state)return;
    auto &a=application;
    if(a.terminal==Code::busy){
      const int64_t now=esp_timer_get_time();
      if(now<=0||uint64_t(now)<a.deadline-5000000||uint64_t(now)>=a.deadline)a.terminal=Code::timeout;
      else if(mutationSerial.load()!=a.mutation||!control::validateReset(a.barrier).ok())a.terminal=Code::stale;
      else {protocol::Revision revision={};
        if(!control::readRevision(revision)||!sameRevision(revision,a.config.local.revision))a.terminal=Code::stale;
      }
      if(a.terminal!=Code::busy)a.cleanup=true;
    }
    if(a.cleanup){cleanup=a.barrier;a.cleanup=false;}
  }
  // Release only our still-valid stopped barrier; never consume a replacement.
  if(cleanup.id&&control::validateReset(cleanup).ok())control::finishReset(cleanup,cleanup.old_revision);
}
protocol::Result configure(const ConfigSnapshot &config,const protocol::ResetBarrier &barrier){
  using protocol::Code;
  if(!begun.load())return {Code::not_ready};
#ifdef RRV2_PIN_PATTERN
  return {Code::unsupported};
#endif
  reconcileApplication();
  TryGuard guard(configLock);if(!guard.held)return {Code::busy};
  auto &a=application;
  const bool same=a.state&&sameBarrier(a.barrier,barrier)&&control::configuration::equal(a.config.local,config.local);
  if(a.state&&!same&&(!a.observed||a.state!=3))return {Code::busy};
  if(same&&a.terminal!=Code::busy){
    if(a.terminal==Code::ok){
      protocol::Revision current={};
      if(!control::readRevision(current)||!sameRevision(current,a.config.local.revision))a.terminal=Code::stale;
      else {TryGuard publication(publicationLock);if(!publication.held)return {Code::busy};
        if(invalidPublication.load()||publishedGeneration!=a.generation||!calibratedRevision.present||
           !sameRevision(calibratedRevision.value,a.config.local.revision))a.terminal=Code::stale;
      }
    }
    a.observed=true;return {a.terminal};
  }
  control::configuration::LocalConfig current;
  const auto projection=control::readLocalConfig(current);if(!projection.ok())return projection;
  if(!control::configuration::equal(config.local,current))return {Code::stale};
  if(!sameRevision(barrier.old_revision,current.revision))return {Code::stale};
  const auto proof=control::validateReset(barrier);if(!proof.ok())return proof;
  if(same){
    if(a.state!=3)return {Code::busy};
    if(a.workerResult!=Code::ok){a.terminal=a.workerResult;a.cleanup=true;a.observed=true;return {a.terminal};}
    TryGuard publication(publicationLock);if(!publication.held)return {Code::busy};
    if(invalidPublication.load()||publishedGeneration!=a.generation){a.terminal=Code::stale;a.cleanup=true;a.observed=true;return {a.terminal};}
    calibratedRevision={true,current.revision};a.terminal=Code::ok;a.observed=true;return {Code::ok};
  }
  if(!nextApplication||mutationSerial.load()==UINT32_MAX)return {Code::full};
  {TryGuard commandsGuard(commandLock);if(!commandsGuard.held||commandCount||recoveryRequested.load())return {Code::busy};}
  if(!isfinite(current.tof_hz)||current.tof_hz<1||current.tof_hz>60||floor(current.tof_hz)!=current.tof_hz||current.tof_count!=tofm::N)return {Code::unsupported};
  for(unsigned i=0;i<current.tof_count;++i){const auto &t=current.tof[i];
    if(t.sensor_id!=i||t.rows!=t.columns||(t.rows!=4&&t.rows!=8)||(t.rows==8&&current.tof_hz>15))return {Code::unsupported};
    if(!(presentCache.load()&(1u<<i)))return {Code::not_ready};
  }
  const int64_t now=esp_timer_get_time();if(now<=0||uint64_t(now)>UINT64_MAX-5000000)return {Code::not_ready};
  {TryGuard publication(publicationLock);if(!publication.held||invalidPublication.load()||!publishedGeneration)return {Code::busy};a={};a.admittedGeneration=publishedGeneration;}
  a.mutation=mutationSerial.load();a.config=config;a.barrier=barrier;a.ordinal=nextApplication;a.deadline=uint64_t(now)+5000000;a.state=1;
  nextApplication=nextApplication==UINT64_MAX?0:nextApplication+1;
  return {Code::busy};
}
protocol::Submit requestRecovery(uint8_t sensor){
  if(sensor>=tofm::N)return {false,0,0,{true,protocol::Code::invalid}};
  if(!begun.load())return {false,0,0,{true,protocol::Code::not_ready}};
#ifdef RRV2_PIN_PATTERN
  return {false,0,0,{true,protocol::Code::unsupported}};
#endif
  invalidateApplication();
  uint8_t old=recoveryRequested.fetch_or(uint8_t(1u<<sensor));
  return {true,uint32_t(bool(old&(1u<<sensor))),0,{}};
}
protocol::Result submitUsbCommand(const char *verb,const char *args){
  using protocol::Code;
  if(!verb)return {Code::invalid};
  size_t v=strnlen(verb,8),a=args?strnlen(args,97):0;
  if(!v||v>=8||a>96||v+(args?1+a:0)>96)return {Code::invalid};
  if(args&&(memchr(args,'\r',a)||memchr(args,'\n',a)))return {Code::invalid};
  bool known=false;for(auto name:{"SHARP","ORDER","MODE","INTEG","FREQ","RES","TAG","START","STOP","IMURST"})if(strcmp(verb,name)==0)known=true;
  if(!known)return {Code::unsupported};
  if(!begun.load())return {Code::not_ready};
#ifdef RRV2_PIN_PATTERN
  return {Code::unsupported};
#endif
  TryGuard guard(commandLock);if(!guard.held)return {Code::busy};
  if(ordinalsExhausted)return {Code::closed};if(commandCount==4)return {Code::full};
  auto &c=commands[(commandHead+commandCount)%4];
  memcpy(c.verb,verb,v+1);if(args)memcpy(c.args,args,a+1);else c.args[0]=0;
  c.hasArgs=args;c.ordinal=nextOrdinal;c.reply={};c.reply.ordinal=c.ordinal;c.state=1;
  if(nextOrdinal==UINT64_MAX)ordinalsExhausted=true;else ++nextOrdinal;
  ++commandCount;invalidateApplication();return {Code::ok};
}
bool takeUsbReply(usb::SensorCommandReply &out){
  TryGuard guard(commandLock);if(!guard.held||!commandCount)return false;
  auto &c=commands[commandHead];if(c.state!=3)return false;
  out=c.reply;copyMirror(c.config);c.state=0;commandHead=(commandHead+1)%4;--commandCount;return true;
}
static void processCommand(){
  // A running command owns its slot until the loop consumes its completion.
  static int active=-1;static bool executed=false;
  if(active<0){TryGuard guard(commandLock);if(!guard.held)return;
    for(unsigned n=0;n<commandCount;++n){unsigned i=(commandHead+n)%4;if(commands[i].state==1){active=int(i);commands[i].state=2;break;}}
  }
  if(active<0)return;
  Command &c=commands[active];
  if(!executed){
    currentReply=&c.reply;commandTouched=false;char *args=c.hasArgs?c.args:nullptr;
    invalidPublication.store(true,std::memory_order_release);capture::retire();retention::retire();
    if(generation==UINT64_MAX)ack("ERR sensor configuration generation exhausted");
    else if(!strcmp(c.verb,"SHARP"))cmdSharp(args);
    else if(!strcmp(c.verb,"ORDER"))cmdOrder(args);
    else if(!strcmp(c.verb,"MODE"))cmdMode(args);
    else if(!strcmp(c.verb,"INTEG"))cmdInteg(args);
    else if(!strcmp(c.verb,"FREQ"))cmdFreq(args);
    else if(!strcmp(c.verb,"RES"))cmdRes(args);
    else if(!strcmp(c.verb,"TAG"))cmdTag(args);
    else if(!strcmp(c.verb,"START")){cfg.streaming=true;ackOk("ACK START");}
    else if(!strcmp(c.verb,"STOP")){cfg.streaming=false;ackOk("ACK STOP");}
    else if(!strcmp(c.verb,"IMURST")){
      const char *a=args?args:"";bool valid=true;
      if(!strcasecmp(a,"LOW"))imu::hold(0);else if(!strcasecmp(a,"HIGH"))imu::hold(1);else if(!strcasecmp(a,"RUN"))imu::hold(-1);
      else {ack("ERR usage: IMURST LOW|HIGH|RUN");valid=false;}
      if(valid){char b[80];snprintf(b,sizeof(b),"ACK IMURST %s int=%d",a,imu::intLevel());ackOk(b);}
    }
    if(c.reply.success){++generation;markBoundary();}
    else if(commandTouched){++generation;markBoundary();tofOk=false;ranging[0]=false;increment(failures[0]);}
    else invalidPublication.store(false,std::memory_order_release);
    c.config=cfg;currentReply=nullptr;executed=true;
    onlineCache.store(tofOk);appliedRate.store(configuredRate());
  }
  if(invalidPublication.load()&&!publishBoundary())return;
  TryGuard guard(commandLock);if(!guard.held)return;
  c.state=3;active=-1;executed=false;
}
static void failSample(unsigned i){
  increment(failures[i]);TryGuard guard(publicationLock);if(!guard.held)return;
  slots[i].health.state=SensorState::failed;slots[i].health.failures=failures[i];
}
static bool publishSample(unsigned i,const uint8_t *bytes,size_t size,uint32_t seq,uint64_t at,uint64_t driverId=0,capture::Ticket ticket={},retention::Ticket retained={}){
  if(!at||at<lastSampleUs[i]||size>kFrameRawMax||acquisitionIds[i]==UINT64_MAX||(driverId&&driverId<=acquisitionIds[i])){if(i<3)retention::cancel(2+i,retained);failSample(i);return false;}
  // ID belongs to actual acquisition, even if a busy reader forces coalescing.
  const uint64_t id=driverId?driverId:acquisitionIds[i]+1;acquisitionIds[i]=id;lastSampleUs[i]=at;
  if(i<3)retention::recordTof(i,retained,id,at,bytes,size);
  TryGuard guard(publicationLock);if(!guard.held){increment(losses[i]);return false;}
  if(invalidPublication.load()||publishedGeneration!=generation){increment(losses[i]);return false;}
  Slot &s=slots[i];if(s.size)increment(losses[i]);memcpy(s.bytes,bytes,size);s.size=size;s.seq=seq;
  s.sample.kind=i==3?SampleKind::imu:SampleKind::tof;s.sample.sensor_id=i==3?0:uint8_t(i);
  s.sample.ticket=ticket;s.sample.acquisition_id=id;s.sample.acquired_us=at;s.sample.coalesced=losses[i];
  s.health.state=SensorState::ready;s.health.last_good_us={true,at};s.health.failures=failures[i];return true;
}
static Config tofConfig[tofm::N];
static void processApplication(){
  if(ownerInput.updating)return;
  static bool awaitingPublication=false;
  {TryGuard guard(configLock);if(!guard.held)return;
    if(application.state==1){
      if(application.terminal!=protocol::Code::busy||application.mutation!=mutationSerial.load()||application.admittedGeneration!=generation){application.workerResult=protocol::Code::stale;application.state=3;return;}
      application.state=2;
    }else if(application.state!=2)return;
  }
  // Config/barrier and reserved slot remain immutable until this owner marks
  // state3, even if the loop times out and retires authority during a held call.
  if(!awaitingPublication){
    bool ok=generation!=UINT64_MAX;
    if(ok){
      invalidPublication.store(true,std::memory_order_release);capture::retire();retention::retire();
      for(unsigned i=0;i<application.config.local.tof_count;++i){
        auto &sensor=tofFleet.sensor[i];const auto &wanted=application.config.local.tof[i];
        Config applied=i==0?cfg:tofConfig[i];bool good=tofFleet.present[i]&&application.mutation==mutationSerial.load();
        good=good&&sensor.setPowerMode(SF_VL53L5CX_POWER_MODE::WAKEUP);
        good=good&&sensor.stopRanging();
        good=good&&sensor.setResolution(uint8_t(wanted.rows*wanted.columns));
        good=good&&sensor.setRangingFrequency(uint8_t(application.config.local.tof_hz));
        good=good&&readConfig(sensor,applied);
        good=good&&applied.resolution==wanted.rows*wanted.columns&&applied.freq_hz==application.config.local.tof_hz;
        if(good){tofConfig[i]=applied;if(i==0)cfg=applied;}
        const bool started=good&&sensor.startRanging();
        const bool restored=sensorsActive||(started&&sensor.stopRanging()&&sensor.setPowerMode(SF_VL53L5CX_POWER_MODE::SLEEP));
        good=good&&started&&restored;ranging[i]=good&&sensorsActive;configuredRates[i]=good?applied.freq_hz:0;
        if(!good)increment(failures[i]);ok=ok&&good;
      }
      ++generation;markBoundary();
    }
    tofOk=ok;onlineCache.store(ok);appliedRate.store(configuredRate());
    application.workerResult=ok?protocol::Code::ok:protocol::Code::failed;
    application.generation=generation;awaitingPublication=true;
  }
  if(invalidPublication.load()&&!publishBoundary())return;
  TryGuard guard(configLock);if(!guard.held)return;
  application.state=3;awaitingPublication=false;
}
static void initializeTof(uint32_t timeout){
  invalidPublication.store(true);capture::retire();retention::retire();onlineCache.store(false);appliedRate.store(0);
  if(generation==UINT64_MAX){tofOk=false;return;}
  for(auto &rate:configuredRates)rate=0;
  tofFleet.bus[0]->setClock(I2C_HZ_FALLBACK);
  auto result=tofm::assignAll(tofFleet,driverLog,timeout,true);
  tofFleet.bus[0]->setClock(i2cHz);
  unsigned present=0;for(int i=0;i<tofm::N;++i)if(tofFleet.present[i])present|=1u<<i;
  presentCache.store(present);tofOk=(result==tofm::OK||result==tofm::SENSOR_MISSING)&&present;
  if(tofOk){
    for(unsigned attempt=0;attempt<2;++attempt){bool all=true;
      for(int i=0;i<tofm::N;++i){ranging[i]=false;if(!tofFleet.present[i])continue;
        bool ok=applySensorConfigTo(tofFleet.sensor[i]);Config applied=cfg;
        ok=readConfig(tofFleet.sensor[i],applied)&&ok;if(ok){tofConfig[i]=applied;if(i==0)cfg=applied;}
        ok=tofFleet.sensor[i].startRanging()&&ok;ranging[i]=ok;configuredRates[i]=ok?applied.freq_hz:0;all=all&&ok;if(!ok)increment(failures[i]);
      }
      if(all||i2cHz==I2C_HZ_FALLBACK)break;i2cHz=I2C_HZ_FALLBACK;tofFleet.bus[0]->setClock(i2cHz);
    }
  }
  bool anyRanging=false;for(bool r:ranging)anyRanging=anyRanging||r;tofOk=tofOk&&anyRanging;
  // Bring-up starts every present sensor; reapply the retained idle state on
  // this same owner before consumers can observe completion.
  if(!sensorsActive&&tofOk)for(int i=0;i<tofm::N;++i)if(ranging[i]){
    bool stopped=tofFleet.sensor[i].stopRanging();bool slept=stopped&&tofFleet.sensor[i].setPowerMode(SF_VL53L5CX_POWER_MODE::SLEEP);if(!slept)increment(failures[i]);ranging[i]=false;
  }
  busCache.store(i2cHz);onlineCache.store(tofOk);appliedRate.store(configuredRate());bannerPending.store(true);
  lastRetry=millis();++generation;markBoundary();
}
static void ownerPower(){
  if(!ownerInput.valid||ownerInput.updating)return;
  const int64_t at=esp_timer_get_time();
  bool want=ownerInput.usb&&cfg.streaming;
  want=want||ownerInput.legacy||(at>=0&&uint64_t(at)<ownerInput.independentUntil);
  if(want==sensorsActive){idleSince=0;return;}
  const uint32_t now=millis();if(!want){if(!idleSince){idleSince=now;return;}if(uint32_t(now-idleSince)<1000)return;}
  idleSince=0;sensorsActive=want;unsigned resumed=0,present=0;
  if(tofOk)for(int i=0;i<tofm::N;++i){if(!tofFleet.present[i])continue;++present;auto &s=tofFleet.sensor[i];
    bool ok=want?(s.setPowerMode(SF_VL53L5CX_POWER_MODE::WAKEUP)&&s.startRanging()):(s.stopRanging()&&s.setPowerMode(SF_VL53L5CX_POWER_MODE::SLEEP));
    ranging[i]=want&&ok;if(ranging[i])++resumed;if(!ok)failSample(i);
  }
  if(want&&present&&!resumed){tofOk=false;onlineCache.store(false);appliedRate.store(0);}
  if(imuOk)imu::setRate(want?IMU_REPORT_MS:IMU_IDLE_REPORT_MS);
}
static void acquireTof(){
  if(!ownerInput.acquire||ownerInput.updating||!tofOk||!cfg.streaming||!sensorsActive)return;
  const uint32_t now=millis();if(uint32_t(now-lastPoll)<2)return;lastPoll=now;
  static uint8_t bytes[kFrameRawMax];
  for(int n=1;n<=tofm::N;++n){const int i=n%tofm::N;
    if(!ranging[i]||!tofFleet.sensor[i].isDataReady())continue;
    const auto before=capture::begin();const auto retained=retention::begin(2+i);
    if(!tofFleet.sensor[i].getRangingData(&results)){retention::cancel(2+i,retained);failSample(i);continue;}
    const auto ticket=capture::complete(before);
    const int64_t at=esp_timer_get_time();uint8_t state=0,transition=0,duty=0;
    if(i==0)usb::captureFrameLed(state,transition,duty);
    else duty=usb::commandedLedDuty();
    Config captured=i==0?cfg:tofConfig[i];captured.led_duty_cmd=duty;
    // TAG labels all streams; unlike driver settings it is not per-device.
    captured.tag_len=cfg.tag_len;memcpy(captured.tag,cfg.tag,sizeof(captured.tag));
    if(i!=0){state=0;transition=0;}
    uint32_t seq=wireSeq[i]++;size_t length=buildPayload(captured,bytes,results,seq,state,transition);
    publishSample(i,bytes,length,seq,at<0?0:uint64_t(at),0,ticket,retained);
    if(i==0)sequenceCache.store(wireSeq[0]);
  }
}
static void ownerImu(){
#ifdef RRV2_IMU_WT901
  if(imuOk&&!ownerInput.updating)imu::poll(Wire1,100000);
#endif
  for(unsigned i=0;i<8;++i){const char *m=imu::takeLog();if(!m)break;queueLog("imu: %s",m);}
  const bool on=imu::online();imuOnlineCache.store(on);
  if(!on){TryGuard guard(publicationLock);if(guard.held&&slots[3].health.last_good_us.present)slots[3].health.state=SensorState::stale;return;}
  imu::Sample batch[32];size_t count=imu::drain(batch,32);
  // Consume a bounded second ring batch to coalesce legacy collaborators too.
  imu::Sample last;if(count)last=batch[count-1];
  size_t more=imu::drain(batch,32);if(more)last=batch[more-1];if(!count&&!more)return;
  // Independent SPI acquisition may still have an observation queued from the
  // previous generation. Equal clock ticks cannot establish post-boundary order.
  if(last.acquired_us&&last.acquired_us<=generationStartedUs){increment(losses[3]);return;}
  // Only the historical both-zero collaborator is forwarded without proof.
  // Partial metadata is malformed, not permission to enter the legacy path.
  if(!last.acquired_us&&!last.acquisition_id){
    TryGuard guard(publicationLock);if(guard.held&&!invalidPublication.load()){imuPublished=last;imuPending.store(true);}return;
  }
  if(!last.acquired_us||!last.acquisition_id){failSample(3);return;}
  uint8_t bytes[45];size_t o=0;putU32(bytes,o,last.seq);
  memcpy(bytes+o,last.q,16);o+=16;memcpy(bytes+o,last.gyro,12);o+=12;memcpy(bytes+o,last.accel,12);o+=12;bytes[o++]=last.accuracy;
  if(publishSample(3,bytes,o,last.seq,last.acquired_us,last.acquisition_id,last.ticket)){
    TryGuard guard(publicationLock);if(guard.held){imuPublished=last;imuPending.store(true);}
  }
}
static void owner(void *){
#ifdef RRV2_PIN_PATTERN
  const int pins[]={I2C1_SCL_PIN,I2C1_SDA_PIN,TOF_SEL_A_PIN,TOF_SEL_B_PIN,I2C2_SDA_PIN,I2C2_SCL_PIN,
    IMU_SCK_PIN,IMU_MISO_PIN,IMU_MOSI_PIN,IMU_CS_PIN,IMU_INT_PIN,IMU_RST_PIN};
  const int values[]={0,1,1,0,1,0,1,0,1,0,1,0};
  Wire.end();for(size_t i=0;i<sizeof(pins)/sizeof(pins[0]);++i){int value=RRV2_PIN_PATTERN==2?!values[i]:values[i];pinMode(pins[i],OUTPUT);digitalWrite(pins[i],value);queueLog("pattern%d: GPIO%d=%d",int(RRV2_PIN_PATTERN),pins[i],value);}
  publishBoundary();for(;;)vTaskDelay(1);
#else
  tofm::busRecover(I2C1_SDA_PIN,I2C1_SCL_PIN,nullptr);Wire.begin(I2C1_SDA_PIN,I2C1_SCL_PIN,I2C_HZ);Wire.setTimeOut(20);
#if defined(TOF_TOPOLOGY_PER_BUS)
  tofm::busRecover(I2C2_SDA_PIN,I2C2_SCL_PIN,nullptr);Wire1.begin(I2C2_SDA_PIN,I2C2_SCL_PIN);Wire1.setClock(I2C_HZ);Wire1.setTimeOut(20);
#endif
  imuOk=imu::begin(IMU_REPORT_MS);
#ifdef RRV2_IMU_WT901
  pinMode(I2C2_SDA_PIN,INPUT_PULLUP);pinMode(I2C2_SCL_PIN,INPUT_PULLUP);
  Wire1.begin(I2C2_SDA_PIN,I2C2_SCL_PIN,100000);Wire1.setTimeOut(20);
#endif
  if(RRV2_HAS_TOF)initializeTof(3000);
  for(;;){
    {TryGuard guard(inputLock);if(guard.held)ownerInput=input;}
    if(invalidPublication.load()&&!publishBoundary()){vTaskDelay(1);continue;}
    processCommand();processApplication();ownerPower();ownerImu();acquireTof();
    const bool retry=!ownerInput.updating&&recoveryRequested.exchange(0)!=0;
    if(!ownerInput.updating&&(retry||(!tofOk&&uint32_t(millis()-lastRetry)>=3000))){
      lastRetry=millis();if(RRV2_HAS_TOF&&(retry||tofm::anySensor(tofFleet)))initializeTof(500);
    }
    vTaskDelay(1);
  }
#endif
}
static void publishInput(bool enableAcquisition=false){
  demandWanted(); // loop-owned current-session fence, never invoked by the worker
  Input next;next.valid=true;next.usb=bool(Serial);next.legacy=fleetSensorsWanted();next.updating=fleetUpdating();
  auto &demands=demand_detail::table();
  next.independentUntil=demands.generation?demands.expires:0;
  for(const auto &d:demands.entries)if(d.consumer_id&&d.expires_us>next.independentUntil)next.independentUntil=d.expires_us;
  TryGuard guard(inputLock);if(guard.held){next.acquire=input.acquire||enableAcquisition;input=next;}
}
void begin(){
  static bool attempted=false;if(attempted)return;attempted=true;begun.store(true);
  demand_detail::table().rate=[](){return uint16_t(appliedRate.load());};
  logQueue=xQueueCreate(48,120);
  if(!logQueue||xTaskCreatePinnedToCore(owner,"acquisition",8192,nullptr,1,&ownerTask,1)!=pdPASS){begun.store(false);onlineCache.store(false);}
}
void serviceTofBringUp(){
  reconcileApplication();
  if(logQueue&&(fleetOwnsMotors()||millis()>=20000||Serial)){
    char line[120];for(unsigned i=0;i<48&&xQueueReceive(logQueue,line,0)==pdTRUE;++i)hooks.log("%s",line);
  }
  {TryGuard guard(publicationLock);if(guard.held&&publishedGeneration)copyMirror(completedConfig);}
  if(bannerPending.exchange(false))hooks.banner();
}
void retryTofIfAbsent(){publishInput();}
void serviceSensorPower(){publishInput();}
bool collecting(){return demandWanted()||fleetSensorsWanted()||(bool(Serial)&&reported.streaming);}
void pollImu(){
  publishInput();static bool wasOnline=false;bool on=imuOnlineCache.load();
  if(on!=wasOnline){wasOnline=on;fleetSetCapability(FLEET_CAP_IMU,on);}
  bool send=false;{TryGuard guard(publicationLock);if(guard.held&&imuPending.exchange(false)){imuLast=imuPublished;send=true;}}
  if(on&&send){if(hooks.imuDelivery)hooks.imuDelivery(imuLast);else fleetSendImu(imuLast.seq,imuLast.q,imuLast.gyro,imuLast.accel,imuLast.accuracy);}
}
void acquire(uint32_t &profile){
  const uint32_t started=micros();publishInput(true);
  static uint8_t bytes[kFrameRawMax];
  for(int n=1;n<=tofm::N;++n){const int i=n%tofm::N;size_t size=0;capture::Observation observation;
    {TryGuard guard(publicationLock);if(guard.held&&!invalidPublication.load()&&slots[i].size&&sentIds[i]!=slots[i].sample.acquisition_id){
      size=slots[i].size;memcpy(bytes,slots[i].bytes,size);sentIds[i]=slots[i].sample.acquisition_id;
      observation.id=slots[i].sample.acquisition_id;observation.acquired_us=slots[i].sample.acquired_us;observation.ticket=slots[i].sample.ticket;}}
    if(!size)continue;if(i==0&&Serial)hooks.usbFrame(bytes,size);if(hooks.tofDelivery)hooks.tofDelivery(uint8_t(i),bytes,size,observation);else fleetSendTof(uint8_t(i),bytes,size);
  }
  profile+=micros()-started;
}
void bind(const Hooks &value){hooks=value;}
Config &configuration(){return reported;}
SparkFun_VL53L5CX &primary(){return tof;}
bool danceStop(){return false;}
bool danceStart(){return false;}
bool online(){return onlineCache.load();}
bool present(int position){return position>=0&&position<tofm::N&&(presentCache.load()&(1u<<position));}
uint32_t busHz(){return busCache.load();}
uint32_t sequence(){return sequenceCache.load();}
const imu::Sample &lastImu(){return imuLast;}
size_t buildRangingPayload(uint8_t *p,const VL53L5CX_ResultsData &d,uint32_t seq,uint8_t state,uint8_t transition){return buildPayload(reported,p,d,seq,state,transition);}
bool captureConfiguration(protocol::Revision &revision,uint64_t &value){
  TryGuard guard(publicationLock);
  if(!guard.held||invalidPublication.load()||!calibratedRevision.present||!publishedGeneration)return false;
  revision=calibratedRevision.value;value=publishedGeneration;return true;
}
} // namespace sensors
