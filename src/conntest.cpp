// Connection test: proves the USB flash path, serial in both directions, and
// that the two sense-board I2C lines are alive. Read-only: no sensor init, no
// motors. `pio run -e conntest -t upload`, then a serial monitor at 115200.
// Type SCAN to rescan; anything else is echoed back.
#include <Arduino.h>
#include <Wire.h>
#include <SPI.h>

static const int LINE1_SDA = 8,  LINE1_SCL = 7;   // sense-board I2C Line 1: ToF sensors
static const int LINE2_SDA = 41, LINE2_SCL = 42;  // sense-board I2C Line 2: WT901 IMU
static const int LED = 21;                        // XIAO user LED, active low
// SPI PLUS 1 connector (carrier labels): GPIO13 SCL/SCK/RX, GPIO12 SDA/MISO/TX,
// GPIO11 ADDR/MOSI, GPIO38 CS, GPIO39 INT, GPIO40 RST. Note SCK/MISO are swapped
// relative to the ESP32-S3's native SPI2 pins; the GPIO matrix handles that.
static const int SPI_SCK = 13, SPI_MISO = 12, SPI_MOSI = 11;
static const int BNO_CS = 38, BNO_INT = 39, BNO_RST = 40;
static SPIClass spiPlus(FSPI);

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

static void spiIdle(bool idleLow[3]) {
  Serial.print("SPI PLUS 1 idle levels (floating/with pull-up):");
  const int pins[] = {13, 12, 11, 38, 39, 40};
  for (int k = 0; k < 6; ++k) {
    int p = pins[k];
    pinMode(p, INPUT); delay(1); int f = digitalRead(p);
    pinMode(p, INPUT_PULLUP); delay(1); int u = digitalRead(p);
    Serial.printf(" GPIO%d=%d/%d", p, f, u);
    if (k >= 3) idleLow[k - 3] = (u == 0);
  }
  Serial.println("   (a powered BNO085 holds INT low until its first packet is read)");
}

// Reset the sensor, wait for INT, read one SHTP header over SPI mode 3.
static bool bnoProbe(int cs, int intPin, int rst) {
  pinMode(intPin, INPUT_PULLUP);
  pinMode(cs, OUTPUT); digitalWrite(cs, HIGH);
  pinMode(rst, OUTPUT); digitalWrite(rst, LOW); delay(10); digitalWrite(rst, HIGH);
  uint32_t t0 = millis(); bool gotInt = false;
  while (millis() - t0 < 2000) { if (digitalRead(intPin) == LOW) { gotInt = true; break; } delay(1); }
  uint32_t dt = millis() - t0;
  spiPlus.beginTransaction(SPISettings(1000000, MSBFIRST, SPI_MODE3));
  digitalWrite(cs, LOW); delayMicroseconds(5);
  uint8_t h[4]; for (int i = 0; i < 4; ++i) h[i] = spiPlus.transfer(0x00);
  digitalWrite(cs, HIGH); spiPlus.endTransaction();
  uint16_t len = (h[0] | (h[1] << 8)) & 0x7FFF;
  bool ok = gotInt && len >= 4 && len <= 1024 && h[2] <= 5;
  Serial.printf("  CS=%d INT=%d RST=%d: INT %s after %lu ms, header %02X %02X %02X %02X (len %u ch %u) -> %s\n",
                cs, intPin, rst, gotInt ? "went LOW" : "never low", (unsigned long)dt,
                h[0], h[1], h[2], h[3], len, h[2], ok ? "BNO085 RESPONDED" : "no");
  pinMode(cs, INPUT_PULLUP); pinMode(rst, INPUT_PULLUP);
  return ok;
}

static bool shtpHeader(uint8_t addr, uint8_t h[4], int extra = 0) {
  int n = Wire1.requestFrom((int)addr, 4 + extra);
  if (n < 4) return false;
  for (int i = 0; i < 4; ++i) h[i] = Wire1.read();
  while (Wire1.available()) Wire1.read();
  return true;
}

