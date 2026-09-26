// encoder_serial.ino — stand-alone encoder reader for the RRV2 Plus carrier (XIAO ESP32S3).
//
// Counts both quadrature encoders in interrupts (x4 decoding) and prints the
// counts, the change since the last line and the raw level of each encoder
// pin ten times a second. Turn a wheel by hand: a working encoder shows both
// pins toggling and the count moving; a dead channel shows a pin stuck at one
// level. The motors are left in coast (all driver inputs low) so the wheels
// turn freely. Open the Serial Monitor at 115200.
//
// Pins (chassis left/right, carrier silkscreen in brackets):
//   left  encoder GPIO2 (RH1) and GPIO44 (RH2)    right encoder GPIO1 (LH1) and GPIO43 (LH2)
//   left  motor   GPIO3 / GPIO4 (AIN1/AIN2)       right motor   GPIO5 / GPIO6 (BIN1/BIN2)
//
// Serial commands: z = zero the counts, l / r = pulse that motor at 60 % for 0.5 s (wheels free!).

#define L_ENC_A 2
#define L_ENC_B 44
#define R_ENC_A 1
#define R_ENC_B 43
#define L_IN1 3
#define L_IN2 4
#define R_IN1 5
#define R_IN2 6

volatile int32_t countL = 0, countR = 0;
volatile uint8_t lastL = 0, lastR = 0;

// x4 quadrature: every edge on either pin is a step; the direction comes from the
// transition between the previous and the new 2-bit state.
const int8_t STEP[16] = {0, -1, 1, 0, 1, 0, 0, -1, -1, 0, 0, 1, 0, 1, -1, 0};

void IRAM_ATTR isrL() {
  uint8_t s = (digitalRead(L_ENC_A) << 1) | digitalRead(L_ENC_B);
  countL += STEP[(lastL << 2) | s];
  lastL = s;
}
void IRAM_ATTR isrR() {
  uint8_t s = (digitalRead(R_ENC_A) << 1) | digitalRead(R_ENC_B);
  countR += STEP[(lastR << 2) | s];
  lastR = s;
}

void coast() {
  digitalWrite(L_IN1, LOW); digitalWrite(L_IN2, LOW);
  digitalWrite(R_IN1, LOW); digitalWrite(R_IN2, LOW);
}

// PWM helpers for both Arduino-ESP32 cores: 2.x (channel API) and 3.x (pin API).
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
void pwmStart(int pin, int pct) { ledcAttach(pin, 20000, 8); ledcWrite(pin, pct * 255 / 100); }
void pwmStop(int pin) { ledcDetach(pin); pinMode(pin, OUTPUT); digitalWrite(pin, LOW); }
#else
void pwmStart(int pin, int pct) { ledcSetup(0, 20000, 8); ledcAttachPin(pin, 0); ledcWrite(0, pct * 255 / 100); }
void pwmStop(int pin) { ledcWrite(0, 0); ledcDetachPin(pin); pinMode(pin, OUTPUT); digitalWrite(pin, LOW); }
#endif

void pulse(int in1, int in2, const char *name) {
  Serial.printf("pulsing %s motor forward for 0.5 s\n", name);
  int32_t l0 = countL, r0 = countR;
  digitalWrite(in2, LOW);
  pwmStart(in1, 60);
  delay(500);
  pwmStop(in1);
  coast();
  Serial.printf("  counts moved: left %+ld right %+ld\n", (long)(countL - l0), (long)(countR - r0));
}

void setup() {
  Serial.begin(115200);
  delay(1500);
  Serial.println("\nRRV2 encoder reader");
  Serial.println("cols: left count, delta, pins A B | right count, delta, pins A B     (z = zero, l / r = pulse a motor)");
  for (int p : {L_IN1, L_IN2, R_IN1, R_IN2}) { pinMode(p, OUTPUT); digitalWrite(p, LOW); }
  for (int p : {L_ENC_A, L_ENC_B, R_ENC_A, R_ENC_B}) pinMode(p, INPUT_PULLUP);
  lastL = (digitalRead(L_ENC_A) << 1) | digitalRead(L_ENC_B);
  lastR = (digitalRead(R_ENC_A) << 1) | digitalRead(R_ENC_B);
  attachInterrupt(digitalPinToInterrupt(L_ENC_A), isrL, CHANGE);
  attachInterrupt(digitalPinToInterrupt(L_ENC_B), isrL, CHANGE);
  attachInterrupt(digitalPinToInterrupt(R_ENC_A), isrR, CHANGE);
  attachInterrupt(digitalPinToInterrupt(R_ENC_B), isrR, CHANGE);
}

void loop() {
  static int32_t prevL = 0, prevR = 0;
  static uint32_t last = 0;
  if (Serial.available()) {
    char c = Serial.read();
    if (c == 'z') { countL = countR = 0; prevL = prevR = 0; Serial.println("counts zeroed"); }
    else if (c == 'l') pulse(L_IN1, L_IN2, "left");
    else if (c == 'r') pulse(R_IN1, R_IN2, "right");
  }
  if (millis() - last >= 100) {
    last = millis();
    int32_t l = countL, r = countR;
    Serial.printf("L %7ld %+5ld  A%d B%d  |  R %7ld %+5ld  A%d B%d\n",
                  (long)l, (long)(l - prevL), digitalRead(L_ENC_A), digitalRead(L_ENC_B),
                  (long)r, (long)(r - prevR), digitalRead(R_ENC_A), digitalRead(R_ENC_B));
    prevL = l; prevR = r;
  }
}
