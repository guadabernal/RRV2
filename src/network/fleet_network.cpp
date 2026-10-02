#include "fleet_network.h"
#include "network/diagnostics.h"
#include "network/reconnect.h"
#include "network/tx_queue.h"
#include "network/diagnostic_log.h"
#include "fleet_config.h"
#include "fleet_wire.h"
#include "protocol/session.h"
#include <esp_timer.h>
#include <Arduino.h>
#include <ArduinoOTA.h>
#include <WiFi.h>
#include <lwip/sockets.h>
#include <fcntl.h>
#include <errno.h>
// Arduino defines DISABLED as a macro, which collides with fleet::DISABLED below.
#ifdef DISABLED
#undef DISABLED
#endif

namespace {
int sock = -1;
protocol::Result (*transportRetired)() = nullptr;
bool retirementBound=false, retirementFault=false, retirementCallback=false, networkBegun=false;
bool connecting = false, enabled = false, otaStarted = false, updating = false;
uint32_t retryAt = 0, connectionAt = 0, txSeq = 0, lastStateAt = 0, sendProgressAt = 0, lastFlushAt = 0, extraCaps = 0;
uint32_t handshakeAt = 0, lastPeerAt = 0, observedRxSeq = 0;
uint32_t connectBudgetMs = fleet_deadlines::connect_ms, handshakeBudgetMs = fleet_deadlines::handshake_ms;
bool observedRx = false;
fleet_retry::Backoff radioBackoff, tcpBackoff;
enum class RadioPhase { attempt, waiting, online };
RadioPhase radioPhase = RadioPhase::attempt;
uint32_t radioAt = 0, radioRetryAt = 0;
bool tcpProven = false;
void scheduleTcp() { retryAt = millis() + tcpBackoff.next(esp_random()); }
bool flushNow = false;   // an ACK is waiting; do not hold it for the flush cadence
bool sensorsWanted = false;   // host asked for the sensors (SENSORS command); cleared with the session
fleet::CommandGuard guard;
char idText[17], hostname[24];
uint8_t tx[8192], rx[protocol::kMaximumReceiveCapacity];
fleet_tx::Queue outgoing(tx);
uint64_t diagnosticCursor = 0;
uint32_t diagnosticAt = 0;
protocol::FeatureHooks features;
protocol::Result (*controlFeature)(const protocol::FeatureRequest &, protocol::FeatureReplyBuffer &) = protocol::unsupported;
uint64_t bootId = 0;
uint64_t connectionSerial = 0, connectionGeneration = 0;
bool authenticated = false, stopped = true, deferred = false;
protocol::OwnedDisposition actions;
protocol::OwnedReplies replies;
size_t actionAt = 0;
bool actionsPending = false, drainBarrier = false;
protocol::Mode sessionMode = protocol::Mode::legacy;
enum class Legacy { none, hello, command };
Legacy pendingLegacy = Legacy::none;
uint8_t legacyCommand[protocol::kLegacyReceiveCapacity];
size_t legacySize = 0;
uint8_t sealedPayload[fleet::MAX_PAYLOAD];
size_t sealedSize = 0;
bool authenticate(const fleet_contract::Frame &f) {
  protocol::Optional<size_t> field;
  return protocol::credentialField(f, field) && (field.present ?
    memcmp(f.payload + field.value, RRV2_FLEET_TOKEN, 32) == 0 : authenticated);
}
bool seal(const fleet_contract::Frame &f, fleet_contract::Frame &out) {
  protocol::Optional<size_t> field;
  if (!protocol::credentialField(f, field)) return false;
  out = f;
  if (field.present) {
    memcpy(sealedPayload, f.payload, f.size);
    memcpy(sealedPayload + field.value, RRV2_FLEET_TOKEN, 32);
    out.payload = sealedPayload; sealedSize = f.size;
  }
  return true;
}
protocol::SessionPolicy policy({authenticate, seal});
uint32_t capabilities() {
  return (RRV2_HAS_MOTORS ? fleet::MOTORS : 0) |
    (RRV2_HAS_ENCODERS ? fleet::ENCODERS : 0) |
    (RRV2_HAS_TOF ? fleet::TOF_SENSOR : 0) | fleet_contract::KEEPALIVE_CAPABILITY | extraCaps;
}
bool context(protocol::ProtocolContext &out) {
  protocol::IdentityValue id = {}; id.kind = protocol::IdentityKind::connected;
  id.connected = {guard.id, bootId, guard.session};
  return protocol::makeContext(id, authenticated, stopped, esp_timer_get_time(),
    capabilities(), features, out).ok();
}
// Before a session exists, read only the bounded projection, without inventing
// a connected identity. A malformed owner result fails closed, never falls back.
bool connectBudget() {
  protocol::PolicyConfig config = {};
  connectBudgetMs = fleet_deadlines::connect_ms;
  if (!features.read_config(config)) return true;
  if (!protocol::valid(config) || config.robot_id != guard.id) return false;
  connectBudgetMs = config.connect_timeout_ms;
  return true;
}
void socketOption(int level, int option, int value) {
  if (setsockopt(sock, level, option, &value, sizeof(value)) < 0)
    diagnostics::record(diagnostics::Detail::socket_error, 3, 8, errno);
}
void keepalive() {
  // Supplementary kernel probes never refresh application activity or motion.
  // Failure is diagnosed; application timers remain the decisive fallback.
  socketOption(SOL_SOCKET, SO_KEEPALIVE, 1);
#ifdef TCP_KEEPIDLE
  socketOption(IPPROTO_TCP, TCP_KEEPIDLE, 5); // lwIP seconds, not TCP_KEEPALIVE ms
#endif
#ifdef TCP_KEEPINTVL
  socketOption(IPPROTO_TCP, TCP_KEEPINTVL, 2);
#endif
#ifdef TCP_KEEPCNT
  socketOption(IPPROTO_TCP, TCP_KEEPCNT, 3);
#endif
}
size_t rxWant = 0;   // bytes of the current command packet (header + payload)
size_t txSize = 0, txSent = 0, rxSize = 0;
void (*driveMotors)(int, int, uint16_t) = nullptr;
void (*stopMotors)() = nullptr;
void (*driveSpeedCb)(int16_t, int16_t, uint16_t) = nullptr;
void (*configureCb)(const FleetSpeedConfig &) = nullptr;

uint32_t droppedFrames = 0;   // unchanged legacy frame-drop counter
uint64_t diagnosticDroppedFrames = 0;
void syncQueue() {
  txSent = outgoing.sent; txSize = outgoing.bytes() + txSent;
  diagnostics::queue(uint32_t(outgoing.bytes()), diagnosticDroppedFrames);
}
void noteDrop(bool report = true) {
  ++droppedFrames;
  if (diagnosticDroppedFrames < uint64_t(INT64_MAX)) ++diagnosticDroppedFrames;
  diagnostics::queue(uint32_t(txSize - txSent), diagnosticDroppedFrames, report);
}

void applyStop() { if (stopMotors) stopMotors(); stopped = true; }
protocol::Result dispatchControl(const protocol::FeatureRequest &request, protocol::FeatureReplyBuffer &out) {
  const auto result = controlFeature(request, out);
  stopped = false; // owner may have changed output; next loop supplies fresh evidence
  return result;
}
void disconnect(diagnostics::Detail detail = diagnostics::Detail::disconnected,
                uint8_t source = 0, uint8_t reason = 5, int32_t code = 0, bool ordinary = false) {
  const bool hadTransport = sock >= 0 || guard.welcomed;
  connectionGeneration = 0; // retire before callbacks can query a captured peer
  if (sock >= 0 || guard.welcomed) diagnostics::record(detail, source, reason, code);
  flushNow = false;
  const bool notify = ordinary && hadTransport && retirementBound && !retirementFault && !retirementCallback;
  if (stopMotors && hadTransport && !notify) applyStop();
  if (sock >= 0) close(sock);
  sock = -1; connecting = false; guard.welcomed = false; sensorsWanted = false;
  observedRx = false;
  outgoing.clear(); diagnosticCursor = 0; diagnosticAt = 0;
  txSize = txSent = rxSize = 0; rxWant = 0;
  diagnostics::session(0); diagnostics::queue(0, diagnosticDroppedFrames);
  policy.close(); authenticated = false; deferred = false; sessionMode = protocol::Mode::legacy;
  actions.clear(); replies.clear(); actionsPending = drainBarrier = false; actionAt = 0;
  pendingLegacy = Legacy::none; legacySize = 0;
  protocol::detail::erase(tx, sizeof(tx)); protocol::detail::erase(rx, sizeof(rx));
  protocol::detail::erase(legacyCommand, sizeof(legacyCommand));
  protocol::detail::erase(sealedPayload, sealedSize); sealedSize = 0;
  if (hadTransport) scheduleTcp();
  if(notify) {
    retirementCallback=true;const auto result=transportRetired();retirementCallback=false;
    if(!protocol::valid(result) || !result.ok() || retirementFault) {
      if(!protocol::valid(result))retirementFault=true;
      applyStop();
    }
  }
}

bool sessionDeadlines() {
  if (sock < 0) return false;
  const uint32_t now = millis();
  if (sessionMode == protocol::Mode::legacy && !guard.welcomed &&
      uint32_t(now - handshakeAt) > handshakeBudgetMs) {
    disconnect(diagnostics::Detail::welcome_timeout, 0, 3, 0, true); return false;
  }
  if ((guard.welcomed || sessionMode == protocol::Mode::active) &&
      uint32_t(now - lastPeerAt) > fleet_deadlines::peer_silence_ms) {
    disconnect(diagnostics::Detail::peer_timeout, 0, 3, 0, true); return false;
  }
  return true;
}

bool queueFrame(const fleet_contract::Frame &frame, uint64_t replay = 0) {
  if (sock < 0 || connecting) return false;
  if (frame.robot_id != guard.id || frame.session_id != guard.session ||
      frame.boot_id != (policy.version() == 1 ? 0 : bootId) || frame.version != policy.version() ||
      frame.size > fleet::MAX_PAYLOAD || (frame.size && !frame.payload)) {
    disconnect(diagnostics::Detail::policy_rejected, 0, 4); return false;
  }
  const bool empty = !outgoing.bytes();
  size_t dropped = 0;
  const bool admitted = outgoing.push(frame, replay, dropped);
  syncQueue();
  // Replay retries silently. It must not recursively record a drop event while
  // trying to deliver a prior drop event; its cursor advances only on completion.
  for(size_t i=0;i<dropped;++i) noteDrop(!replay);
  if (!replay && !admitted) noteDrop();
  if (!admitted && frame.kind!=fleet::STATE && frame.kind!=fleet::TOF &&
      frame.kind!=fleet::IMU && frame.kind!=fleet::LOG) {
    disconnect(diagnostics::Detail::policy_rejected, 0, 4); return false;
  }
  if (admitted && empty) sendProgressAt = millis();
  if (admitted && frame.kind == fleet::ACK) flushNow = true;
  return admitted;
}
bool queue(fleet::Type type, const uint8_t *data, size_t size, uint64_t replay = 0) {
  fleet_contract::Frame frame;
  frame.version = policy.version(); frame.kind = type; frame.robot_id = guard.id;
  frame.boot_id = frame.version == 1 ? 0 : bootId; frame.session_id = guard.session;
  frame.seq = 0; frame.uptime_ms = millis(); frame.payload = data; frame.size = size;
  return queueFrame(frame, replay);
}
void replayDiagnostics() {
  if (!guard.welcomed || actionsPending || deferred || outgoing.diagnostic() ||
      uint32_t(millis()-diagnosticAt)<250) return;
  diagnosticAt=millis();
  static diagnostics::Event event; diagnostics::Loss loss;
  const size_t count=diagnostics::replay(diagnosticCursor,&event,1,loss);
  if(!loss.present && !count) return;
  static diagnostics::Log log; log.size=0; log.good=true; log.text[0]=0;
  if(loss.present) log.loss(diagnostics::snapshot(),loss); else log.event(event);
  log.add(" delivery_dropped=%llu",(unsigned long long)diagnosticDroppedFrames);
  if(log.good) queue(fleet::LOG,reinterpret_cast<const uint8_t*>(log.text),log.size,
    loss.present?loss.last_id:event.event_id);
}
void legacyHello() {
  uint8_t hello[84] = {};
  fleet::put(hello, capabilities(), 4);
  snprintf(reinterpret_cast<char *>(hello + 36), 48, "RRV2 %s %s", __DATE__, __TIME__);
  queue(fleet::HELLO, hello, sizeof(hello));
}
void legacyReceive(const uint8_t *raw, size_t size) {
  const uint8_t *p = raw + fleet::HEADER_SIZE;
  // Recognize only the shared canonical layout after initial welcome. Guard
  // still authenticates identity/token and consumes the fresh sequence below.
  fleet_contract::Frame heartbeatFrame;
  const bool heartbeat = guard.welcomed && (capabilities() & fleet_contract::KEEPALIVE_CAPABILITY) &&
    policy.decode({raw, size}, heartbeatFrame).ok() && protocol::canonicalHeartbeat(heartbeatFrame);
  fleet::Result status = guard.check(raw, p, size - fleet::HEADER_SIZE, millis(),
    RRV2_FLEET_TOKEN, RRV2_HAS_MOTORS && !updating);
  if (status == fleet::OK) {
    if (p[0] == fleet::DRIVE) { driveMotors(int8_t(p[1]), int8_t(p[2]), fleet::get(p + 3, 2)); stopped = false; }
    else if (p[0] == fleet::DRIVE_SPEED) {
      if (driveSpeedCb) { driveSpeedCb(int16_t(fleet::get(p + 1, 2)), int16_t(fleet::get(p + 3, 2)), fleet::get(p + 5, 2)); stopped = false; }
      else status = fleet::DISABLED;
    } else if (p[0] == fleet::CONFIG) {
      fleet::SpeedConfig c; fleet::decodeConfig(p, c);
      FleetSpeedConfig fc = {{c.motorSign[0], c.motorSign[1]}, {c.encSign[0], c.encSign[1]}, c.kff, c.kp, c.ki, c.minPwm};
      if (configureCb) { configureCb(fc); stopped = false; }
    } else if (p[0] == fleet::SENSORS) sensorsWanted = p[1] != 0;
    else if (!heartbeat) applyStop();
  } else {
    diagnostics::record(status == fleet::UNAUTHORIZED ? diagnostics::Detail::authentication_rejected : diagnostics::Detail::policy_rejected, 0, 4);
    applyStop();
  }
  uint8_t ack[5]; memcpy(ack, raw + 18, 4); ack[4] = status;
  queue(fleet::ACK, ack, sizeof(ack));
}
void resumeLegacy() {
  const Legacy next = pendingLegacy; pendingLegacy = Legacy::none;
  if (next == Legacy::hello) legacyHello();
  else if (next == Legacy::command) legacyReceive(legacyCommand, legacySize);
  protocol::detail::erase(legacyCommand, legacySize); legacySize = 0;
}
void finishLegacy(bool dispatch) {
  if (deferred) return;
  if (dispatch) resumeLegacy();
  else {
    pendingLegacy = Legacy::none;
    protocol::detail::erase(legacyCommand, legacySize); legacySize = 0;
  }
}
bool current(const protocol::FeatureEvent &event) {
  protocol::Identity id = {};
  switch (event.kind) {
    case protocol::FeatureKind::command: id = event.command.meta.identity; break;
    case protocol::FeatureKind::config: id = event.config.meta.identity; break;
    case protocol::FeatureKind::reservation: id = event.reservation.meta.identity; break;
    case protocol::FeatureKind::sample:
      if (event.sample.stamp.identity.kind != protocol::IdentityKind::connected) return false;
      id = event.sample.stamp.identity.connected; break;
    case protocol::FeatureKind::diagnostic:
      if (event.diagnostic.identity.kind != protocol::IdentityKind::connected) return false;
      id = event.diagnostic.identity.connected; break;
    default: return false;
  }
  return authenticated && id.robot_id == guard.id && id.boot_id == bootId && id.session_id == guard.session;
}
void executeActions() {
  while (actionsPending && sock >= 0) {
    if (drainBarrier && txSize != txSent) { flushNow = true; return; }
    drainBarrier = false;
    const auto &d = actions.view();
    if (actionAt == d.count) {
      const bool legacy = d.dispatch_legacy, closed = d.mode == protocol::Mode::closed;
      actions.clear(); actionsPending = false;
      if (closed) { disconnect(diagnostics::Detail::policy_rejected, 0, 4); return; }
      finishLegacy(legacy);
      return;
    }
    const auto &a = d.actions[actionAt++];
    if ((a.kind == protocol::ActionKind::set_version || a.kind == protocol::ActionKind::resume_start) && txSize != txSent) {
      --actionAt; drainBarrier = true; flushNow = true; return;
    }
    switch (a.kind) {
      case protocol::ActionKind::send:
        if (!queueFrame(*a.frame)) { if (sock >= 0) disconnect(diagnostics::Detail::policy_rejected, 0, 4); return; }
        drainBarrier = true; break;
      case protocol::ActionKind::stop: applyStop(); break;
      case protocol::ActionKind::defer_start: deferred = true; break;
      case protocol::ActionKind::resume_start: deferred = false; resumeLegacy(); break;
      case protocol::ActionKind::set_version:
        if (!authenticated || !policy.select_version(*a.frame).ok()) { disconnect(diagnostics::Detail::policy_rejected, 0, 4); return; } break;
      case protocol::ActionKind::deliver: {
        if (!current(*a.event)) { disconnect(diagnostics::Detail::policy_rejected, 0, 4); return; }
        const auto result = features.received(*a.event);
        if (!protocol::valid(result) || !result.ok()) { disconnect(diagnostics::Detail::policy_rejected, 0, 4); return; } break;
      }
      case protocol::ActionKind::close: disconnect(diagnostics::Detail::policy_rejected, 0, 4); return;
      default: disconnect(diagnostics::Detail::policy_rejected, 0, 4); return;
    }
  }
}
void admit(const protocol::Disposition &d) {
  // The default empty disposition needs no 9KB clear/copy on every poll.
  if (!d.count && !d.used_bytes && d.mode <= protocol::Mode::closed) {
    sessionMode = d.mode;
    if (d.mode == protocol::Mode::closed) disconnect(diagnostics::Detail::policy_rejected, 0, 4);
    else finishLegacy(d.dispatch_legacy);
    return;
  }
  if (actionsPending || !actions.admit(d)) { disconnect(diagnostics::Detail::policy_rejected, 0, 4); return; }
  sessionMode = d.mode; actionsPending = true; actionAt = 0; executeActions();
}
bool tickPolicy() {
  protocol::ProtocolContext ctx;
  if (!context(ctx)) { disconnect(diagnostics::Detail::policy_rejected, 0, 4); return false; }
  const auto update = policy.tick(ctx);
  if (actionsPending) {
    // A timeout must run before a drained batch can select/resume a version.
    // A second batch may neither replace nor resume the owned first batch.
    if (update.mode >= protocol::Mode::closed || update.count || update.used_bytes) {
      disconnect(diagnostics::Detail::policy_rejected, 0, 4); return false;
    }
    sessionMode = update.mode;
  } else admit(update);
  return sock >= 0;
}

void measurement(uint8_t kind, const uint8_t *data, size_t size, const protocol::SampleStamp *stamp) {
  if (policy.version() == 1) { queue(fleet::Type(kind), data, size); return; }
  fleet_contract::Frame frame;
  if (!stamp || !protocol::valid(*stamp) || !policy.encode_measurement(kind, {data, size}, *stamp, frame).ok()) { noteDrop(); return; }
  queueFrame(frame); // copy the complete stamp/payload before owner storage is reused
}

wifi_power_t txPowerFor(int dbm) {   // the largest driver step that does not exceed the requested power
  static const struct { int dbm; wifi_power_t level; } steps[] = {
    {19, WIFI_POWER_19dBm}, {18, WIFI_POWER_18_5dBm}, {17, WIFI_POWER_17dBm}, {15, WIFI_POWER_15dBm},
    {13, WIFI_POWER_13dBm}, {11, WIFI_POWER_11dBm}, {8, WIFI_POWER_8_5dBm}, {7, WIFI_POWER_7dBm},
    {5, WIFI_POWER_5dBm}, {2, WIFI_POWER_2dBm}};
  if (dbm >= 19) return dbm > 19 ? WIFI_POWER_19_5dBm : WIFI_POWER_19dBm;
  for (auto &s : steps) if (dbm >= s.dbm) return s.level;
  return WIFI_POWER_MINUS_1dBm;
}

void connected() {
  if (connectionSerial == UINT64_MAX) {
    disconnect(diagnostics::Detail::policy_rejected, 0, 4); return;
  }
  connectionGeneration = ++connectionSerial;
  connecting = false;
  handshakeAt = lastPeerAt = millis(); observedRx = false;
  const uint32_t previous = guard.session;
  guard.session = esp_random();
  if (!guard.session || guard.session == previous) {
    guard.session = previous + 1;
    if (!guard.session) guard.session = 1;
  }
  tcpProven = false;
  diagnostics::session(guard.session);
  diagnostics::record(diagnostics::Detail::tcp_connected, 0, 6);
  guard.lastSeq = 0; guard.welcomed = false; txSeq = 0;
  authenticated = false; deferred = false; pendingLegacy = Legacy::hello;
  protocol::ProtocolContext ctx;
  if (!context(ctx)) { disconnect(diagnostics::Detail::policy_rejected, 0, 4); return; }
  handshakeBudgetMs = ctx.connect_timeout_ms;
  admit(policy.begin(ctx));
}

void receive() {
  for (int packet = 0; packet < 4 && sock >= 0 && !actionsPending; ++packet) {
    const size_t capacity = policy.receive_capacity();
    if (capacity < fleet::HEADER_SIZE || capacity > sizeof(rx)) { disconnect(diagnostics::Detail::policy_rejected, 0, 4); return; }
    const size_t want = rxSize < fleet::HEADER_SIZE ? fleet::HEADER_SIZE : rxWant;
    if (want > capacity || want < rxSize) { disconnect(diagnostics::Detail::policy_rejected, 0, 4); return; }
    int n = recv(sock, rx + rxSize, want - rxSize, MSG_DONTWAIT);
    if (n == 0) { disconnect(diagnostics::Detail::peer_closed, 0, 5, 0, true); return; }
    if (n < 0) { if (errno != EAGAIN && errno != EWOULDBLOCK) disconnect(diagnostics::Detail::receive_error, 3, 8, errno, true); return; }
    rxSize += n;
    if (rxSize < fleet::HEADER_SIZE) return;
    uint16_t header = 0;
    if (!policy.header_size({rx, fleet::HEADER_SIZE}, header).ok() ||
        header < fleet::HEADER_SIZE || header > fleet_contract::V2_HEADER) { disconnect(diagnostics::Detail::framing_rejected, 0, 4); return; }
    rxWant = header + fleet::get(rx + 4, 2);
    if (rxWant > capacity || rxWant < header) { disconnect(diagnostics::Detail::framing_rejected, 0, 4); return; }
    if (rxSize < rxWant) continue;
    fleet_contract::Frame frame;
    if (!policy.decode({rx, rxSize}, frame).ok()) { disconnect(diagnostics::Detail::framing_rejected, 0, 4); return; }
    const bool legacy = frame.version == 1 && frame.kind == fleet::COMMAND &&
      (frame.size == fleet::COMMAND_SIZE || frame.size == fleet::SPEED_SIZE || frame.size == fleet::CONFIG_SIZE);
    if (legacy) {
      auto trial = guard;
      if (trial.check(rx, frame.payload, frame.size, millis(), RRV2_FLEET_TOKEN,
                      RRV2_HAS_MOTORS && !updating) != fleet::OK) {
        legacyReceive(rx, rxSize); // unchanged Guard mutation, STOP and error ACK
        protocol::detail::erase(rx, rxSize); rxSize = rxWant = 0; continue;
      }
    }
    if (frame.robot_id != guard.id || frame.session_id != guard.session ||
        (frame.version != 1 && frame.boot_id != bootId) || !policy.authenticate(frame)) { disconnect(diagnostics::Detail::authentication_rejected, 0, 4); return; }
    authenticated = true;
    // Complete authenticated current-identity traffic proves transport activity.
    // Domain rejection still proves a live peer; replay, fragments and failed
    // legacy guards do not. Leave acceptance/STOP/ACK behavior to the policy.
    if (!observedRx || fleet::newer(frame.seq, observedRxSeq)) {
      observedRx = true; observedRxSeq = frame.seq; lastPeerAt = millis();
    }
    if (legacy && !deferred) {
      memcpy(legacyCommand, rx, rxSize); legacySize = rxSize; pendingLegacy = Legacy::command;
    }
    protocol::ProtocolContext ctx;
    if (!context(ctx)) { disconnect(diagnostics::Detail::policy_rejected, 0, 4); return; }
    admit(policy.received(ctx, frame));
    protocol::detail::erase(rx, rxSize); rxSize = rxWant = 0;
  }
}

}  // namespace

