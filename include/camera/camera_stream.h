#pragma once
// OV3660/OV2640 camera on the XIAO ESP32S3 Sense (board file CAMERA_OV=1).
// HTTP on port 80: "/" a viewer page with Play/Pause (loads paused), "/capture"
// one JPEG, "/off" sleeps an idle sensor, "/health" reports health, and POST
// "/reset" clears recoverable faults. The MJPEG stream
// (multipart/x-mixed-replace) is on port 81, "/stream", on its own server so
// the control endpoints stay responsive while a viewer is connected. Runs in the HTTP server's
// own task. The sensor runs at 10 MHz, the stream is capped at 10 fps, and the
// sensor is powered down after 30 s without a request (heat).
#include <stdint.h>
// Local lifecycle API version; independent of fleet wire negotiation.
#define RRV2_CAMERA_LIFECYCLE_VERSION 1
namespace camera {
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
