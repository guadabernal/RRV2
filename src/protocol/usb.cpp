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
#include "fleet_config.h"
#include "board_config.h"   // per-robot pin map (include/boards/*.h)
#include "fleet_network.h"
#include "control/motors.h"
#include "sensors/service.h"
#include "imu_bno085.h"
#include "camera_stream.h"
#include <esp_system.h>

#if VL53L5CX_NB_TARGET_PER_ZONE < 1 || VL53L5CX_NB_TARGET_PER_ZONE > 2
#error "This rig supports VL53L5CX_NB_TARGET_PER_ZONE = 1 or 2."
#endif
#ifndef VL53L5CX_DISABLE_MOTION_INDICATOR
#warning "Motion indicator is compiled IN — expected -DVL53L5CX_DISABLE_MOTION_INDICATOR in platformio.ini build_flags."
#endif

#include "protocol/usb.h"

namespace usb {

// ---------------- build-time config ----------------
#define PROTOCOL_VERSION 1

#define I2C_SDA_PIN   I2C1_SDA_PIN
#define I2C_SCL_PIN   I2C1_SCL_PIN
#define WIRE_MAX_PACKET 128
#define LED_PWM_HZ    20000
#define LED_PWM_BITS  8
#define LED_PWM_CHANNEL 4         // core 2.x LEDC API only; 0-3 are the four motor pins

#define FRAME_RANGING 0x01
#define FRAME_LOG     0x02
#define FRAME_ACK     0x03

#define TAG_MAX       32
#define CMD_LINE_MAX  96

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
static sensors::Config &cfg = sensors::configuration();
static uint32_t shortWrites = 0;   // Serial.write() calls that accepted fewer bytes than asked
static uint32_t cmdSeq = 0;        // count of successfully ACKed commands since boot
static char     cmdLine[CMD_LINE_MAX + 1];
static size_t   cmdLen = 0;
static bool     cmdOverflow = false;   // discarding the rest of an overlong line

static protocol::Result (*localStart)() = nullptr;
static bool localBound=false, localFault=false, localCallback=false, localPolled=false;
protocol::Result bindLocalControl(protocol::Result (*start)()) {
  if(localBound || localPolled){localFault=true;return {protocol::Code::conflict};}
  localBound=true;
  if(!start){localFault=true;return {protocol::Code::invalid};}
  localStart=start;return {protocol::Code::ok};
}

// LED drive state (what the pin is doing right now, vs cfg = what was commanded)
static bool     ledDriveOn = false;
static uint8_t  ledAppliedDuty = 0;
static bool     ledTransitionPending = false;
static bool     ledPwmOk = false;      // always false on RRV2 (no LED hardware)

// Binding and correlation are loop-owned; only ledCache crosses tasks.
static SensorCommandAdapter sensorCommands = {};
static bool commandsBound = false, commandsFault = false, commandCallback = false, ordinalsExhausted = false;
static uint64_t nextOrdinal = 1, pendingOrdinals[4] = {};
static uint8_t pendingHead = 0, pendingCount = 0;
static portMUX_TYPE ledMux = portMUX_INITIALIZER_UNLOCKED;
struct LedCache { bool drive=false, transition=false, blink=false, requested=false; uint8_t duty=0, commandedDuty=255; };
static LedCache ledCache;
static void publishLed() {
  portENTER_CRITICAL(&ledMux);
  ledCache.transition |= ledCache.drive != ledDriveOn || ledCache.duty != ledAppliedDuty;
  ledCache.drive = ledDriveOn; ledCache.duty = ledAppliedDuty; ledCache.blink = cfg.led_blink;
  ledCache.commandedDuty = cfg.led_duty_cmd;
  if (!ledCache.blink) ledCache.requested = false;
  portEXIT_CRITICAL(&ledMux);
}
struct PublishLed { ~PublishLed() { publishLed(); } };
protocol::Result bindSensorCommands(const SensorCommandAdapter &adapter) {
  if (commandsBound) return {protocol::Code::conflict};
  commandsBound = true;
  if (!adapter.submit || !adapter.takeReply) {
    commandsFault = true; return {protocol::Code::invalid};
  }
  sensorCommands = adapter; publishLed();
  return {protocol::Code::ok};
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

void sendFrame(const uint8_t *payload, size_t len) {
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

void logf(const char *fmt, ...) {
  char tmp[224];
  va_list args;
  va_start(args, fmt);
  vsnprintf(tmp, sizeof(tmp), fmt, args);
  va_end(args);
  sendText(FRAME_LOG, tmp);
  fleetSendLog(tmp);
}

void ack(const char *s) { sendText(FRAME_ACK, s); }

static void ackOk(const char *s) { cmdSeq++; sendText(FRAME_ACK, s); }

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
  PublishLed publish;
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

// ---------------- banner ----------------
// Replays CACHED values only — never calls sensor getters, so it is safe to
// invoke (via the BANNER command) while ranging.
void printBanner() {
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
         (unsigned long)sensors::lastImu().seq, (unsigned long)s.resets, (unsigned long)s.badHeaders, s.swMajor, s.swMinor);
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
  logf("i2c_hz=%lu", (unsigned long)sensors::busHz());
  logf("wire_max_packet=%d", WIRE_MAX_PACKET);
  logf("serial_short_writes=%lu", (unsigned long)shortWrites);
  logf("silicon_temp=unavailable_sentinel_-128");
  logf("cmd_seq=%lu", (unsigned long)cmdSeq);
  logf("sensor_online=%d", sensors::online() ? 1 : 0);
  {
    char pos[64]; size_t n = 0;
    for (int i = 0; i < tofm::N && n < sizeof(pos) - 12; ++i)
      n += snprintf(pos + n, sizeof(pos) - n, "%s%c@0x%02X:%d", i ? " " : "", tofm::NAME[i], tofm::ADDR[i], sensors::present(i));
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
           (unsigned)VL53L5CX_NB_TARGET_PER_ZONE, (unsigned long)sensors::busHz(),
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
  PublishLed publish;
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
  if (!sensors::danceStop()) return;
  bool okSet = sensors::primary().setSharpenerPercent((uint8_t)v);
  bool okStart = sensors::danceStart();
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
  if (!sensors::danceStop()) return;
  bool okSet = sensors::primary().setTargetOrder(want ? SF_VL53L5CX_TARGET_ORDER::STRONGEST
                                       : SF_VL53L5CX_TARGET_ORDER::CLOSEST);
  bool okStart = sensors::danceStart();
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
  if (!sensors::danceStop()) return;
  bool okSet = sensors::primary().setRangingMode(want ? SF_VL53L5CX_RANGING_MODE::AUTONOMOUS
                                       : SF_VL53L5CX_RANGING_MODE::CONTINUOUS);
  // entering AUTO re-exposes whatever integration time is programmed — it may
  // be stale from an earlier AUTO stint at a lower frequency; re-clamp now
  long ic = reclampIntegration(cfg.resolution, cfg.freq_hz, want == 1, &okSet);
  bool okStart = sensors::danceStart();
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
  *okSet &= sensors::primary().setIntegrationTime((uint32_t)ceil_ms);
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
  if (!sensors::danceStop()) return;
  bool okSet = sensors::primary().setIntegrationTime((uint32_t)v);
  bool okStart = sensors::danceStart();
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
  if (!sensors::danceStop()) return;
  bool okSet = sensors::primary().setRangingFrequency((uint8_t)v);
  long ic = reclampIntegration(cfg.resolution, (uint8_t)v, cfg.ranging_mode == 1, &okSet);
  bool okStart = sensors::danceStart();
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
  if (!sensors::danceStop()) return;
  // resolution first, then re-apply the dependent settings deterministically —
  // a resolution change can reset them inside the ULD
  bool okSet = sensors::primary().setResolution((uint8_t)v);
  okSet &= sensors::primary().setRangingFrequency(targetFreq);
  okSet &= sensors::primary().setSharpenerPercent(cfg.sharpener);
  okSet &= sensors::primary().setTargetOrder(cfg.target_order ? SF_VL53L5CX_TARGET_ORDER::STRONGEST
                                               : SF_VL53L5CX_TARGET_ORDER::CLOSEST);
  okSet &= sensors::primary().setRangingMode(cfg.ranging_mode ? SF_VL53L5CX_RANGING_MODE::AUTONOMOUS
                                               : SF_VL53L5CX_RANGING_MODE::CONTINUOUS);
  long ic = reclampIntegration((uint8_t)v, targetFreq, cfg.ranging_mode == 1, &okSet);
  bool okStart = sensors::danceStart();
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

static void cmdMot(char *args) {
  char msg[96];
  if (!args || !*args) { ack("ERR MOT takes L|R <pct -100..100> <ms 50-10000> | STOP"); return; }
  char *sub = args;
  char *rest = strchr(args, ' ');
  if (rest) { *rest++ = '\0'; while (*rest == ' ') rest++; }
  upstr(sub);

  if (strcmp(sub, "STOP") == 0) {
    control::stopAllMotors();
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
               parseLong(tok[2], 50, control::kMotorMaxMs, &ms);
    bool ok2 = ntok == 2 && parseLong(tok[0], -100, 100, &pctL) &&
               parseLong(tok[1], 50, control::kMotorMaxMs, &ms);
    if (ok2) pctR = pctL;
    if (!ok3 && !ok2) {
      ack("ERR MOT B takes <pctL> <pctR> <ms> or <pct> <ms>");
      return;
    }
    control::driveBoth((int)pctL, (int)pctR, (uint16_t)ms);
    snprintf(msg, sizeof(msg), "ACK MOT B %ld %ld %ld enc L=%ld R=%ld",
             pctL, pctR, ms, (long)control::encoderCount(true), (long)control::encoderCount(false));
    ackOk(msg);
    return;
  }

  bool left;
  if (strcmp(sub, "L") == 0) left = true;
  else if (strcmp(sub, "R") == 0) left = false;
  else { ack("ERR MOT takes L|R|B <pct -100..100> <ms 50-10000> | STOP"); return; }
  long pct, ms;
  if (ntok != 2 || !parseLong(tok[0], -100, 100, &pct) ||
      !parseLong(tok[1], 50, control::kMotorMaxMs, &ms)) {
    ack("ERR MOT takes L|R <pct -100..100> <ms 50-10000>");
    return;
  }
  control::driveSingle(left, (int)pct, (uint32_t)ms);
  snprintf(msg, sizeof(msg), "ACK MOT %s %ld %ld enc L=%ld R=%ld",
           left ? "L" : "R", pct, ms, (long)control::encoderCount(true), (long)control::encoderCount(false));
  ackOk(msg);
}

static void cmdEnc() {
  char msg[64];
  snprintf(msg, sizeof(msg), "ACK ENC L=%ld R=%ld",
           (long)control::encoderCount(true), (long)control::encoderCount(false));
  ackOk(msg);
}

static bool sensorVerb(const char *verb) {
  const char *verbs[] = {"SHARP", "ORDER", "MODE", "INTEG", "FREQ", "RES", "TAG", "START", "STOP", "IMURST"};
  for (auto value : verbs) if (!strcmp(verb, value)) return true;
  return false;
}
static void submitSensorCommand(const char *verb, const char *args) {
  if (commandsFault || commandCallback) {
    commandsFault = true; ack("ERR sensor command adapter closed"); return;
  }
  if (ordinalsExhausted) { ack("ERR sensor command ordinals exhausted"); return; }
  if (pendingCount == 4) { ack("ERR sensor command queue full"); return; }
  commandCallback = true;
  protocol::Result result = sensorCommands.submit(verb, args);
  commandCallback = false;
  if (commandsFault) { ack("ERR sensor command adapter closed"); return; }
  if (!protocol::valid(result)) {
    commandsFault = true; ack("ERR sensor command adapter invalid"); return;
  }
  if (result.code == protocol::Code::ok) {
    pendingOrdinals[(pendingHead + pendingCount) % 4] = nextOrdinal;
    ++pendingCount;
    if (nextOrdinal == UINT64_MAX) ordinalsExhausted = true; else ++nextOrdinal;
  } else if (uint8_t(result.code) <= uint8_t(protocol::Code::timeout)) {
    ack("ERR sensor command not admitted");
  } else {
    commandsFault = true; ack("ERR sensor command adapter invalid");
  }
}
static void drainSensorReplies() {
  if (!commandsBound || commandsFault) return;
  for (unsigned i = 0; i < 4; ++i) {
    SensorCommandReply reply;
    commandCallback = true;
    bool completed = sensorCommands.takeReply(reply);
    commandCallback = false;
    if (commandsFault) { ack("ERR sensor command adapter closed"); return; }
    if (!completed) return;
    const char *end = static_cast<const char *>(memchr(reply.text, 0, sizeof(reply.text)));
    bool valid = end && end - reply.text >= 4 &&
        !strncmp(reply.text, reply.success ? "ACK " : "ERR ", 4);
    if (valid) for (const char *c = reply.text; c != end; ++c) if (*c == '\r' || *c == '\n') valid = false;
    if (!pendingCount || reply.ordinal != pendingOrdinals[pendingHead] || !valid) {
      commandsFault = true; ack("ERR sensor command reply invalid"); return;
    }
    pendingHead = (pendingHead + 1) % 4; --pendingCount;
    if (reply.success) ackOk(reply.text); else ack(reply.text);
  }
}
static void serviceLed() {
  if (!commandsBound) return;
  portENTER_CRITICAL(&ledMux);
  bool blink = ledCache.requested; ledCache.requested = false;
  portEXIT_CRITICAL(&ledMux);
  if (blink && cfg.led_blink && !setLedDrive(!ledDriveOn)) {
    cfg.led_blink = false; cfg.led_on = false; publishLed();
    logf("led: blink stopped after LEDC write failure");
  }
}

static void cmdLocal(char *args) {
  if(args)upstr(args);
  if(args && !strcmp(args,"STOP")) {
    control::stopAllMotors();fleetStopSession();ackOk("ACK LOCAL STOP");return;
  }
  if(!args || strcmp(args,"START")){ack("ERR LOCAL takes START|STOP");return;}
  protocol::Result result{protocol::Code::unsupported};
  if(localBound && !localFault && !localCallback && !fleetUpdating()) {
    localCallback=true;result=localStart();localCallback=false;
    if(!protocol::valid(result) || localFault){localFault=true;result={protocol::Code::invalid};}
  } else if(localFault)result={protocol::Code::failed};
  else if(fleetUpdating())result={protocol::Code::busy};
  if(result.ok()){ackOk("ACK LOCAL START");return;}
  control::stopAllMotors();fleetStopSession();
  char msg[48];snprintf(msg,sizeof(msg),"ERR LOCAL START code=%u",unsigned(result.code));ack(msg);
}

static void handleCommand(char *line, size_t rawLength) {
  const bool intact = strlen(line)==rawLength;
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
  if (commandsBound && sensorVerb(line)) { submitSensorCommand(line, args); return; }

  if (strcmp(line, "LOCAL") == 0) { if(!intact)ack("ERR LOCAL takes START|STOP");else cmdLocal(args); }
  else if (strcmp(line, "PING") == 0)        { ackOk("ACK PONG"); }
  else if (strcmp(line, "BANNER") == 0) { printBanner(); ackOk("ACK BANNER"); }
  else if (strcmp(line, "SPD") == 0) {                 // SPD <leftCps> <rightCps> <ms>: wheel-speed drive with the current signs/gains
    long l = 0, r = 0, ms = 0; char *a1 = args, *a2 = a1 ? strchr(a1, ' ') : nullptr, *a3 = nullptr;
    if (a2) { *a2++ = 0; a3 = strchr(a2, ' '); if (a3) *a3++ = 0; }
    if (!RRV2_HAS_MOTORS || fleetOwnsMotors() || fleetUpdating()) { ack("ERR motors unavailable or owned by WiFi fleet controller"); return; }
    if (!a1 || !a2 || !a3 || !parseLong(a1, -20000, 20000, &l) || !parseLong(a2, -20000, 20000, &r) || !parseLong(a3, 50, control::kMotorMaxMs, &ms)) { ack("ERR SPD takes <leftCps> <rightCps> <ms>"); return; }
    control::driveSpeed((int16_t)l, (int16_t)r, (uint16_t)ms);
    char b[96]; snprintf(b, sizeof(b), "ACK SPD %ld %ld %ld signs m=%d,%d e=%d,%d", l, r, ms, control::speedConfig().motorSign[0], control::speedConfig().motorSign[1], control::speedConfig().encSign[0], control::speedConfig().encSign[1]); ackOk(b);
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

void pollCommands() {
  localPolled=true;
  if(localCallback){localFault=true;control::stopAllMotors();fleetStopSession();return;}
  if (commandCallback) { commandsFault = true; return; }
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\n' || c == '\r') {
      if (cmdOverflow) {
        cmdOverflow = false;  // overlong line fully swallowed; its single ERR ACK already went out
        cmdLen = 0;
      } else if (cmdLen > 0) {
        cmdLine[cmdLen] = '\0';
        handleCommand(cmdLine, cmdLen);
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
  drainSensorReplies();
  serviceLed();
}

uint8_t commandedLedDuty() {
  portENTER_CRITICAL(&ledMux);
  const uint8_t duty = ledCache.commandedDuty;
  portEXIT_CRITICAL(&ledMux);
  return duty;
}

// The callback stays at the original successful A-read point, before emission.
void captureFrameLed(uint8_t &frameLedState, uint8_t &frameTransition) {
  uint8_t ignored;
  captureFrameLed(frameLedState, frameTransition, ignored);
}
void captureFrameLed(uint8_t &frameLedState, uint8_t &frameTransition, uint8_t &commandedDuty) {
  if (commandsBound) {
    // Acquisition-time last confirmed drive, then a bounded/coalesced request.
    // No driver/Serial/network operation; the loop applies the next transition.
    portENTER_CRITICAL(&ledMux);
    commandedDuty = ledCache.commandedDuty;
    frameLedState = ledCache.drive ? 1 : 0;
    frameTransition = ledCache.transition ? 1 : 0;
    ledCache.transition = false;
    if (ledCache.blink) ledCache.requested = true;
    portEXIT_CRITICAL(&ledMux);
    return;
  }
  // Capture the LED state this frame was (predominantly) integrated under
  // BEFORE the blink toggle below, which belongs to the NEXT frame.
  commandedDuty = cfg.led_duty_cmd;
  frameLedState = ledDriveOn ? 1 : 0;
  frameTransition = ledTransitionPending ? 1 : 0;
  ledTransitionPending = false;
  if (cfg.led_blink && !setLedDrive(!ledDriveOn)) {
    cfg.led_blink = false;
    cfg.led_on = false;
    logf("led: blink stopped after LEDC write failure");
  }
}

void initializeLed() { ledPwmOk = ledInitHw(); }

}  // namespace usb
