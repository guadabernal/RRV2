# T02m – Bind firmware network and feature policy callers

Status: done | Lane: foundation | Branch: task/T02m
Depends on: T02l
Original task: 2

Owns (may edit):
- `include/protocol/session.h`
- `include/protocol/features.h`
- `src/network/fleet_network.cpp`
- `include/network/fleet_network.h`
- `src/app/runtime.cpp`
- `include/control/service.h`
- `src/control/service.cpp`
- `include/navigation/service.h`
- `src/navigation/service.cpp`
- `include/sensors/service.h`
- `src/sensors/service.cpp`
- `host/tests/foundation/**`
- `docs/plan/SOURCE-MAP.md`
- `docs/plan/tasks/T02m-bind-firmware-network-and-feature-policy-callers.md`
- `docs/plan/decisions/T02m/DECISIONS.md`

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

Goal: Route firmware framing, queue formation and ordered lifecycle effects through a protocol-owned session policy and bind application feature/sample callbacks. Defaults preserve v1 CommandGuard, bytes, receive capacity, timing and motor effects; T21b later activates negotiated behavior.

Baseline findings (source references frozen at accepted T02i `a13a7d3b2a38ad62d6e3f9a36b1ea2c7ae41ec72`; historical baseline `c40581c`):
- host/rrv2/protocol/types.py:1 contains Revision/Result/JSON only; no native types.h exists. gate-adapters.md requires common typed request/event/sample records, so private domain substitutes would conflict.
- host/rrv2/transport/server.py:57 directly encodes Packet and accept uses legacy read_packet; runtime/control split controller start and WELCOME ACK CONFIG/resume effects. T21b does not own these callers.
- src/network/fleet_network.cpp:23 fixes RX to76bytes; receive:86 accepts only v1 command lengths37/39/50. TX is8192bytes with retained partial-write offset. These defaults are compatibility obligations, not proposed fixes.
- REQ-T02j-1/2 found a 900–1400-line combined implementation. Split vocabulary, host executor and native executor serially; every original criterion remains required before T02g.

Acceptance criteria:
- Use T02l header-only SessionPolicy/CredentialHooks and bounded owned actions; refine only the existing policy seam if required by real callers. Bind begin/receive/tick/close and selected capacity/header/decode/encode into real firmware network code. Default v1 receive capacity remains76bytes, TX8192bytes, command lengths37/39/50 and all CommandGuard/token/replay results remain unchanged.
- Copy borrowed frame/event/payload backing content into bounded owned storage before deferral, producer reuse or drain barriers; test poisoned/reused producer storage after admission. Execute actions in order across native partial writes: sends must drain before version switch/resume, failure stops/closes and suppresses later actions. Policy state—not an untrusted byte—selects parser version and bounded capacity. Preserve existing coalescing, queue overflow/drop rules, retry/read/control deadlines, ACK ordering and motor callbacks.
- Add optional application-lifetime FeatureHooks binding while retaining existing fleetBegin compatibility. Config/authority/motion reach only control, reservations only navigation. Bind readRevision/captureState/sampleStamp and outbound typed completions to the protocol owner; defaults unsupported/false preserve v1 effects. No fabricated sample stamp: metadata lookup is for the exact emitted acquisition and absent metadata cannot masquerade as valid v2.
- Use real native network/application caller tests with fake policies/services and SDK to verify dispatch reachability, rejected authentication reaches no owner, identity/session fences, ordered partial-write barriers and teardown, explicit parser selection, fragmented/coalesced/truncated/oversize input and coherent sample metadata. Preserve all existing extraction characterizations and use allocation/stack budget assertions for bounded callback storage.
- Keep secret-bearing auth/seal frames private and expose only typed redacted contexts/events. Prove T21b can later implement native selection/negotiation within its existing protocol Owns; no v2 advertisement, config transaction persistence, authority behavior or algorithm activation in this card.
- Update SOURCE-MAP and complete handoff/decision notes. Run exact full host pytest and all twelve firmware builds in AGENTS.md; `scripts/agent/check-ownership.sh T02m` must pass. Record meaningful new tests and request resolution SHAs; no physical validation claims.

Tags: extraction no-behavior-change foundation-scaffolding

Session boundary:
- One serial foundation worker/card/worktree at a time. No parallel lanes before T02g. Approximately600 production changed lines/1200 relevant source lines are split triggers, excluding mechanical moves/fixtures. Stop affected work with a concrete request if more scope or outside paths are required.

## Blocked / Requests

- Created by REQ-T02l-1 serial split. All original native caller acceptance remains here; policy/storage prerequisite is T02l. No unresolved request at creation.

## Handoff Notes

