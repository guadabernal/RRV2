# Project state saved on 2026-10-29

The default branch, `cleanup/handoff`, contains the integrated application and this backup record. The application code is unchanged from `126683a4f716bfde56fa6d12c20df14a11a144e3`. The project remains paused and incomplete. Publishing this backup does not establish software acceptance or hardware qualification.

The [progress review](reports/progress-review-20261022.md) records delivered components, unfinished cards, and candidate limitations as of October 22. The [backup manifest](backup-manifest.json) identifies the saved branches, candidate snapshots, and exact copies of management records. The original [manager handoff](../../MANAGER_HANDOFF.md) is also committed without changes.

## Saved work

All existing local branches and tags are included in the initial private upload. The `stable` branch preserves the old stable code, and `task/T13b` preserves the historical T13b planning commits.

The 111 branches under `backup/2026-10-29/` contain snapshots of dirty author and reviewer worktrees. These include historical intermediate copies as well as current candidates. They are unreviewed archives, not 111 accepted features. Their source worktrees, original branches, base commits, and snapshot commits are in the manifest. Original worktree files and indexes remain unchanged.

The latest unfinished candidates are on these branches:

- `backup/2026-10-29/worktrees/clients-current-integration`.
- `backup/2026-10-29/worktrees/shared-recovery-fixture-fix`.
- `backup/2026-10-29/worktrees/native-shared-bridge`.

A fresh clone fetches the remote branches. To inspect a candidate, switch to its corresponding remote branch in a separate worktree. Do not merge archived candidates wholesale into the integrated application.

## Local-only material

Raw captures, private robot configuration, environments, build output, and the full stable checkout archive remain local. GitHub is a source and selected project-state backup, not a complete disk backup. Historical reports link to additional local evidence that is not included unless the manifest lists it.

The October 22 records are preserved verbatim. Their statements about unpublished work and the old sibling folders describe that date. On October 29, the T13b worktree was removed while its branch was retained, and the stable checkout moved to `data/archives/rrv2-stable-20261029`. This GitHub publication is a later action. The paused-state frontier still points to the accepted application commit; the backup adds documentation only.
