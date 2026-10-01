# T08a – Implement firmware reconnect state machines

Status: done | Lane: network | Branch: task/T08a
Depends on: T07b
Original task: 8

Owns (may edit):
- `src/network/**`
- `include/network/**`
- `host/tests/network/test_reconnect_policy.py`
- `host/tests/network/reconnect_harness.cpp`
- `host/tests/network/diagnostics_harness.cpp`
- `host/tests/network/liveness_harness.cpp`
- `host/tests/network/test_host_heartbeat_native.py`
- `docs/plan/tasks/T08a-implement-firmware-reconnect-state-machines.md`
- `docs/plan/decisions/T08a/DECISIONS.md`

Reads (context only):
- `src/network/`
- `contracts/protocol/`
- `contracts/interfaces/`
- `docs/plan/DECISIONS.md`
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

Goal: Separate Wi-Fi and TCP retry ownership with capped exponential backoff and jitter. Publish boot identity independently of reconnect session identity.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original disconnect uses a fixed 2 s retry; WiFi.setAutoReconnect(true) delegates radio retries. TCP failure already avoids explicit Wi-Fi teardown and that separation must remain.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add seeded retry tests for distribution, cap/reset, AP missing, IP restored, and TCP refused.
- Prove only one radio retry owner exists and old sockets close before new attempts.
- Test reconnect changes session ID while reboot changes boot ID.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T08a` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T08a-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Planning card created; no implementation started.
- Next: Verify dependencies on main, then implement only this card's goal and tests.
- Gotchas: Preserve the phase and lane boundary; request shared-contract changes before coding around them.
- Branch state: Created `task/T08a` from main `1ce9448141a7df9e52203bc3da0113f35b3b906b` at `/Users/gbernal/dev/RRV2-T08a`. Start commit contains coordination only; no implementation yet.

## Integrator pre-assignment compatibility audit

- Read-only owner audit found exact historical fixed2s retry assertions in diagnostics_harness.cpp:126,145,203,227,231–232 and liveness_harness.cpp:115,197. These two existing network-owned harnesses are additionally granted only for retry timing assertions/setup required by this card. Preserve diagnostics causes/identities/STOP counts, all liveness and motion deadlines, and session/boot invariants. New retry policy must independently prove exact seeded distribution/cap/reset/attempt ownership; do not replace assertions with unchecked sleeps or remove reconnect evidence.
- Shared foundation native_network_binding.cpp:194,226,234,258,261 advances2s before later work, but a first bounded retry may already satisfy these scenarios. Reproduce against actual chosen policy before requesting any contracts migration; these paths remain read-only. Existing test_native_network_binding.py SDK supplies deterministic esp_random, WiFi state/events, begin and setAutoReconnect(bool); no SDK blocker or wire identity change was demonstrated.
- This amendment grants ownership for future assignment only. T07b must first be independently accepted; no T08a implementation has started and no new prerequisite card is created.


## Concrete pre-implementation requests

- **REQ-T08a-1 — additive public SDK disconnect adapter** | Target: existing contracts owner T21d via integrator amendment. Exact path: `host/tests/foundation/test_native_network_binding.py`, only its shared `WIFI` fake string; add public `bool disconnect(bool wifioff=false, bool eraseap=false)` compatible with pinned Arduino2.0.17. Production will call only `WiFi.disconnect(false,false)` to cancel an expired radio association/IP attempt before scheduling/restarting the next one; this neither disables the radio nor erases saved AP configuration. Do not change production SDK, protocol, global expectations, existing assertion coverage, or unrelated fake APIs.
  - Concrete evidence: compiled a temporary minimal TU using this exact shared `WIFI` string with `<stdint.h>` and `void expired_attempt() { WiFi.disconnect(false,false); }`. `clang++ -std=c++11 -fsyntax-only` failed with exactly `error: no member named 'disconnect' in 'Wifi'` (exit1). No private fallback or foreign edit was introduced. Installed pinned `WiFiSTA.cpp:347–367` implements this method via `esp_wifi_disconnect`; `begin` at223–281 does not cancel a matching-config ongoing attempt and can fail its connect while an old attempt remains. Thus simply calling begin again cannot prove bounded cancellation/nonoverlap.
  - Proposed provider acceptance: additive fake compiles the actual public signature, returns bool, and permits owner-local instrumentation of disconnect(false,false) without changing old baseline behavior/assertions. Existing native shared/full tests and all builds must pass independently before consumer resumes. T08a owned actual-source tests will assert expired-attempt cancel precedes the next app begin, no erase/radio-off flags, no cancellation on TCP-only failure, no app attempt overlap, and unchanged STOP/session/diagnostic semantics. Resolution: **pending**, blocks dependent radio implementation/full regression.

- **REQ-T08a-2 — exact existing native reconnect/query test migration grant** | Target: integrator grants T08a only reconnect identity setup/assertions in `host/tests/network/test_host_heartbeat_native.py`, scenario `query`/adjacent `query-exhaustion` retry setup around lines69–77. Its SDK deliberately fixes esp_random=101; current assertion requires the immediately next reconnect to reuse the same session ID. T08a acceptance instead requires a changed reconnect session ID, including an immediate random collision; boot remains stable.
  - Proposed correction: test the real reconnect obtains a different nonzero session ID and a greater generation under the fixed RNG, while preserving the public query's repeated-wire-ID protection with an isolated repeated-ID scenario. One possible faithful case is a third actual reconnect: fixed RNG101, previous101→fallback102, then RNG101 is different from immediately prior102 but repeats the first wire identity, with a strictly greater generation. Explicit isolated collision injection is also acceptable if needed; never change the production query to infer connection generation from wire IDs. Preserve all active-v2 gates, false-output immutability, retirement, side-effect absence and exhaustion checks; existing heartbeat behavior is untouched. No test path is edited until the exact grant lands. Resolution: **pending**, blocks changed session-generation behavior/full regression; no new card required.

## Request checkpoint handoff — BLOCKED / QUIESCENT

- Done: Verified helper-created task/T08a worktree; read current AGENTS/ROADMAP/card, network source/interfaces/source map/boundaries/decisions/integration and actual installed pinned SDK read-only. Created isolated Python3.12.13 environment and locked editable project/dependencies using `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups` (PASS). No production or test implementation has started.
- Done: Found the pinned Arduino2.0.17 / IDF4.4.7 source nuance: WiFiGeneric.cpp:1036,1077–1094 contains one unconditional first_connect bootstrap subattempt, even with recurring auto-reconnect disabled. Integrator approved one **application-owned recurring** radio schedule, with at most that SDK bootstrap subattempt contained in the same bounded association/IP attempt window. This is not permission to run two recurring owners or claim setAutoReconnect(false) suppresses bootstrap.
- Next: Integrator routes additive SDK fake to existing contracts owner, grants exact native query test scope, records accepted provider SHA, then explicitly resumes this same worktree. Implement independent bounded equal-jitter capped-exponential WiFi/TCP retry state; fixed total radio attempt window never extended by SDK events; cancel old radio attempt before next application begin; reset only on the appropriate successful layer; close old socket before new TCP attempt; keep boot stable and immediately previous session IDs distinct. Add deterministic seeded bounds/distribution/cap/reset/wrap/AP-missing/IP-restored/TCP-refused/ownership/identity tests using actual native source, with documented one-time SDK bootstrap modeling. Then full host/all12/2opt-in/coordination/ownership and review handoff.
- Gotchas: The shared fixed2s TCP timing assumptions have **not** produced a demonstrated failure and no amendment is requested for them. Existing owned diagnostics/liveness retry assertions may change only within granted timing/setup scope. Current-session query signature and semantics remain unchanged for concurrent T05b. No speculative SDK expansion, radio setting/partition change, wire field, hardware operation, credentials access/copy or new task card. No full tests/builds are claimed from this request-only checkpoint.
- Checks: Request checkpoint ownership passed2 owned documentation paths; `git diff --check` passed. The minimal SDK compile failure is deliberate prerequisite evidence, not a submitted full-gate failure. Full host/firmware/coordination gates remain pending implementation.
- Branch state: existing `/Users/gbernal/dev/RRV2-T08a`, `task/T08a`, base `1ce9448141a7df9e52203bc3da0113f35b3b906b`; helper start `3319c888c250af9121fa1e1340e3ef2150fda6d9`. This request/decision/handoff commit has only the two owned documentation paths. No implementation commit, no dirty/untracked intended files after commit, no running task-owned process. REQ-T08a-1/-2 pending. **BLOCKED / QUIESCENT** for exact owner amendments.

## Integrator exact request approval

- REQ-T08a-2: grants only query/query-exhaustion reconnect setup and identity assertions in test_host_heartbeat_native.py. Require adjacent reconnect session IDs differ under RNG collision, while a third actual reconnect or isolated forced collision still proves repeated wire identity has a strictly newer independent generation. Preserve every query gate/false-output/retirement/exhaustion and heartbeat assertion. Resolution is this main ownership amendment; consume after provider rebase.
- REQ-T08a-1 routes to T21d M6 additive shared SDK fake only. T08a remains blocked/quiescent until accepted provider SHA and explicit resumption. T05b continues in disjoint control/sensor paths; public native query unchanged.

## Provider/ownership resolutions

- Accepted T21d M6 merge `5d1d9bd5e52043e348e1bd978ffa8bbda16ac36f` resolves REQ-T08a-1 with additive public SDK disconnect signature and independent default/explicit/instrumented-failure checks. Main2a2f286f5f3fe769cc0826f31d2a919ebf3633c6 resolves REQ-T08a-2 exact network query fixture ownership. Both requests resolved; resume only after integrator rebase/assignment. Actual bounded radio cancellation and retry behavior remain this card, not a fake-derived hardware claim.

## Integrator accepted-provider resumption

- Rebased retained request-only branch onto main `44e6edcd7de31ac164cbf9ea53578ae19e1ce312`. Both inspected card-only conflicts restored complete authoritative main card, preserving requests, exact Owns and accepted provider resolutions. Decision inbox is byte-identical to d7ceb341; no product/test implementation existed. REQ1 resolved by M6 merge5d1d9bd5e52043e348e1bd978ffa8bbda16ac36f and REQ2 by exact grant2a2f286f5f3fe769cc0826f31d2a919ebf3633c6. Resume actual assigned reconnect implementation, fixed total SDK-bootstrap window and unchanged current-session query semantics. Full host/all12/2opt-in/coordination/ownership remain mandatory; no gate waived.


## Final author handoff — REVIEW / QUIESCENT

- Done: Implemented independent fixed-storage Wi-Fi/TCP retry state. Equal-jitter delays span ceiling/2 through ceiling, with ceilings1,2,4,8,16,30seconds and a30second cap. Delays are drawn once, not redrawn by polls; uint32 wrap is covered. Wi-Fi has a fixed10second association/IP window, cancels with false/false at expiry and before new application begin, and never begins after failed cancellation. Late IP cannot revive an expired/waiting attempt. The pinned SDK one-bootstrap model shares that window; only the application owns recurring retries, and all production WiFi begin/disconnect calls belong to this owner. TCP-only failure never restarts the radio. IP success resets radio state and permits immediate TCP attempt; only authenticated legacy welcome or fully active v2 resets TCP exponent. Original motion/authority/transport deadlines remain unchanged.
- Done: Old sockets close before replacement, with actual local-descriptor closure assertions. Repeated STOP while disconnected cannot redraw/postpone retry. Boot remains process-scoped; each adjacent reconnect gets a different nonzero session ID even for repeated/zero/max RNG values. The migrated query test performs a third actual fixed-RNG reconnect, repeating the first wire identity with a strictly newer independent generation; all query gates/retirement/false-output/exhaustion checks remain. New retained redacted radio timeout/cancel-failure events preserve source/reason/boot identity, and invalid Detail255 still rejects. Both REQ1/2 are resolved by their recorded main SHAs; no shared timing migration was necessary.
- Done: Seeded actual-native tests cover distribution/endpoints/cap/reset, wrap, AP absence, bootstrap failure events without budget renewal, late/restored IP, failed cancellation/recovery, refused TCP/socket failure, layer independence, authenticated reset, close-before-reuse, repeated STOP, adjacent/nonadjacent wire identities and separate-process reboot entropy. New tests compile the real firmware network plus diagnostics with public SDK-only fakes and sanitizers. Existing owned diagnostics/liveness harness edits are limited to granted retry timing/setup; all old causes/STOP/deadlines/identity assertions remain.
- Checks: Refreshed isolated locked Python3.12 project with `UV_PROJECT_ENVIRONMENT=host/.venv /Users/gbernal/.local/bin/uv sync --locked --python 3.12 --all-groups` (PASS). Combined native regression command over `test_reconnect_policy.py`, `test_firmware_diagnostics.py`, `test_firmware_liveness.py`, `test_host_heartbeat_native.py`, and shared `test_native_network_binding.py`: **142 passed in20.54s**. Exact final-source `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **1944 passed,16 warnings in320.77s**; log `/tmp/T08a-final-host.log`.
- Checks: All12 AGENTS PIO environments passed (`rrv2`, `rrv2_wt901`, `rrv2_cam`, `rrv2_cam_nocam`, their four OTA variants, `bringup`, `conntest`, `tofinit`, `camtest`), plus actual `rrv2` protocol mode1 and `rrv2_cam` mode2. Changed network.cpp compilation confirmed in opt-in logs. Private header absence checked, exact AGENTS dummy credentials used, no upload. Logs `/tmp/T08a-<environment>-<default|1|2>.log`. Coordination unittest **30 passed in27.421s**. Ownership **PASS,11 changed paths**, merge base `44e6edcd7de31ac164cbf9ea53578ae19e1ce312`; `git diff --check` PASS. Plan validator reports only expected branch-local T08a ROADMAP/card status mismatch; no other error waived.
- Next: Integrator independently reviews/rebases/gates/merges this review branch and releases the lane. Concurrent T05b consumes the unchanged public current-session query; no cross-owner source change or dependency remains. No further author commands or edits after this explicit quiescence unless reassigned.
- Gotchas: The pinned Arduino2.0.17 / IDF4.4.7 source (`WiFiGeneric.cpp:1077–1094`) performs one unconditional bootstrap subattempt despite recurring auto-reconnect false; modeled and documented, never claimed suppressed. `WiFi.disconnect(false,false)` failure causes bounded retry without a new app begin; this card does not add a driver power-cycle/reset escalation. Actual radio operation, SDK task scheduling latency and conference recovery remain physical qualification work; seeded fakes/builds are not hardware evidence. Fresh boot IDs rely on fresh entropy; identical injected entropy is intentionally reproducible, not falsely claimed globally unique. Local diagnostic operator replay remains T09a.
- Branch state: existing `/Users/gbernal/dev/RRV2-T08a`, `task/T08a`; accepted base `44e6edcd7de31ac164cbf9ea53578ae19e1ce312`, resume start `d78eadf` after request-only rebase. Final implementation/tests/inbox commit **`874d9c63c6ffd96e3f4cc3b73e3e432a00c9c803`**. This following handoff-only commit sets review and records exact outcomes. No dirty/untracked intended files after commit, no unresolved requests, no running task-owned build/test processes. **REVIEW / QUIESCENT**.

## Integrator acceptance

- Accepted source `4e7aaabb7621407fbd47eff2bf1b3188f03d2437`; tested main `9a2e2b2c9c15197c275d15efbb296654576406c8`; merge `7fd046923766c6e2c631ed15ecd417fb46bc1172`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T08a.json`. Physical evidence remains pending where applicable.
