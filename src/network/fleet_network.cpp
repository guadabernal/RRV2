#include "fleet_network.h"
#include "fleet_config.h"
#include "fleet_wire.h"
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
bool connecting = false, enabled = false, otaStarted = false, updating = false;
uint32_t retryAt = 0, connectionAt = 0, txSeq = 0, lastStateAt = 0, queuedAt = 0, lastFlushAt = 0, extraCaps = 0;
bool flushNow = false;   // an ACK is waiting; do not hold it for the flush cadence
bool sensorsWanted = false;   // host asked for the sensors (SENSORS command); cleared with the session
fleet::CommandGuard guard;
char idText[17], hostname[24];
uint8_t tx[8192], rx[fleet::HEADER_SIZE + fleet::MAX_COMMAND];
size_t rxWant = 0;   // bytes of the current command packet (header + payload)
size_t txSize = 0, txSent = 0, rxSize = 0;
void (*driveMotors)(int, int, uint16_t) = nullptr;
void (*stopMotors)() = nullptr;
void (*driveSpeedCb)(int16_t, int16_t, uint16_t) = nullptr;
void (*configureCb)(const FleetSpeedConfig &) = nullptr;

void disconnect() {
  flushNow = false;
  if (stopMotors && (sock >= 0 || guard.welcomed)) stopMotors();
  if (sock >= 0) close(sock);
  sock = -1; connecting = false; guard.welcomed = false; sensorsWanted = false;
  txSize = txSent = rxSize = 0; rxWant = 0;
  retryAt = millis() + 2000;
}

uint32_t droppedFrames = 0;   // sensor packets skipped because the link was momentarily full

bool queue(fleet::Type type, const uint8_t *data, size_t size) {
  if (sock < 0 || connecting) return false;
  if (size > fleet::MAX_PAYLOAD) { disconnect(); return false; }
  if (txSize + fleet::HEADER_SIZE + size > sizeof(tx)) {
    // The radio has stalled for a moment. Sensor frames and log lines are
    // perishable: skip them and keep the link. Only the control packets
    // (HELLO, STATE, ACK) are worth breaking the session over.
    if (type == fleet::TOF || type == fleet::IMU || type == fleet::LOG) { ++droppedFrames; return false; }
    disconnect();
    return false;
  }
  if (txSize == 0) queuedAt = millis();
  if (type == fleet::ACK) flushNow = true;
  fleet::header(tx + txSize, type, size, guard.id, guard.session, ++txSeq, millis());
  memcpy(tx + txSize + fleet::HEADER_SIZE, data, size);
  txSize += fleet::HEADER_SIZE + size;
  return true;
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
  connecting = false;
  guard.session = esp_random();
  if (!guard.session) guard.session = 1;
  guard.lastSeq = 0; guard.welcomed = false; txSeq = 0;
  uint8_t hello[84] = {};
  uint32_t capabilities = (RRV2_HAS_MOTORS ? fleet::MOTORS : 0) |
                          (RRV2_HAS_ENCODERS ? fleet::ENCODERS : 0) |
                          (RRV2_HAS_TOF ? fleet::TOF_SENSOR : 0) | extraCaps;
  fleet::put(hello, capabilities, 4);
  strncpy(reinterpret_cast<char *>(hello + 4), RRV2_FLEET_TOKEN, 32);
  snprintf(reinterpret_cast<char *>(hello + 36), 48, "RRV2 %s %s", __DATE__, __TIME__);
  queue(fleet::HELLO, hello, sizeof(hello));
}

