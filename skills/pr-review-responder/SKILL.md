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
`jj`, initializing `OWNER`, `REPO`, and `"${GH[@]}"` (enforcing
`auth_mode: app-auth-required` fail-closed on sidecar events, or falling back to
plain `gh` in ad-hoc interactive sessions), syncing, local CI validation, and
pushing conventions.

## 1. Sync and Inspect PR Feedback & CI Status

1. Initialize `OWNER`, `REPO`, and `"${GH[@]}"` per `github-vcs.md`, then sync
   remote refs.
2. Inspect PR metadata, reviews, general comments, and CI checks:
   ```bash
   "${GH[@]}" pr view <pr-number> --json number,title,headRefName,baseRefName,state,reviews,comments,statusCheckRollup
   "${GH[@]}" pr checks <pr-number>
   ```
3. Fetch inline review threads via GraphQL (including `isResolved` and the root
   comment's numeric `databaseId` needed for inline replies):
   ```bash
   "${GH[@]}" api graphql -f query='
     query($owner: String!, $repo: String!, $pr: Int!) {
       repository(owner: $owner, name: $repo) {
         pullRequest(number: $pr) {
           reviewThreads(first: 100) {
             nodes {
               id
               isResolved
               path
               line
               comments(first: 100) {
                 nodes { databaseId author { login } body }
               }
             }
           }
         }
       }
     }' -f owner="$OWNER" -f repo="$REPO" -F pr=<pr-number>
   ```
   Focus on unresolved threads (`isResolved == false`), review summaries, and
   failing CI logs (`"${GH[@]}" run view <run-id> --log-failed`).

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
     ```bash
     jj bookmark track <headRefName> --remote origin
     jj log -r 'roots(<baseRefName>@origin..<headRefName>)' --no-graph -T 'description.first_line() ++ "\n"'
     jj new <headRefName>
     ```
  2. Implement targeted fixes, describe with `fixup!`, and advance the bookmark:
     ```bash
     jj describe -m "fixup! <original commit subject>"
     jj bookmark set <headRefName> -r @
     ```
  3. If descendant stacked PR bookmarks exist, rebase the descendant chain onto
     the updated `<headRefName>` and resolve any conflicts:
     ```bash
     jj rebase -s <first-descendant-commit> -d <headRefName>
     jj log -r '<headRefName>::'
     ```

## 3. Re-Validate and Push

Validate locally (including the tip(s) of any rebased stack) and push all
updated bookmarks.

## 4. Reply Inline and Summarize

1. Reply directly to each addressed or answered inline review thread using its
   first comment's numeric `databaseId` (prefer heredoc `-F body=@-` to avoid
   shell quoting issues):
   ```bash
   "${GH[@]}" api "repos/${OWNER}/${REPO}/pulls/<pr-number>/comments/<databaseId>/replies" \
     -F body=@- <<'EOF'
   <concise explanation of the change or answer, referencing the fixup commit SHA>
   EOF
   ```
2. Leave thread resolution to the human reviewer unless explicitly asked to
   resolve threads.
3. Post a short summary comment on the PR listing addressed items, validation
   results, and any rebased stacked PRs:
   ```bash
   "${GH[@]}" pr comment <pr-number> --body-file - <<'EOF'
   Addressed review feedback in `<short-sha>`:
   - <summary of changes>

   Re-validated with `<validation commands>`.
   EOF
   ```
4. Report the updated PR URL(s), replied threads, and any design questions still
   awaiting the reviewer's decision.
