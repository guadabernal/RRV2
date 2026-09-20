// Hardware test for the three-sensor VL53L5CX bring-up (tof_multi). Runs the
// address-assignment sequence at boot, then ranges 8x8 @10 Hz on every sensor
// found and prints one line per second. Serial 115200. Commands: INIT re-runs
// the sequence, SCAN lists bus addresses, WALK steps the select lines,
// RAWID <hex> reads the device id through raw registers; STOPRAW <hex> applies the raw
// stop-ranging sequence; BUSCLR runs I2C bus recovery.
// LPNTEST checks that an assigned address survives an LPn toggle (one sensor, on A).
// SEL 00|01|10|11 holds one select state (SEL_B then SEL_A) for probing with a meter; the hold
// is saved to flash and survives resets until INIT.
#include <Arduino.h>
#include <Wire.h>
#include "tof_multi.h"
#include <Preferences.h>
#include "soc/gpio_struct.h"
#include "soc/io_mux_reg.h"
#include "driver/gpio.h"

// A SEL hold is saved to flash so it survives the reset that opening the USB
// port causes. While a hold is saved the boot skips the init sequence, applies
// the hold, and prints the state plus a bus scan every 2 s. INIT clears it.
static Preferences prefs;
static int heldSel = -1;  // -1 = no hold

static const int SDA_PIN = 8, SCL_PIN = 7;  // sense-board I2C Line 1
static tofm::Fleet fleet;
static VL53L5CX_ResultsData results;
static bool ranging[tofm::N];
static uint32_t frames[tofm::N];
static int16_t lastCenter[tofm::N], lastMin[tofm::N];

static void scanBus() {
  Serial.print("scan line1: ");
  int n = 0;
  for (uint8_t a = 0x08; a <= 0x77; ++a)
    if (tofm::probe(Wire, a)) { Serial.printf("0x%02X ", a); ++n; }
  Serial.printf("%s(%d)\n", n ? "" : "none ", n);
}

// Step through every select state (one bit per step) and report which of the
// known addresses answer. Read-only; tells what the decoder/XOR network really does.
static void walkTable() {
  const tofm::Sel order[] = {tofm::SEL_A, tofm::SEL_B, tofm::SEL_ALL, tofm::SEL_C, tofm::SEL_A};
  Serial.println("select-line walk (addresses answering in each state; expect A@0x2A only at 00, 0x29 only at 01 and 10, both at 11):");
  for (tofm::Sel s : order) {
    tofm::selectLines(fleet, s);
    delay(5);
    Serial.printf("  SEL_B(GPIO10)=%d SEL_A(GPIO9)=%d  select=%s ->", digitalRead(tofm::PIN_SEL_B), digitalRead(tofm::PIN_SEL_A), tofm::selName(s));
    const uint8_t addrs[] = {0x29, 0x2A, 0x2B, 0x2C};
    int n = 0;
    for (uint8_t a : addrs) if (tofm::probe(Wire, a)) { Serial.printf(" 0x%02X", a); ++n; }
    Serial.println(n ? "" : " none");
  }
}

