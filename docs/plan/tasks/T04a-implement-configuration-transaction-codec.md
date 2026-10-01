# T04a – Implement configuration transaction codec

Status: done | Lane: contracts | Branch: task/T04a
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
- No unresolved T04a requests. Main scope authorization `874888640d9f0331baf9ff36de1ed5b7ff2965c7` was incorporated before edits. REQ-T19b-2 compatibility is implemented in rebased commit `165af75`; integrator records its eventual main merge SHA in the quiescent T19b card before resuming that owner.
- Integrator grant `a373540d452d9ba338a81d269c8b70dcc0ae4a3d` adds only diagnostics.md for REQ-T06b-1. Implemented the host-local record/lifecycle clarification in `23aac01a1bc4c082d61ff978489ae97dcd5544c8`; integrator records the eventual main resolution SHA in the quiescent T06b card before resuming that owner. No host implementation or additional scope was added.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Implemented bounded Python/C++ kind9 configuration transaction codecs over existing Frame/ConfigRequest/ConfigResult values, current robot/boot/session fencing, exact subtype/version/length/bounds checks, strict synchronous authentication callback admission, credential-free records, zero reserved token encoding for the existing private sealing hooks, and consistent active RESULT hash/epoch semantics. Added independent little-endian golden fixtures and native sanitizer/stack/no-allocator conformance checks. Documented bounded retry/tombstone, reconnect, reset/reboot, resource admission and activation obligations without implementing device staging or storage. Exact legacy50-byte CONFIG and real CommandGuard remain supported unchanged. Added the granted standalone camera lease contract clarification (optional valid fleet Stamp, required owner-assigned local successful observation ID and checked driver acquisition time, typed native Result/output semantics), and only SDK-shaped camera fields/timer to the shared characterization. No global Stamp/app types or startup assertions changed. Added distinct immutable HostEpoch/HostEvent/HostHealth, host clock/connection/reset identities, bounded metrics/correlation/retention and explicit probe lifecycle under REQ-T06b-1. Original shared device records, IDs, wire format and future device-ingestion APIs remain unchanged. All assigned acceptance and final checks below completed.
- Next: Integrator independently reviews/rebases/reruns the gate, merges T04a and records the main resolution SHAs for REQ-T19b-2 and REQ-T06b-1 before resuming camera/network implementation. No author work remains. T04b owns actual staging, exact-byte SHA validation, persistent selection, stopped activation, concrete ledger capacity and interrupted-persistence tests; T21b enables negotiated dispatch. T19b implements/tests buffer leases and truthful local metadata after this compatibility lands. T06b implements/tests the host-local service and concrete bounds; T09a/T21b own device diagnostic ingestion/delivery.
- Gotchas: Native CHUNK data is a borrowed frame view; owners must copy before deferral. Native encode output must not overlap its source record or chunk input. Every decoder failure preserves output and encoders clear written/leave bytes untouched on failure. Authentication rejects truthy/awaitable/nonbool results; errors expose categories only. RESULT sequence is received envelope metadata, never permission to reuse request sequence for device transmission. Exact incomplete-prefix framing and stateful missing chunks are distinct; only the owner can detect the latter through total/hash. Retry ledger capacity is deliberately T04b's bounded device-budget decision, not an arbitrary fixed lifetime count. Optional follow-ups: none beyond already assigned execution/negotiation work.
- Branch state: `/Users/gbernal/dev/RRV2-T04a`, `task/T04a`; rebased base main `a373540d452d9ba338a81d269c8b70dcc0ae4a3d`; last implementation `23aac01a1bc4c082d61ff978489ae97dcd5544c8` (codec `466d27f`, camera compatibility `165af75`). This final handoff is a separate coordination commit. All intended files committed; no dirty/untracked intended files after commit. Isolated environment/build outputs are ignored. All launched test/build/check processes have exited. Author QUIESCENT for integrator review/rebase/merge; no own request/environmental blocker.

Final validation on base a373540 after REQ-T06b-1 clarification:

- Reused this worktree's isolated Python3.12.13 environment and previously installed declared `host/requirements.txt` / `host/requirements-fleet.txt`; no dependency changes.
- Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **691 passed,16 warnings**,113.23s; `/tmp/rrv2-t04a-diagnostics-tests.log`. Includes the integrated T06a baseline, codec/native conformance and exact legacy/version1 camera assertions.
- Confirmed `test ! -e include/robot_local.h` before builds. Reused the exact synthetic credential flags and twelve-environment `pio run` command below: **all12 SUCCESS**,72.870s; `/tmp/rrv2-t04a-diagnostics-builds.log`. Build-only, no upload or hardware operation.
- `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`: **30 passed**,30.975s; `/tmp/rrv2-t04a-diagnostics-coord.log`.
- `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py`: **PASS**,67 cards, metadata/DAG/acceptance and all21 zero-overlap lane pairs while card remained in-progress. Only the author-owned card advances to review; integrator synchronizes ROADMAP.
- `scripts/agent/check-ownership.sh T04a` and `git diff --check`: **PASS**. All launched test/build/check sessions returned exit0. Final ownership/diff/clean-tree and worktree process checks repeated after handoff commit.

