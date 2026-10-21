#pragma once

#include "protocol/features.h"
#define RRV2_LOCAL_GRID_API 1
// Main-loop acquisition consumer. Unconfigured begin/service stay inert.
namespace estimation {
struct GridSnapshot;
struct NavigationState {
  protocol::StateSample sample{};
  protocol::Pose2 pose{};
  uint64_t odom=0,sensor=0;
};
protocol::Result captureNavigationAnchor(NavigationState &);
bool navigationState(NavigationState &);
void begin();    // once, at the end of application setup
protocol::Result requestReset();
void service();  // once per loop, after sensor acquisition
// Detached nonblocking copy; false leaves metadata/backing unchanged. Local
// readiness is not motion permission, physical proof or global alignment.
bool snapshot(GridSnapshot &);
}  // namespace estimation
