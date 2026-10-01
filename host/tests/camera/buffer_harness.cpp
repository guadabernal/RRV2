#include "Arduino.h"
#include "esp_http_server.h"
#include "camera/camera_stream.h"
#include <atomic>
#include <thread>
#include <string>
#include <limits>

uint32_t nowMs = 1000, freeHeap = 200000;
uint64_t nowUsFake = 1000000;
int mutexCreates = 0, inits = 0, deinits = 0, frameGets = 0, returns = 0;
int starts80 = 0, starts81 = 0, errors = 0, chunks = 0, failChunk = 0;
bool mutexOk = true, locked = false, psram = false;
bool cameraOk = true, frameOk = true, driverAllocated = false, frameBorrowed = false;
bool server80Ok = true, server81Ok = true, sendOk = true;
void (*initHook)() = nullptr;
void (*sendHook)() = nullptr;
void (*getHook)() = nullptr;
Esp ESP;
std::map<std::string, Handler> routes;
std::string response;
uint8_t jpeg[camera::MAX_JPEG_PSRAM + 8] = {0xff, 0xd8, 0xff, 0xd9};
camera_fb_t fakeFrame{jpeg, 4, 640, 480, PIXFORMAT_JPEG, {1, 0}};

#include "src/camera/camera_stream.cpp"
using camera::FrameLease;
using camera::State;
using protocol::Code;
static_assert(sizeof(FrameLease) <= 256, "bounded metadata");
static_assert(sizeof(camera::CameraHealth) <= 96, "bounded health value");
static_assert(ATOMIC_INT_LOCK_FREE == 2, "snapshot must not hide heap or a lock");

