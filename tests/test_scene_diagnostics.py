from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from api import openscad, vision


class SceneDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.case = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        (self.case / "geometry.scad").write_text("cube(1);\n")
        (self.case / "workflow.json").write_text('{"probes": [{"name": "retained"}]}\n')
        self.before = self.files()
        self.answer = {"scad_code": "cube(2);", "narration": "Applied everything.", "scene_settings": {}}
        self.provider = SimpleNamespace(
            name="codex", default_model="test", _binary="mock-codex",
            resolve_options=lambda *args: ("test", "medium", False),
            complete=Mock(side_effect=lambda *args, **kwargs: json.dumps(self.answer)),
        )
        mocks = {
            "_case_dir": self.case, "_case_reference_images": [],
            "_case_reference_context": "", "_case_reference_count": 0,
            "activate_harness": None, "get_provider": self.provider,
        }
        for name, value in mocks.items():
            self.stack.enter_context(patch.object(openscad, name, return_value=value))
        self.parameterize = self.stack.enter_context(patch.object(
            openscad, "_parameterize_scad_code", side_effect=lambda code, *args, **kwargs: (code, "", False),
        ))
        self.save_references = self.stack.enter_context(patch.object(
            openscad, "_save_reference_files", new=AsyncMock(return_value=([], "reference text", 1)),
        ))
        self.stack.enter_context(patch.object(openscad, "_materialize_reserved_case"))
        self.stack.enter_context(patch.object(vision, "validate_case_path", return_value=self.case))
        self.stack.enter_context(patch.object(vision, "get_provider", return_value=self.provider))
        self.stack.enter_context(patch.object(vision, "learning_prompt", return_value=""))
        self.stack.enter_context(patch.object(vision.subprocess, "run", side_effect=AssertionError("No external work allowed")))
        app = FastAPI()
        app.include_router(openscad.router)
        app.include_router(vision.router)
        self.client = self.stack.enter_context(TestClient(app))

    def files(self):
        return {str(path.relative_to(self.case)): path.read_bytes()
                for path in self.case.rglob("*") if path.is_file()}

    def generate(self):
        return self.client.post("/openscad/generate_code", json={"prompt": "edit scene", "case_name": "offline"})

    def annotate(self, **overrides):
        return self.client.post("/vision/annotation-to-monitor", json={
            "case_path": str(self.case), "image_data_url": "data:image/png;base64,eA==",
            "user_intent": "Add the requested devices", "annotations": [],
            **overrides,
        })

    def assert_rejected(self, response, collection):
        self.assertEqual(422, response.status_code, response.text)
        detail = response.json()["detail"]
        self.assertEqual("scene_validation", detail["stage"])
        self.assertEqual("rejected", detail["status"])
        self.assertIn(collection, [item["collection"] for item in detail["scene_rejections"]])
        self.assertNotIn("Applied everything", response.text)
        self.assertEqual(self.before, self.files())
        return detail

    def test_generated_bad_and_good_objects_reject_before_parameterization(self):
        self.answer["scene_settings"] = {"probes": [
            {"name": "good", "position": [0, 0, 1], "fields": ["T"], "provenance": "user"},
            {"name": "bad", "position": [0, "bad", 1], "fields": ["T"], "provenance": "user"},
        ]}
        detail = self.assert_rejected(self.generate(), "probes")
        issue = detail["scene_rejections"][0]
        self.assertEqual(1, issue["index"])
        self.assertEqual(["position", 1], issue["issues"][0]["path"])
        self.assertNotIn("input", issue["issues"][0])
        self.parameterize.assert_not_called()

    def test_invalid_existing_edit_preserves_all_prior_collections(self):
        previous = openscad._generated_scene_settings({"probes": [{"name": "existing", "position": [0, 0, 1]}]})
        before = previous.model_dump()
        settings, errors = openscad._explicit_generated_scene_settings({
            "probes": [{"name": "existing", "position": "bad"}], "sprinklers": [],
        }, previous)
        self.assertEqual(before, settings.model_dump())
        self.assertEqual(before, previous.model_dump())
        self.assertIsNot(settings, previous)
        self.assertTrue(errors)

    def test_wrong_collection_shapes_and_non_objects_are_visible(self):
        for raw in ([], "bad", {"probes": None}, {"probes": {}}, {"probes": ["bad"]}):
            with self.subTest(raw=raw):
                self.answer["scene_settings"] = raw
                self.assert_rejected(self.generate(), "probes" if isinstance(raw, dict) else "scene_settings")

    def test_initial_region_errors_are_not_discarded(self):
        self.answer["scene_settings"] = {"initial_regions": [{
            "name": "hotspot", "role": "ignition", "target_region": "region0", "shape": "sphere",
            "sphere_center": [0, "bad", 0], "sphere_radius": 0.1,
            "field_values": [{"field": "T", "value": "1200"}], "provenance": "user",
        }]}
        self.assert_rejected(self.generate(), "initial_regions")

    def test_duplicate_names_reject_and_alias_keeps_provenance_guard(self):
        probe = {"name": "same", "position": [0, 0, 1], "fields": ["T"], "provenance": "user"}
        self.answer["scene_settings"] = {"sensors": [probe, probe]}
        detail = self.assert_rejected(self.generate(), "probes")
        self.assertEqual("invalid_name", detail["scene_rejections"][0]["code"])
        self.answer["scene_settings"] = {"sensors": [{"name": "unprovenanced", "position": [0, 0, 1]}]}
        self.assertEqual("missing_source_inputs", self.assert_rejected(self.generate(), "probes")["scene_rejections"][0]["code"])

    def test_valid_draft_and_explicit_clear_do_not_write_or_change_defaults(self):
        self.answer["scene_settings"] = {"sprinklers": [{
            "name": "head", "position": [0, 0, 3], "direction": [0, 0, -1],
            "activation_time": 0, "provenance": "user",
        }]}
        response = self.generate()
        self.assertEqual(200, response.status_code, response.text)
        head = response.json()["scene_settings"]["sprinklers"][0]
        self.assertEqual(0, head["activation_time"])
        self.assertIn("duration", head["defaulted_fields"])
        self.assertEqual(self.before, self.files())
        previous = openscad._generated_scene_settings({"probes": [{"position": [0, 0, 1]}]})
        self.assertEqual(previous, openscad._generated_scene_settings({}, previous))
        self.assertEqual([], openscad._generated_scene_settings({"probes": []}, previous).probes)
        with self.assertRaises(HTTPException):
            openscad._generated_scene_settings({"probes": None}, previous)

    def stream(self, prior="{}"):
        return self.client.post("/openscad/from_references_stream", data={
            "case_name": "offline", "prior_scene_settings": prior,
        }, files={"reference": ("reference.png", b"mock-image", "image/png")})

    def mock_stream_process(self):
        event = {"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps(self.answer)}}
        process = SimpleNamespace(stdin=io.StringIO(), stdout=io.StringIO(json.dumps(event) + "\n"),
                                  stderr=io.StringIO(), wait=lambda: 0)
        self.stack.enter_context(patch.object(openscad.subprocess, "Popen", return_value=process))
        self.stack.enter_context(patch("core.llm_providers._register_proc"))
        self.stack.enter_context(patch("core.llm_providers._unregister_proc"))

    def test_invalid_stream_prior_is_rejected_before_upload_and_model(self):
        response = self.stream('{"probes": ["bad"]}')
        self.assert_rejected(response, "probes")
        self.save_references.assert_not_awaited()
        self.provider.complete.assert_not_called()

    def test_streamed_validation_failure_is_terminal_and_never_done(self):
        self.answer["scene_settings"] = {"sprinklers": ["bad"]}
        self.mock_stream_process()
        response = self.stream()
        self.assertEqual(200, response.status_code)
        events = [json.loads(line) for line in response.text.splitlines()]
        self.assertEqual("error", events[-1]["kind"])
        self.assertEqual("scene_validation", events[-1]["detail"]["stage"])
        self.assertNotIn("done", [event["kind"] for event in events])
        self.parameterize.assert_not_called()
        self.assertEqual(self.before, self.files())

    def test_valid_stream_completes_once(self):
        self.mock_stream_process()
        response = self.stream()
        events = [json.loads(line) for line in response.text.splitlines()]
        self.assertEqual("done", events[-1]["kind"])
        self.assertEqual([], events[-1]["scene_rejections"])
        self.assertEqual(self.before, self.files())

    def test_annotation_invalid_devices_reject_valid_siblings_and_geometry(self):
        for collection, bad in (
            ("sprinklers", {"operation": "add", "name": "head", "position": [0, "bad", 3]}),
            ("probes", {"operation": "add", "name": "probe", "position": "bad"}),
            ("initial_regions", {"name": "hotspot", "sphere_center": [0, "bad", 0]}),
            ("ignitors", "not-an-object"),
        ):
            with self.subTest(collection=collection):
                self.answer = {"rationale": "Applied everything", "geometry_instruction": "cube(2);",
                               "probes": [{"operation": "add", "name": "good", "position": [0, 0, 1]}]}
                self.answer.setdefault(collection, []).append(bad)
                self.assert_rejected(self.annotate(), collection)

    def test_annotation_requires_resolvable_ignitor_target(self):
        self.answer = {"ignitors": [{"name": "pilot"}], "rationale": "Applied everything"}
        self.assert_rejected(self.annotate(), "ignitors")

    def test_annotation_unresolved_removal_never_reports_no_changes_success(self):
        for collection, annotation in (("sprinklers", "remove this sprinkler"), ("probes", "remove this probe")):
            with self.subTest(collection=collection):
                self.answer = {collection: [{"operation": "remove", "target_name": "missing"}],
                               "rationale": "Applied everything"}
                response = self.annotate(user_intent=annotation, annotations=[{"annotation": annotation}])
                detail = self.assert_rejected(response, collection)
                self.assertEqual("unresolved_target", detail["scene_rejections"][0]["code"])

    def test_ignitor_numeric_conversion_error_is_structured_not_server_error(self):
        from core.harness_context import compile_harness_stage

        self.answer = {"ignitors": [{"name": "pilot", "patch_creation": {"radius": "bad"}}]}
        context = {"harness": compile_harness_stage("rack-fire-engineering", "geometry"),
                   "patches": ["Fuel_Cardboard_BoxArray"], "existing_ignitors": []}
        marks = [{"annotation": "add ignitor", "world_hits": [{
            "point": [0, 0, 0.2], "patch_name": "Fuel_Cardboard_BoxArray",
        }]}]
        with patch.object(vision, "_annotation_geometry_context", return_value=(context, None, [])):
            detail = self.assert_rejected(self.annotate(annotations=marks), "ignitors")
        self.assertEqual("invalid_device", detail["scene_rejections"][0]["code"])

    def test_annotation_valid_probe_and_invalid_collection_shape(self):
        self.answer = {"probes": [{"operation": "add", "name": "probe", "position": [0, 0, 1]}]}
        response = self.annotate()
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual("probe", response.json()["probes"][0]["name"])
        self.assertEqual(self.before, self.files())
        self.answer = {"probes": None}
        self.assert_rejected(self.annotate(), "probes")


if __name__ == "__main__":
    unittest.main()
