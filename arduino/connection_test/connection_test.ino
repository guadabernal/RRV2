// connection_test.ino — chip ID and I2C scan for the RRV2 Plus carrier (XIAO ESP32S3).
//
// Every 2 s prints the chip ID (efuse_mac, the robot's 12-hex-digit id) and the addresses that
// answer on both I2C lines. Good: line 1 shows the ToF sensors with their ENABLE switch on
// (0x29 after a power cycle, 0x2A-0x2C once the robot firmware has run) and line 2 shows 0x50 (WT901).
// Wiring: line 1 SDA GPIO8, SCL GPIO7; line 2 SDA GPIO41, SCL GPIO42; GPIO9 and GPIO10 held high
// so every ToF sensor is enabled. Serial Monitor at 115200.

#include <Wire.h>

void scan(TwoWire &bus, const char *name) {
  Serial.printf("%s:", name);
  int found = 0;
  for (uint8_t a = 0x08; a <= 0x77; ++a) {
    bus.beginTransmission(a);
    if (bus.endTransmission() == 0) { Serial.printf(" 0x%02X", a); ++found; }
  }
  Serial.println(found ? "" : " none");
}

void setup() {
  Serial.begin(115200);
  pinMode(9, OUTPUT);  digitalWrite(9, HIGH);    // ToF select lines 11: all sensors enabled
  pinMode(10, OUTPUT); digitalWrite(10, HIGH);
  pinMode(41, INPUT_PULLUP);
  pinMode(42, INPUT_PULLUP);
  Wire.begin(8, 7, 100000);
  Wire1.begin(41, 42, 100000);
  Wire.setTimeOut(20);
  Wire1.setTimeOut(20);
}

void loop() {
  Serial.printf("efuse_mac (robot_id): %012llx\n", (unsigned long long)ESP.getEfuseMac());
  scan(Wire, "line 1 (ToF, SDA 8, SCL 7)");
  scan(Wire1, "line 2 (IMU, SDA 41, SCL 42)");
  Serial.println();
  delay(2000);
}
