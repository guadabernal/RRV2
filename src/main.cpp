/*
  RRV2 firmware — VL53L5CX sensor + wire-protocol interface for the assembled
  robot (XIAO ESP32S3 Plus on the custom carrier + sense board).

  Ported from the marker_study rig firmware, marker_study.ino (M2); that sketch
  is kept verbatim at ../docs/marker_study.ino for reference.
  Protocol: ../PROTOCOL.md (authoritative, unchanged, still v1). ESP32->host
  is COBS-framed binary delimited by 0x00; host->ESP32 is plain ASCII lines.
  The host tools in ../host consume this firmware unmodified.

  Differences from the marker_study rig:
  - Board: Seeed XIAO ESP32S3 Plus (was Waveshare ESP32-S3-Zero).
  - I2C: sense-board "I2C Line 1", SDA=GPIO8 SCL=GPIO7 (was SCL=GPIO9).
  - No marker LED on the robot: GPIO13 belongs to the SPI PLUS bus, so the
    LED is compiled out (LED_GATE_PIN -1). The banner reports led_gpio=-1 and
    led_pwm_ok=0; LED ON / LED BLINK 1 answer ERR. This is the documented
    non-LED-trial path — the host proceeds with a warning.

  QUICK-TEST NOTE
  The stock SparkFun library compiles one target per zone. Two targets per
  zone remain supported if the library is rebuilt with
  VL53L5CX_NB_TARGET_PER_ZONE=2. The boot banner records the compiled value.
*/

#include <Arduino.h>
#include <Wire.h>
#include <SparkFun_VL53L5CX_Library.h>
#include <esp_arduino_version.h>
#include <esp_timer.h>
#include "fleet_config.h"
#include "board_config.h"   // per-robot pin map (include/boards/*.h)
#include "fleet_network.h"
#include "tof_multi.h"
#include <WiFi.h>
#include "imu_bno085.h"
#include "camera_stream.h"
#include <esp_system.h>
#include "esp32-hal-i2c.h"

#if VL53L5CX_NB_TARGET_PER_ZONE < 1 || VL53L5CX_NB_TARGET_PER_ZONE > 2
#error "This rig supports VL53L5CX_NB_TARGET_PER_ZONE = 1 or 2."
#endif
#ifndef VL53L5CX_DISABLE_MOTION_INDICATOR
#warning "Motion indicator is compiled IN — expected -DVL53L5CX_DISABLE_MOTION_INDICATOR in platformio.ini build_flags."
#endif

// ---------------- build-time config ----------------
#define PROTOCOL_VERSION 1

#define SERIAL_BAUD   921600
#define I2C_SDA_PIN   I2C1_SDA_PIN   // ToF bus, from the board file
#define I2C_SCL_PIN   I2C1_SCL_PIN
#ifndef I2C_HZ
#define I2C_HZ        1000000UL   // fast-mode plus; three 8x8 frames per 100 ms do not fit at 400 kHz
#endif
#define I2C_HZ_FALLBACK 400000UL
#define WIRE_MAX_PACKET 128       // SparkFun default is 32; ESP32 Wire buffer is 128. Only settable AFTER begin().

#define LED_PWM_HZ    20000
#define LED_PWM_BITS  8
#define LED_PWM_CHANNEL 4         // core 2.x LEDC API only; 0-3 are the four motor pins

#define TOF_I2C_ADDR  0x29        // 7-bit (library DEFAULT_I2C_ADDR >> 1)

// Motors: DRV8410 dual H-bridge on the carrier (IN/IN interface per bridge;
// xIN2 low + PWM on xIN1 = forward, xIN2 high + inverted PWM = reverse).
// RRV2 extension commands: MOT L|R <pct> <ms> (timed, auto-stop), MOT STOP, ENC.
// Motor and encoder pins come from the board file (include/boards/*.h).
// Both pins of each H-bridge are PWM-capable so forward and reverse can use the
// same (slow-decay) drive mode and give the same torque at the same duty.
#define MOT_CH_R_IN1 0   // PIN_R_PWM
#define MOT_CH_R_IN2 1   // PIN_R_DIR
#define MOT_CH_L_IN1 2   // PIN_L_PWM
#define MOT_CH_L_IN2 3   // PIN_L_DIR
#define MOT_PWM_HZ  20000
#define MOT_PWM_BITS 10
#define MOT_PWM_MAX ((1u << MOT_PWM_BITS) - 1)
#define MOT_MAX_MS  10000

#define FRAME_RANGING 0x01
#define FRAME_LOG     0x02
#define FRAME_ACK     0x03

#define TAG_MAX       32
#define CMD_LINE_MAX  96
#define POLL_INTERVAL_MS 2        // throttles isDataReady() I2C polling; emission is gated purely on data-ready

// Max raw frame: 22-byte header + tag + zone block + zone-target block.
#define FRAME_RAW_MAX (22 + TAG_MAX \
                       + VL53L5CX_RESOLUTION_8X8 * 9 \
                       + VL53L5CX_RESOLUTION_8X8 * VL53L5CX_NB_TARGET_PER_ZONE * 10)
// COBS worst case is len + ceil(len/254); the encoder may also scratch-write
// one byte past its returned length, and sendFrame() appends the 0x00
// delimiter. Slack on top so a future header tweak can't silently overflow.
#define FRAME_ENC_MAX (FRAME_RAW_MAX + (FRAME_RAW_MAX / 254) + 16)
static_assert(FRAME_ENC_MAX >= FRAME_RAW_MAX + (FRAME_RAW_MAX + 253) / 254 + 2,
              "FRAME_ENC_MAX must cover COBS overhead ceil(raw/254) + encoder scratch byte + 0x00 delimiter");

// ---------------- state ----------------
// Three VL53L5CX behind the LPn decoder (include/tof_multi.h). The legacy USB
// ranging stream and every sensor command act on position A; B and C are
// addressed and initialised at boot but not yet streamed.
static tofm::Fleet tofFleet;
static SparkFun_VL53L5CX &tof = tofFleet.sensor[0];
#define TOF_SWITCH_TIMEOUT_MS 3000    // boot waits this long for the ENABLE switch; loop() retries later
#define TOF_RETRY_MS 3000             // how often loop() looks for sensors while none is online
static VL53L5CX_ResultsData results;  // ~1.9 kB with 2 targets — keep global, not on the stack

struct Config {
  uint8_t resolution     = VL53L5CX_RESOLUTION_8X8;  // 64
  uint8_t freq_hz        = 10;
  uint8_t sharpener      = 5;
  uint8_t target_order   = 1;    // wire encoding: 0=closest 1=strongest
  uint8_t ranging_mode   = 0;    // wire encoding: 0=continuous 1=autonomous
  uint8_t integration_ms = 5;    // meaningful in autonomous mode only
  char    tag[TAG_MAX + 1] = "";
  uint8_t tag_len        = 0;
  bool    streaming      = true;
  // LED command state. Kept for wire/command compatibility even though the
  // robot has no LED: DUTY/OFF still update remembered state; ON/BLINK ERR.
  bool    led_on         = false;
  uint8_t led_duty_cmd   = 255;
  bool    led_blink      = false;
} cfg;

static bool     tofOk = false;
// BNO085 IMU (board file says whether it exists and on which pins). Handled by
// src/imu_bno085.cpp in its own task; the loop forwards samples to the fleet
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
static uint32_t shortWrites = 0;   // Serial.write() calls that accepted fewer bytes than asked
static uint32_t seqNum = 0;
static uint32_t cmdSeq = 0;        // count of successfully ACKed commands since boot
static uint32_t lastPollMs = 0;
static char     cmdLine[CMD_LINE_MAX + 1];
static size_t   cmdLen = 0;
static bool     cmdOverflow = false;   // discarding the rest of an overlong line

// LED drive state (what the pin is doing right now, vs cfg = what was commanded)
static bool     ledDriveOn = false;
static uint8_t  ledAppliedDuty = 0;
static bool     ledTransitionPending = false;
static bool     ledPwmOk = false;      // always false on RRV2 (no LED hardware)

// ---------------- motors + encoders ----------------
struct Encoder {
  uint8_t pinA, pinB;
  volatile int32_t count;
  volatile uint8_t prev;
};
static Encoder encR = {PIN_R_ENC_A, PIN_R_ENC_B, 0, 0};
static Encoder encL = {PIN_L_ENC_A, PIN_L_ENC_B, 0, 0};
static const int8_t QDEC[16] = {0, -1, 1, 0, 1, 0, 0, -1,
                                -1, 0, 0, 1, 0, 1, -1, 0};

