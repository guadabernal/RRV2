"""Actual native committed-revision publication; synthetic SDK, no hardware proof."""
from pathlib import Path
import importlib.util
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[3]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HARNESS = r'''
#include <atomic>
#include <thread>
#include <cstdlib>
static thread_local bool forbidAllocation=false;
void *operator new(size_t n) { assert(!forbidAllocation); if(auto p=malloc(n))return p;throw std::bad_alloc(); }
void *operator new[](size_t n) { return operator new(n); }
void operator delete(void *p) noexcept { free(p); }
void operator delete[](void *p) noexcept { free(p); }
#include "config_support.h"
#include "src/control/service.cpp"
static Revision oldRevision{},nextRevision{};
static std::string failure;
static int queries=0,writes=0,verifies=0,selects=0,publications=0,enters=0,leaves=0;
static bool selected=false,probing=false,crossProbes=false;
static std::atomic<unsigned> requested{0},completed{0};
bool sdkProbe(const char *op,const char *key) {
  if(!probing)return false;
  assert(motorLock==1);
  forbidAllocation=true;
  assert(!control::configurationMatches(oldRevision));
  assert(!control::configurationMatches(nextRevision));
  forbidAllocation=false;
  ++queries;
  if(crossProbes) {
    const unsigned point=requested.fetch_add(1)+1;
    while(completed.load()!=point)std::this_thread::yield();
  }
  if(!strcmp(op,"set")) {
    if(!strcmp(key,"selected")) {++selects;selected=true;return failure=="select"||failure=="rollback";}
    ++writes;return failure=="write";
  }
  if(!strcmp(op,"get")&&strcmp(key,"selected")) {++verifies;return failure=="verify";}
  return !strcmp(op,"get")&&!strcmp(key,"selected")&&selected&&failure=="ambiguous";
}
namespace control {
bool actualEnterConfiguration();
bool actualPublishConfiguration(const configuration::Snapshot *);
void actualLeaveConfiguration();
void injectedMotorOutput(int8_t);
bool enterConfiguration() {++enters;return actualEnterConfiguration();}
bool publishConfiguration(const configuration::Snapshot *s) {
  if(probing){sdkProbe("publish","");++publications;}
  if(failure=="rollback"&&publications==2)return false;
  return actualPublishConfiguration(s);
}
void leaveConfiguration() {if(probing)sdkProbe("leave","");++leaves;actualLeaveConfiguration();}
}
bool fleetCurrentSession(protocol::Identity &,uint64_t &) {return false;}
struct Commands {
  FeatureRequest request{};FeatureReplyBuffer out;
  Commands(){request.kind=RequestKind::config;request.config.meta={{1,99,10},1};}
  int send(ConfigAction action) {
    request.config.action=action;assert(control::dispatchFeature(request,out).ok());
    return out.count?int(out.events[0].config.result):-1;
  }
  void stage(const std::string &raw,uint64_t id) {
    auto &r=request.config;r.transaction_id=id;r.schema_version=1;r.total_bytes=raw.size();
    DocumentValidation digest({});assert(digest.digest(reinterpret_cast<const uint8_t*>(raw.data()),raw.size(),r.hash));
    Hash hash=r.hash;assert(send(ConfigAction::begin)==-1);r.schema_version=r.total_bytes=0;r.hash={};
    for(size_t offset=0;offset<raw.size();) {
      size_t n=std::min(size_t(4051),raw.size()-offset);r.offset=offset;r.data={reinterpret_cast<const uint8_t*>(raw.data()+offset),n};
      assert(send(ConfigAction::chunk)==-1);offset+=n;
    }
    r.offset=0;r.data={};r.hash=hash;
  }
};
Revision revision(const std::string &raw,uint32_t epoch) {
  DocumentValidation validation(control::configuration::buildFacts());Values values{};Hash hash{};
  assert(validation.validate(1,reinterpret_cast<const uint8_t*>(raw.data()),raw.size(),values)==durable_active);
  assert(validation.digest(reinterpret_cast<const uint8_t*>(raw.data()),raw.size(),hash));
  return {epoch,values.calibration_revision,hash};
}
void exact(const Revision &r) {
  forbidAllocation=true;
  const auto before=enters;const auto stopped=leaves;const auto state=motorLock;
  assert(control::configurationMatches(r));
  Revision wrong=r;wrong.config_epoch^=1;assert(!control::configurationMatches(wrong));
  wrong=r;wrong.calibration_revision^=1;assert(!control::configurationMatches(wrong));
  for(size_t i=0;i<32;++i){wrong=r;wrong.active_hash.bytes[i]^=1;assert(!control::configurationMatches(wrong));}
  assert(enters==before&&leaves==stopped&&motorLock==state);
  forbidAllocation=false;
}
int main(int argc,char **argv) {
  assert(argc==4);std::string mode=argv[1];
  std::ifstream f(argv[2]),g(argv[3]);std::string raw((std::istreambuf_iterator<char>(f)),{}),other((std::istreambuf_iterator<char>(g)),{});
  oldRevision=revision(raw,1);nextRevision=revision(other,2);
  static_assert(sizeof(control::CommittedRevision)<=64,"fixed cache");
  static_assert(std::is_same<decltype(&control::configurationMatches),bool (*)(const Revision &)>::value,"public signature");
  assert(!control::configurationMatches({}));assert(!control::configurationMatches(oldRevision));
  control::createMotorMutex();control::beginMotors();
  if(mode=="recovery"||mode=="fallback"||mode=="corrupt") {
    NvsStorage seed;assert(seed.begin());
    assert(seed.write(0,reinterpret_cast<const uint8_t*>(raw.data()),raw.size()));
    Selection chosen={{true,0,oldRevision},{}};
    if(mode=="fallback") {assert(seed.write(1,reinterpret_cast<const uint8_t*>(other.data()),other.size()));chosen={{true,1,nextRevision},chosen.current};}
    assert(seed.select(chosen));
    if(mode=="fallback")flash["document1"][0]^=1;
    if(mode=="corrupt")flash["selected"][0]^=1;
    probing=true;control::bindFeatureEmitter(nullptr);probing=false;
    if(mode=="corrupt"){assert(!control::configurationMatches(oldRevision));assert(!control::activeConfiguration());}
    else {exact(oldRevision);assert(!control::configurationMatches(nextRevision));}
    assert(queries>0&&motorLock==0);return 0;
  }
  control::bindFeatureEmitter(nullptr);assert(!control::configurationMatches({}));
  Commands c;c.stage(raw,1);probing=true;assert(c.send(ConfigAction::commit)==durable_active);probing=false;
  assert(writes&&verifies&&selects&&publications&&queries);exact(oldRevision);
  if(mode=="contention") {
    // Hold the actual cache as a preempted reader would. Writer cannot reach motors.
    assert(control::committedRevision.tryAcquire());
    assert(!control::configurationMatches(oldRevision));
    int before=enters;c.stage(other,2);assert(c.send(ConfigAction::commit)==busy_moving);assert(enters==before);
    control::committedRevision.release();exact(oldRevision);
    // A separately held motor barrier never makes the query take that mutex.
    assert(control::actualEnterConfiguration());exact(oldRevision);control::actualLeaveConfiguration();
    // A failed actual motor entry also leaves the cache untouched.
    control::injectedMotorOutput(10);
    before=enters;c.stage(other,3);assert(c.send(ConfigAction::commit)==busy_moving);
    assert(enters==before+1&&motorLock==0);exact(oldRevision);
    control::injectedMotorOutput(0);
    return 0;
  }
  if(mode=="interleaving") {
    std::atomic<bool> done{false};const Revision old=oldRevision,next=nextRevision;
    std::thread reader([&]{unsigned seen=0;forbidAllocation=true;while(!done.load()) {
      const unsigned point=requested.load();if(point==seen){std::this_thread::yield();continue;}
      assert(!control::configurationMatches(old));assert(!control::configurationMatches(next));
      seen=point;completed.store(seen);
    }forbidAllocation=false;});
    c.stage(other,2);probing=crossProbes=true;assert(c.send(ConfigAction::commit)==durable_active);
    probing=crossProbes=false;done.store(true);reader.join();
    assert(completed>=6);exact(nextRevision);assert(!control::configurationMatches(oldRevision));return 0;
  }
  if(mode=="threads") {
    std::atomic<bool> start{false},done{false};std::atomic<unsigned> reads{0},hits{0};
    const Revision known=oldRevision;Revision impossible=known;impossible.calibration_revision^=0x80000000u;
    std::thread reader([&]{forbidAllocation=true;start.store(true);while(!done.load()){
      if(control::configurationMatches(known))++hits;
      assert(!control::configurationMatches(impossible));++reads;
    }forbidAllocation=false;});
    while(!start.load()||reads.load()<1000)std::this_thread::yield();
    for(uint64_t id=2;id<=30;++id){c.stage(id%2?raw:other,id);int result=c.send(ConfigAction::commit);assert(result==durable_active||result==busy_moving);}
    done.store(true);reader.join();assert(reads>=1000&&hits>0);assert(motorLock==0);
    exact(control::activeConfiguration()->revision);return 0;
  }
  c.stage(other,2);failure=mode=="success"?"":mode;publications=0;selected=false;probing=true;
  int outcome=c.send(ConfigAction::commit);probing=false;
  if(mode=="success") {assert(outcome==durable_active);exact(nextRevision);assert(!control::configurationMatches(oldRevision));}
  else {assert(outcome==persistence_failed);assert(!control::configurationMatches(nextRevision));
    if(mode=="rollback"||mode=="ambiguous"){assert(!control::configurationMatches(oldRevision));assert(!control::activeConfiguration());}
    else exact(oldRevision);
  }
  assert(motorLock==0);std::cout<<"cache-bytes="<<sizeof(control::CommittedRevision)<<"\n";
}
'''


