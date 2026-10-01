#include "camera_stream.h"
#include "board_config.h"
#if CAMERA_OV
#include <Arduino.h>
#include <atomic>
#include "esp_camera.h"
#include "esp_timer.h"
#include <type_traits>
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

// Only the driver-mutex owner mutates these values. No driver pointer leaves this module.
camera_fb_t *activeFrame = nullptr;
uint64_t generation = 0, leaseCounter = 0, acquisitionCounter = 0, activeLease = 0;
uint64_t totalFrames = 0, totalFailures = 0, lastFrameUs = 0;
bool hasFrameTime = false, offPending = false, drainTimedOut = false;
uint64_t offStartedUs = 0;
protocol::Optional<protocol::Code> lastCode{};

// A tiny publication epoch surrounds metadata copies only, never SDK calls or sleeps.
// Atomic words avoid the C++ data race inherent in seqlocks over plain struct fields.
static_assert(std::is_trivially_copyable<CameraHealth>::value, "snapshot is a value");
constexpr size_t HEALTH_WORDS = (sizeof(CameraHealth) + 3) / 4;
std::atomic<uint32_t> healthEpoch{0};
std::atomic<uint32_t> healthWords[HEALTH_WORDS]{};

uint64_t nowUs() { return static_cast<uint64_t>(esp_timer_get_time()); }
void countFailure(protocol::Code code) {
  if (totalFailures != UINT64_MAX) ++totalFailures;
  lastCode = {true, code};
}
void publishHealth() {
  CameraHealth h{};
  switch (state.load()) {
    case LifecycleState::OFF: h.state = State::off; break;
    case LifecycleState::INITIALIZING: h.state = State::starting; break;
    case LifecycleState::READY: h.state = State::ready; break;
    case LifecycleState::CAPTURING: h.state = State::capturing; break;
    default: h.state = State::failed; break;
  }
  if (offPending) h.state = drainTimedOut ? State::failed : State::stopping;
  h.generation = generation; h.detected = detected(); h.powered = isOnline.load();
  h.inflight = borrowed ? 1 : 0; h.frames = totalFrames; h.failures = totalFailures;
  h.last_frame_us = {hasFrameTime, lastFrameUs}; h.last_reason = lastCode;
  uint32_t words[HEALTH_WORDS]{};
  memcpy(words, &h, sizeof(h));
  healthEpoch.fetch_add(1);
  for (size_t i = 0; i < HEALTH_WORDS; ++i) healthWords[i].store(words[i]);
  healthEpoch.fetch_add(1);
}

void failure(const char *why) {
  countFailure(protocol::Code::failed);
  failed = true;
  failedAt = millis();
  if (failures < INIT_MAX_FAILS) ++failures;
  reason.store(why);
  state.store(failures >= INIT_MAX_FAILS ? LifecycleState::FAULT : LifecycleState::BACKOFF);
  publishHealth();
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
  if (generation == UINT64_MAX) { failure("generation exhausted"); return false; }
  state.store(LifecycleState::INITIALIZING);
  reason.store("initializing");
  publishHealth();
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
  ++generation;
  lastCode = {};
  isOnline = true;
  state.store(LifecycleState::READY);
  reason.store("on");
  publishHealth();
  return true;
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
  publishHealth();
}

void checkDrain() {
  if (offPending && borrowed && !drainTimedOut && nowUs() - offStartedUs >= DRAIN_TIMEOUT_US) {
    drainTimedOut = true;
    countFailure(protocol::Code::timeout);
    reason.store("shutdown timed out; frame still borrowed");
    publishHealth();
  }
}
void finishOff() {
  if (!offPending || borrowed) return;
  if (isOnline) sleepSensor();
  offPending = false;
  drainTimedOut = false;
  publishHealth();
}

bool frameMetadata(camera_fb_t *fb, uint64_t& acquired) {
  if (!fb->buf || fb->len < 4 || fb->len > (psramFound() ? MAX_JPEG_PSRAM : MAX_JPEG_DRAM) ||
      !fb->width || fb->width > 640 || !fb->height || fb->height > 480 || fb->format != PIXFORMAT_JPEG)
    return false;
  if (fb->buf[0] != 0xff || fb->buf[1] != 0xd8 || fb->buf[fb->len - 2] != 0xff ||
      fb->buf[fb->len - 1] != 0xd9) return false;
  if (fb->timestamp.tv_sec < 0 || fb->timestamp.tv_usec < 0 || fb->timestamp.tv_usec >= 1000000)
    return false;
  const uint64_t seconds = uint64_t(fb->timestamp.tv_sec), micros = uint64_t(fb->timestamp.tv_usec);
  if (seconds > (UINT64_MAX - micros) / 1000000) return false;
  acquired = seconds * 1000000 + micros;
  return acquired <= nowUs();
}

