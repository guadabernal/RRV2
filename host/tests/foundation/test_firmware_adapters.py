"""Compile the real USB adapter/composition with fake services; no hardware I/O."""
from pathlib import Path
import importlib.util
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "host"))
from protocol import cobs_encode, cobs_decode

# Reuse only the existing fake sensor declarations, not its harness/implementation.
_spec = importlib.util.spec_from_file_location(
    "sensor_fakes", Path(__file__).with_name("test_sensor_extraction.py"))
_fakes = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fakes)

ARDUINO = r'''
#pragma once
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <ctype.h>
#include <stdarg.h>
#include <assert.h>
#include <vector>
#include <string>
class Print;
#define OUTPUT 1
#include <mutex>
struct portMUX_TYPE { std::mutex mutex; int held=0; };
#define portMUX_INITIALIZER_UNLOCKED {}
inline int &criticalDepth() { static thread_local int value=0; return value; }
inline void portENTER_CRITICAL(portMUX_TYPE *mux) { mux->mutex.lock(); assert(!mux->held); ++mux->held; ++criticalDepth(); }
inline void portEXIT_CRITICAL(portMUX_TYPE *mux) { assert(mux->held==1); --mux->held; --criticalDepth(); mux->mutex.unlock(); }
#define LOW 0
#define HIGH 1
extern uint32_t nowMs;
extern std::vector<std::string> events;
inline uint32_t millis() { return nowMs; }
inline uint32_t micros() { return nowMs * 1000; }
inline void delay(uint32_t ms) { nowMs += ms; }
inline void delayMicroseconds(uint32_t) {}
inline void pinMode(int, int) {}
inline void digitalWrite(int, int) {}
inline int digitalRead(int) { return HIGH; }
struct SerialType {
 bool open = true, shortWrite = false;
 std::string input;
 std::vector<std::vector<uint8_t>> writes;
 explicit operator bool() const { return open; }
 void begin(int baud) { assert(baud == 921600); events.push_back("serial"); }
 void setTxTimeoutMs(int ms) { assert(ms == 10); events.push_back("serial-timeout"); }
 int available() { return input.size(); }
 int read() { auto c = input.front(); input.erase(0, 1); return c; }
 size_t write(const uint8_t *p, size_t n) { writes.emplace_back(p, p+n); return shortWrite ? n-1 : n; }
};
extern SerialType Serial;
struct Esp { uint32_t getFreeHeap() { return 200000; } };
extern Esp ESP;
'''
WIFI = r'''
#pragma once
#include "Arduino.h"
#define WL_CONNECTED 3
struct Address { std::string toString() { return "127.0.0.1"; } };
struct Wifi {
 int status() { events.push_back("wifi-status"); return WL_CONNECTED; }
 std::string SSID() { return "build-check"; }
 Address localIP() { return {}; }
 int RSSI() { return -40; }
 int getTxPower() { return 44; }
};
extern Wifi WiFi;
'''
BOARD = r'''
#pragma once
#define TOF_COUNT 3
#define TOF_ENABLE_PIN 21
#define LED_GATE_PIN -1
#define I2C1_SDA_PIN 8
#define I2C1_SCL_PIN 7
#define RRV2_BOARD_NAME "fake"
#define RRV2_HAS_MOTORS 1
'''
RESET = r'''
#pragma once
enum esp_reset_reason_t { ESP_RST_POWERON, ESP_RST_SW, ESP_RST_PANIC,
 ESP_RST_INT_WDT, ESP_RST_TASK_WDT, ESP_RST_WDT, ESP_RST_BROWNOUT, ESP_RST_DEEPSLEEP };
inline esp_reset_reason_t esp_reset_reason() { return ESP_RST_POWERON; }
'''
HARNESS = r'''
#include "Arduino.h"
#include "WiFi.h"
#include "protocol/usb.h"
#include "app/runtime.h"
#include "sensors/service.h"
#include "estimation/service.h"
#include "navigation/service.h"
#include "control/motors.h"
#include "control/service.h"
#include "fleet_network.h"
#include "network/fleet_network.h"
#include "network/diagnostics.h"
#include "camera_stream.h"
#include "camera/camera_stream.h"
#include "fleet_wire.h"
#include "protocol/fleet_wire.h"
#include <iostream>
#include <type_traits>

using Begin = void (*)(void (*)(int, int, uint16_t), void (*)(),
                      void (*)(int16_t, int16_t, uint16_t), void (*)(const FleetSpeedConfig &));
static_assert(std::is_same<decltype(static_cast<Begin>(&fleetBegin)), Begin>::value, "legacy callback ABI");
static_assert(std::is_same<decltype(&camera::begin), bool (*)()>::value, "camera begin ABI");
static_assert(std::is_same<decltype(&camera::startServer), void (*)()>::value, "camera service ABI");
uint32_t nowMs = 100;
std::vector<std::string> events;
SerialType Serial;
Esp ESP;
Wifi WiFi;
TwoWire Wire, Wire1;
bool owns = false, updating = false, cameraOk = true, sensorOk = true, profileExercise=false;
sensors::Config config;
sensors::Hooks hooks;
SparkFun_VL53L5CX sensor;
imu::Sample sample;
FleetSpeedConfig speed = {{1,-1},{-1,1},0,0,0,0};
namespace sensors {
#if defined(RRV2_SENSOR_COMMAND_QUEUE_API) && RRV2_SENSOR_COMMAND_QUEUE_API==1 && !defined(RRV2_ACQUISITION_CUSTOM_OWNER)
// Explicit inert owner in the composition fixture; actual worker lives in its
// own source fixture. Never switch a bound failed admission back to drivers.
protocol::Result submitUsbCommand(const char *,const char *) { return {protocol::Code::unsupported}; }
bool takeUsbReply(usb::SensorCommandReply &) { return false; }
#endif
bool captureConfiguration(protocol::Revision &,uint64_t &){return false;}
Config &configuration() { return config; }
SparkFun_VL53L5CX &primary() { return sensor; }
void bind(const Hooks &h) {
 assert(h.log == usb::logf && h.ack == usb::ack && h.banner == usb::printBanner);
 assert(h.usbFrame == usb::sendFrame && h.frameLed == static_cast<void (*)(uint8_t &,uint8_t &)>(usb::captureFrameLed));
 hooks = h; events.push_back("bind");
}
void begin() { events.push_back("sensors-begin"); }
void serviceTofBringUp() { events.push_back("bringup"); }
void retryTofIfAbsent() { events.push_back("retry"); }
void serviceSensorPower() { events.push_back("power"); }
void pollImu() { events.push_back("imu-poll"); }
void acquire(uint32_t &us) { us += profileExercise?123000:123; events.push_back("acquire"); }
bool danceStop() { events.push_back("dance-stop"); return true; }
bool danceStart() {
 events.push_back("dance-start"); config.resolution = sensor.resolution;
 config.freq_hz = sensor.frequency; config.integration_ms = sensor.integration;
 config.sharpener = sensor.sharpener; config.target_order = int(sensor.target);
 config.ranging_mode = int(sensor.mode); return true;
}
bool online() { return sensorOk; }
bool present(int) { return sensorOk; }
uint32_t busHz() { return 400000; }
uint32_t sequence() { return 42; }
const imu::Sample &lastImu() { return sample; }
}
namespace diagnostics { Health snapshot() { return {}; } }
namespace estimation {
void begin() { events.push_back("estimation-begin"); }
void service() { events.push_back("estimation-service"); if(profileExercise)nowMs+=17; }
protocol::Result requestReset() { return {protocol::Code::unsupported}; }
}
namespace navigation {
void bindFeatureEmitter(protocol::Submit (*emit)(const protocol::FeatureEvent &)) { assert(emit == fleetEmitFeature); }
protocol::Result dispatchFeature(const protocol::WireReservation &, protocol::FeatureReplyBuffer &) { return {protocol::Code::unsupported}; }
protocol::Result dispatchNavigation(const protocol::navigation::Request &, protocol::FeatureReplyBuffer &) { return {protocol::Code::unsupported}; }
protocol::Result transportRetired(){return {protocol::Code::unsupported};}
uint64_t implementedFeatures(){return 0;}
void begin() { events.push_back("navigation-begin"); }
void service() { events.push_back("navigation-service"); }
}
namespace control {
#if defined(RRV2_CONTROL_LOCAL_API) && RRV2_CONTROL_LOCAL_API==1 && !defined(RRV2_LOCAL_CUSTOM_OWNER)
protocol::Result startLocal() { return {protocol::Code::unsupported}; }
void serviceLocal() { events.push_back("local-service"); }
protocol::Result transportRetired() { return {protocol::Code::unsupported}; }
#endif
void bindFeatureEmitter(FeatureEmitter emit) { assert(emit == fleetEmitFeature); }
protocol::Result dispatchFeature(const protocol::FeatureRequest &, protocol::FeatureReplyBuffer &) { return {protocol::Code::unsupported}; }
bool readRevision(protocol::Revision &out) { out.config_epoch = 42; return true; }
bool configurationMatches(const protocol::Revision&){return false;}
namespace local {protocol::Result safetyEpoch(uint64_t&){return {protocol::Code::not_ready};}}
bool readPolicyConfig(protocol::PolicyConfig &out) { out.robot_id = 99; return true; }
protocol::Result readLocalConfig(configuration::LocalConfig &) { return {protocol::Code::not_ready}; }
bool captureState(protocol::StateSample &out) { out.encoder_left = 1234; return true; }
bool preOriginAvailable() { return false; }
void createMotorMutex() { events.push_back("mutex"); }
void beginMotors() { events.push_back("motors-begin"); }
void driveBoth(int l, int r, uint16_t ms) {
 events.push_back("drive:"+std::to_string(l)+":"+std::to_string(r)+":"+std::to_string(ms));
}
void driveSpeed(int16_t l, int16_t r, uint16_t ms) {
 events.push_back("speed:"+std::to_string(l)+":"+std::to_string(r)+":"+std::to_string(ms));
}
void configureSpeed(const FleetSpeedConfig &) {}
void stopAllMotors() { events.push_back("stop-motors"); }
void driveSingle(bool l, int p, uint32_t ms) {
 events.push_back("single:"+std::to_string(l)+":"+std::to_string(p)+":"+std::to_string(ms));
}
void motorService() { events.push_back("motor-service"); }
int32_t encoderCount(bool l) { return l ? 123 : -45; }
int8_t motorPercent(bool l) { return l ? 12 : -34; }
const FleetSpeedConfig &speedConfig() { return speed; }
bool takeSpeedFault(bool l) { events.push_back(l ? "fault-left" : "fault-right"); return false; }
}
void fleetBegin(void (*drive)(int,int,uint16_t), void (*stop)(),
 void (*driveSpeed)(int16_t,int16_t,uint16_t), void (*configure)(const FleetSpeedConfig &)) {
 assert(drive == control::driveBoth && stop == control::stopAllMotors);
 assert(driveSpeed == control::driveSpeed && configure == control::configureSpeed);
 events.push_back("fleet-begin");
}
void fleetBegin(void (*drive)(int,int,uint16_t), void (*stop)(),
 void (*driveSpeed)(int16_t,int16_t,uint16_t), void (*configure)(const FleetSpeedConfig &),
 const protocol::FeatureHooks &hooks) {
 assert(hooks.control == control::dispatchFeature && hooks.navigation == navigation::dispatchFeature && hooks.path == navigation::dispatchNavigation);
 assert(hooks.read_revision == control::readRevision && hooks.read_config == control::readPolicyConfig);
 assert(hooks.sample_stamp == static_cast<bool(*)(uint8_t,uint8_t,uint32_t,protocol::SampleStamp&)>(protocol::absent));
 protocol::Revision revision = {}; assert(hooks.read_revision(revision) && revision.config_epoch == 42);
 protocol::PolicyConfig cfg = {}; assert(hooks.read_config(cfg) && cfg.robot_id == 99);
 protocol::StateSample state = {}; assert(hooks.capture_state(state).ok() && state.encoder_left == 1234);
 protocol::SampleStamp stamp = {}; assert(!hooks.sample_stamp(7, 0, 987, stamp));
 fleetBegin(drive, stop, driveSpeed, configure);
}
#if defined(RRV2_CONTROL_LOCAL_API) && RRV2_CONTROL_LOCAL_API==1 && !defined(RRV2_LOCAL_CUSTOM_OWNER)
protocol::Result fleetBindTransportRetirement(protocol::Result (*callback)()) {
 assert(callback==navigation::transportRetired);return {protocol::Code::ok};
}
#endif
protocol::Submit fleetEmitFeature(const protocol::FeatureEvent &) { return {false, 0, 0, {}}; }
void fleetPoll(int32_t l, int32_t r, int8_t pl, int8_t pr, bool online, bool stream, uint32_t seq) {
 assert(l == 123 && r == -45 && pl == 12 && pr == -34);
 assert(online == sensorOk && stream == config.streaming && seq == 42);
 events.push_back("fleet-poll");
}
bool fleetCurrentSession(protocol::Identity &,uint64_t &){return false;}
void fleetSendStampedTof(uint8_t,const uint8_t*,size_t,const protocol::SampleStamp*,uint32_t){}
void fleetSendStampedImu(uint32_t,const float*,const float*,const float*,uint8_t,const protocol::SampleStamp*,uint32_t){}
void fleetSendLog(const char *s) { events.push_back(std::string("log:")+s); }
bool fleetOwnsMotors() { return owns; }
bool fleetUpdating() { return updating; }
void fleetStopSession() { events.push_back("stop-session"); }
uint32_t fleetDroppedFrames() { return 7; }
FleetDeliveryStats fleetDeliveryStats() { FleetDeliveryStats out;out.coalesced=out.capacity=out.invalid_metadata=UINT64_MAX;return out; }
const char *fleetRobotId() { return "fake-id"; }
namespace imu {
bool online() { return false; }
Stats stats() { return {}; }
bool latest(Sample &s) { s = sample; return true; }
void hold(int) {}
int intLevel() { return 1; }
}
#if CAMERA_OV
namespace camera {
bool boot() {
 events.push_back("camera-boot");
 const bool ok = begin();
 if (ok) startServer();
 return ok;
}
bool begin() { events.push_back("camera-begin"); return cameraOk; }
void startServer() { events.push_back("camera-server"); }
void service() { events.push_back("camera-service"); }
bool online() { return false; }
bool detected() { return cameraOk; }
uint32_t framesServed() { return 0; }
const char *sensorName() { return "fake-camera"; }
const char *health() { return "off"; }
}
#endif
void dump() {
 for (const auto &w : Serial.writes) {
  for (auto b : w) printf("%02x", b);
  puts("");
 }
}
int main(int argc, char **argv) {
 assert(argc >= 2); std::string mode = argv[1];
 if (mode == "wire") {
  std::vector<uint8_t> p; unsigned x;
  while (std::cin >> x) p.push_back(x);
  usb::sendFrame(p.data(), p.size()); dump();
 } else if (mode == "commands") {
  owns = argc > 2 && std::string(argv[2]) == "owned";
  updating = argc > 2 && std::string(argv[2]) == "ota";
  Serial.input = std::string(std::istreambuf_iterator<char>(std::cin), {});
  usb::initializeLed(); usb::pollCommands(); dump();
  for (const auto &e : events) std::cerr << e << '\n';
 } else if (mode == "setup" || mode == "wait") {
  cameraOk = argc < 3 || std::string(argv[2]) != "fail";
  sensorOk = false; // camera boot is after, but not conditional on, ToF success.
  if (mode == "wait") Serial.open = false;
  app::setup();
  assert(nowMs == (mode == "wait" ? 3100u : 100u));
  for (const auto &e : events) std::cout << e << '\n';
 } else if (mode == "loop") {
  nowMs = 1000; Serial.input = "MOT STOP\n"; config.streaming = false; sensorOk = false;
  app::loop();
  for (const auto &e : events) std::cout << e << '\n';
 } else if (mode == "profiler") {
  profileExercise=true;config.streaming=false;sensorOk=false;
  nowMs=1000;app::loop();nowMs=10000;app::loop();dump();
 } else if (mode == "short") {
  Serial.shortWrite = true; usb::ack("first"); Serial.shortWrite = false;
  Serial.open = false; usb::ack("closed"); Serial.open = true;
  usb::printBanner(); dump();
 } else if (mode == "log") {
  std::string s(400, 'x'); usb::logf("%s", s.c_str()); dump();
  for (const auto &e : events) std::cerr << e << '\n';
 } else assert(false);
}
'''


