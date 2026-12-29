"""Geometry Studio session, revision and mesh-isolation contracts."""
from __future__ import annotations

import json
import copy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.geometry_studio import router
from core import case_paths
from core.geometry_workbench import workflow_patch
from core.geometry_studio import GeometryDocument, GeometryRevisionManifest, ModelSpec, Operation, OperationGraph


class GeometryStudioTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.case = self.root / "studio_case"
        (self.case / "constant").mkdir(parents=True)
        (self.case / "system").mkdir()
        (self.case / "system/controlDict").write_text("application simpleFoam;\n")
        self.root_patch = patch.object(case_paths, "DEFAULT_CASES_ROOT", self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        app = FastAPI()
        app.include_router(router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_blank_engineering_draft_opens_without_generating_solver_inputs(self):
        from core.geometry_studio import active
        (self.case / 'system/controlDict').unlink()
        (self.case / 'constant').rmdir()
        (self.case / '.prepfoam_configuration.json').write_text('{}')
        (self.case / '.viscfd_metadata.json').write_text('{}')
        opened = self.client.post('/geometry-studio/sessions/open', json={
            'case_path': str(self.case), 'case_id': 'blank-draft', 'adapter': 'build123d'})
        self.assertEqual(opened.status_code, 200, opened.text)
        common = {'case_path': str(self.case), 'session_id': opened.json()['session_id'], 'version': opened.json()['version']}
        built = self.client.post('/geometry-studio/sessions/operation', json={
            **common, 'operation': {'type': 'box', 'id': 'draft_body'}})
        self.assertEqual(built.status_code, 200, built.text)
        common['version'] = built.json()['version']
        committed = self.client.post('/geometry-studio/sessions/commit', json={**common, 'confirm': True})
        self.assertEqual(committed.status_code, 200, committed.text)
        adopted = self.client.post('/geometry-studio/revisions/import', json={
            'case_path': str(self.case), 'revision': committed.json()['revision'], 'confirm': True})
        self.assertEqual(adopted.status_code, 200, adopted.text)
        self.assertEqual(active(self.case)['revision'], committed.json()['revision'])
        self.assertEqual(self.client.get('/geometry-studio/mesh/status', params={'case_path': str(self.case)}).status_code, 200)
        self.assertFalse((self.case / 'system/controlDict').exists())
        self.assertFalse((self.case / 'constant/polyMesh').exists())
        (self.case / '.viscfd_metadata.json').unlink()
        refused = self.client.post('/geometry-studio/sessions/open', json={
            'case_path': str(self.case), 'case_id': 'unmanaged-folder', 'adapter': 'build123d'})
        self.assertEqual(refused.status_code, 400)

    def test_revision_commit_import_marks_mesh_stale_without_writing_polymesh(self):
        opened = self.client.post("/geometry-studio/sessions/open", json={
            "case_path": str(self.case), "case_id": "studio-case", "adapter": "build123d", "revision_id": None,
        })
        self.assertEqual(opened.status_code, 200, opened.text)
        session = opened.json()
        common = {"case_path": str(self.case), "session_id": session["session_id"], "version": session["version"]}

        loaded = self.client.post("/geometry-studio/sessions/load", json={**common, "example": "cylinder-wind-tunnel"})
        self.assertEqual(loaded.status_code, 200, loaded.text)
        common["version"] = loaded.json()["version"]
        parameter_spec = loaded.json()["spec"]
        next(item for item in parameter_spec["operations"] if item["id"] == "cylinder")["radius"] = 0.8
        updated = self.client.post("/geometry-studio/sessions/settings", json={**common, "spec": parameter_spec})
        self.assertEqual(updated.status_code, 200, updated.text)
        common["version"] = updated.json()["version"]
        cached = self.client.post("/geometry-studio/sessions/settings", json={**common, "spec": parameter_spec})
        self.assertEqual(cached.status_code, 200, cached.text)
        self.assertEqual(cached.json()["compute"]["stage"], "cached")
        common["version"] = cached.json()["version"]
        validation = self.client.post("/geometry-studio/sessions/validate", json=common)
        self.assertEqual(validation.json()["status"], "passed", validation.text)

        committed = self.client.post("/geometry-studio/sessions/commit", json={**common, "confirm": True})
        self.assertEqual(committed.status_code, 200, committed.text)
        manifest = committed.json()
        self.assertEqual(manifest["revision"], "r000001")
        self.assertTrue(manifest["parameters"])
        self.assertIn("cylinder.radius", {item["name"] for item in manifest["parameters"]})
        self.assertTrue(manifest["groups"])
        self.assertEqual(manifest["groups"][0]["role"], "wall")
        self.assertIn("surface_area", manifest["validation_report"])
        self.assertEqual(manifest["validation_report"]["meshability"], "requires-native-mesh-check")
        self.assertIn("mesh", manifest["impact"])
        revision_dir = self.case / "geometry" / "revisions" / manifest["revision"]
        self.assertTrue((revision_dir / "manifest.json").is_file())
        self.assertTrue((revision_dir / "surface.stl").is_file())
        self.assertTrue((revision_dir / "patch-map.json").is_file())
        self.assertEqual(json.loads((revision_dir / "manifest.json").read_text())["geometry_hash"], manifest["geometry_hash"])

        imported = self.client.post("/geometry-studio/revisions/import", json={
            "case_path": str(self.case), "revision": manifest["revision"], "expected_revision": None, "confirm": True,
        })
        self.assertEqual(imported.status_code, 200, imported.text)
        self.assertTrue(imported.json()["mesh_stale"])
        self.assertFalse((self.case / "constant" / "polyMesh").exists())
        self.assertEqual(json.loads((self.case / "geometry" / "active.json").read_text())["revision"], "r000001")
        (self.case / ".prepfoam").mkdir()
        (self.case / ".prepfoam" / "design-study.json").write_text(json.dumps({
            "schema_version": 1,
            "design_variables": [
                {"name": "geometry.tolerance", "min": 0.01, "max": 0.1, "step": 0.01},
                {"name": "cylinder.radius", "min": 0.5, "max": 1.0, "step": 0.1},
            ],
        }))
        parameters = workflow_patch(self.case)["geometry"]["params"]["geometry_parameters"]
        names = {item["name"] for item in parameters}
        self.assertIn("geometry.tolerance", names)
        self.assertIn("cylinder.radius", names)
        self.assertTrue(all(item["source"] == "geometry-studio" for item in parameters))
        self.assertTrue(workflow_patch(self.case)["geometry"]["params"]["geometry_groups"])
        (self.case / ".prepfoam" / "design-study.json").unlink()
        projection = workflow_patch(self.case)["geometry"]["params"]
        self.assertEqual(projection["geometry_parameters"], [])
        self.assertTrue(all(module["entity_id"] != "studio_surface" for module in projection["modules"]))
        self.assertTrue(all(module["face_layout"] == "contiguous-triangles" for module in projection["modules"]))
        self.assertEqual({face["face_id"] for module in projection["modules"] for face in module["faces"]},
                         {face["id"] for face in updated.json()["preview"]["faces"]})

    def test_document_operation_graph_and_manifest_contracts_are_typed(self):
        document = GeometryDocument()
        operation = Operation(type="box", id="box_1")
        graph = OperationGraph(operations=[operation])
        self.assertEqual(document.schema_version, 2)
        self.assertEqual(graph.operation_ids, ["box_1"])
        manifest = GeometryRevisionManifest(
            revision="r000001",
            adapter="build123d",
            source_format="build123d",
            geometry_hash="a" * 64,
            artifact_hashes={"model.glb": "b" * 64},
            units="m",
            solid_count=1,
            face_count=6,
            watertight=True,
            validation_report={"status": "passed"},
        )
        self.assertEqual(manifest.revision, "r000001")

    def test_native_source_fillet_dimensions_commit_and_reopen(self):
        from core.geometry_studio import GeometrySession, open_session, import_revision
        opened = open_session(self.case, 'source-case', 'build123d', None)
        studio = GeometrySession(self.case, opened['session_id'])
        spec = dict(studio.spec, units='mm', tolerance=.5)
        studio.apply(studio.settings_spec(ModelSpec.model_validate(spec)), 'Document units')
        code = '''from build123d import *
with BuildPart() as bracket:
    Box(params["length"], 20, 30)
    fillet(bracket.edges().filter_by(Axis.Z), radius=params["rounding"])
result = {"bracket": bracket.part}
'''
        parameters = {'length': {'value': .01, 'unit': 'm'}, 'rounding': {'value': 1, 'unit': 'mm'}}
        first = studio.apply_source(code, parameters)
        self.assertEqual(first['source_text'], code)
        self.assertEqual(first['preview']['bodies'][0]['id'], 'bracket')
        volume = first['validation']['volume']
        spec = copy.deepcopy(first['spec']); spec['source']['parameters']['length']['value'] = .02
        second = studio.apply(studio.settings_spec(ModelSpec.model_validate(spec)), 'Length')
        self.assertAlmostEqual(second['validation']['volume'] - volume, 6000, places=7)
        manifest = studio.commit()
        import_revision(self.case, manifest['revision'], None)
        reopened = open_session(self.case, 'source-case', 'build123d', manifest['revision'])
        self.assertEqual(reopened['source_text'], code)
        self.assertEqual(reopened['spec']['source']['parameters']['length']['value'], .02)
        self.assertFalse((self.case / 'constant/polyMesh').exists())

    def test_native_source_example_and_legacy_brep_copy_do_not_adopt_or_rewrite_old_files(self):
        from core.geometry_studio import GeometrySession
        opened = self.client.post('/geometry-studio/sessions/open', json={
            'case_path': str(self.case), 'case_id': 'source-example', 'adapter': 'build123d'}).json()
        common = {'case_path': str(self.case), 'session_id': opened['session_id'], 'version': opened['version']}
        loaded = self.client.post('/geometry-studio/sessions/load', json={**common, 'example': 'filleted-bracket'})
        self.assertEqual(loaded.status_code, 200, loaded.text)
        self.assertEqual(loaded.json()['validation']['status'], 'passed')
        before_volume = loaded.json()['validation']['volume']
        spec = loaded.json()['spec']; spec['source']['parameters']['length']['value'] = 60
        changed = self.client.post('/geometry-studio/sessions/settings', json={
            **common, 'version': loaded.json()['version'], 'spec': spec})
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertAlmostEqual(changed.json()['validation']['volume'] - before_volume, 2000, places=5)
        session = GeometrySession(self.case, opened['session_id'])
        source = self.case / '.prepfoam/freecad/revisions/rlegacy/exports/model.brep'
        source.parent.mkdir(parents=True)
        source.write_bytes((session.draft / 'model.brep').read_bytes())
        before = source.read_bytes()
        (self.case / '.prepfoam/freecad/revision-state.json').write_text(json.dumps({'current_revision_id': 'rlegacy'}))
        fresh = self.client.post('/geometry-studio/sessions/open', json={
            'case_path': str(self.case), 'case_id': 'legacy-copy', 'adapter': 'build123d'}).json()
        item = self.client.get('/geometry-studio/legacy-sources', params={'case_path': str(self.case)}).json()['sources'][0]
        copied = self.client.post('/geometry-studio/sessions/migrate', json={
            'case_path': str(self.case), 'session_id': fresh['session_id'], 'version': fresh['version'],
            'sources': [{'id': item['id'], 'sha256': item['sha256']}], 'confirm': True})
        self.assertEqual(copied.status_code, 200, copied.text)
        self.assertEqual(copied.json()['validation']['status'], 'passed')
        bounds = copied.json()['preview']['bodies'][0]['bounds']
        self.assertAlmostEqual(bounds['max'][0] - bounds['min'][0], .06, places=6)
        self.assertEqual(source.read_bytes(), before)
        self.assertFalse((self.case / 'geometry/active.json').exists())

    def test_build123d_source_asset_contract_requires_a_format_pair(self):
        with self.assertRaises(ValueError):
            ModelSpec(source_asset="source.step")
        with self.assertRaises(ValueError):
            ModelSpec(source_format="step")
        spec = ModelSpec(source_format="step", source_asset="source.step")
        self.assertEqual(spec.schema_version, 2)
        self.assertEqual(spec.assets[0].format, "step")
        self.assertEqual(spec.assets[0].file, "source.step")
        self.assertNotIn("source_asset", spec.model_dump())

    def test_import_mesh_with_degenerate_face_reports_validation_without_nan_crash(self):
        opened = self.client.post("/geometry-studio/sessions/open", json={
            "case_path": str(self.case), "case_id": "studio-case", "adapter": "build123d", "revision_id": None,
        })
        self.assertEqual(opened.status_code, 200, opened.text)
        session = opened.json()
        triangle = b"""solid test
 facet normal 0 0 1
  outer loop
   vertex 0 0 0
   vertex 1 0 0
   vertex 0 1 0
  endloop
 endfacet
endsolid test
"""
        response = self.client.post(
            "/geometry-studio/sessions/import",
            data={"case_path": str(self.case), "session_id": session["session_id"], "version": str(session["version"])},
            files={"file": ("triangle.stl", triangle, "model/stl")},
        )
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertGreater(payload['preview']['triangle_count'], 0)
        self.assertNotIn('triangles', payload['preview'])
        self.assertNotIn('points', payload['preview'])
        self.assertNotIn('document', payload)
        self.assertNotIn('operation_graph', payload)
        self.assertEqual(payload["validation"]["status"], "failed")
        self.assertEqual(payload["validation"]["volume"], 0.0)
        self.assertTrue(all(abs(float(value)) < 1e6 for value in payload["validation"]["centroid"]))
        self.assertTrue((self.case / "geometry" / "sessions" / session["session_id"] / "assets").exists())
        self.assertEqual(payload['commit_scope'], 'inspection')
        common = {'case_path': str(self.case), 'session_id': session['session_id'], 'version': payload['version']}
        committed = self.client.post('/geometry-studio/sessions/commit', json={**common, 'confirm': True})
        self.assertEqual(committed.status_code, 200, committed.text)
        manifest = committed.json()
        self.assertEqual(manifest['commit_scope'], 'inspection')
        self.assertEqual(manifest['validation_report']['status'], 'failed')
        self.assertFalse(manifest['watertight'])
        adopted = self.client.post('/geometry-studio/revisions/import', json={
            'case_path': str(self.case), 'revision': manifest['revision'], 'confirm': True})
        self.assertEqual(adopted.status_code, 200, adopted.text)
        from core.geometry_mesh import MeshPlan, inspect_plan
        from fastapi import HTTPException
        plan = MeshPlan(revision=manifest['revision'], bodies=[payload['preview']['bodies'][0]['id']],
                        domain_min=[-2,-2,-2], domain_max=[4,4,4], location=[-1,-1,-1])
        with self.assertRaises(HTTPException) as refused:
            inspect_plan(self.case, plan)
        self.assertEqual(refused.exception.status_code, 422)
        self.assertIn('Surface checks', str(refused.exception.detail))
        self.assertFalse((self.case / 'constant/polyMesh').exists())
        self.assertEqual((self.case / 'system/controlDict').read_text(), 'application simpleFoam;\n')

    def test_inspection_commit_cannot_admit_invalid_cad_empty_or_degenerate_geometry(self):
        from core.geometry_studio import geometry_commit_scope
        valid = {'status': 'failed', 'empty': False, 'invalid_faces': 0,
                 'errors': ['Export surface is not watertight']}
        for validation, bodies in [
            (valid, [{'source_kind': 'cad'}]), (valid, []),
            ({**valid, 'empty': True}, [{'source_kind': 'mesh'}]),
            ({**valid, 'invalid_faces': 1}, [{'source_kind': 'mesh'}]),
            ({**valid, 'errors': ['Unsupported geometry']}, [{'source_kind': 'mesh'}]),
        ]:
            self.assertIsNone(geometry_commit_scope(validation, bodies))

    def test_large_surface_projection_retains_identity_without_triangle_map_payload(self):
        directory=self.case/'geometry/revisions/r000001';directory.mkdir(parents=True)
        manifest={'revision':'r000001','adapter':'build123d','units':'m','export_units':'m',
                  'solid_count':0,'face_count':1,'body_count':1,'geometry_hash':'a'*64,'watertight':False,
                  'bounds':{'min':[0,0,0],'max':[1,1,1]},'validation_report':{'status':'failed','watertight':False},
                  'patches':[{'name':'reference','triangle_indices':list(range(330000))}]}
        (directory/'manifest.json').write_text(json.dumps(manifest))
        (directory/'model-spec.json').write_text(ModelSpec().model_dump_json())
        (directory/'entity-map.json').write_text(json.dumps({'bodies':[{'id':'reference','label':'Reference mesh','source_kind':'mesh',
            'surface_artifact':'body.stl','triangle_count':330000,'bounds':manifest['bounds'],'face_ids':['reference_face']}],
            'faces':[{'id':'reference_face','triangle_start':0,'triangle_count':330000}]}))
        (directory/'patch-map.json').write_text(json.dumps({'patches':manifest['patches']}))
        (self.case/'geometry/active.json').write_text(json.dumps({'revision':'r000001','geometry_hash':'a'*64}))
        before={p.name:p.read_bytes() for p in directory.iterdir()}
        with patch('core.geometry_mesh.status',return_value={'status':'missing'}):projection=workflow_patch(self.case)
        text=json.dumps(projection)
        self.assertLess(len(text),12000)
        self.assertNotIn('triangle_indices',text)
        self.assertEqual(projection['geometry']['params']['modules'][0]['n_triangles'],330000)
        self.assertEqual(projection['geometry']['params']['studio_manifest']['geometry_hash'],'a'*64)
        self.assertEqual(before,{p.name:p.read_bytes() for p in directory.iterdir()})

    def test_only_configured_build123d_is_advertised_for_authoring(self):
        response = self.client.get("/geometry-studio/capabilities")
        self.assertEqual(response.status_code, 200)
        adapters = response.json()["adapters"]
        self.assertEqual([item["adapter"] for item in adapters], ["build123d"])
        self.assertIsInstance(adapters[0]["available"], bool)

    def test_classic_geometry_examples_are_registered(self):
        response = self.client.get("/geometry-studio/examples")
        self.assertEqual(response.status_code, 200)
        ids = {item["id"] for item in response.json()["examples"]}
        self.assertTrue({
            "backward-facing-step",
            "lid-driven-cavity",
            "flow-past-sphere",
            "sudden-expansion-channel",
            "pipe-bend",
        }.issubset(ids))


if __name__ == "__main__":
    unittest.main()
