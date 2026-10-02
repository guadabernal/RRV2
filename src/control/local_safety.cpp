#include "control/local_safety.h"
#include <algorithm>
#include <cmath>
namespace control { namespace local {
namespace {
bool same(const protocol::Revision &a,const protocol::Revision &b) {
  return a.config_epoch==b.config_epoch && a.calibration_revision==b.calibration_revision && protocol::equal(a.active_hash,b.active_hash);
}
bool fresh(uint64_t at,uint64_t now,uint16_t ms,uint64_t &until) {
  const uint64_t span=uint64_t(ms)*1000;
  if(!at || at>now || now-at>=span || at>UINT64_MAX-span)return false;
  until=std::min(until,at+span);return true;
}
void rotation(const double *q,double *r) {
  const double x=q[0],y=q[1],z=q[2],w=q[3];
  const double a[]={1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w),2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w),2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)};
  for(unsigned i=0;i<9;++i)r[i]=a[i];
}
}
bool inspect(const configuration::SafetyConfig &policy,const configuration::LocalConfig &cfg,
             const sensors::SensorSnapshot &s,const estimation::GridSnapshot &grid,uint64_t now,
             estimation::DecodedTof &scratch,Evidence &out) {
  Evidence next;next.valid_until=UINT64_MAX;next.input.now_us=now;
  out.reason=Reason::sensing;
  if(!same(policy.revision,cfg.revision) || !s.revision.present || !same(s.revision.value,cfg.revision) ||
     !same(grid.revision,cfg.revision) || grid.boot.robot_id!=cfg.robot_id || !grid.boot.boot_id ||
     !s.configuration_generation || grid.generation!=s.configuration_generation ||
     grid.status!=estimation::LocalStatus::ready || grid.estimate.status!=estimation::LocalStatus::ready ||
     grid.estimate.odom_epoch!=grid.odom_epoch || grid.estimate.observation.generation!=grid.generation ||
     !fresh(grid.estimate.observation.acquired_us,now,policy.state_ms,next.valid_until) ||
     !protocol::valid(grid.estimate.pose) || !cfg.tof_count || cfg.tof_count>3 || s.sample_count>4 || s.health_count>4)return false;
  next.input.pose=grid.estimate.pose;
  for(unsigned i=0;i<cfg.tof_count;++i) {
    const auto &geometry=cfg.tof[i];const sensors::SensorSample *sample=nullptr;bool healthy=false;
    for(unsigned j=0;j<s.sample_count;++j)if(s.samples[j].kind==sensors::SampleKind::tof && s.samples[j].sensor_id==geometry.sensor_id) {
      if(sample)return false;sample=&s.samples[j];
    }
    for(unsigned j=0;j<s.health_count;++j)if(s.health[j].kind==sensors::SampleKind::tof && s.health[j].sensor_id==geometry.sensor_id)
      healthy=s.health[j].state==sensors::SensorState::ready;
    if(!sample || !healthy || !sample->acquisition_id || !fresh(sample->acquired_us,now,policy.tof_ms,next.valid_until))return false;
    const estimation::LocalObservation meta={grid.boot,cfg.revision,grid.generation,sample->acquisition_id,sample->acquired_us};
    if(!estimation::decodeTof(geometry.sensor_id,sample->payload,meta,scratch) ||
       scratch.resolution!=geometry.rows*geometry.columns || geometry.rows!=geometry.columns ||
       (geometry.rows!=4 && geometry.rows!=8))return false;
    next.input.ages_us[next.input.age_count++]=now-sample->acquired_us;
    double r[9];rotation(geometry.rotation_xyzw,r);unsigned floorZones=0;
    for(unsigned z=0;z<scratch.resolution;++z) {
      const unsigned row=z/geometry.rows,col=z%geometry.rows;
      const unsigned h=geometry.horizontal_is_row?row:col,v=geometry.horizontal_is_row?col:row;
      const double az=(h-(geometry.rows-1)*.5)*geometry.horizontal_sign*geometry.horizontal_fov_rad/geometry.rows;
      const double el=(v-(geometry.rows-1)*.5)*geometry.vertical_sign*geometry.vertical_fov_rad/geometry.rows;
      const double raw[]={cos(el)*cos(az),cos(el)*sin(az),sin(el)};
      double dir[3]={};for(unsigned a=0;a<3;++a)for(unsigned b=0;b<3;++b)dir[a]+=r[a*3+b]*raw[b];
      const auto &zone=scratch.zones[z];const auto &target=zone.targets[0];
      const double range=target.distance_mm*.001*geometry.range_scale+geometry.range_offset_m;
      const bool valid=zone.targets_detected && (target.status==5 || target.status==9) &&
        range>=geometry.min_range_m && range<=geometry.max_range_m;
      // Same explicit base-z=0 floor plane as accepted calibrated projection.
      // Two downward zones per configured sensor must actually observe it.
      // 3cm is an unvalidated software tolerance, never physical certification.
      if(geometry.translation_m[2]>0 && dir[2]<-.05) {
        const double expected=-geometry.translation_m[2]/dir[2];
        if(expected>=geometry.min_range_m && expected<=geometry.max_range_m) {
          ++floorZones;
          if(!valid || fabs(geometry.translation_m[2]+range*dir[2])>.03){out.reason=Reason::cliff;return false;}
          continue;
        }
      }
      if(!valid)continue;
      const double x=geometry.translation_m[0]+range*dir[0],y=geometry.translation_m[1]+range*dir[1];
      const double angle=atan2(y,x),distance=hypot(x,y)*1000;
      if(x<=0)continue;
      unsigned sector=fabs(angle)<.25?0:angle>.8?3:angle<-.8?4:angle>0?1:2;
      auto &reading=next.input.ranges[sector];
      if(!reading.present || distance<reading.mm){reading.present=true;reading.mm=distance;}
    }
    if(floorZones<2){out.reason=Reason::cliff;return false;}
  }
  next.input.cliff.present=next.input.cliff.active=next.input.cliff.floor_ok=true;
  next.reason=Reason::ready;out=next;return true;
}
bool corridor(const configuration::SafetyConfig &p,const estimation::GridSnapshot &g,
              protocol::Velocity velocity,double horizon,Reason &reason) {
  reason=Reason::unknown;
  if(!g.cells || !g.width || !g.height || g.width>24 || g.height>24 ||
     g.capacity<size_t(g.width)*g.height || !isfinite(g.resolution_m) || g.resolution_m<=0 ||
     !protocol::valid(velocity) || velocity.v_mps<0 || fabs(velocity.v_mps)>p.max_speed_mps ||
     fabs(velocity.w_radps)>p.max_yaw_radps || !isfinite(horizon) || horizon<0 || horizon>1)return false;
  // No rear sensing: never admit reverse. Circular footprint keeps in-place
  // rotation inside its current footprint; translation needs known free cells.
  if(velocity.v_mps==0)return true;
  const double length=velocity.v_mps*horizon+p.margin_m;
  const double radius=p.radius_m+g.resolution_m*.7071067811865476+
    .5*velocity.v_mps*fabs(velocity.w_radps)*horizon*horizon;
  if(!isfinite(radius) || radius<=0 || !isfinite(length) || length>1)return false;
  const auto pose=g.estimate.pose;const double dx=cos(pose.yaw_rad)*length,dy=sin(pose.yaw_rad)*length;
  for(unsigned step=1;step<=4;++step) {
    const double x=pose.x_m+dx*step/4,y=pose.y_m+dy*step/4;
    if(x-radius<g.origin.x_m || y-radius<g.origin.y_m || x+radius>g.origin.x_m+g.width*g.resolution_m || y+radius>g.origin.y_m+g.height*g.resolution_m)return false;
    for(unsigned row=0;row<g.height;++row)for(unsigned col=0;col<g.width;++col) {
      const double cx=g.origin.x_m+(col+.5)*g.resolution_m,cy=g.origin.y_m+(row+.5)*g.resolution_m;
      if(hypot(cx-x,cy-y)>radius || hypot(cx-pose.x_m,cy-pose.y_m)<p.radius_m)continue;
      const int cell=g.cells[row*g.width+col];
      if(cell<0){reason=Reason::unknown;return false;}
      if(cell>=50){reason=Reason::obstacle;return false;}
    }
  }
  reason=Reason::ready;return true;
}
} }
