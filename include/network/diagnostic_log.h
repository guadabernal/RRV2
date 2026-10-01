#pragma once
#include "network/diagnostics.h"
#include <stdio.h>
#include <stdarg.h>

namespace diagnostics {
constexpr size_t kLogBytes = 1024;
// Numeric, versioned, allowlisted fields only. No credentials, endpoints, raw
// packets or SDK-provided text. The LOG envelope belongs to the delivery link;
// the body always identifies the historical event independently.
class Log {
 public:
  char text[kLogBytes] = {};
  size_t size = 0;
  bool good = true;
  void add(const char *format, ...) {
    if (!good) return;
    va_list args; va_start(args, format);
    const int n=vsnprintf(text+size,sizeof(text)-size,format,args);
    va_end(args);
    if (n<0 || size_t(n)>=sizeof(text)-size) { good=false; return; }
    size+=size_t(n);
  }
  void identity(const protocol::IdentityValue &id) {
    const bool connected=id.kind==protocol::IdentityKind::connected;
    add(" robot=%llu boot=%llu session=%lu", (unsigned long long)(connected?id.connected.robot_id:id.boot.robot_id),
      (unsigned long long)(connected?id.connected.boot_id:id.boot.boot_id),
      (unsigned long)(connected?id.connected.session_id:0));
  }
  void event(const Event &e) {
    add("RRD1 event"); identity(e.identity);
    add(" id=%llu us=%llu category=%u reason=%u source=%u detail=%u code=%ld reset=",
      (unsigned long long)e.event_id,(unsigned long long)e.occurred_us,
      e.category,e.reason,e.source,unsigned(e.detail),(long)e.sdk_code);
    if(e.reset_reason.present) add("%ld",(long)e.reset_reason.value); else add("-");
    add(" received_ns="); if(e.received_ns.present) add("%llu",(unsigned long long)e.received_ns.value); else add("-");
    add(" utc_ns="); if(e.utc_ns.present) add("%llu",(unsigned long long)e.utc_ns.value); else add("-");
    add(" metrics=");
    for(size_t i=0;i<e.metric_count && i<16;++i) {
      const auto &metric=e.metrics[i];
      if(metric.id>=11 && metric.id<=13)
        add("%s%u:%llu",i?",":"",metric.id,(unsigned long long)metric.bits);
      else add("%s%u:%lld",i?",":"",metric.id,(long long)int64_t(metric.bits));
    }
  }
  void loss(const Health &health, const Loss &lost) {
    add("RRD1 loss");
    // Loss is boot-scoped, potentially covering events from several sessions.
    protocol::IdentityValue id={};id.kind=protocol::IdentityKind::boot;
    if(health.identity.kind==protocol::IdentityKind::boot) id.boot=health.identity.boot;
    else id.boot={health.identity.connected.robot_id,health.identity.connected.boot_id};
    identity(id);
    add(" first=%llu last=%llu evictions=%llu ingress_dropped=%llu",
      (unsigned long long)lost.first_id,(unsigned long long)lost.last_id,
      (unsigned long long)health.event_evictions,(unsigned long long)health.ingress_dropped);
  }
};
}
