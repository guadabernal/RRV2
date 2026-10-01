// Include inside the HELLO assertion scope, after the real network declaration.
// Keeping this local also preserves harnesses that copy only pre-main declarations.
#ifdef RRV2_NETWORK_KEEPALIVE_VERSION
static_assert(RRV2_NETWORK_KEEPALIVE_VERSION == 0 || RRV2_NETWORK_KEEPALIVE_VERSION == 1,
              "unknown network keepalive version");
constexpr uint32_t keepaliveCapability = RRV2_NETWORK_KEEPALIVE_VERSION == 1
    ? fleet_contract::KEEPALIVE_CAPABILITY : 0;
#else
constexpr uint32_t keepaliveCapability = 0;
#endif