Historical camera-amendment validation (before the final diagnostics amendment):

- Exact `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **664 passed,16 warnings**,101.32s; log `/tmp/rrv2-t04a-final-tests.log`. Includes integrated T19a source/tests,35 codec cases and unchanged legacy/version1 shared camera assertions.
- Same pytest flags with `host/tests/foundation/test_firmware_lifecycle_seams.py host/tests/contracts/test_config_transaction.py`: **42 passed**,3.61s. The camera fake adds only `sys/time.h`, width/height/format/timeval timestamp fields, and constant100000 `esp_timer_get_time()`; all existing assertions remain exact.
- Reconfirmed `test ! -e include/robot_local.h`; reused the exact non-operational build environment and full twelve-environment `pio run` command recorded below: **all12 SUCCESS**,35.232s; `/tmp/rrv2-t04a-final-builds.log`. No uploads or hardware operation.
- `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`: **30 passed**,24.735s.
- `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py`: **PASS**,67 cards, metadata/DAG/acceptance and all21 zero-overlap lane pairs, before local status advanced to review. Rebase resolved the earlier ledger skew; historical failure below is superseded by this actual passing run.
- `scripts/agent/check-ownership.sh T04a` and `git diff --check`: **PASS**; repeated after final handoff, with clean `git status --porcelain`.

Historical codec-only validation before the narrow amendment:

- Isolated environment: `/Users/gbernal/.local/bin/uv venv --python 3.12 host/.venv`; `/Users/gbernal/.local/bin/uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt`; Python3.12.13, successful.
- `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **632 passed,16 warnings**,114.09s. Log `/tmp/rrv2-t04a-tests.log`. Includes all597 baseline cases and35 new codec cases.
- Same pytest flags with `host/tests/contracts/test_config_transaction.py`: **35 passed**,2.45s. Includes18 golden records and complete/truncated/rejected/duplicate/incompatible/reset-fence cases,400 deterministic malformed cases, every short fixed record and every short full CHUNK frame, all result codes, Python/C++ parity, literal-True auth, native output preservation, allocator symbols and all emitted stack frames<=1024 bytes.
- Initial focused run exposed malformed payload lengths reaching credential lookup before exact-length checks, and a mistyped expected legacy float byte vector; both corrected. Final focused/full commands pass; no skipped or relabelled failures.
- Confirmed `test ! -e include/robot_local.h`; no private header/fleet-local secrets read/copied. Environment `RRV2_OTA_PASSWORD=rrv2-build-check-only`; `PLATFORMIO_BUILD_FLAGS='-DRRV2_WIFI_SSID=\"rrv2-build-check\" -DRRV2_FLEET_TOKEN=\"00000000000000000000000000000000\" -DRRV2_OTA_PASSWORD=\"rrv2-build-check-only\"'`.
- `pio run -e rrv2 -e rrv2_wt901 -e rrv2_cam -e rrv2_cam_nocam -e rrv2_ota -e rrv2_wt901_ota -e rrv2_cam_ota -e rrv2_cam_nocam_ota -e bringup -e conntest -e tofinit -e camtest`: **all12 SUCCESS**,72.146s; `/tmp/rrv2-t04a-builds.log`. Build-only, no hardware/upload.
- `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`: **30 passed**,31.967s.
- `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py`: reports **ROADMAP/card metadata mismatch:T04a**, because this branch inherited ROADMAP ready from the base while its own card advanced in-progress/review. This is the documented task-local ledger skew; the integrator was notified and must run validation on synchronized main. It is not recorded as a pass and ROADMAP was not edited here.
- `scripts/agent/check-ownership.sh T04a`, `git diff --check`: passed. Final clean-tree/ownership checks repeated after this handoff commit.

## Integrator acceptance

- Accepted source `15570c3d931d565f5baea765dab55524ed0b23cc`; tested main `4e7f6d4bdcacabe62572402dcf6793df0f6d723d`; merge `c61cfa44bbbc30faf0f6de800c99ed9439949797`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T04a.json`. Physical evidence remains pending where applicable.
