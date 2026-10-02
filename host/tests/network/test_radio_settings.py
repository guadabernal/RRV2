"""Radio experiment tooling is offline; native driver scenarios follow provider acceptance."""
import csv
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import shutil

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/radio/experiment.py"
spec = importlib.util.spec_from_file_location("radio_experiment", SCRIPT)
experiment = importlib.util.module_from_spec(spec)
spec.loader.exec_module(experiment)


def csv_input(rows):
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=experiment.FIELDS)
    writer.writeheader()
    for overrides in rows:
        row = dict.fromkeys(experiment.FIELDS, "")
        row.update(trial=1, robot_id=5, session_id=6, elapsed_s=0)
        row.update(overrides)
        writer.writerow(row)
    output.seek(0)
    return output


def test_matrix_is_reproducible_blocked_and_changes_one_factor():
    rows = experiment.matrix(41, 4)
    assert rows == experiment.matrix(41, 4)
    assert rows != experiment.matrix(42, 4)
    assert len(rows) == 24
    for repeat in range(1, 5):
        block = [r for r in rows if r["repeat"] == repeat]
        assert {r["changed"] for r in block} == {"baseline", *experiment.FACTORS}
        for row in block:
            assert row["physical_outcome"] == "unvalidated"
            changed = [key for key, levels in experiment.FACTORS.items() if row[key] != levels[0]]
            assert changed == ([] if row["changed"] == "baseline" else [row["changed"]])


@pytest.mark.parametrize("repeats", [0, 21, -1])
def test_matrix_bounds(repeats):
    with pytest.raises(ValueError):
        experiment.matrix(repeats=repeats)


def test_numeric_summary_retains_identity_unknowns_and_incremental_loss():
    result = experiment.summarize(csv_input([
        dict(ack_latency_ms=20, event_loss=2),
        dict(elapsed_s=1, ack_latency_ms=30, disconnect_reason=3, sdk_code=-1),
        dict(elapsed_s=2, boot_id=9, event_loss=1),
        dict(elapsed_s=3, boot_id=9, session_id=7, rssi_dbm=-60),
    ]))
    assert result["physical_outcome"] == "unvalidated"
    a, b, c = result["groups"]
    assert a["boot_id"] is None and a["rows"] == 2
    assert a["event_loss"] == 2 and b["event_loss"] == 1
    assert a["samples"]["ack_latency_ms"] == dict(count=2, median=20, p95=30, maximum=30)
    assert a["samples"]["state_gap_ms"]["median"] is None
    assert a["disconnects"] == [dict(elapsed_s=1, reason=3, sdk_code=-1)]
    assert c["samples"]["rssi_dbm"]["median"] == -60


@pytest.mark.parametrize("bad", [dict(ack_latency_ms="nan"), dict(rssi_dbm=0),
    dict(elapsed_s=-1), dict(boot_id=0), dict(session_id=2**32),
    dict(robot_id=2**64), dict(disconnect_reason=11), dict(sdk_code=2**31),
    dict(event_loss=-1), dict(trial=121), dict(tof_gap_ms="SECRET_CANARY"),
    dict(robot_id="9"*1900)])
def test_invalid_observation_rejected(bad):
    with pytest.raises(ValueError):
        experiment.summarize(csv_input([bad]))


def test_time_regression_is_per_identity():
    with pytest.raises(ValueError, match="regressed"):
        experiment.summarize(csv_input([dict(elapsed_s=10), dict(elapsed_s=9)]))
    assert len(experiment.summarize(csv_input([
        dict(elapsed_s=10), dict(elapsed_s=0, session_id=8)]))["groups"]) == 2


