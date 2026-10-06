# T21d decision proposals

Append-only task-local inbox. No implementation decisions recorded yet.

Use `date | ID | decision | rationale | affected contracts | status`. The integrator alone appends accepted entries, with task/commit provenance, to `docs/plan/DECISIONS.md`. Never edit another task's inbox or the canonical log from this task branch.

- 2026-10-01 | T21d-D1 | Add the optional synchronous assigned RequestMeta callback after actual policy sealing and before writer handoff; callback rejection consumes the sequence without writing. | Correlation must use real wire IDs and precede an early HEALTH response; receipt is never a delivery or authority grant. Captured session fences apply before/after registration. | transport.md, runtime/server.py, transport/server.py | proposed
- 2026-10-01 | T21d-D2 | Cancelled sends after transport sequence reservation fail-close the captured connection, including cancellation during asynchronous sealing before assignment. | Policy sealing may not yet have advanced its private sequence, so rollback/reuse or leaving a permanently stale live connection is unsafe. Before reservation cancellation is inert; replacement remains untouched. Delayed assigned drain failure closes only its old writer. | transport.md | proposed; integrator explicitly approved during review
- 2026-10-01 | T21d-D3 | Structural Grant requires an active Revision; authority bit2 requires HEALTH in addition to stamp/config. | Existing grant response uses HEALTH; mask7 cannot truthfully offer authority. Optional peer mask7 selects mask3, required authority fails. Native/Python fixture migrations retain frozen bytes, mode0 and configuration-only behavior. Existing control feature declaration may expand to mask15 only after T05a implements its owner behavior. | types.md, control.md, fleet-v2.md | proposed
- 2026-10-01 | T21d-D4 | ResetBarrier is an inert ID/revision record; trusted control validation proves issued/current/stopped state, and estimator consumes only after successful atomic commit. | No invented Estimate exists before observations or after reset. Absent proof fails NOT_READY; runtime legacy reset rejects active configured origins before map/odom/query mutation while preserving unconfigured/staged cancellation. T05a/T12b own actual issuer/algorithm. | control.md, estimation.md | proposed
- 2026-10-01 | T21d-D5 | Bind optional immutable Record sinks to captured session owners and preserve complete original identity/Stamp/revision/reset fields in JSONL, payload/hash hex. | Wrong/replaced/disconnected identity cannot append. Existing synchronous successful write/flush is not fsync durability or a nonblocking worker. Owner redaction is required; no reconnect carry/time continuity hook is introduced. | types.md, storage.md, estimation.md | proposed
- 2026-10-01 | T21d-D6 | Preserve shared foundation legacy assertions and explicitly migrate only authority dependency masks; add synthetic native declarations 0/3/15 across modes0/1/2. | Actual opted-in caller reachability is demonstrated without advertising unimplemented production authority or changing app wiring. Existing reconnect/PWM/duplicate and staged configuration reset policies remain characterized. | shared fixtures, FLEET_PROTOCOL.md | proposed
- 2026-10-01 | T21d-D7 | Supply native protocol::ResetBarrier alongside Python, with the same nonzero U64 ID and fixed-width Revision including unconfigured zero values. | Existing control begin/finish-reset and local-grid reset contracts share one vocabulary; no native owner should invent a private barrier or infer stopped proof. Cross-language minimum/maximum/zero vectors cover the structural boundary. | types.h, types.md | proposed
- 2026-10-01 | T21d-D8 | Scope D2 cancellation fail-close strictly to callers opting into assigned receipts; preserve omitted-callback cancellation behavior. | This provider adds correlation semantics without changing existing callers. A broader legacy cancellation cleanup, if desired, belongs to later transport policy work (optional T07b consideration). Both paths are characterized under a suspended async seal. | transport.md | proposed; supersedes only D2 scope

### Maintenance M1 proposals

- 2026-10-01 | T21d-M1-D1 | Declare independent v2 keepalive bit9 and reserve legacy HELLO bit5; use only capability-gated canonical post-startup WELCOME with no new payload/opcode. | Native v2 policy ACKs without control/STOP or authority effects. Native legacy advertisement/consumer stays T07b; first WELCOME and capability-off behavior remain unchanged. | fleet-v2.md, transport.md | implemented, checkpoint verification pending.
- 2026-10-01 | T21d-M1-D2 | Heartbeat API reserves one pending5s correlation and retains eight retired ACK sequences, with no timer or automatic retry. Return a credential-placeholder immutable Frame for the normal single encode/seal path. | Bounded late ACKs cannot resume welcome/config or clear a newer request; cancellation never reuses reserved sequence. Captured connection generation is still the transport caller's responsibility. | SessionPolicy.heartbeat/received and transport.md | implemented, checkpoint verification pending.
- 2026-10-01 | T21d-M1-D3 | Preserve old host/native10s idle expiry explicitly and migrate shared deadline assertions only via exact absent/0 versus version1 expectations. | Compatibility is not a claim that an old host sends new keepalive; no fake HEALTH/STOP heartbeat or motion deadline extension. | REQ-T07b-1/-2, shared native/foundation fixtures | implemented, checkpoint verification pending.
- 2026-10-01 | T21d-M1-D4 | Append default-zero native-only FeatureRequest.selected_features and overwrite a bounded request copy from current policy selection after admission. | STOP needs selected reply context before any authority grant: masks0/3 permit ACK only; mask15 permits correlated HEALTH. Caller metadata is untrusted; context is not authority or stopped proof. Wire bytes, RequestMeta and callback signatures stay unchanged, with no native binary-layout ABI claim. | REQ-T05a-3, features.h, device_policy.h, control.md, types.md | implemented; full M1 gates pending.
- 2026-10-01 | T21d-M1-V1 | Checkpoint verification of M1-D1 through M1-D4:1467 host tests, all12 firmware builds, real Plusmode1/CAMmode2 builds, coordination30 and ownership21 pass. | Fresh requirements-only environment initially omitted local project; declared editable installation fixed CLI import without source/test changes. Review remains pending incoming Sample NOT_READY classification amendment from T12b. | M1 checkpoint handoff | verified checkpoint, not final review.
- 2026-10-01 | T21d-M1-D5 | Classify only estimator/mapping Sample NOT_READY as nonfatal transport receipt, without changing the domain outcome or raw-control admission. | Missing initial estimate/history is not peer death. No estimate or projection success is fabricated; control errors, other domain errors, malformed output and captured-session fences remain intact. | REQ-T12b-2, runtime/server.py, estimation.md, mapping.md | implemented; final M1 gates pending.
- 2026-10-01 | T21d-M1-D6 | Migrate only the six post-activation snapshot assertions via exact absent/0 inert versus lifecycle version1 expectations, failing unknown markers. | Provider main retains None; the implemented path must expose the frozen current first-anchor STATE Estimate with matching identity/revision/acquisition and zero initial pose/velocity. All transaction/motion/source-link assertions stay unchanged; public fake values independently exercise both branches. | REQ-T12b-2, test_config_activation.py, shared peers fixture | implemented; final M1 gates pending.
- 2026-10-01 | T21d-M1-D7 | Preserve direct routing call order and domain NOT_READY results while migrating exactly two older expected runtime receipts to Ok(None). | Full regression exposed the two prior expectations after D5; this is explicit approved receipt semantics, with control NOT_READY still fatal and all identity/replacement checks unchanged. | test_config_state_routing.py | implemented; focused21 passed, complete rerun pending.
- 2026-10-01 | T21d-M1-V2 | Final complete M1 author gate:1495 host tests, all12 firmware environments, actual Plusmode1/CAMmode2, coordination30, ownership28 and diff pass. | M1-D1 through D7 are implemented with truthful provider/consumer boundaries; prior environment and intentional expectation migration failures remain recorded. Incoming consumer requests wait integrator's accepted merge SHA. | final M1 handoff | review; author quiescent.

