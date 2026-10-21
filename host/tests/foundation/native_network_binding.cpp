#include <cassert>
#include <algorithm>
#include <deque>
#include <string>
#include <vector>
#include "protocol/session.h"
#include "network/fleet_network.cpp" // actual production caller; fake SDK only
uint32_t nowMs=100;
Esp ESP; Wifi WiFi; Ota ArduinoOTA;
namespace fake {
std::string mode="legacy";
std::vector<std::string> trace;
bool failEncode=false, failSelect=false, badCapacity=false, missingStamp=false;
protocol::ProtocolContext lastContext={};
uint8_t producer[100]={};
protocol::FeatureHooks bound;
std::deque<uint8_t> incoming;
std::vector<uint8_t> wire;
size_t recvLimit=10000, sendLimit=10000;
bool sendError=false, recvEnd=false;
int drives=0, stops=0, configs=0, controls=0, navigations=0;
int configReads=0, stateReads=0, stampReads=0, receivedEvents=0;
bool rejectEvent=false;
int32_t statePwm=25;
uint32_t lastSampleSeq=0;
uint8_t lastSampleKind=0,lastSensor=0;
protocol::Identity completionId={};
}
extern "C" int test_socket(int,int,int) { return 999; }
extern "C" int test_connect(int,const struct sockaddr*,socklen_t) { return 0; }
extern "C" int test_setsockopt(int,int,int,const void*,socklen_t) { return 0; }
extern "C" int test_getsockopt(int,int,int,void *p,socklen_t*) { *static_cast<int*>(p)=0; return 0; }
extern "C" ssize_t test_recv(int,void *p,size_t n,int) {
  assert(n>0 && n<=4130);
  if (fake::incoming.empty()) { errno=EAGAIN; return fake::recvEnd ? 0 : -1; }
  n=std::min(n,std::min(fake::recvLimit,fake::incoming.size()));
  auto bytes=static_cast<uint8_t*>(p);
  for(size_t i=0;i<n;++i) { bytes[i]=fake::incoming.front();fake::incoming.pop_front(); }
  return n;
}
extern "C" ssize_t test_send(int,const void *p,size_t n,int) {
  if(fake::sendError) { errno=EPIPE;return -1; }
  if(!fake::sendLimit) { errno=EAGAIN;return -1; }
  n=std::min(n,fake::sendLimit);
  const auto bytes=static_cast<const uint8_t*>(p);
  fake::wire.insert(fake::wire.end(),bytes,bytes+n); fake::trace.push_back("write"); return n;
}
void drive(int,int,uint16_t) { ++fake::drives; fake::trace.push_back("drive"); }
void speed(int16_t,int16_t,uint16_t) { ++fake::drives; fake::trace.push_back("speed"); }
void stopCallback() { ++fake::stops; fake::trace.push_back("stop"); }
void configure(const FleetSpeedConfig &) { ++fake::configs; }
protocol::Result controlRequest(const protocol::FeatureRequest &r,protocol::FeatureReplyBuffer &out) {
  assert(protocol::valid(r) && r.kind!=protocol::RequestKind::reservation); ++fake::controls;
  const auto meta=r.kind==protocol::RequestKind::config ? r.config.meta :
    r.kind==protocol::RequestKind::authority ? r.authority.meta : r.motion.meta;
  assert(meta.identity.robot_id==guard.id && meta.identity.boot_id==bootId && meta.identity.session_id==guard.session);
  fake::completionId=meta.identity;
  protocol::FeatureEvent e={};e.kind=protocol::FeatureKind::command;e.command={meta,0};
  assert(out.publish(&e,1));return {protocol::Code::ok};
}
protocol::Result navigationRequest(const protocol::WireReservation &r,protocol::FeatureReplyBuffer &out) {
  assert(protocol::valid(r));++fake::navigations;
  protocol::FeatureEvent e={};e.kind=protocol::FeatureKind::reservation;e.reservation=r;
  memcpy(fake::producer,"path",4); e.reservation.path_id={reinterpret_cast<char*>(fake::producer),4};
  assert(out.publish(&e,1));return {protocol::Code::ok};
}
protocol::Result receivedEvent(const protocol::FeatureEvent &e) {
  ++fake::receivedEvents;
  assert(e.kind==protocol::FeatureKind::reservation && protocol::equal(e.reservation.path_id,{"path",4}));
  return fake::rejectEvent ? protocol::Result{protocol::Code::ok, {nullptr,1}} : protocol::Result{protocol::Code::ok};
}
bool revision(protocol::Revision &out) { out={};out.config_epoch=7;return true; }
bool config(protocol::PolicyConfig &out) { ++fake::configReads;out={};out.robot_id=123;out.connect_timeout_ms=4567;return true; }
protocol::Result state(protocol::StateSample &out) {
  ++fake::stateReads;
  out={};out.encoder_left=101;out.encoder_right=-202;out.pwm_left=fake::statePwm;out.pwm_right=-26;
  out.stamp={9001,876543,{7,8,{}}};sensors::retention::stateBody(out);return {protocol::Code::ok};
}
bool stamp(uint8_t kind,uint8_t sensor,uint32_t seq,protocol::SampleStamp &out) {
  ++fake::stampReads;fake::lastSampleSeq=seq;fake::lastSampleKind=kind;fake::lastSensor=sensor;
  out={uint64_t(seq)+1000,uint64_t(seq)*100,{7,8,{}}};return !fake::missingStamp;
}
void poll() { fleetPoll(11,22,0,0,true,true,999); }
void pump(int loops=100) { for(int i=0;i<loops && sock>=0;++i) { ++nowMs;poll(); } }
void start() {
  protocol::FeatureHooks hooks;hooks.control=controlRequest;hooks.navigation=navigationRequest;
  hooks.received=receivedEvent;hooks.read_revision=revision;hooks.read_config=config;hooks.capture_state=state;hooks.sample_stamp=stamp;
  fleetBegin(drive,stopCallback,speed,configure,hooks);poll();
  protocol::ProtocolContext ctx;assert(context(ctx));
  assert(sock>=0 && fake::configReads>0 && ctx.connect_timeout_ms==4567);
  assert(ctx.identity.connected.boot_id==bootId && bootId);
}
std::vector<uint8_t> command(uint8_t op,uint32_t seq=1,bool good=true) {
  const size_t n=fleet::commandSize(op);std::vector<uint8_t> bytes(26+n);
  fleet::header(bytes.data(),fleet::COMMAND,n,guard.id,guard.session,seq,nowMs);
  auto p=bytes.data()+26;p[0]=op;
  if(op==fleet::DRIVE) { p[1]=10;p[2]=20;fleet::put(p+3,100,2); }
  if(op==fleet::DRIVE_SPEED) { fleet::put(p+1,123,2);fleet::put(p+3,uint16_t(-456),2);fleet::put(p+5,100,2); }
  if(op==fleet::SENSORS)p[1]=1;
  memcpy(p+fleet::tokenOffset(op),RRV2_FLEET_TOKEN,32);
  if(!good)p[fleet::tokenOffset(op)]='x';return bytes;
}
void feed(const std::vector<uint8_t>& bytes) { fake::incoming.insert(fake::incoming.end(),bytes.begin(),bytes.end()); }
std::vector<fleet_contract::Frame> frames() {
  std::vector<fleet_contract::Frame> result;size_t at=0;
  while(at<fake::wire.size()) {
    assert(fake::wire.size()-at>=26);const uint8_t *p=fake::wire.data()+at;
    const size_t n=(p[2]==1 ? 26 : 34)+fleet::get(p+4,2);fleet_contract::Frame f;
    assert(at+n<=fake::wire.size() && fleet_contract::decode(p,n,f,true));result.push_back(f);at+=n;
  }
  return result;
}
void welcome() { feed(command(fleet::WELCOME));poll();assert(fleetOwnsMotors()); }
void upgrade() {
  fake::mode="upgrade";feed(command(fleet::WELCOME));poll();pump();
  assert(policy.version()==2 && fleetOwnsMotors() && sock>=0);
}
std::vector<uint8_t> typed(uint8_t kind,uint32_t seq=10,bool good=true) {
  std::vector<uint8_t> payload(kind==9 ? 41 : kind==10 ? 87 : kind==fleet::COMMAND ? 93 : 1);
  size_t offset=1;
  if(kind==9) { payload[0]=3;offset=9; }
  if(kind==fleet::COMMAND)payload[0]=fleet::STOP;
  if(kind!=12) { memcpy(payload.data()+offset,RRV2_FLEET_TOKEN,32); if(!good)payload[offset]='x'; }
  fleet_contract::Frame f;f.version=2;f.kind=kind;f.robot_id=guard.id;f.boot_id=bootId;f.session_id=guard.session;
  f.seq=seq;f.payload=payload.data();f.size=payload.size();std::vector<uint8_t> bytes(34+payload.size());size_t n;
  assert(fleet_contract::encode(f,bytes.data(),bytes.size(),n));return bytes;
}
void checkSequence() {
  uint32_t previous=0;for(auto &f:frames()) { assert(f.seq==previous+1); previous=f.seq; }
}
// BEGIN queue completion expectations: independently compiled by provider tests.
#define RRV2_QUEUE_STRING_IMPL(value) #value
#define RRV2_QUEUE_STRING(value) RRV2_QUEUE_STRING_IMPL(value)
#ifdef RRV2_NETWORK_TX_QUEUE_VERSION
static_assert(sizeof(RRV2_QUEUE_STRING(RRV2_NETWORK_TX_QUEUE_VERSION))==2 &&
              (RRV2_QUEUE_STRING(RRV2_NETWORK_TX_QUEUE_VERSION)[0]=='0' ||
               RRV2_QUEUE_STRING(RRV2_NETWORK_TX_QUEUE_VERSION)[0]=='1'),
              "unsupported network TX queue version: exact integer 0 or 1 required");