protocol::Result fleetBindTransportRetirement(protocol::Result (*retire)()) {
  if(retirementBound || networkBegun){retirementFault=true;return {protocol::Code::conflict};}
  retirementBound=true;
  if(!retire){retirementFault=true;return {protocol::Code::invalid};}
  transportRetired=retire;return {protocol::Code::ok};
}

void fleetBegin(void (*drive)(int, int, uint16_t), void (*stop)(),
                void (*driveSpeed)(int16_t, int16_t, uint16_t), void (*configure)(const FleetSpeedConfig &)) {
  fleetBegin(drive, stop, driveSpeed, configure, protocol::FeatureHooks{});
}
void fleetBegin(void (*drive)(int, int, uint16_t), void (*stop)(),
                void (*driveSpeed)(int16_t, int16_t, uint16_t), void (*configure)(const FleetSpeedConfig &),
                const protocol::FeatureHooks &hooks) {
  fleetBegin(drive, stop, driveSpeed, configure, hooks, nullptr);
}
void fleetBegin(void (*drive)(int, int, uint16_t), void (*stop)(),
                void (*driveSpeed)(int16_t, int16_t, uint16_t), void (*configure)(const FleetSpeedConfig &),
                const protocol::FeatureHooks &hooks, bool (*configurePolicy)(protocol::SessionPolicy &)) {
  if(retirementCallback){retirementFault=true;applyStop();return;}
  networkBegun=true;
  driveMotors = drive; stopMotors = stop; driveSpeedCb = driveSpeed; configureCb = configure;
  features = hooks;
  if (!protocol::valid(features)) { enabled = false; return; }
  controlFeature = features.control; features.control = dispatchControl;
  if (!policy.bind_features(features)) { enabled = false; return; }
  if (configurePolicy && !configurePolicy(policy)) { enabled = false; return; }
  if (!bootId) { bootId = (uint64_t(esp_random()) << 32) | esp_random(); if (!bootId) bootId = 1; }
  guard.id = ESP.getEfuseMac();
  diagnostics::start(bootId, guard.id);
  snprintf(idText, sizeof(idText), "%012llx", (unsigned long long)guard.id);
  snprintf(hostname, sizeof(hostname), "rrv2-%s", idText);
  bool tokenOk = strlen(RRV2_FLEET_TOKEN) == 32;
  for (const char *c = RRV2_FLEET_TOKEN; *c; ++c) tokenOk = tokenOk && isxdigit(*c);
  enabled = strlen(RRV2_WIFI_SSID) && tokenOk;
  if (!enabled) return;
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setHostname(hostname);
  WiFi.setSleep(RRV2_WIFI_MODEM_SLEEP ? WIFI_PS_MIN_MODEM : WIFI_PS_NONE);
  // Pinned Arduino 2.0.17 has one unconditional first_connect subattempt.
  // It shares this total window; no callback extends it. Recurring retries
  // belong only to the loop below, with the SDK recurring owner disabled.
  WiFi.setAutoReconnect(false);
  radioBackoff.reset(); tcpBackoff.reset();
  radioPhase = RadioPhase::attempt; radioAt = millis(); retryAt = radioAt;
  WiFi.begin(RRV2_WIFI_SSID, RRV2_WIFI_PASSWORD);
  WiFi.setTxPower(txPowerFor(RRV2_WIFI_TX_DBM));   // after begin(): the driver must be running
  // Empty passwords disable OTA. No unauthenticated updater is opened.
  if (strlen(RRV2_OTA_PASSWORD) >= 12) {
    ArduinoOTA.setHostname(hostname);
    ArduinoOTA.setPassword(RRV2_OTA_PASSWORD);
    ArduinoOTA.onStart([]() { updating = true; applyStop(); disconnect(); });
    ArduinoOTA.onEnd([]() { applyStop(); });
    ArduinoOTA.onError([](ota_error_t) { applyStop(); updating = false; });
  }
}

