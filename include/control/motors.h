#pragma once
#include <stdint.h>
#include "fleet_network.h"  // Existing FleetSpeedConfig contract; no wire change.

namespace control {
namespace configuration { struct Snapshot; }
// Configuration owner binds once after motor setup; default observer is absent.
void bindConfigurationStop(void (*observer)());
bool enterConfiguration();
bool publishConfiguration(const configuration::Snapshot *);
void leaveConfiguration();
void inhibitConfigurationMotion();
bool captureMotorState(protocol::StateSample &);

constexpr uint32_t kMotorMaxMs = 10000;

// Composition calls these in order, with the legacy LED setup between them.
void createMotorMutex();
void beginMotors();
// Same function-pointer signatures and left/right order as fleetBegin.
void driveBoth(int left, int right, uint16_t ms);
void driveSpeed(int16_t leftCps, int16_t rightCps, uint16_t ms);
void configureSpeed(const FleetSpeedConfig &config);
void stopAllMotors();
void driveSingle(bool left, int pct, uint32_t ms);
// The loop and independent 10 ms timer both enforce leases.
void motorService();
int32_t encoderCount(bool left);
int8_t motorPercent(bool left);
const FleetSpeedConfig &speedConfig();
// One report per existing fault latch; true denotes the left chassis wheel.
bool takeSpeedFault(bool left);

}  // namespace control
