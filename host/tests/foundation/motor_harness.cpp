// Exercises the separately compiled production module through its public API
// and the same callback signatures that fleetBegin receives in main.cpp.
#include <Arduino.h>
#include <esp_timer.h>
#include "board_config.h"
#include "control/motors.h"
#include <array>
#include <cstdio>
#include <cstring>
#include <string>
#include <utility>
#include <vector>

static uint32_t nowMs;
static bool locked, interruptsOff, initialized;
static int locks, unlocks;
static std::array<int, 64> levels{};
static std::array<void (*)(), 64> isrs{};
static std::array<uint32_t, 4> duties{};
static std::vector<std::pair<int, uint32_t>> writes;
static std::vector<std::string> startup;
static void (*timerCallback)(void *);
static void (*driveCallback)(int, int, uint16_t);
static void (*stopCallback)();
static void (*speedCallback)(int16_t, int16_t, uint16_t);
static void (*configCallback)(const FleetSpeedConfig &);

SemaphoreHandle_t xSemaphoreCreateMutex() { startup.push_back("mutex"); return &locked; }
int xSemaphoreTake(SemaphoreHandle_t mutex, uint32_t wait) {
  assert(mutex == &locked && (wait == 0 || wait == portMAX_DELAY));
  if (!wait && locked) return 0;
  assert(!locked);
  locked = true; ++locks; return 1;
}
void xSemaphoreGive(SemaphoreHandle_t mutex) {
  assert(mutex == &locked && locked); locked = false; ++unlocks;
}
uint32_t millis() { return nowMs; }
void pinMode(int pin, int mode) {
  startup.push_back("mode:" + std::to_string(pin) + ":" + std::to_string(mode));
}
void digitalWrite(int pin, int level) {
  startup.push_back("pin:" + std::to_string(pin) + ":" + std::to_string(level));
  levels.at(pin) = level;
}
int digitalRead(int pin) { return levels.at(pin); }
int digitalPinToInterrupt(int pin) { return pin; }
void attachInterrupt(int pin, void (*callback)(), int mode) {
  assert(mode == CHANGE); isrs.at(pin) = callback;
  startup.push_back("isr:" + std::to_string(pin));
}
void noInterrupts() { assert(!interruptsOff); interruptsOff = true; }
void interrupts() { assert(interruptsOff); interruptsOff = false; }
void ledcSetup(int channel, int hz, int bits) {
  assert(hz == 20000 && bits == 10);
  startup.push_back("pwm:" + std::to_string(channel));
}
void ledcAttachPin(int pin, int channel) {
  const int pins[] = {PIN_R_PWM, PIN_R_DIR, PIN_L_PWM, PIN_L_DIR};
  assert(pin == pins[channel]);
  startup.push_back("attach:" + std::to_string(channel));
}
void ledcWrite(int channel, uint32_t duty) {
  assert(!initialized || locked);
  assert(duty <= 1023); duties.at(channel) = duty;
  writes.emplace_back(channel, duty);
  if (!initialized) startup.push_back("write:" + std::to_string(channel));
}
int esp_timer_create(const esp_timer_create_args_t *args, esp_timer_handle_t *handle) {
  assert(std::strcmp(args->name, "motor_lease") == 0);
  timerCallback = args->callback; *handle = &nowMs;
  startup.push_back("timer:create"); return 0;
}
int esp_timer_start_periodic(esp_timer_handle_t handle, uint64_t us) {
  assert(handle == &nowMs && us == 10000);
  startup.push_back("timer:start"); return 0;
}
void fleetBegin(void (*drive)(int, int, uint16_t), void (*stop)(),
                void (*speed)(int16_t, int16_t, uint16_t),
                void (*configure)(const FleetSpeedConfig &)) {
  driveCallback = drive; stopCallback = stop;
  speedCallback = speed; configCallback = configure;
}
static void tick() { nowMs += 10; timerCallback(nullptr); }
static void expectPwm(int left, int right) {
  assert(control::motorPercent(true) == left);
  assert(control::motorPercent(false) == right);
}
static void transition(bool left, int state) {
  int a = left ? PIN_L_ENC_A : PIN_R_ENC_A;
  int b = left ? PIN_L_ENC_B : PIN_R_ENC_B;
  int oldA = levels[a], oldB = levels[b];
  levels[a] = state >> 1; levels[b] = state & 1;
  if (oldA != levels[a]) isrs[a]();
  else if (oldB != levels[b]) isrs[b]();
}
static void cycle(bool left, bool positive) {
  const int forward[] = {2, 3, 1, 0}, reverse[] = {1, 3, 2, 0};
  for (int state : positive ? forward : reverse) transition(left, state);
}
static FleetSpeedConfig cfg(float kff = .1f, float kp = 0, float ki = 0,
                            uint8_t floor = 0) {
  return {{1, 1}, {1, 1}, kff, kp, ki, floor};
}
static void setupCase() {
  const std::vector<std::string> expected = {
    "mutex", "led", "mode:6:1", "pin:6:0", "mode:4:1", "pin:4:0",
    "pwm:0", "attach:0", "write:0", "pwm:1", "attach:1", "write:1",
    "pwm:2", "attach:2", "write:2", "pwm:3", "attach:3", "write:3",
    "timer:create", "timer:start", "mode:1:0", "mode:43:0", "mode:2:0",
    "mode:44:0", "isr:1", "isr:43", "isr:2", "isr:44"
  };
  assert(startup == expected);
  expectPwm(0, 0);
  assert(control::encoderCount(true) == 0 && control::encoderCount(false) == 0);
  assert(control::kMotorMaxMs == 10000);
  const auto &c = control::speedConfig();
  assert(c.motorSign[0] == 1 && c.motorSign[1] == 1 && c.encSign[0] == 1 && c.encSign[1] == 1);
  assert(c.kff == .02f && c.kp == .01f && c.ki == .05f && c.minPwm == 0);
}
static void rawPwmCase() {
  writes.clear(); driveCallback(25, -40, 50); expectPwm(25, -40);
  const std::vector<std::pair<int, uint32_t>> expected = {{2,1023},{3,768},{1,1023},{0,614}};
  assert(writes == expected);  // Left first; reverse writes IN2 before IN1.
  driveCallback(150, -150, 50); expectPwm(100, -100);
  assert((duties == std::array<uint32_t,4>{{0,1023,1023,0}}));
  writes.clear(); stopCallback(); expectPwm(0,0);
  const std::vector<std::pair<int, uint32_t>> stopped = {{0,0},{1,0},{2,0},{3,0}};
  assert(writes == stopped);  // STOP coasts right before left.
  tick(); expectPwm(0,0);
}
static void encoderCase() {
  cycle(true, true); cycle(false, false); cycle(false, false);
  assert(control::encoderCount(true) == 4 && control::encoderCount(false) == -8);
  cycle(true, false); assert(control::encoderCount(true) == 0);
  transition(true, 3);  // Illegal two-bit transition adds zero, remembers state.
  assert(control::encoderCount(true) == 0);
  transition(true, 1); assert(control::encoderCount(true) == 1);
}
static void leasesCase() {
  nowMs=100; driveCallback(20,30,50);
  nowMs=149; control::motorService(); expectPwm(20,30);
  nowMs=150; control::motorService(); expectPwm(0,0);
  nowMs=200; driveCallback(20,30,50);
  nowMs=220; control::driveSingle(true, 40, 100);
  nowMs=250; control::motorService(); expectPwm(40,0);
  nowMs=319; control::motorService(); expectPwm(40,0);
  nowMs=320; control::motorService(); expectPwm(0,0);
  nowMs=UINT32_MAX-49; driveCallback(20,30,50);  // deadline 0 maps to 1.
  nowMs=0; control::motorService(); expectPwm(20,30);
  nowMs=1; control::motorService(); expectPwm(0,0);
  nowMs=UINT32_MAX-20; driveCallback(20,30,50);
  nowMs=28; control::motorService(); expectPwm(20,30);
  nowMs=29; control::motorService(); expectPwm(0,0);
  nowMs=100; configCallback(cfg()); speedCallback(100,200,50);
  tick(); expectPwm(10,20);
  nowMs=140; tick(); expectPwm(0,0);  // Timer expires lease before speedStep.
  tick(); expectPwm(0,0);
  speedCallback(100,200,500); tick(); stopCallback(); tick(); expectPwm(0,0);
}
static void speedSignsCase() {
  auto c = cfg(); c.motorSign[0] = -1; configCallback(c);
  speedCallback(100,200,1000); tick(); expectPwm(-10,20);
  speedCallback(-300,-400,1000); tick(); expectPwm(30,-40);
  c = cfg(0,.1f); c.encSign[0] = -1; configCallback(c);
  speedCallback(100,200,1000);
  cycle(true,false); cycle(false,true); tick();
  // Both wheels read +120 cps after filtering; signs index L/R, state R/L.
  expectPwm(0,8);
}
static void faultCase() {
  configCallback(cfg()); speedCallback(100,100,2000);
  for (int i=0; i<29; ++i) { cycle(false,false); tick(); }
  expectPwm(10,10); assert(!control::takeSpeedFault(false));
  cycle(false,false); tick(); expectPwm(10,0);
  assert(control::takeSpeedFault(false)); assert(!control::takeSpeedFault(false));
  assert(!control::takeSpeedFault(true));
  speedCallback(200,200,2000); tick(); expectPwm(20,0); // Refresh retains fault.
  configCallback(cfg()); assert(!control::takeSpeedFault(false));
  tick(); expectPwm(20,0); // Legacy opposed duration survives CONFIG.
  assert(control::takeSpeedFault(false));
  driveCallback(0,0,500); tick(); // Non-speed tick resets opposed duration.
  speedCallback(100,100,1000); tick(); expectPwm(10,10);
}
static void modesCase() {
  configCallback(cfg()); speedCallback(100,200,1000); tick(); expectPwm(10,20);
  control::driveSingle(true, 70, 100); expectPwm(70,20);
  tick(); expectPwm(10,20); // Baseline single-wheel MOT retains speed mode.
  driveCallback(70,80,500); tick(); expectPwm(70,80); // MOT B exits speed mode.
  speedCallback(19,-19,500); tick(); expectPwm(0,0);
  speedCallback(20,-20,500); tick(); expectPwm(2,-2);
  stopCallback(); tick(); expectPwm(0,0);
}
static void controllerCase() {
  configCallback(cfg(.01f,0,0,30)); speedCallback(100,-100,2000);
  tick(); expectPwm(30,-30);
  configCallback(cfg(2)); speedCallback(100,-100,2000); tick(); expectPwm(100,-100);
  configCallback(cfg(0,0,1)); speedCallback(100,-100,2000);
  tick(); expectPwm(1,-1); tick(); expectPwm(2,-2);
  for (int i=0; i<100; ++i) tick();
  expectPwm(60,-60); // Integral contribution caps at 60.
  configCallback(cfg(2,0,1)); speedCallback(100,-100,2000);
  for (int i=0; i<10; ++i) tick(); // Ceiling blocks integration.
  speedCallback(20,-20,2000); tick(); expectPwm(40,-40);
}
int main(int argc, char **argv) {
  assert(argc == 2);
  control::createMotorMutex(); startup.push_back("led"); control::beginMotors();
  initialized = true;
  fleetBegin(control::driveBoth, control::stopAllMotors, control::driveSpeed, control::configureSpeed);
  std::string scenario(argv[1]);
  if (scenario == "setup") setupCase();
  else if (scenario == "raw_pwm") rawPwmCase();
  else if (scenario == "encoder") encoderCase();
  else if (scenario == "leases") leasesCase();
  else if (scenario == "speed_signs") speedSignsCase();
  else if (scenario == "fault") faultCase();
  else if (scenario == "mode_transitions") modesCase();
  else if (scenario == "controller_limits") controllerCase();
  else assert(false);
  assert(!locked && !interruptsOff && locks == unlocks);
  std::printf("%s passed\n", argv[1]);
}
