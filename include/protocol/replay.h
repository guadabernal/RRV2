#pragma once
#include "protocol/types.h"
namespace protocol {
inline bool tofBody(Bytes p){
  if(!valid(p,3190)||p.size<22)return false;const auto*q=p.data;
  return q[0]==1 && q[1]==1 && (q[11]==16 || q[11]==64) && q[12]>=1 && q[12]<=4 &&
    q[21]<=32 && p.size==22u+q[21]+q[11]*(9u+q[12]*10u);
}
inline bool measurementBody(uint8_t kind, Bytes p) {
  if(!valid(p,3191))return false;
  if(kind==2)return p.size==20 && int8_t(p.data[8])>=-100 && int8_t(p.data[8])<=100 &&
    int8_t(p.data[9])>=-100 && int8_t(p.data[9])<=100 && !(p.data[11]&~3);
  if(kind==7){
    if(p.size!=45 || p.data[44]>3)return false;
    for(size_t i=0;i<10;++i){float value;memcpy(&value,p.data+4+i*4,4);if(!isfinite(value))return false;}
    return true;
  }
  if(kind!=3 || p.size<23 || p.data[0]>=3)return false;
  return tofBody({p.data+1,p.size-1});
}
struct ReplaySource {
  uint64_t robot,boot,generation,native_epoch;
  Revision revision;
  uint16_t flags;
  uint8_t kind,sensor;
};
inline bool valid(const ReplaySource &v) {
  if(!v.robot || !v.boot || (v.flags&~7) || (v.kind!=2 && v.kind!=3 && v.kind!=7) ||
     (v.kind==3?v.sensor>=3:v.sensor!=0))return false;
  const bool zeroRevision=!v.revision.config_epoch && !v.revision.calibration_revision && zero(v.revision.active_hash);
  if(v.flags&1){
    if(zeroRevision){if(v.kind!=2)return false;}
    else if(!v.revision.config_epoch || !v.revision.calibration_revision || zero(v.revision.active_hash))return false;
  }else if(!zeroRevision)return false;
  if(v.flags&2){if(!v.generation)return false;}else if(v.generation)return false;
  if(v.flags&4){if(!v.native_epoch && (!(v.flags&1) || !zeroRevision || v.kind!=2))return false;}
  else if(v.native_epoch)return false;
  return true;
}
struct ReplayObservation {
  Identity delivery;
  ReplaySource source;
  uint64_t acquisition_id,acquired_us;
  Bytes body;
};
struct ReplayGap {
  Identity delivery;
  ReplaySource source;
  uint64_t first,last,first_us,last_us,count,serial;
  uint8_t flags,reason;
};
inline bool replayIdentity(Identity delivery,const ReplaySource &source){
  return valid(delivery) && delivery.robot_id==source.robot && delivery.boot_id==source.boot;
}
inline bool valid(const ReplayObservation &v){
  return valid(v.source) && replayIdentity(v.delivery,v.source) && v.acquisition_id &&
    measurementBody(v.source.kind,v.body) && (v.source.kind!=3 || v.body.data[0]==v.source.sensor);
}
inline bool valid(const ReplayGap &v){
  if(!valid(v.source)||!replayIdentity(v.delivery,v.source)||!v.count||!v.serial||v.flags&~56||v.reason<1||v.reason>5)return false;
  if(v.flags&16){if(!v.first||v.last<v.first||v.count>v.last-v.first+1)return false;}
  else if(v.first||v.last)return false;
  if(v.flags&32){if(v.last_us<v.first_us)return false;}else if(v.first_us||v.last_us)return false;
  return (v.flags&8) || ((v.flags&16) && v.count==v.last-v.first+1);
}
}