@pytest.fixture(scope='module')
def revision_binaries(tmp_path_factory):
    existing = load('revision_config_tests', 'host/tests/control/test_config_activation.py')
    # Reuse the unchanged real-owner SDK setup/source definitions, not an unfinished consumer.
    original = existing.sdk_binary.__wrapped__(tmp_path_factory)
    build = original.parent
    nvs = build / 'nvs.h'
    text = nvs.read_text().replace('extern bool sdkFailCommit,sdkCorruptRead;',
        'extern bool sdkFailCommit,sdkCorruptRead;\nbool sdkProbe(const char*,const char*);')
    text = text.replace(' auto found=flash.find(key);', ' if(sdkProbe("get",key))return ESP_FAIL;\n auto found=flash.find(key);')
    text = text.replace(' // Atomic blob replacement', ' if(sdkProbe("set",key))return ESP_FAIL;\n // Atomic blob replacement')
    nvs.write_text(text)
    (build/'config_support.h').write_text((ROOT/'host/tests/control/config_harness.cpp').read_text().split('int main(int argc, char **argv)')[0])
    harness = build / 'revision.cpp'
    harness.write_text('#include <cassert>\n#include <new>\n' + HARNESS)
    motors = build / 'actual_motors.cpp'
    motors.write_text('#define enterConfiguration actualEnterConfiguration\n'
                     '#define publishConfiguration actualPublishConfiguration\n'
                     '#define leaveConfiguration actualLeaveConfiguration\n'
                     '#include "src/control/motors.cpp"\n'
                     'namespace control { void injectedMotorOutput(int8_t value){motorPct[0]=value;} }\n')
    paths=[]
    for i in range(2):
        value=existing.document('plus-bno085')
        def words_hash(words):
            result=2166136261
            for word in words:
                for byte in int(word).to_bytes(4,'little'):
                    result=((result^byte)*16777619)&0xffffffff
            return result
        pins=[5,6,3,4,1,43,2,44,8,7,41,42,3,9,10,13,12,11,38,39,40]
        layout=[0x9000,0x5000,0xe000,0x2000,0x10000,0x640000,0x650000,0x640000,0xc90000,0x360000,0xff0000,0x10000]
        value['compiled'].update(manifest_revision='rrv2-control-v1',pin_map_revision=f'pins-v1-{words_hash(pins):08x}',flash_layout_revision=f'layout-v1-{words_hash(layout):08x}')
        value['identity']['name']=f'Synthetic revision {i}'
        path=build/f'config{i}.json';path.write_bytes(existing.canonical_bytes(value));paths.append(path)
    binaries={}
    for sanitizer in ('address,undefined','thread'):
        binary=build/('revision-'+sanitizer.replace(',','-'))
        command=[shutil.which('clang++') or shutil.which('g++'),'-std=c++11','-Wall','-Wextra','-Werror','-Wno-deprecated-declarations',
                 '-pthread',f'-fsanitize={sanitizer}','-fno-omit-frame-pointer','-fstack-usage','-DRRV2_CONFIG_SDK_TEST',
                 '-I',str(build),'-I',str(ROOT/'include'),'-I',str(ROOT),str(harness),str(motors),
                 *(str(ROOT/'src/control'/s) for s in ('configuration.cpp','config_validation.cpp','config_storage.cpp','arbiter.cpp', 'build_facts.cpp')),
                 '-o',str(binary)]
        if existing.sys.platform!='darwin':command.append('-lcrypto')
        result=subprocess.run(command,text=True,capture_output=True)
        assert result.returncode==0,result.stderr
        binaries[sanitizer]=binary
    return binaries,paths


