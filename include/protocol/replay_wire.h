#pragma once
#include "protocol/features.h"
namespace protocol { namespace replay_wire {
inline void revision(uint8_t *p,const Revision &v){fleet::put(p,v.config_epoch,4);fleet::put(p+4,v.calibration_revision,4);memcpy(p+8,v.active_hash.bytes,32);}
inline void revision(const uint8_t *p,Revision &v){v.config_epoch=fleet::get(p,4);v.calibration_revision=fleet::get(p+4,4);memcpy(v.active_hash.bytes,p+8,32);}
inline bool encode(const ReplayObservation &v,uint8_t *p,size_t cap,size_t &n){
  n=0;if(!valid(v)||!p||cap<96+v.body.size)return false;
  p[0]=1;p[1]=1;fleet::put(p+2,v.source.flags,2);p[4]=v.source.kind;p[5]=v.source.sensor;fleet::put(p+6,v.body.size,2);
  fleet::put(p+8,v.source.robot,8);fleet::put(p+16,v.source.boot,8);fleet::put(p+24,v.acquisition_id,8);fleet::put(p+32,v.acquired_us,8);
  fleet::put(p+40,v.source.generation,8);fleet::put(p+48,v.source.native_epoch,8);revision(p+56,v.source.revision);
  memcpy(p+96,v.body.data,v.body.size);n=96+v.body.size;return true;
}
inline bool encode(const ReplayGap &v,uint8_t *p,size_t cap,size_t &n){
  n=0;if(!valid(v)||!p||cap<128)return false;
  p[0]=1;p[1]=2;fleet::put(p+2,v.source.flags|v.flags,2);p[4]=v.source.kind;p[5]=v.source.sensor;p[6]=v.reason;p[7]=0;
  fleet::put(p+8,v.source.robot,8);fleet::put(p+16,v.source.boot,8);fleet::put(p+24,v.source.generation,8);fleet::put(p+32,v.source.native_epoch,8);revision(p+40,v.source.revision);
  fleet::put(p+80,v.first,8);fleet::put(p+88,v.last,8);fleet::put(p+96,v.first_us,8);fleet::put(p+104,v.last_us,8);fleet::put(p+112,v.count,8);fleet::put(p+120,v.serial,8);n=128;return true;
}
inline bool decode(Bytes b,Identity delivery,ReplayObservation &v){
  if(!valid(b)||b.size<96)return false;const auto*p=b.data;
  if(p[0]!=1||p[1]!=1||fleet::get(p+2,2)&~7||b.size!=96+fleet::get(p+6,2))return false;
  ReplayObservation r={};r.delivery=delivery;r.source.flags=fleet::get(p+2,2);r.source.kind=p[4];r.source.sensor=p[5];
  r.source.robot=fleet::get(p+8,8);r.source.boot=fleet::get(p+16,8);r.acquisition_id=fleet::get(p+24,8);r.acquired_us=fleet::get(p+32,8);
  r.source.generation=fleet::get(p+40,8);r.source.native_epoch=fleet::get(p+48,8);revision(p+56,r.source.revision);r.body={p+96,b.size-96};
  if(!valid(r))return false;v=r;return true;
}
inline bool decode(Bytes b,Identity delivery,ReplayGap &v){
  if(!valid(b)||b.size!=128)return false;const auto*p=b.data;const auto flags=fleet::get(p+2,2);
  if(p[0]!=1||p[1]!=2||flags&~63||p[7])return false;
  ReplayGap r={};r.delivery=delivery;r.source.flags=flags&7;r.flags=flags&56;r.source.kind=p[4];r.source.sensor=p[5];r.reason=p[6];
  r.source.robot=fleet::get(p+8,8);r.source.boot=fleet::get(p+16,8);r.source.generation=fleet::get(p+24,8);r.source.native_epoch=fleet::get(p+32,8);revision(p+40,r.source.revision);
  r.first=fleet::get(p+80,8);r.last=fleet::get(p+88,8);r.first_us=fleet::get(p+96,8);r.last_us=fleet::get(p+104,8);r.count=fleet::get(p+112,8);r.serial=fleet::get(p+120,8);
  if(!valid(r))return false;v=r;return true;
}
} }