void advance(uint64_t delta) { nowUsFake += delta; nowMs = uint32_t(nowUsFake / 1000); }
int request(const char *path) { httpd_req_t r; assert(routes.count(path)); return routes.at(path)(&r); }
FrameLease captureOne() {
  FrameLease f{};
  assert(camera::capture(nowUsFake + camera::MAX_CAPTURE_US, f).ok());
  return f;
}
void releaseOne(const FrameLease& f) { assert(camera::release(f.id).ok()); }
void unchangedFailure(Code code, uint64_t deadline) {
  FrameLease out{}; out.id = 987; out.width = 15;
  uint8_t before[sizeof(out)]; memcpy(before, &out, sizeof(out));
  assert(camera::capture(deadline, out).code == code);
  assert(memcmp(before, &out, sizeof(out)) == 0);
}
void pauseDuringSend() {
  assert(!locked && frameBorrowed);
  sendHook = nullptr;
  assert(request("/off:0") == ESP_OK);
  auto h = camera::snapshot();
  assert(h.state == State::stopping && h.inflight == 1 && h.powered);
  unchangedFailure(Code::closed, nowUsFake + 1000000);
  assert(!camera::reset());
  assert(driverAllocated && returns == 0);
}
void lateGet() { advance(camera::MAX_CAPTURE_US); }
void busyGet() {
  auto h = camera::snapshot();
  assert(h.state == State::capturing && h.powered && h.inflight == 0);
  auto submission = camera::requestOff();
  assert(!submission.accepted && submission.reason.value == Code::busy);
  assert(!camera::reset());
  unchangedFailure(Code::busy, nowUsFake + 1000000);
}
int main(int argc, char **argv) {
  assert(argc == 3);
  const std::string scenario = argv[1];
  psram = std::string(argv[2]) == "1";
  if (!CAMERA_OV) {
    auto h = camera::snapshot();
    assert(h.state == State::absent && !h.powered && h.inflight == 0 && h.frames == 0);
    assert(!camera::boot());
    unchangedFailure(Code::unsupported, nowUsFake + 1000000);
    assert(camera::release(1).code == Code::unsupported);
    auto result = camera::requestOff();
    assert(!result.accepted && result.reason.value == Code::unsupported);
    camera::service();
    assert(!inits && !returns && !mutexCreates && !starts80 && !starts81);
    return 0;
  }
#if CAMERA_OV
  assert(camera::boot());
  assert(camera::snapshot().state == State::off);
  if (scenario == "lease") {
    auto f = captureOne();
    assert(f.id && f.generation == 2 && f.acquisition_id == 1 && f.acquired_us == 1000000);
    assert(!f.stamp.present && f.jpeg.data == jpeg && f.jpeg.size == 4 && f.width == 640 && f.height == 480);
    auto h = camera::snapshot();
    assert(h.state == State::capturing && h.generation == f.generation && h.inflight == 1 && h.powered);
    assert(h.frames == 1 && h.last_frame_us.present && h.last_frame_us.value == f.acquired_us);
    unchangedFailure(Code::busy, nowUsFake + 1000000);
    assert(camera::release(f.id + 1).code == Code::stale && returns == 0);
    releaseOne(f);
    assert(camera::release(f.id).code == Code::stale && returns == 1);
    assert(camera::snapshot().inflight == 0 && camera::snapshot().state == State::ready);
  } else if (scenario == "pause" || scenario == "drain-timeout" || scenario == "drain-late-release") {
    auto f = captureOne();
    uint8_t savedLease[sizeof(f)]; memcpy(savedLease, &f, sizeof(f));
    uint8_t savedJpeg[4]; memcpy(savedJpeg, f.jpeg.data, 4);
    assert(camera::requestOff().accepted);
    assert(camera::snapshot().state == State::stopping);
    for (int i = 0; i < 50; ++i) { camera::service(); assert(camera::requestOff().replaced == 1); }
    assert(driverAllocated && frameBorrowed && deinits == 1);
    assert(memcmp(savedLease, &f, sizeof(f)) == 0 && memcmp(savedJpeg, f.jpeg.data, 4) == 0);
    if (scenario == "drain-timeout") {
      advance(camera::DRAIN_TIMEOUT_US - 1); camera::service();
      assert(camera::snapshot().state == State::stopping);
      assert(camera::requestOff().replaced == 1);
      advance(1); camera::service();
      auto h = camera::snapshot();
      assert(h.state == State::failed && h.last_reason.value == Code::timeout && h.failures == 1);
      assert(h.inflight == 1 && h.powered);
      for (int i = 0; i < 100; ++i) camera::service();
      assert(camera::snapshot().failures == 1 && returns == 0);
    }
    if (scenario == "drain-late-release") advance(camera::DRAIN_TIMEOUT_US);
    unchangedFailure(Code::closed, nowUsFake + 1000000);
    assert(!camera::reset());
    releaseOne(f);
    assert(!driverAllocated && !frameBorrowed && returns == 1 && deinits == 2);
    auto h = camera::snapshot();
    assert(h.state == State::off && !h.powered && h.inflight == 0);
    if (scenario == "drain-late-release") assert(h.failures == 1 && h.last_reason.value == Code::timeout);
    auto next = captureOne(); assert(next.generation > f.generation && next.id != f.id);
    assert(camera::release(f.id).code == Code::stale && frameBorrowed);
    releaseOne(next);
  } else if (scenario == "idle") {
    auto f = captureOne(); advance(31000000); camera::service();
    assert(driverAllocated && frameBorrowed && camera::snapshot().state == State::capturing);
    releaseOne(f); advance(29999000); camera::service(); assert(driverAllocated);
    advance(1000); camera::service(); assert(!driverAllocated && deinits == 2);
  } else if (scenario == "reset-generation") {
    auto first = captureOne(); assert(!camera::reset()); releaseOne(first);
    assert(camera::reset()); auto second = captureOne();
    assert(second.generation > first.generation && second.id > first.id && second.acquisition_id > first.acquisition_id);
    assert(camera::release(first.id).code == Code::stale && frameBorrowed);
    releaseOne(second);
  } else if (scenario == "busy-release") {
    auto f = captureOne(); locked = true;
    assert(camera::release(f.id).code == Code::busy && returns == 0);
    locked = false; releaseOne(f);
  } else if (scenario == "snapshot-busy") {
    auto f = captureOne(); auto before = camera::snapshot();
    camera::healthEpoch.fetch_add(1); // simulate a preempted short metadata publisher
    for (int i = 0; i < 10000; ++i) {
      auto h = camera::snapshot();
      assert(h.state == State::failed && h.generation == 0 && h.last_reason.present && h.last_reason.value == Code::busy);
    }
    camera::healthEpoch.fetch_add(1);
    auto after = camera::snapshot();
    assert(after.state == before.state && after.frames == before.frames && after.failures == before.failures);
    assert(camera::online() && frameBorrowed); releaseOne(f);
  } else if (scenario == "deadline-before") {
    unchangedFailure(Code::timeout, nowUsFake);
    unchangedFailure(Code::invalid, nowUsFake + camera::MAX_CAPTURE_US + 1);
    assert(inits == 1 && frameGets == 0 && returns == 0);
  } else if (scenario == "deadline-after") {
    getHook = lateGet; unchangedFailure(Code::timeout, nowUsFake + 1000);
    assert(frameGets == 1 && returns == 1 && !frameBorrowed && camera::snapshot().frames == 0);
    getHook = nullptr; auto f = captureOne(); assert(f.acquisition_id == 2 && f.id == 1); releaseOne(f);
  } else if (scenario == "init-late") {
    initHook = lateGet; unchangedFailure(Code::timeout, nowUsFake + 1000);
    assert(inits == 2 && frameGets == 0 && !frameBorrowed);
  } else if (scenario == "limit-bytes") {
    fakeFrame.len = psram ? camera::MAX_JPEG_PSRAM : camera::MAX_JPEG_DRAM;
    jpeg[fakeFrame.len - 2] = 0xff; jpeg[fakeFrame.len - 1] = 0xd9;
    auto f = captureOne(); assert(f.jpeg.size == fakeFrame.len); releaseOne(f);
  } else if (scenario.find("invalid-") == 0 || scenario == "acquisition-gap") {
    if (scenario == "invalid-length") fakeFrame.len = (psram ? camera::MAX_JPEG_PSRAM : camera::MAX_JPEG_DRAM) + 1;
    else if (scenario == "invalid-null") fakeFrame.buf = nullptr;
    else if (scenario == "invalid-head") jpeg[0] = 0;
    else if (scenario == "invalid-tail") jpeg[3] = 0;
    else if (scenario == "invalid-width") fakeFrame.width = 65537;
    else if (scenario == "invalid-height") fakeFrame.height = 481;
    else if (scenario == "invalid-format") fakeFrame.format = 99;
    else if (scenario == "invalid-seconds") fakeFrame.timestamp.tv_sec = -1;
    else if (scenario == "invalid-micros") fakeFrame.timestamp.tv_usec = 1000000;
    else if (scenario == "invalid-future") fakeFrame.timestamp.tv_sec = 9;
    else if (scenario == "invalid-overflow") fakeFrame.timestamp.tv_sec = std::numeric_limits<decltype(fakeFrame.timestamp.tv_sec)>::max();
    else fakeFrame.len = 3;
    unchangedFailure(Code::invalid, nowUsFake + 1000000);
    assert(returns == 1 && !frameBorrowed && camera::snapshot().frames == 0);
    fakeFrame = {jpeg, 4, 640, 480, PIXFORMAT_JPEG, {1, 0}}; jpeg[0] = 0xff; jpeg[3] = 0xd9;
    auto f = captureOne(); assert(f.acquisition_id == 2 && f.id == 1); releaseOne(f);
  } else if (scenario == "stream-pause") {
    sendHook = pauseDuringSend;
    assert(request("/stream:0") == ESP_FAIL);
    assert(chunks == 3 && frameGets == 1 && returns == 1 && deinits == 2 && !driverAllocated);
    assert(camera::framesServed() == 1);
  } else if (scenario.find("stream-failure") == 0) {
    failChunk = scenario.back() - '0';
    assert(request("/stream:0") == ESP_FAIL);
    assert(chunks == failChunk && returns == 1 && !frameBorrowed && camera::framesServed() == 0);
  } else if (scenario == "capture-disconnect") {
    sendOk = false;
    assert(request("/capture:0") == ESP_FAIL && returns == 1 && !frameBorrowed);
    assert(camera::snapshot().frames == 1 && camera::framesServed() == 0);
  } else if (scenario == "driver-busy") {
    getHook = busyGet; auto f = captureOne(); getHook = nullptr; releaseOne(f);
  } else if (scenario == "counter-exhaustion") {
    camera::leaseCounter = UINT64_MAX; unchangedFailure(Code::full, nowUsFake + 1000000);
    camera::leaseCounter = 0; camera::acquisitionCounter = UINT64_MAX;
    unchangedFailure(Code::full, nowUsFake + 1000000);
    camera::acquisitionCounter = 0; camera::generation = UINT64_MAX;
    unchangedFailure(Code::not_ready, nowUsFake + 1000000);
    assert(frameGets == 0 && returns == 0 && inits == 1);
  } else if (scenario == "snapshot-stress") {
    nowUsFake = (uint64_t(1) << 40) + 123456; nowMs = uint32_t(nowUsFake / 1000);
    fakeFrame.timestamp.tv_sec = decltype(fakeFrame.timestamp.tv_sec)(nowUsFake / 1000000);
    fakeFrame.timestamp.tv_usec = decltype(fakeFrame.timestamp.tv_usec)(nowUsFake % 1000000);
    const uint64_t expectedTime = nowUsFake;
    std::atomic<bool> done{false};
    std::thread reader([&] {
      while (!done.load()) {
        auto h = camera::snapshot();
        if (h.last_reason.present && h.last_reason.value == Code::busy) { assert(h.generation == 0); continue; }
        assert(h.inflight <= 1);
        if (h.inflight) assert(h.powered && h.state == State::capturing && h.frames > 0);
        if (h.last_frame_us.present) assert(h.last_frame_us.value == expectedTime);
      }
    });
    for (int i = 0; i < 10000; ++i) { auto f = captureOne(); releaseOne(f); }
    done = true; reader.join();
    assert(returns == 10000 && camera::snapshot().frames == 10000);
  } else assert(false);
  assert(!locked && !frameBorrowed);
#endif
}
