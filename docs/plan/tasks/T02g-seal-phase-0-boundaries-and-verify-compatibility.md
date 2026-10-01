# T02g – Seal Phase 0 boundaries and verify compatibility

Status: done | Lane: foundation | Branch: task/T02g
Depends on: T02m
Original task: 2

Owns (may edit):
- `src/main.cpp`
- `src/app/**`
- `host/rrv2/runtime/**`
- `host/rrv2/__init__.py`
- `host/rrv2/protocol/map_query.py`
- `host/rrv2/api/client.py`
- `host/rrv2/mapping/query.py`
- `contracts/interfaces/mapping.md`
- `contracts/interfaces/gate-adapters.md`
- `platformio.ini`
- `host/tests/foundation/**`
- `docs/plan/SOURCE-MAP.md`
- `docs/plan/PHASE0-REPORT.md`
- `docs/plan/tasks/T02g-seal-phase-0-boundaries-and-verify-compatibility.md`
- `docs/plan/decisions/T02g/DECISIONS.md`

Reads (context only):
- `docs/plan/SOURCE-MAP.md`
- `contracts/interfaces/`
- `docs/plan/ROADMAP.md`
- `platformio.ini`
- `host/tests/test_fleet.py`
- `docs/plan/SOURCE-MAP.md` once T01a lands; historical symbols move during Phase 0.
- `docs/plan/DECISIONS.md`
- `docs/plan/INTEGRATION.md`
- `docs/plan/BOUNDARIES.md` (Phase 0 interface checklist).