void receive() {
  // At most four commands per loop pass. Only command-sized buffers are accepted.
  for (int packet = 0; packet < 4 && sock >= 0; ++packet) {
    size_t want = rxSize < fleet::HEADER_SIZE ? fleet::HEADER_SIZE : rxWant;
    int n = recv(sock, rx + rxSize, want - rxSize, MSG_DONTWAIT);
    if (n == 0) { disconnect(); return; }
    if (n < 0) {
      if (errno != EAGAIN && errno != EWOULDBLOCK) disconnect();
      return;
    }
    rxSize += n;
    if (rxSize < fleet::HEADER_SIZE) return;
    size_t len = fleet::get(rx + 4, 2);
    if (rx[0] != 'R' || rx[1] != 'R' || rx[2] != fleet::VERSION || rx[3] != fleet::COMMAND ||
        (len != fleet::COMMAND_SIZE && len != fleet::SPEED_SIZE && len != fleet::CONFIG_SIZE)) {
      disconnect(); return;
    }
    rxWant = fleet::HEADER_SIZE + len;
    if (rxSize < rxWant) continue;
    const uint8_t *p = rx + fleet::HEADER_SIZE;
    fleet::Result status = guard.check(rx, p, len, millis(), RRV2_FLEET_TOKEN,
                                      RRV2_HAS_MOTORS && !updating);
    if (status == fleet::OK) {
      if (p[0] == fleet::DRIVE) driveMotors(int8_t(p[1]), int8_t(p[2]), fleet::get(p + 3, 2));
      else if (p[0] == fleet::DRIVE_SPEED) {
        if (driveSpeedCb) driveSpeedCb(int16_t(fleet::get(p + 1, 2)), int16_t(fleet::get(p + 3, 2)), fleet::get(p + 5, 2));
        else status = fleet::DISABLED;
      } else if (p[0] == fleet::CONFIG) {
        fleet::SpeedConfig c; fleet::decodeConfig(p, c);
        FleetSpeedConfig fc = {{c.motorSign[0], c.motorSign[1]}, {c.encSign[0], c.encSign[1]}, c.kff, c.kp, c.ki, c.minPwm};
        if (configureCb) configureCb(fc);
      } else if (p[0] == fleet::SENSORS) {
        sensorsWanted = p[1] != 0;
      } else stopMotors();
    } else {
      stopMotors();
    }
    uint8_t ack[5];
    memcpy(ack, rx + 18, 4); ack[4] = status;
    queue(fleet::ACK, ack, sizeof(ack));
    rxSize = 0; rxWant = 0;
  }
}
}  // namespace

void fleetBegin(void (*drive)(int, int, uint16_t), void (*stop)(),
                void (*driveSpeed)(int16_t, int16_t, uint16_t), void (*configure)(const FleetSpeedConfig &)) {
  driveMotors = drive; stopMotors = stop; driveSpeedCb = driveSpeed; configureCb = configure;
  guard.id = ESP.getEfuseMac();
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
  WiFi.setAutoReconnect(true);
  WiFi.begin(RRV2_WIFI_SSID, RRV2_WIFI_PASSWORD);
  WiFi.setTxPower(txPowerFor(RRV2_WIFI_TX_DBM));   // after begin(): the driver must be running
  // Empty passwords disable OTA. No unauthenticated updater is opened.
  if (strlen(RRV2_OTA_PASSWORD) >= 12) {
    ArduinoOTA.setHostname(hostname);
    ArduinoOTA.setPassword(RRV2_OTA_PASSWORD);
    ArduinoOTA.onStart([]() { updating = true; stopMotors(); disconnect(); });
    ArduinoOTA.onEnd([]() { stopMotors(); });
    ArduinoOTA.onError([](ota_error_t) { stopMotors(); updating = false; });
  }
}

