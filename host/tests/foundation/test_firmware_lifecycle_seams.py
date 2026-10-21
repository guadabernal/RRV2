"""Exercise real camera boot and inert future services with native SDK fakes."""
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
#include <string>
#include <vector>
extern std::vector<std::string> events;
using SemaphoreHandle_t = void *;
constexpr int portMAX_DELAY = -1, pdTRUE = 1;
inline SemaphoreHandle_t xSemaphoreCreateMutex() { events.push_back("mutex"); return (void*)1; }
inline int xSemaphoreTake(SemaphoreHandle_t, int) { return pdTRUE; }
inline void xSemaphoreGive(SemaphoreHandle_t) {}
inline uint32_t millis() { return 100; }
inline void delay(int ms) { assert(ms == 5); events.push_back("sleep-delay"); }
inline void vTaskDelay(int) { assert(false); }
inline int pdMS_TO_TICKS(int ms) { return ms; }
inline bool psramFound() { return false; }
struct Esp { uint32_t getFreeHeap() { return 200000; } };
extern Esp ESP;
'''
CAMERA = r'''
#pragma once
#include "Arduino.h"
#include <sys/time.h>
using esp_err_t = int;
constexpr int ESP_OK = 0, ESP_FAIL = -1;
constexpr int LEDC_CHANNEL_4 = 4, LEDC_TIMER_2 = 2, PIXFORMAT_JPEG = 1,
 FRAMESIZE_VGA = 2, CAMERA_FB_IN_PSRAM = 1, CAMERA_FB_IN_DRAM = 0, CAMERA_GRAB_LATEST = 1,
 CAMERA_GRAB_WHEN_EMPTY = 0;