def test_line_row_and_group_limits(monkeypatch):
    with pytest.raises(ValueError, match="line exceeds"):
        experiment.summarize(io.StringIO("x" * (experiment.MAX_LINE+1)))
    monkeypatch.setattr(experiment, "MAX_ROWS", 1)
    with pytest.raises(ValueError, match="count exceeds"):
        experiment.summarize(csv_input([{}, {}]))
    monkeypatch.setattr(experiment, "MAX_ROWS", 50000)
    with pytest.raises(ValueError, match="group count"):
        experiment.summarize(csv_input([dict(session_id=n+1) for n in range(1025)]))


@pytest.mark.parametrize("data", ["wrong,headers\n", ",".join(experiment.FIELDS)+"\n1,2\n",
    ",".join(experiment.FIELDS)+"\n"+",".join(["1"]*13)+"\n"])
def test_closed_columns(data):
    with pytest.raises(ValueError):
        experiment.summarize(io.StringIO(data))


def test_cli_offline_roundtrip_and_redacted_errors(tmp_path):
    header = subprocess.run([sys.executable, str(SCRIPT), "header"], capture_output=True, text=True, check=True)
    assert header.stdout.strip() == ",".join(experiment.FIELDS)
    data = tmp_path / "observations.csv"
    data.write_text(csv_input([dict(ack_latency_ms=5)]).getvalue())
    result = subprocess.run([sys.executable, str(SCRIPT), "summarize", str(data)], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout)["groups"][0]["samples"]["ack_latency_ms"]["count"] == 1
    data.write_text("SECRET_CANARY\n")
    bad = subprocess.run([sys.executable, str(SCRIPT), "summarize", str(data)], capture_output=True, text=True)
    assert bad.returncode == 2 and "SECRET_CANARY" not in bad.stdout+bad.stderr
    assert str(data) not in bad.stderr


