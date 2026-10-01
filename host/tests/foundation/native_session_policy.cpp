#include "protocol/session.h"
#include <assert.h>
#include <stdlib.h>
#include <stdio.h>
#include <type_traits>
#include <new>
#include <initializer_list>

// Even static initialization and repeated admission must remain allocation-free.
void *operator new(size_t) { abort(); }
void *operator new[](size_t) { abort(); }
void operator delete(void *) noexcept {}
void operator delete[](void *) noexcept {}
using namespace protocol;
static_assert(sizeof(OwnedDisposition) <= 9216, "static native action budget");
static_assert(sizeof(OwnedReplies) <= 8704, "static native reply budget");
static_assert(sizeof(SessionPolicy) <= 96, "policy holds callbacks, not secret bytes");
static_assert(sizeof(ProtocolContext) <= 168, "small detached policy context");
static_assert(!std::is_copy_constructible<OwnedReplies>::value, "self pointers cannot copy");
static_assert(!std::is_move_constructible<OwnedReplies>::value, "self pointers cannot move");
static_assert(!std::is_copy_assignable<OwnedDisposition>::value, "self pointers cannot assign");
static_assert(!std::is_move_assignable<OwnedDisposition>::value, "self pointers cannot move assign");
static_assert(kLegacyReceiveCapacity == 76 && kMaximumReceiveCapacity == 4130, "RX budgets");
static OwnedDisposition actions;
static OwnedReplies replies;
static unsigned char before[sizeof(OwnedDisposition)];
static uint8_t payload[4096], wire[4130], sealedBytes[4096];
static int authCalls, sealCalls;
static bool rejectSeal, corruptSeal;
static unsigned tamperSeal;
Revision revision() { Revision v = {7,9,{}}; memset(v.active_hash.bytes, 'h',32); return v; }
RequestMeta meta() { return {{123,456,789},42}; }
IdentityValue identity() { IdentityValue v={}; v.kind=IdentityKind::connected; v.connected=meta().identity; return v; }
Stamp stamp(Id stream) {
  Stamp s={}; s.identity=identity(); s.stream=stream; s.acquisition_id=UINT64_MAX;
  s.acquired_us={true,UINT64_MAX-1}; s.revision={true,revision()}; return s;
}
FeatureEvent ack() { FeatureEvent e={}; e.kind=FeatureKind::command; e.command={meta(),255}; return e; }
fleet_contract::Frame frame(uint8_t kind=5, size_t size=37) {
  fleet_contract::Frame f; f.kind=kind; f.robot_id=123; f.session_id=789;
  f.seq=42; f.uptime_ms=100; f.payload=payload; f.size=size; return f;
}
bool authenticate(const fleet_contract::Frame &f) {
  ++authCalls; Optional<size_t> field;
  if (!credentialField(f,field)) return false;
  if (!field.present) return true;
  for (size_t i=0;i<32;++i) if (f.payload[field.value+i]!='f') return false;
  return true;
}
bool seal(const fleet_contract::Frame &f, fleet_contract::Frame &out) {
  ++sealCalls;
  if (rejectSeal) return false;
  Optional<size_t> field;
  if (!credentialField(f,field)) return false;
  memcpy(sealedBytes,f.payload,f.size);
  if (field.present) memset(sealedBytes+field.value,'f',32); // fake non-operational secret
  out=f; out.payload=sealedBytes;
  if (corruptSeal) out.version=2;
  if (tamperSeal==1) ++out.seq;
  if (tamperSeal==2 && f.size) sealedBytes[0]^=1;
  return true;
}
SessionPolicy policy() { return SessionPolicy({authenticate,seal}); }
void unchanged(const void *object, size_t n) { assert(memcmp(before,object,n)==0); }

