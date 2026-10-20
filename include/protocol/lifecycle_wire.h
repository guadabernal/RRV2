#pragma once
#include "protocol/lifecycle.h"
#include "protocol/contracts.h"
namespace protocol { namespace lifecycle_wire {
inline size_t requestSize(uint8_t subtype){return subtype==0?49:subtype==1?97:subtype==2?65:0;}
inline void revision(uint8_t *p,const Revision &v){fleet::put(p,v.config_epoch,4);fleet::put(p+4,v.calibration_revision,4);memcpy(p+8,v.active_hash.bytes,32);}
inline Revision revision(const uint8_t *p){Revision v={uint32_t(fleet::get(p,4)),uint32_t(fleet::get(p+4,4)),{}};memcpy(v.active_hash.bytes,p+8,32);return v;}
inline bool encodeRequest(const LifecycleRequest &v,uint8_t *out,size_t cap,size_t &written){
  written=0;const size_t n=requestSize(uint8_t(v.action));if(!valid(v)||!out||cap<n)return false;
  memset(out,0,n);out[0]=uint8_t(v.action);memcpy(out+33,v.id.bytes,16);
  if(v.action==LifecycleAction::reset){fleet::put(out+49,v.expected_epoch,8);revision(out+57,v.revision);}
  if(v.action==LifecycleAction::status)memcpy(out+49,v.lookup.bytes,16);
  written=n;return true;
}
inline bool decodeRequest(Bytes bytes,Identity identity,LifecycleRequest &out){
  if(!bytes.data||!bytes.size||bytes.size!=requestSize(bytes.data[0]))return false;
  LifecycleRequest v={};v.identity=identity;v.action=LifecycleAction(bytes.data[0]);memcpy(v.id.bytes,bytes.data+33,16);
  if(v.action==LifecycleAction::reset){v.expected_epoch=fleet::get(bytes.data+49,8);v.revision=revision(bytes.data+57);}
  if(v.action==LifecycleAction::status)memcpy(v.lookup.bytes,bytes.data+49,16);
  if(!valid(v))return false;out=v;return true;
}
inline bool encodeEvent(const LifecycleEvent &v,uint8_t *out,size_t cap,size_t &written){
  written=0;const size_t n=lifecycleSize(v.kind);if(!valid(v)||!out||cap<n)return false;
  out[0]=uint8_t(v.kind);
  const auto &r=v.result;
  if(v.kind==LifecycleKind::time){memcpy(out+1,v.id.bytes,16);fleet::put(out+17,v.received_us,8);fleet::put(out+25,v.admitted_us,8);fleet::put(out+33,v.current_epoch,8);}
  else if(v.kind==LifecycleKind::reset){
    memcpy(out+1,v.id.bytes,16);out[17]=uint8_t(r.code);fleet::put(out+18,r.epoch,8);
    fleet::put(out+26,r.began_us,8);fleet::put(out+34,r.completed_us,8);revision(out+42,r.revision);
  }else if(v.kind==LifecycleKind::status){
    memcpy(out+1,v.id.bytes,16);memcpy(out+17,v.lookup.bytes,16);out[33]=uint8_t(r.code);
    fleet::put(out+34,r.epoch,8);fleet::put(out+42,v.current_epoch,8);out[50]=uint8_t(v.phase);
    fleet::put(out+51,r.began_us,8);fleet::put(out+59,r.completed_us,8);revision(out+67,r.revision);
  }else{
    fleet::put(out+1,v.current_epoch,8);out[9]=uint8_t(v.phase);fleet::put(out+10,r.began_us,8);
    fleet::put(out+18,r.completed_us,8);revision(out+26,r.revision);
  }
  written=n;return true;
}
inline bool decodeEvent(Bytes bytes,Identity identity,LifecycleEvent &out){
  if(!bytes.data||!bytes.size||bytes.data[0]<128||bytes.data[0]>131)return false;
  LifecycleEvent v={};v.identity=identity;v.kind=LifecycleKind(bytes.data[0]);
  if(bytes.size!=lifecycleSize(v.kind))return false;
  const auto *p=bytes.data;auto &r=v.result;
  if(v.kind==LifecycleKind::time){memcpy(v.id.bytes,p+1,16);v.received_us=fleet::get(p+17,8);v.admitted_us=fleet::get(p+25,8);v.current_epoch=fleet::get(p+33,8);}
  else if(v.kind==LifecycleKind::reset){memcpy(v.id.bytes,p+1,16);r.code=Code(p[17]);r.epoch=fleet::get(p+18,8);r.began_us=fleet::get(p+26,8);r.completed_us=fleet::get(p+34,8);r.revision=revision(p+42);}
  else if(v.kind==LifecycleKind::status){memcpy(v.id.bytes,p+1,16);memcpy(v.lookup.bytes,p+17,16);r.code=Code(p[33]);r.epoch=fleet::get(p+34,8);v.current_epoch=fleet::get(p+42,8);v.phase=ResetPhase(p[50]);r.began_us=fleet::get(p+51,8);r.completed_us=fleet::get(p+59,8);r.revision=revision(p+67);}
  else{v.current_epoch=fleet::get(p+1,8);r.epoch=v.current_epoch;v.phase=ResetPhase(p[9]);r.began_us=fleet::get(p+10,8);r.completed_us=fleet::get(p+18,8);r.revision=revision(p+26);r.code=v.phase==ResetPhase::complete?Code::ok:v.phase==ResetPhase::pending?Code::busy:Code::failed;}
  if(!valid(v))return false;out=v;return true;
}
static_assert(49==1+32+16 && 97==49+8+40 && 65==49+16,"lifecycle request layout");
static_assert(lifecycleSize(LifecycleKind::time)==1+16+8*3 && lifecycleSize(LifecycleKind::reset)==1+16+1+8*3+40 &&
 lifecycleSize(LifecycleKind::status)==1+16+16+1+8+8+1+8+8+40 && lifecycleSize(LifecycleKind::epoch)==1+8+1+8+8+40,"lifecycle event layout");
} }
