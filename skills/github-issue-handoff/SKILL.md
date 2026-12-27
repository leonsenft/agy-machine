---
name: github-issue-handoff
description: >-
  Implement a GitHub issue, GitHub Project board item, or scoped task, validate
  changes against the repository's CI suite, and open single-commit or stacked
  pull requests on GitHub using jj or git and gh (with gh-app-auth bot
  authentication when configured).
---
# GitHub Issue & Project Handoff

Follow this procedure when solving a GitHub issue, picking up work from a GitHub
Project board, or executing a scoped task that should result in pull requests on
GitHub.

## 1. Verify VCS & GitHub Auth

1. Check the repository's `AGENTS.md` / contributing rules and detect whether
   the workspace uses Jujutsu (`jj`) or Git (`git`):
   - If `.jj/` is present (or the repo's `AGENTS.md` mandates `jj`), use `jj`
     exclusively and never run raw `git` commands.
   - Otherwise, use standard `git` branching conventions.
2. Check whether `AmadeusITGroup/gh-app-auth` is configured for this repository:
   ```bash
   gh app-auth list
   ```
   - When configured, prefix **every** repository `gh` command (reading issues,
     creating PRs, commenting on issues/PRs) with `gh app-auth exec --`:
     ```bash
     gh app-auth exec -- gh repo view --json nameWithOwner
     ```
     This mints/reuses a short-lived installation token so all PRs and comments
     are authored by the GitHub App bot (`<bot-name>[bot]`) rather than the
     user's personal OAuth account.
   - `jj git fetch`/`jj git push` (or `git fetch`/`git push`) authenticate as
     the bot automatically when `gh app-auth gitconfig --sync` is configured.
   - Do not use `gh auth status` to verify an App installation token (`gh auth
     status` queries `/user`, which returns HTTP 403 for installation tokens).
     Use `gh app-auth test --repo github.com/<owner>/<repo>` instead.
   - If `gh app-auth` is not installed or configured for the repo, fall back to
     plain `gh` (or ask the user if bot auth was expected).

## 2. Read the Issue or Project Item

- **From a GitHub issue** (`#N` or URL):
  ```bash
  gh app-auth exec -- gh issue view <number> --json number,title,body,labels,comments,assignees
  ```
- **From a GitHub Project board (Projects v2)**:
  ```bash
  gh project list --owner <owner>
  gh project item-list <project-number> --owner <owner> --format json
  ```
  *(Note: GitHub Apps cannot access personal/user-owned Projects v2 boards. Run
  `gh project ...` with **plain `gh`**—without `gh app-auth exec`—so it uses
  the user's connected GitHub OAuth session, while continuing to use
  `gh app-auth exec -- gh ...` for all repo issues, comments, and PRs.)*
  Select the requested item (or highest-priority item in the requested status
  column such as `Ready` or `Todo`), then fetch full issue details via
  `gh app-auth exec -- gh issue view` if the item links to an issue.
- If acceptance criteria are genuinely ambiguous or conflicting, ask the user
  clarifying questions before implementing.

## 3. Sync Default Branch and Plan Commits

1. Determine the repository's default branch (typically `main`). Never commit
   directly to the default branch.
   - With `jj`:
     ```bash
     jj git fetch
     jj new main
     ```
   - With `git`:
     ```bash
     git fetch origin
     git switch -c <branch-name> origin/main
     ```
2. Decompose larger changes into small, reviewable, single-commit stacked PRs
   when the repository's workflow encourages stacking, or a single focused
   branch/PR for small changes.

## 4. Implement and Validate

Inspect the repository's CI workflow (e.g., `.github/workflows/`) and run the
full formatting, linting, and test suite locally before pushing. Never skip
failing checks or silence warnings without explicit approval.

## 5. Push and Open Pull Request(s)

### Stacked single-commit PRs (`jj`)
For each commit in the stack (bottom to top):

1. Write a clear conventional commit message (`jj describe -m "..."`).
2. Attach a distinct, descriptive bookmark (e.g., `issue-<N>/1-<slug>`,
   `issue-<N>/2-<slug>`):
   ```bash
   jj bookmark create <bookmark> -r <rev>
   ```
3. Push all bookmarks in one command:
   ```bash
   jj git push --bookmark <b1> --bookmark <b2> ...
   ```
4. Open one PR per commit targeting its immediate parent bookmark (`--base main`
   for the bottom commit, `--base <prev-bookmark>` for each subsequent commit):
   ```bash
   gh app-auth exec -- gh pr create \
     --base <parent> \
     --head <bookmark> \
     --title "<title>" \
     --body-file - <<'EOF'
   ## Summary
   - <concise bullet points>

   Closes #<issue-number>

   ## Validation
   - <commands run and results>
   EOF
   ```
   - For multi-PR stacks (2+ PRs), use `Part of #<issue-number>` on lower PRs
     and `Closes #<issue-number>` on the top PR, then update each PR body with a
     cross-linked **Stack** list ordered bottom-up (`1. #...`, `2. #...`).

### Standard branch PR (`git`)
Push the branch (`git push -u origin <branch-name>`) and create the PR with
`gh app-auth exec -- gh pr create` (or plain `gh pr create` when not using bot
auth).

## 6. Report Back on the Issue / Project

- Post a brief comment on the source issue linking the opened PR(s) via
  `gh app-auth exec -- gh issue comment <number> --body-file -`.
- If the task originated from a GitHub Project board and the user's OAuth
  session has `project` scope, move the item to the appropriate review status
  (e.g., `In Review`) with plain `gh project item-edit`.
- Share the opened PR URL(s), validation results, and any open questions with
  the user.
