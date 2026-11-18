// tof_serial.ino — tests one VL53L5CX ToF sensor at a time on the RRV2 Plus carrier (XIAO ESP32S3).
//
// Type a, b or c to (re)start sensor A, B or C; A starts at boot. The sensor ranges 8x8 at 10 Hz and
// its distance grid in mm is printed about once a second ("-" = no valid target in that zone).
// Good: a full grid whose numbers change when a hand moves in front of the sensor. The sensors'
// ENABLE switch must be ON; if a sensor fails to start, power-cycle the robot and try again.
// Wiring: I2C line 1, SDA GPIO8, SCL GPIO7, 400 kHz. GPIO9 (SEL_A) and GPIO10 (SEL_B) pick the
// enabled sensor: SEL_B SEL_A = 00 A, 01 B, 10 C. Serial Monitor at 115200.

#include <Wire.h>
#include <SparkFun_VL53L5CX_Library.h>   // SparkFun VL53L5CX Arduino Library, from the Library Manager

const int SEL_A = 9, SEL_B = 10;
const uint8_t OWN_ADDR[3] = {0x2A, 0x2B, 0x2C};   // where the robot firmware moves A, B and C

SparkFun_VL53L5CX tof;
VL53L5CX_ResultsData data;
bool ranging = false;

bool answers(uint8_t addr) {
  Wire.beginTransmission(addr);
  return Wire.endTransmission() == 0;
}

// After a power cycle a sensor answers at 0x29; if the robot firmware (or this sketch) has run
// since, at its own address. It is moved to its own address, so that once it has ranged it
// cannot clash with the next sensor tested at 0x29.
void start(int s) {
  if (ranging) tof.stopRanging();
  ranging = false;
  digitalWrite(SEL_A, s & 1);
  digitalWrite(SEL_B, s >> 1);
  delay(10);
  char name = 'A' + s;
  uint8_t addr = answers(0x29) ? 0x29 : answers(OWN_ADDR[s]) ? OWN_ADDR[s] : 0;
  if (!addr) { Serial.printf("sensor %c: nothing at 0x29 or 0x%02X\n", name, OWN_ADDR[s]); return; }
  Serial.printf("sensor %c found at 0x%02X, starting (a few seconds)\n", name, addr);
  ranging = tof.begin(addr, Wire) && (addr == OWN_ADDR[s] || tof.setAddress(OWN_ADDR[s])) &&
            tof.setResolution(64) && tof.setRangingFrequency(10) && tof.startRanging();
  Serial.printf("sensor %c: %s\n", name, ranging ? "ranging" : "FAILED to start");
}

void setup() {
  Serial.begin(115200);
  pinMode(SEL_A, OUTPUT);
  pinMode(SEL_B, OUTPUT);
  Wire.begin(8, 7, 400000);
  delay(1000);
  start(0);
}

void loop() {
  if (Serial.available()) {
    char c = Serial.read();
    if (c >= 'a' && c <= 'c') start(c - 'a');
  }
  static uint32_t last = 0;
  if (!ranging || millis() - last < 1000 || !tof.isDataReady() || !tof.getRangingData(&data)) return;
  last = millis();
  for (int zone = 0; zone < 64; ++zone) {
    int k = zone * VL53L5CX_NB_TARGET_PER_ZONE;
    bool valid = data.target_status[k] == 5 || data.target_status[k] == 9;
    if (valid) Serial.printf("%6d", data.distance_mm[k]);
    else Serial.print("     -");
    if (zone % 8 == 7) Serial.println();
  }
  Serial.println();
}
