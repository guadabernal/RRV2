#include "navigation/service.h"
#include "navigation/owner.h"
#include "protocol/feature_wire.h"
#include "control/service.h"
#include "estimation/service.h"
#include "network/diagnostics.h"
#include "fleet_network.h"
#include <Arduino.h>
#include <esp_timer.h>
#include <mbedtls/sha256.h>

namespace navigation {
namespace {
struct State {
  Owner owner;
  Policy policy;
  wire::Event event{};
  Observation observation;
  estimation::NavigationState captured;
  uint8_t digest_bytes[wire::maxRequest];
  bool started=false,engaged=false;
} state;
static_assert(sizeof(State)+sizeof(protocol::feature_wire::Scratch)<=8192,"navigation adapter and parse storage budget");
bool observation(){
  auto &o=state.observation;o={};
  const int64_t at=esp_timer_get_time();if(at<=0)return false;o.now_us=uint64_t(at);
  o.transport_present=fleetCurrentSession(o.identity,o.link);
  if(!o.transport_present){
    const auto identity=diagnostics::snapshot().identity;
    if(identity.kind==protocol::IdentityKind::boot)o.identity={identity.boot.robot_id,identity.boot.boot_id,0};
    else if(identity.kind==protocol::IdentityKind::connected)o.identity={identity.connected.robot_id,identity.connected.boot_id,0};
    else return false;
  }
  if(!estimation::navigationState(state.captured))return false;
  const auto &c=state.captured;o.revision=c.sample.stamp.revision;o.reset=c.sample.stamp.native_epoch;o.odom=c.odom;o.sensor=c.sensor;
  o.state_id=c.sample.stamp.acquisition_id;o.acquired_us=c.sample.stamp.acquired_us;o.pose=c.pose;
  return control::readNavigationControl(o).ok();
}
void stop(const Decision &d,bool release=true){
  if(d.action==Action::stop)control::stopNavigation(d.key,release);
  if(release)state.engaged=false;
}
void fence(wire::Reason reason){stop(state.owner.fence(reason));}
bool policy(){state.policy={};return control::readNavigationPolicy(state.policy).ok();}
bool digest(const wire::Request &r,protocol::Hash &out){
  size_t n=0;
  return protocol::navigation_wire::digestBody(r,state.digest_bytes,sizeof(state.digest_bytes),n)&&
    mbedtls_sha256_ret(state.digest_bytes,n,out.bytes,0)==0;
}
protocol::Code status(const wire::Request &r,wire::Status &out){
  const auto &key=r.kind==17?r.grant_key.key:r.kind==16&&r.subtype==0?r.local.key:
    r.kind==15&&r.subtype==2?wire::key(r.segment.scope):r.key;
  auto header=r.header;
  if(protocol::equal(header.id,key.operation))header.id.bytes[0]^=1;
  if(protocol::zero(header.id))header.id.bytes[1]=1;
  return state.owner.status(header,key,out);
}
protocol::Code dispatch(const wire::Request &r,wire::Event &event){
  if(r.kind==15&&r.subtype==5){
    protocol::Identity identity;uint64_t link=0;
    if(!fleetCurrentSession(identity,link)||!wire::same(identity,r.header.identity))return protocol::Code::stale;
    event.header.link=link;event.subtype=134;event.controller=state.owner.generation();return protocol::Code::ok;
  }
  if((r.kind==15&&r.subtype==3)||(r.kind==16&&r.subtype==1)||(r.kind==17&&r.subtype==1)){
    auto result=status(r,event.status);
    if(result==protocol::Code::ok&&r.kind==17){
      const auto *grant=state.owner.grant();const auto *source=state.owner.source();const int64_t at=esp_timer_get_time();
      if(!grant||!source||at<=0||uint64_t(at)>=grant->expires||!wire::same(wire::key(grant->scope),r.grant_key.key)||
         source->identity.robot_id!=r.header.identity.robot_id||source->identity.boot_id!=r.header.identity.boot_id||
         source->link!=r.header.link||!protocol::equal(source->runtime,r.header.runtime)||!protocol::equal(grant->id,r.grant_key.grant))return protocol::Code::stale;
      event.status.grant=grant->id;event.status.deadline=grant->expires;
    }
    return result;
  }
  if((r.kind==15&&r.subtype==4)||(r.kind==16&&r.subtype==2)||(r.kind==17&&r.subtype==2)){
    Decision d;const auto code=r.kind==17?state.owner.releaseGrant(r.header,r.grant_key,d):state.owner.cancel(r.header,r.key,wire::Reason::cancelled,d);
    if(code!=protocol::Code::ok)return code;stop(d);return status(r,event.status);
  }
  if(!observation()||!policy())return protocol::Code::not_ready;
  auto &o=state.observation;
  if(!o.transport_present||!wire::same(o.identity,r.header.identity)||o.link!=r.header.link)return protocol::Code::stale;
  if(r.kind==15&&r.subtype==0){
    auto code=state.owner.admitBinding(r,o,state.policy);if(code!=protocol::Code::ok)return code;
    const auto *bound=state.owner.binding();const auto *source=state.owner.source();
    if(bound&&source&&wire::sameSource(*source,r.header)&&protocol::equal(bound->key.operation,r.bind.operation)){
      event.bound=*bound;return state.owner.recordBinding(r,event.bound,o,state.policy);
    }
    if(bound&&state.engaged){const auto stopped=control::stopNavigation(bound->key,true);if(!stopped.ok())return stopped.code;state.engaged=false;}
    const auto result=control::bindNavigation(r.bind,state.owner.generation()+1,o,event.bound);
    if(!result.ok())return result.code;
    code=state.owner.recordBinding(r,event.bound,o,state.policy);
    if(code!=protocol::Code::ok){control::stopNavigation(event.bound.key,true);return code;}
    state.engaged=true;return code;
  }
  if(r.kind==15&&r.subtype==1){
    if(const auto *cached=state.owner.cachedAnchor(r.header)){
      event.anchor=*cached;return state.owner.recordAnchor(r,event.anchor,o);
    }
    const auto *bound=state.owner.binding();
    if(!bound||!wire::same(bound->key,r.anchor.key)||!o.stopped)return protocol::Code::not_ready;
    const auto captured=estimation::captureNavigationAnchor(state.captured);if(!captured.ok())return captured.code;
    const auto &c=state.captured;o.revision=c.sample.stamp.revision;o.reset=c.sample.stamp.native_epoch;o.odom=c.odom;o.sensor=c.sensor;
    o.state_id=c.sample.stamp.acquisition_id;o.acquired_us=c.sample.stamp.acquired_us;o.pose=c.pose;
    const int64_t at=esp_timer_get_time();if(at<=0)return protocol::Code::not_ready;o.now_us=uint64_t(at);
    if(!control::readNavigationControl(o).ok()||!o.stopped)return protocol::Code::not_ready;
    auto &a=event.anchor;a.key=bound->key;a.id=r.header.id;a.revision=o.revision;a.reset=o.reset;a.odom=o.odom;a.sensor=o.sensor;
    a.host_origin=r.anchor.host_origin;a.host_odom=r.anchor.host_odom;a.state_id=o.state_id;a.acquired_us=o.acquired_us;
    a.serialized_ms=millis();memcpy(a.state,c.sample.body,20);a.pose=o.pose;
    return state.owner.recordAnchor(r,a,o);
  }
  protocol::Code code=protocol::Code::invalid;
  if(r.kind==17&&r.subtype==0)code=state.owner.install(r,o);
  else {protocol::Hash hash;if(!digest(r,hash))return protocol::Code::invalid;
    if(r.kind==15&&r.subtype==2)code=state.owner.segment(r,hash,o,state.policy);
    else if(r.kind==16&&r.subtype==0)code=state.owner.local(r,hash,o,state.policy);
  }
  if(code!=protocol::Code::ok)return code;
  if(r.kind==17){auto header=r.header;const auto key=wire::key(r.grant.scope);
    if(protocol::equal(header.id,key.operation))header.id.bytes[0]^=1;
    if(protocol::zero(header.id))header.id.bytes[1]=1;
    const auto result=state.owner.status(header,key,event.status);
    if(result==protocol::Code::ok){event.status.grant=r.grant.id;event.status.deadline=r.grant.expires;}
    return result;
  }
  return status(r,event.status);
}
}
void bindFeatureEmitter(protocol::Submit (*)(const protocol::FeatureEvent &)) {}
protocol::Result dispatchFeature(const protocol::WireReservation &, protocol::FeatureReplyBuffer &) { return {protocol::Code::unsupported}; }
uint64_t implementedFeatures(){return fleet_contract::NAVIGATION_FEATURES;}
void begin() {state.started=true;}
protocol::Result dispatchNavigation(const wire::Request &r,protocol::FeatureReplyBuffer &out){
  if(!state.started||!wire::valid(r))return {protocol::Code::invalid};
  service();
  auto &event=state.event;event={};event.kind=r.kind;event.subtype=uint8_t(r.subtype+128);event.header=r.header;
  event.code=dispatch(r,event);
  if(event.code==protocol::Code::ok&&!(r.kind==15&&(r.subtype==0||r.subtype==1||r.subtype==5)))event.reason=event.status.reason;
  else if(event.code==protocol::Code::not_ready)event.reason=wire::Reason::missing_policy;
  if(!event.header.link){protocol::Identity identity;fleetCurrentSession(identity,event.header.link);}
  protocol::FeatureEvent wrapped{};wrapped.kind=protocol::FeatureKind::path;wrapped.path=&event;
  if(out.publish(&wrapped,1))return {protocol::Code::ok};
  if(state.engaged)fence(wire::Reason::output_full);
  return {protocol::Code::full};
}
void service() {
  if(!state.started||!state.engaged)return;
  if(!observation()){fence(wire::Reason::stale_scope);return;}
  const auto *bound=state.owner.binding();const auto &o=state.observation;
  if(!bound||o.controller!=bound->key.controller||o.token!=bound->key.token||o.authority!=bound->authority){fence(wire::Reason::takeover);return;}
  policy();const auto decision=state.owner.advance(o,state.policy);
  if(decision.action==Action::none)return;
  if(decision.action==Action::stop){
    const bool release=decision.reason!=wire::Reason::stopped;
    const auto result=control::stopNavigation(decision.key,release);
    if(release){state.engaged=false;return;}
    if(!observation()){fence(wire::Reason::stale_scope);return;}
    state.owner.committed(decision,result.code,state.observation);
    if(!result.ok())fence(wire::Reason::local_blocked);
    return;
  }
  const auto result=decision.action==Action::local_start?control::startNavigationLocal(decision.key,decision.deadline):control::commitNavigation(decision,o);
  if(!observation()){fence(wire::Reason::stale_scope);return;}
  state.owner.committed(decision,result.code,state.observation);
  if(!result.ok())fence(wire::Reason::local_blocked);
}
protocol::Result transportRetired(){
  const auto *source=state.owner.source();
  if(source&&state.engaged){policy();const auto decision=state.owner.transportRetired(*source,state.policy);if(decision.action==Action::stop)stop(decision);}
  return control::transportRetired();
}
}  // namespace navigation
