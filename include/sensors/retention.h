#pragma once
#include <stdlib.h>
#include <new>
#include "sensors/retention_fence.h"
#include "protocol/features.h"
#include "protocol/replay_wire.h"
#ifdef ESP_PLATFORM
#include <esp_heap_caps.h>
#include <sdkconfig.h>
#if !defined(CONFIG_HEAP_POISONING_LIGHT) || defined(CONFIG_HEAP_TASK_TRACKING)
#error "Retention allocator accounting requires the pinned light-poisoning allocator"
#endif
#endif
namespace sensors { namespace retention {
constexpr uint32_t kFixed=3552,kMinimum=6848;
constexpr uint32_t kOfferCandidates=8,kOfferWireBytes=4062;
struct Context {protocol::ReplaySource source;uint32_t serial,refs;uint64_t reset,cutoff,reserved;};
struct Descriptor {uint64_t first,last,first_us,last_us,count;uint32_t serial,reason;uint64_t reserved[2];};
struct Mailbox {Descriptor loss[2];std::atomic<uint32_t> pending;uint32_t reserved[3];};
struct Gap {uint8_t wire[128];uint64_t ordinal;uint32_t used,reserved;};
struct Header {uint64_t ordinal,connection,cursor,lost[5];};
struct Fixed {Header header;Context contexts[8];Mailbox lanes[5];Gap gaps[13];};
struct Record {uint32_t span,serial;uint64_t ordinal,id,at;uint16_t length;uint8_t kind,sensor;uint32_t reserved;};
static_assert(sizeof(Context)==112 && sizeof(Descriptor)==64 && sizeof(Mailbox)==144 && sizeof(Gap)==144 && sizeof(Header)==64 && sizeof(Fixed)==kFixed && sizeof(Record)==40,"retention arena layout");
inline uint32_t aligned(uint32_t n){return (n+7)&~7u;}
struct Ticket {uint32_t serial=0;};
class Owner {
  std::atomic<uint32_t> lock{0};
  void *allocation=nullptr;
  Fixed *arena=nullptr;
  uint32_t budget=0,requested=0,capacity=0,head=0,tail=0,used=0,charge=0;
  uint32_t pins[5]={},scan=0;
  std::atomic<uint32_t> disabled[5]{};
  std::atomic<uint32_t> recording{0};
  uint32_t retired[5]={},acknowledged[5]={};
  uint64_t nextOrdinal=0;
  bool replacing=false,scanAtEnd=true,preferGap=true;
  bool acquire(){uint32_t expected=0;return lock.compare_exchange_strong(expected,1,std::memory_order_acquire);}
  void release(){lock.store(0,std::memory_order_release);}
  uint8_t *ring(){return reinterpret_cast<uint8_t*>(arena)+kFixed;}
  Context *context(uint32_t serial){for(auto &c:arena->contexts)if(c.serial==serial)return &c;return nullptr;}
  static void increment(uint64_t &v){if(v!=UINT64_MAX)++v;}
  uint64_t ordinal(){if(nextOrdinal==UINT64_MAX){retire();return 0;}arena->header.ordinal=++nextOrdinal;return nextOrdinal;}
  void gap(const protocol::ReplaySource &source,uint64_t id,uint64_t at,uint8_t reason){
    const unsigned lane=source.kind==2?0:source.kind==7?1:2+source.sensor;
    auto &total=arena->header.lost[lane];increment(total);
    Gap *slot=nullptr;for(unsigned i=0;i<8;++i)if(!arena->gaps[i].used){slot=&arena->gaps[i];break;}
    protocol::ReplayGap value={};value.delivery={source.robot,source.boot,1};value.source=source;
    value.first=value.last=id;value.first_us=value.last_us=at;value.count=1;value.flags=48;value.reason=reason;
    if(!slot){
      slot=&arena->gaps[8+lane];
      if(slot->used){
        protocol::ReplayGap old={};protocol::replay_wire::decode({slot->wire,128},value.delivery,old);
        if(old.flags&16){value.first=old.first<id?old.first:id;value.last=old.last>id?old.last:id;}
        else{value.first=value.last=0;value.flags&=~16;}
        if(old.flags&32){value.first_us=old.first_us<at?old.first_us:at;value.last_us=old.last_us>at?old.last_us:at;}
        else{value.first_us=value.last_us=0;value.flags&=~32;}
        value.count=old.count;if(value.count!=UINT64_MAX)++value.count;
        value.source.flags=0;value.source.generation=value.source.native_epoch=0;value.source.revision={};
      }
      value.flags|=8;value.reason=5;
    }
    const auto next=ordinal();if(!next)return;value.serial=next;size_t size=0;
    if(protocol::replay_wire::encode(value,slot->wire,128,size)){slot->ordinal=next;slot->used=1;}
  }
  void uncovered(const protocol::ReplaySource &captured,unsigned lane,uint32_t count){
    if(!count)return;
    auto source=captured;source.kind=lane==0?2:lane==1?7:3;source.sensor=lane<2?0:lane-2;
    source.flags=0;source.revision={};source.generation=source.native_epoch=0;
    auto &slot=arena->gaps[8+lane];protocol::ReplayGap value={};value.delivery={source.robot,source.boot,1};
    value.source=source;value.count=count;value.flags=8;value.reason=5;
    if(slot.used){protocol::ReplayGap old={};if(protocol::replay_wire::decode({slot.wire,128},value.delivery,old))
      value.count=UINT64_MAX-old.count<count?UINT64_MAX:old.count+count;}
    value.serial=ordinal();size_t size=0;
    if(value.serial&&protocol::replay_wire::encode(value,slot.wire,128,size)){slot.ordinal=value.serial;slot.used=1;}
  }
  void evict(){
    if(!used)return;
    auto *r=reinterpret_cast<Record*>(ring()+head);
    if(!r->serial){const auto n=r->span;if(!scanAtEnd&&scan==head)scan=0;head=0;used-=n;return;}
    auto *c=context(r->serial);
    if(c){auto source=c->source;source.kind=r->kind;source.sensor=r->sensor;gap(source,r->id,r->at,4);--c->refs;}
    used-=r->span;if(!scanAtEnd&&scan==head)scan=(head+r->span)%capacity;head=(head+r->span)%capacity;
    if(!used){head=tail=scan=0;scanAtEnd=true;}
  }
  void drain(){
    if(!arena)return;
    for(unsigned i=0;i<5;++i){auto &m=arena->lanes[i];if(!m.pending.load(std::memory_order_acquire))continue;
      auto *c=context(pins[i]);const auto &d=m.loss[0];
      if(c){if(d.count){auto source=c->source;source.kind=i==0?2:i==1?7:3;source.sensor=i<2?0:i-2;gap(source,d.first,d.first_us,uint8_t(d.reason));}--c->refs;}
      pins[i]=0;m.pending.store(0,std::memory_order_release);
    }
  }
  void finish(unsigned lane,Ticket ticket,uint64_t id,uint64_t at,uint8_t reason){
    if(!ticket.serial)return;
    auto &m=arena->lanes[lane];m.loss[0]={};m.loss[0].first=id;m.loss[0].first_us=at;m.loss[0].count=id?1:0;m.loss[0].reason=reason;
    m.pending.store(1,std::memory_order_release);
  }
public:
  ~Owner(){if(allocation)freeArena();}
  Owner()=default;Owner(const Owner&)=delete;Owner&operator=(const Owner&)=delete;
  bool enabled()const{return arena && !replacing;}
  uint32_t allocated()const{return charge;}
  uint32_t retained()const{return used;}
  void freeArena(){
#ifdef ESP_PLATFORM
    heap_caps_free(allocation);
#else
    free(allocation);
#endif
    allocation=nullptr;arena=nullptr;charge=capacity=used=head=tail=0;scanAtEnd=true;
  }
  bool configure(uint32_t bytes){
    if(!acquire())return false;
    drain();
    if(bytes!=requested){recording.store(bytes>=kMinimum);requested=bytes;replacing=true;retire();}
    if(replacing){
      for(auto pin:pins)if(pin){release();return false;}
      if(arena){
        for(unsigned i=0;i<8&&used;++i)evict();
        if(used){release();return false;}
        for(auto &slot:arena->gaps)if(slot.used){
          protocol::ReplayGap old={};protocol::Identity identity={fleet::get(slot.wire+8,8),fleet::get(slot.wire+16,8),1};
          if(protocol::replay_wire::decode({slot.wire,128},identity,old)){
            const unsigned lane=old.source.kind==2?0:old.source.kind==7?1:2+old.source.sensor;
            retired[lane]=old.count>UINT32_MAX-retired[lane]?UINT32_MAX:retired[lane]+uint32_t(old.count);
          }
        }
        freeArena();
      }
      budget=requested;replacing=false;
      if(budget>=kMinimum){
        const uint32_t logical=(budget-64)&~7u,raw=logical+4;
#ifdef ESP_PLATFORM
        static_assert(sizeof(void*)==4 && sizeof(size_t)==4,"pinned allocator ABI");
        allocation=heap_caps_malloc(raw,MALLOC_CAP_8BIT);
#else
        allocation=malloc(raw);
#endif
        if(allocation){
          const uintptr_t p=reinterpret_cast<uintptr_t>(allocation),aligned=(p+7)&~uintptr_t(7);
#ifdef ESP_PLATFORM
          const size_t query=heap_caps_get_allocated_size(allocation);charge=query+16;
#else
          const size_t query=raw;charge=raw+28;
#endif
          if((p&3)||query<raw||query>budget-16||aligned+logical>p+raw){freeArena();}
          else {memset(reinterpret_cast<void*>(aligned),0,logical);arena=new(reinterpret_cast<void*>(aligned)) Fixed{};capacity=logical-kFixed;}
        }
      }
    }
    const bool ok=arena!=nullptr || !bytes;release();return ok;
  }
  bool publish(uint32_t observed,const protocol::ReplaySource &source,uint64_t reset,uint64_t cutoff){
    if(!protocol::valid(source)||!acquire())return false;drain();
    if(!arena||replacing||observed&0x80000000u||fence().get()!=observed){release();return false;}
    for(unsigned i=0;i<5;++i){
      const auto lost=disabled[i].load();
      const auto count=lost-acknowledged[i];acknowledged[i]=lost;
      uncovered(source,i,count);uncovered(source,i,retired[i]);retired[i]=0;
    }
    auto *current=context(observed);
    if(current && current->reset==reset && current->cutoff==cutoff &&
       current->source.robot==source.robot && current->source.boot==source.boot && current->source.generation==source.generation &&
       current->source.native_epoch==source.native_epoch && current->source.flags==source.flags &&
       controlRevisionEqual(current->source.revision,source.revision)){const bool ok=fence().select(observed);release();return ok;}
    if(observed&1){observed=fence().retire(observed);if(!observed){release();return false;}}
    Context *slot=nullptr;
    for(unsigned attempt=0;attempt<=8;++attempt){
      for(auto &c:arena->contexts)if(!c.refs){slot=&c;break;}
      if(slot||!used||attempt==8)break;evict();
    }
    bool ok=false;
    if(slot && !(observed&0x80000001u)){*slot={};slot->source=source;slot->serial=observed|1u;slot->reset=reset;slot->cutoff=cutoff;ok=fence().publish(observed);}
    release();return ok;
  }
  static bool controlRevisionEqual(const protocol::Revision&a,const protocol::Revision&b){return a.config_epoch==b.config_epoch&&a.calibration_revision==b.calibration_revision&&protocol::equal(a.active_hash,b.active_hash);}
  Ticket begin(unsigned lane){
    Ticket result;if(lane>=5||!acquire())return result;drain();
    if(arena&&!replacing&&!pins[lane]){const auto serial=fence().get();auto*c=context(serial);if((serial&1)&&c&&c->refs!=UINT32_MAX){++c->refs;pins[lane]=serial;result.serial=serial;}}
    release();return result;
  }
  void cancel(unsigned lane,Ticket ticket){finish(lane,ticket,0,0,0);}
  void record(unsigned lane,Ticket ticket,uint64_t id,uint64_t at,protocol::Bytes body,bool rawTof=false){
    if(!ticket.serial){
      if(lane>=5||!recording.load())return;
      bool saved=false;
      if(acquire()){
        if(arena&&!replacing&&id){
          for(const auto &c:arena->contexts)if(c.source.boot){
            protocol::ReplaySource source={};source.robot=c.source.robot;source.boot=c.source.boot;
            source.kind=lane==0?2:lane==1?7:3;source.sensor=lane<2?0:lane-2;
            gap(source,id,at,3);saved=true;break;
          }
        }
        release();
      }
      if(!saved){auto n=disabled[lane].load();if(n!=UINT32_MAX)disabled[lane].compare_exchange_strong(n,n+1);}
      return;
    }
    if(!acquire()){finish(lane,ticket,id,at,2);return;}
    auto*c=context(ticket.serial);const uint8_t kind=lane==0?2:lane==1?7:3,sensor=lane<2?0:lane-2;
    bool stored=false;uint8_t reason=3;
    const size_t length=body.size+(rawTof?1:0);
    const bool validBody=rawTof?protocol::tofBody(body):protocol::measurementBody(kind,body);
    if(c&&id&&at>c->cutoff&&validBody&&fence().select(ticket.serial)){
      const uint32_t span=aligned(40+length);unsigned evictions=0;reason=1;
      for(;;){
        const uint32_t padding=tail+span>capacity?capacity-tail:0;
        if(span+padding<=capacity-used){
          if(padding){memset(ring()+tail,0,padding);reinterpret_cast<Record*>(ring()+tail)->span=padding;used+=padding;tail=0;}
          const auto next=ordinal();if(!next)break;
          if(scanAtEnd){scan=tail;scanAtEnd=false;}
          auto*r=new(ring()+tail)Record{span,ticket.serial,next,id,at,uint16_t(length),kind,sensor,0};
          auto *payload=reinterpret_cast<uint8_t*>(r)+40;if(rawTof)*payload++=sensor;memcpy(payload,body.data,body.size);++c->refs;used+=span;tail=(tail+span)%capacity;stored=true;break;
        }
        if(!used||evictions++==8)break;evict();
      }
    }
    if(!stored&&c&&id){auto source=c->source;source.kind=kind;source.sensor=sensor;gap(source,id,at,reason);}
    if(c)--c->refs;pins[lane]=0;release();
  }
  uint32_t offer(protocol::Identity identity,uint64_t connection,protocol::Submit(*emit)(const protocol::FeatureEvent&),uint32_t allowance=kOfferWireBytes){
    if(!connection||!emit||!acquire())return 0;drain();
    if(!arena||replacing){release();return 0;}
    auto &h=arena->header;if(h.connection!=connection){h.connection=connection;h.cursor=0;scan=head;scanAtEnd=!used;preferGap=true;}
    Record *record=nullptr;
    if(used&&!scanAtEnd){auto*r=reinterpret_cast<Record*>(ring()+scan);if(!r->serial){scan=0;r=reinterpret_cast<Record*>(ring());}record=r;}
    Gap *loss=nullptr;for(auto &g:arena->gaps)if(g.used&&g.ordinal>h.cursor&&(!loss||g.ordinal<loss->ordinal))loss=&g;
    protocol::FeatureEvent event={};uint64_t next=0;
    if(loss&&(!record||preferGap)){
      event.kind=protocol::FeatureKind::replay_gap;if(protocol::replay_wire::decode({loss->wire,128},identity,event.replay_gap))next=loss->ordinal;
    }else if(record){auto*c=context(record->serial);if(c){event.kind=protocol::FeatureKind::replay_observation;auto &v=event.replay_observation;
      v.delivery=identity;v.source=c->source;v.source.kind=record->kind;v.source.sensor=record->sensor;v.acquisition_id=record->id;v.acquired_us=record->at;
      v.body={reinterpret_cast<uint8_t*>(record)+40,record->length};next=record->ordinal;}}
    size_t wireBytes=0;
    if(!next||!protocol::encodedSize(event,wireBytes)||wireBytes>allowance){release();return 0;}
    const bool accepted=emit(event).accepted;
    if(accepted){
      if(event.kind==protocol::FeatureKind::replay_gap){h.cursor=next;preferGap=false;}
      else{scan=(scan+record->span)%capacity;scanAtEnd=scan==tail;preferGap=true;}
    }release();return accepted?uint32_t(wireBytes):0;
  }
  void offerBatch(protocol::Identity identity,uint64_t connection,protocol::Submit(*emit)(const protocol::FeatureEvent&)){
    uint32_t remaining=kOfferWireBytes;
    for(unsigned i=0;i<kOfferCandidates;++i){const auto copied=offer(identity,connection,emit,remaining);if(!copied)break;remaining-=copied;}
  }
};
static_assert(sizeof(Owner)<=176,"fixed retention controller");
struct StateAux {uint32_t sampled=0,heap=0,sequence=0;int8_t rssi=0;uint8_t flags=0;bool ready=false;};
inline StateAux &stateAux(){static StateAux value;return value;}
inline void stateBody(protocol::StateSample &s){
  const auto &a=stateAux();fleet::put(s.body,uint32_t(s.encoder_left),4);fleet::put(s.body+4,uint32_t(s.encoder_right),4);
  s.body[8]=uint8_t(s.pwm_left);s.body[9]=uint8_t(s.pwm_right);s.body[10]=uint8_t(a.rssi);s.body[11]=a.flags;
  fleet::put(s.body+12,a.heap,4);fleet::put(s.body+16,a.sequence,4);
}
inline Owner &owner(){static Owner value;return value;}
inline Ticket begin(unsigned lane){return owner().begin(lane);}
inline void cancel(unsigned lane,Ticket ticket){owner().cancel(lane,ticket);}
inline void record(unsigned lane,Ticket ticket,uint64_t id,uint64_t at,protocol::Bytes body){owner().record(lane,ticket,id,at,body);}
inline void recordTof(unsigned sensor,Ticket ticket,uint64_t id,uint64_t at,const uint8_t *raw,size_t size){owner().record(2+sensor,ticket,id,at,{raw,size},true);}
inline void recordImu(Ticket ticket,uint64_t id,uint64_t at,uint32_t seq,const float *q,const float *gyro,const float *accel,uint8_t accuracy){
  uint8_t body[45];fleet::put(body,seq,4);for(unsigned i=0;i<4;++i)fleet::putf(body+4+4*i,q[i]);
  for(unsigned i=0;i<3;++i){fleet::putf(body+20+4*i,gyro[i]);fleet::putf(body+32+4*i,accel[i]);}body[44]=accuracy;
  record(1,ticket,id,at,{body,45});
}
} }
