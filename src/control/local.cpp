#include "control/local_safety.h"
#include "control/service.h"
#include "estimation/service.h"
#include "sensors/demand.h"
#include <algorithm>
#include <cmath>
namespace control {
namespace {
// Maximum complete A/B/C ToF bodies and existing45-byte IMU. A larger future
// payload fails snapshot capacity without changing the prior detached value.
constexpr size_t sampleBytes=3*3190+45;
constexpr uint64_t demandId=0x6c6f63616c736166ULL;
struct State {
  uint8_t bytes[sampleBytes];int8_t cells[24*24];
  sensors::SensorSnapshot sensors;
  estimation::GridSnapshot grid;
  estimation::DecodedTof decoded;
  configuration::LocalConfig geometry;
  configuration::SafetyConfig policy;
  exploration::Explorer explorer;
  local::Evidence evidence;
  local::GeometryCache geometryCache;
  uint64_t token=0,last_us=0,generation=0,epoch=0,reset_epoch=0;
  protocol::Velocity previous{};
  local::Reason reason=local::Reason::stopped;
  bool active=false;
} state;
static_assert(sizeof(State)<=18432,"bounded local safety workspace");
bool now(uint64_t &out) {const int64_t value=esp_timer_get_time();if(value<=0)return false;out=uint64_t(value);return true;}
void stop(local::Reason reason) {
  const auto token=state.token;
  state.active=false;state.token=0;state.reason=reason;state.explorer.stop();
  state.previous={};sensors::releaseDemand(demandId);
  if(token)local::requestVeto(token);
}
bool collect(uint64_t at) {
  state.sensors.storage=state.bytes;state.sensors.capacity=sizeof(state.bytes);
  state.grid.cells=state.cells;state.grid.capacity=sizeof(state.cells);
  return local::safetyEpoch(state.reset_epoch).ok() && configurationMatches(state.policy.revision) && sensors::snapshot(state.sensors) &&
    estimation::snapshot(state.grid) && local::inspect(state.policy,state.geometry,state.sensors,state.grid,at,state.decoded,state.evidence,&state.geometryCache);
}
protocol::Result demand(uint64_t at) {
  if(at>UINT64_MAX-500000)return {protocol::Code::invalid};
  return sensors::setDemand({demandId,sensors::DemandKind::safety,at+500000,0});
}
uint32_t stallMs() {return uint32_t(state.policy.stall_s*1000);}
bool publish() {
  local::Reason reason;
  // Remote requests use one conservative precomputed forward envelope, bounded
  // at configured maximum speed/yaw; no grid decoding under the motor lock.
  if(!local::corridor(state.policy,state.grid,{state.policy.max_speed_mps,0},
                     double(state.policy.watchdog_ms)/1000,reason))return false;
  local::Permit permit;permit.revision=state.policy.revision;
  permit.generation=state.grid.generation;permit.odom_epoch=state.grid.odom_epoch;permit.reset_epoch=state.reset_epoch;
  permit.turn_allowed=local::corridor(state.policy,state.grid,{state.policy.max_speed_mps,state.policy.max_yaw_radps},
    double(state.policy.watchdog_ms)/1000,reason,true);
  const uint64_t anchor=state.grid.estimate.observation.acquired_us;
  const uint64_t horizon=uint64_t(state.policy.watchdog_ms)*1000;
  if(anchor>UINT64_MAX-horizon)return false;
  permit.valid_until=std::min(state.evidence.valid_until,anchor+horizon);
  if(permit.valid_until<=state.evidence.input.now_us)return false;
  permit.left_metres_per_count=3.14159265358979323846*state.geometry.wheels[0].diameter_m/state.geometry.wheels[0].counts_per_rev;
  permit.right_metres_per_count=3.14159265358979323846*state.geometry.wheels[1].diameter_m/state.geometry.wheels[1].counts_per_rev;
  permit.track_m=state.geometry.track_width_m;permit.max_speed_mps=state.policy.max_speed_mps;
  permit.max_yaw_radps=state.policy.max_yaw_radps;permit.acceleration_mps2=state.policy.acceleration_mps2;
  permit.max_pwm=state.policy.max_pwm;permit.stall_ms=stallMs();
  return local::publishPermit(permit).ok();
}
}
protocol::Result startLocal() {
  uint64_t at=0;
  if(!now(at))return {protocol::Code::not_ready};
  // An operator retry is explicit, but never implicitly stops a moving owner.
  if(state.active) {
    const auto active=local::active(state.token);
    if(active.code!=protocol::Code::stale)return {protocol::Code::busy};
    state.active=false;state.token=0;state.explorer.stop();sensors::releaseDemand(demandId);
  }
  if(!readLocalConfig(state.geometry).ok() || !local::readPolicy(state.policy).ok() ||
     state.policy.max_speed_mps<.02 || state.policy.cruise_mps<.02 || !state.policy.max_pwm ||
     state.policy.watchdog_ms<10 || state.policy.watchdog_ms>350 || !collect(at) || !publish())return {protocol::Code::not_ready};
  exploration::Config cfg;cfg.cruise_mps=std::min(state.policy.cruise_mps,state.policy.max_speed_mps);
  cfg.backup_m=0;cfg.safe_backup=true;cfg.turn_outer_mps=cfg.cruise_mps;
  cfg.stale_us=std::max<uint64_t>(100000,uint64_t(state.policy.tof_ms)*1000);
  cfg.stop_mm=std::max(70.,(state.policy.radius_m+state.policy.margin_m)*1000);
  cfg.clear_mm=std::max(200.,cfg.stop_mm+100);
  if(!state.explorer.restart(cfg,state.geometry.track_width_m,1,at))return {protocol::Code::unsupported};
  local::Command command;command.start=true;command.revision=state.policy.revision;
  command.lease_ms=state.policy.watchdog_ms;command.valid_until=state.evidence.valid_until;
  if(!demand(at).ok()){state.explorer.stop();return {protocol::Code::not_ready};}
  const auto result=commitLocalMotor(local::authorize,&command,state.policy.max_pwm,stallMs());
  if(!result.ok()){sensors::releaseDemand(demandId);state.explorer.stop();return result;}
  state.token=command.token;state.active=true;state.last_us=at;state.previous={};
  state.generation=state.grid.generation;state.epoch=state.grid.odom_epoch;state.reason=local::Reason::ready;
  return {protocol::Code::ok};
}
void serviceLocal() {
  uint64_t at=0;
  if(!now(at)){if(state.active)stop(local::Reason::lease);else if(readLocalConfig(state.geometry).ok())local::requestVeto(0);return;}
  if(!state.active) {
    if(!readLocalConfig(state.geometry).ok() || !local::readPolicy(state.policy).ok()) {local::publishPermit({});return;}
    if(!collect(at) || !publish())local::requestVeto(0);
    return;
  }
  // Explicit STOP can be followed by a new remote owner before this loop turn.
  // Cleanup is bound to the captured local token and cannot stop that successor.
  if(local::active(state.token).code==protocol::Code::stale) {
    state.active=false;state.token=0;state.explorer.stop();state.previous={};sensors::releaseDemand(demandId);return;
  }
  if(at<state.last_us || at-state.last_us>=uint64_t(state.policy.watchdog_ms)*1000){local::publishPermit({});stop(local::Reason::lease);return;}
  if(!collect(at) || state.grid.generation!=state.generation || state.grid.odom_epoch!=state.epoch || !publish()) {
    local::publishPermit({});stop(state.evidence.reason);return;
  }
  auto velocity=state.explorer.step(state.evidence.input);
  velocity.v_mps=std::min(state.policy.max_speed_mps,std::max(0.,velocity.v_mps));
  velocity.w_radps=std::min(state.policy.max_yaw_radps,std::max(-state.policy.max_yaw_radps,velocity.w_radps));
  const double dt=double(at-state.last_us)/1000000.;
  const double increase=state.policy.acceleration_mps2*dt;
  velocity.v_mps=std::min(velocity.v_mps,state.previous.v_mps+increase);
  local::Reason reason;
  if(!local::corridor(state.policy,state.grid,velocity,double(state.policy.watchdog_ms)/1000,reason)){stop(reason);return;}
  const double left=velocity.v_mps-velocity.w_radps*state.geometry.track_width_m*.5;
  const double right=velocity.v_mps+velocity.w_radps*state.geometry.track_width_m*.5;
  // No rear evidence means no reverse wheel targets, including a blind pivot.
  if(left<0 || right<0){stop(local::Reason::unknown);return;}
  const auto &l=state.geometry.wheels[0],&r=state.geometry.wheels[1];
  const double lc=left*l.counts_per_rev/(3.14159265358979323846*l.diameter_m);
  const double rc=right*r.counts_per_rev/(3.14159265358979323846*r.diameter_m);
  if(!isfinite(lc) || !isfinite(rc) || lc>20000 || rc>20000){stop(local::Reason::configuration);return;}
  local::Command command;command.revision=state.policy.revision;command.token=state.token;
  command.valid_until=state.evidence.valid_until;command.lease_ms=state.policy.watchdog_ms;
  command.left=int16_t(lround(lc));command.right=int16_t(lround(rc));
  if(!configurationMatches(state.policy.revision) || !demand(at).ok() ||
     !commitLocalMotor(local::authorize,&command,state.policy.max_pwm,stallMs()).ok()){stop(local::Reason::lease);return;}
  state.last_us=at;state.previous=velocity;
}
} // namespace control
