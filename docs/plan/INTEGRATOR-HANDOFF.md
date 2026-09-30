# Autonomous integrator continuation

Read AGENTS.md, ROADMAP.md, INTEGRATION.md, QUESTIONS.md and the active card before continuing. The user authorized the full run without between-card review; never push, reset main, access secrets or operate hardware. Stop only when nothing is runnable.

## Accepted work

- plan/setup merged; T01a, T02a, T02b, T02c, T02d, T02e and T02f done on main, independently reviewed/rebased/tested. Per-card gate commands/results are in docs/plan/integration/*.json; source map and task handoffs contain acceptance evidence.
- Latest accepted host suite: 188 passed. All twelve firmware environments passed at each merge.
- T01a required one documentation correction and passed afterward. T02a needed the resolved platformio.ini ownership amendment. No open implementation blockers. T03a REQ-T03a-1 was resolved at be0b83a with narrow ownership of host/requirements-fleet.txt to pin jsonschema==4.26.0; branch rebased on 9babbea and worker resumed. D053 records this decision.
- Coordination tests now normalize disposable fixture statuses; 23 tests pass. T21d owns foundation-test migrations after the gate (D042), in addition to other shared fixtures.

## Active work

- T03a: task_worker_t03a, /Users/gbernal/dev/RRV2-T03a, task/T03a. Worker is implementing; no submission or failed review yet. Sole worker in the serial foundation.
- After submission, explicitly quiesce, review acceptance, publish review status on main, rebase task branch onto main, independently rerun full pytest/all12 builds/ownership. Main must not advance between validation and merge. Return failures once; second failed review blocks.
- Continue foundation T21a → T02g, then eligible distinct post-gate lanes (runtime offers three child slots beside integrator).

## Local session helpers (optional, not required repository tools)

The standard repository launch/ownership/release tools remain authoritative. Temporary helpers under /tmp survive this local session but are not portable deliverables:

- /tmp/rrv2-plan-status.py: read lane readiness or update a ROADMAP row; optional third argument card updates a quiesced card.
- /tmp/rrv2-integration-gate.py <absolute worktree> <TaskID>: asserts no private files, runs exact full host suite and all12 dummy builds plus ownership, logs /tmp/rrv2-integration/<ID>/<SHA>/{results.json,*.log}. Uses the worker isolated host/.venv.
- /tmp/rrv2-finish-card.py <TaskID>: use ONLY after independent acceptance review and author quiescence. Checks clean worktree/main and all14 gate results against unchanged main, merges --no-ff, annotates card done, copies gate JSON, updates dependent readiness and validates plan. It leaves coordination edits UNCOMMITTED for integrator review and accepted decision entries. Then commit docs/plan, remove clean worktree, release lane while merged branch exists.

Fresh worktrees use `uv venv --python 3.12 host/.venv` and declared requirements; installed Python is managed by uv, not necessarily on PATH. Existing private files in the primary checkout are never opened or copied. No implementation worker uses another worktree environment.

## Current T03a review context

Integrator requested maintained offline Draft 2020-12 validation (not a custom subset evaluator), explicit schema meta-validation, and a named deterministic Python canonical JSON profile with golden bytes; receivers hash exact delivered bytes without reserializing. No runtime loader in this card. Worker is adding radio settings required by T10a, preserving all legacy Profile numeric/bool controller fields, explicit per-robot ToF role IDs and a documented camera_url discovery migration disposition. Examples are synthetic/unvalidated; hardware variants are separate from historical robot labels. No submitted-review failure yet.
