#pragma once

// Wi-Fi fleet protocol v1. All integers are little endian; see docs/FLEET_PROTOCOL.md.
// Kept independent of Arduino so the command guard can be tested on the host.
#include <stdint.h>
#include <stddef.h>
#include <string.h>

// Arduino's macro must not rewrite the legacy result enum or its uses.
#pragma push_macro("DISABLED")
#undef DISABLED

namespace fleet {
constexpr uint8_t VERSION = 1;
constexpr size_t HEADER_SIZE = 26;
constexpr size_t MAX_PAYLOAD = 4096;
constexpr uint16_t MAX_LEASE_MS = 350;
constexpr uint32_t MAX_COMMAND_AGE_MS = 500;
enum Type : uint8_t { HELLO = 1, STATE = 2, TOF = 3, ACK = 4, COMMAND = 5, LOG = 6, IMU = 7 };
enum Op : uint8_t { WELCOME = 0, DRIVE = 1, STOP = 2, DRIVE_SPEED = 3, CONFIG = 4, SENSORS = 5 };   // SENSORS: 37-byte layout, byte 1 = 1 run the sensors, 0 idle
// Command payload sizes by opcode. WELCOME/DRIVE/STOP: <B b b H 32s> = 37.
// DRIVE_SPEED: <B h h H 32s> = 39 (left/right counts per second). CONFIG:
// <B 32s b b b b f f f B> = 50 (token, motor signs, encoder signs, kff, kp, ki, min pwm).
constexpr size_t COMMAND_SIZE = 37, SPEED_SIZE = 39, CONFIG_SIZE = 50, MAX_COMMAND = 50;
constexpr int16_t MAX_CPS = 20000;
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

struct SpeedConfig {
  int8_t motorSign[2] = {1, 1}, encSign[2] = {1, 1};   // [0] left, [1] right, chassis-forward positive
  float kff = 0.02f, kp = 0.01f, ki = 0.05f;           // pwm % per counts/s, per counts/s, per counts/s*s
  uint8_t minPwm = 0;
};

inline float getf(const uint8_t *p) { float f; memcpy(&f, p, 4); return f; }
inline void putf(uint8_t *p, float f) { memcpy(p, &f, 4); }

inline size_t commandSize(uint8_t op) {
  return op == DRIVE_SPEED ? SPEED_SIZE : op == CONFIG ? CONFIG_SIZE : COMMAND_SIZE;
}
inline size_t tokenOffset(uint8_t op) { return op == DRIVE_SPEED ? 7 : op == CONFIG ? 1 : 5; }

inline bool decodeConfig(const uint8_t *p, SpeedConfig &c) {
  const uint8_t *q = p + 33;
  for (int i = 0; i < 4; ++i) if (int8_t(q[i]) != 1 && int8_t(q[i]) != -1) return false;
  c.motorSign[0] = int8_t(q[0]); c.motorSign[1] = int8_t(q[1]); c.encSign[0] = int8_t(q[2]); c.encSign[1] = int8_t(q[3]);
  c.kff = getf(q + 4); c.kp = getf(q + 8); c.ki = getf(q + 12); c.minPwm = q[16];
  if (!(c.kff >= 0 && c.kff < 1) || !(c.kp >= 0 && c.kp < 1) || !(c.ki >= 0 && c.ki < 10) || c.minPwm > 100) return false;
  return true;
}

struct CommandGuard {
  uint64_t id = 0;
  uint32_t session = 0, lastSeq = 0;
  bool welcomed = false;

  Result check(const uint8_t *h, const uint8_t *p, size_t n, uint32_t now,
               const char *token, bool motorsEnabled) {
    if (n < 1 || get(h + 6, 8) != id || get(h + 14, 4) != session || strlen(token) != 32) return UNAUTHORIZED;
    uint8_t op = p[0];
    if (op > SENSORS || n != commandSize(op) || memcmp(p + tokenOffset(op), token, 32)) return UNAUTHORIZED;
    uint32_t seq = uint32_t(get(h + 18, 4));
    if (!newer(seq, lastSeq)) return EXPIRED;
    lastSeq = seq;
    if (op == STOP) return OK;  // Stop remains available before welcome and after a delay.
    if (op == WELCOME) { welcomed = true; return OK; }
    if (op == SENSORS) return p[1] > 1 ? INVALID : welcomed ? OK : UNAUTHORIZED;   // no lease, no motors involved
    if (op == CONFIG) {
      SpeedConfig c;
      if (!decodeConfig(p, c)) return INVALID;
      return welcomed ? OK : UNAUTHORIZED;
    }
    if (op == DRIVE) {
      if (int8_t(p[1]) < -100 || int8_t(p[1]) > 100 || int8_t(p[2]) < -100 || int8_t(p[2]) > 100 ||
          get(p + 3, 2) < 50 || get(p + 3, 2) > MAX_LEASE_MS) return INVALID;
    } else {  // DRIVE_SPEED
      int16_t l = int16_t(get(p + 1, 2)), r = int16_t(get(p + 3, 2));
      if (l < -MAX_CPS || l > MAX_CPS || r < -MAX_CPS || r > MAX_CPS ||
          get(p + 5, 2) < 50 || get(p + 5, 2) > MAX_LEASE_MS) return INVALID;
    }
    if (!welcomed) return UNAUTHORIZED;
    if (!motorsEnabled) return DISABLED;
    if (uint32_t(now - uint32_t(get(h + 22, 4))) > MAX_COMMAND_AGE_MS) return EXPIRED;
    return OK;
  }
};
}  // namespace fleet

#pragma pop_macro("DISABLED")
