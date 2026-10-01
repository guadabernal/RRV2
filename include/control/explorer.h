#pragma once
#include "protocol/types.h"

namespace control { namespace exploration {
// Pure behavior kernel. Desired velocity is NOT motor authority or a safety verdict.
// Caller supplies coherent reduced sensor/pose inputs; scheduling, calibrated zone
// reduction, cliff detection, acquisition identity and safety supervision are external.
struct Config {
  double cruise_mps=.10, stop_mm=70, side_stop_mm=50, clear_mm=200;
  double backup_m=.10, backup_mps=.06, turn_outer_mps=.10, turn_inner_ratio=.1;
  double turn_deg_min=50, turn_deg_max=110, turn_deg_limit=200;
  double steer_gain=.8, steer_max_rads=.4;
  uint64_t stale_us=500000;
  bool safe_backup=true;
};
struct Range { bool present=false; double mm=0; };
struct Cliff {
  bool present=false, learning=false, active=false;
  bool left=false, front=false, right=false, floor_ok=true;
};
struct Input {
  // front, front-left, front-right, left, right; absent matches the host's no-target FAR.
  Range ranges[5];
  uint64_t ages_us[3]={}; uint8_t age_count=0;
  protocol::Pose2 pose={}; uint64_t now_us=0;
  Cliff cliff;
};
enum class Phase : uint8_t { forward, backing, turning, stopped };
enum class Reason : uint8_t { none, stale, invalid, no_floor, stopped };
struct Snapshot {
  Phase phase=Phase::stopped; Reason reason=Reason::stopped;
  uint32_t turns=0, backups=0, cliffs=0;
  int8_t turn_dir=0;
  double turn_target=0, turned=0, forward_m=0, backup_target_m=0;
  bool pivot=false;
};
class Explorer {
 public:
  // Seeded portable xorshift32, not Python's random seed format. Restart explicitly
  // resets all behavior/RNG history; it never issues a grant or starts a motor.
  bool restart(const Config &, double track_m, uint32_t seed, uint64_t now_us);
  protocol::Velocity step(const Input &);
  void stop();
  Snapshot snapshot() const { return state_; }
 private:
  Config cfg_; Snapshot state_;
  double track_=0, last_heading_=0, last_x_=0, last_y_=0, backup_x_=0, backup_y_=0;
  uint64_t since_=0, last_us_=0, no_floor_since_=0;
  bool initialized_=false, have_heading_=false, have_position_=false, no_floor_=false;
  int8_t block_side_=0; uint32_t rng_=1;
  uint32_t random();
  void enter(Phase, uint64_t);
  protocol::Velocity arc() const;
  protocol::Velocity beginTurn(uint64_t);
  protocol::Velocity backup(int8_t, const Input &, bool cliff=false);
};
} }