void fleetPoll(int32_t left, int32_t right, int8_t pwmLeft, int8_t pwmRight,
               bool sensorOnline, bool streaming, uint32_t tofSeq) {
  if (!enabled) return;
  uint32_t now = millis();
  if (WiFi.status() != WL_CONNECTED) {
    if (sock >= 0) disconnect();
    if (otaStarted) { ArduinoOTA.end(); otaStarted = false; }
    return;
  }
  if (!otaStarted && strlen(RRV2_OTA_PASSWORD) >= 12) { ArduinoOTA.begin(); otaStarted = true; }
  if (otaStarted) ArduinoOTA.handle();
  if (updating) return;
  if (sock < 0) {
    if (int32_t(now - retryAt) < 0) return;
    sockaddr_in address = {};
    address.sin_family = AF_INET; address.sin_port = htons(RRV2_SERVER_PORT);
    if (inet_pton(AF_INET, RRV2_SERVER_IP, &address.sin_addr) != 1) { retryAt = now + 5000; return; }
    sock = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (sock < 0) { retryAt = now + 2000; return; }
    fcntl(sock, F_SETFL, O_NONBLOCK);
    int one = 1;
    setsockopt(sock, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
    connectionAt = now;
    int status = connect(sock, reinterpret_cast<sockaddr *>(&address), sizeof(address));
    if (status == 0) connected();
    else if (errno == EINPROGRESS) connecting = true;
    else { disconnect(); return; }
  }
  if (connecting) {
    fd_set writable; FD_ZERO(&writable); FD_SET(sock, &writable);
    timeval timeout = {};
    if (select(sock + 1, nullptr, &writable, nullptr, &timeout) > 0) {
      int error = 0; socklen_t size = sizeof(error);
      if (getsockopt(sock, SOL_SOCKET, SO_ERROR, &error, &size) < 0 || error) { disconnect(); return; }
      connected();
    } else if (now - connectionAt > 1000) { disconnect(); return; }
    else return;
  }
  receive();
  if (sock < 0) return;
  if (!guard.welcomed && now - connectionAt > 2000) { disconnect(); return; }
  if (guard.welcomed && now - lastStateAt >= 50) {
    lastStateAt = now;
    uint8_t state[20] = {};
    fleet::put(state, uint32_t(left), 4); fleet::put(state + 4, uint32_t(right), 4);
    state[8] = pwmLeft; state[9] = pwmRight; state[10] = int8_t(WiFi.RSSI());
    state[11] = (sensorOnline ? 1 : 0) | (streaming ? 2 : 0);
    fleet::put(state + 12, ESP.getFreeHeap(), 4); fleet::put(state + 16, tofSeq, 4);
    queue(fleet::STATE, state, sizeof(state));
  }
  if (sock < 0) return;
  if (txSize > txSent) {
    // Coalesce: one TCP segment (one radio frame) per flush period instead of one per packet.
    if (!flushNow && now - lastFlushAt < RRV2_FLEET_FLUSH_MS && txSize - txSent < 1400) return;
    lastFlushAt = now; flushNow = false;
    int n = send(sock, tx + txSent, txSize - txSent, MSG_DONTWAIT);
    if (n > 0) txSent += n;
    else if (n < 0 && errno != EAGAIN && errno != EWOULDBLOCK) { disconnect(); return; }
    if (txSent == txSize) txSent = txSize = 0;
    else if (now - queuedAt > 1500) disconnect();   // a real stall, not a Wi-Fi hiccup: the host's own timeouts have long fired
  }
}

void fleetSendTof(uint8_t sensor, const uint8_t *p, size_t n) {
  static uint8_t buf[fleet::MAX_PAYLOAD];
  if (!guard.welcomed || n + 1 > sizeof(buf)) return;
  buf[0] = sensor;
  memcpy(buf + 1, p, n);
  queue(fleet::TOF, buf, n + 1);
}
void fleetSendLog(const char *s) { if (guard.welcomed) queue(fleet::LOG, reinterpret_cast<const uint8_t *>(s), strlen(s)); }
void fleetSendImu(uint32_t seq, const float q[4], const float gyro[3], const float accel[3], uint8_t accuracy) {
  if (!guard.welcomed || !(extraCaps & fleet::IMU_SENSOR)) return;
  uint8_t p[45];
  fleet::put(p, seq, 4);
  const float v[10] = {q[0], q[1], q[2], q[3], gyro[0], gyro[1], gyro[2], accel[0], accel[1], accel[2]};
  memcpy(p + 4, v, 40);   // little-endian float32 on this MCU
  p[44] = accuracy;
  queue(fleet::IMU, p, sizeof(p));
}
void fleetSetCapability(uint32_t bit, bool on) { if (on) extraCaps |= bit; else extraCaps &= ~bit; }
bool fleetOwnsMotors() { return guard.welcomed; }
uint32_t fleetDroppedFrames() { return droppedFrames; }
bool fleetSensorsWanted() { return guard.welcomed && sensorsWanted; }
bool fleetUpdating() { return updating; }
void fleetStopSession() { disconnect(); }
const char *fleetRobotId() { return idText; }
