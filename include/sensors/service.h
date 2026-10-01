#pragma once
#include "sensors/demand.h"
namespace protocol { struct SampleStamp; }
#include "sensors/tof_multi.h"
#include "sensors/imu_bno085.h"

namespace sensors {
constexpr size_t kTagMax = 32;
constexpr size_t kFrameRawMax = 22 + kTagMax + VL53L5CX_RESOLUTION_8X8 * 9
    + VL53L5CX_RESOLUTION_8X8 * VL53L5CX_NB_TARGET_PER_ZONE * 10;
struct Config {
  uint8_t resolution     = VL53L5CX_RESOLUTION_8X8;  // 64
  uint8_t freq_hz        = 10;
  uint8_t sharpener      = 5;
  uint8_t target_order   = 1;    // wire encoding: 0=closest 1=strongest
  uint8_t ranging_mode   = 0;    // wire encoding: 0=continuous 1=autonomous
  uint8_t integration_ms = 5;    // meaningful in autonomous mode only
  char    tag[kTagMax + 1] = "";
  uint8_t tag_len        = 0;
  bool    streaming      = true;
  // LED command state. Kept for wire/command compatibility even though the
  // robot has no LED: DUTY/OFF still update remembered state; ON/BLINK ERR.
  bool    led_on         = false;
  uint8_t led_duty_cmd   = 255;
  bool    led_blink      = false;
};


// Composition callbacks retain the original USB/log and LED implementations.
// Invoke bind before begin; all service calls remain on the main loop except
// the existing ToF bring-up task and the driver's existing IMU task.
struct Hooks {
  void (*log)(const char *, ...);
  void (*ack)(const char *);
  void (*banner)();
  void (*usbFrame)(const uint8_t *, size_t);
  void (*frameLed)(uint8_t &state, uint8_t &transition);
};
bool sampleStamp(uint8_t kind, uint8_t sensor, uint32_t seq, protocol::SampleStamp &);
void bind(const Hooks &hooks);
void begin();
void serviceTofBringUp();
void retryTofIfAbsent();
void serviceSensorPower();
void pollImu();
void acquire(uint32_t &profileTofUs);
bool collecting();

// Legacy USB commands run synchronously on the main loop. These compatibility
// handles preserve their existing configuration dance and cached LED fields;
// they are not concurrent configuration or snapshot interfaces.
Config &configuration();
SparkFun_VL53L5CX &primary();
bool danceStop();
bool danceStart();
bool online();
bool present(int position);
uint32_t busHz();
uint32_t sequence();
const imu::Sample &lastImu();
size_t buildRangingPayload(uint8_t *p, const VL53L5CX_ResultsData &d,
                           uint32_t seq, uint8_t ledState, uint8_t ledTransition);
}  // namespace sensors
