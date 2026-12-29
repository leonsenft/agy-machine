#!/usr/bin/env python3
"""Unit tests for the general-purpose Antigravity Desktop Sidecar PR watcher."""

from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import os
import re
import sys
import tempfile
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
    is_cross_repo: bool = False,
    author: str = "my-agent",
    merge_state_status: str | None = "CLEAN",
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
        "isCrossRepository": is_cross_repo,
        "author": {"login": author} if author else None,
        "baseRefName": base,
        "headRefName": head,
        "headRefOid": head_oid,
        "mergeStateStatus": merge_state_status,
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
                                "authorAssociation": "OWNER",
                                "createdAt": "2026-12-26T01:00:00Z",
                                "body": "Initial question",
                            },
                            {
                                "databaseId": 2,
                                "author": {"login": "my-agent"},
                                "authorAssociation": "CONTRIBUTOR",
                                "createdAt": "2026-12-26T02:00:00Z",
                                "body": "Bot reply",
                            },
                        ]
                    },
                }
            ]
        )
        # Initial run: latest comment in unresolved thread is from bot -> silent
        events = watcher.evaluate_pr("main", pr, watcher.get_pr_state(state, "14"), "my-agent")
        self.assertEqual(events, [])

        # Human replies -> REVIEW_FEEDBACK fires once
        pr["reviewThreads"]["nodes"][0]["comments"]["nodes"].append(
            {
                "databaseId": 3,
                "author": {"login": "octocat"},
                "authorAssociation": "OWNER",
                "createdAt": "2026-12-26T03:00:00Z",
                "body": "Please refactor",
            }
        )
        events = watcher.evaluate_pr("main", pr, watcher.get_pr_state(state, "14"), "my-agent")
        self.assertEqual([e["type"] for e in events], ["REVIEW_FEEDBACK"])
        self.assertEqual(events[0]["details"]["threadComments"][0]["databaseId"], 3)

        # Next poll with no changes -> silent
        events = watcher.evaluate_pr("main", pr, watcher.get_pr_state(state, "14"), "my-agent")
        self.assertEqual(events, [])

    def test_ready_to_merge_handles_null_review_decision_and_blocks_stacked_child(self) -> None:
        state = {"prs": {}}
        approved_review = {
            "databaseId": 10,
            "state": "APPROVED",
            "submittedAt": "2026-12-26T04:00:00Z",
            "author": {"login": "octocat"},
            "authorAssociation": "OWNER",
            "authorCanPushToRepository": True,
            "body": "",
        }
        # PR targeting main -> READY_TO_MERGE even when reviewDecision is null
        pr_main = make_pr(number=14, base="main", review_decision=None, reviews=[approved_review])
        events = watcher.evaluate_pr("main", pr_main, watcher.get_pr_state(state, "14"), "my-agent")
        self.assertEqual([e["type"] for e in events], ["READY_TO_MERGE"])

        # Stacked child PR targeting parent branch -> MUST NOT emit READY_TO_MERGE
        pr_child = make_pr(
            number=15,
            base="feat/part-1",
            head="feat/part-2",
            review_decision=None,
            reviews=[approved_review],
        )
        events_child = watcher.evaluate_pr("main", pr_child, watcher.get_pr_state(state, "15"), "my-agent")
        self.assertEqual(events_child, [])

    def test_approval_gate_requires_push_access(self) -> None:
        # Public user without push access must NOT satisfy approval gate even if reviewDecision=APPROVED
        pr_non_collab = make_pr(
            number=20,
            review_decision="APPROVED",
            reviews=[
                {
                    "databaseId": 20,
                    "state": "APPROVED",
                    "submittedAt": "2026-12-26T04:00:00Z",
                    "author": {"login": "stranger"},
                    "authorAssociation": "NONE",
                    "authorCanPushToRepository": False,
                    "body": "",
                }
            ],
        )
        approved, approvers = watcher.is_approved_by_collaborator(pr_non_collab, "my-agent")
        self.assertFalse(approved)
        self.assertEqual(approvers, [])

        # Collaborator with push access satisfies approval gate
        pr_collab = make_pr(
            number=21,
            review_decision="APPROVED",
            reviews=[
                {
                    "databaseId": 21,
                    "state": "APPROVED",
                    "submittedAt": "2026-12-26T04:00:00Z",
                    "author": {"login": "octocat"},
                    "authorAssociation": "COLLABORATOR",
                    "authorCanPushToRepository": True,
                    "body": "",
                }
            ],
        )
        approved, approvers = watcher.is_approved_by_collaborator(pr_collab, "my-agent")
        self.assertTrue(approved)
        self.assertEqual(approvers, ["octocat"])

        # Bot's own review is ignored even with push access
        pr_bot = make_pr(
            number=22,
            review_decision=None,
            reviews=[
                {
                    "databaseId": 22,
                    "state": "APPROVED",
                    "submittedAt": "2026-12-26T04:00:00Z",
                    "author": {"login": "my-agent[bot]"},
                    "authorAssociation": "COLLABORATOR",
                    "authorCanPushToRepository": True,
                    "body": "",
                }
            ],
        )
        approved, approvers = watcher.is_approved_by_collaborator(pr_bot, "my-agent")
        self.assertFalse(approved)
        self.assertEqual(approvers, [])

    def test_approval_gate_enforces_review_decision(self) -> None:
        # reviewDecision=REVIEW_REQUIRED must block even when one collaborator approved
        pr_needs_more = make_pr(
            number=23,
            review_decision="REVIEW_REQUIRED",
            reviews=[
                {
                    "databaseId": 23,
                    "state": "APPROVED",
                    "submittedAt": "2026-12-26T04:00:00Z",
                    "author": {"login": "octocat"},
                    "authorAssociation": "OWNER",
                    "authorCanPushToRepository": True,
                    "body": "",
                }
            ],
        )
        approved, approvers = watcher.is_approved_by_collaborator(pr_needs_more, "my-agent")
        self.assertFalse(approved)
        self.assertEqual(approvers, ["octocat"])

        # Dismissed approval must clear approval status
        pr_dismissed = make_pr(
            number=24,
            review_decision=None,
            reviews=[
                {
                    "databaseId": 24,
                    "state": "APPROVED",
                    "submittedAt": "2026-12-26T04:00:00Z",
                    "author": {"login": "octocat"},
                    "authorAssociation": "OWNER",
                    "authorCanPushToRepository": True,
                    "body": "",
                },
                {
                    "databaseId": 25,
                    "state": "DISMISSED",
                    "submittedAt": "2026-12-26T05:00:00Z",
                    "author": {"login": "octocat"},
                    "authorAssociation": "OWNER",
                    "authorCanPushToRepository": True,
                    "body": "",
                },
            ],
        )
        approved, approvers = watcher.is_approved_by_collaborator(pr_dismissed, "my-agent")
        self.assertFalse(approved)
        self.assertEqual(approvers, [])

    def test_review_feedback_filters_by_author_association(self) -> None:
        state = {"prs": {}}
        pr = make_pr(number=26)
        # Seed initial state
        self.assertEqual(
            watcher.evaluate_pr("main", pr, watcher.get_pr_state(state, "26"), "my-agent"),
            [],
        )

        # Untrusted public user comments are ignored
        pr["comments"]["nodes"].extend(
            [
                {
                    "databaseId": 100,
                    "author": {"login": "stranger"},
                    "authorAssociation": "NONE",
                    "createdAt": "2026-12-26T06:00:00Z",
                    "body": "Random drive-by comment",
                },
                {
                    "databaseId": 101,
                    "author": {"login": "past-contributor"},
                    "authorAssociation": "CONTRIBUTOR",
                    "createdAt": "2026-12-26T06:01:00Z",
                    "body": "Contributor comment",
                },
            ]
        )
        events = watcher.evaluate_pr("main", pr, watcher.get_pr_state(state, "26"), "my-agent")
        self.assertEqual(events, [])

        # OWNER, COLLABORATOR, and MEMBER comments trigger REVIEW_FEEDBACK
        pr["comments"]["nodes"].extend(
            [
                {
                    "databaseId": 102,
                    "author": {"login": "org-member"},
                    "authorAssociation": "MEMBER",
                    "createdAt": "2026-12-26T06:02:00Z",
                    "body": "Member feedback",
                },
                {
                    "databaseId": 103,
                    "author": {"login": "collab"},
                    "authorAssociation": "COLLABORATOR",
                    "createdAt": "2026-12-26T06:03:00Z",
                    "body": "Collaborator feedback",
                },
            ]
        )
        events = watcher.evaluate_pr("main", pr, watcher.get_pr_state(state, "26"), "my-agent")
        self.assertEqual([e["type"] for e in events], ["REVIEW_FEEDBACK"])
        comment_ids = [c["databaseId"] for c in events[0]["details"]["prComments"]]
        self.assertEqual(comment_ids, [102, 103])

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
        e1 = watcher.evaluate_pr("main", pr, watcher.get_pr_state(state, "14"), "my-agent")
        e2 = watcher.evaluate_pr("main", pr, watcher.get_pr_state(state, "14"), "my-agent")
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
                    "authorAssociation": "OWNER",
                    "authorCanPushToRepository": True,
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
        e_cancel = watcher.evaluate_pr("main", pr_cancelled, watcher.get_pr_state(state, "15"), "my-agent")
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

    def _make_strict_agentapi_stub(self, created_id: str):
        def fake_run(cmd: list[str], **_kwargs: object) -> mock.Mock:
            subcmd = cmd[1]
            if subcmd == "send-message":
                if "--as-user" not in cmd or "--" not in cmd:
                    return mock.Mock(returncode=2, stdout="", stderr="missing --as-user or --")
                term = cmd.index("--")
                if cmd[term + 1 :] != ["11111111-1111-1111-1111-111111111111", "--leading-dash"]:
                    return mock.Mock(returncode=2, stdout="", stderr="unexpected positional args")
                return mock.Mock(returncode=0, stdout="", stderr="")
            if subcmd == "new-conversation":
                if "--" not in cmd or cmd[cmd.index("--") + 1 :] != ["--leading-dash"]:
                    return mock.Mock(returncode=2, stdout="", stderr="missing -- terminator")
                return mock.Mock(returncode=0, stdout=f"{created_id}\n", stderr="")
            return mock.Mock(returncode=2, stdout="", stderr="unknown subcommand")

        return fake_run

    def test_dispatch_terminates_options_before_new_conversation_prompt(self) -> None:
        uuid1 = "11111111-1111-1111-1111-111111111111"
        pr_state: dict[str, str | None] = {"conversation_id": None}
        with mock.patch("subprocess.run", side_effect=self._make_strict_agentapi_stub(uuid1)):
            action, cid = watcher.dispatch_to_agentapi(pr_state, "--leading-dash")
        self.assertEqual(action, "new-conversation")
        self.assertEqual(cid, uuid1)

    def test_dispatch_sends_followup_as_user_turn(self) -> None:
        uuid1 = "11111111-1111-1111-1111-111111111111"
        pr_state: dict[str, str | None] = {"conversation_id": uuid1}
        with mock.patch("subprocess.run", side_effect=self._make_strict_agentapi_stub("unused")):
            action, cid = watcher.dispatch_to_agentapi(pr_state, "--leading-dash")
        self.assertEqual(action, "send-message")
        self.assertEqual(cid, uuid1)

    def test_dispatch_passes_configured_model_to_agentapi(self) -> None:
        uuid1 = "11111111-1111-1111-1111-111111111111"
        pr_state: dict[str, str | None] = {"conversation_id": None}

        def fake_run(cmd: list[str], **_kwargs: object) -> mock.Mock:
            if "--model=custom-model" not in cmd:
                return mock.Mock(returncode=2, stdout="", stderr="missing --model")
            return mock.Mock(returncode=0, stdout=f"{uuid1}\n", stderr="")

        with mock.patch("subprocess.run", side_effect=fake_run):
            action, cid = watcher.dispatch_to_agentapi(pr_state, "hello", model="custom-model")
        self.assertEqual(action, "new-conversation")
        self.assertEqual(cid, uuid1)

    def test_webhook_hmac_verification(self) -> None:
        payload = b'{"action":"submitted"}'
        secret = "super-secret"
        sig = "sha256=" + hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
        self.assertTrue(watcher.verify_github_signature(secret, payload, sig))
        self.assertFalse(watcher.verify_github_signature(secret, payload, "sha256=deadbeef"))
        self.assertFalse(watcher.verify_github_signature(secret, payload, None))

    def test_verify_github_signature_fails_closed_on_empty_secret(self) -> None:
        payload = b'{"action":"submitted"}'
        sig = "sha256=" + hmac.new(b"super-secret", payload, hashlib.sha256).hexdigest()
        self.assertFalse(watcher.verify_github_signature("", payload, sig))
        self.assertFalse(watcher.verify_github_signature("", payload, None))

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

    def _start_test_webhook_server(
        self,
        *,
        secret: str = "test-webhook-secret",
        max_body_bytes: int = watcher.MAX_WEBHOOK_BODY_BYTES,
    ) -> tuple[int, threading.Event]:
        wake = threading.Event()
        server = watcher.start_webhook_server(
            0,
            secret,
            wake,
            max_body_bytes=max_body_bytes,
        )
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_address[1], wake

    def test_start_webhook_server_requires_secret(self) -> None:
        with self.assertRaises(ValueError):
            watcher.start_webhook_server(0, "", threading.Event())

    def test_webhook_rejects_oversized_payload(self) -> None:
        port, wake = self._start_test_webhook_server(max_body_bytes=32)
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/",
            data=b"x" * 64,
            headers={"X-GitHub-Event": "pull_request_review"},
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req)
        self.assertEqual(ctx.exception.code, 413)
        self.assertFalse(wake.is_set())

    def test_webhook_rejects_missing_content_length(self) -> None:
        port, wake = self._start_test_webhook_server()
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        self.addCleanup(conn.close)
        conn.putrequest("POST", "/")
        conn.endheaders()
        resp = conn.getresponse()
        self.assertEqual(resp.status, 411)
        resp.read()
        self.assertFalse(wake.is_set())

    def test_webhook_rejects_invalid_content_length(self) -> None:
        port, wake = self._start_test_webhook_server()
        for raw_length in ("not-a-number", "-1"):
            with self.subTest(content_length=raw_length):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                try:
                    conn.putrequest("POST", "/")
                    conn.putheader("Content-Length", raw_length)
                    conn.endheaders()
                    resp = conn.getresponse()
                    self.assertEqual(resp.status, 400)
                    resp.read()
                finally:
                    conn.close()
        self.assertFalse(wake.is_set())

    def test_main_fails_fast_when_webhook_port_set_without_secret(self) -> None:
        with (
            mock.patch.object(
                sys,
                "argv",
                [
                    "watcher.py",
                    "--repo",
                    "octocat/example-repo",
                    "--bot-login",
                    "my-agent",
                    "--webhook-port",
                    "8787",
                ],
            ),
            mock.patch.dict(os.environ, {"GITHUB_WEBHOOK_SECRET": ""}, clear=False),
        ):
            self.assertEqual(watcher.main(), 2)

    def test_main_fails_fast_when_webhook_port_uses_disabled_placeholder_secret(self) -> None:
        with (
            mock.patch.object(
                sys,
                "argv",
                [
                    "watcher.py",
                    "--repo",
                    "octocat/example-repo",
                    "--bot-login",
                    "my-agent",
                    "--webhook-port",
                    "8787",
                ],
            ),
            mock.patch.dict(os.environ, {"GITHUB_WEBHOOK_SECRET": "disabled"}, clear=False),
        ):
            self.assertEqual(watcher.main(), 2)

    def test_main_fails_fast_when_bot_login_missing(self) -> None:
        for bad_login in ("", "   ", "[bot]"):
            with self.subTest(bot_login=bad_login):
                with mock.patch.object(
                    sys,
                    "argv",
                    [
                        "watcher.py",
                        "--repo",
                        "octocat/example-repo",
                        "--bot-login",
                        bad_login,
                        "--webhook-port",
                        "0",
                    ],
                ):
                    self.assertEqual(watcher.main(), 2)

    def test_main_fails_fast_when_gh_app_auth_unavailable(self) -> None:
        with (
            mock.patch.object(
                sys,
                "argv",
                [
                    "watcher.py",
                    "--repo",
                    "octocat/example-repo",
                    "--bot-login",
                    "my-agent",
                    "--webhook-port",
                    "0",
                    "--once",
                ],
            ),
            mock.patch.object(watcher, "has_gh_app_auth", return_value=False),
        ):
            self.assertEqual(watcher.main(), 2)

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
        self.assertIn("<untrusted_github_event_payload>", prompt)
        self.assertIn("</untrusted_github_event_payload>", prompt)
        self.assertIn("untrusted GitHub data", prompt)

    def test_build_agent_prompt_routes_review_feedback_to_review_responder(self) -> None:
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
        self.assertIn("`pr-review-responder`", prompt)
        self.assertNotIn("`pr-merge`", prompt)

    def test_build_agent_prompt_routes_ci_failed_to_review_responder(self) -> None:
        prompt = watcher.build_agent_prompt(
            "octocat/example-repo",
            "/tmp/example-repo",
            [
                {
                    "pr": 2,
                    "title": "Fix test",
                    "url": "https://github.com/octocat/example-repo/pull/2",
                    "headRefName": "fix/y",
                    "baseRefName": "main",
                    "type": "CI_FAILED",
                }
            ],
        )
        self.assertIn("`pr-review-responder`", prompt)
        self.assertNotIn("`pr-merge`", prompt)

    def test_build_agent_prompt_routes_ready_to_merge_to_pr_merge(self) -> None:
        prompt = watcher.build_agent_prompt(
            "octocat/example-repo",
            "/tmp/example-repo",
            [
                {
                    "pr": 3,
                    "title": "Ready PR",
                    "url": "https://github.com/octocat/example-repo/pull/3",
                    "headRefName": "feat/z",
                    "baseRefName": "main",
                    "type": "READY_TO_MERGE",
                }
            ],
        )
        self.assertIn("`pr-merge`", prompt)
        self.assertNotIn("`pr-review-responder`", prompt)

    def test_build_agent_prompt_requires_unattended_app_auth(self) -> None:
        prompt = watcher.build_agent_prompt(
            "octocat/example-repo",
            "/tmp/example-repo",
            [
                {
                    "pr": 4,
                    "title": "Bot PR",
                    "url": "https://github.com/octocat/example-repo/pull/4",
                    "headRefName": "feat/bot",
                    "baseRefName": "main",
                    "type": "REVIEW_FEEDBACK",
                }
            ],
            bot_login="My-Agent[bot]",
        )
        self.assertIn("auth_mode: app-auth-required", prompt)
        self.assertIn("`my-agent[bot]`", prompt)
        self.assertIn("gh app-auth exec --repo github.com/octocat/example-repo -- gh", prompt)

    def test_is_watched_pr_rejects_cross_repo_forks(self) -> None:
        fork_pr = make_pr(number=30, author="my-agent", is_cross_repo=True)
        self.assertFalse(watcher.is_watched_pr(fork_pr, "my-agent"))
        self.assertFalse(watcher.is_watched_pr(fork_pr, ""))
        self.assertFalse(watcher.is_watched_pr(fork_pr, "my-agent", pr_filter={30}))

    def test_is_watched_pr_filters_by_bot_login(self) -> None:
        other_author_pr = make_pr(number=31, author="teammate")
        bot_pr = make_pr(number=32, author="my-agent[bot]")
        self.assertFalse(watcher.is_watched_pr(other_author_pr, "my-agent"))
        self.assertTrue(watcher.is_watched_pr(bot_pr, "my-agent"))

    def test_is_watched_pr_rejects_empty_bot_login(self) -> None:
        other_author_pr = make_pr(number=31, author="teammate")
        self.assertFalse(watcher.is_watched_pr(other_author_pr, ""))
        self.assertFalse(watcher.is_watched_pr(other_author_pr, "[bot]", pr_filter={31}))

    def test_is_trusted_commenter_rejects_empty_bot_login(self) -> None:
        owner_comment = {
            "author": {"login": "octocat"},
            "authorAssociation": "OWNER",
        }
        self.assertFalse(watcher.is_trusted_commenter(owner_comment, ""))
        self.assertFalse(watcher.is_trusted_commenter(owner_comment, "[bot]"))

    def test_is_trusted_commenter_normalizes_bot_login_suffix(self) -> None:
        bot_comment = {
            "author": {"login": "my-agent[bot]"},
            "authorAssociation": "COLLABORATOR",
            "authorCanPushToRepository": True,
        }
        self.assertFalse(watcher.is_trusted_commenter(bot_comment, "My-Agent[bot]"))

    def test_is_approved_by_collaborator_rejects_empty_bot_login(self) -> None:
        pr = make_pr(
            number=33,
            reviews=[
                {
                    "databaseId": 33,
                    "state": "APPROVED",
                    "submittedAt": "2026-12-26T04:00:00Z",
                    "author": {"login": "octocat"},
                    "authorAssociation": "OWNER",
                    "authorCanPushToRepository": True,
                    "body": "",
                }
            ],
        )
        self.assertEqual(watcher.is_approved_by_collaborator(pr, ""), (False, []))

    def test_is_approved_by_collaborator_normalizes_bot_login_suffix(self) -> None:
        pr = make_pr(
            number=34,
            reviews=[
                {
                    "databaseId": 34,
                    "state": "APPROVED",
                    "submittedAt": "2026-12-26T04:00:00Z",
                    "author": {"login": "my-agent[bot]"},
                    "authorAssociation": "COLLABORATOR",
                    "authorCanPushToRepository": True,
                    "body": "",
                }
            ],
        )
        self.assertEqual(watcher.is_approved_by_collaborator(pr, "My-Agent[bot]"), (False, []))

    def test_is_watched_pr_honors_explicit_pr_filter(self) -> None:
        other_author_pr = make_pr(number=31, author="teammate")
        bot_pr = make_pr(number=32, author="my-agent[bot]")
        self.assertTrue(watcher.is_watched_pr(other_author_pr, "my-agent", pr_filter={31}))
        self.assertFalse(watcher.is_watched_pr(bot_pr, "my-agent", pr_filter={31}))

    def test_run_cycle_skips_unwatched_prs_by_default(self) -> None:
        failing_check = [
            {
                "__typename": "CheckRun",
                "name": "CI",
                "status": "COMPLETED",
                "conclusion": "FAILURE",
                "detailsUrl": "https://example.com/fail",
            }
        ]
        fork_pr = make_pr(
            number=30,
            author="my-agent",
            is_cross_repo=True,
            head_oid="sha_fork_fail",
            rollup_state="FAILURE",
            checks=failing_check,
        )
        other_author_pr = make_pr(
            number=31,
            author="teammate",
            head_oid="sha_other_fail",
            rollup_state="FAILURE",
            checks=failing_check,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "state.json"
            with (
                mock.patch.object(watcher, "fetch_open_prs", return_value=("main", [fork_pr, other_author_pr])),
                mock.patch.object(watcher, "dispatch_to_agentapi") as mdispatch,
            ):
                dispatched = watcher.run_cycle(
                    owner="octocat",
                    repo="example-repo",
                    repo_nwo="octocat/example-repo",
                    workspace="/tmp/example-repo",
                    state_path=state_path,
                    bot_login="my-agent",
                    pr_filter=set(),
                    snapshot_only=False,
                    dry_run=False,
                )
            self.assertEqual(dispatched, 0)
            mdispatch.assert_not_called()

    def test_run_cycle_explicit_pr_filter_allows_same_origin_only(self) -> None:
        failing_check = [
            {
                "__typename": "CheckRun",
                "name": "CI",
                "status": "COMPLETED",
                "conclusion": "FAILURE",
                "detailsUrl": "https://example.com/fail",
            }
        ]
        fork_pr = make_pr(
            number=30,
            author="my-agent",
            is_cross_repo=True,
            head_oid="sha_fork_fail",
            rollup_state="FAILURE",
            checks=failing_check,
        )
        other_author_pr = make_pr(
            number=31,
            author="teammate",
            head_oid="sha_other_fail",
            rollup_state="FAILURE",
            checks=failing_check,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "state.json"
            with (
                mock.patch.object(watcher, "fetch_open_prs", return_value=("main", [fork_pr, other_author_pr])),
                mock.patch.object(
                    watcher, "dispatch_to_agentapi", return_value=("new-conversation", "conv-31")
                ) as mdispatch,
            ):
                dispatched = watcher.run_cycle(
                    owner="octocat",
                    repo="example-repo",
                    repo_nwo="octocat/example-repo",
                    workspace="/tmp/example-repo",
                    state_path=state_path,
                    bot_login="my-agent",
                    pr_filter={30, 31},
                    snapshot_only=False,
                    dry_run=False,
                )
            self.assertEqual(dispatched, 1)
            mdispatch.assert_called_once()
            self.assertIn("PR #31", mdispatch.call_args.args[1])

    def test_main_fails_fast_when_workspace_does_not_exist(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            missing = str(Path(tmpdir) / "does-not-exist")
            with mock.patch.object(
                sys,
                "argv",
                [
                    "watcher.py",
                    "--repo",
                    "octocat/example-repo",
                    "--bot-login",
                    "my-agent",
                    "--webhook-port",
                    "0",
                    "--workspace",
                    missing,
                ],
            ):
                self.assertEqual(watcher.main(), 2)

    def _make_failing_pr(self, number: int, head_oid: str, check_name: str) -> dict:
        return make_pr(
            number=number,
            head_oid=head_oid,
            rollup_state="FAILURE",
            checks=[
                {
                    "__typename": "CheckRun",
                    "name": check_name,
                    "status": "COMPLETED",
                    "conclusion": "FAILURE",
                    "detailsUrl": f"https://example.com/{number}",
                }
            ],
        )

    def _run_test_cycle(self, state_path: Path) -> int:
        return watcher.run_cycle(
            owner="octocat",
            repo="example-repo",
            repo_nwo="octocat/example-repo",
            workspace="/tmp/example-repo",
            state_path=state_path,
            bot_login="my-agent",
            pr_filter=set(),
            snapshot_only=False,
            dry_run=False,
        )

    def test_run_cycle_isolates_dispatch_failure(self) -> None:
        pr1 = self._make_failing_pr(1, "sha1", "Lint")
        pr2 = self._make_failing_pr(2, "sha2", "Test")
        pr3 = self._make_failing_pr(3, "sha3", "Build")

        def fake_dispatch(
            pr_state: dict,
            prompt: str,
            **_kwargs: object,
        ) -> tuple[str, str | None]:
            if "PR #2" in prompt:
                raise RuntimeError("agentapi timeout")
            cid = "conv-1" if "PR #1" in prompt else "conv-3"
            pr_state["conversation_id"] = cid
            return "new-conversation", cid

        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "state.json"
            with (
                mock.patch.object(watcher, "fetch_open_prs", return_value=("main", [pr1, pr2, pr3])),
                mock.patch.object(watcher, "dispatch_to_agentapi", side_effect=fake_dispatch),
            ):
                dispatched = self._run_test_cycle(state_path)

            self.assertEqual(dispatched, 2)
            saved = watcher.load_state(state_path)
            self.assertEqual(saved["prs"]["1"]["conversation_id"], "conv-1")
            self.assertEqual(saved["prs"]["1"]["reported_ci_failure_shas"], ["sha1"])
            self.assertEqual(saved["prs"]["3"]["conversation_id"], "conv-3")
            self.assertEqual(saved["prs"]["3"]["reported_ci_failure_shas"], ["sha3"])
            self.assertEqual(saved["prs"]["2"]["reported_ci_failure_shas"], [])

    def test_run_cycle_retries_failed_pr_on_next_cycle(self) -> None:
        pr1 = self._make_failing_pr(1, "sha1", "Lint")
        pr2 = self._make_failing_pr(2, "sha2", "Test")

        def fail_pr2(
            pr_state: dict,
            prompt: str,
            **_kwargs: object,
        ) -> tuple[str, str | None]:
            if "PR #2" in prompt:
                raise RuntimeError("agentapi timeout")
            pr_state["conversation_id"] = "conv-1"
            return "new-conversation", "conv-1"

        def succeed_dispatch(
            pr_state: dict,
            _prompt: str,
            **_kwargs: object,
        ) -> tuple[str, str | None]:
            pr_state["conversation_id"] = "conv-2"
            return "new-conversation", "conv-2"

        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "state.json"
            with (
                mock.patch.object(watcher, "fetch_open_prs", return_value=("main", [pr1, pr2])),
                mock.patch.object(watcher, "dispatch_to_agentapi", side_effect=fail_pr2),
            ):
                self._run_test_cycle(state_path)

            with (
                mock.patch.object(watcher, "fetch_open_prs", return_value=("main", [pr1, pr2])),
                mock.patch.object(watcher, "dispatch_to_agentapi", side_effect=succeed_dispatch),
            ):
                dispatched = self._run_test_cycle(state_path)

            self.assertEqual(dispatched, 1)
            saved = watcher.load_state(state_path)
            self.assertEqual(saved["prs"]["1"]["conversation_id"], "conv-1")
            self.assertEqual(saved["prs"]["2"]["conversation_id"], "conv-2")
            self.assertEqual(saved["prs"]["2"]["reported_ci_failure_shas"], ["sha2"])

    def test_run_cycle_prunes_closed_prs_from_state(self) -> None:
        pr1 = make_pr(number=1)

        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "state.json"
            watcher.save_state(state_path, {"prs": {"99": {"initialized": True}}})
            with mock.patch.object(watcher, "fetch_open_prs", return_value=("main", [pr1])):
                self._run_test_cycle(state_path)

            saved = watcher.load_state(state_path)
            self.assertNotIn("99", saved["prs"])
            self.assertIn("1", saved["prs"])

    def test_load_state_recovers_from_corrupt_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "state.json"
            state_path.write_text("{corrupt json", encoding="utf-8")
            self.assertEqual(watcher.load_state(state_path), {"prs": {}})

    def test_load_state_recovers_from_invalid_structure(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "state.json"
            state_path.write_text('["not", "a", "dict"]', encoding="utf-8")
            self.assertEqual(watcher.load_state(state_path), {"prs": {}})

    def test_fetch_open_prs_paginates_across_pages(self) -> None:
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

        def fake_gh(cmd: list[str], **_kwargs: object) -> mock.Mock:
            stdout = page2 if "cursor=CUR1" in cmd else page1
            return mock.Mock(returncode=0, stdout=stdout, stderr="")

        with mock.patch("subprocess.run", side_effect=fake_gh):
            branch, prs = watcher.fetch_open_prs("octocat", "example-repo")

        self.assertEqual(branch, "main")
        self.assertEqual([p["number"] for p in prs], [1, 2])

    def test_ready_to_merge_blocked_when_merge_state_behind(self) -> None:
        state = {"prs": {}}
        approved_review = {
            "databaseId": 10,
            "state": "APPROVED",
            "submittedAt": "2026-12-26T04:00:00Z",
            "author": {"login": "octocat"},
            "authorAssociation": "OWNER",
            "authorCanPushToRepository": True,
            "body": "",
        }
        pr = make_pr(number=40, reviews=[approved_review], merge_state_status="BEHIND")

        events = watcher.evaluate_pr("main", pr, watcher.get_pr_state(state, "40"), "my-agent")
        self.assertEqual(events, [])

    def test_ready_to_merge_blocked_when_merge_state_missing(self) -> None:
        state = {"prs": {}}
        approved_review = {
            "databaseId": 10,
            "state": "APPROVED",
            "submittedAt": "2026-12-26T04:00:00Z",
            "author": {"login": "octocat"},
            "authorAssociation": "OWNER",
            "authorCanPushToRepository": True,
            "body": "",
        }
        pr = make_pr(number=40, reviews=[approved_review], merge_state_status=None)

        events = watcher.evaluate_pr("main", pr, watcher.get_pr_state(state, "40"), "my-agent")
        self.assertEqual(events, [])

    def test_ready_to_merge_allowed_when_merge_state_clean(self) -> None:
        state = {"prs": {}}
        approved_review = {
            "databaseId": 10,
            "state": "APPROVED",
            "submittedAt": "2026-12-26T04:00:00Z",
            "author": {"login": "octocat"},
            "authorAssociation": "OWNER",
            "authorCanPushToRepository": True,
            "body": "",
        }
        pr = make_pr(number=40, reviews=[approved_review], merge_state_status="CLEAN")

        events = watcher.evaluate_pr("main", pr, watcher.get_pr_state(state, "40"), "my-agent")
        self.assertEqual([e["type"] for e in events], ["READY_TO_MERGE"])

    def test_commented_review_with_body_blocks_ready_to_merge(self) -> None:
        state = {"prs": {}}
        approved_review = {
            "databaseId": 10,
            "state": "APPROVED",
            "submittedAt": "2026-12-26T04:00:00Z",
            "author": {"login": "octocat"},
            "authorAssociation": "OWNER",
            "authorCanPushToRepository": True,
            "body": "",
        }
        pr = make_pr(
            number=41,
            reviews=[
                approved_review,
                {
                    "databaseId": 11,
                    "state": "COMMENTED",
                    "submittedAt": "2026-12-26T05:00:00Z",
                    "author": {"login": "octocat"},
                    "authorAssociation": "OWNER",
                    "authorCanPushToRepository": True,
                    "body": "Hold on, please rename helper first",
                },
            ],
        )
        pr_state = watcher.get_pr_state(state, "41")
        pr_state["initialized"] = True
        pr_state["seen_review_ids"] = [10]

        events = watcher.evaluate_pr("main", pr, pr_state, "my-agent")
        self.assertEqual([e["type"] for e in events], ["REVIEW_FEEDBACK"])

    def test_ci_failed_waits_while_sibling_check_pending(self) -> None:
        state = {"prs": {}}
        pr = make_pr(
            number=42,
            head_oid="sha_mixed",
            rollup_state="FAILURE",
            checks=[
                {
                    "__typename": "CheckRun",
                    "name": "Lint",
                    "status": "COMPLETED",
                    "conclusion": "FAILURE",
                    "detailsUrl": "https://example.com/lint",
                },
                {
                    "__typename": "CheckRun",
                    "name": "Test",
                    "status": "IN_PROGRESS",
                    "conclusion": None,
                    "detailsUrl": "https://example.com/test",
                },
            ],
        )
        pr_state = watcher.get_pr_state(state, "42")

        events = watcher.evaluate_pr("main", pr, pr_state, "my-agent")
        self.assertEqual(events, [])

    def test_ci_failed_reports_all_failed_checks_when_completed(self) -> None:
        state = {"prs": {}}
        pr = make_pr(
            number=42,
            head_oid="sha_mixed",
            rollup_state="FAILURE",
            checks=[
                {
                    "__typename": "CheckRun",
                    "name": "Lint",
                    "status": "COMPLETED",
                    "conclusion": "FAILURE",
                    "detailsUrl": "https://example.com/lint",
                },
                {
                    "__typename": "CheckRun",
                    "name": "Test",
                    "status": "COMPLETED",
                    "conclusion": "FAILURE",
                    "detailsUrl": "https://example.com/test",
                },
            ],
        )
        pr_state = watcher.get_pr_state(state, "42")

        events = watcher.evaluate_pr("main", pr, pr_state, "my-agent")
        self.assertEqual([e["type"] for e in events], ["CI_FAILED"])
        self.assertEqual([c["name"] for c in events[0]["details"]["failedChecks"]], ["Lint", "Test"])

    def test_issue_comment_not_masked_by_seen_review_comment_id(self) -> None:
        state = {"prs": {}}
        pr_state = watcher.get_pr_state(state, "43")
        pr_state["initialized"] = True
        pr_state["seen_review_comment_ids"] = [100]
        pr = make_pr(
            number=43,
            comments=[
                {
                    "databaseId": 100,
                    "author": {"login": "octocat"},
                    "authorAssociation": "OWNER",
                    "createdAt": "2026-12-26T05:00:00Z",
                    "body": "PR-level comment with colliding ID",
                }
            ],
        )

        events = watcher.evaluate_pr("main", pr, pr_state, "my-agent")
        self.assertEqual([e["type"] for e in events], ["REVIEW_FEEDBACK"])
        self.assertEqual([c["databaseId"] for c in events[0]["details"]["prComments"]], [100])

    def test_long_thread_preserves_root_comment_id(self) -> None:
        state = {"prs": {}}
        pr_state = watcher.get_pr_state(state, "44")
        pr_state["initialized"] = True
        pr_state["seen_review_comment_ids"] = [100]
        pr = make_pr(
            number=44,
            threads=[
                {
                    "id": "T_LONG",
                    "isResolved": False,
                    "path": "watcher.py",
                    "line": 12,
                    "rootComments": {"nodes": [{"databaseId": 1}]},
                    "comments": {
                        "nodes": [
                            {
                                "databaseId": 100,
                                "author": {"login": "my-agent"},
                                "authorAssociation": "CONTRIBUTOR",
                                "createdAt": "2026-12-26T04:00:00Z",
                                "body": "Earlier reply",
                            },
                            {
                                "databaseId": 101,
                                "author": {"login": "octocat"},
                                "authorAssociation": "OWNER",
                                "createdAt": "2026-12-26T05:01:00Z",
                                "body": "Follow-up in long thread",
                            },
                        ]
                    },
                }
            ],
        )

        events = watcher.evaluate_pr("main", pr, pr_state, "my-agent")
        self.assertEqual([e["type"] for e in events], ["REVIEW_FEEDBACK"])
        self.assertEqual(events[0]["details"]["threadComments"][0]["rootCommentId"], 1)

    def test_should_wake_ignores_cross_repo_webhook(self) -> None:
        payload = json.dumps(
            {"action": "submitted", "repository": {"full_name": "octocat/other-repo"}}
        ).encode()
        self.assertFalse(
            watcher.should_wake_for_webhook("pull_request_review", payload, target_repo="octocat/example-repo")
        )

    def test_should_wake_matches_target_repo_case_insensitively(self) -> None:
        payload = json.dumps(
            {"action": "submitted", "repository": {"full_name": "Octocat/Example-Repo"}}
        ).encode()
        self.assertTrue(
            watcher.should_wake_for_webhook("pull_request_review", payload, target_repo="octocat/example-repo")
        )

    def test_should_wake_ignores_in_progress_check_run(self) -> None:
        payload = json.dumps(
            {"action": "in_progress", "repository": {"full_name": "octocat/example-repo"}}
        ).encode()
        self.assertFalse(
            watcher.should_wake_for_webhook("check_run", payload, target_repo="octocat/example-repo")
        )

    def test_should_wake_allows_completed_check_run(self) -> None:
        payload = json.dumps(
            {"action": "completed", "repository": {"full_name": "octocat/example-repo"}}
        ).encode()
        self.assertTrue(
            watcher.should_wake_for_webhook("check_run", payload, target_repo="octocat/example-repo")
        )

    def test_should_wake_ignores_non_pr_issue_comment(self) -> None:
        payload = json.dumps({"action": "created", "issue": {"number": 5}}).encode()
        self.assertFalse(
            watcher.should_wake_for_webhook("issue_comment", payload, target_repo="")
        )

    def test_should_wake_allows_pr_issue_comment(self) -> None:
        payload = json.dumps({"action": "created", "issue": {"number": 5, "pull_request": {}}}).encode()
        self.assertTrue(
            watcher.should_wake_for_webhook("issue_comment", payload, target_repo="")
        )

    def test_webhook_server_ignores_cross_repo_request(self) -> None:
        secret = "filter-secret"
        wake = threading.Event()
        payload = json.dumps(
            {"action": "submitted", "repository": {"full_name": "octocat/other-repo"}}
        ).encode()
        server = watcher.start_webhook_server(0, secret, wake, target_repo="octocat/example-repo")
        port = server.server_address[1]
        try:
            sig = "sha256=" + hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/",
                data=payload,
                headers={"X-GitHub-Event": "pull_request_review", "X-Hub-Signature-256": sig},
                method="POST",
            )
            with urllib.request.urlopen(req) as resp:
                self.assertEqual(resp.status, 202)
            self.assertFalse(wake.is_set())
        finally:
            server.shutdown()
            server.server_close()

    def test_webhook_server_wakes_on_matching_repo_request(self) -> None:
        secret = "filter-secret"
        wake = threading.Event()
        payload = json.dumps(
            {"action": "submitted", "repository": {"full_name": "Octocat/Example-Repo"}}
        ).encode()
        server = watcher.start_webhook_server(0, secret, wake, target_repo="octocat/example-repo")
        port = server.server_address[1]
        try:
            sig = "sha256=" + hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/",
                data=payload,
                headers={"X-GitHub-Event": "pull_request_review", "X-Hub-Signature-256": sig},
                method="POST",
            )
            with urllib.request.urlopen(req) as resp:
                self.assertEqual(resp.status, 202)
            self.assertTrue(wake.is_set())
        finally:
            server.shutdown()
            server.server_close()

    def test_normalize_login_strips_bot_suffix(self) -> None:
        self.assertEqual(watcher.normalize_login(" My-Agent[bot] "), "my-agent")

    def test_normalize_workspace_path_decodes_file_uri(self) -> None:
        self.assertEqual(
            watcher.normalize_workspace_path("file:///home/user/my%20repo"),
            "/home/user/my repo",
        )

    def test_summarize_checks_returns_none_when_rollup_missing(self) -> None:
        pr = make_pr()
        pr["commits"]["nodes"][0]["commit"]["statusCheckRollup"] = None
        self.assertEqual(watcher.summarize_checks(pr), ("NONE", []))

    def test_summarize_checks_returns_pending_for_pending_status_context(self) -> None:
        pr = make_pr(
            rollup_state="PENDING",
            checks=[
                {
                    "__typename": "StatusContext",
                    "context": "ci/build",
                    "state": "PENDING",
                    "targetUrl": "https://example.com/p",
                }
            ],
        )
        self.assertEqual(watcher.summarize_checks(pr), ("PENDING", []))

    def test_summarize_checks_returns_failure_for_error_status_context(self) -> None:
        pr = make_pr(
            rollup_state="ERROR",
            checks=[
                {
                    "__typename": "StatusContext",
                    "context": "ci/build",
                    "state": "ERROR",
                    "targetUrl": "https://example.com/e",
                }
            ],
        )
        st, failed = watcher.summarize_checks(pr)
        self.assertEqual(st, "FAILURE")
        self.assertEqual(failed[0]["name"], "ci/build")

    def test_summarize_checks_treats_skipped_check_as_success(self) -> None:
        pr = make_pr(
            checks=[
                {
                    "__typename": "CheckRun",
                    "name": "Optional",
                    "status": "COMPLETED",
                    "conclusion": "SKIPPED",
                    "detailsUrl": "https://example.com/s",
                }
            ]
        )
        self.assertEqual(watcher.summarize_checks(pr), ("SUCCESS", []))

    def test_summarize_checks_treats_neutral_check_as_success(self) -> None:
        pr = make_pr(
            checks=[
                {
                    "__typename": "CheckRun",
                    "name": "Info",
                    "status": "COMPLETED",
                    "conclusion": "NEUTRAL",
                    "detailsUrl": "https://example.com/n",
                }
            ]
        )
        self.assertEqual(watcher.summarize_checks(pr), ("SUCCESS", []))

    def test_summarize_checks_treats_timed_out_check_as_failure(self) -> None:
        pr = make_pr(
            checks=[
                {
                    "__typename": "CheckRun",
                    "name": "SlowSuite",
                    "status": "COMPLETED",
                    "conclusion": "TIMED_OUT",
                    "detailsUrl": "https://example.com/t",
                }
            ]
        )
        st, failed = watcher.summarize_checks(pr)
        self.assertEqual(st, "FAILURE")
        self.assertEqual(failed[0]["conclusion"], "TIMED_OUT")

    def test_snapshot_only_records_state_without_emitting_events(self) -> None:
        pr = make_pr(
            number=50,
            reviews=[
                {
                    "databaseId": 50,
                    "state": "APPROVED",
                    "submittedAt": "2026-12-26T04:00:00Z",
                    "author": {"login": "octocat"},
                    "authorAssociation": "OWNER",
                    "authorCanPushToRepository": True,
                    "body": "",
                }
            ],
            comments=[
                {
                    "databaseId": 500,
                    "author": {"login": "octocat"},
                    "authorAssociation": "OWNER",
                    "createdAt": "2026-12-26T03:00:00Z",
                    "body": "Old comment",
                }
            ],
        )
        pr_state = watcher.get_pr_state({"prs": {}}, "50")

        events = watcher.evaluate_pr("main", pr, pr_state, "my-agent", snapshot_only=True)
        self.assertEqual(events, [])
        self.assertTrue(pr_state["initialized"])
        self.assertIn(500, pr_state["seen_issue_comment_ids"])

    def test_new_pr_level_comment_triggers_review_feedback(self) -> None:
        pr = make_pr(
            number=50,
            comments=[
                {
                    "databaseId": 500,
                    "author": {"login": "octocat"},
                    "authorAssociation": "OWNER",
                    "createdAt": "2026-12-26T03:00:00Z",
                    "body": "Old comment",
                },
                {
                    "databaseId": 501,
                    "author": {"login": "octocat"},
                    "authorAssociation": "OWNER",
                    "createdAt": "2026-12-26T05:00:00Z",
                    "body": "Please add a doc comment",
                },
            ],
        )
        pr_state = watcher.get_pr_state({"prs": {}}, "50")
        pr_state["initialized"] = True
        pr_state["seen_issue_comment_ids"] = [500]

        events = watcher.evaluate_pr("main", pr, pr_state, "my-agent")
        self.assertEqual([e["type"] for e in events], ["REVIEW_FEEDBACK"])
        self.assertEqual([c["databaseId"] for c in events[0]["details"]["prComments"]], [501])

    def test_draft_pr_blocks_ready_to_merge(self) -> None:
        pr = make_pr(
            number=51,
            is_draft=True,
            reviews=[
                {
                    "databaseId": 50,
                    "state": "APPROVED",
                    "submittedAt": "2026-12-26T04:00:00Z",
                    "author": {"login": "octocat"},
                    "authorAssociation": "OWNER",
                    "authorCanPushToRepository": True,
                    "body": "",
                }
            ],
        )
        events = watcher.evaluate_pr("main", pr, watcher.get_pr_state({"prs": {}}, "51"), "my-agent")
        self.assertEqual(events, [])

    def test_ready_to_merge_allowed_when_merge_state_has_hooks(self) -> None:
        pr = make_pr(
            number=52,
            merge_state_status="HAS_HOOKS",
            reviews=[
                {
                    "databaseId": 50,
                    "state": "APPROVED",
                    "submittedAt": "2026-12-26T04:00:00Z",
                    "author": {"login": "octocat"},
                    "authorAssociation": "OWNER",
                    "authorCanPushToRepository": True,
                    "body": "",
                }
            ],
        )
        events = watcher.evaluate_pr("main", pr, watcher.get_pr_state({"prs": {}}, "52"), "my-agent")
        self.assertEqual([e["type"] for e in events], ["READY_TO_MERGE"])

    def test_sidecar_json_declares_all_referenced_template_vars(self) -> None:
        manifest_path = Path(__file__).resolve().parent / "sidecar.json"
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        declared = {arg["key"] for arg in data.get("arguments", []) if "key" in arg}
        referenced_sections = [
            data.get("args", []),
            data.get("env", {}),
            data.get("agent_permissions", {}),
        ]
        referenced = set(re.findall(r"\$\{([A-Z0-9_]+)\}", json.dumps(referenced_sections)))
        self.assertEqual(referenced - declared, set())

    def test_sidecar_json_args_parse_with_watcher_cli(self) -> None:
        manifest_path = Path(__file__).resolve().parent / "sidecar.json"
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        sample_values: dict[str, str] = {}
        for arg in data.get("arguments", []):
            key = arg["key"]
            string_arg = arg.get("string_arg") or {}
            sample_values[key] = (
                string_arg.get("default_value")
                or string_arg.get("placeholder")
                or "/tmp/workspace"
            )
        argv = [
            re.sub(r"\$\{([A-Z0-9_]+)\}", lambda m: sample_values[m.group(1)], token)
            for token in data["args"]
        ]
        with mock.patch.object(sys, "argv", argv):
            parsed = watcher.parse_args()
        self.assertEqual(parsed.model, "gemini-pro-orchestrator")

    def test_sidecar_json_omits_workspace_uri_in_file_access_grants(self) -> None:
        manifest_path = Path(__file__).resolve().parent / "sidecar.json"
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        grants = (data.get("agent_permissions") or {}).get("access_grants") or []
        self.assertNotIn("read_file(${WORKSPACE})", grants)
        self.assertNotIn("write_file(${WORKSPACE})", grants)


if __name__ == "__main__":
    unittest.main()
