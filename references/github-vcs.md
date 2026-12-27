# Shared GitHub & VCS Conventions

Shared setup and workflow conventions for all skills in this plugin.

## 1. VCS (`jj`) & Repository Rules

Follow the repository's `AGENTS.md` / contributing rules. Use Jujutsu (`jj`)
exclusively and never run raw `git` commands.

## 2. GitHub App Bot Auth (`gh-app-auth`)

Check whether [`AmadeusITGroup/gh-app-auth`](https://github.com/AmadeusITGroup/gh-app-auth)
is configured for the repository:

```bash
gh app-auth test --repo github.com/<owner>/<repo>
```

- **When configured**: Prefix every repository `gh` command (issues, PRs,
  reviews, comments, merges, REST/GraphQL API calls) with `gh app-auth exec --`
  so actions are authored by `<bot-name>[bot]` rather than the user's personal
  OAuth account.
- **VCS fetch/push**: `jj git fetch` and `jj git push` authenticate as the bot
  automatically when `gh app-auth gitconfig --sync` is configured.
- **Do not use `gh auth status`**: It queries `/user`, which returns HTTP 403
  for GitHub App installation tokens.
- **Fallback**: If `gh-app-auth` is not installed or has no matching app for
  the repo, omit the `gh app-auth exec --` prefix in skill commands and run
  plain `gh` directly (or ask the user if bot auth was expected).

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
