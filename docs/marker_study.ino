/*
  marker_study.ino — VL53L5CX fiducial-marker characterization rig
  Milestone: M2 (full command set, config dance, LEDC LED control)

  Board:  Waveshare ESP32-S3-Zero (ESP32-S3FH4R2, native USB CDC)
          Tools -> USB CDC On Boot: Enabled  (mandatory — no UART bridge on this board)
          Arduino-ESP32 core 2.x or 3.x (LEDC API differences handled below;
          core 1.x is NOT supported — it lacks esp_arduino_version.h)
  Wire:   VL53L5CX breakout on SDA=GPIO8 SCL=GPIO9, 400 kHz quick-test default
          IR LED MOSFET gate on GPIO13 (main header pin), LEDC ~20 kHz 8-bit

  Protocol: see ../../PROTOCOL.md (authoritative). ESP32->host is COBS-framed
  binary delimited by 0x00; host->ESP32 is plain ASCII lines. This file,
  PROTOCOL.md and host/protocol.py change together or not at all.

  QUICK-TEST NOTE
  The stock SparkFun library compiles one target per zone. That is sufficient
  for this 20-minute marker-feasibility test and is accepted by the host. Two
  targets per zone remain supported if platform.h has been edited, but are no
  longer required. The boot banner records the compiled value.
*/

#define USE_WIFI 0  // stub per spec — serial only, WiFi intentionally not implemented

#include <Wire.h>
#include <SparkFun_VL53L5CX_Library.h>
#include <esp_arduino_version.h>

#if VL53L5CX_NB_TARGET_PER_ZONE < 1 || VL53L5CX_NB_TARGET_PER_ZONE > 2
#error "This rig supports VL53L5CX_NB_TARGET_PER_ZONE = 1 or 2."
#elif VL53L5CX_NB_TARGET_PER_ZONE == 1
#warning "Quick-test build: one target per zone. This is sufficient for marker feasibility; target-1 CSV columns will be blank."
#endif
#ifndef VL53L5CX_DISABLE_MOTION_INDICATOR
#warning "Motion indicator is compiled IN — uncomment VL53L5CX_DISABLE_MOTION_INDICATOR in the library's src/platform.h (see README)."
#endif

// ---------------- build-time config ----------------
#define PROTOCOL_VERSION 1

#define SERIAL_BAUD   921600
#define I2C_SDA_PIN   8
#define I2C_SCL_PIN   9
#define I2C_HZ        400000UL    // conservative quick-test default; 8x8 runs at 10 Hz below
#define WIRE_MAX_PACKET 128       // SparkFun default is 32; ESP32 Wire buffer is 128. Speeds every ~1.9 kB frame read. Only settable AFTER begin() (library allocates its IO object there), so the init upload itself runs at the default chunk size.

#define LED_GATE_PIN  13          // N-MOSFET gate for the 940 nm LED — main-header pin on the S3-Zero
#define LED_PWM_HZ    20000       // ~20 kHz: far above the sensor's integration windows and inaudible
#define LED_PWM_BITS  8
#define LED_PWM_CHANNEL 0         // used by the core 2.x LEDC API only

#define TOF_I2C_ADDR  0x29        // 7-bit (library DEFAULT_I2C_ADDR >> 1)

#define FRAME_RANGING 0x01
#define FRAME_LOG     0x02
#define FRAME_ACK     0x03

#define TAG_MAX       32
#define CMD_LINE_MAX  96
#define POLL_INTERVAL_MS 2        // throttles isDataReady() I2C polling; frame EMISSION is still gated purely on data-ready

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
SparkFun_VL53L5CX tof;
static VL53L5CX_ResultsData results;  // ~1.9 kB with 2 targets — keep global, not on the stack

