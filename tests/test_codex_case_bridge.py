from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from core.agent_registry import AgentRegistry
from core.case_context import CaseContextService
from core.codex_bridge import (
    AppServerRuntime,
    BridgeTurnResult,
    CodexAppServerBackend,
    CodexAppServerClient,
    CodexBridgeError,
    _redact_command,
)
from api.agent import _session_view, _turn_view, _visible_activity


def _case(root: Path) -> Path:
    case = root / "case"
    (case / "0").mkdir(parents=True)
    (case / "constant").mkdir()
    (case / "system").mkdir()
    (case / "system/controlDict").write_text(
        "application simpleFoam;\nendTime 1;\ndeltaT 1;\nwriteInterval 1;\n"
    )
    return case


class FakeLifecycle:
    def ensure(self) -> AppServerRuntime:
        return AppServerRuntime(
            socket_path="/tmp/fake-prepfoam.sock",
            pid=42,
            cli_version="0.147.0",
            app_server_version="0.147.0",
            started_at="2026-08-16T00:00:00+00:00",
        )


class FakeClient:
    def __init__(self) -> None:
        self.threads: set[str] = set()
        self.resumable_threads: set[str] = set()
        self.next_id = 1
        self.turns: list[dict] = []
        self.calls: list[tuple[str, dict]] = []

    def call(self, method, params, timeout=30):
        self.calls.append((method, params))
        if method == "thread/read":
            if params["threadId"] not in self.threads:
                raise RuntimeError("thread unavailable")
            return {"thread": {"id": params["threadId"]}}
        if method == "thread/resume":
            if params["threadId"] not in self.resumable_threads:
                raise CodexBridgeError("thread/resume failed: no rollout found")
            return {"thread": {"id": params["threadId"]}}
        if method == "thread/start":
            thread_id = f"thread-{self.next_id}"
            self.next_id += 1
            self.threads.add(thread_id)
            return {"thread": {"id": thread_id, "sessionId": thread_id}}
        if method == "thread/fork":
            thread_id = f"thread-{self.next_id}"
            self.next_id += 1
            self.threads.add(thread_id)
            return {"thread": {"id": thread_id, "sessionId": thread_id}}
        if method == "turn/interrupt":
            return {"status": "interrupting"}
        raise AssertionError(method)

    def resume_thread(self, thread_id, timeout=30):
        return self.call("thread/resume", {"threadId": thread_id}, timeout)

    def turn(self, **kwargs):
        self.turns.append(kwargs)
        self.resumable_threads.add(kwargs["thread_id"])
        if kwargs.get("on_turn_id"):
            kwargs["on_turn_id"]("turn-1")
        if kwargs.get("on_event"):
            kwargs["on_event"]({"type": "turn.started", "turn_id": "turn-1"})
            kwargs["on_event"]({
                "type": "command",
                "status": "completed",
                "command": "prepfoam validate --case . --json",
            })
        return BridgeTurnResult(
            thread_id=kwargs["thread_id"],
            turn_id="turn-1",
            answer='{"narration":"ready","actions":[]}',
            status="completed",
        )


class CodexCaseBridgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="prepfoam-codex-test-")
        self.root = Path(self.temporary.name)
        self.case = _case(self.root)
        self.registry = AgentRegistry(self.root / "registry.sqlite3")
        self.context = CaseContextService(self.registry)
        self.client = FakeClient()
        self.bridge = CodexAppServerBackend(
            registry=self.registry,
            context_service=self.context,
            lifecycle=FakeLifecycle(),
            client_factory=lambda endpoint: self.client,
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_default_session_is_persistent_and_reused(self) -> None:
        first, recovered = self.bridge.ensure_session(self.case)
        second, recovered_again = self.bridge.ensure_session(self.case)
        self.assertFalse(recovered)
        self.assertFalse(recovered_again)
        self.assertEqual(first.thread_id, second.thread_id)
        manifest = json.loads(
            (self.case / ".prepfoam/agent/manifest.json").read_text()
        )
        self.assertNotIn("thread", manifest)
        self.assertNotIn("socket", manifest)

    def test_missing_thread_recovers_to_new_thread(self) -> None:
        result = self.context.ensure(self.case)
        fingerprint = result.context.identity["path_fingerprint"]
        self.registry.save_session(
            case_id=result.manifest.case_id,
            path_fingerprint=fingerprint,
            thread_id="missing-thread",
            endpoint="/tmp/stale.sock",
            status="ready",
        )

        session, recovered = self.bridge.ensure_session(self.case)

        self.assertTrue(recovered)
        self.assertNotEqual(session.thread_id, "missing-thread")
        self.assertEqual(session.status, "recovered")
        self.assertIn("Recovered", session.recovery_note)

    def test_terminal_bootstraps_a_new_empty_thread_once(self) -> None:
        first, recovered = self.bridge.ensure_terminal_session(self.case)
        second, recovered_again = self.bridge.ensure_terminal_session(self.case)

        self.assertFalse(recovered)
        self.assertFalse(recovered_again)
        self.assertEqual(first.thread_id, second.thread_id)
        self.assertEqual(len(self.client.turns), 1)
        self.assertIn("PrepFOAM Case linked", self.client.turns[0]["text"])
        activity = (self.case / ".prepfoam/agent/activity.jsonl").read_text()
        self.assertIn("thread.bootstrapped", activity)

    def test_fork_and_reset_replace_the_active_thread(self) -> None:
        original, _ = self.bridge.ensure_session(self.case)

        forked = self.bridge.fork_session(self.case)
        reset, recovered = self.bridge.reset_session(self.case)

        self.assertNotEqual(forked.thread_id, original.thread_id)
        self.assertNotEqual(reset.thread_id, forked.thread_id)
        self.assertFalse(recovered)

    def test_turn_uses_same_thread_and_records_normalized_activity(self) -> None:
        session, _ = self.bridge.ensure_session(self.case)
        result = self.bridge.complete(
            self.case,
            "Return an action plan as JSON.",
            "Inspect the Case.",
            reasoning_effort="low",
            fast_mode=True,
        )

        self.assertEqual(result.thread_id, session.thread_id)
        self.assertEqual(result.status, "completed")
        self.assertTrue(self.client.turns[0]["fast_mode"])
        activity = (
            self.case / ".prepfoam/agent/activity.jsonl"
        ).read_text()
        self.assertIn("prepfoam validate", activity)
        self.assertIn("Inspect the Case.", activity)
        self.assertNotIn("reasoning", activity)
        self.assertIsNone(self.registry.active_turn(session.thread_id))

    def test_reasoning_events_are_not_normalized(self) -> None:
        client = CodexAppServerClient("/tmp/unused.sock")
        events = []
        completed = {}
        deltas = []
        result = client._consume_turn_message(
            {
                "method": "item/completed",
                "params": {
                    "item": {
                        "id": "reasoning-1",
                        "type": "reasoning",
                        "summary": ["hidden"],
                    }
                },
            },
            events,
            completed,
            deltas,
            None,
        )
        self.assertIsNone(result)
        self.assertEqual(events, [])

    def test_confirmed_takeover_interrupts_workbench_turn_and_releases_lock(self) -> None:
        session, _ = self.bridge.ensure_session(self.case)
        self.registry.acquire_turn(
            thread_id=session.thread_id,
            owner="workbench-old",
            client="workbench",
            turn_id="turn-active",
        )

        result = self.bridge.take_over(self.case)

        self.assertEqual(result["previous_client"], "workbench")
        self.assertIsNone(self.registry.active_turn(session.thread_id))
        self.assertIn(
            (
                "turn/interrupt",
                {"threadId": session.thread_id, "turnId": "turn-active"},
            ),
            self.client.calls,
        )

    def test_command_redaction(self) -> None:
        safe = _redact_command(
            "VISIONCFD_API_KEY=private curl -H 'Authorization: Bearer token' x"
        )
        self.assertNotIn("private", safe)
        self.assertNotIn("Bearer token", safe)

    def test_public_activity_hides_local_bridge_metadata(self) -> None:
        events = [
            {
                "type": "chat.message",
                "origin": "workbench",
                "role": "assistant",
                "content": "Safe answer",
                "thread_id": "private-thread",
                "timestamp": "2026-08-16T00:00:00Z",
            },
            {
                "type": "command",
                "command": "cat /private/path",
                "thread_id": "private-thread",
            },
        ]

        visible = _visible_activity(events, trusted=False)

        self.assertEqual(len(visible), 1)
        self.assertEqual(visible[0]["content"], "Safe answer")
        self.assertNotIn("thread_id", visible[0])
        self.assertNotIn("command", json.dumps(visible))

    def test_webview_status_hides_local_session_binding(self) -> None:
        session, _ = self.bridge.ensure_session(self.case)
        visible_session = _session_view(session)
        visible_turn = _turn_view({
            "owner": "private-owner",
            "client": "terminal",
            "status": "running",
            "process_id": 123,
            "heartbeat_at": 1.0,
            "expires_at": 2.0,
        })

        self.assertTrue(visible_session["has_thread"])
        self.assertNotIn("thread_id", visible_session)
        self.assertNotIn("endpoint", visible_session)
        self.assertNotIn("path_fingerprint", visible_session)
        self.assertEqual(visible_turn["client"], "terminal")
        self.assertNotIn("owner", visible_turn)
        self.assertNotIn("process_id", visible_turn)


if __name__ == "__main__":
    unittest.main()
