#pragma once
#define RRV2_SENSOR_COMMAND_QUEUE_API 1
#include "sensors/snapshot.h"
#include "protocol/usb.h"
namespace protocol { struct SampleStamp; }
#include "sensors/tof_multi.h"
#include "sensors/imu_bno085.h"

namespace sensors {
constexpr size_t kTagMax = 32;
constexpr size_t kFrameRawMax = 22 + kTagMax + VL53L5CX_RESOLUTION_8X8 * 9
    + VL53L5CX_RESOLUTION_8X8 * VL53L5CX_NB_TARGET_PER_ZONE * 10;
static_assert(kFrameRawMax>=45,"producer buffer must also fit the45-byte IMU body");
static_assert(kFrameRawMax<=kSampleCapacity,"complete ranging payload must fit its bounded snapshot slot");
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
// Invoke bind before begin. Lifecycle calls are nonblocking loop pumps; the
// persistent acquisition worker alone performs I2C/configuration/recovery.
struct Hooks {
  void (*log)(const char *, ...);
  void (*ack)(const char *);
  void (*banner)();
  void (*usbFrame)(const uint8_t *, size_t);
  void (*frameLed)(uint8_t &state, uint8_t &transition);
  Hooks(void (*l)(const char *,...)=nullptr,void (*a)(const char *)=nullptr,void (*b)()=nullptr,
        void (*u)(const uint8_t *,size_t)=nullptr,void (*f)(uint8_t &,uint8_t &)=nullptr)
    :log(l),ack(a),banner(b),usbFrame(u),frameLed(f){}
  void (*tofDelivery)(uint8_t,const uint8_t *,size_t,const capture::Observation &)=nullptr;
  void (*imuDelivery)(const imu::Sample &)=nullptr;
};
protocol::Result submitUsbCommand(const char *verb, const char *args);
bool takeUsbReply(usb::SensorCommandReply &out);
bool captureConfiguration(protocol::Revision &,uint64_t &);
void bind(const Hooks &hooks);
void begin();
void serviceTofBringUp();
void retryTofIfAbsent();
void serviceSensorPower();
void pollImu();
// Adds main-loop sensor delivery time; driver reads run in the acquisition task.
void acquire(uint32_t &profileDeliveryUs);
bool collecting();

// configuration is a loop-only completed-result reporting mirror. Direct driver
// adapters remain link-compatible but are not callable outside the owner task.
// New consumers use detached snapshots and the bounded command API.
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
