#include "protocol/features.h"
#include <assert.h>
#include <stdlib.h>
#include <stdio.h>
#include <type_traits>

// Abort even during static initialization if the values/hooks allocate C++ storage.
void *operator new(size_t) { abort(); }
void *operator new[](size_t) { abort(); }
void operator delete(void *) noexcept {}
void operator delete[](void *) noexcept {}
using namespace protocol;
static_assert(std::is_trivially_copyable<FeatureEvent>::value, "caller-owned values");
static_assert(sizeof(FeatureEvent) <= 256, "no embedded payload array");
static_assert(sizeof(FeatureReplyBuffer) <= 2200, "bounded caller-owned storage");
static_assert(sizeof(Disposition) <= 256, "small borrowed action records");

RequestMeta meta() { return {{UINT64_MAX, uint64_t(1) << 63, UINT32_MAX}, UINT32_MAX}; }
Revision revision() { Revision v = {7, 9, {}}; memset(v.active_hash.bytes, 'h', 32); return v; }
Stamp stamp(Id stream) {
  Stamp v = {}; v.identity.kind = IdentityKind::connected; v.identity.connected = meta().identity;
  v.stream = stream; v.acquisition_id = UINT64_MAX; v.acquired_us = {true, (uint64_t(1)<<63)+3};
  v.serialized_ms = UINT32_MAX; v.revision = {true, revision()}; return v;
}
FeatureEvent ack() { FeatureEvent v = {}; v.kind = FeatureKind::command; v.command = {meta(),255}; return v; }

void commonValues() {
  assert(valid(meta()) && valid(stamp({"state",5})));
  assert(!valid(Identity{0,1,1}) && !valid(Identity{1,0,1}) && !valid(Identity{1,1,0}));
  assert(!valid(LegacyIdentity{0,1}) && !valid(BootIdentity{0,1}));
  Stamp s = stamp({"state",5}); s.acquisition_id = 0; assert(!valid(s));
  s.identity.kind = IdentityKind::legacy; s.identity.legacy = {1,2}; assert(valid(s));
  s.identity.kind = IdentityKind::boot; s.identity.boot = {1,2}; assert(!valid(s));
  assert(!valid(Id{"",0}) && !valid(Id{"x",65}) && !valid(Id{"\x80",1}));
  assert(!valid(Bytes{nullptr,1}));
  assert(!valid(Pose2{INFINITY,0,0}) && !valid(Velocity{0,NAN}));
  assert(valid(Submit{true,UINT32_MAX,UINT32_MAX,{false,Code::invalid}}));
  assert(!valid(Submit{false,0,0,{true,Code::ok}}));
  assert(!valid(Result{Code(255)}));
  assert(valid(Result{Code::failed, {"redacted",8}}));
  assert(valid(Text{"\xc2\xa2\xe2\x82\xac\xf0\x90\x8d\x88",9}));
  assert(!valid(Text{"\xc0\x80",2}) && !valid(Text{"\xed\xa0\x80",3}));
  assert(!valid(Text{"\xf4\x90\x80\x80",4}) && !valid(Text{"\xe2\x82",2}));
  assert(!valid(Text{nullptr,1}) && !valid(Text{"x",257}));
  assert(!valid(Result{Code::ok, {"unexpected detail",17}}));
  static char fullText[256] = {}; assert(valid(Text{fullText,256}));
}

