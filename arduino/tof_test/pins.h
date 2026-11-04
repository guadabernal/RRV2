#pragma once
// Plus carrier pins, so this sketch stands alone. tof_multi.h and tof_multi.cpp are
// copies of the ones in main/; keep them in step if the bring-up sequence changes.
#define I2C1_SDA_PIN 8
#define I2C1_SCL_PIN 7
#define TOF_TOPOLOGY_DECODER 1
#define TOF_COUNT 3
#define TOF_SEL_A_PIN 9    // LSB
#define TOF_SEL_B_PIN 10   // MSB