NATIVE = r'''
protocol::PolicyConfig supplied;
bool available=true;
bool readRadio(protocol::PolicyConfig &out){if(!available)return false;out=supplied;return true;}
void configureRadio(){
 supplied={123,{1,2,{}},protocol::ConfigReadiness::active,5000};supplied.revision.active_hash.bytes[0]=17;
 auto &r=supplied.radio; r.present=true;r.value={};r.value.bandwidth_mhz=20;r.value.tx_power_dbm=18.7;
 r.value.power_save=protocol::RadioPowerSave::max_modem;r.value.channel=6;
 r.value.bssid={true,{{2,3,4,5,6,7}}};r.value.address_mode=protocol::RadioAddressMode::static_ipv4;
 r.value.address={{10,11,12,13}};r.value.gateway={{10,11,12,1}};r.value.netmask={{255,255,255,0}};
}
void startRadio(bool online=false){
 WiFi.state=online?WL_CONNECTED:WL_DISCONNECTED;protocol::FeatureHooks hooks;hooks.read_config=readRadio;
 fleetBegin(drive,stop,nullptr,nullptr,hooks);poll();
}
bool retained(diagnostics::Detail detail,int code=0){
 diagnostics::Event events[16];diagnostics::Loss loss{};auto n=diagnostics::replay(0,events,16,loss);
 for(size_t i=0;i<n;++i)if(events[i].detail==detail&&events[i].sdk_code==code){
  assert(events[i].identity.kind==protocol::IdentityKind::boot&&events[i].identity.boot.boot_id==bootId);return true;
 }return false;
}
void nextAttempt(){
 auto started=radioAt;nowMs=started+fleet_retry::radio_attempt_ms;poll();assert(radioPhase==RadioPhase::waiting);
 auto dueAt=radioRetryAt;nowMs=dueAt-1;poll();auto previous=fake::begins;nowMs=dueAt;poll();
 assert(fake::begins==previous+1);
}
int main(int argc,char **argv){
 assert(argc==2);const std::string mode=argv[1];configureRadio();
 if(mode=="legacy"){available=false;startRadio();assert(radioAdmitted&&fleetRadioSettings().outcome==fleet_radio::Outcome::legacy&&!radioReportPending);return 0;}
 if(mode=="invalid"||mode=="unsupported"||mode=="identity"||mode=="inactive"){
  if(mode=="invalid")supplied.radio.value.bandwidth_mhz=40;
  if(mode=="unsupported")supplied.radio.value.tx_power_dbm=1.9;
  if(mode=="identity")supplied.robot_id=999;
  if(mode=="inactive")supplied.readiness=protocol::ConfigReadiness::staged;
  startRadio(true);assert(!radioAdmitted&&sock<0&&fake::begins==0&&!radioStatus.applied_revision.present);
  assert(retained(diagnostics::Detail::radio_configuration_rejected));return 0;
 }
 if(mode=="dhcp"){auto &r=supplied.radio.value;r.address_mode=protocol::RadioAddressMode::dhcp;r.address=r.gateway=r.netmask={};r.channel=0;r.bssid={};}
 if(mode=="address")WiFi.configResult=false;
 if(mode=="begin")WiFi.beginResult=WL_CONNECT_FAILED;
 auto &sdk=fakeWifi::radio();
 if(mode=="ps-set")sdk.setPsResult=ESP_ERR_WIFI_NOT_INIT;
 if(mode=="bw-set")sdk.setBandwidthResult=ESP_FAIL;
 if(mode=="tx-set")sdk.setTxResult=ESP_ERR_WIFI_NOT_STARTED;
 if(mode=="ps-get")sdk.getPsResult=ESP_FAIL;
 if(mode=="bw-get")sdk.getBandwidthResult=ESP_ERR_INVALID_ARG;
 if(mode=="tx-get")sdk.getTxResult=ESP_FAIL;
 if(mode=="mismatch-ps")readPsOverride=WIFI_PS_MIN_MODEM;
 if(mode=="mismatch-bw")readBandwidthOverride=WIFI_BW_HT40;
 if(mode=="mismatch-tx")readTxOverride=80;
 if(mode=="quantized")readTxOverride=72; // pinned IDF mapping [72,79] ->72
 startRadio();const auto s=fleetRadioSettings();
 const bool failure=mode=="address"||mode=="begin"||mode.find("-set")!=std::string::npos||mode.find("-get")!=std::string::npos||mode.find("mismatch-")==0;
 if(failure){
  assert(!radioAdmitted&&!s.applied_revision.present&&s.outcome==fleet_radio::Outcome::failed&&sock<0);
  WiFi.state=WL_CONNECTED;poll();assert(sock<0); // GOT_IP never overrides failed settings
  if(mode=="address"){assert(fake::begins==0&&s.codes[0]==1&&retained(diagnostics::Detail::radio_address_failed));}
  if(mode=="begin")assert(s.codes[1]==WL_CONNECT_FAILED&&retained(diagnostics::Detail::radio_begin_failed,WL_CONNECT_FAILED));
  if(mode=="ps-set")assert(s.codes[2]==ESP_ERR_WIFI_NOT_INIT&&retained(diagnostics::Detail::radio_ps_failed,ESP_ERR_WIFI_NOT_INIT));
  if(mode=="bw-set")assert(s.codes[3]==ESP_FAIL&&retained(diagnostics::Detail::radio_bandwidth_failed,ESP_FAIL));
  if(mode=="tx-set")assert(s.codes[4]==ESP_ERR_WIFI_NOT_STARTED&&retained(diagnostics::Detail::radio_power_failed,ESP_ERR_WIFI_NOT_STARTED));
  if(mode=="ps-get")assert(s.codes[5]==ESP_FAIL&&s.observed_ps==-1);
  if(mode=="bw-get")assert(s.codes[6]==ESP_ERR_INVALID_ARG&&s.observed_bandwidth==-1);
  if(mode=="tx-get")assert(s.codes[7]==ESP_FAIL&&s.observed_quarters==0);
  if(mode.find("mismatch-")==0)assert(retained(diagnostics::Detail::radio_readback_failed));
  return 0;
 }
 assert(radioAdmitted&&s.outcome==fleet_radio::Outcome::verified&&s.applied_revision.present&&s.applied_revision.value.config_epoch==1);
 assert(s.requested_dbm==18.7&&s.requested_quarters==74&&s.observed_quarters==(mode=="quantized"?72:74));
 assert(s.requested_ps==2&&s.observed_ps==2&&s.observed_bandwidth==20&&s.attempted==255);
 assert(fake::begins==1&&!fake::automatic&&retained(diagnostics::Detail::radio_verified));
 if(mode=="dhcp"){for(auto b:WiFi.configuredAddress.octets)assert(!b);assert(!WiFi.beginHasBssid&&!WiFi.beginChannel&&!s.static_address);return 0;}
 assert(WiFi.configuredAddress[3]==13&&WiFi.beginHasBssid&&WiFi.beginChannel==6&&WiFi.beginBssid[5]==7);
 if(mode=="fallback"||mode=="cancel"){
  if(mode=="cancel"){
   fake::cancelFailure=true;nowMs=radioAt+fleet_retry::radio_attempt_ms;poll();nowMs=radioRetryAt;poll();
   assert(fake::begins==1&&radioPhase==RadioPhase::waiting);fake::cancelFailure=false;nowMs=radioRetryAt;poll();
  }else nextAttempt();
  assert(radioAdmitted&&radioStatus.fallback&&!radioStatus.hints&&!WiFi.beginHasBssid&&!WiFi.beginChannel);
  assert(WiFi.configuredAddress[3]==13&&WiFi.configuredGateway[3]==1);assert(retained(diagnostics::Detail::radio_scan_fallback));
  nextAttempt();assert(radioStatus.fallback&&!WiFi.beginHasBssid&&fake::begins==3);
  supplied.revision.config_epoch=2;nextAttempt();assert(!radioStatus.fallback&&WiFi.beginHasBssid&&WiFi.beginChannel==6);
  return 0;
 }
 if(mode=="deferred"||mode=="missing"){
  WiFi.state=WL_CONNECTED;poll();assert(sock>=0);welcome();const auto attempts=fake::begins;
  supplied.revision.config_epoch=2;supplied.radio.value.tx_power_dbm=11;
  if(mode=="missing")available=false;
  for(unsigned i=0;i<20;++i){advance(10);poll();}assert(fake::begins==attempts&&radioStatus.revision.config_epoch==1&&radioStatus.applied_revision.value.config_epoch==1);
  sdkFailure();poll();nowMs=radioAt+fleet_retry::radio_attempt_ms;poll();nowMs=radioRetryAt;poll();
  if(mode=="missing")assert(!radioAdmitted&&fake::begins==attempts&&radioStatus.outcome==fleet_radio::Outcome::rejected);
  else assert(radioAdmitted&&radioStatus.revision.config_epoch==2&&radioStatus.observed_quarters==44);
  return 0;
 }
 if(mode=="report"){
  WiFi.state=WL_CONNECTED;poll();welcome();for(int i=0;i<20;++i){advance(30);poll();}
  assert(!radioReportPending);std::string output(fake::outgoing.begin(),fake::outgoing.end());
  assert(output.find("RRR1 radio")!=std::string::npos&&output.find("tx_req=18.699999999999999")!=std::string::npos);
  assert(output.find("10.11.12.13")==std::string::npos&&output.find("02:03:04:05:06:07")==std::string::npos);
 }
}
'''


