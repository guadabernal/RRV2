# T06b – Add host link and scheduler diagnostics

Status: done | Lane: network | Branch: task/T06b
Depends on: T06a
Original task: 6

Owns (may edit):
- `host/rrv2/transport/**`
- `host/rrv2/registry/**`
- `include/network/fleet_network.h`
- `src/network/fleet_network.cpp`
- `host/tests/network/test_host_diagnostics.py`
- `docs/network/**`
- `docs/plan/tasks/T06b-add-host-link-and-scheduler-diagnostics.md`
- `docs/plan/decisions/T06b/DECISIONS.md`

Reads (context only):
- `host/rrv2/transport/`
- `host/rrv2/registry/`
- `contracts/interfaces/`
- `docs/plan/SOURCE-MAP.md`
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

Goal: Measure per-session packet gaps, ACK latency, byte rates, queue age, and event-loop delay through the diagnostic contract. Correlate simultaneous failures without asserting a hardware root cause.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original server counts packets and sequence gaps but Recorder flush and mapping run on the event loop. STATUS.md records coincident robot drops and host Ethernet address loss.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Provide REQ-T21b-1 generic policy-selection seams using current main types only: optional keyword-only ConnectionServer policy_factory(None preserves dynamically resolved legacy factory), plus six-argument fleetBegin configurePolicy(SessionPolicy&) callback after feature binding and before any startup; old overloads use nullptr, false disables startup. Test independent host factories, native callback/rejection and unchanged defaults. This seam must pass independently before T21b consumes it; no T21b-only method calls or negotiated behavior in this card.
- Add deterministic clock-based tests for gap/latency counters, reconnect epochs, and metric reset behavior.
- Test a stalled peer does not suppress other robots diagnostics.
- Provide a read-only host-interface diagnostic procedure without router reconfiguration.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T06b` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- REQ-T06b-1 | target owner: contracts, via integrator-coordinated existing owner amendment | exact path: `contracts/interfaces/diagnostics.md` | reason: the frozen shared `Event` requires `Identity|BootIdentity`, nonzero robot boot ID and DeviceUs; legacy transport exposes only `LegacyIdentity`, while packet gaps/ACK latency/byte rates/queue age/event-loop delay have no IDs in the frozen 1–17 device metrics. Host diagnostics cannot fabricate device boot/time or silently redefine shared Event/Metric. | proposed interface: add a host-local subsection authorizing separately named immutable `HostEpoch(identity:LegacyIdentity|Identity,generation:U64)` and `HostEvent`/`HostHealth` in `rrv2.transport.diagnostics`; use host `MonoNs` timestamps, explicit monotonically allocated connection generation, and separate measurement-reset epoch. HostHealth contains bounded numeric packet/gap counts, rx/tx bytes and rates, correlated ACK latency/count/unknown-or-lost correlation, pending queue bytes/age/high water, last/max event-loop delay, connected state and reset/start timestamps. HostEvent retains original HostEpoch, increasing connection-scoped event ID, host timestamp, numeric category/reason/source and bounded host-only metric fields; no arbitrary strings, credential/raw-packet data or invented device boot identity. `create_diagnostics(limits)` starts no task/socket; owner lifecycle explicitly starts/stops a loop probe. Permit explicit `host_snapshot(epoch)` / `host_replay(epoch,after_id,limit)` operations with bounded retention/loss, leaving existing shared device Event/Metric/wire serialization unchanged and device-ring delivery with T09a/T21b. A reset clears measurement counters/correlation and advances measurement epoch without erasing old event identity; reconnect allocates a new host connection generation even if wire session repeats. | acceptance: deterministic fake-clock proof of host vs device time, unknown legacy boot, reset/reconnect fencing, bounded loss/retention, stalled writer isolation and complete unchanged policy suite. | dependency impact: no new card/dependency; clarification blocks T06b implementation until main resolution. | resolution: c61cfa44bbbc30faf0f6de800c99ed9439949797 (accepted T04a host-local diagnostics contract).
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Implemented and bound `rrv2.transport.diagnostics` with immutable truthful HostEpoch/HostEvent/HostHealth, explicit connection/reset generations, monotonic host-clock rates, accepted RX/gaps, receipt-time ACK correlation, pending-write bytes/age, bounded retention/loss and one lifecycle-managed scheduler probe. Packet receipt time/epoch are captured before policy/application awaits, but rejected payload/policy frames do not advance metrics; rejected unknown ACKs are separately observable. Reset/reconnect/old write completion fences preserve original epochs. Added generic per-instance optional `policy_factory` and native six-argument startup configurePolicy callback, old overloads/default v1 unchanged, false before identity/radio/socket/OTA startup. Implementation/documentation/decisions commit `b5ff92a45bc7424ef1e31b2eb51095abcf45761a`; 29 new tests include actual transport and actual native callers, fake clocks, budgets, invalid clocks, exhaustion, reset/late ACK/future-write fences, stalled peer isolation, callback rejection/defaults, and partial-start/close failure cleanup.
- Next: Integrator independently reviews/rebases/gates/merges and marks done. T21b can then consume the independently passing generic selection seams to implement actual negotiated policy and runtime options; this card calls no future configure(options) API and advertises no new capability. No author implementation remains. Optional follow-up for the integrator: expose these local host snapshots/replay through the later T09b/T18 read-only client surface; no remote diagnostic endpoint is claimed here. Firmware ring delivery remains already-assigned T09a/T21b.
- Gotchas: `ConnectionServer.diagnostics` and its immutable epoch handles are in-process, owner-loop APIs; constructors and queries start no worker. Limits bound whole-service events/epochs/ACK correlations/write anchors plus conservative Python overhead; `Usage` makes tracking/epoch loss observable. Unknown legacy boot is never invented. Lifetime outgoing sequence high-water fencing deliberately leaves reused/wrapped command sequences uncorrelated until a new connection rather than falsely matching late duplicate ACKs. Queue gauges describe write/drain observations, not socket/ACK backlog or peer receipt. No host time or coincident failure proves physical router/RF cause. Native callback is startup-only, not live reconfiguration. No hardware/radio/motor/upload activity occurred.
- Validation: Isolated Python3.12.13 environment created using `/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv` and `/Users/gbernal/.local/bin/uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt`. Final exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **720 passed,16 warnings,104.20s**. Focused same flags with `host/tests/network/test_host_diagnostics.py`: **29 passed,1.40s**. Existing shared compatibility targets `host/tests/foundation/test_host_transport_extraction.py host/tests/foundation/test_host_policy_binding.py host/tests/foundation/test_native_network_binding.py`: **64 passed,7.33s**, with all existing assertions retained.
- Validation: Confirmed `test ! -e include/robot_local.h`, never read/copied private contents. Ran `pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest` with `RRV2_OTA_PASSWORD=rrv2-build-check-only` and exact AGENTS dummy SSID `rrv2-build-check`, zero32 fleet token and dummy OTA build flags: **all12 SUCCESS,18.236s**, build only. Supplemental transient logs `/tmp/rrv2-t06b-final-pytest.log` and `/tmp/rrv2-t06b-final-build.log`; authoritative results are committed here.
- Validation: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`: **30 passed,33.439s**. `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py`: **PASS67cards/DAG/metadata/acceptance/all21zero-overlap pairs** before this review-status handoff. After review status, only the expected local T06b ROADMAP/card mismatch may occur; integrator must synchronize and rerun. `scripts/agent/check-ownership.sh T06b`: **PASS8owned paths**; `git diff --check` passed. No environmental blocker or waived failing test.
- Validation history: Early native compilation exposed the existing fixture's SessionPolicy alias conflicting with a forward declaration; fixed the owned network header to include the existing protocol header, without editing shared fixtures. Test setup initially used a short STOP body, corrected to the existing COMMAND_DATA format. The native wrapper initially renamed main and lost its implicit return; corrected the owned test's temporary harness to import only the existing helper portion. All subsequent focused/full checks pass. Earlier full719tests/all12builds passed before the final listener-address failure test/scope correction; final720/all12 evidence above supersedes it.
- Branch state: `task/T06b`, `/Users/gbernal/dev/RRV2-T06b`; initial base `b894515893133e1350ec36b8b64446e540e77116`, current integrator-rebased base main `cd4c4510fe1c2bc7a663580983d3ebdab6899fb6`; last implementation `b5ff92a45bc7424ef1e31b2eb51095abcf45761a`. This handoff commit contains final review/evidence. All intended files committed; no dirty/untracked intended files, no running check sessions. REQ-T06b-1 resolved on main `c61cfa44bbbc30faf0f6de800c99ed9439949797`; REQ-T21b-1 provider scope authorized by main `cd4c4510fe1c2bc7a663580983d3ebdab6899fb6` and implemented here for the integrator to resolve on merge. No unresolved author request. Explicitly QUIESCENT for integration.

## Integrator acceptance

- Accepted source `0762535a185ff93da8e2bceb1a5f82cffc1307fe`; tested main `533273885357acc1cc16e0dbdd428f31d097379d`; merge `8a99a48e133a320b4dc53edb0e3a33a9af69dc9a`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T06b.json`. Physical evidence remains pending where applicable.