static void IRAM_ATTR encUpdate(Encoder *e) {
  uint8_t st = (uint8_t)((digitalRead(e->pinA) << 1) | digitalRead(e->pinB));
  e->count += QDEC[(e->prev << 2) | st];
  e->prev = st;
}
static void IRAM_ATTR isrEncL() { encUpdate(&encL); }
static void IRAM_ATTR isrEncR() { encUpdate(&encR); }

static int32_t readEnc(Encoder &e) {
  noInterrupts();
  int32_t c = e.count;
  interrupts();
  return c;
}

static uint32_t motStopAt[2] = {0, 0};  // [0]=R, [1]=L; 0 = no deadline armed
static volatile int8_t motorPct[2] = {0, 0};
static SemaphoreHandle_t motorMutex;
static esp_timer_handle_t motorTimer;

// Caller holds motorMutex. pct: -100..100, 0 = coast. Slow decay both ways:
// the driving pin is held high and the other pin carries the inverted PWM
// (low = drive, high = brake), so |pct| means the same torque in both
// directions. ledcWrite(MOT_PWM_MAX) is a true constant high on this core.
static void setMotor(bool left, int pct) {
  if (!RRV2_HAS_MOTORS) return;
  if (pct < -100) pct = -100;
  if (pct > 100) pct = 100;
  uint8_t in1 = left ? MOT_CH_L_IN1 : MOT_CH_R_IN1;
  uint8_t in2 = left ? MOT_CH_L_IN2 : MOT_CH_R_IN2;
  uint32_t duty = (uint32_t)abs(pct) * MOT_PWM_MAX / 100;
  if (pct == 0) { ledcWrite(in1, 0); ledcWrite(in2, 0); }                        // coast
  else if (pct > 0) { ledcWrite(in1, MOT_PWM_MAX); ledcWrite(in2, MOT_PWM_MAX - duty); }   // forward / brake
  else { ledcWrite(in2, MOT_PWM_MAX); ledcWrite(in1, MOT_PWM_MAX - duty); }                 // reverse / brake
  motorPct[left ? 1 : 0] = pct;
}

// ---------------- wheel-speed controller ----------------
// Per-wheel PI velocity control at 100 Hz (the motor timer), in encoder counts
// per second, chassis-forward positive. The host sends targets with a lease;
// signs and gains come from the robot's profile via the CONFIG command.
// pwm = kff*target + kp*error + ki*integral, clamped, with anti-windup. If the
// wheel keeps moving against its command the signs are wrong: the wheel is
// stopped and a fault is reported rather than running away.
static FleetSpeedConfig spdCfg = {{1, 1}, {1, 1}, 0.02f, 0.01f, 0.05f, 0};
static volatile bool speedMode[2] = {false, false};      // [0]=R, [1]=L
static volatile int16_t targetCps[2] = {0, 0};
static float measCps[2] = {0, 0}, integ[2] = {0, 0};
static int32_t lastEncSpd[2] = {0, 0};
static uint32_t opposedMs[2] = {0, 0};
static volatile bool speedFault[2] = {false, false};
static bool speedFaultLogged[2] = {false, false};

static void speedStep() {   // called from the 10 ms timer only
  xSemaphoreTake(motorMutex, portMAX_DELAY);
  for (int i = 0; i < 2; ++i) {
    int32_t enc = readEnc(i == 1 ? encL : encR);
    int32_t d = enc - lastEncSpd[i]; lastEncSpd[i] = enc;
    int side = i;   // spdCfg arrays are [0] left, [1] right; motor arrays are [0] R, [1] L
    int cfgIdx = (i == 1) ? 0 : 1;
    float cps = spdCfg.encSign[cfgIdx] * d * 100.0f;
    measCps[i] = 0.7f * measCps[i] + 0.3f * cps;
    if (!speedMode[i]) { integ[i] = 0; opposedMs[i] = 0; continue; }
    float target = targetCps[i];
    if (fabsf(target) < 20) { integ[i] = 0; opposedMs[i] = 0; setMotor(i == 1, 0); continue; }
    if (speedFault[i]) { setMotor(i == 1, 0); continue; }
    float err = target - measCps[i];
    float dir = target > 0 ? 1.0f : -1.0f;
    float u = spdCfg.kff * target + spdCfg.kp * err + spdCfg.ki * integ[i];
    // Conditional integration: no wind-up while the output is pinned at the
    // floor or the ceiling and the error would only push it further past.
    bool ceiling = u * dir > 100.0f && err * dir > 0;
    bool floorHeld = spdCfg.minPwm && u * dir < spdCfg.minPwm && err * dir < 0;
    if (!ceiling && !floorHeld) {
      integ[i] += err * 0.01f;
      float ilim = 60.0f / (spdCfg.ki > 0 ? spdCfg.ki : 1);
      if (integ[i] > ilim) integ[i] = ilim; else if (integ[i] < -ilim) integ[i] = -ilim;
      u = spdCfg.kff * target + spdCfg.kp * err + spdCfg.ki * integ[i];
    }
    float pwm = u;
    // The floor follows the target's direction, and a wheel is never driven
    // against its target: when the loop wants to brake, the wheel coasts.
    if (pwm * dir < 0) pwm = 0;
    else if (spdCfg.minPwm && pwm * dir < spdCfg.minPwm) pwm = dir * spdCfg.minPwm;
    if (pwm > 100) pwm = 100; else if (pwm < -100) pwm = -100;
    // sign fault: wheel clearly moving against the command for 300 ms
    if (measCps[i] * target < 0 && fabsf(measCps[i]) > 0.2f * fabsf(target)) {
      opposedMs[i] += 10;
      if (opposedMs[i] >= 300) { speedFault[i] = true; setMotor(i == 1, 0); continue; }
    } else opposedMs[i] = 0;
    setMotor(i == 1, (int)lroundf(spdCfg.motorSign[cfgIdx] * pwm));
    (void)side;
  }
  xSemaphoreGive(motorMutex);
}

static void driveSpeed(int16_t leftCps, int16_t rightCps, uint16_t ms) {
  xSemaphoreTake(motorMutex, portMAX_DELAY);
  uint32_t deadline = millis() + ms;
  motStopAt[0] = motStopAt[1] = deadline ? deadline : 1;
  bool wasSpeed = speedMode[0] && speedMode[1];
  targetCps[1] = leftCps; targetCps[0] = rightCps;
  speedMode[0] = speedMode[1] = true;
  if (!wasSpeed) { integ[0] = integ[1] = 0; speedFault[0] = speedFault[1] = false; }
  xSemaphoreGive(motorMutex);
}

static void configureSpeed(const FleetSpeedConfig &c) {
  xSemaphoreTake(motorMutex, portMAX_DELAY);
  spdCfg = c;
  speedFault[0] = speedFault[1] = false; speedFaultLogged[0] = speedFaultLogged[1] = false;
  integ[0] = integ[1] = 0;
  xSemaphoreGive(motorMutex);
}

static void stopAllMotors() {
  xSemaphoreTake(motorMutex, portMAX_DELAY);
  motStopAt[0] = motStopAt[1] = 0;
  speedMode[0] = speedMode[1] = false; targetCps[0] = targetCps[1] = 0;
  setMotor(false, 0); setMotor(true, 0);
  xSemaphoreGive(motorMutex);
}

static void driveBoth(int left, int right, uint16_t ms) {
  xSemaphoreTake(motorMutex, portMAX_DELAY);
  uint32_t deadline = millis() + ms;
  motStopAt[0] = motStopAt[1] = deadline ? deadline : 1;
  speedMode[0] = speedMode[1] = false;
  setMotor(true, left); setMotor(false, right);
  xSemaphoreGive(motorMutex);
}

// ---------------- COBS + frame TX ----------------
// COBS — direct port of the Wikipedia reference encoder, byte-identical to
// host/protocol.py cobs_encode() (including the short form when the input
// ends exactly on a full 254-byte block; the final code write may land one
// byte past the returned length, which the caller's delimiter overwrites).
// Output has no 0x00; caller appends the 0x00 delimiter. Returns encoded length.
static size_t cobsEncode(const uint8_t *in, size_t len, uint8_t *out) {
  uint8_t *encode = out;
  uint8_t *codep = encode++;
  uint8_t code = 1;
  for (const uint8_t *byte = in; len--; ++byte) {
    if (*byte) { *encode++ = *byte; ++code; }
    if (!*byte || code == 0xFF) {
      *codep = code;
      code = 1;
      codep = encode;
      if (!*byte || len) ++encode;
    }
  }
  *codep = code;
  return (size_t)(encode - out);
}