// Dump the real pad configuration from the IOMUX/GPIO registers, then prove the
// pad follows the output register by toggling it and reading the pad back.
static void pinReport(int pin) {
  uint32_t mux = REG_READ(GPIO_PIN_MUX_REG[pin]);
  bool oe = (pin < 32) ? (GPIO.enable & (1UL << pin)) : (GPIO.enable1.val & (1UL << (pin - 32)));
  bool od = GPIO.pin[pin].pad_driver;
  uint32_t funcSel = GPIO.func_out_sel_cfg[pin].func_sel;
  gpio_drive_cap_t drv; gpio_get_drive_capability((gpio_num_t)pin, &drv);
  Serial.printf("GPIO%d: output_enable=%d open_drain=%d out_signal=%s(%lu) iomux_func=%lu(%s) pull_up=%d pull_down=%d input_en=%d drive=%d\n",
                pin, oe, od, funcSel == 256 ? "simple GPIO" : "peripheral", (unsigned long)funcSel,
                (unsigned long)((mux >> MCU_SEL_S) & MCU_SEL_V), ((mux >> MCU_SEL_S) & MCU_SEL_V) == 1 ? "GPIO" : "other",
                (mux & FUN_PU) != 0, (mux & FUN_PD) != 0, (mux & FUN_IE) != 0, (int)drv);
  int lvl = digitalRead(pin);
  digitalWrite(pin, !lvl); delayMicroseconds(50); int rb1 = digitalRead(pin);
  digitalWrite(pin, lvl);  delayMicroseconds(50); int rb0 = digitalRead(pin);
  Serial.printf("GPIO%d: pad readback after driving %d -> %d, back to %d -> %d  (%s)\n", pin, !lvl, rb1, lvl, rb0,
                (rb1 == !lvl && rb0 == lvl) ? "pad follows the driver, nothing is fighting it" : "PAD DOES NOT FOLLOW: contention or wrong config");
}

// Does an assigned address survive LPn being driven low and high again? Needs ONE
// sensor plugged in, on the A line. Steps: at 00 ensure it sits at 0x2A (assign if
// at 0x29), go to 01 (its LPn low: must be silent), back to 00 (must answer at 0x2A).
static void lpnTest() {
  Serial.println("LPn persistence test (one sensor, on the A line):");
  tofm::selectLines(fleet, tofm::SEL_A); delay(5);
  bool atDef = tofm::probe(Wire, 0x29), atOwn = tofm::probe(Wire, 0x2A);
  if (!atDef && !atOwn) { Serial.println("  nothing at 0x29 or 0x2A in state 00; plug the sensor into A"); return; }
  if (atDef && atOwn) { Serial.println("  both 0x29 and 0x2A answer: more than one sensor is enabled, unplug the others"); return; }
  if (atDef) {
    SparkFun_VL53L5CX tmp;
    if (!tmp.begin(0x29, Wire) || !tmp.setAddress(0x2A)) { Serial.println("  init/assign at 0x29 failed"); return; }
    Serial.println("  assigned 0x29 -> 0x2A at state 00");
  } else Serial.println("  already at 0x2A at state 00");
  tofm::selectLines(fleet, tofm::SEL_B);
  uint32_t t0 = millis(); int quiet = 0; uint32_t silentAt = 0;
  while (millis() - t0 < 3000) {   // probe every 5 ms: when does the board stop answering?
    if (tofm::probe(Wire, 0x2A)) quiet = 0; else if (++quiet == 3) { silentAt = millis() - t0 - 10; break; }
    delay(5);
  }
  bool silent = quiet >= 3;
  Serial.printf("  state 01 (LPn low): %s%s\n", silent ? "silent after " : "STILL ANSWERS after 3 s: LPn is not gating this board",
                silent ? (String(silentAt) + " ms").c_str() : "");
  tofm::selectLines(fleet, tofm::SEL_A); delay(5);
  bool back = tofm::probe(Wire, 0x2A), reverted = tofm::probe(Wire, 0x29);
  Serial.printf("  state 00 again: 0x2A %s, 0x29 %s -> %s\n", back ? "answers" : "silent", reverted ? "answers" : "silent",
                back && !reverted ? "ADDRESS SURVIVED the LPn toggle" : reverted ? "ADDRESS REVERTED to default" : "sensor lost");
}

static void printHold() {
  Serial.printf("held select=%s  (SEL_B/GPIO10=%d SEL_A/GPIO9=%d), bus:", tofm::selName(fleet.sel),
                digitalRead(tofm::PIN_SEL_B), digitalRead(tofm::PIN_SEL_A));
  int n = 0;
  for (uint8_t a : {0x29, 0x2A, 0x2B, 0x2C}) if (tofm::probe(Wire, a)) { Serial.printf(" 0x%02X", a); ++n; }
  Serial.println(n ? "" : " none");
}

