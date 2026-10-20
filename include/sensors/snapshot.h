#pragma once
#include "protocol/types.h"
#include "sensors/capture.h"
#include "control/configuration.h"
namespace sensors {
constexpr size_t kSnapshotSlots = 4;
constexpr size_t kSampleCapacity = 4096;
constexpr size_t kSnapshotCapacity = kSnapshotSlots * kSampleCapacity;
enum class SampleKind : uint8_t { tof, imu };
enum class SensorState : uint8_t { absent, starting, ready, stale, recovering, failed };
struct SensorSample {
  SampleKind kind = SampleKind::tof;
  uint8_t sensor_id = 0;
  uint64_t acquisition_id = 0, acquired_us = 0;
  protocol::Optional<protocol::Stamp> stamp = {};
  capture::Ticket ticket;
  protocol::Bytes payload = {};
  // Saturating overwritten-publication/contended-publication count; readers
  // are independent, so this is not a per-reader transport loss count.
  uint32_t coalesced = 0;
};
struct SensorHealth {
  SampleKind kind = SampleKind::tof;
  uint8_t sensor_id = 0;
  SensorState state = SensorState::absent;
  protocol::Optional<uint64_t> last_good_us = {};
  uint32_t failures = 0;
};
struct SensorSnapshot {
  uint8_t *storage = nullptr;
  size_t capacity = 0;
  SensorSample samples[kSnapshotSlots];
  SensorHealth health[kSnapshotSlots];
  size_t sample_count = 0, health_count = 0;
  uint64_t configuration_generation = 0;
  protocol::Optional<protocol::Revision> revision = {};
};
// Detached immutable observation, including its bytes. No retained driver view.
// Nonblocking: false on contention/invalid/insufficient capacity; ALL output
// fields and backing bytes unchanged. Backing must not overlap this structure.
// Local IDs/generation are boot-owner scoped, never fleet/calibration proof.
bool snapshot(SensorSnapshot &out);
// Same nonblocking atomic health/revision/generation view, with no payload copy.
// Success clears sample_count; backing bytes and storage/capacity are untouched.
bool snapshotHealth(SensorSnapshot &out);
// Loop-only copied projection. configure reserves one request/result, returning
// BUSY while worker apply/readback is pending. Identical polls are idempotent.
// Ok means applied calibration published under the STILL-HELD caller barrier;
// Applied proof covers LocalConfig geometry and ToF resolution/rate only; it
// does not claim unrelated JSON policies or IMU stream settings were applied.
// The caller prepares its grid, calls control::finishReset exactly once, then makes
// its no-fail grid swap. This API never consumes the barrier on success.
// Pending failure/5s abandonment is reconciled by the ordinary loop pump using
// captured-barrier finishReset cleanup. No hard preemption of a live driver call.
// Success leaves finalization/abandonment cleanup to the caller. Legacy USB or
// recovery retires calibrated evidence. No motion/grid/physical proof implied.
struct ConfigSnapshot { control::configuration::LocalConfig local; };
protocol::Result configure(const ConfigSnapshot &, const protocol::ResetBarrier &);
protocol::Submit requestRecovery(uint8_t sensor_id);
} // namespace sensors
