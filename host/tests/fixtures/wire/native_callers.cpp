#include <cassert>
#include <algorithm>
#include <deque>
#include <string>
#include <vector>
#include "protocol/session.h"
#include "network/fleet_network.cpp"
#include "app/runtime.cpp"
uint32_t nowMs=100;
Esp ESP; Wifi WiFi; Ota ArduinoOTA; SerialPort Serial;
static std::deque<uint8_t> incoming;
static std::vector<uint8_t> wire;
static size_t sendLimit=10000,recvLimit=10000;
static int drives=0,stops=0,configs=0,typedCalls=0,sockets=0;
#ifdef TEST_CONTROL_CONFIG_FEATURES
static constexpr uint64_t declaredFeatures=TEST_CONTROL_CONFIG_FEATURES;
#else
static constexpr uint64_t declaredFeatures=0;
#endif
static uint64_t offeredFeatures=declaredFeatures;
static bool contextScenario=false;
static uint64_t expectedContext=0;
namespace control {
void createMotorMutex() {} void beginMotors() {} void motorService() {}
void driveBoth(int,int,uint16_t) { ++drives; }
void driveSpeed(int16_t,int16_t,uint16_t) { ++drives; }
void stopAllMotors() { ++stops; } void configureSpeed(const FleetSpeedConfig&) { ++configs; }
int32_t encoderCount(bool) { return 0; } int8_t motorPercent(bool) { return 0; }
bool takeSpeedFault(bool) { return false; }
void bindFeatureEmitter(FeatureEmitter) {}
protocol::Result dispatchFeature(const protocol::FeatureRequest&r,protocol::FeatureReplyBuffer&out) {
  ++typedCalls;assert(r.kind==protocol::RequestKind::motion&&r.motion.opcode==protocol::MotionOpcode::stop);
  protocol::FeatureEvent event={};event.kind=protocol::FeatureKind::command;event.command={r.motion.meta,0};
  if(contextScenario) {
    assert(r.selected_features==expectedContext);stopAllMotors();
    protocol::FeatureEvent events[2]={event,{}};
    static protocol::Metric metrics[]={{11,0},{12,0},{13,0},{14,0},{15,0},{16,1}};
    metrics[3].bits=r.motion.meta.command_seq;
    if(r.selected_features&8) {
      auto& e=events[1];e.kind=protocol::FeatureKind::diagnostic;
      e.diagnostic.identity.kind=protocol::IdentityKind::connected;e.diagnostic.identity.connected=r.motion.meta.identity;
      e.diagnostic.event_id=1;e.diagnostic.category=5;e.diagnostic.reason=9;e.diagnostic.source=1;
      e.diagnostic.metrics=metrics;e.diagnostic.metric_count=6;
    }
    assert(out.publish(events,(r.selected_features&8)?2:1));
  } else assert(out.publish(&event,1));return {protocol::Code::ok};
}
bool readRevision(protocol::Revision&) { return false; }
bool readPolicyConfig(protocol::PolicyConfig&) { return false; }
bool captureState(protocol::StateSample&) { return false; }
}
namespace navigation {
void bindFeatureEmitter(protocol::Submit(*)(const protocol::FeatureEvent&)) {}
protocol::Result dispatchFeature(const protocol::WireReservation&,protocol::FeatureReplyBuffer&) { assert(false);return {protocol::Code::unsupported}; }
protocol::Result dispatchNavigation(const protocol::navigation::Request&,protocol::FeatureReplyBuffer&) { assert(false);return {protocol::Code::unsupported}; }
protocol::Result transportRetired(){return {protocol::Code::unsupported};}
uint64_t implementedFeatures(){return 0;}
void begin() {} void service() {}
}
namespace estimation { void begin() {} void service() {} protocol::Result requestReset(){return {protocol::Code::unsupported};} }
namespace usb {
void initializeLed() {} void pollCommands() {} void sendFrame(const uint8_t*,size_t) {}
void logf(const char*,...) {} void ack(const char*) {} void printBanner() {} void captureFrameLed(uint8_t&,uint8_t&) {}
}
extern "C" int test_socket(int,int,int) { ++sockets;return 999; }
extern "C" int test_connect(int,const struct sockaddr*,socklen_t) { return 0; }
extern "C" int test_setsockopt(int,int,int,const void*,socklen_t) { return 0; }
extern "C" int test_getsockopt(int,int,int,void*p,socklen_t*) { *static_cast<int*>(p)=0;return 0; }
extern "C" ssize_t test_recv(int,void*p,size_t n,int) {
  if(incoming.empty()) { errno=EAGAIN;return -1; }
  n=std::min(n,std::min(recvLimit,incoming.size()));auto*b=static_cast<uint8_t*>(p);
  for(size_t i=0;i<n;++i){b[i]=incoming.front();incoming.pop_front();}return n;
}
extern "C" ssize_t test_send(int,const void*p,size_t n,int) {
  if(!sendLimit){errno=EAGAIN;return -1;}n=std::min(n,sendLimit);
  auto*b=static_cast<const uint8_t*>(p);wire.insert(wire.end(),b,b+n);return n;
}
static void poll(){fleetPoll(0,0,0,0,true,true,1);}
static void feed(const std::vector<uint8_t>&b){incoming.insert(incoming.end(),b.begin(),b.end());}
static std::vector<uint8_t> command(uint8_t op,uint32_t seq){
  size_t n=op==6?53:fleet::commandSize(op);std::vector<uint8_t>b(26+n);
  fleet::header(b.data(),fleet::COMMAND,n,guard.id,guard.session,seq,nowMs);auto*p=b.data()+26;p[0]=op;
  memcpy(p+(op==6?1:fleet::tokenOffset(op)),RRV2_FLEET_TOKEN,32);
  if(op==1){p[1]=10;p[2]=20;fleet::put(p+3,100,2);}
  if(op==6){fleet_contract::Offer o;o.min_version=o.max_version=2;o.supported=offeredFeatures;assert(fleet_contract::encodeOffer(o,p+33,20));}
  return b;
}
static std::vector<fleet_contract::Frame> frames(){
  std::vector<fleet_contract::Frame> out;size_t at=0;uint32_t previous=0;
  while(at<wire.size()){
    const uint8_t*p=wire.data()+at;assert(wire.size()-at>=26);size_t n=(p[2]==1?26:34)+fleet::get(p+4,2);
    fleet_contract::Frame f;assert(at+n<=wire.size()&&fleet_contract::decode(p,n,f,true));
    assert(f.seq==previous+1);previous=f.seq;out.push_back(f);at+=n;
  }return out;
}
static std::vector<uint8_t> confirm(uint64_t boot=0){
  uint8_t p[20];fleet_contract::Offer o;o.min_version=o.max_version=2;o.supported=offeredFeatures;assert(fleet_contract::encodeOffer(o,p,20));
  fleet_contract::Frame f;f.kind=8;f.version=2;f.robot_id=guard.id;f.session_id=guard.session;f.boot_id=boot?boot:bootId;f.seq=4;f.payload=p;f.size=20;
  std::vector<uint8_t>b(54);size_t n;assert(fleet_contract::encode(f,b.data(),b.size(),n));return b;
}
static void typedStop(uint32_t seq=5){
  uint8_t p[93]={};p[0]=2;memcpy(p+1,RRV2_FLEET_TOKEN,32);
  fleet_contract::Frame f;f.version=2;f.kind=5;f.robot_id=guard.id;f.session_id=guard.session;f.boot_id=bootId;f.seq=seq;f.payload=p;f.size=93;
  std::vector<uint8_t>b(127);size_t n;assert(fleet_contract::encode(f,b.data(),b.size(),n));feed(b);poll();
}
// Independent real policy, same wire identity, a different negotiated selection.
static void activateOther(protocol::SessionPolicy& other,uint64_t mask,protocol::Identity identity) {
  protocol::ProtocolContext ctx={};ctx.identity.kind=protocol::IdentityKind::connected;ctx.identity.connected=identity;
  ctx.capabilities=3;ctx.now_us=1000;ctx.connect_timeout_ms=5000;ctx.authenticated=ctx.stopped=true;
  assert(other.begin(ctx).dispatch_legacy);uint8_t payload[93]={};
  fleet_contract::Frame f;f.robot_id=identity.robot_id;f.session_id=identity.session_id;f.kind=5;f.seq=1;f.payload=payload;f.size=37;
  assert(other.received(ctx,f).dispatch_legacy);
  auto execute=[&](const protocol::Disposition& d){assert(d.mode!=protocol::Mode::closed);
    for(size_t i=0;i<d.count;++i)if(d.actions[i].kind==protocol::ActionKind::set_version)assert(other.select_version(*d.actions[i].frame).ok());};
  payload[0]=6;fleet_contract::Offer offer;offer.min_version=offer.max_version=2;offer.supported=mask;
  assert(fleet_contract::encodeOffer(offer,payload+33,20));f.seq=2;f.size=53;execute(other.received(ctx,f));
  assert(fleet_contract::encodeOffer(offer,payload,20));f.version=2;f.boot_id=identity.boot_id;f.kind=8;f.seq=3;f.size=20;
  execute(other.received(ctx,f));assert(other.tick(ctx).mode==protocol::Mode::active);
}
// BEGIN heartbeat queue expectations: independently compiled by provider tests.
#define RRV2_HEARTBEAT_STRING_IMPL(value) #value
#define RRV2_HEARTBEAT_STRING(value) RRV2_HEARTBEAT_STRING_IMPL(value)
#ifdef RRV2_NETWORK_TX_QUEUE_VERSION
static_assert(sizeof(RRV2_HEARTBEAT_STRING(RRV2_NETWORK_TX_QUEUE_VERSION))==2 &&
              (RRV2_HEARTBEAT_STRING(RRV2_NETWORK_TX_QUEUE_VERSION)[0]=='0' ||
               RRV2_HEARTBEAT_STRING(RRV2_NETWORK_TX_QUEUE_VERSION)[0]=='1'),
              "unsupported heartbeat queue version: exact integer 0 or 1 required");
