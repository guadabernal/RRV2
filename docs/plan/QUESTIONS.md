# Restructuring questions and physical validation

The integrator collects questions here without interrupting runnable work. No hardware operation or validation is implied by completed software cards.

## Open questions

- Q001 (physical evidence pending; not a software blocker): What are the exact deployed firmware/source hashes and immutable calibration revisions for robots 1–4? T01a records eight explicit unknowns in `docs/inventory/recorded-fleet.json`.
- Q002 (physical evidence pending): Have robot 3’s right encoder failure, robot 2/3’s IMU mounting issues, or CAM’s camera condition changed since the recorded sessions? No current measurements were performed.
- Q003 (GUI qualification pending): The isolated Python 3.12.13 environment reports Tk 9.0. Host tests pass, but actual GUI display/input behavior has not been exercised; validate with the later client qualification tooling.

## Execution policy

- User authorized autonomous integration on 2026-09-30, including merging plan/setup. No remote push, main reset, secrets access, or hardware operation.
- Each foundation card gets one task_worker session, serially; no post-foundation worker starts before T02g is done.
- Failed submissions receive one correction attempt; a second failed review blocks the card with evidence.
- Runtime supports three child workers alongside the integrator (four active agent slots total); after the foundation schedule up to three distinct eligible lanes, within the requested maximum of four workers.
- Physical inventory, radio, stopping distance, and thermal outcomes remain pending human evidence.

## Implementation follow-ups assigned to existing cards

- Q004 (software delivery resolved by T09a; no physical qualification): T06a retains diagnostics through local snapshot/replay APIs only; operator delivery is still required. T09a must connect bounded diagnostic replay to the existing redacted LOG channel (or approved equivalent), preserving original boot/session/event/loss identity and reserving control capacity. Current-session HEALTH cannot silently relabel historical records. No new card is needed; T06b host diagnostics and T09b pressure handling must retain these records as ordinary bounded log data.

- Q005 (optional camera hardening, T19a review): Existing HTTP URI-registration return values are not checked; start failure retries are covered, but a partial route-registration allocation failure could leave a server missing handlers. A future camera-owned change may add cleanup/retry, with exact shared SDK fixture approval if needed. This does not claim vendor-driver or physical allocation-failure validation.

- Q006 (operator-surface follow-up, assigned existing T09b/T18 work): T06b host snapshots/replay currently expose only an in-process owner-loop API. Make retained host metrics and tracking loss readable through the later client surface using its bounded/authenticated contract; do not claim an existing remote diagnostic endpoint. Any required shared runtime binding follows the contracts request process.

- Q007 (optional standalone camera-page follow-up, T20a review): Automatic cooldown probes recover link/sensor failures, but the standalone page lacks a trustworthy cross-device-boot identity. After a whole-device reboot reuses local generation/frame counters, Play resets its freshness window; a future camera-owned boot-identity binding could automate that reset. Do not infer a reboot from a dropped frame or fabricate a fleet boot identity. T20b should use authenticated registry identity when available.

- Q008 (runtime policy follow-up, existing T10a/T21d owners): T07a uses bounded network-owned deadlines and the existing active connect_timeout_ms projection. Native PolicyConfig currently exposes no write/idle/heartbeat fields; JSON examples write_timeout_ms=1000 must not be confused with a peer-death deadline. Before claiming all active network policy fields applied, document operation-vs-link timeout semantics and add only the required shared projection through the contracts lane. No schema redesign/new scaffold card is implied.

- Q009 (client follow-up, existing T18 API/teleop cards): Expose T04b's documented typed configure/status/abort flow where needed by operators. The real service caller is implemented/tested; this does not claim a current GUI/HTTP configuration endpoint or authorize motion before T05a authority.

- Q010 (optional legacy mapping migration, T12a): Retire explicitly labelled legacy-unverified replay/no-snapshot mapping adapters once remaining legacy consumers migrate. Configured mapping already rejects missing required geometry and never silently falls back. Dynamic terrain/chassis-tilt floor models require separate evidence; no new prerequisite card.

- Q008 update (accepted T07a): Only native connect_timeout_ms is projected. Network-owned5s send-progress/10s peer defaults are now implemented; independently configurable native projection remains a measured follow-up under existing owners, not a new prerequisite. No claim that JSON write_timeout_ms or transport_idle_ms controls these timers.