void requests() {
  static uint8_t data[4052] = {};
  ConfigRequest c = {}; c.meta = meta(); c.transaction_id = 1;
  c.action = ConfigAction::begin; c.total_bytes = 65536; c.schema_version = 1; assert(valid(c));
  c.total_bytes = 65537; assert(!valid(c)); c.total_bytes = 0; assert(!valid(c));
  c.total_bytes = 1; c.offset = 1; assert(!valid(c)); c.offset = 0;
  c.data = {data,1}; assert(!valid(c)); c.data = {nullptr,0};
  c.schema_version = 2; assert(!valid(c)); c.schema_version = 0; c.total_bytes = 0;
  c.action = ConfigAction::chunk; c.data = {data,4051}; assert(valid(c));
  c.data.size = 4052; assert(!valid(c)); c.data.size = 1; c.offset = 65535; assert(valid(c));
  c.offset = 65536; assert(!valid(c)); c.offset = UINT32_MAX; assert(!valid(c));
  c.offset = 0; c.data.size = 0; assert(!valid(c)); c.data.size = 1;
  c.hash.bytes[0] = 1; assert(!valid(c)); c.hash.bytes[0] = 0;
  c.action = ConfigAction::commit; c.data.size = 0; c.hash.bytes[0] = 1; assert(valid(c));
  c.action = ConfigAction::abort; assert(!valid(c)); c.hash.bytes[0] = 0; assert(valid(c));
  c.transaction_id = 0; assert(!valid(c)); c.transaction_id = 1; c.action = ConfigAction(255); assert(!valid(c));
  AuthorityRequest a = {meta(),AuthorityAction::acquire,1,0,1,65535,{}}; assert(valid(a));
  a.authority_epoch = 1; assert(!valid(a)); a.action = AuthorityAction::renew; assert(valid(a));
  a.action = AuthorityAction::release; assert(valid(a)); a.config_epoch = 0; assert(!valid(a));
  a.config_epoch = 1; a.owner_id = 0; assert(!valid(a)); a.owner_id = 1;
  a.action = AuthorityAction(255); assert(!valid(a));
  MotionRequest m = {}; m.meta = meta(); m.opcode = MotionOpcode::drive; m.left=-128; m.right=127; m.lease_ms=350; assert(valid(m));
  m.left=-129; assert(!valid(m)); m.left=0; m.right=128; assert(!valid(m));
  m.opcode=MotionOpcode::drive_speed; m.left=-32768; m.right=32767; assert(valid(m));
  m.right=32768; assert(!valid(m)); m.left=m.right=0; m.demand=true; assert(!valid(m));
  m.opcode=MotionOpcode::sensors; assert(valid(m)); m.left=1; assert(!valid(m)); m.left=0; m.demand=false;
  m.opcode=MotionOpcode::stop; assert(!valid(m)); m.lease_ms=0; assert(valid(m));
  m.opcode=MotionOpcode::welcome; assert(valid(m)); m.opcode=MotionOpcode(255); assert(!valid(m));
  Id zones[] = {{"a",1},{"b",1}};
  WireReservation r = {meta(),ReservationAction::request,1,0,2,0,{"path",4},zones,2}; assert(valid(r));
  FeatureEvent e = {}; e.kind = FeatureKind::reservation; e.reservation = r; size_t size=0;
  assert(encodedSize(e,size) && size==81);
  zones[1] = zones[0]; assert(!valid(r)); zones[1]={"b",1};
  r.zone_count=17; assert(!valid(r)); r.zone_count=2; r.grant_id=1; assert(!valid(r));
  r.action=ReservationAction::grant; assert(valid(r)); r.action=ReservationAction::release; assert(valid(r));
  r.action=ReservationAction::deny; assert(!valid(r)); r.grant_id=0; r.zone_count=0; assert(valid(r));
  r.expires_us=1; assert(!valid(r)); r.expires_us=0; r.coordinator_epoch=0; assert(!valid(r));
  FeatureRequest request = {}; assert(!valid(request)); request.kind = RequestKind(255); assert(!valid(request));
}

