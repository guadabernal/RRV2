#pragma once
#include "protocol/types.h"
namespace protocol {
struct RequestId { uint8_t bytes[16]; };
inline bool equal(const RequestId &a,const RequestId &b){return memcmp(a.bytes,b.bytes,16)==0;}
inline bool zero(const RequestId &v){for(auto b:v.bytes)if(b)return false;return true;}
enum class LifecycleAction:uint8_t { time=0, reset=1, status=2 };
enum class ResetPhase:uint8_t { pending=0, complete=1, failed=2 };
enum class LifecycleKind:uint8_t { time=128, reset=129, status=130, epoch=131 };
struct LifecycleRequest {
  Identity identity;
  LifecycleAction action;
  RequestId id, lookup;
  uint64_t expected_epoch;
  Revision revision;
};
struct ResetEvidence {
  Code code;
  uint64_t epoch, began_us, completed_us;
  Revision revision;
};
struct LifecycleEvent {
  Identity identity;
  ResetEvidence result;
  RequestId id, lookup;
  uint64_t current_epoch, received_us, admitted_us;
  LifecycleKind kind;
  ResetPhase phase;
};
struct PreOriginState {
  Identity identity;
  uint64_t acquisition_id, acquired_us;
  uint32_t serialized_ms;
  Optional<uint64_t> received_ns;
  Bytes payload;
};
inline bool valid(const PreOriginState &v){
  return valid(v.identity)&&v.acquisition_id&&valid(v.payload,20)&&v.payload.size==20;
}
inline bool unconfigured(const Revision &v){
  return !v.config_epoch&&!v.calibration_revision&&zero(v.active_hash);
}
inline bool valid(const LifecycleRequest &v){
  if(!valid(v.identity)||v.action>LifecycleAction::status||zero(v.id))return false;
  if(v.action==LifecycleAction::status)return !equal(v.id,v.lookup)&&!v.expected_epoch&&
    !v.revision.config_epoch&&!v.revision.calibration_revision&&zero(v.revision.active_hash);
  if(!zero(v.lookup))return false;
  return v.action==LifecycleAction::reset ||
    (!v.expected_epoch&&!v.revision.config_epoch&&!v.revision.calibration_revision&&zero(v.revision.active_hash));
}
inline bool valid(const LifecycleEvent &v){
  if(!valid(v.identity)||v.kind<LifecycleKind::time||v.kind>LifecycleKind::epoch||
     v.phase>ResetPhase::failed||v.result.code>Code::timeout)return false;
  if(v.kind==LifecycleKind::time)return !zero(v.id)&&v.received_us&&v.admitted_us>=v.received_us;
  if(v.kind!=LifecycleKind::epoch&&zero(v.id))return false;
  if(v.kind==LifecycleKind::status&&equal(v.id,v.lookup))return false;
  if(v.result.completed_us&&(!v.result.began_us||v.result.completed_us<v.result.began_us))return false;
  if(v.kind==LifecycleKind::epoch)return (v.phase==ResetPhase::complete)==bool(v.result.completed_us);
  if(v.kind==LifecycleKind::reset&&v.result.code==Code::ok)return v.result.epoch&&v.result.completed_us;
  return true;
}
constexpr size_t lifecycleSize(LifecycleKind kind){
  return kind==LifecycleKind::time?41:kind==LifecycleKind::reset?82:kind==LifecycleKind::status?107:66;
}
static_assert(sizeof(RequestId)==16 && sizeof(LifecycleRequest)<=112 && sizeof(LifecycleEvent)<=160,"bounded lifecycle values");
}
