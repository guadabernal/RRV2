#pragma once
#define SessionPolicy LegacyPolicy
#include "REAL_SESSION_HEADER"
#undef SessionPolicy
#include <string>
#include <vector>
namespace fake {
extern std::string mode;
extern std::vector<std::string> trace;
extern bool failEncode, failSelect, badCapacity, missingStamp;
extern protocol::ProtocolContext lastContext;
extern uint8_t producer[100];
extern protocol::FeatureHooks bound;
}
namespace protocol {
#ifdef TEST_DEFAULT_POLICY
using SessionPolicy = LegacyPolicy;
#else
class SessionPolicy : public LegacyPolicy {
  uint8_t selected = 1;
  Mode lifecycle = Mode::legacy;
  uint64_t beganAt = 0;
  CredentialHooks credentials;
  FeatureReplyBuffer output;
  fleet_contract::Frame frames[8];
  uint8_t measurementBytes[4096], resultBytes[8][5], offerBytes[20];
  fleet_contract::Frame offer;
 public:
  explicit SessionPolicy(CredentialHooks h):LegacyPolicy(h),credentials(h) {}
  bool bind_features(const FeatureHooks &h) { fake::bound=h; return LegacyPolicy::bind_features(h); }
  uint8_t version() const { return selected; }
  size_t receive_capacity() const { return fake::badCapacity ? 5000 : selected == 1 ? 76 : 4130; }
  Result header_size(Bytes bytes, uint16_t &out) const {
    if (selected == 1) return LegacyPolicy::header_size(bytes,out);
    if (bytes.size != 26 || bytes.data[2] != selected || bytes.data[0]!='R' || bytes.data[1]!='R') return {Code::invalid};
    out=34; return {Code::ok};
  }
  Result decode(Bytes bytes,fleet_contract::Frame &out) const {
    if (selected == 1) return LegacyPolicy::decode(bytes,out);
    if (bytes.data[2]!=selected || !fleet_contract::decode(bytes.data,bytes.size,out,true)) return {Code::invalid};
    return {Code::ok};
  }
  Result encode(const fleet_contract::Frame &frame,uint8_t *out,size_t capacity,size_t &written) const {
    if (fake::failEncode) return {Code::failed};
    if (selected==1) return LegacyPolicy::encode(frame,out,capacity,written);
    return {frame.version==selected && fleet_contract::encode(frame,out,capacity,written) ? Code::ok : Code::invalid};
  }
  bool authenticate(const fleet_contract::Frame &f) const { return credentials.authenticate(f); }
  Disposition begin(const ProtocolContext &ctx) { fake::lastContext=ctx; beganAt=ctx.now_us; fake::trace.push_back("begin"); return {}; }
  Disposition tick(const ProtocolContext &ctx) {
    fake::lastContext=ctx;
    if (fake::mode=="tick-upgrade" || fake::mode=="bare-upgrade") return upgrade(ctx);
    Disposition d;d.mode=lifecycle;
    if (fake::mode=="hold" && ctx.now_us-beganAt>uint64_t(ctx.connect_timeout_ms)*1000) d.mode=Mode::closed;
    if (fake::mode=="pending-timeout" && ctx.now_us-beganAt>100000) d.mode=Mode::closed;
    return d; // dispatch_legacy=true must not resume a batch across a drain
  }
  Disposition upgrade(const ProtocolContext &ctx) {
    fake::lastContext=ctx; lifecycle=Mode::negotiating;
    Disposition result;
    fleet_contract::Offer value; value.min_version=value.max_version=2;
    assert(fleet_contract::encodeOffer(value,offerBytes,sizeof(offerBytes)));
    offer=frame(8,offerBytes,20); offer.version=2; offer.boot_id=ctx.identity.connected.boot_id;
    fake::producer[0]='A'; fake::producer[1]='B';
    frames[0]=frame(fleet::LOG,fake::producer,2);
    frames[1]=frame(fleet::LOG,fake::producer+1,1);
    Action a[]={{ActionKind::defer_start,nullptr,nullptr},{ActionKind::send,&frames[0],nullptr},
      {ActionKind::send,&frames[1],nullptr},{ActionKind::set_version,&offer,nullptr},{ActionKind::resume_start,nullptr,nullptr}};
    if(fake::mode=="bare-upgrade") assert(result.publish(Mode::negotiating,a+3,2,false));
    else assert(result.publish(Mode::negotiating,a,5,false));
    fake::mode="active";
    return result;
  }
  Result select_version(const fleet_contract::Frame &) {
    fake::trace.push_back("select"); if (fake::failSelect) return {Code::failed};
    selected=2; lifecycle=Mode::active; return {Code::ok};
  }
  Result dispatch(const FeatureRequest &request,FeatureReplyBuffer &reply) {
    if (selected!=2 || !valid(request)) return {Code::unsupported};
    return request.kind==RequestKind::reservation ? fake::bound.navigation(request.reservation,reply) : fake::bound.control(request,reply);
  }
  fleet_contract::Frame frame(uint8_t kind,const uint8_t *bytes,size_t length) const {
    fleet_contract::Frame f; f.version=selected; f.kind=kind;
    const auto id=fake::lastContext.identity.connected;
    f.robot_id=id.robot_id; f.session_id=id.session_id; f.boot_id=selected==1 ? 0 : id.boot_id;
    f.payload=bytes; f.size=length; return f;
  }
  Disposition received(const ProtocolContext &ctx,const fleet_contract::Frame &f) {
    fake::lastContext=ctx; fake::trace.push_back(ctx.stopped ? "receive-stopped" : "receive-moving");
    Revision revision={}; assert(fake::bound.read_revision(revision) && revision.config_epoch==7);
    if (fake::mode=="hold") {
      lifecycle=Mode::negotiating;Disposition d;Action a={ActionKind::defer_start,nullptr,nullptr};
      assert(d.publish(lifecycle,&a,1,false));return d;
    }
    if (fake::mode=="deliver") {
      static FeatureEvent e; e={};e.kind=FeatureKind::reservation;
      e.reservation.meta={ctx.identity.connected,f.seq};e.reservation.action=ReservationAction::request;
      e.reservation.coordinator_epoch=1;e.reservation.owner_id=2;
      memcpy(fake::producer,"path",4);e.reservation.path_id={reinterpret_cast<char*>(fake::producer),4};
      frames[0]=frame(fleet::LOG,reinterpret_cast<const uint8_t*>("before"),6);
      Action a[]={{ActionKind::send,&frames[0],nullptr},{ActionKind::deliver,nullptr,&e},{ActionKind::resume_start,nullptr,nullptr}};
      Disposition d; assert(d.publish(Mode::active,a,3,false));return d;
    }
    if (fake::mode=="close-action") {
      Action a[]={{ActionKind::close,nullptr,nullptr},{ActionKind::resume_start,nullptr,nullptr}};
      Disposition d;assert(d.publish(Mode::closed,a,2,false));return d;
    }
    if (fake::mode=="suppress") { Disposition d; d.dispatch_legacy=false; return d; }
    if (fake::mode=="upgrade" && f.payload[0]==fleet::WELCOME) return upgrade(ctx);
    if (selected==1) return {};
    FeatureRequest request={}; const RequestMeta meta={ctx.identity.connected,f.seq};
    if (f.kind==9) { request.kind=RequestKind::config; request.config={}; request.config.meta=meta;
      request.config.action=ConfigAction::abort; request.config.transaction_id=42; }
    else if (f.kind==10) { request.kind=RequestKind::authority; request.authority={}; request.authority.meta=meta;
      request.authority.action=AuthorityAction::acquire; request.authority.owner_id=8; request.authority.config_epoch=7; }
    else if (f.kind==12) { request.kind=RequestKind::reservation; request.reservation={}; request.reservation.meta=meta;
      request.reservation.action=ReservationAction::request; request.reservation.coordinator_epoch=9;
      request.reservation.owner_id=8; request.reservation.path_id={"path",4}; }
    else { request.kind=RequestKind::motion; request.motion={}; request.motion.meta=meta; request.motion.opcode=MotionOpcode::stop; }
    output={}; assert(dispatch(request,output).ok());
    Disposition result; Action actions[8];
    for (size_t i=0;i<output.count;++i) {
      assert(encode_event(output.events[i],frames[i]).ok());
      actions[i]={ActionKind::send,&frames[i],nullptr};
    }
    assert(result.publish(Mode::active,actions,output.count,false)); return result;
  }
  Result encode_event(const FeatureEvent &e,fleet_contract::Frame &out) {
    if (selected!=2) return {Code::unsupported};
    if(e.kind==FeatureKind::reservation) { out=frame(12,reinterpret_cast<const uint8_t *>(e.reservation.path_id.data),e.reservation.path_id.size); }
    else { const auto &meta=e.kind==FeatureKind::config ? e.config.meta : e.command.meta;
      fleet::put(resultBytes[0],meta.command_seq,4); resultBytes[0][4]=0;
      out=frame(fleet::ACK,resultBytes[0],5); }
    return {Code::ok};
  }
  Result encode_measurement(uint8_t kind,Bytes bytes,const SampleStamp &stamp,fleet_contract::Frame &out) {
    assert(selected==2 && valid(stamp));
    fleet::put(measurementBytes,stamp.acquisition_id,8); fleet::put(measurementBytes+8,stamp.acquired_us,8);
    fleet::put(measurementBytes+16,stamp.revision.config_epoch,4); fleet::put(measurementBytes+20,stamp.revision.calibration_revision,4);
    memcpy(measurementBytes+24,stamp.revision.active_hash.bytes,32); memcpy(measurementBytes+56,bytes.data,bytes.size);
    out=frame(kind,measurementBytes,bytes.size+56); return {Code::ok};
  }
  void close() { selected=1; lifecycle=Mode::legacy; fake::trace.push_back("policy-close"); }
};
#endif
}
