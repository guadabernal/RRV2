# T02h decision proposals

Append-only task-local inbox. Record date, decision, rationale, affected contracts and proposed status; integrator alone appends accepted decisions to the canonical log.

## 2026-09-30 — proposed

Affected contract: `contracts/interfaces/gate-adapters.md`; no contract changes.

- T02h-D1: Keep `camera::boot()` out of line in the camera owner implementation,
  common to enabled and disabled builds. It returns the exact `begin()` result
  and starts HTTP only on success; app retains the existing guard and logs.
  This moves the startup policy behind the T19a seam without activating recovery
  or treating HTTP startup success as sensor detection success.
- T02h-D2: Invoke inert estimation then navigation begin hooks after existing
  setup, and service hooks after acquisition on each loop. Existing calls keep
  their order; empty defaults allocate nothing and start no work. Extend only
  the inherited production source filter, preserving all diagnostic filters.
- T02h-D3: Keep composition reachability tests with fake owner services and add
  separate real-camera compilation against SDK fakes for success/failure/disabled
  behavior. Link actual inert modules without hardware libraries and trap C++
  allocations. This proves the new wrapper itself as well as caller wiring;
  simulation and builds do not constitute physical qualification.
