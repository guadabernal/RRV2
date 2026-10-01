"""Actual camera translation unit with deterministic SDK/resource fault injection."""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[3]
ARDUINO = r'''
#pragma once
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#include <assert.h>
extern uint32_t nowMs, freeHeap;
extern int mutexCreates;
extern bool mutexOk, locked, psram;
using SemaphoreHandle_t = void *;
constexpr int portMAX_DELAY = -1, pdTRUE = 1;
inline SemaphoreHandle_t xSemaphoreCreateMutex() { ++mutexCreates; return mutexOk ? (void*)1 : nullptr; }
inline int xSemaphoreTake(SemaphoreHandle_t s, int wait) {
 assert(s); if (locked) { assert(wait == 0); return 0; } locked = true; return pdTRUE;
}
inline void xSemaphoreGive(SemaphoreHandle_t s) { assert(s && locked); locked = false; }
inline uint32_t millis() { return nowMs; }
inline void delay(int ms) { assert(ms == 5); nowMs += ms; }
inline void vTaskDelay(int ms) { nowMs += ms; }
inline int pdMS_TO_TICKS(int ms) { return ms; }
inline bool psramFound() { return psram; }
struct Esp { uint32_t getFreeHeap() { return freeHeap; } };
extern Esp ESP;
'''
CAMERA = r'''
#pragma once
#include "Arduino.h"
#include <sys/time.h>
using esp_err_t = int;
constexpr int ESP_OK = 0, ESP_FAIL = -1;
constexpr int LEDC_CHANNEL_4 = 4, LEDC_TIMER_2 = 2, PIXFORMAT_JPEG = 1,
 FRAMESIZE_VGA = 2, CAMERA_FB_IN_PSRAM = 1, CAMERA_FB_IN_DRAM = 0, CAMERA_GRAB_LATEST = 1, CAMERA_GRAB_WHEN_EMPTY = 0;
struct camera_config_t {
 int ledc_channel, ledc_timer, pin_d0, pin_d1, pin_d2, pin_d3, pin_d4, pin_d5, pin_d6, pin_d7;
 int pin_xclk, pin_pclk, pin_vsync, pin_href, pin_sscb_sda, pin_sscb_scl, pin_pwdn, pin_reset;
 int xclk_freq_hz, pixel_format, frame_size, jpeg_quality, fb_count, fb_location, grab_mode;
};
struct sensor_t {
 struct { int PID; } id{0x3660};
 void set_vflip(sensor_t *, int n) { assert(n == 1); }
 void set_reg(sensor_t *, int, int, int) {}
};
struct camera_fb_t { uint8_t *buf; size_t len; size_t width, height; int format; timeval timestamp; };
extern bool cameraOk, frameOk, driverAllocated, frameBorrowed;
extern int inits, deinits, frameGets, returns;
extern void (*initHook)();
inline int esp_camera_init(camera_config_t *c) {
 assert(locked && !driverAllocated && !frameBorrowed);
 assert(c->xclk_freq_hz == 10000000 && c->fb_count == (psram ? 2 : 1));
 assert(c->fb_location == (psram ? CAMERA_FB_IN_PSRAM : CAMERA_FB_IN_DRAM));
 ++inits; driverAllocated = true; freeHeap -= 1000;
 if (initHook) initHook();
 return cameraOk ? ESP_OK : ESP_FAIL;
}
inline void esp_camera_deinit() {
 assert(locked && driverAllocated && !frameBorrowed);
 ++deinits; driverAllocated = false; freeHeap += 1000;
}
inline sensor_t *esp_camera_sensor_get() { static sensor_t sensor; return &sensor; }
inline camera_fb_t *esp_camera_fb_get() {
 assert(locked && driverAllocated && !frameBorrowed); ++frameGets;
 static uint8_t bytes[] = {0xff, 0xd8, 0xff, 0xd9};
 static camera_fb_t frame{bytes, sizeof(bytes), 640, 480, PIXFORMAT_JPEG, {0, 0}};
 frame.timestamp = {long(nowMs / 1000), int(nowMs % 1000) * 1000};
 if (!frameOk) return nullptr;
 frameBorrowed = true; return &frame;
}
inline void esp_camera_fb_return(camera_fb_t *frame) {
 assert(locked && driverAllocated && frameBorrowed && frame); ++returns; frameBorrowed = false;
}
'''
HTTP = r'''
#pragma once
#include "esp_camera.h"
#include <map>
#include <string>
using httpd_handle_t = void *;
struct httpd_req_t {};
struct httpd_config_t { int server_port, ctrl_port, max_open_sockets, send_wait_timeout; };
struct httpd_uri_t { const char *uri; int method; esp_err_t (*handler)(httpd_req_t*); void *context; };
constexpr int HTTP_GET = 0, HTTP_POST = 1, HTTPD_RESP_USE_STRLEN = -1;
inline httpd_config_t HTTPD_DEFAULT_CONFIG() { return {}; }
using Handler = esp_err_t (*)(httpd_req_t*);
extern std::map<std::string, Handler> routes;
extern bool server80Ok, server81Ok, sendOk;
extern int starts80, starts81, errors, chunks;
extern std::string response;
extern void (*sendHook)();
inline int httpd_start(httpd_handle_t *out, httpd_config_t *c) {
 assert(!locked);
 bool ok;
 if (c->server_port == 80) { ++starts80; ok = server80Ok; }
 else { assert(c->server_port == 81); ++starts81; ok = server81Ok; }
 *out = ok ? reinterpret_cast<void*>(size_t(c->server_port)) : nullptr;
 return ok ? ESP_OK : ESP_FAIL;
}
inline void httpd_register_uri_handler(httpd_handle_t, httpd_uri_t *u) {
 std::string key = std::string(u->uri)+":"+std::to_string(u->method);
 assert(!routes.count(key)); routes[key] = u->handler;
}
inline int httpd_resp_set_status(httpd_req_t *, const char *) { assert(!locked); return ESP_OK; }
inline void httpd_resp_set_type(httpd_req_t *, const char *) { assert(!locked); }
inline void httpd_resp_set_hdr(httpd_req_t *, const char *, const char *) { assert(!locked); }
inline void httpd_resp_send_500(httpd_req_t *) { assert(!locked); ++errors; }
inline int httpd_resp_send(httpd_req_t *, const char *b, size_t n) {
 assert(!locked); response.assign(b, n == size_t(-1) ? strlen(b) : n);
 if (sendHook) sendHook();
 return sendOk ? ESP_OK : ESP_FAIL;
}
inline int httpd_resp_send_chunk(httpd_req_t *r, const char *b, size_t n) {
 ++chunks; return httpd_resp_send(r, b, n);
}
'''


