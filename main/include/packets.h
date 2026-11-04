#pragma once
// Robot <-> PC packets over TCP. The Python side is main/host/fleet.py; change both together.
// Little endian, no padding. Header: <2sBBHQIII = "RR", version, kind, payload length,
// robot id, session id, sequence, uptime ms. Commands echo the latest STATE uptime as
// their uptime, so a delayed drive can be refused without synchronised clocks.
//
//   HELLO   robot -> PC   <I32s48s   capabilities, token, build string
//   STATE   robot -> PC   <iibbbBII  encoder L/R, pwm L/R, rssi, flags, free heap, ToF sequence
//   TOF     robot -> PC   sensor index, then the ranging frame built in sensors.cpp
//   ACK     robot -> PC   <IB        command sequence, Result
//   COMMAND PC -> robot   <BbbH32s   op, pwm L/R (SENSORS: L = 1 run / 0 idle), lease ms, token
//   LOG     robot -> PC   UTF-8 text
//   IMU     robot -> PC   <I10fB     sequence, quaternion i j k real, gyro rad/s, accel m/s^2, accuracy
#include <stdint.h>
#include <stddef.h>
#include <string.h>

namespace wire {
constexpr uint8_t VERSION = 1;
constexpr size_t HEADER_SIZE = 26, COMMAND_SIZE = 37, TOKEN_OFFSET = 5;
constexpr uint16_t MIN_LEASE_MS = 50, MAX_LEASE_MS = 350;
constexpr uint32_t MAX_COMMAND_AGE_MS = 500;
enum Kind : uint8_t { HELLO = 1, STATE = 2, TOF = 3, ACK = 4, COMMAND = 5, LOG = 6, IMU = 7 };
enum Op : uint8_t { WELCOME = 0, DRIVE = 1, STOP = 2, SENSORS = 5 };
enum Result : uint8_t { OK = 0, INVALID = 1, EXPIRED = 2, UNAUTHORIZED = 3, NO_MOTORS = 4 };
enum Capability : uint32_t { MOTORS = 1, ENCODERS = 2, TOF_SENSOR = 4, IMU_SENSOR = 8 };

inline uint64_t get(const uint8_t *p, size_t n) {
  uint64_t v = 0;
  for (size_t i = 0; i < n; ++i) v |= uint64_t(p[i]) << (8 * i);
  return v;
}
inline void put(uint8_t *p, uint64_t v, size_t n) {
  for (size_t i = 0; i < n; ++i) p[i] = uint8_t(v >> (8 * i));
}
inline void header(uint8_t *p, Kind kind, uint16_t length, uint64_t id, uint32_t session, uint32_t seq, uint32_t ms) {
  p[0] = 'R'; p[1] = 'R'; p[2] = VERSION; p[3] = kind;
  put(p + 4, length, 2); put(p + 6, id, 8); put(p + 14, session, 4); put(p + 18, seq, 4); put(p + 22, ms, 4);
}

// Validates one command. The caller stops the motors on anything but OK.
struct Guard {
  uint64_t id = 0;
  uint32_t session = 0, lastSeq = 0;
  bool welcomed = false;

  Result check(const uint8_t *h, const uint8_t *p, size_t n, uint32_t now, const char *token, bool motors) {
    if (n != COMMAND_SIZE || get(h + 6, 8) != id || get(h + 14, 4) != session || strlen(token) != 32 ||
        memcmp(p + TOKEN_OFFSET, token, 32)) return UNAUTHORIZED;
    const uint32_t seq = uint32_t(get(h + 18, 4));
    if (int32_t(seq - lastSeq) <= 0) return EXPIRED;
    lastSeq = seq;
    const uint8_t op = p[0];
    if (op == STOP) return OK;   // stop works before WELCOME and however late it arrives
    if (op == WELCOME) { welcomed = true; return OK; }
    if (!welcomed) return UNAUTHORIZED;
    if (op == SENSORS) return p[1] > 1 ? INVALID : OK;
    if (op != DRIVE) return INVALID;
    const int left = int8_t(p[1]), right = int8_t(p[2]), lease = int(get(p + 3, 2));
    if (left < -100 || left > 100 || right < -100 || right > 100 || lease < MIN_LEASE_MS || lease > MAX_LEASE_MS) return INVALID;
    if (!motors) return NO_MOTORS;
    if (uint32_t(now - uint32_t(get(h + 22, 4))) > MAX_COMMAND_AGE_MS) return EXPIRED;
    return OK;
  }
};
}  // namespace wire