void codec() {
  auto p=policy(); memset(payload,0,sizeof(payload));
  const uint8_t ops[]={0,1,2,3,4,5,99};
  for (uint8_t op:ops) {
    payload[0]=op;
    auto f=frame(5,fleet::commandSize(op));
    size_t n=0; assert(fleet_contract::encode(f,wire,sizeof(wire),n));
    uint16_t h=555;
    assert(p.header_size({wire,26},h).ok() && h==26);
    fleet_contract::Frame decoded;
    assert(p.decode({wire,n},decoded).ok() && decoded.payload==wire+26);
    assert(decoded.size==f.size && decoded.seq==42 && decoded.payload[0]==op);
    // Unknown op and zero/wrong identities must still reach CommandGuard.
    for (uint64_t robot: {uint64_t(0),uint64_t(555)}) {
      fleet::put(wire+6,robot,8); fleet::put(wire+14,0,4);
      assert(p.header_size({wire,26},h).ok());
      assert(p.decode({wire,n},decoded).ok());
      assert(decoded.robot_id==robot && decoded.session_id==0);
    }
  }
  auto f=frame(); payload[0]=fleet::DRIVE;
  size_t n=0; assert(fleet_contract::encode(f,wire,sizeof(wire),n));
  fleet_contract::Frame old=frame(6,12), out=old;
  const size_t lengths[]={0,25,26,62,64,77,4130};
  for (size_t size:lengths) { assert(!p.decode({wire,size},out).ok()); assert(out.kind==old.kind && out.size==old.size); }
  uint16_t h=555;
  for (size_t length: {size_t(0),size_t(36),size_t(38),size_t(51),size_t(4096),size_t(65535)}) {
    fleet::put(wire+4,length,2); assert(!p.header_size({wire,26},h).ok() && h==555);
  }
  assert(fleet_contract::encode(f,wire,sizeof(wire),n));
  for (size_t offset: {size_t(0),size_t(1),size_t(2),size_t(3)}) {
    uint8_t saved=wire[offset]; wire[offset]=255;
    assert(!p.header_size({wire,26},h).ok() && h==555); wire[offset]=saved;
  }
  wire[2]=2; assert(!p.decode({wire,63},out).ok()); wire[2]=1;
  assert(!p.header_size({nullptr,26},h).ok());
  assert(!p.header_size({wire,25},h).ok());
  assert(p.receive_capacity()==76 && p.version()==1);

  memset(payload,0,sizeof(payload)); f=frame(1,84); size_t written=99;
  assert(p.encode(f,wire,sizeof(wire),written).ok() && written==110);
  assert(wire[0]=='R' && wire[2]==1 && wire[3]==1 && fleet::get(wire+18,4)==42);
  for (size_t i=0;i<84;++i) assert(wire[26+i]==(i>=4 && i<36 ? 'f' : 0));
  assert(payload[4]==0 && p.authenticate(f)==false);
  f.payload=wire+26; assert(p.authenticate(f)); f.payload=payload;
  f=frame(4,5); memset(payload,9,5);
  assert(p.encode(f,wire,sizeof(wire),written).ok() && written==31);
  uint8_t expected[31]; fleet::header(expected,fleet::ACK,5,123,789,42,100);
  memset(expected+26,9,5); assert(memcmp(wire,expected,31)==0);
  memset(wire,0xa5,sizeof(wire)); rejectSeal=true;
  assert(!p.encode(f,wire,sizeof(wire),written).ok() && written==0); rejectSeal=false;
  corruptSeal=true; assert(!p.encode(f,wire,sizeof(wire),written).ok() && written==0); corruptSeal=false;
  for (tamperSeal=1;tamperSeal<=2;++tamperSeal)
    assert(!p.encode(f,wire,sizeof(wire),written).ok() && written==0);
  tamperSeal=0;
  assert(!p.encode(f,wire,30,written).ok() && written==0);
  for (auto byte:wire) assert(byte==0xa5);
  f.version=2; f.boot_id=456;
  int calls=sealCalls; assert(p.encode(f,wire,sizeof(wire),written).code==Code::unsupported && sealCalls==calls);
  assert(!p.authenticate(f));
  SessionPolicy missing({nullptr,nullptr}); f=frame(4,5);
  assert(!missing.encode(f,wire,sizeof(wire),written).ok());
  assert(!missing.authenticate(f));
}

