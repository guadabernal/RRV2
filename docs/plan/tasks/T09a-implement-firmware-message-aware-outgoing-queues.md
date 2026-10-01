# T09a – Implement firmware message-aware outgoing queues

Status: in-progress | Lane: network | Branch: task/T09a
Depends on: T08b
Original task: 9

Owns (may edit):
- `src/network/**`
- `include/network/**`
- `host/tests/network/test_tx_queue.py`
- `host/tests/network/queue_harness.cpp`
- `docs/plan/tasks/T09a-implement-firmware-message-aware-outgoing-queues.md`
- `docs/plan/decisions/T09a/DECISIONS.md`

Reads (context only):
- `src/network/`
- `contracts/protocol/`
- `contracts/interfaces/`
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

Goal: Replace the flat transmit buffer with bounded per-purpose records and reserved control capacity. Coalesce state and drop complete obsolete unsent measurements while preserving partially sent frames.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original fleet_network.cpp:42 appends into 8192 bytes, drops new TOF/IMU/LOG on overflow, and disconnects for STATE/ACK overflow; sent prefixes are not reclaimed until the entire buffer drains.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Test partial send/EAGAIN, urgent ACK, full sensor queue, state coalescing, and reconnect cleanup with byte-exact decoding.
- Assert bounded bytes/records and visible acquisition gaps even when transmission sequencing stays contiguous.
- No arbitrary byte removal or replay of stale motor commands.
- Deliver bounded retained T06a diagnostics to the host through the existing redacted LOG channel (or an already approved equivalent preserving original identity), with event/loss identifiers, original boot/session, source/reason/detail/code and bounded metrics. Test reconnect replay, overflow reporting and slow links without recursive diagnostic logging or starvation of reserved control capacity. Current transport envelope identity must not replace historical event identity.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T09a` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T09a-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: Created `task/T09a` from main `3388c452366d70c8c3a07d3e23bfc45ad6bf704c` at `/Users/gbernal/dev/RRV2-T09a`. Start commit contains coordination only; no implementation yet.


### REQ-T09a-1 — priority-aware shared completion assertion

- Target owner: existing contracts maintenance (T21d), integrator-assigned after current M10 gate; no new card.
- Exact requested paths: `host/tests/foundation/native_network_binding.cpp` (completion scenario assertion currently at line225) and `host/tests/contracts/test_network_queue_provider.py` (independent selector/assertion regression). No production protocol/runtime change or other fixture assertion requested.
- Concrete failure: `/tmp/T09a-target5.log` reports **42 passed, 1 failed** across new queue tests, existing heartbeat/query tests and foundation network binding. Sole failure is completion's `outgoing.back().kind==12 && outgoing.back().size==4 && memcmp(outgoing.back().payload,"path",4)==0`. New control-first selection can send the copied control completion before already pending telemetry; final position no longer identifies that completion. Payload-copy, control order, session identity and contiguous transport sequence remain required.
- Proposed selector: owned public `RRV2_NETWORK_TX_QUEUE_VERSION == 1` denotes the actual bounded message-aware implementation. Absent selector preserves the exact original assertion; unsupported values fail closed at compile time. Under version1, locate the newly emitted command ACK (correlation10) and reservation completion, require each exactly once in their original control order, exact original ACK and `kind12/size4/path` bytes, current authenticated identity and contiguous transmission sequence; permit independently valid trailing telemetry/diagnostic LOG only. Keep producer-buffer mutation and stale completion rejection checks unchanged. Do not use generic marker presence to bypass assertions.
- Provider acceptance: independent absent/version1/unsupported selector checks, with version1 positive trailing-telemetry case and negative missing/duplicate/mutated/reordered completion/correlation/sequence cases. Full current-main suite/builds must pass before integration. T09a supplies the declaration only with actual queue behavior; no shared fixture edited here.
- Dependency impact: T09a full acceptance blocked solely on this exact shared characterization migration; pending implementation audit/final gates remain T09a work. Resolution: **pending integrator/provider merge**.

### Checkpoint 2026-10-01 — request-only submission, not REVIEW

- Done: Implemented owned WIP bounded copied-payload arena and immutable active frame; wire-byte cap8192, record cap64, reserved4130 control bytes/32 record slots; latest unsent STATE/IMU/ToF-per-sensor replacement; transactional rejected replacement; control-first frame selection; sequence assignment at selection with explicit nonzero reservations checked and never rewritten. Partial bytes/EAGAIN stay pinned. Fixed-storage numeric RRD1 diagnostic LOG replay retains original event identity/IDs/metrics and boot-scoped loss ranges, one outstanding record/250ms admission, completion-based cursor, reconnect replay, bounded service after four noncontrol selections. Replay-caused whole-record eviction counts losses without recursively emitting queue-drop events; separately named delivery_dropped reports delivery-side totals. No radio/reconnect/deadline/motion-policy change intended.
- Done: Fresh isolated Python3.12 locked editable install via `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups`. New actual-source ASan/UBSan queue scenarios cover partial/EAGAIN, pressure/urgent ACK, latest STATE, typed acquisition gaps with contiguous wire sequence, reconnect erase/no old frames, historical replay/loss, slow replay, sustained producer replay progress, oversized replacement, immutable explicit sequence rejection and bounded control exhaustion. Targeted command: `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/network/test_tx_queue.py host/tests/network/test_host_heartbeat_native.py host/tests/foundation/test_native_network_binding.py`: **42 passed, 1 shared assertion failed in9.68s**, log `/tmp/T09a-target5.log`.
- Next: Integrator routes REQ-T09a-1 through existing contracts owner, records accepted merge, rebases retained tree and explicitly resumes author. Then complete queue/diagnostic audit and remaining owned regressions; run exact fullhost, all12 AGENTS firmware builds, actual Plus mode1/CAM mode2, coordination/ownership/diff. No fullsuite/build claim at this checkpoint. The truthful queue marker and preserving uptime on an explicit reserved-sequence frame were added after the targeted run; final exact-source checks still required.
- Gotchas: Earlier development logs `/tmp/T09a-initial.log`, `initial2`, `queue1`, `target2`, `target3`, `target4` capture corrected own compile/SDK macro, stack scratch, signature and scenario setup issues; no submitted independent gate failure. Shared foundation max1536 stack/no-heap checks now pass. One-byte progress heartbeat exposed initial16-slot congestion; fixed64 slots pass that unchanged test. No hardware/secret access/upload, no shared path edited. The existing8192 wire-byte budget now additionally needs fixed active-frame/record metadata/replay scratch storage; firmware RAM results pending. Diagnostic completion means successful socket handoff, not host acknowledgment; reconnect intentionally replays retained records by original boot/event IDs, so consumers can identify duplicates. Optional human radio qualification remains outside this card.
- Branch state: `task/T09a` at `/Users/gbernal/dev/RRV2-T09a`, base main `3388c452366d70c8c3a07d3e23bfc45ad6bf704c`, startup `28f13ec6f55121721acf4cc9743340bcc433c7bb`. This checkpoint commits all owned intended WIP/new tests/notes; no foreign edits. REQ-T09a-1 unresolved. Author will report exact checkpoint SHA and explicitly QUIESCENT after commit/checks, with no remaining author process; no commands after quiescence until assigned resumption.

## Integrator request intake

Quiescent checkpoint e1c2d973f641b09108bbc638a41cd22f27802910 preserved. REQ-T09a-1 awaits the existing contracts maintenance assignment after M10 cleanup. No product acceptance or submitted-gate correction quota used.

## Integrator REQ-T09a-1 routing

Assigned existing contracts T21d M11 with exact two shared fixture/test paths. Preserve original absent/0 final-position assertion, strict integer1 priority-aware exact completion/ACK identity/bytes/correlation/order and full contiguous sequence checks; malformed/unsupported selectors reject. No unfinished queue import into provider, no source-list or protocol change. T09a remains blocked/quiescent until accepted merge and rebase; source audits/full checks still required.

## Integrator REQ-T09a-1 resolution and resumption

Provider resolved at accepted main merge `f1858adf1be860215305c5fddcc2db520ec3f9ef` (T21d M11), independently2251host/all12/ownership4. Exact completion helper retains legacy assertion and strictly validates new-window priority-aware ACK/result identity/bytes/correlation/order/sequence and bounded UTF-8 LOG. Resume retained checkpointe1c2d973f641b09108bbc638a41cd22f27802910 after integrator rebase; no new startup or ownership expansion. Root preliminary source audit found no additional demonstrated blocker, but final tests must include valid explicit reserved sequence+uptime preservation, final declaration behavior and actual RAM accounting. Document strict STATE priority throughput tradeoff without claiming fair delivery across sensor streams. Complete all original acceptance/fullhost/all12/actualPlusmode1/CAMmode2/coordownership/handoff.
