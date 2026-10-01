#include "sensors/service.h"
#include "sensors/demand.h"
#include "fleet_network.h"
#include "esp32-hal-i2c.h"

#define I2C_SDA_PIN   I2C1_SDA_PIN   // ToF bus, from the board file
#define I2C_SCL_PIN   I2C1_SCL_PIN
#ifndef I2C_HZ
#define I2C_HZ        1000000UL   // fast-mode plus; three 8x8 frames per 100 ms do not fit at 400 kHz
#endif
#define I2C_HZ_FALLBACK 400000UL
#define WIRE_MAX_PACKET 128       // SparkFun default is 32; ESP32 Wire buffer is 128. Only settable AFTER begin().

#define TOF_I2C_ADDR  0x29        // 7-bit (library DEFAULT_I2C_ADDR >> 1)

#define FRAME_RANGING 0x01
#define FRAME_RAW_MAX sensors::kFrameRawMax
#define PROTOCOL_VERSION 1
#define POLL_INTERVAL_MS 2

namespace sensors {
static Hooks hooks;
static tofm::Fleet tofFleet;
static SparkFun_VL53L5CX &tof = tofFleet.sensor[0];
#define TOF_SWITCH_TIMEOUT_MS 3000    // boot waits this long for the ENABLE switch; loop() retries later
#define TOF_RETRY_MS 3000             // how often loop() looks for sensors while none is online
static VL53L5CX_ResultsData results;  // ~1.9 kB with 2 targets — keep global, not on the stack

static Config cfg;
static bool     tofOk = false;
// BNO085 IMU (board file says whether it exists and on which pins). Handled by
// src/sensors/imu_bno085.cpp in its own task; the loop forwards samples to the fleet
// and answers the USB IMU command from the latest copy.
#ifdef RRV2_IMU_WT901
#define WT901_I2C_HZ 100000  // no external pull-ups on I2C line 2: the ESP32's internal ones at 100 kHz
#define IMU_REPORT_MS 10     // WT901 polled at 100 Hz (each poll is a 24-byte burst, about 2.5 ms at 100 kHz); heading lag matters on the narrow track
#else
#define IMU_REPORT_MS 10
#endif
static bool     imuOk = false;
static imu::Sample imuLast;
static uint32_t i2cHz = I2C_HZ;
static uint32_t seqNum = 0;
static uint32_t lastPollMs = 0;
// ---------------- little-endian putters ----------------
static inline void putU8(uint8_t *p, size_t &o, uint8_t v)  { p[o++] = v; }
static inline void putU16(uint8_t *p, size_t &o, uint16_t v) { p[o++] = v & 0xFF; p[o++] = v >> 8; }
static inline void putI16(uint8_t *p, size_t &o, int16_t v)  { putU16(p, o, (uint16_t)v); }
static inline void putU32(uint8_t *p, size_t &o, uint32_t v) {
  p[o++] = v & 0xFF; p[o++] = (v >> 8) & 0xFF; p[o++] = (v >> 16) & 0xFF; p[o++] = (v >> 24) & 0xFF;
}

// ---------------- ranging frame emission ----------------
// Builds the v1 ranging payload (PROTOCOL.md §3.1) for any of the three
// sensors into p; returns its length. Config fields describe position A's
// settings, which B and C copy at boot (§3 config commands act on A only).
size_t buildRangingPayload(uint8_t *p, const VL53L5CX_ResultsData &d, uint32_t seq,
                                  uint8_t ledState, uint8_t ledTransition) {
  size_t o = 0;

  // header — layout per PROTOCOL.md §3.1
  putU8(p, o, FRAME_RANGING);
  putU8(p, o, PROTOCOL_VERSION);
  putU32(p, o, seq);
  putU32(p, o, millis());
  putU8(p, o, (uint8_t)(int8_t)-128);  // silicon_temp sentinel: not exposed by the SparkFun wrapper's bundled ULD
  putU8(p, o, cfg.resolution);
  putU8(p, o, (uint8_t)VL53L5CX_NB_TARGET_PER_ZONE);
  putU8(p, o, ledState);               // actual drive during this frame
  putU8(p, o, cfg.led_duty_cmd);       // commanded duty (remembered across LED OFF)
  putU8(p, o, ledTransition);
  putU8(p, o, cfg.sharpener);
  putU8(p, o, cfg.target_order);
  putU8(p, o, cfg.ranging_mode);
  putU8(p, o, cfg.integration_ms);
  putU8(p, o, cfg.freq_hz);
  putU8(p, o, cfg.tag_len);
  memcpy(p + o, cfg.tag, cfg.tag_len);
  o += cfg.tag_len;

  // zone block — native zone order, raw indices (host applies orientation)
  const uint8_t Z = cfg.resolution;
  for (uint8_t z = 0; z < Z; z++) {
    putU32(p, o, d.ambient_per_spad[z]);
    putU32(p, o, d.nb_spads_enabled[z]);
    putU8(p, o, d.nb_target_detected[z]);
  }

  // zone-target block — zone-major, target-minor (ST ULD array layout)
  for (uint8_t z = 0; z < Z; z++) {
    for (uint8_t t = 0; t < VL53L5CX_NB_TARGET_PER_ZONE; t++) {
      const uint16_t i = (uint16_t)z * VL53L5CX_NB_TARGET_PER_ZONE + t;
      putU32(p, o, d.signal_per_spad[i]);
      putU16(p, o, d.range_sigma_mm[i]);
      putI16(p, o, d.distance_mm[i]);
      putU8(p, o, d.target_status[i]);
      putU8(p, o, d.reflectance[i]);
    }
  }

  return o;
}

// Position A: legacy USB stream plus fleet sensor 0.
static void emitRangingFrame(const VL53L5CX_ResultsData &d,
                             uint8_t ledState, uint8_t ledTransition) {
  static uint8_t p[FRAME_RAW_MAX];
  size_t o = buildRangingPayload(p, d, seqNum++, ledState, ledTransition);
  // With no USB host attached the CDC write of a ~1 kB frame blocks in 64-byte
  // chunks until each tx timeout, which was dragging the whole loop to ~8 Hz.
  if (Serial) hooks.usbFrame(p, o);
  fleetSendTof(0, p, o);
}

// Positions B and C: fleet only (sensor 1 and 2), own sequence counters.
static uint32_t auxSeq[tofm::N] = {};
static bool auxRanging[tofm::N] = {};
static void emitAuxRangingFrame(int i, const VL53L5CX_ResultsData &d) {
  static uint8_t p[FRAME_RAW_MAX];
  size_t o = buildRangingPayload(p, d, auxSeq[i]++, 0, 0);
  fleetSendTof(uint8_t(i), p, o);
}

// ---------------- sensor config ----------------
// Setters/getters are only legal while ranging is stopped (the "config
// dance", PROTOCOL.md §4.2). At boot that is guaranteed; command handlers go
// through danceStop()/danceStart().
static bool applySensorConfigTo(SparkFun_VL53L5CX &tof) {
  bool ok = true;
  if (!tof.setResolution(cfg.resolution)) { hooks.log("cfg: setResolution(%u) FAILED", cfg.resolution); ok = false; }
  if (!tof.setRangingFrequency(cfg.freq_hz)) { hooks.log("cfg: setRangingFrequency(%u) FAILED", cfg.freq_hz); ok = false; }
  if (!tof.setRangingMode(cfg.ranging_mode ? SF_VL53L5CX_RANGING_MODE::AUTONOMOUS
                                           : SF_VL53L5CX_RANGING_MODE::CONTINUOUS)) {
    hooks.log("cfg: setRangingMode FAILED"); ok = false;
  }
  if (!tof.setSharpenerPercent(cfg.sharpener)) { hooks.log("cfg: setSharpenerPercent(%u) FAILED", cfg.sharpener); ok = false; }
  if (!tof.setTargetOrder(cfg.target_order ? SF_VL53L5CX_TARGET_ORDER::STRONGEST
                                           : SF_VL53L5CX_TARGET_ORDER::CLOSEST)) {
    hooks.log("cfg: setTargetOrder FAILED"); ok = false;
  }
  return ok;
}
static bool applySensorConfig() { return applySensorConfigTo(tof); }

// Read the sensor's actual accepted values back into cfg so the banner, every
// frame header, and every ACK report silicon truth, not intent. Ranging must
// be stopped when this is called.
//
// Read-backs are RANGE-CHECKED before caching: on a transient I2C fault the
// SparkFun getters return 0 / enum ERROR, and caching garbage would poison
// later validation math (a cached freq_hz=0 would make integCeiling() divide
// by zero and panic-reboot the board). Invalid read-backs keep the previous
// cached value and log loudly.
static void refreshConfigFromSensor() {
  uint8_t r = tof.getResolution();
  if (r == VL53L5CX_RESOLUTION_4X4 || r == VL53L5CX_RESOLUTION_8X8) cfg.resolution = r;
  else hooks.log("cfg: getResolution read-back invalid (%u) — keeping %u", r, cfg.resolution);

  uint8_t f = tof.getRangingFrequency();
  if (f >= 1 && f <= 60) cfg.freq_hz = f;
  else hooks.log("cfg: getRangingFrequency read-back invalid (%u) — keeping %u", f, cfg.freq_hz);

  uint8_t s = tof.getSharpenerPercent();
  if (s <= 99) cfg.sharpener = s;
  else hooks.log("cfg: getSharpenerPercent read-back invalid (%u) — keeping %u", s, cfg.sharpener);

  SF_VL53L5CX_TARGET_ORDER to = tof.getTargetOrder();
  if (to == SF_VL53L5CX_TARGET_ORDER::STRONGEST) cfg.target_order = 1;
  else if (to == SF_VL53L5CX_TARGET_ORDER::CLOSEST) cfg.target_order = 0;
  else hooks.log("cfg: getTargetOrder read-back ERROR — keeping %u", cfg.target_order);

  SF_VL53L5CX_RANGING_MODE rm = tof.getRangingMode();
  if (rm == SF_VL53L5CX_RANGING_MODE::AUTONOMOUS) cfg.ranging_mode = 1;
  else if (rm == SF_VL53L5CX_RANGING_MODE::CONTINUOUS) cfg.ranging_mode = 0;
  else hooks.log("cfg: getRangingMode read-back ERROR — keeping %u", cfg.ranging_mode);

  uint32_t integ = tof.getIntegrationTime();
  if (integ >= 2 && integ <= 1000) cfg.integration_ms = (integ > 255) ? 255 : (uint8_t)integ;
  else hooks.log("cfg: getIntegrationTime read-back invalid (%lu) — keeping %u",
            (unsigned long)integ, cfg.integration_ms);
}

// -- the config dance ------------------------------------------------------
bool danceStop() {
  if (!tofOk) { hooks.ack("ERR sensor offline"); return false; }
  if (!tof.stopRanging()) {
    hooks.log("cfg: stopRanging FAILED — configuration aborted");
    hooks.ack("ERR stopRanging failed; configuration not applied");
    return false;
  }
  return true;
}

// Refresh + restart. Returns false when ranging could not be restarted, in
// which case the sensor is marked offline (visible via BANNER: sensor_online=0)
// — the host is never left silently waiting for frames that won't come.
bool danceStart() {
  refreshConfigFromSensor();
  if (!tof.startRanging()) {
    tofOk = false;
    hooks.log("cfg: startRanging FAILED after config change — sensor OFFLINE (BANNER shows sensor_online=0)");
    return false;
  }
  return true;
}

// ---------------- setup / loop ----------------
// The ToF assignment sequence runs in its own task so a sensor that stalls its
// firmware upload can never block the main loop (Wi-Fi, fleet link, OTA, USB
// commands keep running). Its log lines go through a queue and are printed by
// the loop; when the task finishes, the loop applies the ranging configuration,
// starts streaming, and prints the banner. Nothing else touches the ToF bus
// while the task is busy.
class QueuedLog : public Print {
 public:
  QueueHandle_t q = nullptr; char line[120]; size_t n = 0;
  size_t write(uint8_t c) override {
    if (c == '\n') { line[n] = 0; if (q) xQueueSend(q, line, 0); n = 0; return 1; }
    if (n < sizeof(line) - 1) line[n++] = (char)c;
    return 1;
  }
};
static QueuedLog tofLog;
static volatile bool tofBusy = false, tofDone = false;
static tofm::Result tofResult = tofm::SWITCH_TIMEOUT;
static uint32_t tofTaskSwitchMs = 0, tofTaskStartedMs = 0;
static TaskHandle_t tofTaskHandle = nullptr;
static int tofKills = 0;                    // bring-ups abandoned this boot
#define TOF_BRINGUP_TIMEOUT_MS 40000        // whole-sequence limit (safety net)
#define TOF_UPLOAD_TIMEOUT_MS 20000         // one upload takes ~2-3 s; a stall abandoned earlier than this leaves the sensor mid-transfer and the retry stalls too
#define TOF_MAX_KILLS 3

// ---- Sensor power: range only while a host is collecting ----
// "Collecting" = a welcomed fleet host has sent SENSORS on (a connected host
// alone leaves the robot idle), or a USB host has the port open with
// streaming on. Otherwise the ToF sensors are stopped and put in the
// VL53L5CX low-power mode (firmware and configuration are retained, so waking
// takes milliseconds and no re-upload) and the IMU drops to a keep-alive rate:
// without a WAKE line it can only be reconfigured inside its own INT windows,
// so it must keep reporting slowly to be brought back to full rate.
#define IMU_IDLE_REPORT_MS 250
static bool tofRangingA = false;                 // sensor A currently ranging
static bool auxReady[tofm::N] = {};              // B/C configured at bring-up (ranging state is auxRanging[])
static bool sensorsActive = true;                // bring-up leaves everything running; loop idles it if nobody collects
static uint32_t sensorsIdleSinceMs = 0;

bool collecting() {
  const bool independent=demandWanted(); // retire remote generation even with legacy/USB demand
  return independent || fleetSensorsWanted() || ((bool)Serial && cfg.streaming);
}

static void setTofRanging(bool on) {
  int ranging = 0, present = 0;
  for (int i = 0; i < tofm::N; ++i) {
    bool ready = i == 0 ? tofFleet.present[0] : auxReady[i];
    if (!ready) continue;
    ++present;
    SparkFun_VL53L5CX &s = tofFleet.sensor[i];
    bool ok = on ? (s.setPowerMode(SF_VL53L5CX_POWER_MODE::WAKEUP) && s.startRanging())
                 : (s.stopRanging() && s.setPowerMode(SF_VL53L5CX_POWER_MODE::SLEEP));
    if (i == 0) tofRangingA = on && ok; else auxRanging[i] = on && ok;
    if (on && ok) ++ranging;
    if (!ok) hooks.log("tof: sensor %c %s FAILED", tofm::NAME[i], on ? "wake/start" : "stop/sleep");
  }
  if (on && present && !ranging) {
    tofOk = false;   // nothing resumed: let the bring-up retry path rebuild the bus
    hooks.log("tof: no sensor resumed ranging; bring-up will retry");
  }
}

void serviceSensorPower() {
  bool want = collecting();
  if (tofBusy || fleetUpdating()) return;
  uint32_t now = millis();
  if (want == sensorsActive) { sensorsIdleSinceMs = 0; return; }
  if (!want) {   // idle only after the host has been gone for a second (reconnects are not idle)
    if (!sensorsIdleSinceMs) { sensorsIdleSinceMs = now; return; }
    if (now - sensorsIdleSinceMs < 1000) return;
  }
  sensorsIdleSinceMs = 0;
  sensorsActive = want;
  if (tofOk) setTofRanging(want);
  if (imuOk) imu::setRate(want ? IMU_REPORT_MS : IMU_IDLE_REPORT_MS);
  if (want) hooks.log("sensors: active — ToF ranging, IMU every %d ms (host collecting)", IMU_REPORT_MS);
  else hooks.log("sensors: idle — ToF stopped and asleep, IMU every %d ms (no host collecting)", IMU_IDLE_REPORT_MS);
}

static void tofTaskFn(void *) {
  // Firmware uploads run at 400 kHz (long back-to-back writes are the transfers
  // most likely to trip the driver on a marginal bus); ranging runs at I2C_HZ.
  tofFleet.bus[0]->setClock(I2C_HZ_FALLBACK);
  tofResult = tofm::assignAll(tofFleet, tofLog, tofTaskSwitchMs, true);
  tofFleet.bus[0]->setClock(i2cHz);
  tofDone = true;
  tofTaskHandle = nullptr;
  vTaskDelete(nullptr);
}

static void bringUpTof(uint32_t switchTimeoutMs) {
  if (tofBusy || !RRV2_HAS_TOF || tofKills >= TOF_MAX_KILLS) return;
  if (!tofLog.q) tofLog.q = xQueueCreate(48, 120);
  tofOk = false; tofBusy = true; tofDone = false; tofTaskSwitchMs = switchTimeoutMs; tofTaskStartedMs = millis();
  xTaskCreatePinnedToCore(tofTaskFn, "tof", 8192, nullptr, 1, &tofTaskHandle, 1);
}

// A sensor that stalls its firmware upload would hang the bring-up task inside
// the I2C driver forever. After TOF_BRINGUP_TIMEOUT_MS the task is deleted and
// the bus is rebuilt on a fresh driver instance (the old Wire object's mutex
// may be held by the dead task, so it is never used again). Bounded per boot.
static void abandonTofBringUp() {
  if (tofTaskHandle) { vTaskDelete(tofTaskHandle); tofTaskHandle = nullptr; }
  ++tofKills;
  i2cDeinit(0);
  tofm::busRecover(I2C_SDA_PIN, I2C_SCL_PIN, nullptr);
  TwoWire *fresh = new TwoWire(0);
  fresh->begin(I2C_SDA_PIN, I2C_SCL_PIN, i2cHz);
  fresh->setTimeOut(20);
  for (int i = 0; i < tofm::N; ++i) {
#if defined(TOF_TOPOLOGY_PER_BUS)
    if (i == 0)
#endif
      tofFleet.bus[i] = fresh;
    tofFleet.present[i] = false;
  }
  tofBusy = false; tofDone = false; tofOk = false;
  hooks.log("tof: bring-up abandoned after %lu s (a sensor stalled its firmware upload); I2C driver rebuilt; ToF offline (%d/%d attempts)",
       (unsigned long)((millis() - tofTaskStartedMs) / 1000), tofKills, TOF_MAX_KILLS);
  tofm::uploadStartedMs = 0;
  if (tofKills >= TOF_MAX_KILLS) hooks.log("tof: giving up on the sensors until the next reboot");
  hooks.banner();
}

// Called from loop(): drains the task's log lines and finishes the bring-up.
void serviceTofBringUp() {
  static char line[120];
  // Hold the sequence's log lines until the fleet link is welcomed (or 20 s),
  // so a boot watched from the fleet server still shows the whole sequence.
  if (tofLog.q && !fleetOwnsMotors() && millis() < 20000 && !Serial) return;
  while (tofLog.q && xQueueReceive(tofLog.q, line, 0) == pdTRUE) hooks.log("%s", line);
  if (!tofBusy) return;
  if (!tofDone) {
    uint32_t up = tofm::uploadStartedMs;
    if ((up && millis() - up > TOF_UPLOAD_TIMEOUT_MS) || millis() - tofTaskStartedMs > TOF_BRINGUP_TIMEOUT_MS) abandonTofBringUp();
    return;
  }
  tofBusy = false;
  int present = 0;
  for (int i = 0; i < tofm::N; ++i) present += tofFleet.present[i] ? 1 : 0;
  hooks.log("init: tof sequence %s, present=%d/%d", tofm::resultName(tofResult), present, tofm::N);
  tofOk = (tofResult == tofm::OK || tofResult == tofm::SENSOR_MISSING) && present > 0;
  if (tofOk) {
    // Configure and start every present sensor. If anything fails at the
    // ranging bus speed, drop to the fallback speed for this boot and try once
    // more: a bus that uploads fine at 400 kHz may not be clean at 1 MHz.
    for (int attempt = 0; attempt < 2; ++attempt) {
      bool allOk = true;
      if (tofFleet.present[0]) {
        bool ok = applySensorConfig();
        refreshConfigFromSensor();
        ok = tof.startRanging() && ok;
        if (!ok) allOk = false;
        tofRangingA = ok;
        hooks.log("init: sensor A at 0x%02X %s (I2C %lu Hz)", tofm::ADDR[0], ok ? "ranging (USB + fleet)" : "config/start FAILED", (unsigned long)i2cHz);
      } else {
        hooks.log("init: sensor A absent; USB ranging stream idle, other positions stream over the fleet link");
      }
      for (int i = 1; i < tofm::N; ++i) {
        auxReady[i] = auxRanging[i] = false;
        if (!tofFleet.present[i]) continue;
        bool ok = applySensorConfigTo(tofFleet.sensor[i]) && tofFleet.sensor[i].startRanging();
        auxReady[i] = auxRanging[i] = ok;
        if (!ok) allOk = false;
        hooks.log("init: sensor %c at 0x%02X %s", tofm::NAME[i], tofm::ADDR[i], ok ? "ranging (fleet only)" : "config/start FAILED");
      }
      if (allOk || i2cHz == I2C_HZ_FALLBACK) break;
      i2cHz = I2C_HZ_FALLBACK;
      tofFleet.bus[0]->setClock(i2cHz);
      hooks.log("init: retrying sensor config at %lu Hz", (unsigned long)i2cHz);
    }
    hooks.banner();
    if (!sensorsActive) { setTofRanging(false); hooks.log("init: no host collecting; ToF sensors stopped and asleep"); }
  } else {
    hooks.log("init: VL53L5CX A NOT READY (SDA=%d SCL=%d) — ENABLE switch, wiring or power. Still answering commands.", I2C_SDA_PIN, I2C_SCL_PIN);
    hooks.banner();
  }
}

static void bringUpImu() {
  imuOk = imu::begin(IMU_REPORT_MS);
#ifdef RRV2_IMU_WT901
  pinMode(I2C2_SDA_PIN, INPUT_PULLUP); pinMode(I2C2_SCL_PIN, INPUT_PULLUP);
  Wire1.begin(I2C2_SDA_PIN, I2C2_SCL_PIN, WT901_I2C_HZ);   // the driver keeps the internal pull-ups on
  Wire1.setTimeOut(20);
  if (imuOk) hooks.log("init: WT901 on I2C line 2 (SDA=%d SCL=%d, %lu Hz, internal pull-ups), polled every %d ms; status lines follow as imu:",
                  I2C2_SDA_PIN, I2C2_SCL_PIN, (unsigned long)WT901_I2C_HZ, IMU_REPORT_MS);
#else
  if (imuOk) hooks.log("init: BNO085 task started (SPI, reports every %d ms); status lines follow as imu:", IMU_REPORT_MS);
#endif
}

void pollImu() {
#ifdef RRV2_IMU_WT901
  if (imuOk && !fleetUpdating()) imu::poll(Wire1, WT901_I2C_HZ);   // own bus (I2C line 2), nothing to share with the ToF
#endif
  while (const char *m = imu::takeLog()) hooks.log("imu: %s", m);
  static bool wasOnline = false;
  bool on = imu::online();
  if (on != wasOnline) { wasOnline = on; fleetSetCapability(FLEET_CAP_IMU, on); }
  if (on) {
    static imu::Sample batch[32];
    size_t n = imu::drain(batch, 32);
    for (size_t i = 0; i < n; ++i) fleetSendImu(batch[i].seq, batch[i].q, batch[i].gyro, batch[i].accel, batch[i].accuracy);
    if (n) imuLast = batch[n - 1];
  }
}

void begin() {
  demand_detail::table().rate=[](){return uint16_t(cfg.freq_hz);};
  tofm::busRecover(I2C_SDA_PIN, I2C_SCL_PIN, nullptr);
  Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN, I2C_HZ);   // frequency given to begin(), same path as the driver rebuild
  Wire.setTimeOut(20);
#if defined(TOF_TOPOLOGY_PER_BUS)
  tofm::busRecover(I2C2_SDA_PIN, I2C2_SCL_PIN, nullptr);
  Wire1.begin(I2C2_SDA_PIN, I2C2_SCL_PIN);
  Wire1.setClock(I2C_HZ);
  Wire1.setTimeOut(20);
#endif

