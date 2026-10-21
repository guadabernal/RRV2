#pragma once
#include "protocol/features.h"
namespace protocol {
enum class NegotiationMode : uint8_t { legacy, prefer_v2, require_v2 };
struct PolicyOptions { NegotiationMode mode = NegotiationMode::legacy; uint64_t supported = 0, required = 0; };
constexpr uint64_t kImplementedFeatures = fleet_contract::KNOWN_FEATURES & ~uint64_t(192);
inline uint64_t dependencies(unsigned bit) { const uint64_t values[]={0,1,11,1,1,3,7,71,1,0,35,15}; return values[bit]; }
inline bool valid(const PolicyOptions &o) {
  if(o.mode>NegotiationMode::require_v2 || (o.supported&~kImplementedFeatures) || (o.required&~o.supported) ||
     (o.mode==NegotiationMode::legacy && (o.supported||o.required)))return false;
  for(unsigned b=1;b<12;++b)if((o.supported&(uint64_t(1)<<b)) && (o.supported&dependencies(b))!=dependencies(b))return false;
  return true;
}
inline bool selectOffer(const PolicyOptions&o,const fleet_contract::Offer&peer,uint32_t caps,fleet_contract::Offer&out) {
  if(!valid(o)||!fleet_contract::valid(peer)||peer.min_version!=2||peer.max_version!=2||(peer.required&~kImplementedFeatures))return false;
  uint64_t selected=o.supported&peer.supported&kImplementedFeatures;
  if(!(caps&16))selected&=~uint64_t(16);
  if((caps&3)!=3)selected&=~uint64_t(196);
  for(unsigned pass=0;pass<12;++pass)for(unsigned b=1;b<12;++b)if((selected&dependencies(b))!=dependencies(b))selected&=~(uint64_t(1)<<b);
  uint64_t required=o.required|peer.required;if(required&~selected)return false;
  fleet_contract::Offer value;value.min_version=value.max_version=2;value.supported=selected;value.required=required;out=value;return true;
}
} // namespace protocol
