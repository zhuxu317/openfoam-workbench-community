from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from api.vision import router
from core.harness_context import activate_harness


class BoundaryLabelingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.case = Path(self.temp.name)
        mesh = self.case / "constant/polyMesh"
        mesh.mkdir(parents=True)
        (mesh / "points").write_text("0()")
        (mesh / "boundary").write_text("""4
(
shell { type wall; nFaces 6; startFace 0; }
port { type patch; nFaces 1; startFace 6; }
coupled { type mappedWall; nFaces 1; startFace 7; }
unused { type patch; nFaces 0; startFace 8; }
)
""")
        (self.case / "0").mkdir()
        (self.case / "0/U").write_text("boundaryField { shell { type noSlip; } port { type fixedValue; value uniform (0 0 1); } }")
        self.save({"geometry": {"params": {"source": "openscad"}}, "labels": []})
        (self.case / "freeform.scad").write_text("module Air_Duct() { cube([1, 1, 1]); }")
        app = FastAPI()
        app.include_router(router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.path_patch = patch("api.vision.validate_case_path", return_value=self.case)
        self.path_patch.start()
        self.addCleanup(self.path_patch.stop)
        self.provider = Mock(default_model="test-model")
        self.provider.complete.return_value = json.dumps({"labels": [{
            "patch": "port", "bc_type": "patch", "role": "supply inlet",
            "confidence": 0.8, "reasoning": "Recorded inlet field; operating values need review.",
        }]})
        self.provider_patch = patch("api.vision.get_provider", return_value=self.provider)
        self.provider_patch.start()
        self.addCleanup(self.provider_patch.stop)

    def save(self, workflow):
        (self.case / ".viscfd_metadata.json").write_text(json.dumps({"workflow": workflow}))

    def request(self, **kwargs):
        return self.client.post("/vision/auto-label", json={"case_path": str(self.case), **kwargs})

    def rows(self, response):
        self.assertEqual(response.status_code, 200, response.text)
        return {row["patch"]: row for row in response.json()["labels"]}

    def test_metadata_reads_mesh_and_field_types_without_ai_render_or_mutation(self):
        before = {str(p.relative_to(self.case)): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in self.case.rglob("*") if p.is_file()}
        with patch("api.vision.subprocess.run") as worker:
            response = self.request(strategy="metadata")
        rows = self.rows(response)
        self.assertEqual(rows["shell"]["suggested_bc_type"], "wall")
        self.assertEqual(rows["shell"]["field_boundary_conditions"], {"U": "noSlip"})
        self.assertEqual(rows["shell"]["label_source"], "metadata")
        self.assertEqual(rows["port"]["review_status"], "needs_review")
        self.assertTrue(rows["coupled"]["preserved"])
        self.assertIsNone(rows["coupled"]["suggested_bc_type"])
        self.assertTrue(rows["unused"]["preserved"])
        self.assertEqual(response.json()["view_url"], "")
        worker.assert_not_called()
        self.provider.complete.assert_not_called()
        after = {str(p.relative_to(self.case)): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in self.case.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_preserves_saved_manual_and_unmatched_labels(self):
        self.save({"labels": [{"patch": "port", "bc_type": "patch", "role": "user inlet",
                               "assignment_source": "manual"},
                              {"patch": "oldFaceGroup", "bc_type": "wall"}]})
        response = self.request()
        rows = self.rows(response)
        self.assertEqual(rows["port"]["role"], "user inlet")
        self.assertEqual(rows["port"]["assignment_source"], "manual")
        self.assertTrue(rows["port"]["preserved"])
        self.assertEqual(rows["oldFaceGroup"]["review_status"], "needs_review")
        self.assertTrue(response.json()["warnings"])
        self.provider.complete.assert_not_called()

    def test_current_ui_values_override_saved_labels_without_loss(self):
        self.save({"labels": [{"patch": "port", "bc_type": "patch", "role": "saved"}]})
        rows = self.rows(self.request(existing_labels=[{"patch": "port", "bc_type": "patch", "role": "current"}]))
        self.assertEqual(rows["port"]["role"], "current")
        self.provider.complete.assert_not_called()

    def test_stale_and_type_conflicting_manual_labels_are_preserved_not_repaired(self):
        rows = self.rows(self.request(existing_labels=[{"patch": "port", "bc_type": "wall", "stale": True}]))
        self.assertTrue(rows["port"]["preserved"])
        self.assertEqual(rows["port"]["bc_type"], "wall")
        self.assertEqual(rows["port"]["review_status"], "needs_review")

    def test_source_first_is_generic_and_does_not_render(self):
        with patch("api.vision.subprocess.run") as worker:
            rows = self.rows(self.request())
        self.assertEqual(rows["port"]["label_source"], "source_analysis")
        self.assertEqual(rows["port"]["review_status"], "needs_review")
        call = self.provider.complete.call_args
        self.assertIsNone(call.kwargs["image_paths"])
        payload = json.loads(call.args[1][0].content.split("\n", 1)[1])
        self.assertEqual(payload["targets"], ["port"])
        self.assertIn("Air_Duct", payload["evidence"]["openscad_excerpt"])
        self.assertIsNone(payload["evidence"]["harness"])
        self.assertNotIn("cardboard", call.args[1][0].content)
        worker.assert_not_called()

    def test_selected_harness_injects_only_boundary_stage(self):
        activate_harness(self.case, explicit_id="rack-fire-engineering", stage="geometry")
        self.rows(self.request())
        payload = json.loads(self.provider.complete.call_args.args[1][0].content.split("\n", 1)[1])
        harness = payload["evidence"]["harness"]
        self.assertEqual(harness["harness_id"], "rack-fire-engineering")
        self.assertIn("cardboard", json.dumps(harness["stage"]))
        self.assertNotIn("device_profiles", harness)
        self.assertNotIn("mesh", harness)

    def test_cad_group_names_are_not_accepted_as_mesh_patches(self):
        self.save({"geometry": {"params": {"cad_patch_manifest": {"groups": [{"name": "supplyCaps"}]}}}})
        self.provider.complete.return_value = json.dumps({"labels": [{"patch": "supplyCaps", "bc_type": "patch", "confidence": 1}]})
        rows = self.rows(self.request())
        self.assertNotIn("supplyCaps", rows)
        self.assertIsNone(rows["port"]["suggested_bc_type"])

    def test_duplicate_invalid_and_wrong_type_proposals_stay_unresolved(self):
        for entries in ([{"patch": "port", "bc_type": "patch", "confidence": 1}] * 2,
                        [{"patch": "port", "bc_type": "patch", "confidence": "high"}],
                        [{"patch": "port", "bc_type": "wall", "confidence": 1}]):
            with self.subTest(entries=entries):
                self.provider.complete.return_value = json.dumps({"labels": entries})
                row = self.rows(self.request())["port"]
                self.assertIsNone(row["suggested_bc_type"])
                self.assertEqual(row["review_status"], "needs_review")

    def test_unconfirmed_ai_proposal_can_be_retried_but_not_confirmed_choice(self):
        proposal = self.rows(self.request())["port"]
        self.provider.complete.reset_mock()
        self.rows(self.request(existing_labels=[proposal]))
        self.provider.complete.assert_called_once()
        self.provider.complete.reset_mock()
        proposal.update(bc_type="patch", role="confirmed inlet", review_status="confirmed", label_source="manual")
        self.rows(self.request(existing_labels=[proposal]))
        self.provider.complete.assert_not_called()

    def test_visual_fallback_only_after_explicit_spatial_request(self):
        png = self.case / "test.png"
        png.write_bytes(b"test image supplied by isolated renderer mock")
        self.provider.complete.side_effect = [json.dumps({"labels": [{"patch": "port", "needs_visual": True}]}),
                                              self.provider.complete.return_value]
        summary = {"views": [{"path": str(png), "static_url": "/results/static/test/preview.png"}],
                   "patches": [{"name": "port", "color": [1, 0, 0], "n_triangles": 2}]}
        with patch("api.vision.subprocess.run", return_value=SimpleNamespace(returncode=0, stdout=json.dumps(summary))) as worker:
            rows = self.rows(self.request())
        self.assertEqual(rows["port"]["label_source"], "vision")
        self.assertEqual(self.provider.complete.call_count, 2)
        self.assertEqual(self.provider.complete.call_args.kwargs["image_paths"], [str(png)])
        self.assertIn("--prefer-polymesh", worker.call_args.args[0])

    def test_render_timeout_retains_metadata_and_reports_review(self):
        with patch("api.vision.subprocess.run", side_effect=subprocess.TimeoutExpired("preview", 180)):
            response = self.request(strategy="visual")
        self.assertEqual(self.rows(response)["shell"]["label_source"], "metadata")
        self.assertTrue(response.json()["warnings"])
        self.provider.complete.assert_not_called()

    def test_malformed_metadata_and_request_are_explicit_errors(self):
        for value in ("{invalid", "[]", '{"workflow": []}', '{"workflow": {"labels": [null]}}',
                      '{"workflow": {"geometry": 42}}'):
            (self.case / ".viscfd_metadata.json").write_text(value)
            self.assertEqual(self.request().status_code, 409)
        self.assertEqual(self.request(existing_labels=[{"role": "missing name"}]).status_code, 422)

    def test_gmsh_only_uses_read_only_catalog_then_text_analysis(self):
        for name in ("points", "boundary"):
            (self.case / "constant/polyMesh" / name).unlink()
        (self.case / "mesh.msh").write_text("isolated worker stub")
        summary = {"patches": [{"name": "port", "color": [1, 0, 0], "n_triangles": 1}]}
        with patch("api.vision.subprocess.run", return_value=SimpleNamespace(returncode=0, stdout=json.dumps(summary))) as worker:
            row = self.rows(self.request())["port"]
        self.assertIsNone(row["mesh_patch_type"])
        self.assertEqual(row["review_status"], "needs_review")
        self.assertEqual(row["suggested_bc_type"], "patch")
        self.assertIn("--catalog-only", worker.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
