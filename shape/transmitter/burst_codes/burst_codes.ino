/*
  IR LED ID transmitter: 15-bit framed codes, sent in bursts
  ----------------------------------------------------------
  Same codes as the continuous version, but each LED now sends its frame
  FRAMES_PER_BURST times, then every LED goes dark for PAUSE_MS, then the
  whole thing repeats:

      | frame x4 (30 s) |        all off (60 s)        | frame x4 | ...

  Each LED's frame:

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

  Timing: BIT_MS = 500 ms (2 bit/s): 5 samples per bit at 10 Hz, 2.5 at 5 Hz.
  Frame = 15 x 500 ms = 7.5 s. Burst = 4 frames = 30 s. Full cycle = 90 s.
  PAUSE_MS must be a whole number of frames (checked at compile time), so the
  bit and frame timing carry straight through the pause: a receiver that
  locks onto one burst is still in step for the next.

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

const uint8_t       FRAMES_PER_BURST = 4;       // full frames sent before each pause
const unsigned long PAUSE_MS         = 60000;   // all-off time between bursts

static_assert(PAUSE_MS % (BIT_MS * FRAME_BITS) == 0,
              "PAUSE_MS must be a whole number of frames (BIT_MS * FRAME_BITS)");

// ---------------- State ----------------
uint16_t payloads[NUM_LEDS];
uint16_t frames[NUM_LEDS];
uint8_t  bitIndex = 0;              // 0 = MSB (first sync bit)
uint8_t  framesSent = 0;            // frames completed in this burst
bool     paused = false;
unsigned long lastBitMs = 0;        // start time of the current bit (or of the pause)
unsigned long burstCount = 0;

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

void allOff() {
  for (uint8_t i = 0; i < NUM_LEDS; i++) digitalWrite(LED_PINS[i], LOW);
}

void startBurst() {
  paused = false;
  framesSent = 0;
  bitIndex = 0;
  writeCurrentBit();                               // first sync bit goes out now
  burstCount++;
  Serial.print(F("burst "));
  Serial.print(burstCount);
  Serial.print(F(" start at "));
  Serial.print(lastBitMs);
  Serial.println(F(" ms"));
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
  Serial.print(FRAMES_PER_BURST);
  Serial.print(F(" frames per burst, then "));
  Serial.print(PAUSE_MS / 1000);
  Serial.println(F(" s off"));

  lastBitMs = millis();
  startBurst();
}

void loop() {
  unsigned long now = millis();

  if (paused) {
    // Resume exactly PAUSE_MS after the last frame ended, so timing doesn't drift.
    if (now - lastBitMs >= PAUSE_MS) {
      lastBitMs += PAUSE_MS;
      startBurst();
    }
    return;
  }

  // Advance by exactly BIT_MS each step so timing error doesn't accumulate.
  if (now - lastBitMs >= BIT_MS) {
    lastBitMs += BIT_MS;
    bitIndex++;
    if (bitIndex >= FRAME_BITS) {                  // a full frame just finished
      bitIndex = 0;
      if (++framesSent >= FRAMES_PER_BURST) {
        allOff();
        paused = true;                             // pause starts at lastBitMs
        Serial.print(F("burst "));
        Serial.print(burstCount);
        Serial.print(F(" done at "));
        Serial.print(lastBitMs);
        Serial.print(F(" ms ("));
        Serial.print(FRAMES_PER_BURST);
        Serial.print(F(" frames sent). LEDs off, waiting "));
        Serial.print(PAUSE_MS / 1000);
        Serial.print(F(" s; next burst at "));
        Serial.print(lastBitMs + PAUSE_MS);
        Serial.println(F(" ms"));
        return;
      }
    }
    writeCurrentBit();
  }
}
