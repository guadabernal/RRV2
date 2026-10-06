#include "network/diagnostics.h"
#include <Arduino.h>
#include <WiFi.h>
#include <esp_system.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <atomic>
#include <errno.h>
#include <limits.h>

namespace diagnostics {
namespace {
static_assert(ATOMIC_INT_LOCK_FREE == 2, "callback ingress requires lock-free 32-bit atomics");
Event ring[kEventCapacity];
Health health = {};
uint64_t boot = 0, robot = 0, nextId = 0;
size_t head = 0, count = 0, limit = 0;
bool started = false, hadSession = false;
std::atomic<uint32_t> activeSession{0};
struct Pending { uint64_t us; uint32_t session; int32_t code; Detail detail; uint8_t source, reason; };
Pending ingress[kIngressCapacity];
std::atomic<uint32_t> writeAt{0}, readAt{0}, lost{0};
uint32_t reportedLost = 0;
uint64_t sampledAt = 0;
bool sampled = false;
constexpr uint64_t sampleIntervalUs = 1000000;
uint64_t nowUs() { return uint64_t(esp_timer_get_time()); }
void increment(uint64_t &v) { if (v < uint64_t(INT64_MAX)) ++v; }
protocol::IdentityValue identity(uint32_t sessionId) {
  protocol::IdentityValue value = {};
  if (sessionId) { value.kind = protocol::IdentityKind::connected; value.connected = {robot, boot, sessionId}; }
  else { value.kind = protocol::IdentityKind::boot; value.boot = {robot, boot}; }
  return value;
}
void metric(Event &e, uint16_t id, uint64_t bits) { e.metrics[e.metric_count++] = {id, bits}; }
Event makeEvent(Detail detail, uint8_t source, uint8_t reason, int32_t code, uint64_t us, uint32_t sessionId) {
  Event e = {};
  e.identity = identity(sessionId); e.occurred_us = us;
  e.detail = detail; e.category = detail == Detail::queue_drop || detail == Detail::ingress_overflow ? 1 : 0;
  e.source = source; e.reason = reason; e.sdk_code = code;
  if (detail == Detail::boot) e.reset_reason = {true, code};
  if (health.last_good_rssi_dbm.present && health.last_good_rssi_us.value <= us) {
    metric(e, 1, uint64_t(int64_t(health.last_good_rssi_dbm.value)));
    metric(e, 2, us - health.last_good_rssi_us.value);
  }
  metric(e, 3, health.free_heap_bytes); metric(e, 4, health.minimum_heap_bytes);
  metric(e, 5, health.queue_bytes); metric(e, 6, health.queue_high_water);
  metric(e, 7, detail == Detail::ingress_overflow ? lost.load(std::memory_order_acquire) : health.dropped); metric(e, 8, health.reconnects);
  metric(e, 16, source);
  if (e.reset_reason.present) metric(e, 17, uint64_t(int64_t(code)));
  return e;
}
void wifiEvent(WiFiEvent_t event, WiFiEventInfo_t info) {
  if (xPortInIsrContext()) return;
  Pending p = {}; p.us = nowUs(); p.session = activeSession.load(std::memory_order_acquire);
  p.source = 1; p.code = int32_t(event);
  switch (event) {
    case ARDUINO_EVENT_WIFI_STA_START: p.detail = Detail::wifi_start; p.reason = 1; break;
    case ARDUINO_EVENT_WIFI_STA_STOP: p.detail = Detail::wifi_stop; p.reason = 2; break;
    case ARDUINO_EVENT_WIFI_STA_CONNECTED: p.detail = Detail::associated; p.reason = 6; break;
    case ARDUINO_EVENT_WIFI_STA_DISCONNECTED:
      p.detail = Detail::association_lost; p.reason = 5; p.code = info.wifi_sta_disconnected.reason; break;
    case ARDUINO_EVENT_WIFI_STA_GOT_IP: p.detail = Detail::ip_acquired; p.source = 2; p.reason = 6; break;
    case ARDUINO_EVENT_WIFI_STA_LOST_IP: p.detail = Detail::ip_lost; p.source = 2; p.reason = 5; break;
    default: return;
  }
  const uint32_t w = writeAt.load(std::memory_order_relaxed);
  if (uint32_t(w - readAt.load(std::memory_order_acquire)) == kIngressCapacity) {
    // Only the SDK event task writes this saturating counter.
    uint32_t n = lost.load(std::memory_order_relaxed);
    if (n != UINT32_MAX) lost.store(n + 1, std::memory_order_release);
    return;
  }
  ingress[w % kIngressCapacity] = p;
  writeAt.store(w + 1, std::memory_order_release);
}
}
void begin(uint64_t boot_id, size_t events, size_t bytes) {
  if (boot || !boot_id || xPortInIsrContext()) return;
  boot = boot_id;
  limit = events < kEventCapacity ? events : kEventCapacity;
  if (bytes / sizeof(Event) < limit) limit = bytes / sizeof(Event);
}
bool emit(const Event &input) {
  if (!boot || xPortInIsrContext() || nextId == UINT64_MAX) return false;
  protocol::Event check = {input.identity, 1, input.occurred_us, input.received_ns, input.utc_ns,
    input.category, input.reason, input.source, input.reset_reason, input.sdk_code, input.metrics, input.metric_count};
  if (!protocol::valid(check) || input.detail > Detail::radio_scan_fallback ||
      (input.identity.kind == protocol::IdentityKind::boot ? input.identity.boot.boot_id : input.identity.connected.boot_id) != boot) return false;
  ++nextId;
  if (!limit) { increment(health.event_evictions); return false; }
  if (count == limit) { head = (head + 1) % limit; --count; increment(health.event_evictions); }
  Event &out = ring[(head + count++) % limit];
  out = {}; // only copy declared metrics; unused backing cannot retain caller data
  out.identity = input.identity; out.event_id = nextId; out.occurred_us = input.occurred_us;
  out.received_ns = input.received_ns; out.utc_ns = input.utc_ns;
  out.category = input.category; out.reason = input.reason; out.source = input.source;
  out.reset_reason = input.reset_reason; out.sdk_code = input.sdk_code; out.detail = input.detail;
  out.metric_count = input.metric_count;
  for (size_t i = 0; i < input.metric_count; ++i) out.metrics[i] = input.metrics[i];
  return true;
}
Health snapshot() {
  Health out = health; out.identity = identity(activeSession.load(std::memory_order_acquire));
  out.ingress_dropped = lost.load(std::memory_order_acquire);
  out.retained_events = count; out.event_capacity = limit; out.event_bytes = count * sizeof(Event);
  return out;
}
size_t replay(uint64_t after, Event *out, size_t capacity, Loss &loss) {
  loss = {};
  if (xPortInIsrContext() || (capacity && !out) || after >= nextId) return 0;
  uint64_t first = count ? ring[head].event_id : nextId + (nextId != UINT64_MAX);
  if (after + 1 < first || !count) loss = {true, after + 1, count ? first - 1 : nextId};
  size_t n = 0;
  for (size_t i = 0; i < count && n < capacity; ++i) {
    const Event &e = ring[(head + i) % limit]; if (e.event_id > after) out[n++] = e;
  }
  return n;
}
void start(uint64_t boot_id, uint64_t robot_id) {
  if (started || !robot_id || !boot_id) return;
  begin(boot_id, kEventCapacity, sizeof(ring)); robot = robot_id; started = true;
  health.free_heap_bytes = ESP.getFreeHeap(); health.minimum_heap_bytes = ESP.getMinFreeHeap();
  record(Detail::boot, 7, 1, esp_reset_reason());
  WiFi.onEvent(wifiEvent);
}
void poll() {
  // Drain a bounded snapshot before sampling RSSI so earlier callbacks never gain
  // a future sample. Callback occurrence time and session survive reconnects.
  uint32_t r = readAt.load(std::memory_order_relaxed);
  const uint32_t end = writeAt.load(std::memory_order_acquire);
  while (r != end) {
    const Pending p = ingress[r % kIngressCapacity];
    readAt.store(++r, std::memory_order_release);
    emit(makeEvent(p.detail, p.source, p.reason, p.code, p.us, p.session));
  }
  const uint32_t n = lost.load(std::memory_order_acquire);
  if (n != reportedLost) { reportedLost = n; record(Detail::ingress_overflow, 0, 7); }
  const uint64_t at = nowUs();
  if (sampled && at >= sampledAt && at - sampledAt < sampleIntervalUs) return;
  sampled = true; sampledAt = at;
  health.free_heap_bytes = ESP.getFreeHeap(); health.minimum_heap_bytes = ESP.getMinFreeHeap();
  if (WiFi.status() == WL_CONNECTED) {
    const int32_t rssi = WiFi.RSSI();
    if (rssi >= -127 && rssi < 0) { health.last_good_rssi_dbm = {true, rssi}; health.last_good_rssi_us = {true, nowUs()}; }
  }
}
void session(uint32_t value) {
  activeSession.store(value, std::memory_order_release);
  if (value) { if (hadSession) increment(health.reconnects); hadSession = true; }
}
void queue(uint32_t bytes, uint64_t drops, bool report_drop) {
  health.queue_bytes = bytes;
  if (bytes > health.queue_high_water) health.queue_high_water = bytes;
  const uint64_t previous = health.dropped;
  health.dropped = drops > uint64_t(INT64_MAX) ? uint64_t(INT64_MAX) : drops;
  if (report_drop && health.dropped > previous) record(Detail::queue_drop, 0, 7);
}
void record(Detail detail, uint8_t source, uint8_t reason, int32_t code) {
  emit(makeEvent(detail, source, reason, code, nowUs(), activeSession.load(std::memory_order_acquire)));
}
const char *sdkSymbol(const Event &e) {
  if (e.source == 7 && e.detail == Detail::boot) {
    switch (e.sdk_code) {
#define RESET_NAME(name) case name: return #name
      RESET_NAME(ESP_RST_UNKNOWN); RESET_NAME(ESP_RST_POWERON); RESET_NAME(ESP_RST_EXT);
      RESET_NAME(ESP_RST_SW); RESET_NAME(ESP_RST_PANIC); RESET_NAME(ESP_RST_INT_WDT);
      RESET_NAME(ESP_RST_TASK_WDT); RESET_NAME(ESP_RST_WDT); RESET_NAME(ESP_RST_DEEPSLEEP);
      RESET_NAME(ESP_RST_BROWNOUT); RESET_NAME(ESP_RST_SDIO);
#undef RESET_NAME
    }
  }
  if (e.source == 1 && e.detail == Detail::association_lost) {
    // Pinned ESP-IDF 4.4.7 wifi_err_reason_t values; never include SDK text.
    switch (e.sdk_code) {
      case 1: return "WIFI_REASON_UNSPECIFIED";
      case 2: return "WIFI_REASON_AUTH_EXPIRE";
      case 3: return "WIFI_REASON_AUTH_LEAVE";
      case 4: return "WIFI_REASON_ASSOC_EXPIRE";
      case 5: return "WIFI_REASON_ASSOC_TOOMANY";
      case 6: return "WIFI_REASON_NOT_AUTHED";
      case 7: return "WIFI_REASON_NOT_ASSOCED";
      case 8: return "WIFI_REASON_ASSOC_LEAVE";
      case 9: return "WIFI_REASON_ASSOC_NOT_AUTHED";
      case 10: return "WIFI_REASON_DISASSOC_PWRCAP_BAD";
      case 11: return "WIFI_REASON_DISASSOC_SUPCHAN_BAD";
      case 12: return "WIFI_REASON_BSS_TRANSITION_DISASSOC";
      case 13: return "WIFI_REASON_IE_INVALID";
      case 14: return "WIFI_REASON_MIC_FAILURE";
      case 15: return "WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT";
      case 16: return "WIFI_REASON_GROUP_KEY_UPDATE_TIMEOUT";
      case 17: return "WIFI_REASON_IE_IN_4WAY_DIFFERS";
      case 18: return "WIFI_REASON_GROUP_CIPHER_INVALID";
      case 19: return "WIFI_REASON_PAIRWISE_CIPHER_INVALID";
      case 20: return "WIFI_REASON_AKMP_INVALID";
      case 21: return "WIFI_REASON_UNSUPP_RSN_IE_VERSION";
      case 22: return "WIFI_REASON_INVALID_RSN_IE_CAP";
      case 23: return "WIFI_REASON_802_1X_AUTH_FAILED";
      case 24: return "WIFI_REASON_CIPHER_SUITE_REJECTED";
      case 25: return "WIFI_REASON_TDLS_PEER_UNREACHABLE";
      case 26: return "WIFI_REASON_TDLS_UNSPECIFIED";
      case 27: return "WIFI_REASON_SSP_REQUESTED_DISASSOC";
      case 28: return "WIFI_REASON_NO_SSP_ROAMING_AGREEMENT";
      case 29: return "WIFI_REASON_BAD_CIPHER_OR_AKM";
      case 30: return "WIFI_REASON_NOT_AUTHORIZED_THIS_LOCATION";
      case 31: return "WIFI_REASON_SERVICE_CHANGE_PERCLUDES_TS";
      case 32: return "WIFI_REASON_UNSPECIFIED_QOS";
      case 33: return "WIFI_REASON_NOT_ENOUGH_BANDWIDTH";
      case 34: return "WIFI_REASON_MISSING_ACKS";
      case 35: return "WIFI_REASON_EXCEEDED_TXOP";
      case 36: return "WIFI_REASON_STA_LEAVING";
      case 37: return "WIFI_REASON_END_BA";
      case 38: return "WIFI_REASON_UNKNOWN_BA";
      case 39: return "WIFI_REASON_TIMEOUT";
      case 46: return "WIFI_REASON_PEER_INITIATED";
      case 47: return "WIFI_REASON_AP_INITIATED";
      case 48: return "WIFI_REASON_INVALID_FT_ACTION_FRAME_COUNT";
      case 49: return "WIFI_REASON_INVALID_PMKID";
      case 50: return "WIFI_REASON_INVALID_MDE";
      case 51: return "WIFI_REASON_INVALID_FTE";
      case 67: return "WIFI_REASON_TRANSMISSION_LINK_ESTABLISH_FAILED";
      case 68: return "WIFI_REASON_ALTERATIVE_CHANNEL_OCCUPIED";
      case 200: return "WIFI_REASON_BEACON_TIMEOUT";
      case 201: return "WIFI_REASON_NO_AP_FOUND";
      case 202: return "WIFI_REASON_AUTH_FAIL";
      case 203: return "WIFI_REASON_ASSOC_FAIL";
      case 204: return "WIFI_REASON_HANDSHAKE_TIMEOUT";
      case 205: return "WIFI_REASON_CONNECTION_FAIL";
      case 206: return "WIFI_REASON_AP_TSF_RESET";
      case 207: return "WIFI_REASON_ROAMING";
      case 208: return "WIFI_REASON_ASSOC_COMEBACK_TIME_TOO_LONG";
      case 209: return "WIFI_REASON_SA_QUERY_TIMEOUT";
    }
  }
  if (e.source == 3) {
    switch (e.sdk_code) {
#define ERR_NAME(name) case name: return #name
      ERR_NAME(EAGAIN); ERR_NAME(EINPROGRESS); ERR_NAME(EPIPE); ERR_NAME(ECONNRESET);
      ERR_NAME(ECONNREFUSED); ERR_NAME(ETIMEDOUT); ERR_NAME(ENETUNREACH);
      ERR_NAME(EHOSTUNREACH); ERR_NAME(ENOTCONN); ERR_NAME(ENOMEM); ERR_NAME(ENOBUFS);
      ERR_NAME(EBADF); ERR_NAME(EINVAL); ERR_NAME(EINTR); ERR_NAME(ECONNABORTED);
#undef ERR_NAME
    }
  }
  if (e.source == 1 || e.source == 2) {
    switch (e.detail) {
      case Detail::wifi_start: return "ARDUINO_EVENT_WIFI_STA_START";
      case Detail::wifi_stop: return "ARDUINO_EVENT_WIFI_STA_STOP";
      case Detail::associated: return "ARDUINO_EVENT_WIFI_STA_CONNECTED";
      case Detail::ip_acquired: return "ARDUINO_EVENT_WIFI_STA_GOT_IP";
      case Detail::ip_lost: return "ARDUINO_EVENT_WIFI_STA_LOST_IP";
      default: break;
    }
  }
  return "UNKNOWN";
}
}
