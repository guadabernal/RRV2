# T04a – Implement configuration transaction codec

Status: ready | Lane: contracts | Branch: task/T04a
Depends on: T03b
Original task: 4

Owns (may edit):
- `contracts/config/**`
- `contracts/protocol/**`
- `include/protocol/**`
- `host/rrv2/protocol/**`
- `host/tests/contracts/test_config_transaction.py`
- `host/tests/fixtures/wire/**`
- `contracts/interfaces/camera.md`
- `contracts/interfaces/diagnostics.md`
- `host/tests/foundation/test_firmware_lifecycle_seams.py`
- `docs/plan/tasks/T04a-implement-configuration-transaction-codec.md`
- `docs/plan/decisions/T04a/DECISIONS.md`

Reads (context only):
- `contracts/interfaces/config.md`
- `include/protocol/`
- `host/rrv2/protocol/`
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
- Anything not explicitly listed in Owns, including parents' `__init__.py` files outside the owned subtree.

Goal: Implement bounded config exchange messages and ACK/version/hash semantics already specified in Phase 0. Keep device persistence and motor activation in T04b.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original CONFIG is a 50-byte speed-gain/sign message, not a complete robot configuration. It does not identify an active resolved configuration hash.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add cross-language round-trip/golden tests for complete, truncated, rejected, duplicate, and incompatible transactions.
- Specify idempotent retry and transaction limits, including reset between receipt and activation.
- Keep legacy CONFIG behavior and payload bytes supported.
- Resolve REQ-T06b-1 in diagnostics.md: explicitly distinguish immutable host-local HostEpoch/HostEvent/HostHealth, LegacyIdentity|Identity, host MonoNs, connection generation and measurement reset epochs, bounded counters/rates/ACK correlation/queue/scheduler metrics and retained loss. Factory starts no worker/socket; lifecycle owns the probe. Do not modify shared device Event/Metric IDs or wire format.
- Resolve REQ-T19b-2: clarify standalone FrameLease has optional fleet Stamp plus required local acquisition_id and driver acquired_us, no fabricated identity/revision; native capture uses protocol::Result and typed FrameLease& output unchanged on failure. Add only SDK-shaped width/height/format/timeval timestamp and esp_timer fake to the shared camera characterization, preserving all existing behavior assertions and passing independently before T19b activation.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T04a` succeeds; handoff and task-scoped decision notes are committed.

Tags: protocol-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- Integrator amendment after explicit author quiescence: resolve REQ-T19b-2 through only the two additional shared paths above within this existing card. No new prerequisite card; no global Stamp type or app wiring changes.
- None at setup. Format new requests as `REQ-T04a-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T04a` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.
