#pragma once
#include "protocol/config_transaction.h"

namespace control { namespace configuration {
// Firmware admission is deliberately smaller than the wire's 64 KiB limit.
constexpr size_t kDocumentBytes = 4608, kHistoryEntries = 32;
constexpr size_t kInternalBudget = 49152, kValidationBudget = 16384;
struct Values {
  uint32_t calibration_revision, connect_timeout_ms;
  uint16_t remote_lease_ms, state_freshness_ms;
  int8_t motor_sign[2], encoder_sign[2];
  float kff, kp, ki;
  uint8_t min_pwm;
  protocol::RadioConfig radio;
};
struct Snapshot {
  uint64_t robot_id;
  protocol::Revision revision;
  Values values;
  uint16_t size;
  uint8_t canonical[kDocumentBytes];
};
// Detached, loop-projected calibrated inputs. Binary64 geometry is preserved;
// slots are physical A/B/C, never the document's array order.
struct WheelGeometry { double diameter_m=0, counts_per_rev=0; int8_t encoder_sign=0; };
struct TofGeometry {
  uint8_t sensor_id=0, rows=0, columns=0, exclude_bottom_rows=0;
  uint32_t revision=0;
  bool horizontal_is_row=false;
  int8_t horizontal_sign=0, vertical_sign=0;
  double translation_m[3]={}, rotation_xyzw[4]={};
  double horizontal_fov_rad=0, vertical_fov_rad=0, min_range_m=0, max_range_m=0;
  double range_scale=0, range_offset_m=0;
};
struct LocalConfig {
  uint64_t robot_id=0;
  protocol::Revision revision={};
  WheelGeometry wheels[2];
  double track_width_m=0, tof_hz=0;
  bool swap_sides=false;
  uint8_t tof_count=0;
  TofGeometry tof[3];
  uint32_t local_grid_bytes=0, observation_buffer_bytes=0;
  uint16_t obstacle_freshness_ms=0;
};
static_assert(sizeof(LocalConfig)<=768, "local configuration projection budget");
// Field comparison, not padding comparison; rejects NaN through equality.
inline bool equal(const LocalConfig &a,const LocalConfig &b){
  if(a.robot_id!=b.robot_id||a.revision.config_epoch!=b.revision.config_epoch||
     a.revision.calibration_revision!=b.revision.calibration_revision||!protocol::equal(a.revision.active_hash,b.revision.active_hash)||
     a.track_width_m!=b.track_width_m||a.tof_hz!=b.tof_hz||a.swap_sides!=b.swap_sides||a.tof_count!=b.tof_count||
     a.tof_count>3||a.observation_buffer_bytes!=b.observation_buffer_bytes||a.local_grid_bytes!=b.local_grid_bytes||a.obstacle_freshness_ms!=b.obstacle_freshness_ms)return false;
  for(unsigned i=0;i<2;++i)if(a.wheels[i].diameter_m!=b.wheels[i].diameter_m||a.wheels[i].counts_per_rev!=b.wheels[i].counts_per_rev||a.wheels[i].encoder_sign!=b.wheels[i].encoder_sign)return false;
  for(unsigned i=0;i<a.tof_count;++i){const auto &x=a.tof[i],&y=b.tof[i];
    if(x.sensor_id!=y.sensor_id||x.revision!=y.revision||x.rows!=y.rows||x.columns!=y.columns||x.exclude_bottom_rows!=y.exclude_bottom_rows||
       x.horizontal_is_row!=y.horizontal_is_row||x.horizontal_sign!=y.horizontal_sign||x.vertical_sign!=y.vertical_sign||
       x.horizontal_fov_rad!=y.horizontal_fov_rad||x.vertical_fov_rad!=y.vertical_fov_rad||x.min_range_m!=y.min_range_m||x.max_range_m!=y.max_range_m||
       x.range_scale!=y.range_scale||x.range_offset_m!=y.range_offset_m)return false;
    for(unsigned k=0;k<3;++k)if(x.translation_m[k]!=y.translation_m[k])return false;
    for(unsigned k=0;k<4;++k)if(x.rotation_xyzw[k]!=y.rotation_xyzw[k])return false;
  }
  return true;
}
struct Commit {
  bool present;
  uint8_t slot;
  protocol::Revision revision;
};
struct Selection { Commit current, previous; };
// Storage implementations must never select an unverified candidate. Selecting
// is a single atomic durable record; false may be ambiguous, so reload is mandatory.
struct Storage {
  virtual ~Storage() {}
  virtual bool admit(size_t document_bytes) = 0;
  virtual bool selection(Selection &) = 0;
  virtual bool read(uint8_t slot, uint8_t *, size_t &size) = 0;
  virtual bool write(uint8_t slot, const uint8_t *, size_t) = 0;
  virtual bool verify(uint8_t slot, const uint8_t *, size_t) = 0;
  virtual bool select(const Selection &) = 0;
};
struct Validation {
  virtual ~Validation() {}
  virtual bool digest(const uint8_t *, size_t, protocol::Hash &) = 0;
  virtual uint8_t validate(uint64_t robot, const uint8_t *, size_t, Values &) = 0;
};
struct Publication {
  virtual ~Publication() {}
  // Obtain the exclusive motor barrier only when already stopped. This must
  // invalidate leases and reject new drives until release, including on failure.
  virtual bool enter() = 0;
  virtual bool publish(const Snapshot *) = 0;
  virtual void leave() = 0;
};
class Engine {
 public:
  Engine(uint64_t robot, Storage &, Validation &, Publication &);
  bool recover(); // startup only, motors disarmed; never emits completion
  protocol::Result request(const protocol::ConfigRequest &, protocol::FeatureReplyBuffer &);
  void stop(); // STOP/reset/disconnect fence: abort staging, preserve active config
  const Snapshot *active() const { return blocked_ || active_ < 0 ? nullptr : &images_[active_]; }
  bool unconfigured() const { return !blocked_ && active_ < 0; }
  size_t admitted() const { return history_size_; }
 private:
  struct History {
    uint64_t transaction;
    uint32_t total, schema, session;
    protocol::Hash hash;
    protocol::Revision reported;
    uint8_t outcome;
    bool terminal;
  };
  uint64_t robot_, boot_ = 0;
  Storage &storage_;
  Validation &validation_;
  Publication &publication_;
  Snapshot images_[2] = {};
  History history_[kHistoryEntries] = {};
  size_t history_size_ = 0, received_ = 0, last_offset_ = 0, last_size_ = 0;
  int active_ = -1, staged_ = -1;
  Selection selected_ = {};
  bool blocked_ = false, executing_ = false;
  uint64_t fence_ = 0;
  protocol::Revision revision() const;
  bool load(const Commit &, Snapshot &);
  void finish(History &, uint8_t);
  protocol::Result reply(const protocol::ConfigRequest &, protocol::FeatureReplyBuffer &,
                         uint8_t, const protocol::Hash &);
  uint8_t commit(History &);
};
static_assert(sizeof(Engine) < 16384, "configuration engine exceeds static budget");
} }
