# Antigravity Machine

An autonomous GitHub workflow plugin for **Google Antigravity** (App & CLI) that runs on your existing Antigravity subscription — **0 LLM tokens and 0 chat noise while idle**.

Automates the **Pull Request lifecycle** end-to-end (implementing issues, responding to review feedback and CI failures, and merging approved PRs) and is designed to grow into **proactive issue/task automation**.

## What's Included

| Component | Path | Purpose |
| :--- | :--- | :--- |
| **Desktop Sidecar** | `sidecars/github-pr-watcher/` | Silent background daemon for the desktop Antigravity App (macOS, Linux, Windows). Watches open PRs and wakes an Antigravity agent only when actionable events arrive. |
| **Issue Handoff Skill** | `skills/github-issue-handoff/` | Implement a GitHub issue, validate locally, and open PRs with `jj`. |
| **PR Review Responder Skill** | `skills/pr-review-responder/` | Address PR review feedback and failing CI checks, re-validate, and reply inline. |
| **PR Merge Skill** | `skills/pr-merge/` | Verify approval, CI, and review gates and merge ready PRs (including stacked PRs). |
| **Shared VCS & Auth Reference** | `references/github-vcs.md` | Shared `jj`, GitHub auth, and push conventions used by the skills. |

## How It Works

```text
GitHub App Webhook ──► HTTPS Tunnel / Proxy ──► Local PR Watcher
   (optional)                                           │
                                (periodic poll) ◄───────┘
                                                        │
                               only on real event       ▼
                              (0 tokens while idle)  Antigravity Agent
```

- **Silent while idle**: No agent session is created or woken until a repository collaborator comments, CI fails, or a PR becomes ready to merge.
- **Per-PR conversation continuity**: Follow-up review rounds resume the same Antigravity conversation per PR.
- **Stacked-PR aware**: Handles dependent PRs safely without premature merges or false CI failures.

## Prerequisites

