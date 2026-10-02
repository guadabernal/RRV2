# RRV2 agent implementation rules

## Read first, every session

Read this file, then [docs/plan/ROADMAP.md](docs/plan/ROADMAP.md), then your assigned task card in `docs/plan/tasks/`. Nothing from chat history is assumed known. Next read the card's context paths, [DECISIONS.md](docs/plan/DECISIONS.md), and [INTEGRATION.md](docs/plan/INTEGRATION.md). Before extraction references move, use baseline commit `c40581c`; afterward consult `docs/plan/SOURCE-MAP.md`, created by T01a and maintained through Phase 0.

This setup commit creates planning and coordination files only. A card existing is not authorization to start it: dependencies must be done on main and the integrator must assign it. Do not implement unassigned tasks, operate robots, or expand a task to fix unrelated findings.

## Current autonomous-run priorities

Latest user stopping point overrides all broader scheduling below: finish only T11c → T18a → T18b plus necessary contracts merges. No new mapping/navigation/coordination/validation cards. T13b remains at a clean committed paused checkpoint. After T18b merge, run full host/all12 gate once, write docs/plan/HANDOFF-TO-USER.md and stop. Deferred cards cannot launch without a later explicit integrator assignment authorized by the user.

The user's latest instruction supersedes older per-card sizing/split paragraphs: do not create more scaffolding splits or prerequisite cards. Implement the smallest coherent change that meets every assigned acceptance criterion. Record optional follow-ups in your card for the integrator to collect in docs/plan/QUESTIONS.md. Required acceptance is never waived; use a committed handoff to continue the same card across sessions if necessary, and request exact owner/contract amendments for required outside-path work.

After T02g, prioritize network resilience (T06–T09), camera recovery (T19–T20), and standalone teleop (T18, with its control prerequisites). Advance mapping/navigation only as required to unblock those goals before scheduling their remaining work. Dependencies and exclusive ownership still apply. The integration helpers are committed under scripts/agent; the integrator uses the commands documented in scripts/agent/README.md and INTEGRATOR-HANDOFF.md.

## Worktree and ownership

- Work only in your assigned `../RRV2-Txxa` worktree on `task/Txxa`. Never merge into main, push main, edit another worktree, or amend another agent's commits.
- After the integrator lands this plan on main, prefer `scripts/agent/new-task.sh Txxa`: it creates the branch from current local main, commits the card's in-progress status, and reserves the lane. A `task_worker` may instead create its assigned worktree directly under the serialized assignment procedure in INTEGRATION.md. Never run both startup paths for the same assignment.
- Phase 0 belongs to **one designated foundation agent** across the entire sequence, including original tasks 1–3. It handles one card/worktree at a time, handing each branch to the integrator before continuing; resumed sessions read the committed handoff. No other lane starts until T02g is done on main. After that, at most one active/review/blocked task per lane. An unmerged branch retains its lane until integrated and cleaned up.
- Project settings permit at most four spawned workers; workers must not spawn children. The integrator chooses up to four dependency-ready, distinct lanes and remains the sole merger. Configuration limits do not override dependencies or ownership.
- Only edit paths in your card's **Owns (may edit)** list, including tests and documentation. Directory globs have the form `directory/**`; they do not authorize editing the parent directory's `__init__.py` or adjacent files.
- Assignment metadata and Owns lists are authoritative on main. Never widen your own allowlist, rewrite dependencies, or change acceptance criteria. The checker compares against main, including deleted and renamed paths.
- If an outside change is needed, especially to protocol, configuration schema, shared fixtures, dependencies, or app wiring, stop affected implementation and add `REQ-<TaskID>-N` to your card's **Blocked / Requests**. Specify target owner, exact paths, proposed interface, reason, acceptance test, and dependency impact. Commit the request and mark the card blocked. Resume only after an integrator-approved change lands on main and the request records its resolution SHA.
- Extraction/refactor cards tagged `no-behavior-change` must not change timeouts, scheduling, motor behavior, frame bytes, recovery policy, sensor power, or algorithm results. Known bugs are recorded for later behavior cards.
- Existing secrets in ignored `include/robot_local.h` and `configs/fleet.local.json` are never task output. Do not copy secrets to worktrees, capture them in logs, or commit them. Configuration examples and build credentials must be non-operational.
- One integrator owns ROADMAP, BOUNDARIES.md, the canonical decision log, integration rules, coordination scripts, and `.codex/**`. Shared code/contracts belong to the contracts lane after Phase 0. A request does not grant the requester permission to edit those files.

## End of session and context handoff

Before ending a session or when context is getting long, update your card's **Handoff Notes** with done / next / gotchas / exact branch state. Record the base main SHA, last implementation commit, commands and outcomes, dirty/untracked files, outstanding requests, and precise next action. Commit the card and all intended owned changes; never hide unfinished work or mark a skipped check passed.

