// RRV2 robot firmware: read the sensors, stream them to the PC, drive the motors on its command.
#include <Arduino.h>
#include "motors.h"
#include "net.h"
#include "sensors.h"

void setup() {
  motors::begin();
  Serial.begin(115200);
  Serial.setTxTimeoutMs(10);
  sensors::begin();
  net::begin();
}

void loop() {
  static uint8_t packet[sensors::TOF_PACKET_MAX];
  static char line[sensors::LOG_LINE_MAX];
  net::poll();
  sensors::setActive(net::sensorsWanted());
  // Bounded per pass so sensor traffic cannot hold up commands.
  for (int i = 0; i < 3; ++i) if (const size_t n = sensors::nextTof(packet)) net::send(wire::TOF, packet, n);
  for (int i = 0; i < 4; ++i) if (const size_t n = sensors::nextImu(packet)) net::send(wire::IMU, packet, n);
  if (sensors::nextLog(line)) net::log("%s", line);
  delay(1);
}
