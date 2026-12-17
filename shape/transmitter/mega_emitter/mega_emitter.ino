/*
  IR emitter driver for the vine experiments: an Arduino Mega 2560 on the PC's USB
  ---------------------------------------------------------------------------------
  The PC (rrv2/emitters/link.py, through web/server.py) says which LEDs are on and when;
  this board switches them and reports every change with its own clock, so the capture
  holds what the LEDs really did. An LED is only ever fully on or fully off.

  Two ways to wire the LEDs, chosen from the PC (no reflash):
    WS <pin> <count> [400]   a chain of WS2811F nodes (the IR_LED_Module boards: 5V / DATA / GND)
                       on one data pin. On is 255 on all three outputs of the node, off is 0:
                       the chip never dims the LED. Default: pin 6, 20 nodes, 800 kbit/s (the
                       WS2811F's rate: a bit every 1.25 us; 400 is for the slow WS2811).
    PINS <p> <p> ...   one LED per pin, HIGH = on (through a transistor for anything
                       brighter than an indicator).
  LED n is the n-th node of the chain, counted from the Mega, or the n-th pin. Up to 32.

  Power: the chain's 5 V comes from its own supply, never from the Mega. Join the supply's
  GND to a Mega GND pin. Put 330 to 470 ohm between the data pin and the first node's DATA.

  The indicator pin (13, the board's own LED) is HIGH whenever any LED is on: a visible LED
  there, in view of the phone, times a video against the capture.

  Lines, 115200 baud, each ending in a newline. From the PC: "<n> <command> [arguments]",
  answered by "<n> ok [...]" or "<n> err <why>" with the same number.
    ID                       what this is, how many LEDs, how many steps it holds, its clock
    T                        its clock now (ms), for the PC to line the two clocks up
    WS <pin> <count> [400]   see above
    PINS <p> ...             see above
    MIRROR <pin>             the indicator pin (255: none)
    SET <mask>               these LEDs on now (hex, bit n = LED n), the rest off; ends a sequence
    CLR                      forget the steps; ends a sequence, all off
    S <i> <mask> <ms>        step i of the sequence: these LEDs on for this long
    RUN <repeat> <n> <sum>   play steps 0..n-1, <repeat> times (0: until told otherwise);
                             <sum> is the 16-bit sum of (mask low word + mask high word + ms low word)
                             over the steps, so a lost or doubled step is refused
    GATE <mask>              only these LEDs may light in a sequence, from now on (hex; FFFFFFFF: all, as at power-up):
                             the LEDs of a vine that have left its tip. The sequence keeps its time
    STOP                     end the sequence, all off
  From this board, on its own:
    R rrv2-emitter <version>             once, when it starts
    E <ms> <mask> <step> <cycle>         the outputs changed (or a cycle began) at <ms> of its clock
    D <ms> <cycles>                      a sequence played all its repeats and ended

  A sequence keeps its own time: step k starts exactly the sum of the steps before it after
  the first, so the timing does not drift with how busy the board is.

  A chain is sent its state again every REFRESH_MS even when nothing changes: a chain powered
  up after the Mega, or a node that lost its state to a glitch, would otherwise keep whatever
  it woke with, and nobody sees a 940 nm LED that should be dark.

  Needs the Adafruit NeoPixel library (Arduino IDE: Tools > Manage Libraries; with PlatformIO,
  `pio run -t upload` here fetches it).
*/
#include <Adafruit_NeoPixel.h>

const char VERSION[] = "2";
const uint8_t MAX_LEDS = 32;
const uint16_t MAX_STEPS = 400;
const uint8_t NO_PIN = 255;
const uint32_t REFRESH_MS = 500;

struct Step { uint32_t mask; uint32_t ms; };
Step steps[MAX_STEPS];
bool filled[MAX_STEPS];

bool useChain = true;                 // WS2811 chain, or one pin per LED
uint8_t ledCount = 20;
uint8_t chainPin = 6;
bool chainSlow = false;               // 400 kbit/s, not 800
uint8_t pins[MAX_LEDS];
uint8_t mirrorPin = LED_BUILTIN;
Adafruit_NeoPixel chain(ledCount, chainPin, NEO_RGB + NEO_KHZ800);

uint32_t shown = 0;                   // the LEDs on now
uint32_t gate = 0xFFFFFFFFUL;         // the LEDs a sequence may light
uint32_t sentAt = 0;                  // when the chain was last sent its state
bool running = false;
uint16_t stepCount = 0, stepIndex = 0;
uint32_t repeats = 0, cycle = 0;
uint32_t stepStart = 0;               // when the current step began, by the sequence's own sum

