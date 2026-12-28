# Shared GitHub & VCS Conventions

Shared setup, authentication, and shell-safety conventions for all skills in
this plugin (compatible with both POSIX `bash`/`zsh` and Windows `PowerShell`).

## 1. Preflight & VCS Rules (`jj`)

1. Verify Jujutsu (`jj`) is installed and the target checkout is initialized
   (`.jj/` directory present) before running workflow commands (`jj status` is
   pre-approved in sidecar `access_grants` and fails fast if either `jj` or
   `.jj/` is missing):
   ```text
   jj status
   ```
2. **Stop & do not work around missing dependencies**:
   - Follow the repository's `AGENTS.md` / contributing rules. Use Jujutsu
     (`jj`) exclusively and **never** fall back to raw `git` commands if `jj` or
     `.jj/` is missing, and never download unverified binaries.
   - If `jj` or `gh` is missing, stop immediately and instruct the user to
     install them (`winget install jj-vcs.jj GitHub.cli` on Windows;
     `brew install jj gh` on macOS) and initialize Jujutsu (`jj git init --colocate`)
     in the checkout.

## 2. GitHub Authentication (`gh-app-auth` vs. Plain `gh`)

Because each agent command runs in a fresh shell session (across both POSIX
shells and Windows PowerShell), invoke `gh` directly via the stateless
`<gh-cmd>` prefix below rather than storing shell arrays across commands.

Resolve `<owner>/<repo>` first (from the sidecar prompt, PR/issue URL, or
`jj git remote list`), then determine `<gh-cmd>`:

### Unattended / Sidecar Mode (`auth_mode: app-auth-required`)

When dispatched by `github-pr-watcher` (or any prompt specifying
`auth_mode: app-auth-required`), **fail closed**—never fall back to plain `gh`
or personal OAuth:

```text
gh app-auth test --repo github.com/<owner>/<repo>
```

- **Required `<gh-cmd>`**:
  `gh app-auth exec --repo github.com/<owner>/<repo> -- gh`
- If `gh-app-auth` is not installed or `gh app-auth test` exits non-zero,
  **abort immediately** without posting comments, pushing commits, or merging
  PRs, and report the authentication failure.
- Ensure `gh app-auth gitconfig --sync` is configured before running
  `jj git push`; if a push fails due to authentication, abort rather than
  falling back to personal credentials.
- Never run `gh project ...` commands in unattended mode (Projects v2 boards
  require personal user OAuth).

### Interactive / Ad-Hoc Mode (Default)

When invoked directly by a user in an interactive prompt:

1. Test `gh app-auth test --repo github.com/<owner>/<repo>`.
2. If it exits `0` (and the user has not asked to act as their personal
   account), set `<gh-cmd>` to
   `gh app-auth exec --repo github.com/<owner>/<repo> -- gh`.
3. Otherwise, verify `gh --version` succeeds and set `<gh-cmd>` to plain `gh`.

### Shared `gh` Rules

- **VCS fetch/push**: `jj git fetch` and `jj git push` authenticate as the bot
  automatically when `gh app-auth gitconfig --sync` is configured (or with the
  user's credentials in bot-less interactive sessions).
- **Do not use `gh auth status` to verify bot auth**: It queries `/user`, which
  returns HTTP 403 for GitHub App installation tokens.
- **Use `{owner}` / `{repo}` placeholders in `gh api`**: When running inside the
  target checkout, `gh api` expands `{owner}` and `{repo}` natively in REST
  endpoint paths and `-F` fields without shell command substitution (`$(...)`).

## 3. Shell & Argument Safety (Bash + PowerShell)

- **Never interpolate untrusted text inside double quotes (`"..."`)**: Commit
  subjects, PR titles, branch names, and review comments routinely contain
  backticks (`` `foo` ``) or `$VAR` / `$(...)`, which execute commands in bash
  and expand expressions in PowerShell.
- **Quote refs, quote `'@'`, and separate options**: Single-quote branch/bookmark
  names and `'@'` (bare `@` is a syntax error in PowerShell), place option flags
  *before* `--`, and use `bookmarks(exact:<name>)` /
  `remote_bookmarks(exact:<name>, exact:origin)` inside revsets rather than
  embedding `"` inside `'...'` (which Windows PowerShell 5.1 strips when calling
  native executables), e.g., `jj new -- 'bookmarks(exact:<bookmark>)'`,
  `jj bookmark set -r '@' -- '<bookmark>'`.
- **Multi-line & untrusted bodies**: Write PR descriptions, comments, and commit
  messages containing special characters to a temporary UTF-8 file and pass
  `--body-file <temp-file>` (`-F body=@<temp-file>` for `gh api`, or redirect
  into `jj describe --stdin`), then delete the temporary file (or use
  single-quoted literal stdin where supported by the active shell).

## 4. Syncing Remote Refs

```text
jj git fetch --branch '*'
```

*(Using `--branch '*'` ensures single-branch clones also fetch PR bookmarks.)*

## 5. Local CI Validation

Inspect `.github/workflows/` and run the repository's full formatting, linting,
and test suite locally before pushing (including the tip(s) of any rebased
stack). Never skip failing checks or silence warnings without explicit approval.

## 6. Pushing Bookmarks

```text
jj git push --bookmark '<bookmark-1>' [--bookmark '<bookmark-2>' ...]
```
