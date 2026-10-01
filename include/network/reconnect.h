#pragma once
#include <stdint.h>

namespace fleet_retry {
// Equal jitter, including both endpoints: [ceiling/2, ceiling]. All intervals
// are below half the uint32 clock range. Entropy is supplied once per failure;
// repeated polls neither redraw the delay nor advance the exponent.
constexpr uint32_t initial_ms = 1000, cap_ms = 30000, radio_attempt_ms = 10000;
struct Backoff {
  uint32_t ceiling = initial_ms;
  uint32_t next(uint32_t entropy) {
    const uint32_t low = ceiling / 2;
    const uint32_t delay = low + entropy % (ceiling - low + 1);
    ceiling = ceiling >= cap_ms / 2 ? cap_ms : ceiling * 2;
    return delay;
  }
  void reset() { ceiling = initial_ms; }
};
inline bool due(uint32_t now, uint32_t at) { return int32_t(now - at) >= 0; }
}