// In I2C mode: sample INT with data pending, drain everything, sample INT again,
// pulse RST and see whether the advertisement (len 276 ch 0 seq 0) comes back.
static void bnoI2cCheck(uint8_t addr) {
  Wire1.end(); Wire1.begin(12, 13, 100000); Wire1.setTimeOut(50);
  pinMode(BNO_INT, INPUT_PULLUP);
  pinMode(BNO_RST, OUTPUT); digitalWrite(BNO_RST, HIGH);
  uint8_t h[4];
  if (!shtpHeader(addr, h)) { Serial.println("  I2C header read failed"); return; }
  uint16_t len = (h[0] | (h[1] << 8)) & 0x7FFF;
  Serial.printf("  pending packet: %02X %02X %02X %02X (len %u ch %u seq %u), INT=%d while pending\n",
                h[0], h[1], h[2], h[3], len, h[2], h[3], digitalRead(BNO_INT));
  int reads = 0, packets = 0;
  for (; reads < 12; ++reads) {           // drain: each I2C read returns a fresh header + up to 124 bytes
    if (!shtpHeader(addr, h, 124)) break;
    uint16_t l = (h[0] | (h[1] << 8)) & 0x7FFF;
    if (l == 0) break;
    if (!(h[1] & 0x80)) ++packets;         // continuation bit clear = start of a packet
    delay(5);
  }
  Serial.printf("  drained %d packet(s) in %d reads, INT=%d after drain\n", packets, reads, digitalRead(BNO_INT));
  digitalWrite(BNO_RST, LOW); delay(10); digitalWrite(BNO_RST, HIGH);
  uint32_t t0 = millis(); long lowAt = -1;
  while (millis() - t0 < 1000) { if (digitalRead(BNO_INT) == LOW) { lowAt = millis() - t0; break; } delay(1); }
  if (lowAt < 0) delay(300);
  bool got = shtpHeader(addr, h);
  len = got ? ((h[0] | (h[1] << 8)) & 0x7FFF) : 0;
  bool advert = got && len == 276 && h[2] == 0 && h[3] == 0;
  Serial.printf("  after RST pulse: header %02X %02X %02X %02X -> %s; INT %s\n", h[0], h[1], h[2], h[3],
                advert ? "advertisement is back, RST line WORKS" : "no fresh advertisement, RST line NOT reaching the chip",
                lowAt >= 0 ? "went LOW (INT line works)" : "never went LOW (INT line NOT reaching the chip)");
  pinMode(BNO_RST, INPUT_PULLUP);
}

// BNO085 with PS1 low and PS0 high runs UART-RVC: 19-byte frames (0xAA 0xAA ...)
// at 115200 baud, 100 Hz, on its TX pin = the SDA/MISO pad (GPIO12). If we see
// them, exactly one of the PS jumpers is bridged.
static void uartRvcProbe() {
  spiPlus.end();
  Serial1.begin(115200, SERIAL_8N1, 12, -1);
  uint32_t t0 = millis(); int bytes = 0, frames = 0; uint8_t prev = 0;
  while (millis() - t0 < 1000) {
    while (Serial1.available()) { uint8_t b = Serial1.read(); ++bytes; if (prev == 0xAA && b == 0xAA) ++frames; prev = b; }
  }
  Serial1.end();
  Serial.printf("UART-RVC listen on GPIO12 @115200 for 1 s: %d bytes, %d 0xAAAA headers -> %s\n", bytes, frames,
                frames > 20 ? "BNO085 IS IN UART-RVC MODE (PS0 high, PS1 low): bridge PS1 too" : bytes > 50 ? "traffic but not RVC frames (plain UART mode? PS1 high, PS0 low)" : "silent");
}

static void spiProbe() {
  bool idleLow[3] = {false, false, false};
  spiIdle(idleLow);
  Serial.println("BNO085 SPI probe (SCK=13 MISO=12 MOSI=11 CS=38 INT=39 RST=40):");
  spiPlus.begin(SPI_SCK, SPI_MISO, SPI_MOSI, -1);
  bool ok = bnoProbe(BNO_CS, BNO_INT, BNO_RST);
  spiPlus.end();
  if (ok) return;
  // Fallback: with PS0/PS1 low the BNO085 boots in I2C mode and answers at 0x4A
  // (ADDR low) or 0x4B (ADDR high) on the same SCL/SDA pins. Finding it there
  // proves power and wiring and means only the PS jumpers are wrong for SPI.
  pinMode(BNO_CS, OUTPUT); digitalWrite(BNO_CS, HIGH);
  pinMode(BNO_RST, OUTPUT); digitalWrite(BNO_RST, LOW); delay(10); digitalWrite(BNO_RST, HIGH); delay(300);
  pinMode(BNO_INT, INPUT_PULLUP);
  Serial.printf("  I2C-mode check: INT (GPIO39) reads %d 300 ms after reset\n", digitalRead(BNO_INT));
  Wire1.end(); Wire1.begin(12, 13, 100000); Wire1.setTimeOut(20);
  scan(Wire1, "BNO085 as I2C (SDA=12 SCL=13)", 12, 13);
  if (probe(Wire1, 0x4B)) bnoI2cCheck(0x4B);
  else if (probe(Wire1, 0x4A)) bnoI2cCheck(0x4A);
  Wire1.end(); Wire1.begin(13, 12, 100000); Wire1.setTimeOut(20);
  scan(Wire1, "BNO085 as I2C swapped (SDA=13 SCL=12)", 13, 12);
  Wire1.end(); Wire1.begin(LINE2_SDA, LINE2_SCL, 100000); Wire1.setTimeOut(20);
  pinMode(BNO_CS, INPUT_PULLUP); pinMode(BNO_RST, INPUT_PULLUP);
  Serial.println("  (no SPI response; if nothing shows on I2C either, the sensor has no power or is not on this connector)");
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
  spiProbe();
  Serial.println("heartbeat every 1 s; SCAN rescans I2C, SPI reprobes the BNO085, anything else echoes");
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
    else if (line == "SPI") spiProbe();
    else if (line == "UARTRVC") uartRvcProbe();
    else Serial.printf("echo: %s\n", line.c_str());
  }
}