### Maintenance M2 proposals

- 2026-10-01 | T21d-M2-D1 | Migrate only the pending_age1.501 ACK-timeout outcome through an assertion helper selected by the actual ControlState dataclass acknowledgment_fault declaration, never the instance value. Absence retains the exact legacy closed-link/reason assertion; presence requires bool/False/no-factory declaration, open writer, boolean true latch, faulted control/session/goal and exact timeout reason. | A local control acknowledgment deadline must not be confused with transport liveness after the explicitly requested T05a behavior lands. The provider adds no product marker or behavior. | REQ-T05a-4, exact shared extraction assertion | independently tested against current main and17 local synthetic branch/declaration cases; final gates pending.

- 2026-10-01 | T21d-M2-V1 | Exact fixture-only author gate:39 focused tests,1646 full host tests, all12 firmware builds,30 coordination tests and ownership/diff passed. | The legacy main and independently constructed new declarations pass without importing the unmerged requester. T05a consumes the provider only after accepted integration. | M2 final handoff | review; author quiescent.

### Maintenance M3 proposals

- 2026-10-01 | T21d-M3-D1 | Wrap the actual legacy runtime send from before begin_command through record/pending/frame construction and awaited write in the public command_slot context. Initial provider is inert; T07b owns bounded per-connection serialization. | An actual sequence must never be reconstructed after a later reservation overtakes asynchronous sealing; provider instruments entry/exit/failure/cancellation without private policy state. | REQ-T07b-4, transport.md, runtime/server.py | implemented; final gates running.
- 2026-10-01 | T21d-M3-D2 | Select exactly three control characterization migrations through the real asynchronous MissionControl.set_demand declaration. Reject malformed presence; preserve exact legacy absence and all unrelated assertions. | New heterogeneous defaults use each profile and bounded missing-center rejection; moving/in-flight reset must fail atomically while non-reset drain retains captured live-pose distance. Independent synthetic branches reject configuration reuse, origin mutation and hidden motion continuation. | REQ-T05b-1, shared control extraction tests | implemented; focused verification passed.
- 2026-10-01 | T21d-M3-D3 | Project at most eight host-local consumers into the existing SENSORS bool/U16 TTL, with zero unrelated fields and independent native local/remote/USB contributions. TTL/rate validation remains owner admission, not structural codec semantics. | No consumer IDs, rates, wire opcode or schema change; the documented current-session generation query is network-owned and does not grant motion or refresh liveness. Deterministic sensor timer and false/unchanged SDK query stubs pass independently before consumption. | REQ-T05b-2, sensors.md, transport.md, fleet-v2.md | implemented; cross-language projection/native checks passed.
- 2026-10-01 | T21d-M3-D4 | Add optional synchronous legacy observation/quality/inheritance/reset preparation ports without altering strict Odometry.update or typed500ms handling. Only exact declared NOT_READY with boolean unknown permits raw receipt without projection; other failures remain errors. | Telemetry/link admission is separate from pose readiness. Unknown persists across reconnect before mission carry; runtime neither sets ready false nor fabricates pose/time. T12b supplies actual sticky detection and control gating after integration. | REQ-T07b-5, estimation/control/mapping contracts | implemented; fake-owner actual caller tests passed.
- 2026-10-01 | T21d-M3-D5 | Optional legacy reset prepares both owners, rejects partial/async commit ports, rechecks captured session and required stopped evidence, then commits synchronously and rotates query generation. Preserve exact absent-owner behavior and active-config guard. | Preparation failure cannot partially replace pointers/history/quality; stopped proof applies only to invalid localization here. Broader moving reset rejection belongs T05b. Trusted commit callbacks are non-failing/non-reentrant; no rollback claim for a contract-violating commit. | REQ-T07b-5, reset tests/contracts | implemented; focused atomicity/revalidation tests passed.
- 2026-10-01 | T21d-M3-D6 | Unknown-only record/snapshot projection emits pose=None and explicit unknown-displacement; snapshot goal_error_m=None. Absent/false retains exact shape. | Previously retained pose must not appear as newly located observation. Integrator clarification D224 main9be2d83881742b5cbf643d44d3211f598f2eb498 resolves the exact scope request. | REQ-T21d-M3-1, runtime record/snapshot | implemented and tested; final gates running.
- 2026-10-01 | T21d-M3-V1 | Development gate passed1743 tests, all12 builds,30 coordination and ownership15; one full-suite failure is the foundation ownership checker rejecting newly approved T12b exact control paths. | Preserve the strict checker and request only its precise dependency-validated compatibility exception; do not edit beyond M3 scope or claim a full pass. | REQ-T21d-M3-2, M3 checkpoint handoff | blocked/requested; author quiescent after checkpoint.
- 2026-10-01 | T21d-M3-D7 | Recognize only the approved T12b mapping-card mission.py/handles.py/state.py grants, requiring done control T05a and exact T12b→T05a, T07b→T12b, T05b→T07b dependency edges with unique correctly labelled cards. | Integrator main17ad98834f3b4f2d257397b1b53999f93fbbb086 approved the metadata characterization; no product assertion changed. All earlier exceptions/rejections remain. Twenty-five synthetic planned/reviewed and negative cases reject unrelated/broad/shim/duplicate/wrong-lane/missing/substring grants or dependencies. | REQ-T21d-M3-2, test_phase0_boundaries.py | implemented; focused91 passed1.80s, complete rerun running.
- 2026-10-01 | T21d-M3-V2 | Final author gate on b3a67d9735dc227f9e364db666890f52da69e029 after approved metadata correction:1769 host tests/16warnings187.22s, all12 firmware builds13.800s,30 coordination20.500s, ownership16 and diff pass. | No failed product assertion waived; prior development metadata failure is preserved with exact approval17ad988 resolution. Real owner algorithms remain in serialized consumer cards. | M3 final handoff | review; author QUIESCENT after final handoff commit.

### Maintenance M4 proposals

- 2026-10-01 | T21d-M4-D1 | Select only REQ-T07b-6's two shared expectations through exact integer HOST_DEADLINES_VERSION absent/0 versus1; reject unknown/non-integer declarations. | Preserve the current legacy branch without importing unmerged network source; independent synthetic cases exercise both branches and reject wrong identity/sequence, early receipt/write/reservation, finished contenders and premature/unbounded closure or readiness/barrier release. | exact three M4 test files | implemented; focused90 passed2.44s, final gates pending.
- 2026-10-01 | T21d-M4-D2 | Version1 blocked drain permits exactly one receipt/frame/assigned transport sequence and leaves all three operations unfinished until release; completion checks exactly three consecutive real wire sequences and identities under a local bound. Stalled upgrade remains open/disarmed/deferred at measured3s and closes without release after5s within7s total. | Whole-write serialization and transport liveness must not be weakened to preserve obsolete concurrent-before-drain/200ms assumptions. Shared until, negotiation/motion policy and production remain untouched. | REQ-T07b-6 | implemented; consumer actual behavior remains T07b after accepted provider integration.
- 2026-10-01 | T21d-M4-V1 | Final exact fixture-only author gate on b137064ba7639f1dd1a4daf54f3cd0f9e88fbed1:1833 host tests/16warnings216.87s, all12 firmware builds77.774s,30 coordination31.621s, ownership5 and diff pass. | Current main remains independently compatible; actual version1 network behavior must be verified by T07b after this provider's accepted merge. No global waits or product changes and no physical evidence claim. | M4 final handoff | review; author QUIESCENT after final handoff commit.