- **Desktop Antigravity App** (sidecars run in the desktop App; skills also work in `agy` CLI).
- **[`uv`](https://docs.astral.sh/uv/)** (`winget install astral-sh.uv` on Windows; `brew install uv` on macOS) on `PATH` — automatically provisions Python and dependencies for the sidecar.
- **Jujutsu (`jj`)** (`winget install jj-vcs.jj` on Windows; `brew install jj` on macOS) initialized in your target checkout (`jj git init --colocate`).
- **GitHub CLI (`gh`)** (`winget install GitHub.cli` on Windows; `brew install gh` on macOS) authenticated for your target repository.
- **[`AmadeusITGroup/gh-app-auth`](https://github.com/AmadeusITGroup/gh-app-auth)** (`gh extension install AmadeusITGroup/gh-app-auth` and `gh app-auth gitconfig --sync`) configured for a personal GitHub App so unattended runs act as `<your-bot>[bot]` (**required** for the sidecar; **optional** for interactive skill runs).
- *(Optional, for instant push)* An HTTPS tunnel or reverse proxy forwarding to the sidecar's local webhook port (e.g., Cloudflare Tunnel, Tailscale Funnel, ngrok, or `gh webhook forward`).

## Quick Start

### 1. Install the Plugin

```bash
git clone https://github.com/leonsenft/agy-machine.git
agy plugin install ./agy-machine
```

*(Alternatively, copy or symlink the repository into `~/.gemini/config/plugins/agy-machine`.)*

### 2. Configure & Enable in the Antigravity App

Because the sidecar declares setup arguments and scoped permissions, Antigravity installs the plugin **Disabled** until you review and enable it:

1. Open **Antigravity App** → **Plugins** → **Installed**.
2. Click **More actions (`⋮`)** on **Antigravity Machine** → **Enable**.
3. Fill in the **Set Up** dialog (see [`sidecars/github-pr-watcher/sidecar.json`](sidecars/github-pr-watcher/sidecar.json) for field descriptions and defaults; polling is enabled by default with webhooks disabled).
4. Review the scoped **Agent Permissions** and click **Enable**.

> **Unattended sidecar permissions:** Sidecar-spawned conversations run in a **dedicated sidecar project** (separate from your interactive workspace) and **auto-deny unapproved unsandboxed commands** rather than prompting. Sandboxed build/test commands run normally; toolchains requiring unsandboxed host, GPU, or network access must be allowlisted in that sidecar project's (or global) permissions.

Antigravity stores your argument values privately in `~/.gemini/config/config.json` — no secrets are stored in this repository.

### 3. Optional: Instant Push Webhooks

By default, the sidecar polls GitHub periodically. For instant wakeups, forward a public HTTPS endpoint to the sidecar's local webhook port using any HTTPS tunnel or reverse proxy (such as Cloudflare Tunnel, Tailscale Funnel, ngrok, or `gh webhook forward`):

1. Set `WEBHOOK_PORT` (e.g., `8787`) and a random `GITHUB_WEBHOOK_SECRET` (`openssl rand -hex 32`) in the sidecar setup.
2. Forward your public HTTPS endpoint to `http://127.0.0.1:8787`.
3. In **GitHub App Settings** → **Webhook**, enable **Active**, set the **Webhook URL** (`https://<your-webhook-host>/`) and matching **Secret**, and subscribe to:
   `Pull request`, `Pull request review`, `Pull request review comment`, `Pull request review thread`, `Issue comment`, `Check suite`, `Check run`, `Workflow run`.
4. Verify reachability:
   ```bash
   curl -fsS https://<your-webhook-host>/health
   # {"status":"ok"}
   ```

#### Example: Cloudflare Named Tunnel

If you own a domain on Cloudflare, you can expose webhooks without opening router ports:

1. In **Cloudflare Zero Trust Dashboard** → **Networks** → **Tunnels** → **Create a tunnel** → **Cloudflared**, add a **Public Hostname** route from `gh-webhooks.<your-domain>` to `http://127.0.0.1:8787`.
2. Install `cloudflared` and register the connector using the token command shown by Cloudflare, then set your GitHub App **Webhook URL** to `https://gh-webhooks.<your-domain>/`.

## Local Validation & Testing

```bash
# Unit and webhook tests
uv run --locked --no-dev python sidecars/github-pr-watcher/test_watcher.py -v

# Lint and formatting
uv run --locked ruff check sidecars/github-pr-watcher/
uv run --locked ruff format --check sidecars/github-pr-watcher/

# Plugin manifest validation (requires agy CLI)
agy plugin validate --strict .
```

## Operations & Troubleshooting

- **Startup errors:** Check `lastError` on the plugin's **Automations** tab if the sidecar fails to start.
- **Desktop runtime `PATH`:** The desktop Antigravity App launches the sidecar via `uv` using the GUI process's `PATH` (not interactive shell dotfiles like `~/.zshrc`). Ensure `uv`, `gh`, `jj`, and `agentapi` (provided by Antigravity) are on the GUI `PATH`.
- **Sandboxed Linux hosts:** If Linux sidecar sandboxing is enabled, ensure the sidecar has outbound access to GitHub (and `uv`'s cache/network on first run) and read access to your `gh` / `gh-app-auth` config.
- **Seeding an existing repository:** To mark existing bot-authored PR comments as seen before enabling the sidecar:
  ```bash
  uv run --script sidecars/github-pr-watcher/watcher.py \
    --repo owner/repo \
    --bot-login my-agent \
    --snapshot
  ```
- **Resetting tracked state:** Delete `state.json` in the sidecar's data directory (`$ANTIGRAVITY_EXECUTABLE_DATA_DIR/state.json`, or `~/.gemini/antigravity/sidecar_data/github-pr-watcher/data/state.json` standalone).
- **Repositories without CI:** Auto-merge requires passing status checks; repositories without CI workflows will not auto-trigger merges.

## Roadmap

- **Proactive issue & label automation**: Trigger implementation from labeled issues through the same GitHub App listener.
- **Multi-repository routing**: Watch multiple repositories from a single sidecar instance.

## License

[MIT](./LICENSE)
