#pragma once
#include "protocol/features.h"

// Owner-local lifecycle extension points. Defaults are inert: no allocations,
// tasks, hardware effects or active navigation policy.
namespace navigation {
void bindFeatureEmitter(protocol::Submit (*emit)(const protocol::FeatureEvent &));
protocol::Result dispatchFeature(const protocol::WireReservation &, protocol::FeatureReplyBuffer &);
protocol::Result dispatchNavigation(const protocol::navigation::Request &,protocol::FeatureReplyBuffer &);
protocol::Result transportRetired();
uint64_t implementedFeatures();
void begin();    // once, at the end of application setup
void service();  // once per loop, after sensor acquisition
}  // namespace navigation
