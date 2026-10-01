#pragma once
#include "protocol/types.h"

namespace estimation {
// Pure owner-loop mathematics. No driver, configuration activation, reset proof,
// synchronization or motion permission is provided by these types.
struct GridConfig {
  double resolution_m;
  uint16_t width, height;
  uint32_t max_bytes, max_age_ms;
};
struct LocalObservation {
  protocol::BootIdentity boot;
  protocol::Revision revision;
  uint64_t generation, acquisition_id, acquired_us;
};
enum class LocalStatus : uint8_t { unconfigured, uncertain, gap, ready };
struct LocalEstimate {
  LocalObservation observation{};
  uint64_t odom_epoch = 0;
  protocol::Pose2 pose{};
  protocol::Optional<uint64_t> age_us{};
  LocalStatus status = LocalStatus::unconfigured;
};
struct GridSnapshot {
  int8_t *cells = nullptr;
  size_t capacity = 0;
  protocol::BootIdentity boot{};
  protocol::Revision revision{};
  uint64_t grid_revision = 0, odom_epoch = 0, generation = 0;
  uint64_t acquired_us = 0, oldest_us = 0;
  protocol::Pose2 origin{};
  double resolution_m = 0;
  uint16_t width = 0, height = 0;
  LocalStatus status = LocalStatus::unconfigured;
  protocol::Optional<uint64_t> age_us{};
  // Last accepted original observation per physical A/B/C stream, including
  // empty frames. A missing entry is unknown, not acquisition zero or fresh.
  protocol::Optional<LocalObservation> observations[3]{};
  LocalEstimate estimate{}; // Service supplies actual latest encoder provenance.
};
struct TofTarget {
  uint32_t signal;
  uint16_t sigma;
  int16_t distance_mm;
  uint8_t status, reflectance;
};
struct TofZone { uint32_t ambient, spads; uint8_t targets_detected; TofTarget targets[4]; };
struct DecodedTof {
  LocalObservation observation{};
  uint32_t wire_sequence = 0, serialized_ms = 0;
  uint8_t sensor_id = 0, resolution = 0, targets_per_zone = 0;
  int8_t silicon_temp = 0;
  uint8_t led_state = 0, led_duty = 0, led_transition = 0, sharpener = 0;
  uint8_t target_order = 0, ranging_mode = 0, integration_ms = 0, ranging_freq = 0;
  uint8_t tag_size = 0, tag[32]{};
  TofZone zones[64]{};
};
static_assert(sizeof(DecodedTof)<=4096,"bounded decoded ranging storage");
// SensorSnapshot carries the 22-byte legacy body WITHOUT a fleet slot prefix.
// The caller supplies its captured slot/local metadata, never derives those
// from wrapping wire sequence or serialization millis. Structure matches the
// host decoder; opaque driver diagnostic/status/tag bytes are preserved as-is.
// Validating length covers ALL targets, including those unused by projection.
// False leaves the detached output untouched; no input view is retained.
bool decodeTof(uint8_t sensor_id, protocol::Bytes body, const LocalObservation &, DecodedTof &out);
struct Ray {
  double origin_x, origin_y, hit_x, hit_y;
  uint8_t occupied_increment; // 10 (status 5), 5 (status 9).
};
struct TofGeometry {
  double translation[3], rotation[9]; // Row-major base-from-sensor rotation.
  double horizontal_fov, vertical_fov, min_range, max_range, scale, offset;
  uint8_t rows, excluded_bottom_rows;
  bool horizontal_is_row;
  int8_t horizontal_sign, vertical_sign;
};
// At most 64 first targets; caller decodes the entire wire body before this call.
// False leaves output and count unchanged. Invalid individual returns contribute
// no ray. This only projects supplied calibration; it does not authenticate it.
bool project(const TofGeometry &, const int16_t *millimetres,
             const uint8_t *status, size_t zones, Ray *out, size_t capacity,
             size_t &count);
bool project(const TofGeometry &, uint8_t expected_sensor, const DecodedTof &,
             Ray *out, size_t capacity, size_t &count);

struct WheelGeometry {
  double metres_per_left_tick, metres_per_right_tick, track_m;
  int8_t left_sign, right_sign;
  double max_step_m; // Explicit numerical admission bound, not measured safety.
};
struct EncoderObservation {
  LocalObservation meta;
  int32_t left, right;
};
enum class OdomResult : uint8_t { accepted, rejected, gap };
class LocalOdometry {
 public:
  bool reset(protocol::BootIdentity, const protocol::Revision &, uint64_t generation,
             const WheelGeometry &, protocol::Pose2 origin = {});
  OdomResult observe(const EncoderObservation &, uint64_t now_us);
  // Sixteen actual anchors; interpolate position and shortest yaw only inside
  // their time bracket. This is a bounded interpolation model, not physical
  // uncertainty evidence; dropped history and extrapolation remain unavailable.
  bool poseAt(uint64_t acquired_us, protocol::Pose2 &out) const;
  // Original last accepted observation, never reset-time invented acquisition.
  // Pure mathematics can report uncertain/gap, never calibrated ready.
  bool snapshot(uint64_t now_us, LocalEstimate &out) const;
  bool usable() const { return anchored_ && !gap_; }
  uint64_t epoch() const { return epoch_; }
 private:
  WheelGeometry wheels_{};
  protocol::BootIdentity boot_{};
  protocol::Revision revision_{};
  uint64_t generation_ = 0, epoch_ = 0;
  EncoderObservation last_{};
  protocol::Pose2 pose_{};
  struct History { uint64_t us; protocol::Pose2 pose; } history_[16]{};
  uint8_t history_count_ = 0;
  bool anchored_ = false, gap_ = false;
};

class LocalGrid {
 public:
  // Includes this owner and both caller buffers; scratch is used for rolling.
  static size_t requiredBytes(uint16_t width, uint16_t height);
  // Caller holds the owner loop. Both nonoverlapping buffers remain exclusively
  // borrowed until the next successful reset/destruction. No heap allocations.
  // Pure reset is NOT a control-authorized service reset.
  bool reset(const GridConfig &, protocol::BootIdentity, const protocol::Revision &,
             uint64_t generation, uint64_t odom_epoch, int8_t *cells,
             int8_t *scratch, size_t capacity, protocol::Pose2 centre = {});
  // Rays are already in the local odometry frame. Each slot has its own ID fence.
  // Validates the complete batch before any cells/identity are changed.
  bool integrate(uint8_t slot, const LocalObservation &, const Ray *, size_t count,
                 protocol::Pose2 centre, uint64_t now_us);
  // Full-window expiry: fresh rays cannot keep old cells alive indefinitely.
  bool expire(uint64_t now_us);
  // Owner-loop detached copy. False leaves all output bytes/backing unchanged.
  // Cross-task publication/locking belongs to the future service, not this class.
  bool snapshot(uint64_t now_us, GridSnapshot &out) const;
  uint64_t revision() const { return grid_revision_; }
 private:
  GridConfig config_{};
  protocol::BootIdentity boot_{};
  protocol::Revision revision_{};
  uint64_t generation_ = 0, odom_epoch_ = 0, grid_revision_ = 0;
  uint64_t ids_[3]{}, times_[3]{}, oldest_us_ = 0, newest_us_ = 0, clock_us_ = 0;
  double origin_x_ = 0, origin_y_ = 0;
  int8_t *cells_ = nullptr, *scratch_ = nullptr;
  bool observed_ = false;
  void roll(double x, double y);
  void trace(const Ray &);
};
} // namespace estimation