static void sendFrame(const uint8_t *payload, size_t len) {
  static uint8_t enc[FRAME_ENC_MAX];
  size_t n = cobsEncode(payload, len, enc);
  enc[n++] = 0x00;
  // One write per frame: encoded block + delimiter. A short write means the
  // host stopped draining USB — that frame is torn on the wire (the host's
  // COBS resync drops it). Counted and reported in the banner.
  if (Serial && Serial.write(enc, n) != n) shortWrites++;
}

static void sendText(uint8_t type, const char *s) {
  static uint8_t buf[1 + 255];
  size_t l = strlen(s);
  if (l > 255) l = 255;
  buf[0] = type;
  memcpy(buf + 1, s, l);
  sendFrame(buf, 1 + l);
}

static void logf(const char *fmt, ...) {
  char tmp[224];
  va_list args;
  va_start(args, fmt);
  vsnprintf(tmp, sizeof(tmp), fmt, args);
  va_end(args);
  sendText(FRAME_LOG, tmp);
  fleetSendLog(tmp);
}

static void ack(const char *s) { sendText(FRAME_ACK, s); }

static void ackOk(const char *s) { cmdSeq++; sendText(FRAME_ACK, s); }

// ---------------- little-endian putters ----------------
static inline void putU8(uint8_t *p, size_t &o, uint8_t v)  { p[o++] = v; }
static inline void putU16(uint8_t *p, size_t &o, uint16_t v) { p[o++] = v & 0xFF; p[o++] = v >> 8; }
static inline void putI16(uint8_t *p, size_t &o, int16_t v)  { putU16(p, o, (uint16_t)v); }
static inline void putU32(uint8_t *p, size_t &o, uint32_t v) {
  p[o++] = v & 0xFF; p[o++] = (v >> 8) & 0xFF; p[o++] = (v >> 16) & 0xFF; p[o++] = (v >> 24) & 0xFF;
}

// ---------------- LED (compiled out on RRV2: LED_GATE_PIN < 0) ----------------
static bool ledWriteHw(uint8_t duty) {
#if LED_GATE_PIN < 0
  (void)duty;
  return false;
#elif ESP_ARDUINO_VERSION_MAJOR >= 3
  return ledcWrite(LED_GATE_PIN, duty);
#else
  ledcWrite(LED_PWM_CHANNEL, duty);
  return true;
#endif
}

static bool ledInitHw() {
#if LED_GATE_PIN < 0
  return false;  // no LED hardware — banner reports led_pwm_ok=0
#elif ESP_ARDUINO_VERSION_MAJOR >= 3
  if (!ledcAttach(LED_GATE_PIN, LED_PWM_HZ, LED_PWM_BITS)) return false;
  return ledWriteHw(0);
#else
  if (ledcSetup(LED_PWM_CHANNEL, LED_PWM_HZ, LED_PWM_BITS) <= 0) return false;
  ledcAttachPin(LED_GATE_PIN, LED_PWM_CHANNEL);
  return ledWriteHw(0);
#endif
}

// Hard-off that does not depend on a healthy LEDC path.
static void ledForceLowHw() {
#if LED_GATE_PIN >= 0
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcDetach(LED_GATE_PIN);
#else
  ledcDetachPin(LED_GATE_PIN);
#endif
  pinMode(LED_GATE_PIN, OUTPUT);
  digitalWrite(LED_GATE_PIN, LOW);
#endif
}

// Set the physical drive. Any change of the EFFECTIVE level marks the next
// emitted frame with led_transition=1 (conservative rule, PROTOCOL.md §5).
static bool setLedDrive(bool on) {
  uint8_t duty = on ? cfg.led_duty_cmd : 0;
  if (!ledPwmOk) {
    // OFF is achievable without working PWM; the host explicitly proceeds
    // with led_pwm_ok=0 for non-LED trials.
    if (duty != 0) return false;
    ledForceLowHw();
    if (ledAppliedDuty != 0) ledTransitionPending = true;
    ledAppliedDuty = 0;
    ledDriveOn = false;
    return true;
  }
  if (duty != ledAppliedDuty) {
    if (!ledWriteHw(duty)) {
      logf("led: LEDC write FAILED (duty=%u)", duty);
      ledPwmOk = false;
      ledForceLowHw();
      if (ledAppliedDuty != 0) ledTransitionPending = true;
      ledAppliedDuty = 0;
      ledDriveOn = false;
      return duty == 0;  // an OFF request is now factually satisfied
    }
    ledAppliedDuty = duty;
    ledTransitionPending = true;
  }
  ledDriveOn = on;
  return true;
}

