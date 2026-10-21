#pragma once
// Pure exact v2 payload codecs. Output views borrow source/scratch until reuse.
#include "protocol/config_transaction.h"
#include "protocol/lifecycle_wire.h"
#include "protocol/replay_wire.h"
namespace protocol { namespace feature_wire {
inline bool identity(const fleet_contract::Frame &f, Identity id) {
  return fleet_contract::valid(f) && valid(id) && f.version == 2 &&
    f.robot_id == id.robot_id && f.boot_id == id.boot_id && f.session_id == id.session_id;
}
inline bool measurement(uint8_t kind, Bytes p) { return measurementBody(kind,p); }
inline bool motion(const MotionRequest &v) {
  if (!valid(v)) return false;
  if (v.opcode != MotionOpcode::drive && v.opcode != MotionOpcode::drive_speed) return true;
  int32_t limit = v.opcode == MotionOpcode::drive ? 100 : 20000;
  return v.left >= -limit && v.left <= limit && v.right >= -limit && v.right <= limit &&
    v.lease_ms && v.lease_ms <= 350 && v.owner_id && v.authority_epoch && v.config_epoch &&
    v.observed_state_id && !zero(v.active_hash);
}
inline uint8_t opcode(MotionOpcode op) {
  const uint8_t values[] = {0, 1, 3, 2, 5}; return values[uint8_t(op)];
}
struct Scratch {
  Metric metrics[16]; Id zones[16];
  union Navigation { navigation::Request request; navigation::Event event; Navigation():request{}{} } nav;
};
inline bool readId(Bytes p, size_t &at, Id &out) {
  if (at >= p.size) return false;
  size_t n = p.data[at++];
  if (!n || n > 64 || n > p.size - at) return false;
  Id id = {reinterpret_cast<const char *>(p.data + at), n};
  if (!valid(id)) return false;
  at += n; out = id; return true;
}
inline Code decodeRequest(const fleet_contract::Frame &f, Identity current,
                          bool (*authenticate)(const fleet_contract::Frame &), Scratch &scratch, FeatureRequest &out) {
  if (!identity(f, current)) return Code::invalid;
  FeatureRequest value = {}; const uint8_t *p = f.payload; size_t n = f.size;
  RequestMeta meta = {current, f.seq};
  if (f.kind == 9) {
    value.kind = RequestKind::config;
    Code code = config_wire::decodeRequest(f, current, authenticate, value.config);
    if (code != Code::ok) return code;
    out = value; return Code::ok;
  }
  if(f.kind>=15&&f.kind<=17){
    if(!navigation_wire::decodeRequest(f.kind,{p,n},current,scratch.nav.request))return Code::invalid;
    value.kind=RequestKind::path;value.path=&scratch.nav.request;
  }else if(f.kind==14){
    value.kind=RequestKind::lifecycle;
    if(!lifecycle_wire::decodeRequest({p,n},current,value.lifecycle))return Code::invalid;
  } else if (f.kind == 5) {
    if (n < 93) return Code::invalid;
    const uint8_t op = p[0];
    if (op > 5 || op == 4 || n != 93u + (op == 1 ? 4 : op == 3 ? 6 : op == 5 ? 3 : 0)) return Code::invalid;
    value.kind = RequestKind::motion; auto &v = value.motion; v.meta = meta;
    v.opcode = op == 0 ? MotionOpcode::welcome : op == 1 ? MotionOpcode::drive : op == 2 ? MotionOpcode::stop :
      op == 3 ? MotionOpcode::drive_speed : MotionOpcode::sensors;
    v.owner_id = fleet::get(p+33,8); v.authority_epoch = fleet::get(p+41,8); v.config_epoch = fleet::get(p+49,4);
    v.observed_state_id = fleet::get(p+53,8); memcpy(v.active_hash.bytes,p+61,32);
    if (op == 1) { v.left = int8_t(p[93]); v.right = int8_t(p[94]); v.lease_ms = fleet::get(p+95,2); }
    if (op == 3) { v.left = int16_t(fleet::get(p+93,2)); v.right = int16_t(fleet::get(p+95,2)); v.lease_ms = fleet::get(p+97,2); }
    if (op == 5) { if (p[93] > 1) return Code::invalid; v.demand = p[93]; v.lease_ms = fleet::get(p+94,2); }
    if (!motion(v)) return Code::invalid;
  } else if (f.kind == 10) {
    if (n != 87 || p[0] > 2) return Code::invalid;
    value.kind = RequestKind::authority; auto &v = value.authority; v.meta = meta; v.action = AuthorityAction(p[0]);
    v.owner_id = fleet::get(p+33,8); v.authority_epoch = fleet::get(p+41,8); v.config_epoch = fleet::get(p+49,4);
    v.lease_ms = fleet::get(p+53,2); memcpy(v.active_hash.bytes,p+55,32);
  } else if (f.kind == 12) {
    if (n < 39 || p[0] > 3 || fleet::get(p+33,4) != n-37 || n-37 > 1106) return Code::invalid;
    value.kind = RequestKind::reservation; auto &v = value.reservation; v.meta = meta; v.action = ReservationAction(p[0]);
    v.coordinator_epoch = fleet::get(p+1,8); v.grant_id = fleet::get(p+9,8); v.owner_id = fleet::get(p+17,8); v.expires_us = fleet::get(p+25,8);
    size_t at = 37; if (!readId({p,n},at,v.path_id) || at >= n) return Code::invalid;
    v.zone_count = p[at++]; if (v.zone_count > 16) return Code::invalid;
    for (size_t i=0; i<v.zone_count; ++i) if (!readId({p,n},at,scratch.zones[i])) return Code::invalid;
    v.zones = scratch.zones; if (at != n) return Code::invalid;
  } else return Code::unsupported;
  if (!valid(value)) return Code::invalid;
  if (!authenticate || !authenticate(f)) return Code::unauthorized;
  out = value; return Code::ok;
}
inline bool encodeRequest(const FeatureRequest &v, uint8_t &kind, uint8_t *out, size_t capacity, size_t &written) {
  written = 0; if (!valid(v) || !out) return false;
  if(v.kind==RequestKind::path){if(!navigation_wire::encodeRequest(*v.path,out,capacity,written))return false;kind=v.path->kind;return true;}
  if(v.kind==RequestKind::lifecycle){if(!lifecycle_wire::encodeRequest(v.lifecycle,out,capacity,written))return false;kind=14;return true;}
  if (v.kind == RequestKind::config) { if (!config_wire::encodeRequest(v.config,out,capacity,written)) return false; kind=9; return true; }
  size_t n = 0; uint8_t k = 0;
  if (v.kind == RequestKind::motion) { if (!motion(v.motion)) return false;
    auto op = v.motion.opcode; k=5; n=93+(op==MotionOpcode::drive?4:op==MotionOpcode::drive_speed?6:op==MotionOpcode::sensors?3:0);
  } else if (v.kind == RequestKind::authority) { k=10; n=87; }
  else if (v.kind == RequestKind::reservation) { k=12; const auto &r=v.reservation; n=39+r.path_id.size; for(size_t i=0;i<r.zone_count;++i) n+=1+r.zones[i].size; }
  else return false;
  if (n>capacity) return false;
  if (k==5) { const auto &r=v.motion; out[0]=opcode(r.opcode); memset(out+1,0,32);
    fleet::put(out+33,r.owner_id,8); fleet::put(out+41,r.authority_epoch,8); fleet::put(out+49,r.config_epoch,4);
    fleet::put(out+53,r.observed_state_id,8); memcpy(out+61,r.active_hash.bytes,32);
    if(out[0]==1) { out[93]=uint8_t(r.left);out[94]=uint8_t(r.right);fleet::put(out+95,r.lease_ms,2); }
    if(out[0]==3) { fleet::put(out+93,uint16_t(r.left),2);fleet::put(out+95,uint16_t(r.right),2);fleet::put(out+97,r.lease_ms,2); }
    if(out[0]==5) { out[93]=r.demand;fleet::put(out+94,r.lease_ms,2); }
  } else if(k==10) { const auto&r=v.authority;out[0]=uint8_t(r.action);memset(out+1,0,32);
    fleet::put(out+33,r.owner_id,8);fleet::put(out+41,r.authority_epoch,8);fleet::put(out+49,r.config_epoch,4);
    fleet::put(out+53,r.lease_ms,2);memcpy(out+55,r.active_hash.bytes,32);
  } else { const auto&r=v.reservation;out[0]=uint8_t(r.action);fleet::put(out+1,r.coordinator_epoch,8);
    fleet::put(out+9,r.grant_id,8);fleet::put(out+17,r.owner_id,8);fleet::put(out+25,r.expires_us,8);fleet::put(out+33,n-37,4);
    size_t at=37;out[at++]=r.path_id.size;memcpy(out+at,r.path_id.data,r.path_id.size);at+=r.path_id.size;out[at++]=r.zone_count;
    for(size_t i=0;i<r.zone_count;++i) { out[at++]=r.zones[i].size;memcpy(out+at,r.zones[i].data,r.zones[i].size);at+=r.zones[i].size; }
  }
  kind=k;written=n;return true;
}
inline bool encodeMeasurement(uint8_t kind, Bytes payload, const SampleStamp &stamp, uint8_t *out, size_t cap, size_t &written, bool lifecycle=false) {
  const size_t prefix=lifecycle?64:56;
  written=0; if((lifecycle&&!stamp.native_epoch)||!valid(stamp)||!measurement(kind,payload)||!out||cap<prefix+payload.size) return false;
  fleet::put(out,stamp.acquisition_id,8);fleet::put(out+8,stamp.acquired_us,8);
  fleet::put(out+16,stamp.revision.config_epoch,4);fleet::put(out+20,stamp.revision.calibration_revision,4);
  memcpy(out+24,stamp.revision.active_hash.bytes,32);if(lifecycle)fleet::put(out+56,stamp.native_epoch,8);memcpy(out+prefix,payload.data,payload.size);written=prefix+payload.size;return true;
}
inline bool encodePreOriginState(const PreOriginState &v,uint8_t *out,size_t cap,size_t &written){
  written=0;
  if(!valid(v)||!measurement(fleet::STATE,v.payload)||!out||cap<84)return false;
  fleet::put(out,v.acquisition_id,8);fleet::put(out+8,v.acquired_us,8);
  memset(out+16,0,48);memcpy(out+64,v.payload.data,20);written=84;return true;
}
inline bool encodeEvent(const FeatureEvent &v,uint8_t &kind,uint8_t*out,size_t cap,size_t&written) {
  written=0;size_t n=0;if(!encodedSize(v,n)||!out||cap<n-34) return false;
  uint8_t k=0;
  switch(v.kind) {
    case FeatureKind::path:if(!navigation_wire::encodeEvent(*v.path,out,cap,written))return false;k=v.path->kind;break;
    case FeatureKind::replay_observation: if(!replay_wire::encode(v.replay_observation,out,cap,written))return false;k=13;break;
    case FeatureKind::replay_gap: if(!replay_wire::encode(v.replay_gap,out,cap,written))return false;k=13;break;
    case FeatureKind::pre_origin_state: if(!encodePreOriginState(v.pre_origin_state,out,cap,written))return false;k=fleet::STATE;break;
    case FeatureKind::lifecycle: if(!lifecycle_wire::encodeEvent(v.lifecycle,out,cap,written))return false;k=14;break;
    case FeatureKind::config: if(!config_wire::encodeResult(v.config,out,cap,written)) return false;k=9;break;
    case FeatureKind::command: if(v.command.result>4) return false;k=4;fleet::put(out,v.command.meta.command_seq,4);out[4]=v.command.result;written=5;break;
    case FeatureKind::reservation: {FeatureRequest r={};r.kind=RequestKind::reservation;r.reservation=v.reservation;return encodeRequest(r,kind,out,cap,written);}
    case FeatureKind::sample: {const auto&s=v.sample; k=s.kind==SampleKind::state?2:s.kind==SampleKind::tof?3:7;
      SampleStamp stamp={s.stamp.acquisition_id,s.stamp.acquired_us.value,s.stamp.revision.value,s.stamp.native_epoch.present?s.stamp.native_epoch.value:0};
      if(!encodeMeasurement(k,s.payload,stamp,out,cap,written,s.stamp.native_epoch.present)) return false;break;}
    case FeatureKind::diagnostic: {const auto&e=v.diagnostic;k=11;out[0]=e.category;out[1]=e.reason;fleet::put(out+2,0,2);
      fleet::put(out+4,uint32_t(e.sdk_code),4);fleet::put(out+8,e.event_id,8);fleet::put(out+16,e.occurred_us,8);
      fleet::put(out+24,1+10*e.metric_count,4);out[28]=e.metric_count;
      for(size_t i=0;i<e.metric_count;++i){fleet::put(out+29+10*i,e.metrics[i].id,2);fleet::put(out+31+10*i,e.metrics[i].bits,8);}written=29+10*e.metric_count;break;}
    default:return false;
  }
  kind=k;return true;
}
inline bool yes(const fleet_contract::Frame&) {return true;}
inline Code decodeEvent(const fleet_contract::Frame&f,Identity current,Scratch&scratch,FeatureEvent&out,bool lifecycle=false) {
  if(!identity(f,current)) return Code::invalid;
  FeatureEvent v={};const uint8_t*p=f.payload;size_t n=f.size;
  if(f.kind>=15&&f.kind<=17){
    if(!navigation_wire::decodeEvent(f.kind,{p,n},current,scratch.nav.event))return Code::invalid;
    v.kind=FeatureKind::path;v.path=&scratch.nav.event;
  }else if(f.kind==13){
    if(n<2)return Code::invalid;
    if(p[1]==1){v.kind=FeatureKind::replay_observation;if(!replay_wire::decode({p,n},current,v.replay_observation))return Code::invalid;}
    else {v.kind=FeatureKind::replay_gap;if(!replay_wire::decode({p,n},current,v.replay_gap))return Code::invalid;}
  } else if(f.kind==14){v.kind=FeatureKind::lifecycle;if(!lifecycle_wire::decodeEvent({p,n},current,v.lifecycle))return Code::invalid;}
  else if(f.kind==9) {v.kind=FeatureKind::config;auto c=config_wire::decodeResult(f,current,v.config);if(c!=Code::ok)return c;}
  else if(f.kind==4) {if(n!=5||p[4]>4)return Code::invalid;v.kind=FeatureKind::command;v.command={ {current,uint32_t(fleet::get(p,4))},p[4]};}
  else if(f.kind==12) {FeatureRequest r={};auto c=decodeRequest(f,current,yes,scratch,r);if(c!=Code::ok)return c;v.kind=FeatureKind::reservation;v.reservation=r.reservation;}
  else if(f.kind==2||f.kind==3||f.kind==7) {
    const size_t prefix=lifecycle?64:56;
    if(n<prefix||!measurement(f.kind,{p+prefix,n-prefix}))return Code::invalid;
    if(lifecycle&&!fleet::get(p+56,8)){
      if(f.kind!=fleet::STATE)return Code::invalid;
      for(size_t i=16;i<56;++i)if(p[i])return Code::invalid;
      v.kind=FeatureKind::pre_origin_state;
      v.pre_origin_state={current,fleet::get(p,8),fleet::get(p+8,8),f.uptime_ms,{}, {p+64,n-64}};
      size_t size=0;if(!encodedSize(v,size))return Code::invalid;out=v;return Code::ok;
    }
    v.kind=FeatureKind::sample;auto&s=v.sample;s.kind=f.kind==2?SampleKind::state:f.kind==3?SampleKind::tof:SampleKind::imu;
    s.sensor_id=f.kind==3?p[prefix]:0;s.payload={p+prefix,n-prefix};auto&t=s.stamp;t.identity.kind=IdentityKind::connected;t.identity.connected=current;
    const char*names[]={"tof:0","tof:1","tof:2"};t.stream=f.kind==2?Id{"state",5}:f.kind==7?Id{"imu",3}:Id{names[s.sensor_id],5};
    t.acquisition_id=fleet::get(p,8);t.acquired_us={true,fleet::get(p+8,8)};t.serialized_ms=f.uptime_ms;t.revision.present=true;if(lifecycle)t.native_epoch={true,fleet::get(p+56,8)};
    t.revision.value.config_epoch=fleet::get(p+16,4);t.revision.value.calibration_revision=fleet::get(p+20,4);memcpy(t.revision.value.active_hash.bytes,p+24,32);
  } else if(f.kind==11) {
    if(n<29||fleet::get(p+2,2)||p[28]>16||fleet::get(p+24,4)!=1u+10u*p[28]||n!=29u+10u*p[28])return Code::invalid;
    v.kind=FeatureKind::diagnostic;auto&e=v.diagnostic;e.identity.kind=IdentityKind::connected;e.identity.connected=current;
    e.category=p[0];e.reason=p[1];e.sdk_code=int32_t(fleet::get(p+4,4));e.event_id=fleet::get(p+8,8);e.occurred_us=fleet::get(p+16,8);
    e.metric_count=p[28];e.metrics=scratch.metrics;bool source=false;
    for(size_t i=0;i<e.metric_count;++i){auto&m=scratch.metrics[i];m={uint16_t(fleet::get(p+29+i*10,2)),fleet::get(p+31+i*10,8)};
      if(m.id==16){if(m.bits>8)return Code::invalid;e.source=m.bits;source=true;}
      if(m.id==17){int64_t value=int64_t(m.bits);if(value<INT32_MIN||value>INT32_MAX)return Code::invalid;e.reset_reason={true,int32_t(value)};}}
    if(!source)return Code::invalid;
  } else return Code::unsupported;
  size_t size=0;if(!encodedSize(v,size))return Code::invalid;out=v;return Code::ok;
}
} } // namespace protocol::feature_wire