namespace {
bool radioReady(uint32_t now) {
  if (WiFi.status() == WL_CONNECTED && (radioPhase == RadioPhase::online ||
      (radioPhase == RadioPhase::attempt && uint32_t(now - radioAt) < fleet_retry::radio_attempt_ms))) {
    // Pinned SDK sets WL_CONNECTED only on GOT_IP. A late completion cannot
    // revive an expired/cancelled attempt or erase its failure exponent.
    if (radioPhase != RadioPhase::online) {
      radioPhase = RadioPhase::online; radioBackoff.reset();
      // IP restoration permits an immediate TCP attempt, but does not reset
      // its failure exponent. Only successful session activation does that.
      if (sock < 0) retryAt = now;
    }
    return true;
  }
  if (sock >= 0) disconnect(diagnostics::Detail::disconnected, 0, 5, 0, true); // retire before radio operation
  if (otaStarted) { ArduinoOTA.end(); otaStarted = false; }
  if (radioPhase == RadioPhase::online) {
    radioPhase = RadioPhase::attempt; radioAt = now;
    // Bound DHCP recovery or the SDK's one bootstrap retry after link loss.
    // No additional application begin overlaps that recovery window.
  }
  if (radioPhase == RadioPhase::attempt) {
    if (uint32_t(now - radioAt) < fleet_retry::radio_attempt_ms) return false;
    if (!WiFi.disconnect(false, false))
      diagnostics::record(diagnostics::Detail::radio_cancel_failed, 1, 8);
    diagnostics::record(diagnostics::Detail::radio_timeout, 1, 3);
    radioPhase = RadioPhase::waiting;
    radioRetryAt = now + radioBackoff.next(esp_random());
  } else if (fleet_retry::due(now, radioRetryAt)) {
    // Cancel again before begin: a late SDK bootstrap subattempt must not
    // overlap the next app attempt. Failure leaves us waiting, never begin.
    if (WiFi.disconnect(false, false)) {
      radioPhase = RadioPhase::attempt; radioAt = now;
      WiFi.begin(RRV2_WIFI_SSID, RRV2_WIFI_PASSWORD);
      WiFi.setTxPower(txPowerFor(RRV2_WIFI_TX_DBM));
    } else {
      diagnostics::record(diagnostics::Detail::radio_cancel_failed, 1, 8);
      radioRetryAt = now + radioBackoff.next(esp_random());
    }
  }
  return false;
}
void proveTcp() {
  if (!tcpProven && sock >= 0 && authenticated && !deferred && !actionsPending &&
      ((sessionMode == protocol::Mode::legacy && guard.welcomed) ||
       (sessionMode == protocol::Mode::active && policy.version() == 2))) {
    tcpBackoff.reset(); tcpProven = true;
  }
}
}

