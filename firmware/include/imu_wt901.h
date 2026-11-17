#pragma once
// WitMotion WT901 on its own I2C bus, polled from the sensor task.
#include <stdint.h>
class TwoWire;

namespace imu {
struct Sample {
  uint32_t seq = 0;
  float q[4] = {0, 0, 0, 1};   // i j k real
  float gyro[3] = {0, 0, 0};   // rad/s
  float accel[3] = {0, 0, 0};  // m/s^2
  uint8_t accuracy = 0;        // no per-sample confidence on this part: 3 = configured as asked, 1 = defaults
};
bool online();
void setInterval(uint16_t ms);
// One poll, rate limited to the interval. True when `out` holds a new sample.
bool poll(TwoWire &bus, Sample &out, void (*log)(const char *fmt, ...));
}  // namespace imu