## M5 — exact HELLO capability and legacy ACK fixture migration

- T21d-M5-D1: The test-only heartbeat_expectations.h reads the real network marker after the production include. Absent/0 preserves the precise prior mask;1 ORs only the shared KEEPALIVE_CAPABILITY, retaining upgrade/camera bits. Invalid values fail compilation. Independent compile cases validate all branches without importing T07b or introducing a production declaration.
- T21d-M5-D2: The one delayed legacy CONFIG fixture uses the existing strict HOST_DEADLINES_VERSION selector. Version1 keeps its fake drain cancellation-responsive, verifies no STOP write/pending reservation/sequence advance while CONFIG is blocked at3s, then one correlated STOP after release. The original CONFIG timestamp and exact late-ACK retirement remain observable; ACK fault never clears or resumes motion. Its local final-ACK idle check requires survival at3s and closure after10s within12s. The old cancellation shim/short idle bound remain only in version0. Independent fake cases reject premature or duplicate effects, changed timestamps, cleared fault, resumed motion, early close and unbounded survival. No production/global helper/motion deadline changes.
- T21d-M5-D3: Keep the capability include/declaration local to the HELLO assertion block because diagnostics fixtures copy only pre-main declarations into temporary sources. Preserve the original exactly-three-frame check before idle expiry; the later disconnect safety STOP is separate from ACK-fault recovery and was never prohibited by the original fixture. Initial author failures exposed both compatibility details; corrected focused and full evidence belongs in the handoff.

## M6 — additive pinned public Wi-Fi disconnect fake

- T21d-M6-D1: Add only public bool disconnect(bool wifioff=false, bool eraseap=false) to the shared WIFI fake. It returns true without changing fake state, RSSI or callbacks, preserving prior consumers. Independent native compilation pins the bool member signature and exercises zero/one/two arguments; an owner-local instrumented copy records false/false and returns failure. This is an inert SDK adapter, not evidence of actual driver cancellation or retry ownership. T08a owns those actual-source lifecycle/order checks after accepted provider integration. No production or other fake API changes.

## M7 — candidate-safe recovery composition

- T21d-M7-D1: Freeze an exact1024-byte recovery envelope using explicit legacy/v2 identity records, host connection generations, original host receipt time and fresh continuity. Available public predecessor freshness must match full boot/kind identity; unavailable historical identity and unpublished candidate identity remain explicitly network-attested. Neither receipt, matching boot nor uptime ordering proves motion/localization continuity.
- T21d-M7-D2: New optional preparation rejects owner aliases and active intent/configuration and preserves only real sticky negative-gap evidence through the accepted public owner port. Legacy three-argument carry/resume remains unchanged until the network consumer chooses the new hooks. Capture estimation once and fence each optional synchronous typed notification against the exact current identity/generation; missing ports mean no consumer, and partial delivery cannot replay.
- T21d-M7-D3: Expose retained current-object connection generation for legitimate disconnected/closing/failed cleanup without granting liveness/authentication. Offline publication is once per retained generation and fenced after owner await. Network T08b must still serialize irreversible once-only predecessor cleanup fully before successor publication, retaining a bounded slot on unfinished cleanup; the provider neither implements nor claims those races.
- T21d-M7-D4: The exact quick-reconnect fixture selects absent/0 legacy carry/resume versus1 fresh owners/no automatic drive. Independent branches reject malformed selectors, aliases and intent/re-drive; no production marker or global timing change. Provider remains independently compatible with current main before T08b consumption.

- T21d-M7-V1: Final author evidence on92036abae27824541f25121ef158f9ca609beced:2062 host tests/16warnings267.02s, all12 dummy firmware builds70.521s,30 coordination tests31.254s, ownership7/diff pass;119 broader compatibility checks passed122.29s. Root source review accepted pending independent gate. Local plan status reports only the documented supplemental T05a dependency mismatch; no product assertion waived. Network replacement and physical operation are not claimed. Final review handoff precedes explicit quiescence and no subsequent author commands.

## M8 — bounded acquisition-owner USB adapter (draft)

- T21d-M8-D1: Use an optional boot-lifetime bound adapter with four expected FIFO ordinals and fixed256-byte reply records. Both sides increment nonreused U64 ordinals only on accepted submission; input is borrowed only during submit, completion capacity is reserved before acceptance, and malformed/out-of-order/duplicate or divergent replies fault the binding permanently without driver fallback. Root approved exact correlation clarification D273 on main9e459e9; consumer implementation remains T11b.
- T21d-M8-D2: Bound acquisition capture reads last confirmed tiny LED cache before scheduling a bounded coalesced blink request; no driver or send runs under synchronization or in worker capture. Main polling applies deferred blink and logs failures. Fields never claim a requested transition already occurred; no one-toggle-per-acquisition or physical timing claim. Unbound capture preserves its immediate legacy behavior. Root approved D274 on main9e459e9; independent concurrent/deferred tests remain required before review.
- T21d-M8-D3: At U64 accepted-ordinal exhaustion, stop further admissions without setting the divergent-owner fault latch; drain the already-reserved final result normally. A targeted production-source copy starts at U64_MAX for an independent boundary test, without introducing a production test API or resetting sequence history.
- T21d-M8-D4: Shared SDK scheduler explicitly advances a real parked task stack through yield boundaries with fixed task/queue counts; no restart-as-step or invisible second owner. Version0 retains exact synchronous byte/topology/power/recovery/IMU assertions. Version1 keeps unadvanced-owner main consumers off the bus, forbids forced deletion/reinitialization, applies streaming changes through owner commands, and tests latest-per-stream IMU coalescing rather than a fictitious synchronous32-first delivery. Synthetic declaration/scheduler tests prove fixture behavior only; actual delayed driver/publication proof remains T11b.
- T21d-M8-D5: REQ-T08b-2 resolution grant31c31268aebf772283384bbe7a8ae923a2e9dbe5 permits only optional-map alias repair: two absent maps are not a shared live owner, while required-owner aliases and a shared present map still reject. Fourteen default/calibrated actual Session cases preserve identity/generation/quality/readiness guards; no replacement algorithm is changed.
- T21d-M8-D6: Native offline snapshot is a concrete four-slot detached owner value with caller backing<=16384 total/4096 per payload, kind+slot health keys, nonreused local acquisition IDs and checked driver-observation time. Optional full Stamp/calibrated Revision requires actual captured/validated proof; USB mirror and control active hash are not proof. Typed configure remains NOT_READY until projection/stopped proof exists (canonical follow-up Q013); no fabricated UTC/exposure/readiness.
- T21d-M8-D7: Add a three-output worker-safe captureFrameLed overload for state/transition/commandedDuty atomically, retaining the original two-output callback ABI. Keep commanded duty separate from confirmed applied duty (OFF+DUTY255 means state0/command255/applied0). Actual USB tests pin retained capture values across later commands and real concurrent cache reads; the standalone sensor fixture supplies an explicitly synthetic overload. Root approved this existing-path clarification as D276; no new sensor API or mirror read is required.
- T21d-M8-V1: Initial frozen d27636cc64766165cabab9ee4b563689d3968434 author run passed2152tests/16warnings361.93s, all12default builds77.561s plus actual Plusmode1 6.685s/CAMmode2 6.852s,30coordination31.876s and ownership11/diff. Pre-submission review found three future-consumer fixture gaps despite passing current baseline: synthetic headers must undef real declarations including absent, shared SPARK needs its public integration setter without duplicate injected copies, and new-worker readiness must be disabled before START can advance acquisition. Corrected only fixtures with independent regressions; no production/build-input change or waived acceptance. Final corrected host evidence follows in handoff; original all14 evidence remains explicitly tied to d27636c.

