#include "control/explorer.h"
#include <algorithm>
#include <cmath>
#include <limits>

namespace control { namespace exploration {
namespace {
constexpr double pi=3.14159265358979323846;
bool bound(double v,double low,double high) { return std::isfinite(v)&&v>=low&&v<=high; }
void increment(uint32_t &v) { if(v!=UINT32_MAX)++v; }
double radians(double v) { return v*pi/180.; }
}
bool Explorer::restart(const Config &c,double track,uint32_t seed,uint64_t now) {
  stop(); initialized_=false;
  if(!bound(track,.01,10) || !bound(c.cruise_mps,.02,.3) || !bound(c.stop_mm,30,2000) ||
     !bound(c.side_stop_mm,40,2000) || !bound(c.clear_mm,40,4000) || c.clear_mm<=c.stop_mm ||
     !bound(c.backup_m,0,.5) || !bound(c.backup_mps,.02,.3) || !bound(c.turn_outer_mps,.02,.3) ||
     !bound(c.turn_inner_ratio,0,.9) || !bound(c.turn_deg_min,5,180) || !bound(c.turn_deg_max,5,180) ||
     c.turn_deg_min>c.turn_deg_max || !bound(c.turn_deg_limit,10,360) || !bound(c.steer_gain,0,5) ||
     !bound(c.steer_max_rads,0,2) || c.stale_us<100000 || c.stale_us>5000000) {
    state_.reason=Reason::invalid; return false;
  }
  cfg_=c;track_=track;rng_=seed?seed:0x6d2b79f5u;
  state_=Snapshot{};state_.phase=Phase::forward;state_.reason=Reason::none;
  state_.backup_target_m=c.backup_m;
  since_=last_us_=now;no_floor_since_=0;block_side_=0;
  have_heading_=have_position_=no_floor_=false;initialized_=true;
  last_heading_=last_x_=last_y_=backup_x_=backup_y_=0;
  return true;
}
void Explorer::stop() { state_.phase=Phase::stopped;state_.reason=Reason::stopped; }
uint32_t Explorer::random() {
  rng_^=rng_<<13;rng_^=rng_>>17;rng_^=rng_<<5;return rng_;
}
void Explorer::enter(Phase phase,uint64_t now) { state_.phase=phase;since_=now; }
protocol::Velocity Explorer::arc() const {
  const double outer=cfg_.turn_outer_mps;
  const double inner=state_.pivot?-outer:outer*cfg_.turn_inner_ratio;
  return {(outer+inner)/2,state_.turn_dir*(outer-inner)/track_};
}
protocol::Velocity Explorer::beginTurn(uint64_t now) {
  state_.turn_dir=block_side_?int8_t(-block_side_):((random()&1)?1:-1);
  const double draw=double(random())/4294967296.;
  state_.turn_target=radians(cfg_.turn_deg_min+(cfg_.turn_deg_max-cfg_.turn_deg_min)*draw);
  state_.turned=0;increment(state_.turns);state_.forward_m=0;
  enter(Phase::turning,now);return arc();
}
protocol::Velocity Explorer::backup(int8_t side,const Input &in,bool cliff) {
  block_side_=side;backup_x_=in.pose.x_m;backup_y_=in.pose.y_m;increment(state_.backups);
  if(cliff)increment(state_.cliffs);
  const bool limit=cfg_.safe_backup&&in.cliff.present&&in.cliff.active;
  state_.backup_target_m=limit?std::min(cfg_.backup_m,state_.forward_m):cfg_.backup_m;
  state_.pivot=cliff&&state_.backup_target_m<.02;
  enter(Phase::backing,in.now_us);
  return state_.backup_target_m>=.01?protocol::Velocity{-cfg_.backup_mps,0}:beginTurn(in.now_us);
}
protocol::Velocity Explorer::step(const Input &in) {
  if(!initialized_ || state_.phase==Phase::stopped)return {0,0};
  bool valid=in.age_count>0&&in.age_count<=3&&in.now_us>=last_us_&&protocol::valid(in.pose);
  for(const auto &r:in.ranges)valid=valid&&(!r.present||bound(r.mm,0,65535));
  if(!valid) {enter(Phase::stopped,in.now_us);state_.reason=Reason::invalid;return {0,0};}
  last_us_=in.now_us;
  for(unsigned i=0;i<in.age_count;++i)if(in.ages_us[i]>cfg_.stale_us) {
    enter(Phase::stopped,in.now_us);state_.reason=Reason::stale;return {0,0};
  }
  double r[5];for(unsigned i=0;i<5;++i)r[i]=in.ranges[i].present?in.ranges[i].mm:4000;
  if(have_heading_) {
    const double delta=in.pose.yaw_rad-last_heading_;
    state_.turned+=std::atan2(std::sin(delta),std::cos(delta));
  }
  last_heading_=in.pose.yaw_rad;have_heading_=true;
  if(have_position_&&state_.phase==Phase::forward)
    state_.forward_m+=std::hypot(in.pose.x_m-last_x_,in.pose.y_m-last_y_);
  last_x_=in.pose.x_m;last_y_=in.pose.y_m;have_position_=true;
  if(!std::isfinite(state_.turned)||!std::isfinite(state_.forward_m)) {
    enter(Phase::stopped,in.now_us);state_.reason=Reason::invalid;return {0,0};
  }
  const auto &cliff=in.cliff;
  if(cliff.present&&cliff.learning)return {0,0};
  const double ahead=std::min(r[0],std::min(r[1],r[2]));
  const double left=std::min(r[3],r[1]),right=std::min(r[4],r[2]);
  const bool blocked=ahead<cfg_.stop_mm||r[3]<cfg_.side_stop_mm||r[4]<cfg_.side_stop_mm;
  const int8_t closer=left<right*.8?1:right<left*.8?-1:0;
  const bool cliff_on=cliff.present&&cliff.active;
  const bool any_cliff=cliff.left||cliff.front||cliff.right;
  if(state_.phase==Phase::forward) {
    if(cliff_on&&any_cliff)
      return backup(cliff.left&&!cliff.right?1:cliff.right&&!cliff.left?-1:closer,in,true);
    if(cliff_on&&!cliff.floor_ok) {
      if(!no_floor_){no_floor_=true;no_floor_since_=in.now_us;}
      else if(in.now_us-no_floor_since_>2000000){enter(Phase::stopped,in.now_us);state_.reason=Reason::no_floor;}
      return {0,0};
    }
    no_floor_=false;
    if(blocked)return backup(closer,in);
    const double ease=std::min(1.,std::max(.4,(ahead-cfg_.stop_mm)/(cfg_.clear_mm-cfg_.stop_mm)));
    const double asym=(right-left)/std::max(1.,right+left);
    const double turn=std::max(-cfg_.steer_max_rads,std::min(cfg_.steer_max_rads,-cfg_.steer_gain*asym));
    return {cfg_.cruise_mps*ease,turn};
  }
  if(state_.phase==Phase::backing) {
    const double moved=std::hypot(in.pose.x_m-backup_x_,in.pose.y_m-backup_y_);
    if(!std::isfinite(moved)){enter(Phase::stopped,in.now_us);state_.reason=Reason::invalid;return {0,0};}
    if(moved<state_.backup_target_m&&in.now_us-since_<4000000)return {-cfg_.backup_mps,0};
    if(!block_side_)block_side_=closer;
    return beginTurn(in.now_us);
  }
  const double progress=state_.turned*state_.turn_dir;
  bool clear=r[0]>=cfg_.clear_mm&&ahead>=cfg_.stop_mm&&r[3]>=cfg_.side_stop_mm&&r[4]>=cfg_.side_stop_mm;
  if(cliff_on&&(any_cliff||!cliff.floor_ok))clear=false;
  if(progress>=state_.turn_target&&clear) {
    state_.pivot=false;enter(Phase::forward,in.now_us);return {cfg_.cruise_mps,0};
  }
  const bool into_wall=(state_.turn_dir==1?left:right)<cfg_.side_stop_mm;
  const bool into_cliff=cliff_on&&(state_.turn_dir==1?cliff.left:cliff.right);
  if(into_wall||into_cliff||progress>=radians(cfg_.turn_deg_limit)||in.now_us-since_>8000000)
    return backup(state_.turn_dir==1?1:-1,in,into_cliff);
  return arc();
}
} }
