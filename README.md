# Gravship

Autonomous **agentic SDLC** for GitHub in **Google Antigravity** (App & CLI) that runs on your existing Antigravity subscription — **0 LLM tokens and 0 chat noise while idle**.

Takes work from **issue handoff and implementation** through **code review, CI recovery, and stacked-safe squash-merging** (addressing feedback and failing checks with `fixup!` commits while watching open PRs silently in the background), and is designed to expand into **proactive issue and task automation**.

## What's Included

| Component | Path | Purpose |
| :--- | :--- | :--- |
| **Desktop Sidecar** | `sidecars/github-pr-watcher/` | Silent background daemon (stdlib-only Python 3) for the desktop Antigravity App across macOS, Linux, and Windows. Polls via two-stage GraphQL (plus optional signed GitHub webhooks) and invokes `agentapi new-conversation` / `agentapi send-message --as-user` only when actionable events arrive. |
| **Issue Handoff Skill** | `skills/github-issue-handoff/` | Implement a GitHub issue or Projects v2 item, validate against the repo's CI suite, and open single-commit or stacked PRs with `jj`. |
| **PR Review Responder Skill** | `skills/pr-review-responder/` | Inspect inline review threads & failing CI logs (including sidecar `REVIEW_FEEDBACK` / `CI_FAILED` events), push `fixup!` commits, rebase stacked PRs, re-validate, and reply inline (as the bot when configured, or via plain `gh` interactively). |
| **PR Merge Skill** | `skills/pr-merge/` | Re-verify approval, CI, and thread gates (manual or sidecar `READY_TO_MERGE`), execute stacked-safe squash-merges into the default branch, and retarget/rebase open child PRs. |
| **Shared VCS & Auth Reference** | `references/github-vcs.md` | Shared preflight checks, `jj`, two-mode GitHub authentication (fail-closed `gh-app-auth` for sidecar runs vs. plain-`gh` fallback for interactive skills), shell-safe quoting (bash & PowerShell), local CI validation, and push conventions. |

## Architecture

```text
GitHub App Webhook ───► HTTPS Tunnel / Proxy ────► 127.0.0.1:8787 (watcher.py)
   (optional)                                             │
                              (5-min safety-net poll) ◄───┘
                                                          │
                                 only on real event       ▼
                            (0 tokens while idle)   agentapi new-conversation /
                                                    agentapi send-message --as-user
                                                          │
                                                          ▼
                                             Antigravity App Agent
                                     (fixup! commits, replies, squash-merge)
```

- **Silent while idle**: `watcher.py` runs as an Antigravity App sidecar (`restart_policy: "always"`). No agent session is created or woken until a repository owner/collaborator/member comments, CI fails, or a PR becomes merge-ready.
- **Per-PR conversation continuity**: Persists each PR's `conversation_id` in `$ANTIGRAVITY_EXECUTABLE_DATA_DIR/state.json` so follow-up review rounds resume the same conversation (`agentapi send-message --as-user`), falling back cleanly to `new-conversation` if archived.
- **Stacked-PR safe**:
  - Ignores superseded `CANCELLED` / `STALE` CI checks from stacked pushes (never triggers false `CI_FAILED` and never counts as `SUCCESS`).
  - Never auto-merges a stacked child PR (`baseRefName != defaultBranch`).
  - Retargets and rebases open child PRs (preserving multi-commit `fixup!` chains) onto the default branch after squash-merging a parent PR.

## Prerequisites

- **Desktop Antigravity App** (sidecars run in the desktop Antigravity App; skills also work in `agy` CLI).
- **Python 3.15+** (`python3` on `PATH` — standard library only, no `pip install` needed).
  - **Windows setup**: Disable the Microsoft Store `python3.exe` App Execution Alias (**Settings → Apps → Advanced app settings → App execution aliases**), and either install Python with `uv python install --default` (which exposes `python3.exe`) or create a `python3.exe` hardlink beside `python.exe`.