struct Config {
  uint8_t resolution     = VL53L5CX_RESOLUTION_8X8;  // 64
  uint8_t freq_hz        = 10;   // conservative quick-test rate; 15 Hz remains available by command
  uint8_t sharpener      = 5;
  uint8_t target_order   = 1;    // wire encoding: 0=closest 1=strongest
  uint8_t ranging_mode   = 0;    // wire encoding: 0=continuous 1=autonomous
  uint8_t integration_ms = 5;    // meaningful in autonomous mode only
  char    tag[TAG_MAX + 1] = "";
  uint8_t tag_len        = 0;
  bool    streaming      = true;
  // LED command state. led_on is the commanded STEADY state; led_duty_cmd is
  // remembered across LED OFF (LED ON drives the last commanded duty, default
  // 255). The frame header always reports the commanded duty + the actual
  // drive state, so effective output = led_state ? led_duty : 0.
  bool    led_on         = false;
  uint8_t led_duty_cmd   = 255;
  bool    led_blink      = false;
} cfg;

static bool     tofOk = false;
static uint32_t i2cHz = I2C_HZ;    // bus clock actually in use (may fall back to 400 kHz at boot)
static uint32_t shortWrites = 0;   // Serial.write() calls that accepted fewer bytes than asked
static uint32_t seqNum = 0;
static uint32_t cmdSeq = 0;        // count of successfully ACKed commands since boot
static uint32_t lastPollMs = 0;
static char     cmdLine[CMD_LINE_MAX + 1];
static size_t   cmdLen = 0;
static bool     cmdOverflow = false;   // discarding the rest of an overlong line

// LED drive state (what the pin is doing right now, vs cfg = what was commanded)
static bool     ledDriveOn = false;        // pin currently driven?
static uint8_t  ledAppliedDuty = 0;        // duty currently on the pin
static bool     ledTransitionPending = false;  // LED level changed since the last emitted frame
static bool     ledPwmOk = false;              // LEDC attach/write health, reported in banner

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
  if (Serial.write(enc, n) != n) shortWrites++;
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

// ---------------- LED (LEDC PWM, core 2.x/3.x compatible) ----------------
static bool ledWriteHw(uint8_t duty) {
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  return ledcWrite(LED_GATE_PIN, duty);  // core 3.x: pin-based API, returns status
#else
  ledcWrite(LED_PWM_CHANNEL, duty);      // core 2.x: channel-based API
  return true;                          // legacy API exposes no write status
#endif
}

static bool ledInitHw() {
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  if (!ledcAttach(LED_GATE_PIN, LED_PWM_HZ, LED_PWM_BITS)) return false;
#else
  if (ledcSetup(LED_PWM_CHANNEL, LED_PWM_HZ, LED_PWM_BITS) <= 0) return false;
  ledcAttachPin(LED_GATE_PIN, LED_PWM_CHANNEL);
#endif
  return ledWriteHw(0);
}

// Hard-off that does not depend on a healthy LEDC path: detach the pin and
// hold the gate low, so a sick PWM can never leave the emitter latched on.
static void ledForceLowHw() {
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcDetach(LED_GATE_PIN);
#else
  ledcDetachPin(LED_GATE_PIN);
#endif
  pinMode(LED_GATE_PIN, OUTPUT);
  digitalWrite(LED_GATE_PIN, LOW);
}

