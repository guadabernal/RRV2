"""Actual firmware diagnostics/network with SDK callbacks and deterministic sockets."""
from pathlib import Path
import importlib.util
import shutil
import subprocess
import pytest

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).parent
spec = importlib.util.spec_from_file_location("network_sdk", ROOT / "host/tests/foundation/test_native_network_binding.py")
SDK = importlib.util.module_from_spec(spec)
spec.loader.exec_module(SDK)


@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    build = tmp_path_factory.mktemp("diagnostics")
    compiler = shutil.which("clang++") or shutil.which("g++")
    assert compiler
    wifi = SDK.WIFI.replace("struct WiFiEventInfo_t {", "struct WiFiEventInfo_t { char secret[128];")
    wifi = wifi.replace("int state=WL_CONNECTED;", "int state=WL_CONNECTED, rssi=-40, reads=0, registrations=0;")
    wifi = wifi.replace("eventCallback = callback;", "eventCallback = callback; ++registrations;")
    wifi = wifi.replace("return -40;", "++reads; return rssi;")
    arduino = SDK.ARDUINO.replace("return 200000;", "++heapReads; return 200000;").replace("struct Esp {", "extern int heapReads;\nstruct Esp {")
    sockets = SDK.SOCKETS + '''
extern "C" int test_fcntl(int,int,...);
extern "C" int test_select(int,fd_set*,fd_set*,fd_set*,timeval*);
#define fcntl(...) test_fcntl(__VA_ARGS__)
#define select(...) test_select(__VA_ARGS__)
'''
    files = {
        "Arduino.h": arduino, "WiFi.h": wifi, "ArduinoOTA.h": SDK.OTA,
        "fleet_config.h": SDK.CONFIG.replace('"rrv2-build-check"', '"SECRET_SSID_CANARY"').replace('RRV2_WIFI_PASSWORD ""', 'RRV2_WIFI_PASSWORD "SECRET_PASSWORD_CANARY"'),
        "lwip/sockets.h": sockets,
        "esp_timer.h": '#include "Arduino.h"\ninline int64_t esp_timer_get_time() { return int64_t(nowMs)*1000; }\n',
        "esp_system.h": '#pragma once\nenum esp_reset_reason_t { ESP_RST_UNKNOWN, ESP_RST_POWERON, ESP_RST_EXT, ESP_RST_SW, ESP_RST_PANIC, ESP_RST_INT_WDT, ESP_RST_TASK_WDT, ESP_RST_WDT, ESP_RST_DEEPSLEEP, ESP_RST_BROWNOUT, ESP_RST_SDIO };\ninline esp_reset_reason_t esp_reset_reason() { return ESP_RST_BROWNOUT; }\n',
        "freertos/FreeRTOS.h": '#pragma once\nextern bool isr;\ninline bool xPortInIsrContext() { return isr; }\n',
    }
    files['esp_wifi.h'] = SDK.ESP_WIFI
    for name, text in files.items():
        path = build / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    common = [compiler, "-std=c++11", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-I", str(build), "-I", str(ROOT / "include"), "-I", str(ROOT / "src")]
    executable = build / "diagnostics"
    result = subprocess.run([*common, "-fsanitize=address,undefined", "-fno-omit-frame-pointer", str(HERE / "diagnostics_harness.cpp"), str(ROOT / "src/network/diagnostics.cpp"), "-o", str(executable)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    result = subprocess.run([*common, "-fno-inline", "-fstack-usage", "-c", str(ROOT / "src/network/diagnostics.cpp"), "-o", str(build / "diagnostics.o")], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    symbols = subprocess.run(["nm", "-u", str(build / "diagnostics.o")], check=True, capture_output=True, text=True).stdout
    assert not any(name in symbols for name in ("__Znwm", "__Znam", "_malloc", "_calloc", "_realloc"))
    rows = [line.split("\t") for report in build.glob("*.su") for line in report.read_text().splitlines()]
    assert rows and all(row[2] == "static" and int(row[1]) <= 1536 for row in rows), rows
    return executable


@pytest.mark.parametrize("scenario", ["sampling", "events", "offline", "ingress", "ring", "zero", "budget", "isr", "identity", "redaction", "symbols", "queue", "recv", "send", "connect", "socket", "getsockopt", "select", "peer", "deadlines", "connect-timeout", "send-stall", "auth", "framing", "policy", "rssi", "callback-isr", "counter"])
def test_actual_firmware_diagnostics(binary, scenario):
    subprocess.run([str(binary), scenario], check=True, capture_output=True, text=True)
