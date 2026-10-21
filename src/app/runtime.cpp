#include "runtime.h"
#include <Arduino.h>
#include <WiFi.h>
#include "fleet_config.h"
#include "board_config.h"
#include "fleet_network.h"
#include "control/motors.h"
#include "control/service.h"
#include "control/lifecycle.h"
#include <esp_timer.h>
#include "control/local_safety.h"
#include "sensors/service.h"
#include "sensors/retention.h"
#include "sensors/demand.h"
#include "network/diagnostics.h"
#include "control/configuration.h"
#include "estimation/service.h"
#include "navigation/service.h"
#include "camera_stream.h"
#include "protocol/usb.h"

#ifndef RRV2_PROTOCOL_MODE
#define RRV2_PROTOCOL_MODE 0
#endif
#if RRV2_PROTOCOL_MODE < 0 || RRV2_PROTOCOL_MODE > 2
#error "RRV2_PROTOCOL_MODE must be 0, 1 or 2"
#endif
#if RRV2_PROTOCOL_MODE
#include "protocol/session.h"
#endif

#ifdef RRV2_SENSOR_COMMAND_QUEUE_API
#include <type_traits>
static_assert(RRV2_SENSOR_COMMAND_QUEUE_API == 0 || RRV2_SENSOR_COMMAND_QUEUE_API == 1,
              "RRV2_SENSOR_COMMAND_QUEUE_API must be0 or1");
static_assert(std::is_same<decltype(RRV2_SENSOR_COMMAND_QUEUE_API), int>::value,
              "RRV2_SENSOR_COMMAND_QUEUE_API must be an integer declaration");
#endif

// The control owner alone declares implementation; no production default claim.
#ifdef RRV2_CONTROL_LOCAL_API
#define RRV2_LOCAL_STRING_INNER(x) #x
#define RRV2_LOCAL_STRING(x) RRV2_LOCAL_STRING_INNER(x)
static_assert(sizeof(RRV2_LOCAL_STRING(RRV2_CONTROL_LOCAL_API))==2 &&
              (RRV2_LOCAL_STRING(RRV2_CONTROL_LOCAL_API)[0]=='0' ||
               RRV2_LOCAL_STRING(RRV2_CONTROL_LOCAL_API)[0]=='1'),
              "RRV2_CONTROL_LOCAL_API must be literal0 or1");
#undef RRV2_LOCAL_STRING
#undef RRV2_LOCAL_STRING_INNER
#endif

