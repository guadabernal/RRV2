# T07a – Separate firmware transport and command deadlines

Status: done | Lane: network | Branch: task/T07a
Depends on: T06b, T21b
Original task: 7

Owns (may edit):
- `src/network/**`
- `include/network/**`
- `host/tests/network/test_firmware_liveness.py`
- `host/tests/network/liveness_harness.cpp`
- `host/tests/network/diagnostics_harness.cpp`
- `docs/plan/tasks/T07a-separate-firmware-transport-and-command-deadlines.md`
- `docs/plan/decisions/T07a/DECISIONS.md`

Reads (context only):
- `src/network/`
- `contracts/protocol/`
- `include/protocol/`
- `docs/network/`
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

Goal: Implement distinct connect, handshake, send-progress, and peer-liveness timers using the agreed settings. Leave motion leases and stale-command rejection short.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original fleet_network.cpp:193 uses 1 s TCP connect; :198 uses 2 s welcome from connectionAt; :217 disconnects after 1.5 s queue age. Motor leases max at 350 ms and commands expire at 500 ms.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- REQ-T07a-1 grants only deadline compatibility branches in prior diagnostics_harness.cpp; preserve all other27 scenarios/assertions. Shared native_network_binding.cpp compatibility must land independently through T21c before activation. The explicit version marker retains exact legacy/new expectations and rejects unknown versions.
- Use bounded network-owned settings: defaults5s connect, independent5s handshake,5s no-send-progress and10s peer silence; honor existing active connect_timeout_ms projection. Document which settings are actually applied; JSON write_timeout_ms is not implicitly peer death, and unprojected JSON fields must not be claimed active.
- Add fake-clock tests for progress during a long transfer, 3 s latency spikes, and genuine 5-10 s silence thresholds.
- Any valid inbound packet counts as link activity without renewing motor authority.
- Test independent handshake timing, timer wraparound, and supplementary TCP keepalive setup.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T07a` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- REQ-T07a-1 | target owner: integrator/contracts | required exact paths: `host/tests/foundation/native_network_binding.cpp` and `host/tests/network/diagnostics_harness.cpp` | resolved. These existing characterizations assert the original 1000 ms connect, 2000 ms WELCOME and 1500 ms total queue-age cutoffs that T07a explicitly replaces. Grant only their deadline compatibility branches; preserve all other ordering, identity, bounded-storage, diagnostics, reconnect and policy-budget assertions. Proposed network-owned marker `RRV2_NETWORK_DEADLINES_VERSION=1`: absent selects exact legacy constants; version 1 selects explicit 5000 ms no-progress / 5000 ms independent handshake / configured connect edges, with unknown versions rejected. The foundation fake already returns a 4567 ms PolicyConfig connect budget, so its new handshake assertion uses exactly 4567 ms; its deferred negotiation keeps that existing exact budget. Diagnostics harness uses fallback 5000 ms, checks alive at the edge and disconnected one millisecond later, and retains 2000 ms reconnect delay relative to the new failure instant. Compatibility must pass main independently before behavior activation, preserving all 22 binding and 27 diagnostics scenarios. No production shared contract change or dependency cycle; this is compatibility within the same assigned T07a card. Resolution commit: `4cbb85125a25d3e9c6b50d90708d63ead4655d7a` (T21c shared provider); exact diagnostics harness grant was already on main. All other shared fixture paths remain read-only.

## Handoff Notes

- Done: Implemented distinct 5000 ms connect, independent 5000 ms handshake, 5000 ms send-no-progress and 10000 ms peer-silence defaults. Existing valid matching native connect_timeout_ms is snapshotted separately for connect and handshake. Positive send progress and complete authenticated current-identity newly sequenced input renew only their respective link timers. Phase expiry precedes late connect/WELCOME admission and negotiated drain resume. Added supplementary TCP keepalive, a peer_timeout diagnostic, exact versioned diagnostics fixture branches and 44 sanitizer-backed fake-clock scenarios. Existing focused binding/diagnostics/negotiated callers: 65 passed; new liveness: 44 passed. Full exact host regression: 1223 passed, 16 warnings in 215.75 s. All twelve non-operational firmware environments built successfully in 114.563 s. Coordination: 30 passed; ownership: all 9 changed paths allowed; `git diff --check` passed. Locked isolated Python 3.12.13 environment installed with `UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --python 3.12 --all-groups`; Node v26.5.0 available.
- Next: Integrator review/rebase/independent gates/merge. Author implementation and checks are complete; no outstanding acceptance work or requests. Author is QUIESCENT after the final handoff commit; no active test/build process is touching this worktree.
- Gotchas: Existing motor lease 350 ms and command-age 500 ms limits stay unchanged. Authenticated newly sequenced v2 domain rejection is link activity, never motion/owner approval; replay, partial framing and failed legacy guard/auth checks are not activity. Native protocol's exclusive negotiation deadline is preserved; legacy network deadlines retain alive-at-edge/expire-one-millisecond-later comparisons. JSON write_timeout_ms and transport_idle_ms are not native projections and do not override these network defaults. Optional future native projection is recorded in T07a-D4 for QUESTIONS.md, not a required new prerequisite. Private header absence was checked before builds; no secrets or hardware action. Branch-local plan validation reports only expected T07a ROADMAP/card status mismatch.
- Branch state: `task/T07a` in `/Users/gbernal/dev/RRV2-T07a`, base main `4f20ec24133bcc0ba92bd70c4c13920b643622f0`; last implementation commit `b5d14aca3fc8b65b41793e16bb8e49d41de80777`; final HEAD is the commit containing this review handoff. REQ-T07a-1 resolved at `4cbb85125a25d3e9c6b50d90708d63ead4655d7a`; no outstanding requests. All intended owned changes are committed; clean tracked/untracked state after final handoff commit. Ignored local environment/build outputs remain local. Full host/build logs are `/tmp/T07a-pytest.log` and `/tmp/T07a-builds.log`.

### Exact author checks

- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` — 1223 passed, 16 warnings; exit 0.
- Private-header absence check `test ! -e include/robot_local.h` passed. `RRV2_OTA_PASSWORD=rrv2-build-check-only` and the three non-operational `PLATFORMIO_BUILD_FLAGS` from AGENTS.md were supplied to `host/.venv/bin/pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest` — 12 succeeded; exit 0. Build only, no upload or physical validation.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m unittest discover -s scripts/agent -p 'test_*.py'` — 30 passed. `scripts/agent/check-ownership.sh T07a` — 9 changed paths allowed. `git diff --check` — passed.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python scripts/agent/validate-plan.py` — expected author-tree failure only: `ROADMAP/card metadata mismatch: T07a`. ROADMAP is integrator-owned; synchronized validation belongs to its final gate.

## Integrator provider resolution and resume

REQ-T07a-1 resolved by T21c merge `4cbb85125a25d3e9c6b50d90708d63ead4655d7a` on main. Existing retained branch rebased on main4f20ec2; resume original full acceptance in this worktree. No new card or ownership expansion.

## Integrator acceptance

- Accepted source `4b477d1c912325e481f43e08f2a7349da9b3f21a`; tested main `307726f98da4fcb313e3c2361a3f8248f13b2145`; merge `b4c244e2979a8910111a8d7478812f9acf6df378`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T07a.json`. Physical evidence remains pending where applicable.
