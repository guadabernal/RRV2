#pragma once
// OV3660/OV2640 camera on the XIAO ESP32S3 Sense (board file CAMERA_OV=1).
// HTTP on port 80: "/" a viewer page with Play/Pause (loads paused), "/capture"
// one JPEG, "/off" sleeps an idle sensor, "/health" reports health, and POST
// "/reset" clears recoverable faults. The MJPEG stream
// (multipart/x-mixed-replace) is on port 81, "/stream", on its own server so
// the control endpoints stay responsive while a viewer is connected. Runs in the HTTP server's
// own task. The sensor runs at 10 MHz, delivery starts at 2 fps (adaptive to 1), and the
// sensor is powered down after 30 s without a request (heat).
#include <stdint.h>
#include "protocol/types.h"
// Local lifecycle API version; independent of fleet wire negotiation.
#define RRV2_CAMERA_LIFECYCLE_VERSION 1
namespace camera {
enum class State : uint8_t { absent, off, starting, ready, capturing, stopping, failed };
struct CameraHealth {
  State state;
  uint64_t generation;
  bool detected, powered;
  uint16_t inflight;
  uint64_t frames, failures;
  protocol::Optional<uint64_t> last_frame_us;
  protocol::Optional<protocol::Code> last_reason;
};
struct FrameLease {
  uint64_t id, generation, acquisition_id, acquired_us;
  protocol::Optional<protocol::Stamp> stamp;
  protocol::Bytes jpeg;
  uint16_t width, height;
};
// One borrowed driver frame, no payload copies or pending capture queue.
constexpr size_t MAX_JPEG_DRAM = 65536, MAX_JPEG_PSRAM = 262144;
constexpr uint64_t MAX_CAPTURE_US = 5000000, DRAIN_TIMEOUT_US = 2000000;
// At most three publication-copy attempts. On contention returns failed/generation=0/
// last_reason=busy: other zero fields mean unavailable, never an observed powered-off sensor.
CameraHealth snapshot();
// Absolute boot-microsecond deadline; unchanged out on every failure.
protocol::Result capture(uint64_t deadline_us, FrameLease& out);
// The successful recipient alone releases its ID; stale/double IDs cannot release another frame.
protocol::Result release(uint64_t lease_id);
// Accepted means queued, not powered off. Coalesced requests do not extend the drain deadline.
protocol::Submit requestOff();

// Owner-local compiled delivery policy, not an activated fleet configuration.
struct DeliveryConfig {
  uint8_t max_fps;                  // exactly 1 or 2
  uint32_t request_timeout_ms;      // 500..5000, checked around SDK calls
  bool single_buffer, on_demand;    // on_demand requires single_buffer
};
struct DeliveryStats {
  uint64_t completed, failed, rate_limited, stale_dropped, late_requests;
  uint32_t interval_ms;
  bool active;
};
// Apply only with driver off, no borrowed frame/drain or active HTTP delivery.
protocol::Result configureDelivery(const DeliveryConfig& config);
protocol::Result deliverySnapshot(DeliveryStats& out);

enum class LifecycleState : uint8_t { OFF, INITIALIZING, READY, CAPTURING, BACKOFF, FAULT };
LifecycleState lifecycleState();
// Clear a fault on explicit demand, without bypassing the 30-second retry budget.
// False if the driver is busy, a frame is borrowed, or the mutex is unavailable.
bool reset();
bool boot();                  // start control HTTP regardless of sensor detection; returns begin result
bool begin();                 // one boot detection attempt, then sleep; idempotent
void startServer();           // app setup/loop only; retry missing HTTP servers with cooldown
void service();               // call from the main loop: powers the sensor down when idle
bool online();                // sensor currently powered
bool detected();              // sensor has been found at least once
uint32_t framesServed();
const char *sensorName();
const char *health();          // immutable lifecycle/reason text, safe during initialization
}
