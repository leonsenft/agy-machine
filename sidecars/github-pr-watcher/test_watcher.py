#!/usr/bin/env python3
"""Unit tests for the general-purpose Antigravity Desktop Sidecar PR watcher."""

from __future__ import annotations

import hashlib
import hmac
import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import watcher


def make_pr(
    number: int = 14,
    base: str = "main",
    head: str = "feat/part-1",
    head_oid: str = "abc123",
    is_draft: bool = False,
    mergeable: str = "MERGEABLE",
    review_decision: str | None = None,
    reviews: list | None = None,
    comments: list | None = None,
    threads: list | None = None,
    checks: list | None = None,
    rollup_state: str = "SUCCESS",
) -> dict:
    return {
        "number": number,
        "title": "Test PR",
        "url": f"https://github.com/octocat/example-repo/pull/{number}",
        "state": "OPEN",
        "isDraft": is_draft,
        "baseRefName": base,
        "headRefName": head,
        "headRefOid": head_oid,
        "mergeable": mergeable,
        "mergeStateStatus": "CLEAN",
        "reviewDecision": review_decision,
        "updatedAt": "2026-12-26T20:00:00Z",
        "reviews": {"nodes": reviews or []},
        "comments": {"nodes": comments or []},
        "reviewThreads": {"nodes": threads or []},
        "commits": {
            "nodes": [
                {
                    "commit": {
                        "oid": head_oid,
                        "statusCheckRollup": {
                            "state": rollup_state,
                            "contexts": {
                                "nodes": checks
                                if checks is not None
                                else [
                                    {
                                        "__typename": "CheckRun",
                                        "name": "CI",
                                        "status": "COMPLETED",
                                        "conclusion": "SUCCESS",
                                        "detailsUrl": "https://example.com/ci",
                                    }
                                ]
                            },
                        },
                    }
                }
            ]
        },
    }


