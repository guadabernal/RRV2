// bno085_serial.ino — minimal BNO085 reader over SPI for the RRV2 carrier (XIAO ESP32S3).
// No library. Resets the chip, enables the game rotation vector, prints yaw/pitch/roll
// at 115200. Wiring: SCK 13, MISO 12, MOSI 11 (board DI), CS 38, INT 39, RST 40, PS0+PS1 high.

#include <SPI.h>

const int SCK_PIN = 13, MISO_PIN = 12, MOSI_PIN = 11, CS_PIN = 38, INT_PIN = 39, RST_PIN = 40;
SPIClass spi(FSPI);
uint8_t rx[300];
uint8_t seq = 0;
bool enabled = false;

// One transfer inside an INT window: send `tx` (or nothing) while reading the chip's packet.
// Returns the received body length and the channel it came on.
int transfer(const uint8_t *tx, int txLen, uint8_t channel, int &rxChannel) {
  uint8_t header[4] = {0, 0, 0, 0};
  int txTotal = 0;
  if (txLen) { txTotal = txLen + 4; header[0] = txTotal; header[1] = txTotal >> 8; header[2] = channel; header[3] = seq++; }
  spi.beginTransaction(SPISettings(1000000, MSBFIRST, SPI_MODE3));
  digitalWrite(CS_PIN, LOW);
  uint8_t h[4];
  for (int i = 0; i < 4; i++) h[i] = spi.transfer(header[i]);
  int rxTotal = (h[0] | (h[1] << 8)) & 0x7FFF;
  rxChannel = h[2];
  if (rxTotal < 4 || rxTotal > 0x7FFE) rxTotal = 0;          // empty or garbage header
  int total = max(rxTotal, txTotal);
  for (int i = 4; i < total; i++) {
    uint8_t b = spi.transfer(i < txTotal ? tx[i - 4] : 0);
    if (i < rxTotal && i - 4 < (int)sizeof(rx)) rx[i - 4] = b;
  }
  digitalWrite(CS_PIN, HIGH);
  spi.endTransaction();
  return rxTotal ? rxTotal - 4 : 0;
}

void waitInt() { while (digitalRead(INT_PIN) == HIGH) {} }

void setup() {
  Serial.begin(115200);
  delay(1500);
  pinMode(CS_PIN, OUTPUT); digitalWrite(CS_PIN, HIGH);
  pinMode(INT_PIN, INPUT_PULLUP);
  pinMode(RST_PIN, OUTPUT);
  spi.begin(SCK_PIN, MISO_PIN, MOSI_PIN, -1);

  digitalWrite(RST_PIN, LOW); delay(15); digitalWrite(RST_PIN, HIGH);
  unsigned long t0 = millis();
  while (digitalRead(INT_PIN) == HIGH) if (millis() - t0 > 1000) { Serial.println("no INT after reset"); while (true) {} }
  Serial.printf("INT after %lu ms\n", millis() - t0);
}

void loop() {
  waitInt();
  int channel;
  int n = transfer(nullptr, 0, 0, channel);
  if (n == 0) return;
  if (channel == 0) Serial.printf("advertisement %d bytes\n", n);
  if (channel == 1 && rx[0] == 0x01 && !enabled) {
    Serial.println("reset complete; enabling game rotation vector at 100 Hz");
    uint8_t setFeature[17] = {0xFD, 0x08, 0, 0, 0, 0x10, 0x27, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0};   // 0x2710 = 10000 us
    waitInt();
    transfer(setFeature, sizeof(setFeature), 2, channel);
    enabled = true;
  }
  if (channel == 3) {
    for (int i = 0; i < n;) {
      if (rx[i] == 0xFB) { i += 5; continue; }                   // timestamp
      if (rx[i] == 0x08 && i + 12 <= n) {                        // game rotation vector, Q14
        float qi = (int16_t)(rx[i + 4] | rx[i + 5] << 8) / 16384.0f;
        float qj = (int16_t)(rx[i + 6] | rx[i + 7] << 8) / 16384.0f;
        float qk = (int16_t)(rx[i + 8] | rx[i + 9] << 8) / 16384.0f;
        float qw = (int16_t)(rx[i + 10] | rx[i + 11] << 8) / 16384.0f;
        float yaw = atan2f(2 * (qw * qk + qi * qj), 1 - 2 * (qj * qj + qk * qk)) * 57.2958f;
        float pitch = asinf(constrain(2 * (qw * qj - qk * qi), -1.0f, 1.0f)) * 57.2958f;
        float roll = atan2f(2 * (qw * qi + qj * qk), 1 - 2 * (qi * qi + qj * qj)) * 57.2958f;
        Serial.printf("yaw %+7.1f  pitch %+6.1f  roll %+7.1f\n", yaw, pitch, roll);
        i += 12; continue;
      }
      break;
    }
  }
}