struct camera_config_t {
 int ledc_channel, ledc_timer, pin_d0, pin_d1, pin_d2, pin_d3, pin_d4, pin_d5, pin_d6, pin_d7;
 int pin_xclk, pin_pclk, pin_vsync, pin_href, pin_sscb_sda, pin_sscb_scl, pin_pwdn, pin_reset;
 int xclk_freq_hz, pixel_format, frame_size, jpeg_quality, fb_count, fb_location, grab_mode;
};
struct sensor_t {
 struct { int PID; } id{0x3660};
 void set_vflip(sensor_t *, int n) { assert(n == 1); events.push_back("flip"); }
 void set_reg(sensor_t *, int, int, int) { events.push_back("standby"); }
};
struct camera_fb_t { uint8_t *buf; size_t len; size_t width, height; int format; timeval timestamp; };
extern bool cameraOk;
inline int esp_camera_init(camera_config_t *c) {
 assert(c->xclk_freq_hz == 10000000 && c->fb_count == 1);
 events.push_back("sensor-init"); return cameraOk ? ESP_OK : ESP_FAIL;
}
inline void esp_camera_deinit() { events.push_back("sensor-deinit"); }
inline sensor_t *esp_camera_sensor_get() { static sensor_t sensor; return &sensor; }
inline camera_fb_t *esp_camera_fb_get() { assert(false); return nullptr; }
inline void esp_camera_fb_return(camera_fb_t *) { assert(false); }
'''
HTTP = r'''
#pragma once
#include "esp_camera.h"
using httpd_handle_t = void *;
struct httpd_req_t {};
struct httpd_config_t { int server_port, ctrl_port, max_open_sockets, send_wait_timeout; };
struct httpd_uri_t { const char *uri; int method; esp_err_t (*handler)(httpd_req_t*); void *context; };
constexpr int HTTP_GET = 0, HTTP_POST = 1, HTTPD_RESP_USE_STRLEN = -1;
inline httpd_config_t HTTPD_DEFAULT_CONFIG() { return {}; }
extern bool serverOk;
inline int httpd_start(httpd_handle_t *out, httpd_config_t *c) {
 events.push_back("server:"+std::to_string(c->server_port));
 *out = serverOk ? (void*)1 : nullptr;
 return serverOk ? ESP_OK : ESP_FAIL;
}
inline void httpd_register_uri_handler(httpd_handle_t, httpd_uri_t *u) {
 events.push_back("route:"+std::string(u->uri)+":"+std::to_string(u->method));
}
inline void httpd_resp_set_type(httpd_req_t *, const char *) { assert(false); }
inline void httpd_resp_set_hdr(httpd_req_t *, const char *, const char *) { assert(false); }
inline int httpd_resp_set_status(httpd_req_t *, const char *) { assert(false); return ESP_FAIL; }
inline void httpd_resp_send_500(httpd_req_t *) { assert(false); }
inline int httpd_resp_send(httpd_req_t *, const char *, size_t) { assert(false); return ESP_FAIL; }
inline int httpd_resp_send_chunk(httpd_req_t *, const char *, size_t) { assert(false); return ESP_FAIL; }
'''
HARNESS = r'''
#include "Arduino.h"
#include "camera/camera_stream.h"
#include "estimation/service.h"
#include "navigation/service.h"
#include <iostream>
#include <type_traits>
static_assert(std::is_same<decltype(&camera::boot), bool (*)()>::value, "boot ABI");
std::vector<std::string> events;
Esp ESP;
bool cameraOk = true, serverOk = true;
int main(int argc, char **argv) {
 assert(argc == 2);
 std::string mode = argv[1];
 cameraOk = mode != "sensor-fail";
 serverOk = mode != "server-fail";
 const bool ok = camera::boot();
 assert(ok == (CAMERA_OV && cameraOk));
 assert(!camera::online());  // unchanged: detection sleeps until a viewer asks
 assert(camera::detected() == (CAMERA_OV && cameraOk));
 assert(camera::framesServed() == 0);
#ifdef RRV2_CAMERA_LIFECYCLE_VERSION
 std::cout << "lifecycle:" << RRV2_CAMERA_LIFECYCLE_VERSION << '\n';
#else
 std::cout << "lifecycle:0\n";
#endif
 for (const auto &event : events) std::cout << event << '\n';
}
'''


def compile_binary(build, sources, *, camera=0):
    compiler = shutil.which("clang++") or shutil.which("g++")
    assert compiler, "Native C++ compiler required for lifecycle checks"
    binary = build / "lifecycle"
    result = subprocess.run([
        compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror", f"-DCAMERA_OV={camera}",
        "-I", str(build), "-I", str(ROOT / "include"),
        *(str(source) for source in sources), "-o", str(binary),
    ], text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    return binary


@pytest.fixture(scope="module", params=[0, 1], ids=["no-camera", "camera"])
def camera_binary(tmp_path_factory, request):
    build = tmp_path_factory.mktemp("camera-lifecycle")
    pins = "Y2 Y3 Y4 Y5 Y6 Y7 Y8 Y9 XCLK PCLK VSYNC HREF SIOD SIOC".split()
    files = {"Arduino.h": ARDUINO, "esp_camera.h": CAMERA, "esp_http_server.h": HTTP,
             "esp_timer.h": "#pragma once\n#include <stdint.h>\ninline int64_t esp_timer_get_time() { return 100000; }\n",
             "board_config.h": "\n".join(f"#define CAM_{pin}_PIN {i}" for i, pin in enumerate(pins)),
             "main.cpp": HARNESS}
    for name, contents in files.items():
        (build / name).write_text(contents)
    return compile_binary(build, [ROOT / "src/camera/camera_stream.cpp", build / "main.cpp"],
                          camera=request.param), request.param


@pytest.mark.parametrize("mode", ["success", "sensor-fail", "server-fail"])
def test_real_camera_boot_preserves_detection_sleep_and_server_gating(camera_binary, mode):
    binary, camera = camera_binary
    result = subprocess.run([str(binary), mode], text=True, capture_output=True, check=True)
    marker, *events = result.stdout.splitlines()
    assert marker in ("lifecycle:0", "lifecycle:1"), "unknown camera lifecycle contract"
    recoverable = marker == "lifecycle:1"
    if not camera:
        assert events == []
    elif mode == "sensor-fail" and not recoverable:
        assert events == ["mutex", "sensor-init", "sensor-deinit"]
    else:
        expected = (["mutex", "sensor-init", "sensor-deinit"] if mode == "sensor-fail" else
                    ["mutex", "sensor-init", "flip", "standby", "sleep-delay", "sensor-deinit"])
        expected += ["server:80"]
        if mode != "server-fail":
            expected += ["route:/:0", "route:/capture:0", "route:/off:0", "route:/off:1"]
            if recoverable:
                expected += ["route:/health:0", "route:/reset:1"]
        expected += ["server:81"]
        if mode != "server-fail":
            expected += ["route:/stream:0"]
        assert events == expected


# The real public service declaration selects source/link expectations. Independent
# provider tests mask any inherited declaration before supplying synthetic values.
GRID_SELECTOR = r'''
#include <type_traits>
#define GRID_API_STRING_INNER(value) #value
#define GRID_API_STRING(value) GRID_API_STRING_INNER(value)
#ifdef RRV2_LOCAL_GRID_API
static_assert(sizeof(GRID_API_STRING(RRV2_LOCAL_GRID_API))==2 &&
              (GRID_API_STRING(RRV2_LOCAL_GRID_API)[0]=='0'||GRID_API_STRING(RRV2_LOCAL_GRID_API)[0]=='1'),
              "literal 0 or 1 required");
