#pragma once
#include "protocol/features.h"
namespace control {
enum class ControlMode : uint8_t { idle, manual, waypoint, explore, calibration, fault };
// Caller serializes every operation with the motor mutex. No allocations/awaits.
class Arbiter {
 public:
  void configure(const protocol::Revision &, uint16_t lease_ms=350, uint16_t freshness_ms=350);
  void stop();
  bool tick(uint64_t now);
  void observe(uint64_t id, uint64_t now);
  protocol::Result authority(const protocol::AuthorityRequest &, uint64_t now, bool stopped);
  protocol::Result motion(const protocol::MotionRequest &, uint64_t now, uint16_t &duration);
  protocol::Result begin_reset(bool stopped, protocol::ResetBarrier &);
  protocol::Result validate_reset(const protocol::ResetBarrier &, bool stopped) const;
  protocol::Result finish_reset(const protocol::ResetBarrier &, const protocol::Revision &, bool stopped);
  protocol::Result start_local(const protocol::Revision &,uint64_t now,uint16_t lease_ms,bool stopped,uint64_t &token);
  protocol::Result renew_local(uint64_t token,const protocol::Revision &,uint64_t now,uint16_t lease_ms);
  bool local(uint64_t now) { tick(now);return local_; }
  void retire_remote() { if(!local_)stop(); }
  bool resetting() const { return barrier_.id!=0; }
  bool localToken(uint64_t token) const { return local_ && local_token_==token; }
  const protocol::Grant *grant() const { return active_ ? &grant_ : nullptr; }
  ControlMode mode() const { return local_ ? ControlMode::explore : active_ ? ControlMode::manual : ControlMode::idle; }
 private:
  struct Observation { uint64_t id, at; } observations_[8] = {};
  unsigned cursor_ = 0;
  uint16_t lease_ms_=350, freshness_ms_=350;
  protocol::Revision revision_ = {};
  protocol::Grant grant_ = {};
  protocol::ResetBarrier barrier_ = {};
  uint64_t epoch_ = 0, barrier_id_ = 0;
  bool active_ = false;
  bool local_ = false;
  uint64_t local_token_=0,local_until_=0;
};
} // namespace control
