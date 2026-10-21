#include "control/configuration.h"
#include "control/config_validation.h"
#include <fstream>
#include <assert.h>
#include <iostream>
#include <string>
#include <vector>
#include <stdexcept>
#ifdef RRV2_CONFIG_SDK_TEST
#include "control/config_storage.h"
#include "control/motors.h"
#include "control/service.h"
#include "Arduino.h"
#include "esp_timer.h"
#endif
using namespace control::configuration;
using namespace protocol;
using namespace protocol::config_wire;
#ifdef RRV2_CONFIG_SDK_TEST
std::map<std::string,std::vector<uint8_t>> flash;
size_t existingEntries=24;
bool sdkFailCommit=false,sdkCorruptRead=false;
Esp ESP;
int motorLock=0;uint32_t pwm[4]={};
SemaphoreHandle_t xSemaphoreCreateMutex(){return (void*)1;}
int xSemaphoreTake(SemaphoreHandle_t mutex,uint32_t wait){
 assert(mutex==(void*)1&&(wait==0||wait==portMAX_DELAY));
 if(!wait&&motorLock)return 0;
 assert(!motorLock);++motorLock;return 1;
}
void xSemaphoreGive(SemaphoreHandle_t){assert(motorLock);--motorLock;}
uint32_t millis(){return 100;}
void pinMode(int,int){} void digitalWrite(int,int){} int digitalRead(int){return 0;}
int digitalPinToInterrupt(int i){return i;} void attachInterrupt(int,void(*)(),int){}
void noInterrupts(){} void interrupts(){} void ledcSetup(int,int,int){} void ledcAttachPin(int,int){}
void ledcWrite(int pin,uint32_t value){assert(pin>=0&&pin<4);pwm[pin]=value;}
int esp_timer_create(const esp_timer_create_args_t*,esp_timer_handle_t *p){*p=(void*)1;return 0;}
int esp_timer_start_periodic(esp_timer_handle_t,uint64_t){return 0;}
int sdkTest(const std::string &mode, const char *path=nullptr) {
  if(mode=="nvs") {
    NvsStorage store;assert(store.begin());Selection selected={};assert(store.selection(selected));assert(!selected.current.present);
    std::vector<uint8_t> bytes(kDocumentBytes,0x5a), readback(kDocumentBytes);size_t size;
    DocumentValidation digest({});
    for(unsigned i=1;i<=6;++i) {
      assert(store.admit(bytes.size()));bytes[0]=i;uint8_t slot=(i-1)%2;
      assert(store.write(slot,bytes.data(),bytes.size()));assert(store.verify(slot,bytes.data(),bytes.size()));
      Hash hash={};assert(digest.digest(bytes.data(),bytes.size(),hash));
      selected={ {true,slot,{i,1,hash}},selected.current};
      assert(store.select(selected));Selection observed={};assert(store.selection(observed));assert(observed.current.revision.config_epoch==i);
      assert(observed.previous.present==(i>1));
      size=readback.size();assert(store.read(slot,readback.data(),size));assert(readback==bytes);
    }
    existingEntries=100;assert(!store.admit(kDocumentBytes));existingEntries=24;
    assert(!store.admit(kDocumentBytes+1));
    sdkCorruptRead=true;assert(!store.verify(1,bytes.data(),bytes.size()));assert(!store.selection(selected));sdkCorruptRead=false;
    // A commit error after an SDK durable update is observable on readback.
    sdkFailCommit=true;assert(!store.select(selected));sdkFailCommit=false;assert(store.selection(selected));
    flash["selected"][100]^=1;assert(!store.selection(selected));
    std::cout<<"nvs passed\n";return 0;
  }
  if(mode=="service" || mode=="corruptboot") {
    control::createMotorMutex();control::beginMotors();
    if(mode=="corruptboot")flash["selected"]=std::vector<uint8_t>(128,9);
    control::bindFeatureEmitter(nullptr);
    protocol::Revision revision={};assert(!control::readRevision(revision));
    if(mode=="corruptboot") {
      control::driveBoth(40,40,100);assert(!control::motorPercent(true)&&!control::motorPercent(false));
      std::cout<<"corruptboot passed\n";return 0;
    }
    protocol::StateSample before={};assert(control::captureState(before));
    assert(before.stamp.acquisition_id==1 && before.stamp.revision.config_epoch==0 && zero(before.stamp.revision.active_hash));
    assert(!before.pwm_left && !before.pwm_right);
    assert(path);std::ifstream file(path,std::ios::binary);std::string raw((std::istreambuf_iterator<char>(file)),{});
    protocol::FeatureRequest request={};request.kind=protocol::RequestKind::config;
    auto &r=request.config;r.meta={{1,99,10},1};r.transaction_id=1;
    DocumentValidation digest({});Hash hash={};assert(digest.digest(reinterpret_cast<const uint8_t*>(raw.data()),raw.size(),hash));
    FeatureReplyBuffer out;
    auto send=[&](ConfigAction action) {
      r.action=action;assert(control::dispatchFeature(request,out).ok());return out.count?int(out.events[0].config.result):-1;
    };
    auto stage=[&](){
      r.hash=hash;r.schema_version=1;r.total_bytes=raw.size();assert(send(ConfigAction::begin)==-1);
      r.schema_version=r.total_bytes=0;r.hash={};
      for(size_t offset=0;offset<raw.size();) {
        size_t n=raw.size()-offset;if(n>4051)n=4051;r.offset=offset;r.data={reinterpret_cast<const uint8_t*>(raw.data()+offset),n};
        assert(send(ConfigAction::chunk)==-1);offset+=n;
      }
      r.offset=0;r.data={};r.hash=hash;
    };
    control::driveBoth(20,20,100);stage();assert(send(ConfigAction::commit)==busy_moving);
    assert(control::motorPercent(true)==20);control::stopAllMotors();
    r.transaction_id=2;stage();assert(send(ConfigAction::commit)==durable_active);
    assert(control::readRevision(revision)&&revision.config_epoch==1&&equal(revision.active_hash,hash));
    assert(control::activeConfiguration()->size==raw.size());
    assert(!memcmp(control::activeConfiguration()->canonical,raw.data(),raw.size()));
    protocol::PolicyConfig policy={};assert(control::readPolicyConfig(policy)&&policy.readiness==protocol::ConfigReadiness::active);
    control::driveBoth(50,50,100);control::driveSingle(true,50,100);control::driveSpeed(100,100,100);
    FleetSpeedConfig replacement={{-1,-1},{-1,-1},0,0,0,0};control::configureSpeed(replacement);
    assert(control::speedConfig().motorSign[0]==1);assert(!control::motorPercent(true)&&!control::motorPercent(false));
    control::stopAllMotors();assert(control::readRevision(revision));assert(send(ConfigAction::commit)==durable_active);
    protocol::StateSample state={};assert(control::captureState(state));assert(state.stamp.acquisition_id==2&&state.stamp.acquired_us==123456);
    assert(equal(state.stamp.revision.active_hash,hash));assert(control::captureState(state)&&state.stamp.acquisition_id==3);
    std::cout<<"service passed\n";return 0;
  }
  return 2;
}
#endif
struct PowerLoss {};
struct Store : Storage {
  std::vector<uint8_t> docs[2]; Selection selected = {}; int cut = -1, calls = 0;
  bool capacity = true, fail_write = false, corrupt_readback = false, fail_select = false, ambiguous_select = false;
  void point() { if (++calls == cut) throw PowerLoss{}; }
  bool admit(size_t n) override { return capacity && n <= kDocumentBytes; }
  bool selection(Selection &out) override { point(); out = selected; return true; }
  bool read(uint8_t slot, uint8_t *out, size_t &n) override {
    point(); if (docs[slot].empty() || docs[slot].size() > n) return false;
    n = docs[slot].size(); memcpy(out, docs[slot].data(), n); return true;
  }
  bool write(uint8_t slot, const uint8_t *data, size_t n) override {
    point(); if (fail_write) { docs[slot].assign(data, data+n/2); return false; }
    docs[slot].assign(data, data+n); point(); return true;
  }
  bool verify(uint8_t slot, const uint8_t *data, size_t n) override {
    point(); return !corrupt_readback && docs[slot].size() == n && !memcmp(docs[slot].data(), data, n);
  }
  bool select(const Selection &s) override {
    point(); if (fail_select) return false;
    selected = s; point(); return !ambiguous_select;
  }
};
// Deterministic injected checksum/schema seam for state-machine isolation.
// Production SHA/schema validation is separately compiled by the Python tests.
struct Validator : Validation {
  uint8_t status = durable_active;
  int cut=-1,calls=0;bool reject_nine=false;
  void point(){if(++calls==cut)throw PowerLoss{};}
  bool digest(const uint8_t *p, size_t n, Hash &out) override {
    point();out = {}; out.bytes[0] = 1; for (size_t i=0;i<n;++i) out.bytes[i%32] ^= p[i]; return true;
  }
  uint8_t validate(uint64_t, const uint8_t *data, size_t, Values &v) override {
    point();if(reject_nine&&data[0]==9)return config_wire::unsupported;
    v = {}; v.calibration_revision = 3; v.connect_timeout_ms = 5000; return status;
  }
};
struct Publish : Publication {
  const Snapshot *snapshot = nullptr; bool moving = false, held = false, fail = false;
  int cut = -1, calls = 0; Engine *reset = nullptr;
  void point() { if (++calls == cut) throw PowerLoss{}; }
  bool enter() override { point(); if(moving) return false; assert(!held); held=true; return true; }
  bool publish(const Snapshot *s) override {
    point(); assert(held); if(fail) return false; snapshot=s;
    if (reset) { auto p=reset; reset=nullptr; p->stop(); } return true;
  }
  void leave() override { point(); assert(held); held=false; }
};
struct Fixture {
  Store store; Validator validation; Publish publication;
  Engine engine{42, store, validation, publication};
  ConfigRequest request = {}; FeatureReplyBuffer out;
  std::vector<uint8_t> doc{1,2,3,4,5,6};
  Fixture() {
    assert(engine.recover()); request.meta = {{42,1,10},1}; request.transaction_id=1;
  }
  int call(ConfigAction a) {
    request.action=a; auto result=engine.request(request,out); assert(result.ok());
    return out.count ? out.events[0].config.result : -1;
  }
  int begin(uint64_t transaction=1) {
    request.transaction_id=transaction; request.total_bytes=doc.size(); request.schema_version=1;
    validation.digest(doc.data(),doc.size(),request.hash);
    int s=call(ConfigAction::begin); request.total_bytes=request.schema_version=0; return s;
  }
  int chunk(size_t offset=0, size_t length=6) {
    Hash hash=request.hash; request.hash={}; request.offset=offset; request.data={doc.data()+offset,length};
    int s=call(ConfigAction::chunk); request.offset=0; request.data={}; request.hash=hash; return s;
  }
  int activate(uint64_t id=1) { assert(begin(id)==-1); assert(chunk()==-1); return call(ConfigAction::commit); }
};
int main(int argc, char **argv) {
  assert(argc>=2); std::string mode=argv[1];
#ifdef RRV2_CONFIG_SDK_TEST
  if(mode=="nvs" || mode=="service" || mode=="corruptboot")return sdkTest(mode,argc>2?argv[2]:nullptr);
#endif
  if(mode=="validate") {
    assert(argc==4);std::ifstream file(argv[2],std::ios::binary);
    std::string data((std::istreambuf_iterator<char>(file)),{});
    std::string variant=argv[3];bool cam=variant=="rrv2_cam",plus=variant=="rrv2"||variant=="rrv2_wt901";
    Build build={argv[3],"synthetic-v1","synthetic-build-only","synthetic-build-only",
      plus?(variant=="rrv2"?"bno085":"wt901"):"none",cam?"ov3660":"none",
      plus?16777216u:8388608u,plus?0u:8388608u,65536,plus?0u:1048576u};
    DocumentValidation validation(build);Values out={};out.calibration_revision=123;
    int result=validation.validate(1,reinterpret_cast<const uint8_t*>(data.data()),data.size(),out);
    if(result!=durable_active)assert(out.calibration_revision==123);
    std::cout<<result<<"\n";return 0;
  }
  if(mode=="retry") {
    Fixture f; assert(f.begin()==-1); assert(f.chunk()==-1); assert(f.begin()==-1); assert(f.chunk()==-1);
    assert(f.call(ConfigAction::commit)==durable_active); int writes=f.store.calls;
    assert(f.call(ConfigAction::commit)==durable_active); assert(f.store.calls==writes);
    f.request.meta.identity.session_id=11; assert(f.begin()==durable_active); assert(f.engine.admitted()==1);
    f.engine.stop(); assert(f.engine.active()); assert(f.call(ConfigAction::commit)==durable_active);
    f.doc[0]=9; assert(f.activate(2)==durable_active); assert(f.engine.active()->revision.config_epoch==2);
    f.doc[0]=1; assert(f.begin(1)==conflict); assert(f.out.events[0].config.revision.config_epoch==2);
  } else if(mode=="conflict") {
    Fixture f; assert(f.begin()==-1); assert(f.chunk(0,3)==-1); assert(f.chunk(3,3)==-1);
    assert(f.chunk(0,3)==conflict); assert(f.call(ConfigAction::commit)==conflict); assert(!f.engine.active());
    assert(f.begin(2)==-1); f.doc[0]=9; assert(f.begin(2)==conflict);
    assert(f.begin(3)==-1); assert(f.begin(4)==conflict); assert(f.engine.admitted()==3);
    f.request.transaction_id=3; assert(f.chunk()==-1); f.doc[0]=10; assert(f.chunk()==conflict);
  } else if(mode=="capacity") {
    Fixture f; f.store.capacity=false; assert(f.begin()==config_wire::unsupported); assert(f.engine.admitted()==0);
    f.store.capacity=true; f.doc.resize(kDocumentBytes+1); assert(f.begin()==config_wire::unsupported); f.doc.resize(6);
    for(size_t i=0;i<kHistoryEntries;++i) { assert(f.begin(i+1)==-1); f.request.hash={}; assert(f.call(ConfigAction::abort)==aborted); }
    assert(f.begin(99)==config_wire::unsupported); assert(f.engine.admitted()==kHistoryEntries); assert(f.begin(1)==aborted);
  } else if(mode=="fences") {
    Fixture f; assert(f.begin()==-1); assert(f.chunk()==-1); f.engine.stop(); assert(f.call(ConfigAction::commit)==aborted);
    assert(f.begin(2)==-1); assert(f.chunk()==-1); f.request.meta.identity.session_id=11;
    assert(f.call(ConfigAction::commit)==aborted); assert(!f.engine.active());
    f.request.meta.identity.boot_id=2; assert(f.engine.request(f.request,f.out).code==Code::stale);
    f.request.meta.identity.boot_id=1; assert(f.begin(3)==-1); assert(f.chunk()==-1);
    f.publication.reset=&f.engine; assert(f.call(ConfigAction::commit)==persistence_failed); assert(!f.engine.active());
  } else if(mode=="validation") {
    for(uint8_t code : {uint8_t(invalid),uint8_t(config_wire::unsupported)}) {
      Fixture f; f.validation.status=code; assert(f.activate()==code); assert(!f.engine.active());
    }
    Fixture f; assert(f.begin()==-1); assert(f.chunk()==-1); f.request.hash.bytes[0]^=1;
    assert(f.call(ConfigAction::commit)==hash_mismatch);
    assert(f.begin(2)==-1); f.doc[1]^=1; assert(f.chunk()==-1); assert(f.call(ConfigAction::commit)==hash_mismatch);
    assert(f.begin(3)==-1); assert(f.chunk(0,3)==-1); assert(f.call(ConfigAction::commit)==invalid);
  } else if(mode=="failures") {
    for(int boundary=0;boundary<5;++boundary) {
      Fixture f; assert(f.activate()==durable_active); f.doc[0]=9;
      f.publication.moving=boundary==0; f.store.fail_write=boundary==1;
      f.store.corrupt_readback=boundary==2; f.publication.fail=boundary==3; f.store.fail_select=boundary==4;
      assert(f.activate(2)==(boundary==0?busy_moving:persistence_failed));
      assert(f.engine.active()->revision.config_epoch==1); assert(f.engine.active()->canonical[0]==1);
      assert(f.store.selected.current.revision.config_epoch==1); assert(!f.publication.held);
    }
    Fixture f; f.store.ambiguous_select=true; assert(f.activate()==durable_active);
  } else if(mode=="powerloss") {
    for(int boundary=1;boundary<=8;++boundary) {
      Fixture f; assert(f.activate()==durable_active); f.doc[0]=9;
      assert(f.begin(2)==-1); assert(f.chunk()==-1); f.store.calls=0; f.store.cut=boundary;
      try { f.call(ConfigAction::commit); } catch(PowerLoss) {}
      f.store.cut=-1; Publish p; Engine reboot(42,f.store,f.validation,p); assert(reboot.recover());
      assert(reboot.admitted()==0); assert(reboot.active());
      assert(reboot.active()->revision.config_epoch==(boundary<=4?1u:2u));
      assert(!p.held);
    }
    for(int boundary=1;boundary<=3;++boundary) {
      Fixture f; assert(f.activate()==durable_active); f.doc[0]=9;
      assert(f.begin(2)==-1); assert(f.chunk()==-1); f.publication.calls=0; f.publication.cut=boundary;
      try { f.call(ConfigAction::commit); } catch(PowerLoss) {}
      Publish p; Engine reboot(42,f.store,f.validation,p); assert(reboot.recover());
      assert(reboot.active()->revision.config_epoch==(boundary<=2?1u:2u));
    }
    for(int boundary=1;boundary<=2;++boundary) {
      Fixture f;assert(f.activate()==durable_active);f.doc[0]=9;assert(f.begin(2)==-1);assert(f.chunk()==-1);
      f.validation.calls=0;f.validation.cut=boundary;
      try{f.call(ConfigAction::commit);}catch(PowerLoss){}
      f.validation.cut=-1;Publish p;Engine reboot(42,f.store,f.validation,p);assert(reboot.recover());
      assert(reboot.active()->revision.config_epoch==1);
    }
    for(bool received : {false,true}) {
      Fixture f; assert(f.activate()==durable_active); assert(f.begin(2)==-1); if(received) assert(f.chunk()==-1);
      Publish p; Engine reboot(42,f.store,f.validation,p); assert(reboot.recover()); assert(reboot.active()->revision.config_epoch==1);
    }
  } else if(mode=="fallback") {
    Fixture f; assert(f.activate()==durable_active); f.doc[0]=9; assert(f.activate(2)==durable_active);
    f.validation.reject_nine=true;
    Publish p; Engine reboot(42,f.store,f.validation,p); assert(reboot.recover());
    assert(reboot.active()->revision.config_epoch==1); assert(f.store.selected.current.revision.config_epoch==1);
    f.store.docs[f.store.selected.current.slot][0]^=1;
    Publish p2; Engine broken(42,f.store,f.validation,p2); assert(!broken.recover()); assert(!broken.active());
  } else return 2;
  std::cout<<mode<<" passed\n";
}
