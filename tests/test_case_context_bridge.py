from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from core.agent_registry import AgentRegistry
from core.case_context import CaseContextService, ensure_managed_agents


def _case(root: Path, name: str = "case") -> Path:
    case = root / name
    (case / "0").mkdir(parents=True)
    (case / "constant").mkdir()
    (case / "system").mkdir()
    (case / "system/controlDict").write_text(
        """
FoamFile
{
    version 2.0;
    format ascii;
    class dictionary;
    object controlDict;
}
application simpleFoam;
startTime 0;
endTime 10;
deltaT 1;
writeInterval 1;
"""
    )
    (case / "0/U").write_text(
        """
FoamFile { class volVectorField; object U; }
dimensions [0 1 -1 0 0 0 0];
internalField uniform (0 0 0);
boundaryField {}
"""
    )
    (case / ".prepfoam_copilot.json").write_text(json.dumps({
        "messages": [
            {"role": "user", "content": "Inspect the inlet"},
            {"role": "agent", "content": "The mesh is not generated yet."},
        ]
    }))
    return case


class CaseContextBridgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="prepfoam-agent-test-")
        self.root = Path(self.temporary.name)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def service(self) -> CaseContextService:
        return CaseContextService(AgentRegistry(self.root / "state.sqlite3"))

    def test_context_is_deterministic_and_migrates_history(self) -> None:
        case = _case(self.root)
        service = self.service()

        first = service.ensure(case, origin="test")
        second = service.ensure(case, origin="test")

        self.assertTrue(first.changed)
        self.assertFalse(second.changed)
        self.assertEqual(first.manifest.case_id, second.manifest.case_id)
        self.assertEqual(first.context.context_revision, 1)
        self.assertEqual(second.context.context_revision, 1)
        self.assertEqual(first.migrated_messages, 2)
        self.assertEqual(second.migrated_messages, 0)
        persisted = json.loads((case / ".prepfoam/agent/context.json").read_text())
        self.assertEqual(persisted["identity"]["case_id"], first.manifest.case_id)
        self.assertEqual(persisted["solver"]["application"], "simpleFoam")
        self.assertIn("system/controlDict", persisted["source_hashes"])
        self.assertIn(
            "Inspect the inlet",
            (case / ".prepfoam/agent/activity.jsonl").read_text(),
        )

    def test_context_revision_changes_only_after_source_change(self) -> None:
        case = _case(self.root)
        service = self.service()
        first = service.ensure(case)
        control = case / "system/controlDict"
        control.write_text(control.read_text().replace("endTime 10", "endTime 20"))

        diff = service.diff(case)
        second = service.ensure(case)

        self.assertEqual(diff["schema_version"], "prepfoam.case-diff/1.0")
        self.assertEqual(diff["modified"], ["system/controlDict"])
        self.assertEqual(
            second.context.context_revision, first.context.context_revision + 1
        )
        self.assertEqual(second.context.solver["controls"]["end_time"], "20")

    def test_transfer_fingerprint_ignores_inode_but_checks_large_mesh_and_zones(self):
        from core.case_access import portable_manifest, revision
        case = _case(self.root)
        mesh = case/'constant/polyMesh'
        mesh.mkdir(exist_ok=True, parents=True)
        (mesh/'points').write_bytes(b'x' * 2_100_000)
        (mesh/'faceZones.gz').write_bytes(b'zone')
        copied = self.root/'replica'
        shutil.copytree(case,copied)
        original = portable_manifest(case)
        self.assertEqual(original, portable_manifest(copied))
        self.assertNotEqual(revision(case), revision(copied))
        (copied/'constant/polyMesh/faceZones.gz').write_bytes(b'Zone')
        self.assertNotEqual(original['native_sha256'], portable_manifest(copied)['native_sha256'])
        (copied/'constant/polyMesh/points').write_bytes(b'y' * 2_100_000)
        self.assertNotEqual(original['files']['constant/polyMesh/points'],
                            portable_manifest(copied)['files']['constant/polyMesh/points'])

    def test_copied_case_receives_new_identity_without_session_collision(self) -> None:
        service = self.service()
        original = _case(self.root, "original")
        original_result = service.ensure(original)
        copied = self.root / "copied"
        shutil.copytree(original, copied)

        copied_result = service.ensure(copied)

        self.assertEqual(
            copied_result.binding_disposition, "copied-case-reidentified"
        )
        self.assertNotEqual(
            copied_result.manifest.case_id, original_result.manifest.case_id
        )
        self.assertEqual(
            service.ensure(original).manifest.case_id,
            original_result.manifest.case_id,
        )

    def test_agents_managed_block_is_idempotent_and_preserves_user_text(self) -> None:
        case = _case(self.root)
        agents = case / "AGENTS.md"
        agents.write_text("# User instructions\n\nNever delete source data.\n")

        self.assertTrue(ensure_managed_agents(case))
        once = agents.read_text()
        self.assertFalse(ensure_managed_agents(case))
        self.assertEqual(agents.read_text(), once)
        self.assertIn("Never delete source data.", once)
        self.assertIn('when the user says "link PrepFOAM"', once)
        self.assertIn('action "Open Linked Codex"', once)
        self.assertEqual(once.count("<!-- prepfoam-agent:begin -->"), 1)

    def test_activity_redacts_credentials(self) -> None:
        case = _case(self.root)
        service = self.service()
        service.ensure(case)
        service.record_activity(case, {
            "type": "command.finished",
            "authorization": "Bearer private-token",
            "message": "Authorization: Bearer private-token",
        })
        last = json.loads(
            (case / ".prepfoam/agent/activity.jsonl").read_text().splitlines()[-1]
        )
        self.assertEqual(last["authorization"], "[REDACTED]")
        self.assertNotIn("private-token", last["message"])

    def test_activity_does_not_persist_local_session_identifiers(self) -> None:
        case = _case(self.root)
        service = self.service()
        service.ensure(case)
        service.record_activity(case, {
            "type": "turn.complete",
            "thread_id": "local-thread",
            "turn_id": "local-turn",
            "session_id": "local-session",
            "endpoint": "/tmp/private.sock",
            "status": "completed",
        })

        contents = (case / ".prepfoam/agent/activity.jsonl").read_text()
        self.assertIn("completed", contents)
        self.assertNotIn("local-thread", contents)
        self.assertNotIn("local-turn", contents)
        self.assertNotIn("local-session", contents)
        self.assertNotIn("private.sock", contents)

    def test_turn_ownership_is_single_writer(self) -> None:
        registry = AgentRegistry(self.root / "state.sqlite3")
        lease = registry.acquire_turn(
            thread_id="thread-1",
            owner="workbench-a",
            client="workbench",
            ttl_seconds=60,
        )
        self.assertEqual(lease.status, "running")
        with self.assertRaisesRegex(RuntimeError, "busy"):
            registry.acquire_turn(
                thread_id="thread-1", owner="terminal-b", client="terminal"
            )
        registry.heartbeat_turn(
            "thread-1",
            "workbench-a",
            status="waiting_for_approval",
            ttl_seconds=60,
        )
        self.assertEqual(
            registry.active_turn("thread-1").status, "waiting_for_approval"
        )
        self.assertTrue(registry.release_turn("thread-1", "workbench-a"))
        terminal = registry.acquire_turn(
            thread_id="thread-1", owner="terminal-b", client="terminal"
        )
        self.assertEqual(terminal.owner, "terminal-b")


if __name__ == "__main__":
    unittest.main()
