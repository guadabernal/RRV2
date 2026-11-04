# Project state saved on 2026-10-29

`main` contains the integrated application and this record. The application code is unchanged from `126683a4f716bfde56fa6d12c20df14a11a144e3`. The project remains paused and incomplete. This record does not establish software acceptance or hardware qualification.

The [progress review](reports/progress-review-20261022.md) records delivered components, unfinished cards, and candidate limitations as of October 22. The original [manager handoff](../../MANAGER_HANDOFF.md) is also committed without changes.

## Saved work

On 2026-11-04 the GitHub repository was reduced to the single `main` branch. The old `stable` code remains in `main` history at `c40581c`. Every other branch was deleted from GitHub and is kept only in the local Git bundle `RRV2-archive-2026-11-04.bundle`, stored outside the repository. That includes the `task/T13b` planning commits and the 111 snapshots of dirty author and reviewer worktrees under `backup/2026-10-29/`.

The snapshots are unreviewed archives, not 111 accepted features. Their source worktrees, original branches, base commits, and snapshot commits are listed in `git show a822ae7:docs/project-state/backup-manifest.json`.

The latest unfinished candidates are these bundle refs:

- `refs/remotes/origin/backup/2026-10-29/worktrees/clients-current-integration`.
- `refs/remotes/origin/backup/2026-10-29/worktrees/shared-recovery-fixture-fix`.
- `refs/remotes/origin/backup/2026-10-29/worktrees/native-shared-bridge`.
- `refs/remotes/origin/backup/2026-10-29/worktrees/qualification-software-runner`.
- `refs/remotes/origin/backup/2026-10-29/worktrees/presentation-author`.

To inspect a candidate, fetch it from the bundle into a local branch and use a separate worktree. Do not merge archived candidates wholesale into the integrated application.

```sh
git fetch <bundle> refs/remotes/origin/backup/2026-10-29/worktrees/<name>:refs/heads/archive/<name>
```

## Local-only material

Raw captures, private robot configuration, environments, build output, and the full stable checkout archive remain local. GitHub holds the source and selected project-state records, not a complete disk backup. Historical reports link to additional local evidence that is not included unless the archived manifest lists it.

The October 22 records are preserved verbatim. Their statements about unpublished work and the old sibling folders describe that date. On October 29, the T13b worktree was removed while its branch was retained, and the stable checkout moved to `data/archives/rrv2-stable-20261029`. This GitHub publication is a later action. The paused-state frontier still points to the accepted application commit; the backup adds documentation only.
