/*
  IR LED ID transmitter: 15-bit framed codes
  ------------------------------------------
  Each LED repeats its own 15-bit frame forever:

      bit:   14 13 12 | 11 | 10 ............ 1 | 0
             1  1  1  | 0  |  10-bit payload   | 0
             sync     | gap|  (no "111",       | gap
                      |    |   even parity)    |

  - Sync "111" is the only place three 1s in a row ever appear, so the
    receiver can find the frame start without a shared clock.
  - The forced 0s stop the sync from merging with payload bits or with
    the next frame's sync.
  - Payloads are chosen automatically at startup: no "111", even number
    of 1s (parity), and at least MIN_DISTANCE bits different from every
    other LED's payload.
    Even-parity codes always differ by an even number of bits, so
    MIN_DISTANCE = 3 actually guarantees 4: the receiver can CORRECT any
    single misread bit and DETECT any two.

  Timing: BIT_MS = 500 ms (2.0 bit/s), which gives 2 samples per bit for
  a 5 Hz sensor. Frame = 15 x 400 ms = 6.0 s, worst-case read is ~12 s.

  Hardware: IR LED (~1.3 V forward) + series resistor from each pin to GND.
  On a 5 V board, 220 ohm gives ~17 mA. For more range, drive the LEDs
  through a transistor/MOSFET instead of straight from the pin.
*/

// ---------------- Configuration ----------------
const uint8_t LED_PINS[] = {2, 3, 4, 5, 6};
const uint8_t NUM_LEDS = sizeof(LED_PINS) / sizeof(LED_PINS[0]);

const unsigned long BIT_MS = 500;   // bit duration
const uint8_t FRAME_BITS   = 15;    // total frame length
const uint8_t PAYLOAD_BITS = 10;    // FRAME_BITS - 3 sync - 2 forced zeros
const uint8_t MIN_DISTANCE = 3;     // min Hamming distance between payloads

// ---------------- State ----------------
uint16_t payloads[NUM_LEDS];
uint16_t frames[NUM_LEDS];
uint8_t  bitIndex = 0;              // 0 = MSB (first sync bit)
unsigned long lastBitMs = 0;

// ---------------- Helpers ----------------
bool hasTripleOne(uint16_t v, uint8_t bits) {
  for (uint8_t i = 0; i + 2 < bits; i++) {
    if (((v >> i) & 0b111) == 0b111) return true;
  }
  return false;
}

uint8_t popcount16(uint16_t v) {
  uint8_t c = 0;
  while (v) { c += v & 1; v >>= 1; }
  return c;
}

uint16_t buildFrame(uint16_t payload) {
  // 111 | 0 | payload(10) | 0
  return (uint16_t)(0b111u << 12) | (uint16_t)(payload << 1);
}

void printBinary(uint16_t v, uint8_t bits) {
  for (int8_t i = bits - 1; i >= 0; i--) Serial.print((v >> i) & 1);
}

// Greedily choose NUM_LEDS valid, well-separated payloads.
uint8_t choosePayloads() {
  uint8_t chosen = 0;
  for (uint16_t p = 1; p < (1u << PAYLOAD_BITS) && chosen < NUM_LEDS; p++) {
    if (hasTripleOne(p, PAYLOAD_BITS)) continue;   // would fake a sync
    if (popcount16(p) & 1) continue;               // needs even parity
    bool ok = true;
    for (uint8_t j = 0; j < chosen; j++) {
      if (popcount16(p ^ payloads[j]) < MIN_DISTANCE) { ok = false; break; }
    }
    if (ok) payloads[chosen++] = p;
  }
  return chosen;
}

void writeCurrentBit() {
  uint8_t shift = FRAME_BITS - 1 - bitIndex;       // send MSB first
  for (uint8_t i = 0; i < NUM_LEDS; i++) {
    digitalWrite(LED_PINS[i], (frames[i] >> shift) & 1 ? HIGH : LOW);
  }
}

// ---------------- Arduino ----------------
void setup() {
  Serial.begin(115200);

  for (uint8_t i = 0; i < NUM_LEDS; i++) {
    pinMode(LED_PINS[i], OUTPUT);
    digitalWrite(LED_PINS[i], LOW);
  }

  uint8_t found = choosePayloads();
  if (found < NUM_LEDS) {
    Serial.print(F("ERROR: only found "));
    Serial.print(found);
    Serial.println(F(" codes. Lower MIN_DISTANCE or lengthen the frame."));
    while (true) {}                                // halt
  }

  Serial.println(F("LED  pin  payload     frame"));
  for (uint8_t i = 0; i < NUM_LEDS; i++) {
    frames[i] = buildFrame(payloads[i]);
    Serial.print(i);            Serial.print(F("    "));
    Serial.print(LED_PINS[i]);  Serial.print(F("    "));
    printBinary(payloads[i], PAYLOAD_BITS); Serial.print(F("  "));
    printBinary(frames[i], FRAME_BITS);
    Serial.println();
  }

  bitIndex = 0;
  writeCurrentBit();
  lastBitMs = millis();
}

void loop() {
  // Advance by exactly BIT_MS each step so timing error doesn't accumulate.
  if (millis() - lastBitMs >= BIT_MS) {
    lastBitMs += BIT_MS;
    bitIndex = (bitIndex + 1) % FRAME_BITS;
    writeCurrentBit();
  }
}