void samplesAndDiagnostics() {
  static uint8_t payload[4097] = {};
  const char *labels[] = {"tof:0","tof:1","tof:2"};
  for (uint8_t i=0;i<3;++i) {
    payload[0] = i;
    Sample s = {stamp({labels[i],5}),i,SampleKind::tof,{payload,64}}; assert(valid(s));
    assert(s.stamp.acquisition_id==UINT64_MAX && s.stamp.acquired_us.value==(uint64_t(1)<<63)+3);
    payload[0]=(i+1)%3; assert(!valid(s)); payload[0]=i;
    s.sensor_id=(i+1)%3; assert(!valid(s)); s.sensor_id=i; s.stamp.stream={"tof",3}; assert(!valid(s));
  }
  Sample s = {stamp({"state",5}),0,SampleKind::state,{payload,20}}; assert(valid(s));
  s.payload.size=19; assert(!valid(s)); s.payload.size=20; s.sensor_id=1; assert(!valid(s)); s.sensor_id=0;
  s.kind=SampleKind::imu; s.stamp.stream={"imu",3}; s.payload.size=45; assert(valid(s));
  s.payload.size=44; assert(!valid(s)); s.kind=SampleKind(255); assert(!valid(s));
  SampleStamp sampleStamp = {UINT64_MAX,0,revision()}; assert(valid(sampleStamp));
  StateSample state={};state.encoder_left=INT32_MIN;state.encoder_right=INT32_MAX;
  state.pwm_left=-100;state.pwm_right=100;state.stamp=sampleStamp;assert(valid(state));
  sampleStamp.acquisition_id=0; assert(!valid(sampleStamp));
  Event e = {}; e.identity.kind=IdentityKind::boot; e.identity.boot={1,2}; e.event_id=1; e.source=3; e.sdk_code=INT32_MIN; assert(valid(e));
  FeatureEvent event = {}; event.kind=FeatureKind::diagnostic; event.diagnostic=e;
  size_t size=12345; assert(!encodedSize(event,size) && size==12345);
  e.identity.kind=IdentityKind::connected; e.identity.connected=meta().identity;
  Metric metrics[]={{16,3},{11,UINT64_MAX},{12,UINT64_MAX},{13,UINT64_MAX},{14,1},{15,1}};
  e.metrics=metrics; e.metric_count=1; event.diagnostic=e; assert(encodedSize(event,size) && size==73);
  e.metric_count=6; e.category=5; e.reason=9; event.diagnostic=e;
  assert(encodedSize(event,size) && size==123 && event.diagnostic.metrics[1].bits==UINT64_MAX);
  e.metric_count=5; event.diagnostic=e; size=999; assert(!encodedSize(event,size) && size==999);
  e.metric_count=6; metrics[1].id=16; assert(!valid(e)); metrics[1].id=11;
  e.source=2; assert(!valid(e)); e.source=3; e.category=8; assert(!valid(e)); e.category=0;
  e.metric_count=17; assert(!valid(e)); e.metric_count=0; e.metrics=nullptr; assert(valid(e));
  e.identity.kind=IdentityKind::legacy; e.identity.legacy={1,2}; assert(!valid(e));
}

void boundedPublication() {
  FeatureReplyBuffer buffer; FeatureEvent events[9]; for (auto &e:events) e=ack();
  assert(buffer.publish(events,8) && buffer.count==8 && buffer.used_bytes==312);
  unsigned char before[sizeof(buffer)]; memcpy(before,&buffer,sizeof(buffer));
  assert(!buffer.publish(events,9) && memcmp(before,&buffer,sizeof(buffer))==0);
  events[3].kind=FeatureKind(255);
  assert(!buffer.publish(events,8) && memcmp(before,&buffer,sizeof(buffer))==0);
  assert(!buffer.publish(nullptr,1) && memcmp(before,&buffer,sizeof(buffer))==0);
  static uint8_t payload[4041] = {};
  FeatureEvent large = {}; large.kind=FeatureKind::sample;
  large.sample = {stamp({"tof:0",5}),0,SampleKind::tof,{payload,4006}};
  assert(buffer.publish(&large,1) && buffer.count==1 && buffer.used_bytes==4096);
  memcpy(before,&buffer,sizeof(buffer));
  large.sample.payload.size=4007;
  assert(!buffer.publish(&large,1) && memcmp(before,&buffer,sizeof(buffer))==0);
  large.sample.payload.size=4041; size_t size=888;
  assert(!encodedSize(large,size) && size==888);
  large.sample.payload.size=20; large.sample.stamp.acquired_us.present=false;
  assert(!buffer.publish(&large,1) && memcmp(before,&buffer,sizeof(buffer))==0);
  FeatureEvent config = {}; config.kind=FeatureKind::config; config.config={meta(),1,0,revision(),revision().active_hash};
  assert(encodedSize(config,size) && size==116);
  config.config.revision.config_epoch=0; assert(!encodedSize(config,size));
  config.config.revision.config_epoch=1; memset(config.config.revision.active_hash.bytes,0,32); memset(config.config.requested_hash.bytes,0,32); assert(!encodedSize(config,size));
  config.config.result=8; assert(encodedSize(config,size)); config.config.result=9; assert(!encodedSize(config,size));
  // Aliased publication is well-defined and needs no scratch event array.
  assert(buffer.publish(events,2)); assert(buffer.publish(buffer.events+1,1));
  assert(buffer.count==1 && buffer.used_bytes==39 && buffer.events[0].command.result==255);
  assert(buffer.publish(nullptr,0) && buffer.count==0 && buffer.used_bytes==0);
}

