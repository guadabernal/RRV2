#include "estimation/local_grid.h"
#include <limits.h>
#include <stdint.h>
#include <stdlib.h>

namespace estimation {
namespace {
constexpr double pi = 3.14159265358979323846;
bool finiteBound(double v) { return isfinite(v) && fabs(v) <= 1000000.; }
bool poseValid(protocol::Pose2 p) { return finiteBound(p.x_m) && finiteBound(p.y_m) && isfinite(p.yaw_rad); }
bool revisionValid(const protocol::Revision &r) { return r.config_epoch && r.calibration_revision && !protocol::zero(r.active_hash); }
bool same(const protocol::Revision &a, const protocol::Revision &b) {
  return a.config_epoch == b.config_epoch && a.calibration_revision == b.calibration_revision && protocol::equal(a.active_hash, b.active_hash);
}
bool same(protocol::BootIdentity a, protocol::BootIdentity b) { return a.robot_id == b.robot_id && a.boot_id == b.boot_id; }
bool matches(const LocalObservation &m, protocol::BootIdentity b, const protocol::Revision &r, uint64_t g, uint64_t now, uint64_t max_age) {
  return same(m.boot,b) && same(m.revision,r) && m.generation == g && m.acquisition_id && m.acquired_us && m.acquired_us <= now && now-m.acquired_us <= max_age;
}
double wrap(double a) { return atan2(sin(a),cos(a)); }
bool overlap(const void *a, size_t n, const void *b, size_t m) {
  uintptr_t x = reinterpret_cast<uintptr_t>(a), y = reinterpret_cast<uintptr_t>(b);
  return n > UINTPTR_MAX-x || m > UINTPTR_MAX-y || (x < y+m && y < x+n);
}
bool delta(int32_t a, int32_t b, int64_t &out) {
  uint32_t raw = uint32_t(a)-uint32_t(b);
  if (raw == 0x80000000u) return false;
  out = raw < 0x80000000u ? int64_t(raw) : int64_t(raw)-0x100000000LL;
  return true;
}
uint16_t u16(const uint8_t *p) { return uint16_t(p[0]) | uint16_t(p[1])<<8; }
uint32_t u32(const uint8_t *p) { return uint32_t(p[0]) | uint32_t(p[1])<<8 | uint32_t(p[2])<<16 | uint32_t(p[3])<<24; }
bool observationValid(const LocalObservation &m) {
  return protocol::valid(m.boot) && revisionValid(m.revision) && m.generation && m.acquisition_id && m.acquired_us;
}
}

bool decodeTof(uint8_t sensor,protocol::Bytes body,const LocalObservation &meta,DecodedTof &out) {
  if(sensor>=3 || !observationValid(meta) || !body.data || body.size<22 || body.size>3190) return false;
  const uint8_t *p=body.data;
  if(p[0]!=1 || p[1]!=1 || (p[11]!=16 && p[11]!=64) || p[12]<1 || p[12]>4 || p[21]>32) return false;
  const size_t zones=p[11],targets=p[12],tag=p[21];
  if(body.size!=22+tag+zones*9+zones*targets*10) return false;
  if(overlap(body.data,body.size,&out,sizeof(out))) return false;
  const LocalObservation captured=meta;
  memset(&out,0,sizeof(out));auto &next=out;next.observation=captured;next.sensor_id=sensor;
  next.wire_sequence=u32(p+2);next.serialized_ms=u32(p+6);
  next.silicon_temp=int8_t(p[10]<128 ? int(p[10]):int(p[10])-256);
  next.resolution=p[11];next.targets_per_zone=p[12];next.led_state=p[13];next.led_duty=p[14];next.led_transition=p[15];
  next.sharpener=p[16];next.target_order=p[17];next.ranging_mode=p[18];next.integration_ms=p[19];next.ranging_freq=p[20];
  next.tag_size=uint8_t(tag);memcpy(next.tag,p+22,tag);
  size_t at=22+tag;
  for(size_t z=0;z<zones;++z,at+=9) {next.zones[z].ambient=u32(p+at);next.zones[z].spads=u32(p+at+4);next.zones[z].targets_detected=p[at+8];}
  for(size_t z=0;z<zones;++z) for(size_t t=0;t<targets;++t,at+=10) {
    auto &target=next.zones[z].targets[t];target.signal=u32(p+at);target.sigma=u16(p+at+4);
    const uint16_t raw=u16(p+at+6);target.distance_mm=int16_t(raw<32768 ? int32_t(raw):int32_t(raw)-65536);
    target.status=p[at+8];target.reflectance=p[at+9];
  }
  return true;
}

bool project(const TofGeometry &geometry,uint8_t expected,const DecodedTof &frame,Ray *out,size_t capacity,size_t &count) {
  if(expected>=3 || frame.sensor_id!=expected || !observationValid(frame.observation) ||
     (frame.resolution!=16 && frame.resolution!=64) || frame.resolution!=size_t(geometry.rows)*geometry.rows ||
     frame.targets_per_zone<1 || frame.targets_per_zone>4 || frame.tag_size>32) return false;
  int16_t mm[64];uint8_t status[64];
  for(unsigned z=0;z<frame.resolution;++z) {
    mm[z]=frame.zones[z].targets[0].distance_mm;status[z]=frame.zones[z].targets[0].status;
  }
  return project(geometry,mm,status,frame.resolution,out,capacity,count);
}

bool project(const TofGeometry &g, const int16_t *mm, const uint8_t *st, size_t zones,
             Ray *out, size_t capacity, size_t &count) {
  if ((g.rows != 4 && g.rows != 8) || zones != size_t(g.rows)*g.rows || !mm || !st || !out || capacity < zones ||
      g.excluded_bottom_rows > g.rows || abs(g.horizontal_sign) != 1 || abs(g.vertical_sign) != 1 ||
      !isfinite(g.horizontal_fov) || g.horizontal_fov <= 0 || g.horizontal_fov > pi ||
      !isfinite(g.vertical_fov) || g.vertical_fov <= 0 || g.vertical_fov > pi ||
      !isfinite(g.min_range) || !isfinite(g.max_range) || g.min_range < 0 || g.max_range <= g.min_range || g.max_range > 1000 ||
      !isfinite(g.scale) || g.scale <= 0 || g.scale > 1000 || !finiteBound(g.offset)) return false;
  for (double v : g.translation) if (!finiteBound(v)) return false;
  for (double v : g.rotation) if (!isfinite(v)) return false;
  // Canonical quaternions permit squared-norm error <=1e-6. Their unnormalized
  // host-compatible matrices can have Gram/determinant error <=4.000004e-6.
  // This narrow derived tolerance still rejects non-rigid/reflected geometry.
  for (unsigned i=0;i<3;++i) for (unsigned j=0;j<3;++j) {
    double dot=0; for (unsigned k=0;k<3;++k) dot += g.rotation[3*i+k]*g.rotation[3*j+k];
    if (fabs(dot-(i==j ? 1.:0.)) > 5e-6) return false;
  }
  const double *r=g.rotation;
  double det=r[0]*(r[4]*r[8]-r[5]*r[7])-r[1]*(r[3]*r[8]-r[5]*r[6])+r[2]*(r[3]*r[7]-r[4]*r[6]);
  if (fabs(det-1.) > 5e-6) return false;
  if(overlap(out,zones*sizeof(Ray),mm,zones*sizeof(*mm)) || overlap(out,zones*sizeof(Ray),st,zones) || overlap(out,zones*sizeof(Ray),&g,sizeof(g))) return false;
  // Complete prevalidation followed by bounded write pass avoids large stack staging.
  size_t n=0;
  for(unsigned pass=0;pass<2;++pass){n=0;
  for (size_t zone=0; zone<zones; ++zone) {
    if (mm[zone]<=0 || (st[zone]!=5 && st[zone]!=9)) continue;
    double d=double(mm[zone])*.001*g.scale+g.offset;
    if (d<=0 || d<g.min_range || d>g.max_range) continue;
    unsigned row=zone/g.rows, col=zone%g.rows;
    unsigned h=g.horizontal_is_row ? row:col, v=g.horizontal_is_row ? col:row;
    unsigned bottom=g.vertical_sign>0 ? v:g.rows-1-v;
    if (bottom<g.excluded_bottom_rows) continue;
    double az=(h-(g.rows-1)*.5)*g.horizontal_sign*g.horizontal_fov/g.rows;
    double el=(v-(g.rows-1)*.5)*g.vertical_sign*g.vertical_fov/g.rows;
    double direction[3]={cos(el)*cos(az),cos(el)*sin(az),sin(el)}, hit[3];
    for (unsigned i=0;i<3;++i) {
      hit[i]=g.translation[i];
      for (unsigned k=0;k<3;++k) hit[i]+=d*r[3*i+k]*direction[k];
      if (!finiteBound(hit[i])) return false;
    }
    if (g.translation[2]>0 && hit[2]<=0) continue;
    if(pass)out[n]={g.translation[0],g.translation[1],hit[0],hit[1],uint8_t(st[zone]==5 ? 10:5)};
    ++n;
  }}
  count=n; return true;
}

bool LocalOdometry::reset(protocol::BootIdentity b, const protocol::Revision &r, uint64_t g,
                          const WheelGeometry &w, protocol::Pose2 origin) {
  if (!protocol::valid(b) || !revisionValid(r) || !g || epoch_==UINT64_MAX || !poseValid(origin) ||
      !isfinite(w.metres_per_left_tick) || w.metres_per_left_tick<=0 || w.metres_per_left_tick>1 ||
      !isfinite(w.metres_per_right_tick) || w.metres_per_right_tick<=0 || w.metres_per_right_tick>1 ||
      !isfinite(w.track_m) || w.track_m<.001 || w.track_m>100 ||
      !isfinite(w.max_step_m) || w.max_step_m<=0 || w.max_step_m>100 || abs(w.left_sign)!=1 || abs(w.right_sign)!=1) return false;
  wheels_=w; boot_=b; revision_=r; generation_=g; ++epoch_;
  pose_=origin; pose_.yaw_rad=wrap(origin.yaw_rad);
  anchored_=false; gap_=false; history_count_=0; last_={}; return true;
}
OdomResult LocalOdometry::observe(const EncoderObservation &s, uint64_t now) {
  if (!epoch_ || gap_ || !matches(s.meta,boot_,revision_,generation_,now,500000)) return OdomResult::rejected;
  if (!anchored_) { last_=s; anchored_=true; history_[0]={s.meta.acquired_us,pose_}; history_count_=1; return OdomResult::accepted; }
  if (s.meta.acquisition_id<=last_.meta.acquisition_id || s.meta.acquired_us<=last_.meta.acquired_us) return OdomResult::rejected;
  int64_t l=0,r=0;
  if (!delta(s.left,last_.left,l) || !delta(s.right,last_.right,r)) { gap_=true; return OdomResult::gap; }
  double dl=l*wheels_.metres_per_left_tick*wheels_.left_sign, dr=r*wheels_.metres_per_right_tick*wheels_.right_sign;
  if (fabs(dl)>wheels_.max_step_m || fabs(dr)>wheels_.max_step_m) { gap_=true; return OdomResult::gap; }
  if (s.meta.acquired_us-last_.meta.acquired_us>500000) { gap_=true; return OdomResult::gap; }
  double ds=(dl+dr)*.5, turn=(dr-dl)/wheels_.track_m;
  double scale=fabs(turn)>1e-8 ? sin(turn*.5)/(turn*.5):1.;
  protocol::Pose2 p={pose_.x_m+ds*scale*cos(pose_.yaw_rad+turn*.5),pose_.y_m+ds*scale*sin(pose_.yaw_rad+turn*.5),wrap(pose_.yaw_rad+turn)};
  if (!poseValid(p)) { gap_=true; return OdomResult::gap; }
  pose_=p; last_=s;
  if (history_count_==16) { memmove(history_,history_+1,15*sizeof(History)); --history_count_; }
  history_[history_count_++]={s.meta.acquired_us,pose_};
  return OdomResult::accepted;
}
bool LocalOdometry::poseAt(uint64_t t, protocol::Pose2 &out) const {
  if (!usable() || !t || t>last_.meta.acquired_us) return false;
  if (t==last_.meta.acquired_us) { out=pose_; return true; }
  for (unsigned i=1;i<history_count_;++i) {
    const auto &a=history_[i-1], &b=history_[i];
    if(t<a.us || t>b.us) continue;
    double f=double(t-a.us)/double(b.us-a.us);
    out={a.pose.x_m+f*(b.pose.x_m-a.pose.x_m),a.pose.y_m+f*(b.pose.y_m-a.pose.y_m),wrap(a.pose.yaw_rad+f*wrap(b.pose.yaw_rad-a.pose.yaw_rad))};
    return true;
  }
  return false;
}
bool LocalOdometry::snapshot(uint64_t now,LocalEstimate &out) const {
  if(!anchored_) return false;
  LocalEstimate next{};next.observation=last_.meta;next.odom_epoch=epoch_;next.pose=pose_;
  next.status=gap_ ? LocalStatus::gap:LocalStatus::uncertain;
  if(now>=last_.meta.acquired_us) next.age_us={true,now-last_.meta.acquired_us};
  out=next;return true;
}

size_t LocalGrid::requiredBytes(uint16_t w,uint16_t h) {
  return (!w || !h || w>256 || h>256) ? 0 : sizeof(LocalGrid)+2*size_t(w)*h;
}
bool LocalGrid::reset(const GridConfig &c, protocol::BootIdentity b,const protocol::Revision &r,
                     uint64_t g,uint64_t epoch,int8_t *cells,int8_t *scratch,size_t capacity,protocol::Pose2 centre) {
  size_t needed=requiredBytes(c.width,c.height), n=size_t(c.width)*c.height;
  if (!needed || c.max_bytes<needed || !isfinite(c.resolution_m) || c.resolution_m<.001 || c.resolution_m>10 ||
      !c.max_age_ms || c.max_age_ms>60000 || !protocol::valid(b) || !revisionValid(r) || !g || !epoch ||
      !cells || !scratch || capacity<n || overlap(cells,n,scratch,n) || overlap(cells,n,this,sizeof(*this)) ||
      overlap(scratch,n,this,sizeof(*this)) || !poseValid(centre) || grid_revision_==UINT64_MAX ||
      (cells_ && same(b,boot_) && epoch<=odom_epoch_)) return false;
  config_=c; boot_=b; revision_=r; generation_=g; odom_epoch_=epoch; cells_=cells; scratch_=scratch;
  origin_x_=floor(centre.x_m/c.resolution_m)*c.resolution_m-c.width*c.resolution_m*.5;
  origin_y_=floor(centre.y_m/c.resolution_m)*c.resolution_m-c.height*c.resolution_m*.5;
  memset(cells_, -1,n); memset(ids_,0,sizeof(ids_)); memset(times_,0,sizeof(times_));
  oldest_us_=newest_us_=clock_us_=0; observed_=false; ++grid_revision_; return true;
}
void LocalGrid::roll(double x,double y) {
  double ox=floor(x/config_.resolution_m)*config_.resolution_m-config_.width*config_.resolution_m*.5;
  double oy=floor(y/config_.resolution_m)*config_.resolution_m-config_.height*config_.resolution_m*.5;
  // Difference is bounded by admitted world coordinates and minimum resolution.
  int64_t dx=llround((ox-origin_x_)/config_.resolution_m), dy=llround((oy-origin_y_)/config_.resolution_m);
  if (!dx && !dy) return;
  for (int y=0;y<config_.height;++y) for (int x=0;x<config_.width;++x) {
    int64_t sx=x+dx, sy=y+dy;
    scratch_[size_t(y)*config_.width+x]=(sx>=0 && sy>=0 && sx<config_.width && sy<config_.height) ? cells_[size_t(sy)*config_.width+size_t(sx)] : -1;
  }
  memcpy(cells_,scratch_,size_t(config_.width)*config_.height); origin_x_=ox; origin_y_=oy;
}
namespace {
// Axis 0/1 is a grid boundary crossing; 2/3 is the segment's start/end.
struct GridCrossing {double boundary;unsigned axis;};
double gridBoundary(double origin,double scale,int cell) {
  // Explicit binary64 multiply then add: membership must not change with host
  // FMA contraction versus the target's separate operations.
  volatile double offset=cell*scale;
  return origin+offset;
}
int crossingOrder(const Ray &r,GridCrossing a,GridCrossing b) {
  if(a.axis>=2 && b.axis>=2)return (a.axis>b.axis)-(a.axis<b.axis);
  int reverse=1;
  if(a.axis>=2){const auto swap=a;a=b;b=swap;reverse=-1;}
  const double origin=a.axis?r.origin_y:r.origin_x, hit=a.axis?r.hit_y:r.hit_x;
  const int direction=hit>origin?1:-1;
  if(b.axis>=2){const double point=b.axis==2?origin:hit;
    return reverse*direction*((a.boundary>point)-(a.boundary<point));}
  if(a.axis==b.axis)return reverse*direction*((a.boundary>b.boundary)-(a.boundary<b.boundary));
  if(a.axis){const auto swap=a;a=b;b=swap;reverse=-reverse;}
  // Exact ordering of the original binary64 line's boundary intersections,
  // without subtracting distant endpoints or dividing nearly identical times.
  // Six products form the orientation determinant; a bounded expansion keeps
  // cancellation residuals. No extended precision, allocation or epsilon band.
  double coordinates[6]={a.boundary,b.boundary,r.origin_x,r.origin_y,r.hit_x,r.hit_y};
  double largest=0;for(double value:coordinates)if(fabs(value)>largest)largest=fabs(value);
  if(largest>0 && largest<1e-100){
    // Exact common power-of-two scaling prevents products of tiny coordinates
    // underflowing into a false corner tie. This is arithmetic, not sensor precision.
    int exponent=0;frexp(largest,&exponent);
    for(double &value:coordinates)value=ldexp(value,-exponent);
  }
  double expansion[12];unsigned count=0;
  auto add=[&](double term){
    if(term==0)return;
    unsigned used=0;double sum=term;
    for(unsigned i=0;i<count;++i){
      const double next=sum+expansion[i], virtualTerm=next-sum;
      const double error=(sum-(next-virtualTerm))+(expansion[i]-virtualTerm);
      if(error!=0)expansion[used++]=error;
      sum=next;
    }
    if(sum!=0)expansion[used++]=sum;
    count=used;
  };
  auto product=[&](double x,double y){
    // Dekker TwoProduct: the target libc fma is not fused. Volatile products
    // explicitly round binary64 and prevent host contraction changing residuals.
    volatile double rounded=x*y,splitX=134217729.*x,splitY=134217729.*y;
    const double highX=splitX-(splitX-x),lowX=x-highX;
    const double highY=splitY-(splitY-y),lowY=y-highY;
    volatile double high=highX*highY,left=lowX*highY,right=highX*lowY,low=lowX*lowY;
    const double error1=rounded-high,error2=error1-left,error3=error2-right;
    add(low-error3);add(rounded);
  };
  product(coordinates[0],coordinates[5]);product(-coordinates[0],coordinates[3]);
  product(-coordinates[2],coordinates[5]);product(-coordinates[1],coordinates[4]);
  product(coordinates[1],coordinates[2]);product(coordinates[3],coordinates[4]);
  const int sign=count?((expansion[count-1]>0)?1:-1):0;
  return reverse*(r.hit_x>r.origin_x?1:-1)*(r.hit_y>r.origin_y?1:-1)*sign;
}
}
void LocalGrid::trace(const Ray &r) {
  const double scale=config_.resolution_m;
  const double right=gridBoundary(origin_x_,scale,config_.width),top=gridBoundary(origin_y_,scale,config_.height);
  const int sx=(r.hit_x>r.origin_x)-(r.hit_x<r.origin_x),sy=(r.hit_y>r.origin_y)-(r.hit_y<r.origin_y);
  const bool hit=r.hit_x>=origin_x_ && r.hit_y>=origin_y_ && r.hit_x<right && r.hit_y<top;
  GridCrossing lo{0,2},hi{0,3};
  for(unsigned axis=0;axis<2;++axis){
    const int direction=axis?sy:sx;
    const double start=axis?r.origin_y:r.origin_x,lower=axis?origin_y_:origin_x_,upper=axis?top:right;
    if(!direction){if(start<lower || start>=upper)return;continue;}
    GridCrossing enter{direction>0?lower:upper,axis},leave{direction>0?upper:lower,axis};
    if(crossingOrder(r,enter,lo)>0)lo=enter;
    if(crossingOrder(r,leave,hi)<0)hi=leave;
  }
  auto index=[&](unsigned axis,GridCrossing at,bool endpoint){
    const double origin=axis?origin_y_:origin_x_,point=axis?r.hit_y:r.hit_x;
    const int direction=axis?sy:sx,n=axis?config_.height:config_.width;
    int low=0,high=n+1;
    while(low<high){const int mid=low+(high-low)/2;const double edge=gridBoundary(origin,scale,mid);
      const int order=direction?crossingOrder(r,{edge,axis},at):0;
      const bool passed=endpoint||!direction?edge<=point:(direction>0?order<=0:order>0);
      if(passed)low=mid+1;else high=mid;
    }
    return low-1;
  };
  const int hitX=hit?index(0,{0,3},true):-1,hitY=hit?index(1,{0,3},true):-1;
  auto update=[this](int x,int y,int increment){
    int8_t &cell=cells_[size_t(y)*config_.width+x];const int value=(cell<0?50:cell)+increment;
    cell=int8_t(value<0?0:(value>100?100:value));
  };
  if((sx || sy) && crossingOrder(r,lo,hi)<0){
    int x=index(0,lo,false),y=index(1,lo,false);
    // Directional half-open entry, exact corner ties advance both axes. Only
    // positive-length cell intervals are cleared; hit occupancy is applied once.
    for(unsigned steps=0;steps<512 && x>=0 && y>=0 && x<config_.width && y<config_.height;++steps){
      if(!(hit && x==hitX && y==hitY))update(x,y,-5);
      const GridCrossing tx=sx?GridCrossing{gridBoundary(origin_x_,scale,x+(sx>0)),0}:hi;
      const GridCrossing ty=sy?GridCrossing{gridBoundary(origin_y_,scale,y+(sy>0)),1}:hi;
      const int order=crossingOrder(r,tx,ty);
      if(crossingOrder(r,order<=0?tx:ty,hi)>=0)break;
      if(order<=0)x+=sx;
      if(order>=0)y+=sy;
    }
  }
  if(hit)update(hitX,hitY,r.occupied_increment);
}
bool LocalGrid::integrate(uint8_t slot,const LocalObservation &m,const Ray *r,size_t count,protocol::Pose2 centre,uint64_t now) {
  if (!cells_ || slot>=3 || count>64 || (count && !r) || !poseValid(centre) || now<clock_us_ || grid_revision_==UINT64_MAX ||
      !matches(m,boot_,revision_,generation_,now,uint64_t(config_.max_age_ms)*1000) ||
      m.acquisition_id<=ids_[slot] || m.acquired_us<=times_[slot]) return false;
  if (count && (overlap(r,count*sizeof(Ray),cells_,size_t(config_.width)*config_.height) ||
                overlap(r,count*sizeof(Ray),scratch_,size_t(config_.width)*config_.height))) return false;
  for (size_t i=0;i<count;++i) if (!finiteBound(r[i].origin_x) || !finiteBound(r[i].origin_y) || !finiteBound(r[i].hit_x) || !finiteBound(r[i].hit_y) || (r[i].occupied_increment!=5 && r[i].occupied_increment!=10)) return false;
  uint64_t age=uint64_t(config_.max_age_ms)*1000;
  if (oldest_us_ && now-oldest_us_>age) { memset(cells_,-1,size_t(config_.width)*config_.height); oldest_us_=0; }
  roll(centre.x_m,centre.y_m);
  for (size_t i=0;i<count;++i) trace(r[i]);
  if (count && (!oldest_us_ || m.acquired_us<oldest_us_)) oldest_us_=m.acquired_us;
  newest_us_=m.acquired_us>newest_us_ ? m.acquired_us:newest_us_;
  ids_[slot]=m.acquisition_id; times_[slot]=m.acquired_us; clock_us_=now; observed_=true; ++grid_revision_; return true;
}
bool LocalGrid::expire(uint64_t now) {
  if (!cells_ || now<clock_us_ || grid_revision_==UINT64_MAX) return false;
  clock_us_=now;
  if (oldest_us_ && now-oldest_us_>uint64_t(config_.max_age_ms)*1000) {
    memset(cells_,-1,size_t(config_.width)*config_.height); oldest_us_=0; ++grid_revision_;
  }
  return true;
}
bool LocalGrid::snapshot(uint64_t now,GridSnapshot &out) const {
  size_t n=size_t(config_.width)*config_.height;
  if (!cells_ || !observed_ || now<clock_us_ || now<newest_us_ || now-newest_us_>uint64_t(config_.max_age_ms)*1000 ||
      (oldest_us_ && now-oldest_us_>uint64_t(config_.max_age_ms)*1000) || !out.cells || out.capacity<n ||
      overlap(out.cells,n,cells_,n) || overlap(out.cells,n,scratch_,n) || overlap(out.cells,n,this,sizeof(*this)) || overlap(out.cells,n,&out,sizeof(out))) return false;
  GridSnapshot copy{}; copy.cells=out.cells; copy.capacity=out.capacity; copy.boot=boot_; copy.revision=revision_;
  copy.grid_revision=grid_revision_; copy.odom_epoch=odom_epoch_; copy.generation=generation_; copy.acquired_us=newest_us_; copy.oldest_us=oldest_us_;
  copy.origin={origin_x_,origin_y_,0}; copy.resolution_m=config_.resolution_m; copy.width=config_.width; copy.height=config_.height;
  copy.status=LocalStatus::uncertain;copy.age_us={true,now-newest_us_};
  for(unsigned i=0;i<3;++i) if(ids_[i]) copy.observations[i]={true,{boot_,revision_,generation_,ids_[i],times_[i]}};
  memcpy(copy.cells,cells_,n); out=copy; return true;
}
} // namespace estimation
