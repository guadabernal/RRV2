#include "camera_stream.h"
#include "board_config.h"
#if CAMERA_OV
#include <Arduino.h>
#include <atomic>
#include "esp_camera.h"
#include "esp_http_server.h"

namespace camera {
namespace {
std::atomic<bool> isOnline{false};
std::atomic<uint32_t> served{0};
std::atomic<const char *> name{"none"};
std::atomic<LifecycleState> state{LifecycleState::OFF};
std::atomic<const char *> reason{"off"};
uint32_t lastRequestMs = 0;
httpd_handle_t server = nullptr, streamServer = nullptr;
std::atomic<SemaphoreHandle_t> camLock{nullptr};
std::atomic_flag mutexRetryBusy = ATOMIC_FLAG_INIT;
uint32_t mutexFailedAt = 0;
bool begun = false, borrowed = false, failed = false, serverAttempted = false;
uint32_t failedAt = 0, serverAttemptAt = 0;
unsigned failures = 0;
constexpr uint32_t IDLE_OFF_MS = 30000;
constexpr uint32_t INIT_RETRY_MS = 30000;
constexpr uint32_t FAULT_RETRY_MS = 300000;
constexpr unsigned INIT_MAX_FAILS = 3;
constexpr uint32_t MIN_HEAP_FOR_CAMERA = 80000;

void failure(const char *why) {
  failed = true;
  failedAt = millis();
  if (failures < INIT_MAX_FAILS) ++failures;
  reason.store(why);
  state.store(failures >= INIT_MAX_FAILS ? LifecycleState::FAULT : LifecycleState::BACKOFF);
}

constexpr uint32_t STREAM_FRAME_MS = 100;   // cap the stream at 10 fps: heat and Wi-Fi load
constexpr int XCLK_HZ = 10000000;           // 10 MHz sensor clock runs far cooler than 20

bool initSensor() {
  // All calls run on boot/control/capture tasks with camLock held, never in service().
  const uint32_t cooldown = failures >= INIT_MAX_FAILS ? FAULT_RETRY_MS : INIT_RETRY_MS;
  if (failed && uint32_t(millis() - failedAt) < cooldown) return false;
  if (ESP.getFreeHeap() < MIN_HEAP_FOR_CAMERA) {
    failure("low heap; retry cooling down");
    return false;
  }
  state.store(LifecycleState::INITIALIZING);
  reason.store("initializing");
  camera_config_t c = {};
  c.ledc_channel = LEDC_CHANNEL_4; c.ledc_timer = LEDC_TIMER_2;   // channels 0-2 belong to the motors and LED code
  c.pin_d0 = CAM_Y2_PIN; c.pin_d1 = CAM_Y3_PIN; c.pin_d2 = CAM_Y4_PIN; c.pin_d3 = CAM_Y5_PIN;
  c.pin_d4 = CAM_Y6_PIN; c.pin_d5 = CAM_Y7_PIN; c.pin_d6 = CAM_Y8_PIN; c.pin_d7 = CAM_Y9_PIN;
  c.pin_xclk = CAM_XCLK_PIN; c.pin_pclk = CAM_PCLK_PIN; c.pin_vsync = CAM_VSYNC_PIN; c.pin_href = CAM_HREF_PIN;
  c.pin_sscb_sda = CAM_SIOD_PIN; c.pin_sscb_scl = CAM_SIOC_PIN;
  c.pin_pwdn = -1; c.pin_reset = -1;
  c.xclk_freq_hz = XCLK_HZ;
  c.pixel_format = PIXFORMAT_JPEG;
  c.frame_size = FRAMESIZE_VGA;
  c.jpeg_quality = 12;
  c.fb_count = psramFound() ? 2 : 1;
  c.fb_location = psramFound() ? CAMERA_FB_IN_PSRAM : CAMERA_FB_IN_DRAM;
  c.grab_mode = CAMERA_GRAB_LATEST;
  if (esp_camera_init(&c) != ESP_OK) {
    esp_camera_deinit();          // release whatever the failed start allocated
    failure("sensor start failed; retry cooling down");
    return false;
  }
  failed = false;
  failures = 0;
  sensor_t *s = esp_camera_sensor_get();
  if (s) {
    name = s->id.PID == 0x3660 ? "OV3660" : s->id.PID == 0x2642 ? "OV2640" : "unknown";
    s->set_vflip(s, 1);   // the Sense mounts the module upside down
  }
  isOnline = true;
  state.store(LifecycleState::READY);
  reason.store("on");
  return true;
}

bool ensureOn() {
  if (!camLock || xSemaphoreTake(camLock, 0) != pdTRUE) return false;
  bool ok = isOnline || initSensor();
  if (ok) lastRequestMs = millis();
  xSemaphoreGive(camLock);
  return ok;
}

// Sensor to sleep: the Sense board has no PWDN pin, so use the sensor's own
// software standby (OV3660/OV5640 family: SYSTEM_CTRL0 0x3008 bit 6; OV2640:
// COM2 0x09 bit 4), then release the driver, which also stops the clock. The
// driver's next init resets the sensor, which clears standby.
void sleepSensor() {
  sensor_t *s = esp_camera_sensor_get();
  if (s) {
    if (s->id.PID == 0x3660 || s->id.PID == 0x5640) s->set_reg(s, 0x3008, 0xFF, 0x42);
    else if (s->id.PID == 0x2642) { s->set_reg(s, 0xFF, 0xFF, 0x01); s->set_reg(s, 0x09, 0x10, 0x10); }
    delay(5);
  }
  esp_camera_deinit();
  isOnline = false;
  state.store(LifecycleState::OFF);
  reason.store("off");
}

camera_fb_t *grab() {
  if (!camLock || xSemaphoreTake(camLock, 0) != pdTRUE) return nullptr;
  camera_fb_t *fb = nullptr;
  if (isOnline && !borrowed) {
    state.store(LifecycleState::CAPTURING);
    fb = esp_camera_fb_get();
    if (fb) {
      borrowed = true;
      lastRequestMs = millis();
    } else {
      sleepSensor();
      failure("capture failed; retry cooling down");
    }
  }
  xSemaphoreGive(camLock);
  return fb;
}

void returnFrame(camera_fb_t *fb, bool delivered) {
  // Driver return is short; no socket operation takes place under this lock.
  xSemaphoreTake(camLock, portMAX_DELAY);
  esp_camera_fb_return(fb);
  borrowed = false;
  if (delivered) ++served;
  lastRequestMs = millis();
  state.store(LifecycleState::READY);
  xSemaphoreGive(camLock);
}

const char PAGE[] =
  "<!doctype html><title>RRV2 camera</title>"
  "<body style='margin:0;background:#111;color:#ddd;font:15px sans-serif'>"
  "<div style='padding:10px;display:flex;gap:10px;align-items:center'>"
  "<button id=play style='font-size:16px;padding:6px 18px'>&#9654; Play</button>"
  "<button id=pause style='font-size:16px;padding:6px 18px'>&#10074;&#10074; Pause</button>"
  "<span id=st>paused, sensor off</span>"
  "<a href='/capture' style='color:#9cf;margin-left:auto'>single frame</a></div>"
  "<img id=v style='width:100%;max-width:960px;display:block;min-height:200px;background:#222'>"
  "<script>"
  "var v=document.getElementById('v'),st=document.getElementById('st');"
  "function play(){v.src='http://'+location.hostname+':81/stream?t='+Date.now();st.textContent='streaming (10 fps, sensor on)';}"
  "function pause(){v.src='';v.removeAttribute('src');fetch('/off').then(function(){st.textContent='paused, sensor off';});}"
  "document.getElementById('play').onclick=play;document.getElementById('pause').onclick=pause;"
  "window.addEventListener('pagehide',function(){navigator.sendBeacon&&navigator.sendBeacon('/off');});"
  "</script></body>";

// Sleep an idle sensor; a borrowed frame makes off fail busy until it returns.
esp_err_t handleOff(httpd_req_t *req) {
  if (!camLock || xSemaphoreTake(camLock, 0) != pdTRUE) {
    httpd_resp_send_500(req); return ESP_FAIL;
  }
  const bool busy = borrowed;
  if (isOnline && !busy) sleepSensor();
  xSemaphoreGive(camLock);
  if (busy) { httpd_resp_send_500(req); return ESP_FAIL; }
  httpd_resp_set_type(req, "text/plain");
  return httpd_resp_send(req, "off", HTTPD_RESP_USE_STRLEN);
}

esp_err_t handleHealth(httpd_req_t *req) {
  httpd_resp_set_type(req, "text/plain");
  return httpd_resp_send(req, health(), HTTPD_RESP_USE_STRLEN);
}

esp_err_t handleReset(httpd_req_t *req) {
  if (!reset()) { httpd_resp_send_500(req); return ESP_FAIL; }
  return handleHealth(req);
}

esp_err_t handleIndex(httpd_req_t *req) {
  httpd_resp_set_type(req, "text/html");
  return httpd_resp_send(req, PAGE, HTTPD_RESP_USE_STRLEN);
}

esp_err_t handleCapture(httpd_req_t *req) {
  if (!ensureOn()) { httpd_resp_send_500(req); return ESP_FAIL; }
  camera_fb_t *fb = grab();
  if (!fb) { httpd_resp_send_500(req); return ESP_FAIL; }
  httpd_resp_set_type(req, "image/jpeg");
  httpd_resp_set_hdr(req, "Content-Disposition", "inline; filename=capture.jpg");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  esp_err_t r = httpd_resp_send(req, (const char *)fb->buf, fb->len);
  returnFrame(fb, r == ESP_OK);
  return r;
}

esp_err_t handleStream(httpd_req_t *req) {
  static const char *BOUNDARY = "\r\n--frame\r\n";
  httpd_resp_set_type(req, "multipart/x-mixed-replace;boundary=frame");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  char part[64];
  if (!ensureOn()) return ESP_FAIL;
  for (;;) {
    uint32_t t0 = millis();
    camera_fb_t *fb = grab();
    if (!fb) return ESP_FAIL;
    int n = snprintf(part, sizeof(part), "Content-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n", (unsigned)fb->len);
    esp_err_t r = httpd_resp_send_chunk(req, BOUNDARY, strlen(BOUNDARY));
    if (r == ESP_OK) r = httpd_resp_send_chunk(req, part, n);
    if (r == ESP_OK) r = httpd_resp_send_chunk(req, (const char *)fb->buf, fb->len);
    returnFrame(fb, r == ESP_OK);
    if (r != ESP_OK) return r;   // client went away
    uint32_t spent = millis() - t0;
    if (spent < STREAM_FRAME_MS) vTaskDelay(pdMS_TO_TICKS(STREAM_FRAME_MS - spent));
  }
}
}  // namespace

// The fleet loop never waits for the lifecycle mutex or initializes the sensor.
// Recovery is driven by a capture request; repeated idle ticks allocate nothing.
void service() {
  if (!server || !streamServer) startServer();
  if (!camLock || xSemaphoreTake(camLock, 0) != pdTRUE) return;
  if (isOnline && !borrowed && uint32_t(millis() - lastRequestMs) >= IDLE_OFF_MS) sleepSensor();
  xSemaphoreGive(camLock);
}

bool begin() {
  if (begun) return detected();
  begun = true;
  camLock = xSemaphoreCreateMutex();
  if (!camLock) {
    mutexFailedAt = millis();
    state.store(LifecycleState::FAULT);
    reason.store("camera mutex unavailable");
    return false;
  }
  xSemaphoreTake(camLock, portMAX_DELAY);
  const bool ok = initSensor();
  if (ok) sleepSensor(); // detection sleeps until a viewer asks
  xSemaphoreGive(camLock);
  return ok;
}

bool reset() {
  if (!camLock) {
    if (!begun || mutexRetryBusy.test_and_set()) return false;
    if (!camLock && uint32_t(millis() - mutexFailedAt) >= INIT_RETRY_MS) {
      mutexFailedAt = millis();
      camLock = xSemaphoreCreateMutex();
    }
    mutexRetryBusy.clear();
  }
  if (!camLock || xSemaphoreTake(camLock, 0) != pdTRUE) return false;
  if (borrowed) { xSemaphoreGive(camLock); return false; }
  if (isOnline) sleepSensor();
  failures = 0;
  // Preserve the last failure timestamp even across repeated resets.
  const bool cooling = failed && uint32_t(millis() - failedAt) < INIT_RETRY_MS;
  state.store(cooling ? LifecycleState::BACKOFF : LifecycleState::OFF);
  reason.store(cooling ? "reset; retry cooling down" : "off");
  xSemaphoreGive(camLock);
  return true;
}

void startServer() {
  if (!begun || (server && streamServer)) return;
  if (serverAttempted && uint32_t(millis() - serverAttemptAt) < INIT_RETRY_MS) return;
  serverAttempted = true;
  serverAttemptAt = millis();
  if (!server) {
    httpd_config_t cfg = HTTPD_DEFAULT_CONFIG();
    cfg.server_port = 80;
    cfg.ctrl_port = 32768;
    cfg.max_open_sockets = 4;
    if (httpd_start(&server, &cfg) == ESP_OK) {
      httpd_uri_t index = {"/", HTTP_GET, handleIndex, nullptr};
      httpd_uri_t capture = {"/capture", HTTP_GET, handleCapture, nullptr};
      httpd_uri_t off = {"/off", HTTP_GET, handleOff, nullptr};
      httpd_uri_t offPost = {"/off", HTTP_POST, handleOff, nullptr};
      httpd_uri_t healthRoute = {"/health", HTTP_GET, handleHealth, nullptr};
      httpd_uri_t resetRoute = {"/reset", HTTP_POST, handleReset, nullptr};
      httpd_register_uri_handler(server, &index);
      httpd_register_uri_handler(server, &capture);
      httpd_register_uri_handler(server, &off);
      httpd_register_uri_handler(server, &offPost);
      httpd_register_uri_handler(server, &healthRoute);
      httpd_register_uri_handler(server, &resetRoute);
    } else server = nullptr;
  }
  if (!streamServer) {
    httpd_config_t scfg = HTTPD_DEFAULT_CONFIG();
    scfg.server_port = 81;
    scfg.ctrl_port = 32769;
    scfg.max_open_sockets = 2;
    if (httpd_start(&streamServer, &scfg) == ESP_OK) {
      httpd_uri_t stream = {"/stream", HTTP_GET, handleStream, nullptr};
      httpd_register_uri_handler(streamServer, &stream);
    } else streamServer = nullptr;
  }
}

LifecycleState lifecycleState() { return state.load(); }
bool online() { return isOnline.load(); }
bool detected() { return strcmp(name.load(), "none") != 0; }
uint32_t framesServed() { return served.load(); }
const char *sensorName() { return name.load(); }
const char *health() { return reason.load(); }
}  // namespace camera

#else
namespace camera {
LifecycleState lifecycleState() { return LifecycleState::OFF; }
bool reset() { return false; }
bool begin() { return false; }
void startServer() {}
void service() {}
bool online() { return false; }
bool detected() { return false; }
uint32_t framesServed() { return 0; }
const char *sensorName() { return "none"; }
const char *health() { return "none"; }
}
#endif

namespace camera {
bool boot() {
  const bool ok = begin();
  startServer();
  return ok;
}
}  // namespace camera
