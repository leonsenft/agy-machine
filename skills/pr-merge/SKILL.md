---
name: pr-merge
description: >-
  Verify GitHub pull request approval, CI, and review-thread gates and execute
  stacked-safe squash-merges into the default branch (retargeting and rebasing
  any open child PRs with jj), for both manual merge checks and READY_TO_MERGE
  sidecar events.
---
# Pull Request Merge

Follow this procedure when checking merge readiness and merging an approved PR
into the repository's default branch (including `READY_TO_MERGE` events
dispatched by the bundled `github-pr-watcher` sidecar).

Follow [../../references/github-vcs.md](../../references/github-vcs.md) for
`jj`, initializing `OWNER`, `REPO`, and `"${GH[@]}"` (enforcing
`auth_mode: app-auth-required` fail-closed on sidecar events, or falling back to
plain `gh` in ad-hoc interactive sessions), syncing, local CI validation, and
pushing conventions.

## 1. Re-Verify All Merge Gates Live

Initialize `OWNER`, `REPO`, and `"${GH[@]}"` per `github-vcs.md`, then re-verify
**every** safety gate live via `"${GH[@]}" api graphql` / `"${GH[@]}" pr view`:

- `baseRefName` equals the repository's default branch (typically `main`) —
  **never** auto-merge a stacked child PR into a parent PR branch.
- Approved by a collaborator with push access, with no pending
  `CHANGES_REQUESTED` or `REVIEW_REQUIRED`.
- `0` unresolved review threads.
- All CI checks completed with `SUCCESS` (no pending, failed, or cancelled runs).
- `mergeStateStatus` is `CLEAN` (or `HAS_HOOKS`) and `isDraft == false`.
- Capture the verified `headRefOid` so the merge cannot race with a new push.

If any gate is not satisfied, stop without merging and report which gate failed.

## 2. Squash-Merge and Retarget Open Child PRs

1. Check for open child PRs targeting `<headRefName>`:
   ```bash
   "${GH[@]}" pr list --state open --base <headRefName> --json number,headRefName
   ```
2. Squash-merge PR `#<pr>` with `--match-head-commit <headRefOid>` to prevent
   merging an unreviewed commit pushed mid-flight, then retarget any open child
   PRs still targeting `<headRefName>` to `<default-branch>`:
   ```bash
   "${GH[@]}" pr merge <pr> --squash --match-head-commit <headRefOid>
   for child in <child-pr-numbers>; do
     "${GH[@]}" pr edit "$child" --base <default-branch>
   done
   ```

## 3. Rebase Remaining Stacked PRs

If open child PRs were retargeted in Step 2:

1. Sync remote refs and rebase the remaining stack onto `<default-branch>`
   (rebase the **child PR's own commit**, not the merged parent commit):
   ```bash
   jj rebase -s <first-remaining-child-rev> -d <default-branch>@origin
   ```
2. Resolve any conflicts, validate locally, and push the rebased bookmarks.

## 4. Summarize

Post a concise summary confirming that PR `#<pr>` was squash-merged into
`<default-branch>` (listing any retargeted and rebased child PRs).
