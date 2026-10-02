"""Real firmware owner and selected protocol, deterministic clocks/socket SDK only."""
from pathlib import Path
import importlib.util
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).parent
spec = importlib.util.spec_from_file_location("liveness_sdk", ROOT / "host/tests/foundation/test_native_network_binding.py")
SDK = importlib.util.module_from_spec(spec)
spec.loader.exec_module(SDK)


@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    build = tmp_path_factory.mktemp("liveness")
    compiler = shutil.which("clang++") or shutil.which("g++")
    assert compiler, "Native C++ compiler required"
    sockets = SDK.SOCKETS + '''
extern "C" int test_fcntl(int,int,...);
extern "C" int test_select(int,fd_set*,fd_set*,fd_set*,timeval*);
#define fcntl(...) test_fcntl(__VA_ARGS__)
#define select(...) test_select(__VA_ARGS__)
// Exercise ESP lwIP's seconds-based options even on non-ESP test hosts.
#ifndef TCP_KEEPIDLE
#define TCP_KEEPIDLE 0x703
#endif
#ifndef TCP_KEEPINTVL
#define TCP_KEEPINTVL 0x704
#endif
#ifndef TCP_KEEPCNT
#define TCP_KEEPCNT 0x705
#endif
'''
    files = {
        "Arduino.h": SDK.ARDUINO, "WiFi.h": SDK.WIFI, "ArduinoOTA.h": SDK.OTA,
        "fleet_config.h": SDK.CONFIG, "lwip/sockets.h": sockets,
        "esp_timer.h": '#pragma once\n#include <stdint.h>\nextern uint64_t nowUs;\ninline int64_t esp_timer_get_time() { return int64_t(nowUs); }\n',
        "esp_system.h": '#pragma once\nenum esp_reset_reason_t { ESP_RST_UNKNOWN, ESP_RST_POWERON, ESP_RST_EXT, ESP_RST_SW, ESP_RST_PANIC, ESP_RST_INT_WDT, ESP_RST_TASK_WDT, ESP_RST_WDT, ESP_RST_DEEPSLEEP, ESP_RST_BROWNOUT, ESP_RST_SDIO };\ninline esp_reset_reason_t esp_reset_reason() { return ESP_RST_POWERON; }\n',
        "freertos/FreeRTOS.h": '#pragma once\ninline bool xPortInIsrContext() { return false; }\n',
    }
    files['esp_wifi.h'] = SDK.ESP_WIFI
    for name, content in files.items():
        path = build / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    common = [compiler, "-std=c++11", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
              "-I", str(build), "-I", str(ROOT / "include"), "-I", str(ROOT / "src")]
    executable = build / "liveness"
    result = subprocess.run([*common, "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
                             str(HERE / "liveness_harness.cpp"), str(ROOT / "src/network/diagnostics.cpp"),
                             "-o", str(executable)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return executable


@pytest.mark.parametrize("scenario", [
    "connect-latency", "connect-timeout", "connect-wrap", "connect-late-ready",
    "configured-connect", "configured-handshake", "invalid-config", "wrong-config-robot",
    "handshake-independent", "welcome-edge", "welcome-late", "welcome-wrap-edge", "welcome-wrap-late",
    "handshake-activity", "progress", "stall", "stall-wrap", "zero-write", "append-no-progress",
    "peer-silence", "peer-wrap", "peer-late", "activity", "partial-no-activity", "replay-no-activity",
    "bad-auth", "bad-identity", "bad-framing", "stale-drive", "lease-bound", "sequence-wrap",
    "keepalive", "keepalive-failure", "reconnect-reset", "v2-activity", "v2-domain-rejection",
    "v2-replay", "v2-sequence-wrap", "v2-wrong-boot", "v2-wrong-auth",
    "negotiation-latency", "negotiation-timeout", "negotiation-drain-timeout", "require-timeout",
])
def test_firmware_liveness(binary, scenario):
    subprocess.run([str(binary), scenario], check=True, capture_output=True, text=True, timeout=10)
