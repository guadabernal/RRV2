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

## T02j-D3 — One bounded vocabulary in both languages (2026-09-30)

Proposed for acceptance. Retain the existing Python Revision/Ok/Error identities
and add common values under the same module, with native equivalents in namespace
protocol. Feature modules own the closed tagged request/event vocabulary and
inert callback defaults. Explicit BootIdentity represents pre-session diagnostic
identity without weakening connected Identity. Distinct stream labels follow
resolved REQ-T02j-3/D070. No parser, domain binding, negotiation, clocks, grants or
configuration activation is introduced by these values.

## T02j-D4 — Whole-frame budgets and atomic publication (2026-09-30)

Proposed for acceptance. Eight-value reply/action caps also enforce 4096 total
encoded bytes including envelope and metadata. Native publication validates all
items before modifying output and uses caller-owned fixed value storage; Python
publishes an immutable tuple only after complete validation. A size check is not
an encoder, a wire send, or evidence of durable activation. Covariance validation
retains original symmetry/signs and exponent-scaled correlations rather than
normalizing away small finite values; paired tests cover extreme and singular
matrices against an exact rational oracle.

## T02j-D5 — Borrowed native values are not owned payload copies (2026-09-30)

Proposed for acceptance. Native byte/string/array/frame/event views remain borrowed
through the immediate synchronous consumer, backed by caller storage or retained
owner storage; callbacks cannot return pointers into expired stack locals.
Asynchronous/queued/drain execution in T02k/T02l must copy backing content within
its own bounded storage before suspending. A FeatureReplyBuffer or Disposition
struct copy does not extend pointee lifetime. SOURCE-MAP documents this explicitly
for later bindings. Native Result retains bounded UTF-8 redacted detail and no
allocation; default handlers leave output parameters untouched.

## Request provenance resolution (2026-09-30)

T02j-D1 split/common namespace proposal was resolved by integrator D068/D069 at
main `0be4a8f41f87e19e709f91821ff668b5c2ef7262`. T02j-D2 stream-label proposal
was resolved by D070 at main `5732e0118dc2c66bfae818102f2ab0e2892ce685`.
Proposals D3–D5 describe this implementation and await integration acceptance.