constexpr bool priorityQueue = RRV2_QUEUE_STRING(RRV2_NETWORK_TX_QUEUE_VERSION)[0]=='1';
#else
constexpr bool priorityQueue = false;
#endif
#undef RRV2_QUEUE_STRING
#undef RRV2_QUEUE_STRING_IMPL
void assertCompletion(const std::vector<fleet_contract::Frame> &outgoing, size_t first,
                      uint64_t robot, uint64_t boot, uint32_t session) {
  if (!priorityQueue) {
    // Exact legacy final-position characterization remains meaningful.
    assert(outgoing.back().kind==12 && outgoing.back().size==4 && memcmp(outgoing.back().payload,"path",4)==0);
    return;
  }
  assert(first<outgoing.size());
  uint32_t previous=0;
  for(const auto &f:outgoing) {assert(f.seq==previous+1);previous=f.seq;}
  bool ackSeen=false, reservationSeen=false;
  for(size_t i=first;i<outgoing.size();++i) {
    const auto &f=outgoing[i];
    assert(fleet_contract::valid(f) && f.version==2 && f.robot_id==robot &&
           f.boot_id==boot && f.session_id==session);
    if(f.kind==fleet::ACK) {
      const uint8_t expected[]={10,0,0,0,0};
      assert(!ackSeen && !reservationSeen && f.size==sizeof(expected) &&
             memcmp(f.payload,expected,sizeof(expected))==0);
      ackSeen=true;
    } else if(f.kind==12) {
      assert(ackSeen && !reservationSeen && f.size==4 && memcmp(f.payload,"path",4)==0);
      reservationSeen=true;
    } else {
      assert(reservationSeen); // only validated trailing non-control frames
      if(f.kind==fleet::STATE) {
        // Exact measurement/STATE values supplied by this fixture, including its
        // fake policy stamp and zero active hash; no invented sensor producer.
        uint8_t expected[76]={};
        fleet::put(expected,9001,8);fleet::put(expected+8,876543,8);
        fleet::put(expected+16,7,4);fleet::put(expected+20,8,4);
        fleet::put(expected+56,101,4);fleet::put(expected+60,uint32_t(-202),4);
        expected[64]=25;expected[65]=uint8_t(-26);expected[66]=uint8_t(-40);expected[67]=3;
        fleet::put(expected+68,200000,4);fleet::put(expected+72,999,4);
        assert(f.size==sizeof(expected) && memcmp(f.payload,expected,sizeof(expected))==0);
      } else {
        // Existing LOG contract: bounded redacted UTF-8, no private RRD1 codec.
        assert(f.kind==fleet::LOG && f.size>0 && f.size<=1024 && f.payload);
        for(size_t at=0;at<f.size;) {
          const uint8_t lead=f.payload[at];
          const size_t bytes=lead<0x80?1:(lead&0xe0)==0xc0?2:(lead&0xf0)==0xe0?3:(lead&0xf8)==0xf0?4:1;
          assert(bytes<=f.size-at && protocol::valid(protocol::Text{
              reinterpret_cast<const char*>(f.payload+at),bytes}));
          at+=bytes;
        }
        const auto token=reinterpret_cast<const uint8_t*>(RRV2_FLEET_TOKEN);
        assert(std::search(f.payload,f.payload+f.size,token,token+32)==f.payload+f.size);
      }
    }
  }
  assert(ackSeen && reservationSeen);
}
// END queue completion expectations.