- T21d-M8-V2: Corrected author source0eeb9a5b0f9e19b720568f04e07a582245ec942e passes240focused36.01s and exact2158host/16warnings286.15s, finalownership11/diff. All14 actual default/Plusmode1/CAMmode2 builds are retained from d27636c with byte-identical production/build inputs, as expressly accepted by integrator; coordination30 inputs likewise unchanged. Root independently gates final rebased source. No actual sensorworker/calibration/hardware claim; complete review handoff precedes explicit quiescence and no later author command.

## M9 — existing IMURST fake collaborators

- T21d-M9-D1: Complete the shared actual-sensor HARNESS's already-public void imu::hold(int) / int imu::intLevel() symbols. hold appends only an observable hold:<level> event; intLevel returns configurable imuIntLevel default1. Generic main-loop and deterministic task callers are both valid. Independent signature/link/call tests prove0/1/-1 recording, configured observations and unchanged samples/time/task/queue/bus state; this neither resets hardware nor proves the future consumer's IMURST/worker behavior. Production and every prior fixture assertion/source list remain unchanged.

- T21d-M9-V1: Frozen implementation60ce39514ebe0e64f048f791073c84100877155a passed79focused24.31s, exact2160host/16warnings367.53s, all12dummy builds76.312s,30coordination31.979s and ownership4/diff. Only final card/inbox documentation follows; no product or consumer proof inferred. Local plan validator has the documented supplemental T05a dependency-status mismatch, for integrator synchronization. Final review handoff precedes explicit quiescence and no later author commands.

## M10 — auxiliary acquisition duty observation

- T21d-M10-D1: Add uint8_t usb::commandedLedDuty() as a cache-only read under the existing tiny LED synchronization in bound and unbound mode. Primary A alone uses coherent three-output capture and its transition/blink side effects; auxiliary B/C keep zero state/transition and retain their own acquisition-time commanded-duty byte. OFF+DUTY255 means commanded255, not applied0. No driver, mirror mutation, log or send accompanies observation. Independent real USB tests distinguish unchanged pending transition, no new blink request and preserved existing deferred request; synthetic fixture support does not prove future actual sensor consumption. Canonical D290 already records the requester semantics.

- T21d-M10-V1: Frozen source58eb5c395ad0eb330ecaaace78d72e7588667825 passes83focused27.69s, exact2201host/16warnings380.70s, all12default builds81.459s plus actual Plusmode1 7.502s/CAMmode2 7.999s,30coordination31.494s and ownership7/diff. Root read-only review found no blocker. Local plan has only documented supplemental T05a status mismatch; synchronized main validation remains integrator-owned. Final card/inbox handoff is the only later change and precedes explicit no-process quiescence with no subsequent author commands.

## M11 — priority-aware shared completion assertions

- T21d-M11-D1: Select only exact integer0/1 (absent means0) from the real queue declaration; reject booleans, suffixes, expressions and unknown values at compile time. Keep the exact legacy final-position assertion. Queue1 checks only newly emitted ACK correlation10/status0 and copied path completion once/in order, full contiguous sequence and current v2 identity. Trailing STATE must match the existing synthetic capture/policy payload exactly; trailing LOG uses the existing1024-byte UTF-8 bound and excludes the fixture token. Shared Text validation checks codepoints without introducing a private RRD1 codec. Tests extract the actual helper and independently exercise positive/negative data on current main; no queue production code or unfinished consumer is imported. Canonical D292 records the accepted intent.

- T21d-M11-V1: Frozen implementationd5f98f334c2ea4d661cff75358df259e68ecf1cb passes72focused9.03s, exact2251host/16warnings426.44s, all12dummy builds79.053s,30coordination33.013s and ownership4/diff. Root review's LOG1024/UTF-8/redaction refinement preceded final source freeze; no acceptance waiver or consumer import. Local plan retains documented supplemental T05a status mismatch for integrator synchronization. Final card/inbox handoff precedes explicit no-process quiescence and no later author command.

## M12 — heartbeat response-window fixture

- T21d-M12-D1: Under the exact real queue declaration1, capture the emitted-frame boundary before each heartbeat and require one new ACK with exact five-byte correlation/status, current v2 identity and full contiguous sequence. Absent/0 retains the original final-position assertion verbatim; malformed selectors compile-fail. Only bounded1024-byte redacted UTF-8 LOG may trail because this actual fixture has no STATE provider. Independently compile the actual helper for old/new/malformed selectors and corrupted window/ACK/LOG evidence. Keep all six protocol/control-feature combinations and authentication/zero-control-effects checks unchanged. Canonical D299 governs this fixture-only migration; no production queue or unfinished consumer imported.

- T21d-M12-V1: Frozen implementation3a9b455b0014ee64ba1546b22e531efd039d342a passes124focused26.20s, exact2355host/16warnings393.12s, all12dummy builds80.353s,30coordination33.257s and ownership4/diff. Root source review found no blocker. Local plan has documented supplemental T05a status mismatch for integrator synchronization. Final card/inbox handoff precedes explicit no-process quiescence and no later author command. No production queue, unmerged consumer or physical proof claimed.

## M13 — native offline grid and configured acquisition provider

- T21d-M13-D1: Document distinct mapping-owned boot-local metadata, not a weakened wire Stamp. Freeze the minimal public bool snapshot(GridSnapshot&) and caller-owned signed-byte backing with a65536-cell maximum plus metadata/buffer budget. Full false-result metadata/backing preservation applies even with sufficient capacity; explicit missing age/alignment/configuration evidence stays unknown. D301–303/D306 retain one genuine stopped barrier finalizer and no extra issuer or activation API.
- T21d-M13-D2: The exact literal0/1 public grid declaration selects the unchanged legacy lifecycle/source set or actual service/local_grid with unavailable read collaborators and aborting effect collaborators. Independent synthetic tests compile the actual helpers, detect metadata/backing mutation and forbidden effects, and mask inherited declarations. The small demand facade preserves the public types/layout/signatures and traps set/release rather than executing its inline production implementation. Synthetic values are not proof of configured mapping or physical acquisition.
- T21d-M13-D3: D305/REQ-T11b-6 changes only the conflicting shared fake pointer alias and exact prior-fixture references, plus four NOT_READY/false unchanged-output control ports. Literal test-only external selector1 omits those definitions and requires each supplied collaborator at link time. Forward declarations and an explicit safe test LocalConfig prove the port before the real projection implementation lands; no unfinished consumer import, production fallback or calibrated success is introduced.


- T21d-M13-D4: Public completeness is compiled from actual configuration/snapshot headers before defining any synthetic value fallback. Real future LocalConfig/ConfigSnapshot must never collide with a provider test's explicit minimal types. Independent complete/incomplete cases preserve unchanged-output proof without importing unfinished M1.
- T21d-M13-REQ1: Full author development run on d253d274 found2415passes and2 setup errors from the one remaining old fake pointer assertion in test_acquisition_provider.py. Request only that exact alias replacement; no old-name macro/global compatibility workaround, because genuine namespace fleet must remain available. Corrected owned completeness suite153passed; all12/coord30 passed on original freeze, but full acceptance remains blocked until the exact amendment and complete rerun. This is not a submitted independent-gate failure.

