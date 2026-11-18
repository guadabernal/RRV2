#include <Arduino.h>
#include <Wire.h>
#include <atomic>
#include <stdarg.h>
#include "config.h"
#include "imu_wt901.h"
#include "sensors.h"
#include "tof_multi.h"

namespace sensors {
namespace {
constexpr uint32_t I2C_HZ = 1000000, I2C_HZ_FALLBACK = 400000, IMU_BUS_HZ = 100000;
constexpr uint16_t IMU_ACTIVE_MS = 10, IMU_IDLE_MS = 250;
constexpr uint8_t TOF_ZONES = 64, TOF_HZ = 15, TOF_SHARPENER = 5, TOF_STRONGEST = 1;
constexpr uint32_t TOF_RETRY_MS = 3000, IDLE_DELAY_MS = 1000;

struct TofPacket { uint16_t size; uint8_t bytes[TOF_PACKET_MAX]; };
struct ImuPacket { uint8_t bytes[IMU_PACKET_SIZE]; };
struct LogLine { char text[LOG_LINE_MAX]; };

QueueHandle_t tofQueue, imuQueue, logQueue;
tofm::Fleet tof;
VL53L5CX_ResultsData results;
bool ranging[tofm::N] = {};
bool tofOk = false, running = true;
uint32_t i2cHz = I2C_HZ, lastRetry = 0, lastPoll = 0, idleSince = 0, frameSeq[tofm::N] = {};
std::atomic<bool> wanted(false), onlineCache(false), runningCache(false);
std::atomic<uint32_t> sequenceCache(0);

void say(const char *fmt, ...) {
  LogLine line;
  va_list ap; va_start(ap, fmt); vsnprintf(line.text, sizeof(line.text), fmt, ap); va_end(ap);
  xQueueSend(logQueue, &line, 0);
}

// The ToF bring-up prints through a Print; hand each finished line to the log queue.
struct LogPrint : Print {
  char line[LOG_LINE_MAX]; size_t n = 0;
  size_t write(uint8_t c) override {
    if (c == '\n') { line[n] = 0; say("%s", line); n = 0; }
    else if (n + 1 < sizeof(line)) line[n++] = char(c);
    return 1;
  }
} tofLog;

void put8(uint8_t *p, size_t &o, uint8_t v) { p[o++] = v; }
void put16(uint8_t *p, size_t &o, uint16_t v) { p[o++] = uint8_t(v); p[o++] = uint8_t(v >> 8); }
void put32(uint8_t *p, size_t &o, uint32_t v) { for (int i = 0; i < 4; ++i) p[o++] = uint8_t(v >> (8 * i)); }

// Decoded by unpack_tof in rrv2/link/fleet.py. The led, temperature and integration
// fields are unused, and stay so the frame matches earlier firmware and captures.
size_t encodeFrame(uint8_t sensor, uint8_t *p, const VL53L5CX_ResultsData &d, uint32_t seq) {
  size_t o = 0;
  put8(p, o, sensor);
  put8(p, o, 1);                  // frame type: ranging
  put8(p, o, 1);                  // frame version
  put32(p, o, seq);
  put32(p, o, millis());
  put8(p, o, uint8_t(int8_t(-128)));   // silicon temperature: not available
  put8(p, o, TOF_ZONES);
  put8(p, o, VL53L5CX_NB_TARGET_PER_ZONE);
  put8(p, o, 0); put8(p, o, 0); put8(p, o, 0);   // led state, duty, transition
  put8(p, o, TOF_SHARPENER);
  put8(p, o, TOF_STRONGEST);
  put8(p, o, 0);                  // continuous ranging
  put8(p, o, 0);                  // integration ms: autonomous mode only
  put8(p, o, TOF_HZ);
  put8(p, o, 0);                  // tag length
  for (uint8_t z = 0; z < TOF_ZONES; ++z) {
    put32(p, o, d.ambient_per_spad[z]);
    put32(p, o, d.nb_spads_enabled[z]);
    put8(p, o, d.nb_target_detected[z]);
  }
  for (uint16_t i = 0; i < uint16_t(TOF_ZONES) * VL53L5CX_NB_TARGET_PER_ZONE; ++i) {
    put32(p, o, d.signal_per_spad[i]);
    put16(p, o, d.range_sigma_mm[i]);
    put16(p, o, uint16_t(d.distance_mm[i]));
    put8(p, o, d.target_status[i]);
    put8(p, o, d.reflectance[i]);
  }
  return o;
}

bool configure(SparkFun_VL53L5CX &s) {
  return s.setResolution(TOF_ZONES) && s.setRangingFrequency(TOF_HZ) &&
         s.setRangingMode(SF_VL53L5CX_RANGING_MODE::CONTINUOUS) && s.setSharpenerPercent(TOF_SHARPENER) &&
         s.setTargetOrder(SF_VL53L5CX_TARGET_ORDER::STRONGEST);
}

void startTof(uint32_t timeoutMs) {
  // The firmware upload to each sensor runs at the slower clock.
  Wire.setClock(I2C_HZ_FALLBACK);
  const auto result = tofm::assignAll(tof, tofLog, timeoutMs, true);
  Wire.setClock(i2cHz);
  bool any = false;
  if (result == tofm::OK || result == tofm::SENSOR_MISSING) {
    for (int attempt = 0; attempt < 2 && !any; ++attempt) {
      for (int i = 0; i < tofm::N; ++i) {
        ranging[i] = tof.present[i] && configure(tof.sensor[i]) && tof.sensor[i].startRanging();
        any = any || ranging[i];
        if (tof.present[i] && !ranging[i]) say("ToF %c: start failed at %lu Hz", tofm::NAME[i], (unsigned long)i2cHz);
      }
      if (!any) { i2cHz = I2C_HZ_FALLBACK; Wire.setClock(i2cHz); }
    }
  } else say("ToF bring-up failed: %s", tofm::resultName(result));
  tofOk = any;
  if (tofOk && !running) {
    for (int i = 0; i < tofm::N; ++i) if (ranging[i]) {
      tof.sensor[i].stopRanging();
      tof.sensor[i].setPowerMode(SF_VL53L5CX_POWER_MODE::SLEEP);
      ranging[i] = false;
    }
  }
  onlineCache.store(tofOk);
  lastRetry = millis();
}

// Sensors idle until the PC asks for them; a brief gap does not put them to sleep.
void applyPower() {
  const bool want = wanted.load();
  if (want == running) { idleSince = 0; return; }
  const uint32_t now = millis();
  if (!want) {
    if (!idleSince) { idleSince = now; return; }
    if (now - idleSince < IDLE_DELAY_MS) return;
  }
  idleSince = 0;
  running = want;
  runningCache.store(want);
  bool any = false;
  if (tofOk) for (int i = 0; i < tofm::N; ++i) {
    if (!tof.present[i]) continue;
    auto &s = tof.sensor[i];
    const bool ok = want ? s.setPowerMode(SF_VL53L5CX_POWER_MODE::WAKEUP) && s.startRanging()
                         : s.stopRanging() && s.setPowerMode(SF_VL53L5CX_POWER_MODE::SLEEP);
    ranging[i] = want && ok;
    any = any || ranging[i];
    if (!ok) say("ToF %c: power change failed", tofm::NAME[i]);
  }
  if (tofOk && want && !any) { tofOk = false; onlineCache.store(false); }
#if HAS_IMU
  imu::setInterval(want ? IMU_ACTIVE_MS : IMU_IDLE_MS);
#endif
}

void pollTof() {
  if (!tofOk || !running) return;
  const uint32_t now = millis();
  if (now - lastPoll < 2) return;
  lastPoll = now;
  static TofPacket packet;
  for (int i = 0; i < tofm::N; ++i) {
    if (!ranging[i] || !tof.sensor[i].isDataReady()) continue;
    if (!tof.sensor[i].getRangingData(&results)) continue;
    packet.size = uint16_t(encodeFrame(uint8_t(i), packet.bytes, results, frameSeq[i]++));
    xQueueSend(tofQueue, &packet, 0);
    if (i == 0) sequenceCache.store(frameSeq[0]);
  }
}

#if HAS_IMU
void pollImu() {
  imu::Sample s;
  if (!imu::poll(Wire1, s, say)) return;
  ImuPacket packet;
  uint8_t *p = packet.bytes;
  memcpy(p, &s.seq, 4); memcpy(p + 4, s.q, 16); memcpy(p + 20, s.gyro, 12); memcpy(p + 32, s.accel, 12);
  p[44] = s.accuracy;
  xQueueSend(imuQueue, &packet, 0);
}

// Its own task: a failing IMU line blocks each poll for seconds, which must not hold up the ToF.
void imuTask(void *) {
  pinMode(I2C2_SDA_PIN, INPUT_PULLUP);
  pinMode(I2C2_SCL_PIN, INPUT_PULLUP);
  Wire1.begin(I2C2_SDA_PIN, I2C2_SCL_PIN, IMU_BUS_HZ);
  Wire1.setTimeOut(20);
  for (;;) {
    pollImu();
    vTaskDelay(1);
  }
}
#endif

void task(void *) {
  tofm::busRecover(I2C1_SDA_PIN, I2C1_SCL_PIN, nullptr);
  Wire.begin(I2C1_SDA_PIN, I2C1_SCL_PIN, I2C_HZ);
  Wire.setTimeOut(20);
  if (RRV2_HAS_TOF) startTof(3000);
  for (;;) {
    applyPower();
    pollTof();
    if (RRV2_HAS_TOF && !tofOk && millis() - lastRetry >= TOF_RETRY_MS) {
      lastRetry = millis();
      if (tofm::anySensor(tof)) startTof(500);
    }
    vTaskDelay(1);
  }
}
}  // namespace

void begin() {
  tofQueue = xQueueCreate(6, sizeof(TofPacket));
  imuQueue = xQueueCreate(8, sizeof(ImuPacket));
  logQueue = xQueueCreate(16, sizeof(LogLine));
  configASSERT(tofQueue && imuQueue && logQueue);
  runningCache.store(true);
  xTaskCreatePinnedToCore(task, "sensors", 8192, nullptr, 1, nullptr, 1);
#if HAS_IMU
  xTaskCreatePinnedToCore(imuTask, "imu", 4096, nullptr, 1, nullptr, 1);
#endif
}

void setActive(bool active) { wanted.store(active); }
bool tofOnline() { return onlineCache.load(); }
bool active() { return runningCache.load(); }
uint32_t tofSequence() { return sequenceCache.load(); }
#if HAS_IMU
bool imuOnline() { return imu::online(); }
#else
bool imuOnline() { return false; }
#endif

size_t nextTof(uint8_t *out) {
  static TofPacket packet;
  if (xQueueReceive(tofQueue, &packet, 0) != pdTRUE) return 0;
  memcpy(out, packet.bytes, packet.size);
  return packet.size;
}
size_t nextImu(uint8_t *out) {
  ImuPacket packet;
  if (xQueueReceive(imuQueue, &packet, 0) != pdTRUE) return 0;
  memcpy(out, packet.bytes, sizeof(packet.bytes));
  return sizeof(packet.bytes);
}
bool nextLog(char *line) {
  LogLine entry;
  if (xQueueReceive(logQueue, &entry, 0) != pdTRUE) return false;
  memcpy(line, entry.text, sizeof(entry.text));
  return true;
}
}  // namespace sensors
