# Autonomous integrator continuation

Read AGENTS.md, ROADMAP.md, INTEGRATION.md, QUESTIONS.md, DECISIONS.md and active cards after compaction. Continue the authorized full run until nothing is runnable. Never push, force-push, reset main, read/copy secrets or operate hardware. Physical validation remains pending separately.

## Accepted state

27 of 67 cards are done: all 16 foundation cards plus T03b, T04a, T06a, T06b, T19a, T19b, T21b, T20a, T04b, T12a and T21c. Each passed independent acceptance review, rebase, full host suite, all 12 firmware builds and ownership before merge. Accepted trees are removed, leases released, branches retained. Canonical decisions through D157; questions Q001–Q010.

Recent accepted proofs:

- T12a source `0b2b50620d6e19e2c1cdd75b42e810689d077136`, tested main `27a54597038a70d3d06e2b0c7a53c63c1ef09a76`: 1,152 tests, 16 warnings, 138.64s; all12 builds/7-path ownership passed. Acceptance commit `2d27565`, proof `docs/plan/integration/T12a.json`. Tree removed/released. T12b is eligible.
- T04b source `63e9283109111976b57fb4fad5f3fa5e6af98bf5`, tested main `f89f6331f10be3a0eb87f57d994c433fe4e55ddf`: 1,091 tests,16 warnings,137.59s; all12 builds/20-path ownership and extra Plus mode1/CAM mode2 builds passed. Acceptance `82d463e`, proofs T04b.json and T04b-opt-in.json. Tree removed/released.
- T20a source `662ffe6219bd9eea5498a3a3cf8ceb34b004db07`, merge `54efcba622266b510d8931ffdb13ef689e1374c9`: 992 tests/all12/ownership7 passed. Acceptance `fcb8fa4`, proof T20a.json; tree removed/released.
- T21b source `435ef2d3b73f571f0a11feac2862cfa57af2313e`, merge `c32478e195de7fb4cda435ebf146d08635930c08`: 931 tests/all12/ownership29 and extra opt-in builds passed; proofs T21b.json/T21b-opt-in.json.

Foundation completed: T01a→T02a→T02b→T02c→T02d→T02e→T02f→T03a→T21a→T02h→T02i→T02j→T02k→T02l→T02m→T02g. SOURCE-MAP, PHASE0-REPORT, merged cards and integration proofs retain earlier provenance.

## Immediate continuation

No root tool/gate process is running at this edit. Main was55f58ab before this handoff edit. T21c needs its one correction, then root rebase/full independent gate before integration. Root has reviewed packaging, wheel/CLI tests, pins, native fixture and camera contract; only the ownership characterization below failed. Do not merge until it passes.

Runtime fits three children plus integrator. Reuse existing workers via followup_task; retained thread limit prevents fresh spawns. Workers never spawn children. Their names do not identify their current task.

| Worker | Current task | Exact state |
|---|---|---|
| task_worker_t03b | T21c | Active correction from `8c8935a35ef9fe704a7b21af1bae5ed98132dbca`, rebased main7aaa755. Exact shared characterization grant; all original packaging/provider acceptance retained. |
| task_worker_t19a | T12b | Assigned existing teleop prerequisite in helper-created ../RRV2-T12b, task/T12b, base `7aaa755ed2d0f94414d81553036d8377c22fbf86`; main dispatch55f58ab. Keep T20b separately quiescent. |
| task_worker_t06a | T05a | QUIESCENT blocked `0b27630`, no implementation; REQ1 awaits T21d, REQ2 source-link grant resolved main43b38c6. Ready to take existing T21d when T21c lands. |
| retained | T07a | QUIESCENT blocked `310aaa1`; no production edits. REQ1 waits T21c native deadline fixture. |
| retained | T20b | QUIESCENT blocked `d58d57ff0fac831eb6dbab56678e36020ca3fb31`, sourcee400ec7. Independent JPEG/cache work:58 tests/coord30/ownership7 pass; no full final gates. REQ1 waits T21c camera contract. |

After T21c lands: remove/release its tree; resume T07a with task_worker_t03b, create T21d for task_worker_t06a, and prioritize T20b resumption. Ask task_worker_t19a for a clean bounded T12b checkpoint/quiescence if it is not finished, then resume camera. T12b remains necessary for T13a→T11c→teleop, but camera/network/control take priority. Do not recreate retained worktrees or discard partial work. Source cards/ROADMAP determine actual eligibility.

## T21c one correction and provider obligations

Independent review1 source `98256899820f6e9a9876002f32aaa9d5bdbe2a84`, tested main `43b38c67d19ccda6039c259b1d45f06583a208c8`: **1 failed,1,155 passed,16 warnings,138.20s**, all12 firmware builds/14-path ownership passed. Root session89071 exited1; proof `docs/plan/integration/T21c-review1.json`.

