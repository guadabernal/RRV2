#pragma once
// Wi-Fi, OTA and the TCP link to the PC. The robot dials out; see packets.h.
#include <stddef.h>
#include <stdint.h>
#include "packets.h"

namespace net {
void begin();
void poll();
bool ready();           // welcomed by the PC
bool sensorsWanted();
bool send(wire::Kind kind, const uint8_t *data, size_t size);
void log(const char *fmt, ...);
}  // namespace net