// Set the physical drive. Any change of the EFFECTIVE level marks the next
// emitted frame with led_transition=1 (conservative rule, PROTOCOL.md §5):
// the sensor's next integration window may already be open, so the frame
// after a change may have integrated under both states.
static bool setLedDrive(bool on) {
  uint8_t duty = on ? cfg.led_duty_cmd : 0;
  if (!ledPwmOk) {
    // OFF is achievable without working PWM. Refusing it would abort
    // tape-only runs whose setup merely wants the LED dark, and the host
    // explicitly proceeds with led_pwm_ok=0 for non-LED trials.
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
static void emitRangingFrame(const VL53L5CX_ResultsData &d,
                             uint8_t ledState, uint8_t ledTransition) {
  static uint8_t p[FRAME_RAW_MAX];
  size_t o = 0;

  // header — layout per PROTOCOL.md §3.1
  putU8(p, o, FRAME_RANGING);
  putU8(p, o, PROTOCOL_VERSION);
  putU32(p, o, seqNum++);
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

  sendFrame(p, o);
}

// ---------------- sensor config ----------------
// Setters/getters are only legal while ranging is stopped (the "config
// dance", PROTOCOL.md §4.2). At boot that is guaranteed; command handlers go
// through danceStop()/danceStart().
static bool applySensorConfig() {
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

// Explicit prototype: Arduino normally auto-generates one for .ino files,
// but keeping it here also makes ordinary C++ syntax checks deterministic.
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
void setup() {
  // MOSFET gate LOW before anything else — the LED must never glitch on at boot.
  pinMode(LED_GATE_PIN, OUTPUT);
  digitalWrite(LED_GATE_PIN, LOW);
  ledPwmOk = ledInitHw();  // attach LEDC at duty 0 — pin stays low

  Serial.begin(SERIAL_BAUD);
  uint32_t t0 = millis();
  while (!Serial && millis() - t0 < 3000) delay(10);  // native CDC: wait briefly for the host, never forever

  logf("boot: marker_study fw (M2), protocol v%d", PROTOCOL_VERSION);

  Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN);
  Wire.setClock(I2C_HZ);

  // begin() uploads ~84 kB of sensor firmware over I2C — a visible ~1-3 s
  // pause here is NORMAL, not a hang.  Use one clean attempt at the conservative
  // 400 kHz quick-test clock.  Repeated begin() calls on the same SparkFun
  // wrapper can allocate internal state repeatedly; if this attempt fails,
  // correct wiring/power and reset the board instead of continuing ambiguously.
  logf("init: VL53L5CX begin() (I2C %lu Hz) — uploads ~84 kB over I2C, takes a few seconds...",
       (unsigned long)i2cHz);
  tofOk = tof.begin(TOF_I2C_ADDR, Wire);

  if (tofOk) {
    logf("init: sensor online (I2C %lu Hz)", (unsigned long)i2cHz);
    // Must come AFTER begin(): the library allocates its internal IO object
    // inside begin(); calling this earlier stores through a null pointer
    // (StoreProhibited panic) and the value would be discarded by begin() anyway.
    tof.setWireMaxPacketSize(WIRE_MAX_PACKET);
    if (!applySensorConfig()) logf("init: WARNING — some config was rejected, banner shows read-back values");
    refreshConfigFromSensor();
    if (!tof.startRanging()) {
      logf("init: startRanging FAILED");
      tofOk = false;
    }
    // The banner is authoritative only after the initial ranging start has
    // succeeded or failed. The host must never accept sensor_online=1 and then
    // wait forever because startRanging failed immediately afterwards.
    printBanner();
  } else {
    logf("init: VL53L5CX NOT FOUND on 0x%02X (SDA=%d SCL=%d) — check wiring/power. Still answering commands.", TOF_I2C_ADDR, I2C_SDA_PIN, I2C_SCL_PIN);
    printBanner();  // banner still goes out with sensor_online=0 so the host can see what happened
  }
}

void loop() {
  pollCommands();

  if (!tofOk || !cfg.streaming) return;

  // Throttle only the I2C *polling*; emission is gated purely on data-ready,
  // so exactly one telemetry frame goes out per new sensor frame. (The old
  // robot sketch sent on a 50 ms timer against a 15 Hz sensor and silently
  // duplicated frames — that must never happen here.)
  uint32_t now = millis();
  if (now - lastPollMs < POLL_INTERVAL_MS) return;
  lastPollMs = now;

  if (!tof.isDataReady()) return;

  if (tof.getRangingData(&results)) {
    // Capture the LED state this frame was (predominantly) integrated under
    // and whether a level change occurred since the previous emission —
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
