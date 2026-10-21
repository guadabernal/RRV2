#pragma once
#include <atomic>
#include <stdint.h>
namespace sensors { namespace retention {
class Fence {
  std::atomic<uint32_t> value{2};
public:
  uint32_t get()const{return value.load(std::memory_order_acquire);}
  bool select(uint32_t serial){return serial && !(serial&0x80000000u) && value.compare_exchange_strong(serial,serial,std::memory_order_acq_rel);}
  bool publish(uint32_t expected){return !(expected&0x80000001u) && value.compare_exchange_strong(expected,expected|1u,std::memory_order_release);}
  uint32_t retire(uint32_t expected){
    if(expected&0x80000000u)return 0;
    const uint32_t next=expected>=0x7ffffffdu?0x80000000u:(expected&~1u)+2;
    return value.compare_exchange_strong(expected,next,std::memory_order_acq_rel)&&!(next&0x80000000u)?next:0;
  }
  void retire(){auto v=get();if(v&0x80000000u)return;if(v>=0x7ffffffdu || !value.compare_exchange_strong(v,(v&~1u)+2,std::memory_order_acq_rel))value.store(0x80000000u,std::memory_order_release);}
};
inline Fence &fence(){static Fence value;return value;}
inline void retire(){fence().retire();}
} }
