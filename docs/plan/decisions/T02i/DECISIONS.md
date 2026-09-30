# T02i decision proposals

Append-only task-local inbox. Record date, decision, rationale, affected contracts and proposed status; integrator alone appends accepted decisions to the canonical log.

## T02i-D1 — 2026-09-30 — proposed, pending REQ-T02i-1

Use one contracts-owned Python value namespace for the shared `Revision`,
`Result` and `ReadOnlyJSON` vocabulary before binding host lifecycle/config
consumers. Existing T21a defines these only as language-neutral contracts;
creating private substitutes in config/control/API would make future cross-lane
interfaces incompatible. Proposed location is `rrv2.protocol.types`, inert and
independent of runtime, transport and GUI implementations. This is a request,
not authorization to create that path or amend the contract. Integrator must
approve and land the namespace/ownership decision on main before work resumes.

## T02i-D1 resolution — 2026-09-30 — accepted namespace prerequisite

REQ-T02i-1 resolved by integrator main
`ad78a9e62f96ec48a441cac939da630799056c20` (D064). Shared primitive scope and
namespace-only types.md amendment were granted before implementation; resumed
base is `13de090514539f45f368ecd85cb3eb3185d6e28f`. No other ownership expanded.

## T02i-D2 — 2026-09-30 — proposed for integration

Bind the identical immutable config object before legacy initialization without
adding Session dataclass fields/defaults. Domain `prepare_config` performs pure
validation and returns a non-failing pointer-swap commit; prepare all consumers
before publishing any update. The explicit control-owned stopped eligibility
and session fence run synchronously after owner-local lookup. This permits later
control/config work without runtime edits and does not claim physical stopping,
durable activation or new motion safety policy.

## T02i-D3 — 2026-09-30 — proposed for integration

Use owner-local inert factories and per-owner bounded inline callbacks with lazy
allowlisted event production. Isolate failing listeners and report fixed redacted
notices; no default subscription, queue, thread or endpoint is introduced.
Optional service client reads are detached/redacted; legacy command slots reject
through MissionControl, and future ServiceCommands all return unsupported before
payload interpretation. Existing embedded GUI behavior remains unchanged.

## T02i-D4 — 2026-09-30 — proposed for integration

Retain successful legacy transport teardown order and synchronous callback
exception behavior, then close optional services in reverse order before awaiting
recorder aclose. Attempt cleanup for partially started services and all reverse
closes even after one fails. Default aclose immediately delegates synchronous
close; only future recorder ownership introduces actual asynchronous draining.