- T21d-M13-REQ1-R: Integrator main d031cba07cf36e02b74cb2e41eb352dc541473da grants the exact remaining IMU fake-pointer assertion. Applied only fleet==nullptr→sensorFleetFake==nullptr after clean root rebase including accepted T09a; all prior no-effect assertions remain. The earlier failed author gate remains recorded; final-source full checks follow this correction.


- T21d-M13-V1: After exact alias grant d031cba and clean root rebase including accepted T09a, frozen c624f8636fddc58625bcbe666a96b8269b38d79c passes210 focused/2433 fullhost with16warnings342.24s, all12 dummy builds75.661s,30 coordination31.467s and ownership10/diff. The earlier author-development alias failure and complete correction remain recorded; no submitted independent-gate quota or assertion waiver was used. Local supplemental T05a plan-status mismatch remains explicitly for integrator synchronization. Final card/inbox review precedes no-process quiescence; no later author commands.


## M14 — host caller and deferred owner boundaries

- T21d-M14-P1: Use a closed tagged immutable built-in bytes envelope for optional consumer admission so the network never imports runtime/API/mapping implementations. Payload bytes account for original detached frame/pose/event provenance; callback metadata is fixed/bounded scalar bookkeeping with weak owner references. Preserve critical inline observation/control/estimation, synchronous disk behavior, and legacy unverified clamped-pose compatibility. New deferred mapping requires genuine captured bracket evidence and owner/context/reset/settings fences, without newer pose reads at delivery.
- T21d-M14-REQ1: Existing foundation ownership characterization rejects the main-approved exact mapping exception (one focused test failed0.05s). Request only the canonical T21d exact state.py/live_map.py exception with completed T12a and serialized T12b dependency evidence plus strict negative cases. No import boundary or other lane exception is relaxed; no product change or submitted gate failure at this request-only checkpoint.
- 2026-10-01 | T21d-M14-D1 | Runtime propagates command_op through both pre-reservation public methods and expands exact integer capacity to1–16/default4; transport changes are signatures only. | Actual scheduling/STOP allowance stays network-owned and absent optional consumer port preserves baseline. | runtime/launcher.py, runtime/server.py, transport/server.py, transport.md | implemented; independent provider tests, full gates pending.
- 2026-10-01 | T21d-M14-D2 | Optional work is exact built-in (mapping|service, canonical UTF-8 bytes<=65536), charged2048+payload through completion; weak-reference callback with bounded scalar/hash metadata only. Public mapping:tof/service:u64:stream keys separate consumers; all A/B/C map work shares FIFO. | No cross-domain networking imports, arbitrary retained objects or per-subscription interference; context count and retirement cancellation remain network-owned. Actual Ok(generation) is retained ownership, not retirement permission. | transport.md, gate-adapters.md | implemented; root/network draft agreement, final acceptance pending.
- 2026-10-01 | T21d-M14-D3 | Legacy mapping admission publishes only well-shaped detached latest/safety observations; deferred projection requires original real <=250ms history bracket. Fixed local seal/key and nonreused generation/ordinal reject tampered/cross-owner/retired/reordered work without an unbounded ledger; context references are weak. | No new pose read at apply, reset cannot resurrect old work, no fabricated world/boot/age evidence. Existing synchronous clamped adapter remains explicitly unverified and unchanged. Typed mapping and synchronous recorder remain inline; arbitrary CPU/disk isolation is not claimed (Q015/T13b,T15a). | mapping.md, mapping/state.py, mapping/live_map.py | implemented; actual mapping compatibility/negative tests, full gates pending.
- 2026-10-01 | T21d-M14-D4 | Strict shared ownership exception recognizes only the approved two mapping paths on canonical contracts T21d, unique completed T12a/direct dependency and unique serialized T12b successor. | Characterizes integrator metadata without weakening unrelated lane/import/shim rules. REQ-T21d-M14-1 resolved main6c7d827639a1948ec05cdaca790785e906ae7c2a. | foundation/test_phase0_boundaries.py | implemented;131 foundation tests passed.
- 2026-10-01 | T21d-M14-D5 | A dead captured weak reference never equals an absent current geometry; require a non-None identical live referent. | Otherwise garbage collection could permit calibrated deferred work to run through legacy projection after geometry removal. Exact no-fallback regression and515 focused passes; implementation4becc1d. | mapping/state.py, test_deferred_mapping.py | implemented; full final rerun pending exact fixture amendment.
- 2026-10-01 | T21d-M14-D6 | Request only existing host transport-migration test's two injected command-slot/reserve signatures and STOP opcode forwarding assertions. | Mandated command_op propagates correctly; old fake rejects it before signaling entered and hangs. Preserve all four original ordering/cancel/record cases; no production compatibility fallback. REQ-T21d-M14-2 pending integrator grant. | test_host_transport_migration.py requested only | blocked; no outside edit.
- 2026-10-01 | T21d-M14-D7 | REQ-T21d-M14-2 resolved main eac22107cde150a6d2382f1f810223e16c3511ac; migrated only two existing local fakes to keyword-only command_op=None, exact STOP assertions and unchanged keyword forwarding. | All four old ordering/failure/cancel/before cases retained; no kwargs swallowing or production fallback. Expanded focused suite609 passed23.04s after root rebase. | test_host_transport_migration.py | implemented; final fullhost/all12 gates beginning.
- 2026-10-01 | T21d-M14-final | Final frozen source02610c00d041448d7f56fbd3254655952f0da666 passes609 focused, exact2580host/16warnings327.59s, all12default builds14.088s, coordination30 and ownership15/diff. Both exact requests resolved with main SHAs in card; final handoff retains interrupted development provenance. | Ready for integrator independent gate, not task done. Cooperative legacy mapper/optional notification provider only; typed CPU and Recorder isolation remain explicit owner limitations, and network owns original dispatch receipt/retirement/queue algorithms. | current exact M14 paths | REVIEW / QUIESCENT after final handoff commit; no further author commands/edits until reassigned.
- 2026-10-01 | T21d-M15-D1 | Four historical synchronous characterizations explicitly set their actual transport's optional submit_consumer port to None. | Preserves accepted absent-port semantics after a future network implementation adds the method. All existing assertions and the later Paused present-port branch remain byte-for-byte unchanged; no production fallback, polling, selector or unmerged consumer import. | Exact four M15 test scenarios | implemented; independent current-main gates pending.
- 2026-10-01 | T21d-M15-final | Exactly four absent-port fixture setup lines preserve all old assertions and later positive Paused branch; frozen77dc82ff67e04c15894ddf3afcf32d1dc60fc1d4 passes256 focused, exact2632host/16warnings440.57s, all12builds77.292s, coordination30 and ownership6/diff. | Initial focused-only missing test_geometry collection context is recorded; complete source suite passes without modifying that unrelated test/import. No production or unfinished owner source. | exact four M15 fixture scenarios | REVIEW / QUIESCENT after final handoff commit; requester resolution awaits independent accepted merge.

### M16 — actual committed revision without cross-task Engine reads

REQ-T13a-3 / canonical D324: add only the complete-Revision bool query and a fixed <=64-byte cache within the existing MotorPublication adapter. One atomic_flag try attempt fences readers and writer entry. Reader never reaches Engine/parser/storage/motor; writer holds cache before motor entry through final leave. Failed cache/motor entry preserves old proof. Candidate publish precedes durable selection, so only final Engine active() at leave can populate the cache, and motor release precedes cache release. Failed/ambiguous rollback clears proof; successful rollback restores actual old revision. No publication counter, identity, issuer, schema change or physical calibration claim. Existing loop-only ports remain unchanged.

