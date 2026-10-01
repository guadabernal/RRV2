// Applied serially by the sole acquisition owner. Legacy command bytes retained.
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

static void cmdSharp(const char *args) {
  long v;
  if (!parseLong(args, 0, 99, &v)) { ack("ERR SHARP takes 0-99"); return; }
  if (!ownerStop()) return;
  bool okSet = tof.setSharpenerPercent((uint8_t)v);
  bool okStart = ownerStart();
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
  if (!ownerStop()) return;
  bool okSet = tof.setTargetOrder(want ? SF_VL53L5CX_TARGET_ORDER::STRONGEST
                                       : SF_VL53L5CX_TARGET_ORDER::CLOSEST);
  bool okStart = ownerStart();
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
  if (!ownerStop()) return;
  bool okSet = tof.setRangingMode(want ? SF_VL53L5CX_RANGING_MODE::AUTONOMOUS
                                       : SF_VL53L5CX_RANGING_MODE::CONTINUOUS);
  // entering AUTO re-exposes whatever integration time is programmed — it may
  // be stale from an earlier AUTO stint at a lower frequency; re-clamp now
  long ic = reclampIntegration(cfg.resolution, cfg.freq_hz, want == 1, &okSet);
  bool okStart = ownerStart();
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
  if (!ownerStop()) return;
  bool okSet = tof.setIntegrationTime((uint32_t)v);
  bool okStart = ownerStart();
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
  if (!ownerStop()) return;
  bool okSet = tof.setRangingFrequency((uint8_t)v);
  long ic = reclampIntegration(cfg.resolution, (uint8_t)v, cfg.ranging_mode == 1, &okSet);
  bool okStart = ownerStart();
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
  if (!ownerStop()) return;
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
  bool okStart = ownerStart();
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

