#include <cassert>
#include <algorithm>
#include <deque>
#include <string>
#include <vector>
#include <fcntl.h>
#include <cstdlib>
#include "network/fleet_network.cpp"

uint32_t nowMs=100;
Esp ESP; Wifi WiFi; Ota ArduinoOTA;
namespace fake {
uint32_t random=1, fixed=0;
bool fixedRandom=false;
bool automatic=true, radioInFlight=false, first=true, cancelFailure=false, socketFailure=false;
int begins=0,cancels=0,subattempts=0,sockets=0,lastSocket=-1,connectError=0,stops=0;
std::vector<uint32_t> beginTimes;
std::deque<uint8_t> incoming;
std::vector<uint8_t> outgoing;
}
uint32_t test_random() { if(fake::fixedRandom) return fake::fixed; fake::random=fake::random*1664525u+1013904223u;return fake::random; }
void test_auto(bool value) { fake::automatic=value; }
void test_begin() {
  assert(!fake::automatic && !fake::radioInFlight);
  if(fake::begins) assert(fake::cancels && uint32_t(nowMs-fake::beginTimes.back())>=fleet_retry::radio_attempt_ms+500);
  fake::radioInFlight=true;++fake::begins;fake::beginTimes.push_back(nowMs);
}
bool test_disconnect(bool off,bool erase) {
  assert(!off && !erase && sock<0);++fake::cancels;
  if(fake::cancelFailure) return false;
  fake::radioInFlight=false;WiFi.state=0;return true;
}
// Pinned Arduino 2.0.17 WiFiGeneric.cpp:1077-1094: ASSOC_LEAVE does
// not retry, first_connect retries once, then only autoReconnect can retry.
// This models that SDK subattempt, not a second application begin scheduler.
void sdkFailure(uint8_t reason=201) {
  WiFi.state=0;fake::radioInFlight=false;
  if(reason!=8 && (fake::first || fake::automatic)) {
    fake::first=false;++fake::subattempts;fake::radioInFlight=true;
  }
  if(WiFi.eventCallback) { WiFiEventInfo_t info={};info.wifi_sta_disconnected.reason=reason;WiFi.eventCallback(ARDUINO_EVENT_WIFI_STA_DISCONNECTED,info); }
}
extern "C" int test_socket(int,int,int) {
  // Real local pipe descriptors prove close-before-reuse without network I/O.
  if(fake::lastSocket>=0) { errno=0;assert((::fcntl)(fake::lastSocket,F_GETFD)==-1 && errno==EBADF); }
  ++fake::sockets;
  if(fake::socketFailure) {errno=EMFILE;return -1;}
  int pipeFds[2];assert(pipe(pipeFds)==0);::close(pipeFds[1]);fake::lastSocket=pipeFds[0];return pipeFds[0];
}
extern "C" int test_connect(int fd,const struct sockaddr*,socklen_t) {
  assert(fd==fake::lastSocket);errno=fake::connectError;return fake::connectError?-1:0;
}
extern "C" int test_fcntl(int,int,...) {return 0;}
extern "C" int test_select(int,fd_set*,fd_set*,fd_set*,timeval*) {return 0;}
extern "C" int test_setsockopt(int,int,int,const void*,socklen_t) {return 0;}
extern "C" int test_getsockopt(int,int,int,void*p,socklen_t*) {*static_cast<int*>(p)=0;return 0;}
extern "C" ssize_t test_recv(int,void*p,size_t n,int) {
  if(fake::incoming.empty()) {errno=EAGAIN;return -1;}
  n=std::min(n,fake::incoming.size());auto*out=static_cast<uint8_t*>(p);
  for(size_t i=0;i<n;++i) {out[i]=fake::incoming.front();fake::incoming.pop_front();}return n;
}
extern "C" ssize_t test_send(int,const void*p,size_t n,int) {
  const auto*bytes=static_cast<const uint8_t*>(p);fake::outgoing.insert(fake::outgoing.end(),bytes,bytes+n);return n;
}
void stop() {++fake::stops;}
void drive(int,int,uint16_t) {assert(false);}
void poll() {fleetPoll(0,0,0,0,true,false,0);}
void advance(uint32_t n) {nowMs+=n;}
void start(bool online) {WiFi.state=online?WL_CONNECTED:0;fleetBegin(drive,stop);poll();assert(!fake::automatic);}
void welcome() {
  assert(sock>=0);std::vector<uint8_t> bytes(26+fleet::COMMAND_SIZE);
  fleet::header(bytes.data(),fleet::COMMAND,fleet::COMMAND_SIZE,guard.id,guard.session,1,nowMs);
  bytes[26]=fleet::WELCOME;memcpy(bytes.data()+31,RRV2_FLEET_TOKEN,32);
  fake::incoming.insert(fake::incoming.end(),bytes.begin(),bytes.end());poll();
  assert(authenticated && guard.welcomed && tcpProven);
}
void diagnostic(diagnostics::Detail detail,uint8_t reason) {
  diagnostics::Event events[diagnostics::kEventCapacity];diagnostics::Loss loss;
  const size_t n=diagnostics::replay(0,events,diagnostics::kEventCapacity,loss);bool found=false;
  for(size_t i=0;i<n;++i) if(events[i].detail==detail) {
    assert(events[i].source==1 && events[i].reason==reason && events[i].sdk_code==0);
    assert(events[i].identity.kind==protocol::IdentityKind::boot && events[i].identity.boot.boot_id==bootId && events[i].identity.boot.robot_id==guard.id);
    found=true;
  }
  assert(found);
  diagnostics::Event invalid=events[n-1];invalid.detail=static_cast<diagnostics::Detail>(255);
  assert(!diagnostics::emit(invalid));
}
void bounds(uint32_t delay,uint32_t ceiling) {assert(delay>=ceiling/2 && delay<=ceiling);}
uint32_t nextCeiling(uint32_t c) {return std::min(uint32_t(30000),c*2);}
void radioFailure(uint32_t ceiling) {
  assert(radioPhase==RadioPhase::attempt);
  const uint32_t since=nowMs-radioAt;assert(since<10000);
  const int begins=fake::begins;advance(9999-since);poll();assert(fake::begins==begins && radioPhase==RadioPhase::attempt);
  advance(1);poll();assert(radioPhase==RadioPhase::waiting && !fake::radioInFlight);
  diagnostic(diagnostics::Detail::radio_timeout,3);
  const uint32_t delay=radioRetryAt-nowMs;bounds(delay,ceiling);
  advance(delay-1);poll();assert(fake::begins==begins);advance(1);poll();
  assert(fake::begins==begins+1 && radioPhase==RadioPhase::attempt && fake::radioInFlight);
}
void tcpNext(uint32_t ceiling) {
  assert(sock<0);const uint32_t delay=retryAt-nowMs;bounds(delay,ceiling);
  const int sockets=fake::sockets;advance(delay-1);poll();assert(fake::sockets==sockets);
  advance(1);poll();assert(fake::sockets==sockets+1);
}
int main(int argc,char**argv) {
  assert(argc==3);const std::string mode=argv[1];fake::random=uint32_t(strtoul(argv[2],nullptr,10));
  if(mode=="distribution") {
    fleet_retry::Backoff b;
    for(uint32_t cap:{1000u,2000u,4000u,8000u,16000u,30000u,30000u}) {
      assert(b.ceiling==cap);bounds(b.next(test_random()),cap);
    }
    for(int i=0;i<100000;++i) bounds(b.next(test_random()),30000);
    b.reset();assert(b.next(0)==500);b.reset();assert(b.next(500)==1000);
    int bins[10]={};uint32_t low=1000,high=0;
    for(int i=0;i<50000;++i) {b.reset();uint32_t d=b.next(test_random());bounds(d,1000);low=std::min(low,d);high=std::max(high,d);++bins[std::min(9u,(d-500)/50)];}
    assert(low==500 && high==1000);for(int count:bins) assert(count>4500 && count<5600);
    assert(fleet_retry::due(10,UINT32_MAX-10) && !fleet_retry::due(UINT32_MAX-10,10));return 0;
  }
  if(mode=="wrap") nowMs=UINT32_MAX-5000;
  if(mode=="ap-missing" || mode=="wrap" || mode=="bootstrap" || mode=="cancel-failure" || mode=="late-ip" || mode=="ip-restored") {
    start(false);assert(!fake::sockets && fake::begins==1);
    if(mode=="bootstrap") {
      const uint32_t at=radioAt;advance(4000);sdkFailure();poll();assert(fake::subattempts==1 && fake::begins==1 && radioAt==at);
      for(int i=0;i<4;++i) {advance(1000);sdkFailure();poll();assert(fake::subattempts==1 && radioAt==at && radioBackoff.ceiling==1000);}
      radioFailure(1000);sdkFailure();poll();assert(fake::subattempts==1 && fake::begins==2);return 0;
    }
    if(mode=="cancel-failure") {
      fake::cancelFailure=true;advance(10000);poll();assert(radioPhase==RadioPhase::waiting && fake::radioInFlight);
      diagnostic(diagnostics::Detail::radio_timeout,3);diagnostic(diagnostics::Detail::radio_cancel_failed,8);
      for(uint32_t cap:{1000u,2000u,4000u}) {const uint32_t wait=radioRetryAt-nowMs;bounds(wait,cap);advance(wait);poll();assert(fake::begins==1 && radioPhase==RadioPhase::waiting);}
      fake::cancelFailure=false;advance(radioRetryAt-nowMs);poll();assert(fake::begins==2 && fake::radioInFlight);return 0;
    }
    if(mode=="late-ip") {
      advance(10000);WiFi.state=WL_CONNECTED;poll();assert(!fake::sockets && radioPhase==RadioPhase::waiting && radioBackoff.ceiling==2000);
      WiFi.state=WL_CONNECTED;poll();assert(!fake::sockets && radioPhase==RadioPhase::waiting && radioBackoff.ceiling==2000);return 0;
    }
    uint32_t cap=1000;
    for(int i=0;i<9;++i) {radioFailure(cap);cap=nextCeiling(cap);assert(!fake::sockets && tcpBackoff.ceiling==1000);}
    if(mode=="ip-restored") {
      advance(9999);WiFi.state=WL_CONNECTED;fake::radioInFlight=false;poll();welcome();
      assert(radioPhase==RadioPhase::online && radioBackoff.ceiling==1000 && tcpBackoff.ceiling==1000);
      const uint64_t boot=bootId;const uint32_t session=guard.session;
      sdkFailure();poll();assert(sock<0 && !guard.welcomed && bootId==boot && !fake::automatic);
      radioFailure(1000);WiFi.state=WL_CONNECTED;fake::radioInFlight=false;poll();welcome();
      assert(bootId==boot && guard.session!=session);
    }
    return 0;
  }
  if(mode=="identity-boundaries") {
    fake::fixedRandom=true;fake::fixed=UINT32_MAX;start(true);welcome();
    assert(guard.session==UINT32_MAX);const uint64_t boot=bootId;
    fleetStopSession();tcpNext(1000);welcome();assert(guard.session==1 && bootId==boot);
    fake::fixed=0;fleetStopSession();tcpNext(1000);welcome();assert(guard.session==2 && bootId==boot);
    fleetStopSession();return 0;
  }
  fake::socketFailure=mode=="socket-failure";fake::connectError=mode=="reboot"?0:ECONNREFUSED;
  start(true);fake::radioInFlight=false;
  const uint64_t boot=bootId;
  if(mode=="reboot") {
    welcome();const uint32_t first=guard.session;const uint64_t generation=connectionGeneration;
    fleetStopSession();tcpNext(1000);welcome();assert(guard.session && guard.session!=first && bootId==boot && connectionGeneration>generation);
    assert(diagnostics::snapshot().identity.connected.boot_id==boot);printf("%llu\n",(unsigned long long)boot);fleetStopSession();return 0;
  }
  uint32_t cap=1000;
  for(int i=0;i<10;++i) {tcpNext(cap);cap=nextCeiling(cap);assert(fake::begins==1 && !fake::cancels && radioBackoff.ceiling==1000);}
  if(mode=="tcp-refused" || mode=="socket-failure") {assert(tcpBackoff.ceiling==30000);return 0;}
  fake::connectError=0;tcpNext(30000);assert(sock>=0 && tcpBackoff.ceiling==30000);
  if(mode=="handshake-reset") {
    // Socket success alone never resets failures. Repeated STOP while waiting
    // cannot redraw a delay or postpone retry indefinitely.
    fleetStopSession();const uint32_t at=retryAt;fleetStopSession();assert(retryAt==at && tcpBackoff.ceiling==30000);
    tcpNext(30000);welcome();assert(tcpBackoff.ceiling==1000);
    fleetStopSession();bounds(retryAt-nowMs,1000);return 0;
  }
  assert(mode=="independence");
  sdkFailure();poll();assert(sock<0 && tcpBackoff.ceiling==30000);
  radioFailure(1000);WiFi.state=WL_CONNECTED;fake::radioInFlight=false;poll();
  assert(sock>=0 && radioBackoff.ceiling==1000 && tcpBackoff.ceiling==30000);
  welcome();assert(tcpBackoff.ceiling==1000);fleetStopSession();
}
