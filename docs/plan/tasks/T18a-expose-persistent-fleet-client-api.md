# T18a – Expose persistent fleet client API

Status: ready | Lane: control | Branch: task/T18a
Depends on: T11c
Original task: 18

Owns (may edit):
- `host/rrv2/api/**`
- `host/rrv2/control/**`
- `host/tests/control/test_client_api.py`
- `docs/control/**`
- `docs/plan/tasks/T18a-expose-persistent-fleet-client-api.md`
- `docs/plan/decisions/T18a/DECISIONS.md`

Reads (context only):
- `contracts/interfaces/`
- `host/rrv2/api/`
- `host/rrv2/transport/`
- `host/rrv2/control/`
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

Goal: Expose robot discovery, acquisition demand, manual ownership, mission commands, and subscriptions through the fleet service. Keep the API independent of any GUI lifecycle and use the declared authentication/bind policy.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original GUI starts a server thread and web implements a small raw HTTP parser; bench tools bind the fleet port themselves. A second robot connection would interfere with data collection.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Test authenticated loopback clients, malformed requests, ownership conflicts, client disconnect, and service persistence without a GUI.
- Bound request sizes/queues and ensure API calls never own robot sockets directly.
- Use standard dependency approved through contracts if needed; request rather than edit packaging files.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T18a` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T18a-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: `task/T18a` not created at setup. On start record base main SHA; on handoff record last implementation commit, clean/dirty status, tests/builds, and pending requests. The handoff commit itself cannot contain its own SHA; use `git rev-parse HEAD` after committing when reporting it.

## Integrator preflight for actual persistent clients

Read-only worker06 audit (no implementation/tests): existing create_runtime_service(RuntimePorts) start/reverse-close lifecycle supports one persistent headless endpoint independently of GUI/client connections; no additional generic lifecycle hook is needed. Two concrete provider needs remain: bounded detached actual robot summary with negotiated identity/boot, readiness and committed Revision (current ClientAPI/FleetServer.snapshot omits these), and Q006 retained diagnostic epoch inventory/snapshot/replay/usage/loss through public bounded reads. Registry first-admission events cannot reliably reconstruct actual later identity. Request exact runtime/server.py + runtime/services.py binding, a bounded public inventory in transport/diagnostics.py, and clients/gate-adapters/diagnostics contract/provider tests through existing contracts ownership; API client.py integration is T18a-owned unless explicitly serialized. No Session or private diagnostic _states leakage. Test replacement/retirement, eviction, redaction and closed service.

Q009 existing MissionControl.service_command already routes begin/status/abort but accepts only action and selects an existing candidate. T18a owns validated caller-supplied canonical candidate/hash admission to configure; no extra runtime mutation hook is presently demonstrated. Endpoint/authentication configuration may remain API-owned; launcher flags are optional. Protocol/dependency selection still requires evidence and exact request if actual packaging changes become necessary. Read current provider resolutions before implementation; this audit grants no outside edits.

Q018 assigned existing T21d M19: exact optional api/client.py RuntimePorts fields, runtime binding and public diagnostic inventory, contracts/provider tests. No endpoint or mutation implementation. Read accepted resolution SHA before consuming; T18a still waits T11c, and this request grants no outside edits.

## Teleop delivery preflight — owned implementation direction

Accepted M19 public reads and existing `create_runtime_service(RuntimePorts)` lifecycle suffice; API-owned opt-in environment configuration may activate a loopback authenticated endpoint while default remains inert. M21 supplies only explicit headless v2 selection. No runtime import or second robot socket is permitted. Use bounded endpoint/client/subscriptions and reserved command/config replies; at most8 subscriptions per client and16 robot summaries.

Actual `MissionControl.service_command` authority payloads use owner/epoch and integer wheel counts/sec. API must allocate server-owned client/authority/demand identities, never trust a caller-supplied owner ID. Convert public velocity from actual active canonical geometry/limits, not raw PWM or guessed calibration. Add owned control-bound capture/token fencing for current identity/control generation, especially delayed disconnect cleanup after same-wire-identity replacement. Client heartbeat/disconnect stops/releases only its captured grant and removes only its own sensor demand; native short lease remains authoritative.

Q009 caller-supplied configure fits owned control/API: bounded canonical bytes, exact SHA256/canonical representation, robot identity/schema through ConfigSnapshot with candidate epoch0 and validated readiness. Actual native transaction ceiling4608bytes; an admission ticket is not completion. Wait actual durable RESULT plus matching STATE and successful active publication. Test NACK, timeout/retry, stale tickets and same-identity replacement, not merely mocked ACK.

Required loopback tests: auth/malformed/oversized messages; two-client conflicts/takeover; heartbeat/disconnect; stale cleanup/current ownership; bounded slow subscriptions; endpoint persists independently of GUI using exactly the existing robot connection; actual negotiated configure and manual flow. Keep Q006 diagnostic inventory/replay bounded/redacted and original epoch/loss intact.

Current `service_command(reset)` returns an Authority.begin_reset barrier; the captured runtime reset callback still rejects active config without a proof path. Do not advertise completed map/origin reset from a barrier. Keep unavailable operation explicit; user deferred mapping/navigation, so this is not permission for a reset integration expansion. No new outside-path requirement demonstrated beyond accepted M19 and pending M21.

## Headless launch provider accepted

T21d M21 merge `0f9165c622a9a81ca0e81ee885904f423a219418` exposes `rrv2-fleet --headless --protocol require-v2` (or prefer-v2), supported783/required0, no automatic configure/grant/motion. Root3145/all12/ownership5. Use actual accepted CLI; persistent API still owned here, after T11c.
