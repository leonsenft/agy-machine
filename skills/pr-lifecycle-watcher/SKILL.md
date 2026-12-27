---
name: pr-lifecycle-watcher
description: >-
  Handle autonomous GitHub PR lifecycle events dispatched by the bundled
  github-pr-watcher desktop sidecar: respond to review feedback and CI failures
  with fixup! commits as the GitHub App bot, and execute stacked-safe
  squash-merges into the default branch once approved.
---
# Autonomous PR Lifecycle Watcher

Use this procedure when handling events dispatched by the bundled
`sidecars/github-pr-watcher` Antigravity App sidecar (or when manually checking
PR review/merge readiness).

## How the Bundled Sidecar Works

`sidecars/github-pr-watcher` runs silently alongside the desktop Antigravity App
(0 LLM tokens and 0 chat messages while idle). It auto-discovers open PRs via
GraphQL (woken immediately by signed GitHub webhooks on `--webhook-port` with a
safety-net poll fallback) and invokes `agentapi new-conversation` /
`agentapi send-message` only when one of three actionable events arrives:

- **`REVIEW_FEEDBACK`**: New review submission, inline review thread comment,
  or PR comment from a repository owner, collaborator, or org member (ignoring
  the bot's own replies).
- **`CI_FAILED`**: One or more completed checks on the current head SHA failed,
  timed out, or errored (ignoring superseded `CANCELLED` / `STALE` runs).
- **`READY_TO_MERGE`**: PR targets the repository's default branch, is open,
  non-draft, mergeable, approved by a collaborator with push access with no
  pending `CHANGES_REQUESTED`, has 0 unresolved review threads, and all CI
  checks passed.

## 1. Handling `REVIEW_FEEDBACK` or `CI_FAILED`

Follow the **`pr-review-responder`** skill:

1. Use `gh app-auth exec --` for all repository `gh` commands whenever
   `gh app-auth list` has a matching app configured.
2. If the human comment is a **design question** without requested code changes,
   answer clearly inline using the thread's `rootCommentId` (`databaseId`) and
   leave resolution to the reviewer.
3. If actionable code changes or CI fixes are needed:
   - Sync the repo (`jj git fetch --branch '*'` or `git fetch origin`).
   - Create a targeted `fixup!` commit on top of `<headRefName>` (following the
     repo's `AGENTS.md`).
   - Rebase any stacked descendant PR bookmarks/branches and resolve conflicts.
   - Run the repository's full formatting, lint, and test suite.
   - Push all updated bookmarks/branches.
   - Reply inline to each addressed thread and post a brief PR summary comment
     as the bot.

## 2. Handling `READY_TO_MERGE` (Stacked-Safe Squash-Merge)

Before merging, re-verify **every** safety gate live via GraphQL / `gh pr view`:

- `baseRefName` equals the repository's default branch (typically `main`) —
  **never** auto-merge a stacked child PR into a parent PR branch.
- Approved by a collaborator with push access, with no pending `CHANGES_REQUESTED`.
- `0` unresolved review threads.
- All CI checks completed with `SUCCESS` (no pending, failed, or cancelled runs).
- `mergeable == "MERGEABLE"` and `isDraft == false`.

Once verified, execute the **stacked-safe squash-merge**:

1. Check for open child PRs targeting `<headRefName>`:
   ```bash
   gh app-auth exec -- gh pr list --state open --base <headRefName> --json number,headRefName
   ```
2. **If child PRs exist**, do **not** pass `--delete-branch` to `gh pr merge`
   (deleting the base branch before retargeting can cause GitHub to auto-close
   child PRs). Instead:
   ```bash
   gh app-auth exec -- gh pr merge <pr> --squash
   for child in <child-pr-numbers>; do
     gh app-auth exec -- gh pr edit "$child" --base <default-branch>
   done
   gh app-auth exec -- gh api -X DELETE "repos/<owner>/<repo>/git/refs/heads/<headRefName>"
   ```
   **If no child PRs exist**:
   ```bash
   gh app-auth exec -- gh pr merge <pr> --squash --delete-branch
   ```
3. Sync the default branch and rebase any remaining stacked PRs onto it:
   - With `jj`:
     ```bash
     jj git fetch --branch '*'
     jj rebase -s <first-remaining-child> -d <default-branch>@origin
     ```
   - With `git`: rebase each remaining stacked branch onto
     `origin/<default-branch>`.
   Resolve any conflicts, run the repository's full validation suite, and push
   the rebased bookmarks/branches.
4. Post a concise summary confirming that PR `#<pr>` was squash-merged into
   `<default-branch>` (listing any retargeted/rebased child PRs).