static_assert(std::is_same<decltype(RRV2_LOCAL_GRID_API),int>::value,"integer local grid API required");
static_assert(RRV2_LOCAL_GRID_API==0||RRV2_LOCAL_GRID_API==1,"unknown local grid API");
constexpr int localGridVersion=RRV2_LOCAL_GRID_API;
#else
constexpr int localGridVersion=0;
#endif
'''

LEGACY_LIFECYCLE = r'''
#include "estimation/service.h"
#include "navigation/service.h"
#include <stddef.h>
#include <stdlib.h>
void *operator new(size_t) { abort(); }
void *operator new[](size_t) { abort(); }
void operator delete(void *) noexcept {}
void operator delete[](void *) noexcept {}
int main() {
  estimation::begin(); navigation::begin();
  for (int i = 0; i < 100; ++i) {
    estimation::service(); navigation::service();
  }
}
'''

# All collaborators are genuine public signatures, deliberately unavailable.
# No geometry, stopped proof, boot identity or configured sample is fabricated.
GRID_UNAVAILABLE = r'''
#include "control/service.h"
#include "sensors/snapshot.h"
#include "sensors/demand.h"
#include "network/diagnostics.h"
namespace control {
namespace configuration { struct LocalConfig; }
protocol::Result readLocalConfig(configuration::LocalConfig &) { return {protocol::Code::not_ready}; }
bool readRevision(protocol::Revision &) { return false; }
bool configurationMatches(const protocol::Revision &) { return false; }
bool captureState(protocol::StateSample &) { return false; }
bool tryCaptureAnchorState(protocol::StateSample &) { return false; }
bool preOriginAvailable() { return false; }
protocol::Result readNavigationPolicy(navigation::Policy &) { return {protocol::Code::not_ready}; }
protocol::Result readNavigationControl(navigation::Observation &) { return {protocol::Code::not_ready}; }
protocol::Result bindNavigation(const protocol::navigation::Bind &,uint64_t,navigation::Observation &,protocol::navigation::Bound &) { abort(); }
protocol::Result commitNavigation(const navigation::Decision &,const navigation::Observation &) { abort(); }
protocol::Result startNavigationLocal(const protocol::navigation::Key &,uint64_t) { abort(); }
protocol::Result stopNavigation(const protocol::navigation::Key &,bool) { abort(); }
protocol::Result transportRetired() { return {protocol::Code::not_ready}; }
protocol::Result beginReset(protocol::ResetBarrier &) { abort(); }
protocol::Result validateReset(const protocol::ResetBarrier &) { return {protocol::Code::not_ready}; }
protocol::Result finishReset(const protocol::ResetBarrier &,const protocol::Revision &) { abort(); }
protocol::Result finishPreparedReset(const protocol::ResetBarrier &,const protocol::Revision &) { abort(); }
void driveBoth(int,int,uint16_t) { abort(); }
void driveSpeed(int16_t,int16_t,uint16_t) { abort(); }
void stopAllMotors() { abort(); }
}
namespace sensors {
protocol::Result setDemand(const Demand &) { abort(); }
void releaseDemand(uint64_t) { abort(); }
bool snapshot(SensorSnapshot &) { return false; }
bool snapshotHealth(SensorSnapshot &) { return false; }
protocol::Result configure(const ConfigSnapshot &,const protocol::ResetBarrier &) { abort(); }
}
namespace diagnostics { Health snapshot() { return {}; } }
bool fleetCurrentSession(protocol::Identity &,uint64_t &) { return false; }
'''

GRID_LIFECYCLE = r'''
#include "estimation/service.h"
#include "estimation/local_grid.h"
#include "navigation/service.h"
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
''' + GRID_SELECTOR + r'''
static_assert(localGridVersion==1,"implemented grid declaration required");
static_assert(std::is_same<decltype(&estimation::snapshot),bool (*)(estimation::GridSnapshot &)>::value,"snapshot signature");
static_assert(std::is_same<decltype(estimation::GridSnapshot{}.cells),int8_t *>::value,"signed caller cells");
static_assert(std::is_same<decltype(estimation::GridSnapshot{}.capacity),size_t>::value,"caller capacity");
static_assert(std::is_trivially_copyable<estimation::GridSnapshot>::value,"detached grid value");
void *operator new(size_t) { abort(); }
void *operator new[](size_t) { abort(); }
void operator delete(void *) noexcept {}
void operator delete[](void *) noexcept {}
uint64_t gridClockUs=100000;
''' + GRID_UNAVAILABLE + r'''
static int8_t gridCells[256*256];
static void assertUnavailableGrid(bool sufficient) {
  estimation::GridSnapshot out{};
  out.grid_revision=41;out.odom_epoch=43;
  if(sufficient) { out.cells=gridCells; out.capacity=sizeof(gridCells); }
  memset(gridCells,73,sizeof(gridCells));
  unsigned char before[sizeof(out)]; memcpy(before,&out,sizeof(out));
  assert(!estimation::snapshot(out));
  assert(memcmp(before,&out,sizeof(out))==0);
  for(auto cell:gridCells)assert(cell==73);
}
int main() {
  assertUnavailableGrid(false);assertUnavailableGrid(true);
  estimation::begin(); navigation::begin();
  for(int i=0;i<100;++i) {
    gridClockUs+=1000;
    estimation::service(); navigation::service();
    assertUnavailableGrid(false);assertUnavailableGrid(true);
  }
}
'''

# Dedicated estimator SDK: camera's fake/timing/assertions remain untouched.
GRID_ARDUINO = r'''
#pragma once
#include <stdint.h>
#include <stddef.h>
#include <assert.h>
extern uint64_t gridClockUs;
inline uint32_t millis(){return uint32_t(gridClockUs/1000);}
inline uint32_t micros(){return uint32_t(gridClockUs);}
using portMUX_TYPE=int;
#define portMUX_INITIALIZER_UNLOCKED 0
inline void portENTER_CRITICAL(portMUX_TYPE *lock){assert(!*lock);*lock=1;}
inline void portEXIT_CRITICAL(portMUX_TYPE *lock){assert(*lock==1);*lock=0;}
inline bool psramFound(){return false;}
'''


# Demand's production methods are inline; this link-only SDK surface prevents
# accidental real demand mutation from an unconfigured estimator.
GRID_DEMAND = r'''
#pragma once
#include "protocol/types.h"
namespace sensors {
enum class DemandKind : uint8_t { safety, mapping, recording, calibration, viewer };
struct Demand { uint64_t consumer_id; DemandKind kind; uint64_t expires_us; uint16_t min_rate_hz; };
protocol::Result setDemand(const Demand &);
void releaseDemand(uint64_t);
}
'''


def grid_sdk(build):
    (build / "sensors").mkdir(exist_ok=True)
    (build / "sensors/demand.h").write_text(GRID_DEMAND)
    (build / "Arduino.h").write_text(GRID_ARDUINO)
    (build / "esp_timer.h").write_text('#pragma once\n#include "Arduino.h"\ninline int64_t esp_timer_get_time(){return int64_t(gridClockUs); }\n')
    (build / "freertos").mkdir(exist_ok=True)
    (build / "mbedtls").mkdir(exist_ok=True)
    (build / "mbedtls/sha256.h").write_text('#pragma once\n#include <stdint.h>\n#include <stddef.h>\ninline int mbedtls_sha256_ret(const uint8_t*,size_t,uint8_t*,int){return -1;}\n')
    for header in ("FreeRTOS.h", "portmacro.h"):
        (build / "freertos" / header).write_text('#pragma once\n#include "Arduino.h"\n')


def test_default_estimation_navigation_hooks_are_inert(tmp_path):
    probe=tmp_path / "probe.cpp"
    probe.write_text('#include "estimation/service.h"\n#include <stdio.h>\n'+GRID_SELECTOR+
                     'int main(){printf("%d",localGridVersion);}')
    version=int(subprocess.run([str(compile_binary(tmp_path,[probe]))],
                               text=True,capture_output=True,check=True).stdout)
    main=tmp_path / "main.cpp"
    sources=[ROOT / "src/estimation/service.cpp",ROOT / "src/navigation/owner.cpp",ROOT / "src/navigation/service.cpp",main]
    if version==0:
        main.write_text(LEGACY_LIFECYCLE)
    else:
        assert version==1
        grid_sdk(tmp_path)
        main.write_text(GRID_LIFECYCLE)
        sources.insert(1,ROOT / "src/estimation/local_grid.cpp")
    binary=compile_binary(tmp_path,sources)
    subprocess.run([str(binary)],check=True)
