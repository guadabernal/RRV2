// Bare-metal bring-up console for the RRV2 carrier (XIAO ESP32S3 Plus):
// interactive motor ramp with breakaway + encoder-direction check, I2C bus
// scan with idle-level check, and a VL53L8CX/VL53L5CX device-id probe.
// No wire protocol, no libraries beyond Wire. Build + flash with
//   pio run -e bringup -t upload      (monitor at 115200)
// Originally ~/dev/newBoardTest/src/main.cpp (2026-07-30); moved into RRV2
// 2026-09-15 as a second PlatformIO env so it stays buildable.

#include <Arduino.h>
#include <Wire.h>

#ifndef LED_BUILTIN
#define LED_BUILTIN 21
#endif

// Sensor I2C bus ("I2C Line 1" on the sense board)
constexpr uint8_t PIN_I2C_SDA = 8;
constexpr uint8_t PIN_I2C_SCL = 7;
constexpr uint8_t VL53L8CX_ADDR = 0x29;  // 7-bit (0x52 8-bit)

// DRV8410 IN/IN control per bridge: xIN2 low + PWM on xIN1 = forward (coast
// decay); xIN2 high + inverted PWM on xIN1 = reverse (brake decay).
constexpr uint8_t PIN_R_PWM = D2;    // RIN1 / AIN1
constexpr uint8_t PIN_R_DIR = D3;    // RIN2 / AIN2
constexpr uint8_t PIN_L_PWM = D4;    // LIN1 / BIN1
constexpr uint8_t PIN_L_DIR = D5;    // LIN2 / BIN2
constexpr uint8_t PIN_R_ENC_A = D1;  // RH1
constexpr uint8_t PIN_R_ENC_B = D7;  // RH2
constexpr uint8_t PIN_L_ENC_A = D0;  // LH1
constexpr uint8_t PIN_L_ENC_B = D6;  // LH2

constexpr uint8_t CH_R = 0, CH_L = 1;
constexpr uint32_t PWM_FREQ = 20000;
constexpr uint8_t PWM_RES = 10;
constexpr uint32_t PWM_MAX = (1u << PWM_RES) - 1;
constexpr int TEST_MAX_PCT = 50;

struct Encoder {
  uint8_t pinA, pinB;
  volatile int32_t count;
  volatile uint8_t prev;
};
Encoder encR = {PIN_R_ENC_A, PIN_R_ENC_B, 0, 0};
Encoder encL = {PIN_L_ENC_A, PIN_L_ENC_B, 0, 0};

static const int8_t QDEC[16] = {0, -1, 1, 0, 1, 0, 0, -1,
                                -1, 0, 0, 1, 0, 1, -1, 0};

volatile uint32_t pinEdges[4] = {0, 0, 0, 0};  // LA, LB, RA, RB

void IRAM_ATTR encUpdate(Encoder *e) {
  uint8_t st = (uint8_t)((digitalRead(e->pinA) << 1) | digitalRead(e->pinB));
  e->count += QDEC[(e->prev << 2) | st];
  e->prev = st;
}
void IRAM_ATTR isrLA() { pinEdges[0]++; encUpdate(&encL); }
void IRAM_ATTR isrLB() { pinEdges[1]++; encUpdate(&encL); }
void IRAM_ATTR isrRA() { pinEdges[2]++; encUpdate(&encR); }
void IRAM_ATTR isrRB() { pinEdges[3]++; encUpdate(&encR); }

int32_t readCount(Encoder &e) {
  noInterrupts();
  int32_t c = e.count;
  interrupts();
  return c;
}

// pct: -100..100, 0 = coast
void setMotor(bool left, int pct) {
  pct = constrain(pct, -100, 100);
  uint8_t ch = left ? CH_L : CH_R;
  uint8_t dirPin = left ? PIN_L_DIR : PIN_R_DIR;
  uint32_t duty = (uint32_t)abs(pct) * PWM_MAX / 100;
  if (pct >= 0) {
    digitalWrite(dirPin, LOW);
    ledcWrite(ch, duty);
  } else {
    digitalWrite(dirPin, HIGH);
    ledcWrite(ch, PWM_MAX - duty);
  }
}

