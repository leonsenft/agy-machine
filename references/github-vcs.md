# Shared GitHub & VCS Conventions

Shared setup and workflow conventions for all skills in this plugin.

## 1. VCS (`jj`) & Repository Rules

Follow the repository's `AGENTS.md` / contributing rules. Use Jujutsu (`jj`)
exclusively and never run raw `git` commands.

## 2. GitHub Authentication (`gh-app-auth` vs. Plain `gh`)

Resolve the target repository's `OWNER` and `REPO` first (from the prompt, PR/issue
URL, or `jj git remote list`), then configure the `GH` command prefix according
to how the skill was invoked:

### Unattended / Sidecar Mode (`auth_mode: app-auth-required`)

When dispatched by `github-pr-watcher` (or any prompt specifying
`auth_mode: app-auth-required`), **fail closed**—never fall back to plain `gh`
or personal OAuth:

```bash
OWNER="<owner>"
REPO="<repo>"

gh app-auth test --repo "github.com/${OWNER}/${REPO}"
GH=(gh app-auth exec --repo "github.com/${OWNER}/${REPO}" -- gh)
```

- If `gh-app-auth` is not installed or `gh app-auth test` fails, **abort
  immediately** without posting comments, pushing commits, or merging PRs, and
  report the authentication failure.
- Ensure `gh app-auth gitconfig --sync` is configured before running
  `jj git push`; if a push fails due to authentication, abort rather than
  falling back to personal credentials.
- Never run `gh project ...` commands in unattended mode (Projects v2 boards
  require personal user OAuth).

### Interactive / Ad-Hoc Mode (Default)

When invoked directly by a user in an interactive prompt, use the configured
GitHub App bot when available and fall back cleanly to plain `gh` when not
configured (or when the user explicitly asks to act as their personal account):

```bash
OWNER="<owner>"
REPO="<repo>"

if gh app-auth test --repo "github.com/${OWNER}/${REPO}" >/dev/null 2>&1; then
  GH=(gh app-auth exec --repo "github.com/${OWNER}/${REPO}" -- gh)
else
  GH=(gh)
fi
```

### Shared `gh` Rules

- Run every repository `gh` command (issues, PRs, reviews, comments, merges,
  REST/GraphQL API calls) via `"${GH[@]}" ...`.
- **VCS fetch/push**: `jj git fetch` and `jj git push` authenticate as the bot
  automatically when `gh app-auth gitconfig --sync` is configured (or with the
  user's git credentials in bot-less interactive sessions).
- **Do not use `gh auth status` to verify bot auth**: It queries `/user`, which
  returns HTTP 403 for GitHub App installation tokens.

## 3. Syncing Remote Refs

```bash
jj git fetch --branch '*'
```

*(Using `--branch '*'` ensures single-branch clones also fetch PR bookmarks.)*

## 4. Local CI Validation

Inspect `.github/workflows/` and run the repository's full formatting, linting,
and test suite locally before pushing (including the tip(s) of any rebased
stack). Never skip failing checks or silence warnings without explicit approval.

## 5. Pushing Bookmarks

```bash
jj git push --bookmark <bookmark-1> [--bookmark <bookmark-2> ...]
```
