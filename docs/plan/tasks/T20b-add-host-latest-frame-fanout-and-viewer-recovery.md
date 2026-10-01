# T20b – Add host latest-frame fanout and viewer recovery

Status: done | Lane: camera | Branch: task/T20b
Depends on: T20a
Original task: 20

Owns (may edit):
- `host/rrv2/camera/**`
- `host/rrv2/clients/camera/**`
- `host/tests/camera/test_fanout.py`
- `docs/camera/**`
- `docs/plan/tasks/T20b-add-host-latest-frame-fanout-and-viewer-recovery.md`
- `docs/plan/decisions/T20b/DECISIONS.md`

Reads (context only):
- `contracts/interfaces/`
- `host/rrv2/api/`
- `host/rrv2/registry/`
- `docs/camera/`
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

Goal: Maintain one host camera worker per robot and distribute the latest complete image to viewers. Retry independently after disconnect and expose camera health through the predeclared interface.

Baseline findings (references are at `c40581c`; use `git show c40581c:<path>` after extraction):
- Original camera URLs embed robot IPs; DHCP addresses can change. Direct multiple viewers increase robot work and rely on browser MJPEG recovery.
- Phase 0 performs moves only; later references must be resolved through SOURCE-MAP.md. Missing required hooks are a request, never permission to expand ownership.

Acceptance criteria:
- Test address change from registry, incomplete frame discard, viewer churn, bounded memory, and backoff reset.
- Multiple viewers must not increase robot capture connections or stall fleet service.
- Keep shared API/wiring edits out of this lane and request hooks when necessary.
- Run the full tests and firmware build matrix from AGENTS.md; record commands, results, and any environmental blockers. A blocked check is not a pass.
- `scripts/agent/check-ownership.sh T20b` succeeds; handoff and task-scoped decision notes are committed.

Tags: behavior-change

Session boundary:
- Read only the listed context and the relevant extracted module, then its direct contracts/tests. Target one mechanism and roughly 1,200 relevant source lines read / 600 production lines changed, excluding mechanical moves and fixtures; these are split triggers, not quotas.
- If the coherent change exceeds that budget, stop with a proposed split in Blocked / Requests. The integrator creates/amends cards serially; do not implement a neighboring task.
- Dependencies must be `done` on main, not merely implemented on another worktree. One active card per lane; Phase 0 admits only one active card total.

## Blocked / Requests

- REQ-T20b-1 | target owner: contracts, existing T21c through integrator grant | exact path: `contracts/interfaces/camera.md` | resolved by provider merge `4cbb85125a25d3e9c6b50d90708d63ead4655d7a`; integrator rebased this branch on accepted main `4f20ec2` and resumed full implementation.
  - Required signature: change only the host capture collaborator to `async capture(identity: Identity | LegacyIdentity, url: str, deadline_ns: MonoNs, max_bytes: U32) -> Result[Jpeg]`. `CameraWorker.update_address`, `subscribe`, and `close` keep their declared signatures; name the previously unimplemented host return shape `health(robot_id: U64) -> HostCameraHealth`. Preserve native `CameraHealth` and `FrameLease` unchanged; no shared protocol type, wire payload, runtime port, or factory change.
  - Reason: independent device HTTP supplies local acquisition/frame metadata but no robot/session/boot identity. The existing `capture(url, ...) -> Jpeg` cannot populate required `Jpeg.identity` from truthful caller knowledge without an undeclared mutable identity side channel. Pass an immutable identity copied from the current authenticated registry association into each request. Use `LegacyIdentity` when the public registry view does not expose a negotiated boot identity; never infer one from URL, frame sequence, uptime, or reconnect.
  - Semantics: the returned identity records host association only. It does **not** authenticate HTTP content or prove that an unauthenticated HTTP responder is that robot. Address is replaceable discovery state. Before publishing, the worker checks its nonreused host address/connection generation and exact current identity; replacement or disconnect fences every old completion, even when a wire session ID repeats. Old disconnect callbacks consult current registry state and cannot revert a replacement address. Cancel/retire the old bounded capture before admitting the next one for that robot.
  - Host-health clarification requested in the same document: the host `HostCameraHealth` is an owner-local immutable bounded observation, distinct from native camera health, with explicit unknown/unavailable values. Proposed fields are `identity: Identity | LegacyIdentity | None`, `generation: U64`, `state: idle | capturing | backoff | offline | closed`, `inflight: bool`, `subscribers: U16`, `frames/failures/dropped: U64`, `last_frame_ns: MonoNs | None`, `next_retry_ns: MonoNs | None`, and `last_reason: Code | None`. Missing robot state is offline/generation0/identityNone/not_ready. Timestamps use only host monotonic time; counters saturate and generations never wrap. No host field claims detected/powered state, device time, thermal safety, or physical failure cause.
  - Acceptance: injected capture spy sees the exact passed immutable identity; loopback HTTP client returns that association with bounded complete JPEG data and cannot create `Identity` from response headers. A blocked old request followed by authenticated address/session replacement cannot publish to the new generation. Same-session-ID replacement and stale disconnect callbacks are covered. Host health reports only local observations; no fabricated device state/time. Real runtime activation test uses existing `RuntimePorts` and remains inert by default.
  - Dependency impact: required before affected T20b implementation; preserve every existing legacy assertion. Integrator requested blocked/QUIESCENT so the existing contracts owner can receive this one-document amendment. No new card or shared wiring work is requested.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Source `1abeecbc3f2aceb029e0aaded1894317dc8f82ad` completes explicit default-inert RuntimePorts activation, immutable host association/health, bounded independent HTTP capture, one serial capture loop per robot, latest-only fanout, and the read-only loopback viewer/browser client. Current registry address replaces stale profile IP; equal-ID/address/timestamp registrations still rotate the nonreused host generation. Tests cover cancellation before first turn, stale completions/disconnects, over-cap registry invalidation, bounded bodies/storage/clients, saturating counters, independent retry and backoff reset, actual authenticated FleetServer startup and eight viewers sharing one capture, actual-page five-minute outage/body/decode/selection/host-restart recovery, and socket/subscription cleanup. REQ-T20b-1 is resolved by main provider merge `4cbb85125a25d3e9c6b50d90708d63ead4655d7a`; no outstanding request or shared edit.