void runTest(bool left) {
  const char *name = left ? "LEFT" : "RIGHT";
  Encoder &enc = left ? encL : encR;
  int32_t total[2] = {0, 0};

  for (int d = 0; d < 2; d++) {
    int sign = (d == 0) ? 1 : -1;
    Serial.printf("\n[%s] %s ramp 0->%d%%\n", name,
                  sign > 0 ? "FORWARD" : "REVERSE", TEST_MAX_PCT);
    int32_t start = readCount(enc);
    int breakaway = -1;
    for (int pct = 0; pct <= TEST_MAX_PCT; pct += 2) {
      setMotor(left, sign * pct);
      delay(100);
      if (breakaway < 0 && abs(readCount(enc) - start) > 5) {
        breakaway = pct;
        Serial.printf("[%s] breakaway at %d%% duty\n", name, pct);
      }
    }
    Serial.printf("[%s] holding %d%%\n", name, TEST_MAX_PCT);
    int32_t last = readCount(enc);
    for (int i = 0; i < 4; i++) {
      delay(500);
      int32_t now = readCount(enc);
      Serial.printf("[%s] enc %ld (%ld counts/s)\n", name, (long)now,
                    (long)((now - last) * 2));
      last = now;
    }
    for (int pct = TEST_MAX_PCT; pct >= 0; pct -= 5) {
      setMotor(left, sign * pct);
      delay(60);
    }
    setMotor(left, 0);
    delay(500);
    total[d] = readCount(enc) - start;
    Serial.printf("[%s] %s total: %ld counts%s\n", name,
                  sign > 0 ? "forward" : "reverse", (long)total[d],
                  breakaway < 0 ? " (NO MOTION DETECTED)" : "");
  }

  Serial.printf("\n[%s] summary: fwd %ld, rev %ld -> ", name, (long)total[0],
                (long)total[1]);
  if (abs(total[0]) < 10 && abs(total[1]) < 10)
    Serial.println("no encoder movement: motor stalled, unpowered, or encoder not wired");
  else if ((total[0] > 0) != (total[1] > 0))
    Serial.println("direction reverses correctly, encoder OK");
  else
    Serial.println("PROBLEM: same count direction both ways, check encoder wiring");
}

// VL53L8CX uses 16-bit big-endian register addresses
bool vlWrByte(uint16_t reg, uint8_t val) {
  Wire.beginTransmission(VL53L8CX_ADDR);
  Wire.write(reg >> 8);
  Wire.write(reg & 0xFF);
  Wire.write(val);
  return Wire.endTransmission() == 0;
}

int vlRdByte(uint16_t reg) {
  Wire.beginTransmission(VL53L8CX_ADDR);
  Wire.write(reg >> 8);
  Wire.write(reg & 0xFF);
  if (Wire.endTransmission(false) != 0) return -1;
  if (Wire.requestFrom(VL53L8CX_ADDR, (uint8_t)1) != 1) return -1;
  return Wire.read();
}

int scanBus() {
  int found = 0;
  for (uint8_t a = 0x08; a <= 0x77; a++) {
    Wire.beginTransmission(a);
    if (Wire.endTransmission() == 0) {
      Serial.printf("  device ACK at 0x%02X\n", a);
      found++;
    }
  }
  return found;
}

void i2cScan() {
  Wire.end();
  pinMode(PIN_I2C_SDA, INPUT);
  pinMode(PIN_I2C_SCL, INPUT);
  delayMicroseconds(200);
  Serial.printf("idle levels (no pulls): GPIO%d=%d GPIO%d=%d  (both should be "
                "1 if bus is powered+pulled up)\n",
                PIN_I2C_SDA, digitalRead(PIN_I2C_SDA), PIN_I2C_SCL,
                digitalRead(PIN_I2C_SCL));
  const struct { uint8_t sda, scl; uint32_t hz; } cfgs[] = {
      {PIN_I2C_SDA, PIN_I2C_SCL, 400000},
      {PIN_I2C_SDA, PIN_I2C_SCL, 100000},
      {PIN_I2C_SCL, PIN_I2C_SDA, 400000},
      {PIN_I2C_SCL, PIN_I2C_SDA, 100000},
  };
  for (auto &c : cfgs) {
    Wire.begin(c.sda, c.scl, c.hz);
    Serial.printf("scan SDA=%d SCL=%d @%lukHz: ", c.sda, c.scl,
                  (unsigned long)(c.hz / 1000));
    int n = scanBus();
    Serial.printf("%d found\n", n);
    Wire.end();
  }
  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL, 400000);
}

