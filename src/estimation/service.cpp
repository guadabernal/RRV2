#include "estimation/service.h"
#include "estimation/local_grid.h"
#include "control/service.h"
#include "control/lifecycle.h"
#include "sensors/snapshot.h"
#include "sensors/demand.h"
#include "network/diagnostics.h"
#include <esp_timer.h>
#include <atomic>

namespace estimation {
namespace {
using protocol::Code;
// Explicit representation limits, not mounting/calibration defaults. All
// physical geometry comes from the validated projection. No PSRAM/heap required.
constexpr unsigned side=24, cellCount=side*side;
constexpr double resolution=.1, pi=3.14159265358979323846;
constexpr uint64_t consumer=0x4c4f43414c475249ULL;
constexpr uint64_t retryUs=1000000, demandUs=2000000;
// Supported decoded ranging bodies are <=3190B; the sole IMU producer emits45B.
// These internal consumer bounds do not change the public4096B snapshot contract.
constexpr size_t sensorBytes=3*3190+45;
constexpr size_t stackReserve=6144;
struct State {
  control::configuration::LocalConfig current;
  sensors::ConfigSnapshot requested;
  sensors::SensorSnapshot sensors;
  uint8_t backing[sensorBytes];
  DecodedTof decoded;
  Ray rays[64];
  TofGeometry geometry;
  LocalGrid grids[2];
  LocalOdometry odometry[2];
  NavigationState navigation;
  int8_t cells[2][cellCount], scratch[cellCount];
  protocol::BootIdentity boot{}, requestedBoot{};
  protocol::ResetBarrier barrier{};
  uint64_t generation=0, epoch=0, publication=0, lastClock=0, retryAt=0, deadline=0;
  uint64_t demandUntil=0, slotIds[3]{}, slotTimes[3]{}, anchoredAfter=0;
  unsigned active=0;
  bool started=false, configured=false, ready=false, pending=false, cancelled=false, demand=false;
};
static State state;
// Xtensa byte test_and_set retries a subword CAS. An aligned word strong CAS
// performs one attempt; a failed reader never waits or releases another owner.
alignas(uint32_t) static std::atomic<uint32_t> lock{0};
static_assert(__atomic_always_lock_free(sizeof(uint32_t),nullptr),"grid word guard must be lock-free");
static_assert(sizeof(lock)==4&&alignof(decltype(lock))>=4,"grid guard storage/alignment");
constexpr size_t ownerBytes=sizeof(State)+sizeof(lock)+(alignof(State)-1)+stackReserve;
static_assert(ownerBytes<=32768,"grid owner plus stack reserve exceeds default budget");
struct Guard {
  bool held;
  Guard(){uint32_t expected=0;held=lock.compare_exchange_strong(expected,1,std::memory_order_acquire,std::memory_order_relaxed);}
  ~Guard(){if(held)lock.store(0,std::memory_order_release);}
};
bool revisionEqual(const protocol::Revision &a,const protocol::Revision &b){
  return a.config_epoch==b.config_epoch&&a.calibration_revision==b.calibration_revision&&protocol::equal(a.active_hash,b.active_hash);
}
bool bootEqual(protocol::BootIdentity a,protocol::BootIdentity b){return a.robot_id==b.robot_id&&a.boot_id==b.boot_id;}
protocol::BootIdentity actualBoot(){
  const auto identity=diagnostics::snapshot().identity;
  if(identity.kind==protocol::IdentityKind::boot&&protocol::valid(identity.boot))return identity.boot;
  if(identity.kind==protocol::IdentityKind::connected&&protocol::valid(identity.connected))return {identity.connected.robot_id,identity.connected.boot_id};
  return {};
}
void releaseDemand(){if(state.demand){sensors::releaseDemand(consumer);state.demand=false;}state.demandUntil=0;}
void unavailable(){state.ready=false;state.configured=false;state.navigation={};releaseDemand();}
bool renewDemand(uint64_t now){
  if(state.demand&&now<state.demandUntil&&state.demandUntil-now>demandUs/2)return true;
  if(now>UINT64_MAX-demandUs)return false;
  if(!sensors::setDemand({consumer,sensors::DemandKind::mapping,now+demandUs,0}).ok())return false;
  state.demand=true;state.demandUntil=now+demandUs;return true;
}
void retireBarrier(){
  if(state.barrier.id&&control::validateReset(state.barrier).ok())control::finishReset(state.barrier,state.barrier.old_revision);
}
bool sensorCopy(){
  state.sensors.storage=state.backing;state.sensors.capacity=sizeof(state.backing);
  return sensors::snapshot(state.sensors)&&state.sensors.sample_count<=4&&state.sensors.health_count<=4;
}
bool applied(){return state.sensors.revision.present&&state.sensors.configuration_generation&&revisionEqual(state.sensors.revision.value,state.requested.local.revision);}
bool model(unsigned slot){
  const auto &t=state.requested.local.tof[slot];auto &g=state.geometry;g={};
  for(unsigned k=0;k<3;++k)g.translation[k]=t.translation_m[k];
  double x=t.rotation_xyzw[0],y=t.rotation_xyzw[1],z=t.rotation_xyzw[2],w=t.rotation_xyzw[3];
  const double matrix[9]={1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w),2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w),2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)};
  memcpy(g.rotation,matrix,sizeof(matrix));g.rows=t.rows;g.excluded_bottom_rows=t.exclude_bottom_rows;
  g.horizontal_is_row=t.horizontal_is_row;g.horizontal_sign=t.horizontal_sign;g.vertical_sign=t.vertical_sign;
  g.horizontal_fov=t.horizontal_fov_rad;g.vertical_fov=t.vertical_fov_rad;g.min_range=t.min_range_m;g.max_range=t.max_range_m;g.scale=t.range_scale;g.offset=t.range_offset_m;
  size_t n=0;int16_t empty[64]{};uint8_t status[64]{};
  return t.sensor_id==slot&&t.rows==t.columns&&project(g,empty,status,size_t(t.rows)*t.rows,state.rays,64,n);
}
bool prepare(protocol::BootIdentity boot,uint64_t generation){
  const auto &c=state.requested.local;
  if(!protocol::valid(boot)||c.robot_id!=boot.robot_id||c.local_grid_bytes<ownerBytes||!c.obstacle_freshness_ms||c.obstacle_freshness_ms>60000||c.swap_sides||!isfinite(c.tof_hz)||c.tof_hz<1||c.tof_hz>60||floor(c.tof_hz)!=c.tof_hz||!c.tof_count||c.tof_count>3||state.epoch==UINT64_MAX||state.publication==UINT64_MAX)return false;
  for(unsigned i=0;i<c.tof_count;++i)if((c.tof[i].rows==8&&c.tof_hz>15)||!model(i))return false;
  unsigned next=1-state.active;
  state.grids[next]=state.grids[state.active];state.odometry[next]=state.odometry[state.active];
  WheelGeometry wheels={pi*c.wheels[0].diameter_m/c.wheels[0].counts_per_rev,pi*c.wheels[1].diameter_m/c.wheels[1].counts_per_rev,c.track_width_m,c.wheels[0].encoder_sign,c.wheels[1].encoder_sign,1.};
  GridConfig config={resolution,side,side,c.local_grid_bytes,c.obstacle_freshness_ms};
  return state.odometry[next].reset(boot,c.revision,generation,wheels)&&state.grids[next].reset(config,boot,c.revision,generation,state.epoch+1,state.cells[next],state.scratch,cellCount);
}
void fail(uint64_t now){control::lifecycle::owner().failed();unavailable();state.cancelled=true;retireBarrier();state.retryAt=now+retryUs;}
void pending(uint64_t now,protocol::BootIdentity boot,bool current){
  if(!current||!bootEqual(boot,state.requestedBoot)||!control::configuration::equal(state.current,state.requested.local)||now>=state.deadline||now<state.deadline-5000000)fail(now);
  // Even cancelled operations retain their copied request until the reserved
  // terminal result is observed. No replacement of a still-live worker.
  const auto result=sensors::configure(state.requested,state.barrier);
  if(result.code==Code::busy)return;
  if(!result.ok()||state.cancelled){fail(now);state.pending=false;state.barrier={};return;}
  if(!control::validateReset(state.barrier).ok()){fail(now);state.pending=false;state.barrier={};return;}
  if(!sensorCopy()||!applied())return;
  if(!prepare(boot,state.sensors.configuration_generation)||!control::finishPreparedReset(state.barrier,state.requested.local.revision).ok()){
    fail(now);state.pending=false;state.barrier={};return;
  }
  // All potentially failing work is complete. This prepared swap cannot fail.
  state.active=1-state.active;state.boot=boot;state.generation=state.sensors.configuration_generation;++state.epoch;++state.publication;
  const int64_t committedAt=esp_timer_get_time();
  state.anchoredAfter=committedAt>0?uint64_t(committedAt):UINT64_MAX;
  control::lifecycle::owner().completed(state.barrier,state.requested.local.revision,committedAt>0?uint64_t(committedAt):0);
  state.pending=false;state.cancelled=false;state.barrier={};state.configured=true;state.ready=false;
  state.navigation={};
  memset(state.slotIds,0,sizeof(state.slotIds));memset(state.slotTimes,0,sizeof(state.slotTimes));
}
bool payloadInside(protocol::Bytes bytes){
  const uintptr_t p=reinterpret_cast<uintptr_t>(bytes.data),b=reinterpret_cast<uintptr_t>(state.backing);
  return p>=b&&p-b<=sizeof(state.backing)&&bytes.size<=sizeof(state.backing)-(p-b);
}
using StateCapture = bool (*)(protocol::StateSample &);
bool captureOdometry(uint64_t now,NavigationState &out,StateCapture capture){
  protocol::StateSample raw{};
  if(!capture(raw))return false;
  const int64_t after=esp_timer_get_time();
  if(after<=0||uint64_t(after)<now)return false;now=uint64_t(after);
  if(!revisionEqual(raw.stamp.revision,state.requested.local.revision)||!raw.stamp.acquisition_id||raw.stamp.acquired_us<=state.anchoredAfter||raw.stamp.acquired_us>now||now-raw.stamp.acquired_us>uint64_t(state.requested.local.obstacle_freshness_ms)*1000)return false;
  auto &odom=state.odometry[state.active];
  EncoderObservation encoder={{state.boot,raw.stamp.revision,state.generation,raw.stamp.acquisition_id,raw.stamp.acquired_us},raw.encoder_left,raw.encoder_right};
  const auto result=odom.observe(encoder,now);
  if(result==OdomResult::gap){unavailable();state.retryAt=now+retryUs;return false;}
  if(result!=OdomResult::accepted||!odom.poseAt(raw.stamp.acquired_us,out.pose))return false;
  out.sample=raw;out.odom=state.epoch;out.sensor=state.generation;state.navigation=out;return true;
}
void observe(uint64_t now){
  if(!sensorCopy()){state.ready=false;return;}
  if(!applied()||state.sensors.configuration_generation!=state.generation){unavailable();state.retryAt=now+retryUs;return;}
  NavigationState captured;
  if(!captureOdometry(now,captured,control::captureState)){state.ready=false;return;}
  now=uint64_t(esp_timer_get_time());
  auto &odom=state.odometry[state.active];auto &grid=state.grids[state.active];
  const auto centre=captured.pose;
  bool seen[3]{},healthy[3]{};state.ready=false;
  for(size_t i=0;i<state.sensors.health_count;++i){const auto &h=state.sensors.health[i];
    if(h.kind==sensors::SampleKind::tof&&h.sensor_id<state.requested.local.tof_count&&h.state==sensors::SensorState::ready)healthy[h.sensor_id]=true;
  }
  for(size_t i=0;i<state.sensors.sample_count;++i){
    const auto &sample=state.sensors.samples[i];if(sample.kind!=sensors::SampleKind::tof)continue;
    unsigned slot=sample.sensor_id;if(slot>=state.requested.local.tof_count||seen[slot]||!healthy[slot])return;seen[slot]=true;
    if(!sample.acquisition_id||sample.acquired_us<=state.anchoredAfter||sample.acquired_us>now||now-sample.acquired_us>uint64_t(state.requested.local.obstacle_freshness_ms)*1000||!payloadInside(sample.payload))return;
    if(sample.acquisition_id==state.slotIds[slot]){if(sample.acquired_us!=state.slotTimes[slot])return;continue;}
    if(sample.acquisition_id<state.slotIds[slot]||sample.acquired_us<=state.slotTimes[slot])return;
    protocol::Pose2 pose{};if(!odom.poseAt(sample.acquired_us,pose))return;
    LocalObservation meta={state.boot,state.requested.local.revision,state.generation,sample.acquisition_id,sample.acquired_us};
    if(!decodeTof(uint8_t(slot),sample.payload,meta,state.decoded)||state.decoded.ranging_freq!=state.requested.local.tof_hz||!model(slot))return;
    size_t count=0;if(!project(state.geometry,uint8_t(slot),state.decoded,state.rays,64,count))return;
    const double c=cos(pose.yaw_rad),s=sin(pose.yaw_rad);
    for(size_t r=0;r<count;++r){auto &ray=state.rays[r];double ox=ray.origin_x,oy=ray.origin_y,hx=ray.hit_x,hy=ray.hit_y;
      ray.origin_x=pose.x_m+c*ox-s*oy;ray.origin_y=pose.y_m+s*ox+c*oy;ray.hit_x=pose.x_m+c*hx-s*hy;ray.hit_y=pose.y_m+s*hx+c*hy;
    }
    if(!grid.integrate(uint8_t(slot),meta,state.rays,count,centre,now))return;
    state.slotIds[slot]=sample.acquisition_id;state.slotTimes[slot]=sample.acquired_us;
    if(state.publication==UINT64_MAX){unavailable();return;}++state.publication;
  }
  for(unsigned i=0;i<state.requested.local.tof_count;++i)if(!seen[i]||!state.slotIds[i])return;
  uint64_t before=grid.revision();if(!grid.expire(now))return;
  if(grid.revision()!=before){if(state.publication==UINT64_MAX){unavailable();return;}++state.publication;}
  state.ready=true;
}
}
void begin(){Guard guard;if(guard.held)state.started=true;}
protocol::Result captureNavigationAnchor(NavigationState &out){
  Guard guard;if(!guard.held)return {Code::busy};
  const int64_t at=esp_timer_get_time();
  if(at<=0||!state.ready||!state.configured||state.pending||!control::configurationMatches(state.requested.local.revision))return {Code::not_ready};
  if(!sensors::snapshotHealth(state.sensors)||!applied()||state.sensors.configuration_generation!=state.generation)return {Code::not_ready};
  NavigationState next;
  if(!captureOdometry(uint64_t(at),next,control::tryCaptureAnchorState))return {Code::not_ready};
  if(!next.sample.stamp.native_epoch)return {Code::not_ready};
  out=next;return {Code::ok};
}
bool navigationState(NavigationState &out){
  Guard guard;if(!guard.held||!state.ready||!state.configured||state.pending||!state.navigation.sample.stamp.acquisition_id)return false;
  const int64_t at=esp_timer_get_time();const auto acquired=state.navigation.sample.stamp.acquired_us;
  if(at<=0||uint64_t(at)<acquired||uint64_t(at)-acquired>=uint64_t(state.requested.local.obstacle_freshness_ms)*1000||
     !control::configurationMatches(state.requested.local.revision)||!sensors::snapshotHealth(state.sensors)||!applied()||
     state.sensors.configuration_generation!=state.generation)return false;
  out=state.navigation;return true;
}
protocol::Result requestReset(){
  Guard guard;if(!guard.held||state.pending)return {Code::busy};
  const int64_t clock=esp_timer_get_time();const auto boot=actualBoot();
  if(!state.started||clock<=0||uint64_t(clock)>UINT64_MAX-5000000||
     !control::readLocalConfig(state.current).ok()||!protocol::valid(boot))return {Code::not_ready};
  state.requested.local=state.current;state.requestedBoot=boot;
  if(!prepare(boot,1))return {Code::failed};
  protocol::ResetBarrier barrier{};const auto result=control::beginReset(barrier);if(!result.ok())return result;
  state.barrier=barrier;state.pending=true;state.cancelled=false;state.ready=false;
  state.deadline=uint64_t(clock)+5000000;return {Code::ok};
}
void service(){
  Guard guard;if(!guard.held||!state.started)return;
  const int64_t clock=esp_timer_get_time();
  if(clock<=0){if(state.pending)fail(state.lastClock);else unavailable();return;}
  const uint64_t now=uint64_t(clock);bool backwards=now<state.lastClock;state.lastClock=now;
  const auto boot=actualBoot();const bool current=control::readLocalConfig(state.current).ok()&&protocol::valid(boot)&&state.current.robot_id==boot.robot_id;
  if(backwards){if(state.pending)fail(now);else unavailable();state.retryAt=now+retryUs;}
  if(state.pending){pending(now,boot,current);return;}
  if(!current){unavailable();return;}
  if(state.configured&&(!bootEqual(boot,state.boot)||!control::configuration::equal(state.current,state.requested.local)))unavailable();
  if(state.configured){if(!renewDemand(now)){unavailable();return;}observe(now);return;}
  if(now<state.retryAt)return;state.retryAt=now+retryUs;
  state.requested.local=state.current;state.requestedBoot=boot;
  if(!prepare(boot,1))return;
  protocol::ResetBarrier barrier{};if(!control::beginReset(barrier).ok())return;
  state.barrier=barrier;state.pending=true;state.cancelled=false;state.deadline=now+5000000;
  if(!renewDemand(now)){fail(now);state.pending=false;state.barrier={};return;}
  pending(now,boot,true);
}
bool snapshot(GridSnapshot &out){
  Guard guard;if(!guard.held||!state.ready||!state.configured)return false;
  const int64_t clock=esp_timer_get_time();if(clock<=0||uint64_t(clock)<state.lastClock)return false;
  uint64_t now=uint64_t(clock),age=uint64_t(state.requested.local.obstacle_freshness_ms)*1000;
  LocalEstimate estimate{};
  if(!state.odometry[state.active].snapshot(now,estimate)||estimate.status==LocalStatus::gap||!estimate.age_us.present||estimate.age_us.value>age)return false;
  for(unsigned i=0;i<state.requested.local.tof_count;++i)if(now<state.slotTimes[i]||now-state.slotTimes[i]>age)return false;
  // Synchronized sensor read only; never call loop-owned control from a reader.
  if(!sensors::snapshotHealth(state.sensors)||!applied()||state.sensors.configuration_generation!=state.generation)return false;
  const uintptr_t p=reinterpret_cast<uintptr_t>(out.cells),b=reinterpret_cast<uintptr_t>(&state);
  if(!p||out.capacity>UINTPTR_MAX-p||!(p+out.capacity<=b||p>=b+sizeof(state)))return false;
  for(unsigned slot=0;slot<state.requested.local.tof_count;++slot){
    bool healthy=false;
    for(size_t i=0;i<state.sensors.health_count;++i){const auto &h=state.sensors.health[i];
      if(h.kind==sensors::SampleKind::tof&&h.sensor_id==slot&&h.state==sensors::SensorState::ready)healthy=true;
    }
    if(!healthy)return false;
  }
  // Read linearization point: only the full committed control revision is
  // current proof. No loop-owned parser/arbiter access from snapshot readers.
  if(!control::configurationMatches(state.requested.local.revision))return false;
  if(!state.grids[state.active].snapshot(now,out))return false;
  out.grid_revision=state.publication;out.odom_epoch=state.epoch;out.status=LocalStatus::ready;out.estimate=estimate;out.estimate.status=LocalStatus::ready;return true;
}
} // namespace estimation
