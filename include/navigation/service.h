#pragma once

// Owner-local lifecycle extension points. Defaults are inert: no allocations,
// tasks, hardware effects or active navigation policy.
namespace navigation {
void begin();    // once, at the end of application setup
void service();  // once per loop, after sensor acquisition
}  // namespace navigation
