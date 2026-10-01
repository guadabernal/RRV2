# Autonomous integrator continuation

Read AGENTS.md, ROADMAP.md, INTEGRATION.md, QUESTIONS.md, DECISIONS.md and active cards after compaction. The user authorized the full autonomous run without between-card review. Continue until nothing is runnable. Never push, force-push, reset main, access/copy secrets or operate hardware. Physical results remain pending separately from software tooling acceptance.

## Accepted state

22 of 67 cards are done: all 16 foundation cards plus T03b, T04a, T06a, T06b, T19a and T19b. Every accepted card was independently reviewed, rebased, fully tested and built for all twelve environments, ownership checked, merged and annotated. Clean worktrees were removed and leases released; branches remain for provenance. Canonical decisions run through D127.

Latest accepted source is T06b `0762535a185ff93da8e2bceb1a5f82cffc1307fe`, merge `8a99a48e133a320b4dc53edb0e3a33a9af69dc9a`: **788 host tests passed**, 16 warnings, 103.66 seconds; all twelve firmware builds and ownership passed. The preceding T19b source `4f8d6a80c807c12e56ea2d70ad4b6de54efe1920`, merge `7710515a16958a26f5d77dc6af48d405d4b29116`, passed 759 tests and all builds. T04a source `15570c3d931d565f5baea765dab55524ed0b23cc`, merge `c61cfa44bbbc30faf0f6de800c99ed9439949797`, passed 691 tests/all builds. Persistent exact gate evidence lives in docs/plan/integration/<TaskID>.json and merged cards.

T01a and T02m each used one submitted-review documentation correction and passed. No other accepted card used a failed submitted-review cycle. Early implementation reviews are not failed submissions. Current main before this handoff is `c5bda74`; subsequent changes since the last gate are coordination only. No root gate or command session is running.

Foundation sequence (all done): T01a → T02a → T02b → T02c → T02d → T02e → T02f → T03a → T21a → T02h → T02i → T02j → T02k → T02l → T02m → T02g. PHASE0-REPORT and SOURCE-MAP preserve the boundary proof and migrated characterization references.

## Active worktrees and workers

Runtime supports three child workers alongside the integrator. Reuse the existing workers with followup_task; new spawn attempts have hit the thread limit because completed workers are retained. Workers must not spawn children. Names persist across cards and do not identify the current task.

| Worker | Current task/worktree | State and next step |
|---|---|---|
| task_worker_t03b | T21b, ../RRV2-T21b, task/T21b | Active; rebased onto ab6afc1 and resumed at a7d0bf4. Finish actual host/native opt-in, safe negotiated readiness, active config publication compatibility, shared camera fake, full suite/all default builds plus opt-in board builds. |
| task_worker_t06a | T04b, ../RRV2-T04b, task/T04b | Active independent native implementation; rebased onto ab6afc1, resumed bfa7f77. Host publication integration blocked on T21b REQ-T04b-1. |
| task_worker_t19a | T20a, ../RRV2-T20a, task/T20a | Resumed from1e2d60f for required bounded cooldown probes. T12a remains clean/quiescent atb94f9db, awaiting shared T21b provider. |

T20a remains clean and explicitly QUIESCENT at1e2d60febc1d9b13dc916e19fb296845ee9600fb in ../RRV2-T20a. Its58 new focused tests,100 prior camera checks, twelve builds, coordination30 and ownership pass; full host suite awaits T21b shared fake. REQ3 records main1d4894e. There are four retained worktrees but only three active workers. Serialize any return of task_worker_t19a to T20a with an explicit T12a handoff.

Do not recreate these worktrees. ROADMAP marks T04b/T20a blocked for specific integration prerequisites while T04b continues independent native work and T20a is quiescent; their lanes remain occupied. T21b is in-progress. No worker has submitted a final review for these cards yet.

After T21b merges, immediately rebase/annotate provider resolution SHAs and resume T04b and T20a for dependent implementation/full gates. Launch ready network T07a using the freed contracts worker; keep control and camera moving toward user priorities. Run packaging/shared fixture cards when their priority or concrete requests require them. Mapping/navigation start only for necessary teleop dependencies before remaining lower-priority work. T12a may preserve the explicitly labelled legacy/unverified no-ConfigSnapshot adapter under contracts/interfaces/mapping.md; all ConfigSnapshot-bound geometry must reject missing calibration and never fall back to legacy defaults. Test binding/reset/carry transitions; legacy retirement is a follow-up, not authority to weaken new calibrated geometry.

