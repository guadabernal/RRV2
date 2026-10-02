#include "control/local_safety.h"
#include "control/arbiter.h"
#include <cassert>
#include <cmath>
#include <string>
using namespace control;
int main(int argc,char **argv) {
  assert(argc==2);std::string mode=argv[1];
  protocol::Revision revision={1,1,{}};revision.active_hash.bytes[0]=42;
  if(mode=="local-authority") {
    Arbiter arbiter;arbiter.configure(revision,100,100);uint64_t token=0;
    assert(arbiter.start_local(revision,1000,50,false,token).code==protocol::Code::busy);
    assert(arbiter.start_local(revision,1000,50,true,token).ok() && token);
    arbiter.retire_remote();assert(arbiter.local(1001));
    protocol::AuthorityRequest remote={{{1,2,3},1},protocol::AuthorityAction::acquire,1,0,1,50,revision.active_hash};
    assert(arbiter.authority(remote,1001,true).code==protocol::Code::busy);
    assert(arbiter.renew_local(token+1,revision,1002,50).code==protocol::Code::stale);
    assert(arbiter.tick(51000));assert(!arbiter.local(51000));
    assert(arbiter.renew_local(token,revision,51000,50).code==protocol::Code::stale);
    assert(arbiter.authority(remote,52000,true).ok());arbiter.retire_remote();assert(!arbiter.grant());return 0;
  }
  constexpr uint64_t now=1000000;
  configuration::LocalConfig cfg;cfg.robot_id=1;cfg.revision=revision;cfg.tof_count=1;
  auto &g=cfg.tof[0];g.rows=g.columns=8;g.sensor_id=0;g.revision=1;g.horizontal_is_row=true;
  g.horizontal_sign=g.vertical_sign=1;g.rotation_xyzw[3]=1;g.translation_m[2]=.045;
  g.horizontal_fov_rad=g.vertical_fov_rad=.7853981633974483;g.min_range_m=.01;g.max_range_m=1.2;g.range_scale=1;
  configuration::SafetyConfig p;p.revision=revision;p.radius_m=.05;p.margin_m=.02;p.max_speed_mps=.1;
  p.max_yaw_radps=1;p.watchdog_ms=100;p.state_ms=p.tof_ms=100;
  uint8_t body[22+64*19]={};body[0]=body[1]=1;body[11]=64;body[12]=1;
  for(unsigned z=0;z<64;++z) {
    body[22+z*9+8]=1;const double el=(double(z%8)-3.5)*g.vertical_fov_rad/8;
    const double range=el<-.05 ? .045/-sin(el):.5;
    const unsigned mm=unsigned(lround(range*1000));const unsigned at=22+64*9+z*10;
    body[at+6]=uint8_t(mm);body[at+7]=uint8_t(mm>>8);body[at+8]=5;
  }
  sensors::SensorSnapshot samples;samples.configuration_generation=3;samples.revision={true,revision};
  samples.sample_count=samples.health_count=1;samples.samples[0].acquisition_id=10;samples.samples[0].acquired_us=now-1000;
  samples.samples[0].payload={body,sizeof(body)};samples.health[0].state=sensors::SensorState::ready;
  int8_t cells[24*24]={};estimation::GridSnapshot grid;grid.cells=cells;grid.capacity=sizeof(cells);
  grid.width=grid.height=24;grid.resolution_m=.1;grid.origin={-1.2,-1.2,0};grid.boot={1,2};grid.revision=revision;
  grid.generation=3;grid.odom_epoch=1;grid.status=grid.estimate.status=estimation::LocalStatus::ready;
  grid.estimate.odom_epoch=1;grid.estimate.observation={grid.boot,revision,3,100,now-1000};
  grid.observations[0]={true,{grid.boot,revision,3,10,now-1000}};
  estimation::DecodedTof decoded;local::Evidence evidence;
  if(mode=="stale")samples.samples[0].acquired_us=now-100000;
  if(mode=="future")samples.samples[0].acquired_us=now+1;
  if(mode=="generation")samples.configuration_generation++;
  if(mode=="revision")samples.revision.value.config_epoch++;
  if(mode=="gap")grid.estimate.status=estimation::LocalStatus::gap;
  if(mode=="boot")grid.estimate.observation.boot.boot_id++;
  if(mode=="odomrevision")grid.estimate.observation.revision.config_epoch++;
  if(mode=="duplicatehealth"){samples.health_count=2;samples.health[1]=samples.health[0];}
  if(mode=="gridstale")grid.observations[0].value.acquired_us=now-100000;
  if(mode=="gridfuture")grid.observations[0].value.acquired_us=now+1;
  if(mode=="cliff")body[22+64*9+8]=0;
  const bool valid=local::inspect(p,cfg,samples,grid,now,decoded,evidence);
  if(mode=="sparse" || mode=="cold-shape") {
    local::Reason reason;
    if(mode=="sparse") {
      p.radius_m=.005;p.margin_m=.7;p.max_speed_mps=.3;grid.estimate.pose={.04,.05,0};
      cells[12*24+13]=100;
      assert(!local::corridor(p,grid,{.3,0},.35,reason)&&reason==local::Reason::obstacle);
    } else {
      p.radius_m=.1;p.margin_m=.1;p.max_speed_mps=.2;
      for(unsigned row=0;row<24;++row)for(unsigned col=0;col<12;++col)cells[row*24+col]=-1;
      assert(local::corridor(p,grid,{.2,0},.1,reason));
      cells[12*24+13]=-1;assert(!local::corridor(p,grid,{.2,0},.1,reason));
    }
    return 0;
  }
  if(mode=="positive" || mode=="unknown" || mode=="obstacle" || mode=="reverse") {
    assert(valid && evidence.valid_until==now+99000);
    if(mode=="unknown")for(auto &c:cells)c=-1;
    if(mode=="obstacle")for(auto &c:cells)c=100;
    local::Reason reason;const auto velocity=protocol::Velocity{mode=="reverse"?-.05:.05,0};
    assert(local::corridor(p,grid,velocity,.1,reason)==(mode=="positive"));
  } else assert(!valid);
}
