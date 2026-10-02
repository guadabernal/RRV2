# T18b – Build standalone dropdown and arrow-key teleop

Status: done | Lane: control | Branch: task/T18b
Depends on: T18a
Original task: 18

Owns (may edit):
- `host/rrv2/clients/teleop/**`
- `host/tests/control/test_teleop.py`
- `docs/control/**`
- `docs/plan/tasks/T18b-build-standalone-dropdown-and-arrow-key-teleop.md`
- `docs/plan/decisions/T18b/DECISIONS.md`

Reads (context only):
- `contracts/interfaces/`
- `host/rrv2/api/`
- `host/rrv2/clients/teleop/`
- `docs/control/`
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
- contracts/**
- include/protocol/**
- include/fleet_wire.h
- host/rrv2/protocol/**
- host/fleet_protocol.py
- host/rrv2/config/**
- host/tests/fixtures/**
- host/tests/test_fleet.py
- platformio.ini
- src/main.cpp
- src/app/**
- host/fleet_server.py
- host/rrv2/runtime/**
- Anything not explicitly listed in Owns, including parents' `__init__.py` files outside the owned subtree.

Goal: Create a separately launched manual-control window with robot selection, ownership state, bounded speed, and arrow-key motion. Use only the fleet client API and control exactly one robot at a time.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- STATUS.md says earlier manual WASD UI was removed. The existing Tk dashboard has a queue/thread adapter but does not supply independent manual ownership.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add input-state tests for simultaneous arrows, auto-repeat, release, focus loss, close, and stale client heartbeat.
- Test robot switch stops/releases the old owner before enabling the next.
- Integration tests verify mapping/recording remain subscribed and other robots remain unaffected; document manual visual QA.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T18b` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T18b-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: Created `task/T18b` from main `f07365b5cbda384bb54048c499c56e75afc9a118` at `/Users/gbernal/dev/RRV2-T18b`. Start commit contains coordination only; no implementation yet.

## Integrator preflight before assignment

Use accepted T18a's public remote Client only: Tk main thread and one asynchronous I/O owner, bounded latest-intent/status transfer, no FleetServer import or robot socket. Selection is not arming. Capture selected robot/current connection generation and Grant; start stopped, require explicit arm, never implicit takeover or reconnect rearm.

The UI's own pulse must expire motion/renewal independently of the API client's automatic heartbeat, so a frozen Tk thread cannot leave the background worker driving. Keep one motion operation in flight and replace old intent rather than queue commands. T11c can clip a requested300ms motion lease to the original pose acquisition plus100ms checked horizon, or less with age/configuration. Choose a suitable bounded attempted cadence and show failures; never promise smooth motion over stalled links. Front-only reverse/pivot may be rejected.

Release/focus loss/switch/close latch stopped state, clear keys and fence delayed completions. Robot switch must finish old STOP/release before enabling a new owner; cleanup uncertainty remains disarmed. Repeated presses are idempotent; handle platform release/press auto-repeat without retaining a genuinely released key. Test opposing/simultaneous arrows, delayed acquire/drive/renew, frozen UI with live API heartbeat, stale replacement, one in-flight operation/no backlog, and actual endpoint/runtime independence of other robots plus mapping/recording. Live Tk visual QA remains explicitly pending unless actually performed. No outside-path prerequisite was demonstrated by this read-only review.

## Implementation checkpoint before complete author gates

- Done: Read current instructions/card/contracts/accepted API. Isolated `UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --python 3.12 --all-groups` passed, `/tmp/T18b-setup.log`. Implemented only owned standalone package: pure dead-man input/auto-repeat state, bounded single-operation asynchronous controller, two-slot thread bridge, minimal Tk dropdown/Arm/Stop/speed/status window and `python -m rrv2.clients.teleop` entry point. No runtime, protocol, packaging or shared fixture changes.
- Done: Captured public ClientGrant release provides the existing actual STOP transition. Root confirmed this avoids stale robot-key STOP against a successor; no provider request required. Late acquire/renew/drive, UI pulse expiry and old cleanup are fenced. Post-acquire discovery precedes first drive; ambiguous cleanup closes rather than enabling a successor. Nominal300ms authority request remains explicit, native100ms-or-shorter horizon authoritative; UI and response veto80ms can intentionally interrupt congested control.
- Done: First pure/adapter suite31pass0.47s, `/tmp/T18b-focused1.log`. Initial three-robot integration setup31/32 pure cases passed but5 integration cases failed because an inherited single-robot fixture supplied robot1 configuration to peers2/3; `/tmp/T18b-focused2.log` preserves32pass/5fail1.26s. Owned correction admits extra peers unconfigured and configures each through the actual API;37pass2.85s `/tmp/T18b-focused3.log`. Expanded own41 cases plus accepted API30: **71pass6.95s**, `/tmp/T18b-focused4.log`. Real loopback/runtime tests verify switch STOP/release, focus/close, frozen UI while API heartbeat stays alive, actual heartbeat expiry, unchanged third robot, separate viewer acquisition, continued ToF mapping and flushed recording. Root-focus wiring and delayed complete renewal evidence are exercised. No visual/hardware claim; import reports Tk9.0 only.
- Next: Freeze source, run exact fullhost/all12 firmware environments, coordination and ownership; address only actual failures, then complete review handoff. No new provider or optional GUI feature needed. No native source changed, so no new native opt-in behavior claim is required beyond all12 regression.
- Gotchas: Manual live visual QA and physical qualification remain pending with documented procedures. Front-only reverse/pivot and tighter configured authority limits may reject input. Cleanup may await bounded existing API operations; no hard-preemption claim. API subscription topics remain the accepted limited set; teleop does not manufacture typed telemetry or readiness. User stopping scope is final teleop integration/gate/handoff only.
- Branch state: `task/T18b`, `/Users/gbernal/dev/RRV2-T18b`; startup `c3c61de53cb71f81cf291146eacb5bd8adf434aa`, base `f07365b5cbda384bb54048c499c56e75afc9a118`. This coherent implementation checkpoint records intended new package/tests/docs and inbox. In-progress, not review; final full gates pending. All focused sessions collected; author remains active for final checks.

### Final focus-order correction before submission

- Done: Source audit found root FocusOut only checked focus at idle, allowing a rapid external loss/return before that callback to retain held input. Root approved a narrow owned correction: immediate root-drive-surface disarm, deferred app-focus follow-up for child transitions. Existing Arm focus transfer is retained. Added root-loss→immediate-return and child-transfer regression; initial new test failed missing immediate handler (1fail0.46s, `/tmp/T18b-focus-regression-before.log`), corrected owned42 + API30 **72pass6.40s**, `/tmp/T18b-focused5.log`.
- Done: Superseded source f6f9e13 full run was explicitly interrupted/collected, exit2: **3392 passed in406.43s before interruption**, `/tmp/T18b-full.log`. This is not a completed full pass. Historical all12pass81.167s `/tmp/T18b-builds.log` and coordination32pass33.910s `/tmp/T18b-coordination.log` preceded this correction and will repeat on final source. No submitted independent review gate has run.
- Next: Freeze this correction and repeat exact fullhost/all12/coordination/ownership using separate final log names. No other change or provider needed.
- Gotchas: Live Tk visual QA remains pending. Root widget loss is immediately sticky even if focus returns; child-to-root transfer does not revoke a newly explicit Arm. All superseded sessions have exited/been collected.
- Branch state: task/T18b remains in-progress; this correction is owned window/test and appended notes only. Author active for final gates, not QUIESCENT or REVIEW.


## Final REVIEW handoff — 2026-10-02

- Done: Minimum standalone dropdown/arrow teleop is complete through the accepted public `api.remote` and immutable ClientGrant. Selection never arms; explicit Arm focuses the drive surface. Held-input generation, immediate root focus loss, genuine key release, stale UI pulse and response deadlines latch disarm. One ordinary request is in flight; latest input replaces a backlog, post-acquire discovery fences replacement before first drive, and late complete renewal evidence is retained only for safe captured release. Actual release emits STOP through the existing Authority owner; automatic cleanup never issues broad robot-key STOP against a successor. Old cleanup must succeed before the next robot can be armed; ambiguous cleanup closes the client. No automatic reconnect, takeover, configuration, rearm or robot socket.
- Done: Final focused own42 + accepted API30 tests: **72passed6.40s**, `/tmp/T18b-focused5.log`. Input combinations/autorepeat/focus-transfer/rapid-focus-return, delayed acquire/renew/drive, stale scheduling, failed cleanup, one-flight bounds and bridge/CLI checks pass. Real separate-I/O-thread UI expiry is proven while the API heartbeat remains alive. Real authenticated API/runtime tests use3 synthetic robots and verify successful old STOP/release before successor motion, unchanged third-robot control, independent viewer demand, continued actual ToF mapping and flushed capture recording across switch/focus/close/UI/heartbeat loss. No grid, authority or internal permit is fabricated by teleop production code.
- Done: Exact final command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` passes **3428 tests,16 warnings in505.63s**, exit0, `/tmp/T18b-final-full.log`. The superseded interrupted3392pass run is retained separately and is not a full pass. All documented development failures remain available; no skipped tests or submitted independent-review failure quota were used.
- Done: Private `include/robot_local.h` confirmed absent, never read/copied. With `RRV2_OTA_PASSWORD=rrv2-build-check-only` and exact AGENTS dummy Wi-Fi/token/OTA build defines, final `pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest` passes **12 environments in16.228s**, `/tmp/T18b-final-builds.log`. This final incremental matrix follows the complete same-task81.167s matrix; native sources did not change. No new native opt-in behavior is claimed by this host-only task. No upload, robot operation or operational credential use.
- Done: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'` passes **32 tests in21.311s**, `/tmp/T18b-final-coordination.log`. `scripts/agent/check-ownership.sh T18b` passes **8 paths** against main base `f07365b5cbda384bb54048c499c56e75afc9a118`, `/tmp/T18b-final-ownership.log`. Diff whitespace and intended scope are clean. Plan validation remains on the integrator's synchronized metadata; this branch-local REVIEW precedes ROADMAP. Fresh isolated locked Python3.12 environment setup passed as recorded above.
- Next: Integrator independently rebase/review/fullhost/all12 gate, merge if accepted and release the task. Then perform the user's requested final merged gate and user handoff; no additional cards are authorized. Author does not start deferred work, including retained T13b.
- Gotchas: Nominal300ms API authority requests can be rejected by tighter configured limits, and native driving can expire at100ms or less. UI/response80ms veto and20ms attempted cadence are software policy, not hard real-time or uninterrupted-motion guarantees. Front-only reverse/pivot may be rejected. Manual live Tk visual QA and all physical calibration/stopping/cliff/radio qualification remain pending, with explicit procedures in `docs/control/standalone-teleop.md` and accepted safety docs. Tk9.0 import was checked without opening a window. No remaining required provider or known software blocker.
- Branch state: `task/T18b`, `/Users/gbernal/dev/RRV2-T18b`; base `f07365b5cbda384bb54048c499c56e75afc9a118`; startup `c3c61de53cb71f81cf291146eacb5bd8adf434aa`. Implementation checkpoint `f6f9e13a5143961777596b5c28474d0e5f1c5fcb`, final corrected source/test `7fe150b2923572a21ae8af41d678ae6dfb274f44`. This final review commit changes only card/inbox notes. All setup/focused/interrupted/final test/build/coordination sessions have exited and been collected, including final pytest77867. After final clean verification author explicitly QUIESCENT: no owned running processes, no further commands/edits/amends until reassigned. Author submits REVIEW, not done.

## Integrator acceptance

- Accepted source `ed50d6e7500b23e22515f4ce9fa4f148a3bc66f1`; tested main `64a8615772035659a6632c10a4589d8478c38159`; merge `ba3ce59049ecc3eaf8d7fc64e0fd75888917e890`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T18b.json`. Physical evidence remains pending where applicable.