@pytest.mark.parametrize('scenario',['success','write','verify','select','rollback','ambiguous','contention','recovery','fallback','corrupt','threads','interleaving'])
def test_actual_committed_revision(revision_binaries, scenario):
    binaries,paths=revision_binaries
    result=subprocess.run([str(binaries['address,undefined']),scenario,*map(str,paths)],text=True,capture_output=True,timeout=30)
    assert result.returncode==0,result.stdout+result.stderr


@pytest.mark.parametrize('scenario',['threads','interleaving'])
def test_actual_thread_sanitizer(revision_binaries,scenario):
    binaries,paths=revision_binaries
    result=subprocess.run([str(binaries['thread']),scenario,*map(str,paths)],text=True,capture_output=True,timeout=30)
    assert result.returncode==0,result.stdout+result.stderr


def test_exact_unavailable_grid_collaborator(tmp_path):
    shared=load('revision_grid_tests','host/tests/contracts/test_local_grid_provider.py')
    source=shared.native_value_types(tmp_path)+r"""
#include <cassert>
#include <cstdlib>
#include <cstring>
#include <type_traits>
"""+shared.lifecycle.GRID_UNAVAILABLE+r"""
static_assert(std::is_same<decltype(&control::configurationMatches),bool (*)(const protocol::Revision &)>::value,"exact query");
void *operator new(size_t){abort();} void *operator new[](size_t){abort();}
void operator delete(void *) noexcept{} void operator delete[](void *) noexcept{}
int main(){
 protocol::Revision expected{};expected.config_epoch=37;expected.calibration_revision=41;
 for(unsigned i=0;i<32;++i)expected.active_hash.bytes[i]=i+1;
 unsigned char before[sizeof(expected)];memcpy(before,&expected,sizeof(expected));
 for(unsigned i=0;i<100;++i)assert(!control::configurationMatches(expected));
 assert(memcmp(before,&expected,sizeof(expected))==0);
 assert(!control::configurationMatches({}));
}
"""
    result,binary=shared.compile_source(tmp_path,source)
    assert result.returncode==0,result.stderr
    subprocess.run([str(binary)],check=True,timeout=10)


