# T02k – Bind host session policy adapters

Status: done | Lane: foundation | Branch: task/T02k
Depends on: T02j
Original task: 2

Owns (may edit):
- `host/rrv2/protocol/session.py`
- `host/rrv2/protocol/features.py`
- `host/rrv2/protocol/__init__.py`
- `host/rrv2/transport/server.py`
- `host/rrv2/registry/sessions.py`
- `host/rrv2/runtime/**`
- `host/rrv2/control/mission.py`
- `host/rrv2/estimation/state.py`
- `host/rrv2/mapping/state.py`
- `host/rrv2/navigation/service.py`
- `host/tests/foundation/**`
- `docs/plan/SOURCE-MAP.md`
- `docs/plan/tasks/T02k-bind-host-session-policy-adapters.md`
- `docs/plan/decisions/T02k/DECISIONS.md`

Reads (context only):
- `docs/plan/ROADMAP.md`
- `docs/plan/DECISIONS.md`
- `docs/plan/INTEGRATION.md`
- `docs/plan/BOUNDARIES.md`
- `docs/plan/SOURCE-MAP.md`
- `contracts/interfaces/gate-adapters.md`
- `contracts/interfaces/types.md`
- `contracts/interfaces/sensors.md`
- `contracts/interfaces/estimation.md`
- `contracts/interfaces/diagnostics.md`
- `contracts/protocol/fleet-v2.md`