void fleetPoll(int32_t left, int32_t right, int8_t pwmLeft, int8_t pwmRight,
               bool sensorOnline, bool streaming, uint32_t tofSeq) {
  if(retirementCallback){retirementFault=true;applyStop();return;}
  diagnostics::poll();
  if (!enabled) return;
  stopped = !pwmLeft && !pwmRight;
  uint32_t now = millis();
  if (!radioReady(now)) return;
  if (!otaStarted && strlen(RRV2_OTA_PASSWORD) >= 12) { ArduinoOTA.begin(); otaStarted = true; }
  if (otaStarted) ArduinoOTA.handle();
  if (updating) return;
  if (sock < 0) {
    if (!fleet_retry::due(now, retryAt)) return;
    sockaddr_in address = {};
    address.sin_family = AF_INET; address.sin_port = htons(RRV2_SERVER_PORT);
    if (inet_pton(AF_INET, RRV2_SERVER_IP, &address.sin_addr) != 1) { scheduleTcp(); return; }
    if (!connectBudget()) {
      diagnostics::record(diagnostics::Detail::policy_rejected, 0, 4);
      scheduleTcp(); return;
    }
    diagnostics::record(diagnostics::Detail::connect_attempt, 0, 1);
    sock = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (sock < 0) { diagnostics::record(diagnostics::Detail::socket_error, 3, 8, errno); scheduleTcp(); return; }
    if (fcntl(sock, F_SETFL, O_NONBLOCK) < 0) diagnostics::record(diagnostics::Detail::socket_error, 3, 8, errno);
    int one = 1;
    if (setsockopt(sock, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one)) < 0) diagnostics::record(diagnostics::Detail::socket_error, 3, 8, errno);
    keepalive();
    connectionAt = millis();
    int status = connect(sock, reinterpret_cast<sockaddr *>(&address), sizeof(address));
    if (status == 0) connected();
    else if (errno == EINPROGRESS) connecting = true;
    else { disconnect(diagnostics::Detail::connect_error, 3, 8, errno, true); return; }
  }
  if (connecting) {
    if (uint32_t(millis() - connectionAt) > connectBudgetMs) { disconnect(diagnostics::Detail::connect_timeout, 0, 3, 0, true); return; }
    fd_set writable; FD_ZERO(&writable); FD_SET(sock, &writable);
    timeval timeout = {};
    const int ready = select(sock + 1, nullptr, &writable, nullptr, &timeout);
    if (ready < 0) diagnostics::record(diagnostics::Detail::connect_error, 3, 8, errno);
    if (ready > 0) {
      int error = 0; socklen_t size = sizeof(error);
      const int result = getsockopt(sock, SOL_SOCKET, SO_ERROR, &error, &size);
      if (result < 0 || error) { disconnect(diagnostics::Detail::connect_error, 3, 8, result < 0 ? errno : error, true); return; }
      connected();
    } else return;
  }
  // Enforce total phase budgets before admitting a late WELCOME or resuming
  // a previously blocked negotiation. Readable data cannot revive an expiry.
  if (!sessionDeadlines() || !tickPolicy()) return;
  executeActions();
  if (!sessionDeadlines()) return;
  if (!actionsPending) receive();
  if (!sessionDeadlines()) return;
  proveTcp();
  now = millis();
  if (!actionsPending && !deferred && guard.welcomed && now - lastStateAt >= 50) {
    lastStateAt = now;
    uint8_t state[20] = {};
    fleet::put(state, uint32_t(left), 4); fleet::put(state + 4, uint32_t(right), 4);
    state[8] = pwmLeft; state[9] = pwmRight; state[10] = int8_t(WiFi.RSSI());
    state[11] = (sensorOnline ? 1 : 0) | (streaming ? 2 : 0);
    fleet::put(state + 12, ESP.getFreeHeap(), 4); fleet::put(state + 16, tofSeq, 4);
    protocol::StateSample sample = {};
    if (policy.version() != 1) {
      const auto result = features.capture_state(sample);
      if (!protocol::valid(result) || !result.ok() || !protocol::valid(sample) ||
          sample.pwm_left < -100 || sample.pwm_left > 100 || sample.pwm_right < -100 || sample.pwm_right > 100) {
        noteDrop();
      } else {
        fleet::put(state, uint32_t(sample.encoder_left), 4); fleet::put(state + 4, uint32_t(sample.encoder_right), 4);
        state[8] = int8_t(sample.pwm_left); state[9] = int8_t(sample.pwm_right);
        measurement(fleet::STATE, state, sizeof(state), &sample.stamp);
      }
    } else measurement(fleet::STATE, state, sizeof(state), nullptr);
  }
  if (sock < 0) return;
  replayDiagnostics();
  if (txSize > txSent) {
    now = millis();
    // Check even when coalescing suppresses a send; appending frames, ACKs or
    // socket writability never renew this timer. Only positive send progress does.
    if (uint32_t(now - sendProgressAt) > fleet_deadlines::send_progress_ms) { disconnect(diagnostics::Detail::send_stall, 0, 3, 0, true); return; }
    // Batch work on the flush cadence; TCP/radio segmentation is owned by the stack.
    if (!flushNow && now - lastFlushAt < RRV2_FLEET_FLUSH_MS && txSize - txSent < 1400) return;
    lastFlushAt = now; flushNow = false;
    // Bounded work: at most the fixed record budget per poll. A partial frame
    // pins its bytes and sequence; only whole unsent records can be coalesced.
    for (size_t work=0; work<fleet_tx::kRecords && outgoing.bytes(); ++work) {
      const bool selecting = !outgoing.active_size;
      if (!outgoing.activateFrame(policy, txSeq + 1, millis())) {
        protocol::detail::erase(sealedPayload, sealedSize); sealedSize = 0;
        disconnect(diagnostics::Detail::policy_rejected, 0, 4); return;
      }
      protocol::detail::erase(sealedPayload, sealedSize); sealedSize = 0;
      if (selecting) ++txSeq;
      int n = send(sock, outgoing.active + outgoing.sent, outgoing.active_size - outgoing.sent, MSG_DONTWAIT);
      if (n > 0) {
        const auto cursor = outgoing.advance(size_t(n));
        if (cursor) diagnosticCursor = cursor;
        sendProgressAt = millis(); syncQueue();
        if (outgoing.active_size) break;
      } else {
        if (n < 0 && errno != EAGAIN && errno != EWOULDBLOCK) {
          disconnect(diagnostics::Detail::send_error, 3, 8, errno, true); return;
        }
        syncQueue(); break;
      }
    }
  }
  // A send may yield CPU time even though the socket is nonblocking. Recheck
  // the policy's own negotiation budget before crossing its final drain barrier.
  if (actionsPending && !tickPolicy()) return;
  executeActions();
  proveTcp();
}

