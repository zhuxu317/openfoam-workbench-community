"""Retired payloads remain rejected; new deterministic authoring is explicit and saved exports remain readable."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import TypeAdapter, ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from core.actions import Action, ACTION_CATALOG, ACTION_GUIDE
from core.surface_partitions import STORE, audit_mesh, mesh_regions, sha256, source, state


class RetiredPartitionTests(unittest.TestCase):
    def test_actions_are_absent_and_old_payloads_rejected(self):
        for kind in ("surface.partition_preview", "surface.partition_apply"):
            self.assertNotIn(kind, ACTION_CATALOG)
            self.assertNotIn(kind, ACTION_GUIDE)
            with self.assertRaises(ValidationError):
                TypeAdapter(Action).validate_python({"kind": kind, "body_name": "Body", "patch_name": "roof"})

    def test_http_authoring_routes_are_removed(self):
        from main import app
        # No lifespan: never invoke installed-tutorial registration for this test.
        client = TestClient(app)
        self.addCleanup(client.close)
        self.assertFalse(any(path.startswith("/surface-partitions") for path in app.openapi()["paths"]))
        for route in ("preview", "apply"):
            self.assertEqual(client.post(f"/surface-partitions/{route}", json={}).status_code, 404)

    def test_stale_annotation_returns_error_not_partial_suggestions(self):
        from api import vision
        with tempfile.TemporaryDirectory() as temporary:
            case = Path(temporary)
            proposal = {"surface_partition": {"body_name": "Body", "patch_name": "roof"},
                        "geometry_instruction": "do not apply this fallback", "rationale": "success"}
            with (patch.object(vision, "validate_case_path", return_value=case),
                  patch.object(vision.subprocess, "run", return_value=SimpleNamespace(returncode=1)),
                  patch.object(vision, "get_provider") as provider):
                provider.return_value.complete.return_value = json.dumps(proposal)
                provider.return_value.default_model = "test-model"
                provider.return_value.name = "codex"
                app = FastAPI()
                app.include_router(vision.router)
                client = TestClient(app)
                self.addCleanup(client.close)
                response = client.post("/vision/annotation-to-monitor", headers={"X-LLM-Provider": "codex"}, json={
                    "case_path": str(case), "image_data_url": "data:image/png;base64,aW1hZ2U=",
                    "user_intent": "Split the marked surface", "annotations": [],
                })
            self.assertEqual(response.status_code, 422, response.text)
            detail = response.json()["detail"]
            self.assertEqual(detail["stage"], "unsupported_action")
            self.assertIn("external CAD", detail["message"])
            self.assertIn("surface_regions", ACTION_CATALOG)
            self.assertNotIn("geometry_instruction", response.json())
            self.assertFalse((case / STORE).exists())


class SavedPartitionExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.case = Path(self.temp.name)
        self.source = self.case / "Body.stl"
        self.artifact = self.case / STORE / "previews" / "saved" / "partition.stl"
        self.artifact.parent.mkdir(parents=True)
        # Synthetic opaque artifacts: these tests exercise checksums, not a STL parser.
        self.source.write_text("saved source bytes")
        self.artifact.write_text("saved region bytes")
        self.metadata = self.case / ".viscfd_metadata.json"
        self.metadata.write_text(json.dumps({"workflow": {"geometry": {"params": {"modules": [
            {"name": "Body", "stl_path": "Body.stl", "faces": []},
        ]}}}}))
        self.regions = [{"name": "windshield", "role": "wall"}, {"name": "Body_remaining", "role": "wall"}]
        self.record = {"schema_version": 1, "revision": "saved", "bodies": {"Body": {
            "source_hash": sha256(self.source), "surface_hash": sha256(self.artifact),
            "surface_path": str(self.artifact.relative_to(self.case)), "regions": self.regions,
        }}}
        self.current = self.case / STORE / "current.json"
        self.current.write_text(json.dumps(self.record))

    def test_viewer_source_can_locate_the_same_case_native_stl(self):
        native = self.case / "constant/triSurface/Body.stl"
        native.parent.mkdir(parents=True)
        native.write_bytes(self.source.read_bytes())
        data = json.loads(self.metadata.read_text())
        module = data["workflow"]["geometry"]["params"]["modules"][0]
        url = f"/results/static/{self.case.name}/constant/triSurface/Body.stl"
        module.update(stl_url=url)
        self.metadata.write_text(json.dumps(data))
        self.assertEqual(source(self.case, "Body")[1], self.source.resolve())
        del module["stl_path"]
        self.metadata.write_text(json.dumps(data))
        self.assertEqual(source(self.case, "Body")[1], native.resolve())
        for wrong in (url.replace(self.case.name, "other-case"), url.replace("Body.stl", "Other.stl"), url+"?path=other"):
            module["stl_url"] = wrong
            self.metadata.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                source(self.case, "Body")
        module["stl_url"] = url
        self.metadata.write_text(json.dumps(data))
        native.unlink()
        native.symlink_to(self.case.parent / "outside.stl")
        with self.assertRaisesRegex(ValueError, "escapes"):
            source(self.case, "Body")

    def test_export_reads_existing_records_without_rewriting_any_data(self):
        files = [self.source, self.artifact, self.current, self.metadata]
        before = {p: (sha256(p), p.stat().st_mtime_ns) for p in files}
        result = mesh_regions(self.case, [("Body", self.source)])
        self.assertEqual(result["Body"]["regions"], self.regions)
        self.assertEqual(state(self.case), self.record)
        self.assertEqual(before, {p: (sha256(p), p.stat().st_mtime_ns) for p in files})

    def test_changed_source_or_artifact_cannot_silently_lose_regions(self):
        for target in (self.source, self.artifact):
            original = target.read_bytes()
            target.write_bytes(original + b"changed")
            with self.assertRaises(ValueError):
                mesh_regions(self.case, [("Body", self.source)])
            target.write_bytes(original)
        self.assertEqual(state(self.case), self.record)

    def test_missing_body_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "absent"):
            mesh_regions(self.case, [])

    def test_patch_audit_still_requires_nonempty_correct_mesh_types(self):
        rows = [{"name": r["name"], "mesh_face_count": 2, "mesh_patch_type": "wall"} for r in self.regions]
        with patch("core.blockmesh_import.patch_catalog", return_value=rows):
            groups = mesh_regions(self.case, [("Body", self.source)])
            self.assertTrue(audit_mesh(self.case, groups)["passed"])
            rows[0]["mesh_face_count"] = 0
            with self.assertRaisesRegex(ValueError, "windshield"):
                audit_mesh(self.case, groups)

    def test_conformal_rejection_still_precedes_result_cleanup(self):
        from api.openscad import _finalize_mesh
        result = self.case / "1" / "T"
        result.parent.mkdir()
        result.write_text("preserved result")
        with self.assertRaises(HTTPException) as caught:
            _finalize_mesh(self.case, self.case / "freeform.scad", [("Body", self.source)], [],
                           {"mesh_backend": "rack_conformal"}, None, case_name=self.case.name)
        self.assertEqual(caught.exception.status_code, 422)
        self.assertEqual(result.read_text(), "preserved result")


if __name__ == "__main__":
    unittest.main()
