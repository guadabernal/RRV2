#include "protocol/session.h"
#include <cassert>
#include <cstdio>
#include <cstring>
using namespace protocol;
static NegotiatedState storage,second;
static SessionPolicy policy({feature_wire::yes, nullptr});
static uint8_t wireBytes[4130],payload[4096];
static ProtocolContext ctx;
static int calls=0;
static bool auth(const fleet_contract::Frame&){return true;}
static bool seal(const fleet_contract::Frame&f,fleet_contract::Frame&out){out=f;return true;}
static Revision revision(){Revision r={1,1,{}};r.active_hash.bytes[0]=1;return r;}
static bool readRevision(Revision&out){out=revision();return true;}
static Result control(const FeatureRequest&,FeatureReplyBuffer&out){++calls;return out.publish(nullptr,0)?Result{Code::ok}:Result{Code::invalid};}
static fleet_contract::Frame frame(uint8_t kind,uint32_t seq,const uint8_t*p,size_t n,uint8_t version=1){
  fleet_contract::Frame f;f.kind=kind;f.seq=seq;f.robot_id=1;f.session_id=10;f.boot_id=version==2?99:0;f.version=version;f.payload=p;f.size=n;return f;
}
static void execute(const Disposition&d){for(size_t i=0;i<d.count;++i){const auto&a=d.actions[i];
  if(a.kind==ActionKind::set_version)assert(policy.select_version(*a.frame).ok());
  if(a.kind==ActionKind::send){size_t n=0;assert(policy.encode(*a.frame,wireBytes,sizeof(wireBytes),n).ok());}
}}
// Authority now requires HEALTH for its grant; frozen payloads are unchanged.
static void setup(uint64_t supported=15){
  // A single configured owner reuses storage only across connection close/begin.
  static bool configured=false;
  if(!configured){policy=SessionPolicy({auth,seal});FeatureHooks hooks;hooks.control=control;hooks.read_revision=readRevision;
    assert(policy.bind_features(hooks));PolicyOptions o;o.mode=NegotiationMode::prefer_v2;o.supported=supported;
    assert(policy.configure(o,storage));configured=true;
  }else policy.close();
  ctx={};ctx.identity.kind=IdentityKind::connected;ctx.identity.connected={1,99,10};ctx.connect_timeout_ms=5000;ctx.capabilities=3;ctx.now_us=1000;ctx.stopped=true;
  assert(policy.begin(ctx).dispatch_legacy);ctx.authenticated=true;memset(payload,0,sizeof(payload));
  assert(policy.received(ctx,frame(5,1,payload,37)).dispatch_legacy);
}
static Disposition offer(uint64_t supported=15,uint64_t required=0){
  payload[0]=6;fleet_contract::Offer o;o.min_version=o.max_version=2;o.supported=supported;o.required=required;
  assert(fleet_contract::encodeOffer(o,payload+33,20));return policy.received(ctx,frame(5,2,payload,53));
}
static void active(){setup();auto d=offer();assert(d.mode==Mode::negotiating&&d.count==5);
  assert(d.actions[0].kind==ActionKind::stop&&d.actions[1].kind==ActionKind::defer_start&&d.actions[2].frame->version==1);
  execute(d);assert(policy.version()==2);
  fleet_contract::Offer o;o.min_version=o.max_version=2;o.supported=15;fleet_contract::encodeOffer(o,payload,20);
  d=policy.received(ctx,frame(8,3,payload,20,2));assert(d.mode==Mode::negotiating&&d.count==3);
  assert(d.actions[0].kind==ActionKind::send&&d.actions[1].kind==ActionKind::set_version&&d.actions[2].kind==ActionKind::resume_start);
  execute(d);assert(policy.tick(ctx).mode==Mode::active);
}
int main(){
  static_assert(sizeof(SessionPolicy)<=96,"legacy policy budget");
  static_assert(sizeof(NegotiatedState)<=12288,"explicit opt-in state budget");
  active();
  PolicyOptions options;options.mode=NegotiationMode::prefer_v2;
  assert(!policy.configure(options,second));
  SessionPolicy another({auth,seal});assert(!another.configure(options,storage));
  auto copied=policy;assert(copied.tick(ctx).mode==Mode::closed);
  copied.close();assert(policy.version()==2&&policy.tick(ctx).mode==Mode::active);
  // No current-state evidence -> expired and no owner invocation.
  FeatureRequest r={};r.kind=RequestKind::motion;r.motion.meta={{1,99,10},4};r.motion.opcode=MotionOpcode::drive;r.motion.owner_id=1;r.motion.authority_epoch=1;
  r.motion.config_epoch=1;r.motion.observed_state_id=10;r.motion.active_hash=revision().active_hash;r.motion.left=5;r.motion.lease_ms=300;
  size_t n=0;uint8_t kind=0;assert(feature_wire::encodeRequest(r,kind,payload,sizeof(payload),n));
  auto d=policy.received(ctx,frame(kind,4,payload,n,2));assert(d.actions[1].frame->payload[4]==fleet::EXPIRED&&calls==0);
  static uint8_t stateBytes[20]={};SampleStamp stamp={10,1000,revision()};fleet_contract::Frame sample;
  assert(policy.encode_measurement(2,{stateBytes,20},stamp,sample).ok());
  assert(feature_wire::encodeRequest(r,kind,payload,sizeof(payload),n));
  d=policy.received(ctx,frame(kind,5,payload,n,2));assert(d.mode==Mode::active&&calls==1);
  // Duplicate, half-range and expired observations never dispatch motion.
  d=policy.received(ctx,frame(kind,5,payload,n,2));assert(d.actions[1].frame->payload[4]==fleet::EXPIRED&&calls==1);
  d=policy.received(ctx,frame(kind,5u+0x80000000u,payload,n,2));assert(d.actions[1].frame->payload[4]==fleet::EXPIRED&&calls==1);
  ctx.now_us=501001;d=policy.received(ctx,frame(kind,6,payload,n,2));assert(d.actions[1].frame->payload[4]==fleet::EXPIRED&&calls==1);
  // STOP does not need an observation/lease, even after expiry.
  r.motion.opcode=MotionOpcode::stop;r.motion.left=0;r.motion.lease_ms=0;assert(feature_wire::encodeRequest(r,kind,payload,sizeof(payload),n));
  d=policy.received(ctx,frame(kind,7,payload,n,2));assert(calls==2);
  // Fixed cache eviction and acquisition replay do not manufacture freshness.
  active();stamp={10,ctx.now_us,revision()};
  for(uint64_t id=10;id<=18;++id){stamp.acquisition_id=id;assert(policy.encode_measurement(2,{stateBytes,20},stamp,sample).ok());}
  assert(policy.encode_measurement(2,{stateBytes,20},stamp,sample).code==Code::stale);
  r.motion.opcode=MotionOpcode::drive;r.motion.left=5;r.motion.lease_ms=300;
  FeatureReplyBuffer replies;assert(policy.dispatch(r,replies).code==Code::stale);
  r.motion.observed_state_id=18;assert(policy.dispatch(r,replies).ok());
  // One deadline remains active through the final ACK drain barrier.
  setup();d=offer();execute(d);fleet_contract::Offer o;o.min_version=o.max_version=2;o.supported=15;fleet_contract::encodeOffer(o,payload,20);
  d=policy.received(ctx,frame(8,3,payload,20,2));assert(d.mode==Mode::negotiating);ctx.now_us=5001000;assert(policy.tick(ctx).mode==Mode::closed);
  setup();d=offer(uint64_t(1)<<63,uint64_t(1)<<63);assert(policy.version()==1&&d.actions[1].frame->payload[4]==fleet::INVALID);
  setup();ctx.stopped=false;d=offer();assert(policy.version()==1&&d.actions[1].frame->payload[4]==fleet::INVALID);
  // Reconnect clears acquisition and negotiation identity state.
  active();ctx.identity.connected.boot_id=100;assert(policy.tick(ctx).mode==Mode::closed);
  printf("negotiated-state=%zu policy=%zu\n",sizeof(storage),sizeof(policy));
}
