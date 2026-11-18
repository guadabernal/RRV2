// wt901_serial.ino — stand-alone WT901 reader for the RRV2 Plus carrier (XIAO ESP32S3).
//
// Prints accel, gyro and roll/pitch/yaw five times a second at 115200. Lay the robot
// flat: az near +9.8 and roll/pitch near 0 mean the module is seated properly.
// Wiring: I2C line 2, SDA GPIO41, SCL GPIO42, internal pull-ups, 100 kHz.

#include <Wire.h>

const int SDA_PIN = 41, SCL_PIN = 42;
const uint8_t ADDR = 0x50, REG_AX = 0x34;

bool readRegs(uint8_t reg, uint8_t *out, size_t n) {
  Wire.beginTransmission(ADDR);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom(int(ADDR), int(n)) != int(n)) return false;
  for (size_t i = 0; i < n; ++i) out[i] = Wire.read();
  return true;
}

float value(const uint8_t *p, float scale) { return int16_t(p[0] | (p[1] << 8)) / 32768.0f * scale; }

void setup() {
  Serial.begin(115200);
  pinMode(SDA_PIN, INPUT_PULLUP);
  pinMode(SCL_PIN, INPUT_PULLUP);
  Wire.begin(SDA_PIN, SCL_PIN, 100000);
  Wire.setTimeOut(20);
}

void loop() {
  uint8_t d[24];
  if (!readRegs(REG_AX, d, sizeof(d))) Serial.println("no answer at 0x50: check the module and line 2");
  else Serial.printf("accel m/s2 %6.2f %6.2f %6.2f   gyro deg/s %7.1f %7.1f %7.1f   roll %6.1f pitch %6.1f yaw %6.1f\n",
                     value(d, 156.9f), value(d + 2, 156.9f), value(d + 4, 156.9f),
                     value(d + 6, 2000), value(d + 8, 2000), value(d + 10, 2000),
                     value(d + 18, 180), value(d + 20, 180), value(d + 22, 180));
  delay(200);
}