// ---------------- ranging frame emission ----------------
// Builds the v1 ranging payload (PROTOCOL.md §3.1) for any of the three
// sensors into p; returns its length. Config fields describe position A's
// settings, which B and C copy at boot (§3 config commands act on A only).
static size_t buildRangingPayload(uint8_t *p, const VL53L5CX_ResultsData &d, uint32_t seq,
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
  if (Serial) sendFrame(p, o);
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
  if (!tof.setResolution(cfg.resolution)) { logf("cfg: setResolution(%u) FAILED", cfg.resolution); ok = false; }
  if (!tof.setRangingFrequency(cfg.freq_hz)) { logf("cfg: setRangingFrequency(%u) FAILED", cfg.freq_hz); ok = false; }
  if (!tof.setRangingMode(cfg.ranging_mode ? SF_VL53L5CX_RANGING_MODE::AUTONOMOUS
                                           : SF_VL53L5CX_RANGING_MODE::CONTINUOUS)) {
    logf("cfg: setRangingMode FAILED"); ok = false;
  }
  if (!tof.setSharpenerPercent(cfg.sharpener)) { logf("cfg: setSharpenerPercent(%u) FAILED", cfg.sharpener); ok = false; }
  if (!tof.setTargetOrder(cfg.target_order ? SF_VL53L5CX_TARGET_ORDER::STRONGEST
                                           : SF_VL53L5CX_TARGET_ORDER::CLOSEST)) {
    logf("cfg: setTargetOrder FAILED"); ok = false;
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
  else logf("cfg: getResolution read-back invalid (%u) — keeping %u", r, cfg.resolution);

  uint8_t f = tof.getRangingFrequency();
  if (f >= 1 && f <= 60) cfg.freq_hz = f;
  else logf("cfg: getRangingFrequency read-back invalid (%u) — keeping %u", f, cfg.freq_hz);

  uint8_t s = tof.getSharpenerPercent();
  if (s <= 99) cfg.sharpener = s;
  else logf("cfg: getSharpenerPercent read-back invalid (%u) — keeping %u", s, cfg.sharpener);

  SF_VL53L5CX_TARGET_ORDER to = tof.getTargetOrder();
  if (to == SF_VL53L5CX_TARGET_ORDER::STRONGEST) cfg.target_order = 1;
  else if (to == SF_VL53L5CX_TARGET_ORDER::CLOSEST) cfg.target_order = 0;
  else logf("cfg: getTargetOrder read-back ERROR — keeping %u", cfg.target_order);

  SF_VL53L5CX_RANGING_MODE rm = tof.getRangingMode();
  if (rm == SF_VL53L5CX_RANGING_MODE::AUTONOMOUS) cfg.ranging_mode = 1;
  else if (rm == SF_VL53L5CX_RANGING_MODE::CONTINUOUS) cfg.ranging_mode = 0;
  else logf("cfg: getRangingMode read-back ERROR — keeping %u", cfg.ranging_mode);

  uint32_t integ = tof.getIntegrationTime();
  if (integ >= 2 && integ <= 1000) cfg.integration_ms = (integ > 255) ? 255 : (uint8_t)integ;
  else logf("cfg: getIntegrationTime read-back invalid (%lu) — keeping %u",
            (unsigned long)integ, cfg.integration_ms);
}

// -- the config dance ------------------------------------------------------
static bool danceStop() {
  if (!tofOk) { ack("ERR sensor offline"); return false; }
  if (!tof.stopRanging()) {
    logf("cfg: stopRanging FAILED — configuration aborted");
    ack("ERR stopRanging failed; configuration not applied");
    return false;
  }
  return true;
}

// Refresh + restart. Returns false when ranging could not be restarted, in
// which case the sensor is marked offline (visible via BANNER: sensor_online=0)
// — the host is never left silently waiting for frames that won't come.
static bool danceStart() {
  refreshConfigFromSensor();
  if (!tof.startRanging()) {
    tofOk = false;
    logf("cfg: startRanging FAILED after config change — sensor OFFLINE (BANNER shows sensor_online=0)");
    return false;
  }
  return true;
}

// ---------------- banner ----------------
// Replays CACHED values only — never calls sensor getters, so it is safe to
// invoke (via the BANNER command) while ranging.
static void printBanner() {
  logf("MARKER_STUDY_BANNER");
  logf("protocol_version=%d", PROTOCOL_VERSION);
  logf("fw_build=%s %s", __DATE__, __TIME__);
  logf("robot_id=%s", fleetRobotId());
  logf("board=%s tof_count=%d", RRV2_BOARD_NAME, tofm::N);
#if CAMERA_OV
  logf("camera=%s state=%s frames_served=%lu", camera::detected() ? camera::sensorName() : "none", camera::health(), (unsigned long)camera::framesServed());
#endif
  {
    // No battery telemetry pins on this carrier: the reset cause is the only
    // hint. A brown-out reset is what a sagging or drained pack produces.
    esp_reset_reason_t why = esp_reset_reason();
    const char *name = why == ESP_RST_POWERON ? "power-on" : why == ESP_RST_SW ? "software" : why == ESP_RST_PANIC ? "panic"
                     : why == ESP_RST_INT_WDT || why == ESP_RST_TASK_WDT || why == ESP_RST_WDT ? "watchdog"
                     : why == ESP_RST_BROWNOUT ? "BROWN-OUT (check the battery)" : why == ESP_RST_DEEPSLEEP ? "deep-sleep" : "other";
    logf("last_reset=%s", name);
    if (why == ESP_RST_BROWNOUT) logf("WARNING: last reset was a brown-out. Battery sagging or drained; charge or swap it.");
  }
  {
    imu::Stats s = imu::stats();
    logf("imu_online=%d imu_samples=%lu imu_resets=%lu imu_bad_headers=%lu imu_sw=%u.%u", imu::online() ? 1 : 0,
         (unsigned long)imuLast.seq, (unsigned long)s.resets, (unsigned long)s.badHeaders, s.swMajor, s.swMinor);
  }
  logf("fleet_protocol_version=1");
  logf("nb_target_per_zone=%u", (unsigned)VL53L5CX_NB_TARGET_PER_ZONE);
#ifdef VL53L5CX_DISABLE_MOTION_INDICATOR
  logf("motion_indicator=disabled");
#else
  logf("motion_indicator=ENABLED_EDIT_PLATFORM_H");
#endif
  logf("resolution=%u", cfg.resolution);
  logf("ranging_freq_hz=%u", cfg.freq_hz);
  logf("ranging_mode=%s", cfg.ranging_mode ? "autonomous" : "continuous");
  logf("sharpener_pct=%u", cfg.sharpener);
  logf("target_order=%s", cfg.target_order ? "strongest" : "closest");
  logf("integration_ms=%u", cfg.integration_ms);
  logf("led_gpio=%d", LED_GATE_PIN);
  logf("led_state=%d", ledDriveOn ? 1 : 0);
  logf("led_duty=%u", cfg.led_duty_cmd);
  logf("led_blink=%d", cfg.led_blink ? 1 : 0);
  logf("led_pwm_ok=%d", ledPwmOk ? 1 : 0);
  logf("i2c_sda=%d", I2C_SDA_PIN);
  logf("i2c_scl=%d", I2C_SCL_PIN);
  logf("i2c_hz=%lu", (unsigned long)i2cHz);
  logf("wire_max_packet=%d", WIRE_MAX_PACKET);
  logf("serial_short_writes=%lu", (unsigned long)shortWrites);
  logf("silicon_temp=unavailable_sentinel_-128");
  logf("cmd_seq=%lu", (unsigned long)cmdSeq);
  logf("sensor_online=%d", tofOk ? 1 : 0);
  {
    char pos[64]; size_t n = 0;
    for (int i = 0; i < tofm::N && n < sizeof(pos) - 12; ++i)
      n += snprintf(pos + n, sizeof(pos) - n, "%s%c@0x%02X:%d", i ? " " : "", tofm::NAME[i], tofm::ADDR[i], tofFleet.present[i]);
    logf("tof_positions=%s", pos);
  }
  logf("streaming=%d", cfg.streaming ? 1 : 0);
  logf("READY");
}

// ---------------- command handlers ----------------
static void upstr(char *s) {
  for (; *s; s++) *s = toupper((unsigned char)*s);
}

// strict integer parse of the whole token, range-checked
static bool parseLong(const char *s, long lo, long hi, long *out) {
  if (!s || !*s) return false;
  char *end = nullptr;
  long v = strtol(s, &end, 10);
  if (end == s || *end != '\0') return false;
  if (v < lo || v > hi) return false;
  *out = v;
  return true;
}

static void cmdCfg() {
  char msg[224];
  snprintf(msg, sizeof(msg),
           "ACK CFG res=%u freq=%u mode=%s sharp=%u order=%s integ=%u tag=%s "
           "led=%s duty=%u blink=%u stream=%u nbtgt=%u i2c_hz=%lu cmd_seq=%lu",
           cfg.resolution, cfg.freq_hz,
           cfg.ranging_mode ? "auto" : "cont",
           cfg.sharpener,
           cfg.target_order ? "strongest" : "closest",
           cfg.integration_ms,
           cfg.tag_len ? cfg.tag : "(none)",
           ledDriveOn ? "on" : "off",
           cfg.led_duty_cmd, cfg.led_blink ? 1 : 0, cfg.streaming ? 1 : 0,
           (unsigned)VL53L5CX_NB_TARGET_PER_ZONE, (unsigned long)i2cHz,
           (unsigned long)(cmdSeq + 1));  // +1: this CFG is itself an accepted command
  ackOk(msg);
}

static void cmdTag(const char *args) {
  char msg[CMD_LINE_MAX + 16];
  if (!args || !*args) {
    cfg.tag[0] = '\0';
    cfg.tag_len = 0;
    ackOk("ACK TAG (cleared)");
    return;
  }
  size_t l = strlen(args);
  if (l > TAG_MAX) {
    snprintf(msg, sizeof(msg), "ERR TAG max %d bytes, got %u", TAG_MAX, (unsigned)l);
    ack(msg);
    return;
  }
  memcpy(cfg.tag, args, l + 1);  // case preserved — parser never uppercases args
  cfg.tag_len = (uint8_t)l;
  snprintf(msg, sizeof(msg), "ACK TAG %s", cfg.tag);
  ackOk(msg);
}

static void cmdLed(char *args) {
  char msg[64];
  if (!args || !*args) { ack("ERR LED takes ON|OFF|DUTY <0-255>|BLINK <0|1>"); return; }
  // split sub-verb / sub-arg, uppercase the sub-verb
  char *sub = args;
  char *val = strchr(args, ' ');
  if (val) { *val++ = '\0'; while (*val == ' ') val++; }
  upstr(sub);

  if (strcmp(sub, "ON") == 0) {
    if (!ledPwmOk) { ack("ERR LED PWM unavailable (banner led_pwm_ok=0)"); return; }
    cfg.led_on = true;
    if (!cfg.led_blink && !setLedDrive(true)) { ack("ERR LED ON hardware write failed"); return; }
    ackOk("ACK LED ON");
  } else if (strcmp(sub, "OFF") == 0) {
    cfg.led_on = false;
    if (!cfg.led_blink && !setLedDrive(false)) { ack("ERR LED OFF hardware write failed"); return; }
    ackOk("ACK LED OFF");
  } else if (strcmp(sub, "DUTY") == 0) {
    long v;
    if (!parseLong(val, 0, 255, &v)) { ack("ERR LED DUTY takes 0-255"); return; }
    cfg.led_duty_cmd = (uint8_t)v;
    if (ledDriveOn && !setLedDrive(true)) { ack("ERR LED DUTY hardware write failed"); return; }
    snprintf(msg, sizeof(msg), "ACK LED DUTY %u", cfg.led_duty_cmd);
    ackOk(msg);
  } else if (strcmp(sub, "BLINK") == 0) {
    long v;
    if (!parseLong(val, 0, 1, &v)) { ack("ERR LED BLINK takes 0|1"); return; }
    if (v == 1 && !ledPwmOk) { ack("ERR LED PWM unavailable (banner led_pwm_ok=0)"); return; }
    cfg.led_blink = (v == 1);
    if (!cfg.led_blink && !setLedDrive(cfg.led_on)) { ack("ERR LED BLINK restore failed"); return; }
    snprintf(msg, sizeof(msg), "ACK LED BLINK %ld", v);
    ackOk(msg);
  } else {
    ack("ERR LED takes ON|OFF|DUTY <0-255>|BLINK <0|1>");
  }
}

static void cmdSharp(const char *args) {
  long v;
  if (!parseLong(args, 0, 99, &v)) { ack("ERR SHARP takes 0-99"); return; }
  if (!danceStop()) return;
  bool okSet = tof.setSharpenerPercent((uint8_t)v);
  bool okStart = danceStart();
  char msg[80];
  if (okSet && okStart) {
    snprintf(msg, sizeof(msg), "ACK SHARP %u", cfg.sharpener);  // read-back, not request
    ackOk(msg);
  } else {
    snprintf(msg, sizeof(msg), "ERR SHARP apply=%d restart=%d readback=%u", okSet, okStart, cfg.sharpener);
    ack(msg);
  }
}

static void cmdOrder(char *args) {
  if (args) upstr(args);
  uint8_t want;
  if (args && strcmp(args, "CLOSEST") == 0) want = 0;
  else if (args && strcmp(args, "STRONGEST") == 0) want = 1;
  else { ack("ERR ORDER takes CLOSEST|STRONGEST"); return; }
  if (!danceStop()) return;
  bool okSet = tof.setTargetOrder(want ? SF_VL53L5CX_TARGET_ORDER::STRONGEST
                                       : SF_VL53L5CX_TARGET_ORDER::CLOSEST);
  bool okStart = danceStart();
  char msg[64];
  if (okSet && okStart) {
    snprintf(msg, sizeof(msg), "ACK ORDER %s", cfg.target_order ? "STRONGEST" : "CLOSEST");
    ackOk(msg);
  } else {
    snprintf(msg, sizeof(msg), "ERR ORDER apply=%d restart=%d", okSet, okStart);
    ack(msg);
  }
}

static long reclampIntegration(uint8_t newRes, uint8_t newFreq,
                               bool autoMode, bool *okSet);

static void cmdMode(char *args) {
  if (args) upstr(args);
  uint8_t want;
  if (args && strcmp(args, "CONT") == 0) want = 0;
  else if (args && strcmp(args, "AUTO") == 0) want = 1;
  else { ack("ERR MODE takes CONT|AUTO"); return; }
  if (!danceStop()) return;
  bool okSet = tof.setRangingMode(want ? SF_VL53L5CX_RANGING_MODE::AUTONOMOUS
                                       : SF_VL53L5CX_RANGING_MODE::CONTINUOUS);
  // entering AUTO re-exposes whatever integration time is programmed — it may
  // be stale from an earlier AUTO stint at a lower frequency; re-clamp now
  long ic = reclampIntegration(cfg.resolution, cfg.freq_hz, want == 1, &okSet);
  bool okStart = danceStart();
  char msg[80];
  if (okSet && okStart) {
    if (ic >= 0) snprintf(msg, sizeof(msg), "ACK MODE %s integ=%u (clamped)",
                          cfg.ranging_mode ? "AUTO" : "CONT", cfg.integration_ms);
    else         snprintf(msg, sizeof(msg), "ACK MODE %s", cfg.ranging_mode ? "AUTO" : "CONT");
    ackOk(msg);
  } else {
    snprintf(msg, sizeof(msg), "ERR MODE apply=%d restart=%d", okSet, okStart);
    ack(msg);
  }
}

// At 8x8 a frame is composed of FOUR integration periods (one per firing
// sequence); at 4x4 it is one. Their sum + ~1 ms must fit the measurement
// period or the sensor silently slows the frame rate (PROTOCOL.md §4.3).
// Parameterised so FREQ/RES can compute against their TARGET values.
static long integCeilingFor(uint8_t res, uint8_t freq) {
  if (freq < 1) freq = 1;  // defense in depth: read-backs are validated, but never divide by zero
  long periods = (res == VL53L5CX_RESOLUTION_8X8) ? 4 : 1;
  long ceil_ms = ((1000L / freq) - 1) / periods;
  if (ceil_ms > 255) ceil_ms = 255;  // header integration_ms is uint8 (wire v1)
  if (ceil_ms < 2) ceil_ms = 2;      // library minimum
  return ceil_ms;
}

// PROTOCOL.md §4.3 must hold across FREQ/RES/MODE changes too, not only at
// INTEG time — otherwise individually-valid commands can leave a stale large
// integration time that silently drops the real frame rate while headers
// still claim the commanded frequency. Applies inside the dance (ranging
// stopped). Returns the clamped value, or -1 if no clamp was needed.
static long reclampIntegration(uint8_t newRes, uint8_t newFreq, bool autoMode, bool *okSet) {
  if (!autoMode) return -1;
  long ceil_ms = integCeilingFor(newRes, newFreq);
  if ((long)cfg.integration_ms <= ceil_ms) return -1;
  *okSet &= tof.setIntegrationTime((uint32_t)ceil_ms);
  return ceil_ms;
}

static void cmdInteg(const char *args) {
  char msg[112];
  if (cfg.ranging_mode == 0) { ack("ERR INTEG requires MODE AUTO (continuous mode ignores integration time)"); return; }
  long ceil_ms = integCeilingFor(cfg.resolution, cfg.freq_hz);
  long periods = (cfg.resolution == VL53L5CX_RESOLUTION_8X8) ? 4 : 1;
  long v;
  if (!parseLong(args, 2, ceil_ms, &v)) {
    snprintf(msg, sizeof(msg), "ERR INTEG takes 2-%ld ms at %u Hz / res %u (%ld period%s + 1 ms must fit the frame period)",
             ceil_ms, cfg.freq_hz, cfg.resolution, periods, periods == 1 ? "" : "s");
    ack(msg);
    return;
  }
  if (!danceStop()) return;
  bool okSet = tof.setIntegrationTime((uint32_t)v);
  bool okStart = danceStart();
  if (okSet && okStart) {
    snprintf(msg, sizeof(msg), "ACK INTEG %u", cfg.integration_ms);
    ackOk(msg);
  } else {
    snprintf(msg, sizeof(msg), "ERR INTEG apply=%d restart=%d readback=%u", okSet, okStart, cfg.integration_ms);
    ack(msg);
  }
}

static void cmdFreq(const char *args) {
  char msg[96];
  long fceil = (cfg.resolution == VL53L5CX_RESOLUTION_8X8) ? 15 : 60;
  long v;
  if (!parseLong(args, 1, fceil, &v)) {
    snprintf(msg, sizeof(msg), "ERR FREQ takes 1-%ld Hz at res %u", fceil, cfg.resolution);
    ack(msg);
    return;
  }
  if (!danceStop()) return;
  bool okSet = tof.setRangingFrequency((uint8_t)v);
  long ic = reclampIntegration(cfg.resolution, (uint8_t)v, cfg.ranging_mode == 1, &okSet);
  bool okStart = danceStart();
  if (okSet && okStart) {
    if (ic >= 0) snprintf(msg, sizeof(msg), "ACK FREQ %u integ=%u (clamped)", cfg.freq_hz, cfg.integration_ms);
    else         snprintf(msg, sizeof(msg), "ACK FREQ %u", cfg.freq_hz);
    ackOk(msg);
  } else {
    snprintf(msg, sizeof(msg), "ERR FREQ apply=%d restart=%d readback=%u", okSet, okStart, cfg.freq_hz);
    ack(msg);
  }
}

static void cmdRes(const char *args) {
  char msg[96];
  long v;
  if (!parseLong(args, 16, 64, &v) || (v != 16 && v != 64)) { ack("ERR RES takes 16|64"); return; }
  long fceil = (v == 64) ? 15 : 60;
  uint8_t targetFreq = (cfg.freq_hz > fceil) ? (uint8_t)fceil : cfg.freq_hz;
  bool clamped = (targetFreq != cfg.freq_hz);
  uint8_t oldFreq = cfg.freq_hz;
  if (!danceStop()) return;
  // resolution first, then re-apply the dependent settings deterministically —
  // a resolution change can reset them inside the ULD
  bool okSet = tof.setResolution((uint8_t)v);
  okSet &= tof.setRangingFrequency(targetFreq);
  okSet &= tof.setSharpenerPercent(cfg.sharpener);
  okSet &= tof.setTargetOrder(cfg.target_order ? SF_VL53L5CX_TARGET_ORDER::STRONGEST
                                               : SF_VL53L5CX_TARGET_ORDER::CLOSEST);
  okSet &= tof.setRangingMode(cfg.ranging_mode ? SF_VL53L5CX_RANGING_MODE::AUTONOMOUS
                                               : SF_VL53L5CX_RANGING_MODE::CONTINUOUS);
  long ic = reclampIntegration((uint8_t)v, targetFreq, cfg.ranging_mode == 1, &okSet);
  bool okStart = danceStart();
  if (okSet && okStart) {
    char extra[32] = "";
    if (ic >= 0) snprintf(extra, sizeof(extra), " integ=%u (clamped)", cfg.integration_ms);
    if (clamped) {
      snprintf(msg, sizeof(msg), "ACK RES %u freq=%u (clamped from %u)%s", cfg.resolution, cfg.freq_hz, oldFreq, extra);
    } else {
      snprintf(msg, sizeof(msg), "ACK RES %u freq=%u%s", cfg.resolution, cfg.freq_hz, extra);
    }
    ackOk(msg);
  } else {
    snprintf(msg, sizeof(msg), "ERR RES apply=%d restart=%d readback=%u", okSet, okStart, cfg.resolution);
    ack(msg);
  }
}

// Timed-run watchdog: MOT commands arm a deadline; expiry coasts the motor.
// Runs every loop() pass regardless of sensor state.
static void motorService() {
  // Independent 10 ms esp_timer task also calls this: a stalled main loop,
  // serial reader, or sensor transaction cannot keep extending a motor lease.
  xSemaphoreTake(motorMutex, portMAX_DELAY);
  uint32_t now = millis();
  for (int i = 0; i < 2; i++) {
    if (motStopAt[i] && (int32_t)(now - motStopAt[i]) >= 0) {
      motStopAt[i] = 0;
      speedMode[i] = false; targetCps[i] = 0;
      setMotor(i == 1, 0);
    }
  }
  xSemaphoreGive(motorMutex);
}

static void cmdMot(char *args) {
  char msg[96];
  if (!args || !*args) { ack("ERR MOT takes L|R <pct -100..100> <ms 50-10000> | STOP"); return; }
  char *sub = args;
  char *rest = strchr(args, ' ');
  if (rest) { *rest++ = '\0'; while (*rest == ' ') rest++; }
  upstr(sub);

  if (strcmp(sub, "STOP") == 0) {
    stopAllMotors();
    fleetStopSession();  // Cancel host ownership too; an old waypoint cannot re-drive.
    ackOk("ACK MOT STOP");
    return;
  }
  if (!RRV2_HAS_MOTORS || fleetOwnsMotors() || fleetUpdating()) {
    ack("ERR motors unavailable or owned by WiFi fleet controller"); return;
  }
  // tokenize up to 3 numeric args after the sub-verb
  char *tok[3] = {nullptr, nullptr, nullptr};
  int ntok = 0;
  for (char *t = rest; t && *t && ntok < 3; ) {
    tok[ntok++] = t;
    t = strchr(t, ' ');
    if (t) { *t++ = '\0'; while (*t == ' ') t++; }
  }

  if (strcmp(sub, "B") == 0) {
    // MOT B <pctL> <pctR> <ms>  — independent per-side values, same instant
    // MOT B <pct> <ms>          — same value both sides
    long pctL, pctR, ms;
    bool ok3 = ntok == 3 && parseLong(tok[0], -100, 100, &pctL) &&
               parseLong(tok[1], -100, 100, &pctR) &&
               parseLong(tok[2], 50, MOT_MAX_MS, &ms);
    bool ok2 = ntok == 2 && parseLong(tok[0], -100, 100, &pctL) &&
               parseLong(tok[1], 50, MOT_MAX_MS, &ms);
    if (ok2) pctR = pctL;
    if (!ok3 && !ok2) {
      ack("ERR MOT B takes <pctL> <pctR> <ms> or <pct> <ms>");
      return;
    }
    driveBoth((int)pctL, (int)pctR, (uint16_t)ms);
    snprintf(msg, sizeof(msg), "ACK MOT B %ld %ld %ld enc L=%ld R=%ld",
             pctL, pctR, ms, (long)readEnc(encL), (long)readEnc(encR));
    ackOk(msg);
    return;
  }

  bool left;
  if (strcmp(sub, "L") == 0) left = true;
  else if (strcmp(sub, "R") == 0) left = false;
  else { ack("ERR MOT takes L|R|B <pct -100..100> <ms 50-10000> | STOP"); return; }
  long pct, ms;
  if (ntok != 2 || !parseLong(tok[0], -100, 100, &pct) ||
      !parseLong(tok[1], 50, MOT_MAX_MS, &ms)) {
    ack("ERR MOT takes L|R <pct -100..100> <ms 50-10000>");
    return;
  }
  xSemaphoreTake(motorMutex, portMAX_DELAY);
  uint32_t deadline = millis() + (uint32_t)ms;
  motStopAt[left ? 1 : 0] = deadline ? deadline : 1;
  setMotor(left, (int)pct);
  xSemaphoreGive(motorMutex);
  snprintf(msg, sizeof(msg), "ACK MOT %s %ld %ld enc L=%ld R=%ld",
           left ? "L" : "R", pct, ms, (long)readEnc(encL), (long)readEnc(encR));
  ackOk(msg);
}

static void cmdEnc() {
  char msg[64];
  snprintf(msg, sizeof(msg), "ACK ENC L=%ld R=%ld",
           (long)readEnc(encL), (long)readEnc(encR));
  ackOk(msg);
}

static void handleCommand(char *line) {
  // trim trailing spaces
  size_t len = strlen(line);
  while (len > 0 && line[len - 1] == ' ') line[--len] = '\0';
  if (len == 0) return;

  // split verb / args; uppercase ONLY the verb (TAG must preserve case)
  char *args = strchr(line, ' ');
  if (args) {
    *args++ = '\0';
    while (*args == ' ') args++;
    if (!*args) args = nullptr;
  }
  upstr(line);

  if (strcmp(line, "PING") == 0)        { ackOk("ACK PONG"); }
  else if (strcmp(line, "BANNER") == 0) { printBanner(); ackOk("ACK BANNER"); }
  else if (strcmp(line, "SPD") == 0) {                 // SPD <leftCps> <rightCps> <ms>: wheel-speed drive with the current signs/gains
    long l = 0, r = 0, ms = 0; char *a1 = args, *a2 = a1 ? strchr(a1, ' ') : nullptr, *a3 = nullptr;
    if (a2) { *a2++ = 0; a3 = strchr(a2, ' '); if (a3) *a3++ = 0; }
    if (!RRV2_HAS_MOTORS || fleetOwnsMotors() || fleetUpdating()) { ack("ERR motors unavailable or owned by WiFi fleet controller"); return; }
    if (!a1 || !a2 || !a3 || !parseLong(a1, -20000, 20000, &l) || !parseLong(a2, -20000, 20000, &r) || !parseLong(a3, 50, MOT_MAX_MS, &ms)) { ack("ERR SPD takes <leftCps> <rightCps> <ms>"); return; }
    driveSpeed((int16_t)l, (int16_t)r, (uint16_t)ms);
    char b[96]; snprintf(b, sizeof(b), "ACK SPD %ld %ld %ld signs m=%d,%d e=%d,%d", l, r, ms, spdCfg.motorSign[0], spdCfg.motorSign[1], spdCfg.encSign[0], spdCfg.encSign[1]); ackOk(b);
  }
  else if (strcmp(line, "IMURST") == 0) {           // IMURST LOW|HIGH|RUN: park the reset line for a meter, or resume
    const char *a = args ? args : "";
    if (!strcasecmp(a, "LOW")) imu::hold(0); else if (!strcasecmp(a, "HIGH")) imu::hold(1); else if (!strcasecmp(a, "RUN")) imu::hold(-1);
    else { ack("ERR usage: IMURST LOW|HIGH|RUN"); return; }
    char b[80]; snprintf(b, sizeof(b), "ACK IMURST %s int=%d", a, imu::intLevel()); ackOk(b);
  }
  else if (strcmp(line, "IMU") == 0) {
    if (!imu::online()) { ack("ERR imu offline"); return; }
    imu::Sample s; imu::latest(s); imu::Stats k = imu::stats();
    char b[220];
    snprintf(b, sizeof(b), "ACK IMU seq=%lu age_ms=%lu q=%.4f,%.4f,%.4f,%.4f gyro=%.3f,%.3f,%.3f accel=%.2f,%.2f,%.2f acc=%u reports=%lu bad=%lu",
             (unsigned long)s.seq, (unsigned long)(millis() - s.ms), s.q[0], s.q[1], s.q[2], s.q[3],
             s.gyro[0], s.gyro[1], s.gyro[2], s.accel[0], s.accel[1], s.accel[2], s.accuracy,
             (unsigned long)k.reports, (unsigned long)k.badHeaders);
    ackOk(b);
  }
  else if (strcmp(line, "CFG") == 0)    { cmdCfg(); }
  else if (strcmp(line, "TAG") == 0)    { cmdTag(args); }
  else if (strcmp(line, "LED") == 0)    { cmdLed(args); }
  else if (strcmp(line, "SHARP") == 0)  { cmdSharp(args); }
  else if (strcmp(line, "ORDER") == 0)  { cmdOrder(args); }
  else if (strcmp(line, "MODE") == 0)   { cmdMode(args); }
  else if (strcmp(line, "INTEG") == 0)  { cmdInteg(args); }
  else if (strcmp(line, "FREQ") == 0)   { cmdFreq(args); }
  else if (strcmp(line, "RES") == 0)    { cmdRes(args); }
  else if (strcmp(line, "START") == 0)  { cfg.streaming = true;  ackOk("ACK START"); }
  else if (strcmp(line, "STOP") == 0)   { cfg.streaming = false; ackOk("ACK STOP"); }
  else if (strcmp(line, "MOT") == 0)    { cmdMot(args); }
  else if (strcmp(line, "ENC") == 0)    { cmdEnc(); }
  else {
    char msg[CMD_LINE_MAX + 32];
    snprintf(msg, sizeof(msg), "ERR unknown command: %s", line);
    ack(msg);
  }
}

static void pollCommands() {
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\n' || c == '\r') {
      if (cmdOverflow) {
        cmdOverflow = false;  // overlong line fully swallowed; its single ERR ACK already went out
        cmdLen = 0;
      } else if (cmdLen > 0) {
        cmdLine[cmdLen] = '\0';
        handleCommand(cmdLine);
        cmdLen = 0;
      }
    } else if (cmdOverflow) {
      // discard until newline — the tail of an overlong line must never be
      // parsed as a fresh command (one line, exactly one ACK; PROTOCOL.md §4)
    } else if (cmdLen < CMD_LINE_MAX) {
      cmdLine[cmdLen++] = c;
    } else {
      cmdOverflow = true;
      cmdLen = 0;
      ack("ERR command line too long");
    }
  }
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

