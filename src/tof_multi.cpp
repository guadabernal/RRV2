#include "tof_multi.h"

// I2C address convention: 7-bit everywhere in this module (0x29 default, 0x2A..0x2C
// assigned). That is what Arduino Wire uses and what the SparkFun library's begin(),
// setAddress(), and getAddress() take; the library writes the 7-bit value straight
// into the sensor's address register, matching ST's (addr8 >> 1). The 8-bit form
// (0x52, 0x54..) exists only in ST's unused platform.address field. No conversion
// happens anywhere in this module.

namespace tofm {

volatile uint32_t uploadStartedMs = 0;

const char *resultName(Result r) {
  switch (r) {
    case OK: return "OK";
    case SENSOR_MISSING: return "SENSOR_MISSING";
    case SWITCH_TIMEOUT: return "SWITCH_TIMEOUT";
    case DECODER_FAULT: return "DECODER_FAULT";
    case INIT_FAILED: return "INIT_FAILED";
    case ASSIGN_FAILED: return "ASSIGN_FAILED";
  }
  return "?";
}

const char *selName(Sel s) {
  switch (s) {
    case SEL_A: return "00 (A)";
    case SEL_B: return "01 (B)";
    case SEL_C: return "10 (C)";
    case SEL_ALL: return "11 (all)";
  }
  return "?";
}

bool rawWrite(TwoWire &bus, uint8_t addr, uint16_t reg, uint8_t val) {
  bus.beginTransmission(addr);
  bus.write(uint8_t(reg >> 8)); bus.write(uint8_t(reg)); bus.write(val);
  return bus.endTransmission() == 0;
}

bool rawRead(TwoWire &bus, uint8_t addr, uint16_t reg, uint8_t &val) {
  bus.beginTransmission(addr);
  bus.write(uint8_t(reg >> 8)); bus.write(uint8_t(reg));
  if (bus.endTransmission(false) != 0) return false;
  if (bus.requestFrom(int(addr), 1) != 1) return false;
  val = bus.read();
  return true;
}

bool rawDeviceId(TwoWire &bus, uint8_t addr, uint8_t &id, uint8_t &rev) {
  bool ok = rawWrite(bus, addr, 0x7fff, 0x00);
  ok = ok && rawRead(bus, addr, 0x0000, id) && rawRead(bus, addr, 0x0001, rev);
  rawWrite(bus, addr, 0x7fff, 0x02);
  return ok;
}

bool rawBulkCheck(TwoWire &bus, uint8_t addr) {
  if (!rawWrite(bus, addr, 0x7fff, 0x00)) return false;
  bool ok = true;
  for (int pass = 0; pass < 2 && ok; ++pass) {
    bus.beginTransmission(addr);
    bus.write(0x00); bus.write(0x00);
    if (bus.endTransmission(false) != 0) { ok = false; break; }
    if (bus.requestFrom(int(addr), 32) != 32) { ok = false; break; }
    for (int i = 0; i < 32; ++i) bus.read();
  }
  rawWrite(bus, addr, 0x7fff, 0x02);
  return ok;
}

bool rawStopRanging(TwoWire &bus, uint8_t addr, Print *log) {
  bool ok = rawWrite(bus, addr, 0x7fff, 0x00);
  ok = ok && rawWrite(bus, addr, 0x0015, 0x16);   // provoke MCU stop
  ok = ok && rawWrite(bus, addr, 0x0014, 0x01);
  uint8_t tmp = 0; int polls = 0;
  if (ok) {
    while (polls < 500) {
      if (!rawRead(bus, addr, 0x0006, tmp)) { ok = false; break; }
      if (tmp & 0x80) break;
      delay(10); ++polls;
    }
  }
  bool stopped = ok && (tmp & 0x80);
  rawWrite(bus, addr, 0x7fff, 0x00);
  rawWrite(bus, addr, 0x0014, 0x00);
  rawWrite(bus, addr, 0x0015, 0x00);
  rawWrite(bus, addr, 0x7fff, 0x02);
  if (log) log->printf("tof: raw stop 0x%02X: %s (i2c %s, %d polls, status 0x%02X)\n", addr,
                       stopped ? "stopped" : "NOT stopped", ok ? "ok" : "errors", polls, tmp);
  return stopped;
}

bool anySensor(Fleet &f) {
#if defined(TOF_TOPOLOGY_DECODER)
  pinMode(PIN_SEL_A, OUTPUT);
  pinMode(PIN_SEL_B, OUTPUT);
  selectLines(f, SEL_ALL);
  delay(1);
  bool any = probe(*f.bus[0], DEFAULT_ADDR);
  for (int i = 0; i < N && !any; ++i) any = probe(*f.bus[0], ADDR[i]);
  selectLines(f, SEL_A);
  return any;
#elif defined(TOF_TOPOLOGY_ONE_LPN)
  pinMode(PIN_LPN, OUTPUT);
  digitalWrite(PIN_LPN, HIGH);
  delay(1);
  bool any = probe(*f.bus[0], DEFAULT_ADDR);
  for (int i = 0; i < N && !any; ++i) any = probe(*f.bus[0], ADDR[i]);
  return any;
#else
  pinMode(PIN_ENABLE, OUTPUT);
  digitalWrite(PIN_ENABLE, HIGH);
  for (int i = 0; i < N; ++i) if (probe(*f.bus[i], DEFAULT_ADDR)) return true;
  return false;
#endif
}

void busRecover(int sda, int scl, Print *log) {
  pinMode(sda, INPUT_PULLUP);
  pinMode(scl, INPUT_PULLUP);
  delayMicroseconds(10);
  if (digitalRead(sda) == HIGH) { if (log) log->println("tof: bus idle, no recovery needed"); return; }
  int pulses = 0;
  pinMode(scl, OUTPUT_OPEN_DRAIN);
  while (digitalRead(sda) == LOW && pulses < 16) {
    digitalWrite(scl, LOW); delayMicroseconds(5);
    digitalWrite(scl, HIGH); delayMicroseconds(5);
    ++pulses;
  }
  pinMode(sda, OUTPUT_OPEN_DRAIN);   // STOP: SDA low->high while SCL high
  digitalWrite(sda, LOW); delayMicroseconds(5);
  digitalWrite(scl, HIGH); delayMicroseconds(5);
  digitalWrite(sda, HIGH); delayMicroseconds(5);
  pinMode(sda, INPUT_PULLUP);
  pinMode(scl, INPUT_PULLUP);
  if (log) log->printf("tof: bus recovery: SDA was held low, %d SCL pulses, now %s\n", pulses,
                       digitalRead(sda) == HIGH ? "released" : "STILL LOW");
}

bool probe(TwoWire &bus, uint8_t addr) {
  bus.beginTransmission(addr);
  return bus.endTransmission() == 0;
}

Fleet::Fleet() {
  for (int i = 0; i < N; ++i) bus[i] = &Wire;
#if defined(TOF_TOPOLOGY_PER_BUS)
  if (N > 1) bus[1] = &Wire1;
#endif
}

#if defined(TOF_TOPOLOGY_DECODER)
static void writeSel(Sel s) {
  digitalWrite(PIN_SEL_A, (s & 1) ? HIGH : LOW);
  digitalWrite(PIN_SEL_B, (s & 2) ? HIGH : LOW);
  delayMicroseconds(200);  // decoder settle; generous per the spec
}

void selectLines(Fleet &f, Sel next) {
  if ((f.sel ^ next) == 0b11) writeSel(Sel(f.sel ^ 0b10));  // flip one bit, then the other
  writeSel(next);
  f.sel = next;
}
#else
void selectLines(Fleet &f, Sel next) { f.sel = next; }
#endif

// Which of the known addresses answer right now. Returns true if the sensor's
// expected pair (default or own) answered; fills counts for the fault checks.
static void census(TwoWire &bus, int i, bool &atDefault, bool &atOwn, int &others) {
  atDefault = probe(bus, DEFAULT_ADDR);
  atOwn = probe(bus, ADDR[i]);
  others = 0;
  for (int j = 0; j < N; ++j)
    if (j != i && probe(bus, ADDR[j])) ++others;
}

Result assignAll(Fleet &f, Print &log, uint32_t switchTimeoutMs, bool continueOnMissing) {
  for (int i = 0; i < N; ++i) f.present[i] = false;
#if defined(TOF_TOPOLOGY_PER_BUS)
  pinMode(PIN_ENABLE, OUTPUT);
  digitalWrite(PIN_ENABLE, HIGH);   // shared LPn: every sensor enabled, each alone on its bus
  log.printf("tof: per-bus topology, %d sensor(s), LPn on GPIO%d driven high\n", N, PIN_ENABLE);
  uint32_t t0 = millis();
  bool any = false;
  while (!any) {
    for (int i = 0; i < N; ++i) any = any || probe(*f.bus[i], DEFAULT_ADDR);
    if (any) break;
    if (millis() - t0 > switchTimeoutMs) {
      log.printf("tof: no sensor answers at 0x%02X on any bus after %lu ms: wiring or power\n", DEFAULT_ADDR, (unsigned long)switchTimeoutMs);
      return SWITCH_TIMEOUT;
    }
    delay(100);
  }
  bool missing = false;
  for (int i = 0; i < N; ++i) {
    if (!probe(*f.bus[i], DEFAULT_ADDR)) {
      log.printf("tof: sensor %c missing on its bus (nothing at 0x%02X)\n", NAME[i], DEFAULT_ADDR);
      if (!continueOnMissing) return SENSOR_MISSING;
      missing = true;
      continue;
    }
    rawStopRanging(*f.bus[i], DEFAULT_ADDR, nullptr);   // harmless when not ranging; needed after a warm reset
    {
      uint8_t id = 0, rev = 0;
      if (!rawDeviceId(*f.bus[i], DEFAULT_ADDR, id, rev) || !rawBulkCheck(*f.bus[i], DEFAULT_ADDR)) {
        log.printf("tof: %c ACKs but bulk register reads FAIL (bus level, wiring, or a wedged sensor); skipping\n", NAME[i]);
        if (!continueOnMissing) return INIT_FAILED;
        missing = true;
        continue;
      }
    }
    uint32_t t1 = millis();
    log.printf("tof: %c init at 0x%02X (firmware upload, ~2 s)...\n", NAME[i], DEFAULT_ADDR);
    uploadStartedMs = millis();
    bool began = f.sensor[i].begin(DEFAULT_ADDR, *f.bus[i]);
    uploadStartedMs = 0;
    if (!began) {
      log.printf("tof: %c init FAILED\n", NAME[i]);
      return INIT_FAILED;
    }
    f.sensor[i].setWireMaxPacketSize(128);
    f.present[i] = true;
    log.printf("tof: %c ready at 0x%02X (%lu ms)\n", NAME[i], DEFAULT_ADDR, (unsigned long)(millis() - t1));
  }
  log.print("tof: ready:");
  for (int i = 0; i < N; ++i) if (f.present[i]) log.printf(" %c@0x%02X", NAME[i], ADDR[i]);
  log.println();
  return missing ? SENSOR_MISSING : OK;
#elif defined(TOF_TOPOLOGY_ONE_LPN)
  TwoWire &bus = *f.bus[0];
  pinMode(PIN_LPN, OUTPUT);
  digitalWrite(PIN_LPN, LOW);      // A gated off: only B (LPn tied high) can answer at 0x29
  delay(2);
  log.printf("tof: one-LPn topology, %d sensors on one bus, A's LPn on GPIO%d\n", N, PIN_LPN);
  uint32_t t0 = millis();
  while (!probe(bus, DEFAULT_ADDR) && !probe(bus, ADDR[0]) && !probe(bus, ADDR[1])) {
    if (millis() - t0 > switchTimeoutMs) {
      log.printf("tof: nothing answers after %lu ms: wiring or power\n", (unsigned long)switchTimeoutMs);
      return SWITCH_TIMEOUT;
    }
    delay(100);
  }
  // Warm sensors keep answering regardless of LPn; stop them so re-init is quick.
  bool warm[N] = {};
  for (int i = 0; i < N; ++i) {
    if (!probe(bus, ADDR[i])) continue;
    warm[i] = true;
    log.printf("tof: %c already at 0x%02X from a previous run (warm), stopping it\n", NAME[i], ADDR[i]);
    rawStopRanging(bus, ADDR[i], &log);
  }
  bool missing = false;
  // Step 1, LPn low: B alone (cold at 0x29, or warm at 0x2B).
  // Step 2, LPn high: A joins (cold at 0x29, or warm at 0x2A); B is off 0x29 by then.
  const int order[2] = {1, 0};
  for (int step = 0; step < 2; ++step) {
    int i = order[step];
    digitalWrite(PIN_LPN, step == 0 ? LOW : HIGH);
    delay(2);
    bool atDefault = probe(bus, DEFAULT_ADDR), atOwn = probe(bus, ADDR[i]);
    if (!atDefault && !atOwn) {
      log.printf("tof: sensor %c missing (LPn %s, nothing at 0x%02X or 0x%02X)%s\n", NAME[i], step == 0 ? "low" : "high",
                 DEFAULT_ADDR, ADDR[i], (step == 1 && f.present[1] && !warm[1]) ? "; if A's LPn line is open, A took B's address" : "");
      if (!continueOnMissing) return SENSOR_MISSING;
      missing = true;
      continue;
    }
    uint8_t startAddr = atOwn ? ADDR[i] : DEFAULT_ADDR;
    uint32_t t1 = millis();
    if (atOwn) log.printf("tof: %c already at 0x%02X, re-initializing\n", NAME[i], ADDR[i]);
    {
      uint8_t id = 0, rev = 0;
      if (!rawDeviceId(bus, startAddr, id, rev) || !rawBulkCheck(bus, startAddr)) {
        log.printf("tof: %c at 0x%02X ACKs but bulk register reads FAIL (bus level, wiring, or a wedged sensor); skipping\n", NAME[i], startAddr);
        if (!continueOnMissing) return INIT_FAILED;
        missing = true;
        continue;
      }
    }
    log.printf("tof: %c init at 0x%02X (firmware upload, ~2 s)...\n", NAME[i], startAddr);
    bus.setTimeOut(5);   // a stalled upload then fails in seconds, not minutes
    uploadStartedMs = millis();
    bool began = f.sensor[i].begin(startAddr, bus);
    uploadStartedMs = 0;
    bus.setTimeOut(20);
    if (!began) {
      log.printf("tof: %c init FAILED at 0x%02X\n", NAME[i], startAddr);
      return INIT_FAILED;
    }
    f.sensor[i].setWireMaxPacketSize(128);
    if (!atOwn && !f.sensor[i].setAddress(ADDR[i])) {
      log.printf("tof: %c address write to 0x%02X FAILED\n", NAME[i], ADDR[i]);
      return ASSIGN_FAILED;
    }
    delay(2);
    if (!f.sensor[i].isConnected()) {
      log.printf("tof: %c does not answer at 0x%02X after assignment\n", NAME[i], ADDR[i]);
      return ASSIGN_FAILED;
    }
    if (probe(bus, DEFAULT_ADDR)) {
      log.printf("tof: 0x%02X still answers after moving %c: another sensor is enabled that should not be\n", DEFAULT_ADDR, NAME[i]);
      return DECODER_FAULT;
    }
    f.present[i] = true;
    log.printf("tof: %c ready at 0x%02X (%lu ms)\n", NAME[i], ADDR[i], (unsigned long)(millis() - t1));
  }
  // Gating check for a cold A: with LPn low it must go silent. Warm A ignores LPn.
  if (f.present[0] && !warm[0]) {
    digitalWrite(PIN_LPN, LOW);
    delay(2);
    bool leak = probe(bus, ADDR[0]);
    digitalWrite(PIN_LPN, HIGH);
    delay(2);
    if (leak) {
      log.printf("tof: A still answers at 0x%02X with its LPn low: the LPn line to A is open, aborting\n", ADDR[0]);
      return DECODER_FAULT;
    }
  }
  digitalWrite(PIN_LPN, HIGH);
  delay(2);
  log.print("tof: LPn high, ready:");
  for (int i = 0; i < N; ++i) if (f.present[i]) log.printf(" %c@0x%02X", NAME[i], ADDR[i]);
  log.println();
  return missing ? SENSOR_MISSING : OK;
#else
  TwoWire &bus = *f.bus[0];
  pinMode(PIN_SEL_A, OUTPUT);
  pinMode(PIN_SEL_B, OUTPUT);
  writeSel(SEL_A);
  f.sel = SEL_A;

  // Switch detection: poll for A at its default OR assigned address (a warm restart
  // leaves powered sensors at their assigned addresses, so 0x29 alone would hang).
  // If A never answers, peek at B's and C's states before blaming the switch: a
  // sensor there means the switch is on and A itself is the problem.
  log.println("tof: select=00 (A). Flip the ENABLE switch to ON (LOW) if it is not already.");
  uint32_t t0 = millis();
  bool aAlive = true;
  while (!probe(bus, DEFAULT_ADDR) && !probe(bus, ADDR[0])) {
    if (millis() - t0 > switchTimeoutMs) { aAlive = false; break; }
    delay(100);
  }
  if (!aAlive) {
    bool othersAlive = false;
    for (int i = 1; i < N && !othersAlive; ++i) {
      selectLines(f, Sel(i));
      delay(2);
      othersAlive = probe(bus, DEFAULT_ADDR) || probe(bus, ADDR[i]);
    }
    selectLines(f, SEL_A);
    if (!othersAlive) {
      log.printf("tof: nothing answers in any select state after %lu ms: ENABLE switch still HIGH, or no sensor powered/wired\n",
                 (unsigned long)switchTimeoutMs);
      return SWITCH_TIMEOUT;
    }
    log.printf("tof: switch is on (another sensor answers) but A never did at 0x%02X or 0x%02X\n", DEFAULT_ADDR, ADDR[0]);
  } else {
    log.printf("tof: bus alive after %lu ms\n", (unsigned long)(millis() - t0));
  }

  // Warm sensors. A sensor that has RANGED since its last power cycle keeps its
  // address and, as observed on the bench, answers on the bus even with LPn low
  // (stopping it does not restore the gating; only a power cycle does). That is
  // harmless because its address is unique, so warm sensors are exempt from the
  // gating checks below. They are stopped here so their re-init does not crawl.
  // Sensors still at 0x29 are left alone because several may share it.
  bool warm[N] = {};
  selectLines(f, SEL_ALL);
  delay(2);
  for (int i = 0; i < N; ++i) {
    if (!probe(bus, ADDR[i])) continue;
    warm[i] = true;
    log.printf("tof: %c already at 0x%02X from a previous run (warm), stopping it\n", NAME[i], ADDR[i]);
    rawStopRanging(bus, ADDR[i], &log);
  }
  selectLines(f, SEL_A);
  delay(2);

  // Gating check: every COLD sensor assigned so far must be silent in a state
  // that does not select it. One that still answers has an open LPn line (cold
  // joint) or a decoder fault, and would swallow the next address write.
  // A freshly initialised sensor can keep answering for a fraction of a second
  // after its LPn falls, so a leak is declared only if the address still
  // answers after 1.5 s. A board whose LPn is really open answers forever, so
  // the wait cannot mask a fault; a healthy one is confirmed silent 3 times.
  auto coldLeak = [&](int state) -> int {
    for (int j = 0; j < N; ++j) {
      if (!f.present[j] || warm[j] || j == state) continue;
      uint32_t t0 = millis(); int silent = 0; bool leak = true;
      while (millis() - t0 < 1500) {
        if (probe(bus, ADDR[j])) silent = 0; else if (++silent >= 3) { leak = false; break; }
        delay(20);
      }
      if (leak) return j;
      if (millis() - t0 > 50) log.printf("tof: %c took %lu ms to drop off the bus after LPn fell\n", NAME[j], (unsigned long)(millis() - t0));
    }
    return -1;
  };

  bool missing = false;
  for (int i = 0; i < N; ++i) {
    selectLines(f, Sel(i));
    delay(2);
    int leak = coldLeak(i);
    if (leak >= 0) {
      log.printf("tof: %c still answers at 0x%02X in select=%s: its LPn line is open or the decoder is wrong, aborting\n",
                 NAME[leak], ADDR[leak], selName(f.sel));
      return DECODER_FAULT;
    }
    bool atDefault = false, atOwn = false;
    int others = 0;
    for (int tries = 0; tries < 5; ++tries) {
      census(bus, i, atDefault, atOwn, others);
      if (atDefault || atOwn || others) break;
      delay(10);
    }
    if (atDefault && atOwn) {
      log.printf("tof: select=%s shows both 0x%02X and 0x%02X: a second sensor is enabled here, aborting\n",
                 selName(f.sel), DEFAULT_ADDR, ADDR[i]);
      return DECODER_FAULT;
    }
    if (!atDefault && !atOwn) {
      log.printf("tof: sensor %c missing (select=%s, nothing at 0x%02X or 0x%02X)\n", NAME[i], selName(f.sel), DEFAULT_ADDR, ADDR[i]);
      if (!continueOnMissing) return SENSOR_MISSING;
      missing = true;
      continue;
    }
    uint8_t startAddr = atOwn ? ADDR[i] : DEFAULT_ADDR;
    uint32_t t1 = millis();
    if (atOwn) log.printf("tof: %c already at 0x%02X (kept since power-up), re-initializing\n", NAME[i], ADDR[i]);
    {
      // A sensor that ACKs its address but cannot complete a register read will
      // make begin() crawl for minutes (every upload chunk times out). Check
      // the data path first and skip such a sensor with a clear message.
      uint8_t id = 0, rev = 0;
      if (!rawDeviceId(bus, startAddr, id, rev) || !rawBulkCheck(bus, startAddr)) {
        log.printf("tof: %c at 0x%02X ACKs but bulk register reads FAIL (bus level, wiring, or a wedged sensor); skipping\n", NAME[i], startAddr);
        if (!continueOnMissing) return INIT_FAILED;
        missing = true;
        continue;
      }
    }
    log.printf("tof: %c init at 0x%02X (firmware upload, ~2 s)...\n", NAME[i], startAddr);
    bus.setTimeOut(5);   // a stalled upload then fails in seconds, not minutes
    uploadStartedMs = millis();
    bool began = f.sensor[i].begin(startAddr, bus);
    uploadStartedMs = 0;
    bus.setTimeOut(20);
    if (!began) {
      log.printf("tof: %c init FAILED at 0x%02X; aborting before the all-enabled state\n", NAME[i], startAddr);
      return INIT_FAILED;
    }
    f.sensor[i].setWireMaxPacketSize(128);
    if (!atOwn && !f.sensor[i].setAddress(ADDR[i])) {
      log.printf("tof: %c address write to 0x%02X FAILED\n", NAME[i], ADDR[i]);
      return ASSIGN_FAILED;
    }
    delay(2);
    if (!f.sensor[i].isConnected()) {
      log.printf("tof: %c does not answer at 0x%02X after assignment\n", NAME[i], ADDR[i]);
      return ASSIGN_FAILED;
    }
    if (probe(bus, DEFAULT_ADDR)) {
      log.printf("tof: 0x%02X still answers after moving %c to 0x%02X: a second sensor is enabled in select=%s, decoder/XOR path suspect, aborting\n",
                 DEFAULT_ADDR, NAME[i], ADDR[i], selName(f.sel));
      return DECODER_FAULT;
    }
    f.present[i] = true;
    log.printf("tof: %c ready at 0x%02X (%lu ms)\n", NAME[i], ADDR[i], (unsigned long)(millis() - t1));
  }

  selectLines(f, SEL_A);   // 10 -> 00 is one bit; checks C's gating before enabling all
  delay(2);
  {
    int leak = coldLeak(0);
    if (leak >= 0) {
      log.printf("tof: %c still answers at 0x%02X in select=%s: its LPn line is open or the decoder is wrong, aborting\n",
                 NAME[leak], ADDR[leak], selName(f.sel));
      return DECODER_FAULT;
    }
  }
  selectLines(f, SEL_ALL);
  delay(2);
  for (int i = 0; i < N; ++i) {
    if (!f.present[i]) continue;
    if (!f.sensor[i].isConnected()) {
      log.printf("tof: %c stopped answering at 0x%02X once all were enabled\n", NAME[i], ADDR[i]);
      return ASSIGN_FAILED;
    }
  }
  if (probe(bus, DEFAULT_ADDR))
    log.printf("tof: WARNING something answers at 0x%02X with all enabled: an unassigned sensor, or one that RESET ITSELF during the sequence (rail dip?)\n", DEFAULT_ADDR);
  log.printf("tof: select=%s, ready:", selName(f.sel));
  for (int i = 0; i < N; ++i) if (f.present[i]) log.printf(" %c@0x%02X", NAME[i], ADDR[i]);
  log.println();
  return missing ? SENSOR_MISSING : OK;
#endif
}

}  // namespace tofm