- **Jujutsu (`jj`)** (`winget install jj-vcs.jj` on Windows; `brew install jj` on macOS) initialized in your target repository checkout (`jj git init --colocate`).
- **Native GitHub CLI (`gh`)** (`winget install GitHub.cli` on Windows; `brew install gh` on macOS) authenticated for your target repository.
- **[`AmadeusITGroup/gh-app-auth`](https://github.com/AmadeusITGroup/gh-app-auth)** (`gh extension install AmadeusITGroup/gh-app-auth` and `gh app-auth gitconfig --sync`) configured for a personal GitHub App so unattended runs author commits, PRs, and review replies as `<your-bot>[bot]` (**required** for the background `github-pr-watcher` sidecar; **optional** when running skills interactively in ad-hoc prompts with plain `gh`).
- *(Optional, for instant push)* An HTTPS tunnel or reverse proxy forwarding to `127.0.0.1:<WEBHOOK_PORT>` (e.g., Cloudflare Tunnel, Tailscale Funnel, ngrok, or `gh webhook forward`).

## Quick Start

### 1. Install the Plugin

Clone the repo and install it with the Antigravity CLI:

```bash
git clone https://github.com/leonsenft/gravship.git
agy plugin install ./gravship
```

*(Alternatively, copy or symlink the repository into `~/.gemini/config/plugins/gravship`.)*

### 2. Configure & Enable in the Antigravity App

Because the bundled sidecar declares setup arguments and scoped `agent_permissions`, Antigravity installs the plugin in a **Disabled** state until you review and enable it:

1. Open the desktop **Antigravity App** → **Plugins** → **Installed**.
2. Click **More actions (`⋮`)** on **Gravship** → **Enable**.
3. Fill in the **Set Up** dialog for **GitHub PR Watcher**:
   - `WORKSPACE`: Select your local Jujutsu (`.jj`) repository checkout folder.
   - `REPO`: Target repository in `owner/repo` format.
   - `BOT_LOGIN`: Required GitHub App bot login (e.g., `my-agent` — `[bot]` suffix is normalized automatically). The sidecar only watches PRs authored by this bot and ignores the bot's own comments to prevent self-trigger loops.
   - `MODEL`: Antigravity model ID or tier used for `agentapi` PR conversations (default `gemini-pro-orchestrator`).
   - `WEBHOOK_PORT`: Local HTTP port for signed GitHub webhooks (default `0` for zero-infra polling; set e.g. `8787` when forwarding webhooks via an HTTPS tunnel or reverse proxy).
   - `GITHUB_WEBHOOK_SECRET`: Shared HMAC secret (e.g. `openssl rand -hex 32`) matching your GitHub App Webhook secret when `WEBHOOK_PORT > 0` (leave at default `disabled` when `WEBHOOK_PORT` is `0`).
   - `POLL_INTERVAL_SECS`: Safety-net GraphQL poll interval in seconds (default `300`).
4. Review the scoped **Agent Permissions** (`workspace_uris` limited to `${WORKSPACE}`, plus least-privilege `gh app-auth` and `jj` subcommand grants for POSIX and Windows PowerShell) and click **Enable**.

   > **Note on unattended sidecar permissions:** Sidecar-spawned conversations run unattended in a **dedicated sidecar project** (separate from your interactive workspace project) and **auto-deny unapproved unsandboxed commands** rather than pausing to prompt. Local build/test commands that run inside the Terminal Sandbox proceed automatically under **Request Review** / **Auto**, whereas toolchains requiring unsandboxed host, GPU, or network access (such as native Windows graphics/game test runners or package downloads) must be allowlisted in **that sidecar project's permissions** (or global permissions).

Antigravity stores your argument values privately in `~/.gemini/config/config.json` — no secrets are ever stored in this repository.

### 3. Optional: Instant Push Webhooks

When `WEBHOOK_PORT > 0`, `watcher.py` listens on `http://127.0.0.1:<WEBHOOK_PORT>` for standard HMAC-signed GitHub webhooks (`X-Hub-Signature-256`). Any HTTPS tunnel or local reverse proxy that forwards requests to that loopback port (preserving the raw request body and `Content-Length` header) can be used — for example, Cloudflare Tunnel, Tailscale Funnel, ngrok, or `gh webhook forward`:

1. Set `WEBHOOK_PORT` to `8787` and `GITHUB_WEBHOOK_SECRET` to a random HMAC secret (`openssl rand -hex 32`) in the sidecar setup.
2. Forward a public HTTPS endpoint to `http://127.0.0.1:8787`.
3. In your **GitHub App Settings** → **Webhook**:
   - Enable **Active**
   - **Webhook URL**: `https://<your-webhook-host>/`
   - **Secret**: Same secret entered in `GITHUB_WEBHOOK_SECRET`
   - Subscribe to events: `Pull request`, `Pull request review`, `Pull request review comment`, `Pull request review thread`, `Issue comment`, `Check suite`, `Check run`, `Workflow run`
4. Verify end-to-end reachability:
   ```bash
   curl -fsS https://<your-webhook-host>/health
   # {"status":"ok"}
   ```

#### Example: Cloudflare Named Tunnel

If you own a domain on Cloudflare, you can forward webhooks without opening router ports using a free Cloudflare Named Tunnel:

1. In **Cloudflare Zero Trust Dashboard** → **Networks** → **Tunnels** → **Create a tunnel** → **Cloudflared**.
2. Add a **Public Hostname** route pointing `gh-webhooks.<your-domain>` to `http://127.0.0.1:8787`.
3. Install `cloudflared` on your desktop and register the tunnel connector using the token command shown by Cloudflare (e.g., `cloudflared service install <TOKEN>`), then set your GitHub App **Webhook URL** to `https://gh-webhooks.<your-domain>/`.

## Local Validation & Testing

Run the sidecar unit and loopback HTTP webhook tests:

```bash
python3 sidecars/github-pr-watcher/test_watcher.py -v
```

Validate the Antigravity plugin package locally (requires `agy` CLI):

```bash
agy plugin validate --strict .
```

## Operations & Troubleshooting

- **Startup prerequisite diagnostics (`ERRORED` / `BACKOFF`):** Antigravity does not validate host CLI binaries at plugin install time. Instead, `watcher.py` verifies `gh` (native `gh.exe` on Windows), `gh-app-auth` for `REPO`, `agentapi`, `jj`, and `${WORKSPACE}/.jj` at startup and exits non-zero with an actionable remediation message in `lastError` on the plugin's **Automations** tab if anything is missing.
- **Seeding an existing repository without replaying old comments:** Before enabling the sidecar on a repository with existing bot-authored open PRs, run a one-time snapshot to mark current reviews and comments as seen (pass `--state-file` if targeting a specific `state.json`):
  ```bash
  python3 sidecars/github-pr-watcher/watcher.py \
    --repo owner/repo \
    --bot-login my-agent \
    --snapshot
  ```
- **Resetting tracked state:** Per-PR conversation IDs and seen event IDs are stored in `$ANTIGRAVITY_EXECUTABLE_DATA_DIR/state.json` (falling back to `~/.gemini/antigravity/sidecar_data/github-pr-watcher/data/state.json` when run standalone). Delete this file to reset tracked PR state.
- **Repositories without CI workflows:** `READY_TO_MERGE` requires `ci_state == "SUCCESS"`. Repositories with no configured status checks or GitHub Actions workflows report `NONE` and will not auto-trigger merges.
- **Desktop runtime `PATH`:** The desktop Antigravity App launches the sidecar via `python3` using the GUI process's `PATH` (not an interactive shell dotfile such as `~/.zshrc`). Ensure `python3`, `gh`, `jj`, and `agentapi` (provided by the Antigravity desktop runtime) are on the desktop app's `PATH`; if `python3` itself is missing from `PATH`, Antigravity cannot spawn `watcher.py` to run its startup diagnostics.
- **Sandboxed Linux hosts:** If Linux sidecar sandboxing is enabled on your host, ensure the sidecar has outbound access to `api.github.com` / `github.com` and read access to your `gh` / `gh-app-auth` configuration.

## Roadmap

- **Proactive issue & label automation**: Route `issues` / `issue_comment` webhooks (e.g., an `agent:ready` label) through the same GitHub App webhook listener, toggled via sidecar configuration arguments.
- **Multi-repository routing**: Map multiple repositories to their local workspaces from a single sidecar instance.

## License

[MIT](./LICENSE)
