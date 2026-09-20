#pragma once

// Wi-Fi fleet protocol v1. All integers are little endian; see docs/FLEET_PROTOCOL.md.
// Kept independent of Arduino so the command guard can be tested on the host.
#include <stdint.h>
#include <stddef.h>
#include <string.h>

namespace fleet {
constexpr uint8_t VERSION = 1;
constexpr size_t HEADER_SIZE = 26;
constexpr size_t MAX_PAYLOAD = 4096;
constexpr uint16_t MAX_LEASE_MS = 350;
constexpr uint32_t MAX_COMMAND_AGE_MS = 500;
enum Type : uint8_t { HELLO = 1, STATE = 2, TOF = 3, ACK = 4, COMMAND = 5, LOG = 6, IMU = 7 };
enum Op : uint8_t { WELCOME = 0, DRIVE = 1, STOP = 2 };
enum Result : uint8_t { OK = 0, INVALID = 1, EXPIRED = 2, UNAUTHORIZED = 3, DISABLED = 4 };
enum Capability : uint32_t { MOTORS = 1, ENCODERS = 2, TOF_SENSOR = 4, IMU_SENSOR = 8 };

inline uint64_t get(const uint8_t *p, size_t n) {
  uint64_t v = 0;
  for (size_t i = 0; i < n; ++i) v |= uint64_t(p[i]) << (8 * i);
  return v;
}
inline void put(uint8_t *p, uint64_t v, size_t n) {
  for (size_t i = 0; i < n; ++i) p[i] = uint8_t(v >> (8 * i));
}
inline void header(uint8_t *p, Type type, uint16_t length, uint64_t id,
                   uint32_t session, uint32_t seq, uint32_t ms) {
  p[0] = 'R'; p[1] = 'R'; p[2] = VERSION; p[3] = type;
  put(p + 4, length, 2); put(p + 6, id, 8); put(p + 14, session, 4);
  put(p + 18, seq, 4); put(p + 22, ms, 4);
}
inline bool newer(uint32_t seq, uint32_t previous) {
  return int32_t(seq - previous) > 0;
}

struct CommandGuard {
  uint64_t id = 0;
  uint32_t session = 0, lastSeq = 0;
  bool welcomed = false;

  Result check(const uint8_t *h, const uint8_t *p, size_t n, uint32_t now,
               const char *token, bool motorsEnabled) {
    if (get(h + 6, 8) != id || get(h + 14, 4) != session || n != 37 ||
        strlen(token) != 32 || memcmp(p + 5, token, 32)) return UNAUTHORIZED;
    uint32_t seq = uint32_t(get(h + 18, 4));
    if (!newer(seq, lastSeq)) return EXPIRED;
    lastSeq = seq;
    if (p[0] == STOP) return OK;  // Stop remains available before welcome and after a delay.
    if (p[0] == WELCOME) { welcomed = true; return OK; }
    if (p[0] != DRIVE || int8_t(p[1]) < -100 || int8_t(p[1]) > 100 ||
        int8_t(p[2]) < -100 || int8_t(p[2]) > 100 ||
        get(p + 3, 2) < 50 || get(p + 3, 2) > MAX_LEASE_MS) return INVALID;
    if (!welcomed) return UNAUTHORIZED;
    if (!motorsEnabled) return DISABLED;
    if (uint32_t(now - uint32_t(get(h + 22, 4))) > MAX_COMMAND_AGE_MS) return EXPIRED;
    return OK;
  }
};
}  // namespace fleet
