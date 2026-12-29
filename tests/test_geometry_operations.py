"""Plugin receipt/revision contracts over the shared session engine; no CAD runtime."""
import copy
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from fastapi import HTTPException
from core import case_access, case_paths, geometry_studio, plugin_workspace as store
from tests.test_geometry_session_versions import DeterministicKernel


class GeometryOperationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        root = Path(temp.name); self.case = root / 'case'
        (self.case / 'system').mkdir(parents=True); (self.case / 'constant').mkdir()
        (self.case / 'system/controlDict').write_text('application simpleFoam;\n')
        self.kernel = DeterministicKernel()
        for target in [patch.dict(os.environ, {'PREPFOAM_PLUGIN_DB': str(root / 'plugin.sqlite3')}),
                       patch.object(case_paths, 'DEFAULT_CASES_ROOT', root),
                       patch.object(geometry_studio, 'adapters', return_value={'build123d': self.kernel})]:
            target.start(); self.addCleanup(target.stop)
        self.case_id = store.bind_case(self.case)['case_id']
        self.identity = 'fixture-owner'

    def request(self, command, **options):
        return {'case_id': self.case_id, 'expected_revision': case_access.revision(self.case), 'request_id': uuid4().hex,
                'action': {'kind': 'geometry_draft', 'command': command}, 'preview': True, 'confirm': False, **options}

    def preview(self, command):
        request = self.request(command)
        return request, store.execute(self.identity, request)

    def apply(self, request, preview):
        request = {**request, 'request_id': uuid4().hex, 'preview': False, 'confirm': True,
                   'action': {**request['action'], 'preview_id': preview['preview_id']}}
        return request, store.execute(self.identity, request)

    def command(self, mode, **extra):
        return {'mode': mode, 'session_id': self.session['session_id'], 'version': self.session['version'], **extra}

    def open(self):
        request, preview = self.preview({'mode': 'open', 'base_revision': None})
        _, applied = self.apply(request, preview)
        self.assertEqual(applied['status'], 'applied', applied)
        self.session = applied['result']['session']

    def test_draft_edit_commit_and_adoption_are_distinct_confirmed_steps(self):
        native = (self.case / 'system/controlDict').read_bytes()
        baseline = case_access.revision(self.case)
        request, preview = self.preview({'mode': 'open', 'base_revision': None})
        self.assertFalse((self.case / 'geometry/sessions').exists())
        self.assertIn('kernel build has not run', preview['validation'])
        _, applied = self.apply(request, preview); self.session = applied['result']['session']
        request, preview = self.preview(self.command('operation', operation={'type': 'box', 'id': 'box'}))
        _, applied = self.apply(request, preview); self.session = applied['result']['session']
        self.assertEqual(case_access.revision(self.case), baseline)
        request, preview = self.preview(self.command('commit'))
        _, applied = self.apply(request, preview); self.session = applied['result']['session']
        revision = applied['result']['geometry_revision']
        self.assertIsNone(geometry_studio.active(self.case)['revision'])
        request, preview = self.preview(self.command('adopt', revision=revision))
        _, applied = self.apply(request, preview)
        self.assertEqual(geometry_studio.active(self.case)['revision'], revision)
        self.assertEqual(applied['result']['session']['base_revision'], revision)
        self.assertNotEqual(case_access.revision(self.case), baseline)
        self.assertEqual((self.case / 'system/controlDict').read_bytes(), native)
        self.assertFalse((self.case / 'constant/polyMesh').exists())
        self.assertFalse(applied['native_mesh_run']); self.assertFalse(applied['solver_run'])

    def test_lost_apply_replays_its_receipt_without_a_second_kernel_build(self):
        self.open()
        request, preview = self.preview(self.command('operation', operation={'type': 'box', 'id': 'box'}))
        with patch.object(self.kernel, 'build', wraps=self.kernel.build) as build:
            applied_request, applied = self.apply(request, preview)
            repeated = store.execute(self.identity, copy.deepcopy(applied_request))
        self.assertEqual(build.call_count, 1)
        self.assertEqual(repeated, applied)
        rows = store.operation_rows(self.identity)
        row = next(row for row in rows if row['request']['request_id'] == applied_request['request_id'])
        self.assertNotIn('spec', row['result']['session'])
        self.assertNotIn('spec', row['request']['action']['command'])

    def test_reviewed_source_is_hash_addressed_and_survives_adoption_and_reopen(self):
        self.open()
        code = 'result = {"bracket": Box(params["length"], 2, 3)}'
        request, preview = self.preview(self.command('source', source_code=code,
            source_parameters={'length': {'value': 1, 'unit': 'm'}}))
        studio = geometry_studio.GeometrySession(self.case, self.session['session_id'])
        self.assertFalse((studio.directory / 'assets').exists())
        with patch.object(self.kernel, 'build', wraps=self.kernel.build) as build:
            _, applied = self.apply(request, preview)
        self.assertEqual(applied['status'], 'applied', applied)
        self.assertEqual(build.call_count, 1)
        self.session = applied['result']['session']
        self.assertEqual(self.session['source_text'], code)
        self.assertEqual(self.session['spec']['operations'], [])
        with self.assertRaises(HTTPException):
            self.preview(self.command('operation', operation={'type': 'box', 'id': 'other'}))
        request, preview = self.preview(self.command('commit'))
        _, applied = self.apply(request, preview); self.session = applied['result']['session']
        revision = applied['result']['geometry_revision']
        request, preview = self.preview(self.command('adopt', revision=revision))
        _, applied = self.apply(request, preview)
        reopened = geometry_studio.open_session(self.case, self.case_id, 'build123d', revision)
        self.assertEqual(reopened['source_text'], code)
        studio = geometry_studio.GeometrySession(self.case, reopened['session_id'])
        spec = copy.deepcopy(reopened['spec']); spec['source']['parameters']['length']['value'] = 2
        updated = studio.apply(studio.settings_spec(geometry_studio.ModelSpec.model_validate(spec)), 'Dimension edit')
        self.assertEqual(updated['spec']['source']['parameters']['length']['value'], 2)
        self.assertEqual(updated['source_text'], code)
        (studio.directory / 'assets' / spec['source']['file']).write_text('result = Box(9,9,9)')
        spec['source']['parameters']['length']['value'] = 3
        with self.assertRaises(HTTPException) as refused:
            studio.apply(spec, 'Tampered source')
        self.assertEqual(refused.exception.status_code, 409)

    def test_preview_cannot_authorize_changed_session_case_identity_or_missing_confirmation(self):
        self.open()
        command = self.command('operation', operation={'type': 'box', 'id': 'box'})
        request, preview = self.preview(command)
        pending = {**request, 'request_id': uuid4().hex, 'preview': False, 'confirm': False,
                   'action': {**request['action'], 'preview_id': preview['preview_id']}}
        with self.assertRaises(HTTPException) as refused:
            store.execute(self.identity, pending)
        self.assertEqual(refused.exception.status_code, 409)
        pending['confirm'] = True
        with self.assertRaises(HTTPException): store.execute('another-owner', pending)
        studio = geometry_studio.GeometrySession(self.case, self.session['session_id'])
        studio.operation(geometry_studio.Operation(type='box', id='another'))
        with self.assertRaises(HTTPException): store.execute(self.identity, pending)
        self.assertEqual(len(studio.spec['operations']), 1)

    def test_external_native_changes_reject_an_older_geometry_preview(self):
        self.open()
        request, preview = self.preview(self.command('operation', operation={'type': 'box', 'id': 'box'}))
        (self.case / 'system/controlDict').write_text('application simpleFoam; endTime 2;\n')
        with self.assertRaises(HTTPException) as refused:
            self.apply(request, preview)
        self.assertEqual(refused.exception.status_code, 409)
        self.assertEqual(geometry_studio.GeometrySession(self.case, self.session['session_id']).state['version'], self.session['version'])

    def test_kernel_failure_preserves_draft_and_has_a_queryable_failed_receipt(self):
        self.open()
        request, preview = self.preview(self.command('operation', operation={'type': 'box', 'id': 'box'}))
        with patch.object(self.kernel, 'build', side_effect=HTTPException(422, 'Invalid CAD result')) as build:
            pending, result = self.apply(request, preview)
            repeated = store.execute(self.identity, pending)
        self.assertEqual(result['status'], 'failed'); self.assertEqual(repeated, result)
        self.assertEqual(build.call_count, 1)
        self.assertEqual(geometry_studio.GeometrySession(self.case, self.session['session_id']).state['version'], self.session['version'])


if __name__ == '__main__':
    unittest.main()
