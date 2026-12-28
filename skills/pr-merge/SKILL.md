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
preflight checks, `jj`, resolving `<gh-cmd>` (enforcing
`auth_mode: app-auth-required` fail-closed on sidecar events, or falling back to
plain `gh` in ad-hoc interactive sessions), shell-safe quoting, syncing, local
CI validation, and pushing conventions.

## 1. Re-Verify All Merge Gates Live

Run the preflight and auth checks from `github-vcs.md`, then re-verify **every**
safety gate live via `<gh-cmd> api graphql` / `<gh-cmd> pr view`:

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
   ```text
   <gh-cmd> pr list --state open --base '<headRefName>' --json number,headRefName
   ```
2. Squash-merge PR `#<pr>` with `--match-head-commit <headRefOid>` to prevent
   merging an unreviewed commit pushed mid-flight:
   ```text
   <gh-cmd> pr merge <pr> --squash --match-head-commit <headRefOid>
   ```
3. For each open child PR returned in Step 2.1, retarget its base branch to
   `<default-branch>` (invoke `<gh-cmd> pr edit` per child PR so commands run
   identically in both bash and PowerShell):
   ```text
   <gh-cmd> pr edit <child-pr-number> --base '<default-branch>'
   ```

## 3. Rebase Remaining Stacked PRs

If open child PRs were retargeted in Step 2:

1. Sync remote refs (`jj git fetch --branch '*'`) and rebase each direct child
   PR's commit chain onto the remote `<default-branch>` using the merged parent's
   `<headRefOid>` captured in Step 1 (`roots(<headRefOid>..bookmarks(exact:<child-headRefName>))`
   preserves all commits—including `fixup!` commits—on the child PR and its
   descendants, even after GitHub auto-deletes `<headRefName>`):
   ```text
   jj rebase -s 'roots(<headRefOid>..bookmarks(exact:<child-headRefName>))' -d 'remote_bookmarks(exact:<default-branch>, exact:origin)'
   ```
2. Resolve any conflicts, validate locally, and push all rebased bookmarks
   (`jj git push --bookmark '<child-headRefName>' ...`).

## 4. Summarize

Post a concise summary confirming that PR `#<pr>` was squash-merged into
`<default-branch>` (listing any retargeted and rebased child PRs).
