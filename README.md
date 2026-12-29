# Antigravity Machine

An autonomous GitHub workflow plugin for **Google Antigravity** (App & CLI) that runs on your existing Antigravity subscription — **0 LLM tokens and 0 chat noise while idle**.

Built to start with end-to-end **Pull Request lifecycle automation** (watching open PRs, addressing review feedback & CI failures with `fixup!` commits, and stacked-safe squash-merging on approval) and designed to grow into **proactive issue/task automation** through the same GitHub App webhook listener.

## What's Included

| Component | Path | Purpose |
| :--- | :--- | :--- |
| **Desktop Sidecar** | `sidecars/github-pr-watcher/` | Silent background daemon (stdlib-only Python 3) for the desktop Antigravity App. Listens for signed GitHub webhooks (plus a safety-net GraphQL poll) and invokes `agentapi new-conversation` / `agentapi send-message` only when actionable events arrive. |
| **Issue Handoff Skill** | `skills/github-issue-handoff/` | Implement a GitHub issue or Projects v2 item, validate against the repo's CI suite, and open single-commit or stacked PRs with `jj`. |
| **PR Review Responder Skill** | `skills/pr-review-responder/` | Inspect inline review threads & failing CI logs (including sidecar `REVIEW_FEEDBACK` / `CI_FAILED` events), push `fixup!` commits, rebase stacked PRs, re-validate, and reply inline (as the bot when configured, or via plain `gh` interactively). |
| **PR Merge Skill** | `skills/pr-merge/` | Re-verify approval, CI, and thread gates (manual or sidecar `READY_TO_MERGE`), execute stacked-safe squash-merges into the default branch, and retarget/rebase open child PRs. |
| **Shared VCS & Auth Reference** | `references/github-vcs.md` | Shared `jj`, two-mode GitHub authentication (fail-closed `gh-app-auth` for sidecar runs vs. plain-`gh` fallback for interactive skills), syncing, local CI validation, and push conventions. |

## Architecture

```text
GitHub App Webhook ──► Cloudflare Named Tunnel ──► 127.0.0.1:8787 (watcher.py)
                                                          │
                              (5-min safety-net poll) ◄───┘
                                                          │
                                 only on real event       ▼
                            (0 tokens while idle)   agentapi new-conversation /
                                                    agentapi send-message
                                                          │
                                                          ▼
                                             Antigravity App Agent
                                     (fixup! commits, replies, squash-merge)
```

- **Silent while idle**: `watcher.py` runs as an Antigravity App sidecar (`restart_policy: "always"`). No agent session is created or woken until a repository owner/collaborator/member comments, CI fails, or a PR becomes merge-ready.
- **Per-PR conversation continuity**: Persists each PR's `conversation_id` in `$ANTIGRAVITY_EXECUTABLE_DATA_DIR/state.json` so follow-up review rounds resume the same conversation (`agentapi send-message`), falling back cleanly to `new-conversation` if archived.
- **Stacked-PR safe**:
  - Ignores superseded `CANCELLED` / `STALE` CI checks from stacked pushes (never triggers false `CI_FAILED` and never counts as `SUCCESS`).
  - Never auto-merges a stacked child PR (`baseRefName != defaultBranch`).
  - Retargets and rebases open child PRs onto the default branch after squash-merging a parent PR.

## Prerequisites