void vl53Check() {
  // ST ULD is_alive sequence: select bank 0, read ID regs, restore bank 2
  if (!vlWrByte(0x7FFF, 0x00)) {
    Serial.println("VL53L8CX: no ACK on write (not on bus?)");
    return;
  }
  int dev = vlRdByte(0x0000);
  int rev = vlRdByte(0x0001);
  vlWrByte(0x7FFF, 0x02);
  const char *verdict = (dev == 0xF0 && rev == 0x02)   ? "VL53L5CX CONFIRMED"
                        : (dev == 0xF0 && rev == 0x0C) ? "VL53L8CX CONFIRMED"
                                                       : "unexpected (wrong/absent chip)";
  Serial.printf("ToF: device_id=0x%02X revision_id=0x%02X -> %s\n", dev, rev,
                verdict);
}

bool selLeft = true;
int speedPct = 30;
int cmd[2] = {0, 0};  // [0]=right, [1]=left
uint32_t lastStatus = 0, lastBlink = 0;

void printHelp() {
  Serial.println("\ncommands: l/r select motor | 0-9 speed (x10%) | f fwd | "
                 "b rev | s stop | x stop both | t test | e counts | p pins | "
                 "d pull-test | i i2c scan | v vl53 id | ? help");
}

void setup() {
  Serial.begin(115200);
  pinMode(LED_BUILTIN, OUTPUT);
  digitalWrite(LED_BUILTIN, HIGH);

  pinMode(PIN_R_DIR, OUTPUT);
  digitalWrite(PIN_R_DIR, LOW);
  pinMode(PIN_L_DIR, OUTPUT);
  digitalWrite(PIN_L_DIR, LOW);
  ledcSetup(CH_R, PWM_FREQ, PWM_RES);
  ledcAttachPin(PIN_R_PWM, CH_R);
  ledcWrite(CH_R, 0);
  ledcSetup(CH_L, PWM_FREQ, PWM_RES);
  ledcAttachPin(PIN_L_PWM, CH_L);
  ledcWrite(CH_L, 0);

  // board has 50k series + 100k pulldown dividers on the encoder lines;
  // internal pulls would corrupt the divider's logic levels
  pinMode(PIN_R_ENC_A, INPUT);
  pinMode(PIN_R_ENC_B, INPUT);
  pinMode(PIN_L_ENC_A, INPUT);
  pinMode(PIN_L_ENC_B, INPUT);
  encR.prev = (digitalRead(PIN_R_ENC_A) << 1) | digitalRead(PIN_R_ENC_B);
  encL.prev = (digitalRead(PIN_L_ENC_A) << 1) | digitalRead(PIN_L_ENC_B);
  attachInterrupt(digitalPinToInterrupt(PIN_R_ENC_A), isrRA, CHANGE);
  attachInterrupt(digitalPinToInterrupt(PIN_R_ENC_B), isrRB, CHANGE);
  attachInterrupt(digitalPinToInterrupt(PIN_L_ENC_A), isrLA, CHANGE);
  attachInterrupt(digitalPinToInterrupt(PIN_L_ENC_B), isrLB, CHANGE);

  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL, 400000);

  delay(2000);
  Serial.println("\n=== Board bring-up: motors + sensors ===");
  Serial.println("LEFT:  PWM=D4(BIN1) DIR=D5(BIN2), enc D0/D6");
  Serial.println("RIGHT: PWM=D2(AIN1) DIR=D3(AIN2), enc D1/D7");
  Serial.printf("I2C:   SDA=GPIO%d SCL=GPIO%d\n", PIN_I2C_SDA, PIN_I2C_SCL);
  printHelp();
  Serial.println("\nready for commands (motors spin only on command)");
}

