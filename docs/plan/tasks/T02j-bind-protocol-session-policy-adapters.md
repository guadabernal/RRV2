# T02j – Define bounded protocol feature vocabulary

Status: blocked | Lane: foundation | Branch: task/T02j
Depends on: T02i
Original task: 2

Owns (may edit):
- `host/rrv2/protocol/types.py`
- `host/rrv2/protocol/features.py`
- `include/protocol/types.h`
- `include/protocol/features.h`
- `contracts/interfaces/types.md`
- `host/tests/foundation/**`
- `docs/plan/SOURCE-MAP.md`
- `docs/plan/tasks/T02j-bind-protocol-session-policy-adapters.md`
- `docs/plan/decisions/T02j/DECISIONS.md`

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
- contracts/** except contracts/interfaces/types.md for namespace mapping only; no semantic redesign.
- include/robot_local.h
- configs/fleet.local.json
- Other task cards/inboxes and any paths outside Owns. Request amendments before outside edits.

Goal: Define the shared bounded values and callback vocabulary required by the T21a protocol policy contract in Python and C++. This is inert type scaffolding only; real host and firmware caller binding belongs to T02k and T02l, and live negotiation remains T21b.

Baseline findings (source references frozen at accepted T02i `a13a7d3b2a38ad62d6e3f9a36b1ea2c7ae41ec72`; historical baseline `c40581c`):
- host/rrv2/protocol/types.py:1 contains Revision/Result/JSON only; no native types.h exists. gate-adapters.md requires common typed request/event/sample records, so private domain substitutes would conflict.
- host/rrv2/transport/server.py:57 directly encodes Packet and accept uses legacy read_packet; runtime/control split controller start and WELCOME ACK CONFIG/resume effects. T21b does not own these callers.
- src/network/fleet_network.cpp:23 fixes RX to76bytes; receive:86 accepts only v1 command lengths37/39/50. TX is8192bytes with retained partial-write offset. These defaults are compatibility obligations, not proposed fixes.
- REQ-T02j-1/2 found a 900–1400-line combined implementation. Split vocabulary, host executor and native executor serially; every original criterion remains required before T02g.

Acceptance criteria:
- Implement shared Identity/LegacyIdentity, Revision/Result, Stamp, Pose2, Velocity and Submit primitives in the canonical protocol types modules; reuse existing Python Revision/Result identity. Define only the required closed FeatureRequest/FeatureEvent records, Sample/Estimate, SampleStamp/StateSample, FeatureHooks and bounded reply/disposition values from gate-adapters.md. Document exact namespaces in types.md without redesigning semantic contracts.
- Use immutable detached Python records with strict scalar domains (bool excluded for integers), finite numeric data, closed tags, subtype-unused fields, identity/revision checks and documented payload/string/collection limits. Native equivalents use explicit lengths and caller-owned fixed storage/borrowed call-lifetime views; no dynamic allocation, hidden large stack arrays or socket/runtime/GUI dependency.
- Enforce max8 reply/actions and4096 combined encoded-byte budgets without claiming queue admission means active/persisted. Test overflow/invalid union/oversize/cycle or nonfinite inputs and failed publication leaves outputs unchanged. Borrowed native data may not outlive its callback; async callers must copy within their own budgets.
- Include STATE in Sample.kind per the approved sensors.md clarification: sensor_id0 in the state stream namespace and exact legacy STATE payload under the common stamp. Test state/tof/imu identity and metadata without inventing acquisition IDs, timestamps, calibration or readiness.
- Add Python and separately compiled native tests for shared vocabulary bounds, immutable detachment, consistent identity/revision use, fixed-capacity failure and allocation-free native values. Do not implement parser selection, network/domain wiring, negotiation, authority, config persistence or future algorithms. Declaration-only work is sufficient only for this vocabulary card, never for T02k/T02l or the gate.
- Update SOURCE-MAP and complete handoff/decision notes. Run exact full host pytest and all twelve firmware builds in AGENTS.md; `scripts/agent/check-ownership.sh T02j` must pass. Record meaningful new tests and request resolution SHAs; no physical validation claims.

Tags: extraction no-behavior-change foundation-scaffolding

Session boundary:
- One serial foundation worker/card/worktree at a time. No parallel lanes before T02g. Approximately600 production changed lines/1200 relevant source lines are split triggers, excluding mechanical moves/fixtures. Stop affected work with a concrete request if more scope or outside paths are required.

## Blocked / Requests

- REQ-T02j-1 (2026-09-30, unresolved): Target owner: integrator for a narrow serial foundation ownership/contract amendment, then designated foundation worker. Grant `host/rrv2/protocol/types.py` and new `include/protocol/types.h` for common `Identity`, `LegacyIdentity`, `Stamp`, `Pose2`, `Velocity`, `Submit`, and the required shared `Revision`/`Result` primitives; keep feature requests/events, `Sample`, `Estimate`, `SampleStamp`, `StateSample`, and `FeatureHooks` in the already-owned protocol feature files unless the integrator specifies another canonical namespace. Reason: Python types.py currently implements only Revision/Result/JSON, the C++ types header does not exist, and the new callbacks require these shared values in both languages. Defining private owner copies or incompatible identity types would violate the frozen cross-lane contract. Integrator-owned clarification paths: `contracts/interfaces/types.md` (canonical namespace mapping) and `contracts/interfaces/sensors.md` (Sample.kind currently says tof|imu, while gate-adapters.md explicitly requires STATE samples and estimator-to-mapper routing). Proposed clarification: Sample.kind permits state|tof|imu; STATE uses sensor_id=0 in its own stream namespace and exact legacy STATE payload under the common stamp. This adds no live wire behavior. Acceptance: immutable/range-bounded Python records and allocation-free borrowed/fixed-capacity native equivalents; no secrets; shared identity/revision types used consistently; malformed/oversize/union/buffer tests, native compilation and full regression/build checks. Dependency impact: prerequisite for both host and firmware policy bindings and T02g; no post-gate lane may start. Resume only after main amendment and recorded resolution SHA.
- REQ-T02j-2 (2026-09-30, unresolved): Target owner: integrator. Split the current card into three serial foundation mechanisms before implementation. Exact coordination targets: this card, new `docs/plan/tasks/T02k-bind-host-session-policy-adapters.md`, new `docs/plan/tasks/T02l-bind-firmware-session-policy-adapters.md`, their decision inboxes, `docs/plan/ROADMAP.md`, `docs/plan/tasks/T02g-seal-phase-0-boundaries-and-verify-compatibility.md`, and serial allocation text in `contracts/interfaces/gate-adapters.md`; integrator alone updates these paths. Proposed allocation: (1) T02j shared two-language vocabulary, validated bounded FeatureHooks/reply/disposition records and inert owner adapters where useful, with no network activation; (2) T02k Python session policy, real transport/runtime ordered execution, deferred start/ACK effects, owner routing and asynchronous completion fencing; (3) T02l C++ session policy, real native receive/queue/partial-write barrier execution, application feature binding and exact-sample metadata seam. Suggested production ownership for T02k: `host/rrv2/protocol/session.py`, `host/rrv2/protocol/features.py`, `host/rrv2/protocol/__init__.py`, `host/rrv2/transport/server.py`, `host/rrv2/registry/sessions.py`, `host/rrv2/runtime/**`, `host/rrv2/control/mission.py`, `host/rrv2/estimation/state.py`, `host/rrv2/mapping/state.py`, `host/rrv2/navigation/service.py`. Suggested T02l production ownership: `include/protocol/session.h`, `include/protocol/features.h`, `src/network/fleet_network.cpp`, `include/network/fleet_network.h`, `src/app/runtime.cpp`, `include/control/service.h`, `src/control/service.cpp`, `include/navigation/service.h`, `src/navigation/service.cpp`, `include/sensors/service.h`, `src/sensors/service.cpp`. Each card also needs foundation tests, its card/inbox and SOURCE-MAP. Reason: the present card requires two languages' closed typed unions plus two independent ordered executors; native RX capacity is currently 76 bytes and TX continuation must survive partial writes, while host WELCOME/controller creation and ACK-triggered CONFIG/resume are split across runtime/control. The combined implementation is estimated at 900–1400 production changed lines excluding tests, beyond the approximately 600-line trigger. Acceptance remains cumulative and undiluted: every original criterion is allocated to a named card; T02k/T02l prove real caller reachability with injected fakes, malformed/fragmented/coalesced inputs, exact default timing/bytes, deferral/drain/switch ordering, fail-stop and teardown; no declaration-only claim completes those bindings. Every implementation submission runs full host regression/all twelve builds/ownership. Dependency impact: `T02i -> T02j -> T02k -> T02l -> T02g`, with no early lane release. This is a proposal only; no metadata/allowlist/dependency change has been made by the task author.

## Handoff Notes

- Done: Read the assignment, roadmap, canonical decisions/integration/boundaries/source map and gate adapter/type/wire contracts; inspected actual host transport/runtime, registry, native network and shared codec/type surfaces. Stopped before production edits because of missing shared types ownership and concrete sizing. Recorded REQ-T02j-1/2 and a task-local decision proposal. `scripts/agent/check-ownership.sh T02j` passed (two owned coordination paths); `git diff --check` passed; `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'` passed all 23 tests. Plan validator belongs on the integrator's synchronized tree; branch-local blocked status intentionally differs from ROADMAP. No implementation tests/builds are claimed.
- Next: Integrator resolves/amends the serial plan on main, rebases this existing task branch while the author is quiescent, and supplies resolution SHAs and narrowed assignment. Author then records provenance, resumes in this same worktree, creates an isolated Python 3.12 environment with declared requirements, and implements only the amended card. Do not create another T02j worktree/start lease.
- Gotchas: Default v1 CommandGuard, 76-byte native receive capacity, 8192-byte TX queue, native partial writes, legacy deadlines, controller and ACK effects must remain identical. Future typed Sample STATE is required by gate-adapters.md but absent from sensors.md's kind union; resolve before encoding a private interpretation. Default stamp lookup stays absent rather than manufacturing latest/time metadata. Slow completion must fence the captured session; secret-bearing frames remain private transient data. No hardware was operated or validated. Host pytest and all twelve builds were not run because implementation is blocked before source changes; this is not a review submission.
- Branch state: Base main `2ad1487b8d93726b9ffabcfbbad1f53bebec4a91`; assigned `task/T02j` at `/Users/gbernal/dev/RRV2-T02j`; startup commit `deaeee1764eccb024417af186bbf460928e3f5de`. Last implementation commit: none. Only intended changes are this card and `docs/plan/decisions/T02j/DECISIONS.md`; they are committed as the request handoff. No dirty/untracked source, environments or generated artifacts. Both requests unresolved; author will report exact request commit and QUIESCENT to the integrator.
