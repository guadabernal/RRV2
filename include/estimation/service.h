#pragma once

#include "protocol/types.h"
#define RRV2_LOCAL_GRID_API 1
// Main-loop acquisition consumer. Unconfigured begin/service stay inert.
namespace estimation {
struct GridSnapshot;
void begin();    // once, at the end of application setup
protocol::Result requestReset();
void service();  // once per loop, after sensor acquisition
// Detached nonblocking copy; false leaves metadata/backing unchanged. Local
// readiness is not motion permission, physical proof or global alignment.
bool snapshot(GridSnapshot &);
}  // namespace estimation