void dispositionsAndHooks() {
  static uint8_t payload[4071] = {};
  fleet_contract::Frame frame; frame.kind=5; frame.robot_id=1; frame.session_id=1; frame.payload=payload; frame.size=4070;
  Action action = {ActionKind::send,&frame,nullptr}; Disposition d;
  assert(d.count==0 && d.dispatch_legacy && d.mode==Mode::legacy);
  assert(d.publish(Mode::negotiating,&action,1,false) && d.used_bytes==4096 && !d.dispatch_legacy);
  unsigned char before[sizeof(d)]; memcpy(before,&d,sizeof(d)); frame.size=4071;
  assert(!d.publish(Mode::active,&action,1,true) && memcmp(before,&d,sizeof(d))==0);
  frame.version=2; frame.boot_id=1; frame.size=4062; assert(d.publish(Mode::active,&action,1,true) && d.used_bytes==4096);
  memcpy(before,&d,sizeof(d)); frame.size=4063; assert(!d.publish(Mode::active,&action,1,true) && memcmp(before,&d,sizeof(d))==0);
  frame.version=1; frame.boot_id=0; frame.size=4070; action.kind=ActionKind::stop;
  assert(!d.publish(Mode::active,&action,1,true) && memcmp(before,&d,sizeof(d))==0);
  Action many[9] = {}; for (auto &a:many) a={ActionKind::stop,nullptr,nullptr};
  assert(!d.publish(Mode::active,many,9,true) && memcmp(before,&d,sizeof(d))==0);
  assert(!d.publish(Mode(255),nullptr,0,true) && memcmp(before,&d,sizeof(d))==0);
  uint8_t offer[20]; fleet_contract::Offer o; o.min_version=1; o.max_version=2;
  assert(fleet_contract::encodeOffer(o,offer,sizeof(offer)));
  frame.version=2; frame.kind=8; frame.boot_id=2; frame.payload=offer; frame.size=sizeof(offer);
  action={ActionKind::set_version,&frame,nullptr}; size_t size=777;
  assert(!encodedSize(action,size) && size==777);
  o.min_version=2; assert(fleet_contract::encodeOffer(o,offer,sizeof(offer)));
  assert(encodedSize(action,size) && size==54);
  assert(d.publish(Mode::active,&action,1,false) && d.used_bytes==54);
  FeatureEvent reply=ack(); action={ActionKind::deliver,nullptr,&reply};
  assert(encodedSize(action,size) && size==39);
  action.frame=&frame; assert(!encodedSize(action,size));
  FeatureHooks hooks; assert(valid(hooks)); FeatureReplyBuffer buffer;
  assert(buffer.publish(&reply,1)); unsigned char previous[sizeof(buffer)]; memcpy(previous,&buffer,sizeof(buffer));
  FeatureRequest request={}; WireReservation reservation={};
  assert(hooks.control(request,buffer).code==Code::unsupported && memcmp(previous,&buffer,sizeof(buffer))==0);
  assert(hooks.navigation(reservation,buffer).code==Code::unsupported && memcmp(previous,&buffer,sizeof(buffer))==0);
  assert(hooks.received(reply).code==Code::unsupported);
  StateSample state={}; state.encoder_left=123; assert(hooks.capture_state(state).code==Code::unsupported && state.encoder_left==123);
  Revision rev=revision(); assert(!hooks.read_revision(rev) && rev.config_epoch==7);
  SampleStamp stampValue={123,456,revision()}; assert(!hooks.sample_stamp(3,0,1,stampValue) && stampValue.acquisition_id==123);
  hooks.control=nullptr; assert(!valid(hooks));
}
int main(int argc, char **argv) {
  if (argc==11 && strcmp(argv[1],"covariance")==0) {
    Estimate e={}; e.stamp=stamp({"state",5});
    for (int i=0;i<9;++i) e.covariance[i]=strtod(argv[i+2],nullptr);
    printf("%d\n", int(valid(e))); return 0;
  }
  assert(argc==1);
  commonValues(); requests(); samplesAndDiagnostics(); boundedPublication(); dispositionsAndHooks();
}
