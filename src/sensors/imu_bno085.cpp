#include "sensors/retention.h"
#include "imu_bno085.h"
#include "board_config.h"
#if IMU_BNO085 && !defined(RRV2_IMU_WT901)
#include <Arduino.h>
#include <SPI.h>
#include <string.h>
#include <atomic>
#include <esp_timer.h>

namespace imu {
namespace {
#ifndef IMU_SPI_HZ
#define IMU_SPI_HZ 1000000                    // bring-up speed; raise to 3 MHz once stable, lower for a marginal line
#endif
constexpr uint32_t SPI_HZ = IMU_SPI_HZ;
constexpr size_t RX_MAX = 1024;             // the advertisement alone is ~300-400 bytes
constexpr uint32_t INT_TIMEOUT_MS = 1000;   // after reset
constexpr uint32_t STALL_MS = 2000;         // no INT while running -> reset

SPIClass spi(FSPI);
uint8_t rx[RX_MAX];
uint8_t txSeq[6] = {0, 0, 0, 0, 0, 0};
std::atomic<uint16_t> reportInterval(10);
std::atomic<bool> rateChange(false);   // setRate() asked for a new interval; applied from the task

// One queued outgoing packet (channel + body), sent on the next INT window.
struct TxPacket { uint8_t channel; uint8_t len; uint8_t body[20]; };
QueueHandle_t txQueue;
QueueHandle_t logQueue;
portMUX_TYPE lock = portMUX_INITIALIZER_UNLOCKED;
Sample sample; uint64_t lastTaken = 0;
constexpr size_t RING = 32; Sample ring[RING]; volatile uint32_t ringHead = 0, ringTail = 0;
Stats st, cachedStats;
uint64_t nextAcquisition=1,lastAcquired=0;
std::atomic<bool> isOnline(false);
std::atomic<int> holdReset(-1);   // -1 normal; 0/1 = task paused, RST parked at that level

void say(const char *fmt, ...) {
  char b[96];
  va_list ap; va_start(ap, fmt); vsnprintf(b, sizeof(b), fmt, ap); va_end(ap);
  xQueueSend(logQueue, b, 0);
}

void queueTx(uint8_t channel, const uint8_t *body, uint8_t len) {
  TxPacket p; p.channel = channel; p.len = len; memcpy(p.body, body, len);
  xQueueSend(txQueue, &p, 0);
}

void queueSetFeature(uint8_t reportId, uint32_t intervalUs) {
  uint8_t b[17] = {0xFD, reportId, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0};
  b[5] = intervalUs; b[6] = intervalUs >> 8; b[7] = intervalUs >> 16; b[8] = intervalUs >> 24;
  queueTx(2, b, sizeof(b));
}

// One INT window: full-duplex exchange. Sends `tx` (if any) while reading the
// sensor's packet. Returns the received body length (0 = nothing / bad header)
// and the channel via out params. CS is asserted once for header and body.
static sensors::retention::Ticket retainedExchange;
size_t exchange(const TxPacket *tx, uint8_t &channel) {
  sensors::retention::cancel(1,retainedExchange);retainedExchange=sensors::retention::begin(1);
  uint8_t txHdr[4] = {0, 0, 0, 0};
  size_t txLen = 0;
  if (tx) {
    txLen = 4 + tx->len;
    txHdr[0] = txLen & 0xFF; txHdr[1] = (txLen >> 8) & 0x7F; txHdr[2] = tx->channel; txHdr[3] = txSeq[tx->channel]++;
  }
  spi.beginTransaction(SPISettings(SPI_HZ, MSBFIRST, SPI_MODE3));
  digitalWrite(IMU_CS_PIN, LOW);
  delayMicroseconds(2);
  uint8_t h[4];
  for (int i = 0; i < 4; ++i) h[i] = spi.transfer(txHdr[i]);
  size_t rxLen = (size_t)h[0] | ((size_t)(h[1] & 0x7F) << 8);
  channel = h[2];
  // A healthy packet is 4..RX_MAX bytes on channels 0-5. Anything else is noise
  // from a chip that is absent, held in reset or not in SPI mode; do not clock
  // a garbage length out, that was eating the CPU.
  bool bad = rxLen < 4 || rxLen > RX_MAX || channel > 5;
  if (bad) rxLen = 0;
  size_t clock = (txLen > rxLen ? txLen : rxLen);
  if (clock > 4) {
    static uint8_t outBuf[RX_MAX];
    memset(outBuf, 0, clock - 4);
    if (tx && txLen > 4) memcpy(outBuf, tx->body, txLen - 4);
    spi.transferBytes(outBuf, rx, clock - 4);
  }
  digitalWrite(IMU_CS_PIN, HIGH);
  spi.endTransaction();
  ++st.exchanges;
  if (bad) { ++st.badHeaders; return 0; }
  return rxLen - 4;
}

inline int16_t s16(const uint8_t *p) { return (int16_t)(p[0] | (p[1] << 8)); }

void parseInputReports(const uint8_t *b, size_t n, sensors::capture::Ticket before={}) {
  size_t i = 0;
  const auto exchangeSerial=retainedExchange.serial;
  // Component reports may precede RV; only a fully admitted RV publishes them.
  static Sample local;
  static sensors::capture::Ticket accelTicket,gyroTicket;
  static uint32_t accelRetained=0,gyroRetained=0;
  while (i < n) {
    uint8_t id = b[i];
    if (id == 0xFB || id == 0xFA) { i += 5; continue; }              // timestamp base / rebase
    if (id == 0x01 && i + 10 <= n) {                                   // accelerometer, Q8 m/s^2
      for (int k = 0; k < 3; ++k) local.accel[k] = s16(b + i + 4 + 2 * k) / 256.0f;
      accelTicket=sensors::capture::complete(before);accelRetained=sensors::retention::fence().select(retainedExchange.serial)?retainedExchange.serial:0;
      i += 10; ++st.reports; continue;
    }
    if (id == 0x02 && i + 10 <= n) {                                   // gyro calibrated, Q9 rad/s
      for (int k = 0; k < 3; ++k) local.gyro[k] = s16(b + i + 4 + 2 * k) / 512.0f;
      gyroTicket=sensors::capture::complete(before);gyroRetained=sensors::retention::fence().select(retainedExchange.serial)?retainedExchange.serial:0;
      i += 10; ++st.reports; continue;
    }
    if ((id == 0x05 && i + 14 <= n) || (id == 0x08 && i + 12 <= n)) {
      // 0x08 game rotation vector (enabled): gyro + accelerometer only, so the
      // heading is relative to power-up and immune to indoor magnetic fields.
      // 0x05 rotation vector (magnetometer-fused) is parsed the same way if
      // it is ever enabled instead. Both Q14; 0x05 carries an extra accuracy word.
      const int64_t acquired=esp_timer_get_time();
      if(!nextAcquisition||acquired<=0||uint64_t(acquired)<lastAcquired){i+=id==0x05?14:12;continue;}
      for (int k = 0; k < 4; ++k) local.q[k] = s16(b + i + 4 + 2 * k) / 16384.0f;
      local.accuracy = b[i + 2] & 0x03;
      local.ticket=sensors::capture::complete(before);
      if(local.ticket.serial!=accelTicket.serial||local.ticket.serial!=gyroTicket.serial)local.ticket={};
      local.acquisition_id=nextAcquisition;local.acquired_us=uint64_t(acquired);lastAcquired=local.acquired_us;
      nextAcquisition=nextAcquisition==UINT64_MAX?0:nextAcquisition+1;
      local.seq++; local.ms = millis();
      if(retainedExchange.serial && (retainedExchange.serial!=accelRetained||retainedExchange.serial!=gyroRetained)){sensors::retention::cancel(1,retainedExchange);retainedExchange={};}
      sensors::retention::recordImu(retainedExchange,local.acquisition_id,local.acquired_us,local.seq,local.q,local.gyro,local.accel,local.accuracy);retainedExchange={};
      portENTER_CRITICAL(&lock);
      sample = local;
      ring[ringHead % RING] = local; ringHead++;
      if (ringHead - ringTail > RING) ringTail = ringHead - RING;   // overwrite oldest
      portEXIT_CRITICAL(&lock);
      retainedExchange=sensors::retention::begin(1);
      if(retainedExchange.serial!=exchangeSerial){sensors::retention::cancel(1,retainedExchange);retainedExchange={};}
      i += id == 0x05 ? 14 : 12; ++st.reports; continue;
    }
    break;   // unknown report: stop parsing this batch rather than desynchronise
  }

  sensors::retention::cancel(1,retainedExchange);retainedExchange={};
}

bool resetAndWaitInt() {
  sensors::capture::retire();sensors::retention::retire();
  digitalWrite(IMU_CS_PIN, HIGH);
  digitalWrite(IMU_RST_PIN, LOW); delay(15); digitalWrite(IMU_RST_PIN, HIGH);
  uint32_t t0 = millis();
  while (digitalRead(IMU_INT_PIN) == HIGH) {
    if (millis() - t0 > INT_TIMEOUT_MS) return false;
    vTaskDelay(1);
  }
  st.intWaitMs = millis() - t0;
  ++st.resets;
  return true;
}

void task(void *) {
  enum Phase { BOOT, ADVERT, RESET_DONE, ENABLING, RUNNING } phase = BOOT;
  uint32_t lastInt = 0; int enablesSent = 0; uint32_t phaseAt = 0; int badRun = 0; bool quietBoot = false;
  for (;;) {
    portENTER_CRITICAL(&lock);cachedStats=st;portEXIT_CRITICAL(&lock);
    const int heldReset=holdReset.load();
    if (heldReset >= 0) { digitalWrite(IMU_RST_PIN, heldReset); isOnline = false; phase = BOOT; vTaskDelay(50); continue; }
    if (phase == BOOT) {
      isOnline = false; enablesSent = 0;
      TxPacket drop; while (xQueueReceive(txQueue, &drop, 0)) {}
      if (!resetAndWaitInt()) { say("no INT within 1 s of reset: hardware fault (power, jumpers, INT/RST lines)"); vTaskDelay(2000); continue; }
      if (!quietBoot) say("reset ok, INT after %lu ms", (unsigned long)st.intWaitMs);
      phase = ADVERT; phaseAt = millis(); lastInt = millis();
    }
    if (phase == RUNNING && rateChange.exchange(false)) {
      uint32_t us = (uint32_t)reportInterval * 1000;
      queueSetFeature(0x08, us); queueSetFeature(0x02, us); queueSetFeature(0x01, us);   // game rotation vector: gyro + accel, no magnetometer
      say("report interval now %u ms", unsigned(reportInterval.load()));
    }
    if (digitalRead(IMU_INT_PIN) == HIGH) {
      if (phase == RUNNING && millis() - lastInt > STALL_MS) { ++st.stalls; say("stream stalled %lu ms, resetting", (unsigned long)STALL_MS); phase = BOOT; }
      else if (phase != RUNNING && millis() - phaseAt > 3000) {
        // Retry quietly: detail for the first attempts, then one line a minute.
        static uint32_t attempts = 0, lastSaid = 0;
        ++attempts;
        if (attempts <= 3 || millis() - lastSaid > 60000) {
          lastSaid = millis();
          say("handshake stuck in phase %d (attempt %lu); if this repeats, power-cycle the sensor rail", (int)phase, (unsigned long)attempts);
        }
        phase = BOOT; quietBoot = attempts > 3;
      }
      vTaskDelay(1);
      continue;
    }
    lastInt = millis();
    TxPacket tx; bool haveTx = xQueueReceive(txQueue, &tx, 0) == pdTRUE;
    uint8_t ch = 0;
    const auto before=sensors::capture::begin();
    size_t n = exchange(haveTx ? &tx : nullptr, ch);
    if (n == 0) {
      sensors::retention::cancel(1,retainedExchange);retainedExchange={};
      // INT low but nothing readable: chip absent, in reset, or wrong mode. Back
      // off so a dead sensor costs nothing, and retry a reset every few seconds.
      if (++badRun >= 20) {
        badRun = 0;
        say("INT low but no valid packets; if RST is not rebooting the chip, power-cycle the sensor rail");
        phase = BOOT; vTaskDelay(3000);
      }
      else vTaskDelay(5);
      continue;
    }
    badRun = 0;
    switch (ch) {
      case 0:
        if (phase == ADVERT) { st.advertBytes = n; say("advertisement %u bytes drained", (unsigned)n); phase = RESET_DONE; phaseAt = millis(); }
        break;
      case 1:
        if (n >= 1 && rx[0] == 0x01 && phase <= RESET_DONE) {
          // Without WAKE the only write windows now are the sensor's own boot
          // packets, so the first Set Feature must go out on the very next one.
          // Once the rotation vector streams, windows come every reportInterval.
          uint32_t us = (uint32_t)reportInterval * 1000;
          say("reset complete on channel 1; enabling reports every %u ms", unsigned(reportInterval.load()));
          queueSetFeature(0x08, us); queueSetFeature(0x02, us); queueSetFeature(0x01, us);   // game rotation vector: gyro + accel, no magnetometer
          const uint8_t req[2] = {0xF9, 0x00}; queueTx(2, req, 2);
          phase = ENABLING; phaseAt = millis();
        }
        break;
      case 2:
        if (n >= 1 && rx[0] == 0xF8) {
          st.swMajor = rx[2]; st.swMinor = rx[3]; st.swPart = rx[4] | (rx[5] << 8) | (rx[6] << 16) | ((uint32_t)rx[7] << 24);
          say("product id: sw %u.%u part %lu", st.swMajor, st.swMinor, (unsigned long)st.swPart);
        }
        break;
      case 3:
        parseInputReports(rx, n, before);
        if (phase == ENABLING && uxQueueMessagesWaiting(txQueue) == 0) { phase = RUNNING; isOnline = true; say("reports streaming"); }
        break;
      default: break;
    }
    sensors::retention::cancel(1,retainedExchange);retainedExchange={};
    if (phase == ENABLING && haveTx) ++enablesSent;
  }
}
}  // namespace

bool begin(uint16_t reportMs) {
  static bool attempted=false;static bool started=false;
  if(attempted)return started;attempted=true;
  reportInterval = reportMs;
  pinMode(IMU_CS_PIN, OUTPUT); digitalWrite(IMU_CS_PIN, HIGH);
  pinMode(IMU_INT_PIN, INPUT_PULLUP);
  pinMode(IMU_RST_PIN, OUTPUT); digitalWrite(IMU_RST_PIN, HIGH);
  spi.begin(IMU_SCK_PIN, IMU_MISO_PIN, IMU_MOSI_PIN, -1);
  spi.setDataMode(SPI_MODE3);   // SCK idles high between transactions
  txQueue = xQueueCreate(8, sizeof(TxPacket));
  logQueue = xQueueCreate(8, 96);
  if(!txQueue||!logQueue)return false;
  started=xTaskCreatePinnedToCore(task, "imu", 4096, nullptr, 2, nullptr, 0)==pdPASS;
  return started;
}
bool online() { return isOnline; }
void poll(TwoWire &, uint32_t) {}
void setRate(uint16_t ms) { if (ms && ms != reportInterval) { reportInterval = ms; rateChange = true; } }
void hold(int level) { if (txQueue) holdReset = level; }
int  intLevel() { return digitalRead(IMU_INT_PIN); }
bool latest(Sample &out) {
  portENTER_CRITICAL(&lock);out=sample;bool fresh=out.acquisition_id!=lastTaken;lastTaken=out.acquisition_id;portEXIT_CRITICAL(&lock);return fresh;
}
size_t drain(Sample *out, size_t max) {
  size_t n = 0;
  portENTER_CRITICAL(&lock);
  while (ringTail != ringHead && n < max) { out[n++] = ring[ringTail % RING]; ringTail++; }
  portEXIT_CRITICAL(&lock);
  return n;
}
Stats stats() { portENTER_CRITICAL(&lock);Stats copy=cachedStats;portEXIT_CRITICAL(&lock);return copy; }
const char *takeLog() {
  static char b[96];
  if (!logQueue) return nullptr;   // begin() was never called (diagnostic builds)
  return xQueueReceive(logQueue, b, 0) == pdTRUE ? b : nullptr;
}
}  // namespace imu

#elif !defined(RRV2_IMU_WT901)
namespace imu {
bool begin(uint16_t) { return false; }
bool online() { return false; }
void poll(TwoWire &, uint32_t) {}
void setRate(uint16_t) {}
void hold(int) {}
int  intLevel() { return 1; }
bool latest(Sample &) { return false; }
size_t drain(Sample *, size_t) { return 0; }
Stats stats() { return Stats(); }
const char *takeLog() { return nullptr; }
}
#endif