void credentialLayouts() {
  auto f=frame(1,84); Optional<size_t> field={false,999};
  assert(credentialField(f,field) && field.present && field.value==4);
  f.size=83; field={false,999}; assert(!credentialField(f,field) && !field.present && field.value==999);
  for (uint8_t op=0;op<=6;++op) {
    payload[0]=op; f=frame(5,op==6 ? 53 : fleet::commandSize(op));
    assert(credentialField(f,field) && field.value==(op==6 ? 1 : fleet::tokenOffset(op)));
    --f.size; field={false,999}; assert(!credentialField(f,field) && field.value==999);
  }
  const uint8_t ops[]={0,1,2,3,5}; const size_t sizes[]={93,97,93,99,96};
  for (size_t i=0;i<5;++i) {
    payload[0]=ops[i]; f=frame(5,sizes[i]); f.version=2; f.boot_id=456;
    assert(credentialField(f,field) && field.present && field.value==1);
    --f.size; assert(!credentialField(f,field));
  }
  payload[0]=4; f.size=93; assert(!credentialField(f,field));
  f.kind=10; f.size=87; payload[0]=2; assert(credentialField(f,field) && field.value==1);
  payload[0]=3; assert(!credentialField(f,field));
  const size_t configSizes[]={81,46,73,41,82};
  f.kind=9;
  for (uint8_t i=0;i<5;++i) {
    payload[0]=i; f.size=configSizes[i]; assert(credentialField(f,field));
    assert(field.present==(i!=4)); if(field.present) assert(field.value==9);
    --f.size; assert(!credentialField(f,field));
  }
  payload[0]=1; f.size=4096; assert(credentialField(f,field));
  payload[0]=5; assert(!credentialField(f,field));
  f.kind=4; f.size=5; assert(credentialField(f,field) && !field.present);
}

static PolicyConfig configValue;
static bool configPresent;
bool readConfig(PolicyConfig &out) { out=configValue; return configPresent; }
void contexts() {
  FeatureHooks hooks; PolicyConfig old={123,revision(),ConfigReadiness::active,60000};
  PolicyConfig out=old; assert(!hooks.read_config(out) && out.robot_id==123 && out.connect_timeout_ms==60000);
  ProtocolContext context={};
  assert(makeContext(identity(),true,true,UINT64_MAX,7,hooks,context).ok());
  assert(valid(context) && !context.config.present && context.connect_timeout_ms==5000 && context.now_us==UINT64_MAX);
  hooks.read_config=readConfig; configValue=old; configPresent=false;
  assert(makeContext(identity(),false,false,0,0,hooks,context).ok() && !context.config.present);
  configPresent=true;
  for (auto readiness: {ConfigReadiness::unconfigured,ConfigReadiness::validated,ConfigReadiness::staged,
      ConfigReadiness::active,ConfigReadiness::mismatch,ConfigReadiness::failed}) {
    configValue=old; configValue.readiness=readiness;
    assert(makeContext(identity(),true,true,1,1,hooks,context).ok());
    assert(context.config.present && context.connect_timeout_ms==60000 && context.config.value.readiness==readiness);
  }
  configValue.connect_timeout_ms=100;
  assert(makeContext(identity(),true,true,0,0,hooks,context).ok() && context.connect_timeout_ms==100);
  memcpy(before,&context,sizeof(context));
  for (uint32_t ms: {0u,99u,60001u,UINT32_MAX}) {
    configValue=old; configValue.connect_timeout_ms=ms;
    assert(!makeContext(identity(),true,true,0,0,hooks,context).ok()); unchanged(&context,sizeof(context));
  }
  configValue=old; configValue.robot_id=124; assert(!makeContext(identity(),true,true,0,0,hooks,context).ok());
  configValue=old; configValue.revision.config_epoch=0; assert(!valid(configValue));
  configValue=old; configValue.revision.calibration_revision=0; assert(!valid(configValue));
  configValue=old; memset(configValue.revision.active_hash.bytes,0,32); assert(!valid(configValue));
  configValue=old; configValue.readiness=ConfigReadiness(255); assert(!valid(configValue));
  configValue=old; configValue.robot_id=0; assert(!valid(configValue));
  configPresent=false; IdentityValue boot={}; boot.kind=IdentityKind::boot; boot.boot={123,456};
  assert(!makeContext(boot,true,true,0,0,hooks,context).ok()); unchanged(&context,sizeof(context));
  hooks.read_config=nullptr; assert(!valid(hooks));
  assert(!makeContext(identity(),true,true,0,0,hooks,context).ok());
  auto p=policy(); assert(!p.bind_features(hooks)); hooks={}; assert(p.bind_features(hooks));
  for (auto disposition: {p.begin(context),p.received(context,frame()),p.tick(context)})
    assert(disposition.count==0 && disposition.used_bytes==0 && disposition.dispatch_legacy && disposition.mode==Mode::legacy);
  FeatureReplyBuffer buffer; auto event=ack(); assert(buffer.publish(&event,1));
  memcpy(before,&buffer,sizeof(buffer)); FeatureRequest request={};
  assert(p.dispatch(request,buffer).code==Code::unsupported); unchanged(&buffer,sizeof(buffer));
  auto output=frame(); memcpy(before,&output,sizeof(output)); SampleStamp sample={1,2,revision()};
  assert(p.encode_event(event,output).code==Code::unsupported); unchanged(&output,sizeof(output));
  assert(p.encode_measurement(3,{payload,10},sample,output).code==Code::unsupported); unchanged(&output,sizeof(output));
  assert(p.select_version(frame()).code==Code::unsupported && p.version()==1); p.close();
}