constexpr bool heartbeatPriorityQueue = RRV2_HEARTBEAT_STRING(RRV2_NETWORK_TX_QUEUE_VERSION)[0]=='1';
#else
constexpr bool heartbeatPriorityQueue = false;
#endif
#undef RRV2_HEARTBEAT_STRING
#undef RRV2_HEARTBEAT_STRING_IMPL
void assertHeartbeatReply(const std::vector<fleet_contract::Frame> &sent,size_t first,
                          uint32_t seq,uint64_t robot,uint64_t boot,uint32_t session) {
  if(!heartbeatPriorityQueue) {
    assert(sent.back().kind==4&&fleet::get(sent.back().payload,4)==seq&&sent.back().payload[4]==0);
    return;
  }
  assert(first<sent.size());
  uint32_t previous=0;
  for(const auto &f:sent){assert(f.seq==previous+1);previous=f.seq;}
  bool ackSeen=false;
  for(size_t i=first;i<sent.size();++i) {
    const auto &f=sent[i];
    assert(fleet_contract::valid(f)&&f.version==2&&f.robot_id==robot&&f.boot_id==boot&&f.session_id==session);
    if(f.kind==fleet::ACK) {
      uint8_t expected[5]={};fleet::put(expected,seq,4);
      assert(!ackSeen&&f.size==sizeof(expected)&&memcmp(f.payload,expected,sizeof(expected))==0);
      ackSeen=true;
    } else {
      // captureState is false in this fixture: only redacted UTF-8 LOG may trail.
      assert(ackSeen&&f.kind==fleet::LOG&&f.size>0&&f.size<=1024&&f.payload);
      for(size_t at=0;at<f.size;) {
        const uint8_t lead=f.payload[at];
        const size_t bytes=lead<0x80?1:(lead&0xe0)==0xc0?2:(lead&0xf0)==0xe0?3:(lead&0xf8)==0xf0?4:1;
        assert(bytes<=f.size-at&&protocol::valid(protocol::Text{reinterpret_cast<const char*>(f.payload+at),bytes}));
        at+=bytes;
      }
      const auto token=reinterpret_cast<const uint8_t*>(RRV2_FLEET_TOKEN);
      assert(std::search(f.payload,f.payload+f.size,token,token+32)==f.payload+f.size);
    }
  }
  assert(ackSeen);
}
// END heartbeat queue expectations.