int main(int argc,char **argv) {
// Provider compatibility: no marker retains the original deadlines exactly.
#if !defined(RRV2_NETWORK_DEADLINES_VERSION)
constexpr uint32_t sendDeadlineMs = 1500, handshakeDeadlineMs = 2000;
#elif RRV2_NETWORK_DEADLINES_VERSION == 1
constexpr uint32_t sendDeadlineMs = 5000, handshakeDeadlineMs = 4567;
#else
#error Unsupported network deadline contract version
#endif

  assert(argc==2);const std::string scenario=argv[1];start();
  static_assert(sizeof(tx)==8192,"legacy TX budget");
  static_assert(protocol::kLegacyReceiveCapacity==76,"legacy RX admission");
  static_assert(sizeof(actions)<=9216 && sizeof(replies)<=8704,"static owned action budgets");
  assert(policy.receive_capacity()==76);
  if(scenario=="legacy") {
    const auto hello=frames();assert(hello.size()==1 && hello[0].kind==fleet::HELLO && hello[0].size==84);
#include "../fixtures/wire/heartbeat_expectations.h"
    assert(fleet::get(hello[0].payload,4)==(7|keepaliveCapability) && memcmp(hello[0].payload+4,RRV2_FLEET_TOKEN,32)==0);
    welcome();feed(command(fleet::DRIVE,2));feed(command(fleet::DRIVE_SPEED,3));poll();
    assert(fake::drives==2 && fake::stops==1);
    feed(command(fleet::SENSORS,4));poll();assert(fleetSensorsWanted());
    float q[4]={},v[3]={};fleetSetCapability(FLEET_CAP_IMU,true);fleetSendImu(123,q,v,v,2);
    uint8_t tof[6]={1,1,9,0,0,0};fleetSendTof(2,tof,sizeof(tof));fleetSendLog("log");nowMs+=25;poll();
    assert(fake::stampReads==0 && fake::stateReads==0);
    bool tofSeen=false;for(auto &f:frames())if(f.kind==fleet::TOF) {tofSeen=true;assert(f.payload[0]==2 && memcmp(f.payload+1,tof,6)==0);}
    assert(tofSeen);checkSequence();
  } else if(scenario=="errors") {
    welcome();const size_t received=fake::trace.size();int stops=fake::stops;
    std::vector<std::vector<uint8_t>> bad;
    bad.push_back(command(fleet::DRIVE,2,false));
    auto wrong=command(fleet::DRIVE,2);fleet::put(wrong.data()+6,0,8);bad.push_back(wrong);
    wrong=command(fleet::DRIVE,2);fleet::put(wrong.data()+14,0,4);bad.push_back(wrong);
    wrong=command(fleet::DRIVE,2);wrong[26]=99;bad.push_back(wrong);
    bad.push_back(command(fleet::WELCOME,1));
    for(auto &b:bad) {feed(b);poll();assert(sock>=0);}
    assert(fake::drives==0 && fake::stops==stops+5);
    assert(std::count(fake::trace.begin()+received,fake::trace.end(),"receive-stopped")==0);
    auto f=frames();int errors=0;for(auto &a:f)if(a.kind==fleet::ACK && a.payload[4]!=0)++errors;
    assert(errors==5 && f.back().payload[4]==fleet::EXPIRED);
  } else if(scenario=="framing") {
    fake::recvLimit=1;feed(command(fleet::WELCOME));pump(63);assert(fleetOwnsMotors());
    fake::recvLimit=10000;feed(command(fleet::DRIVE,2));feed(command(fleet::DRIVE,3));poll();assert(fake::drives==2);
    auto large=command(fleet::STOP,4);fleet::put(large.data()+4,51,2);feed(large);poll();assert(sock<0);
    assert(rxSize==0 && txSize==0);
  } else if(scenario=="upgrade") {
    fake::mode="upgrade";fake::sendLimit=1;feed(command(fleet::WELCOME));poll();
    assert(actionsPending && !fleetOwnsMotors() && policy.version()==1);
    memset(fake::producer,'X',sizeof(fake::producer));pump(60);
    assert(policy.version()==2 && fleetOwnsMotors());fake::sendLimit=10000;nowMs+=25;poll();
    const auto f=frames();assert(f[1].kind==fleet::LOG && f[1].size==2 && memcmp(f[1].payload,"AB",2)==0);
    assert(f[2].kind==fleet::LOG && f[2].payload[0]=='B');checkSequence();
    assert(std::all_of(tx,tx+sizeof(tx),[](uint8_t x){return x==0;}));
    const size_t before=fake::wire.size();auto downgrade=command(fleet::STOP,4);feed(downgrade);poll();assert(sock<0 && fake::wire.size()==before);
  } else if(scenario=="preexisting") {
    welcome();fake::sendLimit=0;fleetSendLog("pending");assert(txSize>0);
    fake::mode="bare-upgrade";poll();assert(actionsPending && policy.version()==1);
    fake::sendLimit=1;pump(10);assert(policy.version()==1);fake::sendLimit=10000;pump();
    assert(policy.version()==2);checkSequence();
  } else if(scenario=="failures") {
    fake::mode="upgrade";fake::sendLimit=0;feed(command(fleet::WELCOME));poll();
    fake::sendError=true;poll();assert(sock<0 && !fleetOwnsMotors() && fake::stops==1);
    assert(std::find(fake::trace.begin(),fake::trace.end(),"select")==fake::trace.end());
    assert(!actionsPending && actions.view().count==0 && txSize==0);
    const uint64_t originalBoot=bootId;fake::sendError=false;fake::sendLimit=10000;nowMs+=2000;poll();assert(bootId==originalBoot);
    fake::mode="upgrade";fake::failSelect=true;feed(command(fleet::WELCOME));poll();pump();assert(sock<0 && !fleetOwnsMotors());
  } else if(scenario=="dispatch") {
    upgrade();for(uint8_t kind:{uint8_t(9),uint8_t(10),uint8_t(fleet::COMMAND),uint8_t(12)}) {feed(typed(kind));poll();pump(5);}
    assert(fake::controls==3 && fake::navigations==1);
    feed(typed(9,11,false));poll();assert(sock<0 && fake::controls==3 && fake::navigations==1);
  } else if(scenario=="samples") {
    upgrade();float q[4]={1,2,3,4},v[3]={5,6,7};fleetSetCapability(FLEET_CAP_IMU,true);
    auto &broker=sensors::capture::broker();assert(broker.publish(broker.proof(),{}));const auto ticket=broker.begin().serial;
    protocol::SampleStamp imuStamp={1055,5500,{7,8,{}}};fleetSendStampedImu(55,q,v,v,2,&imuStamp,ticket);
    uint8_t tof[8]={1,1,77,0,0,0,8,9};protocol::SampleStamp tofStamp={1077,7700,{7,8,{}}};fleetSendStampedTof(2,tof,8,&tofStamp,ticket);
    assert(fake::stampReads==0);
    memset(tof,0,sizeof(tof));nowMs+=50;poll();
    bool sawTof=false,sawImu=false,sawState=false;
    for(auto &f:frames())if(f.version==2) {
      if(f.kind==fleet::TOF) { sawTof=true;assert(fleet::get(f.payload,8)==1077 && fleet::get(f.payload+8,8)==7700 && f.payload[56]==2 && f.payload[59]==77); }
      if(f.kind==fleet::IMU) { sawImu=true;assert(fleet::get(f.payload,8)==1055 && fleet::get(f.payload+56,4)==55); }
      if(f.kind==fleet::STATE) {sawState=true;assert(fleet::get(f.payload,8)==9001 && fleet::get(f.payload+56,4)==101 && int32_t(fleet::get(f.payload+60,4))==-202 && f.payload[64]==25);}
    }
    assert(sawTof && sawImu && sawState);const auto dropped=fleetDroppedFrames();
    fake::missingStamp=true;fleetSendImu(56,q,v,v,0);assert(fleetDroppedFrames()==dropped+1);
    fake::statePwm=128;nowMs+=50;poll();assert(fleetDroppedFrames()==dropped+2);checkSequence();
  } else if(scenario=="completion") {
    upgrade();feed(typed(9));poll();pump(5);
    const size_t completionStart=frames().size();
    protocol::FeatureEvent e={};e.kind=protocol::FeatureKind::command;e.command={{fake::completionId,10},0};
    assert(fleetEmitFeature(e).accepted);
    protocol::FeatureEvent reservation={};reservation.kind=protocol::FeatureKind::reservation;
    reservation.reservation.meta={fake::completionId,11};reservation.reservation.action=protocol::ReservationAction::request;
    reservation.reservation.coordinator_epoch=1;reservation.reservation.owner_id=2;
    memcpy(fake::producer,"path",4);reservation.reservation.path_id={reinterpret_cast<char*>(fake::producer),4};
    assert(fleetEmitFeature(reservation).accepted);memset(fake::producer,'X',4);
    nowMs+=25;poll();checkSequence();auto outgoing=frames();
    assertCompletion(outgoing,completionStart,guard.id,bootId,guard.session);
    const uint64_t boot=bootId;fleetStopSession();nowMs+=2000;poll();assert(bootId==boot);
    auto result=fleetEmitFeature(e);assert(!result.accepted && result.reason.value==protocol::Code::stale);
    assert(replies.view().count==0);
  } else if(scenario=="stopped") {
    welcome();feed(command(fleet::DRIVE,2));feed(command(fleet::STOP,3));poll();
    const auto moving=std::find(fake::trace.begin(),fake::trace.end(),"receive-moving");assert(moving!=fake::trace.end());
  } else if(scenario=="bounds") {
    fake::badCapacity=true;poll();assert(sock<0);
    fake::badCapacity=false;nowMs+=2000;poll();
    auto truncated=command(fleet::WELCOME);truncated.resize(30);feed(truncated);poll();
    assert(sock>=0 && rxSize==30 && rxWant==63);
    fake::recvEnd=true;poll();assert(sock<0 && rxSize==0);
  } else if(scenario=="deliver") {
    upgrade();fake::mode="deliver";fake::sendLimit=0;feed(typed(12));poll();assert(actionsPending);
    memset(fake::producer,'X',sizeof(fake::producer));assert(fake::receivedEvents==0);
    fake::sendLimit=10000;poll();assert(fake::receivedEvents==1 && sock>=0);
    fake::rejectEvent=true;feed(typed(12));poll();pump(5);assert(sock<0 && fake::receivedEvents==2);
  } else if(scenario=="close") {
    fake::mode="close-action";feed(command(fleet::WELCOME));poll();assert(sock<0 && !fleetOwnsMotors());
  } else if(scenario=="identity") {
    upgrade();auto wrong=typed(9);fleet::put(wrong.data()+26,bootId+1,8);feed(wrong);poll();
    assert(sock<0 && fake::controls==0);
  } else if(scenario=="encode-failure") {
    fake::mode="upgrade";fake::failEncode=true;feed(command(fleet::WELCOME));poll();
    assert(sock<0 && !fleetOwnsMotors() && !actionsPending);
  } else if(scenario=="overflow") {
    welcome();fake::sendLimit=0;std::string large(4000,'x');fleetSendLog(large.c_str());fleetSendLog(large.c_str());
    const auto dropped=fleetDroppedFrames();const auto seq=txSeq;fleetSendLog(large.c_str());
    assert(sock>=0 && fleetDroppedFrames()==dropped+1 && txSeq==seq);
    nowMs+=sendDeadlineMs;poll();assert(sock>=0);++nowMs;poll();assert(sock<0);
  } else if(scenario=="deadlines") {
    nowMs+=handshakeDeadlineMs;poll();assert(sock>=0);++nowMs;poll();assert(sock<0); // independent configured WELCOME deadline in v1
    nowMs+=2000;poll();fake::mode="hold";feed(command(fleet::WELCOME));poll();
    nowMs+=2001;poll();assert(sock>=0 && !fleetOwnsMotors() && deferred);
    nowMs+=2567;poll();assert(sock<0 && !deferred); // context's exact 4567 ms budget
    nowMs+=2000;fake::mode="upgrade";poll();fake::sendLimit=0;feed(command(fleet::WELCOME));poll();
    assert(actionsPending && !fleetOwnsMotors());fake::mode="pending-timeout";
    nowMs+=50;poll();assert(actionsPending && !fleetOwnsMotors()); // empty tick cannot resume
    nowMs+=51;poll();assert(sock<0 && !actionsPending && actions.view().count==0);
  } else if(scenario=="suppress") {
    fake::mode="suppress";feed(command(fleet::WELCOME));poll();pump(5);
    assert(!fleetOwnsMotors() && fake::stops==0 && frames().size()==1 && pendingLegacy==Legacy::none);
  } else assert(false);
}
