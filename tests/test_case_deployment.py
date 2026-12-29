import json
from pathlib import Path
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))

from api import case as case_api
from core import case_access, case_paths
from core.case_deployment import DOCUMENT, read_editor_url


class CaseDeploymentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name) / 'cases'
        self.case = root / 'lesson'
        self.case.joinpath('system').mkdir(parents=True)
        self.case.joinpath('constant').mkdir()
        self.input = self.case / 'system/controlDict'
        self.input.write_text('application simpleFoam;')
        for patcher in (
            patch.object(case_paths, 'DEFAULT_CASES_ROOT', root),
            patch.dict(os.environ, {'PREPFOAM_PLUGIN_DB': str(Path(temp.name) / 'workspace.sqlite3')}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        app = FastAPI()
        app.include_router(case_api.router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.path = '/case/deployment'

    def get(self):
        result = self.client.get(self.path, params={'case_path': str(self.case)})
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def save(self, current, document, path=None):
        return self.client.put(self.path, json={
            'case_path': str(path or self.case),
            'expected_revision': current['revision'],
            'document': document,
        })

    def test_round_trip_without_creating_files_at_declared_paths(self):
        before = case_access.revision(self.case)
        opened = self.get()
        self.assertEqual(opened['observed']['case_directory'], str(self.case))
        self.assertEqual(opened['document']['compute']['mode'], 'workbench')
        self.assertFalse((self.case / DOCUMENT).exists())
        wanted = opened['document']
        wanted['workbench'] = {'name': 'pserver', 'browser_url': 'https://review.example.test/'}
        external = self.case.parent.parent / 'cluster-data'
        wanted['files'] = {'mode': 'remote', 'host': 'storage01', 'case_directory': str(external)}
        wanted['compute'].update(mode='slurm', host='cluster-login', partition='cpu', ntasks=32,
                                 scratch_directory='/scratch/example', instructions='Use the site MPI module.')
        with patch('subprocess.Popen', side_effect=AssertionError('Config storage must not launch a command')):
            saved = self.save(opened, wanted)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertNotEqual(opened['revision'], saved.json()['revision'])
        self.assertEqual(self.get(), saved.json())
        self.assertEqual(saved.json()['document']['workbench']['browser_url'], 'https://review.example.test')
        self.assertEqual(saved.json()['observed'], opened['observed'])
        self.assertEqual(case_access.revision(self.case), before)
        self.assertFalse(external.exists())
        self.assertEqual(self.save(opened, wanted).status_code, 409)

    def test_rejects_outside_cases_and_credential_bearing_addresses(self):
        saved = self.get()
        document = saved['document']
        for address in ('https://user:pass@example.test', 'https://host.test/?token=secret',
                        'http://host.test', 'file:///tmp/workbench'):
            document['workbench']['browser_url'] = address
            self.assertEqual(self.save(saved, document).status_code, 422)
        self.assertFalse((self.case / DOCUMENT).exists())
        document['workbench']['browser_url'] = ''
        self.assertIn(self.save(saved, document, self.case.parent.parent).status_code, (400, 403, 404))

    def test_editor_address_is_optional_and_uses_only_supported_browser_routes(self):
        saved = self.get()
        self.assertEqual(read_editor_url(self.case), '')
        document = saved['document']
        for address in ('https://user:pass@ide.test/editor/', 'https://ide.test/editor/?token=value',
                        'http://ide.test/editor/', 'https://ide.test/other/'):
            document['files']['editor_url'] = address
            self.assertEqual(self.save(saved, document).status_code, 422)
        document['files']['editor_url'] = 'https://ide.test/editor'
        self.assertEqual(self.save(saved, document).status_code, 200)
        self.assertEqual(read_editor_url(self.case), 'https://ide.test/editor/')

    def test_profiles_keep_distinct_names_and_the_active_editor_address(self):
        original = self.get()
        self.assertEqual(original['document']['profiles']['compute'], {'active': '', 'saved': []})
        document = {key: value for key, value in original['document'].items() if key != 'profiles'}
        document = {**document, 'profile_name': 'Cluster', 'saved_profiles': [{**document, 'schema_version': 1}],
                    'files': {**document['files'], 'editor_url': 'https://cluster.test/editor/'}}
        del document['saved_profiles'][0]['schema_version']
        result = self.save(original, document)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(read_editor_url(self.case), 'https://cluster.test/editor/')
        profiles = self.get()['document']['profiles']
        self.assertEqual(profiles['compute']['active'], 'Cluster')
        self.assertEqual(profiles['files']['saved'], [{'name': '', 'settings': original['document']['files']}])
        self.assertEqual(self.save(result.json(), {**document, 'profile_name': ''}).status_code, 422)
        legacy_edit = {key: value for key, value in document.items() if key not in ('profile_name', 'saved_profiles')}
        legacy_edit['compute'] = {**legacy_edit['compute'], 'host': 'login-a'}
        legacy_save = self.save(result.json(), legacy_edit).json()
        self.assertEqual(legacy_save['document']['compute']['host'], 'login-a')
        self.assertEqual(legacy_save['document']['profiles'], profiles)

    def test_preserves_unknown_saved_documents(self):
        revision = self.get()
        target = self.case / DOCUMENT
        target.parent.mkdir()
        future = json.dumps({'schema_version': 2})
        target.write_text(future)
        self.assertEqual(self.save(revision, revision['document']).status_code, 422)
        self.assertEqual(target.read_text(), future)
