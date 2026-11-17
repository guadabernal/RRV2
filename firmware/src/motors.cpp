// DRV8410 dual H-bridge (IN/IN per bridge), two quadrature encoders and a per-wheel
// speed loop. A 10 ms timer task coasts the motors when a lease ends, even if the
// main loop stalls.
#include <Arduino.h>
#include <esp_timer.h>
#include "config.h"
#include "motors.h"

namespace motors {
namespace {
enum Channel { CH_R_IN1, CH_R_IN2, CH_L_IN1, CH_L_IN2 };
constexpr int PWM_HZ = 20000, PWM_BITS = 10;
constexpr uint32_t PWM_MAX = (1u << PWM_BITS) - 1;

struct Encoder {
  uint8_t pinA, pinB;
  volatile int32_t count;
  volatile uint8_t prev;
};
Encoder encR = {PIN_R_ENC_A, PIN_R_ENC_B, 0, 0};
Encoder encL = {PIN_L_ENC_A, PIN_L_ENC_B, 0, 0};
const int8_t QDEC[16] = {0, -1, 1, 0, 1, 0, 0, -1, -1, 0, 0, 1, 0, 1, -1, 0};

void IRAM_ATTR encUpdate(Encoder *e) {
  uint8_t state = uint8_t((digitalRead(e->pinA) << 1) | digitalRead(e->pinB));
  e->count += QDEC[(e->prev << 2) | state];
  e->prev = state;
}
void IRAM_ATTR isrEncL() { encUpdate(&encL); }
void IRAM_ATTR isrEncR() { encUpdate(&encR); }

SemaphoreHandle_t mutex;
esp_timer_handle_t timer;
uint32_t stopAt = 0;   // 0: no lease running
volatile int8_t pct[2] = {0, 0};   // [0] right, [1] left

// Speed loop state, indexed like pct. The config arrays are [0] left, [1] right.
wire::SpeedConfig config;
bool speedMode = false, faultLogged[2] = {false, false};
volatile bool fault[2] = {false, false};
int16_t targetCps[2] = {0, 0};
float measured[2] = {0, 0}, integral[2] = {0, 0};
int32_t lastCount[2] = {0, 0};
uint32_t opposedMs[2] = {0, 0};

// Caller holds the mutex. 0 coasts. Slow decay both ways: the driving pin stays
// high and the other carries the inverted PWM, so |percent| is the same torque
// forward and reverse. ledcWrite(PWM_MAX) is a true constant high on this core.
void setMotor(bool left, int percent) {
  if (!RRV2_HAS_MOTORS) return;
  percent = constrain(percent, -100, 100);
  const uint8_t in1 = left ? CH_L_IN1 : CH_R_IN1, in2 = left ? CH_L_IN2 : CH_R_IN2;
  const uint32_t duty = uint32_t(abs(percent)) * PWM_MAX / 100;
  if (percent == 0) { ledcWrite(in1, 0); ledcWrite(in2, 0); }
  else if (percent > 0) { ledcWrite(in1, PWM_MAX); ledcWrite(in2, PWM_MAX - duty); }
  else { ledcWrite(in2, PWM_MAX); ledcWrite(in1, PWM_MAX - duty); }
  pct[left ? 1 : 0] = percent;
}

int32_t read(Encoder &e) {
  noInterrupts();
  const int32_t count = e.count;
  interrupts();
  return count;
}

void halt() {
  stopAt = 0; speedMode = false;
  targetCps[0] = targetCps[1] = 0;
  setMotor(true, 0); setMotor(false, 0);
}

// pwm = kff*target + kp*error + ki*integral at 100 Hz, with anti-windup. A wheel that
// keeps moving against its command has a wrong sign in its profile: stop it, not chase it.
void speedStep() {
  for (int i = 0; i < 2; ++i) {
    const int32_t count = read(i == 1 ? encL : encR);
    const int32_t delta = count - lastCount[i];
    lastCount[i] = count;
    const int side = i == 1 ? 0 : 1;
    measured[i] = 0.7f * measured[i] + 0.3f * config.encSign[side] * delta * 100.0f;
    if (!speedMode) { integral[i] = 0; opposedMs[i] = 0; continue; }
    const float target = targetCps[i];
    if (fabsf(target) < 20) { integral[i] = 0; opposedMs[i] = 0; setMotor(i == 1, 0); continue; }
    if (fault[i]) { setMotor(i == 1, 0); continue; }
    const float error = target - measured[i], direction = target > 0 ? 1.0f : -1.0f;
    float output = config.kff * target + config.kp * error + config.ki * integral[i];
    const bool ceiling = output * direction > 100 && error * direction > 0;
    const bool floorHeld = config.minPwm && output * direction < config.minPwm && error * direction < 0;
    if (!ceiling && !floorHeld) {
      integral[i] += error * 0.01f;
      const float limit = 60.0f / (config.ki > 0 ? config.ki : 1);
      integral[i] = constrain(integral[i], -limit, limit);
      output = config.kff * target + config.kp * error + config.ki * integral[i];
    }
    // The floor follows the target's direction; a wheel is never driven against its target.
    if (output * direction < 0) output = 0;
    else if (config.minPwm && output * direction < config.minPwm) output = direction * config.minPwm;
    output = constrain(output, -100.0f, 100.0f);
    if (measured[i] * target < 0 && fabsf(measured[i]) > 0.2f * fabsf(target)) {
      opposedMs[i] += 10;
      if (opposedMs[i] >= 300) { fault[i] = true; setMotor(i == 1, 0); continue; }
    } else opposedMs[i] = 0;
    setMotor(i == 1, int(lroundf(config.motorSign[side] * output)));
  }
}

void tick(void *) {
  xSemaphoreTake(mutex, portMAX_DELAY);
  if (stopAt && int32_t(millis() - stopAt) >= 0) halt();
  speedStep();
  xSemaphoreGive(mutex);
}
}  // namespace

void begin() {
  mutex = xSemaphoreCreateMutex();
  configASSERT(mutex);
#if RRV2_HAS_MOTORS
  // Motors first: driver inputs low (coast) before anything else can glitch them.
  const int pins[4] = {PIN_R_PWM, PIN_R_DIR, PIN_L_PWM, PIN_L_DIR};
  for (int pin : pins) { pinMode(pin, OUTPUT); digitalWrite(pin, LOW); }
  for (int ch = 0; ch < 4; ++ch) {
    ledcSetup(ch, PWM_HZ, PWM_BITS);
    ledcAttachPin(pins[ch], ch);
    ledcWrite(ch, 0);
  }
#endif
  esp_timer_create_args_t args = {};
  args.callback = tick;
  args.name = "motor_lease";
  ESP_ERROR_CHECK(esp_timer_create(&args, &timer));
  ESP_ERROR_CHECK(esp_timer_start_periodic(timer, 10000));
#if RRV2_HAS_ENCODERS
  // The carrier has 50k/100k dividers on these lines: no internal pulls, a pull-up
  // lifts the divider's low level above the input threshold.
  for (int pin : {PIN_R_ENC_A, PIN_R_ENC_B, PIN_L_ENC_A, PIN_L_ENC_B}) pinMode(pin, INPUT);
  encR.prev = uint8_t((digitalRead(PIN_R_ENC_A) << 1) | digitalRead(PIN_R_ENC_B));
  encL.prev = uint8_t((digitalRead(PIN_L_ENC_A) << 1) | digitalRead(PIN_L_ENC_B));
  attachInterrupt(digitalPinToInterrupt(PIN_R_ENC_A), isrEncR, CHANGE);
  attachInterrupt(digitalPinToInterrupt(PIN_R_ENC_B), isrEncR, CHANGE);
  attachInterrupt(digitalPinToInterrupt(PIN_L_ENC_A), isrEncL, CHANGE);
  attachInterrupt(digitalPinToInterrupt(PIN_L_ENC_B), isrEncL, CHANGE);
#endif
}

void drive(int left, int right, uint16_t leaseMs) {
  xSemaphoreTake(mutex, portMAX_DELAY);
  stopAt = (millis() + leaseMs) | 1;   // never 0, which means no lease
  speedMode = false;
  setMotor(true, left); setMotor(false, right);
  xSemaphoreGive(mutex);
}

void driveSpeed(int16_t leftCps, int16_t rightCps, uint16_t leaseMs) {
  xSemaphoreTake(mutex, portMAX_DELAY);
  stopAt = (millis() + leaseMs) | 1;
  if (!speedMode) { integral[0] = integral[1] = 0; fault[0] = fault[1] = false; faultLogged[0] = faultLogged[1] = false; }
  targetCps[1] = leftCps; targetCps[0] = rightCps;
  speedMode = true;
  xSemaphoreGive(mutex);
}

void configureSpeed(const wire::SpeedConfig &value) {
  xSemaphoreTake(mutex, portMAX_DELAY);
  config = value;
  integral[0] = integral[1] = 0;
  fault[0] = fault[1] = faultLogged[0] = faultLogged[1] = false;
  xSemaphoreGive(mutex);
}

bool takeSpeedFault(bool left) {
  const int i = left ? 1 : 0;
  if (!fault[i] || faultLogged[i]) return false;
  faultLogged[i] = true;
  return true;
}

void stop() {
  xSemaphoreTake(mutex, portMAX_DELAY);
  halt();
  xSemaphoreGive(mutex);
}

int32_t encoder(bool left) { return read(left ? encL : encR); }
int8_t pwm(bool left) { return pct[left ? 1 : 0]; }
}  // namespace motors