The sole failure is `test_postgate_cards_do_not_reclaim_other_lanes_or_compatibility_shims` in foundation/test_phase0_boundaries.py. Integrator main43b38c6 added the exact T21d transport receipt ownership exception, but the test only recognizes the earlier T21b exception. No product/packaging failure was seen. Main7aaa755 grants T21c only that exact characterization file, with strict synthetic negative tests; retain all old assertions. Require exact T21d/card/lane/file, its T21c prerequisite, completed prior T06b owner and T07b depending on T21d. A planned T21d/currently reviewed T21c need not already be done to validate planned ownership. **This is the single submitted-review correction attempt.** If the next corrected independent submission fails, block with evidence and move to other runnable work per user. T01a/T02m each used one older documentation correction; no other recent submissions used one.

Original T21c implementation remains required: Hatchling wheel/sdist, Python3.12, explicit runtime/UI/analysis/test/firmware selections and uv lock; hashed compatibility requirements; byte-identical offline bundled schema validation and actual CLI outside checkout; Node26.5.0 provisioned; pinned CI tools/action SHAs verified with upstream refs; full host and12 dummy-only builds, no upload/framework upgrade. Preserve espressif32 7.0.1/Arduino2.0.17/IDF4.4.7; pin SparkFun1.0.3. Exact schema.py grant is resource discovery only. Hosted CI has not run because nothing was pushed.

T21c providers:

- REQ-T07a-1: exact native_network_binding.cpp keeps all22 scenarios. Absent RRV2_NETWORK_DEADLINES_VERSION retains original1500/2000ms; version1 selects5s no-send-progress and independent fixture-configured4567ms handshake; unknown version rejects. Other identity/drain/storage/reconnect assertions remain. Constants are inside original main to preserve T06b harness-prefix reuse. T07a owns its prior diagnostics_harness.cpp timing migration separately.
- REQ-T20b-1: exact camera.md now passes immutable Identity|LegacyIdentity into CaptureClient.capture. This is host registry association, **not HTTP content authentication**. Distinct immutable HostCameraHealth has host-only time/counters/unknowns; native CameraHealth/FrameLease unchanged. Nonreused host address/connection generations fence every old completion/cache/subscription on replacement/disconnect, including repeated wire IDs and stale callbacks. No invented device boot/power/thermal state. Real caller tests belong to T20b after provider merge.

## Other active work and provider plan

T05a request `add3fe3` is copied to main while author quiescent; metadata grant43b38c6 adds prior test_config_activation.py only additive arbiter.cpp source linking, preserving all prior assertions. Branch rebase conflicts were resolved from authoritative main (which already contained exact request/handoff); inbox retained. Current clean blocked branch0b27630 records REQ2 resolution. REQ1 remains unresolved.

Existing T21d is amended on main for exact implementation paths: transport/server.py and runtime/server.py (assigned sequence callback only), Python/native protocol types (inert Grant), negotiation.py/policy_options.h (authority dependency), fleet-v2.md plus original interfaces/tests/fixtures. T05a and T07b now depend on T21d. Firmware-only T07a remains concurrent. Overlap proof regenerated: all21 pairs zero; contracts/control3, contracts/mapping6, contracts/navigation4, contracts/network6. No new card.

Required provider: optional synchronous `assigned(RequestMeta)` after actual outgoing sequence reservation and before writer handoff/drain. Omitted callback unchanged. Reject callback Error/malformed/exception/awaitable before bytes; consume reserved sequences, never reuse; recheck captured current session. Assignment is not delivery. Cancel/failure after assignment closes only captured connection and cannot mutate replacement; cancellation before assignment cannot later write. Test actual early receipt, concurrency, failed drain and reused identities. Structural inert Grant has valid Identity/nonzero owner,epoch,expiry/active Revision with no clock/liveness claims. Authority bit2 requires bits0|1|3; transitive paths inherit dependency, frozen bytes stay unchanged. Reuse existing owned control feature declaration; no new app macro. Host modes require stop/reacquire; mode-less device remote grant remains conservative manual/remote, local autonomy later T11c. See full T05a request and T21d acceptance before implementing.

T20b independent checkpoint includes bounded complete HTTP response/JPEG framing parsing, real fragmented loopback/truncation/deadline/cancellation tests, immutable existing Jpeg values, latest-only capped subscriptions and generation-clearing races. It does not yet implement amended CaptureClient, HostCameraHealth or runtime binding. Actual RuntimePorts can support camera-owned explicit validated activation and loopback-only viewer; default factory stays inert. Finish actual association/replacement/fanout/viewer tests after provider merge, then full gates.

T12b scope is existing time/frame/odometry gap work in owned estimation/mapping. Read accepted T12a geometry and exact contracts; no private guessed timestamps/shared edits. Preserve a clean checkpoint if camera priority requires pausing, never call partial acceptance done.

T07a planned5s connect, independent5s handshake from TCP success,5s send-no-progress,10s peer silence; honor existing active connect_timeout_ms projection. Only complete admitted framed/authenticated packets count link activity. Motor lease/freshness remains short and separate. Q008 records unprojected JSON write/idle/heartbeat fields for T10a/T21d; do not silently claim all config timing fields applied.

## Accepted behavior constraints