static void applyHold(int s) {
  heldSel = s;
  prefs.putInt("hold", s);
  tofm::selectLines(fleet, tofm::Sel(s));
  delay(5);
  printHold();
}

static void runInit() {
  heldSel = -1;
  prefs.remove("hold");
  for (int i = 0; i < tofm::N; ++i) { ranging[i] = false; frames[i] = 0; }
  tofm::Result r = tofm::assignAll(fleet, Serial, 60000, true);
  Serial.printf("tof: sequence result = %s\n", tofm::resultName(r));
  if (r != tofm::OK && r != tofm::SENSOR_MISSING) return;
  for (int i = 0; i < tofm::N; ++i) {
    if (!fleet.present[i]) continue;
    auto &s = fleet.sensor[i];
    bool ok = s.setResolution(64) && s.setRangingFrequency(10) && s.startRanging();
    Serial.printf("tof: %c 8x8 @10 Hz start %s\n", tofm::NAME[i], ok ? "ok" : "FAILED");
    ranging[i] = ok;
  }
}

void setup() {
  pinMode(tofm::PIN_SEL_A, OUTPUT); digitalWrite(tofm::PIN_SEL_A, LOW);  // decoder never floats
  pinMode(tofm::PIN_SEL_B, OUTPUT); digitalWrite(tofm::PIN_SEL_B, LOW);
  Serial.begin(115200);
  uint32_t t0 = millis();
  while (!Serial && millis() - t0 < 3000) delay(10);
  delay(200);
  Serial.println("\n=== RRV2 ToF multi-sensor init test ===");
  tofm::busRecover(SDA_PIN, SCL_PIN, &Serial);
  Wire.begin(SDA_PIN, SCL_PIN, 400000);
  Wire.setTimeOut(20);
  prefs.begin("tofinit", false);
  int saved = prefs.getInt("hold", -1);
  if (saved >= 0 && saved <= 3) {
    Serial.println("hold saved from before the reset; init sequence skipped (INIT to run it)");
    applyHold(saved);
    return;
  }
  scanBus();
  walkTable();
  Serial.println("type INIT to run the assignment sequence (not automatic at boot)");
}

