# Autonomous integrator continuation

Re-read AGENTS.md, ROADMAP.md, INTEGRATION.md, QUESTIONS.md and the active card after compaction. The user authorized the full run without between-card review. Continue until nothing is runnable. Never push, reset main, access/copy secrets or operate hardware.

## Accepted state

- plan/setup is merged. All16 foundation cards done: T01a, T02a, T02b, T02c, T02d, T02e, T02f, T03a, T21a, T02h, T02i, T02j, T02k, T02l, T02m, T02g. Each was independently reviewed, rebased, fully tested and built for all12 environments, ownership checked, merged and annotated; clean worktree removed and lease released afterward. Task branches remain for provenance.
- Latest accepted source T02g2a25354493fcf654b68d4799d79881fc37263b64: **552 host tests passed**,16 warnings; all12 firmware builds. Gate logs are docs/plan/integration/<TaskID>.json.
- T01a and T02m each used one failed-review documentation correction and passed. Other accepted cards had no failed submitted-review cycle. Resolved ownership requests: T02a production source filter; T03a jsonschema dependency. No unresolved foundation requests; see active sequence for current feature requests.
- Canonical decisions through D107. Q001–Q003 physical inventory/current hardware/GUI qualification remain pending, not software blockers.
- Plan now has67 cards/16 foundation. T21a audit revealed missing owner-local runtime hooks; integrator split them into T02h firmware lifecycle, T02i host config/lifecycle, T02j protocol/feature adapters before existing T02g. Post-gate lane counts/zero overlap proof unchanged.

## Active sequence

T03b accepted5cd0f24/sourcea00195b; T19a accepted (see integration/T19a.json)/source0a6631d; both clean worktrees removed/released. T06a accepted9c0ceac14519f30a43c5ef52cad74f8645e7e6e0/source264d2a1 after independent656tests/16warnings/all12builds/ownership; cleanup follows this commit. No submitted-review failure for these cards.19/67 done,48remain; decisions throughD107. Contracts T04a (worker task_worker_t03b) rebased onto8748886 and implementing newly granted REQ-T19b-2 compatibility; original codec35tests plus full632/all12 passed, amended fullchecks running on camera-inclusive main. T19b (worker task_worker_t19a) is quiescent/blocked b1a3cc82 awaiting T04a; exact same-lane prior test/docs amendment granted8748886, no harness assertion change. T06a cleanup/release complete. T06b launched fromb894515 using task_worker_t06a and is now quiescent/blocked e6d73f2 on REQ-T06b-1, host-local diagnostic metadata clarification. Q004 operator delivery assignedT09a; Q005 optional camera registration hardening.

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

Helper migration validation:30 coordination/helper tests passed in18.025s;67-card plan validator and diff checks passed. Tests use disposable Git/worktrees and cover exact matrix execution, failed/wrong/stale evidence, changing source, ownership rejection, guarded merge/readiness, and checks under optimized Python. All16 foundation cards are done; three feature worktrees are now assigned as recorded above. Application acceptance remains T02g's independently verified552 tests/all12 builds; this helper commit changes coordination only.

## Current pending amendment

T19b REQ1 narrowed to additive camera test_lifecycle.py SDK fields/time and lifecycle docs only; preserve idle-since-frame-return. Main8748886 grants those paths. REQ2 assigned to existing T04a exact paths camera.md/shared firmware lifecycle fake. Optional fleetStamp plus mandatory local capture-observation acquisition_id/driver acquired_us, typed-output Result unchanged on failure, no globalStamp/app changes. T04a is active, rebasedonto8748886 (owncardconflict reconciled mainmetadata/oldhandoff, base5ea08dc). T19b stays quiescent until T04a merged, then rebase/annotate both resolutionSHAs/resume.

T04a author quiescent0a179c3 with amended664tests/all12builds/coord30. Grant one additional exact document contracts/interfaces/diagnostics.md and REQ-T06b-1 acceptance, then rebase/resume samecard. T06b requeste6d73f2 remains quiescent until that merge; no code yet. T04a currently carries both needed compatibility clarifications before integration; no new cards. Main currently19done/48remaining.