char line[160];
uint8_t lineLength = 0;
bool lineBroken = false;              // too long: dropped up to its newline

void apply(uint32_t mask) {
  if (ledCount < 32) mask &= (1UL << ledCount) - 1;
  if (useChain) {
    for (uint8_t i = 0; i < ledCount; i++) chain.setPixelColor(i, (mask >> i) & 1 ? 0xFFFFFFUL : 0UL);
    chain.show();
    sentAt = millis();
  } else {
    for (uint8_t i = 0; i < ledCount; i++) digitalWrite(pins[i], (mask >> i) & 1 ? HIGH : LOW);
  }
  if (mirrorPin != NO_PIN) digitalWrite(mirrorPin, mask ? HIGH : LOW);
  shown = mask;
}

void report(uint32_t at) {
  Serial.print(F("E "));
  Serial.print(at);
  Serial.print(' ');
  Serial.print(shown, HEX);
  Serial.print(' ');
  Serial.print(stepIndex);
  Serial.print(' ');
  Serial.println(cycle);
}

void show(uint32_t mask, uint32_t at, bool always) {
  uint32_t before = shown;
  apply(mask);
  if (always || shown != before) report(at);
}

void endSequence() {
  running = false;
  stepIndex = 0;
  cycle = 0;
}

void startChain() {
  chain.updateType(NEO_RGB + (chainSlow ? NEO_KHZ400 : NEO_KHZ800));
  chain.updateLength(ledCount);
  chain.setPin(chainPin);
  chain.begin();
}

// ---- the PC's lines ----
char *nextWord(char *&rest) {
  while (*rest == ' ') rest++;
  if (!*rest) return NULL;
  char *start = rest;
  while (*rest && *rest != ' ') rest++;
  if (*rest) *rest++ = 0;
  return start;
}

bool parsed(char *&rest, uint32_t &value, uint8_t base) {
  char *text = nextWord(rest), *end;
  if (!text) return false;
  value = strtoul(text, &end, base);
  return *end == 0;
}

bool number(char *&rest, uint32_t &value) { return parsed(rest, value, 10); }
bool hexNumber(char *&rest, uint32_t &value) { return parsed(rest, value, 16); }

void ok(uint32_t n) {
  Serial.print(n);
  Serial.print(F(" ok"));
}

void refuse(uint32_t n, const __FlashStringHelper *why) {
  Serial.print(n);
  Serial.print(F(" err "));
  Serial.println(why);
}

