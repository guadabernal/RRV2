# Agent coordination tools

Read AGENTS.md and docs/plan/INTEGRATION.md first. One integrator runs the merge
helpers from main; workers use only launch/ownership tools as assigned. No helper
uploads firmware, operates hardware, pushes, resets main or reads private files.

- `new-task.sh T06a`: reserve a ready lane and create its worktree from local main.
- `check-ownership.sh T06a`: check committed/dirty/untracked paths against main's card.
- `rrv2-plan-status.py`: show dependency-ready cards and occupied lanes.
- `rrv2-plan-status.py T06a review`: update ROADMAP only, for the integrator to commit.
  `--card` additionally edits the card and requires explicit author quiescence.
- `rrv2-integration-gate.py ../RRV2-T06a T06a`: after author quiescence and rebase,
  run exact host regression, all twelve non-operational builds and ownership.
  Requires a clean task branch containing current main and no private header/config.
  Logs go under the system temporary directory's `rrv2-integration/T06a/<SHA>`;
  the printed path is authoritative. Ref/dirty-state changes invalidate the gate.
- `rrv2-finish-card.py T06a --reviewed --quiescent`: only after actual acceptance
  review and explicit author quiescence. Verify exact successful gate commands and
  current source/main SHAs, rerun ownership, merge one branch, mark it done, copy
  evidence into docs/plan/integration and refresh readiness. It deliberately leaves
  coordination edits uncommitted: append accepted decisions/handoff, inspect and
  commit them, remove the clean worktree without force, then use
  `coordination.py release T06a`. It does not rebase or replace human/agent review.

Run Python helpers with `PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/<name>`.
The three `rrv2-*` tools were promoted from the autonomous run's /tmp helpers after
T02g. Their repository-relative paths and refusal checks remove the dependency on
one checkout location or chat history. `history/*.py.txt` preserves completed plan
migration helpers as non-runnable reference; never rerun those applied changes.

Verification:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'
```

Helper tests create disposable repositories, including failed/stale/wrong-command
and ownership-violating gate reports. They fake build processes only in those
fixtures; real acceptance always requires the full gate in the task worktree.