@pytest.fixture(scope="module", params=[(0, 1), (1, 2)], ids=["no-camera-1-target", "camera-2-targets"])
def adapter_binary(tmp_path_factory, request):
    camera, targets = request.param
    compiler = shutil.which("clang++") or shutil.which("g++")
    assert compiler, "Native C++ compiler required for adapter characterization"
    build = tmp_path_factory.mktemp("adapters-native")
    spark = _fakes.SPARK
    files = {"Arduino.h": ARDUINO, "Wire.h": _fakes.WIRE.replace("struct TwoWire {", "class TwoWire { public:"),
             "SparkFun_VL53L5CX_Library.h": spark, "WiFi.h": WIFI,
             "board_config.h": BOARD, "esp_system.h": RESET,
             "esp_timer.h": '#pragma once\n#include "Arduino.h"\ninline int64_t esp_timer_get_time(){return int64_t(nowMs)*1000;}\n',
             "esp_arduino_version.h": "#define ESP_ARDUINO_VERSION_MAJOR 2\n",
             "fleet_config.h": '#pragma once\n#define RRV2_OTA_PASSWORD ""\n',
             "harness.cpp": HARNESS}
    for name, content in files.items():
        (build / name).write_text(content)
    binary = build / "adapters"
    result = subprocess.run([compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror",
                    "-Wno-unused-function", f"-DCAMERA_OV={camera}",
                    f"-DVL53L5CX_NB_TARGET_PER_ZONE={targets}",
                    "-I", str(build), "-I", str(ROOT / "include"), "-I", str(ROOT / "src"),
                    str(ROOT / "src/protocol/usb.cpp"), str(ROOT / "src/app/runtime.cpp"),
                    *([str(ROOT / "src/camera/camera_stream.cpp")] if not camera else []),
                    str(build / "harness.cpp"), "-o", str(binary)],
                   capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return binary, camera, targets


def run(adapter_binary, mode, data="", *args):
    return subprocess.run([str(adapter_binary[0]), mode, *args], input=data,
                          check=True, capture_output=True, text=True)


def frames(output):
    return [cobs_decode(bytes.fromhex(line)[:-1]) for line in output.splitlines()]


@pytest.mark.parametrize("size,zero_every", [(0, 0), (1, 0), (254, 0), (508, 0),
                                              (255, 254), (800, 3), (1318, 0)])
def test_usb_wire_matches_host_codec(adapter_binary, size, zero_every):
    payload = bytes(0 if zero_every and i % zero_every == 0 else i % 255 + 1 for i in range(size))
    result = run(adapter_binary, "wire", " ".join(map(str, payload)))
    assert bytes.fromhex(result.stdout.strip()) == cobs_encode(payload) + b"\0"


def test_maximum_sensor_frame(adapter_binary):
    size = 22 + 32 + 64 * 9 + 64 * adapter_binary[2] * 10
    payload = bytes(i % 256 for i in range(size))
    result = run(adapter_binary, "wire", " ".join(map(str, payload)))
    assert bytes.fromhex(result.stdout.strip()) == cobs_encode(payload) + b"\0"


def test_ascii_routing_overflow_and_ack_sequence(adapter_binary):
    commands = "ping\r\nTAG Mixed Case  \nSTOP\nSTART\n" + "x" * 97 + "PING\nPING\nCFG\n"
    replies = frames(run(adapter_binary, "commands", commands).stdout)
    assert replies[:6] == [b"\x03ACK PONG", b"\x03ACK TAG Mixed Case", b"\x03ACK STOP",
                           b"\x03ACK START", b"\x03ERR command line too long", b"\x03ACK PONG"]
    assert len(replies) == 7
    assert replies[-1] == (b"\x03ACK CFG res=64 freq=10 mode=cont sharp=5 order=strongest integ=5 "
                           b"tag=Mixed Case led=off duty=255 blink=0 stream=1 nbtgt="
                           + str(adapter_binary[2]).encode() + b" i2c_hz=400000 cmd_seq=6")


def test_motor_callback_arguments_and_stop_order(adapter_binary):
    result = run(adapter_binary, "commands", "MOT B 12 -34 50\nMOT L -7 10000\nSPD 123 -456 350\nMOT STOP\nENC\n")
    assert result.stderr.splitlines() == ["drive:12:-34:50", "single:1:-7:10000", "speed:123:-456:350", "stop-motors", "stop-session"]
    assert frames(result.stdout) == [b"\x03ACK MOT B 12 -34 50 enc L=123 R=-45",
        b"\x03ACK MOT L -7 10000 enc L=123 R=-45", b"\x03ACK SPD 123 -456 350 signs m=1,-1 e=-1,1",
        b"\x03ACK MOT STOP", b"\x03ACK ENC L=123 R=-45"]


@pytest.mark.parametrize("guard", ["owned", "ota"])
def test_motion_guard_still_allows_stop(adapter_binary, guard):
    result = run(adapter_binary, "commands", "MOT B 10 100\nSPD 10 10 100\nMOT STOP\n", guard)
    assert result.stderr.splitlines() == ["stop-motors", "stop-session"]
    assert frames(result.stdout) == [b"\x03ERR motors unavailable or owned by WiFi fleet controller"] * 2 + [b"\x03ACK MOT STOP"]


def test_configuration_dance_and_legacy_led(adapter_binary):
    result = run(adapter_binary, "commands", "MODE AUTO\nINTEG 24\nFREQ 15\nLED ON\nLED DUTY 17\nLED OFF\n")
    assert result.stderr.splitlines() == ["dance-stop", "dance-start"] * 3
    assert frames(result.stdout) == [b"\x03ACK MODE AUTO", b"\x03ACK INTEG 24", b"\x03ACK FREQ 15 integ=16 (clamped)",
        b"\x03ERR LED PWM unavailable (banner led_pwm_ok=0)", b"\x03ACK LED DUTY 17", b"\x03ACK LED OFF"]


@pytest.mark.parametrize("camera_result", ["ok", "fail"])
def test_setup_and_camera_failure_order(adapter_binary, camera_result):
    result = run(adapter_binary, "setup", "", camera_result).stdout.splitlines()
    assert result[-2:] == ["estimation-begin", "navigation-begin"]
    result = result[:-2]
    if adapter_binary[1]:
        assert result[8] == "camera-boot"  # app invokes the replaceable owner hook
        result.pop(8)
    assert result[:7] == ["mutex", "motors-begin", "serial", "serial-timeout", "fleet-begin",
                         "log:boot: RRV2 fw (VL53L5CX + interface), protocol v1", "bind"]
    assert result[7] == "sensors-begin"
    if adapter_binary[1]:
        assert result[8] == "camera-begin"
        if camera_result == "ok":
            assert result[9] == "camera-server"
            assert result[10].startswith("log:init: camera fake-camera detected;")
        else:
            assert result[9:] == ["log:init: camera NOT found (expansion board seated? ribbon?)"]
    else:
        assert len(result) == 8


def test_serial_wait_is_bounded_at_three_seconds(adapter_binary):
    run(adapter_binary, "wait")  # native assertion verifies elapsed time with closed CDC


def test_loop_order_even_when_sensors_offline_and_stream_stopped(adapter_binary):
    events = run(adapter_binary, "loop").stdout.splitlines()
    assert events[:4] == ["stop-motors", "stop-session", "motor-service", "wifi-status"]
    assert events[4].startswith("log:wifi: connected")
    expected = ["fault-right", "fault-left"]
    if adapter_binary[1]:
        expected += ["camera-service"]
    assert events[5:] == expected + ["bringup", "retry", "power", "fleet-poll", "imu-poll", "acquire",
                                       "estimation-service", "navigation-service"]


def test_short_write_count_and_closed_usb(adapter_binary):
    replies = frames(run(adapter_binary, "short").stdout)
    assert replies[0] == b"\x03first"
    assert b"\x03closed" not in replies
    assert b"\x02serial_short_writes=1" in replies


def test_log_truncation_and_fleet_fanout(adapter_binary):
    result = run(adapter_binary, "log")
    assert frames(result.stdout) == [b"\x02" + b"x" * 223]
    assert result.stderr.strip() == "log:" + "x" * 223


def test_profiler_measures_services_and_keeps_full_counter_labels(adapter_binary):
    logs = [payload[1:].decode() for payload in frames(run(adapter_binary, "profiler").stdout) if payload[:1] == b"\x02"]
    loop = next(line for line in logs if line.startswith("loop:"))
    services = next(line for line in logs if line.startswith("services:"))
    assert "sensor delivery 12 ms/s" in loop and "tof reads" not in loop
    assert "estimation 1 ms/s, safety 0 ms/s" in services
    for name in ("coalesced", "capacity", "invalid_metadata"):
        assert f"{name}={2**64-1}" in services
    assert len(loop) < 224 and len(services) < 224
