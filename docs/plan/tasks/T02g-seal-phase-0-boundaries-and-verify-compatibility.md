# T02g – Seal Phase 0 boundaries and verify compatibility

Status: blocked | Lane: foundation | Branch: task/T02g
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

- REQ-T02g-1 | integrator | Reads sections in inactive T06a/T11a/T11b/T12a/T12b/T14b/T15a/T15b/T16a/T19a/T19b/T20a cards | Replace 13 historical file:line references with exact extracted modules; retain baseline findings and all Owns/dependencies/acceptance. Full replacement table in PHASE0-REPORT. | Acceptance: current paths exist, SOURCE-MAP resolves their symbols, plan overlap remains zero. | Resolved on main `952586a`; branch not yet rebased.
- REQ-T02g-2 | integrator for narrow serial T02g ownership amendment; mapping/API/contracts owners after gate | Proposed extra exact paths: `host/rrv2/protocol/map_query.py`, `host/rrv2/api/client.py`, `host/rrv2/mapping/query.py`, `contracts/interfaces/mapping.md`, `contracts/interfaces/gate-adapters.md`; existing owned `host/rrv2/runtime/server.py`, `host/rrv2/runtime/services.py`, `host/tests/foundation/**`, SOURCE-MAP/report bind and prove it. | Missing instance-bound numeric query route: RuntimePorts only has client/config/command/subscribe; MapReader.snapshot contains display counters, not occupancy/readiness; T16b cannot access its own FleetServer's T15c query without unowned edits or global state. | Proposed bounded interface: immutable shared Readiness/Query/Occupancy/TileRequest/Tile records exactly matching mapping.md (ID<=64 ASCII bytes, finite geometry, positive resolution, width/height<=256, cells exactly width*height signed occupancy -1/0..100 and <=65536 bytes, tile size<=512/content<=1MiB, typed revision/frame); frozen MapQueryPort(readiness(robot_key)->Result[Readiness], occupancy(robot_key,Query)->Result[Occupancy], tile(robot_key,TileRequest)->Result[Tile]). RuntimePorts gets this port once per FleetServer. Mapping-owned create_query_service(lookup)->MapQueryPort receives only a current mapping input lookup (MappingState plus immutable robot/session/reset generation identity, never Session/socket); default returns unsupported. Lookup and synchronous port wrappers reject absent/replaced/reset generations before publication; no async/blocking work, no singleton, no grid/query algorithm activation. | Acceptance: two real FleetServer instances with same robot ID and replacement mapping factories cannot cross-read; a reset/replacement during fake query invalidates prior result; query bounds/deep immutability and capability errors are typed; default calls do not render/mutate/allocate grid/workers; optional navigation/API factory receives same instance-bound port; legacy MapReader/CLI/snapshot stays unchanged. Full regression/build/ownership required. | Dependency impact: prerequisite to sealing T02g and T15c/T16b/T18a runtime query consumers; no future behavior-card expansion. Estimated production adapter+typed values250–350 lines, below600-line trigger; tests separate. Pending integrator amendment on main; no outside-path edits made.
- REQ-T02g-3 | integrator | `docs/plan/tasks/T13a-build-bounded-robot-local-obstacle-representation.md`, `docs/plan/tasks/T11b-isolate-acquisition-timing-from-networking.md`, ROADMAP dependency graph/overlap | `sensors::snapshot(SensorSnapshot&)->bool` is specified for T05b/T11b but absent at gate; T13a currently only depends on T12b and cannot assume control lane has produced immutable samples. | Proposed change: add T11b dependency to T13a; make T11b acceptance explicitly supply bounded caller-owned immutable sensor snapshot publication at acquisition boundary, coherent config/stamp and no partial output on capacity failure, test stale/wrap/multiple-consumer reads without I2C takeover. Add exact sensor header context to T13a Reads. | Acceptance: plan remains acyclic/zero concurrent ownership overlap; T13a cannot start before T11b done; T11b tests and native consumer compile prove owner-first interface. | Dependency impact: T13a and later mapping/local-safety cards wait for T11b; no cycle because T11c already follows both. Pending integrator amendment; no sensor behavior implementation requested at gate.

## Handoff Notes

- Done: Audited all eleven BOUNDARIES interfaces and all51 downstream cards. Added33 architecture cases; full suite500 passed/16 warnings in100.37s, all12 firmware environments SUCCESS in65.766s. PHASE0-REPORT records real T02h–m factory/policy evidence, full per-card path inventory,13 corrected historical Reads and D042 concrete migration watchlist. No production code changed. Dependency and per-instance query findings are explicit blocking requests rather than waived hooks.
- Next: Integrator approves/lands REQ-T02g-2 exact ownership/interface and REQ-T02g-3 dependency amendment, then rebases this clean branch. Resume only after recording resolution SHAs; implement narrow inert query port and its real factory/fencing tests within amended Owns, rerun full checks and complete gate report. Do not release post-gate lanes yet.
- Gotchas: T19a real-camera sensor-fail test intentionally forbids HTTP at gate and needs contracts-owned migration for independent startup; fake-boot app order test should remain. All later behavior changes preserve explicit legacy/new coverage (D042). Numeric maps must have a runtime-instance route, never a global singleton or rendered-pixel workaround. Sensor snapshot API is future control-owned behavior, so resolve ordering rather than inventing gate I2C work. No secrets read/copied; header absence checked before dummy-only builds; no uploads/hardware.
- Branch state: Assigned base main `b377442d69a6168633ec3abbc779a75df2a9da3a`; startup commit `6ba1836f353967df8110e19668d6f94b817efe10`. Last audit implementation commit `7674a786f043f096214ba7e8034ff8ed897bd92f`; committed new report/test, owned card and decision inbox. Coordination: unittest discover23 passed; ownership PASS4 paths; git diff --check PASS. Plan validator reports only expected branch-local ROADMAP/card status mismatch T02g (blocked vs ready). No other validator error. Working tree clean after this handoff commit; no intended untracked files. Environment `host/.venv` and build `.pio` outputs ignored. REQ-T02g-1 resolved main952586a; REQ-T02g-2/3 pending. Source implementation remains unchanged. Quiescent after committed blocked handoff.
