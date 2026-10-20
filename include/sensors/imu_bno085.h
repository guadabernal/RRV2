#pragma once
// BNO085 over SPI without WAKE (GY-BNO085, PS0/PS1 hardwired high). Minimal
// SHTP transport per the bring-up spec: every transaction happens inside an INT
// window, one CS assertion per packet, host writes ride the next window
// full-duplex. Runs in its own FreeRTOS task so INT is serviced within ~1 ms.
// With -DRRV2_IMU_WT901 the same API is served by src/imu_wt901.cpp (WitMotion
// WT901 on I2C line 2, polled by the acquisition owner via imu::poll).
#include <stdint.h>
#include <stddef.h>
#include "sensors/capture.h"
class TwoWire;

namespace imu {
struct Sample {
  uint32_t seq = 0, ms = 0;
  uint64_t acquisition_id = 0, acquired_us = 0; // checked driver observation; zero means unavailable
  float q[4] = {0, 0, 0, 1};     // rotation vector i j k real
  float gyro[3] = {0, 0, 0};     // rad/s, calibrated
  float accel[3] = {0, 0, 0};    // m/s^2
  sensors::capture::Ticket ticket;
  uint8_t accuracy = 0;          // 0..3 from the rotation vector status
};
static_assert(sizeof(Sample)<=72,"bounded IMU sample and ring stride");
struct Stats {
  uint32_t resets = 0, exchanges = 0, reports = 0, badHeaders = 0, stalls = 0, intWaitMs = 0, advertBytes = 0;
  uint8_t swMajor = 0, swMinor = 0; uint32_t swPart = 0;
};
// Starts the task. reportMs = interval for rotation vector, gyro, accel.
bool begin(uint16_t reportMs);
bool online();                   // handshake done and reports enabled
void setRate(uint16_t reportMs);  // change the interval while running; takes effect after the next few INT windows
bool latest(Sample &out);        // newest sample; true if new since the previous call
size_t drain(Sample *out, size_t max);   // all samples not yet drained (oldest first), up to max
Stats stats();
const char *takeLog();           // next queued status line (acquisition owner drains to loop), or nullptr
// Diagnostics: park the RST line at 0 or 1 with the task paused (-1 resumes), and read INT.
void hold(int level);
// WT901 build only: one I2C poll from the acquisition owner on the given bus at busHz. No-op for the BNO085.
void poll(TwoWire &bus, uint32_t restoreHz);
int  intLevel();
}  // namespace imu
