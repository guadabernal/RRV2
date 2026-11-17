// motor_test.ino — runs each motor of the RRV2 Plus carrier (XIAO ESP32S3) both ways in turn.
//
// LIFT THE WHEELS OFF THE GROUND FIRST: the wheels spin. Repeats left forward, left backward, right
// forward, right backward, 1 s each at 40 % with a 1 s stop between, printing each step and how far
// both encoders moved. Good: one wheel turns at a time, both ways, and only its own encoder moves,
// with opposite signs for the two directions. Which way "forward" turns varies between robots.
// Pins: DRV8410 IN/IN, left IN1/IN2 GPIO3/GPIO4 (AIN), right GPIO5/GPIO6 (BIN); encoders left
// GPIO2/GPIO44, right GPIO1/GPIO43. Serial Monitor at 115200.

const int L_IN1 = 3, L_IN2 = 4, R_IN1 = 5, R_IN2 = 6;
const int L_A = 2, L_B = 44, R_A = 1, R_B = 43;
const int DUTY = 40;   // percent

const int8_t STEP[16] = {0, -1, 1, 0, 1, 0, 0, -1, -1, 0, 0, 1, 0, 1, -1, 0};   // x4 quadrature
volatile int32_t countL = 0, countR = 0;
volatile uint8_t stateL = 0, stateR = 0;
void IRAM_ATTR isrL() { uint8_t s = (digitalRead(L_A) << 1) | digitalRead(L_B); countL += STEP[(stateL << 2) | s]; stateL = s; }
void IRAM_ATTR isrR() { uint8_t s = (digitalRead(R_A) << 1) | digitalRead(R_B); countR += STEP[(stateR << 2) | s]; stateR = s; }

// As the firmware drives it: one input held high and the inverted PWM on the other, so the bridge
// alternates drive and brake. Forward holds IN1 high, backward IN2. Both low = coast.
void motor(int in1, int in2, int pct) {
  int off = 255 - abs(pct) * 255 / 100;
  analogWrite(in1, pct == 0 ? 0 : pct > 0 ? 255 : off);
  analogWrite(in2, pct == 0 ? 0 : pct < 0 ? 255 : off);
}

void step(const char *name, int in1, int in2, int pct) {
  Serial.printf("%s motor %s\n", name, pct > 0 ? "forward" : "backward");
  int32_t l0 = countL, r0 = countR;
  motor(in1, in2, pct);
  delay(1000);
  motor(in1, in2, 0);
  delay(1000);
  Serial.printf("  encoders moved: left %+ld, right %+ld\n", (long)(countL - l0), (long)(countR - r0));
}

void setup() {
  Serial.begin(115200);
  motor(L_IN1, L_IN2, 0);
  motor(R_IN1, R_IN2, 0);
  for (int p : {L_A, L_B, R_A, R_B}) pinMode(p, INPUT);   // no pull-ups: the carrier has dividers
  stateL = (digitalRead(L_A) << 1) | digitalRead(L_B);
  stateR = (digitalRead(R_A) << 1) | digitalRead(R_B);
  attachInterrupt(digitalPinToInterrupt(L_A), isrL, CHANGE);
  attachInterrupt(digitalPinToInterrupt(L_B), isrL, CHANGE);
  attachInterrupt(digitalPinToInterrupt(R_A), isrR, CHANGE);
  attachInterrupt(digitalPinToInterrupt(R_B), isrR, CHANGE);
}

void loop() {
  step("left", L_IN1, L_IN2, DUTY);
  step("left", L_IN1, L_IN2, -DUTY);
  step("right", R_IN1, R_IN2, DUTY);
  step("right", R_IN1, R_IN2, -DUTY);
  Serial.println();
  delay(2000);
}
