# T04a decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.

2026-09-30 | T04a-D1 | Implement kind9 payload codecs over the existing shared ConfigRequest/ConfigResult values and Frame envelope, with reserved zero credentials filled by existing private seal callbacks. | The decoder authenticates only a complete supported request layout and returns credential-free records bound to current robot/boot/session. Literal True is required; callback errors are redacted. No raw-token getter or duplicate credential store is introduced. | fleet-v2.md/gate-adapters.md, config_transaction modules | proposed.

2026-09-30 | T04a-D2 | Require consistent absent/current active revision fields at the RESULT codec boundary; durable-active additionally requires a matching nonzero requested/active hash. | Receipt/decoding/COMMIT cannot fabricate persistence success. A result's incoming sequence remains received envelope metadata; the writer owns its outgoing sequence. | config.md and CONFIG_TRANSACTION RESULT | proposed.

2026-09-30 | T04a-D3 | Specify bounded non-evicting admitted transaction identities/tombstones per boot, with fail-closed capacity exhaustion; leave concrete capacity and allocator budget to T04b. | Arbitrarily evicting history could re-execute a retired transaction. Reconnect aborts incomplete staging; new boot fences old work. Completed retries require matching identity/hash and a still-current active revision, otherwise conflict reports the current active revision. No arbitrary lifetime transaction count is frozen here. | contracts/protocol/config-transaction.md | proposed; integrator approved the capacity boundary during implementation.

2026-09-30 | T04a-D4 | Keep this card as codecs and precise owner obligations, without a staging/persistence/activation executor. | Cross-language sequence tests prove bytes, duplicate representation, failure reports and identity fencing only; T04b must test actual idempotent execution, reset barriers and interrupted persistence. Existing50-byte legacy CONFIG bytes and real CommandGuard remain covered unchanged. | T04a/T04b ownership and acceptance | proposed.
