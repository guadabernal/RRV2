from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[3]

HARNESS = r'''
#include <cassert>
#include <cstdlib>
#include <cstring>
#include <cstdio>
#include <algorithm>
#include <thread>
#include "protocol/session.h"
static bool allocationFails=false;static unsigned allocations=0,live=0;
void*retainedMalloc(size_t n){++allocations;if(allocationFails)return nullptr;++live;assert(live==1);return malloc(n);}
void retainedFree(void*p){if(p){assert(live==1);--live;free(p);}}
static void (*beforeLossIncrement)()=nullptr;
static void (*beforeContextReuse)()=nullptr,(*beforeContextReplace)()=nullptr,(*beforeContextPublication)()=nullptr;
#include "tested_retention.h"
#include "network/tx_queue.h"
using namespace sensors::retention;
static uint64_t received[512]={};static unsigned receivedCount=0,gaps=0;static bool accept=true;static uint64_t maximumSerial=0,coveredThrough=0;
protocol::Submit emit(const protocol::FeatureEvent&e){
 if(!accept)return {false,0,0,{true,protocol::Code::full}};
 size_t size=0;assert(protocol::encodedSize(e,size));
 if(e.kind==protocol::FeatureKind::replay_observation){assert(receivedCount<512);received[receivedCount++]=e.replay_observation.acquisition_id;}
 else {++gaps;assert(e.kind==protocol::FeatureKind::replay_gap);maximumSerial=std::max(maximumSerial,e.replay_gap.serial);if(e.replay_gap.flags&32)coveredThrough=std::max(coveredThrough,e.replay_gap.last_us);}
 return {true,0,0,{false,protocol::Code::invalid}};
}
protocol::ReplaySource source(){protocol::ReplaySource s={};s.robot=1;s.boot=2;s.kind=2;s.flags=7;s.generation=1;s.native_epoch=1;s.revision.config_epoch=s.revision.calibration_revision=1;s.revision.active_hash.bytes[0]=1;return s;}
static Owner *handoffOwner=nullptr;
int main(){
 static_assert(sizeof(protocol::FeatureEvent)<=256,"event");static_assert(sizeof(protocol::FeatureReplyBuffer)<=2200,"reply buffer");
 printf("owner=%zu fixed=%zu context=%zu mailbox=%zu record=%zu event=%zu replies=%zu backing=%zu owned=%zu state=%zu\n",sizeof(Owner),sizeof(Fixed),sizeof(Context),sizeof(Mailbox),sizeof(Record),sizeof(protocol::FeatureEvent),sizeof(protocol::FeatureReplyBuffer),sizeof(protocol::detail::Backing),sizeof(protocol::OwnedReplies),sizeof(protocol::StateSample));
 Owner owner;uint8_t ignored[20]={};owner.record(0,{},1,1,{ignored,20});assert(!owner.disabled[0].load());assert(owner.configure(0));assert(!owner.configure(kMinimum-1));assert(!allocations);
 assert(owner.configure(kMinimum));assert(owner.allocated()<=kMinimum&&live==1);auto s=source();assert(owner.publish(fence().get(),s,1,0));
 uint8_t body[20]={};auto ticket=owner.begin(0);assert(ticket.serial);owner.record(0,ticket,1,100,{body,20});assert(owner.retained()==64);
 accept=false;owner.offer({1,2,3},1,emit);assert(!receivedCount&&owner.retained()==64);accept=true;
 owner.offer({1,2,3},1,emit);owner.offer({1,2,3},1,emit);assert(receivedCount==1&&received[0]==1&&owner.retained()==64);
 owner.offer({1,2,4},2,emit);assert(receivedCount==2&&received[1]==1);
 auto stale=owner.begin(0);assert(stale.serial);retire();s.native_epoch=2;assert(owner.publish(fence().get(),s,2,0));owner.record(0,stale,2,200,{body,20});
 owner.offer({1,2,4},2,emit);assert(gaps==1);assert(owner.retained()==64);
 auto contended=owner.begin(0);owner.lock.store(1);owner.record(0,contended,3,300,{body,20});owner.lock.store(0);
 assert(owner.publish(fence().get(),s,2,0));assert(!owner.pins[0]);
 uint8_t maximum[3190]={};maximum[0]=maximum[1]=1;maximum[11]=64;maximum[12]=4;maximum[21]=32;
 for(unsigned n=4;n<80;++n){auto t=owner.begin(2);assert(t.serial);owner.record(2,t,n,n*100,{maximum,sizeof(maximum)},true);assert(owner.retained()<=3232);}
 receivedCount=gaps=0;for(unsigned n=0;n<32;++n)owner.offer({1,2,5},3,emit);assert(receivedCount==1&&received[0]==79&&gaps<=13&&gaps>0);
 auto pinned=owner.begin(1);assert(pinned.serial);assert(!owner.configure(8192));assert(live==1);owner.cancel(1,pinned);
 for(unsigned n=0;n<16&&!owner.configure(8192);++n){}assert(owner.allocated()<=8192&&live==1);assert(owner.publish(fence().get(),s,2,0));
 for(unsigned turn=0;turn<8;++turn){auto t=owner.begin(0);owner.record(0,t,100+turn,10000+turn,{body,20});auto beforeOrdinal=owner.nextOrdinal;while(!owner.configure(0)){}assert(!live);assert(owner.configure(8192));assert(owner.publish(fence().get(),s,2,0));assert(owner.nextOrdinal>beforeOrdinal);}
 while(!owner.configure(0)){}allocationFails=true;assert(!owner.configure(8192)&&!live);assert(!owner.begin(0).serial);allocationFails=false;owner.configure(0);assert(owner.configure(8192));assert(owner.publish(fence().get(),s,2,0));
 owner.disabled[0].store(UINT32_MAX);owner.record(0,{},200,20000,{body,20});assert(owner.disabled[0].load()==UINT32_MAX);assert(owner.publish(fence().get(),s,2,0));
 protocol::ReplayGap terminal={};auto &summary=owner.arena->gaps[8];assert(protocol::replay_wire::decode({summary.wire,128},{1,2,1},terminal));assert(terminal.count>=UINT32_MAX && terminal.flags==8 && terminal.source.flags==0);
 protocol::FeatureReplyBuffer input={};auto &event=input.events[0];event.kind=protocol::FeatureKind::replay_observation;event.replay_observation={{1,2,3},s,9,900,{body,20}};input.count=1;assert(protocol::encodedSize(event,input.used_bytes));
 protocol::OwnedReplies copied;assert(copied.admit(input));body[0]=4;event.replay_observation.acquisition_id=10;assert(copied.view().events[0].replay_observation.acquisition_id==9&&copied.view().events[0].replay_observation.body.data[0]==0);assert(!copied.admit(copied.view()));
 uint8_t arena[fleet_tx::kBytes]={},payload[4029]={};fleet_tx::Queue queue(arena);fleet_contract::Frame f={};f.version=2;f.kind=13;f.robot_id=1;f.boot_id=2;f.session_id=3;f.payload=payload;f.size=4028;size_t dropped=99;
 assert(queue.push(f,0,dropped)&&!dropped&&queue.bytes()==4062&&!queue.diagnostic());auto before=queue.bytes();f.size=4029;assert(!queue.push(f,0,dropped)&&queue.bytes()==before);
 f.kind=7;f.size=45;assert(queue.push(f,0,dropped)&&dropped==1&&queue.replay_delivery_lost==1);assert(owner.retained()==0);
 owner.nextOrdinal=UINT64_MAX;assert(owner.ordinal()==0&&owner.nextOrdinal==UINT64_MAX);
 while(!owner.configure(0)){}assert(!live);
 Owner handoff;assert(handoff.configure(8192));assert(handoff.publish(fence().get(),source(),1,0));handoffOwner=&handoff;
 handoff.disabled[1].store(1);handoff.lock.store(1);
 beforeLossIncrement=[](){beforeLossIncrement=nullptr;std::thread publisher([](){handoffOwner->lock.store(0);assert(handoffOwner->publish(fence().get(),source(),1,0));});publisher.join();};
 handoff.record(1,{},199,19900,{body,20});assert(handoff.disabled[1].load()==2&&handoff.acknowledged[1]==1);
 assert(handoff.publish(fence().get(),source(),1,0));assert(handoff.acknowledged[1]==2);
 protocol::ReplayGap handed={};assert(protocol::replay_wire::decode({handoff.arena->gaps[9].wire,128},{1,2,1},handed));assert(handed.count==2&&handed.flags==8&&handed.source.flags==0);
 while(!handoff.configure(0)){}assert(!live);
 Owner append;assert(append.configure(8192));assert(append.publish(fence().get(),source(),1,0));receivedCount=0;
 auto a=append.begin(0);append.record(0,a,1,100,{body,20});append.offer({1,2,3},1,emit);assert(receivedCount==1);
 append.offer({1,2,3},1,emit);auto b=append.begin(0);append.record(0,b,2,200,{body,20});append.offer({1,2,3},1,emit);
 assert(receivedCount==2&&received[1]==2);
 for(unsigned n=3;n<180;++n){auto t=append.begin(0);append.record(0,t,n,n*100,{body,20});
   for(unsigned k=0;k<16;++k)append.offer({1,2,3},1,emit);assert(receivedCount==n&&received[n-1]==n);}
 append.offer({1,2,4},2,emit);assert(receivedCount>179||gaps);
 while(!append.configure(0)){}assert(!live);
 Owner pressure;assert(pressure.configure(8192));assert(pressure.publish(fence().get(),source(),1,0));receivedCount=gaps=coveredThrough=0;
 for(unsigned n=1;n<=300;++n){auto t=pressure.begin(0);pressure.record(0,t,n,n*100,{body,20});
   if(n>100&&n%3==0)pressure.offer({1,2,3},1,emit);}
 assert(receivedCount>0&&coveredThrough>=10000);
 auto gapCursor=pressure.arena->header.cursor;auto recordCursor=pressure.scan;auto preference=pressure.preferGap;
 accept=false;pressure.offer({1,2,3},1,emit);accept=true;
 assert(pressure.arena->header.cursor==gapCursor&&pressure.scan==recordCursor&&pressure.preferGap==preference);
 receivedCount=gaps=0;for(unsigned n=0;n<32;++n)pressure.offer({1,2,4},2,emit);assert(receivedCount&&gaps);
 while(!pressure.configure(0)){}assert(!live);
 Owner publication;assert(publication.configure(8192));const auto read=fence().get();auto captured=source();
 retire();const auto newer=fence().get();
 assert(!publication.publish(read,captured,1,0)&&fence().get()==newer&&!publication.begin(0).serial);
 assert(publication.publish(fence().get(),captured,1,0));auto selected=fence().get();
 assert(publication.publish(selected,captured,1,0)&&fence().get()==selected);
 beforeContextReuse=[](){beforeContextReuse=nullptr;retire();};
 assert(!publication.publish(selected,captured,1,0)&&!publication.begin(0).serial);
 assert(fence().get()==(selected&~1u)+2);
 assert(publication.publish(fence().get(),captured,1,0));selected=fence().get();++captured.generation;
 beforeContextReplace=[](){beforeContextReplace=nullptr;retire();};
 assert(!publication.publish(selected,captured,1,0)&&!publication.begin(0).serial);
 assert(fence().get()==(selected&~1u)+2);
 assert(publication.publish(fence().get(),captured,1,0));selected=fence().get();++captured.generation;
 beforeContextPublication=[](){beforeContextPublication=nullptr;retire();};
 assert(!publication.publish(selected,captured,1,0)&&!publication.begin(0).serial);
 assert(fence().get()==(selected&~1u)+4);
 assert(publication.publish(fence().get(),captured,1,0));selected=fence().get();++captured.generation;
 assert(publication.publish(selected,captured,1,0)&&fence().get()==selected+2);
 auto current=publication.begin(0);assert(current.serial==fence().get());publication.record(0,current,300,30000,{body,20});
 assert(publication.retained()==64);while(!publication.configure(0)){}assert(!live);
 Fence expectedFence;assert(expectedFence.publish(2));assert(expectedFence.retire(3)==4);
 expectedFence.retire();assert(!expectedFence.retire(4)&&expectedFence.get()==6);
 expectedFence.value.store(0x7ffffffdu);assert(!expectedFence.retire(0x7ffffffdu)&&expectedFence.get()==0x80000000u);
 Fence terminalFence;terminalFence.value.store(0x7ffffffcu);assert(terminalFence.publish(0x7ffffffcu));
 assert(terminalFence.select(0x7ffffffdu));terminalFence.retire();assert(terminalFence.get()==0x80000000u);
 assert(!terminalFence.select(0x7ffffffdu)&&!terminalFence.publish(0x80000000u));terminalFence.retire();assert(terminalFence.get()==0x80000000u);
 return 0;
}
'''


