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
  assert(out.publish(&event,1));return {protocol::Code::ok};
}
bool readRevision(protocol::Revision&) { return false; }
bool readPolicyConfig(protocol::PolicyConfig&) { return false; }
bool captureState(protocol::StateSample&) { return false; }
}
namespace navigation {
void bindFeatureEmitter(protocol::Submit(*)(const protocol::FeatureEvent&)) {}
protocol::Result dispatchFeature(const protocol::WireReservation&,protocol::FeatureReplyBuffer&) { assert(false);return {protocol::Code::unsupported}; }
void begin() {} void service() {}
}
namespace estimation { void begin() {} void service() {} }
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
static void typedStop(){
  uint8_t p[93]={};p[0]=2;memcpy(p+1,RRV2_FLEET_TOKEN,32);
  fleet_contract::Frame f;f.version=2;f.kind=5;f.robot_id=guard.id;f.session_id=guard.session;f.boot_id=bootId;f.seq=5;f.payload=p;f.size=93;
  std::vector<uint8_t>b(127);size_t n;assert(fleet_contract::encode(f,b.data(),b.size(),n));feed(b);poll();
}
int main(int argc,char**argv){
  assert(argc==2);std::string scenario=argv[1];
  if(scenario=="heartbeat")offeredFeatures|=fleet_contract::KEEPALIVE_FEATURE;
  if(scenario=="reject"){
    static protocol::NegotiatedState occupied;protocol::PolicyOptions o;o.mode=protocol::NegotiationMode::prefer_v2;
    assert(policy.configure(o,occupied));app::setup();poll();assert(!enabled&&sockets==0&&extraCaps==0&&bootId==0);return 0;
  }
  app::setup();poll();assert(enabled&&sockets==1&&sock>=0);
  auto hello=frames();assert(hello.size()==1&&hello[0].version==1&&hello[0].kind==1&&hello[0].size==84);
  const uint32_t advertised=fleet::get(hello[0].payload,4);
#if RRV2_PROTOCOL_MODE
  assert(advertised==(7|fleet_contract::UPGRADE_CAPABILITY|(CAMERA_OV?fleet_contract::CAMERA_CAPABILITY:0)));
  assert(policy.receive_capacity()==4130);
#else
  assert(advertised==7&&policy.receive_capacity()==76);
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
      nowMs+=3000;uint8_t payload[93]={};memcpy(payload+1,RRV2_FLEET_TOKEN,32);
      fleet_contract::Frame f;f.version=2;f.kind=5;f.robot_id=guard.id;f.session_id=guard.session;f.boot_id=bootId;
      f.seq=seq;f.payload=payload;f.size=93;std::vector<uint8_t>b(127);size_t n;
      assert(fleet_contract::encode(f,b.data(),b.size(),n));feed(b);poll();poll();
      auto sent=frames();assert(sock>=0&&typedCalls==0&&configs==0&&drives==0&&stops==initialStops);
      assert(sent.back().kind==4&&fleet::get(sent.back().payload,4)==seq&&sent.back().payload[4]==0);
    }
    return 0;
  }
  recvLimit=10000;typedStop();assert(typedCalls==1&&configs==0&&drives==0);
  if(scenario=="replay"){typedStop();assert(typedCalls==1);}
  fleetStopSession();assert(sock<0);nowMs+=2001;poll();assert(sock>=0&&policy.version()==1&&!deferred);
}
