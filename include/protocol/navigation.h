#pragma once
#include "protocol/lifecycle.h"

namespace protocol { namespace navigation {
constexpr size_t requestPrefix=73, eventPrefix=43, scopeBytes=336, keyBytes=32;
constexpr size_t maxRequest=726, maxEvent=235, maxVertices=8, maxZones=16, recentResults=8;
constexpr uint64_t maxSegmentUs=350000, maxLocalUs=60000000;

enum class Mode:uint8_t { path, isolated_local, coordinated_local };
enum class Phase:uint8_t { idle, bound, tracking, held, complete, cancelled, local };
enum class Reason:uint8_t {
  none, missing_policy, stale_scope, expired, local_blocked, deviation, takeover,
  partition, replaced, cancelled, stopped, missing_anchor, grant_mismatch,
  output_full, clock, conflict
};
struct Header { Identity identity; RequestId id, runtime; uint64_t link; };
struct Key { RequestId operation; uint64_t controller, token; };
struct Scope {
  RequestId operation;
  Revision revision;
  uint64_t reset, odom, sensor, host_origin, host_odom, controller, token, owner, authority;
  Hash policy;
  RequestId anchor;
  Hash workspace;
  uint64_t map;
  Hash selection, manifest, transform;
  RequestId coordinator;
  uint64_t coordinator_epoch;
};
struct Vertex { Pose2 pose; float speed, tolerance; };
struct Bind {
  RequestId operation;
  Revision revision;
  uint64_t reset, host_origin, host_odom, expected_controller, owner;
  Hash policy;
  RequestId coordinator;
  uint64_t coordinator_epoch;
  Mode mode;
};
struct Anchor { Key key; Revision revision; uint64_t reset, host_origin, host_odom; };
struct Segment {
  Scope scope;
  RequestId grant;
  uint32_t index;
  uint64_t deadline;
  uint8_t count;
  Vertex vertices[maxVertices];
};
struct LocalStart {
  Key key;
  Revision revision;
  uint64_t reset, sensor, host_origin, host_odom, owner, authority, deadline;
  RequestId exclusion;
};
struct Grant {
  Scope scope;
  RequestId id;
  uint32_t index;
  Hash digest;
  uint64_t expires;
  uint8_t count;
  RequestId zones[maxZones];
};
struct GrantKey { Key key; RequestId grant; };
struct Request {
  uint8_t kind, subtype;
  Header header;
  union { Bind bind; Anchor anchor; Segment segment; LocalStart local; Grant grant; GrantKey grant_key; Key key; };
};
struct Bound { Key key; uint64_t authority, reset, odom, sensor; };
struct Anchored {
  Key key;
  RequestId id;
  Revision revision;
  uint64_t reset, odom, sensor, host_origin, host_odom, state_id, acquired_us;
  uint32_t serialized_ms;
  uint8_t state[20];
  Pose2 pose;
};
struct Status {
  Key key;
  uint32_t original_session;
  Phase phase;
  Reason reason;
  uint32_t index;
  RequestId grant;
  uint64_t deadline, state_id, acquired_us;
  Pose2 pose;
};
struct Event {
  uint8_t kind, subtype;
  Header header;
  Code code;
  Reason reason;
  union { Bound bound; Anchored anchor; Status status; uint64_t controller; };
};

inline bool same(const Revision &a,const Revision &b) {
  return a.config_epoch==b.config_epoch&&a.calibration_revision==b.calibration_revision&&equal(a.active_hash,b.active_hash);
}
inline bool same(const Identity &a,const Identity &b) {
  return a.robot_id==b.robot_id&&a.boot_id==b.boot_id&&a.session_id==b.session_id;
}
inline bool sameSource(const Header &a,const Header &b) {
  return same(a.identity,b.identity)&&equal(a.runtime,b.runtime)&&a.link==b.link;
}
inline Key key(const Scope &v) { return {v.operation,v.controller,v.token}; }
inline bool same(const Key &a,const Key &b) {
  return equal(a.operation,b.operation)&&a.controller==b.controller&&a.token==b.token;
}
inline bool configured(const Revision &v) { return v.config_epoch&&v.calibration_revision&&!zero(v.active_hash); }
inline bool valid(const Header &v) { return protocol::valid(v.identity)&&!zero(v.id)&&!zero(v.runtime); }
inline bool valid(const Key &v) { return !zero(v.operation)&&v.controller&&v.token; }
inline bool valid(const Scope &v) {
  return valid(key(v))&&configured(v.revision)&&v.reset&&v.odom&&v.sensor&&v.host_origin&&v.host_odom&&v.owner&&v.authority&&
    !zero(v.policy)&&!zero(v.anchor)&&!zero(v.workspace)&&v.map&&!zero(v.selection)&&!zero(v.manifest)&&!zero(v.transform)&&
    !zero(v.coordinator)&&v.coordinator_epoch;
}
inline bool same(const Scope &a,const Scope &b) {
  return same(key(a),key(b))&&same(a.revision,b.revision)&&a.reset==b.reset&&a.odom==b.odom&&a.sensor==b.sensor&&
    a.host_origin==b.host_origin&&a.host_odom==b.host_odom&&a.owner==b.owner&&a.authority==b.authority&&
    equal(a.policy,b.policy)&&equal(a.anchor,b.anchor)&&equal(a.workspace,b.workspace)&&a.map==b.map&&
    equal(a.selection,b.selection)&&equal(a.manifest,b.manifest)&&equal(a.transform,b.transform)&&
    equal(a.coordinator,b.coordinator)&&a.coordinator_epoch==b.coordinator_epoch;
}
inline bool valid(const Bind &v) {
  if(zero(v.operation)||!configured(v.revision)||!v.reset||!v.host_origin||!v.host_odom||!v.owner||v.mode>Mode::coordinated_local)return false;
  return v.mode==Mode::isolated_local ? zero(v.policy)&&zero(v.coordinator)&&!v.coordinator_epoch :
    !zero(v.policy)&&!zero(v.coordinator)&&v.coordinator_epoch;
}
inline bool valid(const Anchor &v) { return valid(v.key)&&configured(v.revision)&&v.reset&&v.host_origin&&v.host_odom; }
inline bool valid(const Segment &v) {
  if(!valid(v.scope)||zero(v.grant)||!v.deadline||!v.count||v.count>maxVertices)return false;
  for(unsigned i=0;i<v.count;++i)if(!protocol::valid(v.vertices[i].pose)||!isfinite(v.vertices[i].speed)||
    v.vertices[i].speed<=0||!isfinite(v.vertices[i].tolerance)||v.vertices[i].tolerance<=0)return false;
  return true;
}
inline bool valid(const LocalStart &v) {
  return valid(v.key)&&configured(v.revision)&&v.reset&&v.sensor&&v.host_origin&&v.host_odom&&v.owner&&v.authority&&v.deadline;
}
inline bool valid(const Grant &v) {
  if(!valid(v.scope)||zero(v.id)||zero(v.digest)||!v.expires||v.count>maxZones)return false;
  for(unsigned i=0;i<v.count;++i){
    if(zero(v.zones[i]))return false;
    for(unsigned j=0;j<i;++j)if(equal(v.zones[i],v.zones[j]))return false;
  }
  return true;
}
inline bool valid(const Request &v) {
  if(!valid(v.header))return false;
  if(v.kind==15&&v.subtype==5)return true;
  if(!v.header.link)return false;
  if(v.kind==15&&v.subtype==0)return valid(v.bind);
  if(v.kind==15){
    if(v.subtype==1)return valid(v.anchor);
    if(v.subtype==2)return valid(v.segment);
    if(v.subtype==3||v.subtype==4)return valid(v.key)&&(v.subtype!=3||!equal(v.header.id,v.key.operation));
  }else if(v.kind==16){
    if(v.subtype==0)return valid(v.local);
    if(v.subtype==1||v.subtype==2)return valid(v.key)&&(v.subtype!=1||!equal(v.header.id,v.key.operation));
  }else if(v.kind==17){
    if(v.subtype==0)return valid(v.grant);
    if(v.subtype==1||v.subtype==2)return valid(v.grant_key.key)&&!zero(v.grant_key.grant)&&
      (v.subtype!=1||!equal(v.header.id,v.grant_key.key.operation));
  }
  return false;
}
inline bool valid(const Bound &v) { return valid(v.key)&&v.authority&&v.reset&&v.odom&&v.sensor; }
inline bool valid(const Anchored &v) {
  return valid(v.key)&&!zero(v.id)&&configured(v.revision)&&v.reset&&v.odom&&v.sensor&&v.host_origin&&v.host_odom&&
    v.state_id&&v.acquired_us&&protocol::valid(v.pose)&&int8_t(v.state[8])>=-100&&int8_t(v.state[8])<=100&&
    int8_t(v.state[9])>=-100&&int8_t(v.state[9])<=100&&!(v.state[11]&~3);
}
inline bool valid(const Status &v) {
  if(!valid(v.key)||!v.original_session||v.phase>Phase::local||v.reason>Reason::conflict||!protocol::valid(v.pose)||bool(v.state_id)!=bool(v.acquired_us))return false;
  if(v.phase==Phase::complete&&!v.state_id)return false;
  if((v.phase==Phase::tracking||v.phase==Phase::local||v.phase==Phase::complete)&&!v.deadline)return false;
  return v.state_id||(v.pose.x_m==0&&v.pose.y_m==0&&v.pose.yaw_rad==0);
}
inline bool valid(const Event &v) {
  if(!valid(v.header)||!v.header.link||v.code>Code::timeout||v.reason>Reason::conflict)return false;
  if(!((v.kind==15&&v.subtype>=128&&v.subtype<=134)||(v.kind==16&&v.subtype>=128&&v.subtype<=131)||
       (v.kind==17&&v.subtype>=128&&v.subtype<=130)))return false;
  if(v.code!=Code::ok)return true;
  if(v.kind==15&&v.subtype==134)return true;
  if(v.kind==15&&v.subtype==128)return valid(v.bound);
  if(v.kind==15&&v.subtype==129)return valid(v.anchor);
  if(!valid(v.status)||v.status.reason!=v.reason)return false;
  return !((v.kind==15&&v.subtype==131)||((v.kind==16||v.kind==17)&&v.subtype==129))||!equal(v.header.id,v.status.key.operation);
}
inline bool namesOperation(const Event &v,const Header &source,const Key &operation) {
  if(v.code!=Code::ok||(v.kind==15&&v.subtype==134))return false;
  Identity original=v.header.identity;
  const Key *named=nullptr;
  if(v.kind==15&&v.subtype==128)named=&v.bound.key;
  else if(v.kind==15&&v.subtype==129)named=&v.anchor.key;
  else {original.session_id=v.status.original_session;named=&v.status.key;}
  return same(original,source.identity)&&equal(v.header.runtime,source.runtime)&&
    v.header.link==source.link&&same(*named,operation);
}
static_assert(sizeof(Vertex)==32,"navigation vertex storage");
static_assert(sizeof(Request)<=848&&sizeof(Event)<=288,"navigation detached value budget");
} }
