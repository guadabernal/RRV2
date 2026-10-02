#pragma once
#include <stddef.h>
#include <stdint.h>
#include "protocol/types.h"

// Legacy USB adapter: plain ASCII commands in, COBS v1 frames out. Calls run
// synchronously on the Arduino loop; sensor hooks keep their original timing.
namespace usb {
// One boot-lifetime binding; no rebinding or direct-driver fallback after binding.
// Callbacks run synchronously/nonreentrantly on the loop. submit borrows inputs
// only until return; exact Code::ok requires an owned copy (combined line <=96)
// and reserved completion capacity. Both sides number accepted submissions from1,
// never wrap/reset/reuse; errors must produce no hidden completion or side effect.
// Owner returns exactly one FIFO completion per accepted ordinal. Four total
// outstanding commands/replies; takeReply is nonblocking and publishes only
// complete applied/readback results, updating the loop-owned reporting mirror.
struct SensorCommandReply {
  uint64_t ordinal = 0;
  char text[256] = {};  // NUL within256; success ACK / failure ERR, no CR/LF
  bool success = false;
};
struct SensorCommandAdapter {
  protocol::Result (*submit)(const char *verb, const char *args);
  bool (*takeReply)(SensorCommandReply &);
};
protocol::Result bindSensorCommands(const SensorCommandAdapter &);
// Optional explicit local start owner. Bind once before first poll; no rebinding.
// Duplicate/late/invalid binding latches unavailable for the boot.
// Synchronous, bounded, nonreentrant; borrowed Result detail is not retained.
// Exact valid OK means owner admitted explicit stopped/configured safe startup.
// Failure must leave no accepted start. LOCAL STOP always bypasses this adapter.
protocol::Result bindLocalControl(protocol::Result (*start)());
void initializeLed();
void pollCommands();
void sendFrame(const uint8_t *payload, size_t length);
void logf(const char *format, ...);
void ack(const char *text);
void printBanner();
// Auxiliary B/C acquisition observes duty only: no transition consumption/blink.
// Bounded tiny cache lock only; safe with or without the command adapter bound.
uint8_t commandedLedDuty();
void captureFrameLed(uint8_t &state, uint8_t &transition);
// Worker snapshot: commanded duty is captured atomically with confirmed drive
// and transition; OFF with commanded255 still reports255, not applied0.
void captureFrameLed(uint8_t &state, uint8_t &transition, uint8_t &commandedDuty);
}  // namespace usb
