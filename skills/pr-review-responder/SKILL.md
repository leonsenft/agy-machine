---
name: pr-review-responder
description: >-
  Check, address, and reply to GitHub pull request review comments, requested
  changes, or failing CI checks on one or more PRs (including stacked jj PRs),
  using review-round fixup! commits and gh-app-auth bot authentication when
  configured.
---
# Pull Request Review Responder

Follow this procedure when addressing review feedback or CI failures on open
pull requests.

## 1. Sync and Inspect PR Feedback & CI Status

1. Sync remote refs:
   - With `jj`: `jj git fetch --branch '*'` (ensures single-branch clones also
     fetch PR bookmarks).
   - With `git`: `git fetch origin`.
   Check whether `gh-app-auth` has a matching app for this repository via
   `gh app-auth test --repo github.com/<owner>/<repo>`. When configured, prefix
   repository `gh` commands below with `gh app-auth exec --` so all PR replies
   and comments are authored by the GitHub App bot rather than the user's
   personal OAuth account; otherwise, omit the prefix and use plain `gh`.
2. Inspect PR metadata, reviews, general comments, and CI checks:
   ```bash
   gh app-auth exec -- gh pr view <pr-number> --json number,title,headRefName,baseRefName,state,reviews,comments,statusCheckRollup
   gh app-auth exec -- gh pr checks <pr-number>
   ```
3. Fetch inline review threads via GraphQL (including `isResolved` and the root
   comment's numeric `databaseId` needed for inline replies):
   ```bash
   REPO_NWO="$(gh app-auth exec -- gh repo view --json nameWithOwner -q .nameWithOwner)"
   OWNER="${REPO_NWO%%/*}"
   REPO="${REPO_NWO#*/}"

   gh app-auth exec -- gh api graphql -f query='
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
   failing CI logs (`gh app-auth exec -- gh run view <run-id> --log-failed`).

## 2. Address Feedback with Review-Round Commits

During active review, push incremental `fixup!` commits rather than rewriting
existing commits in place so reviewers can inspect diffs between review rounds
(unless the repository's `AGENTS.md` explicitly requests force-pushing amended
commits).

### If a comment is only a design question
Answer clearly inline (Step 5) without making speculative code changes, and
leave resolution to the human reviewer.

### With `jj` (supports stacked PRs)
1. Track the PR's bookmark locally if not already tracked, read the PR's original
   commit subject (stripping any existing leading `fixup! ` prefix on round 2+
   so you never nest `fixup! fixup! ...`), and create a new child commit on top
   of `<headRefName>`:
   ```bash
   jj bookmark track <headRefName> --remote origin
   jj log -r <headRefName> --no-graph -T 'description.first_line() ++ "\n"'
   jj new <headRefName>
   ```
2. Implement targeted fixes for each actionable review item or CI failure.
3. Describe the commit using `fixup!` convention referencing the original PR
   commit subject (without duplicating `fixup! `):
   ```bash
   jj describe -m "fixup! <original commit subject>"
   ```
4. Advance the PR bookmark to the new `fixup!` commit:
   ```bash
   jj bookmark set <headRefName> -r @
   ```
5. If this PR has descendant stacked PR bookmarks, rebase the descendant chain
   onto the updated `<headRefName>` and resolve any conflicts before pushing:
   ```bash
   jj rebase -s <first-descendant-commit> -d <headRefName>
   jj log -r '<headRefName>::'
   ```

### With `git`
Check out `<headRefName>`, implement the targeted fixes, commit with
`git commit -m "fixup! <original commit subject>"` (stripping any leading
`fixup! ` prefix if `<headRefName>` already ends in a review-round fixup
commit), and rebase any dependent stacked branches onto `<headRefName>` if
present.

## 3. Re-Validate

Run the repository's full formatting, lint, and test suite on the updated PR
commit—and on the tip(s) of the stack if descendant branches were rebased.

## 4. Push Updated Branches / Bookmarks

- With `jj`:
  ```bash
  jj git push --bookmark <headRefName> [--bookmark <descendant-bookmark> ...]
  ```
- With `git`:
  ```bash
  git push origin <headRefName>
  # For any rebased descendant stacked branches:
  git push --force-with-lease origin <descendant-branch>
  ```

## 5. Reply Inline and Summarize

1. Reply directly to each addressed or answered inline review thread using its
   first comment's numeric `databaseId` (prefer heredoc `-F body=@-` to avoid
   shell quoting issues):
   ```bash
   gh app-auth exec -- gh api "repos/${OWNER}/${REPO}/pulls/<pr-number>/comments/<databaseId>/replies" \
     -F body=@- <<'EOF'
   <concise explanation of the change or answer, referencing the fixup commit SHA>
   EOF
   ```
   *(Alternatively, for very long threads or when you only have the GraphQL
   `threadId`, use the `addPullRequestReviewThreadReply` GraphQL mutation with
   `pullRequestReviewThreadId`.)*
2. Leave thread resolution to the human reviewer unless explicitly asked to
   resolve threads.
3. Post a short summary comment on the PR listing addressed items, validation
   results, and any rebased stacked PRs:
   ```bash
   gh app-auth exec -- gh pr comment <pr-number> --body-file - <<'EOF'
   Addressed review feedback in `<short-sha>`:
   - <summary of changes>

   Re-validated with `<validation commands>`.
   EOF
   ```
4. Report the updated PR URL(s), replied threads, and any design questions still
   awaiting the reviewer's decision.
