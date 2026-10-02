"""Actual network source, public protocol and SDK-only deterministic native fakes."""
import importlib.util
from pathlib import Path
import shutil
import subprocess
import pytest

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location('heartbeat_sdk', ROOT/'host/tests/foundation/test_native_network_binding.py')
SDK = importlib.util.module_from_spec(spec)
spec.loader.exec_module(SDK)

HARNESS = r'''
#include "liveness_support.cpp"
std::vector<uint8_t> heartbeat(uint32_t seq) {
  auto raw=command(fleet::WELCOME,seq);fleet::put(raw.data()+22,0,4);return raw;
}
void absent() {
  protocol::Identity id={77,88,99};uint64_t generation=66;
  assert(!fleetCurrentSession(id,generation));
  assert(id.robot_id==77 && id.boot_id==88 && id.session_id==99 && generation==66);
}
bool heartbeatPolicy(protocol::SessionPolicy &p) {
  protocol::PolicyOptions options;options.mode=protocol::NegotiationMode::prefer_v2;
  options.supported=fleet_contract::KEEPALIVE_FEATURE|15;
  return p.configure(options,fake::state);
}
std::vector<uint8_t> offerBytes(bool v2frame) {
  auto raw=v2frame?v2(8,3):command(6,2);
  fleet_contract::Offer offer;offer.min_version=offer.max_version=2;
  offer.supported=fleet_contract::KEEPALIVE_FEATURE|15;
  assert(fleet_contract::encodeOffer(offer,raw.data()+(v2frame?34:59),20));return raw;
}
int main(int argc,char**argv) {
  assert(argc==2);std::string scenario=argv[1];
  absent();
  if(scenario=="v2-idle") {
    protocol::FeatureHooks hooks;hooks.read_config=config;hooks.control=typed;
    fleetBegin(drive,stop,nullptr,nullptr,hooks,heartbeatPolicy);poll();welcome();
    feed(offerBytes(false));poll();poll();feed(offerBytes(true));poll();poll();
    assert(sessionMode==protocol::Mode::active);
    const auto stops=fake::stops;const auto calls=fake::typed;
    // A currently held owner/output must receive no STOP/renewal callback.
    fake::moving=true;fake::leaseAt=nowMs;fake::leaseMs=300;
    for(uint32_t seq=4;seq<40;++seq) {
      std::vector<uint8_t> payload(93);memcpy(payload.data()+1,RRV2_FLEET_TOKEN,32);
      fleet_contract::Frame f;f.version=2;f.kind=fleet::COMMAND;f.robot_id=guard.id;
      f.session_id=guard.session;f.boot_id=bootId;f.seq=seq;f.uptime_ms=0;
      f.payload=payload.data();f.size=payload.size();std::vector<uint8_t> raw(127);size_t n=0;
      assert(fleet_contract::encode(f,raw.data(),raw.size(),n));feed(raw);poll();
      assert(sock>=0 && fake::typed==calls && fake::stops==stops && fake::leaseMs==300);
      advance(1000);
    }
    assert(!fake::moving);return 0;
  }
  if(scenario=="query" || scenario=="query-exhaustion") {
    start(true);absent();welcome();absent();
    feed(command(6,2));poll();absent();poll();absent();
    feed(v2(8,3));fake::sendLimit=0;poll();absent();
    fake::sendLimit=20000;poll();poll();
    protocol::Identity first={};uint64_t firstGeneration=0;
    assert(fleetCurrentSession(first,firstGeneration) && firstGeneration);
    assert(first.robot_id==guard.id && first.boot_id==bootId && first.session_id==guard.session);
    const auto lastPeer=lastPeerAt;const auto serial=connectionSerial;const auto stops=fake::stops;
    protocol::Identity repeated={};uint64_t repeatedGeneration=0;
    assert(fleetCurrentSession(repeated,repeatedGeneration) && repeatedGeneration==firstGeneration);
    assert(lastPeerAt==lastPeer && connectionSerial==serial && fake::stops==stops);
    fleetStopSession();absent();
    if(scenario=="query-exhaustion") connectionSerial=UINT64_MAX;
    const uint32_t wait=retryAt-nowMs;assert(wait>=500&&wait<=1000);
    advance(wait-1);poll();absent();advance(1);poll();
    if(scenario=="query-exhaustion") {absent();assert(sock<0 && connectionSerial==UINT64_MAX);return 0;}
    // Fixed RNG must not reuse the immediately prior session ID.
    welcome();feed(command(6,2));poll();poll();feed(v2(8,3));poll();poll();
    assert(fleetCurrentSession(repeated,repeatedGeneration));
    assert(repeated.robot_id==first.robot_id && repeated.boot_id==first.boot_id && repeated.session_id && repeated.session_id!=first.session_id);
    assert(repeatedGeneration>firstGeneration);
    const uint64_t secondGeneration=repeatedGeneration;
    fleetStopSession();absent();
    const uint32_t again=retryAt-nowMs;assert(again>=500&&again<=1000);advance(again);poll();
    welcome();feed(command(6,2));poll();poll();feed(v2(8,3));poll();poll();
    assert(fleetCurrentSession(repeated,repeatedGeneration));
    // Third actual connection repeats the first wire identity, yet never its
    // independent process-scoped generation. Adjacent sessions still differ.
    assert(repeated.robot_id==first.robot_id && repeated.boot_id==first.boot_id && repeated.session_id==first.session_id);
    assert(repeatedGeneration>secondGeneration);
    WiFi.state=0;poll();absent();
    return 0;
  }
  start();absent();assert(capabilities() & fleet_contract::KEEPALIVE_CAPABILITY);
  // Initial canonical WELCOME must retain the old STOP/startup behavior.
  const auto initialStops=fake::stops;feed(heartbeat(1));poll();
  assert(guard.welcomed && fake::stops==initialStops+1);absent();
  feed(command(fleet::SENSORS,2));poll();feed(command(fleet::DRIVE,3));poll();
  assert(fake::moving && sensorsWanted);
  const auto stopCount=fake::stops;const auto driveCount=fake::drives;
  const auto leaseAt=fake::leaseAt;const auto leaseMs=fake::leaseMs;
  auto raw=heartbeat(4);
  if(scenario=="malformed") raw[27]=1;
  if(scenario=="wrong-token") raw[31]^=1;
  if(scenario=="wrong-identity") raw[14]^=1;
  if(scenario=="replay") fleet::put(raw.data()+18,3,4);
  if(scenario=="partial") {
    feed(std::vector<uint8_t>(raw.begin(),raw.begin()+30));poll();
    assert(fake::stops==stopCount && guard.lastSeq==3);
    fake::sendLimit=1;feed(std::vector<uint8_t>(raw.begin()+30,raw.end()));poll();
    assert(fake::stops==stopCount && guard.lastSeq==4);
    for(int i=0;i<100;++i) {advance(25);poll();}
  } else { feed(raw);poll(); }
  if(scenario=="malformed" || scenario=="wrong-token" || scenario=="wrong-identity" || scenario=="replay") {
    assert(fake::stops>stopCount && !fake::moving);return 0;
  }
  assert(sock>=0 && fake::stops==stopCount && fake::drives==driveCount && sensorsWanted);
  assert(fake::leaseAt==leaseAt && fake::leaseMs==leaseMs); // no renewal
  for(uint32_t seq=5;seq<40;++seq) {advance(1000);feed(heartbeat(seq));poll();}
  assert(sock>=0 && !fake::moving && fake::stops==stopCount && fake::drives==driveCount);
  assert(sensorsWanted);absent();
  // An old host sends no heartbeat: existing peer timeout remains decisive.
  advance(10001);poll();assert(sock<0);absent();
}
'''


