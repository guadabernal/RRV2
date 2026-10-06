#pragma once
#include "protocol/features.h"

// Local, detached records. No text, packet pointers, credentials or heap ownership.
namespace diagnostics {
constexpr size_t kEventCapacity = 16, kIngressCapacity = 16;
enum class Detail : uint8_t {
  snapshot, boot, wifi_start, wifi_stop, associated, association_lost,
  ip_acquired, ip_lost, tcp_connected, socket_error, connect_error,
  receive_error, send_error, peer_closed, disconnected, connect_timeout, welcome_timeout, send_stall,
  connect_attempt, authentication_rejected, framing_rejected, policy_rejected, queue_drop,
  ingress_overflow, peer_timeout, radio_timeout, radio_cancel_failed,
  radio_configuration_rejected, radio_address_failed, radio_begin_failed,
  radio_ps_failed, radio_bandwidth_failed, radio_power_failed,
  radio_readback_failed, radio_verified, radio_scan_fallback
};
struct Event {
  protocol::IdentityValue identity;
  uint64_t event_id, occurred_us;
  protocol::Optional<uint64_t> received_ns, utc_ns;
  uint8_t category, reason, source;
  protocol::Optional<int32_t> reset_reason;
  int32_t sdk_code;
  Detail detail;
  protocol::Metric metrics[16];
  size_t metric_count;
};
struct Loss { bool present; uint64_t first_id, last_id; };
struct Health {
  protocol::IdentityValue identity;
  protocol::Optional<int32_t> last_good_rssi_dbm;
  protocol::Optional<uint64_t> last_good_rssi_us;
  uint32_t free_heap_bytes, minimum_heap_bytes, queue_bytes, queue_high_water;
  uint64_t dropped, reconnects, worker_failures;
  uint8_t camera_state;
  uint64_t event_evictions, ingress_dropped;
  size_t retained_events, event_capacity, event_bytes;
};
// Setup/owner-loop APIs only; ISR emit/replay is rejected. begin binds once;
// budgets clamp to fixed storage. Zero/sub-record byte budget retains no events.
void begin(uint64_t boot_id, size_t event_capacity, size_t byte_capacity);
bool emit(const Event &);
Health snapshot();
size_t replay(uint64_t after_id, Event *out, size_t capacity, Loss &loss);
const char *sdkSymbol(const Event &); // fixed allowlist only; unknown codes remain numeric

// Network-owned binding. Wi-Fi callback only copies scalar fields to SPSC ingress.
void start(uint64_t boot_id, uint64_t robot_id);
// Drain event ingress every pass; heap/RSSI enrichment sampled once per second.
void poll();
void session(uint32_t session_id);
void queue(uint32_t bytes, uint64_t dropped_frames, bool report_drop = true);
void record(Detail, uint8_t source, uint8_t reason, int32_t sdk_code = 0);
}
