#pragma once
#include <stdint.h>
#include <stddef.h>
#include "protocol/session.h"
namespace protocol { struct SampleStamp; struct FeatureHooks; struct FeatureEvent; struct Submit; }

// Versioned behavior marker for shared legacy/new deadline characterizations.
#define RRV2_NETWORK_DEADLINES_VERSION 1
#define RRV2_NETWORK_KEEPALIVE_VERSION 1
// Bounded message records, control-first selection, whole unsent coalescing.
#define RRV2_NETWORK_TX_QUEUE_VERSION 1
namespace fleet_deadlines {
// Millisecond intervals stay below half the uint32_t clock range. Connect and
// handshake each snapshot the existing validated PolicyConfig connect_timeout_ms
// when available; handshake starts at TCP success, not at the connect attempt.
constexpr uint32_t connect_ms = 5000, handshake_ms = 5000;
constexpr uint32_t send_progress_ms = 5000, peer_silence_ms = 10000;
// These are network-owned defaults, not projections of JSON write_timeout_ms or
// transport_idle_ms. Those fields have no native projection yet. Motion leases
// and command freshness stay entirely with their existing owners.
}


// Hardware callbacks run only from the Arduino loop (except the OTA callback,
// which also runs from that loop). Networking uses bounded nonblocking sockets.
// Callbacks: raw PWM drive (DRIVE), wheel-speed drive in counts/s (DRIVE_SPEED),
// controller configuration (CONFIG: signs and gains, decoded from the packet), stop.
struct FleetSpeedConfig { int8_t motorSign[2], encSign[2]; float kff, kp, ki; uint8_t minPwm; };
void fleetBegin(void (*drive)(int, int, uint16_t), void (*stop)(),
                void (*driveSpeed)(int16_t, int16_t, uint16_t) = nullptr,
                void (*configure)(const FleetSpeedConfig &) = nullptr);
// Hooks borrow only during synchronous calls and live for the application lifetime.
void fleetBegin(void (*drive)(int, int, uint16_t), void (*stop)(),
                void (*driveSpeed)(int16_t, int16_t, uint16_t),
                void (*configure)(const FleetSpeedConfig &), const protocol::FeatureHooks &);
// Optional startup-only policy selection. False leaves networking disabled;
// callback runs after feature binding and before Wi-Fi/OTA/socket startup.
void fleetBegin(void (*drive)(int, int, uint16_t), void (*stop)(),
                void (*driveSpeed)(int16_t, int16_t, uint16_t),
                void (*configure)(const FleetSpeedConfig &), const protocol::FeatureHooks &,
                bool (*configurePolicy)(protocol::SessionPolicy &));
// One boot-lifetime optional binding, before fleetBegin. Bounded synchronous
// nonreentrant owner; called only for ordinary transport loss after retirement.
// Duplicate/late/invalid binding latches fallback STOP for the boot.
// Valid OK means remote authority was revoked, never grants/resumes local mode.
// Error/malformed/reentrant processing conservatively stops. Hard faults and
// explicit STOP bypass this callback. No-owner keeps legacy stop-before-close.
protocol::Result fleetBindTransportRetirement(protocol::Result (*retire)());
protocol::Submit fleetEmitFeature(const protocol::FeatureEvent &);
void fleetPoll(int32_t left, int32_t right, int8_t pwmLeft, int8_t pwmRight,
               bool sensorOnline, bool streaming, uint32_t tofSeq);
// TOF packet payload = [sensor index 0..2][legacy v1 ranging payload].
void fleetSendTof(uint8_t sensor, const uint8_t *payload, size_t length);
// V2 observations require both a resolved stamp and its still-current capture ticket.
void fleetSendStampedTof(uint8_t,const uint8_t *,size_t,const protocol::SampleStamp *,uint32_t capture);
void fleetSendStampedImu(uint32_t,const float *,const float *,const float *,uint8_t,const protocol::SampleStamp *,uint32_t capture);
void fleetSendLog(const char *text);
// IMU packet: seq u32, quaternion i j k real, gyro xyz rad/s, accel xyz m/s^2
// (10 float32), accuracy u8 (0..3). Sent only when the IMU capability is set.
void fleetSendImu(uint32_t seq, const float q[4], const float gyro[3], const float accel[3], uint8_t accuracy);
// Extra capability bits advertised in HELLO (fleet_wire.h cannot be included after
// Arduino.h, so the IMU bit is mirrored here).
#define FLEET_CAP_IMU 8u
void fleetSetCapability(uint32_t bit, bool on);
// Radio power settings; override either in include/robot_local.h.
#ifndef RRV2_WIFI_MODEM_SLEEP
#define RRV2_WIFI_MODEM_SLEEP 0   // 0: radio always awake (default since 2026-09-26: with sleep on, robots dropped off the router for seconds at a time). 1 saves ~50 mA.
#endif
#ifndef RRV2_WIFI_TX_DBM
#define RRV2_WIFI_TX_DBM 11       // transmit power in dBm, 2..19 (19.5 is the chip maximum); the bench is a few metres from the router
#endif
#ifndef RRV2_FLEET_FLUSH_MS
#define RRV2_FLEET_FLUSH_MS 25    // queued packets are sent together in one TCP segment every this many ms (ACKs go at once)
#endif

bool fleetOwnsMotors();
// Legacy aggregate: coalescing, capacity loss and invalid metadata since boot.
uint32_t fleetDroppedFrames();
struct FleetDeliveryStats {
  uint64_t coalesced=0, capacity=0, invalid_metadata=0;
};
FleetDeliveryStats fleetDeliveryStats();
bool fleetSensorsWanted();   // a welcomed host has asked for the sensors to run (SENSORS command)
// Detached authenticated active-v2 connection identity. Loop-owned, no effects;
// false leaves both outputs untouched. Generation never repeats within a boot.
bool fleetCurrentSession(protocol::Identity &identity, uint64_t &generation);
bool fleetUpdating();
void fleetStopSession();
const char *fleetRobotId();
