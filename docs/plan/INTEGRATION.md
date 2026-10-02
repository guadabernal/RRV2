# Integrator procedure

## Current user stopping point

Complete only T21d M20 → T11c → T18a → T18b and required contracts merges. Defer remaining mapping/navigation/coordination/validation and later client cards; preserve T13b clean committed checkpoint paused. After T18b merge, run full host/all12 gate once on merged main, write HANDOFF-TO-USER.md, and stop. This supersedes the older continue-until-nothing-runnable instruction below.

## Roles and bootstrap

Exactly one integrator manages main, scheduling, shared planning files, and merges. Coding agents never merge main. The integrator may be an explicitly assigned agent or a human; task assignment is not integrator authorization.

### Authorized autonomous run (2026-09-30)

The user assigned the integrator to run every runnable card without between-card human review. `plan/setup` has been merged into main. Spawn one task_worker session per foundation card, serially, preserving continuity through the committed source index and handoffs. This latest instruction supersedes the earlier requirement for one persistent agent identity across Phase 0; the foundation role remains exclusive. After T02g, keep dependency-ready distinct lanes occupied within runtime capacity (currently three child workers plus the integrator).

Latest user steering: after T02g merges, commit the integration/status/finish helpers from /tmp under scripts/agent and reference their repository paths in INTEGRATOR-HANDOFF.md. Archive any historical migration helpers for provenance; do not rerun completed splits. No more scaffolding splits/prerequisite cards: keep required acceptance, implement its minimum, and collect optional follow-ups in QUESTIONS.md. Continue an existing card across sessions or amend its exact ownership rather than splitting it for size. Prioritize network resilience T06–T09, camera T19–T20, and teleop T18/control prerequisites; mapping/navigation run only as necessary dependencies until those goals advance. This overrides older sizing/split guidance, not acceptance or ownership safeguards.

Independently review acceptance, rebase and rerun the full tests/builds/ownership gate before each merge. Return a failed submission to its worker once with concrete failures; if its correction still fails, record the evidence and mark it blocked. Continue other eligible lanes. Keep human questions and pending physical validation in QUESTIONS.md, without stopping runnable software work. Process contract requests through the owned contracts workflow. Never push, force-push, reset main, read/copy secrets, or operate hardware. Stop the run only when no task is runnable; preserve blocked worktrees and report done/blocked/questions. After context compaction, reread ROADMAP, applicable cards and this procedure.

First review and land `plan/setup` on main. No implementation worktree should be created from plan/setup. `new-task.sh` deliberately reads the card and dependencies from **current local main** and fails while this plan is absent there. There is no implicit fetch/pull and no remote is assumed. This setup delivery itself does not merge to main.

Read AGENTS.md and ROADMAP. Run the plan validator and coordination-script tests before accepting this structure. T01a is the only initially ready card. All subsequent task readiness is derived from dependencies being done on main, not from elapsed time or the existence of another task branch.