void fleetSendTof(uint8_t sensor, const uint8_t *p, size_t n) {
  static uint8_t buf[fleet::MAX_PAYLOAD];
  if (!guard.welcomed || actionsPending || deferred || n + 1 > sizeof(buf)) return;
  buf[0] = sensor;
  memcpy(buf + 1, p, n);
  protocol::SampleStamp stamp = {};
  const bool found = policy.version() != 1 && n >= 6 && features.sample_stamp(fleet::TOF, sensor, fleet::get(p + 2, 4), stamp);
  measurement(fleet::TOF, buf, n + 1, found ? &stamp : nullptr);
}
void fleetSendLog(const char *s) { if (guard.welcomed && !actionsPending && !deferred) queue(fleet::LOG, reinterpret_cast<const uint8_t *>(s), strlen(s)); }
void fleetSendImu(uint32_t seq, const float q[4], const float gyro[3], const float accel[3], uint8_t accuracy) {
  if (!guard.welcomed || actionsPending || deferred || !(extraCaps & fleet::IMU_SENSOR)) return;
  uint8_t p[45];
  fleet::put(p, seq, 4);
  const float v[10] = {q[0], q[1], q[2], q[3], gyro[0], gyro[1], gyro[2], accel[0], accel[1], accel[2]};
  memcpy(p + 4, v, 40);   // little-endian float32 on this MCU
  p[44] = accuracy;
  protocol::SampleStamp stamp = {};
  const bool found = policy.version() != 1 && features.sample_stamp(fleet::IMU, 0, seq, stamp);
  measurement(fleet::IMU, p, sizeof(p), found ? &stamp : nullptr);
}
void fleetSetCapability(uint32_t bit, bool on) { if (on) extraCaps |= bit; else extraCaps &= ~bit; }
bool fleetOwnsMotors() { return guard.welcomed; }
uint32_t fleetDroppedFrames() { return droppedFrames; }
bool fleetSensorsWanted() { return guard.welcomed && sensorsWanted; }
bool fleetCurrentSession(protocol::Identity &identity, uint64_t &generation) {
  if (!enabled || updating || sock < 0 || connecting || !authenticated || deferred ||
      sessionMode != protocol::Mode::active || policy.version() != 2 || !connectionGeneration)
    return false;
  const protocol::Identity current = {guard.id, bootId, guard.session};
  if (!protocol::valid(current)) return false;
  identity = current; generation = connectionGeneration;
  return true;
}
bool fleetUpdating() { return updating; }
void fleetStopSession() {
  if(retirementCallback)retirementFault=true;
  if(retirementBound && sock<0 && !guard.welcomed)applyStop();
  disconnect();
}
const char *fleetRobotId() { return idText; }

protocol::Submit fleetEmitFeature(const protocol::FeatureEvent &event) {
  auto reject = [](protocol::Code reason) { return protocol::Submit{false, 0, 1, {true, reason}}; };
  if (sock < 0 || !current(event)) return reject(protocol::Code::stale);
  if (actionsPending) return reject(protocol::Code::busy);
  static protocol::FeatureReplyBuffer input;
  if (!input.publish(&event, 1) || !replies.admit(input)) { disconnect(diagnostics::Detail::policy_rejected, 0, 4); return reject(protocol::Code::invalid); }
  fleet_contract::Frame frame;
  const auto result = policy.encode_event(replies.view().events[0], frame);
  const bool accepted = result.ok() && queueFrame(frame);
  replies.clear();
  for (auto &value : input.events) value = {};
  input.count = input.used_bytes = 0;
  if (!result.ok()) return reject(result.code);
  return accepted ? protocol::Submit{true, 0, 0, {}} : reject(protocol::Code::full);
}