Record design decisions in your task's `docs/plan/decisions/<TaskID>/DECISIONS.md` (already in Owns). This is the task-scoped append-only DECISIONS.md inbox. The integrator alone appends accepted decisions to `docs/plan/DECISIONS.md` with provenance; this avoids every parallel agent editing the same log. Do not rewrite accepted decisions; append a superseding entry.

Set the branch-local card to `review` only when acceptance and checks pass. Use `blocked` for unresolved requests/environmental prerequisites, or retain `in-progress` with a complete handoff. Only the integrator sets `done` after merging. While you are active the integrator updates ROADMAP only; you are the sole writer of your card. Before merge or a card amendment, explicitly quiesce the task author so the integrator never edits the same path concurrently. Task branches never edit ROADMAP.

## Tests and builds

Run from your worktree root. Worktrees do not copy ignored virtual environments: create an isolated Python environment and install the current repository's declared test dependencies before running. The pre-packaging baseline uses `host/requirements.txt` and `host/requirements-fleet.txt`; Python 3.12 with Tk 8.6+ is the intended GUI environment. Do not mutate another worktree's environment.

The full host suite also executes the embedded camera page JavaScript with Node.js once T20a lands. Install Node.js on PATH; the validated local test runner is **v26.5.0** (`node --version`). This is a test prerequisite, not a robot or host runtime dependency. Tests must report a missing runner as an environment failure, never silently skip browser-logic checks. T21c owns reproducible CI provisioning of this runner.

After T21c packaging, the preferred clean-worktree setup installs the project itself and the locked declared dependencies:

```bash
UV_PROJECT_ENVIRONMENT=host/.venv uv sync --locked --python 3.12 --all-groups
```

If using the exported requirements instead, also install the local project into that same environment with `uv pip install --python host/.venv/bin/python --no-deps -e .`. The exports omit the project itself. Without that install, standalone CLI subprocess tests cannot import `rrv2` even when pytest's own import path works; this is incomplete environment setup, not a product failure. Never copy another worktree's environment.

Exact full host regression command (baseline: **66 passed**, 324 existing dependency warnings):

```bash
PYTHONDONTWRITEBYTECODE=1 host/.venv/bin/python -m pytest -q -p no:cacheprovider --disable-warnings host/tests
```

The tests open loopback sockets for simulated robots. A restricted sandbox produced **17 false failures** with `PermissionError: operation not permitted` binding `127.0.0.1`; rerunning with socket permission produced 66 passes. Request the environment's required socket/command permission, then rerun the same command. Do not change the tests or mark those failures as product defects. Never drive a physical robot to substitute for a failed simulator test.

Use these non-operational settings in a worktree with no private `include/robot_local.h`. First confirm that header is absent; if it is present, ask the integrator for a clean build worktree rather than overwriting it. Do not print its contents.

```bash
export RRV2_OTA_PASSWORD=rrv2-build-check-only
export PLATFORMIO_BUILD_FLAGS='-DRRV2_WIFI_SSID=\"rrv2-build-check\" -DRRV2_FLEET_TOKEN=\"00000000000000000000000000000000\" -DRRV2_OTA_PASSWORD=\"rrv2-build-check-only\"'

# Every production board/IMU/camera variant:
pio run -e rrv2
pio run -e rrv2_wt901
pio run -e rrv2_cam
pio run -e rrv2_cam_nocam

# OTA build variants (build only; never add -t upload):
pio run -e rrv2_ota
pio run -e rrv2_wt901_ota
pio run -e rrv2_cam_ota
pio run -e rrv2_cam_nocam_ota

# Bench/diagnostic firmware regression builds:
pio run -e bringup
pio run -e conntest
pio run -e tofinit
pio run -e camtest
```

PlatformIO/framework downloads may require network permission. Record exact environmental failures rather than skipping environments. Tests/builds generate ignored outputs and never authorize hardware upload or motion.

Coordination checks (the plan validator runs on the integrator's synchronized tree; a task-local status may intentionally be ahead of ROADMAP):

```bash
PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'
scripts/agent/check-ownership.sh Txxa
```

## Definition of done

Acceptance criteria are met with meaningful new tests; the full host suite passes; all twelve firmware environments build; diff and untracked intended changes stay within Owns; handoff and decision notes are committed; requests are resolved with main SHAs; and the integrator has reviewed, rebased, checked, and merged the branch. A task author reaching these checks submits `review`, not `done`.

Tasks tagged `human-in-loop` produce tooling, fake-device tests, and procedures only. Never claim physical calibration, radio/conference validation, stopping-distance measurements, thermal safety, or real multi-robot operation from simulation or compilation. Physical outcomes remain explicitly pending; human evidence is tracked separately from completion of the tooling card.
