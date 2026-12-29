"""Offline contracts for shared dictionary writes and cooperative Case access."""
from __future__ import annotations

import ast
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from api import solver
from core import case_access, case_fields, case_paths, jobs, plugin_workspace, solver_field_catalog, solver_sources
from core.plugin_case_seed import create_mesh_smoke


class SolverSourceTests(unittest.TestCase):
    def test_literal_uniform_value_edit_uses_a_revision_bound_preview(self):
        (self.case / "constant/polyMesh").mkdir(parents=True)
        (self.case / "constant/polyMesh/boundary").write_text(
            "1\n(\ninlet\n{\n type patch;\n nFaces 1;\n startFace 0;\n}\n)\n")
        target = self.case / "0/U"
        target.parent.mkdir()
        original = """FoamFile { class volVectorField; object U; format ascii; }
dimensions [0 1 -1 0 0 0 0];
internalField uniform (3 0 0);
boundaryField
{
    inlet { type fixedValue; value uniform (3 0 0); }
}
"""
        target.write_text(original)
        scope = {"case_path": str(self.case), "context": "bc:inlet", "inspect_patch": True}
        catalog = self.client.post("/solver/source/fields", json=scope).json()
        row = next(item for item in catalog['fields'] if item['field'] == 'U')
        self.assertIn('3 0 0',row['internal_field'])
        request = {"case_path":str(self.case), "patch":"inlet", "time_name":"0", "relative_path":"0/U",
                   "expected_revision":catalog["input_revision"],"source_revision":row["source_revision"],
                   "new_type":"fixedValue","values":{"value":"(4, 0, 0)"}}
        route = "/solver/source/fields/change"
        for text in ['(1,2 3)', '(3,0,)', '(4 0 1e999)', '(4,0,0); something']:
            self.assertEqual(422,self.client.post(route,json={**request,"values":{"value":text}}).status_code)
        preview = self.client.post(route,json=request)
        self.assertEqual(preview.status_code,200,preview.text)
        self.assertIn('uniform (4 0 0)',preview.json()['after'])
        self.assertEqual(target.read_text(),original)
        request.update(preview_id=preview.json()['preview_id'])
        self.assertEqual(self.client.post(route,json={**request,"values":{"value":"(5 0 0)"}}).status_code,409)
        self.assertEqual(self.client.post(route,json=request).status_code,200)
        self.assertIn('uniform (4 0 0)',target.read_text())
        self.assertIn('internalField uniform (3 0 0);',target.read_text())

    def test_solver_request_accepts_execution_metadata_with_local_defaults(self):
        request = solver.SolverRequest(case_path="/tmp/case")
        self.assertEqual(request.execution_target, "local")
        self.assertEqual(request.n_procs, 1)
        self.assertFalse(request.double_precision)
        configured = solver.SolverRequest(
            case_path="/tmp/case", execution_target="hpc",
            working_directory="/scratch/case", n_procs=32,
            double_precision=True,
        )
        self.assertEqual(configured.execution_target, "hpc")
        self.assertEqual(configured.working_directory, "/scratch/case")
        self.assertTrue(configured.double_precision)

    def test_boundary_field_catalog_reports_patch_metadata_and_missing_fields(self):
        (self.case / "0").mkdir()
        (self.case / "constant/polyMesh").mkdir(parents=True)
        (self.case / "constant/polyMesh/boundary").write_text("""2
(
    inlet
    {
        type patch;
        nFaces 1;
        startFace 0;
    }
    walls
    {
        type wall;
        nFaces 1;
        startFace 1;
    }
)
""")
        field = """FoamFile
{{
    class volScalarField;
    object {name};
}}
dimensions [0 0 0 0 0 0 0];
internalField uniform 0;
boundaryField
{{
    inlet
    {{
        type {patch_type};
    }}
}}
"""
        (self.case / "0/omega").write_text(field.format(name="omega", patch_type="fixedValue"))
        (self.case / "0/k").write_text(field.format(name="k", patch_type="zeroGradient"))
        response = self.client.post("/solver/source/fields", json={
            "case_path": str(self.case), "context": "bc_inlet",
        })
        self.assertEqual(response.status_code, 200, response.text)
        rows = {row["field"]: row for row in response.json()["fields"]}
        self.assertEqual(rows["omega"]["status"], "present")
        self.assertEqual(rows["omega"]["patch_type"], "fixedValue")
        self.assertEqual(rows["omega"]["field_class"], "volScalarField")
        self.assertEqual(rows["k"]["summary"], "zeroGradient")
        self.assertNotIn("epsilon", rows)
        self.assertNotIn("nuTilda", rows)

        colon_context = self.client.post("/solver/source/fields", json={
            "case_path": str(self.case), "context": "bc:inlet",
        })
        self.assertEqual(colon_context.status_code, 200, colon_context.text)
        colon_rows = {row["field"]: row for row in colon_context.json()["fields"]}
        self.assertEqual(colon_rows["omega"]["status"], "present")
        self.assertEqual(colon_rows["omega"]["patch_type"], "fixedValue")

        catalog = self.client.post("/solver/source/catalog", json={
            "case_path": str(self.case), "context": "bc:inlet",
        })
        self.assertEqual(catalog.status_code, 200, catalog.text)
        self.assertTrue(all(not row["description"] for row in catalog.json()["files"]
                            if row["relative_path"].startswith("0/")))

        rows = {row["field"]: row for row in solver_field_catalog.boundary_field_catalog(self.case, "inlet")}
        self.assertEqual(rows["omega"]["status"], "present")
        self.assertEqual(rows["omega"]["patch_type"], "fixedValue")

    def test_boundary_type_preview_and_exact_save(self):
        (self.case / "0").mkdir()
        mesh = self.case / "constant/polyMesh"
        mesh.mkdir(parents=True)
        mesh_body = "2 ( interface { type patch; nFaces 3; startFace 0; } front { type empty; nFaces 6; startFace 3; } )"
        (mesh / "boundary").write_text(mesh_body)
        self.path.write_text("application solids4Foam;\n")
        field = self.case / "0/D"
        original = """FoamFile { format ascii; class volVectorField; object D; }
dimensions [0 1 0 0 0 0 0];
internalField uniform (0 0 0);
boundaryField
{
    interface
    {
        type solidTraction;
        traction uniform (0 0 0);
        pressure uniform 100;
        value uniform (0 0 0);
    }
    front { type empty; }
}
"""
        field.write_text(original)
        scope = {"case_path": str(self.case), "inspect_patch": True}
        other = "FoamFile { format ascii; class pointVectorField; object pointD; }\n"
        (self.case / "0/pointD").write_text(other)
        inspect_route = "/solver/source/fields"
        with patch.object(case_fields, 'dictionary_evidence', wraps=case_fields.dictionary_evidence) as parser:
            resp = self.client.post(inspect_route, json={**scope, "context": "bc:interface"})
        self.assertEqual(sum(call.args[0] == original for call in parser.call_args_list), 1)
        self.assertEqual(sum(call.args[0] == other for call in parser.call_args_list), 1)
        self.assertEqual(resp.status_code, 200, resp.text)
        catalog = resp.json()
        current = catalog["fields"][0]
        self.assertEqual(current["selector_kind"], "explicit")
        self.assertEqual(current["entries"][2], {"key": "pressure", "value": "uniform 100"})
        self.assertIn("traction uniform (0 0 0);", current["raw_block"])
        self.assertEqual(catalog["patches"][0]["mesh_face_count"], 3)
        self.assertIn("fixedDisplacement", [option["type"] for option in current["type_choices"]])
        front = self.client.post("/solver/source/fields", json={**scope, "context": "bc:front"}).json()["fields"][0]
        self.assertEqual(front["patch_type"], "empty")
        self.assertFalse(front["type_choices"])
        request = {
            "case_path": str(self.case), "patch": "interface", "time_name": "0", "relative_path": "0/D",
            "expected_revision": catalog["input_revision"], "source_revision": current["source_revision"],
            "new_type": "fixedDisplacement", "values": {"value": "(0 0 -0.001)"},
        }
        route = "/solver/source/fields/change"
        invalid = self.client.post(route, json={**request, "values": {"value": "(0 0 1e999)"}})
        self.assertEqual(invalid.status_code, 422)
        with patch.object(case_fields, 'dictionary_evidence', wraps=case_fields.dictionary_evidence) as parser:
            preview = self.client.post(route, json=request)
        self.assertEqual(sum(call.args[0] == original for call in parser.call_args_list), 1)
        self.assertFalse(any(call.args[0] == other for call in parser.call_args_list))
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(field.read_text(), original)
        proposed = preview.json()
        self.assertEqual(proposed["status"], "preview")
        self.assertIn("fixedDisplacement", proposed["after"])
        wrong_preview = self.client.post(route, json={**request, "preview_id": "0" * 64})
        self.assertEqual(wrong_preview.status_code, 409)
        confirm = {**request, "preview_id": proposed["preview_id"]}
        saved = self.client.post(route, json=confirm)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertNotEqual(saved.json()["input_revision"], catalog["input_revision"])
        self.assertEqual(field.read_text(), original.replace(proposed["before"], proposed["after"]))
        self.assertEqual((mesh / "boundary").read_text(), mesh_body)
        from core.input_changes import observe_inputs
        history = observe_inputs(self.case)
        self.assertEqual(history['events'][0]['files'][0]['origin'], 'workbench')
        self.assertIn('fixedDisplacement', history['events'][0]['files'][0]['diff'])
        self.assertEqual(self.client.post(route, json=confirm).status_code, 409)

    def test_boundary_catalog_shared_regional_selectors_and_nested_block(self):
        mesh = self.case / "constant/solid/polyMesh"
        mesh.mkdir(parents=True)
        (mesh / "boundary").write_text(
            "3 ( inlet { type patch; nFaces 3; inGroups 1(walls); } side { type wall; inGroups 2(walls other); } tip { type wall; } )"
        )
        zero = self.case / "0/solid"
        zero.mkdir(parents=True)
        (zero / "T").write_text("""FoamFile { format ascii; class volScalarField; object T; }
dimensions [0 0 0 1 0 0 0];
boundaryField {
    inlet { type fixedValue; value uniform 300; }
    walls { type zeroGradient; }
    other { type fixedGradient; coeffs { low 1; } gradient uniform 0; }
    ".*" { type zeroGradient; }
}
""")
        scope = {"case_path": str(self.case), "inspect_patch": True, "region": "solid"}
        def catalog(name):
            res = self.client.post("/solver/source/fields", json={**scope, "context": "bc:" + name})
            self.assertEqual(res.status_code, 200, res.text)
            self.assertIn("solid", res.json()["regions"])
            return res.json()["fields"][0]
        self.assertEqual(catalog("inlet")["selector_kind"], "explicit")
        side = catalog("side")
        self.assertEqual(side["relative_path"], "0/solid/T")
        self.assertEqual(side["selector"], "other")
        self.assertIn({"key": "coeffs/low", "value": "1"}, side["entries"])
        self.assertFalse(side["type_choices"])
        self.assertEqual(catalog("tip")["selector_kind"], "pattern")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.case = self.root / "case"
        create_mesh_smoke(self.case)
        self.path = self.case / "system/controlDict"
        self.original = self.path.read_text()
        for guard in (
            patch.dict(os.environ, {"PREPFOAM_PLUGIN_DB": str(self.root / "state.sqlite3")}),
            patch.object(case_paths, "DEFAULT_CASES_ROOT", self.root),
            patch.object(jobs, "_REGISTRY", jobs.JobRegistry(self.root / "jobs.sqlite3")),
            patch.object(solver_sources, "solver_profile_for_case", return_value=object()),
            patch.object(solver_sources, "shell_prefix", return_value=":;"),
        ):
            guard.start()
            self.addCleanup(guard.stop)
        app = FastAPI()
        app.include_router(solver.router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def write_request(self, **values):
        return {
            "case_path": str(self.case), "name": "controlDict",
            "revision": solver_sources.source_revision(self.original),
            "content": solver_sources.apply_source_properties("controlDict", self.original, {"end_time": 3}),
            **values,
        }

    def test_physics_model_catalog_is_backend_owned_and_file_mapped(self):
        response = self.client.get("/solver/physics-models")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["schemaVersion"], 2)
        models = {item["modelId"]: item for item in response.json()["models"]}
        self.assertEqual(models["turbulence.kOmegaSST"]["label"], "k-ω SST turbulence")
        self.assertIn("0/omega", {ref["path"] for ref in models["turbulence.kOmegaSST"]["fileRefs"]})

    def test_run_rejects_normalized_solver_application_mismatch_before_scheduling(self):
        (self.case / "constant/polyMesh").mkdir(parents=True, exist_ok=True)
        (self.case / "constant/polyMesh/points").write_text("/* smoke mesh */\n")
        response = self.client.post("/solver/prepare", json={
            "case_path": str(self.case),
            "solver_profile": "openfoam-firefoam-v2206",
            "bootstrap_template": False,
            "control_dict": {"application": "fireFoam"},
            "normalized_context": {
                "solver": {"application": "simpleFoam", "profile": "simpleFoam-v2206"},
                "physics": {"enabledModels": ["transport.newtonian"]},
                "resolvedPhysicsContext": {"schemaVersion": 2, "effectiveModels": ["transport.newtonian"]},
            },
        })
        self.assertEqual(response.status_code, 409, response.text)
        self.assertNotIn("job_id", response.json())

    def validator(self):
        return patch.object(solver_sources.subprocess, "run",
                            return_value=subprocess.CompletedProcess([], 0, "", ""))

    def assert_no_candidate(self):
        self.assertEqual([], list(self.path.parent.glob("*.visioncfd-validate")))

    def test_web_and_plugin_use_identical_validated_writer(self):
        with self.validator() as run:
            web = self.client.post("/solver/source/write", json=self.write_request())
            self.assertEqual(web.status_code, 200, web.text)
            first_bytes = self.path.read_bytes()
            self.path.write_text(self.original)
            plugin = plugin_workspace.apply_control(
                self.case, {"field": "end_time", "value": 3},
            )
        self.assertEqual(self.path.read_bytes(), first_bytes)
        self.assertEqual(plugin, {k: web.json()[k] for k in ("properties", "warnings")})
        self.assertEqual(run.call_count, 2)
        self.assertEqual(web.json()["saved_revision"], case_access.revision(self.case))
        command = run.call_args.args[0]
        self.assertEqual(command[:2], ["bash", "-c"])
        self.assertIn("foamDictionary -disableFunctionEntries", command[2])
        self.assertEqual(run.call_args.kwargs["timeout"], 20)
        self.assert_no_candidate()

    def test_prepared_properties_route_does_not_bootstrap_existing_sources(self):
        request = {"case_path": str(self.case), "name": "controlDict",
                   "properties": {"end_time": 3}, "expected_revision": case_access.revision(self.case)}
        with self.validator(), patch.object(solver, "_ensure_solver_sources") as bootstrap:
            response = self.client.post("/solver/source/properties", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        bootstrap.assert_not_called()
        self.assertEqual(response.json()["properties"]["end_time"], 3)
        self.assertEqual(response.json()["saved_revision"], case_access.revision(self.case))

    def test_stale_file_and_case_revisions_reject_before_validation(self):
        with self.validator() as validator, patch.object(solver, "_ensure_solver_sources") as bootstrap:
            file_response = self.client.post("/solver/source/write",
                                             json=self.write_request(revision="stale"))
            case_response = self.client.post("/solver/source/properties", json={
                "case_path": str(self.case), "name": "controlDict",
                "properties": {"end_time": 4}, "expected_revision": "stale",
            })
        self.assertEqual(file_response.status_code, 409)
        self.assertEqual(case_response.status_code, 409)
        self.assertEqual(case_response.json()["detail"]["code"], "revision_conflict")
        validator.assert_not_called()
        bootstrap.assert_not_called()
        self.assertEqual(self.path.read_text(), self.original)

    def test_busy_case_rejects_before_validation(self):
        job = jobs.new(str(self.case), str(self.root / "log"), kind="test-only")
        with self.validator() as validator:
            response = self.client.post("/solver/source/write", json=self.write_request())
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"]["job_id"], job.id)
        validator.assert_not_called()
        self.assertEqual(self.path.read_text(), self.original)

    def test_syntax_failure_and_timeout_leave_original_and_clean_candidate(self):
        for outcome in (
            subprocess.CompletedProcess([], 1, "", "synthetic syntax rejection"),
            subprocess.TimeoutExpired("foamDictionary", 20),
        ):
            with self.subTest(outcome=type(outcome).__name__):
                kwargs = {"side_effect": outcome} if isinstance(outcome, Exception) else {"return_value": outcome}
                with patch.object(solver_sources.subprocess, "run", **kwargs):
                    if isinstance(outcome, Exception):
                        with self.assertRaises(subprocess.TimeoutExpired):
                            solver_sources.write_source(solver_sources.SourceWriteRequest(**self.write_request()))
                    else:
                        response = self.client.post("/solver/source/write", json=self.write_request())
                        self.assertEqual(response.status_code, 422)
                        self.assertEqual(response.json()["detail"]["stage"], "foam_dictionary_syntax")
                self.assertEqual(self.path.read_text(), self.original)
                self.assert_no_candidate()

    def test_external_save_during_validation_is_not_overwritten(self):
        external = self.original + "\nexternalEditorValue 1;\n"

        def save_externally(*args, **kwargs):
            self.path.write_text(external)
            return subprocess.CompletedProcess([], 0, "", "")

        with patch.object(solver_sources.subprocess, "run", side_effect=save_externally):
            response = self.client.post("/solver/source/write", json=self.write_request())
        self.assertEqual(409, response.status_code)
        self.assertEqual(external, self.path.read_text())
        self.assert_no_candidate()

    def test_related_source_edit_uses_same_external_save_guard(self):
        external = self.original + "\nexternalEditorValue 2;\n"

        def save_externally(*args, **kwargs):
            self.path.write_text(external)
            return subprocess.CompletedProcess([], 0, "", "")

        with patch.object(solver_sources.subprocess, "run", side_effect=save_externally):
            response = self.client.post("/solver/source/file/write", json={
                "case_path": str(self.case), "context": "solver_controlDict",
                "relative_path": "system/controlDict", "revision": solver_sources.source_revision(self.original),
                "content": self.write_request()["content"],
            })
        self.assertEqual(409, response.status_code, response.text)
        self.assertEqual(external, self.path.read_text())
        self.assert_no_candidate()

    def test_empty_patch_guard_precedes_external_validation(self):
        with patch.object(solver_sources, "validate_empty_patch_fields", return_value=["frontAndBack"]), self.validator() as validator:
            response = self.client.post("/solver/source/write", json=self.write_request())
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"]["stage"], "two_dimensional_empty_patch")
        validator.assert_not_called()
        self.assertEqual(self.path.read_text(), self.original)
        self.assert_no_candidate()

    def test_blockmesh_edit_retains_explicit_stale_marker(self):
        path = self.case / "system/blockMeshDict"
        content = path.read_text()
        with self.validator(), patch.object(solver_sources, "mark_source_stale") as stale:
            response = solver_sources.validated_source_write(path, path.name, content, case=self.case)
        stale.assert_called_once_with(self.case)
        self.assertTrue(any("stale" in warning for warning in response.warnings))

    def test_unknown_dictionary_fields_and_explicit_zero_are_preserved(self):
        text = self.original + "\ncustomSwitch user_value;\n"
        updated = solver_sources.apply_source_properties("controlDict", text, {"start_time": 0})
        values, _ = solver_sources.source_properties("controlDict", updated)
        self.assertEqual(values["start_time"], 0)
        self.assertIn("customSwitch user_value;", updated)
        self.assertEqual(solver_sources.apply_source_properties("controlDict", text, {}), text)

    def test_nested_lock_and_database_preserve_reentrancy(self):
        with case_access.case_lock(self.case):
            with case_access.case_lock(self.case), plugin_workspace.db() as db:
                plugin_workspace.put(db, "test", "nested", {"ok": True})
        with plugin_workspace.db() as db:
            self.assertEqual(plugin_workspace.get(db, "test", "nested"), {"ok": True})

    def test_shared_lock_serializes_competing_revisions(self):
        initial = case_access.revision(self.case)
        barrier = threading.Barrier(2)

        def change(value):
            barrier.wait(timeout=5)
            try:
                with case_access.case_lock(self.case):
                    case_access.check_revision(self.case, initial)
                    plugin_workspace.apply_control(self.case, {"field": "end_time", "value": value})
                return "applied"
            except HTTPException as exc:
                return exc.detail["code"]

        with self.validator(), ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(change, value) for value in (3, 4)]
            self.assertCountEqual([f.result(timeout=10) for f in futures], ["applied", "revision_conflict"])

    def test_lock_keeps_cross_process_location_and_releases_after_error(self):
        path = self.root / "case-locks" / hashlib.sha256(str(self.case).encode()).hexdigest()
        script = (
            "import fcntl,sys\n"
            "with open(sys.argv[1], 'a') as f:\n"
            " try: fcntl.flock(f, fcntl.LOCK_EX|fcntl.LOCK_NB)\n"
            " except BlockingIOError: sys.exit(7)\n"
        )
        with self.assertRaisesRegex(RuntimeError, "test"):
            with case_access.case_lock(self.case):
                result = subprocess.run([sys.executable, "-B", "-c", script, str(path)], timeout=5)
                self.assertEqual(result.returncode, 7)
                raise RuntimeError("test")
        result = subprocess.run([sys.executable, "-B", "-c", script, str(path)], timeout=5)
        self.assertEqual(result.returncode, 0)


class SharedServiceImportTests(unittest.TestCase):
    def test_imports_do_not_load_http_routes_or_plugin_authorization(self):
        code = (
            "import sys\n"
            "from core import solver_sources, case_access\n"
            "assert not any(k == 'api' or k.startswith('api.') for k in sys.modules)\n"
            "assert 'core.plugin_workspace' not in sys.modules\n"
        )
        result = subprocess.run([sys.executable, "-B", "-c", code],
                                cwd=ROOT / "backend", capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in ("solver_sources", "case_access", "plugin_workspace"):
            tree = ast.parse((ROOT / "backend/core" / f"{name}.py").read_text())
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    self.assertFalse((node.module or "").startswith("api."), name)


if __name__ == "__main__":
    unittest.main()