@pytest.fixture(scope="module", params=[0, 1], ids=["disabled", "enabled"])
def binary(tmp_path_factory, request):
    build = tmp_path_factory.mktemp("camera-recovery")
    for name, contents in {"Arduino.h": ARDUINO, "esp_camera.h": CAMERA,
                           "esp_http_server.h": HTTP,
                           "esp_timer.h": '#pragma once\n#include "Arduino.h"\ninline int64_t esp_timer_get_time() { return int64_t(nowMs) * 1000; }\n'}.items():
        (build / name).write_text(contents)
    pins = "Y2 Y3 Y4 Y5 Y6 Y7 Y8 Y9 XCLK PCLK VSYNC HREF SIOD SIOC".split()
    (build / "board_config.h").write_text("\n".join(
        f"#define CAM_{pin}_PIN {i}" for i, pin in enumerate(pins)))
    compiler = shutil.which("clang++") or shutil.which("g++")
    assert compiler
    out = build / "lifecycle"
    result = subprocess.run([compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror",
                    "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
                    f"-DCAMERA_OV={request.param}", "-I", str(build), "-I", str(ROOT / "include"),
                    str(ROOT / "src/camera/camera_stream.cpp"),
                    str(ROOT / "host/tests/camera/lifecycle_harness.cpp"), "-o", str(out)],
                   capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return out


@pytest.mark.parametrize("scenario", [
    "startup-recovery", "cooldown", "wrap", "reset", "heap", "capture-failure",
    "idempotent", "server-recovery", "stream-server-recovery", "mutex-failure",
    "busy", "borrowed-reset", "send-failure", "stream-failure", "idle", "psram",
])
def test_lifecycle(binary, scenario):
    result = subprocess.run([str(binary), scenario], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