  // begin() uploads ~84 kB of sensor firmware over I2C — a visible ~1-3 s
  // pause here is NORMAL, not a hang. Use one clean attempt; if it fails,
  // correct wiring/power and reset the board instead of continuing ambiguously.
  hooks.log("init: VL53L5CX begin() (I2C %lu Hz) — uploads ~84 kB over I2C, takes a few seconds...",
       (unsigned long)i2cHz);
#ifdef RRV2_PIN_PATTERN
  // Diagnostic build (-DRRV2_PIN_PATTERN=1 or 2): no sensor drivers; every
  // sensor-facing line is parked at a fixed level so the connectors can be
  // probed with a meter while the sensor boards are unplugged. Wi-Fi and the
  // fleet link stay up, so the next OTA restores a normal build.
  {
    const int pins[] = {I2C1_SCL_PIN, I2C1_SDA_PIN, TOF_SEL_A_PIN, TOF_SEL_B_PIN, I2C2_SDA_PIN, I2C2_SCL_PIN,
                        IMU_SCK_PIN, IMU_MISO_PIN, IMU_MOSI_PIN, IMU_CS_PIN, IMU_INT_PIN, IMU_RST_PIN};
    const int lv1[]  = {0, 1, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0};
    Wire.end();
    for (size_t i = 0; i < sizeof(pins) / sizeof(pins[0]); ++i) {
      int lv = (RRV2_PIN_PATTERN == 2) ? !lv1[i] : lv1[i];
      pinMode(pins[i], OUTPUT); digitalWrite(pins[i], lv);
      hooks.log("pattern%d: GPIO%d=%d", (int)RRV2_PIN_PATTERN, pins[i], lv);
    }
  }
#else
  bringUpTof(TOF_SWITCH_TIMEOUT_MS);
  bringUpImu();
#endif
}

