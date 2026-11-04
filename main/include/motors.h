#pragma once
#include <stdint.h>

namespace motors {
void begin();
void drive(int left, int right, uint16_t leaseMs);   // percent -100..100; stops by itself when the lease ends
void stop();
int32_t encoder(bool left);
int8_t pwm(bool left);
}  // namespace motors
