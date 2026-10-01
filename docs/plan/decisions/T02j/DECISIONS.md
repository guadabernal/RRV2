# T02j decision proposals

Append-only task-local inbox. Record date, decision, rationale, affected contracts and proposed status; integrator alone appends accepted decisions to the canonical log.

## T02j-D1 — Split complete policy binding before implementation (2026-09-30)

Proposed, pending integrator resolution of REQ-T02j-1/2. Establish shared typed
vocabulary first, then bind the Python and C++ execution paths in separate serial
foundation cards. The original acceptance criteria remain cumulative before T02g;
typed declarations alone cannot satisfy either caller binding. Two ordered
executors, native partial-write continuation, host deferred controller/ACK effects,
and two languages' bounded feature unions exceed this card's production-line
budget. Common identities and stamps must occupy shared protocol namespaces,
not duplicate owner-private records. Clarify STATE in the Sample kind contract
before introducing an implementation. Live negotiation/configuration/authority
behavior remains deferred to its existing owner cards. No source or contract
amendment is implemented by this proposal.

## T02j-D2 — Preserve per-sensor stream identity (2026-09-30)

Proposed by REQ-T02j-3 after early integrator review: canonical `state`, `imu`,
`tof:0`, `tof:1`, `tof:2` Stamp streams preserve independent acquisition counters
and the established A/B/C slot mapping. Shared `tof` would collide in the frozen
(robot, boot, stream, acquisition_id) observation key. No new metadata is inferred.