int main(int argc,char**argv){
  assert(argc==2);std::string scenario=argv[1];
  contextScenario=scenario=="context";expectedContext=declaredFeatures;
  if(scenario=="heartbeat")offeredFeatures|=fleet_contract::KEEPALIVE_FEATURE;
  if(scenario=="reject"){
    static protocol::NegotiatedState occupied;protocol::PolicyOptions o;o.mode=protocol::NegotiationMode::prefer_v2;
    assert(policy.configure(o,occupied));app::setup();poll();assert(!enabled&&sockets==0&&extraCaps==0&&bootId==0);return 0;
  }
  app::setup();poll();assert(enabled&&sockets==1&&sock>=0);
  auto hello=frames();assert(hello.size()==1&&hello[0].version==1&&hello[0].kind==1&&hello[0].size==84);
#include "heartbeat_expectations.h"
  const uint32_t advertised=fleet::get(hello[0].payload,4);
#if RRV2_PROTOCOL_MODE
  assert(advertised==(7|keepaliveCapability|fleet_contract::UPGRADE_CAPABILITY|(CAMERA_OV?fleet_contract::CAMERA_CAPABILITY:0)));
  assert(policy.receive_capacity()==4130);
#else
  assert(advertised==(7|keepaliveCapability)&&policy.receive_capacity()==76);
#endif
  feed(command(0,1));poll();feed(command(2,2));poll();assert(configs==0&&drives==0);
  if(scenario=="legacy"||scenario=="required"){
    feed(command(1,3));poll();
    if(scenario=="legacy")assert(drives==1&&policy.version()==1&&sock>=0);
    else {assert(drives==0);nowMs+=5001;poll();assert(sock<0);}return 0;
  }
  sendLimit=scenario=="partial"?1:10000;feed(command(6,3));poll();
  if(scenario=="partial"){
    assert(policy.version()==1&&deferred&&actionsPending);
    sendLimit=0;poll();assert(policy.version()==1&&typedCalls==0);
    sendLimit=10000;poll();
  }
  assert(policy.version()==2&&deferred&&configs==0&&drives==0);
  poll();auto offers=frames();assert(offers.back().kind==8&&offers.back().version==2);
  fleet_contract::Offer selected;assert(fleet_contract::decodeOffer(offers.back().payload,offers.back().size,selected));
  assert(selected.supported==offeredFeatures&&selected.required==0);
  if(scenario=="wrong-boot"){feed(confirm(bootId+1));poll();assert(sock<0&&typedCalls==0);return 0;}
  if(scenario=="timeout"||scenario=="partial")sendLimit=0;
  recvLimit=scenario=="partial"?1:10000;feed(confirm());
  for(int i=0;i<54;++i)poll();
  if(scenario=="timeout"){
    assert(deferred&&actionsPending&&typedCalls==0);nowMs+=5001;poll();assert(sock<0&&typedCalls==0);return 0;
  }
  if(scenario=="partial"){
    assert(deferred&&actionsPending&&typedCalls==0);sendLimit=10000;poll();
  }
  assert(sock>=0&&!deferred&&!actionsPending&&policy.version()==2&&configs==0&&drives==0);
  auto complete=frames();assert(complete.back().kind==4&&complete.back().version==2&&fleet::get(complete.back().payload,4)==4);
  if(scenario=="heartbeat") {
    const int initialStops=stops;
    for(uint32_t seq=5;seq<20;++seq){
      const size_t heartbeatStart=frames().size();
      nowMs+=3000;uint8_t payload[93]={};memcpy(payload+1,RRV2_FLEET_TOKEN,32);
      fleet_contract::Frame f;f.version=2;f.kind=5;f.robot_id=guard.id;f.session_id=guard.session;f.boot_id=bootId;
      f.seq=seq;f.payload=payload;f.size=93;std::vector<uint8_t>b(127);size_t n;
      assert(fleet_contract::encode(f,b.data(),b.size(),n));feed(b);poll();poll();
      auto sent=frames();assert(sock>=0&&typedCalls==0&&configs==0&&drives==0&&stops==initialStops);
      assertHeartbeatReply(sent,heartbeatStart,seq,guard.id,bootId,guard.session);
    }
    return 0;
  }
  recvLimit=10000;
  const size_t before=frames().size();const int stoppedBefore=stops;
  typedStop();assert(typedCalls==1&&configs==0&&drives==0);
  if(contextScenario) {
    poll();poll();auto replies=frames();const size_t count=(declaredFeatures&8)?2:1;
    assert(sock>=0&&stops==stoppedBefore+1&&replies.size()==before+count);
    assert(replies[before].kind==4&&fleet::get(replies[before].payload,4)==5&&replies[before].payload[4]==0);
    if(count==2){assert(replies[before+1].kind==11);assert(fleet::get(replies[before+1].payload+61,8)==5);}
    // Native direct dispatch must overwrite a forged mask without changing input.
    protocol::FeatureRequest direct;assert(direct.selected_features==0);
    protocol::FeatureRequest r={};assert(r.selected_features==0);r.kind=protocol::RequestKind::motion;
    r.motion.meta={{guard.id,bootId,guard.session},6};r.motion.opcode=protocol::MotionOpcode::stop;
    r.selected_features=UINT64_MAX;protocol::FeatureReplyBuffer out;
    assert(policy.dispatch(r,out).ok()&&r.selected_features==UINT64_MAX&&typedCalls==2&&out.count==count);
    r.motion.meta.identity.session_id++;assert(!policy.dispatch(r,out).ok()&&typedCalls==2);r.motion.meta.identity.session_id--;
    r.motion.opcode=protocol::MotionOpcode::drive;r.motion.left=1;
    assert(!policy.dispatch(r,out).ok()&&typedCalls==2); // unsupported or lacks fresh STATE
    r.motion.opcode=protocol::MotionOpcode::sensors;r.motion.left=0;
    assert(!policy.dispatch(r,out).ok()&&typedCalls==2); // permission denied on all three masks
    // Decoder resets metadata; it never takes selected features from wire bytes.
    uint8_t payload[93]={};payload[0]=2;memcpy(payload+1,RRV2_FLEET_TOKEN,32);
    fleet_contract::Frame f;f.version=2;f.kind=5;f.robot_id=guard.id;f.session_id=guard.session;f.boot_id=bootId;
    f.seq=6;f.payload=payload;f.size=93;protocol::feature_wire::Scratch scratch;
    assert(protocol::feature_wire::decodeRequest(f,{guard.id,bootId,guard.session},[](const fleet_contract::Frame&){return true;},scratch,r)==protocol::Code::ok);
    assert(r.selected_features==0&&r.motion.opcode==protocol::MotionOpcode::stop);
    uint8_t plain[128],forged[128],kind=0;size_t n=0,m=0;
    assert(protocol::feature_wire::encodeRequest(r,kind,plain,sizeof(plain),n)&&n==93);
    r.selected_features=UINT64_MAX;
    assert(protocol::feature_wire::encodeRequest(r,kind,forged,sizeof(forged),m)&&m==n&&!memcmp(plain,forged,n));
    protocol::NegotiatedState storage;protocol::SessionPolicy other({protocol::feature_wire::yes,[](const fleet_contract::Frame& input,fleet_contract::Frame& output){output=input;return true;}});
    protocol::FeatureHooks hooks;hooks.control=control::dispatchFeature;assert(other.bind_features(hooks));
    protocol::PolicyOptions options;options.mode=protocol::NegotiationMode::prefer_v2;options.supported=15;
    assert(other.configure(options,storage));const uint64_t opposite=declaredFeatures==15?3:15;
    activateOther(other,opposite,r.motion.meta.identity);expectedContext=opposite;
    assert(other.dispatch(r,out).ok()&&typedCalls==3&&r.selected_features==UINT64_MAX);
    expectedContext=declaredFeatures;assert(policy.dispatch(r,out).ok()&&typedCalls==4);
    other.close();assert(!other.dispatch(r,out).ok()&&typedCalls==4);
    activateOther(other,0,r.motion.meta.identity);expectedContext=0;
    assert(other.dispatch(r,out).ok()&&typedCalls==5);expectedContext=declaredFeatures;
    assert(policy.dispatch(r,out).ok()&&typedCalls==6);
    typedStop();assert(typedCalls==6&&sock>=0); // replay cannot reach owner
    fleetStopSession();assert(!policy.dispatch(r,out).ok()&&typedCalls==6);
    nowMs+=2001;poll();assert(sock>=0&&policy.version()==1);
    assert(!policy.dispatch(r,out).ok()&&typedCalls==6);return 0;
  }
  if(scenario=="replay"){typedStop();assert(typedCalls==1);}
  fleetStopSession();assert(sock<0);nowMs+=2001;poll();assert(sock>=0&&policy.version()==1&&!deferred);
}
