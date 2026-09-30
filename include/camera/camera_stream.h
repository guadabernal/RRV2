#pragma once
// OV3660/OV2640 camera on the XIAO ESP32S3 Sense (board file CAMERA_OV=1).
// HTTP on port 80: "/" a viewer page with Play/Pause (loads paused), "/capture"
// one JPEG, "/off" powers the sensor down immediately. The MJPEG stream
// (multipart/x-mixed-replace) is on port 81, "/stream", on its own server so
// the control endpoints stay responsive while a viewer is connected. Runs in the HTTP server's
// own task. The sensor runs at 10 MHz, the stream is capped at 10 fps, and the
// sensor is powered down after 30 s without a request (heat).
#include <stdint.h>
namespace camera {
bool boot();                  // legacy startup: begin, startServer only on success; returns begin result
bool begin();                 // initialise the sensor; false if absent or failed
void startServer();           // start the HTTP server (call once Wi-Fi is up or at setup end)
void service();               // call from the main loop: powers the sensor down when idle
bool online();                // sensor currently powered
bool detected();              // sensor was found at boot
uint32_t framesServed();
const char *sensorName();
const char *health();   // "on", "off", or why the sensor will not start
}
