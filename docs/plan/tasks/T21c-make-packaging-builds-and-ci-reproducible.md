# T21c – Make packaging builds and CI reproducible

Status: ready | Lane: contracts | Branch: task/T21c
Depends on: T21b
Original task: 21

Owns (may edit):
- `pyproject.toml`
- `uv.lock`
- `host/requirements.txt`
- `host/requirements-fleet.txt`
- `platformio.ini`
- `.github/workflows/**`
- `host/rrv2/runtime/**`
- `src/app/**`
- `src/main.cpp`
- `host/rrv2/__init__.py`
- `host/tests/contracts/test_packaging.py`
- `host/tests/foundation/native_network_binding.cpp`
- `host/tests/foundation/test_phase0_boundaries.py`
- `host/rrv2/config/schema.py`
- `docs/development.md`
- `contracts/interfaces/camera.md`
- `docs/plan/tasks/T21c-make-packaging-builds-and-ci-reproducible.md`
- `docs/plan/decisions/T21c/DECISIONS.md`

Reads (context only):
- `platformio.ini`
- `host/requirements.txt`
- `host/requirements-fleet.txt`
- `host/rrv2/runtime/`
- `docs/plan/INTEGRATION.md`
- `docs/plan/BOUNDARIES.md` (Phase 0 interface checklist).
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

Goal: Package the host with explicit runtime, UI, analysis, and test dependency groups and a reproducible lock. Add CI for full tests and all firmware variants, preserving launch wrappers and separate Tk constraints.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- PlatformIO pins espressif32@7.0.1 but library constraints and Python requirements float. The reviewed installation uses Arduino 2.0.17 / IDF 4.4.7; no CI or pyproject was found.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Integration correction1: extend exact shared test_phase0_boundaries.py ownership characterization for main-approved T21d transport/server.py receipt exception. Require exact card/lane/file, its T21c prerequisite and completed prior T06b owner, plus T07b depending on T21d; preserve every earlier T21b/lane/shim rejection assertion. Add synthetic negative cases for missing serialization/provider/prerequisite, other card/lane/file/directory and unrelated grants. Do not require a planned T21d to be done during this provider gate. This is a characterization update for integrator metadata43b38c6, not a product behavior change.
- Resolve REQ-T20b-1 (request0f13df69): in exact camera.md, pass immutable Identity|LegacyIdentity into CaptureClient.capture and distinguish host association from HTTP authentication. Define owner-local immutable HostCameraHealth with bounded host-only counters/times and explicit unknowns; preserve native CameraHealth/FrameLease, wire types, runtime ports and other method signatures. Specify current registry/address-generation fencing, including repeated session IDs and stale disconnects. Provider is documentation only and must pass independently; actual capture/health/replacement caller tests belong to T20b.
- Resolve REQ-T07a-1 (request310aaa1) in exact native_network_binding.cpp: explicit RRV2_NETWORK_DEADLINES_VERSION marker, absent selects exact original timing, version1 selects5s no-progress/independent configured handshake edges (fixture4567ms), unknown versions reject. Preserve every other identity/drain/storage/reconnect/policy assertion and all22 scenarios; pass independently on current main before T07a activation.
- Installed wheel must resolve bundled authoritative offline config schemas without a repository checkout; schema.py is granted only resource discovery for packaging, not validation/schema semantic changes. Test installed schema validation and headless CLI outside the source tree. Document clean locked environment commands, Node/native compiler prerequisites and supported Python/Tk constraints in docs/development.md.
- Provision and pin the Node.js test runner for T20a embedded-page fault tests (locally validated v26.5.0), expose it on PATH in clean environments/CI, and record its version. It is a test-tool prerequisite, not a product runtime dependency; missing Node must fail clearly without skipping tests.
- Add clean-environment import/CLI smoke tests and document supported Python/Tk versions.
- CI supplies non-operational credentials and runs loopback tests and the full build matrix without uploads.
- Do not upgrade firmware framework as an incidental packaging change; any shared wiring change must follow an accepted request.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T21c` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T21c-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T21c` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
