#include "control/arbiter.h"
namespace control {
using namespace protocol;
namespace {
bool same(const Revision &a, const Revision &b) {
  return a.config_epoch==b.config_epoch && a.calibration_revision==b.calibration_revision && equal(a.active_hash,b.active_hash);
}
bool same(const Identity &a, const Identity &b) {
  return a.robot_id==b.robot_id && a.boot_id==b.boot_id && a.session_id==b.session_id;
}
}
void Arbiter::stop() {
  active_=local_=navigation_=false;local_until_=navigation_until_=local_deadline_=0;barrier_={};cursor_=0;for(auto &observation:observations_)observation={};
}
void Arbiter::configure(const Revision &revision,uint16_t lease_ms,uint16_t freshness_ms) {
  stop();revision_=revision;lease_ms_=lease_ms<350?lease_ms:350;freshness_ms_=freshness_ms<350?freshness_ms:350;
}
bool Arbiter::tick(uint64_t now) {
  if((active_ && now>=grant_.expires_us)||(local_ && now>=local_until_)||
    (navigation_&&navigation_until_&&now>=navigation_until_)){stop();return true;}return false;
}
void Arbiter::observe(uint64_t id,uint64_t now) { observations_[cursor_++%8]={id,now}; }
Result Arbiter::authority(const AuthorityRequest &r,uint64_t now,bool stopped) {
  tick(now);
  if(!valid(r))return {Code::invalid};
  if(!revision_.config_epoch || !revision_.calibration_revision || zero(revision_.active_hash))return {Code::not_ready};
  if(r.config_epoch!=revision_.config_epoch || !equal(r.active_hash,revision_.active_hash))return {Code::stale};
  if(r.action!=AuthorityAction::release && (!r.lease_ms || r.lease_ms>lease_ms_ || now>UINT64_MAX-uint64_t(r.lease_ms)*1000))return {Code::invalid};
  if(r.action==AuthorityAction::acquire) {
    if(active_ || local_ || navigation_ || !stopped || barrier_.id)return {Code::busy};
    if(epoch_==UINT64_MAX)return {Code::full};
    stop(); // observations from before this authority/session cannot authorize motion
    grant_={r.meta.identity,r.owner_id,++epoch_,now+uint64_t(r.lease_ms)*1000,revision_};active_=true;
  } else {
    if(!active_ || !same(r.meta.identity,grant_.identity) || r.owner_id!=grant_.owner_id || r.authority_epoch!=grant_.epoch)return {Code::stale};
    if(r.action==AuthorityAction::release)stop();
    else grant_.expires_us=now+uint64_t(r.lease_ms)*1000;
  }
  return {Code::ok};
}
Result Arbiter::motion(const MotionRequest &r,uint64_t now,uint16_t &duration) {
  tick(now);
  if(!valid(r))return {Code::invalid};
  if(r.opcode==MotionOpcode::stop){stop();duration=0;return {Code::ok};}
  // New configured motion never falls back to uncalibrated raw PWM.
  if(r.opcode!=MotionOpcode::drive_speed)return {Code::unsupported};
  if(!active_ || !same(r.meta.identity,grant_.identity) || r.owner_id!=grant_.owner_id || r.authority_epoch!=grant_.epoch ||
     r.config_epoch!=revision_.config_epoch || !equal(r.active_hash,revision_.active_hash))return {Code::stale};
  if(!r.lease_ms || r.lease_ms>lease_ms_)return {Code::invalid};
  bool fresh=false;for(auto o:observations_)if(o.id && o.id==r.observed_state_id && now>=o.at && now-o.at<=uint64_t(freshness_ms_)*1000)fresh=true;
  if(!fresh)return {Code::not_ready};
  const uint64_t remaining=(grant_.expires_us-now)/1000;
  if(!remaining)return {Code::stale};
  duration=uint16_t(remaining<r.lease_ms?remaining:r.lease_ms);return {Code::ok};
}
Result Arbiter::begin_reset(bool stopped,ResetBarrier &out) {
  if(!stopped || local_)return {Code::not_ready};
  if(barrier_.id)return {Code::busy};
  if(barrier_id_==UINT64_MAX)return {Code::full};
  stop();barrier_={++barrier_id_,revision_};out=barrier_;return {Code::ok};
}
Result Arbiter::validate_reset(const ResetBarrier &barrier,bool stopped) const {
  if(!stopped)return {Code::not_ready};
  if(!valid(barrier) || !barrier_.id || barrier.id!=barrier_.id || !same(barrier.old_revision,revision_) ||
     !same(barrier.old_revision,barrier_.old_revision))return {Code::stale};
  return {Code::ok};
}
Result Arbiter::finish_reset(const ResetBarrier &barrier,const Revision &revision,bool stopped) {
  auto result=validate_reset(barrier,stopped);if(!result.ok())return result;
  configure(revision,lease_ms_,freshness_ms_);return {Code::ok};
}
Result Arbiter::start_local(const Revision &revision,uint64_t now,uint16_t lease,bool stopped,uint64_t &token) {
  tick(now);
  if(!revision_.config_epoch || !same(revision,revision_))return {Code::not_ready};
  if(active_ || local_ || navigation_ || barrier_.id || !stopped)return {Code::busy};
  if(!lease || lease>lease_ms_ || now>UINT64_MAX-uint64_t(lease)*1000)return {Code::invalid};
  if(epoch_==UINT64_MAX)return {Code::full};
  stop();local_=true;local_token_=++epoch_;local_until_=now+uint64_t(lease)*1000;token=local_token_;
  return {Code::ok};
}
Result Arbiter::renew_local(uint64_t token,const Revision &revision,uint64_t now,uint16_t lease) {
  tick(now);
  if(!local_ || !token || token!=local_token_ || !same(revision,revision_))return {Code::stale};
  if(!lease || lease>lease_ms_ || now>UINT64_MAX-uint64_t(lease)*1000)return {Code::invalid};
  if(local_deadline_){
    if(now>=local_deadline_||local_deadline_-now<1000)return {Code::stale};
    if(lease>(local_deadline_-now)/1000)lease=uint16_t((local_deadline_-now)/1000);
  }
  local_until_=now+uint64_t(lease)*1000;return {Code::ok};
}
Result Arbiter::begin_navigation(const navigation::Bind &bind,uint64_t controller,uint64_t now,bool stopped,navigation::Bound &out){
  tick(now);
  if(!navigation::valid(bind)||!controller||!same(bind.revision,revision_))return {Code::stale};
  if(active_||local_||navigation_||barrier_.id||!stopped)return {Code::busy};
  if(epoch_>=UINT64_MAX-1)return {Code::full};
  stop();navigation_=true;navigation_key_={bind.operation,controller,++epoch_};
  navigation_authority_=++epoch_;navigation_mode_=bind.mode;
  out.key=navigation_key_;out.authority=navigation_authority_;return {Code::ok};
}
Result Arbiter::navigation_motion(const navigation::Key &key,const Revision &revision,uint64_t now,uint64_t deadline,uint16_t &lease){
  tick(now);
  if(!navigationToken(key)||navigation_mode_!=navigation::Mode::path||local_||!same(revision,revision_))return {Code::stale};
  if(deadline<=now||deadline-now>navigation::maxSegmentUs||deadline-now<1000)return {Code::stale};
  if(navigation_until_&&deadline!=navigation_until_)return {Code::conflict};
  navigation_until_=deadline;
  const auto remaining=(deadline-now)/1000;
  if(lease>lease_ms_)lease=lease_ms_;
  if(lease>remaining)lease=uint16_t(remaining);
  return lease?Result{Code::ok}:Result{Code::not_ready};
}
Result Arbiter::navigation_local(const navigation::Key &key,const Revision &revision,uint64_t now,uint64_t deadline,uint16_t lease,bool stopped){
  tick(now);
  if(!navigationToken(key)||navigation_mode_==navigation::Mode::path||local_||!same(revision,revision_))return {Code::stale};
  if(!stopped||deadline<=now||deadline-now>navigation::maxLocalUs||deadline-now<1000)return {Code::not_ready};
  if(!lease||lease>lease_ms_)return {Code::invalid};
  if(lease>(deadline-now)/1000)lease=uint16_t((deadline-now)/1000);
  local_=true;local_token_=key.token;local_deadline_=deadline;local_until_=now+uint64_t(lease)*1000;return {Code::ok};
}
} // namespace control