Designate one foundation worker for the entire Phase 0 chain: original tasks 1–3, T21a, and T02g. Assign one card per session/worktree and integrate it before assigning the next. After the gate, dispatch at most four spawned workers in distinct eligible lanes. `.codex/config.toml` sets `max_threads = 4` and `max_depth = 1`; `.codex/agents/task_worker.toml` selects `gpt-6-astra`, high reasoning, and workspace-write, and explicitly prohibits child delegation. These files configure future implementation; setup itself does not launch workers. Custom agent TOML files under `.codex/agents/` follow the [official Codex subagent configuration](https://learn.chatgpt.com/docs/agent-configuration/subagents).

## Starting and resuming a task

From the repository root:

```bash
scripts/agent/new-task.sh T01a
```

This creates `../RRV2-T01a` on `task/T01a` at the exact current main SHA, updates its card to in-progress, and commits that coordination-only start change. It reserves the lane under the common Git directory's `rrv2-agent-lanes/` and uses a short-lived `rrv2-agent-start.lock` directory to serialize concurrent launch attempts. The helper also checks active task worktrees and unmerged task branches, so bypassing the launcher does not grant a second lease.

The task branch owns only its card and assigned implementation paths. The integrator immediately publishes in-progress status in **ROADMAP only**, in an integrator coordination commit. Do not edit the main copy of an actively authored card or copy Handoff Notes prematurely: that would create two concurrent writers of the same path. Until merge, main's card remains todo/ready and the active branch owns its current status/handoff. The validator permits this specific ledger-ahead-of-card state. Dependency completion still requires a done card on main, never just a ROADMAP claim.

For a paused task, resume the existing worktree/branch and read its committed handoff; do not run new-task again. A blocked or review task continues to occupy its lane. Inspect stale leases/locks rather than auto-deleting them. Never clear a lease while its task worktree or unmerged work exists.

### Direct startup by task_worker

The configured worker can create its own worktree before editing, as requested:

```bash
git worktree add ../RRV2-<TASK_ID> -b task/<TASK_ID> main
```

Substitute the assigned ID. Before dispatch, the sole integrator verifies dependencies and card metadata on main, inspects ROADMAP, active worktrees, unmerged task branches and lane leases, and grants one exclusive lane assignment. The integrator serializes this startup: do not dispatch another startup or invoke the helper until the first worker has reported its created worktree and committed in-progress card, or has explicitly relinquished the assignment. Publish ROADMAP status only after that report. This direct path has no helper-created lease; the worktree/unmerged branch and integrator assignment hold the lane, and subsequent helper launches detect that branch. Resume an existing helper-created worktree instead of creating another. Never mix uncoordinated direct and helper starts.

Sibling worktrees and the shared Git directory may be outside a workspace-write session's permitted roots. Use the environment's approval mechanism for creation and start/resume the worker with its assigned worktree as the workspace; obtain access to the shared Git metadata if required. A worker must report permission blockers, never fall back to editing the primary checkout. No permissions, actual worktrees, or implementation assignments are granted by merely adding this configuration.

## Shared contract requests

Only the contracts lane edits the shared schemas, protocol codecs, legacy shared fixtures, dependencies, or application composition after Phase 0. Other lanes commit a request in their own card and mark it blocked. The integrator mirrors blocked status in ROADMAP only. A card amendment requires the author to stop editing explicitly; resume only after the amendment is on main and the task branch has rebased.

The integrator resolves a request through an existing contracts card with narrow explicit ownership and acceptance amendments. For an active author, first obtain quiescence, amend metadata on main, then rebase and resume. Update graph and overlap checks if dependencies or ownership change. The current user instruction prohibits new scaffolding/prerequisite cards. No implementation branch widens its own metadata.

Land compatibility scaffolding/contracts before dependent implementation. Do not approve a contract patch that requires simultaneously merging a still-failing dependent branch. Use versioned capabilities and explicit legacy/new test modes. Rebase the blocked task after the contract change, record its resolution SHA, and resume. T14d additionally requires T14c's approved solver/dependency decision; dependency completion does not clear an unresolved request automatically.

Composition paths (`src/main.cpp`, `src/app/**`, `host/rrv2/runtime/**`) are shared-contract owner paths. Feature lanes add behavior through Phase 0 interfaces. They must request a composition change if the hook is insufficient. Parent package files are not implicitly owned with child directories.

## Merge exactly one branch at a time

1. Inspect the branch's card, decisions, acceptance evidence, diff, and unresolved requests. Mirror `review` status in ROADMAP only when the submitted checks pass. Explicitly quiesce the task author for the integration window; only the integrator may then rebase/update the branch. Do not merge a branch with uncommitted work or unresolved requests.
2. In that task's worktree, `git rebase main`. Resolve only within owned paths. A conflict outside ownership goes back to the appropriate owner/integrator. Do not combine concurrent feature branches before review.
3. Run the **exact full pytest command and all twelve PlatformIO builds in AGENTS.md** after the rebase. Socket permissions and dependency downloads must be available. Never waive a test on the basis of the earlier 66-pass baseline. For human-in-loop cards, verify tooling/simulated tests and keep physical measurements pending.
4. Run `scripts/agent/check-ownership.sh <TaskID>` from the task worktree. It checks committed changes since merge-base(main, HEAD), staged/unstaged changes, untracked files, rename source/destination, and immutable assignment metadata against main. Commit final handoff/test evidence, rerun the check, and require `git status --porcelain` to be empty.
5. In the integrator's main worktree, confirm main is unchanged since validation (compare its SHA to the rebased task's parent main SHA). If main advanced, return to step 2. Then `git merge --no-ff task/<TaskID>` with an integration message containing the task ID and validation reference. Never auto-merge multiple branches.
6. With the task author still quiescent, in a coordination-only main commit set the merged task card and ROADMAP to `done`, record merge/validation provenance, append accepted entries to canonical DECISIONS.md, and resolve requests. Mark newly eligible unstarted cards ready. Never amend another active card as part of this step. Human outcomes remain pending separately. Run `python3 scripts/agent/validate-plan.py`; update the overlap table if cards/ownership changed.
7. Remove the clean task worktree with `git worktree remove ../RRV2-<TaskID>`. Use no force flag. While the merged branch still exists, run `python3 scripts/agent/coordination.py release <TaskID>` from main. It verifies done status, absence of the worktree, and merged ancestry before removing the lane lease. Then optionally `git branch -d task/<TaskID>`.

Retain review/check output in the task Handoff Notes or its owned documentation, not unowned generated files. Lane ownership remains exclusive until this cleanup finishes. Integration scheduling can interleave eligible cards from different lanes; dependency order always wins.

## Repository integration helpers