T04b:4608 canonical-byte native documents,32 non-evicting per-boot transactions,48KiB owner budget,20KiB NVS capacity model/six max updates. Dual exact-byte slots/checksummed selector/stopped barrier; invalid recovery disarms. Host16 peers/32 IDs each/8MiB logical charge. Correlated durable RESULT plus fresh matching raw STATE precede atomic Session/estimator/mapper publication; preactivation raw STATE has truthful zero revision. Actual mask3 callers tested; config does not grant authority. Explicit COMMIT retry/expiry/abort; valid NACK/not-ready keeps link. Reset/replacement fences proof, retains raw acquisition anchor and forbids stale raw→legacy fallback. Physical persistence/calibration remain pending.

T12a: strict snapshot-derived quaternion/translation/FOV/grid/range/floor geometry, at most64 first-target rays; absent/unknown sensor/grid mismatch rejects. Atomic config preflight/reset/carry avoids old geometry under new revisions. Explicit legacy-unverified no-snapshot compatibility remains; configured path never falls back. Planar base z=0 floor is documented, not physical terrain evidence.

T20a:1–2fps independent bounded JPEG delivery/lease safety; four short retries then30s automatic probes through five-minute same-boot outages. Last complete decoded browser frame retained. SDK calls cannot be preempted; completed late sends count served plus overrun. Optional single-buffer/on-demand settings carry no thermal claim; default PSRAM buffers unchanged. Q007 whole-device reboot freshness reset is explicit Play until trustworthy boot association exists.

T21b defaults remain legacy; explicit host per-instance PolicyOptions/native modes0/1/2 opt in. Fixed native state, final ACK drain budget, current immutable identity independent of diagnostic retention. Raw STATE control-first routing has before/after-await fences; successful raw admission never fabricates calibrated estimation. Typed active publication preserves no-arg legacy path and atomic domain preparation.

## Integrator commands and rules

No further scaffolding splits/prerequisite cards. Minimum complete acceptance; optional followups QUESTIONS; same card may span sessions. Narrow requests through existing owner with explicit author quiescence before metadata amendment/rebase. One retained branch per lane including blocked/review. Root edits ROADMAP only while authors active. A failed submitted gate gets one correction, then block on repeated failure. Never waive tests or physical evidence.

Use committed scripts/agent helpers, not /tmp:

1. Inspect acceptance/diff/inbox; require clean QUIESCENT author and no running author processes.
2. Publish ROADMAP review/commit, rebase task on main. Inspect dependent results; stop on conflicts. Preserve authoritative metadata and handoffs, never commit conflict markers.
3. `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/rrv2-integration-gate.py ../RRV2-ID ID`. Exact pytest/all12/ownership, clean stable refs. **Hold main fixed until gate completes and merge finishes.**
4. `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/rrv2-finish-card.py ID --reviewed --quiescent`: one guarded merge, leaves coordination/proof uncommitted.
5. Append canonical decisions/handoff/questions, validate plan/diff, commit coordination. `git worktree remove ../RRV2-ID` without force, then `python3 scripts/agent/coordination.py release ID`; retain branch.
6. `scripts/agent/new-task.sh ID` serially creates/reserves from main; publish ROADMAP in-progress and dispatch. Never also direct-create. `rrv2-plan-status.py` lists ready/occupied; --card only quiescent.

Exact pytest/dummy flags/twelve environments in AGENTS. Fresh isolated Python3.12 and current declared dependencies; check private-header absence only, never copy private files/environments. Loopback permitted; old17 sandbox failures are not product defects. All hardware outcomes stay pending. Coordination suite30 tests; plan67 cards/all21 lane-pair overlaps zero. Q001–3 physical/GUI, Q004 firmware diagnostic delivery, Q005 optional route registration, Q006 client diagnostics, Q007 camera boot, Q008 timing projection, Q009 config client exposure, Q010 legacy mapping migration.

Correction1 now REVIEW/QUIESCENT `3a969d204a404a1f876d2862d5c035a04782867c` (implementation177a0b6):1179tests/16warnings140.50s,all12builds36.173s,coord30/ownership15pass. Root reviewed additive exact exception and23 synthetic cases; old T21b assertions preserved. Next rebase/current-main independent gate; one correction used. T12b author narrowing exact shared Record/ResetBarrier/snapshot-None plus optional record/reset binding request; no code yet. Root prefers explicit typed connection discontinuity, not new carry hook, and forbids treating legacy reset as a proven stopped barrier. Await committed request before existing T21d amendment.

## Latest continuation (supersedes earlier queue snapshots)

T21c corrected independent gate passed: source682187134b131278ce6ad28b0cd726fffda9a546/main e3800b7b71c05cda0917b3dece83299107f9f555,1179tests/16warnings137.97s,all12builds/ownership15. Merged 4cbb85125a25d3e9c6b50d90708d63ead4655d7a; proof T21c.json. No active gate. Next remove/release T21c, resume retained T07a and T20b with request resolution at this merge. T12b is QUIESCENT blocked a127725; reconcile its minimum Record/ResetBarrier/reset/recording request into existing T21d before dispatch. No new card.
