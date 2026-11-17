#pragma once
#include <stdint.h>
#include "packets.h"

namespace motors {
void begin();
void drive(int left, int right, uint16_t leaseMs);   // percent -100..100; stops by itself when the lease ends
// Wheel speed in encoder counts per second, chassis-forward positive. A wheel can need far more
// duty to start than to keep turning, so this closed loop is how anything drives gently.
void driveSpeed(int16_t leftCps, int16_t rightCps, uint16_t leaseMs);
void configureSpeed(const wire::SpeedConfig &config);
bool takeSpeedFault(bool left);   // true once when a wheel ran against its command and was stopped
void stop();
int32_t encoder(bool left);
int8_t pwm(bool left);
}  // namespace motors
