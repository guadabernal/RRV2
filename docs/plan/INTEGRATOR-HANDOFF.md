# Autonomous integrator continuation

Read AGENTS.md, ROADMAP.md, INTEGRATION.md, QUESTIONS.md and the active card before continuing. The user authorized the full run without between-card review; never push, reset main, access secrets or operate hardware. Stop only when nothing is runnable.

## Accepted work

- plan/setup merged; T01a, T02a, T02b, T02c, T02d, T02e T02f, T03a and T21a done on main, independently reviewed/rebased/tested. Per-card gate commands/results are in docs/plan/integration/*.json; source map and task handoffs contain acceptance evidence.
- Latest accepted host suite: 324 passed. All twelve firmware environments passed at each merge.
- T01a required one documentation correction and passed afterward. T02a needed the resolved platformio.ini ownership amendment. No open implementation blockers. T03a REQ-T03a-1 was resolved at be0b83a with narrow ownership of host/requirements-fleet.txt to pin jsonschema==4.26.0; branch rebased on 9babbea and worker resumed. D053 records this decision.
- Coordination tests now normalize disposable fixture statuses; 23 tests pass. T21d owns foundation-test migrations after the gate (D042), in addition to other shared fixtures.

## Active work

- T21a accepted at db8b1c4f25bfb45036771d35993d35451a92c058 after independent 324 tests/all12 builds/ownership. No correction cycle.
- Active worker task_worker_t02h in /Users/gbernal/dev/RRV2-T02h on task/T02h, base main 0abfc223890e0c248cbfd46bcf329a32d66a287b. No submission/failure yet. Next T02i host config/lifecycle, T02j protocol/typed feature bindings, and T02g final seal. Foundation remains serial. T21a gate-adapters.md is the concrete interface inventory; docs alone do not satisfy the gate.
- After each worker submission, explicitly quiesce, review, publish ROADMAP review, rebase and independently rerun full gates. Main cannot advance between testing and merge. Stop only when nothing runnable; after gate occupy distinct ready lanes (runtime three child slots).

## Local session helpers (optional, not required repository tools)

The standard repository launch/ownership/release tools remain authoritative. Temporary helpers under /tmp survive this local session but are not portable deliverables:

- /tmp/rrv2-plan-status.py: read lane readiness or update a ROADMAP row; optional third argument card updates a quiesced card.
- /tmp/rrv2-integration-gate.py <absolute worktree> <TaskID>: asserts no private files, runs exact full host suite and all12 dummy builds plus ownership, logs /tmp/rrv2-integration/<ID>/<SHA>/{results.json,*.log}. Uses the worker isolated host/.venv.
- /tmp/rrv2-finish-card.py <TaskID>: use ONLY after independent acceptance review and author quiescence. Checks clean worktree/main and all14 gate results against unchanged main, merges --no-ff, annotates card done, copies gate JSON, updates dependent readiness and validates plan. It leaves coordination edits UNCOMMITTED for integrator review and accepted decision entries. Then commit docs/plan, remove clean worktree, release lane while merged branch exists.

Fresh worktrees use `uv venv --python 3.12 host/.venv` and declared requirements; installed Python is managed by uv, not necessarily on PATH. Existing private files in the primary checkout are never opened or copied. No implementation worker uses another worktree environment.

## Accepted T03a contract context

Integrator requested maintained offline Draft 2020-12 validation (not a custom subset evaluator), explicit schema meta-validation, and a named deterministic Python canonical JSON profile with golden bytes; receivers hash exact delivered bytes without reserializing. No runtime loader in this card. The accepted schema includes radio settings required by T10a, all legacy Profile numeric/bool controller fields, explicit per-robot ToF role IDs and a documented camera_url discovery migration disposition. Examples are synthetic/unvalidated; hardware variants are separate from historical robot labels. No submitted-review failure yet.

## T21a/T02g early integration audit

T06a and T19a start before T21b negotiation, so local diagnostic identity/ring replay and camera recovery cannot require newly activated wire negotiation. T04a implements transaction codecs; T21b implements opt-in negotiation. T21a freezes exact types/layouts/ownership and dormant compatible codecs; its callable contracts must distinguish existing adapters from T02g wiring obligations. Current app camera start remains sensor-success-gated; T02g must provide a behavior-preserving owner hook enabling T19a to change that policy without app edits. Firmware build discovery still needs future estimation/navigation directories. Shared foundation characterizations must remain capability-aware rather than permanently forbidding intentional downstream behavior. These are audit inputs, not permission to start later cards.

T21a gate audit required three new serial foundation cards (D057), now 64 cards / 13 foundation. T02h firmware boot/discovery, T02i immutable config and host lifecycle ports, T02j protocol-policy bindings; T02g verifies all and remains the release gate. Current codec author checks: 324 host tests and all12 builds passed; awaiting stable final contract review/handoff before quiescence. No submitted review failure.

T02j also owns narrow control service, sensor stamp and host feature adapters plus app binding, to resolve the final typed feature-delivery gap. No v2 behavior is activated by those adapters; expected implementation over the card budget must produce another serial split request.
