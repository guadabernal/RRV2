#pragma once
// Dormant codecs: not included by legacy fleet_wire.h or application runtime.
#include "protocol/fleet_wire.h"
namespace fleet_contract {
constexpr size_t V1_HEADER = 26, V2_HEADER = 34, OFFER_SIZE = 20;
constexpr uint32_t UPGRADE_CAPABILITY = uint32_t(1) << 31, CAMERA_CAPABILITY = 16, KEEPALIVE_CAPABILITY = 32;
constexpr uint64_t KEEPALIVE_FEATURE = uint64_t(1) << 9;
constexpr uint64_t LIFECYCLE_FEATURE = uint64_t(1) << 11;
constexpr uint64_t REPLAY_FEATURE = uint64_t(1) << 10;
constexpr uint64_t LOCAL_FEATURE = uint64_t(1) << 12;
constexpr uint64_t NAVIGATION_FEATURES = 64|128|LOCAL_FEATURE;
constexpr uint64_t KNOWN_FEATURES = (uint64_t(1) << 13) - 1;
// payload is borrowed for the call/result lifetime; callers copy before enqueue.
struct Frame {
  uint8_t version = 1, kind = 0;
  uint64_t robot_id = 0, boot_id = 0;
  uint32_t session_id = 0, seq = 0, uptime_ms = 0;
  const uint8_t *payload = nullptr;
  size_t size = 0;
};
inline bool valid(const Frame &f) {
  return (f.version == 1 || f.version == 2) && f.kind >= 1 &&
      f.kind <= (f.version == 1 ? 7 : 17) && f.robot_id && f.session_id &&
      (f.version == 1 ? f.boot_id == 0 : f.boot_id != 0) &&
      f.size <= fleet::MAX_PAYLOAD && (!f.size || f.payload);
}
inline bool encode(const Frame &f, uint8_t *out, size_t capacity, size_t &written) {
  written = 0;
  if (!valid(f) || !out) return false;
  size_t h = f.version == 1 ? V1_HEADER : V2_HEADER;
  if (capacity < h + f.size) return false;
  fleet::header(out, fleet::Type(f.kind), uint16_t(f.size), f.robot_id,
                f.session_id, f.seq, f.uptime_ms);
  out[2] = f.version;
  if (f.version == 2) fleet::put(out + 26, f.boot_id, 8);
  if (f.size) memcpy(out + h, f.payload, f.size);
  written = h + f.size;
  return true;
}
inline bool decode(const uint8_t *raw, size_t size, Frame &out, bool allow_v2 = false) {
  if (!raw || size < V1_HEADER || raw[0] != 'R' || raw[1] != 'R') return false;
  if (raw[2] != 1 && !(allow_v2 && raw[2] == 2)) return false;
  size_t h = raw[2] == 1 ? V1_HEADER : V2_HEADER;
  size_t n = size_t(fleet::get(raw + 4, 2));
  if (n > fleet::MAX_PAYLOAD || size != h + n) return false;
  Frame f;
  f.version = raw[2]; f.kind = raw[3]; f.robot_id = fleet::get(raw + 6, 8);
  f.session_id = uint32_t(fleet::get(raw + 14, 4));
  f.seq = uint32_t(fleet::get(raw + 18, 4)); f.uptime_ms = uint32_t(fleet::get(raw + 22, 4));
  f.boot_id = f.version == 2 ? fleet::get(raw + 26, 8) : 0;
  f.payload = raw + h; f.size = n;
  if (!valid(f)) return false;
  out = f;
  return true;
}
struct Offer {
  uint8_t min_version = 1, max_version = 1;
  uint64_t supported = 0, required = 0;
};
inline bool valid(const Offer &o) {
  return o.min_version && o.min_version <= o.max_version && !(o.required & ~o.supported);
}
inline bool encodeOffer(const Offer &o, uint8_t *out, size_t capacity) {
  if (!valid(o) || !out || capacity < OFFER_SIZE) return false;
  out[0] = o.min_version; out[1] = o.max_version; fleet::put(out + 2, 0, 2);
  fleet::put(out + 4, o.supported, 8); fleet::put(out + 12, o.required, 8);
  return true;
}
inline bool decodeOffer(const uint8_t *raw, size_t size, Offer &out) {
  if (!raw || size != OFFER_SIZE || fleet::get(raw + 2, 2)) return false;
  Offer o; o.min_version = raw[0]; o.max_version = raw[1];
  o.supported = fleet::get(raw + 4, 8); o.required = fleet::get(raw + 12, 8);
  if (!valid(o)) return false;
  out = o; return true;
}
}  // namespace fleet_contract
