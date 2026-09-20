#pragma once
#include <stdint.h>
#include <stddef.h>

// Hardware callbacks run only from the Arduino loop (except the OTA callback,
// which also runs from that loop). Networking uses bounded nonblocking sockets.
void fleetBegin(void (*drive)(int, int, uint16_t), void (*stop)());
void fleetPoll(int32_t left, int32_t right, int8_t pwmLeft, int8_t pwmRight,
               bool sensorOnline, bool streaming, uint32_t tofSeq);
// TOF packet payload = [sensor index 0..2][legacy v1 ranging payload].
void fleetSendTof(uint8_t sensor, const uint8_t *payload, size_t length);
void fleetSendLog(const char *text);
// IMU packet: seq u32, quaternion i j k real, gyro xyz rad/s, accel xyz m/s^2
// (10 float32), accuracy u8 (0..3). Sent only when the IMU capability is set.
void fleetSendImu(uint32_t seq, const float q[4], const float gyro[3], const float accel[3], uint8_t accuracy);
// Extra capability bits advertised in HELLO (fleet_wire.h cannot be included after
// Arduino.h, so the IMU bit is mirrored here).
#define FLEET_CAP_IMU 8u
void fleetSetCapability(uint32_t bit, bool on);
bool fleetOwnsMotors();
bool fleetUpdating();
void fleetStopSession();
const char *fleetRobotId();
