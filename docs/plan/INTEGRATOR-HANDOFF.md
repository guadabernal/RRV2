# Autonomous integrator continuation

Re-read AGENTS.md, ROADMAP.md, INTEGRATION.md, QUESTIONS.md and the active card after compaction. The user authorized the full run without between-card review. Continue until nothing is runnable. Never push, reset main, access/copy secrets or operate hardware.

## Accepted state

- plan/setup is merged. All16 foundation cards done: T01a, T02a, T02b, T02c, T02d, T02e, T02f, T03a, T21a, T02h, T02i, T02j, T02k, T02l, T02m, T02g. Each was independently reviewed, rebased, fully tested and built for all12 environments, ownership checked, merged and annotated; clean worktree removed and lease released afterward. Task branches remain for provenance.
- Latest accepted source T06b0762535a185ff93da8e2bceb1a5f82cffc1307fe: **788 host tests passed**,16 warnings; all12 firmware builds. Gate logs are docs/plan/integration/<TaskID>.json. Foundation gate T02g previously passed552 tests.
- T01a and T02m each used one failed-review documentation correction and passed. Other accepted cards had no failed submitted-review cycle. Resolved ownership requests: T02a production source filter; T03a jsonschema dependency. No unresolved foundation requests; see active sequence for current feature requests.
- Canonical decisions through D122. Q001–Q003 physical inventory/current hardware/GUI qualification remain pending, not software blockers.
- Plan now has67 cards/16 foundation. T21a audit revealed missing owner-local runtime hooks; integrator split them into T02h firmware lifecycle, T02i host config/lifecycle, T02j protocol/feature adapters before existing T02g. Post-gate lane counts/zero overlap proof unchanged.

## Active sequence

20/67 cards done: all16 foundation plus T03b, T19a, T06a, T04a. T04a acceptedc61cfa44bbbc30faf0f6de800c99ed9439949797/source15570c3d931d565f5baea765dab55524ed0b23cc after independent691tests/16warnings/all12builds/ownership. No submitted-review failure. Decisions throughD112. Its clean worktree removal/release follows this coordination commit. T06b and T19b are quiescent request-only branches; rebase onto this accepted main, record resolutionSHAs and resume. Contracts T21b is next priority prerequisite, using the completed task_worker_t03b worker. Other workers task_worker_t06a and task_worker_t19a retain their names for T06b/T19b. Runtime thread limit requires reuse, not new spawn. Q004 operator delivery assignedT09a; Q005 optional camera route-registration hardening.

Shared test migration watchlist is in PHASE0-REPORT. T19a is known to need a contracts-owned real-camera sensor-fail characterization migration; process requests via existing owner cards/amendments, never let camera edit shared foundation tests or add a scaffolding prerequisite card.

Review submitted card/decisions/diff, obtain explicit author quiescence, publish ROADMAP review, rebase onto main, independently run exact host/all12build/ownership gate. Main must not advance between testing and merge. Return a failing submission once; second failure blocks with evidence, continue other runnable lanes. Collect human questions in QUESTIONS.md. Only integrator updates main card after quiescence/merge.

## Gate audit details

- contracts/interfaces/gate-adapters.md is the precise T21a path/signature inventory, including typed authenticated feature delivery and exact acquired-sample stamps. Docs alone never satisfy T02g.
- T02h implemented camera::boot and inert estimation/navigation begin/service after existing setup/acquisition. T19a later activates recovery. Shared foundation camera tests intentionally pin legacy behavior: D042 requires a contracts-owned capability-aware migration, not silent deletion/waiver.
- T02i must pass immutable config snapshots to mapper/estimator/control without changing Session constructor/dataclass behavior, bind inert optional host factories via narrow ports, and await recorder shutdown while preserving sync legacy callback order.
- T02j now owns common/feature values only in protocol types/features modules. T02k owns host policy/caller routing; T02l owns native policy/owned storage; T02m owns native caller routing. Host binding and native policy/caller cards preserve v1 defaults and prove real fake-policy/typed callback reachability before T02g; T21b implements negotiation later. The whole original criterion set remains cumulative.
- T03a config contract stays dormant: offline jsonschema4.26.0, strict schemas, RRV2-PYJSON-1 exact-byte hash, synthetic/unvalidated four-variant examples. T03b handles resolution/migration; physical evidence is never inferred.

