"""Actual app + network + policy, with synthetic SDK/device owners only."""
from pathlib import Path
import importlib.util
import shutil
import subprocess
import pytest

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location('legacy_network_sdk', ROOT/'host/tests/foundation/test_native_network_binding.py')
sdk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sdk)

@pytest.fixture(scope='module')
def native_callers(tmp_path_factory):
    build = tmp_path_factory.mktemp('negotiated-callers')
    arduino = sdk.ARDUINO + '''
inline uint32_t micros() { return nowMs*1000; }
inline void delay(uint32_t n) { nowMs+=n; }
struct SerialPort { void begin(int) {} void setTxTimeoutMs(int) {} operator bool() { return true; } };
extern SerialPort Serial;
'''
    wifi = sdk.WIFI.replace('void persistent(bool)', '''
 struct Text { const char* c_str() { return "synthetic"; } };
 struct Ip { Text toString() { return {}; } };
 Text SSID() { return {}; } Ip localIP() { return {}; } int getTxPower() { return 44; }
 void persistent(bool)''')
    files = {'Arduino.h': arduino, 'WiFi.h': wifi, 'ArduinoOTA.h': sdk.OTA, 'esp_wifi.h': sdk.ESP_WIFI,
             'fleet_config.h': sdk.CONFIG, 'lwip/sockets.h': sdk.SOCKETS,
             'board_config.h': '#pragma once\n',
             'esp_system.h': '#pragma once\nenum esp_reset_reason_t { ESP_RST_UNKNOWN, ESP_RST_POWERON, ESP_RST_EXT, ESP_RST_SW, ESP_RST_PANIC, ESP_RST_INT_WDT, ESP_RST_TASK_WDT, ESP_RST_WDT, ESP_RST_DEEPSLEEP, ESP_RST_BROWNOUT, ESP_RST_SDIO };\ninline esp_reset_reason_t esp_reset_reason() { return ESP_RST_POWERON; }\n',
             'freertos/FreeRTOS.h': '#pragma once\ninline bool xPortInIsrContext() { return false; }\n',
             'esp_timer.h': '#pragma once\n#include "Arduino.h"\ninline int64_t esp_timer_get_time() { return int64_t(nowMs)*1000; }\n',
             'camera_stream.h': '#pragma once\nnamespace camera { inline bool boot() { return false; } inline const char* sensorName() { return "synthetic"; } inline void service() {} }\n',
             'control/service.h': '''#pragma once
#include "protocol/features.h"
#ifdef TEST_CONTROL_CONFIG_FEATURES
#define RRV2_CONTROL_CONFIG_FEATURES TEST_CONTROL_CONFIG_FEATURES
#endif
namespace control {
using FeatureEmitter = protocol::Submit (*)(const protocol::FeatureEvent &);
void bindFeatureEmitter(FeatureEmitter);
protocol::Result dispatchFeature(const protocol::FeatureRequest &, protocol::FeatureReplyBuffer &);
bool readRevision(protocol::Revision &); bool readPolicyConfig(protocol::PolicyConfig &);
bool captureState(protocol::StateSample &);
inline bool preOriginAvailable(){return false;}
inline bool configurationMatches(const protocol::Revision&){return false;}
namespace local {inline protocol::Result safetyEpoch(uint64_t&){return {protocol::Code::not_ready};}}
}
''',
             'sensors/service.h': '''#pragma once
#include "protocol/features.h"
#include "sensors/imu_bno085.h"
namespace sensors {
struct Config { bool streaming=true; }; inline Config& configuration() { static Config c;return c; }
struct Hooks { void (*log)(const char*,...); void (*ack)(const char*); void (*banner)(); void (*usbFrame)(const uint8_t*,size_t); void (*frameLed)(uint8_t&,uint8_t&);  void (*tofDelivery)(uint8_t,const uint8_t*,size_t,const capture::Observation&);void (*imuDelivery)(const imu::Sample&); Hooks(void(*l)(const char*,...),void(*a)(const char*),void(*b)(),void(*u)(const uint8_t*,size_t),void(*f)(uint8_t&,uint8_t&)):log(l),ack(a),banner(b),usbFrame(u),frameLed(f),tofDelivery(nullptr),imuDelivery(nullptr){}};
inline void bind(Hooks) {} inline void begin() {} inline void serviceTofBringUp() {}
inline void retryTofIfAbsent() {} inline void serviceSensorPower() {} inline void pollImu() {}
inline void acquire(uint32_t&) {} inline bool online() { return true; } inline uint32_t sequence() { return 1; }
inline bool captureConfiguration(protocol::Revision &,uint64_t &){return false;}
}
'''}
    for name, content in files.items():
        target = build/name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
    compiler = shutil.which('clang++') or shutil.which('g++')
    common = [compiler, '-std=c++11', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
              '-fsanitize=address,undefined', '-fno-omit-frame-pointer', '-I', str(build),
              '-I', str(ROOT/'include'), '-I', str(ROOT/'src'),
              str(ROOT/'host/tests/fixtures/wire/native_callers.cpp'),
              str(ROOT/'src/network/diagnostics.cpp')]
    binaries = {}
    for mode, camera, declared in [(0, 0, 0), (1, 0, 0), (2, 1, 0),
                                    (0, 0, 3), (1, 0, 3), (2, 1, 3),
                                    (0, 0, 15), (1, 0, 15), (2, 1, 15)]:
        binary = build/f'callers-{mode}-{declared}'
        owner = [f'-DTEST_CONTROL_CONFIG_FEATURES={declared}'] if declared else []
        result = subprocess.run([*common, *owner, f'-DRRV2_PROTOCOL_MODE={mode}', f'-DCAMERA_OV={camera}', '-o', str(binary)], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        binaries[mode, declared] = binary
    invalid = subprocess.run([*common, '-DRRV2_PROTOCOL_MODE=3', '-DCAMERA_OV=0', '-o', str(build/'invalid')], capture_output=True, text=True)
    assert invalid.returncode != 0 and 'RRV2_PROTOCOL_MODE must be' in invalid.stderr
    return binaries

@pytest.mark.parametrize('mode,scenario', [(0,'legacy'), (1,'legacy'), (2,'required'),
    (1,'upgrade'), (2,'upgrade'), (1,'partial'), (2,'partial'),
    (1,'timeout'), (2,'timeout'), (1,'reject'), (2,'reject'),
    (1,'wrong-boot'), (1,'replay')])
def test_actual_native_callers(native_callers, mode, scenario):
    result = subprocess.run([str(native_callers[mode, 0]), scenario], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr

@pytest.mark.parametrize('mode', [0, 1, 2])
@pytest.mark.parametrize('declared', [3, 15])
def test_actual_app_compiled_configuration_owner_declaration(native_callers, mode, declared):
    result = subprocess.run([str(native_callers[mode, declared]), 'legacy' if mode == 0 else 'upgrade'],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize('mode', [1, 2])
@pytest.mark.parametrize('declared', [0, 3, 15])
def test_actual_app_protocol_keepalive_independent_of_control_features(native_callers, mode, declared):
    result = subprocess.run([str(native_callers[mode, declared]), 'heartbeat'], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize('mode', [1, 2])
@pytest.mark.parametrize('declared', [0, 3, 15])
def test_actual_stop_reply_selection_before_first_grant(native_callers, mode, declared):
    result = subprocess.run([str(native_callers[mode, declared]), 'context'], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
