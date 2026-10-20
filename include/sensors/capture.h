#pragma once
#include <atomic>
#include "protocol/types.h"
namespace sensors { namespace capture {
struct Ticket { uint32_t serial=0; };
struct Observation { uint64_t id=0, acquired_us=0; Ticket ticket; };
struct Context {
  protocol::Identity identity={};
  uint64_t connection=0;
  protocol::Revision revision={};
  uint64_t reset=0, generation=0, native_epoch=0;
};
inline bool equal(const Context &a,const Context &b) {
  return a.identity.robot_id==b.identity.robot_id && a.identity.boot_id==b.identity.boot_id &&
    a.identity.session_id==b.identity.session_id && a.connection==b.connection &&
    a.revision.config_epoch==b.revision.config_epoch && a.revision.calibration_revision==b.revision.calibration_revision &&
    protocol::equal(a.revision.active_hash,b.revision.active_hash) && a.reset==b.reset && a.generation==b.generation && a.native_epoch==b.native_epoch;
}
class Broker {
private:
  static constexpr uint32_t disabled=0x80000000u;
  std::atomic<uint32_t> state{2},lock{0};
  Context context;
  bool acquire(){uint32_t expected=0;return lock.compare_exchange_strong(expected,1,std::memory_order_acquire,std::memory_order_relaxed);}
public:
  uint32_t proof() const {return state.load(std::memory_order_acquire);}
  Ticket begin() const {Ticket t;const auto s=proof();if((s&1)&&!(s&disabled))t.serial=s;return t;}
  Ticket complete(Ticket before) const {return before.serial && proof()==before.serial ? before : Ticket{};}
  bool commitSelection(uint32_t serial) {
    if(!(serial&1) || serial&disabled)return false;
    auto expected=serial;
    return state.compare_exchange_strong(expected,serial,std::memory_order_acq_rel,std::memory_order_relaxed);
  }
  void retire() {
    auto s=proof();
    if(s&disabled)return;
    // One attempt under the motor mutex. Contention cannot reopen uncertain proof.
    if(s>=disabled-2 || !state.compare_exchange_strong(s,(s&~1u)+2,std::memory_order_acq_rel,std::memory_order_relaxed))
      state.store(disabled,std::memory_order_release);
  }
  bool publish(uint32_t observed,const Context &value) {
    if(observed&disabled || !acquire())return false;
    bool ok=false;
    if(proof()==observed){
      if(observed&1)ok=equal(context,value);
      else {context=value;ok=state.compare_exchange_strong(observed,observed|1u,std::memory_order_release,std::memory_order_relaxed);}
    }
    lock.store(0,std::memory_order_release);return ok;
  }
  bool resolve(Ticket ticket,const Context &current,Context *captured=nullptr) {
    if(!ticket.serial || !acquire())return false;
    const bool ok=proof()==ticket.serial && !(ticket.serial&disabled) && equal(context,current);
    if(ok&&captured)*captured=context;
    lock.store(0,std::memory_order_release);return ok;
  }
};
static_assert(__atomic_always_lock_free(sizeof(uint32_t),nullptr),"capture fence must be lock-free");
static_assert(sizeof(Ticket)==4 && sizeof(Observation)<=24 && sizeof(Context)<=96 && sizeof(Broker)<=104,"bounded live capture broker");
inline Broker &broker(){static Broker value;return value;}
inline Ticket begin(){return broker().begin();}
inline Ticket complete(Ticket before){return broker().complete(before);}
inline void retire(){broker().retire();}
} }