void ownedEvents() {
  char stream[]="tof:2", path[]="path", zoneA[]="alpha", zoneB[]="beta";
  Id zones[]={{zoneA,5},{zoneB,4}};
  Metric metrics[]={{16,3},{11,UINT64_MAX}};
  FeatureEvent events[5]={}; events[0]=ack();
  events[1].kind=FeatureKind::config; events[1].config={meta(),1,0,revision(),revision().active_hash};
  payload[0]=2; memset(payload+1,0x5a,63);
  events[2].kind=FeatureKind::sample; events[2].sample={stamp({stream,5}),2,SampleKind::tof,{payload,64}};
  events[3].kind=FeatureKind::reservation;
  events[3].reservation={meta(),ReservationAction::request,1,0,2,0,{path,4},zones,2};
  events[4].kind=FeatureKind::diagnostic;
  auto &d=events[4].diagnostic; d.identity=identity(); d.event_id=1; d.source=3; d.metrics=metrics; d.metric_count=2;
  FeatureReplyBuffer producer; assert(producer.publish(events,5)); assert(replies.admit(producer));
  Action deliveries[5]; for(size_t i=0;i<5;++i) deliveries[i]={ActionKind::deliver,nullptr,&events[i]};
  Disposition disp; assert(disp.publish(Mode::active,deliveries,5,false)); assert(actions.admit(disp));
  // Poison every backing allocation, including pointer arrays and record storage.
  memset(stream,'x',5); memset(path,'x',4); memset(zoneA,'x',5); memset(zoneB,'x',4);
  memset(zones,0,sizeof(zones)); memset(metrics,0,sizeof(metrics)); memset(payload,0,sizeof(payload));
  memset(events,0,sizeof(events)); memset(producer.events,0,sizeof(producer.events));
  for (size_t i=0;i<5;++i) {
    const auto &a=replies.view().events[i]; const auto &b=*actions.view().actions[i].event;
    size_t n=0; assert(encodedSize(a,n) && encodedSize(b,n));
    if (i==0) assert(a.command.result==255 && b.command.meta.command_seq==42);
    if (i==1) assert(a.config.revision.config_epoch==7 && b.config.transaction_id==1);
    if (i==2) {
      assert(a.sample.payload.data[0]==2 && a.sample.payload.data[63]==0x5a);
      assert(b.sample.stamp.acquisition_id==UINT64_MAX && b.sample.stamp.acquired_us.value==UINT64_MAX-1);
      assert(equal(a.sample.stamp.stream,{"tof:2",5}) && equal(b.sample.stamp.stream,{"tof:2",5}));
    }
    if (i==3) {
      assert(equal(a.reservation.path_id,{"path",4}) && equal(b.reservation.zones[1],{"beta",4}));
      assert(reinterpret_cast<uintptr_t>(a.reservation.zones)%alignof(Id)==0);
    }
    if (i==4) {
      assert(a.diagnostic.metrics[1].bits==UINT64_MAX && b.diagnostic.metrics[0].bits==3);
      assert(reinterpret_cast<uintptr_t>(b.diagnostic.metrics)%alignof(Metric)==0);
    }
  }
  memcpy(before,&replies,sizeof(replies));
  assert(!replies.admit(replies.view())); unchanged(&replies,sizeof(replies));
  producer=replies.view(); assert(!replies.admit(producer)); unchanged(&replies,sizeof(replies));
  // Alias just a backing string/payload/metrics array, with external records.
  for (size_t i=2;i<5;++i) {
    auto one=replies.view().events[i]; assert(producer.publish(&one,1));
    assert(!replies.admit(producer)); unchanged(&replies,sizeof(replies));
  }
  memcpy(before,&actions,sizeof(actions));
  assert(!actions.admit(actions.view())); unchanged(&actions,sizeof(actions));
  disp=actions.view(); assert(!actions.admit(disp)); unchanged(&actions,sizeof(actions));
  replies.clear(); actions.clear();
  assert(replies.view().count==0 && actions.view().count==0);
  // Full native metadata arrays in every admitted slot, including the last slot.
  Metric fullMetrics[16];
  for (size_t i=0;i<16;++i) fullMetrics[i]={uint16_t(i+1),i==15 ? uint64_t(3) : UINT64_MAX};
  FeatureEvent full[8];
  for(auto &e:full) {
    e={}; e.kind=FeatureKind::diagnostic; auto &diag=e.diagnostic;
    diag.identity=identity(); diag.event_id=1; diag.source=3;
    diag.metrics=fullMetrics; diag.metric_count=16;
  }
  assert(producer.publish(full,8) && replies.admit(producer));
  memset(fullMetrics,0,sizeof(fullMetrics));
  for(const auto &e:replies.view().events) assert(e.diagnostic.metrics[15].bits==3);
  char names[16][64]; Id fullZones[16];
  for(size_t i=0;i<16;++i) { memset(names[i],int('A'+i),64); fullZones[i]={names[i],64}; }
  full[0]={}; full[0].kind=FeatureKind::reservation;
  full[0].reservation={meta(),ReservationAction::request,1,0,2,0,{names[0],64},fullZones,16};
  full[1]=full[2]=full[0];
  assert(producer.publish(full,3) && replies.admit(producer));
  memset(names,0,sizeof(names)); memset(fullZones,0,sizeof(fullZones));
  for(size_t i=0;i<3;++i) {
    const auto &r=replies.view().events[i].reservation;
    assert(r.path_id.data[63]=='A' && r.zones[15].data[63]=='P');
  }
  replies.clear();
}

