#pragma once

// Owner-local lifecycle extension points. Defaults are inert: no allocations,
// tasks, hardware effects or active estimation policy.
namespace estimation {
void begin();    // once, at the end of application setup
void service();  // once per loop, after sensor acquisition
}  // namespace estimation
