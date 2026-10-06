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
             estimation::DecodedTof &scratch,Evidence &out,GeometryCache *cache) {
  Evidence next;next.valid_until=UINT64_MAX;next.input.now_us=now;
  out.reason=Reason::sensing;
  if(!same(policy.revision,cfg.revision) || !s.revision.present || !same(s.revision.value,cfg.revision) ||
     !same(grid.revision,cfg.revision) || grid.boot.robot_id!=cfg.robot_id || !grid.boot.boot_id ||
     !s.configuration_generation || grid.generation!=s.configuration_generation ||
     grid.status!=estimation::LocalStatus::ready || grid.estimate.status!=estimation::LocalStatus::ready ||
     !grid.odom_epoch || grid.estimate.odom_epoch!=grid.odom_epoch ||
     grid.estimate.observation.boot.robot_id!=grid.boot.robot_id || grid.estimate.observation.boot.boot_id!=grid.boot.boot_id ||
     !same(grid.estimate.observation.revision,cfg.revision) || !grid.estimate.observation.acquisition_id || grid.estimate.observation.generation!=grid.generation ||
     !fresh(grid.estimate.observation.acquired_us,now,policy.state_ms,next.valid_until) ||
     !protocol::valid(grid.estimate.pose) || !cfg.tof_count || cfg.tof_count>3 || s.sample_count>4 || s.health_count>4)return false;
  next.input.pose=grid.estimate.pose;
  if(cache && (!cache->ready || !same(cache->revision,cfg.revision))) {
    for(auto &sensor:cache->sensors)sensor.ready=false;
    cache->revision=cfg.revision;cache->ready=true;
  }
  for(unsigned i=0;i<cfg.tof_count;++i) {
    const auto &geometry=cfg.tof[i];const sensors::SensorSample *sample=nullptr;bool healthy=false;unsigned healthCount=0;
    if(geometry.sensor_id>=3)return false;
    const auto &mapped=grid.observations[geometry.sensor_id];
    if(!mapped.present || mapped.value.boot.robot_id!=grid.boot.robot_id || mapped.value.boot.boot_id!=grid.boot.boot_id ||
       !same(mapped.value.revision,cfg.revision) || mapped.value.generation!=grid.generation || !mapped.value.acquisition_id ||
       !fresh(mapped.value.acquired_us,now,policy.tof_ms,next.valid_until))return false;
    for(unsigned j=0;j<s.sample_count;++j)if(s.samples[j].kind==sensors::SampleKind::tof && s.samples[j].sensor_id==geometry.sensor_id) {
      if(sample)return false;sample=&s.samples[j];
    }
    for(unsigned j=0;j<s.health_count;++j)if(s.health[j].kind==sensors::SampleKind::tof && s.health[j].sensor_id==geometry.sensor_id)
      {++healthCount;healthy=s.health[j].state==sensors::SensorState::ready;}
    if(!sample || !healthy || healthCount!=1 || !sample->acquisition_id || mapped.value.acquisition_id>sample->acquisition_id || mapped.value.acquired_us>sample->acquired_us || !fresh(sample->acquired_us,now,policy.tof_ms,next.valid_until))return false;
    const estimation::LocalObservation meta={grid.boot,cfg.revision,grid.generation,sample->acquisition_id,sample->acquired_us};
    if(!estimation::decodeTof(geometry.sensor_id,sample->payload,meta,scratch) ||
       scratch.resolution!=geometry.rows*geometry.columns || geometry.rows!=geometry.columns ||
       (geometry.rows!=4 && geometry.rows!=8))return false;
    next.input.ages_us[next.input.age_count++]=now-sample->acquired_us;
    double r[9];unsigned floorZones=0;
    GeometryCache::Sensor *model=cache?&cache->sensors[i]:nullptr;
    if(model) {
      bool sameModel=model->ready && model->revision==geometry.revision && model->rows==geometry.rows &&
        model->horizontal_sign==geometry.horizontal_sign && model->vertical_sign==geometry.vertical_sign &&
        model->horizontal_fov==geometry.horizontal_fov_rad && model->vertical_fov==geometry.vertical_fov_rad;
      for(unsigned q=0;q<4;++q)sameModel=sameModel && model->quaternion[q]==geometry.rotation_xyzw[q];
      if(!sameModel) {
        model->ready=false;model->revision=geometry.revision;model->rows=geometry.rows;
        model->horizontal_sign=geometry.horizontal_sign;model->vertical_sign=geometry.vertical_sign;
        model->horizontal_fov=geometry.horizontal_fov_rad;model->vertical_fov=geometry.vertical_fov_rad;
        for(unsigned q=0;q<4;++q)model->quaternion[q]=geometry.rotation_xyzw[q];
        rotation(geometry.rotation_xyzw,model->rotation);
        for(unsigned v=0;v<geometry.rows;++v) {
          const double az=(v-(geometry.rows-1)*.5)*geometry.horizontal_sign*geometry.horizontal_fov_rad/geometry.rows;
          const double el=(v-(geometry.rows-1)*.5)*geometry.vertical_sign*geometry.vertical_fov_rad/geometry.rows;
          model->cos_az[v]=cos(az);model->sin_az[v]=sin(az);model->cos_el[v]=cos(el);model->sin_el[v]=sin(el);
        }
        model->ready=true;
      }
    } else rotation(geometry.rotation_xyzw,r);
    const double *rotationMatrix=model?model->rotation:r;
    for(unsigned z=0;z<scratch.resolution;++z) {
      const unsigned row=z/geometry.rows,col=z%geometry.rows;
      const unsigned h=geometry.horizontal_is_row?row:col,v=geometry.horizontal_is_row?col:row;
      double raw[3];
      if(model) {
        raw[0]=model->cos_el[v]*model->cos_az[h];raw[1]=model->cos_el[v]*model->sin_az[h];raw[2]=model->sin_el[v];
      } else {
        const double az=(h-(geometry.rows-1)*.5)*geometry.horizontal_sign*geometry.horizontal_fov_rad/geometry.rows;
        const double el=(v-(geometry.rows-1)*.5)*geometry.vertical_sign*geometry.vertical_fov_rad/geometry.rows;
        raw[0]=cos(el)*cos(az);raw[1]=cos(el)*sin(az);raw[2]=sin(el);
      }
      double dir[3]={};for(unsigned a=0;a<3;++a)for(unsigned b=0;b<3;++b)dir[a]+=rotationMatrix[a*3+b]*raw[b];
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
namespace {
struct Point { double x,y; };
double square(double x){return x*x;}
// Clip one convex cell to the straight swept rectangle. The maximum squared
// distance from the initial centre occurs at a vertex, so no interior hole can
// evade the initial-footprint subtraction.
unsigned clip(const Point *in,unsigned n,Point *out,unsigned axis,double edge,bool lower) {
  unsigned count=0;
  for(unsigned i=0;i<n;++i) {
    const Point a=in[i],b=in[(i+1)%n];const double av=axis?a.y:a.x,bv=axis?b.y:b.x;
    const bool ai=lower?av>=edge:av<=edge,bi=lower?bv>=edge:bv<=edge;
    if(ai)out[count++]=a;
    if(ai!=bi){const double t=(edge-av)/(bv-av);out[count++]={a.x+t*(b.x-a.x),a.y+t*(b.y-a.y)};}
  }
  return count;
}
bool inside(const Point *p,Point q) {
  for(unsigned i=0;i<4;++i){const auto a=p[i],b=p[(i+1)%4];
    if((b.x-a.x)*(q.y-a.y)-(b.y-a.y)*(q.x-a.x)<=1e-14)return false;}
  return true;
}
bool outside(Point p,Point initial,double radius) {
  return square(p.x-initial.x)+square(p.y-initial.y)>square(radius)+1e-14;
}
bool disc(const Point *cell,Point c,double r,Point initial,double initialRadius,bool occupied) {
  auto admitted=[&](Point p){return occupied || outside(p,initial,initialRadius);};
  for(unsigned i=0;i<4;++i) {
    Point a=cell[i],b=cell[(i+1)%4];
    if(square(a.x-c.x)+square(a.y-c.y)<square(r)-1e-14 && admitted(a))return true;
    const double dx=b.x-a.x,dy=b.y-a.y,ox=a.x-c.x,oy=a.y-c.y;
    const double aa=dx*dx+dy*dy,bb=2*(ox*dx+oy*dy),cc=ox*ox+oy*oy-r*r;
    const double d=bb*bb-4*aa*cc;
    if(d>1e-16)for(int sign=-1;sign<=1;sign+=2){const double t=(-bb+sign*sqrt(d))/(2*aa);
      if(t>=0 && t<=1 && admitted({a.x+t*dx,a.y+t*dy}))return true;}
  }
  // Remaining maximum on a clipped circle arc is its farthest point from the
  // initial centre (or any interior point when the two centres coincide).
  double dx=c.x-initial.x,dy=c.y-initial.y,d=hypot(dx,dy);
  Point far=d>0?Point{c.x+r*dx/d,c.y+r*dy/d}:Point{c.x+r,c.y};
  return (inside(cell,far)&&admitted(far)) || (inside(cell,c)&&admitted(c));
}
bool segment(const configuration::SafetyConfig &p,const estimation::GridSnapshot &g,
             Point a,Point b,double radius,Reason &reason) {
  const Point initial{g.estimate.pose.x_m,g.estimate.pose.y_m};
  const double length=hypot(b.x-a.x,b.y-a.y),ux=length?(b.x-a.x)/length:1,uy=length?(b.y-a.y)/length:0;
  auto local=[&](Point q){return Point{(q.x-a.x)*ux+(q.y-a.y)*uy,-(q.x-a.x)*uy+(q.y-a.y)*ux};};
  Point start=local(initial);
  // Grid boundary uses the real sweep radius, never cell-centre inflation.
  if(std::min(a.x,b.x)-radius<g.origin.x_m || std::min(a.y,b.y)-radius<g.origin.y_m ||
     std::max(a.x,b.x)+radius>g.origin.x_m+g.width*g.resolution_m ||
     std::max(a.y,b.y)+radius>g.origin.y_m+g.height*g.resolution_m)return false;
  for(unsigned row=0;row<g.height;++row)for(unsigned col=0;col<g.width;++col) {
    const int value=g.cells[row*g.width+col];if(value>=0 && value<50)continue;
    const double x=g.origin.x_m+col*g.resolution_m,y=g.origin.y_m+row*g.resolution_m,z=g.resolution_m;
    Point cell[4]={local({x,y}),local({x+z,y}),local({x+z,y+z}),local({x,y+z})};
    Point one[12],two[12];for(unsigned i=0;i<4;++i)one[i]=cell[i];
    unsigned n=clip(one,4,two,0,0,true);n=clip(two,n,one,0,length,false);
    n=clip(one,n,two,1,-radius,true);n=clip(two,n,one,1,radius,false);
    double area=0;for(unsigned i=0;i<n;++i)area+=one[i].x*one[(i+1)%n].y-one[i].y*one[(i+1)%n].x;
    bool affected=false;
    if(area>1e-14)for(unsigned i=0;i<n;++i)if(value>=50 || outside(one[i],start,p.radius_m)){affected=true;break;}
    affected=affected || disc(cell,{0,0},radius,start,p.radius_m,value>=50) ||
      disc(cell,{length,0},radius,start,p.radius_m,value>=50);
    if(affected){reason=value<0?Reason::unknown:Reason::obstacle;return false;}
  }
  return true;
}
}
bool corridor(const configuration::SafetyConfig &p,const estimation::GridSnapshot &g,
              protocol::Velocity velocity,double horizon,Reason &reason,bool envelope) {
  reason=Reason::unknown;
  if(!g.cells || !g.width || !g.height || g.width>24 || g.height>24 ||
     g.capacity<size_t(g.width)*g.height || !isfinite(g.resolution_m) || g.resolution_m<=0 ||
     !protocol::valid(g.estimate.pose) || !protocol::valid(g.origin) ||
     !isfinite(p.radius_m) || p.radius_m<=0 || p.radius_m>1 || !isfinite(p.margin_m) || p.margin_m<0 || p.margin_m>1 ||
     !protocol::valid(velocity) || velocity.v_mps<0 || fabs(velocity.v_mps)>p.max_speed_mps ||
     fabs(velocity.w_radps)>p.max_yaw_radps || !isfinite(horizon) || horizon<0 || horizon>1)return false;
  const auto pose=g.estimate.pose;Point initial{pose.x_m,pose.y_m};
  const double v=velocity.v_mps,w=velocity.w_radps,angle=w*horizon;
  if(fabs(angle)>6)return false;
  auto world=[&](Point a){return Point{initial.x+a.x*cos(pose.yaw_rad)-a.y*sin(pose.yaw_rad),
                                    initial.y+a.x*sin(pose.yaw_rad)+a.y*cos(pose.yaw_rad)};};
  if(envelope) {
    // Covers every |yaw| <= supplied bound, including the straight case and a
    // stopping-margin continuation in the terminal heading. This optional
    // remote-turn permission may fail while straight permission remains valid.
    const double deviation=.5*v*fabs(w)*horizon*horizon+p.margin_m*std::min(1.,fabs(angle));
    if(!segment(p,g,initial,world({v*horizon+p.margin_m,0}),p.radius_m+deviation,reason))return false;
  } else if(w==0 || v==0) {
    if(!segment(p,g,initial,world({v*horizon+(v?p.margin_m:0),0}),p.radius_m,reason))return false;
  } else {
    // Sixteen complete chord capsules cover the circular centre path with the
    // exact sagitta bound. No sampling-only gaps; uncertain extra area vetoes.
    Point prior=initial;const double r=v/w;
    const double error=fabs(r)*(1-cos(angle/32));
    for(unsigned i=1;i<=16;++i){const double t=angle*i/16;Point next=world({r*sin(t),r*(1-cos(t))});
      if(!segment(p,g,prior,next,p.radius_m+error,reason))return false;prior=next;}
    Point end=world({r*sin(angle)+p.margin_m*cos(angle),r*(1-cos(angle))+p.margin_m*sin(angle)});
    if(!segment(p,g,prior,end,p.radius_m,reason))return false;
  }
  reason=Reason::ready;return true;
}
} }
