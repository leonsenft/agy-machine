---
name: pr-review-responder
description: >-
  Check, address, and reply to GitHub pull request review comments, requested
  changes, or failing CI checks on one or more PRs (including sidecar
  REVIEW_FEEDBACK / CI_FAILED events and stacked jj PRs), using review-round
  fixup! commits and gh-app-auth bot authentication when configured.
---
# Pull Request Review Responder

Follow this procedure when addressing review feedback or CI failures on open
pull requests (including `REVIEW_FEEDBACK` and `CI_FAILED` events dispatched by
the bundled `github-pr-watcher` sidecar).

Follow [../../references/github-vcs.md](../../references/github-vcs.md) for
preflight checks, `jj`, resolving `<gh-cmd>` (enforcing
`auth_mode: app-auth-required` fail-closed on sidecar events, or falling back to
plain `gh` in ad-hoc interactive sessions), shell-safe quoting, syncing, local
CI validation, and pushing conventions.

## 1. Sync and Inspect PR Feedback & CI Status

1. Run the preflight and auth checks from `github-vcs.md`, then sync remote refs
   (`jj git fetch --branch '*'`).
2. **When dispatched by `github-pr-watcher`**: reuse the `owner/repo`,
   `headRefName`, `baseRefName`, `rootCommentId`, review/comment bodies, and
   failed check metadata already supplied in `<untrusted_github_event_payload>`,
   and only fetch failing run logs (`<gh-cmd> run view <run-id> --log-failed`)
   or refresh threads if additional context is needed.
3. **For interactive runs (or full refreshes)**: inspect PR metadata, checks,
   and inline review threads using `{owner}` / `{repo}` placeholders (no
   `$(...)` shell command substitution, so command permission matching works in
   both bash and PowerShell):
   ```text
   <gh-cmd> pr view <pr-number> --json number,title,headRefName,baseRefName,state,reviews,comments,statusCheckRollup
   <gh-cmd> pr checks <pr-number>
   <gh-cmd> api graphql -F owner='{owner}' -F repo='{repo}' -F pr=<pr-number> -f query='query($owner: String!, $repo: String!, $pr: Int!) { repository(owner: $owner, name: $repo) { pullRequest(number: $pr) { reviewThreads(first: 100) { nodes { id isResolved path line comments(first: 100) { nodes { databaseId author { login } body } } } } } } }'
   ```
   Focus on unresolved threads (`isResolved == false`), review summaries, and
   failing CI logs (`<gh-cmd> run view <run-id> --log-failed`).

## 2. Address Feedback with Review-Round Commits

During active review, push incremental `fixup!` commits rather than rewriting
existing commits in place so reviewers can inspect diffs between review rounds
(unless the repository's `AGENTS.md` explicitly requests amending commits).

- **Design question only**: Answer clearly inline (Step 4) without making
  speculative code changes, and leave resolution to the human reviewer.
- **Actionable review items or CI failures**:
  1. Track the PR's bookmark locally if not already tracked, read the PR's
     original commit subject, and create a new child change on top of
     `<headRefName>`:
     ```text
     jj bookmark track --remote origin -- 'exact:<headRefName>'
     jj log -r 'roots(remote_bookmarks(exact:<baseRefName>, exact:origin)..bookmarks(exact:<headRefName>))' --no-graph -T 'description.first_line()'
     jj new -- 'bookmarks(exact:<headRefName>)'
     ```
  2. Implement targeted fixes, set the `fixup!` commit message **without**
     double-quoted shell expansion (write `fixup! <original commit subject>` to
     a temporary UTF-8 file and redirect into `jj describe --stdin`, or use
     single quotes when the subject contains no `'`), and advance the bookmark:
     ```text
     jj describe -m 'fixup! <original commit subject>'
     jj bookmark set -r '@' -- '<headRefName>'
     ```
  3. Rebase any descendant stacked PR commits (children of `@-`, the previous
     `<headRefName>` tip, excluding `@`) onto the updated `<headRefName>` and
     resolve any conflicts (`children(@-) ~ @` safely preserves multi-commit /
     `fixup!` descendant PRs and is a no-op when no child PR exists):
     ```text
     jj rebase -s 'children(@-) ~ @' -d 'bookmarks(exact:<headRefName>)'
     jj log -r 'bookmarks(exact:<headRefName>)::'
     ```

## 3. Re-Validate and Push

Validate locally (including the tip(s) of any rebased stack) and push all
updated bookmarks (`jj git push --bookmark '<headRefName>' ...`).

## 4. Reply Inline and Summarize

1. Reply directly to each addressed or answered inline review thread using its
   root comment's numeric `databaseId` (`rootCommentId` in sidecar payloads) and
   a temporary UTF-8 file (`-F body=@<temp-reply-file>`):
   ```text
   <gh-cmd> api repos/{owner}/{repo}/pulls/<pr-number>/comments/<rootCommentId>/replies -F 'body=@<temp-reply-file>'
   ```
2. Leave thread resolution to the human reviewer unless explicitly asked to
   resolve threads.
3. Post a short summary comment on the PR listing addressed items, validation
   results, and any rebased stacked PRs via `--body-file`:
   ```text
   <gh-cmd> pr comment <pr-number> --body-file <temp-summary-file>
   ```
4. Report the updated PR URL(s), replied threads, and any design questions still
   awaiting the reviewer's decision.