void loop() {
  while (Serial.available()) {
    char c = Serial.read();
    int idx = selLeft ? 1 : 0;
    switch (c) {
      case 'l':
        selLeft = true;
        Serial.println("selected LEFT");
        break;
      case 'r':
        selLeft = false;
        Serial.println("selected RIGHT");
        break;
      case 'f':
        cmd[idx] = speedPct;
        setMotor(selLeft, speedPct);
        Serial.printf("%s fwd %d%%\n", selLeft ? "LEFT" : "RIGHT", speedPct);
        break;
      case 'b':
        cmd[idx] = -speedPct;
        setMotor(selLeft, -speedPct);
        Serial.printf("%s rev %d%%\n", selLeft ? "LEFT" : "RIGHT", speedPct);
        break;
      case 's':
        cmd[idx] = 0;
        setMotor(selLeft, 0);
        Serial.printf("%s stop\n", selLeft ? "LEFT" : "RIGHT");
        break;
      case 'x':
        cmd[0] = cmd[1] = 0;
        setMotor(false, 0);
        setMotor(true, 0);
        Serial.println("all stop");
        break;
      case 't':
        runTest(selLeft);
        break;
      case 'e':
        Serial.printf("enc L=%ld R=%ld\n", (long)readCount(encL),
                      (long)readCount(encR));
        break;
      case 'd': {
        static const struct { const char *name; uint8_t pin; } encPins[4] = {
            {"LA(D0)", PIN_L_ENC_A}, {"LB(D6)", PIN_L_ENC_B},
            {"RA(D1)", PIN_R_ENC_A}, {"RB(D7)", PIN_R_ENC_B}};
        Serial.println("pull-test (weak pullup vs pulldown):");
        for (auto &ep : encPins) {
          pinMode(ep.pin, INPUT_PULLUP);
          delayMicroseconds(100);
          int up = digitalRead(ep.pin);
          pinMode(ep.pin, INPUT_PULLDOWN);
          delayMicroseconds(100);
          int down = digitalRead(ep.pin);
          pinMode(ep.pin, INPUT);
          const char *verdict = (up && !down) ? "FLOATING (no drive)"
                                : (up && down) ? "driven HIGH externally"
                                : (!up && !down) ? "driven LOW externally"
                                                 : "toggling";
          Serial.printf("  %s: up=%d down=%d -> %s\n", ep.name, up, down, verdict);
        }
        break;
      }
      case 'p':
        Serial.printf("pins LA(D0)=%d LB(D6)=%d RA(D1)=%d RB(D7)=%d | edges "
                      "LA=%lu LB=%lu RA=%lu RB=%lu\n",
                      digitalRead(PIN_L_ENC_A), digitalRead(PIN_L_ENC_B),
                      digitalRead(PIN_R_ENC_A), digitalRead(PIN_R_ENC_B),
                      (unsigned long)pinEdges[0], (unsigned long)pinEdges[1],
                      (unsigned long)pinEdges[2], (unsigned long)pinEdges[3]);
        break;
      case 'i':
        i2cScan();
        break;
      case 'v':
        vl53Check();
        break;
      case '?':
        printHelp();
        break;
      case '\n':
      case '\r':
        break;
      default:
        if (c >= '0' && c <= '9') {
          speedPct = (c - '0') * 10;
          Serial.printf("speed %d%%\n", speedPct);
          if (cmd[idx] != 0) {
            cmd[idx] = (cmd[idx] > 0 ? 1 : -1) * speedPct;
            setMotor(selLeft, cmd[idx]);
          }
        }
    }
  }

  uint32_t now = millis();
  if ((cmd[0] || cmd[1]) && now - lastStatus >= 500) {
    lastStatus = now;
    Serial.printf("enc L=%ld R=%ld\n", (long)readCount(encL),
                  (long)readCount(encR));
  }
  if (now - lastBlink >= 500) {
    lastBlink = now;
    digitalWrite(LED_BUILTIN, !digitalRead(LED_BUILTIN));
  }
}
