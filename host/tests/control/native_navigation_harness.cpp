#include "navigation/owner.h"
#include <cassert>
#include <iostream>
#include <limits>
#include <string>

namespace w=protocol::navigation;
using protocol::Code;
namespace navigation {
struct OwnerTestAccess {
  static void decisionGeneration(Owner &owner,uint64_t value){owner.decision_generation_=value;}
};
}
static protocol::RequestId id(uint8_t value){protocol::RequestId out{};out.bytes[0]=value;out.bytes[15]=0x7f;return out;}
static protocol::Hash hash(uint8_t value){protocol::Hash out{};out.bytes[0]=value;out.bytes[31]=0x7f;return out;}
struct Scenario {
  navigation::Owner owner;
  navigation::Observation observation;
  navigation::Policy policy;
  w::Request binding{},anchor_request{},segment{},grant{},local{};
  w::Bound proof{};
  w::Anchored anchor{};
  protocol::Hash digest=hash(90);
  Scenario(){
    observation.identity={1,2,3};observation.revision={1,1,hash(4)};
    observation.link=5;observation.reset=6;observation.odom=7;observation.sensor=8;
    observation.now_us=observation.acquired_us=1000000;observation.state_id=9;observation.stopped=true;
    policy.revision=observation.revision;policy.digest=hash(10);
    policy.position_error_m=.0001;policy.position_error_mps=.0001;policy.position_error_per_m=.0001;
    policy.yaw_error_rad=.0001;policy.yaw_error_radps=.0001;policy.yaw_error_per_m=.0001;
    policy.encoder_quantization_m=.00001;policy.wire_position_m=1e-8;policy.wire_yaw_rad=1e-12;
    policy.max_deviation_m=.05;policy.endpoint_yaw_rad=.1;policy.max_travel_m=.2;
    policy.max_speed_mps=.1;policy.max_yaw_radps=1;policy.acceleration_mps2=1;
    policy.braking_mps2=1;policy.track_m=.06;policy.max_anchor_us=350000;policy.response_us=10000;
    policy.max_local_us=1000000;policy.isolated_local=true;
    binding.kind=15;binding.subtype=0;binding.header={observation.identity,id(11),id(12),observation.link};
    binding.bind.operation=id(13);binding.bind.revision=observation.revision;binding.bind.reset=observation.reset;
    binding.bind.host_origin=14;binding.bind.host_odom=15;binding.bind.owner=16;binding.bind.policy=policy.digest;
    binding.bind.coordinator=id(17);binding.bind.coordinator_epoch=18;binding.bind.mode=w::Mode::path;
    proof.key={binding.bind.operation,1,19};proof.authority=20;proof.reset=observation.reset;
    proof.odom=observation.odom;proof.sensor=observation.sensor;
  }
  void bind(){
    observation.controller=proof.key.controller;observation.token=proof.key.token;observation.authority=proof.authority;
    assert(owner.recordBinding(binding,proof,observation,policy)==Code::ok);
  }
  void prepareLocal(bool accept=true){
    binding.bind.mode=w::Mode::isolated_local;binding.bind.policy={};binding.bind.coordinator={};binding.bind.coordinator_epoch=0;bind();
    local.kind=16;local.header=binding.header;local.header.id=id(80);
    local.local={proof.key,observation.revision,observation.reset,observation.sensor,
      binding.bind.host_origin,binding.bind.host_odom,binding.bind.owner,proof.authority,observation.now_us+100000,{}};
    if(accept)assert(owner.local(local,digest,observation,policy)==Code::ok);
  }
  void disconnect(){observation.transport_present=false;observation.identity.session_id=0;observation.link=0;}
  void anchorNow(){
    anchor_request.kind=15;anchor_request.subtype=1;anchor_request.header=binding.header;anchor_request.header.id=id(21);
    anchor_request.anchor={proof.key,observation.revision,observation.reset,binding.bind.host_origin,binding.bind.host_odom};
    anchor.key=proof.key;anchor.id=id(22);anchor.revision=observation.revision;anchor.reset=observation.reset;
    anchor.odom=observation.odom;anchor.sensor=observation.sensor;anchor.host_origin=binding.bind.host_origin;
    anchor.host_odom=binding.bind.host_odom;anchor.state_id=observation.state_id;anchor.acquired_us=observation.acquired_us;
    anchor.pose=observation.pose;assert(owner.recordAnchor(anchor_request,anchor,observation)==Code::ok);
  }
  void prepare(){
    bind();anchorNow();segment.kind=15;segment.subtype=2;segment.header=binding.header;segment.header.id=id(23);
    auto &s=segment.segment;auto &scope=s.scope;scope.operation=proof.key.operation;scope.revision=observation.revision;
    scope.reset=observation.reset;scope.odom=observation.odom;scope.sensor=observation.sensor;
    scope.host_origin=binding.bind.host_origin;scope.host_odom=binding.bind.host_odom;
    scope.controller=proof.key.controller;scope.token=proof.key.token;scope.owner=binding.bind.owner;scope.authority=proof.authority;
    scope.policy=policy.digest;scope.anchor=anchor.id;scope.workspace=hash(24);scope.map=25;scope.selection=hash(26);
    scope.manifest=hash(27);scope.transform=hash(28);scope.coordinator=binding.bind.coordinator;scope.coordinator_epoch=binding.bind.coordinator_epoch;
    s.grant=id(29);s.deadline=observation.now_us+300000;s.count=1;s.vertices[0]={{.03,0,0},.0625f,.01f};
    grant.kind=17;grant.subtype=0;grant.header=binding.header;grant.header.id=id(30);
    grant.grant.scope=scope;grant.grant.id=s.grant;grant.grant.digest=digest;grant.grant.expires=s.deadline;
    assert(owner.install(grant,observation)==Code::ok);
  }
  void accept(){assert(owner.segment(segment,digest,observation,policy)==Code::ok);}
  void tick(uint64_t us=10000){observation.now_us+=us;observation.acquired_us=observation.now_us;++observation.state_id;}
  w::Status status(){w::Header query=binding.header;query.id=id(31);w::Status out{};assert(owner.status(query,proof.key,out)==Code::ok);return out;}
};