The snapshot consumer linearizes at a successful query and retains explicit revision; this is no guarantee against later activation and no motion permission. T13a owns its actual immediate-reader regression and consumption after provider acceptance. New tests use accepted actual service/Engine/NVS/validation/motor sources with local SDK failure injection, synthetic validated documents and public unavailable collaborator; no unfinished T13a source. Dedicated ASan/UBSan and ThreadSanitizer binaries exercise real transactions and deterministic cross-thread transaction phase probes. Resource reservation includes64 cache bytes in the existing total configuration budget. All old shared fixture assertions remain intact.

### M16 synchronization refinement — target instruction bound

Supersedes the atomic_flag choice above without changing the publication lifecycle. Actual Xtensa disassembly of5868000 showed byte atomic_flag test_and_set compiler retry loops. Use naturally aligned atomic<uint32_t> strong compare_exchange once (expected0→1) and release store; compile-time always-lock-free check. Actual target query now contains one S32C1I and no retry edge; only helper call is bounded32-byte Hash equality. Root approved this exact owned-path correction. No counter or new public identity. Preserve failed entry and cache→motor order. Initial fullhost was intentionally interrupted on own PID72377 after313passes42.66s/exit2; no fullpass claimed. Initial all12 passed73.538s but final source requires rerun. Corrected focused185passed30.97s including both TSan scenarios.

### M16 requested callee-bound correction checkpoint

REQ-T21d-M16-1 requests exactly src/sensors/service.cpp TryGuard/four lock definitions after root confirmed the same byte-atomic retry loop in the actual snapshot callee. No outside edit occurred. Preserve sensor semantics and private fixture compatibility with an aligned32-bit one-attempt lock, source-derived tests inside the already assigned provider file and final target evidence. Corrected control source777e2d3 focused185/all12 passed; a fresh fullhost was intentionally stopped at286passes19.24s/exit2 for this scope amendment. It is not a full pass or submitted-gate failure. Same card remains blocked/quiescent pending exact main approval; actual opt-ins/fullhost are still required.

### M16 approved sensor guard bound

REQ-T21d-M16-1 resolved main73b33e76facbbeb8e90be2aa75d0b7575594dfb3 after root rebase677f86d. Only sensors/service.cpp TryGuard and its four lock definitions now use the approved aligned32-bit single-CAS wrapper; existing private test_and_set/clear signatures and success/failure memory order are retained. Failed guards never release somebody else's lock. No SDK, driver, public API, scheduling, acquisition or unrelated atomic change. Source-extracted exact guard tests exercise all four locks, real threads/coherent protected values, contention, no allocation and TSan; accepted actual sensor/configuration harness tests remain unchanged. Expanded focused295passed48.86s, initial resumed all12passed33.387s. Final fullhost/opt-ins and target/resource evidence follow on frozen source.

### M16 final author evidence

Final implementation69d75d5731c5cd9eee5f954797b1d332562812e3 on approved base73b33e76facbbeb8e90be2aa75d0b7575594dfb3 independently passes focused295, exact fullhost2649/16warnings416.48s, all12 and actualPlusmode1/CAMmode2, coordination30 and ownership9. Main request resolution is recorded in the card. Actual target evidence confirms one word-CAS acquisition/no retry backedge for query/writer/snapshot on both boards; cache48bytes/query32-byte ownframe, sensorfourlocks16bytes(+12), sensor snapshot1104-byte ownframe. These are bounded compiled software resources and sanitizer/transaction evidence, never hardware timing/calibration/high-water evidence. Exact current final host log is /tmp/T21d-M16-complete-pytest.log; earlier interrupted logs remain historical. Source and all running checks complete; committed review/quiescence permits root independent integration and then actual T13a consumer completion.

### M17 — requested active radio value, not applied RF state

REQ-T10a-1 / D331: append copied optional RadioConfig to the existing native PolicyConfig hook, with explicit finite binary64 requested power, closed enums, address-order IPv4 octets and optional copied six-byte BSSID. DHCP/absent-BSSID bytes are canonical zero; static subnet validity exactly mirrors existing validation. Canonical Values populate only after full validation; readPolicyConfig returns active Values+Revision together, preserving output on missing active state and detached prior values across later commit. No new app hook, schema/wire field, SDK behavior, network timer or physical readback claim. A minimal C++11 constructor preserves old four-argument brace calls and {} under Wextra/Werror, including missing-field warnings; values remain standard-layout/trivially-copyable, not literal aggregates. Bounded RadioConfig<=48/PolicyConfig<=112 and existing control memory assertions remain.

Pinned local Arduino2.0.17/IDF4.4.7 headers verified exact PS/bandwidth/TX get/set signatures and five-argument begin/config boundary. Shared fake copies IP/BSSID, delegates explicit five-argument begin to the unchanged instrumentable two-argument method, and exposes inert success plus deterministic fake failures/readback. Exact shared/control three builders emit esp_wifi.h only; five network-owned builders remain T10a work after acceptance. Existing assertions/setSleep/setTxPower behavior remain untouched. Fake ESP error macros match SDK style; independent test also compiles the unchanged actual-control caller's NVS-before-network include order.

Actual provider tests use accepted canonical parser/Engine/NVS/motor code, synthetic validation evidence and no unfinished T10a import. They pin active/staged/rejected/retained/recovery/fallback values and revision hashes, C++11 defaults/invalid typed fields, binary64 precision, subnet/nonfinite/noncanonical/missing-radio rejection and exact public SDK signatures/copy/failure behavior. First focused draft exposed a rich test document one byte over unchanged4608-byte cap and abort retaining a forbidden hash; corrected only the new test name/request fields. No production acceptance/schema limit was changed. Expanded200passed66.14s, then final49-provider tests13.96s include the last precision/absence cases. Full gates pending source freeze.


### M17 compact owned value and exact fixture request

The initial actual full run on d34fbc5 completed2756passes,5 setup errors from the historical160-byte context assertion, and one560-byte makeContext stack failure. Refine only owned RadioConfig natural ordering (binary64 first) and PolicyConfig constructors (dedicated zero initialization, copied const-reference arguments) to remove padding/temporary stack without packing, field loss or warning suppression. Actual host/target Radio32/Policy96/Context168 and target Values64/Snapshot4728/Engine12688 remain bounded. Existing unchanged callback test now passes with maximum480<=512, alongside49provider cases (50passed8.24s). REQ-T21d-M17-1 asks only the historical native context assertion160→168; every other memory/allocation/identity/stack assertion stays exact. All12/+2 passed before refinement, explicitly not final-source proof; complete gates follow root approval. Same card blocked/quiescent after committed handoff, no outside fixture edit and no submitted-gate failure quota used.

M17 request resolution: main3e7d115bc87d225817e57b0a8362118a92fbeb0d grants exactly native_session_policy.cpp context160→168. Applied only that assertion after root rebase; all other memory/stack/no-allocation assertions preserved. Final full gates follow.


### M17 final author evidence

Final sourcef6b2a7a83ccfbdecffccb33eb09208965bca2877 on approved3e7d115 independently passes56focused, exact2867host/16warnings514.54s, all12dummy builds, actualPlus1/CAM2, coordination30 and ownership14/diff. Requested-only radio remains distinct from SDK/readback/physical evidence. Actual target Radio32/Policy96/Context168, Values64/Snapshot4728/Engine12688; both boards' readPolicyConfig ownframe192, unchanged host all-helper stackmaximum480<=512. Only approved context assertion grew160→168; every other budget remains. Exact final logs use /tmp/T21d-M17-complete-*; initial failed full and pre-refinement build evidence remain preserved, not final proof. Source frozen and processes complete; review handoff precedes explicit no-command quiescence, root independent gate remains required.


