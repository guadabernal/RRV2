#include "navigation/owner.h"
#include <cassert>
#include <iostream>
#include <string>

namespace w=protocol::navigation;
using protocol::Code;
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
  void prepareLocal(){
    binding.bind.mode=w::Mode::isolated_local;binding.bind.policy={};binding.bind.coordinator={};binding.bind.coordinator_epoch=0;bind();
    local.kind=16;local.header=binding.header;local.header.id=id(80);
    local.local={proof.key,observation.revision,observation.reset,observation.sensor,
      binding.bind.host_origin,binding.bind.host_odom,binding.bind.owner,proof.authority,observation.now_us+100000,{}};
    assert(owner.local(local,digest,observation,policy)==Code::ok);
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
  s.accept();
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
