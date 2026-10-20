#include "control/service.h"
#include "sensors/capture.h"
#include "sensors/demand.h"
#include "control/arbiter.h"
#include "control/config_validation.h"
#include "control/config_storage.h"
#include "control/motors.h"
#include "control/local_safety.h"
#include "board_config.h"
#include <Arduino.h>
#include <esp_timer.h>
#include <esp_partition.h>
#include <new>
#include <type_traits>
#include <initializer_list>
#include <atomic>
#include <algorithm>
namespace control {
namespace {
using namespace configuration;
static_assert(sizeof(Engine)+sizeof(NvsStorage)+sizeof(DocumentValidation)+kValidationBudget+4096+64<=kInternalBudget, "configuration total memory budget");
NvsStorage storage;
Engine *engine = nullptr;
// Only this cache is cross-task. Engine, NVS and the parser remain loop-owned.
// Lock order is cache -> motor; readers never acquire the motor lock.
struct CommittedRevision {
  // Byte atomic_flag lowers to a retry loop on Xtensa; a full-word strong
  // compare/exchange lowers to one S32C1I attempt, with no software retry.
  std::atomic<uint32_t> lock{0};
  bool tryAcquire() {
    uint32_t expected = 0;
    return lock.compare_exchange_strong(expected, 1, std::memory_order_acquire,
                                       std::memory_order_relaxed);
  }
  void release() { lock.store(0, std::memory_order_release); }
  protocol::Revision revision = {};
  bool present = false;
} committedRevision;
static_assert(__atomic_always_lock_free(sizeof(uint32_t), nullptr), "word CAS must be lock-free");
static_assert(sizeof(CommittedRevision) <= 64, "committed revision cache bound");
struct MotorPublication : Publication {
  bool enter() override {
    if (!committedRevision.tryAcquire()) return false;
    if (enterConfiguration()) return true;
    committedRevision.release();
    return false; // Failed entry preserves the previous committed proof.
  }
  bool publish(const Snapshot *snapshot) override { sensors::capture::retire();return publishConfiguration(snapshot); }
  void leave() override {
    // publish(candidate) precedes durable selection. Only the final Engine
    // state after commit/recovery/rollback may become a reader-visible proof.
    const auto *active = engine ? engine->active() : nullptr;
    committedRevision.revision = active ? active->revision : protocol::Revision{};
    committedRevision.present = active != nullptr;
    leaveConfiguration();
    committedRevision.release();
  }
} publication;
std::aligned_storage<sizeof(DocumentValidation),alignof(DocumentValidation)>::type validationMemory;
std::aligned_storage<sizeof(Engine),alignof(Engine)>::type engineMemory;
bool recovered = false;
uint64_t acquisition = 0;
Arbiter arbiter;
local::Permit safetyPermit;
uint64_t safetyResetEpoch=1,lastSafetyGeneration=0,lastSafetyOdom=0,rejectedGeneration=0,rejectedOdom=0;
bool commandActive=false;
// One producer: app/USB/network callbacks run synchronously on the loop. Timer
// and admissions are serialized consumers under the existing motor mutex.
// Token bytes are written only while empty, read before release-acknowledgment;
// no uint64 atomic or torn concurrent token access is required.
std::atomic<uint32_t> localVetoPending{0},globalVetoPending{0};
uint64_t localVetoToken=0;
uint64_t eventId=0;
protocol::Metric metrics[6];
void authorityStop(){arbiter.stop();commandActive=false;}
bool authorityTick(uint64_t now){
  bool veto=false;
  if(globalVetoPending.load(std::memory_order_acquire)) {
    globalVetoPending.store(0,std::memory_order_release);veto=true;
  }
  if(localVetoPending.load(std::memory_order_acquire)) {
    const auto token=localVetoToken;
    localVetoPending.store(0,std::memory_order_release);
    veto=veto||arbiter.localToken(token);
  }
  if(veto){
    safetyPermit={};
    // Missing initial sensing is expected while a stopped reset constructs the
    // grid. Revoke motion authority, not that unrelated held reset proof.
    if(commandActive || arbiter.mode()!=ControlMode::idle){authorityStop();return true;}
  }
  if(commandActive && now>=safetyPermit.valid_until){authorityStop();return true;}
  return arbiter.tick(now);
}
void authorityConfigure(const configuration::Snapshot *snapshot){
  safetyPermit={};
  commandActive=false;
  if(snapshot)arbiter.configure(snapshot->revision,snapshot->values.remote_lease_ms,snapshot->values.state_freshness_ms);
  else arbiter.configure({});
}
void authorityObserve(uint64_t id,uint64_t at){arbiter.observe(id,at);}
uint64_t authorityNow(){return uint64_t(esp_timer_get_time());}
protocol::Result authorityRequest(const protocol::FeatureRequest &request,protocol::FeatureReplyBuffer &out,
                                  bool stopped,uint64_t now,MotorDecision &decision) {
  using namespace protocol;
  if(request.kind!=RequestKind::authority && request.kind!=RequestKind::motion)return {Code::unsupported};
  const auto meta=request.kind==RequestKind::authority?request.authority.meta:request.motion.meta;
  if(!valid(request))return {Code::invalid};
  if(request.kind==RequestKind::motion && request.motion.opcode==MotionOpcode::stop) {
    arbiter.stop();decision.stop=true;if(engine)engine->stop();
  }
  uint16_t duration=0;
  Result result= eventId==UINT64_MAX ? Result{Code::full} : request.kind==RequestKind::authority ?
    arbiter.authority(request.authority,now,stopped) : arbiter.motion(request.motion,now,duration);
  if(result.ok() && request.kind==RequestKind::motion && request.motion.opcode==MotionOpcode::drive_speed &&
     (request.motion.left || request.motion.right)) {
    const auto &r=request.motion;const auto &p=safetyPermit;
    const double left=r.left*p.left_metres_per_count,right=r.right*p.right_metres_per_count;
    if(now>=p.valid_until || p.valid_until-now<1000 || p.revision.config_epoch!=r.config_epoch ||
       !protocol::equal(p.revision.active_hash,r.active_hash) || !p.max_pwm || p.track_m<=0 ||
       left<0 || right<0 || (left+right)*.5>p.max_speed_mps || fabs(right-left)/p.track_m>p.max_yaw_radps || (!p.turn_allowed && fabs(right-left)>1e-9)) {
      result={Code::not_ready};arbiter.stop();decision.stop=true;
    } else {
      duration=uint16_t(std::min<uint64_t>(duration,(p.valid_until-now)/1000));
      decision.max_pwm=p.max_pwm;decision.stall_ms=p.stall_ms;
      decision.step_left=float(p.acceleration_mps2*.01/p.left_metres_per_count);
      decision.step_right=float(p.acceleration_mps2*.01/p.right_metres_per_count);
    }
  }
  FeatureEvent events[2]={};events[0].kind=FeatureKind::command;
  events[0].command={meta,uint8_t(result.ok()?0:result.code==Code::unsupported?4:3)};
  size_t count=1;
  if(result.ok()) {
    uint8_t reason=0;
    if(request.kind==RequestKind::authority) {
      if(request.authority.action!=AuthorityAction::renew)commandActive=false;
      reason=request.authority.action==AuthorityAction::release?10:9;
      decision.stop=request.authority.action==AuthorityAction::release;
    } else {
      decision.stop=request.motion.opcode==MotionOpcode::stop;
      decision.drive=request.motion.opcode==MotionOpcode::drive_speed;
      decision.left=int16_t(request.motion.left);decision.right=int16_t(request.motion.right);decision.ms=duration;
      commandActive=decision.drive && (decision.left || decision.right);
      reason=decision.stop?2:0;
    }
    if(reason && (request.selected_features & 8)) {
      auto *grant=arbiter.grant();
      const auto *active=engine?engine->active():nullptr;
      metrics[0]={11,grant?grant->owner_id:0};metrics[1]={12,grant?grant->epoch:0};
      metrics[2]={13,grant?grant->expires_us:0};metrics[3]={14,meta.command_seq};
      metrics[4]={15,active?active->revision.config_epoch:0};metrics[5]={16,0};
      events[1].kind=FeatureKind::diagnostic;auto &event=events[1].diagnostic;
      event.identity.kind=IdentityKind::connected;event.identity.connected=meta.identity;
      event.event_id=++eventId;event.occurred_us=now;event.category=5;event.reason=reason;
      event.metrics=metrics;event.metric_count=6;count=2;
    }
  }
  if(!out.publish(events,count)){arbiter.stop();decision={};decision.stop=true;return {Code::full};}
  return {Code::ok}; // a correlated domain rejection is admitted, never a disconnect
}
char pinRevision[32], layoutRevision[32];
uint32_t hashWord(uint32_t hash,uint32_t value) {
  for(unsigned i=0;i<4;++i){hash=(hash^(value&255))*16777619u;value>>=8;}return hash;
}
Build build() {
  const uint32_t pins[]={PIN_R_PWM,PIN_R_DIR,PIN_L_PWM,PIN_L_DIR,PIN_R_ENC_A,PIN_R_ENC_B,PIN_L_ENC_A,PIN_L_ENC_B,
    I2C1_SDA_PIN,I2C1_SCL_PIN,I2C2_SDA_PIN,I2C2_SCL_PIN,TOF_COUNT,
#ifdef RRV2_BOARD_CAM
    TOF_LPN_PIN,
#if CAMERA_OV
    CAM_XCLK_PIN,CAM_SIOD_PIN,CAM_SIOC_PIN,CAM_Y9_PIN,CAM_Y8_PIN,CAM_Y7_PIN,CAM_Y6_PIN,CAM_Y5_PIN,
    CAM_Y4_PIN,CAM_Y3_PIN,CAM_Y2_PIN,CAM_VSYNC_PIN,CAM_HREF_PIN,CAM_PCLK_PIN,
#endif
#else
    TOF_SEL_A_PIN,TOF_SEL_B_PIN,
#ifndef RRV2_IMU_WT901
    IMU_SCK_PIN,IMU_MISO_PIN,IMU_MOSI_PIN,IMU_CS_PIN,IMU_INT_PIN,IMU_RST_PIN,
#endif
#endif
  };
  uint32_t pinHash=2166136261u;for(auto pin:pins)pinHash=hashWord(pinHash,pin);
  snprintf(pinRevision,sizeof(pinRevision),"pins-v1-%08lx",(unsigned long)pinHash);
  uint32_t layoutHash=2166136261u;
  for(const char *name:{"nvs","otadata","app0","app1","spiffs","coredump"}) {
    const esp_partition_t *p=esp_partition_find_first(ESP_PARTITION_TYPE_ANY,ESP_PARTITION_SUBTYPE_ANY,name);
    layoutHash=hashWord(layoutHash,p?p->address:UINT32_MAX);layoutHash=hashWord(layoutHash,p?p->size:UINT32_MAX);
  }
  snprintf(layoutRevision,sizeof(layoutRevision),"layout-v1-%08lx",(unsigned long)layoutHash);
#ifdef RRV2_BOARD_CAM
  const char *variant=CAMERA_OV?"rrv2_cam":"rrv2_cam_nocam";
  return {variant,"rrv2-control-v1",pinRevision,layoutRevision,"none",CAMERA_OV?"ov3660":"none",
    ESP.getFlashChipSize(),ESP.getPsramSize(),65536,1048576};
#else
#ifdef RRV2_IMU_WT901
  const char *variant="rrv2_wt901",*imu="wt901";
#else
  const char *variant="rrv2",*imu="bno085";
#endif
  return {variant,"rrv2-control-v1",pinRevision,layoutRevision,imu,"none",ESP.getFlashChipSize(),ESP.getPsramSize(),65536,0};
#endif
}
void stopped() { if(engine)engine->stop(); }
} // namespace
void bindFeatureEmitter(FeatureEmitter) {
  if(engine)return;
  auto *validation=new(&validationMemory) DocumentValidation(build());
  engine=new(&engineMemory) Engine(ESP.getEfuseMac(),storage,*validation,publication);
  bindConfigurationStop(stopped);
  bindAuthority({authorityRequest,authorityStop,authorityTick,authorityConfigure,authorityObserve,authorityNow});
  recovered=storage.begin() && engine->recover();
  if(!recovered)inhibitConfigurationMotion();
  // Failed NVS recovery does not erase storage or pretend a revision is active.
  // Configuration requests fail closed; legacy defaults are unchanged when no
  // configuration has ever been durably selected.
}
protocol::Result dispatchFeature(const protocol::FeatureRequest &request, protocol::FeatureReplyBuffer &out) {
  if(request.kind==protocol::RequestKind::motion && request.motion.opcode==protocol::MotionOpcode::sensors) {
    const auto &r=request.motion;
    bool zero=!(r.owner_id || r.authority_epoch || r.config_epoch || r.observed_state_id || r.left || r.right);
    for(auto byte:r.active_hash.bytes)zero=zero && !byte;
    const auto result=!(request.selected_features & 256)?protocol::Result{protocol::Code::unsupported}:
      !protocol::valid(r)||!zero?protocol::Result{protocol::Code::invalid}:
      sensors::remoteDemand(r.meta.identity,r.demand,r.lease_ms);
    protocol::FeatureEvent event={};event.kind=protocol::FeatureKind::command;
    event.command={request.motion.meta,uint8_t(result.ok()?0:result.code==protocol::Code::unsupported?4:3)};
    return out.publish(&event,1)?protocol::Result{protocol::Code::ok}:protocol::Result{protocol::Code::full};
  }
  if(request.kind!=protocol::RequestKind::config)return dispatchMotorAuthority(request,out);
  if(!engine || !recovered)return {protocol::Code::not_ready};
  return engine->request(request.config,out);
}
bool configurationMatches(const protocol::Revision &expected) {
  if (!committedRevision.tryAcquire()) return false;
  const bool matches = committedRevision.present &&
    committedRevision.revision.config_epoch == expected.config_epoch &&
    committedRevision.revision.calibration_revision == expected.calibration_revision &&
    protocol::equal(committedRevision.revision.active_hash, expected.active_hash);
  committedRevision.release();
  return matches;
}
const configuration::Snapshot *activeConfiguration() { return engine?engine->active():nullptr; }
protocol::Result readLocalConfig(configuration::LocalConfig &out) {
  const auto *active=activeConfiguration();
  if(!active||!recovered)return {protocol::Code::not_ready};
  static configuration::LocalConfig cached;
  static bool present=false;
  if(!present||cached.robot_id!=active->robot_id||cached.revision.config_epoch!=active->revision.config_epoch||
     cached.revision.calibration_revision!=active->revision.calibration_revision||!protocol::equal(cached.revision.active_hash,active->revision.active_hash)){
    const auto result=reinterpret_cast<DocumentValidation*>(&validationMemory)->project(*active,cached);
    if(!result.ok()){present=false;return result;}present=true;
  }
  out=cached;return {protocol::Code::ok};
}
bool readRevision(protocol::Revision &out) {
  const auto *snapshot=activeConfiguration();if(!snapshot)return false;out=snapshot->revision;return true;
}
bool readPolicyConfig(protocol::PolicyConfig &out) {
  const auto *snapshot=activeConfiguration();if(!snapshot)return false;
  out={snapshot->robot_id,snapshot->revision,protocol::ConfigReadiness::active,snapshot->values.connect_timeout_ms,
       {true,snapshot->values.radio}};return true;
}
bool captureState(protocol::StateSample &out) {
  if(!engine || !recovered || acquisition==UINT64_MAX)return false;
  const auto *snapshot=activeConfiguration();
  protocol::StateSample sample={};
  if(!captureMotorState(sample))return false;
  sample.stamp={++acquisition,uint64_t(esp_timer_get_time()),snapshot?snapshot->revision:protocol::Revision{}};
  observeAuthorityState(sample.stamp.acquisition_id,sample.stamp.acquired_us);
  out=sample;return true;
}
protocol::Result beginReset(protocol::ResetBarrier &barrier) {
  return withStoppedMotorProof([](bool stopped,void *value){
    if(safetyResetEpoch==UINT64_MAX)return protocol::Result{protocol::Code::full};
    auto result=arbiter.begin_reset(stopped,*static_cast<protocol::ResetBarrier*>(value));
    if(result.ok()) {sensors::capture::retire();++safetyResetEpoch;safetyPermit={};commandActive=false;
      rejectedGeneration=lastSafetyGeneration;rejectedOdom=lastSafetyOdom;}
    return result;
  },&barrier);
}
protocol::Result validateReset(const protocol::ResetBarrier &barrier) {
  auto copy=barrier;
  return withStoppedMotorProof([](bool stopped,void *value){
    return arbiter.validate_reset(*static_cast<protocol::ResetBarrier*>(value),stopped);
  },&copy);
}
protocol::Result finishReset(const protocol::ResetBarrier &barrier,const protocol::Revision &revision) {
  struct Completion {protocol::ResetBarrier barrier;protocol::Revision revision;} context={barrier,revision};
  return withStoppedMotorProof([](bool stopped,void *value){
    auto &completion=*static_cast<Completion*>(value);
    const auto *active=activeConfiguration();
    if(!active || active->revision.config_epoch!=completion.revision.config_epoch ||
       active->revision.calibration_revision!=completion.revision.calibration_revision ||
       !protocol::equal(active->revision.active_hash,completion.revision.active_hash))return protocol::Result{protocol::Code::stale};
    return arbiter.finish_reset(completion.barrier,completion.revision,stopped);
  },&context);
}
namespace local {
void requestVeto(uint64_t token) {
  if(!token)globalVetoPending.store(1,std::memory_order_release);
  else if(!localVetoPending.load(std::memory_order_acquire)) {
    localVetoToken=token;localVetoPending.store(1,std::memory_order_release);
  }
  // Best effort immediate drain; BUSY leaves the mailbox for the next actual
  // timer, motion admission, or proof entry. No lease can bypass that drain.
  tryMotorProof([](bool,void*){return protocol::Result{protocol::Code::ok};},nullptr);
}
protocol::Result publishPermit(const Permit &value) {
  auto copy=value;
  return tryMotorProof([](bool,void *input){
    const auto &value=*static_cast<Permit*>(input);
    if(value.valid_until) {
      if(arbiter.resetting() || value.reset_epoch!=safetyResetEpoch || !value.generation || !value.odom_epoch ||
         (value.generation==rejectedGeneration && value.odom_epoch<=rejectedOdom))return protocol::Result{protocol::Code::stale};
      if(!motorEnvelope(value.left_metres_per_count,value.right_metres_per_count,value.track_m,
                        value.max_speed_mps,value.max_yaw_radps,value.turn_allowed))return protocol::Result{protocol::Code::not_ready};
      lastSafetyGeneration=value.generation;lastSafetyOdom=value.odom_epoch;
    }
    safetyPermit=value;return protocol::Result{protocol::Code::ok};
  },&copy);
}
protocol::Result safetyEpoch(uint64_t &out) {
  return tryMotorProof([](bool,void *p){if(arbiter.resetting())return protocol::Result{protocol::Code::busy};
    *static_cast<uint64_t*>(p)=safetyResetEpoch;return protocol::Result{protocol::Code::ok};},&out);
}
protocol::Result active(uint64_t token) {
  return tryMotorProof([](bool,void *p){return protocol::Result{arbiter.localToken(*static_cast<uint64_t*>(p))?
    protocol::Code::ok:protocol::Code::stale};},&token);
}
protocol::Result readPolicy(configuration::SafetyConfig &out) {
  const auto *active=activeConfiguration();
  if(!active || !recovered)return {protocol::Code::not_ready};
  static configuration::SafetyConfig cached;
  static bool present=false;
  if(!present || cached.revision.config_epoch!=active->revision.config_epoch ||
     cached.revision.calibration_revision!=active->revision.calibration_revision ||
     !protocol::equal(cached.revision.active_hash,active->revision.active_hash)) {
    auto result=reinterpret_cast<DocumentValidation*>(&validationMemory)->projectSafety(*active,cached);
    if(!result.ok()){present=false;return result;}present=true;
  }
  out=cached;return {protocol::Code::ok};
}
protocol::Result authorize(bool stopped,uint64_t now,void *value,MotorDecision &decision) {
  auto &command=*static_cast<Command*>(value);
  if(now>=safetyPermit.valid_until || safetyPermit.reset_epoch!=safetyResetEpoch || now>=command.valid_until || command.valid_until-now<1000)return {protocol::Code::not_ready};
  if(!command.start) {
    const double left=command.left*safetyPermit.left_metres_per_count;
    const double right=command.right*safetyPermit.right_metres_per_count;
    if(left<0 || right<0 || (left+right)*.5>safetyPermit.max_speed_mps ||
       safetyPermit.track_m<=0 || fabs(right-left)/safetyPermit.track_m>safetyPermit.max_yaw_radps ||
       (!safetyPermit.turn_allowed&&fabs(right-left)>1e-9))return {protocol::Code::not_ready};
  }
  command.valid_until=std::min(command.valid_until,safetyPermit.valid_until);
  if(command.valid_until-now<1000)return {protocol::Code::not_ready};
  const auto remaining=(command.valid_until-now)/1000;
  if(command.lease_ms>remaining)command.lease_ms=uint16_t(remaining);
  auto result=command.start ? arbiter.start_local(command.revision,now,command.lease_ms,stopped,command.token):
    arbiter.renew_local(command.token,command.revision,now,command.lease_ms);
  if(result.ok() && !command.start){decision.drive=true;decision.left=command.left;decision.right=command.right;decision.ms=command.lease_ms;}
  if(result.ok()){decision.step_left=float(safetyPermit.acceleration_mps2*.01/safetyPermit.left_metres_per_count);
    decision.step_right=float(safetyPermit.acceleration_mps2*.01/safetyPermit.right_metres_per_count);}
  if(result.ok())commandActive=!command.start && (command.left || command.right);
  return result;
}
}
protocol::Result transportRetired() {
  // Loop-owned Engine cleanup does not renew or clear a genuine local grant.
  if(engine)engine->stop();
  struct Context {bool keep=false;} context;
  auto result=tryMotorProof([](bool,void *value){
    auto &state=*static_cast<Context*>(value);const auto now=authorityNow();
    state.keep=arbiter.local(now);arbiter.retire_remote();return protocol::Result{protocol::Code::ok};
  },&context);
  configuration::SafetyConfig policy;
  if(!result.ok())return result; // Network's conservative fallback remains unconditional STOP.
  if(!context.keep || !local::readPolicy(policy).ok() || !policy.disconnected_local)return tryStopMotors();
  return result;
}
} // namespace control