Must not edit:
- AGENTS.md
- docs/plan/ROADMAP.md
- docs/plan/DECISIONS.md
- docs/plan/INTEGRATION.md
- scripts/agent/**
- other task cards and decision files
- include/robot_local.h
- configs/fleet.local.json
- Anything not explicitly listed in Owns, including parents' `__init__.py` files outside the owned subtree.

Goal: Close the final instance-bound map-query port gap with an inert, bounded adapter, then verify that composition and compatibility shims route through the frozen service interfaces and that every future lane can implement its card without editing another lane. Hand ownership of shared contracts and composition to the contracts lane after this gate lands.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Moving files alone does not isolate failures. Later worker and policy changes must be possible through interfaces without concurrent edits to main.cpp, fleet_server.py, or shared tests.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Verify T02h/T02i/T02j/T02k/T02l/T02m concrete gate adapters against contracts/interfaces/gate-adapters.md with reachable fake-factory/policy tests; do not reimplement their scaffolding or waive missing hooks.
- Add architecture/import tests for forbidden reverse imports, clear module ownership, and compatible legacy entry points.
- REQ-T02g-2: Define immutable bounded Readiness/Query/Occupancy/TileRequest/Tile and frozen MapQueryPort in the exact protocol-owned map_query.py path. Follow mapping.md limits and typed Result errors; reject malformed inputs/results without exposing mutable map state. RuntimePorts supplies readiness(robot_key), occupancy(robot_key,Query), tile(robot_key,TileRequest) through a once-per-FleetServer mapping-owned factory with narrow current mapping inputs, never Session/socket/global singleton. Defaults return unsupported with no new workers, grids, rendering or legacy payload changes.
- Prove real optional navigation/API factories receive the correct query port: two FleetServer instances using the same robot ID cannot cross-read; absent/replaced/reset-generation results are rejected before publication, including reset while the map is absent. Test immutable/bounded query values, malformed/failing callbacks and default unsupported behavior. Freeze exact owner-local factory/callback signatures in the granted contract documents; T15c supplies later behavior without API/runtime edits. Keep total new production adapter surface below the existing split trigger.
- Run all 66 baseline cases plus added tests and every listed firmware build; record exact commands/results.
- Verify every interface in BOUNDARIES.md has a documented owner, stable callback/module path, bounded data contract, and compatibility adapter.
- Audit every downstream Owns/Reads path against SOURCE-MAP.md. Any needed card amendment goes through the integrator before marking this gate done.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T02g` succeeds; handoff and task-scoped decision notes are committed.

Tags: extraction no-behavior-change gate

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- Integrator allocation from quiescent audit24b05ec: REQ-T02g-2 exact port paths/acceptance added above; REQ-T02g-3 sensor publication/dependency correction is applied to inactive T11b/T13a cards. Worker must record the amendment SHA after rebase and prove both resolutions before review. No feature activation is authorized.

- REQ-T02g-1 | integrator | Reads sections in inactive T06a/T11a/T11b/T12a/T12b/T14b/T15a/T15b/T16a/T19a/T19b/T20a cards | Replace 13 historical file:line references with exact extracted modules; retain baseline findings and all Owns/dependencies/acceptance. Full replacement table in PHASE0-REPORT. | Acceptance: current paths exist, SOURCE-MAP resolves their symbols, plan overlap remains zero. | Resolved on main `952586ac02e9299d03186b022ca666ae8f8f0beb`; consumed by rebase.
- REQ-T02g-2 | integrator for narrow serial T02g ownership amendment; mapping/API/contracts owners after gate | Proposed extra exact paths: `host/rrv2/protocol/map_query.py`, `host/rrv2/api/client.py`, `host/rrv2/mapping/query.py`, `contracts/interfaces/mapping.md`, `contracts/interfaces/gate-adapters.md`; existing owned `host/rrv2/runtime/server.py`, `host/rrv2/runtime/services.py`, `host/tests/foundation/**`, SOURCE-MAP/report bind and prove it. | Missing instance-bound numeric query route: RuntimePorts only has client/config/command/subscribe; MapReader.snapshot contains display counters, not occupancy/readiness; T16b cannot access its own FleetServer's T15c query without unowned edits or global state. | Proposed bounded interface: immutable shared Readiness/Query/Occupancy/TileRequest/Tile records exactly matching mapping.md (ID<=64 ASCII bytes, finite geometry, positive resolution, width/height<=256, cells exactly width*height signed occupancy -1/0..100 and <=65536 bytes, tile size<=512/content<=1MiB, typed revision/frame); frozen MapQueryPort(readiness(robot_key)->Result[Readiness], occupancy(robot_key,Query)->Result[Occupancy], tile(robot_key,TileRequest)->Result[Tile]). RuntimePorts gets this port once per FleetServer. Mapping-owned create_query_service(lookup)->MapQueryPort receives only a current mapping input lookup (MappingState plus immutable robot/session/reset generation identity, never Session/socket); default returns unsupported. Lookup and synchronous port wrappers reject absent/replaced/reset generations before publication; no async/blocking work, no singleton, no grid/query algorithm activation. | Acceptance: two real FleetServer instances with same robot ID and replacement mapping factories cannot cross-read; a reset/replacement during fake query invalidates prior result; query bounds/deep immutability and capability errors are typed; default calls do not render/mutate/allocate grid/workers; optional navigation/API factory receives same instance-bound port; legacy MapReader/CLI/snapshot stays unchanged. Full regression/build/ownership required. | Dependency impact: prerequisite to sealing T02g and T15c/T16b/T18a runtime query consumers; no future behavior-card expansion. Estimated production adapter+typed values250–350 lines, below600-line trigger; tests separate. Resolved allocation/acceptance on main `063142dd73babaa07fcd0cd63646083504c78bf2`; consumed by rebase to `9bd4118d9be289e973da1a1ca5566198c83a898b`; implementing only approved inert adapter.
- REQ-T02g-3 | integrator | `docs/plan/tasks/T13a-build-bounded-robot-local-obstacle-representation.md`, `docs/plan/tasks/T11b-isolate-acquisition-timing-from-networking.md`, ROADMAP dependency graph/overlap | `sensors::snapshot(SensorSnapshot&)->bool` is specified for T05b/T11b but absent at gate; T13a currently only depends on T12b and cannot assume control lane has produced immutable samples. | Proposed change: add T11b dependency to T13a; make T11b acceptance explicitly supply bounded caller-owned immutable sensor snapshot publication at acquisition boundary, coherent config/stamp and no partial output on capacity failure, test stale/wrap/multiple-consumer reads without I2C takeover. Add exact sensor header context to T13a Reads. | Acceptance: plan remains acyclic/zero concurrent ownership overlap; T13a cannot start before T11b done; T11b tests and native consumer compile prove owner-first interface. | Dependency impact: T13a and later mapping/local-safety cards wait for T11b; no cycle because T11c already follows both. Resolved on main `063142dd73babaa07fcd0cd63646083504c78bf2`, exact bool signature clarified in `9bd4118d9be289e973da1a1ca5566198c83a898b`; consumed by rebase. No sensor behavior implementation requested at gate.

## Handoff Notes

- Done: All eleven BOUNDARIES interfaces and all51 downstream cards audited.33 architecture checks plus52 numeric-query cases added; existing factory field assertion explicitly checks new MapQueryPort while all lifecycle/behavior assertions remain. Implemented only inert bounded query values, once-per-FleetServer mapping factory, retained-map inventory (max16), lookup with immutable connected state, real optional-service binding, input/result validation and reset/session/map/config/closure fences. Tests cover same robot ID in two servers, None→None reset, offline retained maps, inventory limits/membership, malformed/async/reentrant/failing callbacks and factory cleanup. Exact contracts/SOURCE-MAP/PHASE0-REPORT and D042 migration watchlist are updated. REQ-T02g-1 resolved main952586a; REQ-T02g-2/3 approved main063142d/9bd4118 and implemented/proven within amended scope.
- Next: Remain QUIESCENT for integrator independent rebase (including main935f20b run-policy documentation), review, exact full host suite/all12 builds, ownership gate and merge. No post-gate lane starts before integrator marks T02g done.
- Gotchas: Query defaults unsupported; no numeric algorithms/grids/workers/policies activated. Mapping owns actual per-map/multi-source revision consistency and offline readiness; runtime supplies instance-local inventory/current lookup and rejects changes during calls. Reset token is retained opaque local identity, never wire/physical reset evidence. D042 migrations remain contracts-owned; camera sensor-fail gating cannot be silently removed. No secrets read/copied; private header absence checked before dummy-only builds; no hardware/uploads.
- Branch state: Assigned base main `b377442d69a6168633ec3abbc779a75df2a9da3a`; resumed/rebased base main `9bd4118d9be289e973da1a1ca5566198c83a898b`. Last implementation commit `63a7f3985fbaaee22940c6a9b8115842596b19fd`. Author checks: exact AGENTS pytest command552 passed/16 warnings in91.59s; all12 pio environments SUCCESS in14.983s using only AGENTS dummy credentials (exact commands in PHASE0-REPORT); focused query/lifecycle73 passed in0.39s. Plan validator67 cards/DAG/all21 overlap pairs zero PASS while in-progress; coordination unittest23 passed in6.305s; ownership15 paths PASS, diff --check PASS. After review status, only expected local ROADMAP/card T02g status mismatch may appear. All intended owned source/tests/contracts/report/card/decision changes committed with final handoff; no outside-path changes or intended untracked files. host/.venv and .pio outputs ignored. All requests resolved; no environmental blocker. New production surface221 inserted/3 replaced lines across six owned files; no behavior implementation outside the inert port. Working tree clean after this final handoff commit; its SHA is reported separately. QUIESCENT for integrator review.

## Integrator acceptance

- Accepted source commit: `2a25354493fcf654b68d4799d79881fc37263b64`; tested against main `05645d338bebd28781e2157035c75470dd14a10b`; merge `4f9bdae4cc46a72cd552b668f76fc13847df694c`.
- Author quiesced; integrator reviewed scope/acceptance and rebased before independent testing. Full host suite and all twelve firmware environments passed (commands in AGENTS.md); ownership check passed and worktree was clean.
- Integration gate detail: `docs/plan/integration/T02g.json`. Physical outcomes remain pending where tagged human-in-loop.
- Next: task complete; successor eligibility is recorded in ROADMAP.
- Independent final regression:552 passed,16 warnings in91.20s; all12 firmware environments, synchronized67-card validator and ownership passed. Reviewed85 new tests, actual two-runtime/reset/offline/failure query proofs, stable compatibility assertions, full11-interface and51-downstream-card audit. No submitted-review correction was required; early requests resolved serially.
