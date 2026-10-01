#include "control/explorer.h"
#include <cassert>
#include <cmath>
#include <iomanip>
#include <iostream>
#include <limits>
#include <string>
using namespace control::exploration;
static_assert(sizeof(Explorer)<=512,"behavior storage must remain bounded");
void bounds() {
  Explorer e;Config c;Input in;in.age_count=1;
  assert(e.step(in).v_mps==0);
  assert(e.restart(c,.12,0,100));in.now_us=99;
  assert(e.step(in).v_mps==0&&e.snapshot().reason==Reason::invalid);
  assert(e.restart(c,.12,0,100));in.now_us=100;in.pose.x_m=std::numeric_limits<double>::quiet_NaN();
  assert(e.step(in).v_mps==0&&e.snapshot().phase==Phase::stopped);
  in.pose.x_m=0;assert(e.restart(c,.12,0,0));in.age_count=4;
  assert(e.step(in).v_mps==0&&e.snapshot().reason==Reason::invalid);
  in.age_count=1;assert(e.restart(c,.12,0,0));in.ages_us[0]=UINT64_MAX;
  assert(e.step(in).v_mps==0&&e.snapshot().reason==Reason::stale);
  in.ages_us[0]=0;assert(e.step(in).v_mps==0); // fresh input cannot restart a stopped controller
  assert(e.restart(c,.12,0,UINT64_MAX));in.now_us=UINT64_MAX;
  assert(e.step(in).v_mps==c.cruise_mps);in.now_us=0;
  assert(e.step(in).v_mps==0&&e.snapshot().reason==Reason::invalid);
  assert(!e.restart(c,0,1,0));c.clear_mm=c.stop_mm;assert(!e.restart(c,.12,1,0));
  c=Config{};c.turn_inner_ratio=1;assert(!e.restart(c,.12,1,0));
  c=Config{};c.cruise_mps=std::numeric_limits<double>::infinity();assert(!e.restart(c,.12,1,0));
  c=Config{};assert(e.restart(c,.12,1,0));in=Input{};in.age_count=1;
  in.ranges[0].present=true;in.ranges[0].mm=std::numeric_limits<double>::quiet_NaN();
  assert(e.step(in).v_mps==0&&e.snapshot().reason==Reason::invalid);
}
int main(int argc,char **argv) {
  if(argc==2&&std::string(argv[1])=="bounds"){bounds();return 0;}
  Explorer e;char op;std::cout<<std::setprecision(17);
  while(std::cin>>op) {
    if(op=='R') {
      Config c;uint32_t seed;uint64_t now;double track;bool safe;
      std::cin>>seed>>track>>now>>c.cruise_mps>>c.stop_mm>>c.side_stop_mm>>c.clear_mm
        >>c.backup_m>>c.backup_mps>>c.turn_outer_mps>>c.turn_inner_ratio>>c.turn_deg_min
        >>c.turn_deg_max>>c.turn_deg_limit>>c.steer_gain>>c.steer_max_rads>>c.stale_us>>safe;
      c.safe_backup=safe;assert(e.restart(c,track,seed,now));
    } else if(op=='X')e.stop();
    else {
      assert(op=='S');Input in;unsigned count;
      std::cin>>in.now_us>>in.pose.x_m>>in.pose.y_m>>in.pose.yaw_rad>>count;assert(count<=3);in.age_count=uint8_t(count);
      for(auto &age:in.ages_us)std::cin>>age;
      for(auto &range:in.ranges)std::cin>>range.present>>range.mm;
      auto &c=in.cliff;std::cin>>c.present>>c.learning>>c.active>>c.left>>c.front>>c.right>>c.floor_ok;
      assert(std::cin);auto velocity=e.step(in);auto state=e.snapshot();
      std::cout<<unsigned(state.phase)<<' '<<velocity.v_mps<<' '<<velocity.w_radps<<' '
        <<state.turns<<' '<<state.backups<<' '<<state.cliffs<<' '<<int(state.turn_dir)<<' '
        <<state.turn_target<<' '<<state.turned<<' '<<state.forward_m<<' '<<state.backup_target_m<<' '<<state.pivot<<'\n';
    }
  }
}
