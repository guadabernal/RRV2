# T21a – Define fleet version capabilities and service contracts

Status: done | Lane: foundation | Branch: task/T21a
Depends on: T03a
Original task: 21

Owns (may edit):
- `contracts/protocol/**`
- `contracts/interfaces/**`
- `include/protocol/**`
- `include/fleet_wire.h`
- `host/fleet_protocol.py`
- `host/rrv2/protocol/**`
- `host/tests/contracts/**`
- `host/tests/fixtures/wire/**`
- `host/tests/fleet_wire_test.cpp`
- `docs/FLEET_PROTOCOL.md`
- `docs/plan/SOURCE-MAP.md`
- `docs/plan/tasks/T21a-define-fleet-version-capabilities-and-service-contracts.md`
- `docs/plan/decisions/T21a/DECISIONS.md`

Reads (context only):
- `include/fleet_wire.h`
- `host/fleet_protocol.py`
- `docs/FLEET_PROTOCOL.md`
- `host/fleet_server.py:155`
- `src/fleet_network.cpp:71`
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

Goal: Freeze the version/capability, boot/session identity, config transaction, command authority, health, measurement, map, and service-interface contracts needed by the lanes. Add codecs and golden vectors without enabling new behavior on existing v1 links.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Fleet v1 uses a 26-byte header, 4096-byte payload bound, per-connect session, 350 ms maximum lease, and 500 ms maximum motion age. Commands echo last STATE uptime; v1 has no boot identity or camera capability.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add Python/C++ golden-vector tests, malformed/oversize tests, and documented unsupported-version behavior.
- Specify authoritative IDs, time domains, freshness, sequence/wrap rules, authority epochs, config ACK hashes, and message queue/drop classes.
- Materialize the named interface documents in BOUNDARIES.md; distinguish wire types from in-process types and document factories/callback ownership.
- Specify callable interfaces for local safety/sensors, estimator, coordinator, map storage/query, camera health, and host clients; preserve v1 bytes/default behavior.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T21a` succeeds; handoff and task-scoped decision notes are committed.

Tags: protocol-change contract-only

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- No unresolved T21a requests. Integrator reviewed the concrete gate-adapter inventory and approved serial T02h firmware, T02i host, T02j protocol scaffolding before T02g. Those future adapters are explicitly not implemented by T21a. Resolved planning amendments: `709728d2cdd9ada2686d72b986994e332a76daad` creates the serial prerequisites; `1758329ef51eadd0c9b7760372582ab1523a4b11` grants narrow typed feature/control/sensor adapter ownership. No task branch rebase performed while author active.

## Handoff Notes

- Done: Frozen version/feature/boot/session/authority/configuration/measurement and queue contracts; all named BOUNDARIES interface documents plus shared immutable types and concrete gate adapter matrix. Added dormant strict Python/C++ frame/offer codecs, fixed byte vectors, native malformed/output-preservation and deterministic parity tests. Legacy Python/C++ runtime codecs/defaults and all runtime behavior remain unchanged. Task decision proposals and SOURCE-MAP committed.
- Next: Integrator independently reviews, rebases on main, reruns exact full tests/all twelve builds/ownership, merges and marks done. Then implement approved serial T02h/T02i/T02j prerequisites before T02g seal; no post-gate lane starts early. T04a owns transaction payload codecs; T21b owns live negotiation. No code from these later cards is activated here.
- Gotchas: In-process future signatures are specifications, not existing service implementations. Strict codecs validate envelope/offer, not opaque per-kind payloads or authentication. V2 decode opt-in is not negotiation proof. V1 legacy validation quirks remain intentionally unchanged. Unknown feature bits decode but may not be negotiated; camera/local diagnostics operate independently of wire activation. Physical radio/calibration/thermal/safety outcomes remain unvalidated; no hardware operated.
- Commands and outcomes: isolated environment created with `/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv`; installed declared `host/requirements.txt` and `host/requirements-fleet.txt` via uv pip using that interpreter. `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/contracts/test_wire_contracts.py`: **41 passed**. First isolated targeted collection reported missing legacy import path; test-local host path setup corrected it, then all targeted cases passed. Exact full `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **324 passed, 16 warnings**, 91.24 seconds (283 inherited +41 new).
- Firmware commands and outcomes: confirmed `include/robot_local.h` absent; set `RRV2_OTA_PASSWORD=rrv2-build-check-only` and exact non-operational `PLATFORMIO_BUILD_FLAGS` from AGENTS.md. `pio run -e rrv2`, `rrv2_wt901`, `rrv2_cam`, `rrv2_cam_nocam`, `rrv2_ota`, `rrv2_wt901_ota`, `rrv2_cam_ota`, `rrv2_cam_nocam_ota`, `bringup`, `conntest`, `tofinit`, `camtest`: **all twelve SUCCESS**. Individual build logs `/tmp/rrv2-t21a-<environment>.log`; build only, no upload.
- Coordination outcomes: `scripts/agent/check-ownership.sh T21a` **PASS**; `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'` **23 passed**; `git diff --check` clean. Plan validator is intentionally reserved for integrator's synchronized main; task card review is ahead of local ROADMAP. No skipped check is reported passed.
- Branch state: `task/T21a` in `/Users/gbernal/dev/RRV2-T21a`, base main `db3fee3225fd59788fc376f01e91eae7c71ad110`; last implementation/specification commit `1b74491551cfb22566a8747719b490506b483da1` (codec/test implementation `f51502200406a39590a8999610b72295e17c1a52`). This handoff-only commit follows it. The post-test changes were documentation only: exact typed feature dispatch, private authenticated send-action handling, sample-stamp lookup and serial gate amendment provenance; executable files remain the tested versions. Expected exact dirty/untracked state after committing: `git status --porcelain` empty; only ignored isolated venv/build artifacts remain. No unresolved requests, no changes outside Owns. Author is QUIESCENT after final handoff for integrator rebase/review; precise next action is integrator validation, not starting another card.

## Integrator acceptance

- Accepted source commit: `db8b1c4f25bfb45036771d35993d35451a92c058`; tested against main `781c921f753b8d6e60afc032848a32b16a0eb808`; merge `bb4af68f629cb6c6a1a09eaa320522fd3f284982`.
- Author quiesced; integrator reviewed scope/acceptance and rebased before independent testing. Full host suite and all twelve firmware environments passed (commands in AGENTS.md); ownership check passed and worktree was clean.
- Integration gate detail: `docs/plan/integration/T21a.json`. Physical outcomes remain pending where tagged human-in-loop.
- Next: task complete; successor eligibility is recorded in ROADMAP.

- Independent acceptance review checked frame/offer byte layouts, native bounds and failure atomicity, explicit v2 opt-in, legacy codec identity, credential and stopped-upgrade boundaries, config receipt versus durable activation, boot/time/authority domains, all BOUNDARIES interfaces and concrete gate wiring inventory. Post-rebase full host suite **324 passed, 16 warnings**; all12 builds and ownership passed. No failed submission correction cycle.