class WatcherTests(unittest.TestCase):
    def test_ignores_bot_replies_and_triggers_on_human_followup(self) -> None:
        state = {"prs": {}}
        pr = make_pr(
            threads=[
                {
                    "id": "T1",
                    "isResolved": False,
                    "path": "src/main.rs",
                    "line": 10,
                    "comments": {
                        "nodes": [
                            {
                                "databaseId": 1,
                                "author": {"login": "octocat"},
                                "createdAt": "2026-12-26T01:00:00Z",
                                "body": "Initial question",
                            },
                            {
                                "databaseId": 2,
                                "author": {"login": "my-agent-bot"},
                                "createdAt": "2026-12-26T02:00:00Z",
                                "body": "Bot reply",
                            },
                        ]
                    },
                }
            ]
        )
        # Initial run: latest comment in unresolved thread is from bot -> silent
        events = watcher.evaluate_pr("main", pr, watcher.get_pr_state(state, 14), "my-agent-bot", {"octocat"})
        self.assertEqual(events, [])

        # Human replies -> REVIEW_FEEDBACK fires once
        pr["reviewThreads"]["nodes"][0]["comments"]["nodes"].append(
            {
                "databaseId": 3,
                "author": {"login": "octocat"},
                "createdAt": "2026-12-26T03:00:00Z",
                "body": "Please refactor",
            }
        )
        events = watcher.evaluate_pr("main", pr, watcher.get_pr_state(state, 14), "my-agent-bot", {"octocat"})
        self.assertEqual([e["type"] for e in events], ["REVIEW_FEEDBACK"])
        self.assertEqual(events[0]["details"]["threadComments"][0]["databaseId"], 3)

        # Next poll with no changes -> silent
        events = watcher.evaluate_pr("main", pr, watcher.get_pr_state(state, 14), "my-agent-bot", {"octocat"})
        self.assertEqual(events, [])

    def test_ready_to_merge_handles_null_review_decision_and_blocks_stacked_child(self) -> None:
        state = {"prs": {}}
        approved_review = {
            "databaseId": 10,
            "state": "APPROVED",
            "submittedAt": "2026-12-26T04:00:00Z",
            "author": {"login": "octocat"},
            "body": "",
        }
        # PR targeting main -> READY_TO_MERGE even when reviewDecision is null
        pr_main = make_pr(number=14, base="main", review_decision=None, reviews=[approved_review])
        events = watcher.evaluate_pr("main", pr_main, watcher.get_pr_state(state, 14), "my-agent-bot", {"octocat"})
        self.assertEqual([e["type"] for e in events], ["READY_TO_MERGE"])

        # Stacked child PR targeting parent branch -> MUST NOT emit READY_TO_MERGE
        pr_child = make_pr(
            number=15,
            base="feat/part-1",
            head="feat/part-2",
            review_decision=None,
            reviews=[approved_review],
        )
        events_child = watcher.evaluate_pr("main", pr_child, watcher.get_pr_state(state, 15), "my-agent-bot", {"octocat"})
        self.assertEqual(events_child, [])

    def test_ci_failure_fires_once_per_sha_and_ignores_cancelled(self) -> None:
        state = {"prs": {}}
        pr = make_pr(
            head_oid="sha_fail",
            rollup_state="FAILURE",
            checks=[
                {
                    "__typename": "CheckRun",
                    "name": "Format",
                    "status": "COMPLETED",
                    "conclusion": "FAILURE",
                    "detailsUrl": "https://example.com/fail",
                }
            ],
        )
        e1 = watcher.evaluate_pr("main", pr, watcher.get_pr_state(state, 14), "my-agent-bot", {"octocat"})
        e2 = watcher.evaluate_pr("main", pr, watcher.get_pr_state(state, 14), "my-agent-bot", {"octocat"})
        self.assertEqual([e["type"] for e in e1], ["CI_FAILED"])
        self.assertEqual(e2, [])

        # CANCELLED runs must neither fire CI_FAILED nor satisfy READY_TO_MERGE
        pr_cancelled = make_pr(
            number=15,
            head_oid="sha_cancelled",
            rollup_state="FAILURE",
            reviews=[
                {
                    "databaseId": 11,
                    "state": "APPROVED",
                    "submittedAt": "2026-12-26T04:00:00Z",
                    "author": {"login": "octocat"},
                    "body": "",
                }
            ],
            checks=[
                {
                    "__typename": "CheckRun",
                    "name": "Format",
                    "status": "COMPLETED",
                    "conclusion": "CANCELLED",
                    "detailsUrl": "https://example.com/cancel",
                }
            ],
        )
        e_cancel = watcher.evaluate_pr("main", pr_cancelled, watcher.get_pr_state(state, 15), "my-agent-bot", {"octocat"})
        self.assertEqual(e_cancel, [])

    def test_parse_conversation_id_formats(self) -> None:
        uuid = "ed2ec4c2-990f-4f7f-a88d-a7dff87ec40e"
        self.assertEqual(watcher.parse_conversation_id(f"{uuid}\n"), uuid)
        self.assertEqual(watcher.parse_conversation_id(json.dumps({"conversation_id": uuid})), uuid)
        self.assertEqual(watcher.parse_conversation_id(f"Created conversation_id: {uuid}\n"), uuid)

    def test_dispatch_reuses_conversation_and_falls_back(self) -> None:
        uuid1 = "11111111-1111-1111-1111-111111111111"
        uuid2 = "22222222-2222-2222-2222-222222222222"
        pr_state = {"conversation_id": None}

        with mock.patch("subprocess.run") as mrun:
            mrun.return_value = mock.Mock(returncode=0, stdout=f"{uuid1}\n", stderr="")
            action, cid = watcher.dispatch_to_agentapi(pr_state, "hello")
            self.assertEqual(action, "new-conversation")
            self.assertEqual(cid, uuid1)
            self.assertEqual(pr_state["conversation_id"], uuid1)

            # Second dispatch uses send-message
            mrun.return_value = mock.Mock(returncode=0, stdout="", stderr="")
            action, cid = watcher.dispatch_to_agentapi(pr_state, "followup")
            self.assertEqual(action, "send-message")
            self.assertEqual(cid, uuid1)

            # If send-message fails, falls back to new-conversation
            mrun.side_effect = [
                mock.Mock(returncode=1, stdout="", stderr="not found"),
                mock.Mock(returncode=0, stdout=json.dumps({"id": uuid2}), stderr=""),
            ]
            action, cid = watcher.dispatch_to_agentapi(pr_state, "retry")
            self.assertEqual(action, "new-conversation")
            self.assertEqual(cid, uuid2)
            self.assertEqual(pr_state["conversation_id"], uuid2)

    def test_webhook_hmac_verification(self) -> None:
        payload = b'{"action":"submitted"}'
        secret = "super-secret"
        sig = "sha256=" + hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
        self.assertTrue(watcher.verify_github_signature(secret, payload, sig))
        self.assertFalse(watcher.verify_github_signature(secret, payload, "sha256=deadbeef"))
        self.assertFalse(watcher.verify_github_signature(secret, payload, None))

    def test_webhook_http_server_health_ping_and_wake(self) -> None:
        secret = "test-webhook-secret"
        wake = threading.Event()
        server = watcher.start_webhook_server(0, secret, wake)
        port = server.server_address[1]
        try:
            # 1. GET /health -> 200
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health") as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(json.loads(resp.read()), {"status": "ok"})

            # 2. Bad signature -> 401
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/",
                data=b"{}",
                headers={"X-GitHub-Event": "ping", "X-Hub-Signature-256": "sha256=bad"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req)
            self.assertEqual(ctx.exception.code, 401)
            self.assertFalse(wake.is_set())

            # 3. Signed ping -> 200 without waking sync loop
            ping_body = b'{"zen":"Keep it logically awesome."}'
            ping_sig = "sha256=" + hmac.new(secret.encode(), ping_body, hashlib.sha256).hexdigest()
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/",
                data=ping_body,
                headers={"X-GitHub-Event": "ping", "X-Hub-Signature-256": ping_sig},
                method="POST",
            )
            with urllib.request.urlopen(req) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(json.loads(resp.read()), {"ok": True, "event": "ping"})
            self.assertFalse(wake.is_set())

            # 4. Signed pull_request_review -> 202 and wakes sync loop immediately
            ev_body = b'{"action":"submitted"}'
            ev_sig = "sha256=" + hmac.new(secret.encode(), ev_body, hashlib.sha256).hexdigest()
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/",
                data=ev_body,
                headers={"X-GitHub-Event": "pull_request_review", "X-Hub-Signature-256": ev_sig},
                method="POST",
            )
            with urllib.request.urlopen(req) as resp:
                self.assertEqual(resp.status, 202)
            self.assertTrue(wake.is_set())
        finally:
            server.shutdown()
            server.server_close()

    def test_prompt_and_sidecar_json_are_repo_agnostic(self) -> None:
        manifest_path = Path(__file__).resolve().parent / "sidecar.json"
        raw = manifest_path.read_text(encoding="utf-8")
        data = json.loads(raw)
        self.assertEqual(data["display_name"], "GitHub PR Watcher")
        self.assertEqual(data["command"], "python3")
        self.assertEqual(data["restart_policy"], "always")
        self.assertIn("--webhook-port", data["args"])
        self.assertEqual(data["env"]["GITHUB_WEBHOOK_SECRET"], "${GITHUB_WEBHOOK_SECRET}")
        self.assertNotIn("builtin", data)

        prompt = watcher.build_agent_prompt(
            "octocat/example-repo",
            "/tmp/example-repo",
            [
                {
                    "pr": 1,
                    "title": "Add feature",
                    "url": "https://github.com/octocat/example-repo/pull/1",
                    "headRefName": "feat/x",
                    "baseRefName": "main",
                    "type": "REVIEW_FEEDBACK",
                }
            ],
        )
        self.assertNotIn("cargo", prompt.lower())

    def test_run_cycle_persists_per_pr_and_isolates_dispatch_failures(self) -> None:
        import tempfile

        pr1 = make_pr(
            number=1,
            head_oid="sha1",
            rollup_state="FAILURE",
            checks=[
                {
                    "__typename": "CheckRun",
                    "name": "Lint",
                    "status": "COMPLETED",
                    "conclusion": "FAILURE",
                    "detailsUrl": "https://example.com/1",
                }
            ],
        )
        pr2 = make_pr(
            number=2,
            head_oid="sha2",
            rollup_state="FAILURE",
            checks=[
                {
                    "__typename": "CheckRun",
                    "name": "Test",
                    "status": "COMPLETED",
                    "conclusion": "FAILURE",
                    "detailsUrl": "https://example.com/2",
                }
            ],
        )
        pr3 = make_pr(
            number=3,
            head_oid="sha3",
            rollup_state="FAILURE",
            checks=[
                {
                    "__typename": "CheckRun",
                    "name": "Build",
                    "status": "COMPLETED",
                    "conclusion": "FAILURE",
                    "detailsUrl": "https://example.com/3",
                }
            ],
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "state.json"
            # Seed a closed PR (#99) to verify pruning
            watcher.save_state(state_path, {"prs": {"99": {"initialized": True}}})

            def fake_dispatch(pr_state: dict, prompt: str, dry_run: bool = False) -> tuple[str, str | None]:
                if "PR #2" in prompt:
                    raise RuntimeError("agentapi timeout")
                cid = "conv-1" if "PR #1" in prompt else "conv-3"
                pr_state["conversation_id"] = cid
                return "new-conversation", cid

            with (
                mock.patch.object(watcher, "fetch_open_prs", return_value=("main", [pr1, pr2, pr3])),
                mock.patch.object(watcher, "dispatch_to_agentapi", side_effect=fake_dispatch),
            ):
                dispatched = watcher.run_cycle(
                    owner="octocat",
                    repo="example-repo",
                    repo_nwo="octocat/example-repo",
                    workspace="/tmp/example-repo",
                    state_path=state_path,
                    bot_login="my-agent-bot",
                    allowed_reviewers={"octocat"},
                    pr_filter=set(),
                    use_app_auth=False,
                    snapshot_only=False,
                    dry_run=False,
                )

            self.assertEqual(dispatched, 2)
            saved = watcher.load_state(state_path)
            self.assertNotIn("99", saved["prs"])
            self.assertEqual(saved["prs"]["1"]["conversation_id"], "conv-1")
            self.assertEqual(saved["prs"]["1"]["reported_ci_failure_shas"], ["sha1"])
            self.assertEqual(saved["prs"]["3"]["conversation_id"], "conv-3")
            # PR #2 failed dispatch, so its CI failure must NOT be recorded yet
            self.assertEqual(saved["prs"]["2"]["reported_ci_failure_shas"], [])

            # Next cycle: PR #1 and #3 are silent; PR #2 retries and succeeds
            with (
                mock.patch.object(watcher, "fetch_open_prs", return_value=("main", [pr1, pr2, pr3])),
                mock.patch.object(watcher, "dispatch_to_agentapi", return_value=("new-conversation", "conv-2")) as mdisp,
            ):
                dispatched2 = watcher.run_cycle(
                    owner="octocat",
                    repo="example-repo",
                    repo_nwo="octocat/example-repo",
                    workspace="/tmp/example-repo",
                    state_path=state_path,
                    bot_login="my-agent-bot",
                    allowed_reviewers={"octocat"},
                    pr_filter=set(),
                    use_app_auth=False,
                    snapshot_only=False,
                    dry_run=False,
                )
            self.assertEqual(dispatched2, 1)
            self.assertIn("PR #2", mdisp.call_args.args[1])

            # Corrupt state file recovers cleanly
            state_path.write_text("{corrupt json", encoding="utf-8")
            self.assertEqual(watcher.load_state(state_path), {"prs": {}})

    def test_fetch_open_prs_paginates(self) -> None:
        page1 = json.dumps(
            {
                "data": {
                    "repository": {
                        "defaultBranchRef": {"name": "main"},
                        "pullRequests": {
                            "pageInfo": {"hasNextPage": True, "endCursor": "CUR1"},
                            "nodes": [{"number": 1}],
                        },
                    }
                }
            }
        )
        page2 = json.dumps(
            {
                "data": {
                    "repository": {
                        "defaultBranchRef": {"name": "main"},
                        "pullRequests": {
                            "pageInfo": {"hasNextPage": False, "endCursor": "CUR2"},
                            "nodes": [{"number": 2}],
                        },
                    }
                }
            }
        )
        with mock.patch("subprocess.run") as mrun:
            mrun.side_effect = [
                mock.Mock(returncode=0, stdout=page1, stderr=""),
                mock.Mock(returncode=0, stdout=page2, stderr=""),
            ]
            branch, prs = watcher.fetch_open_prs("octocat", "example-repo", use_app_auth=False)
            self.assertEqual(branch, "main")
            self.assertEqual([p["number"] for p in prs], [1, 2])
            self.assertIn("cursor=CUR1", mrun.call_args_list[1].args[0])


if __name__ == "__main__":
    unittest.main()
