from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from api import case as case_api
from api import vision as vision_api, chat as chat_api, blockmesh as blockmesh_api
from core import case_paths, example_cases, learning_tutorial as learning


def roof_dictionary(include_fluid_in_roof=False):
    # Synthetic Cartesian teaching geometry; no installed tutorial is accessed.
    xs, ys, zs = [-.5, -.25, .25, .5], [0, .5, .6, 1], [-.01, .01]
    vertices = [(x, y, z) for z in zs for y in ys for x in xs]
    def cell(i, j):
        k = j * 4 + i
        return [k, k+1, k+5, k+4, k+16, k+17, k+21, k+20]
    blocks = [cell(i,j) for j in range(3) for i in range(3) if include_fluid_in_roof or (i,j) != (1,1)]
    hole = cell(1,1)
    faces = [[hole[i] for i in ids] for ids in ([0,1,5,4],[1,2,6,5],[2,3,7,6],[3,0,4,7])]
    def vector(values):
        return "(" + " ".join(map(str,values)) + ")"
    return ("vertices (" + " ".join(map(vector, vertices)) + ");\nblocks ("
            + " ".join("hex " + vector(row) + " (2 2 1) simpleGrading (1 1 1)" for row in blocks)
            + ");\nboundary ( ceilingBlockWall { type wall; faces ("
            + " ".join(map(vector, faces)) + "); } );")


class LearningTutorialTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.case = Path(self.temp.name) / "practice"
        (self.case / "system").mkdir(parents=True)
        (self.case / "constant").mkdir()
        self.write("system/controlDict", "application fireFoam; endTime 3;")
        self.write("system/blockMeshDict", roof_dictionary())
        learning.initialize_progress(self.case)
        app = FastAPI()
        app.include_router(case_api.router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.validation = patch.object(case_api, "validate_case_path", return_value=self.case)
        self.validation.start()
        self.addCleanup(self.validation.stop)

    def write(self, relative, data):
        path = self.case / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data)
        return path

    def json(self, relative, data):
        return self.write(relative, json.dumps(data))

    def setup_mesh(self):
        for name in ("points", "faces", "owner", "boundary"):
            self.write("constant/polyMesh/" + name, "synthetic test only")
        self.json(".prepfoam/blockmesh-state.json", {
            "mesh_source_hash": hashlib.sha256((self.case / "system/blockMeshDict").read_bytes()).hexdigest(),
            "last_check_mesh": {"mesh_ok": True},
        })

    def setup_probes(self):
        self.json(".viscfd_metadata.json", {"workflow": {"monitors": {"probes": learning.LESSON["probes"]}}})

    def test_status_is_read_only_and_step_rejection_is_structured(self):
        before = (self.case / learning.PROGRESS_FILE).read_bytes()
        response = self.client.get("/case/practice/status", params={"case_path": str(self.case)})
        self.assertEqual(200, response.status_code)
        self.assertEqual(0, response.json()["index"])
        self.assertEqual(before, (self.case / learning.PROGRESS_FILE).read_bytes())
        response = self.client.post("/case/practice/advance", json={"case_path": str(self.case), "expected_step": "roof"})
        self.assertEqual(409, response.status_code)
        self.assertEqual(before, (self.case / learning.PROGRESS_FILE).read_bytes())

    def test_roof_requires_excluded_volume_not_just_named_patch(self):
        self.assertTrue(learning.evidence(self.case)["roof"]["passed"])
        self.write("system/blockMeshDict", roof_dictionary(True))
        learning.advance(self.case, "workspace")
        response = self.client.post("/case/practice/advance", json={"case_path": str(self.case), "expected_step": "roof"})
        self.assertEqual(422, response.status_code)
        self.assertEqual("learning-evidence", response.json()["detail"]["stage"])
        self.assertEqual(["workspace"], learning.read_progress(self.case).completed)

    def test_missing_roof_or_wrong_patch_type_cannot_pass(self):
        for contents in (roof_dictionary().replace("ceilingBlockWall", "anotherWall"), roof_dictionary().replace("type wall", "type patch")):
            self.write("system/blockMeshDict", contents)
            self.assertFalse(learning.evidence(self.case)["roof"]["passed"])

    def test_progress_survives_reload_and_edit_rewinds_stale_evidence(self):
        learning.advance(self.case, "workspace")
        learning.advance(self.case, "roof")
        renamed = self.case.with_name("renamed_practice")
        self.case.rename(renamed)
        self.case = renamed
        self.assertEqual(2, learning.lesson_status(self.case)["index"])
        self.write("system/blockMeshDict", roof_dictionary(True))
        self.assertEqual(1, learning.lesson_status(self.case)["index"])

    def test_mesh_requires_saved_success_and_matching_source(self):
        self.assertFalse(learning.evidence(self.case)["mesh"]["passed"])
        self.setup_mesh()
        self.assertTrue(learning.evidence(self.case)["mesh"]["passed"])
        self.write("system/blockMeshDict", roof_dictionary() + "\n// edit")
        self.assertFalse(learning.evidence(self.case)["mesh"]["passed"])

    def test_probe_gate_reads_persisted_coordinates_not_request_or_counter(self):
        self.assertFalse(learning.evidence(self.case)["probes"]["passed"])
        self.setup_probes()
        self.assertTrue(learning.evidence(self.case)["probes"]["passed"])
        probes = json.loads(json.dumps(learning.LESSON["probes"]))
        probes[1]["position"][1] = .55
        self.json(".viscfd_metadata.json", {"workflow": {"monitors": {"probes": probes}}})
        self.assertFalse(learning.evidence(self.case)["probes"]["passed"])

    def test_report_alone_one_sample_or_stale_samples_cannot_complete(self):
        self.setup_mesh()
        self.setup_probes()
        self.write("postProcessing/prepfoam-reports/roof_Tmax/REPORT.md", "test artifact")
        self.write("postProcessing/prepfoam-reports/roof_Tmax/temperature.png", "test artifact")
        self.assertFalse(learning.evidence(self.case)["report"]["passed"])
        sample = self.write("postProcessing/roof_Tmax/0/surfaceFieldValue.dat", "# time max(T)\n3 400\n")
        self.json(".prepfoam_monitors.json", {"monitors": {"probes": learning.LESSON["probes"]}})
        self.write("postProcessing/probes/0/T", "# Time probes\n0.1 300 300 300\n3 500 400 350\n")
        self.write("3/T", "test field")
        self.assertFalse(learning.evidence(self.case)["samples"]["passed"])
        sample.write_text("0.1 300\n1 350\n3 400\n")
        self.assertTrue(learning.evidence(self.case)["samples"]["passed"])
        self.assertFalse(learning.evidence(self.case)["report"]["passed"])
        self.write("postProcessing/prepfoam-reports/roof_Tmax/REPORT.md", "current test report")
        self.write("postProcessing/prepfoam-reports/roof_Tmax/temperature.png", "current test image")
        self.assertTrue(learning.evidence(self.case)["report"]["passed"])
        os.utime(sample, (1, 1))
        self.assertFalse(learning.evidence(self.case)["samples"]["passed"])

    def test_invalid_or_unsupported_marker_fails_without_rewriting(self):
        for value in ("not json", json.dumps({"lesson_id": "other", "version": "1"})):
            path = self.write(learning.PROGRESS_FILE, value)
            response = self.client.get("/case/practice/status", params={"case_path": str(self.case)})
            self.assertEqual(409, response.status_code)
            self.assertEqual(value, path.read_text())

    def test_ordinary_case_has_no_implicit_progress(self):
        ordinary = Path(self.temp.name) / "ordinary"
        ordinary.mkdir()
        self.assertIsNone(learning.read_progress(ordinary))
        self.assertEqual([], list(ordinary.iterdir()))

    def test_cannot_overwrite_practice_progress(self):
        before = (self.case / learning.PROGRESS_FILE).read_bytes()
        with self.assertRaisesRegex(Exception, "refusing to overwrite"):
            learning.initialize_progress(self.case)
        self.assertEqual(before, (self.case / learning.PROGRESS_FILE).read_bytes())

    def test_symlink_escape_rejected(self):
        external = Path(self.temp.name) / "outside.json"
        external.write_text("{}")
        (self.case / ".viscfd_metadata.json").symlink_to(external)
        with self.assertRaisesRegex(Exception, "escapes"):
            learning.evidence(self.case)

    def test_create_uses_configured_source_and_does_not_mesh_or_solve(self):
        destination = Path(self.temp.name) / "new_practice"
        descriptor = {"case_path": "/configured/tutorials/smallPoolFire2D"}
        def copy_source(request):
            destination.mkdir()
            return {"case_path": str(destination), "case_name": destination.name}
        with (patch.object(case_api, "CASES_ROOT", Path(self.temp.name)),
              patch.object(case_api, "_practice_source", return_value=descriptor),
              patch.object(case_api, "initialize_from_tutorial", side_effect=copy_source) as initialize,
              patch.object(case_api, "_case_gallery_entry", return_value={"case_path": str(destination)}),
              patch.object(case_api, "upsert_example_case") as gallery):
            response = self.client.post("/case/practice/create", json={"case_name": "new_practice"})
        self.assertEqual(200, response.status_code)
        self.assertEqual(descriptor["case_path"], initialize.call_args.args[0].source_case_path)
        self.assertEqual(learning.LESSON["id"], gallery.call_args.args[0]["lesson_id"])
        self.assertEqual([], learning.read_progress(destination).completed)
        self.assertFalse((destination / "constant/polyMesh").exists())

    def test_create_refuses_unavailable_source_before_any_copy(self):
        from fastapi import HTTPException
        with (patch.object(case_api, "_practice_source", side_effect=HTTPException(409, "version mismatch")),
              patch.object(case_api, "initialize_from_tutorial") as initialize):
            response = self.client.post("/case/practice/create", json={"case_name": "test"})
        self.assertEqual(409, response.status_code)
        initialize.assert_not_called()

    def test_short_prompts_keep_agent_constraints_in_the_saved_case_harness(self):
        for step in learning.LESSON["steps"]:
            self.assertLess(len(step["prompt"]), 120)
        context = learning.learning_prompt(self.case, "annotation")
        for text in ("boundaryRadiationProperties", "roof_Tmax", "below_roof_T", "ceilingBlockWall", "Do not add a solid region"):
            self.assertIn(text, context)
        self.assertNotIn("{{", context)
        self.assertNotIn('"run":', context)
        ordinary = Path(self.temp.name) / "ordinary"
        ordinary.mkdir()
        self.assertEqual("", learning.learning_prompt(ordinary))
        self.assertEqual("2.0.0", learning.read_progress(self.case).version)

    def test_short_annotation_gets_harness_without_mutation_and_failure_does_not_report_success(self):
        app = FastAPI()
        app.include_router(vision_api.router)
        before = (self.case / learning.PROGRESS_FILE).read_bytes()
        provider = SimpleNamespace(name="codex", default_model="test", complete=Mock(return_value=json.dumps({
            "rationale": "Preview only", "geometry_instruction": "Preview the ceilingBlockWall obstacle"})))
        payload = {"case_path": str(self.case), "image_data_url": "data:image/png;base64,eA==",
                   "user_intent": "Add a wall here, 0.5 m wide and 0.1 m thick."}
        with (TestClient(app) as client,
              patch.object(vision_api, "validate_case_path", return_value=self.case),
              patch.object(vision_api, "get_provider", return_value=provider),
              patch.object(vision_api.subprocess, "run", return_value=SimpleNamespace(returncode=1, stdout=""))):
            response = client.post("/vision/annotation-to-monitor", json=payload)
            self.assertEqual(200, response.status_code, response.text)
            self.assertIn("SAVED_CASE_LEARNING_HARNESS", provider.complete.call_args.args[1][0].content)
            self.assertIsNone(response.json().get("requested_outcome"))
            self.assertEqual([], response.json()["probes"])
            provider.complete.side_effect = RuntimeError("test provider unavailable")
            failed = client.post("/vision/annotation-to-monitor", json=payload)
            self.assertEqual(502, failed.status_code)
            self.assertIn("unavailable", failed.json()["detail"])
            self.write(learning.PROGRESS_FILE, "invalid marker")
            provider.complete.reset_mock()
            rejected = client.post("/vision/annotation-to-monitor", json=payload)
            self.assertEqual(409, rejected.status_code)
            provider.complete.assert_not_called()
        self.assertFalse((self.case / "constant/polyMesh").exists())
        self.assertEqual([], learning.LearningProgress.model_validate_json(before).completed)

    def test_planner_and_geometry_editor_receive_same_scoped_harness(self):
        app = FastAPI()
        app.include_router(chat_api.router)
        app.include_router(blockmesh_api.router)
        workflow = {"geometry": {"case_path": str(self.case), "params": {"learning_lesson": {"id": learning.LESSON["id"]}}}}
        with (TestClient(app) as client,
              patch.object(chat_api, "validate_case_path", return_value=self.case),
              patch.object(chat_api, "get_provider"),
              patch.object(chat_api, "_complete_provider", return_value=('{"actions":[],"narration":"Preview only"}', "test", None)) as complete):
            response = client.post("/copilot/plan", json={"messages": [{"role": "user", "content": "Run for 3 s."}], "workflow": workflow})
            self.assertEqual(200, response.status_code, response.text)
            self.assertIn("roof_Tmax", complete.call_args.kwargs["system"])
            self.assertIn("writeInterval 0.1", complete.call_args.kwargs["system"])
        provider = SimpleNamespace(name="codex", complete=Mock(return_value="FoamFile {}"))
        with (TestClient(app) as client,
              patch.object(blockmesh_api, "_case", return_value=self.case),
              patch.object(blockmesh_api, "inspect_case", return_value={"source_fingerprint": "a" * 64}),
              patch.object(blockmesh_api, "get_provider", return_value=provider),
              patch.object(blockmesh_api, "update_blockmesh_source", return_value={"preview_only": True}) as apply):
            response = client.post("/blockmesh/ai-edit", json={"case_path": str(self.case), "source_fingerprint": "a" * 64, "instruction": "Add a wall here."})
            self.assertEqual(200, response.status_code, response.text)
            self.assertIn("SAVED_CASE_LEARNING_HARNESS", provider.complete.call_args.args[0])
            self.assertIn("ceilingBlockWall", provider.complete.call_args.args[0])
            apply.assert_called_once()


class PracticeDiscoveryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "cases"
        self.root.mkdir()
        for module, attribute, value in (
            (case_api, "CASES_ROOT", self.root),
            (case_paths, "DEFAULT_CASES_ROOT", self.root),
            (example_cases, "REGISTRY_PATH", Path(temporary.name) / "gallery.json"),
        ):
            replacement = patch.object(module, attribute, value)
            replacement.start()
            self.addCleanup(replacement.stop)
        source = patch.object(case_api, "_practice_source", return_value={"case_path": "/configured/source"})
        self.source = source.start()
        self.addCleanup(source.stop)
        app = FastAPI()
        app.include_router(case_api.router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def practice(self, name):
        case = self.root / name
        case.mkdir()
        learning.initialize_progress(case)
        return case

    def test_discovery_survives_gallery_removal_and_case_rename(self):
        case = self.practice(case_api.PRACTICE_CASE_NAME)
        before = (case / learning.PROGRESS_FILE).read_bytes()
        entry = example_cases.upsert_example_case({"case_path": str(case), "lesson_id": learning.LESSON["id"]})
        first = self.client.get("/case/practice").json()
        self.assertEqual([{"case_path": str(case), "case_name": case.name}], first["cases"])
        self.assertEqual(case_api.PRACTICE_CASE_NAME + "_2", first["suggested_case_name"])
        example_cases.remove_example_case(entry["key"])
        self.assertEqual(first, self.client.get("/case/practice").json())
        renamed = case.with_name("my_renamed_lesson")
        case.rename(renamed)
        data = self.client.get("/case/practice").json()
        self.assertEqual([{"case_path": str(renamed), "case_name": renamed.name}], data["cases"])
        self.assertEqual(case_api.PRACTICE_CASE_NAME, data["suggested_case_name"])
        self.assertEqual(before, (renamed / learning.PROGRESS_FILE).read_bytes())

    def test_names_reserve_ordinary_directories_files_and_dangling_symlinks(self):
        base = case_api.PRACTICE_CASE_NAME
        (self.root / base).mkdir()
        (self.root / (base + "_2")).write_text("user data")
        (self.root / (base + "_3")).symlink_to(self.root / "missing")
        data = self.client.get("/case/practice").json()
        self.assertEqual([], data["cases"])
        self.assertEqual(base + "_4", data["suggested_case_name"])
        with patch.object(case_api, "initialize_from_tutorial") as copy_source:
            for name in (base, base + "_2", base + "_3"):
                response = self.client.post("/case/practice/create", json={"case_name": name})
                self.assertEqual(409, response.status_code)
                self.assertEqual("practice-name-conflict", response.json()["detail"]["stage"])
                self.assertEqual(base + "_4", response.json()["detail"]["suggested_case_name"])
                self.assertEqual(name, response.json()["detail"]["case_name"])
            copy_source.assert_not_called()
        self.source.assert_called_once()
        self.assertEqual("user data", (self.root / (base + "_2")).read_text())
        self.assertTrue((self.root / (base + "_3")).is_symlink())

    def test_existing_progress_is_not_overwritten_or_copied(self):
        case = self.practice("custom_lesson")
        before = (case / learning.PROGRESS_FILE).read_bytes()
        with patch.object(case_api, "initialize_from_tutorial") as copy_source:
            response = self.client.post("/case/practice/create", json={"case_name": case.name})
        self.assertEqual(409, response.status_code)
        copy_source.assert_not_called()
        self.source.assert_not_called()
        self.assertEqual(before, (case / learning.PROGRESS_FILE).read_bytes())

    def test_discovery_is_shallow_and_skips_invalid_markers_and_symlinks(self):
        good = self.practice("good_lesson")
        self.practice("Templates")
        self.practice(".staging")
        bad = self.practice("invalid_lesson")
        (bad / learning.PROGRESS_FILE).write_text("invalid json")
        (self.root / "alias").symlink_to(good, target_is_directory=True)
        nested = self.root / "nested"
        nested.mkdir()
        learning.initialize_progress(nested / "not_top_level")
        reader = learning.read_progress
        def guarded_read(case):
            self.assertEqual(self.root, case.parent)
            self.assertNotIn(case.name, {"Templates", ".staging", "alias"})
            return reader(case)
        with patch.object(learning, "read_progress", side_effect=guarded_read):
            response = self.client.get("/case/practice")
        self.assertEqual(200, response.status_code)
        self.assertEqual([{"case_path": str(good), "case_name": good.name}], response.json()["cases"])
        self.assertEqual("invalid json", (bad / learning.PROGRESS_FILE).read_text())

    def test_empty_or_missing_cases_root_is_read_only(self):
        self.root.rmdir()
        response = self.client.get("/case/practice")
        self.assertEqual(200, response.status_code)
        self.assertEqual([], response.json()["cases"])
        self.assertEqual(case_api.PRACTICE_CASE_NAME, response.json()["suggested_case_name"])
        self.assertFalse(self.root.exists())
        self.assertFalse(example_cases.REGISTRY_PATH.exists())

    def test_missing_runtime_does_not_hide_saved_practices(self):
        from fastapi import HTTPException
        case = self.practice("saved_lesson")
        self.source.side_effect = HTTPException(409, "runtime unavailable")
        data = self.client.get("/case/practice").json()
        self.assertEqual([{"case_path": str(case), "case_name": case.name}], data["cases"])
        self.assertFalse(data["source_available"])
        self.assertEqual("runtime unavailable", data["issue"])

    def test_invalid_names_are_rejected_before_source_access(self):
        for name, code in (("../escape", 400), ("/absolute", 400), ("", 422), ("a" * 81, 422)):
            response = self.client.post("/case/practice/create", json={"case_name": name})
            self.assertEqual(code, response.status_code)
        self.source.assert_not_called()
        self.assertEqual([], list(self.root.iterdir()))


if __name__ == "__main__":
    unittest.main()
