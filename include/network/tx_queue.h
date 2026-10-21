#pragma once
#include "protocol/session.h"
#include "sensors/capture.h"

namespace fleet_tx {
// Payload arena plus exactly one encoded, immutable in-flight frame. The wire
// byte admission cap includes both; metadata/storage are fixed, with no heap.
constexpr size_t kBytes = 8192, kRecords = 64;
constexpr size_t kControlBytes = fleet::MAX_PAYLOAD + 34, kControlRecords = 32;
struct Record {
  fleet_contract::Frame frame;
  uint16_t offset = 0;
  uint8_t priority = 0, stream = 0;
  uint32_t capture = 0;
  uint64_t replay_to = 0;
};
static_assert(kBytes<=UINT16_MAX,"record offsets cover the bounded arena");
static_assert(sizeof(Record)<=72,"fixed transmit record budget");
enum class Selection { ready, retired, invalid };
class Queue {
 public:
  explicit Queue(uint8_t (&arena)[kBytes]) : arena_(arena) {}
  uint8_t active[kControlBytes] = {};
  size_t active_size = 0, sent = 0;
  uint64_t replay_to = 0;
  size_t bytes() const { return pending_bytes_ + active_size - sent; }
  size_t records() const { return count_ + (active_size != 0); }
  bool diagnostic() const {
    if (replay_to) return true;
    for (size_t i=0;i<count_;++i) if (rows_[i].replay_to) return true;
    return false;
  }
  bool urgent() const {
    for (size_t i=0;i<count_;++i) if (!rows_[i].priority) return true;
    return false;
  }
  void clear() {
    protocol::detail::erase(arena_, kBytes);
    protocol::detail::erase(active, sizeof(active));
    for (auto &row : rows_) row = {};
    count_=used_=pending_bytes_=active_size=sent=0; replay_to=0; noncontrol_=0;
  }
  // Selected bytes remain immutable. Only complete pending observations retire.
  size_t discardRetired(uint32_t current) {
    size_t dropped=0;
    for(size_t i=count_;i>0;--i)if(rows_[i-1].capture && rows_[i-1].capture!=current){remove(i-1);++dropped;}
    return dropped;
  }
  size_t coalesced = 0, evicted = 0;
  uint64_t replay_delivery_lost = 0;
  // Returns whole records discarded. Ordinary LOG never evicts a measurement;
  // replay pressure is silent so its own loss cannot generate another event.
  bool push(const fleet_contract::Frame &frame, uint64_t replay, size_t &dropped, uint32_t capture=0, uint8_t stream=255) {
    dropped=0; coalesced=evicted=0;
    Record row; row.frame=frame; row.frame.payload=nullptr; row.replay_to=replay;row.capture=capture;
    row.priority = (replay || frame.kind==13) ? 4 : frame.kind==fleet::STATE ? 1 :
      (frame.kind==fleet::TOF || frame.kind==fleet::IMU) ? 2 : frame.kind==fleet::LOG ? 3 : 0;
    const size_t prefix = frame.version==1 ? 0 : 56 /* public feature_wire measurement prefix */;
    if (frame.kind==fleet::TOF && frame.size>prefix) row.stream=stream==255?frame.payload[prefix]:stream;
    const size_t wire = (frame.version==1 ? 26 : 34) + frame.size;
    const size_t cap = row.priority ? kBytes-kControlBytes : kBytes;
    const size_t slots = row.priority ? kRecords-kControlRecords : kRecords;
    bool victims[kRecords]={};
    size_t futureBytes=bytes(),futureRecords=records(),futureUsed=used_;
    auto discard = [&](size_t i) {
      victims[i]=true;
      futureBytes-=(rows_[i].frame.version==1?26:34)+rows_[i].frame.size;
      futureUsed-=rows_[i].frame.size; --futureRecords;
    };
    if (row.priority==1 || (row.priority==2 && frame.kind!=fleet::IMU)) {
      for(size_t i=0;i<count_;++i)
        if(rows_[i].frame.kind==frame.kind && rows_[i].stream==row.stream) discard(i);
    }
    size_t replacements=records()-futureRecords;
    while(futureBytes+wire>cap || futureRecords>=slots || futureUsed+frame.size>kBytes) {
      size_t victim=count_;
      if(row.priority<=2)for(size_t i=0;i<count_;++i)if(!victims[i] && rows_[i].frame.kind==13){victim=i;break;}
      if(victim==count_ && frame.kind==fleet::IMU){
        size_t replaced=0;
        for(size_t i=0;i<count_;++i)if(!victims[i]&&rows_[i].frame.kind==fleet::IMU){discard(i);++replaced;}
        if(replaced){replacements+=replaced;continue;}
      }
      for(size_t i=0;i<count_ && victim==count_;++i) if(!victims[i] &&
          ((row.priority<=2 && (rows_[i].priority==1 || rows_[i].priority==2)) ||
           (replay && rows_[i].priority>0 && !rows_[i].replay_to && rows_[i].frame.kind!=13))) {victim=i;break;}
      if(victim==count_) return false; // rejected replacement leaves old record intact
      discard(victim);
    }
    for(size_t i=count_;i>0;--i) if(victims[i-1]) {
      if(rows_[i-1].frame.kind==13&&replay_delivery_lost!=UINT64_MAX)++replay_delivery_lost;
      remove(i-1);++dropped;
    }
    coalesced=replacements; evicted=dropped-replacements;
    row.offset=used_; rows_[count_++]=row;
    if (frame.size) memcpy(arena_+used_,frame.payload,frame.size);
    used_+=frame.size; pending_bytes_+=wire;
    return true;
  }
  // Select only at a frame boundary. No selected frame can be replaced, even
  // after EAGAIN before its first byte; its reserved sequence remains immutable.
  Selection activateFrame(protocol::SessionPolicy &policy, uint32_t sequence, uint32_t uptime) {
    if (active_size || !count_) return Selection::ready;
    size_t at=0;
    for (size_t i=1;i<count_;++i) if (rows_[i].priority<rows_[at].priority) at=i;
    if(rows_[at].priority && noncontrol_>=4)
      for(size_t i=0;i<count_;++i) if(rows_[i].replay_to) {at=i;break;}
    auto frame=rows_[at].frame; frame.payload=arena_+rows_[at].offset;
    if (frame.seq && frame.seq!=sequence) return Selection::invalid; // never rewrite an explicit reservation
    if (!frame.seq) { frame.seq=sequence; frame.uptime_ms=uptime; }
    size_t prepared=0;
    const auto result=policy.encode(frame,active,sizeof(active),prepared);
    if (!protocol::valid(result) || !result.ok() || prepared!=(frame.version==1?26:34)+frame.size) {
      protocol::detail::erase(active,sizeof(active));return Selection::invalid;
    }
    if(rows_[at].capture && !sensors::capture::broker().commitSelection(rows_[at].capture)) {
      protocol::detail::erase(active,prepared);remove(at);return Selection::retired;
    }
    if(rows_[at].priority) noncontrol_=rows_[at].replay_to?0:noncontrol_+size_t(noncontrol_<4);
    active_size=prepared;replay_to=rows_[at].replay_to;remove(at);sent=0;
    return Selection::ready;
  }
  uint64_t advance(size_t n) {
    protocol::detail::erase(active+sent,n); sent+=n;
    if (sent!=active_size) return 0;
    const uint64_t cursor=replay_to;
    replay_to=0; active_size=sent=0;
    return cursor;
  }
 private:
  uint8_t *arena_;
  Record rows_[kRecords];
  size_t count_=0,used_=0,pending_bytes_=0,noncontrol_=0;
  void remove(size_t at) {
    const auto old=rows_[at]; const size_t end=old.offset+old.frame.size;
    memmove(arena_+old.offset,arena_+end,used_-end);
    used_-=old.frame.size; protocol::detail::erase(arena_+used_,old.frame.size);
    pending_bytes_-=(old.frame.version==1?26:34)+old.frame.size;
    for(size_t i=at+1;i<count_;++i) { rows_[i].offset-=old.frame.size; rows_[i-1]=rows_[i]; }
    rows_[--count_]={};
  }
};
}
