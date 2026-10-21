#include "sensors/retention_fence.h"
#pragma once
#include "protocol/features.h"
#include "sensors/capture.h"
namespace control { namespace lifecycle {
using namespace protocol;
inline bool revisionEqual(const Revision &a,const Revision &b){
  return a.config_epoch==b.config_epoch&&a.calibration_revision==b.calibration_revision&&equal(a.active_hash,b.active_hash);
}
class Owner {
 private:
  struct Operation {LifecycleRequest request={};ResetEvidence result={};bool present=false;};
  Operation recent_[8];
  size_t next_=0;
  int pending_=-1, replyIndex_=-1;
  ResetEvidence current_={Code::not_ready,0,0,0,{}};
  ResetPhase phase_=ResetPhase::failed;
  ResetBarrier barrier_={};
  Identity session_={};
  uint64_t connection_=0;
  bool dirty_=false, known_=false, admitted_=false, reply_=false;
  Result (*reset_)(const Revision &)=nullptr;
  static bool same(Identity a,Identity b){return a.robot_id==b.robot_id&&a.boot_id==b.boot_id&&a.session_id==b.session_id;}
  int find(const RequestId &id)const{for(unsigned i=0;i<8;++i)if(recent_[i].present&&equal(recent_[i].request.id,id))return int(i);return -1;}
  int remember(const LifecycleRequest &request,const ResetEvidence &result){
    for(unsigned i=0;i<8;++i){
      const int slot=int(next_);next_=(next_+1)%8;
      if(slot==pending_||slot==replyIndex_)continue;
      recent_[slot].present=true;recent_[slot].request=request;recent_[slot].result=result;return slot;
    }
    return -1;
  }
  void terminal(Code code){
    if(pending_>=0){recent_[pending_].result=current_;recent_[pending_].result.code=code;reply_=true;replyIndex_=pending_;}
    pending_=-1;
  }
 public:
  void bind(Result (*reset)(const Revision &)){reset_=reset;}
  bool bound()const{return reset_!=nullptr;}
  uint64_t epoch()const{return current_.epoch;}
  uint64_t cutoff()const{return current_.completed_us;}
  bool canBegin()const{return current_.epoch<UINT64_MAX;}
  void session(Identity id,uint64_t connection=0){
    if(!same(id,session_)||(connection&&connection!=connection_)){session_=id;known_=admitted_=false;}
    if(connection)connection_=connection;
  }
  bool ready(const SampleStamp &stamp)const{
    return known_&&admitted_&&phase_==ResetPhase::complete&&stamp.native_epoch==current_.epoch&&stamp.acquired_us>current_.completed_us;
  }
  bool preOrigin()const{
    return bound()&&!current_.epoch&&phase_==ResetPhase::failed&&current_.code==Code::not_ready&&
      !current_.began_us&&!current_.completed_us&&unconfigured(current_.revision);
  }
  bool readyPreOrigin(const PreOriginState &state)const{
    return valid(state)&&same(state.identity,session_)&&preOriginAdmitted();
  }
  bool preOriginAdmitted()const{return known_&&admitted_&&preOrigin();}
  bool capture(uint64_t &epoch,uint64_t &cutoff)const{
    if(phase_!=ResetPhase::complete)return false;
    epoch=current_.epoch;cutoff=current_.completed_us;return epoch!=0;
  }
  void began(const ResetBarrier &barrier,uint64_t at){
    if(!bound())return;
    if(phase_==ResetPhase::pending)failed(Code::stale);
    barrier_=barrier;current_={Code::busy,current_.epoch+1,at,0,barrier.old_revision};
    phase_=ResetPhase::pending;admitted_=false;dirty_=true;
  }
  void failed(Code code=Code::failed){
    if(!bound())return;
    sensors::capture::retire();sensors::retention::retire();admitted_=false;
    current_.code=code;current_.completed_us=0;phase_=ResetPhase::failed;dirty_=true;terminal(code);
  }
  void configuration(const Revision &revision){
    if(bound()&&!revisionEqual(current_.revision,revision))failed(Code::stale);
  }
  void completed(const ResetBarrier &barrier,const Revision &revision,uint64_t at){
    if(!bound())return;
    if(phase_!=ResetPhase::pending||barrier.id!=barrier_.id||!at||at<current_.began_us){failed();return;}
    sensors::capture::retire();sensors::retention::retire();
    current_.code=Code::ok;current_.completed_us=at;current_.revision=revision;
    phase_=ResetPhase::complete;admitted_=false;dirty_=true;terminal(Code::ok);
  }
  Result request(const LifecycleRequest &request,uint64_t at,FeatureReplyBuffer &out){
    if(!bound()||!valid(request)||!at)return {Code::not_ready};
    session(request.identity);
    FeatureEvent e={};e.kind=FeatureKind::lifecycle;auto &v=e.lifecycle;
    v.identity=request.identity;v.id=request.id;v.current_epoch=current_.epoch;v.phase=phase_;
    if(request.action==LifecycleAction::time){
      v.kind=LifecycleKind::time;v.received_us=v.admitted_us=at;
    }else if(request.action==LifecycleAction::status){
      v.kind=LifecycleKind::status;v.lookup=request.lookup;
      const int old=find(request.lookup);
      v.result=zero(request.lookup)?current_:old>=0?recent_[old].result:ResetEvidence{Code::not_ready,0,0,0,{}};
    }else{
      v.kind=LifecycleKind::reset;
      int old=find(request.id);
      if(old>=0){
        const auto &saved=recent_[old];
        v.result=saved.result;
        if(saved.request.expected_epoch!=request.expected_epoch||!revisionEqual(saved.request.revision,request.revision))v.result.code=Code::conflict;
      }else if(phase_==ResetPhase::pending||reply_){
        v.result={Code::busy,current_.epoch,0,0,current_.revision};
        remember(request,v.result);
      }else if(request.expected_epoch!=current_.epoch||!revisionEqual(request.revision,current_.revision)){
        v.result={Code::stale,current_.epoch,0,0,current_.revision};
        remember(request,v.result);
      }else{
        const auto result=reset_(request.revision);
        if(result.ok()&&phase_==ResetPhase::pending){
          pending_=remember(request,current_);v.result=current_;
        }else{
          v.result={result.ok()?Code::failed:result.code,current_.epoch,0,0,current_.revision};
          remember(request,v.result);
        }
      }
    }
    return {out.publish(&e,1)?Code::ok:Code::full};
  }
  bool next(Identity id,FeatureEvent &out){
    if(!bound()||!valid(id))return false;session(id);
    FeatureEvent e={};e.kind=FeatureKind::lifecycle;auto &v=e.lifecycle;
    v.identity=id;v.current_epoch=current_.epoch;v.phase=phase_;v.result=current_;
    if(dirty_)v.kind=LifecycleKind::epoch;
    else if(reply_){
      v.kind=LifecycleKind::reset;
      const auto &op=recent_[replyIndex_];v.id=op.request.id;v.result=op.result;
    }else return false;
    out=e;return true;
  }
  void admitted(const LifecycleEvent &v){
    session(v.identity);
    if(v.kind==LifecycleKind::status){known_=true;}
    if((v.kind==LifecycleKind::status||v.kind==LifecycleKind::epoch)&&
       v.current_epoch==current_.epoch&&v.phase==phase_){
      if(v.kind==LifecycleKind::epoch)dirty_=false;
      admitted_=phase_==ResetPhase::complete;
      if(v.kind==LifecycleKind::status&&zero(v.lookup)&&preOrigin()&&v.result.code==Code::not_ready&&
         !v.result.epoch&&!v.result.began_us&&!v.result.completed_us&&unconfigured(v.result.revision))admitted_=true;
    }
    if(v.kind==LifecycleKind::reset&&replyIndex_>=0&&equal(v.id,recent_[replyIndex_].request.id)&&v.result.code==recent_[replyIndex_].result.code){reply_=false;replyIndex_=-1;}
  }
};
static_assert(sizeof(Owner)<=1728,"eight bounded native lifecycle results");
inline Owner &owner(){static Owner value;return value;}
} }