protocol::Result captureLocked(uint64_t deadline, FrameLease& out, uint64_t expectedGeneration) {
  using protocol::Code;
  if (offPending) return Code::closed;
  if (borrowed) return Code::busy;
  if (expectedGeneration && (!isOnline || generation != expectedGeneration)) return Code::stale;
  if (leaseCounter == UINT64_MAX || acquisitionCounter == UINT64_MAX) return Code::full;
  if (!isOnline && !initSensor()) return Code::not_ready;
  if (nowUs() >= deadline) { countFailure(Code::timeout); publishHealth(); return Code::timeout; }
  state.store(LifecycleState::CAPTURING);
  publishHealth();
  camera_fb_t *fb = esp_camera_fb_get();
  if (!fb) {
    sleepSensor();
    failure("capture failed; retry cooling down");
    return Code::failed;
  }
  // A successful driver observation has its own identity, including a subsequently rejected frame.
  ++acquisitionCounter;
  uint64_t acquired = 0;
  const bool valid = frameMetadata(fb, acquired);
  const bool late = nowUs() >= deadline;
  if (!valid || late) {
    esp_camera_fb_return(fb);
    state.store(LifecycleState::READY);
    lastRequestMs = millis();
    countFailure(late ? Code::timeout : Code::invalid);
    publishHealth();
    return late ? Code::timeout : Code::invalid;
  }
  activeFrame = fb; activeLease = ++leaseCounter; borrowed = true;
  lastFrameUs = acquired; hasFrameTime = true; lastCode = {};
  if (totalFrames != UINT64_MAX) ++totalFrames;
  FrameLease lease{};
  lease.id = activeLease; lease.generation = generation; lease.acquisition_id = acquisitionCounter;
  lease.acquired_us = acquired; // Optional fleet stamp intentionally absent in standalone mode.
  lease.jpeg = {fb->buf, fb->len}; lease.width = uint16_t(fb->width); lease.height = uint16_t(fb->height);
  lastRequestMs = millis();
  out = lease;
  publishHealth();
  return Code::ok;
}

protocol::Result captureFor(uint64_t deadline, FrameLease& out, uint64_t expectedGeneration = 0) {
  using protocol::Code;
  const uint64_t now = nowUs();
  if (deadline <= now) return Code::timeout;
  if (deadline - now > MAX_CAPTURE_US) return Code::invalid;
  if (!camLock) return Code::not_ready;
  if (xSemaphoreTake(camLock, 0) != pdTRUE) return Code::busy;
  const auto result = captureLocked(deadline, out, expectedGeneration);
  xSemaphoreGive(camLock);
  return result;
}

