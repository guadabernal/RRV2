#pragma once
// ToF and IMU acquisition in one task that owns the I2C buses. Finished packets
// wait in small queues for the main loop; when a queue is full the newest is dropped.
#include <stdint.h>
#include <stddef.h>
#include <SparkFun_VL53L5CX_Library.h>

namespace sensors {
// Sensor index, then the 22-byte ranging header, zone records and target records.
constexpr size_t TOF_PACKET_MAX = 1 + 22 + 64 * 9 + 64 * VL53L5CX_NB_TARGET_PER_ZONE * 10;
constexpr size_t IMU_PACKET_SIZE = 45;
constexpr size_t LOG_LINE_MAX = 120;

void begin();
void setActive(bool active);   // false: ToF asleep and IMU at a slow rate, after a one second delay
bool tofOnline();
bool imuOnline();
bool active();
uint32_t tofSequence();
size_t nextTof(uint8_t *out);  // packet size, or 0 when none is waiting
size_t nextImu(uint8_t *out);
bool nextLog(char *line);
}  // namespace sensors
