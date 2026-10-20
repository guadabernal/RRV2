#pragma once
// In-process values only. Views borrow for one callback; asynchronous owners copy.
// Validate wider/signed inputs before narrowing into these fixed-width fields.
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <math.h>
namespace protocol {
enum class Code : uint8_t { ok, invalid, unsupported, unauthorized, stale, busy, full, not_ready, closed, failed, conflict, timeout };
struct Text { const char *data; size_t size; }; // Redacted UTF-8, at most 256 bytes.
inline bool valid(Text text) {
  if (text.size > 256 || (text.size && !text.data)) return false;
  for (size_t i = 0; i < text.size;) {
    uint32_t c = uint8_t(text.data[i++]); if (c < 128) continue;
    unsigned trailing; uint32_t minimum;
    if (c >= 0xc2 && c <= 0xdf) { trailing=1; minimum=0x80; c &= 0x1f; }
    else if (c >= 0xe0 && c <= 0xef) { trailing=2; minimum=0x800; c &= 0xf; }
    else if (c >= 0xf0 && c <= 0xf4) { trailing=3; minimum=0x10000; c &= 7; }
    else return false;
    if (trailing > text.size-i) return false;
    while (trailing--) { uint8_t next=uint8_t(text.data[i++]); if ((next & 0xc0) != 0x80) return false; c=(c<<6)|(next&0x3f); }
    if (c < minimum || c > 0x10ffff || (c >= 0xd800 && c <= 0xdfff)) return false;
  }
  return true;
}
struct Result {
  Code code; Text detail;
  Result(Code value, Text text = {nullptr,0}) : code(value), detail(text) {}
  bool ok() const { return code == Code::ok; }
};
inline bool valid(Result v) { return v.code <= Code::timeout && valid(v.detail) && (v.code != Code::ok || !v.detail.size); }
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
// Inert value; no current connection, freshness or permission is inferred.
// Structural reset identifier only; current stopped proof belongs to control.
// Revision's fixed-width fields permit the all-zero unconfigured revision.
struct ResetBarrier { uint64_t id; Revision old_revision; };
inline bool valid(const ResetBarrier &value) { return value.id != 0; }

struct Grant { Identity identity; uint64_t owner_id, epoch, expires_us; Revision revision; };
inline bool valid(const Grant &v) {
  bool hash = false; for (uint8_t byte : v.revision.active_hash.bytes) hash = hash || byte;
  return valid(v.identity) && v.owner_id && v.epoch && v.expires_us &&
    v.revision.config_epoch && v.revision.calibration_revision && hash;
}
struct Stamp {
  IdentityValue identity; Id stream; uint64_t acquisition_id; Optional<uint64_t> acquired_us;
  uint32_t serialized_ms; Optional<uint64_t> received_ns, utc_ns; Optional<uint32_t> uncertainty_us; Optional<Revision> revision; Optional<uint64_t> native_epoch;
};
inline bool valid(const Stamp &v) {
  return valid(v.identity) && (v.identity.kind == IdentityKind::legacy ||
    (v.identity.kind == IdentityKind::connected && v.acquisition_id)) && valid(v.stream) &&
    (!v.native_epoch.present || v.native_epoch.value);
}
struct Pose2 { double x_m, y_m, yaw_rad; };
struct Velocity { double v_mps, w_radps; };
inline bool valid(Pose2 v) { return isfinite(v.x_m) && isfinite(v.y_m) && isfinite(v.yaw_rad); }
inline bool valid(Velocity v) { return isfinite(v.v_mps) && isfinite(v.w_radps); }
struct Submit { bool accepted; uint32_t replaced, dropped; Optional<Code> reason; };
inline bool valid(Submit v) { return !v.reason.present || (v.reason.value >= Code::invalid && v.reason.value <= Code::timeout); }
} // namespace protocol