static bool hostCollecting() { return fleetSensorsWanted() || ((bool)Serial && cfg.streaming); }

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
    if (!ok) logf("tof: sensor %c %s FAILED", tofm::NAME[i], on ? "wake/start" : "stop/sleep");
  }
  if (on && present && !ranging) {
    tofOk = false;   // nothing resumed: let the bring-up retry path rebuild the bus
    logf("tof: no sensor resumed ranging; bring-up will retry");
  }
}

static void serviceSensorPower() {
  if (tofBusy || fleetUpdating()) return;
  bool want = hostCollecting();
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
  if (want) logf("sensors: active — ToF ranging, IMU every %d ms (host collecting)", IMU_REPORT_MS);
  else logf("sensors: idle — ToF stopped and asleep, IMU every %d ms (no host collecting)", IMU_IDLE_REPORT_MS);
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
  logf("tof: bring-up abandoned after %lu s (a sensor stalled its firmware upload); I2C driver rebuilt; ToF offline (%d/%d attempts)",
       (unsigned long)((millis() - tofTaskStartedMs) / 1000), tofKills, TOF_MAX_KILLS);
  tofm::uploadStartedMs = 0;
  if (tofKills >= TOF_MAX_KILLS) logf("tof: giving up on the sensors until the next reboot");
  printBanner();
}