static navigation::Decision finish(Scenario &s){
  s.tick();const auto move=s.owner.advance(s.observation,s.policy);
  assert(move.action==navigation::Action::path_velocity&&move.velocity.v_mps>0);
  s.owner.committed(move,Code::ok,s.observation);
  s.tick();s.observation.pose.x_m=.03;s.observation.stopped=false;
  const auto stop=s.owner.advance(s.observation,s.policy);assert(stop.action==navigation::Action::stop);
  s.owner.committed(stop,Code::ok,s.observation);
  s.tick();s.observation.stopped=true;s.owner.advance(s.observation,s.policy);
  assert(s.status().phase==w::Phase::complete);return move;
}
static void next(Scenario &s){
  auto request=s.anchor_request;request.header.id=id(81);
  auto anchor=s.anchor;anchor.id=id(82);anchor.state_id=s.observation.state_id;
  anchor.acquired_us=s.observation.acquired_us;anchor.pose=s.observation.pose;
  assert(s.owner.recordAnchor(request,anchor,s.observation)==Code::ok);
  s.segment.header.id=id(83);s.segment.segment.scope.anchor=anchor.id;
  s.segment.segment.index=1;s.segment.segment.grant=id(84);
  s.segment.segment.deadline=s.observation.now_us+200000;
  s.segment.segment.vertices[0].pose.x_m=.06;s.digest=hash(91);
  s.grant.grant.scope=s.segment.segment.scope;s.grant.grant.index=1;
  s.grant.grant.id=s.segment.segment.grant;s.grant.grant.digest=s.digest;
  s.grant.grant.expires=s.segment.segment.deadline;
  assert(s.owner.install(s.grant,s.observation)==Code::ok);s.accept();
}
static void unchanged(const w::Status &before,const w::Status &after){
  assert(w::same(before.key,after.key)&&before.original_session==after.original_session&&before.phase==after.phase&&
    before.reason==after.reason&&before.index==after.index&&protocol::equal(before.grant,after.grant)&&
    before.deadline==after.deadline&&before.state_id==after.state_id&&before.acquired_us==after.acquired_us&&
    before.pose.x_m==after.pose.x_m&&before.pose.y_m==after.pose.y_m&&before.pose.yaw_rad==after.pose.yaw_rad);
}
static void replacement(Scenario &s){
  s.binding.header.id=id(41);s.binding.bind.operation=id(42);
  s.binding.bind.expected_controller=s.owner.generation();
  s.proof.key={s.binding.bind.operation,s.owner.generation()+1,43};
  s.observation.controller=s.proof.key.controller;s.observation.token=s.proof.key.token;
}

