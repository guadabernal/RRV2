// encoder_serial.ino — wheel encoder reader for the RRV2 Plus carrier (XIAO ESP32S3).
//
// Counts both quadrature encoders in interrupts and prints the two counts ten times a second.
// Turn a wheel by hand: its count should run up one way and down the other, about 3100 counts per
// wheel turn. A count that stays put or only flickers by one or two has a dead encoder channel.
// The motor driver inputs (GPIO3-6) are held low, so the wheels coast and turn freely.
// Pins: left encoder GPIO2/GPIO44 (carrier RH1/RH2), right GPIO1/GPIO43 (LH1/LH2), no pull-ups
// (the carrier has dividers on these lines). Serial Monitor at 115200.

const int L_A = 2, L_B = 44, R_A = 1, R_B = 43;

// x4 decoding: the previous and the new A/B state together give the step (-1, 0 or +1).
const int8_t STEP[16] = {0, -1, 1, 0, 1, 0, 0, -1, -1, 0, 0, 1, 0, 1, -1, 0};
volatile int32_t countL = 0, countR = 0;
volatile uint8_t stateL = 0, stateR = 0;

void IRAM_ATTR isrL() {
  uint8_t s = (digitalRead(L_A) << 1) | digitalRead(L_B);
  countL += STEP[(stateL << 2) | s];
  stateL = s;
}

void IRAM_ATTR isrR() {
  uint8_t s = (digitalRead(R_A) << 1) | digitalRead(R_B);
  countR += STEP[(stateR << 2) | s];
  stateR = s;
}

void setup() {
  Serial.begin(115200);
  for (int p : {3, 4, 5, 6}) { pinMode(p, OUTPUT); digitalWrite(p, LOW); }
  for (int p : {L_A, L_B, R_A, R_B}) pinMode(p, INPUT);
  stateL = (digitalRead(L_A) << 1) | digitalRead(L_B);
  stateR = (digitalRead(R_A) << 1) | digitalRead(R_B);
  attachInterrupt(digitalPinToInterrupt(L_A), isrL, CHANGE);
  attachInterrupt(digitalPinToInterrupt(L_B), isrL, CHANGE);
  attachInterrupt(digitalPinToInterrupt(R_A), isrR, CHANGE);
  attachInterrupt(digitalPinToInterrupt(R_B), isrR, CHANGE);
}

void loop() {
  Serial.printf("left %8ld   right %8ld\n", (long)countL, (long)countR);
  delay(100);
}
