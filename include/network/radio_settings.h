#pragma once
#include "protocol/features.h"

namespace fleet_radio {
enum class Outcome : uint8_t { legacy, rejected, failed, verified };
enum Step : uint8_t { address, begin, ps_set, bandwidth_set, tx_set, ps_read, bandwidth_read, tx_read, count };
// Detached owner-loop observation. SDK acceptance/readback is not RF evidence.
// No credentials, IP addresses or BSSID are exposed. Never a cross-task API.
struct Status {
  protocol::Revision revision{};
  protocol::Optional<protocol::Revision> applied_revision{};
  uint64_t attempted_us=0;
  double requested_dbm=0;
  uint32_t attempted=0;
  int32_t codes[count]{};
  int16_t requested_quarters=0, observed_quarters=0;
  int8_t requested_ps=0, observed_ps=-1, observed_bandwidth=-1;
  Outcome outcome=Outcome::legacy;
  bool static_address=false, hints=false, fallback=false;
};
}
fleet_radio::Status fleetRadioSettings();
