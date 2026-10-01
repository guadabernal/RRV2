# T21d – Maintain shared fixtures and migration assertions

Status: ready | Lane: contracts | Branch: task/T21d
Depends on: T21c
Original task: 21

Owns (may edit):
- `host/rrv2/transport/server.py`
- `host/rrv2/runtime/server.py`
- `host/rrv2/protocol/types.py`
- `host/rrv2/protocol/features.py`
- `include/protocol/types.h`
- `host/rrv2/protocol/negotiation.py`
- `include/protocol/policy_options.h`
- `contracts/protocol/fleet-v2.md`
- `host/tests/test_fleet.py`
- `host/tests/fixtures/**`
- `host/tests/foundation/**`
- `host/tests/contracts/**`
- `host/tests/fleet_wire_test.cpp`
- `contracts/interfaces/**`
- `docs/FLEET_PROTOCOL.md`
- `docs/plan/tasks/T21d-maintain-shared-fixtures-and-migration-assertions.md`
- `docs/plan/decisions/T21d/DECISIONS.md`

Reads (context only):
- `host/tests/test_fleet.py`
- `contracts/interfaces/`
- `docs/plan/tasks/`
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

Goal: Provide shared, capability-aware fixtures for downstream behavior changes and record approved interface clarifications. Retain meaningful v1 regression coverage; do not weaken assertions to make a migration pass.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- test_fleet.py:278 asserts reconnect carry-over; :606 asserts duplicate rejection; :537 covers raw PWM fallback. These legacy assumptions must be explicit in any compatibility fixture.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Resolve REQ-T12b-1 (requesta127725) from the main T12b card: frozen inert shared ResetBarrier and Record with exact identity/Stamp/revision/payload validation; snapshot returns None before observations or after reset. No timestamp/carry hook or fabricated boot continuity. Existing no-proof configured-origin reset must fail before map/query/odom mutation; preserve unconfigured legacy reset and staging configuration cancellation assertions.
- Document trusted owner-supplied synchronous validate_reset callback (absent fails NOT_READY), current revision/barrier issuance validation and single-use consumption by estimator. Structural ResetBarrier grants no authority; T05a owns proof/issuance and stopped transition, T12b owns atomic reset/activation state. Clarify reset without a fresh sample cannot return an invented Estimate; Result[Estimate | None] is truthful. No speculative runtime success hook or private control proof.
- Provide optional bind_record_sink callback through existing session construction, current captured identity/connection fences and stable immutable envelope serialization to existing synchronous JSONL Recorder.write. Success means successful write/flush only, not fsync durability or nonblocking delivery. Preserve original unknown Stamp fields and bytes as hex; redact decoded data at owner. Existing owners without binding method remain unchanged. Actual fake-owner/current/stale/disconnected/malformed/failed-writer JSONL tests must pass independently; T12b actual caller coverage follows its merge.
- Resolve REQ-T05a-1 in the main T05a card (requestadd3fe3) using only the exact added implementation paths: optional synchronous pre-write assigned RequestMeta receipt through existing runtime/transport, inert shared Grant, and authority bit2 dependency on bits0|1|3. Preserve omitted-callback/default-mode/mask3 behavior and all frozen wire payload bytes. No app edit/new feature macro or authority behavior implementation in this provider.
- Test actual assigned wire sequence, callback-before-drain/early receipt, pre-assignment rejection/cancellation, callback Error/exception/awaitable, consumed sequences, failed/cancelled assigned sends, concurrent uniqueness and captured replacement isolation including reused wire IDs. Assignment never proves delivery or authority. Grant validation is structural only, with no claim of connection liveness; cross-language boundary/immutability and capability matrices cover required/optional HEALTH and transitive dependencies.
- Document existing control feature declaration may expand truthfully only after its owner implements the features. Preserve mode-less AUTHORITY bytes: host modes require stopped/reacquired epochs, remote device grant remains conservative manual/remote; local autonomy is later T11c. The temporary transport exception is receipt/correlation only; T07b depends on T21d to prevent any concurrent host transport edits. New tests remain contracts/fixtures owned; shared characterizations retain meaningful legacy assertions.
- Test fixtures against both negotiated and legacy peers and add assertions that the intended mode is actually selected.
- Shared fixture changes must run all existing suites and preserve golden captures.
- Audit foundation characterizations added by T02a–T02g for intentional downstream behavior changes. Keep legacy assertions meaningful and make any approved replacement policy explicit; never simply delete a failing assertion. Requests affecting these shared tests belong to this contracts card or a later contracts follow-up.
- Record unresolved requests; do not edit other lane-owned implementation or test files beyond the exact assigned-sequence transport exception above. Runtime may additionally provide only the approved recording/reset guard seams; estimation and control algorithms remain with their owners.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T21d` succeeds; handoff and task-scoped decision notes are committed.

Tags: protocol-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T21d-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T21d` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