def test_real_owner_allocator_contention_retirement_and_copied_queue(tmp_path):
    header = (ROOT / 'include/sensors/retention.h').read_text()
    header = header.replace('auto n=disabled[lane].load();', 'auto n=disabled[lane].load();if(beforeLossIncrement)beforeLossIncrement();')
    header = header.replace('const bool ok=fence().select(observed);', 'if(beforeContextReuse)beforeContextReuse();const bool ok=fence().select(observed);')
    header = header.replace('observed=fence().retire(observed);', 'if(beforeContextReplace)beforeContextReplace();observed=fence().retire(observed);')
    header = header.replace('ok=fence().publish(observed);', 'if(beforeContextPublication)beforeContextPublication();ok=fence().publish(observed);')
    header = header.replace('class Owner {', 'class Owner {\npublic:')
    header = header.replace('"sensors/retention_fence.h"', '"tested_fence.h"')
    header = header.replace('allocation=malloc(raw);', 'allocation=retainedMalloc(raw);').replace('free(allocation);', 'retainedFree(allocation);')
    (tmp_path / 'tested_retention.h').write_text(header)
    (tmp_path / 'tested_fence.h').write_text((ROOT / 'include/sensors/retention_fence.h').read_text().replace('class Fence {', 'class Fence {\npublic:'))
    (tmp_path / 'main.cpp').write_text(HARNESS)
    binary = tmp_path / 'retention'
    compile = subprocess.run([shutil.which('clang++') or shutil.which('g++'), '-std=c++11', '-Wall', '-Wextra', '-Werror',
        '-fsanitize=address,undefined', '-I', str(ROOT/'include'), str(tmp_path/'main.cpp'), '-o', str(binary)], capture_output=True, text=True, timeout=30)
    assert compile.returncode == 0, compile.stderr
    result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr
    print(result.stdout)