int main(int argc,char **argv){
  assert(argc==2);const std::string name=argv[1];Scenario s;
  if(name=="policy"){
    const auto valid=s.policy;s.policy={};assert(s.owner.admitBinding(s.binding,s.observation,s.policy)==Code::not_ready);
    s.policy=valid;s.policy.braking_mps2=0;assert(s.owner.admitBinding(s.binding,s.observation,s.policy)==Code::not_ready);
    s.policy=valid;s.policy.response_us=0;assert(s.owner.admitBinding(s.binding,s.observation,s.policy)==Code::not_ready);
    assert(s.owner.generation()==0);return 0;
  }
  if(name=="discovery"){
    const auto inspected=s.owner.generation();assert(inspected==0&&s.owner.binding()==nullptr);
    s.owner.fence(w::Reason::takeover);assert(s.owner.generation()==1);
    assert(s.owner.admitBinding(s.binding,s.observation,s.policy)==Code::stale);
    s.binding.bind.expected_controller=1;s.proof.key.controller=2;s.bind();
    auto old=s.binding;s.binding.header.runtime=id(61);s.binding.header.id=id(62);s.binding.bind.operation=id(63);
    assert(s.owner.admitBinding(s.binding,s.observation,s.policy)==Code::stale);
    s.binding.bind.expected_controller=2;s.proof.key.operation=s.binding.bind.operation;s.proof.key.controller=3;s.proof.key.token=64;s.bind();
    assert(s.owner.admitBinding(old,s.observation,s.policy)==Code::stale);return 0;
  }
  if(name=="local"){
    s.prepareLocal();
    auto d=s.owner.advance(s.observation,s.policy);assert(d.action==navigation::Action::local_start);
    assert(s.status().phase==w::Phase::bound);s.owner.committed(d,Code::ok,s.observation);
    assert(s.status().phase==w::Phase::local);s.tick(50000);
    assert(s.owner.local(s.local,s.digest,s.observation,s.policy)==Code::ok);
    assert(s.status().deadline==s.local.local.deadline);s.tick(50000);
    d=s.owner.advance(s.observation,s.policy);assert(d.action==navigation::Action::stop&&d.reason==w::Reason::expired);return 0;
  }
  if(name=="local_callbacks"){
    s.prepareLocal();const auto old=s.owner.advance(s.observation,s.policy);
    s.tick();const auto current=s.owner.advance(s.observation,s.policy);
    assert(current.generation>old.generation);
    const auto before=s.status();s.owner.committed(old,Code::ok,s.observation);unchanged(before,s.status());
    s.owner.committed(old,Code::not_ready,s.observation);unchanged(before,s.status());
    s.owner.committed(current,Code::ok,s.observation);assert(s.status().phase==w::Phase::local);
    s.policy.disconnected_local=true;s.owner.transportRetired(s.binding.header,s.policy);s.disconnect();
    const auto local=s.status();s.owner.committed(current,Code::not_ready,s.observation);unchanged(local,s.status());
    s.tick();assert(s.owner.advance(s.observation,s.policy).action==navigation::Action::none);return 0;
  }
  if(name=="local_outage"||name=="local_reconnect"||name=="local_scope_fences"||name=="local_uncommitted"||name=="local_disallowed"){
    s.prepareLocal();s.policy.disconnected_local=true;
    if(name=="local_uncommitted"){
      assert(s.owner.transportRetired(s.binding.header,s.policy).action==navigation::Action::stop);
      s.disconnect();assert(s.owner.advance(s.observation,s.policy).action==navigation::Action::none);
      assert(s.status().phase==w::Phase::held);return 0;
    }
    s.owner.committed(s.owner.advance(s.observation,s.policy),Code::ok,s.observation);
    if(name=="local_disallowed"){
      s.policy.disconnected_local=false;
      assert(s.owner.transportRetired(s.binding.header,s.policy).action==navigation::Action::stop);
      assert(s.status().phase==w::Phase::held);return 0;
    }
    auto stale=s.binding.header;++stale.link;
    assert(s.owner.transportRetired(stale,s.policy).action==navigation::Action::none);
    assert(s.owner.transportRetired(s.binding.header,s.policy).action==navigation::Action::none);
    s.disconnect();s.tick(50000);assert(s.owner.advance(s.observation,s.policy).action==navigation::Action::none);
    assert(s.status().phase==w::Phase::local&&s.status().deadline==s.local.local.deadline);
    assert(s.owner.local(s.local,s.digest,s.observation,s.policy)==Code::stale);
    if(name=="local_scope_fences"){
      for(unsigned i=0;i<11;++i){
        auto observation=s.observation;auto owner=s.owner;auto policy=s.policy;
        if(i==0)++observation.identity.boot_id;
        else if(i==1)++observation.identity.robot_id;
        else if(i==2)++observation.identity.session_id;
        else if(i==3)++observation.link;
        else if(i==4)++observation.controller;
        else if(i==5)++observation.token;
        else if(i==6)++observation.authority;
        else if(i==7)++observation.reset;
        else if(i==8)++observation.odom;
        else if(i==9)++observation.sensor;
        else ++observation.revision.config_epoch;
        assert(owner.advance(observation,policy).action==navigation::Action::stop);
      }
      s.policy.disconnected_local=false;
      assert(s.owner.advance(s.observation,s.policy).action==navigation::Action::stop);return 0;
    }
    if(name=="local_reconnect"){
      s.observation.transport_present=true;s.observation.identity.session_id=4;s.observation.link=6;
    }else s.tick(50000);
    const auto d=s.owner.advance(s.observation,s.policy);assert(d.action==navigation::Action::stop);
    assert(d.reason==(name=="local_outage"?w::Reason::expired:w::Reason::stale_scope));return 0;
  }
  if(name=="cache"){
    s.bind();const auto first=s.binding.header;const auto first_key=s.proof.key;
    for(unsigned i=0;i<10;++i){
      s.owner.fence(w::Reason::cancelled);s.binding.header.id=id(uint8_t(100+i));s.binding.bind.operation=id(uint8_t(120+i));
      s.binding.bind.expected_controller=s.owner.generation();s.proof.key={s.binding.bind.operation,s.owner.generation()+1,100+i};s.bind();
    }
    auto query=first;query.id=id(200);w::Status status{};assert(s.owner.status(query,first_key,status)==Code::stale);
    const auto inspected=s.owner.generation();s.binding.header.runtime=id(210);s.binding.bind.operation=id(211);
    s.binding.bind.expected_controller=inspected;s.proof.key={s.binding.bind.operation,inspected+1,212};s.bind();
    assert(s.owner.generation()==inspected+1);return 0;
  }
  if(name=="binding_observations"){
    for(unsigned field=0;field<9;++field){
      Scenario trial;trial.bind();trial.tick(50000);trial.owner.advance(trial.observation,trial.policy);
      trial.owner.fence(w::Reason::replaced);replacement(trial);
      if(field==0){++trial.observation.reset;trial.binding.bind.reset=trial.proof.reset=trial.observation.reset;}
      else if(field==1){++trial.observation.odom;trial.proof.odom=trial.observation.odom;}
      else if(field==2){++trial.observation.sensor;trial.proof.sensor=trial.observation.sensor;}
      else if(field==3){++trial.observation.revision.config_epoch;trial.binding.bind.revision=trial.policy.revision=trial.observation.revision;}
      else if(field==4){trial.observation.revision.active_hash=hash(44);trial.binding.bind.revision=trial.policy.revision=trial.observation.revision;}
      else if(field==5){++trial.observation.identity.session_id;trial.binding.header.identity=trial.observation.identity;}
      else if(field==6){++trial.observation.link;trial.binding.header.link=trial.observation.link;}
      else if(field==7)trial.binding.header.runtime=id(45);
      const auto high=trial.observation;
      --trial.observation.state_id;trial.observation.acquired_us-=10000;
      assert(trial.owner.recordBinding(trial.binding,trial.proof,trial.observation,trial.policy)==Code::stale);
      trial.observation=high;trial.observation.now_us-=1000;trial.observation.acquired_us-=1000;
      assert(trial.owner.recordBinding(trial.binding,trial.proof,trial.observation,trial.policy)==Code::stale);
      trial.observation=high;trial.bind();assert(trial.status().phase==w::Phase::bound);
      ++trial.observation.now_us;--trial.observation.state_id;
      const auto stop=trial.owner.advance(trial.observation,trial.policy);
      assert(stop.action==navigation::Action::stop&&!stop.generation&&trial.status().phase==w::Phase::held);
    }
    return 0;
  }
  if(name=="boot_pinned"){
    for(unsigned field=0;field<2;++field){
      Scenario trial;trial.bind();trial.owner.fence(w::Reason::replaced);replacement(trial);
      if(field)++trial.observation.identity.boot_id;else ++trial.observation.identity.robot_id;
      trial.binding.header.identity=trial.observation.identity;const auto generation=trial.owner.generation();
      assert(trial.owner.recordBinding(trial.binding,trial.proof,trial.observation,trial.policy)==Code::stale);
      assert(trial.owner.generation()==generation);
      Scenario fresh;fresh.observation.identity=trial.observation.identity;
      fresh.binding.header.identity=fresh.observation.identity;fresh.bind();
      assert(fresh.status().phase==w::Phase::bound);
    }
    return 0;
  }
  if(name=="ingress_observations"){
    for(unsigned entry=0;entry<9;++entry){
      Scenario trial;
      if(entry==4||entry==8)trial.prepareLocal(entry==4);else {trial.prepare();if(entry<4)trial.accept();}
      const auto old=trial.observation;trial.tick(40000);
      if(entry==0)assert(trial.owner.recordBinding(trial.binding,trial.proof,trial.observation,trial.policy)==Code::ok);
      else if(entry==1)assert(trial.owner.recordAnchor(trial.anchor_request,trial.anchor,trial.observation)==Code::ok);
      else if(entry==2)assert(trial.owner.install(trial.grant,trial.observation)==Code::ok);
      else if(entry==3||entry==7)trial.accept();
      else if(entry==4||entry==8)assert(trial.owner.local(trial.local,trial.digest,trial.observation,trial.policy)==Code::ok);
      else if(entry==5){
        trial.anchor_request.header.id=id(81);trial.anchor.id=id(82);trial.anchor.state_id=trial.observation.state_id;
        trial.anchor.acquired_us=trial.observation.acquired_us;
        assert(trial.owner.recordAnchor(trial.anchor_request,trial.anchor,trial.observation)==Code::ok);
      }else {trial.grant.grant.id=id(83);assert(trial.owner.install(trial.grant,trial.observation)==Code::ok);}
      trial.observation.state_id=old.state_id;trial.observation.acquired_us=old.acquired_us;
      ++trial.observation.now_us;const auto stop=trial.owner.advance(trial.observation,trial.policy);
      assert(stop.action==navigation::Action::stop&&!stop.generation&&trial.status().phase==w::Phase::held);
    }
    return 0;
  }
  if(name=="terminal_observations"){
    for(unsigned phase=0;phase<3;++phase)for(unsigned rollback=0;rollback<2;++rollback){
      Scenario trial;trial.prepare();trial.accept();finish(trial);
      if(phase==1)trial.owner.fence(w::Reason::takeover);
      else if(phase==2){navigation::Decision stop;
        assert(trial.owner.cancel(trial.binding.header,trial.proof.key,w::Reason::cancelled,stop)==Code::ok);
      }
      const auto terminal=trial.status();const auto old=trial.observation;
      trial.tick(70000);trial.observation.state_id=30;trial.observation.stopped=false;
      assert(trial.owner.advance(trial.observation,trial.policy).action==navigation::Action::none);
      unchanged(terminal,trial.status());const auto high=trial.observation;
      ++trial.observation.now_us;trial.observation.stopped=true;
      assert(trial.owner.advance(trial.observation,trial.policy).action==navigation::Action::none);
      unchanged(terminal,trial.status());
      trial.observation=old;trial.observation.now_us=rollback?old.now_us:high.now_us+10000;
      replacement(trial);
      assert(trial.owner.recordBinding(trial.binding,trial.proof,trial.observation,trial.policy)==Code::stale);
      trial.observation=high;trial.tick(20000);trial.observation.stopped=true;trial.prepare();
      trial.segment.segment.vertices[0].pose=trial.observation.pose;trial.accept();
      const auto stop=trial.owner.advance(trial.observation,trial.policy);
      assert(stop.action==navigation::Action::stop&&stop.generation);
      trial.owner.committed(stop,Code::ok,trial.observation);
      ++trial.observation.now_us;trial.owner.advance(trial.observation,trial.policy);
      assert(trial.status().phase!=w::Phase::complete);
      trial.tick();trial.owner.advance(trial.observation,trial.policy);
      assert(trial.status().phase==w::Phase::complete&&trial.status().state_id>high.state_id);
    }
    return 0;
  }
  if(name=="terminal_scope_observations"||name=="active_scope_observations"){
    for(unsigned phase=0;phase<(name=="terminal_scope_observations"?4u:1u);++phase)for(unsigned field=0;field<12;++field){
      Scenario trial;trial.prepare();trial.accept();
      if(name=="terminal_scope_observations"){
        finish(trial);
        if(phase==1)trial.owner.fence(w::Reason::takeover);
        else if(phase==2){navigation::Decision stop;
          assert(trial.owner.cancel(trial.binding.header,trial.proof.key,w::Reason::cancelled,stop)==Code::ok);
        }else if(phase==3)trial.owner.transportRetired(trial.binding.header,trial.policy);
      }
      const auto before=trial.status();const auto old=trial.observation;
      trial.tick(70000);trial.observation.state_id=30;trial.observation.stopped=false;
      if(field==0)++trial.observation.revision.config_epoch;
      else if(field==1)trial.observation.revision.active_hash=hash(44);
      else if(field==2)++trial.observation.reset;
      else if(field==3)++trial.observation.odom;
      else if(field==4)++trial.observation.sensor;
      else if(field==5)++trial.observation.controller;
      else if(field==6)++trial.observation.token;
      else if(field==7)++trial.observation.authority;
      else if(field==8)++trial.observation.identity.session_id;
      else if(field==9)++trial.observation.link;
      else if(field==10)trial.disconnect();
      else ++trial.observation.revision.calibration_revision;
      const auto high=trial.observation;const auto decision=trial.owner.advance(high,trial.policy);
      if(name=="terminal_scope_observations"){
        assert(decision.action==navigation::Action::none);unchanged(before,trial.status());
      }else assert(decision.action==navigation::Action::stop&&!decision.generation&&trial.status().phase==w::Phase::held);
      trial.observation=old;trial.observation.now_us=high.now_us+10000;replacement(trial);
      assert(trial.owner.recordBinding(trial.binding,trial.proof,trial.observation,trial.policy)==Code::stale);
      trial.observation=high;trial.tick(20000);trial.observation.stopped=true;
      if(field==10){trial.observation.transport_present=true;trial.observation.identity.session_id=4;trial.observation.link=6;}
      trial.binding.header.identity=trial.observation.identity;trial.binding.header.link=trial.observation.link;
      trial.binding.bind.revision=trial.policy.revision=trial.observation.revision;
      trial.binding.bind.reset=trial.proof.reset=trial.observation.reset;
      trial.proof.odom=trial.observation.odom;trial.proof.sensor=trial.observation.sensor;trial.proof.authority=trial.observation.authority;
      trial.prepare();trial.segment.segment.vertices[0].pose=trial.observation.pose;trial.accept();
      const auto stop=trial.owner.advance(trial.observation,trial.policy);
      assert(stop.action==navigation::Action::stop&&stop.generation);
      trial.owner.committed(stop,Code::ok,trial.observation);trial.tick();trial.owner.advance(trial.observation,trial.policy);
      assert(trial.status().phase==w::Phase::complete);
    }
    return 0;
  }
  if(name=="terminal_request_observations"){
    for(unsigned entry=0;entry<6;++entry){
      Scenario trial;
      if(entry==5){trial.prepareLocal();trial.owner.fence(w::Reason::takeover);}
      else {trial.prepare();trial.accept();finish(trial);}
      const auto terminal=trial.status();const auto old=trial.observation;
      trial.tick(50000);trial.observation.state_id=30;trial.observation.stopped=false;
      trial.owner.advance(trial.observation,trial.policy);
      const auto high=trial.observation;trial.observation=old;trial.observation.now_us=high.now_us+10000;
      if(entry==0)assert(trial.owner.recordBinding(trial.binding,trial.proof,trial.observation,trial.policy)==Code::stale);
      else if(entry==1)assert(trial.owner.recordAnchor(trial.anchor_request,trial.anchor,trial.observation)==Code::stale);
      else if(entry==2){
        trial.anchor_request.header.id=id(81);trial.anchor.id=id(82);trial.anchor.state_id=old.state_id;
        trial.anchor.acquired_us=old.acquired_us;trial.anchor.pose=old.pose;
        assert(trial.owner.recordAnchor(trial.anchor_request,trial.anchor,trial.observation)==Code::stale);
      }else if(entry==3)assert(trial.owner.install(trial.grant,trial.observation)==Code::stale);
      else if(entry==4)assert(trial.owner.segment(trial.segment,trial.digest,trial.observation,trial.policy)==Code::stale);
      else assert(trial.owner.local(trial.local,trial.digest,trial.observation,trial.policy)==Code::stale);
      unchanged(terminal,trial.status());
    }
    return 0;
  }
  if(name=="untrusted_observations"){
    for(unsigned phase=0;phase<3;++phase)for(unsigned field=0;field<11;++field){
      Scenario trial;
      if(phase){trial.prepare();trial.accept();if(phase==2)finish(trial);}
      const auto before=phase?trial.status():w::Status{};
      const auto old=trial.observation;trial.tick(100000);trial.observation.state_id=100;
      if(field==0)++trial.observation.identity.boot_id;
      else if(field==1)++trial.observation.identity.robot_id;
      else if(field==2)trial.observation.state_id=0;
      else if(field==3)trial.observation.acquired_us=0;
      else if(field==4)++trial.observation.acquired_us;
      else if(field==5)trial.observation.pose.x_m=std::numeric_limits<double>::quiet_NaN();
      else if(field==6)trial.observation.reset=0;
      else if(field==7)trial.observation.odom=0;
      else if(field==8)trial.observation.sensor=0;
      else if(field==9)trial.observation.revision.active_hash={};
      else trial.observation.revision.config_epoch=0;
      const auto decision=trial.owner.advance(trial.observation,trial.policy);
      if(phase==1)assert(decision.action==navigation::Action::stop&&trial.status().phase==w::Phase::held);
      else {assert(decision.action==navigation::Action::none);if(phase)unchanged(before,trial.status());}
      trial.observation=old;trial.tick();if(phase)replacement(trial);
      trial.bind();assert(trial.status().phase==w::Phase::bound);
    }
    Scenario empty;auto future=empty.observation;future.now_us=future.acquired_us=2000000;future.state_id=100;
    assert(empty.owner.advance(future,empty.policy).action==navigation::Action::none);empty.bind();return 0;
  }
  if(name=="terminal_obsolete_observations"){
    s.prepare();s.accept();const auto obsolete=finish(s);const auto terminal=s.status();
    auto future=s.observation;future.now_us=future.acquired_us=2000000;future.state_id=100;
    s.owner.committed(obsolete,Code::ok,future);s.owner.committed(obsolete,Code::not_ready,future);
    auto malformed=s.segment;malformed.segment.count=0;
    assert(s.owner.segment(malformed,s.digest,future,s.policy)==Code::invalid);
    auto stale=s.segment;++stale.header.link;
    assert(s.owner.segment(stale,s.digest,future,s.policy)==Code::stale);
    auto binding=s.binding;++binding.header.link;
    assert(s.owner.recordBinding(binding,s.proof,future,s.policy)==Code::stale);
    auto anchor=s.anchor_request;++anchor.header.link;
    assert(s.owner.recordAnchor(anchor,s.anchor,future)==Code::stale);
    auto grant=s.grant;++grant.header.link;
    assert(s.owner.install(grant,future)==Code::stale);
    unchanged(terminal,s.status());s.tick();replacement(s);s.bind();return 0;
  }
  s.prepare();
  if(name=="wire_rounding"){
    s.policy.wire_position_m=1e-12;
    assert(s.owner.segment(s.segment,s.digest,s.observation,s.policy)==Code::invalid);
    s.policy.wire_position_m=1e-8;s.policy.max_speed_mps=double(s.segment.segment.vertices[0].speed);
    assert(s.owner.segment(s.segment,s.digest,s.observation,s.policy)==Code::invalid);return 0;
  }
  if(name=="anchor"){
    auto late=s.anchor;s.tick();assert(s.owner.recordAnchor(s.anchor_request,late,s.observation)==Code::ok);
    s.anchor_request.header.id=id(66);assert(s.owner.recordAnchor(s.anchor_request,late,s.observation)==Code::stale);
    auto changed=s.segment;++changed.segment.scope.host_origin;
    assert(s.owner.segment(changed,s.digest,s.observation,s.policy)==Code::stale);
    ++s.observation.link;assert(s.owner.segment(s.segment,s.digest,s.observation,s.policy)==Code::stale);return 0;
  }
  if(name=="grant"){
    auto changed=s.segment;changed.segment.grant=id(99);
    assert(s.owner.segment(changed,s.digest,s.observation,s.policy)==Code::not_ready);
    assert(s.owner.segment(s.segment,hash(99),s.observation,s.policy)==Code::not_ready);
    ++s.grant.grant.expires;assert(s.owner.install(s.grant,s.observation)==Code::conflict);return 0;
  }
  if(name=="zero_motion")s.segment.segment.vertices[0].pose=s.observation.pose;
  s.accept();
  if(name=="stale_segment_success"||name=="stale_segment_failure"){
    const auto old=finish(s);next(s);const auto before=s.status();
    assert(before.phase==w::Phase::bound&&before.index==1);
    s.owner.committed(old,name=="stale_segment_success"?Code::ok:Code::not_ready,s.observation);
    unchanged(before,s.status());s.tick();const auto d=s.owner.advance(s.observation,s.policy);
    assert(d.index==1&&protocol::equal(d.digest,s.digest)&&d.generation>old.generation);
    s.owner.committed(d,Code::ok,s.observation);assert(s.status().phase==w::Phase::tracking);return 0;
  }
  if(name=="no_commit"||name=="unacknowledged_stop"||name=="zero_motion"){
    if(name=="unacknowledged_stop"){
      s.tick();s.owner.committed(s.owner.advance(s.observation,s.policy),Code::ok,s.observation);
    }
    s.tick();s.observation.pose=s.segment.segment.vertices[0].pose;s.observation.stopped=name!="unacknowledged_stop";
    const auto stop=s.owner.advance(s.observation,s.policy);assert(stop.action==navigation::Action::stop);
    if(name=="zero_motion")s.owner.committed(stop,Code::ok,s.observation);
    s.tick();s.observation.stopped=true;s.owner.advance(s.observation,s.policy);
    assert((s.status().phase==w::Phase::complete)==(name=="zero_motion"));return 0;
  }
  if(name=="decision_reordering"){
    s.tick();const auto old=s.owner.advance(s.observation,s.policy);
    s.tick();const auto current=s.owner.advance(s.observation,s.policy);assert(current.generation>old.generation);
    const auto before=s.status();
    s.owner.committed(old,Code::ok,s.observation);unchanged(before,s.status());
    s.owner.committed(old,Code::not_ready,s.observation);unchanged(before,s.status());
    s.owner.committed(current,Code::ok,s.observation);const auto tracking=s.status();assert(tracking.phase==w::Phase::tracking);
    s.owner.committed(current,Code::not_ready,s.observation);unchanged(tracking,s.status());
    s.owner.committed(current,Code::ok,s.observation);unchanged(tracking,s.status());return 0;
  }
  if(name=="changed_decision"){
    s.tick();const auto current=s.owner.advance(s.observation,s.policy);const auto before=s.status();
    for(unsigned field=0;field<14;++field){
      auto changed=current;
      switch(field){
        case 0: changed.action=navigation::Action::stop;break;
        case 1: changed.key.operation=id(99);break;
        case 2: ++changed.key.controller;break;
        case 3: ++changed.key.token;break;
        case 4: ++changed.generation;break;
        case 5: ++changed.index;break;
        case 6: changed.digest=hash(99);break;
        case 7: ++changed.deadline;break;
        case 8: changed.reason=w::Reason::stopped;break;
        case 9: changed.velocity.v_mps+=.01;break;
        case 10: changed.velocity.w_radps+=.01;break;
        case 11: changed.position_error_m+=.01;break;
        case 12: changed.yaw_error_rad+=.01;break;
        default: changed.stopping_m+=.01;
      }
      s.owner.committed(changed,Code::ok,s.observation);unchanged(before,s.status());
      s.owner.committed(changed,Code::not_ready,s.observation);unchanged(before,s.status());
    }
    s.owner.committed(current,Code::ok,s.observation);assert(s.status().phase==w::Phase::tracking);return 0;
  }
  if(name=="stale_stop"||name=="rejected_stop"||name=="duplicate_stop"){
    s.tick();s.observation.pose.x_m=.03;
    const auto old=s.owner.advance(s.observation,s.policy);assert(old.action==navigation::Action::stop);
    s.tick();const auto current=s.owner.advance(s.observation,s.policy);assert(current.generation>old.generation);
    const auto before=s.status();s.owner.committed(old,Code::ok,s.observation);unchanged(before,s.status());
    s.owner.committed(old,Code::not_ready,s.observation);unchanged(before,s.status());
    if(name=="rejected_stop"){
      s.owner.committed(current,Code::not_ready,s.observation);const auto held=s.status();assert(held.phase==w::Phase::held);
      s.owner.committed(current,Code::ok,s.observation);s.tick();s.owner.advance(s.observation,s.policy);
      unchanged(held,s.status());return 0;
    }
    if(name=="duplicate_stop"){
      s.owner.committed(current,Code::ok,s.observation);
      s.tick();s.owner.committed(current,Code::not_ready,s.observation);
      s.owner.committed(current,Code::ok,s.observation);s.owner.advance(s.observation,s.policy);
      assert(s.status().phase==w::Phase::complete);return 0;
    }
    s.tick();s.owner.advance(s.observation,s.policy);assert(s.status().phase!=w::Phase::complete);return 0;
  }
  if(name=="invalidated_callbacks"){
    for(unsigned cause=0;cause<6;++cause){
      Scenario trial;trial.prepare();trial.accept();trial.tick();const auto old=trial.owner.advance(trial.observation,trial.policy);
      navigation::Decision stop;
      if(cause==0)assert(trial.owner.cancel(trial.binding.header,trial.proof.key,w::Reason::cancelled,stop)==Code::ok);
      else if(cause==1)stop=trial.owner.fence(w::Reason::takeover);
      else if(cause==2)stop=trial.owner.fence(w::Reason::partition);
      else if(cause==3)assert(trial.owner.releaseGrant(trial.binding.header,{trial.proof.key,trial.grant.grant.id},stop)==Code::ok);
      else if(cause==4){trial.observation.pose.y_m=.1;stop=trial.owner.advance(trial.observation,trial.policy);}
      else finish(trial);
      const auto before=trial.status();
      trial.owner.committed(old,Code::ok,trial.observation);trial.owner.committed(old,Code::not_ready,trial.observation);
      trial.owner.committed(stop,Code::not_ready,trial.observation);unchanged(before,trial.status());
      trial.binding.header.id=id(41);trial.binding.bind.operation=id(42);
      trial.binding.bind.expected_controller=trial.owner.generation();
      trial.proof.key={trial.binding.bind.operation,trial.owner.generation()+1,43};trial.bind();
      const auto successor=trial.status();trial.owner.committed(old,Code::ok,trial.observation);
      trial.owner.committed(old,Code::not_ready,trial.observation);trial.owner.committed(stop,Code::not_ready,trial.observation);
      unchanged(successor,trial.status());
    }
    return 0;
  }
  if(name=="completion_evidence"){
    for(unsigned evidence=0;evidence<9;++evidence){
      Scenario trial;trial.prepare();trial.accept();trial.tick();trial.observation.pose.x_m=.03;
      const auto stop=trial.owner.advance(trial.observation,trial.policy);
      trial.observation.now_us+=5000;trial.owner.committed(stop,Code::ok,trial.observation);
      const auto committed=trial.observation;trial.tick();
      if(evidence==0)trial.observation.stopped=false;
      else if(evidence==1)trial.observation.acquired_us=committed.now_us;
      else if(evidence==2)trial.observation.acquired_us=committed.acquired_us;
      else if(evidence==3)trial.observation.state_id=committed.state_id;
      else if(evidence==4)trial.observation.state_id=committed.state_id-1;
      else if(evidence==5)trial.observation.pose.x_m=0;
      else if(evidence==6)trial.observation.pose.yaw_rad=.2;
      else if(evidence==7)++trial.observation.odom;
      else trial.observation.now_us=trial.grant.grant.expires;
      trial.owner.advance(trial.observation,trial.policy);assert(trial.status().phase!=w::Phase::complete);
      if(evidence<7&&evidence!=3&&evidence!=4){
        const auto latest_id=trial.observation.state_id;
        trial.observation=committed;trial.observation.state_id=latest_id;trial.tick(20000);trial.owner.advance(trial.observation,trial.policy);
        assert(trial.status().phase==w::Phase::complete);
      }else assert(trial.status().phase==w::Phase::held);
    }
    return 0;
  }
  if(name=="stop_ack_scope"){
    for(unsigned evidence=0;evidence<7;++evidence){
      Scenario trial;trial.prepare();trial.accept();trial.tick();trial.observation.pose.x_m=.03;
      const auto stop=trial.owner.advance(trial.observation,trial.policy);
      if(evidence==0)++trial.observation.token;
      else if(evidence==1)++trial.observation.link;
      else if(evidence==2)trial.observation.now_us=trial.grant.grant.expires;
      else if(evidence==3){--trial.observation.now_us;--trial.observation.acquired_us;}
      else if(evidence==4)--trial.observation.state_id;
      else if(evidence==5)--trial.observation.acquired_us;
      else {++trial.observation.now_us;++trial.observation.acquired_us;}
      trial.owner.committed(stop,Code::ok,trial.observation);assert(trial.status().phase==w::Phase::held);
      trial.tick();trial.owner.advance(trial.observation,trial.policy);assert(trial.status().phase!=w::Phase::complete);
    }
    return 0;
  }
  if(name=="decision_exhaustion"){
    navigation::OwnerTestAccess::decisionGeneration(s.owner,UINT64_MAX-1);s.tick();
    const auto last=s.owner.advance(s.observation,s.policy);assert(last.generation==UINT64_MAX);
    s.owner.committed(last,Code::ok,s.observation);assert(s.status().phase==w::Phase::tracking);
    s.tick();const auto stop=s.owner.advance(s.observation,s.policy);
    assert(stop.action==navigation::Action::stop&&stop.generation==0&&stop.reason==w::Reason::output_full);
    const auto held=s.status();assert(held.phase==w::Phase::held);
    s.owner.committed(last,Code::not_ready,s.observation);s.owner.committed(stop,Code::ok,s.observation);unchanged(held,s.status());
    s.binding.header.id=id(41);s.binding.bind.operation=id(42);s.binding.bind.expected_controller=s.owner.generation();
    s.proof.key={s.binding.bind.operation,s.owner.generation()+1,43};s.bind();s.anchorNow();
    s.segment.segment.scope.operation=s.proof.key.operation;s.segment.segment.scope.controller=s.proof.key.controller;
    s.segment.segment.scope.token=s.proof.key.token;
    assert(s.owner.segment(s.segment,s.digest,s.observation,s.policy)==Code::full);
    Scenario local;navigation::OwnerTestAccess::decisionGeneration(local.owner,UINT64_MAX-1);local.prepareLocal();
    const auto start=local.owner.advance(local.observation,local.policy);assert(start.generation==UINT64_MAX);
    const auto refusal=local.owner.advance(local.observation,local.policy);assert(refusal.action==navigation::Action::stop);
    local.owner.committed(start,Code::ok,local.observation);assert(local.status().phase==w::Phase::held);
    local.binding.header.id=id(41);local.binding.bind.operation=id(42);local.binding.bind.expected_controller=local.owner.generation();
    local.proof.key={local.binding.bind.operation,local.owner.generation()+1,43};local.bind();
    local.local.local.key=local.proof.key;
    assert(local.owner.local(local.local,local.digest,local.observation,local.policy)==Code::full);
    Scenario endpoint;endpoint.prepare();endpoint.accept();endpoint.tick();endpoint.observation.pose.x_m=.03;
    navigation::OwnerTestAccess::decisionGeneration(endpoint.owner,UINT64_MAX-1);
    const auto last_stop=endpoint.owner.advance(endpoint.observation,endpoint.policy);assert(last_stop.generation==UINT64_MAX);
    endpoint.owner.committed(last_stop,Code::ok,endpoint.observation);endpoint.tick();
    endpoint.owner.advance(endpoint.observation,endpoint.policy);assert(endpoint.status().phase==w::Phase::complete);return 0;
  }
  if(name=="clock_pending"||name=="clock_wait"||name=="stale_after_moving"){
    s.tick();s.observation.pose.x_m=.03;const auto stop=s.owner.advance(s.observation,s.policy);
    if(name!="clock_pending")s.owner.committed(stop,Code::ok,s.observation);
    s.tick(40000);s.observation.state_id=21;s.observation.stopped=false;
    const auto newer=s.owner.advance(s.observation,s.policy);
    s.observation.now_us=name=="stale_after_moving"?1060000:1030000;
    s.observation.acquired_us=1030000;s.observation.state_id=20;s.observation.stopped=true;
    const auto rejected=s.owner.advance(s.observation,s.policy);
    assert(rejected.action==navigation::Action::stop&&!rejected.generation);
    assert(s.status().phase==w::Phase::held);
    assert(rejected.reason==(name=="stale_after_moving"?w::Reason::stale_scope:w::Reason::clock));
    const auto held=s.status();s.owner.committed(rejected,Code::ok,s.observation);
    s.owner.committed(newer,Code::ok,s.observation);s.owner.committed(stop,Code::ok,s.observation);
    s.tick(40000);s.owner.advance(s.observation,s.policy);unchanged(held,s.status());return 0;
  }
  if(name=="observation_order"){
    for(unsigned callback=0;callback<2;++callback)for(unsigned change=0;change<5;++change){
      Scenario trial;trial.prepare();trial.accept();trial.tick();
      const auto decision=trial.owner.advance(trial.observation,trial.policy);
      const auto old=trial.observation;trial.observation.now_us+=10000;
      if(change==0)trial.observation.now_us=trial.observation.acquired_us=old.now_us-1;
      else if(change==1){--trial.observation.state_id;++trial.observation.acquired_us;}
      else if(change==2){++trial.observation.state_id;--trial.observation.acquired_us;}
      else if(change==3)++trial.observation.acquired_us;
      else {--trial.observation.state_id;--trial.observation.acquired_us;}
      if(callback)trial.owner.committed(decision,Code::ok,trial.observation);
      else assert(trial.owner.advance(trial.observation,trial.policy).generation==0);
      assert(trial.status().phase==w::Phase::held);
      assert(trial.status().reason==(change==0?w::Reason::clock:w::Reason::stale_scope));
      const auto held=trial.status();trial.observation=old;trial.tick(20000);
      trial.owner.committed(decision,Code::ok,trial.observation);trial.owner.advance(trial.observation,trial.policy);
      unchanged(held,trial.status());
    }
    return 0;
  }
  if(name=="duplicate_observation"){
    s.tick();s.observation.pose.x_m=.03;const auto stop=s.owner.advance(s.observation,s.policy);
    s.observation.now_us+=5000;s.owner.committed(stop,Code::ok,s.observation);
    for(unsigned i=0;i<3;++i){++s.observation.now_us;assert(s.owner.advance(s.observation,s.policy).action==navigation::Action::stop);}
    assert(s.status().phase==w::Phase::bound);
    s.tick();s.observation.stopped=false;s.owner.advance(s.observation,s.policy);
    s.observation.stopped=true;++s.observation.now_us;s.owner.advance(s.observation,s.policy);
    assert(s.status().phase==w::Phase::bound);
    ++s.observation.state_id;++s.observation.now_us;s.owner.advance(s.observation,s.policy);
    assert(s.status().phase==w::Phase::bound);
    s.tick();s.owner.advance(s.observation,s.policy);assert(s.status().phase==w::Phase::complete);return 0;
  }
  if(name=="callback_after_observation"){
    for(unsigned local=0;local<2;++local)for(unsigned change=0;change<4;++change){
      Scenario trial;if(local)trial.prepareLocal();else {trial.prepare();trial.accept();}
      trial.tick();if(!local)trial.observation.pose.x_m=.03;
      const auto decision=trial.owner.advance(trial.observation,trial.policy);const auto old=trial.observation;
      trial.tick(30000);
      if(local)assert(trial.owner.local(trial.local,trial.digest,trial.observation,trial.policy)==Code::ok);
      else trial.accept();
      if(change==0){trial.observation=old;trial.observation.now_us+=40000;}
      else if(change==1){trial.observation.now_us-=1;trial.observation.acquired_us-=2;}
      else if(change==2){trial.observation.state_id=old.state_id;trial.observation.acquired_us=old.acquired_us;}
      trial.owner.committed(decision,Code::ok,trial.observation);
      if(change<3)assert(trial.status().phase==w::Phase::held);
      else if(local)assert(trial.status().phase==w::Phase::local);
      else {trial.tick();trial.owner.advance(trial.observation,trial.policy);assert(trial.status().phase==w::Phase::complete);}
    }
    return 0;
  }
  if(name=="obsolete_observations"){
    s.tick();const auto old=s.owner.advance(s.observation,s.policy);
    s.tick();const auto current=s.owner.advance(s.observation,s.policy);
    auto future=s.observation;future.now_us+=50000;future.acquired_us=future.now_us;future.state_id+=10;
    s.owner.committed(old,Code::ok,future);s.owner.committed(old,Code::not_ready,future);
    auto altered=current;++altered.deadline;s.owner.committed(altered,Code::ok,future);
    auto request=s.segment;request.header.link++;
    assert(s.owner.segment(request,s.digest,future,s.policy)==Code::stale);
    assert(s.owner.segment(s.segment,hash(99),future,s.policy)==Code::conflict);
    auto grant=s.grant;grant.grant.expires++;
    assert(s.owner.install(grant,future)==Code::conflict);
    auto anchor=s.anchor;anchor.pose.x_m+=.01;
    assert(s.owner.recordAnchor(s.anchor_request,anchor,future)==Code::conflict);
    auto binding=s.binding;binding.bind.owner++;
    assert(s.owner.recordBinding(binding,s.proof,future,s.policy)==Code::conflict);
    s.owner.committed(current,Code::ok,s.observation);assert(s.status().phase==w::Phase::tracking);
    finish(s);return 0;
  }
  if(name=="observation_exhaustion"){
    s.tick();s.observation.state_id=UINT64_MAX-1;s.observation.pose.x_m=.03;
    const auto stop=s.owner.advance(s.observation,s.policy);s.owner.committed(stop,Code::ok,s.observation);
    s.tick();s.owner.advance(s.observation,s.policy);assert(s.status().phase==w::Phase::complete);
    s.owner.fence(w::Reason::replaced);replacement(s);s.observation.state_id=1;s.observation.now_us++;
    assert(s.owner.recordBinding(s.binding,s.proof,s.observation,s.policy)==Code::stale);
    s.observation.state_id=UINT64_MAX;s.bind();s.anchorNow();
    ++s.observation.now_us;s.observation.state_id=1;s.owner.advance(s.observation,s.policy);
    assert(s.status().phase==w::Phase::held);return 0;
  }
  if(name=="observation_acceleration"){
    s.tick();const auto first=s.owner.advance(s.observation,s.policy);
    s.tick();const auto second=s.owner.advance(s.observation,s.policy);
    assert(first.velocity.v_mps>0&&second.velocity.v_mps==2*first.velocity.v_mps);
    s.owner.committed(second,Code::ok,s.observation);
    s.observation.now_us+=5000;s.accept();s.observation.now_us+=5000;
    const auto third=s.owner.advance(s.observation,s.policy);
    assert(std::abs(third.velocity.v_mps-second.velocity.v_mps-.01)<1e-12);return 0;
  }
  if(name=="status_scope"){
    auto query=s.binding.header;query.id=id(70);++query.identity.session_id;w::Status status{};
    assert(s.owner.status(query,s.proof.key,status)==Code::ok&&status.original_session==s.binding.header.identity.session_id);
    w::Event event{};event.kind=15;event.subtype=131;event.header=query;event.status=status;
    assert(w::namesOperation(event,s.binding.header,s.proof.key));
    ++event.status.original_session;assert(!w::namesOperation(event,s.binding.header,s.proof.key));event.status=status;
    ++event.header.identity.boot_id;assert(!w::namesOperation(event,s.binding.header,s.proof.key));event.header=query;
    ++event.header.link;assert(!w::namesOperation(event,s.binding.header,s.proof.key));event.header=query;
    event.header.runtime=id(71);assert(!w::namesOperation(event,s.binding.header,s.proof.key));event.header=query;
    ++event.status.key.token;assert(!w::namesOperation(event,s.binding.header,s.proof.key));
    navigation::Decision d;assert(s.owner.cancel(query,s.proof.key,w::Reason::cancelled,d)==Code::stale);
    w::GrantKey grant_key{s.proof.key,s.grant.grant.id};assert(s.owner.releaseGrant(query,grant_key,d)==Code::stale);
    auto wrong=query;++wrong.identity.boot_id;assert(s.owner.status(wrong,s.proof.key,status)==Code::stale);
    wrong=query;++wrong.link;assert(s.owner.status(wrong,s.proof.key,status)==Code::stale);
    wrong=query;wrong.runtime=id(71);assert(s.owner.status(wrong,s.proof.key,status)==Code::stale);
    auto token=s.proof.key;++token.token;assert(s.owner.status(query,token,status)==Code::stale);return 0;
  }
  if(name=="duplicate"){
    const auto deadline=s.status().deadline;s.tick(20000);assert(s.owner.segment(s.segment,s.digest,s.observation,s.policy)==Code::ok);
    assert(s.status().deadline==deadline);++s.segment.segment.deadline;
    assert(s.owner.segment(s.segment,hash(99),s.observation,s.policy)==Code::conflict);return 0;
  }
  if(name=="takeover"){
    const auto d=s.owner.fence(w::Reason::takeover);assert(d.action==navigation::Action::stop);
    assert(s.owner.advance(s.observation,s.policy).action==navigation::Action::none);
    s.binding.header.id=id(41);s.binding.bind.operation=id(42);s.binding.bind.expected_controller=s.owner.generation();
    s.proof.key={s.binding.bind.operation,s.owner.generation()+1,43};s.bind();
    navigation::Decision stale;assert(s.owner.cancel(s.segment.header,w::key(s.segment.segment.scope),w::Reason::cancelled,stale)==Code::stale);
    assert(s.owner.advance(s.observation,s.policy).action==navigation::Action::none);return 0;
  }
  if(name=="expiry"){
    s.tick(300000);auto d=s.owner.advance(s.observation,s.policy);
    assert(d.action==navigation::Action::stop&&d.reason==w::Reason::expired);
    assert(s.status().phase==w::Phase::held);return 0;
  }
  if(name=="deviation"){
    s.tick();s.observation.pose.y_m=.1;auto d=s.owner.advance(s.observation,s.policy);
    assert(d.action==navigation::Action::stop&&d.reason==w::Reason::deviation);return 0;
  }
  if(name=="commit_refusal"){
    s.tick();auto d=s.owner.advance(s.observation,s.policy);assert(d.action==navigation::Action::path_velocity);
    assert(s.status().phase==w::Phase::bound);s.owner.committed(d,Code::not_ready,s.observation);
    assert(s.status().phase==w::Phase::held);return 0;
  }
  assert(name=="complete");s.tick();auto d=s.owner.advance(s.observation,s.policy);
  assert(d.action==navigation::Action::path_velocity&&d.velocity.v_mps>0);
  assert(d.velocity.v_mps-std::abs(d.velocity.w_radps)*s.policy.track_m*.5>=0);
  s.owner.committed(d,Code::ok,s.observation);assert(s.status().phase==w::Phase::tracking);
  s.tick();s.observation.pose.x_m=.03;s.observation.stopped=false;d=s.owner.advance(s.observation,s.policy);
  assert(d.action==navigation::Action::stop);s.owner.committed(d,Code::ok,s.observation);
  assert(s.status().phase!=w::Phase::complete);s.observation.stopped=true;
  assert(s.owner.advance(s.observation,s.policy).action==navigation::Action::stop);
  s.tick();assert(s.owner.advance(s.observation,s.policy).action==navigation::Action::none);
  assert(s.status().phase==w::Phase::complete&&s.status().state_id==s.observation.state_id);
  std::cout<<"owner_bytes="<<sizeof(navigation::Owner)<<" request_bytes="<<sizeof(w::Request)<<" event_bytes="<<sizeof(w::Event)<<'\n';
}