void loop() {
  static uint32_t lastPrint = 0;
  for (int i = 0; i < tofm::N; ++i) {
    if (!ranging[i]) continue;
    auto &s = fleet.sensor[i];
    if (!s.isDataReady() || !s.getRangingData(&results)) continue;
    ++frames[i];
    int16_t mn = 32767;
    for (int z = 0; z < 64; ++z) {
      int k = z * VL53L5CX_NB_TARGET_PER_ZONE;
      uint8_t st = results.target_status[k];
      if ((st == 5 || st == 9) && results.distance_mm[k] < mn) mn = results.distance_mm[k];
    }
    lastCenter[i] = results.distance_mm[27 * VL53L5CX_NB_TARGET_PER_ZONE];
    lastMin[i] = (mn == 32767) ? -1 : mn;
  }
  if (heldSel >= 0) {
    if (millis() - lastPrint >= 2000) { lastPrint = millis(); printHold(); }
  } else if (millis() - lastPrint >= 1000) {
    lastPrint = millis();
    Serial.print("range:");
    for (int i = 0; i < tofm::N; ++i) {
      if (!fleet.present[i]) { Serial.printf("  %c absent", tofm::NAME[i]); continue; }
      Serial.printf("  %c center=%d min=%d frames=%lu", tofm::NAME[i], lastCenter[i], lastMin[i], (unsigned long)frames[i]);
    }
    Serial.println();
  }
  while (Serial.available()) {
    String line = Serial.readStringUntil('\n');
    line.trim();
    if (line == "INIT") runInit();
    else if (line == "SCAN") scanBus();
    else if (line == "WALK") walkTable();
    else if (line == "LPNTEST") lpnTest();
    else if (line.startsWith("RAWID ") || line.startsWith("STOPRAW ")) {   // RAWID 2B / STOPRAW 2B (7-bit hex)
      uint8_t a = strtoul(line.substring(line.indexOf(' ') + 1).c_str(), nullptr, 16);
      if (line.startsWith("RAWID ")) {
        uint8_t id = 0, rev = 0; uint32_t t0 = micros();
        bool ok = tofm::rawDeviceId(Wire, a, id, rev);
        Serial.printf("raw id 0x%02X: %s id=0x%02X rev=0x%02X (%lu us)%s\n", a, ok ? "ok" : "FAILED", id, rev,
                      (unsigned long)(micros() - t0), (ok && id == 0xF0 && rev == 0x02) ? " = VL53L5CX" : "");
      } else tofm::rawStopRanging(Wire, a, &Serial);
    }
    else if (line == "BUSCLR") { Wire.end(); tofm::busRecover(SDA_PIN, SCL_PIN, &Serial); Wire.begin(SDA_PIN, SCL_PIN, 400000); Wire.setTimeOut(20); }
    else if (line.startsWith("DRIVE ")) {          // DRIVE <gpio> 0|1|z : park one pin for a meter
      int gpio = line.substring(6).toInt(); char lvl = line.charAt(line.length() - 1);
      Wire.end();
      if (lvl == 'z') pinMode(gpio, INPUT); else { pinMode(gpio, OUTPUT); digitalWrite(gpio, lvl == '1' ? HIGH : LOW); }
      Serial.printf("GPIO%d driven %c, reads back %d\n", gpio, lvl, digitalRead(gpio));
    }
    else if (line == "PATTERN") {                   // sensor-connector pattern: SCL=0 SDA=1 SEL_A=1 SEL_B=0
      Wire.end();
      const int pins[4] = {SCL_PIN, SDA_PIN, tofm::PIN_SEL_A, tofm::PIN_SEL_B}; const int lv[4] = {0, 1, 1, 0};
      for (int i = 0; i < 4; ++i) { pinMode(pins[i], OUTPUT); digitalWrite(pins[i], lv[i]); }
      Serial.printf("pattern: SCL GPIO%d=0  SDA GPIO%d=1  SEL_A GPIO%d=1  SEL_B GPIO%d=0 (readback %d %d %d %d)\n",
                    SCL_PIN, SDA_PIN, tofm::PIN_SEL_A, tofm::PIN_SEL_B, digitalRead(SCL_PIN), digitalRead(SDA_PIN), digitalRead(tofm::PIN_SEL_A), digitalRead(tofm::PIN_SEL_B));
    }
    else if (line == "PATTERN2") {                  // inverse pattern: SCL=1 SDA=0 SEL_A=0 SEL_B=1
      Wire.end();
      const int pins[4] = {SCL_PIN, SDA_PIN, tofm::PIN_SEL_A, tofm::PIN_SEL_B}; const int lv[4] = {1, 0, 0, 1};
      for (int i = 0; i < 4; ++i) { pinMode(pins[i], OUTPUT); digitalWrite(pins[i], lv[i]); }
      Serial.printf("pattern2: SCL GPIO%d=1  SDA GPIO%d=0  SEL_A GPIO%d=0  SEL_B GPIO%d=1\n", SCL_PIN, SDA_PIN, tofm::PIN_SEL_A, tofm::PIN_SEL_B);
    }
    else if (line == "PINS") { pinReport(tofm::PIN_SEL_A); pinReport(tofm::PIN_SEL_B); }
    else if (line.startsWith("SEL ")) {           // SEL 00|01|10|11: hold a select state for probing
      String b = line.substring(4); b.trim();
      if (b.length() == 2 && (b[0] == '0' || b[0] == '1') && (b[1] == '0' || b[1] == '1')) {
        applyHold(((b[0] - '0') << 1) | (b[1] - '0'));
      } else Serial.println("usage: SEL 00|01|10|11  (SEL_B then SEL_A)");
    }
    else if (line.length()) Serial.printf("echo: %s\n", line.c_str());
  }
}
