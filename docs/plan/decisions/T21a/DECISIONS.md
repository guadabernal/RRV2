# T21a decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.


## 2026-09-30 proposals (pending integration)

- T21a-D1: Keep legacy runtime codecs byte-for-byte unchanged; add dormant strict
  Python/C++ exact-frame and capability-offer codecs with explicit v2 opt-in.
  Fixed shared vectors plus malformed/native parity tests pin migration without
  silently tightening legacy API validation or activating new link behavior.
- T21a-D2: Bootstrap upgrade only through an unchanged authenticated v1 HELLO
  capability and stopped opt-in COMMAND; defer legacy start/ACK side effects,
  use one transport-scale connect-timeout budget, and never downgrade after a
  failed attempted upgrade. Boot identity is distinct from reconnect/session,
  command authority and acquisition identity. Tokens remain private wire data,
  excluded from diagnostics rather than redacted before authentication.
- T21a-D3: Freeze immutable in-process service values, explicit owner factories,
  bounded queue/snapshot/buffer semantics and physical sensor-slot binding.
  Feature support is distinct from calibration, readiness, health and permission;
  typed diagnostics/camera lifecycle operate locally before v2 negotiation.
- T21a-D4: Materialize required gate hooks as a concrete path/signature matrix.
  Existing adapters alone cannot expose config snapshots or activate future
  host services/negotiation under lane ownership. Integrator splits scaffolding
  serially into T02h/T02i/T02j before T02g rather than treating prose as reachable
  runtime wiring. This task implements contracts only, not those adapters.

- 2026-09-30 | T21a-D5 | Add typed authenticated feature-dispatch and exact
  acquisition-stamp provider callbacks to the required gate policy seam. | Without
  these bindings, new config/authority messages and stamped measurements would
  require later network/runtime edits outside lane ownership. | gate-adapters.md;
  integrator amendments `709728d` and `1758329` establish serial prerequisites
  and narrow adapter ownership. | Proposed for acceptance with T21a.
