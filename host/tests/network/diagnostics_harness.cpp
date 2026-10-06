#include <cassert>
#include <cstring>
#include <string>
#include <algorithm>
#include <deque>
#include <vector>
#include "network/fleet_network.cpp"
#include <esp_system.h>

uint32_t nowMs = 100;
int heapReads = 0;
bool isr = false;
Esp ESP; Wifi WiFi; Ota ArduinoOTA;
int connectError = 0, socketError = 0, recvError = EAGAIN, sendError = 0;
int selectError = 0, optionError = 0, stops = 0, writes = 0;
bool eof = false; int ready = 1;
std::deque<uint8_t> incoming;
extern "C" int test_socket(int,int,int) { if (socketError) { errno = socketError; return -1; } return 999; }
extern "C" int test_connect(int,const struct sockaddr*,socklen_t) { errno = connectError; return connectError ? -1 : 0; }
extern "C" int test_fcntl(int,int,...) { return 0; }
extern "C" int test_select(int,fd_set*,fd_set*,fd_set*,timeval*) { errno = selectError; return selectError ? -1 : ready; }
extern "C" int test_setsockopt(int,int,int,const void*,socklen_t) { return 0; }
extern "C" int test_getsockopt(int,int,int,void *p,socklen_t*) { *static_cast<int*>(p) = optionError; return 0; }
extern "C" ssize_t test_recv(int,void *p,size_t n,int) {
  if (!incoming.empty()) { n = std::min(n, incoming.size()); auto out = static_cast<uint8_t*>(p);
    for (size_t i = 0; i < n; ++i) { out[i] = incoming.front(); incoming.pop_front(); } return n; }
  errno = recvError; return eof ? 0 : -1;
}
extern "C" ssize_t test_send(int,const void*,size_t n,int) { ++writes; errno = sendError; return sendError ? -1 : ssize_t(n); }
void stop() { ++stops; }
void drive(int,int,uint16_t) {}
void pollAt(uint32_t ms) { nowMs = ms; fleetPoll(0, 0, 0, 0, false, false, 0); }
using diagnostics::Detail;
using diagnostics::Event;
Event events[diagnostics::kEventCapacity];
diagnostics::Loss loss;
size_t replay(uint64_t after = 0) { return diagnostics::replay(after, events, diagnostics::kEventCapacity, loss); }
const Event &find(Detail detail) {
  const size_t n = replay();
  for (size_t i = 0; i < n; ++i) if (events[i].detail == detail) return events[i];
  assert(false && "missing expected diagnostic"); return events[0];
}
uint64_t metric(const Event &e, uint16_t id) {
  for (size_t i = 0; i < e.metric_count; ++i) if (e.metrics[i].id == id) return e.metrics[i].bits;
  assert(false && "missing expected metric"); return 0;
}
void event(WiFiEvent_t kind, int reason = 0) {
  const int reads = WiFi.reads, heaps = heapReads, stopCount = stops, sent = writes;
  const auto before = diagnostics::snapshot();
  WiFiEventInfo_t info = {};
  std::strcpy(info.secret, "SECRET_PASSWORD_CANARY SECRET_SSID_CANARY 00000000000000000000000000000000");
  info.wifi_sta_disconnected.reason = uint8_t(reason);
  assert(WiFi.eventCallback); WiFi.eventCallback(kind, info);
  const auto after = diagnostics::snapshot();
  assert(after.retained_events == before.retained_events); // callbacks do not emit/enrich
  assert(reads == WiFi.reads && heaps == heapReads && stops == stopCount && sent == writes);
}
Event sample() {
  Event e = {}; e.identity.kind = protocol::IdentityKind::boot; e.identity.boot = {123, 456};
  e.source = 0; e.reason = 0; e.metrics[0] = {16, 0}; e.metric_count = 1;
  return e;
}
int main(int argc, char **argv) {
#if !defined(RRV2_NETWORK_DEADLINES_VERSION)
  const uint32_t connectMs=1000, handshakeMs=2000, sendMs=1500;
#elif RRV2_NETWORK_DEADLINES_VERSION == 1
  const uint32_t connectMs=5000, handshakeMs=5000, sendMs=5000;
#else
#error Unsupported network deadline contract version
#endif
  assert(argc == 2); const std::string mode = argv[1];
  if (mode == "ring" || mode == "zero" || mode == "budget" || mode == "isr") {
    const size_t capacity = mode == "zero" ? 0 : mode == "budget" ? 2 : 3;
    diagnostics::begin(456, 100, capacity * sizeof(Event) + sizeof(Event) - 1);
    diagnostics::begin(999, 100, 100000); // cannot reset boot, IDs or budgets
    Event e = sample();
    if (mode == "isr") {
      isr = true; assert(!diagnostics::emit(e)); assert(!replay()); isr = false;
      assert(diagnostics::snapshot().retained_events == 0);
    }
    for (uint64_t i = 1; i <= 7; ++i) { e.occurred_us = i; assert(diagnostics::emit(e) == (capacity != 0)); }
    e.metrics[0].bits = 1234; // replay backing must be detached
    assert(replay() == capacity && loss.present && loss.first_id == 1 && loss.last_id == 7 - capacity);
    for (size_t i = 0; i < capacity; ++i) {
      assert(events[i].event_id == 8 - capacity + i && events[i].occurred_us == events[i].event_id);
      assert(events[i].metrics[0].bits == 0);
    }
    const auto h = diagnostics::snapshot();
    assert(h.event_capacity == capacity && h.retained_events == capacity && h.event_evictions == 7 - capacity);
    assert(h.event_bytes == capacity * sizeof(Event));
    if (capacity) {
      const uint64_t first = events[0].event_id;
      Event one; assert(diagnostics::replay(first, &one, 1, loss) == 1 && one.event_id == first + 1 && !loss.present);
      one.metrics[0].bits = 555; assert(replay(first) == capacity - 1 && events[0].metrics[0].bits == 0);
    }
    assert(!replay(UINT64_MAX) && !loss.present);
    assert(!diagnostics::replay(0, nullptr, 1, loss));
    e = sample(); e.metric_count = 17; assert(!diagnostics::emit(e));
    e = sample(); e.identity.boot.boot_id = 999; assert(!diagnostics::emit(e));
    return 0;
  }
  fleetBegin(drive, stop);
  assert(WiFi.registrations == 1);
  const Event bootEvent = find(Detail::boot);
  assert(bootEvent.reset_reason.present && bootEvent.reset_reason.value == ESP_RST_BROWNOUT);
  assert(bootEvent.source == 7 && metric(bootEvent, 17) == ESP_RST_BROWNOUT);
  assert(std::string(diagnostics::sdkSymbol(bootEvent)) == "ESP_RST_BROWNOUT");
  assert(bootEvent.identity.kind == protocol::IdentityKind::boot && bootEvent.identity.boot.boot_id == bootId);
  if (mode == "socket") socketError = ENOBUFS;
  if (mode == "connect") connectError = ECONNREFUSED;
  if (mode == "getsockopt") { connectError = EINPROGRESS; optionError = ECONNRESET; }
  if (mode == "select") { connectError = EINPROGRESS; selectError = EINTR; }
  if (mode == "connect-timeout") { connectError = EINPROGRESS; ready = 0; }
  pollAt(100);
  if (mode == "socket" || mode == "connect" || mode == "getsockopt" || mode == "select") {
    const auto &e = find(mode == "socket" ? Detail::socket_error : Detail::connect_error);
    assert(e.source == 3 && e.reason == 8);
    assert(e.sdk_code == (mode == "socket" ? ENOBUFS : mode == "connect" ? ECONNREFUSED : mode == "select" ? EINTR : ECONNRESET));
    assert(mode == "select" ? connecting : sock < 0);
    assert(!strcmp(diagnostics::sdkSymbol(e), mode == "socket" ? "ENOBUFS" : mode == "connect" ? "ECONNREFUSED" : mode == "select" ? "EINTR" : "ECONNRESET"));
    return 0;
  }
  assert(find(Detail::connect_attempt).reason == 1);
  if (mode == "connect-timeout") {
    pollAt(100 + connectMs); assert(connecting); pollAt(101 + connectMs); assert(sock < 0);
    assert(find(Detail::connect_timeout).reason == 3 && uint32_t(retryAt - nowMs) >= 500 && uint32_t(retryAt - nowMs) <= 1000); return 0;
  }
  assert(sock >= 0 && !connecting);
  const uint32_t firstSession = guard.session;
  const uint64_t firstBoot = bootId;
  assert(find(Detail::tcp_connected).identity.connected.session_id == firstSession);
  if (mode == "events" || mode == "offline" || mode == "identity") {
    event(ARDUINO_EVENT_WIFI_STA_CONNECTED); event(ARDUINO_EVENT_WIFI_STA_GOT_IP);
    pollAt(150);
    event(ARDUINO_EVENT_WIFI_STA_DISCONNECTED, 201); event(ARDUINO_EVENT_WIFI_STA_LOST_IP);
    WiFi.state = 0; WiFi.rssi = 0;
    pollAt(200);
    const Event assoc = find(Detail::association_lost), ip = find(Detail::ip_lost), closed = find(Detail::disconnected);
    assert(assoc.event_id < ip.event_id && ip.event_id < closed.event_id);
    assert(assoc.sdk_code == 201 && assoc.source == 1 && ip.source == 2);
    assert(assoc.occurred_us == 150000 && assoc.identity.connected.session_id == firstSession);
    assert(metric(assoc, 1) == uint64_t(int64_t(-40)));
    assert(!strcmp(diagnostics::sdkSymbol(assoc), "WIFI_REASON_NO_AP_FOUND"));
    assert(!strcmp(diagnostics::sdkSymbol(ip), "ARDUINO_EVENT_WIFI_STA_LOST_IP"));
    assert(sock < 0 && uint32_t(retryAt - nowMs) >= 500 && uint32_t(retryAt - nowMs) <= 1000 && stops == 1);
    auto h = diagnostics::snapshot(); assert(h.last_good_rssi_dbm.value == -40 && h.last_good_rssi_us.value == 100000);
    assert(h.identity.kind == protocol::IdentityKind::boot);
    pollAt(10000); h = diagnostics::snapshot(); assert(h.last_good_rssi_us.value == 100000);
    diagnostics::record(Detail::snapshot, 0, 0);
    assert(metric(find(Detail::snapshot), 2) == 9900000);
    WiFi.state = WL_CONNECTED; pollAt(10001);
    h = diagnostics::snapshot(); assert(bootId == firstBoot && guard.session != firstSession && h.reconnects == 1);
    assert(find(Detail::association_lost).identity.connected.session_id == firstSession);
    return 0;
  }
  if (mode == "ingress") {
    for (unsigned i = 0; i < 20; ++i) event(ARDUINO_EVENT_WIFI_STA_DISCONNECTED, int(i + 1));
    auto h = diagnostics::snapshot(); assert(h.ingress_dropped == 4);
    diagnostics::poll(); assert(metric(find(Detail::ingress_overflow), 7) == 4);
    assert(replay() == 16 && loss.present);
    for (size_t i = 0; i < 15; ++i) assert(events[i].sdk_code == int(i + 2));
    assert(events[15].detail == Detail::ingress_overflow);
    // Reuse slots across both indexes wrapping the physical array.
    for (unsigned i = 0; i < 100; ++i) { event(ARDUINO_EVENT_WIFI_STA_LOST_IP); diagnostics::poll(); }
    assert(diagnostics::snapshot().ingress_dropped == 4 && replay() == 16);
    return 0;
  }
  if (mode == "sampling") {
    const int reads=WiFi.reads, heaps=heapReads;
    for(nowMs=101;nowMs<1100;++nowMs) {
      if(nowMs==500)event(ARDUINO_EVENT_WIFI_STA_LOST_IP);
      diagnostics::poll();
    }
    assert(WiFi.reads==reads && heapReads==heaps);
    assert(find(Detail::ip_lost).occurred_us==500000);
    diagnostics::poll();assert(WiFi.reads==reads+1 && heapReads>heaps);
    nowMs=1;diagnostics::poll();assert(WiFi.reads==reads+2);return 0;
  }
  if (mode == "rssi") {
    auto h = diagnostics::snapshot(); assert(h.last_good_rssi_dbm.value == -40);
    for (int value : {0, 1, -128, 999}) {
      nowMs+=1000; WiFi.rssi = value; diagnostics::poll(); assert(diagnostics::snapshot().last_good_rssi_dbm.value == -40);
    }
    nowMs+=1000; WiFi.rssi = -127; diagnostics::poll(); assert(diagnostics::snapshot().last_good_rssi_dbm.value == -127); return 0;
  }
  if (mode == "callback-isr") {
    const auto before = diagnostics::snapshot();
    isr = true; event(ARDUINO_EVENT_WIFI_STA_DISCONNECTED, 201); isr = false; diagnostics::poll();
    assert(diagnostics::snapshot().retained_events == before.retained_events); return 0;
  }
  if (mode == "counter") {
    droppedFrames = UINT32_MAX; diagnosticDroppedFrames = uint64_t(INT64_MAX) - 1;
    noteDrop(); assert(droppedFrames == 0 && diagnostics::snapshot().dropped == uint64_t(INT64_MAX));
    noteDrop(); assert(droppedFrames == 1 && diagnostics::snapshot().dropped == uint64_t(INT64_MAX));
    deliveryStats.capacity=deliveryStats.coalesced=deliveryStats.invalid_metadata=UINT64_MAX;
    noteDrop(false);noteDrop(false,DropReason::coalesced);noteDrop(false,DropReason::invalid_metadata);
    assert(deliveryStats.capacity==UINT64_MAX && deliveryStats.coalesced==UINT64_MAX && deliveryStats.invalid_metadata==UINT64_MAX);return 0;
  }
  if (mode == "queue") {
#ifndef RRV2_NETWORK_TX_QUEUE_VERSION
    constexpr bool messageQueue = false;
#else
#define T09A_QUEUE_TEXT_INNER(value) #value
#define T09A_QUEUE_TEXT(value) T09A_QUEUE_TEXT_INNER(value)
    constexpr char queueVersion[] = T09A_QUEUE_TEXT(RRV2_NETWORK_TX_QUEUE_VERSION);
    static_assert(sizeof(queueVersion)==2 && (queueVersion[0]=='0' || queueVersion[0]=='1'),
                  "queue fixture requires exact version 0 or 1");
    constexpr bool messageQueue = queueVersion[0]=='1';
#undef T09A_QUEUE_TEXT
#undef T09A_QUEUE_TEXT_INNER
#endif
    sendError = EAGAIN; guard.welcomed = true;
    uint8_t payload[2000] = {};
    for (int i = 0; i < 5; ++i) queue(fleet::TOF, payload, sizeof(payload));
    const auto h = diagnostics::snapshot();
    // Only complete unsent same-stream records are replaced. The first drop
    // event still describes its original one-drop observation, not final totals.
    const uint32_t expectedBytes = messageQueue ? 2026 : 8104;
    const uint32_t expectedDrops = messageQueue ? 4 : 1;
    assert(h.queue_bytes == expectedBytes && h.queue_high_water >= h.queue_bytes &&
           h.dropped == expectedDrops && droppedFrames == expectedDrops);
    assert(fleetDeliveryStats().coalesced==4 && fleetDeliveryStats().capacity==0);
    for(size_t i=0,n=replay();i<n;++i)assert(events[i].detail!=Detail::queue_drop);
    uint8_t oversized[fleet::MAX_PAYLOAD]={};
    assert(!queue(fleet::TOF,oversized,sizeof(oversized)));
    assert(fleetDeliveryStats().capacity==1);
    const Event dropped = find(Detail::queue_drop);
    assert(metric(dropped, 7) == 5 && metric(dropped, 5) == expectedBytes);
    fleetStopSession();
    assert(!diagnostics::snapshot().queue_bytes && diagnostics::snapshot().queue_high_water == h.queue_high_water);
    return 0;
  }
  if (mode == "recv" || mode == "send" || mode == "peer") {
    if (mode == "recv") recvError = ECONNRESET;
    if (mode == "send") { sendError = EPIPE; fleetSendLog("payload must never be diagnosed"); guard.welcomed = true; fleetSendLog("secret raw packet"); }
    if (mode == "peer") eof = true;
    pollAt(200);
    const Event e = find(mode == "recv" ? Detail::receive_error : mode == "send" ? Detail::send_error : Detail::peer_closed);
    assert(e.identity.connected.session_id == firstSession && sock < 0 && uint32_t(retryAt - nowMs) >= 500 && uint32_t(retryAt - nowMs) <= 1000 && stops == 1);
    if (mode != "peer") assert(e.source == 3 && e.sdk_code == (mode == "recv" ? ECONNRESET : EPIPE));
    return 0;
  }
  if (mode == "auth" || mode == "framing" || mode == "policy") {
    if (mode == "policy") {
      fleet_contract::Frame frame = {}; frame.version = 1; frame.robot_id = guard.id + 1;
      assert(!queueFrame(frame));
    } else {
      std::vector<uint8_t> bytes(fleet::HEADER_SIZE + fleet::commandSize(fleet::WELCOME));
      fleet::header(bytes.data(), fleet::COMMAND, fleet::commandSize(fleet::WELCOME), guard.id, guard.session, 1, nowMs);
      bytes[fleet::HEADER_SIZE] = fleet::WELCOME;
      memcpy(bytes.data() + fleet::HEADER_SIZE + fleet::tokenOffset(fleet::WELCOME), RRV2_FLEET_TOKEN, 32);
      if (mode == "auth") bytes.back() = 'x'; else bytes[0] = 0;
      incoming.insert(incoming.end(), bytes.begin(), bytes.end()); pollAt(200);
    }
    const auto &e = find(mode == "auth" ? Detail::authentication_rejected : mode == "framing" ? Detail::framing_rejected : Detail::policy_rejected);
    assert(e.source == 0 && e.reason == 4);
    assert(mode == "auth" ? sock >= 0 && !guard.welcomed : sock < 0);
    return 0;
  }
  if (mode == "send-stall") {
    guard.welcomed = true; sendError = EAGAIN; fleetSendLog(std::string(1500, 'q').c_str());
    pollAt(100 + sendMs); assert(sock >= 0); pollAt(101 + sendMs); assert(sock < 0);
    assert(find(Detail::send_stall).reason == 3 && uint32_t(retryAt - nowMs) >= 500 && uint32_t(retryAt - nowMs) <= 1000); return 0;
  }
  if (mode == "deadlines") {
    pollAt(100 + handshakeMs); assert(sock >= 0); pollAt(101 + handshakeMs); assert(sock < 0);
    assert(find(Detail::welcome_timeout).reason == 3 && uint32_t(retryAt - nowMs) >= 500 && uint32_t(retryAt - nowMs) <= 1000);
    const uint32_t due = retryAt;
    pollAt(due - 1); assert(sock < 0); pollAt(due); assert(sock >= 0);
    return 0;
  }
  if (mode == "redaction") {
    event(ARDUINO_EVENT_WIFI_STA_DISCONNECTED, 255); diagnostics::poll(); replay();
    const std::string bytes(reinterpret_cast<char*>(events), sizeof(events));
    assert(bytes.find("SECRET_") == std::string::npos && bytes.find("00000000000000000000000000000000") == std::string::npos);
    assert(!strcmp(diagnostics::sdkSymbol(find(Detail::association_lost)), "UNKNOWN"));
    assert(sizeof(Event) <= 432 && sizeof(events) <= 6912);
    return 0;
  }
  assert(mode == "symbols");
  Event e = {}; e.source = 1; e.detail = Detail::association_lost; e.sdk_code = 15;
  assert(!strcmp(diagnostics::sdkSymbol(e), "WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT"));
  e.source = 3; e.sdk_code = EPIPE; assert(!strcmp(diagnostics::sdkSymbol(e), "EPIPE"));
  e.sdk_code = 999999; assert(!strcmp(diagnostics::sdkSymbol(e), "UNKNOWN"));
  return 0;
}