namespace app {
#if defined(RRV2_CONTROL_LOCAL_API) && RRV2_CONTROL_LOCAL_API == 1
static bool localReady=false;
static protocol::Result startLocal() { return localReady ? control::startLocal() : protocol::Result{protocol::Code::not_ready}; }
#endif
#if RRV2_PROTOCOL_MODE
static protocol::NegotiatedState protocolState;
static bool configureProtocol(protocol::SessionPolicy &policy) {
  protocol::PolicyOptions options;
  options.mode = RRV2_PROTOCOL_MODE == 1 ? protocol::NegotiationMode::prefer_v2 : protocol::NegotiationMode::require_v2;
  options.supported |= fleet_contract::KEEPALIVE_FEATURE | fleet_contract::REPLAY_FEATURE | 32;
  // Only the compiled owner may declare its implemented configuration features.
#ifdef RRV2_CONTROL_CONFIG_FEATURES
  options.supported |= uint64_t(RRV2_CONTROL_CONFIG_FEATURES);
#endif
  if((options.supported&15)==15&&control::lifecycle::owner().bound())options.supported|=fleet_contract::LIFECYCLE_FEATURE;
  if(options.supported&fleet_contract::LIFECYCLE_FEATURE)options.supported|=navigation::implementedFeatures();
  if (!policy.configure(options, protocolState)) return false;
  fleetSetCapability(fleet_contract::UPGRADE_CAPABILITY, true);
#if CAMERA_OV
  fleetSetCapability(fleet_contract::CAMERA_CAPABILITY, true);
#endif
  return true;
}
#endif
static protocol::Result captureState(protocol::StateSample &out) {
  return {control::captureState(out) ? protocol::Code::ok : protocol::Code::unsupported};
}
static bool lifecycleSession(){
  protocol::Identity identity;uint64_t connection=0;
  if(!fleetCurrentSession(identity,connection))return false;
  control::lifecycle::owner().session(identity,connection);return true;
}
static protocol::FeatureHooks featureHooks() {
  protocol::FeatureHooks hooks;
  hooks.control = control::dispatchFeature;
  static const protocol::LifecycleHooks lifecycle={
    [](const protocol::LifecycleRequest &request,protocol::FeatureReplyBuffer &out){
      if(!lifecycleSession())return protocol::Result{protocol::Code::not_ready};
      const int64_t at=esp_timer_get_time();return control::lifecycle::owner().request(request,at>0?uint64_t(at):0,out);
    },
    [](const protocol::SampleStamp &stamp){return lifecycleSession()&&sensors::capture::begin().serial&&control::lifecycle::owner().ready(stamp);},
    [](const protocol::LifecycleEvent &event){if(lifecycleSession())control::lifecycle::owner().admitted(event);},
    [](const protocol::PreOriginState &state){
      return lifecycleSession()&&sensors::capture::begin().serial&&control::preOriginAvailable()&&
        control::lifecycle::owner().readyPreOrigin(state);
    }
  };
  hooks.lifecycle=&lifecycle;
  hooks.navigation = navigation::dispatchFeature;
  hooks.path = navigation::dispatchNavigation;
  hooks.read_revision = control::readRevision;
  hooks.read_config = control::readPolicyConfig;
  hooks.capture_state = captureState;
  return hooks;
}
static bool captureProof(sensors::capture::Context &out) {
  protocol::Revision applied;out.native_epoch=control::lifecycle::owner().epoch();
  if(!fleetCurrentSession(out.identity,out.connection))return false;
  if(control::preOriginAvailable()&&control::lifecycle::owner().preOriginAdmitted())return true;
  return control::readRevision(out.revision) &&
    control::configurationMatches(out.revision) && control::local::safetyEpoch(out.reset).ok() &&
    sensors::captureConfiguration(applied,out.generation) &&
    applied.config_epoch==out.revision.config_epoch && applied.calibration_revision==out.revision.calibration_revision &&
    protocol::equal(applied.active_hash,out.revision.active_hash);
}
static void refreshCapture(){
  auto &broker=sensors::capture::broker();const auto observed=broker.proof();sensors::capture::Context current;
  if(captureProof(current))broker.publish(observed,current);
}
static void refreshRetention(){
  static control::configuration::LocalConfig config;
  auto &owner=sensors::retention::owner();
  const auto observed=sensors::retention::fence().get();
  if(!control::readLocalConfig(config).ok())return;
  owner.configure(config.observation_buffer_bytes);
  if(!owner.enabled())return;
  const auto identity=diagnostics::snapshot().identity;protocol::ReplaySource source={};
  if(identity.kind==protocol::IdentityKind::boot){source.robot=identity.boot.robot_id;source.boot=identity.boot.boot_id;}
  else if(identity.kind==protocol::IdentityKind::connected){source.robot=identity.connected.robot_id;source.boot=identity.connected.boot_id;}
  else return;
  source.kind=2;
  protocol::Revision applied;uint64_t generation=0,reset=0,epoch=0,cutoff=0;
  if(control::configurationMatches(config.revision)&&control::local::safetyEpoch(reset).ok()&&
     sensors::captureConfiguration(applied,generation)&&control::lifecycle::revisionEqual(config.revision,applied)&&
     control::lifecycle::owner().capture(epoch,cutoff)){
    source.flags=7;source.revision=config.revision;source.generation=generation;source.native_epoch=epoch;
  }
  owner.publish(observed,source,reset,cutoff);
  const int64_t now=esp_timer_get_time();if(now>0&&uint64_t(now)<UINT64_MAX-1000000)
    sensors::setDemand({UINT64_MAX,sensors::DemandKind::recording,uint64_t(now)+1000000,0});
}
static bool resolveCapture(const sensors::capture::Observation &sample,protocol::SampleStamp &out){
  sensors::capture::Context current,captured;
  if(!sample.id || !sample.acquired_us || !captureProof(current) || !sensors::capture::broker().resolve(sample.ticket,current,&captured)||
     protocol::unconfigured(captured.revision))return false;
  out={sample.id,sample.acquired_us,captured.revision,captured.native_epoch};return true;
}
static void deliverTof(uint8_t sensor,const uint8_t *data,size_t size,const sensors::capture::Observation &sample){
  protocol::SampleStamp stamp={};const bool valid=resolveCapture(sample,stamp);
  fleetSendStampedTof(sensor,data,size,valid?&stamp:nullptr,sample.ticket.serial);
}
static void deliverImu(const imu::Sample &sample){
  sensors::capture::Observation observation;observation.id=sample.acquisition_id;observation.acquired_us=sample.acquired_us;observation.ticket=sample.ticket;
  protocol::SampleStamp stamp={};const bool valid=resolveCapture(observation,stamp);
  fleetSendStampedImu(sample.seq,sample.q,sample.gyro,sample.accel,sample.accuracy,valid?&stamp:nullptr,sample.ticket.serial);
}
void setup() {
  control::createMotorMutex();
  usb::initializeLed();  // RRV2: always false (no LED hardware)
  control::beginMotors();

  Serial.begin(921600);
  Serial.setTxTimeoutMs(10);
  control::lifecycle::owner().bind([](const protocol::Revision &expected){
    protocol::Revision active;
    if(!control::readRevision(active))return protocol::Result{protocol::Code::not_ready};
    if(!control::lifecycle::revisionEqual(expected,active))return protocol::Result{protocol::Code::stale};
    return estimation::requestReset();
  });
  control::bindFeatureEmitter(fleetEmitFeature);
  navigation::bindFeatureEmitter(fleetEmitFeature);
#if defined(RRV2_CONTROL_LOCAL_API) && RRV2_CONTROL_LOCAL_API == 1
  const auto local = usb::bindLocalControl(startLocal);
  const auto retire = fleetBindTransportRetirement(navigation::transportRetired);
  localReady=protocol::valid(local) && local.ok() && protocol::valid(retire) && retire.ok();
  if(!localReady)control::stopAllMotors();
#endif
#if RRV2_PROTOCOL_MODE
  fleetBegin(control::driveBoth, control::stopAllMotors, control::driveSpeed, control::configureSpeed, featureHooks(), configureProtocol);
#else
  fleetBegin(control::driveBoth, control::stopAllMotors, control::driveSpeed, control::configureSpeed, featureHooks());
#endif
  uint32_t t0 = millis();
  while (!Serial && millis() - t0 < 3000) delay(10);  // native CDC: wait briefly for the host, never forever

  usb::logf("boot: RRV2 fw (VL53L5CX + interface), protocol v%d", 1);

  sensors::Hooks sensorHooks={usb::logf, usb::ack, usb::printBanner, usb::sendFrame, usb::captureFrameLed};
  sensorHooks.tofDelivery=deliverTof;sensorHooks.imuDelivery=deliverImu;sensors::bind(sensorHooks);
#if defined(RRV2_SENSOR_COMMAND_QUEUE_API) && RRV2_SENSOR_COMMAND_QUEUE_API == 1
  usb::bindSensorCommands({sensors::submitUsbCommand, sensors::takeUsbReply});
#endif
  sensors::begin();

#if CAMERA_OV
  if (camera::boot()) { usb::logf("init: camera %s detected; viewer http://<robot>/ , stream :81/stream (10 fps cap, sensor off when idle)", camera::sensorName()); }
  else usb::logf("init: camera NOT found (expansion board seated? ribbon?)");
#endif
  estimation::begin();
  navigation::begin();
}

static void logWifiChanges() {
  static uint32_t last = 0;
  static int lastStatus = -1;
  uint32_t now = millis();
  if (now - last < 1000) return;
  last = now;
  int s = WiFi.status();
  if (s == lastStatus) return;
  lastStatus = s;
  if (s == WL_CONNECTED) usb::logf("wifi: connected ssid=%s ip=%s rssi=%d host=rrv2-%s ota=%s modem_sleep=%d tx=%.1fdBm flush=%dms",
                              WiFi.SSID().c_str(), WiFi.localIP().toString().c_str(), WiFi.RSSI(),
                              fleetRobotId(), strlen(RRV2_OTA_PASSWORD) >= 12 ? "on" : "off",
                              RRV2_WIFI_MODEM_SLEEP, WiFi.getTxPower() / 4.0, RRV2_FLEET_FLUSH_MS);
  else usb::logf("wifi: not connected (status %d)", s);
}

// Loop profiler: passes per second and the worst pass, reported every 10 s.
static uint32_t profPasses = 0, profWorstUs = 0, profAt = 0, profTofUs = 0, profNetUs = 0, profEstimateUs = 0, profSafetyUs = 0;
static void profReport() {
  uint32_t now = millis();
  if (now - profAt < 10000) return;
  float s = (now - profAt) / 1000.0f;
  const auto delivery=fleetDeliveryStats();
  usb::logf("loop: %.1f passes/s, worst %lu ms, sensor delivery %lu ms/s, net %lu ms/s, heap %lu", profPasses / s, (unsigned long)(profWorstUs / 1000),
       (unsigned long)(profTofUs / 1000 / s), (unsigned long)(profNetUs / 1000 / s), (unsigned long)ESP.getFreeHeap());
  usb::logf("services: estimation %lu ms/s, safety %lu ms/s; delivery totals: coalesced=%llu capacity=%llu invalid_metadata=%llu",
       (unsigned long)(profEstimateUs / 1000 / s), (unsigned long)(profSafetyUs / 1000 / s),
       (unsigned long long)delivery.coalesced, (unsigned long long)delivery.capacity, (unsigned long long)delivery.invalid_metadata);
  profPasses = 0; profWorstUs = 0; profTofUs = 0; profNetUs = 0; profEstimateUs = 0; profSafetyUs = 0; profAt = now;
}

void loop() {
  uint32_t passStart = micros();
  ++profPasses;
  usb::pollCommands();
  control::motorService();  // must run even when the sensor is offline or paused
  logWifiChanges();
  for (int i = 0; i < 2; ++i) if (control::takeSpeedFault(i == 1)) {
    usb::logf("motor: %s wheel moved AGAINST its speed command for 300 ms; stopped. Motor or encoder sign in the profile is wrong.", i == 1 ? "left" : "right");
  }
#if CAMERA_OV
  camera::service();
#endif
  sensors::serviceTofBringUp();
  sensors::retryTofIfAbsent();
  sensors::serviceSensorPower();
  profReport();
  if(control::preOriginAvailable())refreshCapture();
  {
    uint32_t t0 = micros();
    fleetPoll(control::encoderCount(true), control::encoderCount(false), control::motorPercent(true), control::motorPercent(false),
              sensors::online(), sensors::configuration().streaming, sensors::sequence());
    profNetUs += micros() - t0;
  }
  struct PassEnd { uint32_t start; ~PassEnd() { uint32_t d = micros() - start; if (d > profWorstUs) profWorstUs = d; } } passEnd{passStart};

  protocol::Identity lifecycleIdentity;uint64_t lifecycleConnection=0;
  if(fleetCurrentSession(lifecycleIdentity,lifecycleConnection))control::lifecycle::owner().session(lifecycleIdentity,lifecycleConnection);
  refreshCapture();
  refreshRetention();
  sensors::pollImu();
  sensors::acquire(profTofUs);
  uint32_t stageStart=micros();
  estimation::service();
  if(fleetCurrentSession(lifecycleIdentity,lifecycleConnection)){
    protocol::FeatureEvent event={};
    for(unsigned i=0;i<2&&control::lifecycle::owner().next(lifecycleIdentity,event);++i)
      if(!fleetEmitFeature(event).accepted)break;
  }
  if(fleetCurrentSession(lifecycleIdentity,lifecycleConnection))sensors::retention::owner().offerBatch(lifecycleIdentity,lifecycleConnection,fleetEmitFeature);
  profEstimateUs+=micros()-stageStart;
#if defined(RRV2_CONTROL_LOCAL_API) && RRV2_CONTROL_LOCAL_API == 1
  stageStart=micros();
  if(localReady)control::serviceLocal();
  profSafetyUs+=micros()-stageStart;
#endif
  navigation::service();
}

}  // namespace app
