#include "fleet_wire.h"
#include <cassert>
#include <iostream>

int main() {
  const char *token = "0123456789abcdef0123456789abcdef";
  uint8_t h[fleet::HEADER_SIZE], p[37] = {};
  memcpy(p + 5, token, 32);
  fleet::CommandGuard guard;
  guard.id = 0x112233445566; guard.session = 42;
  auto command = [&](uint32_t seq, uint32_t timestamp) {
    fleet::header(h, fleet::COMMAND, sizeof(p), guard.id, guard.session, seq, timestamp);
  };
  command(1, 1000);
  p[0] = fleet::WELCOME;
  assert(guard.check(h, p, sizeof(p), 1000, token, true) == fleet::OK);
  assert(guard.welcomed);
  command(2, 1000);
  p[0] = fleet::DRIVE; p[1] = 30; p[2] = uint8_t(-25); fleet::put(p + 3, 300, 2);
  assert(guard.check(h, p, sizeof(p), 1100, token, true) == fleet::OK);
  assert(guard.check(h, p, sizeof(p), 1100, token, true) == fleet::EXPIRED);
  command(3, 1000);
  assert(guard.check(h, p, sizeof(p), 1501, token, true) == fleet::EXPIRED);
  command(4, 1600);
  h[6] ^= 1;
  assert(guard.check(h, p, sizeof(p), 1600, token, true) == fleet::UNAUTHORIZED);
  command(4, 1600); h[14] ^= 1;
  assert(guard.check(h, p, sizeof(p), 1600, token, true) == fleet::UNAUTHORIZED);
  command(4, 1600); p[5] ^= 1;
  assert(guard.check(h, p, sizeof(p), 1600, token, true) == fleet::UNAUTHORIZED);
  p[5] ^= 1;
  assert(guard.check(h, p, sizeof(p), 1600, token, false) == fleet::DISABLED);
  command(5, 1600); fleet::put(p + 3, 351, 2);
  assert(guard.check(h, p, sizeof(p), 1600, token, true) == fleet::INVALID);
  command(6, 1600); fleet::put(p + 3, 300, 2); p[1] = 101;
  assert(guard.check(h, p, sizeof(p), 1600, token, true) == fleet::INVALID);
  command(7, 1000); p[0] = fleet::STOP;
  assert(guard.check(h, p, sizeof(p), 100000, token, true) == fleet::OK);
  // millis() wrap and command sequence wrap both remain valid.
  guard.lastSeq = 0xFFFFFFFF; command(0, 0xFFFFFFF0);
  p[0] = fleet::DRIVE; p[1] = 20;
  assert(guard.check(h, p, sizeof(p), 0x20, token, true) == fleet::OK);
  // DRIVE_SPEED (39 bytes): counts/s per wheel, lease, token at offset 7.
  uint8_t s[fleet::SPEED_SIZE] = {};
  memcpy(s + 7, token, 32);
  auto speed = [&](uint32_t seq, uint32_t timestamp, size_t n) {
    fleet::header(h, fleet::COMMAND, n, guard.id, guard.session, seq, timestamp);
  };
  s[0] = fleet::DRIVE_SPEED; fleet::put(s + 1, uint16_t(int16_t(-1500)), 2); fleet::put(s + 3, 1500, 2); fleet::put(s + 5, 300, 2);
  speed(10, 0x30, sizeof(s));
  assert(guard.check(h, s, sizeof(s), 0x40, token, true) == fleet::OK);
  speed(11, 0x30, sizeof(s)); fleet::put(s + 1, 20001, 2);
  assert(guard.check(h, s, sizeof(s), 0x40, token, true) == fleet::INVALID);
  speed(12, 0x30, sizeof(s)); fleet::put(s + 1, 0, 2); fleet::put(s + 5, 400, 2);
  assert(guard.check(h, s, sizeof(s), 0x40, token, true) == fleet::INVALID);
  speed(13, 0x30, 37);   // a raw-PWM sized DRIVE_SPEED is not a command at all
  assert(guard.check(h, s, 37, 0x40, token, true) == fleet::UNAUTHORIZED);
  speed(13, 0x30, sizeof(s)); fleet::put(s + 5, 300, 2);
  assert(guard.check(h, s, sizeof(s), 0x40, token, false) == fleet::DISABLED);
  // CONFIG (50 bytes): token at offset 1, signs, gains, minimum PWM.
  uint8_t c[fleet::CONFIG_SIZE] = {};
  c[0] = fleet::CONFIG; memcpy(c + 1, token, 32);
  c[33] = uint8_t(-1); c[34] = 1; c[35] = 1; c[36] = uint8_t(-1);
  fleet::putf(c + 37, 0.02f); fleet::putf(c + 41, 0.01f); fleet::putf(c + 45, 0.05f); c[49] = 40;
  speed(14, 0x30, sizeof(c));
  assert(guard.check(h, c, sizeof(c), 0x40, token, true) == fleet::OK);
  fleet::SpeedConfig cfg;
  assert(fleet::decodeConfig(c, cfg) && cfg.motorSign[0] == -1 && cfg.motorSign[1] == 1 &&
         cfg.encSign[0] == 1 && cfg.encSign[1] == -1 && cfg.minPwm == 40 && cfg.kff > 0.019f && cfg.kff < 0.021f);
  speed(15, 0x30, sizeof(c)); c[33] = 0;
  assert(guard.check(h, c, sizeof(c), 0x40, token, true) == fleet::INVALID);
  speed(16, 0x30, sizeof(c)); c[33] = 1; fleet::putf(c + 45, 10.0f);
  assert(guard.check(h, c, sizeof(c), 0x40, token, true) == fleet::INVALID);
  fleet::CommandGuard fresh; fresh.id = guard.id; fresh.session = guard.session;
  speed(1, 0x30, sizeof(c)); fleet::putf(c + 45, 0.05f);
  assert(fresh.check(h, c, sizeof(c), 0x40, token, true) == fleet::UNAUTHORIZED);   // CONFIG needs WELCOME first
  // SENSORS (37 bytes): byte 1 = run/idle; needs WELCOME, no lease, no motors.
  uint8_t sn[37] = {}; memcpy(sn + 5, token, 32); sn[0] = fleet::SENSORS; sn[1] = 1;
  speed(20, 0x30, sizeof(sn));
  assert(guard.check(h, sn, sizeof(sn), 0x40, token, false) == fleet::OK);
  speed(21, 0x30, sizeof(sn)); sn[1] = 2;
  assert(guard.check(h, sn, sizeof(sn), 0x40, token, true) == fleet::INVALID);
  fleet::CommandGuard cold; cold.id = guard.id; cold.session = guard.session;
  speed(1, 0x30, sizeof(sn)); sn[1] = 0;
  assert(cold.check(h, sn, sizeof(sn), 0x40, token, true) == fleet::UNAUTHORIZED);
  // Print one golden packet for a byte-for-byte Python/C++ layout check.
  command(123, 456);
  for (uint8_t c : h) printf("%02x", c);
  printf("\n");
}
