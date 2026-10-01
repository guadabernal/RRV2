#include <cassert>
#include <algorithm>
#include <deque>
#include <string>
#include <vector>
#include "network/fleet_network.cpp"

uint32_t nowMs = 100;
uint64_t nowUs = 100000;
Esp ESP; Wifi WiFi; Ota ArduinoOTA;
namespace fake {
std::deque<uint8_t> incoming;
std::vector<uint8_t> outgoing;
struct Option { int level, name, value; };
std::vector<Option> options;
int connectError = 0, ready = 0, sockets = 0, sends = 0, stops = 0, drives = 0, typed = 0;
size_t sendLimit = 20000;
bool zeroWrite = false, optionFailure = false, configured = false, badConfig = false, wrongRobot = false;
uint32_t configMs = 5000, sendAdvance = 0, leaseAt = 0;
uint16_t leaseMs = 0;
bool moving = false;
protocol::NegotiationMode mode = protocol::NegotiationMode::prefer_v2;
protocol::NegotiatedState state;
}
void advance(uint32_t elapsed) { nowMs += elapsed; nowUs += uint64_t(elapsed)*1000; }
extern "C" int test_socket(int,int,int) { ++fake::sockets; return 999; }
extern "C" int test_connect(int,const struct sockaddr*,socklen_t) { errno=fake::connectError; return fake::connectError?-1:0; }
extern "C" int test_fcntl(int,int,...) { return 0; }
extern "C" int test_select(int,fd_set*,fd_set*,fd_set*,timeval*) { return fake::ready; }
extern "C" int test_getsockopt(int,int,int,void*p,socklen_t*) { *static_cast<int*>(p)=0; return 0; }
extern "C" int test_setsockopt(int,int level,int name,const void*p,socklen_t) {
  fake::options.push_back({level,name,*static_cast<const int*>(p)});
  if(fake::optionFailure && name!=TCP_NODELAY) { errno=ENOPROTOOPT; return -1; }
  return 0;
}
extern "C" ssize_t test_recv(int,void*p,size_t n,int) {
  if(fake::incoming.empty()) { errno=EAGAIN; return -1; }
  n=std::min(n,fake::incoming.size()); auto*out=static_cast<uint8_t*>(p);
  for(size_t i=0;i<n;++i) { out[i]=fake::incoming.front(); fake::incoming.pop_front(); }
  return n;
}
extern "C" ssize_t test_send(int,const void*p,size_t n,int) {
  ++fake::sends;
  if(fake::zeroWrite) return 0;
  if(!fake::sendLimit) { errno=EAGAIN; return -1; }
  n=std::min(n,fake::sendLimit); auto*bytes=static_cast<const uint8_t*>(p);
  fake::outgoing.insert(fake::outgoing.end(),bytes,bytes+n);
  if(fake::sendAdvance) { advance(fake::sendAdvance); fake::sendAdvance=0; }
  return n;
}
void stop() { ++fake::stops; fake::moving=false; }
void drive(int,int,uint16_t lease) { ++fake::drives; fake::leaseAt=nowMs; fake::leaseMs=lease; fake::moving=true; }
bool config(protocol::PolicyConfig &out) {
  if(!fake::configured) return false;
  out={};out.robot_id=fake::wrongRobot?124:123;
  out.connect_timeout_ms=fake::badConfig?0:fake::configMs;
  return true;
}
protocol::Result typed(const protocol::FeatureRequest&r,protocol::FeatureReplyBuffer&) {
  assert(r.kind==protocol::RequestKind::motion && r.motion.opcode==protocol::MotionOpcode::stop);
  ++fake::typed; stop(); return {protocol::Code::ok};
}
bool negotiate(protocol::SessionPolicy &p) {
  protocol::PolicyOptions options; options.mode=fake::mode;
  return p.configure(options,fake::state);
}
void poll() {
  // The injected motor owner expires its exact supplied lease independently.
  // This spy proves networking never issues a renewal for unrelated link traffic.
  if(fake::moving && uint32_t(nowMs-fake::leaseAt)>=fake::leaseMs) fake::moving=false;
  fleetPoll(0,0,fake::moving?10:0,fake::moving?20:0,true,false,1);
}
void start(bool v2=false) {
  retryAt=nowMs; // model a due retry near clock wrap, not a 49-day initial wait
  protocol::FeatureHooks hooks; hooks.read_config=config; hooks.control=typed;
  fleetBegin(drive,stop,nullptr,nullptr,hooks,v2?negotiate:nullptr);
  poll();
}
void feed(const std::vector<uint8_t>&bytes) { fake::incoming.insert(fake::incoming.end(),bytes.begin(),bytes.end()); }
std::vector<uint8_t> command(uint8_t opcode,uint32_t seq) {
  size_t n=opcode==6?53:fleet::commandSize(opcode);
  std::vector<uint8_t> bytes(26+n);
  fleet::header(bytes.data(),fleet::COMMAND,n,guard.id,guard.session,seq,nowMs);
  auto*p=bytes.data()+26; p[0]=opcode;
  memcpy(p+(opcode==6?1:fleet::tokenOffset(opcode)),RRV2_FLEET_TOKEN,32);
  if(opcode==fleet::DRIVE) { p[1]=10;p[2]=20;fleet::put(p+3,100,2); }
  if(opcode==fleet::SENSORS) p[1]=1;
  if(opcode==6) { fleet_contract::Offer offer;offer.min_version=offer.max_version=2;assert(fleet_contract::encodeOffer(offer,p+33,20)); }
  return bytes;
}
std::vector<uint8_t> v2(uint8_t kind,uint32_t seq,bool wrongBoot=false) {
  std::vector<uint8_t> payload(kind==8?20:kind==9?41:93);
  if(kind==8) { fleet_contract::Offer o;o.min_version=o.max_version=2;assert(fleet_contract::encodeOffer(o,payload.data(),20)); }
  else if(kind==9) { payload[0]=3;fleet::put(payload.data()+1,1,8);memcpy(payload.data()+9,RRV2_FLEET_TOKEN,32); }
  else { payload[0]=fleet::STOP;memcpy(payload.data()+1,RRV2_FLEET_TOKEN,32); }
  fleet_contract::Frame f;f.version=2;f.kind=kind;f.seq=seq;f.robot_id=guard.id;
  f.session_id=guard.session;f.boot_id=bootId+(wrongBoot?1:0);f.payload=payload.data();f.size=payload.size();
  std::vector<uint8_t> bytes(34+payload.size());size_t n=0;
  assert(fleet_contract::encode(f,bytes.data(),bytes.size(),n));return bytes;
}
void welcome() { feed(command(fleet::WELCOME,1));poll();assert(sock>=0&&guard.welcomed); }
void upgrade() {
  start(true);welcome();feed(command(6,2));poll();poll();
  assert(sock>=0 && policy.version()==2 && deferred);
  feed(v2(8,3));poll();poll();assert(sock>=0 && sessionMode==protocol::Mode::active && !deferred);
}
bool saw(diagnostics::Detail detail) {
  diagnostics::Event events[diagnostics::kEventCapacity];diagnostics::Loss loss;
  size_t n=diagnostics::replay(0,events,diagnostics::kEventCapacity,loss);
  for(size_t i=0;i<n;++i) if(events[i].detail==detail) return true;
  return false;
}
void closed(diagnostics::Detail detail) {
  assert(sock<0 && !guard.welcomed && !fake::moving && fake::stops>0);
  assert(saw(detail) && uint32_t(retryAt-nowMs)>=500 && uint32_t(retryAt-nowMs)<=1000);
}
int main(int argc,char**argv) {
  assert(argc==2);std::string mode=argv[1];
  static_assert(fleet::MAX_LEASE_MS==350 && fleet::MAX_COMMAND_AGE_MS==500,"motion bounds changed");
  if(mode.find("wrap")!=std::string::npos) {nowMs=UINT32_MAX-2500;nowUs=uint64_t(nowMs)*1000;}
  if(mode=="invalid-config" || mode=="wrong-config-robot") {
    fake::configured=true;fake::badConfig=mode=="invalid-config";fake::wrongRobot=!fake::badConfig;
    start();assert(!fake::sockets && sock<0 && saw(diagnostics::Detail::policy_rejected));return 0;
  }
  if(mode.find("connect-")==0 || mode=="configured-connect" || mode=="handshake-independent" || mode=="require-timeout") {
    fake::connectError=EINPROGRESS;
    if(mode=="configured-connect") {fake::configured=true;fake::configMs=7000;}
    if(mode=="require-timeout") fake::mode=protocol::NegotiationMode::require_v2;
    start(mode=="require-timeout");assert(connecting);
    if(mode=="configured-connect") {
      fake::configMs=100;advance(7000);poll();assert(connecting);advance(1);poll();closed(diagnostics::Detail::connect_timeout);return 0;
    }
    if(mode=="connect-timeout"||mode=="connect-wrap"||mode=="connect-late-ready") {
      advance(5000);poll();assert(connecting);advance(1);
      if(mode=="connect-late-ready")fake::ready=1;
      poll();closed(diagnostics::Detail::connect_timeout);return 0;
    }
    advance(mode=="connect-latency"?3000:4900);poll();assert(connecting);
    fake::ready=1;poll();assert(!connecting&&sock>=0);
    if(mode=="require-timeout") {advance(4999);poll();assert(sock>=0);advance(1);poll();closed(diagnostics::Detail::policy_rejected);return 0;}
    advance(mode=="connect-latency"?3000:5000);welcome();assert(sock>=0);return 0;
  }
  if(mode=="configured-handshake") {
    fake::configured=true;fake::configMs=7000;start();fake::configMs=100;
    advance(7000);welcome();assert(sock>=0);return 0;
  }
  if(mode.find("welcome-")==0 || mode=="handshake-activity") {
    start();
    if(mode=="handshake-activity") {advance(3000);feed(command(fleet::STOP,1));poll();assert(sock>=0&&!guard.welcomed);advance(2001);feed(command(fleet::WELCOME,2));}
    else {advance(mode.find("late")!=std::string::npos?5001:5000);feed(command(fleet::WELCOME,1));}
    poll();
    if(mode.find("late")!=std::string::npos || mode=="handshake-activity") closed(diagnostics::Detail::welcome_timeout);
    else assert(sock>=0&&guard.welcomed);
    return 0;
  }
  if(mode.find("negotiation-")==0) {
    start(true);welcome();feed(command(6,2));poll();poll();assert(policy.version()==2&&deferred);
    if(mode=="negotiation-latency") {advance(3000);feed(v2(8,3));poll();poll();assert(sock>=0&&!deferred&&sessionMode==protocol::Mode::active);}
    else if(mode=="negotiation-timeout") {advance(5000);feed(v2(8,3));poll();closed(diagnostics::Detail::policy_rejected);}
    else {advance(4999);fake::sendAdvance=2;feed(v2(8,3));poll();closed(diagnostics::Detail::policy_rejected);assert(!actionsPending);}
    return 0;
  }
  if(mode.find("v2-")==0) {
    upgrade();advance(9000);
    if(mode=="v2-wrong-boot"||mode=="v2-wrong-auth") {
      auto b=v2(5,4,mode=="v2-wrong-boot");if(mode=="v2-wrong-auth")b[35]='x';feed(b);poll();closed(diagnostics::Detail::authentication_rejected);return 0;
    }
    if(mode=="v2-sequence-wrap") {
      feed(v2(5,0x7fffffff));poll();feed(v2(5,0xfffffffd));poll();advance(9000);feed(v2(5,1));poll();assert(sock>=0&&observedRxSeq==1);return 0;
    }
    feed(v2(mode=="v2-domain-rejection"?9:5,4));poll();assert(sock>=0&&lastPeerAt==nowMs);
    assert(fake::typed==(mode=="v2-domain-rejection"?0:1) && fake::drives==0);
    if(mode=="v2-replay") {advance(9000);feed(v2(5,4));poll();advance(1001);poll();closed(diagnostics::Detail::peer_timeout);}
    else {advance(10000);poll();assert(sock>=0);advance(1);poll();closed(diagnostics::Detail::peer_timeout);}
    return 0;
  }
  fake::optionFailure=mode=="keepalive-failure";
  start();welcome();
  if(mode=="keepalive"||mode=="keepalive-failure") {
    for(auto expected:std::vector<fake::Option>{{SOL_SOCKET,SO_KEEPALIVE,1},{IPPROTO_TCP,TCP_KEEPIDLE,5},{IPPROTO_TCP,TCP_KEEPINTVL,2},{IPPROTO_TCP,TCP_KEEPCNT,3}}) {
      assert(std::any_of(fake::options.begin(),fake::options.end(),[&](fake::Option got){return got.level==expected.level&&got.name==expected.name&&got.value==expected.value;}));
    }
    assert(saw(diagnostics::Detail::socket_error)==fake::optionFailure);
    advance(10000);poll();assert(sock>=0);advance(1);poll();closed(diagnostics::Detail::peer_timeout);return 0;
  }
  if(mode=="progress") {
#ifndef RRV2_NETWORK_TX_QUEUE_VERSION
    constexpr bool messageQueue = false;
#else
#define T09A_QUEUE_TEXT_INNER(value) #value
#define T09A_QUEUE_TEXT(value) T09A_QUEUE_TEXT_INNER(value)
    constexpr char queueVersion[] = T09A_QUEUE_TEXT(RRV2_NETWORK_TX_QUEUE_VERSION);
    static_assert(sizeof(queueVersion)==2 && (queueVersion[0]=='0' || queueVersion[0]=='1'),
                  "queue fixture requires exact version 0 or 1");
    constexpr bool messageQueue = queueVersion[0]=='1';
#undef T09A_QUEUE_TEXT
#undef T09A_QUEUE_TEXT_INNER
#endif
    fake::sendLimit=100;fleetSendLog(std::string(4000,'x').c_str());
    if (messageQueue) {
      // Pin one byte before replay admission: an entirely unsent ordinary LOG
      // may be reclaimed, while this active frame must remain an actual backlog.
      fake::sendLimit=1;advance(25);poll();
      assert(sock>=0 && txSize==4026 && txSent==1 && sendProgressAt==nowMs);
      fake::sendLimit=100;
    }
    for(uint32_t seq=2;seq<=7;++seq) {advance(3000);feed(command(fleet::SENSORS,seq));poll();assert(sock>=0&&txSize>txSent&&sendProgressAt==nowMs);}
    fake::sendLimit=0;advance(5000);poll();assert(sock>=0);advance(1);poll();closed(diagnostics::Detail::send_stall);return 0;
  }
  if(mode=="stall"||mode=="stall-wrap"||mode=="zero-write"||mode=="append-no-progress") {
    fake::sendLimit=0;fake::zeroWrite=mode=="zero-write";fleetSendLog("small pending packet");
    if(mode=="append-no-progress") {advance(3000);fleetSendLog("new bytes cannot extend deadline");poll();}
    advance(mode=="append-no-progress"?2000:5000);poll();assert(sock>=0);advance(1);poll();closed(diagnostics::Detail::send_stall);return 0;
  }
  if(mode=="reconnect-reset") {
    uint32_t previous=guard.session;advance(9999);fleetStopSession();
    const uint32_t wait=retryAt-nowMs;assert(wait>=500&&wait<=1000);
    advance(wait-1);poll();assert(sock<0);advance(1);poll();assert(guard.session!=previous);welcome();
    advance(10000);poll();assert(sock>=0);advance(1);poll();closed(diagnostics::Detail::peer_timeout);return 0;
  }
  if(mode=="activity") {
    feed(command(fleet::DRIVE,2));poll();assert(fake::moving&&fake::drives==1&&fake::leaseMs==100);
    const uint32_t leaseAt=fake::leaseAt;
    for(uint32_t seq=3;seq<=7;++seq) {advance(3000);feed(command(fleet::SENSORS,seq));poll();assert(sock>=0&&!fake::moving&&fake::drives==1&&fake::leaseAt==leaseAt&&lastPeerAt==nowMs);}
    return 0;
  }
  if(mode=="sequence-wrap") {
    feed(command(fleet::STOP,0x7ffffffe));poll();feed(command(fleet::STOP,0xfffffffc));poll();advance(9000);feed(command(fleet::SENSORS,1));poll();assert(sock>=0&&observedRxSeq==1);return 0;
  }
  if(mode=="stale-drive"||mode=="lease-bound") {
    auto b=command(fleet::DRIVE,2);
    if(mode=="stale-drive")advance(501);else fleet::put(b.data()+29,351,2);
    const uint32_t last=lastPeerAt;feed(b);poll();assert(sock>=0&&!fake::drives&&lastPeerAt==last);
    b=command(fleet::DRIVE,3);fleet::put(b.data()+29,350,2);feed(b);poll();assert(fake::drives==1&&fake::leaseMs==350);advance(351);poll();assert(!fake::moving&&sock>=0);return 0;
  }
  if(mode=="bad-auth"||mode=="bad-identity"||mode=="bad-framing") {
    auto b=command(fleet::SENSORS,2);if(mode=="bad-auth")b.back()='x';else if(mode=="bad-identity")fleet::put(b.data()+6,124,8);else b[0]='x';
    advance(9000);feed(b);poll();
    if(mode=="bad-framing") {closed(diagnostics::Detail::framing_rejected);return 0;}
    assert(sock>=0&&lastPeerAt==handshakeAt);advance(1001);poll();closed(diagnostics::Detail::peer_timeout);return 0;
  }
  if(mode=="partial-no-activity") {auto b=command(fleet::SENSORS,2);b.resize(30);advance(9000);feed(b);poll();assert(rxSize==30&&lastPeerAt==handshakeAt);advance(1001);}
  else if(mode=="replay-no-activity") {advance(9000);feed(command(fleet::WELCOME,1));poll();assert(lastPeerAt==handshakeAt);advance(1001);}
  else if(mode=="peer-late") {advance(10001);feed(command(fleet::SENSORS,2));}
  else {assert(mode=="peer-silence"||mode=="peer-wrap");advance(10000);poll();assert(sock>=0);advance(1);}
  poll();closed(diagnostics::Detail::peer_timeout);
}
