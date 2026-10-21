#include "sensors/retention.h"
// WitMotion WT901 over I2C on its own bus (I2C line 2, GPIO41 SDA / GPIO42 SCL
// on the Plus carrier, ESP32 internal pull-ups, 100 kHz). Compiled only with
// -DRRV2_IMU_WT901 (envs rrv2_wt901 / rrv2_wt901_ota); it then replaces the
// BNO085 transport behind the same imu:: API and is polled from the acquisition owner
// (imu::poll). Each poll reads registers 0x34..0x3F in one burst (accel, gyro,
// mag, roll/pitch/yaw). The chip is put in 6-axis mode (no magnetometer) at
// 100 Hz output; the fleet packet gets a quaternion built from the Euler
// angles, gyro in rad/s and accel in m/s^2.
#ifdef RRV2_IMU_WT901
#include <Arduino.h>
#include <Wire.h>
#include <stdarg.h>
#include <esp_timer.h>
#include "imu_bno085.h"

namespace imu {
namespace {
constexpr uint8_t  ADDR = 0x50;          // WT901 default 7-bit address
constexpr uint32_t BUS_HZ = 100000;      // no external pull-ups: keep the transactions slow
constexpr uint8_t  REG_AX = 0x34, REG_RATE = 0x03, REG_AXIS6 = 0x24, REG_UNLOCK = 0x69;
constexpr uint16_t RATE_100HZ = 0x09, UNLOCK_KEY = 0xB588;
constexpr int RING = 16;

uint16_t interval = 20;
uint32_t lastPollMs = 0, lastOkMs = 0, lastProbeLogMs = 0;
bool configured = false, repeatedStart = true, configAccepted = false;
Stats st,cachedStats;
portMUX_TYPE cacheLock=portMUX_INITIALIZER_UNLOCKED;
uint32_t cachedOkMs=0;
uint64_t nextAcquisition=1,lastAcquired=0;
Sample sample; bool freshSample = false;
Sample ring[RING]; uint32_t ringHead = 0, ringTail = 0;
char logs[6][96]; int logHead = 0, logTail = 0;

void say(const char *fmt, ...) {
  int next = (logTail + 1) % 6;
  if (next == logHead) return;
  va_list ap; va_start(ap, fmt); vsnprintf(logs[logTail], sizeof(logs[0]), fmt, ap); va_end(ap);
  logTail = next;
}

bool readRegs(TwoWire &bus, uint8_t reg, uint8_t *out, size_t n) {
  bus.beginTransmission(ADDR);
  bus.write(reg);
  if (bus.endTransmission(!repeatedStart) != 0) return false;
  size_t got = bus.requestFrom((int)ADDR, (int)n);
  if (got != n) { while (bus.available()) bus.read(); return false; }
  for (size_t i = 0; i < n; ++i) out[i] = bus.read();
  return true;
}

bool writeReg(TwoWire &bus, uint8_t reg, uint16_t v) {
  bus.beginTransmission(ADDR);
  bus.write(reg); bus.write(uint8_t(v & 0xFF)); bus.write(uint8_t(v >> 8));
  bool ok = bus.endTransmission(true) == 0;
  delay(3);   // the WT901 wants a short gap after a register write
  return ok;
}

int16_t s16(const uint8_t *p) { return int16_t(p[0] | (p[1] << 8)); }
}  // namespace

bool begin(uint16_t reportMs) { interval = reportMs ? reportMs : 20; return true; }
void setRate(uint16_t ms) { if (ms) interval = ms; }
bool online() { portENTER_CRITICAL(&cacheLock);uint32_t at=cachedOkMs;portEXIT_CRITICAL(&cacheLock);return at&&millis()-at<500; }
void hold(int) {}
int  intLevel() { return -1; }
Stats stats() { portENTER_CRITICAL(&cacheLock);Stats copy=cachedStats;portEXIT_CRITICAL(&cacheLock);return copy; }

void poll(TwoWire &bus, uint32_t restoreHz) {
  struct PublishStats { ~PublishStats(){portENTER_CRITICAL(&cacheLock);cachedStats=st;portEXIT_CRITICAL(&cacheLock);} } publishStats;
  uint32_t now = millis();
  if (now - lastPollMs < interval) return;
  lastPollMs = now;
  bus.setClock(BUS_HZ);
  if (!configured) {
    sensors::capture::retire();sensors::retention::retire();
    uint8_t b[2];
    bool ok = readRegs(bus, REG_AX, b, 2);
    if (!ok) { repeatedStart = !repeatedStart; ok = readRegs(bus, REG_AX, b, 2); }
    if (!ok) {
      if (now - lastProbeLogMs > 10000) { lastProbeLogMs = now; say("WT901: no answer at 0x%02X (100 kHz, internal pull-ups)", ADDR); }
      bus.setClock(restoreHz);
      return;
    }
    bool w = writeReg(bus, REG_UNLOCK, UNLOCK_KEY);
    w = writeReg(bus, REG_AXIS6, 1) && w;        // 6-axis: yaw from the gyro, magnetometer ignored
    w = writeReg(bus, REG_RATE, RATE_100HZ) && w;
    configAccepted = w;
    configured = true;
    ++st.resets;
    say("WT901 at 0x%02X answers (%s); 6-axis mode + 100 Hz output %s", ADDR,
        repeatedStart ? "repeated start" : "stop before read", w ? "set" : "NOT accepted, defaults stay");
  }
  uint8_t d[24];
  const auto before=sensors::capture::begin();const auto retained=sensors::retention::begin(1);
  bool ok = readRegs(bus, REG_AX, d, sizeof(d));
  bus.setClock(restoreHz);
  ++st.exchanges;
  if (!ok) {
    sensors::retention::cancel(1,retained);++st.badHeaders;
    if (configured && lastOkMs && now - lastOkMs > 2000) { configured = false; say("WT901: lost, re-probing"); }
    return;
  }
  const int64_t acquired=esp_timer_get_time();
  if(!nextAcquisition||acquired<=0||uint64_t(acquired)<lastAcquired){sensors::retention::cancel(1,retained);return;}
  Sample s;s.ticket=sensors::capture::complete(before);s.acquisition_id=nextAcquisition;s.acquired_us=uint64_t(acquired);lastAcquired=s.acquired_us;
  nextAcquisition=nextAcquisition==UINT64_MAX?0:nextAcquisition+1;
  s.seq = sample.seq + 1; s.ms = now;
  for (int k = 0; k < 3; ++k) {
    s.accel[k] = s16(d + 2 * k) / 32768.0f * 16.0f * 9.80665f;                 // +/-16 g full scale
    s.gyro[k]  = s16(d + 6 + 2 * k) / 32768.0f * 2000.0f * 0.017453293f;       // +/-2000 deg/s full scale
  }
  float roll = s16(d + 18) / 32768.0f * PI, pitch = s16(d + 20) / 32768.0f * PI, yaw = s16(d + 22) / 32768.0f * PI;
  float cr = cosf(roll / 2), sr = sinf(roll / 2), cp = cosf(pitch / 2), sp = sinf(pitch / 2), cy = cosf(yaw / 2), sy = sinf(yaw / 2);
  s.q[3] = cr * cp * cy + sr * sp * sy;   // real
  s.q[0] = sr * cp * cy - cr * sp * sy;   // i
  s.q[1] = cr * sp * cy + sr * cp * sy;   // j
  s.q[2] = cr * cp * sy - sr * sp * cy;   // k
  s.accuracy = configAccepted ? 3 : 1;    // no per-sample confidence on the WT901: 3 = configured as asked
  sensors::retention::recordImu(retained,s.acquisition_id,s.acquired_us,s.seq,s.q,s.gyro,s.accel,s.accuracy);
  portENTER_CRITICAL(&cacheLock);
  sample = s; freshSample = true;
  ring[ringHead % RING] = s; ++ringHead;
  if (ringHead - ringTail > RING) ringTail = ringHead - RING;
  lastOkMs = now;cachedOkMs=now;++st.reports;
  portEXIT_CRITICAL(&cacheLock);
}

bool latest(Sample &out) { portENTER_CRITICAL(&cacheLock);out=sample;bool f=freshSample;freshSample=false;portEXIT_CRITICAL(&cacheLock);return f; }
size_t drain(Sample *out, size_t max) {
  size_t n = 0;portENTER_CRITICAL(&cacheLock);
  while (ringTail != ringHead && n < max) { out[n++] = ring[ringTail % RING]; ++ringTail; }
  portEXIT_CRITICAL(&cacheLock);return n;
}
const char *takeLog() {
  if (logHead == logTail) return nullptr;
  const char *m = logs[logHead]; logHead = (logHead + 1) % 6; return m;
}
}  // namespace imu
#endif