// Sensors that were off at boot (ENABLE switch, power) are brought up as soon
// as they appear. The sequence blocks for ~8 s, so the fleet session is closed
// first: motors coast, the host sees a clean disconnect, and the robot
// reconnects with a new session afterwards.
void retryTofIfAbsent() {
#ifdef RRV2_PIN_PATTERN
  return;   // diagnostic build: the select lines are parked for a meter
#endif
  static uint32_t last = 0;
  if (!RRV2_HAS_TOF || tofOk || tofBusy || fleetUpdating() || tofKills >= TOF_MAX_KILLS) return;
  uint32_t now = millis();
  if (now - last < (tofKills >= 2 ? 60000u : (uint32_t)TOF_RETRY_MS)) return;   // one quick retry after the first rebuild, then back off
  last = now;
  if (!tofm::anySensor(tofFleet)) return;
  hooks.log("tof: sensors detected after boot, running bring-up (fleet session closed meanwhile)");
  fleetStopSession();
  bringUpTof(500);
}

void acquire(uint32_t &profileTofUs) {
  if (!tofOk || !cfg.streaming || !sensorsActive) return;

  // Throttle only the I2C *polling*; emission is gated purely on data-ready,
  // so exactly one telemetry frame goes out per new sensor frame.
  uint32_t now = millis();
  if (now - lastPollMs < POLL_INTERVAL_MS) return;
  lastPollMs = now;

  uint32_t tofStart = micros();
  struct TofEnd { uint32_t start; uint32_t &total; ~TofEnd() { total += micros() - start; } } tofEnd{tofStart, profileTofUs};
  // B and C first: their frames go to the fleet link only.
  for (int i = 1; i < tofm::N; ++i) {
    if (!auxRanging[i] || !tofFleet.sensor[i].isDataReady()) continue;
    if (tofFleet.sensor[i].getRangingData(&results)) emitAuxRangingFrame(i, results);
  }

  if (!tofRangingA || !tof.isDataReady()) return;

  if (tof.getRangingData(&results)) {
    uint8_t frameLedState, frameTransition;
    hooks.frameLed(frameLedState, frameTransition);
    emitRangingFrame(results, frameLedState, frameTransition);
  } else {
    hooks.log("err: getRangingData failed (seq=%lu)", (unsigned long)seqNum);
  }
}

void bind(const Hooks &value) { hooks = value; }
Config &configuration() { return cfg; }
SparkFun_VL53L5CX &primary() { return tof; }
bool online() { return tofOk; }
bool present(int position) { return tofFleet.present[position]; }
uint32_t busHz() { return i2cHz; }
uint32_t sequence() { return seqNum; }
const imu::Sample &lastImu() { return imuLast; }
}  // namespace sensors

namespace sensors {
bool sampleStamp(uint8_t, uint8_t, uint32_t, protocol::SampleStamp &) { return false; }
}
