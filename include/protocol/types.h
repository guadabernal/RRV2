#pragma once
// In-process values only. Views borrow for one callback; asynchronous owners copy.
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <math.h>
namespace protocol {
enum class Code : uint8_t { ok, invalid, unsupported, unauthorized, stale, busy, full, not_ready, closed, failed, conflict, timeout };
struct Result { Code code; bool ok() const { return code == Code::ok; } };
inline bool valid(Result v) { return v.code <= Code::timeout; }
template<class T> struct Optional { bool present; T value; };
struct Bytes { const uint8_t *data; size_t size; };
struct Id { const char *data; size_t size; };
struct Hash { uint8_t bytes[32]; };
inline bool valid(Bytes v, size_t limit = 4096) { return v.size <= limit && (!v.size || v.data); }
inline bool valid(Id v) {
  if (!v.data || !v.size || v.size > 64) return false;
  for (size_t i = 0; i < v.size; ++i) if (uint8_t(v.data[i]) > 127) return false;
  return true;
}
inline bool equal(Id a, Id b) { return a.size == b.size && (!a.size || memcmp(a.data, b.data, a.size) == 0); }
inline bool equal(const Hash &a, const Hash &b) { return memcmp(a.bytes, b.bytes, 32) == 0; }
inline bool zero(const Hash &h) { for (auto b : h.bytes) if (b) return false; return true; }
struct Identity { uint64_t robot_id, boot_id; uint32_t session_id; };
struct LegacyIdentity { uint64_t robot_id; uint32_t session_id; };
struct BootIdentity { uint64_t robot_id, boot_id; }; // Diagnostics before connection.
inline bool valid(Identity v) { return v.robot_id && v.boot_id && v.session_id; }
inline bool valid(LegacyIdentity v) { return v.robot_id && v.session_id; }
inline bool valid(BootIdentity v) { return v.robot_id && v.boot_id; }
enum class IdentityKind : uint8_t { invalid, legacy, connected, boot };
struct IdentityValue { IdentityKind kind; union { Identity connected; LegacyIdentity legacy; BootIdentity boot; }; };
inline bool valid(const IdentityValue &v) {
  switch (v.kind) { case IdentityKind::legacy: return valid(v.legacy); case IdentityKind::connected: return valid(v.connected);
    case IdentityKind::boot: return valid(v.boot); default: return false; }
}
struct Revision { uint32_t config_epoch, calibration_revision; Hash active_hash; };
struct Stamp {
  IdentityValue identity; Id stream; uint64_t acquisition_id; Optional<uint64_t> acquired_us;
  uint32_t serialized_ms; Optional<uint64_t> received_ns, utc_ns; Optional<uint32_t> uncertainty_us; Optional<Revision> revision;
};
inline bool valid(const Stamp &v) {
  return valid(v.identity) && (v.identity.kind == IdentityKind::legacy ||
    (v.identity.kind == IdentityKind::connected && v.acquisition_id)) && valid(v.stream);
}
struct Pose2 { double x_m, y_m, yaw_rad; };
struct Velocity { double v_mps, w_radps; };
inline bool valid(Pose2 v) { return isfinite(v.x_m) && isfinite(v.y_m) && isfinite(v.yaw_rad); }
inline bool valid(Velocity v) { return isfinite(v.v_mps) && isfinite(v.w_radps); }
struct Submit { bool accepted; uint32_t replaced, dropped; Optional<Code> reason; };
inline bool valid(Submit v) { return !v.reason.present || (v.reason.value >= Code::invalid && v.reason.value <= Code::timeout); }
} // namespace protocol