## Committed integration helpers

Use the repo tools, not /tmp script copies. [Tool guide](../../scripts/agent/README.md):

- `python3 scripts/agent/rrv2-plan-status.py`: show ready cards/occupied lanes; `ID STATUS` updates ROADMAP only; `--card` is permitted only for a quiescent author.
- `python3 scripts/agent/rrv2-integration-gate.py ../RRV2-ID ID`: clean/rebased task, no private files; exact pytest/all12 dummy builds/ownership, stable ref checks. Prints per-SHA log path under the system temporary directory.
- `python3 scripts/agent/rrv2-finish-card.py ID --reviewed --quiescent`: only after actual acceptance review and explicit author quiescence. Validates exact successful gate commands/head/main, ownership and clean trees, merges one branch, annotates done/evidence/readiness. Then append canonical decisions/handoff, commit coordination files, remove clean worktree and `python3 scripts/agent/coordination.py release ID`.
- `scripts/agent/new-task.sh ID` remains the authoritative launcher; ownership/release helpers are unchanged. Old applied migration scripts are exact non-runnable `scripts/agent/history/*.py.txt` snapshots; never rerun them.

Fresh task environments use `/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv` and declared host requirements. Never copy another worktree's ignored environment or private files. Persistent evidence is docs/plan/integration/<ID>.json, not temporary stdout logs.

## Latest user steering — must carry forward

The requested helper migration after T02g is implemented in the repository paths above; retain and use those committed copies. Other discovered /tmp helpers are historical plan migrations rrv2-add-gate-cards.py, rrv2-split-t02j.py and rrv2-split-native.py: retain provenance safely as non-runnable archival files, never rerun completed migrations. Do not add more scaffolding splits or prerequisite cards. Keep acceptance intact, implement minimum required behavior, collect optional follow-ups in QUESTIONS.md, and continue the same card across sessions as needed. After the gate prioritize network T06–T09, camera T19–T20 and control/teleop T18. Mapping/navigation advance only where needed to unblock these goals before their remaining work. No change to full-test/build/ownership and serial-merge requirements.

Helper migration validation:30 coordination/helper tests passed in18.025s;67-card plan validator and diff checks passed. Tests use disposable Git/worktrees and cover exact matrix execution, failed/wrong/stale evidence, changing source, ownership rejection, guarded merge/readiness, and checks under optimized Python. All16 foundation cards are done; three feature worktrees are now assigned as recorded above. At the helper migration commit, application acceptance was T02g's independently verified552 tests/all12 builds; see Accepted state for the newer baseline.

## Resolved compatibility requests awaiting branch annotation

T19b REQ1 narrowed by874888640d9f0331baf9ff36de1ed5b7ff2965c7 to additive test_lifecycle.py SDK fields/time and lifecycle docs only; preserve idle-since-frame-return, no prior harness assertion migration. REQ2 camera contract/shared fake and T06b REQ1 host diagnostic contract both resolved by T04a mergec61cfa44bbbc30faf0f6de800c99ed9439949797. Rebase existing blocked branches and record these SHAs before resuming authors. Neither request author may edit shared contracts.

## Current dispatch after T04a cleanup

T04a clean worktree removed/released; branch retained. T06b rebased3618ef8 and request resolution committed2d6d7a3; T19b rebased3618ef8 preserving main metadata and historical request, both resolution annotations committedb12fd13. Both authors resumed. Contracts T21b created from558cc95, assigned to reused task_worker_t03b. Three active lanes network/camera/contracts; next control prerequisite T04b is ready when a worker slot opens. No integration gate currently running.

## Active request REQ-T21b-1

