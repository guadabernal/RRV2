#pragma once
#include <stdint.h>
#include <stddef.h>

// Hardware callbacks run only from the Arduino loop (except the OTA callback,
// which also runs from that loop). Networking uses bounded nonblocking sockets.
void fleetBegin(void (*drive)(int, int, uint16_t), void (*stop)());
void fleetPoll(int32_t left, int32_t right, int8_t pwmLeft, int8_t pwmRight,
               bool sensorOnline, bool streaming, uint32_t tofSeq);
void fleetSendTof(const uint8_t *payload, size_t length);
void fleetSendLog(const char *text);
bool fleetOwnsMotors();
bool fleetUpdating();
void fleetStopSession();
const char *fleetRobotId();
