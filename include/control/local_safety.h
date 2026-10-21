#pragma once
#include "control/configuration.h"
#include "control/explorer.h"
#include "control/motors.h"
#include "estimation/local_grid.h"
#include "sensors/snapshot.h"
namespace navigation {struct Decision;struct Observation;}
namespace control {
namespace configuration {
// Separate from acquisition LocalConfig: applying geometry is not safety proof.
struct SafetyConfig {
  protocol::Revision revision{};
  double radius_m=0,max_speed_mps=0,max_yaw_radps=0,acceleration_mps2=0,margin_m=0;
  double cruise_mps=0,stall_s=0;
  uint16_t watchdog_ms=0,state_ms=0,tof_ms=0;
  uint8_t max_pwm=0;
  bool disconnected_local=false;
};
static_assert(sizeof(SafetyConfig)<=128,"detached safety policy bound");
}
namespace local {
enum class Reason:uint8_t { stopped,ready,configuration,sensing,cliff,obstacle,unknown,wheel,lease };
struct Evidence {
  exploration::Input input;
  uint64_t valid_until=0;
  Reason reason=Reason::sensing;
};
// Only trigonometric mounting terms are cached. Measurements, health, ranges,
// freshness and authority evidence are always recomputed from current inputs.
struct GeometryCache {
  struct Sensor {
    double quaternion[4]{}, horizontal_fov=0, vertical_fov=0;
    double rotation[9]{}, cos_az[8]{}, sin_az[8]{}, cos_el[8]{}, sin_el[8]{};
    uint32_t revision=0;
    uint8_t rows=0;
    int8_t horizontal_sign=0,vertical_sign=0;
    bool ready=false;
  } sensors[3];
  protocol::Revision revision{};
  bool ready=false;
};
// Loop-only scratch supplied by caller; no driver access or authority mutation.
bool inspect(const configuration::SafetyConfig &,const configuration::LocalConfig &,
             const sensors::SensorSnapshot &,const estimation::GridSnapshot &,uint64_t,
             estimation::DecodedTof &,Evidence &,GeometryCache *cache=nullptr);
bool corridor(const configuration::SafetyConfig &,const estimation::GridSnapshot &,
              protocol::Velocity,double horizon_s,Reason &,bool turn_envelope=false);
// Motor-mutex-owned arbiter bridge; internal control API, no network grant.
struct Command {
  bool start=false;
  protocol::Revision revision{};
  uint64_t token=0;
  uint64_t valid_until=0;
  uint16_t lease_ms=0;
  int16_t left=0,right=0;
  protocol::navigation::Key navigation{};
  uint64_t deadline=0;
};
struct Permit {
  protocol::Revision revision{};
  uint64_t generation=0,odom_epoch=0,reset_epoch=0;
  bool turn_allowed=false;
  uint64_t valid_until=0;
  double left_metres_per_count=0,right_metres_per_count=0,track_m=0;
  double max_speed_mps=0,max_yaw_radps=0,acceleration_mps2=0;
  uint8_t max_pwm=0;
  uint32_t stall_ms=0;
};
// Only the local sensor/grid supervisor publishes this detached control-owned
// cache. Tests that fake sensors must exercise that supervisor, not forge it.
protocol::Result publishPermit(const Permit &);
protocol::Result safetyEpoch(uint64_t &);
// Loop-only single producer; motor-locked timer/admission consumes the bounded
// mailbox. A token-specific cleanup cannot erase a broader sensing veto.
void requestVeto(uint64_t local_token);
protocol::Result active(uint64_t token);
protocol::Result authorize(bool stopped,uint64_t now,void *,MotorDecision &);
protocol::Result readPolicy(configuration::SafetyConfig &);
protocol::Result path(const navigation::Decision &,const navigation::Observation &);
struct PathCommand {
  const navigation::Decision *decision=nullptr;
  const navigation::Observation *observation=nullptr;
  uint64_t valid_until=0;
  uint16_t lease_ms=0;
  int16_t left=0,right=0;
};
protocol::Result authorizePath(bool,uint64_t,void *,MotorDecision &);
}
} // namespace control