@pytest.fixture(scope='module')
def binary(tmp_path_factory):
    build = tmp_path_factory.mktemp('host-heartbeat-native')
    compiler = shutil.which('clang++') or shutil.which('g++')
    assert compiler
    sockets = SDK.SOCKETS + '''
extern "C" int test_fcntl(int,int,...);
extern "C" int test_select(int,fd_set*,fd_set*,fd_set*,timeval*);
#define fcntl(...) test_fcntl(__VA_ARGS__)
#define select(...) test_select(__VA_ARGS__)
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
    files = {'Arduino.h':SDK.ARDUINO.replace('static uint32_t n=100; return ++n;', 'return 101;'), 'WiFi.h':SDK.WIFI, 'ArduinoOTA.h':SDK.OTA,
        'fleet_config.h':SDK.CONFIG, 'lwip/sockets.h':sockets,
        'esp_timer.h':'#pragma once\n#include <stdint.h>\nextern uint64_t nowUs;\ninline int64_t esp_timer_get_time(){return int64_t(nowUs);}\n',
        'esp_system.h':'#pragma once\nenum esp_reset_reason_t {ESP_RST_UNKNOWN, ESP_RST_POWERON, ESP_RST_EXT, ESP_RST_SW, ESP_RST_PANIC, ESP_RST_INT_WDT, ESP_RST_TASK_WDT, ESP_RST_WDT, ESP_RST_DEEPSLEEP, ESP_RST_BROWNOUT, ESP_RST_SDIO};\ninline esp_reset_reason_t esp_reset_reason(){return ESP_RST_POWERON;}\n',
        'freertos/FreeRTOS.h':'#pragma once\ninline bool xPortInIsrContext(){return false;}\n',
        'heartbeat.cpp': HARNESS,
        'liveness_support.cpp':(Path(__file__).parent/'liveness_harness.cpp').read_text().split('int main(',1)[0]}
    files['esp_wifi.h'] = SDK.ESP_WIFI
    for name, text in files.items():
        path=build/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(text)
    target=build/'heartbeat'
    result=subprocess.run([compiler,'-std=c++11','-O1','-g','-Wall','-Wextra','-Werror',
        '-fsanitize=address,undefined','-fno-omit-frame-pointer',
        '-I',str(build),'-I',str(ROOT/'include'),'-I',str(ROOT/'src'),'-I',str(Path(__file__).parent),
        str(build/'heartbeat.cpp'),str(ROOT/'src/network/diagnostics.cpp'),'-o',str(target)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    return target


@pytest.mark.parametrize('scenario',['idle','partial','malformed','wrong-token','wrong-identity','replay','query','query-exhaustion','v2-idle'])
def test_actual_native_consumer_and_session_query(binary,scenario):
    subprocess.run([str(binary),scenario],check=True,capture_output=True,text=True,timeout=10)
