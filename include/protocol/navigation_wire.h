#pragma once
#include "protocol/navigation.h"
#include "protocol/fleet_wire.h"

namespace protocol { namespace navigation_wire {
using navigation::Request;
using navigation::Event;
using navigation::Key;
using navigation::Scope;
using navigation::Mode;
using navigation::Phase;
using navigation::Reason;
using navigation::maxEvent;

inline size_t requestSize(uint8_t kind,Bytes bytes) {
  if(!bytes.data||!bytes.size)return 0;
  const auto subtype=bytes.data[0];
  if(kind==15){
    if(subtype==0)return 226;
    if(subtype==1)return 169;
    if(subtype==2)return bytes.size>=438&&bytes.data[437]>=1&&bytes.data[437]<=8?438+32*bytes.data[437]:0;
    if(subtype==3||subtype==4)return 105;
    if(subtype==5)return 73;
  }else if(kind==16){
    if(subtype==0)return 217;
    if(subtype==1||subtype==2)return 105;
  }else if(kind==17){
    if(subtype==0)return bytes.size>=470&&bytes.data[469]<=16?470+16*bytes.data[469]:0;
    if(subtype==1||subtype==2)return 121;
  }
  return 0;
}
inline size_t requestSize(const Request &v) {
  if(v.kind==15){
    if(v.subtype==0)return 226;
    if(v.subtype==1)return 169;
    if(v.subtype==2)return 438+32*v.segment.count;
    if(v.subtype==3||v.subtype==4)return 105;
    if(v.subtype==5)return 73;
  }else if(v.kind==16){
    if(v.subtype==0)return 217;
    if(v.subtype==1||v.subtype==2)return 105;
  }else if(v.kind==17){
    if(v.subtype==0)return 470+16*v.grant.count;
    if(v.subtype==1||v.subtype==2)return 121;
  }
  return 0;
}
inline size_t eventSize(const Event &v) {
  return v.code!=Code::ok?43:v.kind==15&&v.subtype==128?107:v.kind==15&&v.subtype==129?235:v.kind==15&&v.subtype==134?51:149;
}

class Writer {
 public:
  explicit Writer(uint8_t *data):data_(data){}
  size_t size()const{return at_;}
  void number(uint64_t value,size_t width=8){fleet::put(data_+at_,value,width);at_+=width;}
  void bytes(const void *value,size_t width){memcpy(data_+at_,value,width);at_+=width;}
  void id(const RequestId &v){bytes(v.bytes,16);}
  void hash(const Hash &v){bytes(v.bytes,32);}
  void real(double v){uint64_t bits;memcpy(&bits,&v,8);number(bits);}
  void real(float v){uint32_t bits;memcpy(&bits,&v,4);number(bits,4);}
  void pose(const Pose2 &v){real(v.x_m);real(v.y_m);real(v.yaw_rad);}
  void revision(const Revision &v){number(v.config_epoch,4);number(v.calibration_revision,4);hash(v.active_hash);}
  void key(const Key &v){id(v.operation);number(v.controller);number(v.token);}
  void scope(const Scope &v){
    id(v.operation);revision(v.revision);number(v.reset);number(v.odom);number(v.sensor);
    number(v.host_origin);number(v.host_odom);number(v.controller);number(v.token);number(v.owner);number(v.authority);
    hash(v.policy);id(v.anchor);hash(v.workspace);number(v.map);hash(v.selection);hash(v.manifest);hash(v.transform);
    id(v.coordinator);number(v.coordinator_epoch);
  }
 private:
  uint8_t *data_;
  size_t at_=0;
};
class Reader {
 public:
  explicit Reader(const uint8_t *data):data_(data){}
  size_t size()const{return at_;}
  uint64_t number(size_t width=8){auto v=fleet::get(data_+at_,width);at_+=width;return v;}
  void bytes(void *value,size_t width){memcpy(value,data_+at_,width);at_+=width;}
  void id(RequestId &v){bytes(v.bytes,16);}
  void hash(Hash &v){bytes(v.bytes,32);}
  double real(){auto bits=number();double v;memcpy(&v,&bits,8);return v;}
  float small(){uint32_t bits=uint32_t(number(4));float v;memcpy(&v,&bits,4);return v;}
  void pose(Pose2 &v){v.x_m=real();v.y_m=real();v.yaw_rad=real();}
  void revision(Revision &v){v.config_epoch=uint32_t(number(4));v.calibration_revision=uint32_t(number(4));hash(v.active_hash);}
  void key(Key &v){id(v.operation);v.controller=number();v.token=number();}
  void scope(Scope &v){
    id(v.operation);revision(v.revision);v.reset=number();v.odom=number();v.sensor=number();
    v.host_origin=number();v.host_odom=number();v.controller=number();v.token=number();v.owner=number();v.authority=number();
    hash(v.policy);id(v.anchor);hash(v.workspace);v.map=number();hash(v.selection);hash(v.manifest);hash(v.transform);
    id(v.coordinator);v.coordinator_epoch=number();
  }
 private:
  const uint8_t *data_;
  size_t at_=0;
};

inline bool encodeRequest(const Request &v,uint8_t *out,size_t capacity,size_t &written) {
  written=0;
  if(!navigation::valid(v)||!out||capacity<requestSize(v))return false;
  Writer w(out);w.number(v.subtype,1);uint8_t credential[32]{};w.bytes(credential,32);
  w.id(v.header.id);w.id(v.header.runtime);w.number(v.header.link);
  if(v.kind==15&&v.subtype==0){
    const auto &b=v.bind;w.id(b.operation);w.revision(b.revision);w.number(b.reset);w.number(b.host_origin);w.number(b.host_odom);
    w.number(b.expected_controller);w.number(b.owner);w.hash(b.policy);w.id(b.coordinator);w.number(b.coordinator_epoch);w.number(uint8_t(b.mode),1);
  }else if(v.kind==15&&v.subtype==1){
    const auto &b=v.anchor;w.key(b.key);w.revision(b.revision);w.number(b.reset);w.number(b.host_origin);w.number(b.host_odom);
  }else if(v.kind==15&&v.subtype==2){
    const auto &b=v.segment;w.scope(b.scope);w.id(b.grant);w.number(b.index,4);w.number(b.deadline);w.number(b.count,1);
    for(unsigned i=0;i<b.count;++i){w.pose(b.vertices[i].pose);w.real(b.vertices[i].speed);w.real(b.vertices[i].tolerance);}
  }else if(v.kind==16&&v.subtype==0){
    const auto &b=v.local;w.key(b.key);w.revision(b.revision);w.number(b.reset);w.number(b.sensor);w.number(b.host_origin);
    w.number(b.host_odom);w.number(b.owner);w.number(b.authority);w.number(b.deadline);w.id(b.exclusion);
  }else if(v.kind==17&&v.subtype==0){
    const auto &b=v.grant;w.scope(b.scope);w.id(b.id);w.number(b.index,4);w.hash(b.digest);w.number(b.expires);w.number(b.count,1);
    for(unsigned i=0;i<b.count;++i)w.id(b.zones[i]);
  }else if(v.kind==17){w.key(v.grant_key.key);w.id(v.grant_key.grant);}
  else if(!(v.kind==15&&v.subtype==5))w.key(v.key);
  written=w.size();return written==requestSize(v);
}

inline bool decodeRequest(uint8_t kind,Bytes bytes,Identity identity,Request &out) {
  const auto size=requestSize(kind,bytes);
  if(!size||bytes.size!=size)return false;
  Request v{};v.kind=kind;v.subtype=bytes.data[0];v.header.identity=identity;
  Reader h(bytes.data+33);h.id(v.header.id);h.id(v.header.runtime);v.header.link=h.number();
  Reader r(bytes.data+73);
  if(kind==15&&v.subtype==0){
    auto &b=v.bind;r.id(b.operation);r.revision(b.revision);b.reset=r.number();b.host_origin=r.number();b.host_odom=r.number();
    b.expected_controller=r.number();b.owner=r.number();r.hash(b.policy);r.id(b.coordinator);b.coordinator_epoch=r.number();b.mode=Mode(r.number(1));
  }else if(kind==15&&v.subtype==1){
    auto &b=v.anchor;r.key(b.key);r.revision(b.revision);b.reset=r.number();b.host_origin=r.number();b.host_odom=r.number();
  }else if(kind==15&&v.subtype==2){
    auto &b=v.segment;r.scope(b.scope);r.id(b.grant);b.index=uint32_t(r.number(4));b.deadline=r.number();b.count=uint8_t(r.number(1));
    for(unsigned i=0;i<b.count;++i){r.pose(b.vertices[i].pose);b.vertices[i].speed=r.small();b.vertices[i].tolerance=r.small();}
  }else if(kind==16&&v.subtype==0){
    auto &b=v.local;r.key(b.key);r.revision(b.revision);b.reset=r.number();b.sensor=r.number();b.host_origin=r.number();
    b.host_odom=r.number();b.owner=r.number();b.authority=r.number();b.deadline=r.number();r.id(b.exclusion);
  }else if(kind==17&&v.subtype==0){
    auto &b=v.grant;r.scope(b.scope);r.id(b.id);b.index=uint32_t(r.number(4));r.hash(b.digest);b.expires=r.number();b.count=uint8_t(r.number(1));
    for(unsigned i=0;i<b.count;++i)r.id(b.zones[i]);
  }else if(kind==17){r.key(v.grant_key.key);r.id(v.grant_key.grant);}
  else if(!(kind==15&&v.subtype==5))r.key(v.key);
  if(r.size()+73!=size||!navigation::valid(v))return false;
  out=v;return true;
}

inline bool encodeEvent(const Event &v,uint8_t *out,size_t capacity,size_t &written) {
  written=0;if(!navigation::valid(v)||!out||capacity<eventSize(v))return false;
  Writer w(out);w.number(v.subtype,1);w.id(v.header.id);w.id(v.header.runtime);w.number(v.header.link);
  w.number(uint8_t(v.code),1);w.number(uint8_t(v.reason),1);
  if(v.code==Code::ok){
    if(v.kind==15&&v.subtype==134){w.number(v.controller);}
    else if(v.kind==15&&v.subtype==128){
      const auto &b=v.bound;w.key(b.key);w.number(b.authority);w.number(b.reset);w.number(b.odom);w.number(b.sensor);
    }else if(v.kind==15&&v.subtype==129){
      const auto &b=v.anchor;w.key(b.key);w.id(b.id);w.revision(b.revision);w.number(b.reset);w.number(b.odom);w.number(b.sensor);
      w.number(b.host_origin);w.number(b.host_odom);w.number(b.state_id);w.number(b.acquired_us);w.number(b.serialized_ms,4);w.bytes(b.state,20);w.pose(b.pose);
    }else{
      const auto &b=v.status;w.key(b.key);w.number(b.original_session,4);w.number(uint8_t(b.phase),1);w.number(uint8_t(b.reason),1);w.number(b.index,4);w.id(b.grant);
      w.number(b.deadline);w.number(b.state_id);w.number(b.acquired_us);w.pose(b.pose);
    }
  }
  written=w.size();return written==eventSize(v);
}

inline bool decodeEvent(uint8_t kind,Bytes bytes,Identity identity,Event &out) {
  if(!bytes.data||bytes.size<43||bytes.size>maxEvent)return false;
  Event v{};v.kind=kind;v.header.identity=identity;
  Reader r(bytes.data);v.subtype=uint8_t(r.number(1));r.id(v.header.id);r.id(v.header.runtime);v.header.link=r.number();
  v.code=Code(r.number(1));v.reason=Reason(r.number(1));
  if(bytes.size!=eventSize(v))return false;
  if(v.code==Code::ok){
    if(kind==15&&v.subtype==134){v.controller=r.number();}
    else if(kind==15&&v.subtype==128){
      auto &b=v.bound;r.key(b.key);b.authority=r.number();b.reset=r.number();b.odom=r.number();b.sensor=r.number();
    }else if(kind==15&&v.subtype==129){
      auto &b=v.anchor;r.key(b.key);r.id(b.id);r.revision(b.revision);b.reset=r.number();b.odom=r.number();b.sensor=r.number();
      b.host_origin=r.number();b.host_odom=r.number();b.state_id=r.number();b.acquired_us=r.number();b.serialized_ms=uint32_t(r.number(4));r.bytes(b.state,20);r.pose(b.pose);
    }else{
      auto &b=v.status;r.key(b.key);b.original_session=uint32_t(r.number(4));b.phase=Phase(r.number(1));b.reason=Reason(r.number(1));b.index=uint32_t(r.number(4));r.id(b.grant);
      b.deadline=r.number();b.state_id=r.number();b.acquired_us=r.number();r.pose(b.pose);
    }
  }
  if(r.size()!=bytes.size||!navigation::valid(v))return false;
  out=v;return true;
}

inline bool digestBody(const Request &v,uint8_t *out,size_t capacity,size_t &written) {
  written=0;
  if(!((v.kind==15&&v.subtype==2)||(v.kind==16&&v.subtype==0)))return false;
  size_t size=0;if(!encodeRequest(v,out,capacity,size))return false;
  memmove(out+2,out+49,size-49);out[0]=v.kind;out[1]=v.subtype;written=size-47;return true;
}
static_assert(226==73+16+40+5*8+32+16+8+1&&169==73+32+40+3*8,"binding and anchor wire sizes");
static_assert(694==73+336+16+4+8+1+8*32&&726==73+336+16+4+32+8+1+16*16,"bounded navigation requests");
static_assert(235==43+32+16+40+7*8+4+20+24&&149==43+32+4+1+1+4+16+3*8+24,"navigation result wire sizes");
} }