// Called from loop(): drains the task's log lines and finishes the bring-up.
static void serviceTofBringUp() {
  static char line[120];
  // Hold the sequence's log lines until the fleet link is welcomed (or 20 s),
  // so a boot watched from the fleet server still shows the whole sequence.
  if (tofLog.q && !fleetOwnsMotors() && millis() < 20000 && !Serial) return;
  while (tofLog.q && xQueueReceive(tofLog.q, line, 0) == pdTRUE) logf("%s", line);
  if (!tofBusy) return;
  if (!tofDone) {
    uint32_t up = tofm::uploadStartedMs;
    if ((up && millis() - up > TOF_UPLOAD_TIMEOUT_MS) || millis() - tofTaskStartedMs > TOF_BRINGUP_TIMEOUT_MS) abandonTofBringUp();
    return;
  }
  tofBusy = false;
  int present = 0;
  for (int i = 0; i < tofm::N; ++i) present += tofFleet.present[i] ? 1 : 0;
  logf("init: tof sequence %s, present=%d/%d", tofm::resultName(tofResult), present, tofm::N);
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
        logf("init: sensor A at 0x%02X %s (I2C %lu Hz)", tofm::ADDR[0], ok ? "ranging (USB + fleet)" : "config/start FAILED", (unsigned long)i2cHz);
      } else {
        logf("init: sensor A absent; USB ranging stream idle, other positions stream over the fleet link");
      }
      for (int i = 1; i < tofm::N; ++i) {
        auxReady[i] = auxRanging[i] = false;
        if (!tofFleet.present[i]) continue;
        bool ok = applySensorConfigTo(tofFleet.sensor[i]) && tofFleet.sensor[i].startRanging();
        auxReady[i] = auxRanging[i] = ok;
        if (!ok) allOk = false;
        logf("init: sensor %c at 0x%02X %s", tofm::NAME[i], tofm::ADDR[i], ok ? "ranging (fleet only)" : "config/start FAILED");
      }
      if (allOk || i2cHz == I2C_HZ_FALLBACK) break;
      i2cHz = I2C_HZ_FALLBACK;
      tofFleet.bus[0]->setClock(i2cHz);
      logf("init: retrying sensor config at %lu Hz", (unsigned long)i2cHz);
    }
    printBanner();
    if (!sensorsActive) { setTofRanging(false); logf("init: no host collecting; ToF sensors stopped and asleep"); }
  } else {
    logf("init: VL53L5CX A NOT READY (SDA=%d SCL=%d) — ENABLE switch, wiring or power. Still answering commands.", I2C_SDA_PIN, I2C_SCL_PIN);
    printBanner();
  }
}