@pytest.fixture(scope="module")
def radio_binary(tmp_path_factory):
    fake_spec = importlib.util.spec_from_file_location("radio_sdk", ROOT / "host/tests/foundation/test_native_network_binding.py")
    sdk = importlib.util.module_from_spec(fake_spec)
    fake_spec.loader.exec_module(sdk)
    build = tmp_path_factory.mktemp("radio-settings")
    wifi = sdk.WIFI.replace('struct Wifi {', 'void test_auto(bool); void test_begin(); bool test_disconnect(bool,bool);\nstruct Wifi {')
    wifi = wifi.replace('void setAutoReconnect(bool) {}', 'void setAutoReconnect(bool v) { test_auto(v); }')
    wifi = wifi.replace('void begin(const char*,const char*) {}', 'void begin(const char*,const char*) { test_begin(); }')
    wifi = wifi.replace('(void)wifioff; (void)eraseap; return true;', 'return test_disconnect(wifioff,eraseap);')
    esp = sdk.ESP_WIFI.replace('namespace fakeWifi {', 'static int readPsOverride=-1,readBandwidthOverride=-1,readTxOverride=-1;\nnamespace fakeWifi {')
    esp = esp.replace('*out=s.ps;', '*out=readPsOverride<0?s.ps:wifi_ps_type_t(readPsOverride);')
    esp = esp.replace('*out=s.bandwidth;', '*out=readBandwidthOverride<0?s.bandwidth:wifi_bandwidth_t(readBandwidthOverride);')
    esp = esp.replace('*out=s.txPower;', '*out=readTxOverride<0?s.txPower:int8_t(readTxOverride);')
    sockets = sdk.SOCKETS + '''
extern "C" int test_fcntl(int,int,...);
extern "C" int test_select(int,fd_set*,fd_set*,fd_set*,timeval*);
#define fcntl(...) test_fcntl(__VA_ARGS__)
#define select(...) test_select(__VA_ARGS__)
'''
    files = {'Arduino.h': sdk.ARDUINO, 'WiFi.h': wifi, 'esp_wifi.h': esp,
             'ArduinoOTA.h': sdk.OTA, 'fleet_config.h': sdk.CONFIG, 'lwip/sockets.h': sockets,
             'esp_timer.h': '#include "Arduino.h"\ninline int64_t esp_timer_get_time(){return int64_t(nowMs)*1000;}\n',
             'esp_system.h': '#pragma once\ninline int esp_reset_reason(){return 1;}\n',
             'freertos/FreeRTOS.h': '#pragma once\ninline bool xPortInIsrContext(){return false;}\n'}
    # Share the accepted complete reset enum; no production SDK fallback.
    files['esp_system.h'] = '#pragma once\nenum esp_reset_reason_t { ESP_RST_UNKNOWN, ESP_RST_POWERON, ESP_RST_EXT, ESP_RST_SW, ESP_RST_PANIC, ESP_RST_INT_WDT, ESP_RST_TASK_WDT, ESP_RST_WDT, ESP_RST_DEEPSLEEP, ESP_RST_BROWNOUT, ESP_RST_SDIO };\ninline esp_reset_reason_t esp_reset_reason(){return ESP_RST_POWERON;}\n'
    for name, data in files.items():
        target = build / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(data)
    source = build / 'radio.cpp'
    source.write_text((ROOT / 'host/tests/network/reconnect_harness.cpp').read_text().split('int main(')[0] + NATIVE)
    binary = build / 'radio'
    result = subprocess.run([shutil.which('clang++') or shutil.which('g++'), '-std=c++11', '-O1',
        '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined', '-fno-omit-frame-pointer',
        '-I', str(build), '-I', str(ROOT/'include'), '-I', str(ROOT/'src'), str(source),
        str(ROOT/'src/network/diagnostics.cpp'), '-o', str(binary)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return binary


@pytest.mark.parametrize('scenario', ['legacy', 'invalid', 'unsupported', 'identity', 'inactive',
    'valid', 'dhcp', 'quantized', 'address', 'begin', 'ps-set', 'bw-set', 'tx-set',
    'ps-get', 'bw-get', 'tx-get', 'mismatch-ps', 'mismatch-bw', 'mismatch-tx',
    'fallback', 'cancel', 'deferred', 'missing', 'report'])
def test_actual_radio_application(radio_binary, scenario):
    result = subprocess.run([str(radio_binary), scenario], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
