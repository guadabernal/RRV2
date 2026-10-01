#pragma once
#include "protocol/types.h"
#include <esp_timer.h>
// The networking owner implements this loop-owned detached query.
bool fleetCurrentSession(protocol::Identity &, uint64_t &);
namespace sensors {
enum class DemandKind : uint8_t { safety, mapping, recording, calibration, viewer };
struct Demand { uint64_t consumer_id; DemandKind kind; uint64_t expires_us; uint16_t min_rate_hz; };
namespace demand_detail {
struct Table {
  Demand entries[8] = {};
  protocol::Identity remote = {};
  uint64_t generation = 0, expires = 0;
  uint16_t (*rate)() = nullptr;
  uint16_t maximum_ttl_ms = 5000;
};
// One process-wide fixed table shared by the loop-owned control and sensor TUs.
inline Table &table() { static Table value; return value; }
inline bool same(protocol::Identity a, protocol::Identity b) {
  return a.robot_id==b.robot_id && a.boot_id==b.boot_id && a.session_id==b.session_id;
}
inline uint64_t now() { const int64_t value=esp_timer_get_time(); return value<0?UINT64_MAX:uint64_t(value); }
inline void expire(uint64_t at) {
  auto &t=table();
  for(auto &e:t.entries)if(e.consumer_id && e.expires_us<=at)e={};
  if(t.generation) {
    protocol::Identity id={};uint64_t generation=0;
    if(at>=t.expires || !fleetCurrentSession(id,generation) || generation!=t.generation || !same(id,t.remote)) {
      t.remote={};t.generation=t.expires=0;
    }
  }
}
}
inline protocol::Result setDemand(const Demand &d) {
  using namespace protocol;
  auto &t=demand_detail::table();const auto at=demand_detail::now();
  if(!d.consumer_id || uint8_t(d.kind)>uint8_t(DemandKind::viewer) || d.expires_us<=at ||
     d.expires_us-at>uint64_t(t.maximum_ttl_ms)*1000 || d.min_rate_hz>(t.rate?t.rate():0))return {Code::invalid};
  demand_detail::expire(at);
  Demand *free=nullptr;
  for(auto &e:t.entries) {
    if(e.consumer_id==d.consumer_id){e=d;return {Code::ok};}
    if(!e.consumer_id && !free)free=&e;
  }
  if(!free)return {Code::full};
  *free=d;return {Code::ok};
}
inline void releaseDemand(uint64_t id) {
  for(auto &e:demand_detail::table().entries)if(e.consumer_id==id)e={};
}
inline protocol::Result remoteDemand(const protocol::Identity &identity, bool on, uint16_t ttl_ms) {
  using namespace protocol;
  auto &t=demand_detail::table();
  if(!valid(identity) || (on ? !ttl_ms || ttl_ms>t.maximum_ttl_ms : ttl_ms!=0))return {Code::invalid};
  Identity id={};uint64_t generation=0;
  if(!fleetCurrentSession(id,generation) || !generation || !demand_detail::same(id,identity))return {Code::stale};
  const auto at=demand_detail::now();
  if(at>UINT64_MAX-uint64_t(ttl_ms)*1000)return {Code::invalid};
  t.remote=on?id:Identity{};t.generation=on?generation:0;
  t.expires=on?at+uint64_t(ttl_ms)*1000:0;
  return {Code::ok};
}
inline bool demandWanted() {
  auto &t=demand_detail::table();
  demand_detail::expire(demand_detail::now());
  if(t.generation)return true;
  for(const auto &e:t.entries)if(e.consumer_id)return true;
  return false;
}
} // namespace sensors
