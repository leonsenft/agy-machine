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
`jj`, initializing `OWNER`, `REPO`, and `"${GH[@]}"` (using `gh-app-auth` with
`--repo` when configured, or plain `gh` in bot-less interactive sessions;
failing closed if `auth_mode: app-auth-required` is set), syncing, local CI
validation, and pushing conventions.

## 1. Read the Issue or Project Item

Initialize `OWNER`, `REPO`, and `"${GH[@]}"` per `github-vcs.md`, then read the
target work item:

- **From a GitHub issue** (`#N` or URL):
  ```bash
  "${GH[@]}" issue view <number> --json number,title,body,labels,comments,assignees
  ```
- **From a GitHub Project board (Projects v2, interactive sessions only)**:
  GitHub Apps cannot access personal/user-owned Projects v2 boards, so in
  interactive sessions run `gh project ...` with **plain `gh`** (user OAuth)
  while using `"${GH[@]}" ...` for repository issues, comments, and PRs:
  ```bash
  gh project list --owner <owner>
  gh project item-list <project-number> --owner <owner> --format json
  ```
  Select the requested item (or highest-priority item in the requested status
  column such as `Ready` or `Todo`), then fetch full issue details via
  `"${GH[@]}" issue view` if it links to an issue.
- If acceptance criteria are genuinely ambiguous or conflicting, ask clarifying
  questions before implementing.

## 2. Plan Commits

1. Determine the repository's default branch (typically `main`). Never commit
   directly to the default branch.
2. Sync remote refs, then start a new change from the default branch:
   ```bash
   jj new main
   ```
3. Decompose larger changes into small, reviewable, single-commit stacked PRs
   when the repository's workflow encourages stacking, or a single focused
   commit for small changes.

## 3. Implement, Validate, and Open Pull Request(s)

1. Implement the planned commit(s) and validate locally.
2. For each commit in the stack (bottom to top), write a clear conventional
   commit message and attach a distinct, descriptive bookmark (e.g.,
   `issue-<N>/1-<slug>`, `issue-<N>/2-<slug>`):
   ```bash
   jj describe -m "..."
   jj bookmark create <bookmark> -r <rev>
   ```
3. Push all bookmarks in one command.
4. Open one PR per commit targeting its immediate parent bookmark (`--base main`
   for the bottom commit, `--base <prev-bookmark>` for each subsequent commit):
   ```bash
   "${GH[@]}" pr create \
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

## 4. Report Back on the Issue / Project

- Post a brief comment on the source issue linking the opened PR(s) via
  `"${GH[@]}" issue comment <number> --body-file -`.
- If the task originated from a GitHub Project board in an interactive session
  and the user's OAuth session has `project` scope, move the item to the
  appropriate review status (e.g., `In Review`) with plain `gh project item-edit`.
- Share the opened PR URL(s), validation results, and any open questions with
  the user.