static void bringUpImu() {
  imuOk = imu::begin(IMU_REPORT_MS);
#ifdef RRV2_IMU_WT901
  pinMode(I2C2_SDA_PIN, INPUT_PULLUP); pinMode(I2C2_SCL_PIN, INPUT_PULLUP);
  Wire1.begin(I2C2_SDA_PIN, I2C2_SCL_PIN, WT901_I2C_HZ);   // the driver keeps the internal pull-ups on
  Wire1.setTimeOut(20);
  if (imuOk) logf("init: WT901 on I2C line 2 (SDA=%d SCL=%d, %lu Hz, internal pull-ups), polled every %d ms; status lines follow as imu:",
                  I2C2_SDA_PIN, I2C2_SCL_PIN, (unsigned long)WT901_I2C_HZ, IMU_REPORT_MS);
#else
  if (imuOk) logf("init: BNO085 task started (SPI, reports every %d ms); status lines follow as imu:", IMU_REPORT_MS);
#endif
}

static void pollImu() {
#ifdef RRV2_IMU_WT901
  if (imuOk && !fleetUpdating()) imu::poll(Wire1, WT901_I2C_HZ);   // own bus (I2C line 2), nothing to share with the ToF
#endif
  while (const char *m = imu::takeLog()) logf("imu: %s", m);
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

void setup() {
  motorMutex = xSemaphoreCreateMutex();
  configASSERT(motorMutex);
  ledPwmOk = ledInitHw();  // RRV2: always false (no LED hardware)

  // Motors first: DRV8410 inputs low (coast) before anything else can glitch them.
#if RRV2_HAS_MOTORS
  pinMode(PIN_R_DIR, OUTPUT);
  digitalWrite(PIN_R_DIR, LOW);
  pinMode(PIN_L_DIR, OUTPUT);
  digitalWrite(PIN_L_DIR, LOW);
  const int motPins[4] = {PIN_R_PWM, PIN_R_DIR, PIN_L_PWM, PIN_L_DIR};
  for (int ch = 0; ch < 4; ++ch) {
    ledcSetup(ch, MOT_PWM_HZ, MOT_PWM_BITS);
    ledcAttachPin(motPins[ch], ch);
    ledcWrite(ch, 0);   // both pins low = coast
  }
#endif
  esp_timer_create_args_t timerArgs = {};
  timerArgs.callback = [](void *) { motorService(); speedStep(); };
  timerArgs.name = "motor_lease";
  ESP_ERROR_CHECK(esp_timer_create(&timerArgs, &motorTimer));
  ESP_ERROR_CHECK(esp_timer_start_periodic(motorTimer, 10000));
  // Encoder lines pass 50k/100k dividers on the carrier: read with NO
  // internal pulls — a pull-up shifts the divider's low level above threshold.
#if RRV2_HAS_ENCODERS
  pinMode(PIN_R_ENC_A, INPUT);
  pinMode(PIN_R_ENC_B, INPUT);
  pinMode(PIN_L_ENC_A, INPUT);
  pinMode(PIN_L_ENC_B, INPUT);
  encR.prev = (digitalRead(PIN_R_ENC_A) << 1) | digitalRead(PIN_R_ENC_B);
  encL.prev = (digitalRead(PIN_L_ENC_A) << 1) | digitalRead(PIN_L_ENC_B);
  attachInterrupt(digitalPinToInterrupt(PIN_R_ENC_A), isrEncR, CHANGE);
  attachInterrupt(digitalPinToInterrupt(PIN_R_ENC_B), isrEncR, CHANGE);
  attachInterrupt(digitalPinToInterrupt(PIN_L_ENC_A), isrEncL, CHANGE);
  attachInterrupt(digitalPinToInterrupt(PIN_L_ENC_B), isrEncL, CHANGE);
#endif

  Serial.begin(SERIAL_BAUD);
  Serial.setTxTimeoutMs(10);
  fleetBegin(driveBoth, stopAllMotors, driveSpeed, configureSpeed);
  uint32_t t0 = millis();
  while (!Serial && millis() - t0 < 3000) delay(10);  // native CDC: wait briefly for the host, never forever

  logf("boot: RRV2 fw (VL53L5CX + interface), protocol v%d", PROTOCOL_VERSION);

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
  logf("init: VL53L5CX begin() (I2C %lu Hz) — uploads ~84 kB over I2C, takes a few seconds...",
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
      logf("pattern%d: GPIO%d=%d", (int)RRV2_PIN_PATTERN, pins[i], lv);
    }
  }
#else
  bringUpTof(TOF_SWITCH_TIMEOUT_MS);
  bringUpImu();
#endif
#if CAMERA_OV
  if (camera::begin()) { camera::startServer(); logf("init: camera %s detected; viewer http://<robot>/ , stream :81/stream (10 fps cap, sensor off when idle)", camera::sensorName()); }
  else logf("init: camera NOT found (expansion board seated? ribbon?)");
#endif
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
  if (s == WL_CONNECTED) logf("wifi: connected ssid=%s ip=%s rssi=%d host=rrv2-%s ota=%s modem_sleep=%d tx=%.1fdBm flush=%dms",
                              WiFi.SSID().c_str(), WiFi.localIP().toString().c_str(), WiFi.RSSI(),
                              fleetRobotId(), strlen(RRV2_OTA_PASSWORD) >= 12 ? "on" : "off",
                              RRV2_WIFI_MODEM_SLEEP, WiFi.getTxPower() / 4.0, RRV2_FLEET_FLUSH_MS);
  else logf("wifi: not connected (status %d)", s);
}

