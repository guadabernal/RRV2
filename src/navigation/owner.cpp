#include "navigation/owner.h"
#include <algorithm>
#include <cmath>

namespace navigation {
using protocol::Code;
using wire::Phase;
using wire::Reason;
namespace {
constexpr double pi=3.14159265358979323846;
bool nonnegative(double v){return std::isfinite(v)&&v>=0;}
bool positive(double v){return std::isfinite(v)&&v>0;}
double distance(protocol::Pose2 a,protocol::Pose2 b){return std::hypot(a.x_m-b.x_m,a.y_m-b.y_m);}
double angle(double value){return std::remainder(value,2*pi);}
double rounding(double value){
  return std::max(std::nextafter(value,INFINITY)-value,value-std::nextafter(value,-INFINITY))*.5;
}
double rounding(float value){
  return std::max(double(std::nextafter(value,float(INFINITY)))-value,
    double(value)-std::nextafter(value,-float(INFINITY)))*.5;
}
bool sameBinding(const wire::Bind &a,const wire::Bind &b){
  return protocol::equal(a.operation,b.operation)&&wire::same(a.revision,b.revision)&&a.reset==b.reset&&
    a.host_origin==b.host_origin&&a.host_odom==b.host_odom&&a.expected_controller==b.expected_controller&&
    a.owner==b.owner&&protocol::equal(a.policy,b.policy)&&protocol::equal(a.coordinator,b.coordinator)&&
    a.coordinator_epoch==b.coordinator_epoch&&a.mode==b.mode;
}
bool sensorObserved(const Observation &v){
  return v.identity.robot_id&&v.identity.boot_id&&wire::configured(v.revision)&&v.reset&&v.odom&&v.sensor&&
    v.state_id&&v.acquired_us&&v.now_us>=v.acquired_us&&protocol::valid(v.pose);
}
bool observed(const Observation &v){return sensorObserved(v)&&v.transport_present&&protocol::valid(v.identity)&&v.link;}
bool sameNative(const wire::Header &h,const Observation &v){return wire::same(h.identity,v.identity)&&h.link==v.link;}
bool sameHistory(const wire::Header &a,const wire::Header &b){
  return a.identity.robot_id==b.identity.robot_id&&a.identity.boot_id==b.identity.boot_id&&
    protocol::equal(a.runtime,b.runtime)&&a.link==b.link;
}
bool sameDecision(const Decision &a,const Decision &b){
  return a.generation&&a.generation==b.generation&&a.action==b.action&&wire::same(a.key,b.key)&&
    a.index==b.index&&protocol::equal(a.digest,b.digest)&&a.deadline==b.deadline&&a.reason==b.reason&&
    a.velocity.v_mps==b.velocity.v_mps&&a.velocity.w_radps==b.velocity.w_radps&&
    a.position_error_m==b.position_error_m&&a.yaw_error_rad==b.yaw_error_rad&&a.stopping_m==b.stopping_m;
}
}

bool validPathPolicy(const Policy &p){
  return wire::configured(p.revision)&&!protocol::zero(p.digest)&&
    nonnegative(p.position_error_m)&&nonnegative(p.position_error_mps)&&nonnegative(p.position_error_per_m)&&
    nonnegative(p.yaw_error_rad)&&nonnegative(p.yaw_error_radps)&&nonnegative(p.yaw_error_per_m)&&
    positive(p.encoder_quantization_m)&&positive(p.wire_position_m)&&positive(p.wire_yaw_rad)&&
    positive(p.max_deviation_m)&&positive(p.endpoint_yaw_rad)&&p.endpoint_yaw_rad<pi&&positive(p.max_travel_m)&&
    positive(p.max_speed_mps)&&positive(p.max_yaw_radps)&&positive(p.acceleration_mps2)&&positive(p.braking_mps2)&&
    positive(p.track_m)&&p.max_anchor_us&&p.max_anchor_us<=wire::maxSegmentUs&&p.response_us&&p.response_us<wire::maxSegmentUs;
}

bool Owner::current(const Observation &o,bool retired)const{
  if(retired_&&!retired)return false;
  const bool source=retired&&retired_&&state_==State::local?
    sensorObserved(o)&&o.identity.robot_id==header_.identity.robot_id&&o.identity.boot_id==header_.identity.boot_id&&
      !o.transport_present&&!o.identity.session_id&&!o.link:observed(o)&&sameNative(header_,o);
  return source&&wire::same(bind_.revision,o.revision)&&bind_.reset==o.reset&&
    bound_.odom==o.odom&&bound_.sensor==o.sensor&&bound_.key.controller==o.controller&&
    bound_.key.token==o.token&&bound_.authority==o.authority;
}
bool Owner::scoped(const wire::Header &h,const wire::Key &k)const{
  return state_!=State::empty&&wire::sameSource(header_,h)&&wire::same(bound_.key,k);
}
bool Owner::scoped(const wire::Header &h,const wire::Scope &s)const{
  return scoped(h,wire::key(s))&&wire::same(s.revision,bind_.revision)&&s.reset==bound_.reset&&s.odom==bound_.odom&&
    s.sensor==bound_.sensor&&s.host_origin==bind_.host_origin&&s.host_odom==bind_.host_odom&&s.owner==bind_.owner&&
    s.authority==bound_.authority&&protocol::equal(s.policy,bind_.policy)&&anchored_&&protocol::equal(s.anchor,anchor_.id)&&
    protocol::equal(s.coordinator,bind_.coordinator)&&s.coordinator_epoch==bind_.coordinator_epoch;
}

Reason Owner::observationFailure(const Observation &o)const{
  if(o.now_us<observed_.now_us)return Reason::clock;
  if(observed_.boot.robot_id&&(o.identity.robot_id!=observed_.boot.robot_id||o.identity.boot_id!=observed_.boot.boot_id))return Reason::stale_scope;
  if(o.state_id<observed_.state_id||o.acquired_us<observed_.acquired_us||
    (o.state_id==observed_.state_id&&o.acquired_us!=observed_.acquired_us))return Reason::stale_scope;
  return Reason::none;
}
Reason Owner::observe(const Observation &o){
  const bool trusted=sensorObserved(o)&&(!observed_.boot.robot_id||
    (o.identity.robot_id==observed_.boot.robot_id&&o.identity.boot_id==observed_.boot.boot_id));
  const auto reason=trusted?observationFailure(o):Reason::stale_scope;
  if(trusted)observed_.now_us=std::max(observed_.now_us,o.now_us);
  if(reason==Reason::none){
    observed_.boot={o.identity.robot_id,o.identity.boot_id};observed_.state_id=o.state_id;observed_.acquired_us=o.acquired_us;
  }else if(state_!=State::empty&&state_!=State::held&&state_!=State::cancelled&&state_!=State::complete)hold(reason);
  return reason;
}

Code Owner::admitBinding(const wire::Request &r,const Observation &o,const Policy &p)const{
  if(r.kind!=15||r.subtype!=0||!wire::valid(r))return Code::invalid;
  if(observationFailure(o)!=Reason::none)return Code::stale;
  if(state_!=State::empty&&wire::sameSource(header_,r.header)&&protocol::equal(bind_.operation,r.bind.operation)){
    if(state_==State::held||state_==State::cancelled||!current(o))return Code::stale;
    return sameBinding(bind_,r.bind)?Code::ok:Code::conflict;
  }
  if(!sameNative(r.header,o)||r.bind.expected_controller!=controller_)return Code::stale;
  if(controller_==UINT64_MAX)return Code::full;
  for(unsigned i=0;i<terminal_count_;++i)if(wire::sameSource(terminal_[i].source,r.header)&&
    protocol::equal(terminal_[i].result.key.operation,r.bind.operation))return Code::stale;
  if(!observed(o)||!o.stopped||!wire::same(r.bind.revision,o.revision)||r.bind.reset!=o.reset)return Code::not_ready;
  if(state_==State::tracking||state_==State::segment_ready||state_==State::stop_pending||state_==State::stopping||state_==State::local_ready||state_==State::local)return Code::busy;
  if(!wire::same(p.revision,o.revision))return Code::not_ready;
  if(r.bind.mode==wire::Mode::isolated_local)return p.isolated_local&&p.max_local_us&&p.max_local_us<=wire::maxLocalUs?Code::ok:Code::not_ready;
  return validPathPolicy(p)&&protocol::equal(p.digest,r.bind.policy)?Code::ok:Code::not_ready;
}

Code Owner::recordBinding(const wire::Request &r,const wire::Bound &proof,const Observation &o,const Policy &p){
  auto code=admitBinding(r,o,p);if(code!=Code::ok)return code;
  if(state_!=State::empty&&wire::sameSource(header_,r.header)&&protocol::equal(bind_.operation,r.bind.operation)){
    observe(o);return Code::ok;
  }
  if(!wire::valid(proof)||proof.key.controller!=controller_+1||!protocol::equal(proof.key.operation,r.bind.operation)||
    proof.reset!=o.reset||proof.odom!=o.odom||proof.sensor!=o.sensor||proof.key.controller!=o.controller||
    proof.key.token!=o.token||proof.authority!=o.authority)return Code::invalid;
  observe(o);
  if(state_!=State::empty){result_.phase=Phase::held;result_.reason=Reason::replaced;retain();}
  header_=r.header;bind_=r.bind;bound_=proof;controller_=proof.key.controller;
  state_=State::bound;anchored_=granted_=index_exhausted_=retired_=false;
  anchor_={};segment_={};grant_={};local_={};digest_={};request_={};anchor_request_={};result_={};
  pending_={};last_state_id_=last_acquired_=0;
  result_.key=bound_.key;result_.original_session=header_.identity.session_id;result_.phase=Phase::bound;last_clock_=o.now_us;last_commit_=0;
  next_index_=vertex_=0;travelled_=0;previous_pose_=o.pose;previous_velocity_={};
  return Code::ok;
}

Code Owner::recordAnchor(const wire::Request &r,const wire::Anchored &a,const Observation &o){
  if(r.kind!=15||r.subtype!=1||!wire::valid(r)||!wire::valid(a))return Code::invalid;
  if(!scoped(r.header,r.anchor.key)||!current(o)||!wire::same(r.anchor.revision,bind_.revision)||
    r.anchor.reset!=bound_.reset||r.anchor.host_origin!=bind_.host_origin||r.anchor.host_odom!=bind_.host_odom)return Code::stale;
  if(cachedAnchor(r.header)){
    if(!(wire::same(a.key,anchor_.key)&&protocol::equal(a.id,anchor_.id)&&wire::same(a.revision,anchor_.revision)&&
    a.reset==anchor_.reset&&a.odom==anchor_.odom&&a.sensor==anchor_.sensor&&a.host_origin==anchor_.host_origin&&a.host_odom==anchor_.host_odom&&
    a.state_id==anchor_.state_id&&a.acquired_us==anchor_.acquired_us&&a.serialized_ms==anchor_.serialized_ms&&
    a.pose.x_m==anchor_.pose.x_m&&a.pose.y_m==anchor_.pose.y_m&&a.pose.yaw_rad==anchor_.pose.yaw_rad&&
      memcmp(a.state,anchor_.state,20)==0))return Code::conflict;
    return observe(o)==Reason::none?Code::ok:Code::stale;
  }
  if((state_!=State::bound&&state_!=State::complete)||!o.stopped)return Code::busy;
  if(!wire::same(a.key,bound_.key)||!wire::same(a.revision,bind_.revision)||a.reset!=o.reset||a.odom!=o.odom||a.sensor!=o.sensor||
    a.host_origin!=bind_.host_origin||a.host_odom!=bind_.host_odom||a.state_id!=o.state_id||a.acquired_us!=o.acquired_us||
    a.pose.x_m!=o.pose.x_m||a.pose.y_m!=o.pose.y_m||a.pose.yaw_rad!=o.pose.yaw_rad||a.state[8]||a.state[9])return Code::stale;
  if(observe(o)!=Reason::none)return Code::stale;
  anchor_=a;anchor_request_=r.header.id;anchored_=true;granted_=false;travelled_=0;previous_pose_=o.pose;
  return Code::ok;
}
const wire::Anchored *Owner::cachedAnchor(const wire::Header &h)const{
  return anchored_&&wire::sameSource(header_,h)&&protocol::equal(anchor_request_,h.id)?&anchor_:nullptr;
}

Code Owner::install(const wire::Request &r,const Observation &o){
  if(r.kind!=17||r.subtype!=0||!wire::valid(r))return Code::invalid;
  if(!current(o)||!scoped(r.header,r.grant.scope))return Code::stale;
  if(bind_.mode==wire::Mode::isolated_local)return Code::unsupported;
  if(r.grant.expires<=o.now_us)return Code::stale;
  if(granted_&&protocol::equal(grant_.id,r.grant.id)){
    if(!wire::same(grant_.scope,r.grant.scope)||grant_.index!=r.grant.index||grant_.expires!=r.grant.expires||
      !protocol::equal(grant_.digest,r.grant.digest)||grant_.count!=r.grant.count)return Code::conflict;
    for(unsigned i=0;i<grant_.count;++i)if(!protocol::equal(grant_.zones[i],r.grant.zones[i]))return Code::conflict;
    return observe(o)==Reason::none?Code::ok:Code::stale;
  }
  if((state_!=State::bound&&state_!=State::complete)||!o.stopped)return Code::busy;
  if(observe(o)!=Reason::none)return Code::stale;
  grant_=r.grant;granted_=true;return Code::ok;
}

Code Owner::segment(const wire::Request &r,const protocol::Hash &digest,const Observation &o,const Policy &p){
  if(r.kind!=15||r.subtype!=2||!wire::valid(r)||protocol::zero(digest))return Code::invalid;
  const auto &s=r.segment;
  if(!current(o)||!scoped(r.header,s.scope)||bind_.mode!=wire::Mode::path)return Code::stale;
  if(protocol::equal(request_,r.header.id)||(segment_.count&&s.index==segment_.index)){
    if(!protocol::equal(digest_,digest))return Code::conflict;
    return observe(o)==Reason::none?Code::ok:Code::stale;
  }
  if((state_!=State::bound&&state_!=State::complete)||!o.stopped)return Code::busy;
  if(decision_generation_==UINT64_MAX)return Code::full;
  if(!validPathPolicy(p)||!wire::same(p.revision,o.revision)||!protocol::equal(p.digest,bind_.policy))return Code::not_ready;
  if(index_exhausted_||s.index!=next_index_)return Code::stale;
  if(s.deadline<=o.now_us||s.deadline-o.now_us>wire::maxSegmentUs||s.deadline<anchor_.acquired_us||
    s.deadline-anchor_.acquired_us>p.max_anchor_us)return Code::stale;
  if(!granted_||!wire::same(grant_.scope,s.scope)||!protocol::equal(grant_.id,s.grant)||
    grant_.index!=s.index||!protocol::equal(grant_.digest,digest)||grant_.expires<s.deadline)return Code::not_ready;
  double length=distance(o.pose,s.vertices[0].pose);
  for(unsigned i=0;i<s.count;++i){
    const auto &point=s.vertices[i];
    if(double(point.speed)+rounding(point.speed)>p.max_speed_mps||
      std::hypot(rounding(point.pose.x_m),rounding(point.pose.y_m))+rounding(point.tolerance)>p.wire_position_m||
      rounding(point.pose.yaw_rad)>p.wire_yaw_rad)return Code::invalid;
    if(i)length+=distance(s.vertices[i-1].pose,s.vertices[i].pose);
  }
  if(!std::isfinite(length)||length>p.max_travel_m)return Code::not_ready;
  if(observe(o)!=Reason::none)return Code::stale;
  segment_=s;digest_=digest;request_=r.header.id;state_=State::segment_ready;vertex_=0;
  result_={};result_.key=bound_.key;result_.original_session=header_.identity.session_id;result_.phase=Phase::bound;
  result_.index=s.index;result_.grant=s.grant;result_.deadline=s.deadline;
  pending_={};last_commit_=last_state_id_=last_acquired_=0;
  last_clock_=o.now_us;previous_pose_=o.pose;previous_velocity_={};
  return Code::ok;
}

Code Owner::local(const wire::Request &r,const protocol::Hash &digest,const Observation &o,const Policy &p){
  if(r.kind!=16||r.subtype!=0||!wire::valid(r)||protocol::zero(digest))return Code::invalid;
  const auto &s=r.local;
  if(!current(o)||!scoped(r.header,s.key)||bind_.mode==wire::Mode::path)return Code::stale;
  if(protocol::equal(request_,r.header.id)||local_.deadline){
    if(!protocol::equal(digest_,digest))return Code::conflict;
    return observe(o)==Reason::none?Code::ok:Code::stale;
  }
  if(state_!=State::bound||!o.stopped)return Code::busy;
  if(decision_generation_==UINT64_MAX)return Code::full;
  if(!wire::same(s.revision,bind_.revision)||s.reset!=bound_.reset||s.sensor!=bound_.sensor||
    s.host_origin!=bind_.host_origin||s.host_odom!=bind_.host_odom||s.owner!=bind_.owner||s.authority!=bound_.authority)return Code::stale;
  if(!wire::same(p.revision,o.revision)||!p.max_local_us||p.max_local_us>wire::maxLocalUs)return Code::not_ready;
  if(s.deadline<=o.now_us||s.deadline-o.now_us>p.max_local_us)return Code::stale;
  if(bind_.mode==wire::Mode::isolated_local){
    if(!p.isolated_local||!protocol::zero(s.exclusion))return Code::not_ready;
  }else if(!granted_||!protocol::equal(grant_.id,s.exclusion)||!protocol::equal(grant_.digest,digest)||
    grant_.index||grant_.expires<s.deadline)return Code::not_ready;
  if(observe(o)!=Reason::none)return Code::stale;
  local_=s;digest_=digest;request_=r.header.id;state_=State::local_ready;
  pending_={};
  result_={};result_.key=s.key;result_.original_session=header_.identity.session_id;result_.phase=Phase::bound;result_.deadline=s.deadline;result_.grant=s.exclusion;
  last_clock_=o.now_us;return Code::ok;
}

Code Owner::status(const wire::Header &h,const wire::Key &k,wire::Status &out)const{
  if(!wire::valid(h)||!wire::valid(k)||protocol::equal(h.id,k.operation))return Code::invalid;
  if(state_!=State::empty&&sameHistory(header_,h)&&wire::same(bound_.key,k)){out=result_;return Code::ok;}
  for(unsigned i=0;i<terminal_count_;++i)if(sameHistory(terminal_[i].source,h)&&wire::same(terminal_[i].result.key,k)){
    out=terminal_[i].result;return Code::ok;
  }
  return Code::stale;
}

void Owner::retain(){
  if(state_==State::empty)return;
  for(unsigned i=0;i<terminal_count_;++i)if(wire::sameSource(terminal_[i].source,header_)&&wire::same(terminal_[i].result.key,result_.key)){
    terminal_[i].result=result_;return;
  }
  auto &entry=terminal_[terminal_at_];entry.source=header_;entry.result=result_;
  terminal_at_=(terminal_at_+1)%wire::recentResults;
  terminal_count_=std::min<unsigned>(wire::recentResults,terminal_count_+1);
}
void Owner::hold(Reason reason){
  if(state_==State::empty)return;
  state_=reason==Reason::cancelled?State::cancelled:State::held;
  result_.phase=reason==Reason::cancelled?Phase::cancelled:Phase::held;result_.reason=reason;
  anchored_=granted_=retired_=false;pending_={};previous_velocity_={};retain();
}
Decision Owner::stop(Reason reason){
  Decision d;d.action=Action::stop;d.key=bound_.key;d.index=result_.index;d.digest=digest_;
  d.deadline=result_.deadline;d.reason=reason;return d;
}
Decision Owner::issue(Decision d,const Observation &o){
  if(decision_generation_==UINT64_MAX){hold(Reason::output_full);return stop(Reason::output_full);}
  d.generation=++decision_generation_;d.index=result_.index;d.digest=digest_;
  pending_=d;pending_at_=o.now_us;pending_state_id_=o.state_id;pending_acquired_=o.acquired_us;
  return d;
}
Decision Owner::fence(Reason reason){
  if(controller_!=UINT64_MAX)++controller_;
  if(state_==State::empty)return {};
  hold(reason);return stop(reason);
}
Decision Owner::transportRetired(const wire::Header &source,const Policy &policy){
  if(state_==State::empty||!wire::sameSource(header_,source))return {};
  if(state_==State::local&&policy.disconnected_local&&wire::same(policy.revision,bind_.revision)){
    retired_=true;return {};
  }
  return fence(Reason::stale_scope);
}
Code Owner::cancel(const wire::Header &h,const wire::Key &k,Reason reason,Decision &out){
  if(!scoped(h,k))return Code::stale;
  if(state_==State::held||state_==State::cancelled){out={};return Code::ok;}
  out=fence(reason);return Code::ok;
}
Code Owner::releaseGrant(const wire::Header &h,const wire::GrantKey &k,Decision &out){
  if(!scoped(h,k.key)||!granted_||!protocol::equal(grant_.id,k.grant))return Code::stale;
  out=fence(Reason::cancelled);return Code::ok;
}

bool Owner::errors(const Observation &o,const Policy &p,double &position,double &yaw)const{
  if(!anchored_||!validPathPolicy(p)||!protocol::equal(p.digest,bind_.policy)||o.now_us<anchor_.acquired_us||
    o.now_us-anchor_.acquired_us>p.max_anchor_us||travelled_>p.max_travel_m)return false;
  const double seconds=double(o.now_us-anchor_.acquired_us)/1000000.;
  position=p.position_error_m+p.position_error_mps*seconds+p.position_error_per_m*travelled_+p.encoder_quantization_m+p.wire_position_m;
  yaw=p.yaw_error_rad+p.yaw_error_radps*seconds+p.yaw_error_per_m*travelled_+p.wire_yaw_rad;
  return nonnegative(position)&&nonnegative(yaw)&&position<p.max_deviation_m&&yaw<p.endpoint_yaw_rad;
}

Decision Owner::advance(const Observation &o,const Policy &p){
  if(state_==State::empty)return {};
  const bool terminal=state_==State::held||state_==State::cancelled||state_==State::complete;
  const bool fresh=o.state_id>observed_.state_id&&o.acquired_us>observed_.acquired_us;
  const auto reason=observe(o);if(terminal)return {};
  if(reason!=Reason::none)return stop(reason);
  if(!current(o,true)){hold(Reason::stale_scope);return stop(Reason::stale_scope);}
  if(state_==State::bound)return {};
  if(o.now_us>=result_.deadline){hold(Reason::expired);return stop(Reason::expired);}
  if(!wire::same(p.revision,o.revision)){hold(Reason::missing_policy);return stop(Reason::missing_policy);}
  if(retired_&&!p.disconnected_local){hold(Reason::missing_policy);return stop(Reason::missing_policy);}
  if(state_==State::local_ready){Decision d;d.action=Action::local_start;d.key=bound_.key;d.deadline=local_.deadline;return issue(d,o);}
  if(state_==State::local){last_clock_=o.now_us;return {};}
  const double step=distance(o.pose,previous_pose_);travelled_+=step;previous_pose_=o.pose;
  double position=0,yaw=0;
  if(!errors(o,p,position,yaw)){hold(Reason::missing_policy);return stop(Reason::missing_policy);}
  if(!granted_||o.now_us>=grant_.expires){hold(Reason::expired);return stop(Reason::expired);}
  const auto &end=segment_.vertices[segment_.count-1];
  if(state_==State::stopping){
    if(fresh&&o.stopped&&o.state_id>last_state_id_&&o.acquired_us>last_acquired_&&o.acquired_us>last_commit_&&
      distance(o.pose,end.pose)+position<=end.tolerance&&
      std::abs(angle(o.pose.yaw_rad-end.pose.yaw_rad))+yaw<=p.endpoint_yaw_rad){
      result_.phase=Phase::complete;result_.reason=Reason::none;result_.state_id=o.state_id;result_.acquired_us=o.acquired_us;result_.pose=o.pose;
      state_=State::complete;granted_=false;pending_={};index_exhausted_=segment_.index==UINT32_MAX;
      if(!index_exhausted_)next_index_=segment_.index+1;
      retain();return {};
    }
    return stop(Reason::stopped);
  }
  if(state_==State::stop_pending)return issue(stop(Reason::stopped),o);
  while(vertex_+1<segment_.count&&distance(o.pose,segment_.vertices[vertex_].pose)+position<=segment_.vertices[vertex_].tolerance)++vertex_;
  const auto &target=segment_.vertices[vertex_];
  const double remaining=distance(o.pose,target.pose);
  const auto start=vertex_?segment_.vertices[vertex_-1].pose:anchor_.pose;
  const double dx=target.pose.x_m-start.x_m,dy=target.pose.y_m-start.y_m;
  const double length2=dx*dx+dy*dy;
  const double fraction=length2?std::max(0.,std::min(1.,((o.pose.x_m-start.x_m)*dx+(o.pose.y_m-start.y_m)*dy)/length2)):0;
  protocol::Pose2 closest{start.x_m+fraction*dx,start.y_m+fraction*dy,0};
  if(distance(o.pose,closest)+position>p.max_deviation_m){hold(Reason::deviation);return stop(Reason::deviation);}
  if(vertex_+1==segment_.count&&remaining+position<=target.tolerance){
    if(std::abs(angle(o.pose.yaw_rad-target.pose.yaw_rad))+yaw>p.endpoint_yaw_rad){hold(Reason::deviation);return stop(Reason::deviation);}
    state_=State::stop_pending;return issue(stop(Reason::stopped),o);
  }
  const double heading=angle(std::atan2(target.pose.y_m-o.pose.y_m,target.pose.x_m-o.pose.x_m)-o.pose.yaw_rad);
  if(std::abs(heading)+yaw>=pi*.5){hold(Reason::local_blocked);return stop(Reason::local_blocked);}
  const double horizon=double(result_.deadline-o.now_us)/1000000.;
  const double response=double(p.response_us)/1000000.;
  if(horizon<=response){hold(Reason::expired);return stop(Reason::expired);}
  const double available=std::max(0.,remaining-target.tolerance-position);
  const double braking=std::sqrt(std::pow(p.braking_mps2*response,2)+2*p.braking_mps2*available)-p.braking_mps2*response;
  double speed=std::min(double(target.speed),std::min(p.max_speed_mps,std::min(braking,p.braking_mps2*(horizon-response))));
  const double dt=double(o.now_us-last_clock_)/1000000.;
  speed=std::min(speed,previous_velocity_.v_mps+p.acceleration_mps2*dt);
  const double turn=std::min(p.max_yaw_radps,2*speed/p.track_m);
  const double yaw_speed=std::max(-turn,std::min(turn,2*speed*std::sin(heading)/std::max(remaining,position)));
  Decision d;d.action=Action::path_velocity;d.key=bound_.key;d.deadline=result_.deadline;d.velocity={speed,yaw_speed};
  d.position_error_m=position+p.position_error_mps*horizon+p.position_error_per_m*p.max_speed_mps*horizon;
  d.yaw_error_rad=yaw+p.yaw_error_radps*horizon+p.yaw_error_per_m*p.max_speed_mps*horizon;
  d.stopping_m=speed*response+speed*speed/(2*p.braking_mps2);
  if(!protocol::valid(d.velocity)||!nonnegative(d.position_error_m)||!nonnegative(d.yaw_error_rad)||!nonnegative(d.stopping_m)||
    d.position_error_m>=p.max_deviation_m||d.yaw_error_rad>=p.endpoint_yaw_rad){hold(Reason::missing_policy);return stop(Reason::missing_policy);}
  return issue(d,o);
}

void Owner::committed(const Decision &d,Code code,const Observation &o){
  if(!sameDecision(d,pending_))return;
  pending_={};
  if(!current(o)){hold(Reason::stale_scope);return;}
  if(observe(o)!=Reason::none)return;
  if(code!=Code::ok){hold(Reason::local_blocked);return;}
  if(o.now_us>=d.deadline||o.now_us<pending_at_||o.now_us<last_clock_||
    o.state_id<pending_state_id_||o.acquired_us<pending_acquired_||
    (o.state_id==pending_state_id_&&o.acquired_us!=pending_acquired_)){hold(Reason::stale_scope);return;}
  if(d.action==Action::local_start&&state_==State::local_ready){state_=State::local;result_.phase=Phase::local;}
  else if(d.action==Action::stop&&state_==State::stop_pending)state_=State::stopping;
  else if(d.action==Action::path_velocity&&(state_==State::segment_ready||state_==State::tracking)){
    state_=State::tracking;result_.phase=Phase::tracking;previous_velocity_=d.velocity;
  }else return;
  last_clock_=o.now_us;last_commit_=o.now_us;last_state_id_=o.state_id;last_acquired_=o.acquired_us;
}
}