The former temporary tools now live in [scripts/agent/README.md](../../scripts/agent/README.md). Use `python3 scripts/agent/rrv2-plan-status.py` for readiness/status; after explicit author quiescence and rebase, run `python3 scripts/agent/rrv2-integration-gate.py ../RRV2-<ID> <ID>`. After acceptance review and successful checks, `python3 scripts/agent/rrv2-finish-card.py <ID> --reviewed --quiescent` performs one guarded merge and leaves coordination edits for review/commit. It does not replace the steps above. Exact successful commands, clean trees, current main/source SHAs, and ownership are verified; ref changes invalidate the gate. After committing accepted decisions/handoff, remove the clean worktree and release its lane normally. Historical migration scripts are non-runnable archival snapshots only.

## Status semantics

| Status | Meaning |
|---|---|
| todo | Planned; dependencies may be incomplete. |
| ready | Dependencies done on main, requests resolved, not started. |
| in-progress | Assigned worktree exists; lane occupied. |
| review | Committed submission passes author checks; integrator has not merged. |
| blocked | Named request/environmental prerequisite prevents progress; lane still occupied. |
| deferred | User postponed this scope; cannot launch, never satisfies a dependency. A retained unmerged checkpoint still holds its lane. |
| done | Integrator merged and recorded the task's acceptance evidence on main. |

The launcher accepts todo as well as ready if actual dependency statuses are done, but the integrator should keep ready statuses current. Never mark a parent task complete to bypass an unmet dependency. Cross-lane changes requested after initial implementation use the existing owner card under the amendment procedure above.

## Ownership grammar and validation

Cards are the source of truth. Owns permits exact relative paths and recursive directory prefixes ending `/**` only; this deliberately avoids ambiguous overlapping glob semantics. `directory/**` includes descendants, not a file named `directory`. Deletions and both sides of renames require ownership. Tests have lane-local directories; shared fixtures have a single owner. Task cards and decision inboxes belong only to their task.

The validator checks all original tasks 1–21 are covered, card metadata and acceptance sections, dependency acyclicity, a serial chain within every lane, the Phase 0 gate, Mermaid edge equality, ROADMAP statuses/mapping, and path intersections for every concurrently eligible cross-lane card pair. It prints a lane-pair overlap table. No two concurrently runnable cards may intersect. All cards in a lane remain serial even if their precise file sets do not overlap.

```bash
PYTHONDONTWRITEBYTECODE=1 python3 scripts/agent/validate-plan.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/agent -p 'test_*.py'
```

Script tests create disposable Git repositories/worktrees in the temporary directory; they never start application services or modify this repository's branches. Do not run new-task against the real repository as a setup smoke test: doing so would begin an implementation assignment.

## Scope and failure handling

No broad framework upgrade, live hardware operation, network reconfiguration, or deployment is implicit. Defects found outside a card become requests. Extraction failures are fixed within extraction before downstream work starts. If a task exceeds its session budget, commit a precise handoff and continue the same card; implement the minimum complete acceptance and collect optional follow-ups in QUESTIONS.md. Do not split scaffolding or add prerequisite cards.

Planned uncertainty: pose-graph solver/dependency selection (T14c), ESP32 resource budgets, physical stopping distances, radio configuration results, and camera heat/power behavior. These have explicit cards or human procedures. None authorizes overlapping ownership or skipping acceptance.

## Supplemental work on an already accepted owner card

When a later request needs a done owner and no new cards are allowed, retain its initial done status and accepted dependency evidence on main. Add a named maintenance section to that same card and an explicit supplemental assignment row in ROADMAP. The requester remains blocked until its resolution SHA; old dependency completion does not resolve the new request. New required acceptance is recorded in the maintenance section and cannot be claimed from the initial gate.

The integrator must verify the earlier branch is fully merged, no owner worktree or lease remains, and all overlapping authors are explicitly quiescent. Reattach the retained task branch with `git worktree add ../RRV2-ID task/ID`, then fast-forward it to current main with `git merge --ff-only main` (never reset). Reserve its existing lane in the common Git lane ledger, record the exact main base, and commit the branch-local card status in-progress and maintenance handoff. This is a serialized integrator resumption, not new-task and not author permission to merge main. Never reuse an unmerged branch or displace a lease.

While this maintenance is active, main's original card/status remains done with its supplemental status visible in ROADMAP/card maintenance section; the worker's local status progresses in-progress→review/blocked. Only the maintenance section is updated on main while its worker is active. The worktree/lease blocks new lane assignments, and overlapping requesters remain quiescent. Existing acceptance prose and proofs remain archived; archive the previous integration JSON as ID-initial.json before the next finish helper writes ID.json. After explicit quiescence, use the unchanged rebase/full suite/all12/ownership/stable-ref/finish gates, append supplemental acceptance provenance, update supplemental status done, remove the tree and release. A failed supplemental gate follows the same one-correction rule.
