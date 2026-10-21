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
bool captureMotorState(protocol::StateSample &,bool (*stamp)(protocol::StateSample &)=nullptr);
bool tryCaptureMotorState(protocol::StateSample &,bool (*stamp)(protocol::StateSample &)=nullptr);

struct MotorDecision { bool stop=false, drive=false; int16_t left=0,right=0; uint16_t ms=0; uint8_t max_pwm=100;uint32_t stall_ms=0; float step_left=0,step_right=0; };
// Optional owner binding is inert until installed; absent binding rejects typed motion.
struct AuthorityHooks {
  protocol::Result (*request)(const protocol::FeatureRequest &,protocol::FeatureReplyBuffer &,bool,uint64_t,MotorDecision &);
  void (*stop)(); bool (*tick)(uint64_t); void (*configured)(const configuration::Snapshot *);
  void (*observe)(uint64_t,uint64_t); uint64_t (*now)();
};
void bindAuthority(AuthorityHooks);
protocol::Result dispatchMotorAuthority(const protocol::FeatureRequest &,protocol::FeatureReplyBuffer &);
void observeAuthorityState(uint64_t id,uint64_t at);
// Internal control query: caller already holds the motor proof mutex. Checks
// both current slew and requested endpoints against a newly published envelope.
bool motorEnvelope(double left_m_per_count,double right_m_per_count,double track_m,double max_v,double max_w,bool turns);
protocol::Result tryMotorProof(protocol::Result (*operation)(bool,void*),void *context);
protocol::Result withStoppedMotorProof(protocol::Result (*operation)(bool,void*),void *context);
// Local safety prepares detached evidence outside the lock. This try-once
// commit revalidates its arbiter token and installs only a bounded speed lease.
protocol::Result commitLocalMotor(protocol::Result (*)(bool,uint64_t,void*,MotorDecision&),void*,uint8_t max_pwm,uint32_t stall_ms);

constexpr uint32_t kMotorMaxMs = 10000;

// Composition calls these in order, with the legacy LED setup between them.
void createMotorMutex();
void beginMotors();
// Same function-pointer signatures and left/right order as fleetBegin.
void driveBoth(int left, int right, uint16_t ms);
void driveSpeed(int16_t leftCps, int16_t rightCps, uint16_t ms);
void configureSpeed(const FleetSpeedConfig &config);
void stopAllMotors();
// Local callbacks never wait for another task. BUSY retains only the existing
// short watchdog lease; no output or lease is renewed on failure.
protocol::Result tryStopMotors();
void driveSingle(bool left, int pct, uint32_t ms);
// The loop and independent 10 ms timer both enforce leases.
void motorService();
int32_t encoderCount(bool left);
int8_t motorPercent(bool left);
const FleetSpeedConfig &speedConfig();
// One report per existing fault latch; true denotes the left chassis wheel.
bool takeSpeedFault(bool left);

}  // namespace control
