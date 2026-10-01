#pragma once
// Read the real network declaration after including its public implementation/header.
#include "protocol/contracts.h"
namespace fixture {
#ifdef RRV2_NETWORK_KEEPALIVE_VERSION
static_assert(RRV2_NETWORK_KEEPALIVE_VERSION == 0 || RRV2_NETWORK_KEEPALIVE_VERSION == 1,
              "unknown network keepalive version");
constexpr uint32_t keepaliveCapability = RRV2_NETWORK_KEEPALIVE_VERSION == 1
    ? fleet_contract::KEEPALIVE_CAPABILITY : 0;
#else
constexpr uint32_t keepaliveCapability = 0;
#endif
constexpr uint32_t helloCapabilities(uint32_t legacy) { return legacy | keepaliveCapability; }
}
