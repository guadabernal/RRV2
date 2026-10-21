#include <Arduino.h>
#include <esp_timer.h>
#include "board_config.h"
#include "control/motors.h"
#include "control/configuration.h"

namespace control {

// Motors: DRV8410 dual H-bridge on the carrier (IN/IN interface per bridge;
// xIN2 low + PWM on xIN1 = forward, xIN2 high + inverted PWM = reverse).
// RRV2 extension commands: MOT L|R <pct> <ms> (timed, auto-stop), MOT STOP, ENC.
// Motor and encoder pins come from the board file (include/boards/*.h).
// Both pins of each H-bridge are PWM-capable so forward and reverse can use the
// same (slow-decay) drive mode and give the same torque at the same duty.
#define MOT_CH_R_IN1 0   // PIN_R_PWM
#define MOT_CH_R_IN2 1   // PIN_R_DIR
#define MOT_CH_L_IN1 2   // PIN_L_PWM
#define MOT_CH_L_IN2 3   // PIN_L_DIR
#define MOT_PWM_HZ  20000
#define MOT_PWM_BITS 10
#define MOT_PWM_MAX ((1u << MOT_PWM_BITS) - 1)

// ---------------- motors + encoders ----------------
struct Encoder {
  uint8_t pinA, pinB;
  volatile int32_t count;
  volatile uint8_t prev;
};
static Encoder encR = {PIN_R_ENC_A, PIN_R_ENC_B, 0, 0};
static Encoder encL = {PIN_L_ENC_A, PIN_L_ENC_B, 0, 0};
static const int8_t QDEC[16] = {0, -1, 1, 0, 1, 0, 0, -1,
                                -1, 0, 0, 1, 0, 1, -1, 0};

static void IRAM_ATTR encUpdate(Encoder *e) {
  uint8_t st = (uint8_t)((digitalRead(e->pinA) << 1) | digitalRead(e->pinB));
  e->count += QDEC[(e->prev << 2) | st];
  e->prev = st;
}
static void IRAM_ATTR isrEncL() { encUpdate(&encL); }
static void IRAM_ATTR isrEncR() { encUpdate(&encR); }

static int32_t readEnc(Encoder &e) {
  noInterrupts();
  int32_t c = e.count;
  interrupts();
  return c;
}

static uint32_t motStopAt[2] = {0, 0};  // [0]=R, [1]=L; 0 = no deadline armed
static volatile int8_t motorPct[2] = {0, 0};
static SemaphoreHandle_t motorMutex;
static esp_timer_handle_t motorTimer;
static void (*configurationStop)() = nullptr;
static bool configurationSelected = false;
static bool configurationBarrier = false;
static AuthorityHooks authority = {};

// Caller holds motorMutex. pct: -100..100, 0 = coast. Slow decay both ways:
// the driving pin is held high and the other pin carries the inverted PWM
// (low = drive, high = brake), so |pct| means the same torque in both
// directions. ledcWrite(MOT_PWM_MAX) is a true constant high on this core.
static void setMotor(bool left, int pct) {
  if (!RRV2_HAS_MOTORS) return;
  if (pct < -100) pct = -100;
  if (pct > 100) pct = 100;
  uint8_t in1 = left ? MOT_CH_L_IN1 : MOT_CH_R_IN1;
  uint8_t in2 = left ? MOT_CH_L_IN2 : MOT_CH_R_IN2;
  uint32_t duty = (uint32_t)abs(pct) * MOT_PWM_MAX / 100;
  if (pct == 0) { ledcWrite(in1, 0); ledcWrite(in2, 0); }                        // coast
  else if (pct > 0) { ledcWrite(in1, MOT_PWM_MAX); ledcWrite(in2, MOT_PWM_MAX - duty); }   // forward / brake
  else { ledcWrite(in2, MOT_PWM_MAX); ledcWrite(in1, MOT_PWM_MAX - duty); }                 // reverse / brake
  motorPct[left ? 1 : 0] = pct;
}

// ---------------- wheel-speed controller ----------------
// Per-wheel PI velocity control at 100 Hz (the motor timer), in encoder counts
// per second, chassis-forward positive. The host sends targets with a lease;
// signs and gains come from the robot's profile via the CONFIG command.
// pwm = kff*target + kp*error + ki*integral, clamped, with anti-windup. If the
// wheel keeps moving against its command the signs are wrong: the wheel is
// stopped and a fault is reported rather than running away.
static FleetSpeedConfig spdCfg = {{1, 1}, {1, 1}, 0.02f, 0.01f, 0.05f, 0};
static volatile bool speedMode[2] = {false, false};      // [0]=R, [1]=L
static volatile int16_t targetCps[2] = {0, 0};
static float targetStep[2]={},limitedCps[2]={};
static float measCps[2] = {0, 0}, integ[2] = {0, 0};
static int32_t lastEncSpd[2] = {0, 0};
static uint32_t opposedMs[2] = {0, 0};
static volatile bool speedFault[2] = {false, false};
static bool speedFaultLogged[2] = {false, false};
static uint8_t localPwmLimit=100;
static uint32_t localStallMs=0, stalledMs[2]={};

static void speedStep() {   // called from the 10 ms timer only
  xSemaphoreTake(motorMutex, portMAX_DELAY);
  // One interpolation fraction for both configured wheels keeps every interim
  // velocity/yaw inside the convex segment between admitted target pairs.
  // A whole-drive zero remains an immediate STOP; an asymmetric zero does not.
  if(targetStep[0]>0 && targetStep[1]>0 && (targetCps[0] || targetCps[1])) {
    float fraction=1;
    for(unsigned i=0;i<2;++i) {
      const float delta=fabsf(float(targetCps[i])-limitedCps[i]);
      if(delta>targetStep[i])fraction=fminf(fraction,targetStep[i]/delta);
    }
    for(unsigned i=0;i<2;++i)limitedCps[i]+=fraction*(float(targetCps[i])-limitedCps[i]);
  } else for(unsigned i=0;i<2;++i)limitedCps[i]=targetCps[i];
  for (int i = 0; i < 2; ++i) {
    int32_t enc = readEnc(i == 1 ? encL : encR);
    int32_t d = enc - lastEncSpd[i]; lastEncSpd[i] = enc;
    int side = i;   // spdCfg arrays are [0] left, [1] right; motor arrays are [0] R, [1] L
    int cfgIdx = (i == 1) ? 0 : 1;
    float cps = spdCfg.encSign[cfgIdx] * d * 100.0f;
    measCps[i] = 0.7f * measCps[i] + 0.3f * cps;
    if (!speedMode[i]) { integ[i] = 0; opposedMs[i] = 0; continue; }
    const float target=limitedCps[i];
    if (fabsf(target) < 20) { integ[i] = 0; opposedMs[i] = 0; setMotor(i == 1, 0); continue; }
    if (speedFault[i]) { setMotor(i == 1, 0); continue; }
    if(localStallMs && fabsf(measCps[i])<.2f*fabsf(target)) {
      stalledMs[i]+=10;
      if(stalledMs[i]>=localStallMs){speedFault[i]=true;setMotor(i==1,0);continue;}
    } else stalledMs[i]=0;
    float err = target - measCps[i];
    float dir = target > 0 ? 1.0f : -1.0f;
    float u = spdCfg.kff * target + spdCfg.kp * err + spdCfg.ki * integ[i];
    // Conditional integration: no wind-up while the output is pinned at the
    // floor or the ceiling and the error would only push it further past.
    bool ceiling = u * dir > localPwmLimit && err * dir > 0;
    bool floorHeld = spdCfg.minPwm && u * dir < spdCfg.minPwm && err * dir < 0;
    if (!ceiling && !floorHeld) {
      integ[i] += err * 0.01f;
      float ilim = 60.0f / (spdCfg.ki > 0 ? spdCfg.ki : 1);
      if (integ[i] > ilim) integ[i] = ilim; else if (integ[i] < -ilim) integ[i] = -ilim;
      u = spdCfg.kff * target + spdCfg.kp * err + spdCfg.ki * integ[i];
    }
    float pwm = u;
    // The floor follows the target's direction, and a wheel is never driven
    // against its target: when the loop wants to brake, the wheel coasts.
    if (pwm * dir < 0) pwm = 0;
    else if (spdCfg.minPwm && pwm * dir < spdCfg.minPwm) pwm = dir * spdCfg.minPwm;
    if (pwm > localPwmLimit) pwm = localPwmLimit; else if (pwm < -localPwmLimit) pwm = -localPwmLimit;
    // sign fault: wheel clearly moving against the command for 300 ms
    if (measCps[i] * target < 0 && fabsf(measCps[i]) > 0.2f * fabsf(target)) {
      opposedMs[i] += 10;
      if (opposedMs[i] >= 300) { speedFault[i] = true; setMotor(i == 1, 0); continue; }
    } else opposedMs[i] = 0;
    setMotor(i == 1, (int)lroundf(spdCfg.motorSign[cfgIdx] * pwm));
    (void)side;
  }
  if (authority.stop && (speedFault[0] || speedFault[1])) {
    authority.stop();
    motStopAt[0]=motStopAt[1]=0; speedMode[0]=speedMode[1]=false;targetCps[0]=targetCps[1]=0;
    setMotor(false,0);setMotor(true,0);
  }
  xSemaphoreGive(motorMutex);
}

void driveSpeed(int16_t leftCps, int16_t rightCps, uint16_t ms) {
  xSemaphoreTake(motorMutex, portMAX_DELAY);
  if (configurationSelected) { xSemaphoreGive(motorMutex); return; }
  uint32_t deadline = millis() + ms;
  motStopAt[0] = motStopAt[1] = deadline ? deadline : 1;
  bool wasSpeed = speedMode[0] && speedMode[1];
  targetCps[1] = leftCps; targetCps[0] = rightCps;
  speedMode[0] = speedMode[1] = true;
  if (!wasSpeed) { integ[0] = integ[1] = 0; speedFault[0] = speedFault[1] = false; }
  xSemaphoreGive(motorMutex);
}

void configureSpeed(const FleetSpeedConfig &c) {
  xSemaphoreTake(motorMutex, portMAX_DELAY);
  if (configurationSelected) { xSemaphoreGive(motorMutex); return; }
  spdCfg = c;
  speedFault[0] = speedFault[1] = false; speedFaultLogged[0] = speedFaultLogged[1] = false;
  integ[0] = integ[1] = 0;
  xSemaphoreGive(motorMutex);
}

static void stopLocked() {
  localPwmLimit=100;localStallMs=0;targetStep[0]=targetStep[1]=limitedCps[0]=limitedCps[1]=0;stalledMs[0]=stalledMs[1]=0;
  motStopAt[0] = motStopAt[1] = 0;
  speedMode[0] = speedMode[1] = false; targetCps[0] = targetCps[1] = 0;
  setMotor(false, 0); setMotor(true, 0);
}
protocol::Result tryStopMotors() {
  if(!motorMutex)return {protocol::Code::not_ready};
  if(!xSemaphoreTake(motorMutex,0))return {protocol::Code::busy};
  stopLocked();if(authority.stop)authority.stop();xSemaphoreGive(motorMutex);
  if(configurationStop)configurationStop();return {protocol::Code::ok};
}
void stopAllMotors() {
  xSemaphoreTake(motorMutex, portMAX_DELAY);
  stopLocked();
  if (authority.stop) authority.stop();
  xSemaphoreGive(motorMutex);
  if (configurationStop) configurationStop();
}

void driveBoth(int left, int right, uint16_t ms) {
  xSemaphoreTake(motorMutex, portMAX_DELAY);
  if (configurationSelected) { xSemaphoreGive(motorMutex); return; }
  uint32_t deadline = millis() + ms;
  motStopAt[0] = motStopAt[1] = deadline ? deadline : 1;
  speedMode[0] = speedMode[1] = false;
  setMotor(true, left); setMotor(false, right);
  xSemaphoreGive(motorMutex);
}

// Timed-run watchdog: MOT commands arm a deadline; expiry coasts the motor.
// Runs every loop() pass regardless of sensor state.
void motorService() {
  // Independent 10 ms esp_timer task also calls this: a stalled main loop,
  // serial reader, or sensor transaction cannot keep extending a motor lease.
  xSemaphoreTake(motorMutex, portMAX_DELAY);
  uint32_t now = millis();
  if (authority.tick && authority.tick(authority.now())) stopLocked();
  for (int i = 0; i < 2; i++) {
    if (motStopAt[i] && (int32_t)(now - motStopAt[i]) >= 0) {
      motStopAt[i] = 0;
      speedMode[i] = false; targetCps[i] = 0;
      setMotor(i == 1, 0);
      if (authority.stop) { authority.stop(); stopLocked(); }
    }
  }
  xSemaphoreGive(motorMutex);
}

// Keep mutex creation before the composition caller initializes the LED.
void createMotorMutex() {
  motorMutex = xSemaphoreCreateMutex();
  configASSERT(motorMutex);
}

void beginMotors() {
  // Motors first: DRV8410 inputs low (coast) before anything else can glitch them.
#if RRV2_HAS_MOTORS
  pinMode(PIN_R_DIR, OUTPUT);
  digitalWrite(PIN_R_DIR, LOW);
  pinMode(PIN_L_DIR, OUTPUT);
  digitalWrite(PIN_L_DIR, LOW);
  const int motPins[4] = {PIN_R_PWM, PIN_R_DIR, PIN_L_PWM, PIN_L_DIR};
  for (int ch = 0; ch < 4; ++ch) {
    ledcSetup(ch, MOT_PWM_HZ, MOT_PWM_BITS);
    ledcAttachPin(motPins[ch], ch);
    ledcWrite(ch, 0);   // both pins low = coast
  }
#endif
  esp_timer_create_args_t timerArgs = {};
  timerArgs.callback = [](void *) { motorService(); speedStep(); };
  timerArgs.name = "motor_lease";
  ESP_ERROR_CHECK(esp_timer_create(&timerArgs, &motorTimer));
  ESP_ERROR_CHECK(esp_timer_start_periodic(motorTimer, 10000));
  // Encoder lines pass 50k/100k dividers on the carrier: read with NO
  // internal pulls — a pull-up shifts the divider's low level above threshold.
#if RRV2_HAS_ENCODERS
  pinMode(PIN_R_ENC_A, INPUT);
  pinMode(PIN_R_ENC_B, INPUT);
  pinMode(PIN_L_ENC_A, INPUT);
  pinMode(PIN_L_ENC_B, INPUT);
  encR.prev = (digitalRead(PIN_R_ENC_A) << 1) | digitalRead(PIN_R_ENC_B);
  encL.prev = (digitalRead(PIN_L_ENC_A) << 1) | digitalRead(PIN_L_ENC_B);
  attachInterrupt(digitalPinToInterrupt(PIN_R_ENC_A), isrEncR, CHANGE);
  attachInterrupt(digitalPinToInterrupt(PIN_R_ENC_B), isrEncR, CHANGE);
  attachInterrupt(digitalPinToInterrupt(PIN_L_ENC_A), isrEncL, CHANGE);
  attachInterrupt(digitalPinToInterrupt(PIN_L_ENC_B), isrEncL, CHANGE);
#endif

}

// Activation owns this mutex from stopped verification through durable selection.
// The independent watchdog may wait only after outputs/targets are proven zero.
void bindConfigurationStop(void (*observer)()) { configurationStop = observer; }
bool enterConfiguration() {
  if (!motorMutex) return false;
  xSemaphoreTake(motorMutex, portMAX_DELAY);
  if (motorPct[0] || motorPct[1] || targetCps[0] || targetCps[1] || speedMode[0] || speedMode[1]) {
    xSemaphoreGive(motorMutex); return false;
  }
  motStopAt[0] = motStopAt[1] = 0;
  if (authority.stop) authority.stop();
  configurationBarrier = true;
  return true;
}
bool publishConfiguration(const configuration::Snapshot *snapshot) {
  if (!configurationBarrier) return false;
  if (snapshot) {
    const auto &v = snapshot->values;
    spdCfg = {{v.motor_sign[0],v.motor_sign[1]}, {v.encoder_sign[0],v.encoder_sign[1]}, v.kff,v.kp,v.ki,v.min_pwm};
    configurationSelected = true;
  }
  if (authority.configured) authority.configured(snapshot);
  // A rollback to unconfigured never revives old remote motor leases.
  integ[0] = integ[1] = 0; opposedMs[0] = opposedMs[1] = 0;
  speedFault[0] = speedFault[1] = speedFaultLogged[0] = speedFaultLogged[1] = false;
  return true;
}
void leaveConfiguration() { configurationBarrier = false; xSemaphoreGive(motorMutex); }
namespace {
using MotorWait = decltype(portMAX_DELAY);
bool captureMotorStateWith(protocol::StateSample &sample,bool (*stamp)(protocol::StateSample &),MotorWait wait) {
  if (!motorMutex) return false;
  if (!xSemaphoreTake(motorMutex, wait)) return false;
  sample.encoder_left = readEnc(encL); sample.encoder_right = readEnc(encR);
  sample.pwm_left = motorPct[1]; sample.pwm_right = motorPct[0];
  const bool valid=!stamp||stamp(sample);
  xSemaphoreGive(motorMutex); return valid;
}
}
bool captureMotorState(protocol::StateSample &sample,bool (*stamp)(protocol::StateSample &)) {
  return captureMotorStateWith(sample,stamp,portMAX_DELAY);
}
bool tryCaptureMotorState(protocol::StateSample &sample,bool (*stamp)(protocol::StateSample &)) {
  return captureMotorStateWith(sample,stamp,0);
}
void inhibitConfigurationMotion() {
  xSemaphoreTake(motorMutex, portMAX_DELAY);
  configurationSelected = true;
  if (authority.stop) authority.stop();
  motStopAt[0] = motStopAt[1] = 0;
  speedMode[0] = speedMode[1] = false; targetCps[0] = targetCps[1] = 0;
  setMotor(false,0);setMotor(true,0);
  xSemaphoreGive(motorMutex);
}

void bindAuthority(AuthorityHooks hooks) {
  if(!motorMutex || !hooks.request || !hooks.stop || !hooks.tick || !hooks.configured || !hooks.observe || !hooks.now)return;
  xSemaphoreTake(motorMutex,portMAX_DELAY);
  if (!authority.request) { stopLocked(); authority=hooks; }
  xSemaphoreGive(motorMutex);
}
protocol::Result dispatchMotorAuthority(const protocol::FeatureRequest &request,protocol::FeatureReplyBuffer &out) {
  if(!motorMutex || !authority.request)return {protocol::Code::not_ready};
  xSemaphoreTake(motorMutex,portMAX_DELAY);
  bool stopped=!motorPct[0]&&!motorPct[1]&&!targetCps[0]&&!targetCps[1]&&!speedMode[0]&&!speedMode[1];
  if(authority.tick && authority.tick(authority.now()))stopLocked();
  MotorDecision decision;
  auto result=authority.request(request,out,stopped,authority.now(),decision);
  if(decision.stop)stopLocked();
  if(result.ok()) {
    if(decision.drive && configurationSelected && !configurationBarrier) {
      uint32_t deadline=millis()+decision.ms;
      motStopAt[0]=motStopAt[1]=deadline?deadline:1;
      targetCps[1]=decision.left;targetCps[0]=decision.right;
      localPwmLimit=decision.max_pwm;localStallMs=decision.stall_ms;
      targetStep[1]=decision.step_left;targetStep[0]=decision.step_right;
      if(!speedMode[0] || !speedMode[1]) {limitedCps[0]=limitedCps[1]=0;integ[0]=integ[1]=0;speedFault[0]=speedFault[1]=false;}
      speedMode[0]=speedMode[1]=true;
    }
  }
  xSemaphoreGive(motorMutex);return result;
}
protocol::Result withStoppedMotorProof(protocol::Result (*operation)(bool,void*),void *context) {
  if(!motorMutex || !operation)return {protocol::Code::not_ready};
  xSemaphoreTake(motorMutex,portMAX_DELAY);
  bool stopped=!motorPct[0]&&!motorPct[1]&&!targetCps[0]&&!targetCps[1]&&!speedMode[0]&&!speedMode[1];
  auto result=operation(stopped,context);xSemaphoreGive(motorMutex);return result;
}
bool motorEnvelope(double leftScale,double rightScale,double track,double maxV,double maxW,bool turns) {
  if(!speedMode[0]&&!speedMode[1])return !motorPct[0]&&!motorPct[1];
  for(unsigned endpoint=0;endpoint<2;++endpoint) {
    const double left=(endpoint?targetCps[1]:limitedCps[1])*leftScale;
    const double right=(endpoint?targetCps[0]:limitedCps[0])*rightScale;
    if(!isfinite(left)||!isfinite(right)||left<0||right<0||(left+right)*.5>maxV||
       track<=0||fabs(right-left)/track>maxW||(!turns&&fabs(right-left)>1e-9))return false;
  }
  return true;
}
protocol::Result tryMotorProof(protocol::Result (*operation)(bool,void*),void *context) {
  if(!motorMutex || !operation)return {protocol::Code::not_ready};
  if(!xSemaphoreTake(motorMutex,0))return {protocol::Code::busy};
  if(authority.tick && authority.tick(authority.now()))stopLocked();
  const bool stopped=!motorPct[0]&&!motorPct[1]&&!targetCps[0]&&!targetCps[1]&&!speedMode[0]&&!speedMode[1];
  auto result=operation(stopped,context);xSemaphoreGive(motorMutex);return result;
}
protocol::Result commitLocalMotor(protocol::Result (*operation)(bool,uint64_t,void*,MotorDecision&),void *context,uint8_t maxPwm,uint32_t stallMs) {
  if(!motorMutex || !operation || !authority.now || !maxPwm || maxPwm>70 || stallMs<200 || stallMs>5000)return {protocol::Code::not_ready};
  if(!xSemaphoreTake(motorMutex,0))return {protocol::Code::busy};
  const uint64_t now=authority.now();
  if(authority.tick && authority.tick(now))stopLocked();
  const bool stopped=!motorPct[0]&&!motorPct[1]&&!targetCps[0]&&!targetCps[1]&&!speedMode[0]&&!speedMode[1];
  MotorDecision decision;
  auto result=configurationSelected && !configurationBarrier ? operation(stopped,now,context,decision):protocol::Result{protocol::Code::not_ready};
  if(decision.stop)stopLocked();
  // A successful explicit stopped local start is the deliberate recovery point.
  // Clear the old latch under the same authority mutex before returning OK, so
  // timer-before-first-renew and service-before-timer have identical semantics.
  if(result.ok() && !decision.drive && stopped) {
    speedFault[0]=speedFault[1]=speedFaultLogged[0]=speedFaultLogged[1]=false;
    stalledMs[0]=stalledMs[1]=opposedMs[0]=opposedMs[1]=0;
  }
  if(result.ok() && decision.drive) {
    if(!decision.ms || decision.ms>350)result={protocol::Code::invalid};
    else {
      const uint32_t deadline=millis()+decision.ms;
      motStopAt[0]=motStopAt[1]=deadline?deadline:1;
      if(!speedMode[0] || !speedMode[1]){limitedCps[0]=limitedCps[1]=0;integ[0]=integ[1]=0;speedFault[0]=speedFault[1]=false;stalledMs[0]=stalledMs[1]=0;}
      localPwmLimit=maxPwm;localStallMs=stallMs;targetStep[1]=decision.step_left;targetStep[0]=decision.step_right;
      targetCps[1]=decision.left;targetCps[0]=decision.right;speedMode[0]=speedMode[1]=true;
    }
  }
  xSemaphoreGive(motorMutex);return result;
}
void observeAuthorityState(uint64_t id,uint64_t at) {
  xSemaphoreTake(motorMutex,portMAX_DELAY);
  if(authority.observe)authority.observe(id,at);
  xSemaphoreGive(motorMutex);
}

// Legacy single-wheel MOT deliberately does not leave speed mode.
void driveSingle(bool left, int pct, uint32_t ms) {
  xSemaphoreTake(motorMutex, portMAX_DELAY);
  if (configurationSelected) { xSemaphoreGive(motorMutex); return; }
  uint32_t deadline = millis() + ms;
  motStopAt[left ? 1 : 0] = deadline ? deadline : 1;
  setMotor(left, pct);
  xSemaphoreGive(motorMutex);
}

int32_t encoderCount(bool left) { return readEnc(left ? encL : encR); }
int8_t motorPercent(bool left) { return motorPct[left ? 1 : 0]; }
const FleetSpeedConfig &speedConfig() { return spdCfg; }

// Called only by the composition loop; retain the original unlocked reporting.
bool takeSpeedFault(bool left) {
  int i = left ? 1 : 0;
  if (!speedFault[i] || speedFaultLogged[i]) return false;
  speedFaultLogged[i] = true;
  return true;
}

}  // namespace control