@pytest.mark.parametrize('sanitizer',['address,undefined','thread'])
def test_actual_sensor_guards_ownership_and_coherent_copy(tmp_path,sanitizer):
    # Compile the exact production guard/lock definitions, with no SDK side
    # effects or replacement guard implementation. Existing actual-worker
    # suites separately exercise these locks in snapshot/configuration paths.
    service=(ROOT/'src/sensors/service.cpp').read_text()
    definitions=service[service.index('struct TryLock {'):service.index('struct Input {')]
    definitions+='\n'+next(line for line in service.splitlines() if line=='static TryLock configLock;')
    source=r"""
#include <atomic>
#include <cassert>
#include <cstdint>
#include <thread>
#include <new>
#include <cstdlib>
static thread_local bool forbidAllocation=false;
void *operator new(size_t n){assert(!forbidAllocation);if(void *p=malloc(n))return p;throw std::bad_alloc();}
void *operator new[](size_t n){return operator new(n);}
void operator delete(void *p) noexcept{free(p);} void operator delete[](void *p) noexcept{free(p);}
"""+definitions+r"""
struct Payload { uint64_t sequence=0,opposite=UINT64_MAX; uint32_t words[32]={}; };
int main(){
 static_assert(alignof(TryLock)>=alignof(uint32_t),"naturally aligned");
 static_assert(sizeof(publicationLock)+sizeof(inputLock)+sizeof(commandLock)+sizeof(configLock)==16,"four word locks");
 for(auto *lock:{&publicationLock,&inputLock,&commandLock,&configLock}) {
   assert(!lock->test_and_set());
   {TryGuard rejected(*lock);assert(!rejected.held);}
   // Destruction of a failed guard must not unlock somebody else's ownership.
   assert(lock->test_and_set());lock->clear();
   {TryGuard held(*lock);assert(held.held);
     std::thread reader([&]{forbidAllocation=true;TryGuard rejected(*lock);assert(!rejected.held);forbidAllocation=false;});
     reader.join();assert(lock->test_and_set());
   }
   assert(!lock->test_and_set());lock->clear();
 }
 Payload shared;std::atomic<bool> start{false};std::atomic<unsigned> reads{0},writes{0};
 auto writer=[&]{while(!start.load())std::this_thread::yield();forbidAllocation=true;
   for(unsigned i=0;i<20000;++i){TryGuard guard(publicationLock);if(!guard.held)continue;
     ++shared.sequence;shared.opposite=~shared.sequence;for(auto &v:shared.words)v=uint32_t(shared.sequence);++writes;
   }forbidAllocation=false;};
 std::thread a(writer),b(writer);
 std::thread reader([&]{while(!start.load())std::this_thread::yield();forbidAllocation=true;
   for(unsigned i=0;i<30000;++i){Payload detached;{TryGuard guard(publicationLock);if(!guard.held)continue;detached=shared;}
     assert(detached.opposite==~detached.sequence);for(auto v:detached.words)assert(v==uint32_t(detached.sequence));++reads;
   }forbidAllocation=false;});
 start.store(true);a.join();b.join();reader.join();assert(reads&&writes);
}
"""
    source=source.replace('#include <thread>','#include <thread>\n#include <initializer_list>')
    cpp=tmp_path/'sensor_guard.cpp';cpp.write_text(source);binary=tmp_path/'sensor_guard'
    result=subprocess.run([shutil.which('clang++') or 'g++','-std=c++11','-Wall','-Wextra','-Werror','-pthread',
        f'-fsanitize={sanitizer}','-fno-omit-frame-pointer',str(cpp),'-o',str(binary)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    result=subprocess.run([str(binary)],capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stdout+result.stderr