void command(char *text) {
  char *rest = text;
  uint32_t n, a, b, c;
  if (!number(rest, n)) return;                     // not a line of the PC's: noise
  char *name = nextWord(rest);
  if (!name) return refuse(n, F("no command"));
  if (!strcmp(name, "ID")) {
    ok(n);
    Serial.print(F(" rrv2-emitter "));
    Serial.print(VERSION);
    Serial.print(F(" leds="));
    Serial.print(ledCount);
    Serial.print(F(" drv="));
    Serial.print(useChain ? F("ws") : F("pins"));
    Serial.print(F(" pin="));
    Serial.print(useChain ? chainPin : pins[0]);
    Serial.print(F(" steps="));
    Serial.print(MAX_STEPS);
    Serial.print(F(" ms="));
    Serial.println(millis());
  } else if (!strcmp(name, "T")) {
    uint32_t now = millis();
    ok(n);
    Serial.print(' ');
    Serial.println(now);
  } else if (!strcmp(name, "WS")) {
    if (!number(rest, a) || !number(rest, b) || a > 69 || b < 1 || b > MAX_LEDS) return refuse(n, F("WS <pin> <count 1..32> [400]"));
    c = 800;
    number(rest, c);
    if (c != 800 && c != 400) return refuse(n, F("the rate is 800 or 400"));
    endSequence();
    apply(0);
    useChain = true;
    chainPin = a;
    ledCount = b;
    chainSlow = c == 400;
    startChain();
    show(0, millis(), true);
    ok(n);
    Serial.println();
  } else if (!strcmp(name, "PINS")) {
    uint8_t count = 0, given[MAX_LEDS];
    while (number(rest, a)) {
      if (a > 69 || count == MAX_LEDS) return refuse(n, F("PINS <pin> ... (at most 32)"));
      given[count++] = a;
    }
    if (!count) return refuse(n, F("PINS <pin> ..."));
    endSequence();
    apply(0);
    useChain = false;
    ledCount = count;
    for (uint8_t i = 0; i < count; i++) {
      pins[i] = given[i];
      pinMode(pins[i], OUTPUT);
      digitalWrite(pins[i], LOW);
    }
    show(0, millis(), true);
    ok(n);
    Serial.println();
  } else if (!strcmp(name, "MIRROR")) {
    if (!number(rest, a) || (a > 69 && a != NO_PIN)) return refuse(n, F("MIRROR <pin, or 255 for none>"));
    if (mirrorPin != NO_PIN) digitalWrite(mirrorPin, LOW);
    mirrorPin = a;
    if (mirrorPin != NO_PIN) {
      pinMode(mirrorPin, OUTPUT);
      digitalWrite(mirrorPin, shown ? HIGH : LOW);
    }
    ok(n);
    Serial.println();
  } else if (!strcmp(name, "SET")) {
    if (!hexNumber(rest, a)) return refuse(n, F("SET <hex mask>"));
    endSequence();
    show(a, millis(), true);
    ok(n);
    Serial.println();
  } else if (!strcmp(name, "GATE")) {
    if (!hexNumber(rest, a)) return refuse(n, F("GATE <hex mask>"));
    gate = a;
    if (running) show(steps[stepIndex].mask & gate, millis(), false);
    ok(n);
    Serial.println();
  } else if (!strcmp(name, "CLR") || !strcmp(name, "STOP")) {
    endSequence();
    if (name[0] == 'C') {
      stepCount = 0;
      memset(filled, 0, sizeof filled);
    }
    show(0, millis(), true);
    ok(n);
    Serial.println();
  } else if (!strcmp(name, "S")) {
    if (!number(rest, a) || !hexNumber(rest, b) || !number(rest, c) || a >= MAX_STEPS || c < 1)
      return refuse(n, F("S <index> <hex mask> <ms>"));
    if (running) return refuse(n, F("a sequence is running"));
    steps[a].mask = b;
    steps[a].ms = c;
    filled[a] = true;
    ok(n);
    Serial.println();
  } else if (!strcmp(name, "RUN")) {
    if (!number(rest, a) || !number(rest, b) || !number(rest, c) || b < 1 || b > MAX_STEPS) return refuse(n, F("RUN <repeat> <steps> <sum>"));
    uint16_t sum = 0;
    for (uint16_t i = 0; i < b; i++) {
      if (!filled[i]) return refuse(n, F("a step is missing"));
      sum += (uint16_t)(steps[i].mask & 0xFFFF) + (uint16_t)(steps[i].mask >> 16) + (uint16_t)(steps[i].ms & 0xFFFF);
    }
    if (sum != (uint16_t)c) return refuse(n, F("the steps do not add up: send them again"));
    stepCount = b;
    repeats = a;
    stepIndex = 0;
    cycle = 0;
    running = true;
    stepStart = millis();
    show(steps[0].mask & gate, stepStart, true);
    ok(n);
    Serial.print(' ');
    Serial.println(stepStart);
  } else {
    refuse(n, F("unknown command"));
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(mirrorPin, OUTPUT);
  digitalWrite(mirrorPin, LOW);
  startChain();
  apply(0);
  Serial.print(F("R rrv2-emitter "));
  Serial.println(VERSION);
}

void loop() {
  while (Serial.available()) {
    char ch = Serial.read();
    if (ch == '\n' || ch == '\r') {
      line[lineLength] = 0;
      if (lineLength && !lineBroken) command(line);
      lineLength = 0;
      lineBroken = false;
    } else if (lineLength < sizeof line - 1) {
      line[lineLength++] = ch;
    } else {
      lineBroken = true;
    }
  }
  while (running && millis() - stepStart >= steps[stepIndex].ms) {
    stepStart += steps[stepIndex].ms;
    if (++stepIndex >= stepCount) {
      stepIndex = 0;
      cycle++;
      if (repeats && cycle >= repeats) {
        uint32_t cycles = cycle;
        endSequence();
        show(0, stepStart, true);
        Serial.print(F("D "));
        Serial.print(stepStart);
        Serial.print(' ');
        Serial.println(cycles);
        break;
      }
    }
    show(steps[stepIndex].mask & gate, stepStart, stepIndex == 0);
  }
  if (useChain && millis() - sentAt >= REFRESH_MS && !Serial.available()) {
    chain.show();                     // the same state again; not while a line is coming in, which it would garble
    sentAt = millis();
  }
}
