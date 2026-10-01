#include "protocol/policy_options.h"
#include <cassert>
#include <initializer_list>
using namespace protocol;
int main(){
 ResetBarrier barrier={1,{0,0,{}}};assert(valid(barrier));
 barrier.id=0;assert(!valid(barrier));barrier.id=UINT64_MAX;
 barrier.old_revision={UINT32_MAX,UINT32_MAX,{}};assert(valid(barrier));
 barrier.old_revision.active_hash.bytes[31]=255;assert(valid(barrier));
 Revision revision={1,2,{}};revision.active_hash.bytes[0]=3;
 Grant grant={{1,99,10},1,UINT64_MAX,UINT64_MAX,revision};assert(valid(grant));
 auto v=grant;v.identity.boot_id=0;assert(!valid(v));
 v=grant;v.owner_id=0;assert(!valid(v));v=grant;v.epoch=0;assert(!valid(v));
 v=grant;v.expires_us=0;assert(!valid(v));v=grant;v.revision.config_epoch=0;assert(!valid(v));
 v=grant;v.revision.calibration_revision=0;assert(!valid(v));v=grant;v.revision.active_hash={};assert(!valid(v));
 PolicyOptions options;options.mode=NegotiationMode::prefer_v2;options.supported=15;assert(valid(options));
 fleet_contract::Offer peer,selected;peer.min_version=peer.max_version=2;peer.supported=7;
 assert(selectOffer(options,peer,3,selected)&&selected.supported==3);
 peer.required=4;assert(!selectOffer(options,peer,3,selected));peer.required=0;peer.supported=15;
 assert(selectOffer(options,peer,3,selected)&&selected.supported==15);
 for(uint64_t mask:{uint64_t(7),uint64_t(71),uint64_t(199)}){options.supported=mask;assert(!valid(options));}
}