- Done: Bound actual firmware SessionPolicy begin/receive/tick/close, selected framing/encoding and ordered actions. Default RX admission remains76/TX8192 with original Guard/token/replay STOP/error ACK behavior, coalescing/drop rules and callback arguments. Static owned actions survive producer reuse and drain barriers; failures stop/close and clear retained data. One network-assigned sequence stream covers policy sends, measurements/completions and legacy ACK/log frames.
- Done: Added inert control service plus navigation/sensor feature seams and actual runtime binding, preserving the original four-callback fleetBegin ABI. Config/authority/motion route only to control; reservations to navigation. Revision/config/coherent STATE/exact ToF+IMU stamp callbacks and typed completion emission are reachable. Missing metadata is never fabricated. Outbound completion checks robot/boot/session; local boot identity persists across reconnects independently of wire version.
- Done: Explicit disposition mode preserves the default2000ms WELCOME timeout while permitting future policy-owned bounded negotiation deadlines. Tick executes during pending writes without allowing an empty tick to resume work across a barrier. Motor/config/typed-control callbacks invalidate stale stopped evidence. No negotiation, configuration persistence, authority algorithm, acquisition metadata or physical behavior is activated by defaults.
- Tests: Created isolated Python3.12.13 environment with `/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv` and installed declared requirements using `/Users/gbernal/.local/bin/uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt`.
- Tests: Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` on final implementation: **467 passed,16 warnings in89.54s**. Includes22 new real-network scenarios/checks with real default and replacement header policies, ASan/UBSan, static object/stack budgets and allocator-symbol checks; existing extraction assertions are retained. Earlier native instrumentation caught and fixed a completion stack temporary and callback-name shadowing before submission.
- Tests: Confirmed `test ! -e include/robot_local.h` succeeds; no private header or fleet configuration read/copied. Exported exactly the AGENTS non-operational `RRV2_OTA_PASSWORD` and `PLATFORMIO_BUILD_FLAGS`, then ran `pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest`: **all12 succeeded**, final rerun29.841s. Build only; no upload or physical operation.
- Checks: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`: **23 passed**. `scripts/agent/check-ownership.sh T02m`: **PASS,16 changed paths within main Owns**, basec53aab3. `git diff --check` and committed implementation diff check pass. `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py` reports the expected **ROADMAP/card metadata mismatch:T02m** because this branch-local card is ahead of its inherited ROADMAP; not reported as passed and ROADMAP was not edited.
- Decisions/source map: T02m-D1–D4 are appended to the task inbox; SOURCE-MAP records implemented native callers, ownership and software-only evidence.
- Requests: None outstanding. T02l prerequisite/resolution is already on base main; no ownership/acceptance/dependency amendment was needed.
- Correction checks: On rebased main `6512cf8`, `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py` now **passes:67 cards, zero concurrent ownership overlaps**; `scripts/agent/check-ownership.sh T02m` **passes:16 owned paths**; `git diff --check` passes. No builds repeated for this metadata-only correction; integrator independent gate remains authoritative.
- Gotchas: Defaults remain inert and preserve legacy behavior; simulation/builds do not validate physical outcomes. Review correction1 fixes required handoff labels only. The original local validator mismatch was superseded after the integrator synchronized ROADMAP and rebased this branch; the missing literal handoff labels caused the subsequent incomplete-card failure and are corrected here. No implementation or build changes accompany this correction.
- Branch state: Worktree `/Users/gbernal/dev/RRV2-T02m`, branch `task/T02m`; original base main `c53aab35bcc8b2427a70ae3088648c4b25775e79`; integrator-rebased base main `6512cf86db7390db7da751bc914880707574df8a`; rebased startup `7a3bdb5`; rebased last implementation commit `df30f5ac1f36ca053665597603a8314ae6a363f9`; preceding handoff `1f77bcb`. This metadata correction follows that handoff. All intended changes committed on submission; no dirty or untracked intended files. Ignored `.pio`/`host/.venv` remain worktree-local build/test outputs.
- Next: **QUIESCENT after submission**. Integrator independently reviews, rebases onto current main, reruns full tests/all12 builds/ownership, merges, and alone marks done/cleans the lane. Worker does not merge/push/reset main or edit another worktree. No physical calibration, radio/thermal, stopping-distance or multi-robot validation is claimed.

## Integrator acceptance

- Accepted source commit: `b2da376e0ef211670ceb268f0fd937160d24ec9a`; tested against main `6512cf86db7390db7da751bc914880707574df8a`; merge `aa8380a5b70464acbbeb250c2d9ad3d600ff1c56`.
- Author quiesced; integrator reviewed scope/acceptance and rebased before independent testing. Full host suite and all twelve firmware environments passed (commands in AGENTS.md); ownership check passed and worktree was clean.
- Integration gate detail: `docs/plan/integration/T02m.json`. Physical outcomes remain pending where tagged human-in-loop.
- Next: task complete; successor eligibility is recorded in ROADMAP.
- Independent final regression: 467 passed,16 warnings in89.62s; all12 firmware environments and ownership passed. Reviewed actual SDK-fake caller tests, legacy error ACK/sequence behavior, owned storage, deadline reachability and session-fenced completion.
- Review correction1: required Gotchas/Branch state handoff labels were missing; author corrected only card metadata at b2da376. Synchronized validator now passes. No implementation correction was required after submitted review.