protocol::Result releaseLocked(uint64_t id, bool delivered) {
  if (!id || !borrowed || id != activeLease) return protocol::Code::stale;
  checkDrain();
  esp_camera_fb_return(activeFrame);
  activeFrame = nullptr; activeLease = 0; borrowed = false;
  if (delivered) ++served;
  lastRequestMs = millis();
  state.store(LifecycleState::READY);
  finishOff();
  publishHealth();
  return protocol::Code::ok;
}
void returnFrame(uint64_t id, bool delivered) {
  // No send/wait for a client while the driver mutex is held. A borrowed frame
  // prevents other callers from starting a slow driver operation before return.
  xSemaphoreTake(camLock, portMAX_DELAY);
  releaseLocked(id, delivered);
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
  "function pause(){v.src='';v.removeAttribute('src');fetch('/off').then(function(){st.textContent='paused, shutdown requested';});}"
  "document.getElementById('play').onclick=play;document.getElementById('pause').onclick=pause;"
  "window.addEventListener('pagehide',function(){navigator.sendBeacon&&navigator.sendBeacon('/off');});"
  "</script></body>";

// Pause is a bounded queued drain, so it also works during a network send.
esp_err_t handleOff(httpd_req_t *req) {
  if (!requestOff().accepted) { httpd_resp_send_500(req); return ESP_FAIL; }
  httpd_resp_set_type(req, "text/plain");
  return httpd_resp_send(req, "off requested", HTTPD_RESP_USE_STRLEN);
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
  FrameLease frame{};
  if (!capture(nowUs() + MAX_CAPTURE_US, frame).ok()) { httpd_resp_send_500(req); return ESP_FAIL; }
  httpd_resp_set_type(req, "image/jpeg");
  httpd_resp_set_hdr(req, "Content-Disposition", "inline; filename=capture.jpg");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  esp_err_t r = httpd_resp_send(req, (const char *)frame.jpeg.data, frame.jpeg.size);
  returnFrame(frame.id, r == ESP_OK);
  return r;
}

esp_err_t handleStream(httpd_req_t *req) {
  static const char *BOUNDARY = "\r\n--frame\r\n";
  httpd_resp_set_type(req, "multipart/x-mixed-replace;boundary=frame");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  char part[64];
  uint64_t streamGeneration = 0;
  for (;;) {
    uint32_t t0 = millis();
    FrameLease frame{};
    if (!captureFor(nowUs() + MAX_CAPTURE_US, frame, streamGeneration).ok()) return ESP_FAIL;
    streamGeneration = frame.generation;
    int n = snprintf(part, sizeof(part), "Content-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n", (unsigned)frame.jpeg.size);
    esp_err_t r = httpd_resp_send_chunk(req, BOUNDARY, strlen(BOUNDARY));
    if (r == ESP_OK) r = httpd_resp_send_chunk(req, part, n);
    if (r == ESP_OK) r = httpd_resp_send_chunk(req, (const char *)frame.jpeg.data, frame.jpeg.size);
    returnFrame(frame.id, r == ESP_OK);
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
  checkDrain();
  finishOff();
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
    countFailure(protocol::Code::failed);
    publishHealth();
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
  offPending = false; drainTimedOut = false;
  if (isOnline) sleepSensor();
  failures = 0;
  // Preserve the last failure timestamp even across repeated resets.
  const bool cooling = failed && uint32_t(millis() - failedAt) < INIT_RETRY_MS;
  state.store(cooling ? LifecycleState::BACKOFF : LifecycleState::OFF);
  reason.store(cooling ? "reset; retry cooling down" : "off");
  publishHealth();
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

CameraHealth snapshot() {
  uint32_t words[HEALTH_WORDS];
  for (unsigned attempt = 0; attempt < 3; ++attempt) {
    const uint32_t before = healthEpoch.load();
    if (before & 1u) continue;
    for (size_t i = 0; i < HEALTH_WORDS; ++i) words[i] = healthWords[i].load();
    if (before == healthEpoch.load()) {
      CameraHealth h{}; memcpy(&h, words, sizeof(h)); return h;
    }
  }
  // Explicit unavailable result, not a fabricated sensor-off observation.
  CameraHealth unavailable{};
  unavailable.state = State::failed;
  unavailable.last_reason = {true, protocol::Code::busy};
  return unavailable;
}
protocol::Result capture(uint64_t deadline_us, FrameLease& out) { return captureFor(deadline_us, out); }
protocol::Result release(uint64_t lease_id) {
  if (!camLock) return protocol::Code::not_ready;
  if (xSemaphoreTake(camLock, 0) != pdTRUE) return protocol::Code::busy;
  const auto result = releaseLocked(lease_id, false);
  xSemaphoreGive(camLock);
  return result;
}
protocol::Submit requestOff() {
  using protocol::Code;
  if (!camLock || xSemaphoreTake(camLock, 0) != pdTRUE) return {false, 0, 1, {true, Code::busy}};
  const bool alreadyPending = offPending;
  if (!offPending) { offPending = true; drainTimedOut = false; offStartedUs = nowUs(); }
  publishHealth();
  xSemaphoreGive(camLock);
  return {true, alreadyPending ? 1u : 0u, 0, {false, Code::ok}};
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
CameraHealth snapshot() { CameraHealth h{}; h.state = State::absent; return h; }
protocol::Result capture(uint64_t, FrameLease&) { return protocol::Code::unsupported; }
protocol::Result release(uint64_t) { return protocol::Code::unsupported; }
protocol::Submit requestOff() { return {false, 0, 1, {true, protocol::Code::unsupported}}; }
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
