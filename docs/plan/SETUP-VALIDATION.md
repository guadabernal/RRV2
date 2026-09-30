# plan/setup validation — 2026-09-30

Scope: planning and coordination files only, based on main commit `c40581c60974a68721cb792c83fde3664613947e`. No restructuring card has been started and no implementation worktree has been created in this repository. Coordination helper tests use disposable repositories in the temporary directory.

| Check | Result |
|---|---|
| Original tasks 1–21 represented | Pass: all 21 map to one or more cards in ROADMAP. |
| Subtask completeness | Pass: 61 cards with explicit Owns, dependencies, context/findings, acceptance tests, exclusions, and handoff sections. |
| Dependency graph | Pass: acyclic; ten-task serial Phase 0; every later card depends transitively on T02g; each lane has a serial chain. |
| ROADMAP consistency | Pass: status metadata, original-task mapping, every Mermaid edge, and overlap table checked against cards. |
| Concurrent ownership | Pass: zero shared owned paths across all 21 post-gate lane pairs; proof table in ROADMAP. |
| Coordination behavior | Pass: 23 automated tests, including disposable Git worktrees and executable shell entry points. |
| Shell syntax | Pass for new-task.sh and check-ownership.sh. |
| Application/firmware implementation | Unchanged; no project task implemented. |
| Hardware validation | Not performed; physical outcomes remain pending. |

Commands executed for this setup:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'
bash -n scripts/agent/new-task.sh scripts/agent/check-ownership.sh
```

The 23 helper tests cover bootstrap before plan integration, starting from main rather than the caller's branch, committed in-progress status, independent lanes, same-lane exclusion, Phase 0 exclusion, symbolic path overlaps, pending dependencies, scheduler locks, untracked/outside edits, rename source paths, staged edits masked by unstaged reversals, task allowlist tampering, unrelated main advances, release/merge/cleanup requirements, shell usage, complete plan validation, missing coverage, stale Mermaid/overlap tables, and sole-author task-card status handling.

The previously observed application baseline is 66 host tests passing after allowing loopback sockets; a sandbox-only run had 17 bind-permission failures. That evidence is retained in AGENTS.md. Application tests and firmware builds were not rerun for documentation/coordination-only setup; future implementation and integration cards must run the full gate specified there.

Remaining design decisions are explicitly scoped: T14c selects a pose-graph backend before T14d; physical memory/timing/RF/thermal results remain human qualification inputs. There are no known unresolved concurrent ownership conflicts. Larger research work has been divided into bounded cards; agents must request a split if actual source surface exceeds the documented session budget.

## Codex worker setup follow-up — 2026-09-30

Added `.codex/config.toml` and `.codex/agents/task_worker.toml`; clarified that the same designated foundation agent handles the entire serial chain, capped scheduling at four spawned workers, and documented integrator-serialized direct worktree creation. No task branch or worker was started.

- Reran the plan validator: 61 cards, all 21 original tasks covered, valid dependencies and zero cross-lane ownership conflicts.
- Reran all 23 coordination tests and shell syntax checks: passed.
- Parsed both configuration files using Python 3.12 `tomllib`; asserted the exact requested concurrency, model, reasoning, sandbox settings and required worker instructions: passed.
- Installed Codex CLI 0.154.0 accepted `agents.max_threads=4` and `agents.max_depth=1` overrides in a read-only `features list` smoke check. No runtime scheduling or model invocation was exercised; TOML validity and CLI parsing do not prove runtime depth enforcement. Worker instructions independently prohibit delegation.
- Application tests and firmware builds remain unexecuted for this configuration/documentation-only follow-up. The earlier application baseline and mandatory implementation gates above are unchanged.