- Next: Submitted for integrator review. Integrator independently reviews/rebases/retests, synchronizes the plan validator, merges and releases the lane. No implementation expansion or new prerequisite card.
- Gotchas: Public runtime snapshots do not expose negotiated boot identity; use truthful LegacyIdentity. Registry association does not authenticate separate HTTP images. Host health contains host observation times/reasons only, no inferred device power/sensor/thermal state. Q007 remains explicit: standalone camera counters cannot establish device reboot identity; host viewer lifetime IDs are not device boot IDs. JPEG checks validate bounded baseline structural framing, not entropy decoding; the page decodes before replacing its last good image. Inventory is capped for the service lifetime; custom CaptureClient adapters must honor deadline/cancellation, and external subscribers own already-returned values. No robot, private configuration, physical recovery, radio or thermal claims. T12b remains untouched and quiescent.
- Checks: Isolated Python3.12.13 `host/.venv` created with `uv venv --python 3.12 host/.venv`; installed current declared `host/requirements.txt` and `host/requirements-fleet.txt` using `uv pip install --python host/.venv/bin/python -r host/requirements.txt -r host/requirements-fleet.txt`. Node `/opt/homebrew/bin/node` v26.5.0 executes actual page logic. Focused exact pytest invocation for `host/tests/camera/test_fanout.py`: **94 passed** (6.03s); unchanged shared boundary checks plus preceding focused tests: **159 passed** (7.59s). Initial full author regression: **2 failed, 1268 passed**, correctly catching camera domain imports from clients in both shared architecture assertions. Fixed owned layering by moving HTTP/page assets under camera and retaining the explicit browser launcher under clients; neither assertion changed. Subsequent full host run: **1272 passed**, 16 warnings (144.39s); one final pre-start viewer socket cleanup test was added afterward and passes focused verification. Final exact-source `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests`: **1273 passed, 16 warnings** (144.14s).
- Builds: Confirmed private `include/robot_local.h` absent without reading/copying it. With AGENTS dummy SSID/token/OTA settings, `/Users/gbernal/.platformio/penv/bin/pio`6.2.0 `run -e` for **rrv2, rrv2_wt901, rrv2_cam, rrv2_cam_nocam, rrv2_ota, rrv2_wt901_ota, rrv2_cam_ota, rrv2_cam_nocam_ota, bringup, conntest, tofinit, camtest: all12 PASS**, final exact-source matrix16.571s (prior uncached matrix95.529s). No uploads/hardware. `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`: **30 passed** (35.590s). `scripts/agent/check-ownership.sh T20b`: **PASS**,14 owned paths; `git diff --check`: **PASS**. Local `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py` reports only expected `ROADMAP/card metadata mismatch: T20b`; synchronized validation belongs to integrator, not waived as a pass.
- Branch state: `task/T20b`, `/Users/gbernal/dev/RRV2-T20b`; accepted base main `4f20ec24133bcc0ba92bd70c4c13920b643622f0`, last implementation `1abeecbc3f2aceb029e0aaded1894317dc8f82ad`. The review handoff commit follows that source commit. All intended owned changes committed; clean tree after handoff, no untracked intended output or running task-owned processes. **QUIESCENT** for integrator review/rebase/gate/merge; no outstanding blocker.

## Integrator provider resolution and resume

REQ-T20b-1 resolved by T21c merge `4cbb85125a25d3e9c6b50d90708d63ead4655d7a` on main. Existing retained branch rebased on main4f20ec2; resume original full acceptance in this worktree. No new card or ownership expansion.

## Integrator acceptance

- Accepted source `087f6aa7d7c1502bb1c59d143818e85efde0f9db`; tested main `d4b52430c2c0b9d9e87c8d4c55e687b67e787b7c`; merge `57b8afdbc8010752dfa600d03867133bca566287`.
- Explicit author quiescence and acceptance review preceded independent rebase/gate. Full host suite, all twelve firmware builds and ownership passed; worktree clean.
- Evidence: `docs/plan/integration/T20b.json`. Physical evidence remains pending where applicable.