- Q011 (optional host transport cleanup, T07b consideration): T21d scopes cancellation-after-reservation fail-close to assigned-receipt callers to preserve omitted-callback compatibility. A cancelled asynchronous seal without a receipt can retain divergent sequence state; evaluate broader captured-connection cleanup in transport ownership with explicit legacy behavior tests. Do not roll back/reuse sequences or mutate private policy state.

- Q012 (required runtime integration, existing T16b/T17a and contracts owner): Production navigation readiness and device-expiry conversion need actual boot-scoped, generation-fenced device-to-host timing evidence with a conservative age/error bound. T16a accepts an explicit synchronous acquisition_age_ns(Stamp, MonoNs) collaborator; current runtime has none and remains NOT_READY. Preserve original stamps and unknown uncertainty; never use fresh receipt, Stamp.uncertainty_us alone, guessed zero or a test converter as production proof. Request the exact public provider/binding through the existing contracts lane when integrating real navigation; no new prerequisite card.

- Q013 (required configured acquisition integration, existing T13a/T11c and contracts owner): T11b's approved native snapshot contract distinguishes driver-applied local settings/generation from an optional verified canonical calibration revision. Current control snapshot/hash or USB reporting mirror alone cannot prove sensor settings applied, and structural ResetBarrier alone cannot prove stopped authority. Before claiming configured native mapping/safety readiness, provide an actual validated sensor projection/application and control-issued stopped proof through exact owner interfaces; absent evidence stays NOT_READY. Truthful offline/legacy acquisition is useful but is not that calibration proof. Resolve within existing cards/owner requests, never invent a revision or add a prerequisite card.

- Q004 resolution: Accepted T09a merge8fae71ba0dbf85343039732610fe18af4b24a5ab delivers original-identity bounded RRD1 replay through existing LOG; root2369tests/all12/+2opt-ins. Remote structured diagnostics remain Q006.
- Q014 (optional network throughput tuning): T09a strictly prioritizes fresh STATE over measurement streams, with bounded diagnostic opportunities. Sustained slow links can defer ToF/IMU. Measure before changing fairness; preserve immutable frames, control capacity, acquisition gaps and bounded storage. No new prerequisite or hardware performance claim.

- Q015 (required remaining mapping/storage isolation, existing T13b/T15a): M14/T09b provides cooperative deferred legacy ToF and optional service delivery only. Typed mapping and Recorder remain inline, and a synchronous CPU/disk callback can still block the event loop. T13b must supply bounded mapping-owner ingestion/processing that preserves original typed/legacy observation identity and safety/state admission while independently stalled mapping work does not stall ACK/control/other-robot ingress; request any exact composition changes through contracts. T15a already requires a bounded storage worker and slow-disk isolation. Exercise actual runtime bindings before claiming full processing isolation. No new prerequisite card and no physical-performance claim.

- Q013 partial resolution: T11b M1 accepted mergeec1227bca1a780e4f81e675d4f968e23f71fc34c supplies actual validated projection, control-issued stopped proof and asynchronous driver-readback calibration. T13a must still integrate the configured native grid and T11c its safety consumer; neither readiness nor physical calibration is inferred from provider acceptance.

- Q016 (physical stack/resource qualification pending, existing T13a/T21g): Native local-grid draft accounts32,353B on Plus for owner/cache-lock/6144B reserved call stack; compiler-measured deepest accepted-config path3536B plus208B caller fits, but prebuilt libraries lack complete stack reports. Final software gates must record all board/IMU/opt-in ABI and image sizes; physical qualification must measure loop/acquisition worker stack high-water, free/minimum heap under simultaneous sensing/network/camera/configuration and delayed-driver stress. No reserve, sanitizer test or linker total proves physical stack margin. Record exact firmware/configuration hashes with measurements; no new task card.

- Q013 local-mapping resolution: Accepted T13a merge 5a4397ad1d1a7c6809654b3b4824d1114aa7aead consumes actual configured acquisition/current-revision proof and provides bounded native local readiness. T11c still owns its safety consumer; no motion/physical calibration is inferred.
- Q016 final T13a software evidence: all main board/IMU variants and both protocol opt-ins use native State26208B+guard4B+worst-case padding7B+6144B reserve=32363B. Independent2818/all12/+2 pass; physical high-water/free-minimum heap and unreported prebuilt library frames remain pending under T21g.
