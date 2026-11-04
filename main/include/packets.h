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
//   COMMAND PC -> robot   <BbbH32s   WELCOME, STOP, DRIVE (raw pwm L/R), SENSORS (L = 1 run / 0 idle): op, L, R, lease ms, token
//                         <BhhH32s   DRIVE_SPEED: op, counts per second L/R, chassis-forward positive, lease ms, token
//                         <B32sbbbbfffB  CONFIG: op, token, motor signs L/R, encoder signs L/R, kff, kp, ki, minimum pwm
//   LOG     robot -> PC   UTF-8 text
//   IMU     robot -> PC   <I10fB     sequence, quaternion i j k real, gyro rad/s, accel m/s^2, accuracy
#include <stdint.h>
#include <stddef.h>
#include <string.h>

namespace wire {
constexpr uint8_t VERSION = 1;
constexpr size_t HEADER_SIZE = 26, COMMAND_SIZE = 37, SPEED_SIZE = 39, CONFIG_SIZE = 50;
constexpr uint16_t MIN_LEASE_MS = 50, MAX_LEASE_MS = 350;
constexpr uint32_t MAX_COMMAND_AGE_MS = 500;
constexpr int16_t MAX_CPS = 20000;
enum Kind : uint8_t { HELLO = 1, STATE = 2, TOF = 3, ACK = 4, COMMAND = 5, LOG = 6, IMU = 7 };
enum Op : uint8_t { WELCOME = 0, DRIVE = 1, STOP = 2, DRIVE_SPEED = 3, CONFIG = 4, SENSORS = 5 };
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

inline size_t commandSize(uint8_t op) { return op == DRIVE_SPEED ? SPEED_SIZE : op == CONFIG ? CONFIG_SIZE : COMMAND_SIZE; }
inline size_t tokenOffset(uint8_t op) { return op == DRIVE_SPEED ? 7 : op == CONFIG ? 1 : 5; }

struct SpeedConfig {
  int8_t motorSign[2] = {1, 1}, encSign[2] = {1, 1};   // [0] left, [1] right, driver channels
  float kff = 0.02f, kp = 0.01f, ki = 0.05f;           // pwm % per counts/s, per counts/s, per counts/s*s
  uint8_t minPwm = 0;
};

inline bool decodeConfig(const uint8_t *p, SpeedConfig &c) {
  const uint8_t *q = p + 33;
  for (int i = 0; i < 4; ++i) if (int8_t(q[i]) != 1 && int8_t(q[i]) != -1) return false;
  c.motorSign[0] = int8_t(q[0]); c.motorSign[1] = int8_t(q[1]); c.encSign[0] = int8_t(q[2]); c.encSign[1] = int8_t(q[3]);
  memcpy(&c.kff, q + 4, 4); memcpy(&c.kp, q + 8, 4); memcpy(&c.ki, q + 12, 4);
  c.minPwm = q[16];
  return c.kff >= 0 && c.kff < 1 && c.kp >= 0 && c.kp < 1 && c.ki >= 0 && c.ki < 10 && c.minPwm <= 100;
}

// Validates one command. The caller stops the motors on anything but OK.
struct Guard {
  uint64_t id = 0;
  uint32_t session = 0, lastSeq = 0;
  bool welcomed = false;

  Result check(const uint8_t *h, const uint8_t *p, size_t n, uint32_t now, const char *token, bool motors) {
    if (n < 1 || get(h + 6, 8) != id || get(h + 14, 4) != session || strlen(token) != 32) return UNAUTHORIZED;
    const uint8_t op = p[0];
    if (op > SENSORS || n != commandSize(op) || memcmp(p + tokenOffset(op), token, 32)) return UNAUTHORIZED;
    const uint32_t seq = uint32_t(get(h + 18, 4));
    if (int32_t(seq - lastSeq) <= 0) return EXPIRED;
    lastSeq = seq;
    if (op == STOP) return OK;   // stop works before WELCOME and however late it arrives
    if (op == WELCOME) { welcomed = true; return OK; }
    if (!welcomed) return UNAUTHORIZED;
    if (op == SENSORS) return p[1] > 1 ? INVALID : OK;
    if (op == CONFIG) { SpeedConfig c; return decodeConfig(p, c) ? OK : INVALID; }
    int left, right, limit, lease;
    if (op == DRIVE) { left = int8_t(p[1]); right = int8_t(p[2]); limit = 100; lease = int(get(p + 3, 2)); }
    else { left = int16_t(get(p + 1, 2)); right = int16_t(get(p + 3, 2)); limit = MAX_CPS; lease = int(get(p + 5, 2)); }
    if (left < -limit || left > limit || right < -limit || right > limit || lease < MIN_LEASE_MS || lease > MAX_LEASE_MS) return INVALID;
    if (!motors) return NO_MOTORS;
    if (uint32_t(now - uint32_t(get(h + 22, 4))) > MAX_COMMAND_AGE_MS) return EXPIRED;
    return OK;
  }
};
}  // namespace wire