### M18 local composition without native safety implementation

Q017/D339: Only a real control owner may declare literal RRV2_CONTROL_LOCAL_API1 and supply startLocal/serviceLocal/transportRetired. App references none when absent/0; binds USB/retirement before network startup, gates start and post-estimation tick on both valid bindings, and never automatically starts. Duplicate/late/invalid binding latches unavailable, so an older start cannot survive failed app startup. USB strict bounded LOCAL START forwards exact Result code and stops on failure; LOCAL STOP bypasses optional admission. Malformed/reentrant callbacks fail closed. Synthetic positive callbacks are routing evidence, not stopped/safe permission.

Ordinary socket/radio/liveness loss invalidates generation and clears/ closes all connection state before optional retirement. Valid OK means owner revoked remote authority AND aborted session-scoped configuration/pending remote operations; continuation depends entirely on already explicit local_safe authority/current safety. T11c owns those actual effects. Hard auth/framing/policy/OTA and explicit stops remain unconditional; bound explicit no-transport stop also stops. Absent-owner stop-before-close ordering and repeated-close behavior remain exact. No network timer/retry/queue algorithm, radio application or control implementation changes.

Development tests: legacy60passed; initial new65passed2failed were test partial-write flush timing and reentrant helper assuming successful connection, corrected within new tests. Corrected78passed2failed were absent/0 synthetic prebinding assumptions; absent app correctly performs no competing bind, so only implemented partial-startup scenario prebinds. Expanded271passed27.42s; final82provider cases18.27s include real legacy authenticated STOP and bound legacy EOF. All global assertions preserved. Full gates pending source freeze.


### M18 final author evidence

Frozen8c5160551e6bd5921733af44a94ddadfa4d0d0c9 independently passes final82provider/expanded271focused, exact2949host/16warnings472.02s, all12 in84.682s, actualPlus1 7.889s/CAM2 7.995s, coordination30 and ownership12/diff. Production local marker remains absent; synthetic owner success is callback routing only. Actual consumer must verify safe stopped startup and on retirement revoke grants/abort session-scoped config/pending remote work before validOK. Duplicate/late binding latches unavailable, explicit no-transport bound STOP stops, absent stop order preserved. Final logs /tmp/T21d-M18-*; earlier development fixture failures/corrections remain recorded. Review handoff is committed before explicit no-command quiescence; independent root acceptance still required.

## M19 — optional persistent-client reads

Q018 is implemented as a trailing optional frozen RuntimePorts.reads adapter,
not another service lifecycle or endpoint. Discovery uses public actual transport
queries; unconfirmed/unavailable identity is explicit None and legacy boot stays
unknown. Complete committed Revision requires published active ConfigSnapshot
agreement with public control.configurations.status; its existing lazy expiry
classification does not send/arm/renew. This avoids a second runtime activation
cache and preserves reset/invalidation semantics. Published configuration state,
link facts and control readiness are separate from motion permission.

Diagnostics adds only bounded public retained host_epochs enumeration. The read
adapter validates opaque handle/cursor types and limits before existing numeric
snapshot/replay/usage reads; epochs never alias by robot key and CLOSED guards
cover shutdown/partial start. Names are credential-redacted and capped128 UTF-8
bytes; no candidate/profile/socket/Session/raw LOG is returned. Actual loopback
and actual configuration-transaction tests distinguish these provider guarantees
from future T18a endpoint/authentication implementation.

### M19 compatibility request checkpoint

The existing shared lifecycle factory pins all five RuntimePorts dataclass fields,
so the required optional sixth read port needs an exact assertion migration under
REQ-T21d-M19-1. Its held recorder drain turns the startup assertion into a wait;
bounded direct-factory reproduction proves the field mismatch without changing
lifecycle behavior. Full author gate was deliberately interrupted (exit143), not
passed. Keep exact factory fields plus strict ClientReads type and all original
ordering/assertions; no production rollback, broad fixture relaxation or extra
card. Await integrator amendment before touching that historical shared path.

### M19 characterization request resolved

Main47c0f1205d165a38ee8e1a24441926bf5e4b1c1d grants the exact sixth-field/type
fixture update and only T21d/contracts api/client.py + transport/diagnostics.py
ownership exceptions. The checker requires unique completed network predecessor
T09b and the unique accepted API descendant chain T18a→T11c→T13a→T12b→T21d.
Sixty-eight synthetic cases preserve rejection of wrong task/lane/native-owner
lane, arbitrary file/directory/shim/extra grants and each invalid chain edge.
All original lifecycle/drain/motion assertions remain unchanged. Focused boundary,
lifecycle and provider checks231 passed2.70s before final full rerun; no product
change, native scope or relaxed timing was necessary.

### M19 final author acceptance evidence

Frozen source6c14537acb355cd4be246f394566b77d154917fe independently passes author
3028host tests/16warnings442.95s, all12 default non-operational firmware builds,
231focused/30coordination and ownership12. The initial interrupted fixture run is
retained as historical evidence, superseded only by the complete final run after
main47c0f12's exact compatibility grant. No native opt-in/endpoint/physical claim.
The only local validator mismatch is the documented historical done-dependency
versus supplemental-review status; integrator validates synchronized metadata.
No further provider scope or outside request remains. Final review handoff is
committed before explicit author quiescence; subsequent amendments are integrator-owned.

## M20 — exact SDK and public positive-observation fixtures

Use integral xSemaphoreTake results in the five approved SDK files. Each actual
fake validates its mutex and only0/portMAX_DELAY; zero-wait contention preserves
ownership/counts and returns0, acquisition returns1. Historical blocking !locked
and acquisition main-thread checks remain in their original definitions.

One compiled actual-header selector requires absent/0 or literal1 plus exact
three public function declarations; malformed/partial declarations fail. Both
prerequisite app caller and authority caller retain the six legacy sources for0,
and add real local/local_safety/explorer and accepted local_grid only for1. The
USB fixture validates/captures a callback without invoking it. No production
marker, fake safety Permit or unfinished consumer source is imported.

A single generated public SensorSnapshot/GridSnapshot helper is unavailable by
default. Explicit setup captures full LocalConfig/Revision, actual fixture boot,
original acquisition timestamp/ID and applied generation. Bounded caller-backed
copies retain that provenance; query-time age never changes acquisition time.
It builds full decoder-valid ToF target bodies, calibrated synthetic floor
intersections and a bounded explicitly known-free grid with ready local metadata.
These are software fixture observations, not proof of real estimator cold-start
coverage or physical floor/stopping safety. T11c confirmed public snapshot/query
collaborators and zero-min-rate demand are sufficient, with no new rate fake.

The real authority setup snippet calls readLocalConfig, enables those public
observations and calls actual serviceLocal before unchanged positive drive and
STOP/reset/lease assertions. Provider tests independently compile only the setup
with a synthetic recording owner and accepted ToF decoder; actual supervisor
admission/rejection, cold-grid and physical validation remain T11c acceptance.

M20 clock clarification: a negative query clock or one preceding the captured
acquisition cannot truthfully yield grid age zero. The generated grid collaborator
returns false before any output/backing mutation in those cases; original sensor
sample timestamps remain available unchanged. Independent future/negative-clock
cases cover both facts. This is fixture truthfulness, not a new production clock
or safety implementation.

