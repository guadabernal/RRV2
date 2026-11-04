// Connection test: proves the USB flash path, serial in both directions, and
// that the two sense-board I2C lines are alive. Read-only: no sensor init, no
// motors. Serial monitor at 115200.
// Type SCAN to rescan; anything else is echoed back.
#include <Arduino.h>
#include <Wire.h>

static const int LINE1_SDA = 8,  LINE1_SCL = 7;   // sense-board I2C Line 1: ToF sensors
static const int LINE2_SDA = 41, LINE2_SCL = 42;  // sense-board I2C Line 2: WT901 IMU
static const int LED = 21;                        // XIAO user LED, active low

static void scan(TwoWire &bus, const char *name, int sda, int scl) {
  Serial.printf("scan %s (SDA=%d SCL=%d @100kHz): ", name, sda, scl);
  int found = 0;
  for (uint8_t a = 0x08; a <= 0x77; ++a) {
    bus.beginTransmission(a);
    if (bus.endTransmission() == 0) { Serial.printf("0x%02X ", a); ++found; }
  }
  Serial.printf("%s(%d device%s)\n", found ? "" : "none ", found, found == 1 ? "" : "s");
}

// Idle level of both lines, first floating then with the ESP32's weak internal
// pull-ups. A healthy bus with external pull-ups reads 1/1 both times.
static void levels(int sda, int scl) {
  pinMode(sda, INPUT); pinMode(scl, INPUT); delay(2);
  int s0 = digitalRead(sda), c0 = digitalRead(scl);
  pinMode(sda, INPUT_PULLUP); pinMode(scl, INPUT_PULLUP); delay(2);
  int s1 = digitalRead(sda), c1 = digitalRead(scl);
  Serial.printf("  idle GPIO%d=%d GPIO%d=%d floating, GPIO%d=%d GPIO%d=%d with internal pull-up\n",
                sda, s0, scl, c0, sda, s1, scl, c1);
}

static void scanLine(TwoWire &bus, const char *name, int sda, int scl) {
  bus.end();
  levels(sda, scl);
  bus.begin(sda, scl, 100000);
  bus.setTimeOut(20);
  scan(bus, name, sda, scl);
}

static bool probe(TwoWire &bus, uint8_t addr) {
  bus.beginTransmission(addr);
  return bus.endTransmission() == 0;
}

// WT901 register read (2 bytes, little endian), with and without repeated start.
static void wt901Read(TwoWire &bus, uint8_t addr, uint8_t reg) {
  for (int rs = 1; rs >= 0; --rs) {
    bus.beginTransmission(addr); bus.write(reg);
    uint8_t e = bus.endTransmission(rs == 0);
    int n = (e == 0) ? bus.requestFrom((int)addr, 2) : 0;
    if (n == 2) { int lo = bus.read(), hi = bus.read();
      Serial.printf("  WT901 0x%02X reg 0x%02X -> 0x%04X (%s)\n", addr, reg, (hi << 8) | lo, rs ? "repeated start" : "stop between");
    } else Serial.printf("  WT901 0x%02X reg 0x%02X -> no reply (err %d, got %d) (%s)\n", addr, reg, e, n, rs ? "repeated start" : "stop between");
  }
}

// Look for a device at 0x50 on every ordered pair of pins that nothing else uses.
static void hunt50() {
  const int pins[] = {41, 42, 38, 39, 40, 9, 10, 11, 12, 13};
  const int n = sizeof(pins) / sizeof(pins[0]);
  Serial.print("hunt for 0x50 on free pin pairs @50kHz: ");
  int hits = 0;
  Wire1.end();
  for (int i = 0; i < n; ++i) for (int j = 0; j < n; ++j) {
    if (i == j) continue;
    Wire1.begin(pins[i], pins[j], 50000); Wire1.setTimeOut(10);
    if (probe(Wire1, 0x50)) { Serial.printf("FOUND SDA=%d SCL=%d ", pins[i], pins[j]); ++hits; }
    Wire1.end();
  }
  Serial.printf("%s(%d hit%s)\n", hits ? "" : "none ", hits, hits == 1 ? "" : "s");
}

static void scanAll() {
  scanLine(Wire,  "line1", LINE1_SDA, LINE1_SCL);
  scanLine(Wire1, "line2", LINE2_SDA, LINE2_SCL);
  wt901Read(Wire1, 0x50, 0x3D);
  scanLine(Wire1, "line2 swapped", LINE2_SCL, LINE2_SDA);
  wt901Read(Wire1, 0x50, 0x3D);
  for (int order = 0; order < 2; ++order) {
    int sda = order ? LINE2_SCL : LINE2_SDA, scl = order ? LINE2_SDA : LINE2_SCL;
    Wire1.end(); Wire1.begin(sda, scl, 10000); Wire1.setTimeOut(50);
    scan(Wire1, order ? "line2 swapped SLOW" : "line2 SLOW", sda, scl);
    Serial.printf("  (10 kHz)\n");
  }
  hunt50();
  Wire1.end(); Wire1.begin(LINE2_SDA, LINE2_SCL, 100000); Wire1.setTimeOut(20);
}

void setup() {
  pinMode(LED, OUTPUT);
  digitalWrite(LED, HIGH);  // off
  Serial.begin(115200);
  uint32_t t0 = millis();
  while (!Serial && millis() - t0 < 3000) delay(10);
  delay(200);
  Serial.println();
  Serial.println("=== RRV2 connection test ===");
  Serial.printf("build: %s %s\n", __DATE__, __TIME__);
  Serial.printf("chip: %s rev %d, %d cores, %lu MHz\n", ESP.getChipModel(), ESP.getChipRevision(),
                ESP.getChipCores(), (unsigned long)ESP.getCpuFreqMHz());
  Serial.printf("efuse_mac (robot_id): %012llx\n", (unsigned long long)ESP.getEfuseMac());
  Serial.printf("flash: %lu MB, free heap: %lu bytes\n",
                (unsigned long)(ESP.getFlashChipSize() / (1024 * 1024)), (unsigned long)ESP.getFreeHeap());
  scanAll();
  Serial.println("heartbeat every 1 s; SCAN rescans I2C, anything else echoes");
}

void loop() {
  static uint32_t n = 0, last = 0;
  if (millis() - last >= 1000) {
    last = millis();
    digitalWrite(LED, (n & 1) ? HIGH : LOW);
    Serial.printf("alive %lu uptime=%lus heap=%lu\n", (unsigned long)n++,
                  (unsigned long)(millis() / 1000), (unsigned long)ESP.getFreeHeap());
  }
  while (Serial.available()) {
    String line = Serial.readStringUntil('\n');
    line.trim();
    if (!line.length()) continue;
    if (line == "SCAN") scanAll();
    else Serial.printf("echo: %s\n", line.c_str());
  }
}
