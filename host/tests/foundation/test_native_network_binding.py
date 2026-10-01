"""Real firmware network.cpp with a fake SDK and replaceable protocol header."""
from pathlib import Path
import shutil
import subprocess
import pytest

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).parent
ARDUINO = r'''
#pragma once
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#include <ctype.h>
extern uint32_t nowMs;
inline uint32_t millis() { return nowMs; }
inline uint32_t esp_random() { static uint32_t n=100; return ++n; }
struct Esp { uint64_t getEfuseMac() { return 123; } uint32_t getFreeHeap() { return 200000; } uint32_t getMinFreeHeap() { return 180000; } };
extern Esp ESP;
'''
WIFI = r'''
#pragma once
#include <stdint.h>
#include <string.h>
enum wl_status_t { WL_IDLE_STATUS=0, WL_NO_SSID_AVAIL=1, WL_SCAN_COMPLETED=2, WL_CONNECTED=3,
 WL_CONNECT_FAILED=4, WL_CONNECTION_LOST=5, WL_DISCONNECTED=6, WL_NO_SHIELD=255 };
#define WIFI_STA 1
enum wifi_ps_type_t { WIFI_PS_NONE, WIFI_PS_MIN_MODEM, WIFI_PS_MAX_MODEM };
enum wifi_interface_t { WIFI_IF_STA=0, WIFI_IF_AP=1 };
enum wifi_bandwidth_t { WIFI_BW_HT20=1, WIFI_BW_HT40=2 };
struct IPAddress {
 uint8_t octets[4];
 IPAddress(uint32_t value=0) { for(unsigned i=0;i<4;++i)octets[i]=uint8_t(value>>(8*i)); }
 IPAddress(uint8_t a,uint8_t b,uint8_t c,uint8_t d):octets{a,b,c,d} {}
 uint8_t operator[](int i) const { return octets[i]; }
};
enum wifi_power_t { WIFI_POWER_19dBm, WIFI_POWER_18_5dBm, WIFI_POWER_17dBm, WIFI_POWER_15dBm,
 WIFI_POWER_13dBm, WIFI_POWER_11dBm, WIFI_POWER_8_5dBm, WIFI_POWER_7dBm, WIFI_POWER_5dBm,
 WIFI_POWER_2dBm, WIFI_POWER_19_5dBm, WIFI_POWER_MINUS_1dBm };
enum WiFiEvent_t { ARDUINO_EVENT_WIFI_STA_START, ARDUINO_EVENT_WIFI_STA_STOP,
 ARDUINO_EVENT_WIFI_STA_CONNECTED, ARDUINO_EVENT_WIFI_STA_DISCONNECTED,
 ARDUINO_EVENT_WIFI_STA_GOT_IP, ARDUINO_EVENT_WIFI_STA_LOST_IP };
struct WiFiEventInfo_t { struct { uint8_t reason; } wifi_sta_disconnected; };
struct Wifi { int state=WL_CONNECTED;
 void (*eventCallback)(WiFiEvent_t, WiFiEventInfo_t) = nullptr;
 void onEvent(void (*callback)(WiFiEvent_t, WiFiEventInfo_t)) { eventCallback = callback; }
 int status() { return state; } int RSSI() { return -40; }
 void persistent(bool) {} void mode(int) {} void setHostname(const char*) {}
 void setSleep(int) {} void setAutoReconnect(bool) {} void begin(const char*,const char*) {}
 bool disconnect(bool wifioff=false, bool eraseap=false) { (void)wifioff; (void)eraseap; return true; }
 bool configResult=true; wl_status_t beginResult=WL_CONNECTED;
 IPAddress configuredAddress,configuredGateway,configuredNetmask,configuredDns1,configuredDns2;
 int32_t beginChannel=0; bool beginConnect=false,beginHasBssid=false; uint8_t beginBssid[6]={};
 bool config(IPAddress address,IPAddress gateway,IPAddress netmask,IPAddress dns1=IPAddress(),IPAddress dns2=IPAddress()) {
  if(!configResult)return false;
  configuredAddress=address;configuredGateway=gateway;configuredNetmask=netmask;configuredDns1=dns1;configuredDns2=dns2;return true;
 }
 wl_status_t begin(const char *ssid,const char *password,int32_t channel,const uint8_t *bssid,bool connect) {
  beginChannel=channel;beginConnect=connect;beginHasBssid=bssid!=nullptr;
  if(bssid)memcpy(beginBssid,bssid,6);else memset(beginBssid,0,6);
  begin(ssid,password);return beginResult;
 }
 void setTxPower(wifi_power_t) {}
};
extern Wifi WiFi;
'''
ESP_WIFI = r'''
#pragma once
#include "WiFi.h"
using esp_err_t=int;
#ifndef ESP_OK
#define ESP_OK 0
#endif
#ifndef ESP_FAIL
#define ESP_FAIL -1
#endif
#ifndef ESP_ERR_INVALID_ARG
#define ESP_ERR_INVALID_ARG 0x102
#endif
#define ESP_ERR_WIFI_NOT_INIT 0x3001
#define ESP_ERR_WIFI_NOT_STARTED 0x3002
namespace fakeWifi {
struct Radio {
 esp_err_t setPsResult=ESP_OK,getPsResult=ESP_OK,setBandwidthResult=ESP_OK,getBandwidthResult=ESP_OK;
 esp_err_t setTxResult=ESP_OK,getTxResult=ESP_OK;
 wifi_ps_type_t ps=WIFI_PS_NONE;wifi_bandwidth_t bandwidth=WIFI_BW_HT20;int8_t txPower=78;
};
inline Radio &radio(){static Radio value;return value;}
}
extern "C" {
inline esp_err_t esp_wifi_set_ps(wifi_ps_type_t value){auto &s=fakeWifi::radio();if(s.setPsResult)return s.setPsResult;s.ps=value;return ESP_OK;}
inline esp_err_t esp_wifi_get_ps(wifi_ps_type_t *out){auto &s=fakeWifi::radio();if(!out)return ESP_ERR_INVALID_ARG;if(s.getPsResult)return s.getPsResult;*out=s.ps;return ESP_OK;}
inline esp_err_t esp_wifi_set_bandwidth(wifi_interface_t iface,wifi_bandwidth_t value){auto &s=fakeWifi::radio();if(iface!=WIFI_IF_STA)return ESP_ERR_INVALID_ARG;if(s.setBandwidthResult)return s.setBandwidthResult;s.bandwidth=value;return ESP_OK;}
inline esp_err_t esp_wifi_get_bandwidth(wifi_interface_t iface,wifi_bandwidth_t *out){auto &s=fakeWifi::radio();if(iface!=WIFI_IF_STA||!out)return ESP_ERR_INVALID_ARG;if(s.getBandwidthResult)return s.getBandwidthResult;*out=s.bandwidth;return ESP_OK;}
inline esp_err_t esp_wifi_set_max_tx_power(int8_t value){auto &s=fakeWifi::radio();if(s.setTxResult)return s.setTxResult;s.txPower=value;return ESP_OK;}
inline esp_err_t esp_wifi_get_max_tx_power(int8_t *out){auto &s=fakeWifi::radio();if(!out)return ESP_ERR_INVALID_ARG;if(s.getTxResult)return s.getTxResult;*out=s.txPower;return ESP_OK;}
}
'''
OTA = r'''
#pragma once
using ota_error_t = int;
struct Ota {
 void setHostname(const char*) {} void setPassword(const char*) {}
 template<class T> void onStart(T) {} template<class T> void onEnd(T) {} template<class T> void onError(T) {}
 void begin() {} void end() {} void handle() {}
};
extern Ota ArduinoOTA;
'''
SOCKETS = r'''
#pragma once
#include <sys/socket.h>
#include <sys/select.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <arpa/inet.h>
#include <unistd.h>
// Function-like redirects preserve enum/member names and leave close() untouched.
// The harness uses real libc for unrelated I/O; no live sockets are opened.
extern "C" int test_socket(int,int,int);
extern "C" int test_connect(int,const struct sockaddr*,socklen_t);
extern "C" ssize_t test_recv(int,void*,size_t,int);
extern "C" ssize_t test_send(int,const void*,size_t,int);
extern "C" int test_setsockopt(int,int,int,const void*,socklen_t);
extern "C" int test_getsockopt(int,int,int,void*,socklen_t*);
#define socket(...) test_socket(__VA_ARGS__)
#define connect(...) test_connect(__VA_ARGS__)
#define recv(...) test_recv(__VA_ARGS__)
#define send(...) test_send(__VA_ARGS__)
#define setsockopt(...) test_setsockopt(__VA_ARGS__)
#define getsockopt(...) test_getsockopt(__VA_ARGS__)
'''
CONFIG = '''#pragma once
#define RRV2_FLEET_TOKEN "00000000000000000000000000000000"
#define RRV2_WIFI_SSID "rrv2-build-check"
#define RRV2_WIFI_PASSWORD ""
#define RRV2_OTA_PASSWORD ""
#define RRV2_SERVER_PORT 9000
#define RRV2_SERVER_IP "127.0.0.1"
#define RRV2_HAS_MOTORS 1
#define RRV2_HAS_ENCODERS 1
#define RRV2_HAS_TOF 1
'''

