# T11a – Port reactive exploration into a local controller

Status: done | Lane: control | Branch: task/T11a
Depends on: T05b
Original task: 11

Owns (may edit):
- `src/control/**`
- `include/control/**`
- `host/rrv2/control/**`
- `host/tests/control/test_local_explorer.py`
- `host/tests/control/explorer_harness.cpp`
- `docs/plan/tasks/T11a-port-reactive-exploration-into-a-local-controller.md`
- `docs/plan/decisions/T11a/DECISIONS.md`

Reads (context only):
- `host/rrv2/control/exploration.py`
- `host/rrv2/control/`
- `contracts/interfaces/`
- `src/control/`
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

Goal: Port deterministic reactive exploration into the robot controller using sensor/pose inputs and velocity outputs. Keep the existing host implementation as a replay oracle during transition.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original Explorer is 434 lines including floor detection; forward/back-up/arc decisions are host-side. Firmware only receives wheel-speed commands with a roughly 300 ms lease.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Replay seeded sensor sequences through host reference and native firmware harness and compare transitions/limits.
- Test obstacle turns, boxed-in behavior, bounded reverse, and deterministic restart.
- Limit this card to behavior logic; acquisition scheduling and safety supervision are separate.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T11a` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T11a-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: Created `task/T11a` from main `0f78c6664a13c5e614925276cbfa30e6693dc23b` at `/Users/gbernal/dev/RRV2-T11a`. Start commit contains coordination only; no implementation yet.


## Final author handoff (2026-10-01)

- Done: Added `control::exploration::Explorer` in owned native header/source as a deterministic fixed-storage behavior kernel. Inputs are five reduced ranges,1–3 sensor ages, explicit pose/monotonic microseconds and cliff verdict; output is desired chassis velocity only. Explicit valid restart resets state and seeded random history. Invalid config/input, backward clock and stale sensing latch stopped behavior; only an explicit valid restart clears it. Counters saturate rather than wrap; native harness asserts bounded object storage≤512 bytes.
- Done: Preserved the unchanged host Explorer as replay oracle. Tests inject matching portable xorshift32 draws rather than claiming equality to Python Random seed bytes. Five seeds replay obstacle turns, boxed-in alternating behavior,4s bounded reverse, steering/velocity limits, stale latch and randomized sensor sequences. Actual host floor detector verdicts exercise learning hold, cliff-triggered safe reverse/pivot and2s no-floor stop. Additional tests cover zero reverse distance, exact thresholds, explicit stop, deterministic restart, malformed/nonfinite inputs and clock extremes. Native C++11 source executes under ASan/UBSan;31 owned tests passed2.49s (`/tmp/rrv2-t11a-focused-final.log`). Initial29-case focused run also passed; no author failure or skipped test is hidden.
- Done: Existing host exploration, demand/reset/authority, firmware application wiring and shared interfaces/tests remain unchanged. Native production filters compile the new component, but no scheduling or motion activation is added. Floor calibration/sector reduction and coherent current snapshots remain upstream inputs; T11b/T11c own their integration and safety supervision. No-target ranges retain the host's4000mm algorithm convention, not an assertion of safe free space. Desired velocities must eventually pass existing authority/safety; the kernel does not authorize hardware motion, infer freshness provenance or renew a lease.
- Checks: Fresh isolated environment installed through `UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --python 3.12 --all-groups`; Python3.12.13, Nodev26.5.0. Exact AGENTS full command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **2018 passed,16 warnings,344.83s**, `/tmp/rrv2-t11a-full.log`, source `868a6058eba3f984cd9687e822badf12db91eabf`.
- Checks: Confirmed private `include/robot_local.h` absent without reading/copying credentials. Using exactly AGENTS non-operational SSID/token/password flags, all12 PlatformIO environments passed72.126s (`/tmp/rrv2-t11a-build12.log`). Actual `rrv2` protocol mode1 opt-in passed7.821s (`/tmp/rrv2-t11a-optin-plus.log`); `rrv2_cam` mode2 passed7.475s (`/tmp/rrv2-t11a-optin-cam.log`). Builds only, no upload/hardware operation.
- Checks: Exact coordination unittest command30 passed19.989s (`/tmp/rrv2-t11a-coordination.log`); ownership passes6 paths against authoritative main, merge-base `0f78c6664a13c5e614925276cbfa30e6693dc23b`; `git diff --check` passes. Plan validator belongs on the integrator-synchronized tree; this local review intentionally precedes its ROADMAP update. All source/tests stayed frozen after868a605 throughout the full gates.
- Next: Integrator independently rebase/review/gate this complete card and integrate when accepted; later T11b/T11c bind acquisition scheduling and safety through their assigned interfaces. No required outside change or unresolved request; no new card or prerequisite split.
- Gotchas: Portable seed0 has an explicit fixed nonzero substitute; randomness is for deterministic behavior, not security/entropy. This kernel performs no driver/network/storage operation and has no allocator or callback path. Fake-source replay and compilation do not validate physical calibration, floor/cliff detection reliability, traction, stopping distances, motor limits or disconnected autonomy. Those claims remain pending their safety/human procedures.
- Branch state: `/Users/gbernal/dev/RRV2-T11a`, `task/T11a`; base main `0f78c6664a13c5e614925276cbfa30e6693dc23b`; implementation `868a6058eba3f984cd9687e822badf12db91eabf`. This documentation-only review commit contains the append-only decision inbox and exact gate evidence. No intended untracked files or outside-path edits; tree clean after commit. All task-owned processes exited. **REVIEW / QUIESCENT**; no further commands or edits after final verification, pending integrator ownership.

## Integrator acceptance

- Accepted source `85fa1ac4f2d55629377597daf820921d0a37ec3e`; tested main `9f8e461c885e1b9a6cd316c1e484b88610575bb7`; merge `8ea72e1f9e009ab9ea57a566e10dc997b78a3fe6`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T11a.json`. Physical evidence remains pending where applicable.