## Active requests and approved scope

- REQ-T21b-1: Generic host per-instance policy_factory and native six-argument fleetBegin configurePolicy callback landed independently in T06b merge8a99a48. T21b card records this resolution. Default paths retain legacy behavior; failed native configuration starts no radio/socket/OTA work.
- REQ-T21b-2: Exact src/app/runtime.cpp grant main2b5126f, recorded on T21b. RRV2_PROTOCOL_MODE 0/default legacy, 1/prefer, 2/require; opt-in uses caller-owned fixed NegotiatedState and truthful upgrade/compiled-camera bits. Shipped supported/required feature masks remain zero. Require real Plus mode1 and CAM mode2 builds as well as default twelve builds.
- REQ-T21b-3: Exact transport/server.py immutable negotiated_identity query granted main63dd0be. T21b now explicitly depends on completed T06b, and later network T07a already depends on T21b: this serializes every editor of that exact temporary ownership exception. ab6afc1 recomputed the entire transitive overlap table; validator passes all 21 lane pairs with zero shared paths. Query must use actual current live session/policy version2/active identity, never configured preference or diagnostic retention.
- Safe v2 readiness: final confirmed upgrade may use existing resume_start, with runtime distinguishing actual negotiated completion. Discard held legacy ACK/explore/sensor continuations, clear deferral, stay ready=false and start no legacy controller. Later validated owner readiness must become visible; legacy resume remains exact. Test old peers and obsolete callbacks.
- REQ-T04b-1, request11b9575: Assigned to T21b by main63dd0be through already-owned runtime/server.py, contracts tests and config-transaction.md. Preserve no-argument activate_config; add supplied immutable active ConfigSnapshot/current Identity publication. Validate current identity, stopped state and reentrancy before atomic Session.bind_config. Test wrong/stale/replaced identity, delayed completion, moving state and preparation failure without partial publication. Typed path may use fresh protocol_stopped (legacy config_stopped requires ready and would deadlock); no-arg path stays exact. T04b owns authenticated transaction/hash/result correlation. Provider merge remains pending.
- REQ-T20a-1: Prior camera test_lifecycle.py additive SDK fake only granted2b5126f and recorded. Preserve every old assertion, frame byte/scenario and default PSRAM framebuffer count.
- REQ-T20a-2: T21b owns exact shared test_firmware_lifecycle_seams.py additions: send_wait_timeout, CAMERA_GRAB_WHEN_EMPTY=0, unused assert-false httpd_resp_set_status stub returning ESP_FAIL. Its checkpoint4589649 (subsequently rebased) passed all seven existing shared camera checks independently before T20a activation. Full provider merge remains pending; camera cannot edit this file.
- REQ-T20a-3: Node test prerequisite resolved main1d4894e. Actual local runner /opt/homebrew/bin/node v26.5.0. AGENTS documents it and unstarted T21c must pin/provision CI. No product dependency and no silent test skip. Camera author was told to record this SHA in its own card without pausing.

T04b partition inspection: both installed 8MB/16MB tables have 20KiB NVS; CAM canonical fixture is 4,016 bytes. The 64KiB wire limit is not device admission capacity. Choose a smaller explicit document/workspace/ledger bound and runtime free-space admission, preserving known-good storage and headroom. No partition edit presumed. Native STOP observer can abort incomplete staging while preserving active configuration; nullable binder avoids a hard dependency from standalone motors.cpp characterization. No native shared fixture migration was required by its initial audit.

T20a preserves SDK-completed late send success/served counters because sent bytes cannot be retracted; report late completion/backpressure separately and stop subsequent chunks/frames. Partial failure remains failure. SDK deadlines are not preemption or thermal proof. Existing 100 camera checks passed at its checkpoint; 58 new actual-source firmware and embedded-page JS tests pass. Full firmware matrix passed at checkpoint; no final complete-card claim yet. Early integrator review found the page's permanent stop after five failures precedes the firmware30s/5min recovery windows. On returning from T12a, the camera author must replace permanent stop with bounded cooldown probes and test automatic recovery, while preserving one in-flight request and no backlog. This is an implementation review request, not a failed submitted-review cycle.

## Persistent execution rules

Latest user steering supersedes old card sizing paragraphs: no new scaffolding splits or prerequisite cards. Implement minimum complete acceptance, continue the same card across sessions, collect optional follow-ups in QUESTIONS.md. Necessary narrow ownership/contract amendments require explicit author quiescence and main approval. Preserve main metadata and request/handoff history when rebasing card conflicts. Inspect each dependent tool result before continuing after a conflict; never commit conflict markers or widen a worker allowlist privately.

