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
};
struct Snapshot {
  uint64_t robot_id;
  protocol::Revision revision;
  Values values;
  uint16_t size;
  uint8_t canonical[kDocumentBytes];
};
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