Must not edit:
- AGENTS.md
- docs/plan/ROADMAP.md
- docs/plan/DECISIONS.md
- docs/plan/INTEGRATION.md
- scripts/agent/**
- .codex/**
- contracts/**
- include/robot_local.h
- configs/fleet.local.json
- Other task cards/inboxes and any paths outside Owns. Request amendments before outside edits.

Goal: Route host framing and lifecycle effects through the protocol-owned per-session policy and bind typed feature routing to the explicit domain owners. The default preserves v1 bytes, validation, timing and side effects; T21b later implements negotiation entirely inside its protocol ownership.

Baseline findings (source references frozen at accepted T02i `a13a7d3b2a38ad62d6e3f9a36b1ea2c7ae41ec72`; historical baseline `c40581c`):
- host/rrv2/protocol/types.py:1 contains Revision/Result/JSON only; no native types.h exists. gate-adapters.md requires common typed request/event/sample records, so private domain substitutes would conflict.
- host/rrv2/transport/server.py:57 directly encodes Packet and accept uses legacy read_packet; runtime/control split controller start and WELCOME ACK CONFIG/resume effects. T21b does not own these callers.
- src/network/fleet_network.cpp:23 fixes RX to76bytes; receive:86 accepts only v1 command lengths37/39/50. TX is8192bytes with retained partial-write offset. These defaults are compatibility obligations, not proposed fixes.
- REQ-T02j-1/2 found a 900–1400-line combined implementation. Split vocabulary, host executor and native executor serially; every original criterion remains required before T02g.

Acceptance criteria:
- Implement Python create_policy(credentials) and default SessionPolicy against gate-adapters.md, using T02j shared records. Bind begin/received/tick/close, selected header/decode/encode and bounded ordered dispositions in the actual host transport/runtime. Preserve v1 read2s/1s, drain200ms, close300ms, identity/replay checks, authentication and existing successful dispatch ordering.
- Keep credential callbacks private; authenticate before registry replacement, protocol transition or start/resume. Sealed send frames never reach exposed contexts, subscriptions, exceptions or recordings. Add explicit defer/resume of controller creation and WELCOME-ACK CONFIG/sensor/exploration effects, with inert legacy defaults.
- Bind typed received events to control, estimator, mapper, navigation and bounded health subscribers/recorder through their specified narrow callbacks. STATE estimate goes to mapping with the same sample; ToF gets a detached estimate or None. Outbound typed requests/completions use protocol encoding and captured-session fencing; no sockets or broad Session cross domain boundaries.
- Use real transport/runtime fake-policy tests for bounded sends/drain barriers, deferred start/ACK, explicit selected version, failed action stop/close before any later resume, close cleanup, fragmented/coalesced/truncated/oversize frames, wrong identity/session and stale asynchronous completions. Rejected authentication reaches no feature owner; config/authority/reservation reaches exactly one correct owner.
- Prove T21b can implement host negotiation inside its existing protocol Owns without a mandatory transport/runtime patch. Keep default v1 bytes/timeouts/behavior and extraction characterizations unchanged; new handlers return unsupported/None until their behavior cards. Never accept an unreachable adapter or silently weaken existing tests.
- Update SOURCE-MAP and complete handoff/decision notes. Run exact full host pytest and all twelve firmware builds in AGENTS.md; `scripts/agent/check-ownership.sh T02k` must pass. Record meaningful new tests and request resolution SHAs; no physical validation claims.

Tags: extraction no-behavior-change foundation-scaffolding

Session boundary:
- One serial foundation worker/card/worktree at a time. No parallel lanes before T02g. Approximately600 production changed lines/1200 relevant source lines are split triggers, excluding mechanical moves/fixtures. Stop affected work with a concrete request if more scope or outside paths are required.

## Blocked / Requests

- None outstanding. Implementation stayed within the authoritative Owns list at base main `12c9d006e2e55cf11b92ebb39bba30ceddf0040e`; no new request or resolution SHA was needed. The earlier T02j split and prerequisite vocabulary were already accepted on main before assignment.

## Handoff Notes

- Done: Implemented protocol-owned create_policy/Credentials/ProtocolContext with inert v1 defaults and the real selected framing/action executor. Bound begin/received/tick/close, bounded sends/drain barriers, authentication before admission/transitions, boot/session/replay checks, deferred controller/WELCOME/CONFIG effects, typed control/estimator/mapper/navigation/health routing, private credential sealing, and captured-session outbound typed request/completion callbacks. Updated SOURCE-MAP and T02k-D1–D4. No Session dataclass or default clock changes; no new v2/authority/config behavior enabled.
- Done: Added 29 meaningful real-transport/runtime fake-policy tests, including full stopped WELCOME → STOP/ACK → offer → selected v2 → single resume, unchanged legacy effects, partial/coalesced/malformed frames, pending-read ticks/deadline cleanup, immutable config/estimate/sample routing, correlated authority health, wrong identities/authentication, bounded owner replies, failed actions, and stale completion after both asynchronous encoding stages. Existing transport characterization changed only its read-injection target and input Packet→Frame adapter; every deadline/order/state assertion remains unchanged.
- Done: Created isolated Python 3.12.13 `host/.venv` via `/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv`; installed current declared requirements with `uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt`. Final exact command `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **438 passed, 16 warnings in 84.71 s**. Focused policy/transport/lifecycle run: **63 passed**; final full run includes all latest edits.
- Done: Confirmed `include/robot_local.h` absent without reading private files. With the exact AGENTS dummy RRV2_OTA_PASSWORD and PLATFORMIO_BUILD_FLAGS, each `pio run -e <environment>` passed: rrv2, rrv2_wt901, rrv2_cam, rrv2_cam_nocam, rrv2_ota, rrv2_wt901_ota, rrv2_cam_ota, rrv2_cam_nocam_ota, bringup, conntest, tofinit, camtest. Build logs are `/tmp/T02k-<environment>.log`; no upload or physical hardware action occurred.
- Done: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`: **23 passed**. `scripts/agent/check-ownership.sh T02k` and `git diff --check` passed. Task-local `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py` reports the expected **ROADMAP/card metadata mismatch: T02k** because the branch card is ahead of the frozen base ROADMAP; the integrator must run the validator on its synchronized tree. This was not marked passed or changed outside ownership.
- Next: Integrator independently review, rebase onto current main, rerun the exact full host suite/all twelve firmware builds/ownership and synchronized plan checks, then merge if accepted. T02l remains a separate assigned serial foundation card; this author does not start it or merge main.
- Gotchas: Default policy remains v1 and typed owner defaults return unsupported/None. Negotiation fakes are seam proofs, not active negotiation. Deferred WELCOME keeps ordinary readiness false; private handshake evidence allows STATE to supply stopped context, and motion preflight remains gated. Policy encode observes all outgoing templates to retain sequence state and may translate or safely reject them after future selection. Health retains robot/boot/session and optional source clocks. Python values are deeply immutable; native lifetime binding remains T02l. No physical calibration, radio, stopping-distance, thermal or fleet validation is claimed.
- Branch state: `/Users/gbernal/dev/RRV2-T02k`, `task/T02k`, base main `12c9d006e2e55cf11b92ebb39bba30ceddf0040e`. Last implementation commit **`9b433d30c0e2a76badf2efe5b3c688b54f199fb4`**; this review/handoff is the following commit. All intended changes committed; no dirty/untracked intended files remain after the handoff commit (isolated `.venv`/PlatformIO generated outputs are ignored). Author is **QUIESCENT** for integrator review/rebase/merge.

## Integrator acceptance

- Accepted source commit: `2fbd496b10e3027ea363327adda44892a317dde8`; tested against main `379339a75efef9a4fee6a566eb18a6d541cffab9`; merge `a9f6b9000533a2388088fbe998e78f8dc14e48a1`.
- Author quiesced; integrator reviewed scope/acceptance and rebased before independent testing. Full host suite and all twelve firmware environments passed (commands in AGENTS.md); ownership check passed and worktree was clean.
- Integration gate detail: `docs/plan/integration/T02k.json`. Physical outcomes remain pending where tagged human-in-loop.
- Next: task complete; successor eligibility is recorded in ROADMAP.

- Review evidence: independently confirmed 438 host tests/16 warnings, all12 builds, 23 coordination tests and synchronized 66-card validator. Reviewed actual policy execution, authentication, held ACK ordering, source identity, typed owner routing and last-await session fencing. An additional malformed-outbound-result spot check returned FAILED and closed the writer. No failed submitted-review cycle or unresolved request.
