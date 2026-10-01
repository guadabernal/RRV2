# T20b – Add host latest-frame fanout and viewer recovery

Status: in-progress | Lane: camera | Branch: task/T20b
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

- REQ-T20b-1 | target owner: contracts, existing T21c through integrator grant | exact path: `contracts/interfaces/camera.md` | pending; no resolution SHA yet. Integrator explicitly resumed independent owned JPEG parsing/value/storage work only; changed CaptureClient signature, HostCameraHealth, and runtime binding remain blocked.
  - Required signature: change only the host capture collaborator to `async capture(identity: Identity | LegacyIdentity, url: str, deadline_ns: MonoNs, max_bytes: U32) -> Result[Jpeg]`. `CameraWorker.update_address`, `subscribe`, and `close` keep their declared signatures; name the previously unimplemented host return shape `health(robot_id: U64) -> HostCameraHealth`. Preserve native `CameraHealth` and `FrameLease` unchanged; no shared protocol type, wire payload, runtime port, or factory change.
  - Reason: independent device HTTP supplies local acquisition/frame metadata but no robot/session/boot identity. The existing `capture(url, ...) -> Jpeg` cannot populate required `Jpeg.identity` from truthful caller knowledge without an undeclared mutable identity side channel. Pass an immutable identity copied from the current authenticated registry association into each request. Use `LegacyIdentity` when the public registry view does not expose a negotiated boot identity; never infer one from URL, frame sequence, uptime, or reconnect.
  - Semantics: the returned identity records host association only. It does **not** authenticate HTTP content or prove that an unauthenticated HTTP responder is that robot. Address is replaceable discovery state. Before publishing, the worker checks its nonreused host address/connection generation and exact current identity; replacement or disconnect fences every old completion, even when a wire session ID repeats. Old disconnect callbacks consult current registry state and cannot revert a replacement address. Cancel/retire the old bounded capture before admitting the next one for that robot.
  - Host-health clarification requested in the same document: the host `HostCameraHealth` is an owner-local immutable bounded observation, distinct from native camera health, with explicit unknown/unavailable values. Proposed fields are `identity: Identity | LegacyIdentity | None`, `generation: U64`, `state: idle | capturing | backoff | offline | closed`, `inflight: bool`, `subscribers: U16`, `frames/failures/dropped: U64`, `last_frame_ns: MonoNs | None`, `next_retry_ns: MonoNs | None`, and `last_reason: Code | None`. Missing robot state is offline/generation0/identityNone/not_ready. Timestamps use only host monotonic time; counters saturate and generations never wrap. No host field claims detected/powered state, device time, thermal safety, or physical failure cause.
  - Acceptance: injected capture spy sees the exact passed immutable identity; loopback HTTP client returns that association with bounded complete JPEG data and cannot create `Identity` from response headers. A blocked old request followed by authenticated address/session replacement cannot publish to the new generation. Same-session-ID replacement and stale disconnect callbacks are covered. Host health reports only local observations; no fabricated device state/time. Real runtime activation test uses existing `RuntimePorts` and remains inert by default.
  - Dependency impact: required before affected T20b implementation; preserve every existing legacy assertion. Integrator requested blocked/QUIESCENT so the existing contracts owner can receive this one-document amendment. No new card or shared wiring work is requested.
- Check this section again on main before starting. Pending requests prevent dependent work even when the dependency list is otherwise satisfied.

## Handoff Notes

- Done: Implemented the integrator-authorized independent pieces in source commit `e400ec7`: immutable validated existing-shape Jpeg values, bounded one-deadline independent HTTP response/body parsing, and one-cache/latest-only subscriber storage with cap, loss, timeout, cancellation, close and clear/wakeup race handling. Added owned tests and `docs/camera/host-fanout.md`. HTTP parser returns identity-free body data; no requested CaptureClient signature, HostCameraHealth or runtime binding is implemented. Default factory remains inert.
- Next: REQ-T20b-1 remains unresolved and blocks the capture collaborator, health and runtime integration. After provider lands, integrator records its resolution SHA and resumes this same card. Implement one capture per robot, address/disconnect generation fencing and independent bounded recovery, validated explicit activation and loopback viewer, then complete the acceptance tests/full host suite/all12 builds/coordination/ownership review gates. No new prerequisite card.
- Gotchas: Current authenticated registry address replaces profile URL host. Registry association does not authenticate HTTP contents. Use LegacyIdentity when negotiated boot is absent; preserve Q007. JPEG checks prove bounded baseline structural framing/dimensions, not full entropy decoding; the viewer must decode before display. `LatestFrames` counts conservative retained payload slots; future worker must also bound robots and request/socket state. External callers own frames already returned to them. T12a/T20a untouched; no hardware/private configuration access.
- Checks: Isolated worktree `uv venv --python 3.12 host/.venv` created with Python3.12.13; installed this tree's `host/requirements.txt` and `host/requirements-fleet.txt`. `PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests/camera/test_fanout.py`: **58 passed** (0.11s), including real fragmented loopback/interrupted bodies. `scripts/agent/check-ownership.sh T20b`: **PASS**, seven owned paths. `git diff --check`: **PASS**. `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'`: **30 passed** (19.633s). Full host/build gates deferred to complete implementation after provider; not claimed passed.
- Branch state: `task/T20b`, `/Users/gbernal/dev/RRV2-T20b`; base main `fcb8fa4501383627917ac67f9154c82c31473422`, request `0f13df69ce83331d861fa38a24bef7c6c2d861dd`, latest source `e400ec7`. Handoff commit follows source; intended changes all committed, clean working tree after commit; no running task-owned processes. **QUIESCENT** pending REQ-T20b-1 provider and integrator resume.

## Integrator provider resolution and resume

REQ-T20b-1 resolved by T21c merge `4cbb85125a25d3e9c6b50d90708d63ead4655d7a` on main. Existing retained branch rebased on main4f20ec2; resume original full acceptance in this worktree. No new card or ownership expansion.