void boundsAndRelease() {
  FeatureReplyBuffer producer; FeatureEvent many[9]; for(auto &e:many)e=ack();
  assert(producer.publish(many,8) && replies.admit(producer));
  memcpy(before,&replies,sizeof(replies)); producer.count=9;
  assert(!replies.admit(producer)); unchanged(&replies,sizeof(replies));
  producer.count=8; producer.events[7].kind=FeatureKind::invalid;
  assert(!replies.admit(producer)); unchanged(&replies,sizeof(replies));
  assert(producer.publish(many,8)); ++producer.used_bytes;
  assert(!replies.admit(producer)); unchanged(&replies,sizeof(replies));
  memset(payload,0,sizeof(payload)); FeatureEvent large={}; large.kind=FeatureKind::sample;
  large.sample={stamp({"tof:0",5}),0,SampleKind::tof,{payload,4006}};
  assert(producer.publish(&large,1) && replies.admit(producer) && replies.view().used_bytes==4096);
  memcpy(before,&replies,sizeof(replies)); producer.events[0].sample.payload.size=4007; ++producer.used_bytes;
  assert(!replies.admit(producer)); unchanged(&replies,sizeof(replies));
  // Fill the action limit with side effects, then a byte-exact maximal frame.
  Action list[9]; for(auto &a:list)a={ActionKind::stop,nullptr,nullptr}; Disposition disp;
  assert(disp.publish(Mode::negotiating,list,8,false) && actions.admit(disp));
  memcpy(before,&actions,sizeof(actions)); disp.count=9;
  assert(!actions.admit(disp)); unchanged(&actions,sizeof(actions));
  disp.count=8; disp.mode=Mode(255); assert(!actions.admit(disp)); unchanged(&actions,sizeof(actions));
  auto f=frame(6,4070); memset(payload,0xa7,4071); Action send={ActionKind::send,&f,nullptr};
  assert(disp.publish(Mode::negotiating,&send,1,false) && actions.admit(disp));
  memset(payload,0,4071); assert(actions.view().actions[0].frame->payload[4069]==0xa7);
  memcpy(before,&actions,sizeof(actions)); f.size=4071; disp.used_bytes=4097;
  assert(!actions.admit(disp)); unchanged(&actions,sizeof(actions));
  f=*actions.view().actions[0].frame; assert(disp.publish(Mode::negotiating,&send,1,false));
  assert(!actions.admit(disp)); unchanged(&actions,sizeof(actions)); // external frame, internal bytes
  actions.clear();
  const auto *raw=reinterpret_cast<const uint8_t *>(&actions);
  for(size_t i=0;i<sizeof(actions);++i) assert(raw[i]!=0xa7); // private payload actually erased
  // Version-selection frame and all non-view action kinds retain listed order.
  uint8_t offer[20]; fleet_contract::Offer o; o.min_version=o.max_version=2;
  assert(fleet_contract::encodeOffer(o,offer,sizeof(offer))); f=frame(8,20);
  f.version=2; f.boot_id=456; f.payload=offer;
  const ActionKind kinds[]={ActionKind::stop,ActionKind::defer_start,ActionKind::set_version,
    ActionKind::resume_start,ActionKind::close};
  for(size_t i=0;i<5;++i)list[i]={kinds[i],i==2 ? &f : nullptr,nullptr};
  assert(disp.publish(Mode::negotiating,list,5,false) && actions.admit(disp));
  memset(offer,0,sizeof(offer)); f={};
  for(size_t i=0;i<5;++i)assert(actions.view().actions[i].kind==kinds[i]);
  const auto &saved=*actions.view().actions[2].frame;
  assert(saved.version==2 && saved.payload[0]==2 && saved.payload[1]==2);
  actions.clear(); replies.clear();
  assert(disp.publish(Mode::closed,nullptr,0,false) && actions.admit(disp));
  assert(actions.view().mode==Mode::closed && !actions.view().dispatch_legacy);
  // Destruction also wipes the occupied private byte arena.
  alignas(OwnedDisposition) static unsigned char storage[sizeof(OwnedDisposition)];
  auto *owned=new(storage) OwnedDisposition; memset(payload,0xa7,37); f=frame(); send.frame=&f;
  assert(disp.publish(Mode::negotiating,&send,1,false) && owned->admit(disp)); owned->~OwnedDisposition();
  for(auto byte:storage)assert(byte!=0xa7);
}
int main(int argc,char **argv) {
  assert(argc==2);
  if(strcmp(argv[1],"codec")==0)codec();
  else if(strcmp(argv[1],"credentials")==0)credentialLayouts();
  else if(strcmp(argv[1],"context")==0)contexts();
  else if(strcmp(argv[1],"ownership")==0)ownedEvents();
  else if(strcmp(argv[1],"bounds")==0)boundsAndRelease();
  else assert(false);
  printf("actions=%zu replies=%zu policy=%zu context=%zu\n",sizeof(actions),sizeof(replies),sizeof(SessionPolicy),sizeof(ProtocolContext));
}
