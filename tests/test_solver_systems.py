from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from api.systems import router
from core import case_access, case_paths, custom_systems as systems, jobs, native_case, solver_systems as solvers
from core.case_check import build_case_check
from core.case_context import source_hashes


class SolverSystemTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(); self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name); self.case = self.root / 'source'; self.case.mkdir()
        for target, value in [
            ('system/controlDict', 'application simpleFoam;\nstartFrom latestTime;\nendTime 1000;\ndeltaT 1;\nwriteControl timeStep;\nwriteInterval 100;\n'),
            ('system/fvSchemes', 'ddtSchemes\n{\n default steadyState;\n}\ngradSchemes { default Gauss linear; }\n'),
            ('system/fvSolution', 'solvers { p { solver PCG; preconditioner DIC; tolerance 1e-8; relTol 0.1; } U { solver smoothSolver; smoother symGaussSeidel; tolerance 1e-8; relTol 0.1; } }\nSIMPLE\n{\n nNonOrthogonalCorrectors 0;\n pRefCell 0;\n pRefValue 0;\n}\n'),
            ('constant/transportProperties', 'transportModel Newtonian;\nnu [0 2 -1 0 0 0 0] 1e-5;\n'),
            ('constant/turbulenceProperties', 'simulationType laminar;\n'),
            ('constant/polyMesh/boundary', 'FoamFile { class polyBoundaryMesh; format ascii; }\n1\n(\nwall\n{\n type wall;\n nFaces 6;\n startFace 0;\n}\n)\n'),
            ('0/U', 'FoamFile { class volVectorField; format ascii; object U; }\ndimensions [0 1 -1 0 0 0 0];\ninternalField uniform (1 0 0);\nboundaryField { wall { type fixedValue; value uniform (0 0 0); } }\n'),
            ('0/p', 'FoamFile { class volScalarField; format ascii; object p; }\ndimensions [0 2 -2 0 0 0 0];\ninternalField uniform 0;\nboundaryField { wall { type zeroGradient; } }\n'),
            ('1/U', 'old converged field'), ('postProcessing/old.csv', 'old report'),
            ('geometry/originals/model.stl', 'solid original\nendsolid original\n'),
        ]:
            self.write(target, value)
        for name in ('points', 'faces', 'owner', 'neighbour'):
            self.write('constant/polyMesh/' + name, 'FoamFile { format ascii; }\n0\n(\n)\n')
        self.write('.viscfd_metadata.json', json.dumps({'workflow': {'caseName': 'source',
            'geometry': {'case_path': str(self.case), 'params': {'source': 'openfoam-blockmesh'}},
            'solverConfig': {'application': 'simpleFoam', 'openfoam_version': 'v2306'}}}))
        for item in [patch.object(case_paths, 'DEFAULT_CASES_ROOT', self.root),
                     patch.dict(os.environ, {'PREPFOAM_PLUGIN_DB': str(self.root / 'plugin.db')}),
                     patch.object(jobs, '_REGISTRY', jobs.JobRegistry(self.root / 'jobs.db')),
                     patch.object(solvers, 'probe_runtime', side_effect=self.runtime),
                     patch.object(solvers, 'discover', return_value={'solvers': [{'application': name} for name in ('simpleFoam', 'pimpleFoam', 'fireFoam')]}),
                     patch.object(solvers, 'runtime_inventory', return_value={'runtimes': [{'id': 'stock-2306', 'version': 'v2306', 'configured': True, 'in_target_range': True}]})]:
            item.start(); self.addCleanup(item.stop)
        app = FastAPI(); app.include_router(router); self.client = TestClient(app)

    def runtime(self, runtime_id, application):
        return {'id': runtime_id, 'application': application, 'version': 'v2306', 'status': 'identity_verified',
                'solver_available': True, 'checkmesh_available': True, 'fingerprint': 'f' * 64,
                'distribution': 'openfoam-com', 'release_channel': 'unclassified', 'package_version': '', 'patch': '',
                'root': '/trusted/runtime', 'bashrc': '/trusted/runtime/etc/bashrc', 'executable': '/trusted/runtime/bin/' + application}

    def write(self, name, text):
        path = self.case / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(text); return path

    def request(self, application='pimpleFoam', instance_id='simplefoam', name='target'):
        saved = systems.read_project(self.case)
        return {'case_path': str(self.case), 'instance_id': instance_id, 'expected_revision': saved['revision'],
                'input_revision': saved['input_revision'], 'request_id': str(uuid.uuid4()), 'application': application,
                'runtime_id': 'stock-2306', 'name': name, 'time_mode': 'time', 'end_time': .1, 'delta_t': .001,
                'write_interval': .01, 'accept_prerelease': False, 'position': [50., 12.]}

    def preview(self, request=None):
        request = request or self.request()
        response = self.client.post('/systems/solver-preview', json=request)
        self.assertEqual(200, response.status_code, response.text)
        return response.json()

    def apply(self, preview):
        response = self.client.post('/systems/solver-apply', json={'case_path': str(self.case),
            'request_id': preview['request']['request_id'], 'preview_hash': preview['preview_hash'], 'confirm': True})
        self.assertEqual(200, response.status_code, response.text)
        return response.json()

    def test_literal_simple_to_pimple_creates_bound_six_stage_case_without_source_changes(self):
        original = source_hashes(self.case)
        reviewed = self.preview()
        self.assertEqual('literal-incompressible', reviewed['plan']['recipe'])
        self.assertFalse((self.root / 'target').exists())
        with patch('subprocess.run', side_effect=AssertionError('No meshing or solving')):
            result = self.apply(reviewed)
        self.assertEqual('applied', result['status'], result)
        target = Path(result['case_path'])
        self.assertIn('application pimpleFoam;', (target / 'system/controlDict').read_text())
        self.assertNotIn('latestTime', (target / 'system/controlDict').read_text())
        self.assertIn('Euler', (target / 'system/fvSchemes').read_text())
        self.assertIn('PIMPLE', (target / 'system/fvSolution').read_text())
        self.assertNotIn('SIMPLE', (target / 'system/fvSolution').read_text())
        self.assertFalse((target / '1').exists()); self.assertFalse((target / 'postProcessing').exists())
        self.assertEqual(original, source_hashes(self.case)); self.assertTrue((self.case / '1/U').is_file())
        self.assertEqual([], jobs.all_jobs())
        state = solvers.states(self.case)['systems'][result['instance_id']]
        self.assertEqual(['Plan','Geometry','Mesh','Setup','Solution','Results'], list(state['stages']))
        self.assertEqual('waiting', state['stages']['Results']['key'])
        self.assertEqual(str(target), state['case_path'])

    def test_cross_family_keeps_kinematic_pressure_only_as_a_reference_and_blocks_startup(self):
        original = source_hashes(self.case); reviewed = self.preview(self.request('fireFoam'))
        self.assertEqual('target-setup-draft', reviewed['plan']['recipe'])
        result = self.apply(reviewed); self.assertEqual('applied', result['status'], result)
        target = Path(result['case_path'])
        self.assertFalse((target / '0/p').exists())
        self.assertEqual((self.case / '0/p').read_bytes(), (target / '.prepfoam/solver-source/0/p').read_bytes())
        self.assertFalse((target / 'constant/transportProperties').exists())
        self.assertEqual((self.case / 'constant/polyMesh/points').read_bytes(), (target / 'constant/polyMesh/points').read_bytes())
        self.assertEqual(original, source_hashes(self.case))
        with self.assertRaises(HTTPException): solvers.require_review(target)
        preflight = native_case.preflight(target, probe_runtime=False)
        self.assertFalse(preflight['ready'])
        self.assertIn('solver_change_review_required', [finding['code'] for finding in preflight['findings']])
        self.assertIn('solver-change-review', [issue['code'] for issue in build_case_check(target)['issues']])

    def test_saved_input_geometry_and_project_races_reject_without_publishing(self):
        for kind in ('input', 'geometry', 'project'):
            with self.subTest(kind=kind):
                preview = self.preview(self.request(name='target_' + kind))
                if kind == 'input': self.write('0/p', (self.case / '0/p').read_text() + '\n// external change\n')
                elif kind == 'geometry': self.write('geometry/originals/model.stl', 'solid changed\nendsolid changed\n')
                else:
                    saved = systems.read_project(self.case)
                    systems.save_project(self.case, saved['document'], saved['revision'], saved['input_revision'])
                response = self.client.post('/systems/solver-apply', json={'case_path': str(self.case), 'request_id': preview['request']['request_id'], 'preview_hash': preview['preview_hash'], 'confirm': True})
                self.assertEqual(409, response.status_code, response.text)
                self.assertFalse((self.root / ('target_' + kind)).exists())

    def test_replayed_apply_and_recovered_response_never_create_another_case(self):
        preview = self.preview(); first = self.apply(preview); second = self.apply(preview)
        self.assertEqual(first, second)
        self.assertEqual(1, len(systems.read_project(self.case)['document']['solver_bindings']))
        record_path = self.case / solvers._op_name(preview['request']['request_id'])
        record = json.loads(record_path.read_text()); record['status'] = 'started'; record_path.write_text(json.dumps(record))
        observed = solvers.operation(self.case, preview['request']['request_id'])
        self.assertEqual('applied', observed['status']); self.assertEqual(first['case_path'], observed['case_path'])

    def test_target_collision_is_not_overwritten_and_receipts_cannot_be_forged(self):
        reviewed = self.preview(); target = self.root / 'target'; target.mkdir(); (target / 'keep').write_text('original')
        response = self.client.post('/systems/solver-apply', json={'case_path': str(self.case), 'request_id': reviewed['request']['request_id'], 'preview_hash': reviewed['preview_hash'], 'confirm': True})
        self.assertEqual(409, response.status_code); self.assertEqual('original', (target / 'keep').read_text())
        result = self.apply(self.preview(self.request(name='other')))
        saved = systems.read_project(self.case); forged = copy.deepcopy(saved['document']); forged['solver_bindings'] = {}
        with self.assertRaises(HTTPException) as rejected:
            systems.save_project(self.case, forged, saved['revision'], saved['input_revision'])
        self.assertEqual(422, rejected.exception.status_code)
        self.assertEqual(result['case_path'], systems.read_project(self.case)['document']['solver_bindings'][result['instance_id']]['case_path'])

    def test_created_case_survives_a_failed_project_attachment(self):
        reviewed = self.preview()
        original = solvers.write_bytes
        def refusing(case, name, data, expected):
            if name == systems.DOCUMENT: raise HTTPException(409, 'concurrent Project update')
            return original(case, name, data, expected)
        with patch.object(solvers, 'write_bytes', side_effect=refusing): result = self.apply(reviewed)
        self.assertEqual('created_unlinked', result['status']); self.assertTrue(Path(result['case_path']).is_dir())
        self.assertEqual({}, systems.read_project(self.case)['document']['solver_bindings'])
        self.assertEqual(result, self.apply(reviewed))

    def test_target_review_is_revision_scoped_and_cannot_skip_static_setup_errors(self):
        result = self.apply(self.preview()); target = Path(result['case_path'])
        before = solvers.review_status(target)
        audit = build_case_check(target, include_solver_change=False)
        self.assertEqual(0, audit['overall']['errors'], audit['issues'])
        reviewed = solvers.review(target, before['input_revision'], before['marker_revision'], True)
        self.assertFalse(reviewed['review']['requires_review']); solvers.require_review(target)
        (target / '0/p').write_text((target / '0/p').read_text() + '\n// new native edit\n')
        self.assertTrue(solvers.review_status(target)['requires_review'])
        with self.assertRaises(HTTPException): solvers.require_review(target)
        (target / '0/U').unlink(); current = solvers.review_status(target)
        with self.assertRaises(HTTPException) as error: solvers.review(target, current['input_revision'], current['marker_revision'], True)
        self.assertEqual(422, error.exception.status_code)

    def test_coded_dictionaries_and_moving_mesh_produce_setup_drafts(self):
        self.write('system/fvSchemes', '#include "vendor"\nddtSchemes { default steadyState; }')
        self.write('constant/dynamicMeshDict', 'dynamicFvMesh dynamicMotionSolverFvMesh;')
        reviewed = self.preview()
        self.assertEqual('target-setup-draft', reviewed['plan']['recipe'])
        self.assertTrue(any('Moving-mesh' in reason for reason in reviewed['plan']['reasons']))
        result = self.apply(reviewed); target = Path(result['case_path'])
        self.assertFalse((target / 'constant/dynamicMeshDict').exists())
        self.assertTrue((target / '.prepfoam/solver-source/constant/dynamicMeshDict').exists())

    def test_reviewed_target_cannot_enter_legacy_dictionary_regeneration(self):
        from types import SimpleNamespace
        from api import solver as solver_api
        result = self.apply(self.preview()); target = Path(result['case_path'])
        pending = solvers.review_status(target)
        solvers.review(target, pending['input_revision'], pending['marker_revision'], True)
        before = source_hashes(target)
        for validation_only in (True, False):
            with self.assertRaises(HTTPException) as error:
                solver_api._start_solver_job(SimpleNamespace(case_path=str(target)), validation_only)
            self.assertEqual(409, error.exception.status_code)
            self.assertIn('saved-input native startup', error.exception.detail)
        self.assertEqual(before, source_hashes(target)); self.assertEqual([], jobs.all_jobs())

    def test_options_are_read_only_and_invalid_confirm_and_runtime_changes_are_rejected(self):
        before = source_hashes(self.case)
        result = solvers.options(self.case, 'simplefoam')
        self.assertEqual('stock-2306', result['runtime_id']); self.assertEqual(before, source_hashes(self.case))
        reviewed = self.preview()
        body = {'case_path': str(self.case), 'request_id': reviewed['request']['request_id'], 'preview_hash': reviewed['preview_hash'], 'confirm': False}
        self.assertEqual(422, self.client.post('/systems/solver-apply', json=body).status_code)
        changed = self.runtime('stock-2306', 'pimpleFoam'); changed['fingerprint'] = 'e' * 64
        with patch.object(solvers, 'probe_runtime', return_value=changed):
            body['confirm'] = True
            self.assertEqual(409, self.client.post('/systems/solver-apply', json=body).status_code)
        invalid = self.request(); invalid['name'] = '../escape'
        self.assertEqual(422, self.client.post('/systems/solver-preview', json=invalid).status_code)

    def test_root_geometry_and_nested_active_references_follow_the_target_case(self):
        self.write('freeform.scad', 'cube([1, 2, 3]);\n')
        self.write('mesh.msh', 'Gmsh input\n')
        self.write('model.step', 'ISO-10303-21;\n')
        metadata = json.loads((self.case / '.viscfd_metadata.json').read_text())
        geometry = metadata['workflow']['geometry']
        geometry.update(scad_path=str(self.case / 'freeform.scad'), mesh_path=str(self.case / 'mesh.msh'),
            modules=[{'stl_url': '/results/static/source/geometry/originals/model.stl'}],
            provenance={'origin': str(self.case / 'model.step')})
        geometry['params'].update(source='openscad', model_path=str(self.case / 'model.step'))
        self.write('.viscfd_metadata.json', json.dumps(metadata))
        before = source_hashes(self.case)
        result = self.apply(self.preview(self.request('fireFoam'))); target = Path(result['case_path'])
        copied = json.loads((target / '.viscfd_metadata.json').read_text())['workflow']['geometry']
        for name in ('freeform.scad', 'mesh.msh', 'model.step'):
            self.assertEqual((self.case / name).read_bytes(), (target / name).read_bytes())
        self.assertEqual(str(target / 'freeform.scad'), copied['scad_path'])
        self.assertEqual(str(target / 'mesh.msh'), copied['mesh_path'])
        self.assertEqual(str(target / 'model.step'), copied['params']['model_path'])
        self.assertEqual('/results/static/target/geometry/originals/model.stl', copied['modules'][0]['stl_url'])
        self.assertEqual(geometry['provenance'], copied['provenance'])
        self.assertEqual(before, source_hashes(self.case))
        self.assertFalse((target / '1').exists()); self.assertFalse((target / '0/p').exists())

    def test_root_asset_change_after_preview_rejects_apply_without_a_target(self):
        self.write('mesh.msh', 'original mesh')
        reviewed = self.preview()
        self.write('mesh.msh', 'different mesh')
        with self.assertRaises(HTTPException) as error:
            solvers.apply(self.case, reviewed['request']['request_id'], reviewed['preview_hash'], True)
        self.assertEqual(409, error.exception.status_code)
        self.assertFalse((self.root / 'target').exists())

    def test_geometry_missing_reference_symlink_and_size_limit_reject_before_creation(self):
        metadata = json.loads((self.case / '.viscfd_metadata.json').read_text())
        metadata['workflow']['geometry']['scad_path'] = str(self.case / 'missing.scad')
        self.write('.viscfd_metadata.json', json.dumps(metadata))
        with self.assertRaises(HTTPException) as error: solvers.preview(self.case, self.request())
        self.assertEqual(422, error.exception.status_code)
        del metadata['workflow']['geometry']['scad_path']
        self.write('.viscfd_metadata.json', json.dumps(metadata))
        external = self.root / 'external.scad'; external.write_text('cube(1);')
        (self.case / 'freeform.scad').symlink_to(external)
        with self.assertRaises(HTTPException) as error: solvers.preview(self.case, self.request())
        self.assertEqual(403, error.exception.status_code)
        (self.case / 'freeform.scad').unlink()
        with patch.object(solvers, 'MAX_BYTES', 1):
            with self.assertRaises(HTTPException) as error: solvers.preview(self.case, self.request())
        self.assertEqual(413, error.exception.status_code)
        self.assertFalse((self.root / 'target').exists())

    def native_result(self, case):
        job = jobs.new(str(case), str(case / 'test-native.log'), kind='native-startup',
                       input_revision=case_access.revision(case), result={'times': ['0', '1']})
        (case / '.prepfoam/results/native' / job.id / '1').mkdir(parents=True)
        jobs.finish(job.id, 0)
        return job

    def test_solver_card_observes_only_its_target_native_outputs_and_stale_inputs(self):
        self.native_result(self.case)
        result = self.apply(self.preview()); target = Path(result['case_path'])
        state = lambda: solvers.states(self.case)['systems'][result['instance_id']]
        self.assertEqual('waiting', state()['stages']['Results']['key'])
        job = self.native_result(target)
        with patch('subprocess.run', side_effect=AssertionError('Observation cannot launch computation')):
            observed = state()
        self.assertEqual('complete', observed['stages']['Solution']['key'])
        self.assertEqual('complete', observed['stages']['Results']['key'])
        self.assertEqual({'job_id': job.id, 'status': 'done', 'current': True, 'blocking': False}, observed['native_task'])
        (target / '0/p').write_text((target / '0/p').read_text() + '\n// changed\n')
        observed = state()
        self.assertEqual('stale', observed['stages']['Solution']['key'])
        self.assertEqual('stale', observed['stages']['Results']['key'])
        self.assertFalse(observed['native_task']['current'])

    def test_solver_card_exposes_active_unknown_and_failed_native_tasks(self):
        result = self.apply(self.preview()); target = Path(result['case_path'])
        self.native_result(target)
        job = jobs.new(str(target), str(target / 'next.log'), kind='native-startup', input_revision=case_access.revision(target))
        for phase, blocking, key in [('queued', True, 'update'), ('running', True, 'update'),
                                     ('observation_unknown', True, 'review'), ('failed', False, 'conflict'),
                                     ('cancelled', False, 'review')]:
            with self.subTest(phase=phase), patch('core.native_supervision.projection', return_value={'state': phase, 'blocking': blocking}):
                observed = solvers.states(self.case)['systems'][result['instance_id']]
                self.assertEqual(key, observed['stages']['Solution']['key'])
                self.assertEqual('complete', observed['stages']['Results']['key'])
                self.assertEqual(job.id, observed['native_task']['job_id'])
                self.assertEqual(blocking, observed['native_task']['blocking'])