@pytest.fixture(scope="module")
def network_binary(tmp_path_factory):
    compiler = shutil.which("clang++") or shutil.which("g++")
    assert compiler
    build = tmp_path_factory.mktemp("native-network")
    files = {"Arduino.h": ARDUINO, "WiFi.h": WIFI, "ArduinoOTA.h": OTA, "esp_wifi.h": ESP_WIFI,
             "esp_system.h": '#pragma once\nenum esp_reset_reason_t { ESP_RST_UNKNOWN, ESP_RST_POWERON, ESP_RST_EXT, ESP_RST_SW, ESP_RST_PANIC, ESP_RST_INT_WDT, ESP_RST_TASK_WDT, ESP_RST_WDT, ESP_RST_DEEPSLEEP, ESP_RST_BROWNOUT, ESP_RST_SDIO };\ninline esp_reset_reason_t esp_reset_reason() { return ESP_RST_POWERON; }\n',
             "freertos/FreeRTOS.h": '#pragma once\ninline bool xPortInIsrContext() { return false; }\n',
             "fleet_config.h": CONFIG, "lwip/sockets.h": SOCKETS,
             "esp_timer.h": '#include "Arduino.h"\ninline int64_t esp_timer_get_time() { return int64_t(nowMs)*1000; }\n',
             "protocol/session.h": (HERE / "native_network_policy.h").read_text().replace(
                 "REAL_SESSION_HEADER", str(ROOT / "include/protocol/session.h"))}
    for name, content in files.items():
        path = build / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    binary = build / "network"
    common = [compiler, "-std=c++11", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
              "-I", str(build), "-I", str(ROOT / "include"), "-I", str(ROOT / "src")]
    # This adapter lands before the network-owned implementation. Link its actual
    # source as soon as it exists, without bypassing the separate object checks.
    diagnostics = ROOT / "src/network/diagnostics.cpp"
    diagnostic_sources = [str(diagnostics)] if diagnostics.exists() else []
    result = subprocess.run([*common, "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
                             str(HERE / "native_network_binding.cpp"), *diagnostic_sources, "-o", str(binary)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    default_binary = build / "network-default"
    result = subprocess.run([*common, "-DTEST_DEFAULT_POLICY", "-fsanitize=address,undefined",
                             str(HERE / "native_network_binding.cpp"), *diagnostic_sources, "-o", str(default_binary)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    # Compile the real network separately against default policy for stack reports.
    (build / "protocol/session.h").unlink()
    result = subprocess.run([*common, "-fno-inline", "-fstack-usage", "-c",
                             str(ROOT / "src/network/fleet_network.cpp"), "-o", str(build / "network.o")],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    rows = [line.split("\t") for report in build.glob("*.su") for line in report.read_text().splitlines()]
    assert len(rows) > 40
    assert all(r[2] == "static" and int(r[1]) <= 1536 for r in rows), rows
    symbols = subprocess.run(["nm", "-u", str(build / "network.o")], check=True, capture_output=True, text=True).stdout
    assert not any(name in symbols for name in ("__Znwm", "__Znam", "_malloc", "_calloc", "_realloc"))
    return binary, default_binary

@pytest.mark.parametrize("scenario", ["legacy", "errors", "framing", "upgrade", "preexisting", "failures",
                                      "dispatch", "samples", "completion", "stopped", "bounds", "suppress", "deliver", "close", "identity", "encode-failure", "overflow", "deadlines"])
def test_actual_network_policy_callers(network_binary, scenario):
    subprocess.run([str(network_binary[0]), scenario], check=True, capture_output=True, text=True)


@pytest.mark.parametrize("scenario", ["legacy", "errors", "framing", "overflow"])
def test_default_policy_actual_network(network_binary, scenario):
    subprocess.run([str(network_binary[1]), scenario], check=True, capture_output=True, text=True)
