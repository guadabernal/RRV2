#pragma once
#include "protocol/feature_wire.h"
#include "protocol/policy_options.h"
namespace protocol {
// Caller-owned fixed storage, one per network owner. Place in static storage.
// SessionPolicy itself keeps only a pointer, preserving the inert <=96 byte ABI.
class NegotiatedState {
 public:
  NegotiatedState() = default;
  NegotiatedState(const NegotiatedState&) = delete;
  NegotiatedState& operator=(const NegotiatedState&) = delete;
  bool configure(const PolicyOptions&o,CredentialHooks c,FeatureHooks f,const void*owner) {
    if(bound_||!valid(o)||o.mode==NegotiationMode::legacy||!valid(c)||!valid(f))return false;
    bound_=true;owner_=owner;
    options_=o;if(!f.lifecycle||!valid(*f.lifecycle))options_.supported&=~fleet_contract::LIFECYCLE_FEATURE;
    if(!f.path)options_.supported&=~fleet_contract::NAVIGATION_FEATURES;
    if(options_.required&~options_.supported)return false;credentials_=c;features_=f;close();return true;
  }
  bool owned_by(const void*owner)const{return owner_==owner;}
  void bind(FeatureHooks hooks){features_=hooks;if(!hooks.lifecycle||!valid(*hooks.lifecycle))options_.supported&=~fleet_contract::LIFECYCLE_FEATURE;if(!hooks.path)options_.supported&=~fleet_contract::NAVIGATION_FEATURES;}
  uint8_t version()const{return version_;}
  void close(){phase_=Phase::new_session;version_=1;identity_={};rx_present_=false;welcomed_=false;selected_={};
    deadline_=last_now_=0;latest_=0;for(auto&s:states_)s={};for(auto&s:sample_ids_)s=0;
    volatile uint8_t*p=bytes_;for(size_t i=0;i<sizeof(bytes_);++i)p[i]=0;}
  Result header_size(Bytes p,uint16_t&out)const {
    if(!valid(p)||p.size!=26||p.data[0]!='R'||p.data[1]!='R'||p.data[2]!=version_)return {Code::invalid};
    uint8_t kind=p.data[3];size_t n=fleet::get(p.data+4,2);
    if(n>4096||!fleet::get(p.data+6,8)||!fleet::get(p.data+14,4))return {Code::invalid};
    if(version_==1){if(kind!=5||(n!=37&&n!=39&&n!=50&&n!=53))return {Code::invalid};}
    else if(kind<1||kind>17)return {Code::invalid};
    out=version_==1?26:34;return {Code::ok};
  }
  Result decode(Bytes bytes,fleet_contract::Frame&out)const {
    uint16_t h=0;if(bytes.size<26||!header_size({bytes.data,26},h).ok()||!fleet_contract::decode(bytes.data,bytes.size,out,true))return {Code::invalid};return {Code::ok};
  }
  Disposition begin(const ProtocolContext&ctx){
    if(phase_!=Phase::new_session||!valid(ctx)||ctx.identity.kind!=IdentityKind::connected)return fail();
    identity_=ctx.identity.connected;last_now_=ctx.now_us;phase_=Phase::legacy;
    if(options_.mode==NegotiationMode::require_v2){
      if(ctx.now_us>UINT64_MAX-uint64_t(ctx.connect_timeout_ms)*1000)return fail();
      deadline_=ctx.now_us+uint64_t(ctx.connect_timeout_ms)*1000;
    }
    return disposition(true);
  }
  Disposition tick(const ProtocolContext&ctx){
    if(phase_==Phase::new_session)return {};
    if(phase_==Phase::closed)return disposition(false);
    if(!context(ctx))return fail();
    return disposition(phase_==Phase::legacy);
  }
  Disposition received(const ProtocolContext&ctx,const fleet_contract::Frame&frame){
    used_=0;count_=0;
    if(!context(ctx)||!ctx.authenticated||!fleet_contract::valid(frame)||frame.robot_id!=identity_.robot_id||frame.session_id!=identity_.session_id||
      frame.version!=version_||(version_==2&&frame.boot_id!=identity_.boot_id)||!credentials_.authenticate(frame))return fail();
    if(rx_present_&&!fleet::newer(frame.seq,rx_seq_))return reject(frame,fleet::EXPIRED);
    rx_present_=true;rx_seq_=frame.seq;
    if(phase_==Phase::legacy){
      if(frame.kind!=5||!frame.size)return fail();
      if(frame.payload[0]!=6){
        if(options_.mode==NegotiationMode::require_v2&&frame.payload[0]!=0&&frame.payload[0]!=2)return reject(frame,fleet::INVALID);
        if(frame.payload[0]==0)welcomed_=true;return disposition(true);
      }
      fleet_contract::Offer peer;
      if(frame.size!=53||!welcomed_||!ctx.stopped||!fleet_contract::decodeOffer(frame.payload+33,20,peer)||
         !selectOffer(options_,peer,ctx.capabilities,selected_))return reject(frame,fleet::INVALID);
      if(ctx.now_us>UINT64_MAX-uint64_t(ctx.connect_timeout_ms)*1000)return fail();
      if(options_.mode!=NegotiationMode::require_v2)deadline_=ctx.now_us+uint64_t(ctx.connect_timeout_ms)*1000;phase_=Phase::switching;
      add(ActionKind::stop);add(ActionKind::defer_start);
      ack(frame.seq,fleet::OK,1);
      auto&offer=frames_[count_];offer=base(8,2);offer.payload=bytes_+used_;offer.size=20;
      if(!fleet_contract::encodeOffer(selected_,bytes_+used_,sizeof(bytes_)-used_))return fail();used_+=20;
      actions_[count_]={ActionKind::set_version,&offer,nullptr};++count_;
      send(offer);
      return finish();
    }
    if(phase_==Phase::confirm){
      fleet_contract::Offer peer;
      if(frame.kind!=8||!fleet_contract::decodeOffer(frame.payload,frame.size,peer)||!same(peer,selected_))return fail();
      ack(frame.seq,fleet::OK,2);
      auto echo=base(8,2);echo.payload=bytes_+used_;echo.size=20;
      fleet_contract::encodeOffer(selected_,bytes_+used_,sizeof(bytes_)-used_);used_+=20;
      frames_[count_]=echo;actions_[count_]={ActionKind::set_version,&frames_[count_],nullptr};++count_;
      add(ActionKind::resume_start);phase_=Phase::finishing;return finish();
    }
    if(phase_!=Phase::active)return fail();
    // Only an explicitly selected post-startup canonical WELCOME is transport
    // keepalive. It never dispatches to an owner or emits a STOP action.
    if((selected_.supported&fleet_contract::KEEPALIVE_FEATURE) && frame.kind==fleet::COMMAND &&
       frame.size==93 && frame.payload[0]==fleet::WELCOME) {
      if(!canonicalHeartbeat(frame))return reject(frame,fleet::INVALID);
      ack(frame.seq,fleet::OK,2);return finish();
    }
    FeatureRequest request={};auto code=feature_wire::decodeRequest(frame,identity_,credentials_.authenticate,scratch_,request);
    if(code!=Code::ok)return reject(frame,code==Code::unauthorized?fleet::UNAUTHORIZED:fleet::INVALID);
    if(!permits(request))return reject(frame,fleet::INVALID);
    if(request.kind==RequestKind::motion && (request.motion.opcode==MotionOpcode::drive||request.motion.opcode==MotionOpcode::drive_speed)&&!fresh(request.motion,ctx.now_us))return reject(frame,fleet::EXPIRED);
    replies_.count=replies_.used_bytes=0;
    Result result=dispatch(request,replies_);
    if(!valid(result))return fail();
    if(!result.ok())return reject(frame,result.code==Code::unauthorized?fleet::UNAUTHORIZED:result.code==Code::stale?fleet::EXPIRED:fleet::INVALID);
    size_t total=0,n=0;
    if(replies_.count>8)return fail();
    for(size_t i=0;i<replies_.count;++i){if(!encodedSize(replies_.events[i],n)||n>4096-total)return fail();total+=n;}
    if(total!=replies_.used_bytes)return fail();
    for(size_t i=0;i<replies_.count;++i){fleet_contract::Frame out;if(!event(replies_.events[i],out).ok())return fail();send(out);}
    return finish();
  }
  Result select_version(const fleet_contract::Frame&f){
    fleet_contract::Offer o;
    if((phase_!=Phase::switching&&phase_!=Phase::finishing)||!feature_wire::identity(f,identity_)||f.kind!=8||!fleet_contract::decodeOffer(f.payload,f.size,o)||!same(o,selected_))return {Code::invalid};
    version_=2;phase_=phase_==Phase::finishing?Phase::active:Phase::confirm;return {Code::ok};
  }
  Result dispatch(const FeatureRequest&r,FeatureReplyBuffer&out){
    if(phase_!=Phase::active||!valid(r)||!permits(r))return {Code::unsupported};
    Identity id=r.kind==RequestKind::path?r.path->header.identity:r.kind==RequestKind::config?r.config.meta.identity:r.kind==RequestKind::authority?r.authority.meta.identity:r.kind==RequestKind::motion?r.motion.meta.identity:r.kind==RequestKind::lifecycle?r.lifecycle.identity:r.reservation.meta.identity;
    if(!same(id,identity_))return {Code::stale};
    if(r.kind==RequestKind::motion&&(r.motion.opcode==MotionOpcode::drive||r.motion.opcode==MotionOpcode::drive_speed)&&!fresh(r.motion,last_now_))return {Code::stale};
    if(r.kind==RequestKind::lifecycle)return features_.lifecycle&&valid(*features_.lifecycle)?features_.lifecycle->request(r.lifecycle,out):Result{Code::unsupported};
    if(r.kind==RequestKind::path)return features_.path?features_.path(*r.path,out):Result{Code::unsupported};
    if(r.kind==RequestKind::reservation)return features_.navigation(r.reservation,out);
    FeatureRequest admitted=r;admitted.selected_features=selected_.supported;
    return features_.control(admitted,out);
  }
  Result encode_event(const FeatureEvent&e,fleet_contract::Frame&out){used_=0;return event(e,out);}
  Result encode_measurement(uint8_t kind,Bytes payload,const SampleStamp&stamp,fleet_contract::Frame&out){
    if(phase_!=Phase::active||!(selected_.supported&1))return {Code::unsupported};
    if((selected_.supported&fleet_contract::LIFECYCLE_FEATURE)&&kind==fleet::STATE&&!stamp.native_epoch&&unconfigured(stamp.revision)){
      PreOriginState state={identity_,stamp.acquisition_id,stamp.acquired_us,0,{},payload};
      if(!features_.lifecycle||!valid(*features_.lifecycle)||!features_.lifecycle->pre_origin||
         !features_.lifecycle->pre_origin(state))return {Code::not_ready};
      if(stamp.acquisition_id<=sample_ids_[0])return {Code::stale};
      size_t n=0;if(!feature_wire::encodePreOriginState(state,bytes_,sizeof(bytes_),n))return {Code::invalid};
      sample_ids_[0]=stamp.acquisition_id;
      auto f=base(kind,2);f.payload=bytes_;f.size=n;out=f;return {Code::ok};
    }
    if((selected_.supported&fleet_contract::LIFECYCLE_FEATURE)&&(!features_.lifecycle||!valid(*features_.lifecycle)||!features_.lifecycle->ready(stamp)))return {Code::not_ready};
    if(!valid(stamp)||!feature_wire::measurement(kind,payload))return {Code::invalid};
    unsigned slot=kind==2?0:kind==7?4:1+payload.data[0];
    if(stamp.acquisition_id<=sample_ids_[slot])return {Code::stale};
    size_t n=0;if(!feature_wire::encodeMeasurement(kind,payload,stamp,bytes_,sizeof(bytes_),n,bool(selected_.supported&fleet_contract::LIFECYCLE_FEATURE)))return {Code::invalid};
    sample_ids_[slot]=stamp.acquisition_id;
    if(kind==2){states_[latest_++%8]=stamp;}
    auto f=base(kind,2);f.payload=bytes_;f.size=n;out=f;return {Code::ok};
  }
 private:
  enum class Phase:uint8_t{new_session,legacy,switching,confirm,finishing,active,closed};
  const void*owner_=nullptr;PolicyOptions options_;CredentialHooks credentials_={};FeatureHooks features_;
  Phase phase_=Phase::new_session;uint8_t version_=1;Identity identity_={};
  bool bound_=false,rx_present_=false,welcomed_=false;uint32_t rx_seq_=0;
  uint64_t deadline_=0,last_now_=0;fleet_contract::Offer selected_;
  SampleStamp states_[8]={};size_t latest_=0;uint64_t sample_ids_[5]={};
  feature_wire::Scratch scratch_={};FeatureReplyBuffer replies_;
  uint8_t bytes_[4096]={};size_t used_=0,count_=0;
  fleet_contract::Frame frames_[8];Action actions_[8];
  static bool same(Identity a,Identity b){return a.robot_id==b.robot_id&&a.boot_id==b.boot_id&&a.session_id==b.session_id;}
  static bool same(const fleet_contract::Offer&a,const fleet_contract::Offer&b){return a.min_version==b.min_version&&a.max_version==b.max_version&&a.supported==b.supported&&a.required==b.required;}
  bool context(const ProtocolContext&ctx){
    if(!valid(ctx)||ctx.identity.kind!=IdentityKind::connected||!same(ctx.identity.connected,identity_)||ctx.now_us<last_now_)return false;
    last_now_=ctx.now_us;
    return ((phase_!=Phase::switching&&phase_!=Phase::confirm&&phase_!=Phase::finishing)&&
      !(phase_==Phase::legacy&&options_.mode==NegotiationMode::require_v2))||ctx.now_us<deadline_;
  }
  Disposition disposition(bool legacy)const{Disposition d;d.mode=phase_==Phase::closed?Mode::closed:phase_==Phase::active?Mode::active:phase_==Phase::legacy&&options_.mode!=NegotiationMode::require_v2?Mode::legacy:Mode::negotiating;d.dispatch_legacy=legacy;return d;}
  Disposition finish(){Disposition d=disposition(false);if(!d.publish(d.mode,actions_,count_,false)){phase_=Phase::closed;return disposition(false);}return d;}
  Disposition fail(){phase_=Phase::closed;return disposition(false);}
  fleet_contract::Frame base(uint8_t kind,uint8_t version)const{fleet_contract::Frame f;f.version=version;f.kind=kind;f.robot_id=identity_.robot_id;f.session_id=identity_.session_id;f.boot_id=version==2?identity_.boot_id:0;return f;}
  void add(ActionKind kind){if(count_<8)actions_[count_++]={kind,nullptr,nullptr};}
  void send(const fleet_contract::Frame&f){if(count_>=8)return;frames_[count_]=f;actions_[count_]={ActionKind::send,&frames_[count_],nullptr};++count_;}
  void ack(uint32_t seq,uint8_t status,uint8_t version){if(used_+5>sizeof(bytes_))return;auto f=base(4,version);f.payload=bytes_+used_;f.size=5;
    fleet::put(bytes_+used_,seq,4);bytes_[used_+4]=status;used_+=5;send(f);}
  Disposition reject(const fleet_contract::Frame&f,uint8_t status){used_=0;count_=0;add(ActionKind::stop);ack(f.seq,status,version_);return finish();}
  bool permits(const FeatureRequest&r)const{
    if(r.kind==RequestKind::path){
      if(!r.path)return false;
      const auto &v=*r.path;const uint64_t bits=v.kind==16?4096:v.kind==17?128:v.subtype==2?192:64;
      return features_.path&&(selected_.supported&bits)==bits;
    }
    uint64_t bit=r.kind==RequestKind::lifecycle?fleet_contract::LIFECYCLE_FEATURE:r.kind==RequestKind::config?2:r.kind==RequestKind::authority?4:r.kind==RequestKind::reservation?128:
      r.kind==RequestKind::motion?(r.motion.opcode==MotionOpcode::welcome||r.motion.opcode==MotionOpcode::stop?0:r.motion.opcode==MotionOpcode::sensors?256:4):UINT64_MAX;
    return (selected_.supported&bit)==bit;
  }
  bool fresh(const MotionRequest&r,uint64_t now)const{
    Revision current={};
    if(!features_.read_revision(current)||!current.config_epoch||!current.calibration_revision||zero(current.active_hash)||
      current.config_epoch!=r.config_epoch||!equal(current.active_hash,r.active_hash))return false;
    for(const auto&s:states_)if(s.acquisition_id==r.observed_state_id&&s.acquired_us<=now&&now-s.acquired_us<=uint64_t(fleet::MAX_COMMAND_AGE_MS)*1000&&
      s.revision.config_epoch==r.config_epoch&&s.revision.calibration_revision==current.calibration_revision&&equal(s.revision.active_hash,r.active_hash))return true;
    return false;
  }
  Result event(const FeatureEvent&e,fleet_contract::Frame&out){
    if(phase_!=Phase::active)return {Code::not_ready};
    if(e.kind==FeatureKind::pre_origin_state)return {Code::unsupported};
    if(e.kind==FeatureKind::sample&&((selected_.supported&fleet_contract::LIFECYCLE_FEATURE)||e.sample.stamp.native_epoch.present))return {Code::unsupported};
    Identity id={};uint64_t bit=0;
    switch(e.kind){case FeatureKind::path:if(!e.path)return {Code::invalid};id=e.path->header.identity;bit=e.path->kind==16?4096:e.path->kind==17?128:64;break;
      case FeatureKind::replay_observation:id=e.replay_observation.delivery;bit=fleet_contract::REPLAY_FEATURE;break;
      case FeatureKind::replay_gap:id=e.replay_gap.delivery;bit=fleet_contract::REPLAY_FEATURE;break;case FeatureKind::lifecycle:id=e.lifecycle.identity;bit=fleet_contract::LIFECYCLE_FEATURE;break;case FeatureKind::command:id=e.command.meta.identity;break;case FeatureKind::config:id=e.config.meta.identity;bit=2;break;
      case FeatureKind::reservation:id=e.reservation.meta.identity;bit=128;break;case FeatureKind::diagnostic:
        if(e.diagnostic.identity.kind!=IdentityKind::connected)return {Code::invalid};id=e.diagnostic.identity.connected;bit=8;break;
      case FeatureKind::sample:if(e.sample.stamp.identity.kind!=IdentityKind::connected)return {Code::invalid};id=e.sample.stamp.identity.connected;bit=1;break;default:return {Code::invalid};}
    if(!same(id,identity_))return {Code::stale};if((selected_.supported&bit)!=bit)return {Code::unsupported};
    uint8_t kind=0;size_t n=0;if(!feature_wire::encodeEvent(e,kind,bytes_+used_,sizeof(bytes_)-used_,n))return {Code::invalid};
    auto f=base(kind,2);f.payload=bytes_+used_;f.size=n;used_+=n;out=f;return {Code::ok};
  }
};
} // namespace protocol