Network resilience T06–T09, camera T19–T20 and standalone teleop T18/control prerequisites have priority. At most one unmerged task per lane; blocked/review work retains its lease. One merger, one branch at a time. On submitted test/ownership failure send back once; if still failing, block with evidence and continue other runnable work. Human questions never stop independent software work.

Q001–Q003 physical inventory/hardware/GUI evidence remain pending. Q004 firmware diagnostic delivery is assigned T09a; Q005 optional HTTP route registration hardening is not a blocker; Q006 asks later T09b/T18 client surfaces to expose local host diagnostic snapshots/replay honestly. T06a local firmware ring and T06b in-process host store do not themselves constitute remote operator endpoints.

## Integration commands and evidence

Use committed tools under scripts/agent, never /tmp copies. Read scripts/agent/README.md and INTEGRATION.md. Historical migration files under scripts/agent/history are non-runnable provenance only.

1. Inspect card/decisions/diff and acceptance. Obtain explicit QUIESCENT from author and a clean tree with all check processes exited.
2. Update ROADMAP review only and commit; rebase the task onto current main.
3. Run `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/rrv2-integration-gate.py ../RRV2-ID ID`. This executes the exact host suite, all12 dummy firmware builds and ownership, records per-SHA logs, and checks stable refs/clean state. Do not move main while it runs.
4. After actual acceptance review and successful gate, run `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/rrv2-finish-card.py ID --reviewed --quiescent`. It merges and leaves coordination changes uncommitted.
5. Append accepted canonical decisions with provenance, update this handoff/questions, validate plan/diff and commit coordination files. Remove clean worktree without force; `python3 scripts/agent/coordination.py release ID`. Keep branch for provenance.
6. `scripts/agent/new-task.sh ID` serially reserves/creates an eligible task; publish ROADMAP in-progress and dispatch an existing worker. Never use both direct startup and helper for one task.

`rrv2-plan-status.py` shows readiness/occupied lanes and updates ROADMAP; --card is only for quiescent authors. Coordination/helper tests total30; plan validator checks67 cards, original1–21 coverage, DAG, metadata, acceptance and overlap proof. Exact full host command/build flags remain in AGENTS. Fresh isolated environments use /Users/gbernal/.local/bin/uv, Python3.12 and declared requirements. Never copy ignored environments/private files. Check only private-header absence; all builds use non-operational credentials and never upload. Loopback permission is available here; historical17 sandbox failures are not product failures.


T21b checkpoint76116b7 is QUIESCENT/clean, with896 passed and one stale boundary-test failure. All12 default and two opt-in builds passed. REQ4 receives only exact test_phase0_boundaries.py ownership and acceptance for the main-approved T21b transport query exception; rebase/resume and repeat full gates before review. This is pre-review compatibility work, not a failed submitted review. T12a now has59 new geometry tests plus37 unchanged characterizations passing, full author gates underway.

T12a checkpoint b94f9db4b1ab692ea8635cac6984b0b4186500c3 (implementation2b9d1ba) is clean/QUIESCENT:61 geometry tests,37 legacy characterizations, all12 builds, coordination30 and ownership7 paths passed. Exact fullsuite846 passed/1 known shared ownership assertion failed. REQ-T12a-1 waits for T21b; ROADMAP blocked. Worker returns to existing T20a only for bounded automatic-recovery follow-up. T21b also awaits concrete REQ-T04b-2 to provide default-inert app owner feature selection and typed STATE/current identity plumbing; no implementation grant inferred yet.

T21b is explicitly QUIESCENT/clean atd0a2c11 (implementationa1f1b13), with907 tests/all12+two opt-in builds/coord30/ownership27 passing. Existing scope is complete; REQ-T04b-2 now adds only existing-owned app/runtime/contracts tests/doc acceptance. T04b is QUIESCENT/clean ated491d4 (implementationcbf1507),65 targetedtests, all12 builds, coordination30/ownership17 pass; full844 passed/one known shared boundary assertion. Native4608B/32ledger persistence implemented; host correlation and feature declaration await provider. Rebase both onto this grant, resume T21b provider and independent T04b host core only; final actual caller integration waits for merged provider SHA. T20a cooldown implementationa7abeaa has61 focusedtests and all12builds passing; fullsuite finishing.
