"""Version/history contracts use a deterministic adapter, without CAD or Case execution."""
from __future__ import annotations

import copy
import base64
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from api import geometry_studio as geometry_api
from api.geometry_studio import router
from core import case_paths, geometry_studio


class DeterministicKernel:
    def get_capabilities(self):
        return {'source_available': True, 'available': True, 'operations': ['box'], 'adapter': 'build123d', 'import_formats': {'step': {'available': True}, 'stp': {'available': True}}}

    def build(self, spec, directory):
        payload = json.dumps(spec, sort_keys=True).encode()
        (directory / 'model.glb').write_bytes(payload)
        (directory / 'surface.stl').write_text('solid fixture\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid fixture\n')
        geometry_studio.write_json(directory / 'model-spec.json', spec)
        geometry_studio.write_json(directory / 'preview.json', {
            'points': [[0, 0, 0], [1, 0, 0], [0, 1, 0]], 'triangles': [[0, 1, 2]],
            'triangle_face_ids': ['box:face:0'],
            'bodies': [{'id': 'box', 'face_ids': ['box:face:0']}],
            'faces': [{'id': 'box:face:0', 'body_id': 'box'}], 'edges': [],
        })
        geometry_studio.write_json(directory / 'validation.json', {
            'status': 'passed', 'watertight': True, 'bounds': {'min': [0, 0, 0], 'max': [1, 1, 1]},
        })
        geometry_studio.write_json(directory / 'patch-map.json', {'faces': [], 'patches': []})


class GeometrySessionVersionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.case = self.root / 'case'
        (self.case / 'constant').mkdir(parents=True)
        (self.case / 'system').mkdir()
        (self.case / 'system/controlDict').write_text('application simpleFoam;\n')
        self.kernel = DeterministicKernel()
        for target in [patch.object(case_paths, 'DEFAULT_CASES_ROOT', self.root),
                       patch.object(geometry_studio, 'adapters', return_value={'build123d': self.kernel}),
                       patch.object(geometry_api, 'adapters', return_value={'build123d': self.kernel})]:
            target.start(); self.addCleanup(target.stop)
        app = FastAPI(); app.include_router(router)
        self.client = TestClient(app); self.addCleanup(self.client.close)
        response = self.client.post('/geometry-studio/sessions/open', json={
            'case_path': str(self.case), 'case_id': 'case', 'adapter': 'build123d', 'revision_id': None,
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.current = response.json()

    def mutate(self, route, **extra):
        response = self.client.post('/geometry-studio/sessions/' + route, json={
            'case_path': str(self.case), 'session_id': self.current['session_id'],
            'version': self.current['version'], **extra,
        })
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        if data.get('session_id'):
            self.current = data
        elif data.get('session'):
            self.current = data['session']
        return data

    def artifact(self, version, name='model.glb', method='GET'):
        return self.client.request(method,
            f"/geometry-studio/sessions/{self.current['session_id']}/artifact/{name}",
            params={'case_path': str(self.case), 'revision': version})

    def box(self):
        self.mutate('operation', operation={'id': 'box', 'type': 'box', 'size': [1, 1, 1]})

    def upload(self, name='part.step', content=b'fixture CAD source', **extra):
        result = self.client.post('/geometry-studio/sessions/import', data={
            'case_path': str(self.case), 'session_id': self.current['session_id'],
            'version': self.current['version'], **extra,
        }, files={'file': (name, content)})
        self.assertEqual(result.status_code, 200, result.text)
        self.current = result.json()
        return self.current

    def test_empty_document_units_and_tolerance_do_not_run_kernel(self):
        spec = copy.deepcopy(self.current['spec']); spec.update(units='mm', tolerance=.2)
        with patch.object(self.kernel, 'build', side_effect=AssertionError('No geometry to build')):
            self.mutate('settings', spec=spec)
        self.assertEqual(self.current['spec']['units'], 'mm')
        self.assertEqual(self.current['preview']['triangle_count'], 0)
        self.assertEqual(self.current['validation']['status'], 'empty')

    def test_saved_legacy_cad_is_copied_by_exact_hash_without_changing_original_case(self):
        from core.case_access import revision
        directory = self.case / '.prepfoam/freecad/revisions/rlegacy/exports'
        directory.mkdir(parents=True)
        source = directory / 'model.step'; source.write_bytes(b'old current CAD export')
        geometry_studio.write_json(self.case / '.prepfoam/freecad/revision-state.json', {'current_revision_id': 'rlegacy'})
        before = revision(self.case)
        catalog = self.client.get('/geometry-studio/legacy-sources', params={'case_path': str(self.case)}).json()
        item = catalog['sources'][0]
        self.assertEqual(item['kind'], 'current CAD export')
        self.mutate('migrate', sources=[{'id': item['id'], 'sha256': item['sha256']}], confirm=True)
        self.assertEqual(revision(self.case), before)
        self.assertEqual(source.read_bytes(), b'old current CAD export')
        self.assertEqual(len(self.current['spec']['assets']), 1)
        source.write_bytes(b'externally changed')
        response = self.client.post('/geometry-studio/sessions/migrate', json={
            'case_path': str(self.case), 'session_id': self.current['session_id'], 'version': self.current['version'],
            'sources': [{'id': item['id'], 'sha256': item['sha256']}], 'confirm': True})
        self.assertEqual(response.status_code, 409)
        self.assertIsNone(geometry_studio.active(self.case)['revision'])

    def test_import_appends_by_default_replaces_only_explicitly_and_reopens_assets(self):
        self.box()
        self.upload(); first_asset = copy.deepcopy(self.current['spec']['assets'][0])
        self.upload(content=b'second CAD source', source_units='mm')
        self.assertEqual(len(self.current['spec']['operations']), 1)
        self.assertEqual(len(self.current['spec']['assets']), 2)
        self.assertEqual(self.current['spec']['assets'][0], first_asset)
        self.assertEqual(self.current['spec']['assets'][1]['units'], 'mm')
        assets = copy.deepcopy(self.current['spec']['assets'])
        committed = self.mutate('commit', confirm=True)
        self.client.post('/geometry-studio/revisions/import', json={
            'case_path': str(self.case), 'revision': committed['revision'], 'expected_revision': None, 'confirm': True,
        }).raise_for_status()
        opened = self.client.post('/geometry-studio/sessions/open', json={
            'case_path': str(self.case), 'case_id': 'case', 'adapter': 'build123d', 'revision_id': committed['revision'],
        })
        self.assertEqual(opened.status_code, 200, opened.text)
        self.current = opened.json()
        self.assertEqual(self.current['spec']['assets'], assets)
        self.upload('replacement.step', mode='replace')
        self.assertEqual(self.current['spec']['operations'], [])
        self.assertEqual(len(self.current['spec']['assets']), 1)
        self.assertNotEqual(self.current['spec']['assets'][0]['id'], first_asset['id'])
        for asset in assets:
            self.assertTrue((self.case / 'geometry/revisions' / committed['revision'] / asset['file']).is_file())

    def test_settings_cannot_swap_source_assets_or_document_identity(self):
        self.upload()
        for key, value in [('assets', []), ('document_id', 'gd_' + 'a' * 32)]:
            spec = copy.deepcopy(self.current['spec']); spec[key] = value
            result = self.client.post('/geometry-studio/sessions/settings', json={
                'case_path': str(self.case), 'session_id': self.current['session_id'], 'version': self.current['version'], 'spec': spec,
            })
            self.assertEqual(result.status_code, 422, result.text)

    def test_session_catalog_recovers_exact_draft_history_and_closed_artifacts_stay_immutable(self):
        self.box(); self.resize(2)
        version = self.current['version']
        original = self.artifact(version).content
        catalog = self.client.get('/geometry-studio/sessions', params={'case_path': str(self.case)}).json()
        self.assertEqual(len(catalog['sessions']), 1)
        row = catalog['sessions'][0]
        self.assertEqual(row['edits'], 2)
        self.assertEqual(row['version'], version)
        self.assertTrue(row['base_is_current'])
        recovered = self.client.get('/geometry-studio/sessions/' + row['session_id'], params={'case_path': str(self.case)}).json()
        self.assertEqual(recovered['spec'], self.current['spec'])
        self.assertEqual(recovered['history'], self.current['history'])
        self.mutate('close')
        self.assertEqual(self.artifact(version).content, original)
        result = self.client.post('/geometry-studio/sessions/undo', json={'case_path': str(self.case), 'session_id': row['session_id'], 'version': version + 1})
        self.assertEqual(result.status_code, 409)
        sys.path.insert(0, str(ROOT / 'scripts'))
        from prune_geometry_sessions import prune
        self.assertEqual(prune(self.case)['sessions'], [])
        future = time.time() + 8 * 86400
        preview = prune(self.case, now=future)
        self.assertEqual(len(preview['sessions']), 1)
        self.assertTrue((self.case / 'geometry/sessions' / row['session_id']).is_dir())
        prune(self.case, now=future, confirm=True)
        self.assertFalse((self.case / 'geometry/sessions' / row['session_id']).exists())

    def test_pruning_never_expires_open_drafts(self):
        self.box()
        sys.path.insert(0, str(ROOT / 'scripts'))
        from prune_geometry_sessions import prune
        self.assertEqual(prune(self.case, now=time.time() + 365 * 86400, confirm=True)['sessions'], [])
        self.assertEqual(geometry_studio.GeometrySession(self.case, self.current['session_id']).spec, self.current['spec'])

    def test_entity_index_serves_context_without_reparsing_the_display_mesh(self):
        self.box()
        studio = geometry_studio.GeometrySession(self.case, self.current['session_id'])
        preview = studio.preview()
        entities = {key: value for key, value in preview.items() if key not in {'points', 'triangles', 'triangle_face_ids'}}
        entities.update(point_count=3, triangle_count=1)
        geometry_studio.write_json(studio.draft / 'entity-map.json', entities)
        with patch.object(geometry_studio.GeometrySession, 'preview', side_effect=AssertionError('Large display mesh should not be parsed')):
            result = self.client.get('/geometry-studio/sessions/' + self.current['session_id'], params={'case_path': str(self.case)})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()['preview']['triangle_count'], 1)
        self.assertNotIn('triangles', result.json()['preview'])

    def test_annotation_is_immutable_version_scoped_and_does_not_change_case_inputs(self):
        from core.case_access import revision
        from core.geometry_annotations import get_annotation, list_annotations
        self.box()
        before = revision(self.case)
        image = 'data:image/png;base64,' + base64.b64encode(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a0GQAAAAASUVORK5CYII=')).decode()
        packet = {'case_path': str(self.case), 'image_data_url': image, 'original_image_data_url': image,
                  'user_intent': 'Shorten the bracket', 'camera': {'projection': 'perspective'},
                  'geometry_context': {'document_id': self.current['spec']['document_id'], 'session_id': self.current['session_id'], 'session_version': self.current['version'], 'base_revision': None, 'selected_face_ids': []},
                  'annotation_document': {'schema_version': 1, 'renderer': 'konva', 'width': 1, 'height': 1, 'marks': [], 'groups': []}}
        payload = {'case_path': str(self.case), 'session_id': self.current['session_id'], 'version': self.current['version'], 'annotation_id': 'ga_' + 'a' * 32, 'packet': packet}
        self.resize(2)
        for _ in range(2):
            result = self.client.post('/geometry-studio/sessions/annotations', json=payload)
            self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(revision(self.case), before)
        self.assertEqual(len(list_annotations(self.case)), 1)
        read = get_annotation(self.case, payload['annotation_id'])
        self.assertNotIn('image_data_url', read['packet'])
        self.assertEqual(get_annotation(self.case, payload['annotation_id'], include_images=True)['packet'], packet)
        payload['packet']['user_intent'] = 'different'
        self.assertEqual(self.client.post('/geometry-studio/sessions/annotations', json=payload).status_code, 409)
        payload['annotation_id'] = 'ga_' + 'b' * 32
        payload['packet']['geometry_context']['selected_face_ids'] = ['invented-face']
        self.assertEqual(self.client.post('/geometry-studio/sessions/annotations', json=payload).status_code, 422)
        payload['packet']['geometry_context']['selected_face_ids'] = []
        payload['packet']['geometry_context']['document_id'] = 'gd_' + '0' * 32
        self.assertEqual(self.client.post('/geometry-studio/sessions/annotations', json=payload).status_code, 409)

    def test_geometry_changes_and_new_face_assignments_are_separate_review_steps(self):
        self.box()
        spec = copy.deepcopy(self.current['spec'])
        spec['operations'][0]['size'][0] = 2
        spec['patches']['box:face:0'] = 'inlet'
        result = self.client.post('/geometry-studio/sessions/settings', json={
            'case_path': str(self.case), 'session_id': self.current['session_id'], 'version': self.current['version'], 'spec': spec,
        })
        self.assertEqual(result.status_code, 422, result.text)

    def adopt_current(self, revision, expected):
        result = self.client.post('/geometry-studio/revisions/import', json={
            'case_path': str(self.case), 'revision': revision, 'expected_revision': expected,
            'session_id': self.current['session_id'], 'version': self.current['version'], 'confirm': True,
        })
        self.assertEqual(result.status_code, 200, result.text)
        self.current = result.json()['session']

    def test_adopting_own_commit_keeps_the_session_editable_against_its_new_base(self):
        self.box()
        first = self.mutate('commit', confirm=True)['revision']
        self.adopt_current(first, None)
        self.assertEqual(self.current['base_revision'], first)
        self.resize(2)
        self.assertIsNone(self.current.get('committed_revision'))
        second = self.mutate('commit', confirm=True)['revision']
        self.adopt_current(second, first)
        self.assertEqual(self.current['base_revision'], second)
        self.assertNotEqual(first, second)
        self.assertFalse((self.case / 'constant/polyMesh').exists())

    def test_changed_draft_cannot_adopt_its_previous_commit_even_with_current_version(self):
        self.box()
        first = self.mutate('commit', confirm=True)['revision']
        self.resize(2)
        result = self.client.post('/geometry-studio/revisions/import', json={
            'case_path': str(self.case), 'revision': first, 'expected_revision': None,
            'session_id': self.current['session_id'], 'version': self.current['version'], 'confirm': True,
        })
        self.assertEqual(result.status_code, 409, result.text)
        self.assertIsNone(geometry_studio.active(self.case)['revision'])

    def test_old_session_without_document_id_has_stable_read_only_migration(self):
        state_path = self.case / 'geometry/sessions' / self.current['session_id'] / 'session.json'
        state = json.loads(state_path.read_text())
        for entry in state['history']:
            entry['spec'].pop('document_id')
            entry['spec']['schema_version'] = 1
        state_path.write_text(json.dumps(state))
        before = state_path.read_bytes()
        ids = [geometry_studio.GeometrySession(self.case, self.current['session_id']).response()['spec']['document_id'] for _ in range(2)]
        self.assertEqual(ids[0], ids[1])
        self.assertEqual(state_path.read_bytes(), before)

    def resize(self, width):
        spec = copy.deepcopy(self.current['spec']); spec['operations'][0]['size'][0] = width
        self.mutate('settings', spec=spec)

    def test_old_artifact_survives_edits_undo_and_new_history_branch(self):
        self.box(); first = self.current['version']; first_bytes = self.artifact(first).content
        self.resize(2); second = self.current['version']; second_bytes = self.artifact(second).content
        self.assertNotEqual(first_bytes, second_bytes)
        self.mutate('undo'); self.resize(3)
        self.assertEqual(self.artifact(first).content, first_bytes)
        self.assertEqual(self.artifact(second).content, second_bytes)
        self.assertNotEqual(self.artifact(self.current['version']).content, second_bytes)
        self.assertIn('immutable', self.artifact(first).headers['cache-control'])

    def test_cached_reapplication_of_undone_next_draft_preserves_its_files(self):
        self.box(); self.resize(2)
        wanted = copy.deepcopy(self.current['spec'])
        original = self.artifact(self.current['version']).content
        self.mutate('undo')
        response = self.mutate('settings', spec=wanted)
        self.assertEqual(response['compute']['stage'], 'cached')
        self.assertEqual(self.artifact(self.current['version']).content, original)

    def test_commit_advances_session_and_deduplicates_identical_display_artifacts(self):
        self.box(); before = self.current['version']
        directory = self.case / 'geometry/sessions' / self.current['session_id'] / 'artifacts'
        count = len(list(directory.iterdir()))
        result = self.mutate('commit', confirm=True)
        self.assertEqual(result['session']['version'], before + 1)
        self.assertEqual(len(list(directory.iterdir())), count)
        self.assertEqual(self.artifact(before).content, self.artifact(self.current['version']).content)
        self.assertFalse((self.case / 'geometry/active.json').exists())
        self.assertFalse((self.case / 'constant/polyMesh').exists())

    def test_unknown_version_missing_version_and_unsupported_file_never_return_current_model(self):
        self.box()
        self.assertEqual(self.artifact(999).status_code, 409)
        self.assertEqual(self.artifact(1).status_code, 404)
        self.assertEqual(self.artifact(self.current['version'], 'session.json').status_code, 400)
        missing = self.client.get(f"/geometry-studio/sessions/{self.current['session_id']}/artifact/model.glb",
                                  params={'case_path': str(self.case)})
        self.assertEqual(missing.status_code, 422)
        head = self.artifact(self.current['version'], method='HEAD')
        self.assertEqual(head.status_code, 200); self.assertEqual(head.content, b'')

    def test_failed_build_retains_previous_version_and_artifact(self):
        self.box(); version = self.current['version']; before = self.artifact(version).content
        with patch.object(self.kernel, 'build', side_effect=HTTPException(422, 'Invalid shape')):
            spec = copy.deepcopy(self.current['spec']); spec['operations'][0]['size'][0] = 8
            response = self.client.post('/geometry-studio/sessions/settings', json={
                'case_path': str(self.case), 'session_id': self.current['session_id'], 'version': version, 'spec': spec,
            })
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.artifact(version).content, before)
        reread = self.client.get(f"/geometry-studio/sessions/{self.current['session_id']}", params={'case_path': str(self.case)}).json()
        self.assertEqual(reread['version'], version)

    def test_source_body_operations_survive_parameter_source_changes_and_undo(self):
        code='from build123d import *\nresult = {"box": Box(params["length"], 2, 3)}'
        self.mutate('source', source_code=code, source_parameters={'length': {'value': 4, 'unit': 'm'}})
        original_source=copy.deepcopy(self.current['spec']['source'])
        self.mutate('operation', operation={'type': 'translate', 'id': 'move', 'target': 'box', 'vector': [2, 0, 0]})
        self.assertEqual(self.current['spec']['source'], original_source)
        self.assertEqual(self.current['spec']['operations'][0]['target'], 'box')
        moved=copy.deepcopy(self.current['spec'])
        self.mutate('source', source_code=code+'\n', source_parameters={'length': {'value': 5, 'unit': 'm'}}, tolerance=.02)
        self.assertEqual(self.current['spec']['operations'], moved['operations'])
        self.assertEqual(self.current['spec']['source']['parameters']['length']['value'], 5)
        self.assertEqual(self.current['spec']['tolerance'], .02)
        self.mutate('undo')
        self.assertEqual(self.current['spec'], moved)
        self.mutate('redo')
        self.assertEqual(self.current['spec']['source']['parameters']['length']['value'], 5)

    def test_source_rejects_unsafe_code_unknown_targets_and_primitive_mix_without_losing_draft(self):
        self.mutate('source', source_code='result = {"box": Box(1, 2, 3)}', source_parameters={})
        version=self.current['version']; before=self.artifact(version).content
        for route,extra,status in [
            ('source', {'source_code': 'import os\nresult = {}', 'source_parameters': {}}, 422),
            ('source', {'source_code': 'result = Box(1, 2, 3)', 'source_parameters': {'not a name': {'value': 1, 'unit': 'm'}}}, 422),
            ('operation', {'operation': {'type': 'translate', 'id': 'move', 'target': 'missing', 'vector': [1, 0, 0]}}, 422),
            ('operation', {'operation': {'type': 'box', 'id': 'another'}}, 422),
            ('operation', {'operation': {'type': 'scale', 'id': 'box', 'target': 'box', 'vector': [2, 2, 2]}}, 422),
        ]:
            response=self.client.post('/geometry-studio/sessions/'+route,json={
                'case_path':str(self.case),'session_id':self.current['session_id'],'version':version,**extra})
            self.assertEqual(response.status_code,status,response.text)
            self.assertEqual(self.artifact(version).content,before)
        response=self.client.post('/geometry-studio/sessions/source',json={
            'case_path':str(self.case),'session_id':self.current['session_id'],'version':version-1,
            'source_code':'result = {"box": Box(4, 5, 6)}','source_parameters':{}})
        self.assertEqual(response.status_code,409)

    def test_saved_comparison_artifact_is_revision_scoped_and_hash_checked(self):
        self.box()
        committed=self.mutate('commit',confirm=True)
        revision=committed['revision']
        url=f'/geometry-studio/revisions/{revision}/artifact/model.glb'
        response=self.client.get(url,params={'case_path':str(self.case)})
        self.assertEqual(response.status_code,200)
        path=self.case/'geometry/revisions'/revision/'model.glb'
        self.assertEqual(response.content,path.read_bytes())
        path.write_bytes(b'changed')
        self.assertEqual(self.client.get(url,params={'case_path':str(self.case)}).status_code,409)


if __name__ == '__main__':
    unittest.main()
