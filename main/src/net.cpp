#include <Arduino.h>
#include <ArduinoOTA.h>
#include <WiFi.h>
#include <errno.h>
#include <fcntl.h>
#include <lwip/sockets.h>
#include <stdarg.h>
#include "config.h"
#include "motors.h"
#include "net.h"
#include "sensors.h"

namespace net {
namespace {
constexpr uint32_t WIFI_RETRY_MS = 15000, TCP_RETRY_MS = 1000, CONNECT_MS = 5000, WELCOME_MS = 5000;
constexpr uint32_t PEER_SILENCE_MS = 5000, SEND_STALL_MS = 1500, STATE_MS = 50;
constexpr size_t TX_SIZE = 8192, TX_CONTROL_RESERVE = 512, FLUSH_BYTES = 1400;
constexpr size_t MAX_RX_PAYLOAD = 64;

int sock = -1;
bool connecting = false, wantSensors = false, updating = false, otaStarted = false, flushNow = false, enabled = false;
uint32_t wifiAt = 0, retryAt = 0, connectAt = 0, peerAt = 0, stateAt = 0, flushAt = 0, sendProgressAt = 0, txSeq = 0;
wire::Guard guard;
uint8_t tx[TX_SIZE], rx[wire::HEADER_SIZE + MAX_RX_PAYLOAD];
size_t txSize = 0, rxSize = 0;
char hostname[24];

void disconnect(const char *why) {
  if (sock >= 0) {
    Serial.printf("link: closed (%s)\n", why);
    close(sock);
  }
  motors::stop();
  sock = -1; connecting = false; wantSensors = false; guard.welcomed = false;
  txSize = rxSize = 0; flushNow = false;
  retryAt = millis() + TCP_RETRY_MS;
}

bool queue(wire::Kind kind, const uint8_t *data, size_t size) {
  if (sock < 0 || connecting) return false;
  // Sensor data never takes the space kept for STATE, ACK and HELLO.
  const bool control = kind == wire::HELLO || kind == wire::ACK || kind == wire::STATE;
  const size_t limit = control ? TX_SIZE : TX_SIZE - TX_CONTROL_RESERVE;
  if (txSize + wire::HEADER_SIZE + size > limit) return false;
  if (!txSize) sendProgressAt = millis();
  wire::header(tx + txSize, kind, uint16_t(size), guard.id, guard.session, ++txSeq, millis());
  memcpy(tx + txSize + wire::HEADER_SIZE, data, size);
  txSize += wire::HEADER_SIZE + size;
  return true;
}

void hello() {
  uint8_t data[84] = {};
  wire::put(data, (RRV2_HAS_MOTORS ? wire::MOTORS : 0) | (RRV2_HAS_ENCODERS ? wire::ENCODERS : 0) |
                  (RRV2_HAS_TOF ? wire::TOF_SENSOR : 0) | (HAS_IMU ? wire::IMU_SENSOR : 0), 4);
  memcpy(data + 4, RRV2_FLEET_TOKEN, 32);
  snprintf(reinterpret_cast<char *>(data + 36), 48, "RRV2 %s %s", __DATE__, __TIME__);
  queue(wire::HELLO, data, sizeof(data));
  flushNow = true;
}

void openSocket() {
  sockaddr_in address = {};
  address.sin_family = AF_INET;
  address.sin_port = htons(RRV2_SERVER_PORT);
  address.sin_addr.s_addr = inet_addr(RRV2_SERVER_IP);
  sock = socket(AF_INET, SOCK_STREAM, IPPROTO_IP);
  if (sock < 0) { retryAt = millis() + TCP_RETRY_MS; return; }
  const int on = 1;
  setsockopt(sock, IPPROTO_TCP, TCP_NODELAY, &on, sizeof(on));
  fcntl(sock, F_SETFL, fcntl(sock, F_GETFL, 0) | O_NONBLOCK);
  connectAt = millis();
  const int result = connect(sock, reinterpret_cast<sockaddr *>(&address), sizeof(address));
  if (result < 0 && errno != EINPROGRESS) { disconnect("connect failed"); return; }
  connecting = true;
}

// Non-blocking connect: writable means finished, SO_ERROR says how.
void finishConnect() {
  fd_set writable;
  FD_ZERO(&writable); FD_SET(sock, &writable);
  timeval now = {0, 0};
  if (select(sock + 1, nullptr, &writable, nullptr, &now) <= 0) {
    if (millis() - connectAt > CONNECT_MS) disconnect("connect timeout");
    return;
  }
  int error = 0;
  socklen_t size = sizeof(error);
  if (getsockopt(sock, SOL_SOCKET, SO_ERROR, &error, &size) < 0 || error) { disconnect("connect refused"); return; }
  connecting = false;
  guard.session = esp_random() | 1;
  guard.lastSeq = 0;
  txSeq = 0;
  peerAt = stateAt = flushAt = millis();
  Serial.printf("link: connected to %s:%d\n", RRV2_SERVER_IP, RRV2_SERVER_PORT);
  hello();
}

void command(const uint8_t *raw, size_t size) {
  const uint8_t *p = raw + wire::HEADER_SIZE;
  const size_t n = size - wire::HEADER_SIZE;
  const wire::Result result = guard.check(raw, p, n, millis(), RRV2_FLEET_TOKEN, RRV2_HAS_MOTORS && !updating);
  if (result != wire::OK) motors::stop();
  else if (p[0] == wire::DRIVE) motors::drive(int8_t(p[1]), int8_t(p[2]), uint16_t(wire::get(p + 3, 2)));
  else if (p[0] == wire::DRIVE_SPEED) motors::driveSpeed(int16_t(wire::get(p + 1, 2)), int16_t(wire::get(p + 3, 2)), uint16_t(wire::get(p + 5, 2)));
  else if (p[0] == wire::CONFIG) { wire::SpeedConfig config; wire::decodeConfig(p, config); motors::configureSpeed(config); }
  else if (p[0] == wire::SENSORS) wantSensors = p[1] != 0;
  else motors::stop();   // STOP, and WELCOME starts every session stopped
  uint8_t ack[5];
  memcpy(ack, raw + 18, 4);
  ack[4] = result;
  queue(wire::ACK, ack, sizeof(ack));
  flushNow = true;
}

void receive() {
  for (int packets = 0; packets < 8; ++packets) {
    const size_t want = rxSize < wire::HEADER_SIZE ? wire::HEADER_SIZE : wire::HEADER_SIZE + size_t(wire::get(rx + 4, 2));
    if (rxSize < want) {
      const int got = recv(sock, rx + rxSize, want - rxSize, MSG_DONTWAIT);
      if (got == 0) { disconnect("peer closed"); return; }
      if (got < 0) {
        if (errno != EAGAIN && errno != EWOULDBLOCK) disconnect("receive error");
        return;
      }
      rxSize += size_t(got);
      peerAt = millis();
      if (rxSize < want) return;
    }
    if (rxSize == wire::HEADER_SIZE) {
      if (rx[0] != 'R' || rx[1] != 'R' || rx[2] != wire::VERSION || rx[3] != wire::COMMAND ||
          wire::get(rx + 4, 2) > MAX_RX_PAYLOAD) { disconnect("malformed packet"); return; }
      if (wire::get(rx + 4, 2)) continue;
    }
    command(rx, rxSize);
    rxSize = 0;
  }
}

void sendState() {
  uint8_t data[20];
  wire::put(data, uint32_t(motors::encoder(true)), 4);
  wire::put(data + 4, uint32_t(motors::encoder(false)), 4);
  data[8] = uint8_t(motors::pwm(true));
  data[9] = uint8_t(motors::pwm(false));
  data[10] = uint8_t(int8_t(WiFi.RSSI()));
  data[11] = (sensors::tofOnline() ? 1 : 0) | (sensors::active() ? 2 : 0);
  wire::put(data + 12, ESP.getFreeHeap(), 4);
  wire::put(data + 16, sensors::tofSequence(), 4);
  queue(wire::STATE, data, sizeof(data));
}

void flush() {
  if (!txSize) return;
  const uint32_t now = millis();
  if (!flushNow && txSize < FLUSH_BYTES && now - flushAt < RRV2_FLEET_FLUSH_MS) return;
  const int sent = ::send(sock, tx, txSize, MSG_DONTWAIT);
  if (sent < 0 && errno != EAGAIN && errno != EWOULDBLOCK) { disconnect("send error"); return; }
  if (sent > 0) {
    txSize -= size_t(sent);
    memmove(tx, tx + sent, txSize);
    sendProgressAt = now;
  } else if (now - sendProgressAt > SEND_STALL_MS) { disconnect("send stalled"); return; }
  flushAt = now;
  flushNow = flushNow && txSize;
}

void startWifi() {
  WiFi.setSleep(RRV2_WIFI_MODEM_SLEEP ? WIFI_PS_MIN_MODEM : WIFI_PS_NONE);
  WiFi.begin(RRV2_WIFI_SSID, RRV2_WIFI_PASSWORD);
  WiFi.setTxPower(wifi_power_t(RRV2_WIFI_TX_DBM * 4));   // the enum is quarter dBm
  wifiAt = millis();
}
}  // namespace

void begin() {
  guard.id = ESP.getEfuseMac();
  snprintf(hostname, sizeof(hostname), "rrv2-%012llx", (unsigned long long)guard.id);
  enabled = strlen(RRV2_WIFI_SSID) && strlen(RRV2_FLEET_TOKEN) == 32;
  if (!enabled) { Serial.println("net: no robot_local.h settings, staying offline"); return; }
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setHostname(hostname);
  WiFi.setAutoReconnect(false);   // retried below, so one attempt never overlaps another
  startWifi();
  if (strlen(RRV2_OTA_PASSWORD) >= 12) {
    ArduinoOTA.setHostname(hostname);
    ArduinoOTA.setPassword(RRV2_OTA_PASSWORD);
    ArduinoOTA.onStart([]() { updating = true; disconnect("OTA"); });
    ArduinoOTA.onError([](ota_error_t) { updating = false; });
  }
}

void poll() {
  if (!enabled) return;
  const uint32_t now = millis();
  if (WiFi.status() != WL_CONNECTED) {
    if (sock >= 0) disconnect("Wi-Fi lost");
    if (otaStarted) { ArduinoOTA.end(); otaStarted = false; }
    if (now - wifiAt > WIFI_RETRY_MS) { WiFi.disconnect(false, false); startWifi(); }
    return;
  }
  wifiAt = now;
  if (!otaStarted && strlen(RRV2_OTA_PASSWORD) >= 12) { ArduinoOTA.begin(); otaStarted = true; }
  if (otaStarted) ArduinoOTA.handle();
  if (updating) return;
  if (sock < 0) {
    if (int32_t(now - retryAt) >= 0) openSocket();
    return;
  }
  if (connecting) { finishConnect(); return; }
  receive();
  if (sock < 0) return;
  if (!guard.welcomed && now - connectAt > WELCOME_MS) { disconnect("no welcome"); return; }
  if (int32_t(now - peerAt) > int32_t(PEER_SILENCE_MS)) { disconnect("PC silent"); return; }
  if (guard.welcomed && now - stateAt >= STATE_MS) { stateAt = now; sendState(); }
  flush();
}

bool ready() { return sock >= 0 && guard.welcomed; }
bool sensorsWanted() { return wantSensors; }
bool send(wire::Kind kind, const uint8_t *data, size_t size) { return queue(kind, data, size); }

void log(const char *fmt, ...) {
  char line[sensors::LOG_LINE_MAX];
  va_list ap; va_start(ap, fmt); const int n = vsnprintf(line, sizeof(line), fmt, ap); va_end(ap);
  Serial.println(line);
  if (ready() && n > 0) queue(wire::LOG, reinterpret_cast<const uint8_t *>(line), strnlen(line, sizeof(line)));
}
}  // namespace net