T21b request983ca9f: production callers lacked instance-scoped opt-in selection. D113/main3050125 grants T21b exactly runtime/server.py; branch rebased08d4ef5 and author resumed independent core work, while card/ROADMAP blocked accurately records caller integration pending. Maincd4c451 grants T06b exact native fleet_network header/source plus existing transport factory acceptance. T06b author quiescedd4bc51f after incomplete diagnostics.py checkpoint; integrator rebased preserving main metadata and committed handoff; resumed4d12d23. T06b adds generic host policy_factory(None dynamic legacy) and native six-arg fleetBegin configurePolicy callback using existing types, default nullptr, false prevents startup. It must merge independently before T21b consumes new APIs. No cross-lane edits, new cards or mutually dependent merges. Core T21b work remains active; do not treat its blocked integration status as an idle slot. Camera T19b active as before.

## Latest integration T19b

21/67 done. Camera T19b accepted7710515a16958a26f5d77dc6af48d405d4b29116/source4f8d6a80c807c12e56ea2d70ad4b6de54efe1920 after independent759tests/16warnings133.84s/all12/ownership8paths. Source, tests and docs reviewed;68 new ownership cases include ASan/UBSan DRAM/PSRAM and TSAN. No submitted-review failure. Clean worktree removal/release follows this coordination commit, then launch T20a with same task_worker_t19a. T06b author completing finalfullgate after focused29; its independent generic selection seam must merge before T21b caller integration. T21b core implementation active despite blocked caller status. No root gate currently running. Decisions throughD117.

## Latest integration and dispatch after T06b

22/67 done; T06b accepted8a99a48e133a320b4dc53edb0e3a33a9af69dc9a/source0762535a185ff93da8e2bceb1a5f82cffc1307fe after independent788tests/16warnings103.66s/all12/ownership8paths. No submitted-review failure. Clean worktree removal/release follows this commit. Next network T07a waits T21b, so reuse task_worker_t06a for ready control T04b (teleop prerequisite). T21b worker asked to quiesce for rebase and REQ1 resolutionSHA annotation; then finish actual host/app opt-in and fullgates. Main2b5126f grants its app runtime path and additive camera sharedfake; REQ2 app ownership resolved. Native default mode0, opt-in Plus mode1/CAM mode2 builds required. Shared camera fake4589649 passes existing7tests but is not yet onmain. T20a (task_worker_t19a) rebased2b5126f/ed68d22; REQ1 priorfakeownership resolved, independentcoreactive, REQ2 sharedcompat pendingT21b merge. Both contracts/camera ROADMAP blocked statuses mean integration blockers while core authors remain active. D118–D122 capture these choices; Q006 records local-only host diagnostic visibility follow-up. No root gate running.

## Current active worktrees (after T06b cleanup)

Main3a830b0 plus this handoff. T06b worktree removed/released; taskbranchretained. T04b createdfrom0322f68, assigned to task_worker_t06a control lane, active. T21b rebaseda0ca3d7 and REQ1 resolution8a99a48 annotated at4aee8d6; author task_worker_t03b resumed actual runtime/app opt-in. Its camera sharedfake4589649 was rebased with branch and remains pendingfullT21b merge. T20a activecore/task_worker_t19a, blockedonlyonsharedcompat REQ2. No gate/process running in root. All22 acceptedcards done,45remain. Next networkT07a waitsT21b; launch using freedcontractsworker whenT21b done, keeping control/camera active.

Early review warning for T21b: final v2 success must not leave legacy _protocol_deferred permanently blocking future owner mark_ready. Author plans existing resume_start with runtime-specific safe handling based on actual current negotiated identity/state: discard heldlegacyACK/explore state, ready=false, no legacycontroller; later typedactivation/authority owner drives readiness. Do not use diagnostic retention as authoritative control evidence. If current privatebinding needs read-only exposure, require exact ownership request. T20a preserves actual complete-late send success/servedcounter, reports deadlineoverrun separately, prevents further chunks/frames afterdeadline; no SDK preemption claim.
