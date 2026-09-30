# T02c – Extract firmware transport camera and USB adapters

Status: done | Lane: foundation | Branch: task/T02c
Depends on: T02b
Original task: 2

Owns (may edit):
- `src/main.cpp`
- `src/app/**`
- `src/fleet_network.cpp`
- `src/camera_stream.cpp`
- `src/network/**`
- `src/camera/**`
- `src/protocol/**`
- `include/network/**`
- `include/camera/**`
- `include/protocol/**`
- `include/fleet_network.h`
- `include/camera_stream.h`
- `include/fleet_wire.h`
- `platformio.ini`
- `host/tests/foundation/test_firmware_adapters.py`
- `docs/plan/SOURCE-MAP.md`
- `docs/plan/tasks/T02c-extract-firmware-transport-camera-and-usb-adapters.md`
- `docs/plan/decisions/T02c/DECISIONS.md`

Reads (context only):
- `src/main.cpp:302`
- `src/main.cpp:587`
- `src/main.cpp:1002`
- `src/main.cpp:1295`
- `src/fleet_network.cpp`
- `src/camera_stream.cpp`
- `include/fleet_wire.h`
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

Goal: Move remaining production firmware concerns into network, camera, protocol, and app directories, leaving a thin setup/loop entry point. Preserve existing camera failure behavior and network timeouts for later behavior cards.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- src/main.cpp has 1,487 lines; fleet_network.cpp has 244 and camera_stream.cpp 230. USB framing is independent of fleet framing; camera startup currently depends on successful begin at main.cpp:1377.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Add adapter/import or native compile checks proving original public callbacks and wire bytes remain compatible.
- Retain bench sketches and existing PlatformIO environment names; adjust source filters only.
- Record source destinations and entry-point ownership in SOURCE-MAP.md.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T02c` succeeds; handoff and task-scoped decision notes are committed.

Tags: extraction no-behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- None at setup. Format new requests as `REQ-T02c-N | target owner | required paths/contract | reason | proposed acceptance | resolution commit`.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Extracted production Wi-Fi/TCP/OTA and camera services to their lane directories without changing implementation bytes; moved the fleet codec unchanged with legacy forwarding headers. Extracted USB framing/banner/commands/LED compatibility to `protocol/usb`, and original startup/loop composition to `app/runtime`. `main.cpp` is now five lines. Production source discovery includes the new directories; all environment names and bench source filters remain unchanged. Added 38 native adapter checks and updated SOURCE-MAP with stable callback/composition hooks and preserved quirks. Decisions T02c-D1–D4 recorded in the owned inbox. Full author checks pass below; no requests outstanding.
- Next: Integrator reviews this submission, rebases on current main, reruns the exact full host suite, twelve build environments and ownership gate, then merges if accepted. Worker is quiescent after this handoff; do not start T02d from this branch.
- Gotchas: `camera::startServer()` remains gated by successful `camera::begin()`; its separate callable hook is documented for the later lifecycle card, with no policy activation here. Network deadlines, camera buffer ownership, sensor synchronous configuration handles, loop order and USB command/frame bytes retain existing behavior. Tests use fake services and do not qualify hardware. Native test compilation initially needed missing fake Print/board declarations; corrected in the test fixture only. Initial exploratory environment used Python 3.11.7; it was replaced with isolated uv Python 3.12.13 before the passing adapter/full-suite checks. Plan validator is intentionally reserved for the integrator's synchronized main, not this branch-local review status.
- Branch state: `task/T02c` at `/Users/gbernal/dev/RRV2-T02c`, base main `93e790ba17ca20055dcb1f9e462cc09852bb8e8f`; implementation/decisions/source-map commit `2f5a420`. This final handoff commit records review status and evidence; intended dirty/untracked files: none after commit. Ignored `host/.venv` and `.pio` build products remain local. Private `include/robot_local.h` confirmed absent before builds. No secrets, hardware access, uploads, pushes or merges. Outstanding requests: none.

Author validation (2026-09-30):

- Isolated environment: `/Users/gbernal/.local/bin/uv venv --clear --python 3.12 host/.venv`; `/Users/gbernal/.local/bin/uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt`; Python 3.12.13.
- Targeted: `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/foundation/test_firmware_adapters.py` → **38 passed** (2.24 s).
- Exact full host regression: `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests` → **137 passed, 16 warnings** (84.90 s). Includes existing fleet wire/command-guard tests via the legacy forwarding header. No socket permission failures.
- Coordination: `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'` → **23 passed** (6.980 s).
- Ownership: `scripts/agent/check-ownership.sh T02c` → **PASS**, all changed paths within main's Owns, merge base `93e790ba17ca20055dcb1f9e462cc09852bb8e8f`. Rechecked after final handoff commit. `git diff --check` → clean.
- Mechanical comparison against base main: both implementation sources, both public headers and fleet codec are **byte-identical moves**; complete former-main USB body is identical apart from exported function qualifiers and moving the serial-baud constant to app setup.
- Builds: after `test ! -e include/robot_local.h`, exported `RRV2_OTA_PASSWORD=rrv2-build-check-only` and `PLATFORMIO_BUILD_FLAGS='-DRRV2_WIFI_SSID=\"rrv2-build-check\" -DRRV2_FLEET_TOKEN=\"00000000000000000000000000000000\" -DRRV2_OTA_PASSWORD=\"rrv2-build-check-only\"'`. Every command below exited zero; no upload target used.

| Exact build command | Result | Seconds |
|---|---|---:|
| `pio run -e rrv2` | PASS | 6.66 |
| `pio run -e rrv2_wt901` | PASS | 6.20 |
| `pio run -e rrv2_cam` | PASS | 6.34 |
| `pio run -e rrv2_cam_nocam` | PASS | 6.30 |
| `pio run -e rrv2_ota` | PASS | 6.13 |
| `pio run -e rrv2_wt901_ota` | PASS | 6.25 |
| `pio run -e rrv2_cam_ota` | PASS | 6.36 |
| `pio run -e rrv2_cam_nocam_ota` | PASS | 6.27 |
| `pio run -e bringup` | PASS | 3.36 |
| `pio run -e conntest` | PASS | 3.42 |
| `pio run -e tofinit` | PASS | 4.06 |
| `pio run -e camtest` | PASS | 3.28 |

Local logs (not repository artifacts): `/tmp/rrv2-t02c-pytest.log`,
`/tmp/rrv2-t02c-adapters.log`, `/tmp/rrv2-t02c-coordination.log`,
`/tmp/rrv2-t02c-build-<environment>.log`.

## Integrator acceptance

- Accepted source commit: `974db09aed7ed2e55d096341ed8326a80d313c19`; tested against main `4136a72e467b77ccf9914d06ecbdffe608a50ef0`; merge `4dde29a44275b8bf6cd14fb573f979460a241aaa`.
- Author quiesced; integrator reviewed scope/acceptance and rebased before independent testing. Full host suite and all twelve firmware environments passed (commands in AGENTS.md); ownership check passed and worktree was clean.
- Integration gate detail: `docs/plan/integration/T02c.json`. Physical outcomes remain pending where tagged human-in-loop.
- Next: task complete; successor eligibility is recorded in ROADMAP.

- Integrator independently reran **137 host tests** and all twelve builds. Network/camera implementations and moved public headers/codec were byte-identical; fifteen USB/frame/command bodies matched the prior main implementation.
