#include "sensors/retention.h"
#include "control/service.h"
#include "control/lifecycle.h"
#include "control/build_facts.h"
#include "sensors/capture.h"
#include "sensors/demand.h"
#include "control/arbiter.h"
#include "control/config_validation.h"
#include "control/config_storage.h"
#include "control/motors.h"
#include "control/local_safety.h"
#include "navigation/owner.h"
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
  bool publish(const Snapshot *snapshot) override { sensors::capture::retire();sensors::retention::retire();return publishConfiguration(snapshot); }
  void leave() override {
    // publish(candidate) precedes durable selection. Only the final Engine
    // state after commit/recovery/rollback may become a reader-visible proof.
    const auto *active = engine ? engine->active() : nullptr;
    committedRevision.revision = active ? active->revision : protocol::Revision{};
    committedRevision.present = active != nullptr;
    lifecycle::owner().configuration(committedRevision.revision);
    leaveConfiguration();
    committedRevision.release();
  }
} publication;
std::aligned_storage<sizeof(DocumentValidation),alignof(DocumentValidation)>::type validationMemory;
std::aligned_storage<sizeof(Engine),alignof(Engine)>::type engineMemory;
bool recovered = false;
uint64_t acquisition = 0,lastStateUs=0;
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
    veto=veto||arbiter.ownedToken(token);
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
void stopped() { if(engine)engine->stop(); }
} // namespace
void bindFeatureEmitter(FeatureEmitter) {
  if(engine)return;
  auto *validation=new(&validationMemory) DocumentValidation(buildFacts());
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
protocol::Result readNavigationPolicy(navigation::Policy &out){
  const auto *active=activeConfiguration();
  if(!active||!recovered)return {protocol::Code::not_ready};
  return reinterpret_cast<DocumentValidation*>(&validationMemory)->projectNavigation(*active,out);
}
protocol::Result readNavigationControl(navigation::Observation &out){
  return tryMotorProof([](bool stopped,void *value){
    auto &o=*static_cast<navigation::Observation*>(value);const auto *active=activeConfiguration();
    if(!active||arbiter.resetting())return protocol::Result{protocol::Code::not_ready};
    if(!protocol::navigation::same(active->revision,o.revision)||o.reset!=lifecycle::owner().epoch())return protocol::Result{protocol::Code::stale};
    const auto *key=arbiter.navigationKey();o.controller=key?key->controller:0;o.token=key?key->token:0;
    o.authority=arbiter.navigationAuthority();o.stopped=stopped;return protocol::Result{protocol::Code::ok};
  },&out);
}
protocol::Result bindNavigation(const protocol::navigation::Bind &bind,uint64_t controller,navigation::Observation &observation,protocol::navigation::Bound &out){
  struct Context {const protocol::navigation::Bind &bind;uint64_t controller;navigation::Observation &observation;protocol::navigation::Bound &out;} context{bind,controller,observation,out};
  return tryMotorProof([](bool stopped,void *value){
    auto &c=*static_cast<Context*>(value);auto &o=c.observation;
    if(o.reset!=lifecycle::owner().epoch()||!protocol::navigation::same(c.bind.revision,o.revision))return protocol::Result{protocol::Code::stale};
    const auto result=arbiter.begin_navigation(c.bind,c.controller,authorityNow(),stopped,c.out);
    if(result.ok()){o.controller=c.out.key.controller;o.token=c.out.key.token;o.authority=c.out.authority;o.stopped=stopped;
      c.out.reset=o.reset;c.out.odom=o.odom;c.out.sensor=o.sensor;}
    return result;
  },&context);
}
protocol::Result stopNavigation(const protocol::navigation::Key &key,bool release){
  struct Context{protocol::navigation::Key key;bool release;}context{key,release};
  const auto result=commitLocalMotor([](bool,uint64_t,void *value,MotorDecision &decision){
    const auto &c=*static_cast<Context*>(value);
    if(!arbiter.navigationToken(c.key))return protocol::Result{protocol::Code::stale};
    if(c.release)arbiter.stop();else arbiter.pause_navigation();
    commandActive=false;decision.stop=true;return protocol::Result{protocol::Code::ok};
  },&context,1,200);
  if(!result.ok()&&result.code==protocol::Code::busy)local::requestVeto(key.token);
  return result;
}
bool preOriginAvailable() {
  return engine&&recovered&&engine->unconfigured()&&lifecycle::owner().preOrigin();
}
namespace {
using MotorCapture = bool (*)(protocol::StateSample &,bool (*)(protocol::StateSample &));
bool captureStateWith(protocol::StateSample &out,MotorCapture capture) {
  if(!engine || !recovered || acquisition==UINT64_MAX)return false;
  protocol::StateSample sample={};
  const auto retained=sensors::retention::stateAux().ready?sensors::retention::begin(0):sensors::retention::Ticket{};
  if(!capture(sample,[](protocol::StateSample &value){
    const auto *snapshot=activeConfiguration();const int64_t at=esp_timer_get_time();
    if(at<=0||uint64_t(at)<lastStateUs||acquisition==UINT64_MAX)return false;
    const bool preOrigin=preOriginAvailable();
    if(!snapshot&&!lifecycle::owner().epoch()&&lifecycle::owner().bound()&&!preOrigin)return false;
    lastStateUs=uint64_t(at);
    value.stamp={++acquisition,lastStateUs,snapshot?snapshot->revision:protocol::Revision{},lifecycle::owner().epoch()};
    if(!preOrigin)authorityObserve(value.stamp.acquisition_id,value.stamp.acquired_us);return true;
  })){sensors::retention::cancel(0,retained);return false;}
  sensors::retention::stateBody(sample);
  sensors::retention::record(0,retained,sample.stamp.acquisition_id,sample.stamp.acquired_us,{sample.body,20});
  out=sample;return true;
}
}
bool captureState(protocol::StateSample &out) {
  return captureStateWith(out,captureMotorState);
}
bool tryCaptureAnchorState(protocol::StateSample &out) {
  return captureStateWith(out,tryCaptureMotorState);
}
protocol::Result beginReset(protocol::ResetBarrier &barrier) {
  return withStoppedMotorProof([](bool stopped,void *value){
    if(safetyResetEpoch==UINT64_MAX||!lifecycle::owner().canBegin()||esp_timer_get_time()<=0)return protocol::Result{protocol::Code::full};
    auto result=arbiter.begin_reset(stopped,*static_cast<protocol::ResetBarrier*>(value));
    if(result.ok()) {sensors::capture::retire();sensors::retention::retire();lifecycle::owner().began(*static_cast<protocol::ResetBarrier*>(value),uint64_t(esp_timer_get_time()));++safetyResetEpoch;safetyPermit={};commandActive=false;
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
static protocol::Result finishResetProof(const protocol::ResetBarrier &barrier,const protocol::Revision &revision,bool prepared) {
  struct Completion {protocol::ResetBarrier barrier;protocol::Revision revision;bool prepared;} context={barrier,revision,prepared};
  return withStoppedMotorProof([](bool stopped,void *value){
    auto &completion=*static_cast<Completion*>(value);
    const auto *active=activeConfiguration();
    if(!active || active->revision.config_epoch!=completion.revision.config_epoch ||
       active->revision.calibration_revision!=completion.revision.calibration_revision ||
       !protocol::equal(active->revision.active_hash,completion.revision.active_hash))return protocol::Result{protocol::Code::stale};
    const auto result=arbiter.finish_reset(completion.barrier,completion.revision,stopped);
    if(result.ok()&&!completion.prepared)lifecycle::owner().failed();
    return result;
  },&context);
}
protocol::Result finishReset(const protocol::ResetBarrier &barrier,const protocol::Revision &revision){return finishResetProof(barrier,revision,false);}
protocol::Result finishPreparedReset(const protocol::ResetBarrier &barrier,const protocol::Revision &revision){return finishResetProof(barrier,revision,true);}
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
  if(command.deadline){
    if(now>=command.deadline||command.deadline-now<1000)return {protocol::Code::stale};
    command.valid_until=std::min(command.valid_until,command.deadline);
    command.lease_ms=uint16_t(std::min<uint64_t>(command.lease_ms,(command.valid_until-now)/1000));
  }
  protocol::Result result{protocol::Code::invalid};
  if(command.start&&protocol::navigation::valid(command.navigation)){
    result=arbiter.navigation_local(command.navigation,command.revision,now,command.deadline,command.lease_ms,stopped);
    if(result.ok())command.token=command.navigation.token;
  }else result=command.start ? arbiter.start_local(command.revision,now,command.lease_ms,stopped,command.token):
    arbiter.renew_local(command.token,command.revision,now,command.lease_ms);
  if(result.ok() && !command.start){decision.drive=true;decision.left=command.left;decision.right=command.right;decision.ms=command.lease_ms;}
  if(result.ok()){decision.step_left=float(safetyPermit.acceleration_mps2*.01/safetyPermit.left_metres_per_count);
    decision.step_right=float(safetyPermit.acceleration_mps2*.01/safetyPermit.right_metres_per_count);}
  if(result.ok())commandActive=!command.start && (command.left || command.right);
  return result;
}
protocol::Result authorizePath(bool,uint64_t now,void *value,MotorDecision &decision){
  auto &c=*static_cast<PathCommand*>(value);const auto &d=*c.decision;const auto &o=*c.observation;const auto &p=safetyPermit;
  if(!arbiter.navigationToken(d.key)||p.reset_epoch!=safetyResetEpoch||p.generation!=o.sensor||p.odom_epoch!=o.odom||
     o.reset!=lifecycle::owner().epoch()||!protocol::navigation::same(p.revision,o.revision)||now>=p.valid_until||now>=c.valid_until)return {protocol::Code::stale};
  const double left=c.left*p.left_metres_per_count,right=c.right*p.right_metres_per_count;
  if(left<0||right<0||p.track_m<=0||(left+right)*.5>p.max_speed_mps||fabs(right-left)/p.track_m>p.max_yaw_radps||
     (!p.turn_allowed&&fabs(right-left)>1e-9))return {protocol::Code::not_ready};
  const auto until=std::min(p.valid_until,c.valid_until);
  if(until-now<1000)return {protocol::Code::not_ready};
  c.lease_ms=uint16_t(std::min<uint64_t>(c.lease_ms,(until-now)/1000));
  const auto result=arbiter.navigation_motion(d.key,o.revision,now,d.deadline,c.lease_ms);
  if(!result.ok())return result;
  decision.drive=true;decision.left=c.left;decision.right=c.right;decision.ms=c.lease_ms;
  decision.step_left=float(p.acceleration_mps2*.01/p.left_metres_per_count);
  decision.step_right=float(p.acceleration_mps2*.01/p.right_metres_per_count);
  commandActive=c.left||c.right;return result;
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
