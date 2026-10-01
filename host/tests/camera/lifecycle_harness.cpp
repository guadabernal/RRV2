#include "Arduino.h"
#include "esp_http_server.h"
#include "camera/camera_stream.h"
#include <string>

uint32_t nowMs = 0, freeHeap = 200000;
int mutexCreates = 0, inits = 0, deinits = 0, frameGets = 0, returns = 0;
int starts80 = 0, starts81 = 0, errors = 0, chunks = 0;
bool mutexOk = true, locked = false, psram = false;
bool cameraOk = true, frameOk = true, driverAllocated = false, frameBorrowed = false;
bool server80Ok = true, server81Ok = true, sendOk = true;
void (*initHook)() = nullptr;
void (*sendHook)() = nullptr;
Esp ESP;
std::map<std::string, Handler> routes;
std::string response;
using State = camera::LifecycleState;

int request(const char *path) {
  assert(routes.count(path));
  httpd_req_t r;
  return routes.at(path)(&r);
}
void healthyBoot() {
  assert(camera::boot());
  assert(camera::detected() && !camera::online());
  assert(camera::lifecycleState() == State::OFF);
  assert(inits == 1 && deinits == 1 && freeHeap == 200000);
  assert(starts80 == 1 && starts81 == 1 && routes.size() == 7);
}
void busyHook() {
  assert(camera::lifecycleState() == State::INITIALIZING);
  assert(std::string(camera::health()) == "initializing");
  assert(!camera::reset());
  camera::service(); // must neither wait for the mutex nor recursively initialize
}
void borrowedHook() {
  assert(camera::lifecycleState() == State::CAPTURING);
  assert(!camera::reset());
  nowMs += 30001;
  camera::service();
  assert(driverAllocated && frameBorrowed);
}
int main(int argc, char **argv) {
  assert(argc == 2);
  const std::string scenario = argv[1];
  if (!CAMERA_OV) {
    for (int i = 0; i < 10; ++i) {
      assert(!camera::boot() && !camera::begin() && !camera::reset());
      camera::service(); camera::startServer();
      assert(!camera::detected() && !camera::online());
      assert(camera::lifecycleState() == State::OFF);
      assert(camera::framesServed() == 0 && std::string(camera::health()) == "none");
    }
    assert(inits == 0 && mutexCreates == 0 && starts80 == 0 && starts81 == 0);
    return 0;
  }
  if (scenario == "mutex-failure") {
    mutexOk = false;
    assert(!camera::boot());
    assert(camera::lifecycleState() == State::FAULT);
    assert(request("/health:0") == ESP_OK && response == "camera mutex unavailable");
    assert(request("/reset:1") == ESP_FAIL);
    assert(request("/capture:0") == ESP_FAIL);
    for (int i = 0; i < 1000; ++i) { camera::boot(); camera::service(); }
    assert(mutexCreates == 1 && inits == 0 && starts80 == 1 && starts81 == 1);
    nowMs += 30000;
    assert(!camera::reset() && mutexCreates == 2);
    mutexOk = true;
    assert(!camera::reset() && mutexCreates == 2);
    nowMs += 30000;
    assert(camera::reset() && mutexCreates == 3);
    assert(request("/capture:0") == ESP_OK && inits == 1);
  } else if (scenario == "startup-recovery" || scenario == "cooldown" ||
             scenario == "wrap" || scenario == "reset") {
    if (scenario == "wrap") nowMs = UINT32_MAX - 100;
    cameraOk = false;
    assert(!camera::boot());
    assert(camera::lifecycleState() == State::BACKOFF && inits == 1 && deinits == 1);
    assert(request("/health:0") == ESP_OK && response.find("failed") != std::string::npos);
    for (int i = 0; i < 1000; ++i) {
      assert(request("/capture:0") == ESP_FAIL); camera::service();
    }
    assert(inits == 1 && freeHeap == 200000);
    nowMs += 29999;
    assert(request("/capture:0") == ESP_FAIL && inits == 1);
    nowMs += 1;
    if (scenario == "startup-recovery" || scenario == "wrap") {
      cameraOk = true;
      assert(request("/capture:0") == ESP_OK);
      assert(camera::detected() && camera::online() && camera::framesServed() == 1);
      assert(inits == 2 && returns == 1 && camera::lifecycleState() == State::READY);
    } else {
      assert(request("/capture:0") == ESP_FAIL && inits == 2);
      nowMs += 30000;
      assert(request("/capture:0") == ESP_FAIL && inits == 3);
      assert(camera::lifecycleState() == State::FAULT);
      const uint32_t thirdFailure = nowMs;
      if (scenario == "reset") {
        for (int i = 0; i < 1000; ++i) {
          assert(request("/reset:1") == ESP_OK);
          assert(request("/capture:0") == ESP_FAIL);
        }
        assert(inits == 3 && freeHeap == 200000);
        nowMs = thirdFailure + 30000;
      } else {
        nowMs = thirdFailure + 299999;
        assert(request("/capture:0") == ESP_FAIL && inits == 3);
        nowMs += 1;
      }
      cameraOk = true;
      assert(request("/capture:0") == ESP_OK && inits == 4);
    }
  } else if (scenario == "heap") {
    freeHeap = 79999;
    assert(!camera::boot());
    assert(inits == 0 && camera::lifecycleState() == State::BACKOFF);
    for (int i = 0; i < 1000; ++i) assert(request("/capture:0") == ESP_FAIL);
    assert(inits == 0 && freeHeap == 79999);
    freeHeap = 200000;
    nowMs = 30000;
    assert(request("/capture:0") == ESP_OK && inits == 1);
  } else if (scenario == "server-recovery" || scenario == "stream-server-recovery") {
    server80Ok = scenario != "server-recovery";
    server81Ok = !server80Ok;
    assert(camera::boot());
    for (int i = 0; i < 1000; ++i) { camera::service(); camera::startServer(); }
    assert(starts80 == 1 && starts81 == 1);
    server80Ok = server81Ok = true;
    nowMs += 30000; camera::service();
    assert(starts80 == (scenario == "server-recovery" ? 2 : 1));
    assert(starts81 == (scenario == "stream-server-recovery" ? 2 : 1));
    assert(routes.size() == 7 && inits == 1);
  } else {
    psram = scenario == "psram";
    healthyBoot();
    if (scenario == "idempotent") {
      for (int i = 0; i < 1000; ++i) { camera::boot(); camera::service(); camera::startServer(); }
      assert(inits == 1 && deinits == 1 && mutexCreates == 1 && starts80 == 1 && starts81 == 1);
    } else if (scenario == "capture-failure") {
      frameOk = false;
      assert(request("/capture:0") == ESP_FAIL);
      assert(inits == 2 && deinits == 2 && freeHeap == 200000);
      assert(camera::lifecycleState() == State::BACKOFF && !camera::online());
      assert(request("/capture:0") == ESP_FAIL && inits == 2);
      nowMs += 30000; frameOk = true;
      assert(request("/capture:0") == ESP_OK && inits == 3);
    } else {
      if (scenario == "busy") initHook = busyHook;
      if (scenario == "borrowed-reset") sendHook = borrowedHook;
      if (scenario == "send-failure" || scenario == "stream-failure") sendOk = false;
      assert(request(scenario == "stream-failure" ? "/stream:0" : "/capture:0") == (sendOk ? ESP_OK : ESP_FAIL));
      assert(returns == 1 && !frameBorrowed && camera::framesServed() == (sendOk ? 1u : 0u));
      assert(camera::lifecycleState() == State::READY);
      sendHook = nullptr; initHook = nullptr;
      if (scenario == "idle") {
        nowMs += 29999; camera::service(); assert(camera::online());
        nowMs += 1; camera::service(); assert(!camera::online());
      } else {
        assert(camera::reset()); assert(!camera::online());
      }
      assert(freeHeap == 200000);
    }
  }
  assert(!locked && !frameBorrowed);
}