// Sensors that were off at boot (ENABLE switch, power) are brought up as soon
// as they appear. The sequence blocks for ~8 s, so the fleet session is closed
// first: motors coast, the host sees a clean disconnect, and the robot
// reconnects with a new session afterwards.
static void retryTofIfAbsent() {
#ifdef RRV2_PIN_PATTERN
  return;   // diagnostic build: the select lines are parked for a meter
#endif
  static uint32_t last = 0;
  if (!RRV2_HAS_TOF || tofOk || tofBusy || fleetUpdating() || tofKills >= TOF_MAX_KILLS) return;
  uint32_t now = millis();
  if (now - last < (tofKills >= 2 ? 60000u : (uint32_t)TOF_RETRY_MS)) return;   // one quick retry after the first rebuild, then back off
  last = now;
  if (!tofm::anySensor(tofFleet)) return;
  logf("tof: sensors detected after boot, running bring-up (fleet session closed meanwhile)");
  fleetStopSession();
  bringUpTof(500);
}

// Loop profiler: passes per second and the worst pass, reported every 10 s.
static uint32_t profPasses = 0, profWorstUs = 0, profAt = 0, profTofUs = 0, profNetUs = 0;
static void profReport() {
  uint32_t now = millis();
  if (now - profAt < 10000) return;
  float s = (now - profAt) / 1000.0f;
  logf("loop: %.1f passes/s, worst %lu ms, tof reads %lu ms/s, net %lu ms/s, heap %lu, dropped frames %lu", profPasses / s, (unsigned long)(profWorstUs / 1000),
       (unsigned long)(profTofUs / 1000 / s), (unsigned long)(profNetUs / 1000 / s), (unsigned long)ESP.getFreeHeap(), (unsigned long)fleetDroppedFrames());
  profPasses = 0; profWorstUs = 0; profTofUs = 0; profNetUs = 0; profAt = now;
}

void loop() {
  uint32_t passStart = micros();
  ++profPasses;
  pollCommands();
  motorService();  // must run even when the sensor is offline or paused
  logWifiChanges();
  for (int i = 0; i < 2; ++i) if (speedFault[i] && !speedFaultLogged[i]) {
    speedFaultLogged[i] = true;
    logf("motor: %s wheel moved AGAINST its speed command for 300 ms; stopped. Motor or encoder sign in the profile is wrong.", i == 1 ? "left" : "right");
  }
#if CAMERA_OV
  camera::service();
#endif
  serviceTofBringUp();
  retryTofIfAbsent();
  serviceSensorPower();
  pollImu();
  profReport();
  {
    uint32_t t0 = micros();
    fleetPoll(readEnc(encL), readEnc(encR), motorPct[1], motorPct[0],
              tofOk, cfg.streaming, seqNum);
    profNetUs += micros() - t0;
  }
  struct PassEnd { uint32_t start; ~PassEnd() { uint32_t d = micros() - start; if (d > profWorstUs) profWorstUs = d; } } passEnd{passStart};

  if (!tofOk || !cfg.streaming || !sensorsActive) return;

  // Throttle only the I2C *polling*; emission is gated purely on data-ready,
  // so exactly one telemetry frame goes out per new sensor frame.
  uint32_t now = millis();
  if (now - lastPollMs < POLL_INTERVAL_MS) return;
  lastPollMs = now;

  uint32_t tofStart = micros();
  struct TofEnd { uint32_t start; ~TofEnd() { profTofUs += micros() - start; } } tofEnd{tofStart};
  // B and C first: their frames go to the fleet link only.
  for (int i = 1; i < tofm::N; ++i) {
    if (!auxRanging[i] || !tofFleet.sensor[i].isDataReady()) continue;
    if (tofFleet.sensor[i].getRangingData(&results)) emitAuxRangingFrame(i, results);
  }

  if (!tofRangingA || !tof.isDataReady()) return;

  if (tof.getRangingData(&results)) {
    // Capture the LED state this frame was (predominantly) integrated under
    // BEFORE the blink toggle below, which belongs to the NEXT frame.
    uint8_t frameLedState = ledDriveOn ? 1 : 0;
    uint8_t frameTransition = ledTransitionPending ? 1 : 0;
    ledTransitionPending = false;
    if (cfg.led_blink && !setLedDrive(!ledDriveOn)) {
      cfg.led_blink = false;
      cfg.led_on = false;
      logf("led: blink stopped after LEDC write failure");
    }
    emitRangingFrame(results, frameLedState, frameTransition);
  } else {
    logf("err: getRangingData failed (seq=%lu)", (unsigned long)seqNum);
  }
}