- **Desktop Antigravity App** (sidecars run in the desktop Antigravity App; skills also work in `agy` CLI).
- **[`uv`](https://docs.astral.sh/uv/)** on `PATH` (automatically provisions Python 3.15+ for the stdlib-only sidecar — no manual Python install or `pip install` needed).
- **Jujutsu (`jj`)** initialized in your target repository checkout.
- **GitHub CLI (`gh`)** authenticated for your target repository.
- **[`AmadeusITGroup/gh-app-auth`](https://github.com/AmadeusITGroup/gh-app-auth)** configured for a personal GitHub App so unattended runs author commits, PRs, and review replies as `<your-bot>[bot]` (**required** for the background `github-pr-watcher` sidecar; **optional** when running skills interactively in ad-hoc prompts with plain `gh`).
- *(Optional, for instant push)* **`cloudflared`** with a free Cloudflare Named Tunnel on a domain you own.

## Quick Start

### 1. Install the Plugin

Clone the repo and install it with the Antigravity CLI:

```bash
git clone https://github.com/leonsenft/agy-machine.git
agy plugin install ./agy-machine
```

*(Alternatively, copy or symlink the repository into `~/.gemini/config/plugins/agy-machine`.)*

### 2. Configure & Enable in the Antigravity App

Because the bundled sidecar declares setup arguments and scoped `agent_permissions`, Antigravity installs the plugin in a **Disabled** state until you review and enable it:

1. Open the desktop **Antigravity App** → **Plugins** → **Installed**.
2. Click **More actions (`⋮`)** on **Antigravity Machine** → **Enable**.
3. Fill in the **Set Up** dialog for **GitHub PR Watcher**:
   - `WORKSPACE`: Select your local repository checkout folder.
   - `REPO`: Target repository in `owner/repo` format.
   - `BOT_LOGIN`: Required GitHub App bot login (e.g., `my-agent` — `[bot]` suffix is normalized automatically). The sidecar only watches PRs authored by this bot and ignores the bot's own comments to prevent self-trigger loops.
   - `WEBHOOK_PORT`: Local HTTP port for signed GitHub webhooks (default `8787`; set `0` to disable webhook listener and use polling only).
   - `GITHUB_WEBHOOK_SECRET`: Shared HMAC secret (e.g. `openssl rand -hex 32`) matching your GitHub App Webhook secret when `WEBHOOK_PORT` > 0 (because the Set Up dialog requires every field to be non-empty, enter `disabled` when `WEBHOOK_PORT` is `0`).
   - `POLL_INTERVAL_SECS`: Safety-net GraphQL poll interval in seconds (default `300`).
4. Review the scoped **Agent Permissions** (`read_file`, `write_file` limited to `${WORKSPACE}`, plus `gh`, `jj`) and click **Enable**.

   > **Note on least-privilege permissions:** Language-specific build, lint, or test runners (such as `cargo`, `pytest`, `npm`, or `go`) are intentionally not pre-granted and will prompt for approval when the agent validates fixes unless you grant them for your workspace.

Antigravity stores your argument values privately in `~/.gemini/config/config.json` — no secrets are ever stored in this repository.

### 3. Optional: Instant Push Webhooks via Cloudflare Named Tunnel

If you own a domain on Cloudflare, you can receive instant GitHub webhooks without opening router ports or paying for hosting (Cloudflare Zero Trust Named Tunnels store their ingress rules in Cloudflare's cloud):

1. In **Cloudflare Zero Trust Dashboard** → **Networks** → **Tunnels** → **Create a tunnel** → **Cloudflared**.
2. Add a **Public Hostname** route:
   - Hostname: `gh-webhooks.<your-domain>`
   - Service: `http://127.0.0.1:8787`
3. Install `cloudflared` on your desktop and register the tunnel connector using the single token command shown by Cloudflare (e.g., `cloudflared service install <TOKEN>`).
4. In your **GitHub App Settings** → **Webhook**:
   - Enable **Active**
   - **Webhook URL**: `https://gh-webhooks.<your-domain>/`
   - **Secret**: Same secret entered in `GITHUB_WEBHOOK_SECRET`
   - Subscribe to events: `Pull request`, `Pull request review`, `Pull request review comment`, `Issue comment`, `Check suite`, `Check run`, `Workflow run`
5. Verify end-to-end reachability:
   ```bash
   curl -fsS https://gh-webhooks.<your-domain>/health
   # {"status":"ok"}
   ```

## Local Validation & Testing

Run the sidecar unit and loopback HTTP webhook tests:

```bash
uv run --locked --no-dev python sidecars/github-pr-watcher/test_watcher.py -v
```

Lint and check formatting on the sidecar:

```bash
uv run --locked ruff check sidecars/github-pr-watcher/
uv run --locked ruff format --check sidecars/github-pr-watcher/
```

Validate the Antigravity plugin package locally (requires `agy` CLI):

```bash
agy plugin validate --strict .
```

## Operations & Troubleshooting

- **Seeding an existing repository without replaying old comments:** Before enabling the sidecar on a repository with existing bot-authored open PRs, run a one-time snapshot to mark current reviews and comments as seen (pass `--state-file` if targeting a specific `state.json`):
  ```bash
  uv run --script sidecars/github-pr-watcher/watcher.py \
    --repo owner/repo \
    --bot-login my-agent \
    --snapshot
  ```
- **Resetting tracked state:** Per-PR conversation IDs and seen event IDs are stored in `$ANTIGRAVITY_EXECUTABLE_DATA_DIR/state.json` (falling back to `~/.gemini/antigravity/sidecar_data/github-pr-watcher/data/state.json` when run standalone). Delete this file to reset tracked PR state.
- **Repositories without CI workflows:** `READY_TO_MERGE` requires `ci_state == "SUCCESS"`. Repositories with no configured status checks or GitHub Actions workflows report `NONE` and will not auto-trigger merges.
- **Desktop runtime `PATH`:** The sidecar requires `uv`, `gh`, and `agentapi` (provided by the Antigravity desktop runtime) on the desktop app's `PATH` (spawned agent runs also use `jj`).

## Roadmap

- **Proactive issue & label automation**: Route `issues` / `issue_comment` webhooks (e.g., an `agent:ready` label) through the same GitHub App webhook listener, toggled via sidecar configuration arguments.
- **Multi-repository routing**: Map multiple repositories to their local workspaces from a single sidecar instance.

## License

[MIT](./LICENSE)
