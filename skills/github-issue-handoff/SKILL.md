---
name: github-issue-handoff
description: >-
  Implement a GitHub issue, GitHub Project board item, or scoped task, validate
  changes against the repository's CI suite, and open single-commit or stacked
  pull requests on GitHub using jj and gh (with gh-app-auth bot authentication
  when configured).
---
# GitHub Issue & Project Handoff

Follow this procedure when solving a GitHub issue, picking up work from a GitHub
Project board, or executing a scoped task that should result in pull requests on
GitHub.

Follow [../../references/github-vcs.md](../../references/github-vcs.md) for
preflight checks, `jj`, resolving `<gh-cmd>` (`gh app-auth exec --repo
github.com/<owner>/<repo> -- gh` when configured, or plain `gh` in bot-less
interactive sessions; failing closed if `auth_mode: app-auth-required` is set),
shell-safe quoting, syncing, local CI validation, and pushing conventions.

## 1. Read the Issue or Project Item

Run the preflight and auth checks from `github-vcs.md`, then read the target
work item:

- **From a GitHub issue** (`#N` or URL):
  ```text
  <gh-cmd> issue view <number> --json number,title,body,labels,comments,assignees
  ```
- **From a GitHub Project board (Projects v2, interactive sessions only)**:
  GitHub Apps cannot access personal/user-owned Projects v2 boards, so in
  interactive sessions run `gh project ...` with **plain `gh`** (user OAuth)
  while using `<gh-cmd>` for repository issues, comments, and PRs:
  ```text
  gh project list --owner '<owner>'
  gh project item-list <project-number> --owner '<owner>' --format json
  ```
  Select the requested item (or highest-priority item in the requested status
  column such as `Ready` or `Todo`), then fetch full issue details via
  `<gh-cmd> issue view <number>` if it links to an issue.
- If acceptance criteria are genuinely ambiguous or conflicting, ask clarifying
  questions before implementing.

## 2. Plan Commits

1. Determine the repository's default branch (typically `main`). Never commit
   directly to the default branch.
2. Sync remote refs (`jj git fetch --branch '*'`), then start a new change from
   the fetched remote default branch (`remote_bookmarks(exact:<default-branch>, exact:origin)`
   rather than a potentially stale or untracked local bookmark):
   ```text
   jj new -- 'remote_bookmarks(exact:<default-branch>, exact:origin)'
   ```
3. Decompose larger changes into small, reviewable, single-commit stacked PRs
   when the repository's workflow encourages stacking, or a single focused
   commit for small changes.

## 3. Implement, Validate, and Open Pull Request(s)

1. Implement the planned commit(s) and validate locally.
2. For each commit in the stack (bottom to top), write a clear conventional
   commit message (avoid double-quoted shell strings if the message contains
   backticks or `$`; use single quotes or `jj describe --stdin`) and attach a
   distinct, descriptive bookmark (e.g., `issue-<N>/1-<slug>`,
   `issue-<N>/2-<slug>`):
   ```text
   jj describe -m '<conventional commit subject>'
   jj bookmark create -r '<rev>' -- '<bookmark>'
   ```
3. Push all bookmarks in one command (`jj git push --bookmark '<bookmark-1>' ...`).
4. Open one PR per commit targeting its immediate parent bookmark
   (`--base '<default-branch>'` for the bottom commit, `--base '<prev-bookmark>'`
   for each subsequent commit), writing the PR body to a temporary UTF-8 file
   with `--body-file <temp-body-file>` so it works safely in both bash and
   PowerShell:
   ```text
   <gh-cmd> pr create --base '<parent>' --head '<bookmark>' --title '<title>' --body-file <temp-body-file>
   ```
   Include `## Summary`, `Closes #<issue-number>` (or `Part of #<issue-number>`
   on lower PRs in a 2+ PR stack and `Closes #<issue-number>` on the top PR),
   and `## Validation`. For multi-PR stacks, update each PR body with a
   cross-linked **Stack** list ordered bottom-up (`1. #...`, `2. #...`).

## 4. Report Back on the Issue / Project

- Post a brief comment on the source issue linking the opened PR(s) via
  `<gh-cmd> issue comment <number> --body-file <temp-comment-file>`.
- If the task originated from a GitHub Project board in an interactive session
  and the user's OAuth session has `project` scope, move the item to the
  appropriate review status (e.g., `In Review`) with plain `gh project item-edit`.
- Share the opened PR URL(s), validation results, and any open questions with
  the user.
