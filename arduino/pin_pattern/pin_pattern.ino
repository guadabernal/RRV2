// pin_pattern.ino — park the IMU (SPI) connector lines at known levels for a meter.
// RRV2 Plus carrier, XIAO ESP32S3, no sensor board fitted. Serial at 115200.
//
// Pattern 1 (boot default unless BOOT_PATTERN is 2): SCK=1 MISO=0 MOSI=1 CS=0 INT=1 RST=0
// Pattern 2 (type '2'):     every line inverted
// Type '1' to go back, 'z' to release all six as inputs, or 'g13 1' to drive one GPIO.
// Every second the levels read back by the ESP32 are printed.

const int PINS[6] = {13, 12, 11, 38, 39, 40};
const char *NAMES[6] = {"SCK  GPIO13 (SCL/SCK/RX pad)", "MISO GPIO12 (SDA/MISO/TX pad)", "MOSI GPIO11 (ADDR/MOSI pad)",
                        "CS   GPIO38", "INT  GPIO39", "RST  GPIO40"};
const int PATTERN1[6] = {1, 0, 1, 0, 1, 0};
#ifndef BOOT_PATTERN
#define BOOT_PATTERN 1     // pattern applied at power-up with no host attached; set to 2 for the inverse
#endif

void apply(const int *lv, const char *label) {
  for (int i = 0; i < 6; i++) { pinMode(PINS[i], OUTPUT); digitalWrite(PINS[i], lv[i]); }
  Serial.printf("\n%s applied\n", label);
}

void report() {
  for (int i = 0; i < 6; i++) Serial.printf("  %-32s = %d  (%s)\n", NAMES[i], digitalRead(PINS[i]), digitalRead(PINS[i]) ? "3.3 V" : "0 V");
}

void setup() {
  Serial.begin(115200);
  delay(1500);
  Serial.println("\nIMU connector pin pattern. Commands: 1, 2, z, g<gpio> <0|1|z>");
  Serial.printf("chip id %012llx\n", (unsigned long long)ESP.getEfuseMac());
#if BOOT_PATTERN == 2
  int inv[6]; for (int i = 0; i < 6; i++) inv[i] = !PATTERN1[i];
  apply(inv, "pattern 2: SCK=0 MISO=1 MOSI=0 CS=1 INT=0 RST=1 (boot default)");
#else
  apply(PATTERN1, "pattern 1: SCK=1 MISO=0 MOSI=1 CS=0 INT=1 RST=0 (boot default)");
#endif
}

void loop() {
  static unsigned long last = 0;
  if (Serial.available()) {
    String line = Serial.readStringUntil('\n'); line.trim();
    if (line == "1") apply(PATTERN1, "pattern 1: SCK=1 MISO=0 MOSI=1 CS=0 INT=1 RST=0");
    else if (line == "2") { int inv[6]; for (int i = 0; i < 6; i++) inv[i] = !PATTERN1[i]; apply(inv, "pattern 2: SCK=0 MISO=1 MOSI=0 CS=1 INT=0 RST=1"); }
    else if (line == "z") { for (int p : PINS) pinMode(p, INPUT); Serial.println("\nall six released (inputs, floating)"); }
    else if (line.startsWith("g")) {
      int gpio = line.substring(1).toInt(); char lv = line.charAt(line.length() - 1);
      if (lv == 'z') pinMode(gpio, INPUT); else { pinMode(gpio, OUTPUT); digitalWrite(gpio, lv == '1'); }
      Serial.printf("\nGPIO%d -> %c, reads back %d\n", gpio, lv, digitalRead(gpio));
    }
  }
  if (millis() - last >= 1000) { last = millis(); report(); }
}