M20 backing correction: align the synthetic grid with the accepted native
estimation service's 24x24, 0.1m representation, requiring576 bytes rather than
1024. The independent positive setup uses that exact caller capacity; shorter
backing fails unchanged and oversized backing retains untouched tail bytes.
No real consumer must enlarge its bounded buffers to accommodate a test fake.


M20 final evidence: sourcebafeca61dfd2f6162658356fe871e4fbaccdfe3d passed fullhost
3076/16warnings/409.69s, all12 non-operational firmware builds, coordination30
and ownership10. Both pre-submission helper corrections and interrupted prior
runs are retained in the card. Synthetic provider tests do not claim actual
unmerged supervisor correctness, real cold-grid feasibility or physical safety.

## M21 — explicit headless teleop launch

The existing runtime launcher accepts legacy/prefer-v2/require-v2 without adding
an API→runtime import or another service lifecycle. Absent/legacy mode preserves
the old four-positional FleetServer call, including SimpleNamespace callers.
Nonlegacy modes supply validated PolicyOptions with implemented bits0–3,8,9
(mask783), dependency closure and required0. Requiring v2 requires negotiation,
not every optional feature, active configuration, sensor safety or motion grant.
Legacy demo rejects explicit v2 before loading profiles/listening rather than
claim unsupported simulator behavior. Tokens remain environment sourced.

Real loopback tests use full and reduced offers; control remains disarmed and
unconfigured while actual negotiated identity is visible. Installed CLI and shim
exercise this path through real sockets, without unsolicited configuration,
authority or motion. An incompatible peer may close before its queued STOP is
flushed; tests require bounded rejection and validate STOP if bytes arrive, not
invent delivery. Existing demo/default assertions remain unchanged. No replay or
mapping scope, and physical validation remains pending.


M21 final evidence: source2d2d21872ffb214782e18aed3cd77556b559da8f passed
fullhost3145/16warnings/481.44s, all12 dummy builds, coordination32 and ownership5.
This launcher-only provider preserves existing mode defaults and enables explicit
negotiation; it creates no new API endpoint, motion authorization or physical proof.

## M22 — continuous safety-grid traversal and pre-readiness fixture

Replace only endpoint-cell Bresenham with bounded actual-segment boundary events.
Grid edges use explicit binary64 multiply then add, consistent with detached
origin/resolution and invariant under host FMA contraction. Directional half-open
entry and exact crossing ties avoid clearing point-only corner neighbours; every
positive traversed interval is decremented except the hit cell, occupied once.
Clipped off-grid endpoints do not invent obstacle hits; zero-length in-grid hits
retain occupancy. No thickening, footprint clearing, storage or projection change.

Crossing order uses six determinant products with fixed12-double error-free
expansion instead of rounded near-equal ratios. Common exact power-of-two scaling
for tiny coordinates prevents underflow into a false tie. No long double or
geometric epsilon. Entry uses bounded binary searches and traversal retains512
iterations, fixed stack storage/no allocation. This represents supplied numeric
geometry, not physical sensor precision or measured real-time performance.

Tests use independent rational per-cell interval intersection, not another grid
walk. Concrete/mirrored/octant/reversed/subcell/boundary/corner/nearcorner/tiny/far
clipped/max256 rays, endpoint/saturation/canaries and contracted/noncontracted
host builds retain all existing reset/provenance/batch assertions. Initial draft
ratio comparison failed cancellation/FMA cases; tiny-product cases then exposed
underflow. Both were corrected before final freeze, with failures retained in
logs rather than weakening the oracle.

The only lifecycle fixture change uses strict literal absent/0/1 declaration:
old branch keeps successful motion and moving-grid exclusion; implemented owner
must explicitly reject nonzero pre-grid motion with zero captured/physical PWM.
All subsequent actual grid/sensor assertions remain unchanged. Synthetic selector
ports inherit only accepted protocol types, never unfinished control definitions.
Actual cold-grid→safe motion remains T11c; no physical validation claimed.

M22 target arithmetic correction supersedes the initial product-residual detail:
actual linked Plus/CAM fma disassembly is a32-byte wrapper calling separate
multiply/add helpers, so it cannot supply an error-free product residual. Use
Dekker split products with explicit rounded intermediates instead; no libc fma
reliance. The fixed expansion, tiny common scaling and contracted/noncontracted
oracle proof remain. Initial final-host run was intentionally stopped54%/exit143
when target inspection exposed this portability issue; its all14 build success
is historical, not final acceptance. Final evidence must use corrected source.


M22 final evidence: corrected source76a729194d06acaf9a2c367ad4db109bb1b84188
passed fullhost3290/16warnings/512.66s, all12+actualPlus1/CAM2, coordination32,
ownership6. Actual target object symbols/relocations remove fma/allocator reliance;
trace272/crossing240/index128/product128/sum64-byte own frames and unchanged RAM
are recorded separately from unmeasured callchain/physical high-water/timing.
Default flash growth2180B on each target is explicit. No physical evidence or
consumer cold-start permission follows from this numerical/fixture correction.

## M23 — remaining sensor-demand caller source wiring

Use the accepted actual-header local_api_version probe and local_caller_sources
in native_demand_caller rather than its stale six-file list. Absent/literal0 keeps
exactly those original sources; literal1 includes actual local safety/explorer
and local grid source. No request body, observation collaborator or demand/TTL/
generation/STOP assertion changes. Independent tests execute the actual assembly
with real strict probe compilation and capture only the final compiler command;
no unfinished T11c implementation is imported. Malformed declarations fail before
caller compilation. This proves fixture routing, not future safety behavior or
physical evidence.

M23 final evidence on7bca49b45f7c721f3de8d9973a79de2b636304a6: focused99,
exact fullhost3300/16warnings/492.89s, all12 non-operational builds,
coordination32 and ownership4 passed. Full/build processes exited before final
review handoff. No new native opt-in or physical evidence claim; exact old/new
source selection is independently established before actual T11c consumer merge.

## M24 firmware performance corrections (2026-10-05)

- M24-P1: Enrich diagnostic heap/RSSI at1Hz while retaining per-pass event ingress and original event timestamps/session identity; avoid SDK work per idle loop without delaying disconnect evidence.
- M24-P2: Preserve legacy aggregate drop counters; expose saturating coalesced/capacity/invalid_metadata totals separately and emit queue_drop only for real queue pressure. Retain ordinary IMU bursts through the25ms flush window, coalescing same-stream IMU only under capacity pressure; fixed control reserves and immutable in-flight frames remain unchanged.
- M24-P3: Size acquisition buffers to the actual compiled producer payload while retaining the public4096-byte maximum. Replace estimator's unused4096-byte IMU allowance with its actual45-byte format; initial WT901 linker staticRAM190580B versus210324B recovers19744B.
- M24-P4: Add health-only atomic sensor snapshots for grid readers and cache only mounting trigonometry. Continue per-pass observation decoding, health/identity/generation/revision/freshness/permit checks and corridor validation; no cached authority, skipped safety tick or invented v2 metadata.
- M24-P5: Name measured main-loop sensor delivery, estimation and safety elapsed times honestly; the acquisition worker's driver time is not represented by that delivery field. Physical loop/heap/thermal validation remains pending.

M24 author acceptance evidence: stable00cad93815278b0239b726db4eb47e3b0941159d
onmain15b6c1c16c089c853dd4ee642440711f820ef736 passed3475 host tests/16warnings
in508.25s, all12 firmware builds, ownership27 and separate coordination32.
Final production linker staticRAM193484/190580/193196/188572B for
PlusBNO085/WT901/CAM/CAMnocam respectively; software resource measurement only.
Physical performance and existing authentic-v2-stamp limitation remain explicit.
