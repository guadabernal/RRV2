"""Actual native reconnect owner; public SDK fakes, seeded clocks and no radio/socket I/O."""
import importlib.util
from pathlib import Path
import shutil
import subprocess
import pytest

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).parent
spec = importlib.util.spec_from_file_location('reconnect_sdk', ROOT/'host/tests/foundation/test_native_network_binding.py')
SDK = importlib.util.module_from_spec(spec)
spec.loader.exec_module(SDK)


@pytest.fixture(scope='module')
def binary(tmp_path_factory):
    build = tmp_path_factory.mktemp('reconnect')
    compiler = shutil.which('clang++') or shutil.which('g++')
    assert compiler
    arduino = SDK.ARDUINO.replace('inline uint32_t esp_random() { static uint32_t n=100; return ++n; }',
                                 'uint32_t test_random();\ninline uint32_t esp_random() { return test_random(); }')
    wifi = SDK.WIFI.replace('struct Wifi {', 'void test_auto(bool); void test_begin(); bool test_disconnect(bool,bool);\nstruct Wifi {')
    wifi = wifi.replace('void setAutoReconnect(bool) {}', 'void setAutoReconnect(bool value) { test_auto(value); }')
    wifi = wifi.replace('void begin(const char*,const char*) {}', 'void begin(const char*,const char*) { test_begin(); }')
    wifi = wifi.replace('(void)wifioff; (void)eraseap; return true;', 'return test_disconnect(wifioff,eraseap);')
    sockets = SDK.SOCKETS + '''
extern "C" int test_fcntl(int,int,...);
extern "C" int test_select(int,fd_set*,fd_set*,fd_set*,timeval*);
#define fcntl(...) test_fcntl(__VA_ARGS__)
#define select(...) test_select(__VA_ARGS__)
'''
    files = {'Arduino.h':arduino, 'WiFi.h':wifi, 'ArduinoOTA.h':SDK.OTA,
             'fleet_config.h':SDK.CONFIG, 'lwip/sockets.h':sockets,
             'esp_timer.h':'#include "Arduino.h"\ninline int64_t esp_timer_get_time() { return int64_t(nowMs)*1000; }\n',
             'esp_system.h':'#pragma once\nenum esp_reset_reason_t { ESP_RST_UNKNOWN, ESP_RST_POWERON, ESP_RST_EXT, ESP_RST_SW, ESP_RST_PANIC, ESP_RST_INT_WDT, ESP_RST_TASK_WDT, ESP_RST_WDT, ESP_RST_DEEPSLEEP, ESP_RST_BROWNOUT, ESP_RST_SDIO };\ninline esp_reset_reason_t esp_reset_reason() { return ESP_RST_POWERON; }\n',
             'freertos/FreeRTOS.h':'#pragma once\ninline bool xPortInIsrContext() { return false; }\n'}
    files['esp_wifi.h'] = SDK.ESP_WIFI
    for name, value in files.items():
        p=build/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(value)
    executable=build/'reconnect'
    result=subprocess.run([compiler,'-std=c++11','-O1','-g','-Wall','-Wextra','-Werror',
        '-fsanitize=address,undefined','-fno-omit-frame-pointer','-I',str(build),'-I',str(ROOT/'include'),'-I',str(ROOT/'src'),
        str(HERE/'reconnect_harness.cpp'),str(ROOT/'src/network/diagnostics.cpp'),'-o',str(executable)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    return executable


@pytest.mark.parametrize('scenario',['distribution','ap-missing','bootstrap','ip-restored','late-ip','cancel-failure',
                                    'tcp-refused','socket-failure','handshake-reset','independence','wrap','reboot','identity-boundaries'])
@pytest.mark.parametrize('seed',[1,7,3456789])
def test_actual_reconnect(binary,scenario,seed):
    subprocess.run([str(binary),scenario,str(seed)],capture_output=True,text=True,check=True,timeout=10)


def test_actual_reboot_entropy_and_stable_reconnect_boot(binary):
    def boot(seed):
        return int(subprocess.run([str(binary),'reboot',str(seed)],capture_output=True,text=True,check=True).stdout)
    assert boot(1)==boot(1)  # reproducible injected entropy, not a wall-clock claim
    assert len({boot(seed) for seed in range(1,33)})==32
