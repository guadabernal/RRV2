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
  // Print one golden packet for a byte-for-byte Python/C++ layout check.
  command(123, 456);
  for (uint8_t c : h) printf("%02x", c);
  printf("\n");
}
