// WitMotion WT901 over I2C line 2 (GPIO41 SDA / GPIO42 SCL, ESP32 internal pull-ups,
// 100 kHz). Each poll reads registers 0x34..0x3F in one burst: accel, gyro, mag,
// roll/pitch/yaw. The chip runs in 6-axis mode (no magnetometer) at 100 Hz; the
// packet gets a quaternion built from the Euler angles.
#include <Arduino.h>
#include <Wire.h>
#include "imu_wt901.h"

namespace imu {
namespace {
constexpr uint8_t ADDR = 0x50, REG_AX = 0x34, REG_RATE = 0x03, REG_AXIS6 = 0x24, REG_UNLOCK = 0x69;
constexpr uint16_t RATE_100HZ = 0x09, UNLOCK_KEY = 0xB588;

volatile uint16_t interval = 20;
volatile uint32_t lastOkMs = 0;
uint32_t lastPollMs = 0, lastProbeLogMs = 0, seq = 0;
bool configured = false, repeatedStart = true, configAccepted = false;

bool readRegs(TwoWire &bus, uint8_t reg, uint8_t *out, size_t n) {
  bus.beginTransmission(ADDR);
  bus.write(reg);
  if (bus.endTransmission(!repeatedStart) != 0) return false;
  const size_t got = bus.requestFrom(int(ADDR), int(n));
  if (got != n) { while (bus.available()) bus.read(); return false; }
  for (size_t i = 0; i < n; ++i) out[i] = bus.read();
  return true;
}

bool writeReg(TwoWire &bus, uint8_t reg, uint16_t v) {
  bus.beginTransmission(ADDR);
  bus.write(reg); bus.write(uint8_t(v & 0xFF)); bus.write(uint8_t(v >> 8));
  const bool ok = bus.endTransmission(true) == 0;
  delay(3);   // the WT901 wants a short gap after a register write
  return ok;
}

int16_t s16(const uint8_t *p) { return int16_t(p[0] | (p[1] << 8)); }
}  // namespace

bool online() { const uint32_t at = lastOkMs; return at && millis() - at < 500; }
void setInterval(uint16_t ms) { if (ms) interval = ms; }

bool poll(TwoWire &bus, Sample &out, void (*log)(const char *fmt, ...)) {
  const uint32_t now = millis();
  if (now - lastPollMs < interval) return false;
  lastPollMs = now;
  if (!configured) {
    uint8_t b[2];
    bool ok = readRegs(bus, REG_AX, b, 2);
    if (!ok) { repeatedStart = !repeatedStart; ok = readRegs(bus, REG_AX, b, 2); }
    if (!ok) {
      if (now - lastProbeLogMs > 10000) { lastProbeLogMs = now; log("WT901: no answer at 0x%02X", ADDR); }
      return false;
    }
    bool written = writeReg(bus, REG_UNLOCK, UNLOCK_KEY);
    written = writeReg(bus, REG_AXIS6, 1) && written;   // yaw from the gyro, magnetometer ignored
    written = writeReg(bus, REG_RATE, RATE_100HZ) && written;
    configAccepted = written;
    configured = true;
    log("WT901 at 0x%02X answers (%s); 6-axis 100 Hz %s", ADDR, repeatedStart ? "repeated start" : "stop before read",
        written ? "set" : "NOT accepted, defaults stay");
  }
  uint8_t d[24];
  if (!readRegs(bus, REG_AX, d, sizeof(d))) {
    if (lastOkMs && now - lastOkMs > 2000) { configured = false; log("WT901: lost, re-probing"); }
    return false;
  }
  out.seq = ++seq;
  for (int k = 0; k < 3; ++k) {
    out.accel[k] = s16(d + 2 * k) / 32768.0f * 16.0f * 9.80665f;             // +/-16 g full scale
    out.gyro[k] = s16(d + 6 + 2 * k) / 32768.0f * 2000.0f * 0.017453293f;    // +/-2000 deg/s full scale
  }
  const float roll = s16(d + 18) / 32768.0f * PI, pitch = s16(d + 20) / 32768.0f * PI, yaw = s16(d + 22) / 32768.0f * PI;
  const float cr = cosf(roll / 2), sr = sinf(roll / 2), cp = cosf(pitch / 2), sp = sinf(pitch / 2), cy = cosf(yaw / 2), sy = sinf(yaw / 2);
  out.q[3] = cr * cp * cy + sr * sp * sy;
  out.q[0] = sr * cp * cy - cr * sp * sy;
  out.q[1] = cr * sp * cy + sr * cp * sy;
  out.q[2] = cr * cp * sy - sr * sp * cy;
  out.accuracy = configAccepted ? 3 : 1;
  lastOkMs = now;
  return true;
}
}  // namespace imu
