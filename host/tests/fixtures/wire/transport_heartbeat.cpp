#include "protocol/session.h"
#include <cassert>
#include <cstdio>
#include <cstring>
#include <initializer_list>
using namespace protocol;
static unsigned calls=0;
static uint64_t heldEpoch=0,heldExpiry=0;
static bool authenticated=true;
static bool auth(const fleet_contract::Frame&){return authenticated;}
static bool seal(const fleet_contract::Frame&f,fleet_contract::Frame&out){out=f;return true;}
static Result control(const FeatureRequest&,FeatureReplyBuffer&){++calls;return {Code::unsupported};}
struct Fixture {
  NegotiatedState storage;
  SessionPolicy policy;
  ProtocolContext ctx;
  uint8_t payload[128]={},wire[4130]={};
  uint64_t mask;
  explicit Fixture(uint64_t features):policy({auth,seal}),mask(features) {
    authenticated=true;calls=0;heldEpoch=heldExpiry=0;
    FeatureHooks hooks;hooks.control=control;assert(policy.bind_features(hooks));
    PolicyOptions o;o.mode=NegotiationMode::prefer_v2;o.supported=features;assert(policy.configure(o,storage));
    ctx={};ctx.identity.kind=IdentityKind::connected;ctx.identity.connected={1,99,10};
    ctx.connect_timeout_ms=5000;ctx.capabilities=3;ctx.now_us=1000;ctx.stopped=true;ctx.authenticated=true;
    assert(policy.begin(ctx).dispatch_legacy);
    auto d=policy.received(ctx,frame(5,1,37,1));assert(d.dispatch_legacy&&d.count==0);
    payload[0]=6;fleet_contract::Offer offer;offer.min_version=offer.max_version=2;offer.supported=features;
    assert(fleet_contract::encodeOffer(offer,payload+33,20));execute(policy.received(ctx,frame(5,2,53,1)));
    assert(policy.version()==2);assert(fleet_contract::encodeOffer(offer,payload,20));
    execute(policy.received(ctx,frame(8,3,20,2)));assert(policy.tick(ctx).mode==Mode::active);
    memset(payload,0,sizeof(payload));heldEpoch=42;heldExpiry=80000000;ctx.stopped=false;
  }
  fleet_contract::Frame frame(uint8_t kind,uint32_t seq,size_t n,uint8_t version=2) {
    fleet_contract::Frame f;f.kind=kind;f.seq=seq;f.robot_id=1;f.session_id=10;f.boot_id=version==2?99:0;
    f.version=version;f.payload=payload;f.size=n;return f;
  }
  void execute(const Disposition&d) {
    for(size_t i=0;i<d.count;++i){const auto&a=d.actions[i];
      if(a.kind==ActionKind::set_version)assert(policy.select_version(*a.frame).ok());
      if(a.kind==ActionKind::send){size_t n=0;assert(policy.encode(*a.frame,wire,sizeof(wire),n).ok());}
      if(a.kind==ActionKind::stop){heldEpoch=heldExpiry=0;}
    }
  }
  void heartbeat(uint32_t seq) {
    auto f=frame(5,seq,93);assert(canonicalHeartbeat(f));auto d=policy.received(ctx,f);
    assert(d.mode==Mode::active&&!d.dispatch_legacy&&d.count==1);
    assert(d.actions[0].kind==ActionKind::send&&d.actions[0].frame->kind==4);
    assert(fleet::get(d.actions[0].frame->payload,4)==seq&&d.actions[0].frame->payload[4]==fleet::OK);
    execute(d);assert(calls==0&&heldEpoch==42&&heldExpiry==80000000&&!ctx.stopped);
  }
};
int main(){
  static_assert(sizeof(SessionPolicy)<=96,"legacy adapter budget");
  static_assert(sizeof(NegotiatedState)<=12288,"fixed policy storage budget");
  for(uint64_t owner:{uint64_t(0),uint64_t(3),uint64_t(15)}) {
    Fixture f(owner|fleet_contract::KEEPALIVE_FEATURE);
    for(uint32_t seq=4;seq<44;++seq){f.ctx.now_us+=1000000;f.heartbeat(seq);}
    // A transport heartbeat never manufactures STATE or acquisition evidence.
    assert(f.policy.tick(f.ctx).mode==Mode::active&&calls==0);
  }
  for(unsigned bad=0;bad<7;++bad) {
    Fixture f(fleet_contract::KEEPALIVE_FEATURE);auto input=f.frame(5,4,93);
    if(bad==0){f.payload[33]=1;assert(!canonicalHeartbeat(input));}
    if(bad==1){input.uptime_ms=1;assert(!canonicalHeartbeat(input));}
    if(bad==2)input.boot_id=100;
    if(bad==3)input.session_id=11;
    if(bad==4)authenticated=false;
    if(bad==5){f.heartbeat(4);input.seq=4;}
    if(bad==6){f.heartbeat(4);input.seq=4u+0x80000000u;}
    auto d=f.policy.received(f.ctx,input);assert(calls==0);
    assert(d.mode==Mode::closed || (d.count==2&&d.actions[0].kind==ActionKind::stop&&d.actions[1].frame->payload[4]!=0));
  }
  {Fixture old(3);auto d=old.policy.received(old.ctx,old.frame(5,4,93));
    assert(calls==1&&d.count==2&&d.actions[0].kind==ActionKind::stop);}
  // Structural helper does not authorize a pre-startup or capability-off command.
  {Fixture f(fleet_contract::KEEPALIVE_FEATURE);auto input=f.frame(5,4,37,1);
    assert(canonicalHeartbeat(input));f.payload[3]=1;assert(!canonicalHeartbeat(input));}
  puts("heartbeat provider ok");
}
