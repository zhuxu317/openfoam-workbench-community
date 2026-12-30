from __future__ import annotations
import json
import base64
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from api import codex_bridge as api
from core import case_access, case_paths, plugin_workspace as service, blockmesh_import, jobs
from core.plugin_case_seed import create_mesh_smoke
from core.config import settings


class CodexBridgeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.cases = self.root / 'cases'
        self.cases.mkdir()
        self.case = self.cases / 'lesson'; create_mesh_smoke(self.case)
        for p in [patch.dict(os.environ, {'PREPFOAM_PLUGIN_DB': str(self.root / 'grants.sqlite3')}),
                  patch.object(case_paths, 'DEFAULT_CASES_ROOT', self.cases),
                  patch.object(blockmesh_import, 'CURATED_REGISTRY', self.root / 'trust.json'),
                  patch.object(settings, 'prepfoam_tutorial_evidence_dir', ''),
                  patch.object(jobs, '_REGISTRY', jobs.JobRegistry(self.root / 'jobs.sqlite3')),
                  patch.object(api, '_VIEWS', {})]:
            p.start(); self.addCleanup(p.stop)
        app = FastAPI(); app.include_router(api.router)
        self.client = TestClient(app, client=('127.0.0.1', 40000)); self.addCleanup(self.client.close)
        self.ui = {'X-Workbench-UI': '1'}
        self.credentials, self.token = self.pair()
        self.headers = {'Authorization': 'Bearer ' + self.token}
        self.record = service.bind_case(self.case)

    def call(self, method, route, data=None, headers=None):
        return self.client.request(method, '/codex-bridge/' + route, json=data, headers=headers or self.headers)

    def test_optional_editor_is_case_scoped_and_keeps_own_auth(self):
        case_id = self.record['case_id']
        endpoint = f'cases/{case_id}/editor'
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('PREPFOAM_CODE_SERVER_PORT', None)
            response = self.call('GET', endpoint)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['status'], 'not_configured')
            self.assertEqual(response.json()['case_path'], str(self.case))
            self.assertEqual(self.call('GET', 'cases/not-a-case/editor').status_code, 404)
            from core import editor_workspace
            with patch.dict(os.environ, {'PREPFOAM_CODE_SERVER_PORT': '8680'}), patch.object(editor_workspace, 'urlopen') as probe:
                probe.return_value.__enter__.return_value.status = 200
                ready = self.call('GET', endpoint).json()
                self.assertEqual(ready['status'], 'service_reachable')
                self.assertEqual(ready['remote_port'], 8680)
                self.assertIn('browser verification', ready['reason'])
                probe.assert_called_once()
            with patch.dict(os.environ, {'PREPFOAM_CODE_SERVER_PORT': '8680',
                                         'PREPFOAM_CODE_SERVER_HEALTH_PATH': '/editor/version',
                                         'PREPFOAM_CODE_SERVER_BROWSER_ORIGIN': 'https://ide.example/editor/'}), patch.object(editor_workspace, 'urlopen') as probe:
                probe.return_value.__enter__.return_value.status = 200
                ready = self.call('GET', endpoint).json()
                self.assertEqual(ready['browser_origin'], 'https://ide.example/editor/')
                self.assertEqual(probe.call_args.args[0].full_url, 'http://127.0.0.1:8680/editor/version')
            with patch.dict(os.environ, {'PREPFOAM_CODE_SERVER_PORT': '8680',
                                         'PREPFOAM_CODE_SERVER_BROWSER_ORIGIN': 'https://ide.example:invalid'}), patch.object(editor_workspace, 'urlopen') as probe:
                probe.return_value.__enter__.return_value.status = 200
                self.assertIsNone(self.call('GET', endpoint).json()['browser_origin'])
            self.assertEqual(self.client.get('/codex-bridge/editor', params={'case_path': str(self.case)}).status_code, 403)
            loaded = self.client.get('/codex-bridge/editor', params={'case_path': str(self.case)}, headers=self.ui)
            self.assertEqual(loaded.json()['case_id'], case_id)
            outside = self.client.get('/codex-bridge/editor', params={'case_path': str(self.root)}, headers=self.ui)
            self.assertEqual(outside.status_code, 403)

    def test_managed_ide_login_hint_only_for_matching_loopback_ui(self):
        from core import editor_workspace
        with patch.dict(os.environ, {'PREPFOAM_LOCAL_EDITOR_DIR': '/private/not-sent',
                                     'PREPFOAM_CODE_SERVER_PORT': '18082',
                                     'PREPFOAM_CODE_SERVER_BROWSER_ORIGIN': 'http://127.0.0.1:18082'}), patch.object(editor_workspace, 'urlopen') as probe:
            probe.return_value.__enter__.return_value.status = 200
            def ui_state():
                return self.client.get('/codex-bridge/editor', params={'case_path': str(self.case)}, headers=self.ui).json()
            self.assertTrue(ui_state()['local_sign_in'])
            self.assertNotIn('/private/not-sent', str(ui_state()))
            self.assertNotIn('local_sign_in', self.call('GET', f"cases/{self.record['case_id']}/editor").json())
            for origin in ('http://127.0.0.1:18083', 'https://example.org'):
                os.environ['PREPFOAM_CODE_SERVER_BROWSER_ORIGIN'] = origin
                self.assertNotIn('local_sign_in', ui_state())

    def pair(self):
        data = self.client.post('/codex-bridge/pair', json={'client_name': 'test client'}).json()
        request = {k: data[k] for k in ('code', 'device_secret')}
        self.assertEqual(409, self.client.post('/codex-bridge/redeem', json=request).status_code)
        self.assertEqual(200, self.client.post('/codex-bridge/approve', json={'code': data['code']}, headers=self.ui).status_code)
        granted = self.client.post('/codex-bridge/redeem', json=request).json()
        credentials = {k: granted[k] for k in ('identity_id', 'refresh_credential')}
        token = self.client.post('/codex-bridge/session', json=credentials).json()['access_token']
        return credentials, token

    def request(self, **extra):
        return {'case_id': self.record['case_id'], 'expected_revision': case_access.revision(self.case), 'request_id': 'request-one',
                'action': {'kind': 'set_controldict', 'field': 'end_time', 'value': 2}, **extra}

    def test_pending_approval_distinguishes_user_decision_from_client_redemption(self):
        data = self.client.post('/codex-bridge/pair', json={'client_name': 'trial fixture'}).json()
        code = data['code']

        def pending():
            response = self.client.get('/codex-bridge/connections', headers=self.ui).json()
            return [row for row in response['pending'] if row['code'] == code]

        row, = pending()
        self.assertEqual(set(row), {'code', 'name', 'expires', 'approved'})
        self.assertFalse(row['approved'])
        self.assertEqual(200, self.client.post('/codex-bridge/approve', json={'code': code}, headers=self.ui).status_code)
        self.assertTrue(pending()[0]['approved'])
        request = {k: data[k] for k in ('code', 'device_secret')}
        self.assertEqual(200, self.client.post('/codex-bridge/redeem', json=request).status_code)
        self.assertFalse(pending())

    def test_public_diagnostics_without_config(self):
        r = self.client.get('/codex-bridge/info')
        self.assertEqual(200, r.status_code); self.assertEqual(2, r.json()['protocol'])
        self.assertFalse(r.json()['solver_execution'])
        self.assertEqual(service.workspace()['workspace_id'], r.json()['workspace_id'])

    def test_native_startup_preview_catalog_and_task_ownership_remain_scoped(self):
        from core import native_case
        before = {str(p.relative_to(self.case)): p.read_bytes() for p in self.case.rglob('*') if p.is_file()}
        request = self.request(action={'kind': 'native_startup', 'command': {'mode': 'preview'}}, preview=True)
        with patch.object(native_case, 'runtime', return_value={'version': 'v2306', 'root': str(self.root / 'foam'), 'bashrc': '/trusted/etc/bashrc'}):
            preview = self.call('POST', 'execute', request)
            self.assertEqual(200, preview.status_code, preview.text)
            self.assertEqual('validated', preview.json()['status'])
            self.assertIn('preview_hash', preview.json()['plan'])
            request.update(preview=False, confirm=False)
            request['action']['command']['mode'] = 'start'
            rejected = self.call('POST', 'execute', request)
            self.assertEqual(409, rejected.status_code)
        self.assertEqual(before, {str(p.relative_to(self.case)): p.read_bytes() for p in self.case.rglob('*') if p.is_file()})
        self.assertEqual([], jobs.all_jobs())
        advertised = self.client.get('/codex-bridge/info').json()
        self.assertEqual(100, advertised['native_startup']['max_steps'])
        self.assertEqual('case-bound-stock', advertised['native_startup']['runtime'])
        self.assertEqual('stock-v2306', advertised['native_startup']['unbound_runtime'])
        self.assertEqual(['v2206','v2306','v2406','v2506','v2606'], advertised['native_startup']['target_versions'])
        self.assertFalse(any(row['profile_id'].startswith('fm-') for row in advertised['compute']))
        log = self.root / 'native.log'; log.write_text('Retained diagnostic')
        job = jobs.new(str(self.case), str(log), kind='native-startup', input_revision=case_access.revision(self.case), plan={'limits': {'steps': 1}})
        jobs.finish(job.id, 1, 'Diagnostic refusal')
        self.assertEqual(403, self.call('GET', 'jobs/' + job.id).status_code)
        with service.db() as connection:
            service.put(connection, 'operation', 'owned-native', {'identity_id': self.credentials['identity_id'], 'case_id': self.record['case_id'], 'job_id': job.id, 'at': time.time()})
        observed = self.call('GET', 'jobs/' + job.id)
        self.assertEqual(200, observed.status_code, observed.text)
        self.assertEqual('Diagnostic refusal', observed.json()['error'])

    def test_persistent_credential_and_hashed_storage(self):
        r = self.client.post('/codex-bridge/session', json=self.credentials)
        self.assertEqual(200, r.status_code)
        data = (self.root / 'grants.sqlite3').read_bytes()
        self.assertNotIn(self.credentials['refresh_credential'].encode(), data)
        self.assertNotIn(self.token.encode(), data)

    def test_revocation_blocks_refresh_and_access(self):
        self.assertEqual(200, self.call('POST', 'revoke/' + self.credentials['identity_id'], {}).status_code)
        self.assertEqual(403, self.call('GET', 'cases').status_code)
        self.assertEqual(403, self.client.post('/codex-bridge/session', json=self.credentials).status_code)

    def test_device_revocation_is_per_identity(self):
        other, other_token = self.pair()
        self.assertNotEqual(other['identity_id'], self.credentials['identity_id'])
        self.assertEqual(200, self.call('POST', 'revoke/' + self.credentials['identity_id'], {}).status_code)
        self.assertEqual(403, self.client.post('/codex-bridge/session', json=self.credentials).status_code)
        self.assertEqual(200, self.client.post('/codex-bridge/session', json=other).status_code)
        self.assertEqual(200, self.call('GET', 'cases', headers={'Authorization': 'Bearer ' + other_token}).status_code)

    def test_expired_session_is_renewable(self):
        with service.db() as c:
            row = service.get(c, 'session', service.digest(self.token)); row['expires'] = 0
            service.put(c, 'session', service.digest(self.token), row)
        self.assertEqual(401, self.call('GET', 'cases').status_code)
        self.assertEqual(200, self.client.post('/codex-bridge/session', json=self.credentials).status_code)

    def test_device_proof_rotates_expired_grant_without_pairing(self):
        private = Ed25519PrivateKey.generate()
        public = base64.b64encode(private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
        attach = self.client.post('/codex-bridge/device/attach', json={**self.credentials, 'device_public_key': public})
        self.assertEqual(200, attach.status_code, attach.text)
        with service.db() as c:
            row = service.get(c, 'identity', self.credentials['identity_id']); row['expires'] = 0
            service.put(c, 'identity', self.credentials['identity_id'], row)
        self.assertEqual(403, self.client.post('/codex-bridge/session', json=self.credentials).status_code)
        challenge = self.client.post('/codex-bridge/device/challenge', json={'identity_id': self.credentials['identity_id']}).json()
        message = f"OFW-device-renew-v1:{challenge['workspace_id']}:{self.credentials['identity_id']}:{challenge['nonce']}".encode()
        bad = {'identity_id': self.credentials['identity_id'], 'nonce': challenge['nonce'],
               'signature': base64.b64encode(Ed25519PrivateKey.generate().sign(message)).decode()}
        self.assertEqual(403, self.client.post('/codex-bridge/device/renew', json=bad).status_code)
        good = {**bad, 'signature': base64.b64encode(private.sign(message)).decode()}
        rotated = self.client.post('/codex-bridge/device/renew', json=good)
        self.assertEqual(200, rotated.status_code, rotated.text)
        self.assertEqual(403, self.client.post('/codex-bridge/device/renew', json=good).status_code)
        self.assertEqual(403, self.client.post('/codex-bridge/session', json=self.credentials).status_code)
        current = {'identity_id': self.credentials['identity_id'], 'refresh_credential': rotated.json()['refresh_credential']}
        self.assertEqual(200, self.client.post('/codex-bridge/session', json=current).status_code)
        self.assertNotIn(current['refresh_credential'].encode(), (self.root / 'grants.sqlite3').read_bytes())
        self.assertEqual(200, self.call('POST', 'revoke/' + self.credentials['identity_id'], {}).status_code)
        self.assertEqual(403, self.client.post('/codex-bridge/device/challenge', json={'identity_id': current['identity_id']}).status_code)
        self.assertEqual(403, self.client.post('/codex-bridge/session', json=current).status_code)

    def test_confirmation_requires_local_origin_and_header(self):
        for h in ({}, {'X-Workbench-UI': '1', 'Origin': 'https://evil.example'}):
            self.assertEqual(403, self.client.get('/codex-bridge/connections', headers=h).status_code)
        with TestClient(self.client.app, client=('192.0.2.1', 2)) as remote:
            self.assertEqual(403, remote.post('/codex-bridge/pair', json={'client_name': 'x'}).status_code)

    def test_workspace_and_symlink_scope(self):
        self.assertEqual(403, self.call('GET', 'cases?workspace_id=another').status_code)
        (self.cases / 'alias').symlink_to(self.case)
        self.assertEqual(['lesson'], [c['name'] for c in self.call('GET', 'cases').json()['cases']])
        moved = self.root / 'moved'; self.case.rename(moved); self.case.symlink_to(moved)
        self.assertEqual(403, self.call('GET', 'cases/' + self.record['case_id']).status_code)

    def test_creation_idempotent_and_no_overwrite(self):
        request = {'name': 'new', 'request_id': 'create-one'}
        a = self.call('POST', 'cases', request); b = self.call('POST', 'cases', request)
        self.assertEqual(200, a.status_code, a.text); self.assertEqual(a.json(), b.json())
        self.assertEqual(409, self.call('POST', 'cases', {**request, 'request_id': 'other'}).status_code)
        self.assertEqual(422, self.call('POST', 'cases', {**request, 'name': '../escape'}).status_code)

    def test_state_is_latest_without_browser(self):
        self.assertEqual(1, self.call('GET', 'cases/' + self.record['case_id']).json()['controls']['end_time'])
        control = self.case / 'system/controlDict'; control.write_text(control.read_text().replace('endTime 1;', 'endTime 4;'))
        self.assertEqual(4, self.call('GET', 'cases/' + self.record['case_id']).json()['controls']['end_time'])
        self.assertEqual([], self.call('GET', 'views?case_id=' + self.record['case_id']).json()['views'])

    def test_preview_has_no_mutation_or_operation(self):
        before = case_access.revision(self.case)
        r = self.call('POST', 'execute', self.request(preview=True))
        self.assertEqual(200, r.status_code, r.text); self.assertEqual('not_executed', r.json()['status'])
        self.assertEqual(before, case_access.revision(self.case)); self.assertEqual([], service.operation_rows())

    def test_invalid_unknown_stale_rejected_before_writer(self):
        with patch.object(service, 'apply_control') as writer:
            for value in (0, -1, 'bad', True):
                r = self.call('POST', 'execute', self.request(action={'kind': 'set_controldict', 'field': 'end_time', 'value': value}))
                self.assertEqual(422, r.status_code, r.text)
            self.assertEqual(422, self.call('POST', 'execute', self.request(action={'kind': 'run_solver'})).status_code)
            self.assertEqual(422, self.call('POST', 'execute', self.request(action={'kind': 'invented'})).status_code)
            self.assertEqual(409, self.call('POST', 'execute', self.request(expected_revision='0' * 64)).status_code)
            writer.assert_not_called()

    def test_capability_rejection_precedes_mutation(self):
        from core.actions import ActionSupportResult
        missing = ActionSupportResult(False, 'missing_capability', 'set_controldict', 'test', ('x',), ('x',))
        with patch('core.actions.resolve_action_support', return_value=missing), patch.object(service, 'apply_control') as writer:
            r = self.call('POST', 'execute', self.request())
            self.assertEqual(422, r.status_code); self.assertEqual('missing_capability', r.json()['detail']['code']); writer.assert_not_called()

    def test_applied_operation_idempotent_and_recorded(self):
        def apply(case, action):
            control = case / 'system/controlDict'; control.write_text(control.read_text().replace('endTime 1;', 'endTime 2;'))
            return {'properties': {'end_time': 2}}
        request = self.request()
        with patch.object(service, 'apply_control', side_effect=apply) as writer:
            a = self.call('POST', 'execute', request); b = self.call('POST', 'execute', request)
            self.assertEqual('applied', a.json()['status']); self.assertEqual(a.json(), b.json()); self.assertEqual(1, writer.call_count)
        self.assertEqual(409, self.call('POST', 'execute', {**request, 'preview': True}).status_code)
        self.assertEqual(2, self.call('GET', 'cases/' + self.record['case_id']).json()['controls']['end_time'])

    def test_writer_failure_is_not_success(self):
        with patch.object(service, 'apply_control', side_effect=RuntimeError('secret detail')):
            data = self.call('POST', 'execute', self.request()).json()
        self.assertEqual('failed', data['status']); self.assertNotIn('secret detail', json.dumps(data))

    def test_error_after_mutation_reports_partial_failure_without_rollback_claim(self):
        def partial(case, action):
            control = case / 'system/controlDict'
            control.write_text(control.read_text().replace('endTime 1;', 'endTime 2;'))
            raise RuntimeError('after replace')
        with patch.object(service, 'apply_control', side_effect=partial):
            data = self.call('POST', 'execute', self.request()).json()
        self.assertEqual('partial_failure', data['status'])
        self.assertIn('no rollback', data['recovery'])

    def test_mesh_requires_confirmation_and_idempotent_job(self):
        request = self.request(action={'kind': 'generate_blockmesh'})
        with patch.object(service, 'mesh_preflight'), patch.object(service, 'start_mesh_job', return_value='job-one') as start:
            self.assertEqual(409, self.call('POST', 'execute', request).status_code)
            request['confirm'] = True
            a = self.call('POST', 'execute', request); b = self.call('POST', 'execute', request)
            self.assertEqual('running', a.json()['status']); self.assertEqual(a.json(), b.json()); start.assert_called_once()

    def test_results_and_decomposition_block_remeshing(self):
        for name in ('1e-06', 'processor0', 'processors4', 'processors4_0-1', 'postProcessing'):
            with self.subTest(directory=name):
                directory = self.case / name
                directory.mkdir()
                if name == '1e-06':
                    self.assertTrue(service.state(self.record['case_id'])['has_results'])
                with patch.object(service, 'mesh_preflight'), patch.object(service, 'start_mesh_job') as start:
                    response = self.call('POST', 'execute', self.request(action={'kind': 'generate_blockmesh'}, confirm=True))
                    self.assertEqual(409, response.status_code)
                    self.assertEqual('results_present', response.json()['detail']['code']); start.assert_not_called()
                directory.rmdir()

    def test_view_sessions_are_explicit_and_case_bound(self):
        cid = self.record['case_id']
        for vid in ('tab-one', 'tab-two'):
            self.assertEqual(200, self.call('PUT', 'views', {'view_id': vid, 'case_id': cid, 'view': {'source': vid}}, self.ui).status_code)
        self.assertEqual(2, len(self.call('GET', f'views?case_id={cid}').json()['views']))
        self.assertEqual('tab-one', self.call('GET', f'views/tab-one?case_id={cid}').json()['view']['source'])
        api._VIEWS['tab-one']['at'] = 0
        self.assertEqual(404, self.call('GET', f'views/tab-one?case_id={cid}').status_code)

    def test_input_allowlist_and_symlink(self):
        cid = self.record['case_id']
        self.assertEqual(403, self.call('GET', f'cases/{cid}/input?name=../../.env').status_code)
        secret = self.root / 'private'; secret.write_text('private')
        (self.case / 'system/fvSchemes').unlink()
        (self.case / 'system/fvSchemes').symlink_to(secret)
        self.assertEqual(403, self.call('GET', f'cases/{cid}/input?name=system/fvSchemes').status_code)

    def test_managed_boundary_data_is_read_only_and_receipt_scoped(self):
        cid = self.record['case_id']
        data = self.case / 'constant/boundaryData/boundary_xmin'
        (data / '0.02').mkdir(parents=True)
        (data / 'points').write_text('managed points')
        (data / '0.02/U').write_text('managed velocities')
        receipt = self.case / '.prepfoam/preparation.json'
        receipt.parent.mkdir()
        receipt.write_text(json.dumps({'native_files': {
            'constant/boundaryData/boundary_xmin/points': 'a' * 64,
            'constant/boundaryData/boundary_xmin/0.02/U': 'b' * 64,
        }}))
        for name, content in (('constant/boundaryData/boundary_xmin/points', 'managed points'),
                              ('constant/boundaryData/boundary_xmin/0.02/U', 'managed velocities')):
            response = self.client.get(f'/codex-bridge/cases/{cid}/input', params={'name': name}, headers=self.headers)
            self.assertEqual(200, response.status_code)
            self.assertEqual(content, response.json()['content'])
        (data / '0.02/U').write_text('external edit')
        response = self.client.get(f'/codex-bridge/cases/{cid}/input',
                                   params={'name': 'constant/boundaryData/boundary_xmin/0.02/U'}, headers=self.headers)
        self.assertEqual('external edit', response.json()['content'])
        for name in ('constant/boundaryData/boundary_xmin/0.03/U',
                     'constant/boundaryData/boundary_xmin/0.02/other',
                     'constant/boundaryData/boundary_xmin/../../system/controlDict'):
            response = self.client.get(f'/codex-bridge/cases/{cid}/input', params={'name': name}, headers=self.headers)
            self.assertEqual(403, response.status_code)
        (data / 'points').unlink()
        (data / 'points').symlink_to(self.root / 'private')
        self.assertEqual(403, self.client.get(f'/codex-bridge/cases/{cid}/input',
            params={'name': 'constant/boundaryData/boundary_xmin/points'}, headers=self.headers).status_code)

    def test_context_references_are_read_only_scoped_bounded_and_withdrawable(self):
        cid = self.record['case_id']
        before = case_access.revision(self.case)
        reference = {'kind': 'dimension', 'id': 'width', 'value': 1, 'unit': 'm',
                     'input_revision': before, 'case_id': cid, 'state': 'browser_observation'}
        payload = {'view_id': 'dimension-tab', 'case_id': cid, 'view': {'references': [reference]}}
        with patch.object(service, 'apply_control') as writer, patch.object(service, 'start_mesh_job') as mesh:
            self.assertEqual(200, self.call('PUT', 'views', payload, self.ui).status_code)
            result = self.call('GET', f'views/dimension-tab?case_id={cid}')
            self.assertEqual([reference], result.json()['view']['references'])
            self.assertIsNone(result.json()['image_data_url'])
            other = self.cases / 'other'; create_mesh_smoke(other)
            other_id = service.bind_case(other)['case_id']
            self.assertEqual(404, self.call('GET', f'views/dimension-tab?case_id={other_id}').status_code)
            self.assertEqual(403, self.call('DELETE', 'views/dimension-tab').status_code)
            self.assertEqual(422, self.call('PUT', 'views', {**payload, 'view': {'text': 'x' * 64001}}, self.ui).status_code)
            self.assertEqual(200, self.call('DELETE', 'views/dimension-tab', headers=self.ui).status_code)
            self.assertEqual(404, self.call('GET', f'views/dimension-tab?case_id={cid}').status_code)
            self.assertEqual(200, self.call('DELETE', 'views/dimension-tab', headers=self.ui).status_code)
            writer.assert_not_called(); mesh.assert_not_called()
        self.assertEqual(before, case_access.revision(self.case))
        self.assertEqual([], service.operation_rows())

    def test_v1_connection_retired(self):
        self.assertEqual(410, self.client.post('/codex-bridge/connect').status_code)

    def test_foreign_job_cannot_be_cancelled(self):
        self.assertEqual(404, self.call('POST', 'jobs/unknown/cancel', {}).status_code)

    def test_busy_case_rejects_before_mutation(self):
        jobs.new(str(self.case), str(self.case / 'log.test'), kind='test')
        with patch.object(service, 'apply_control') as writer:
            self.assertEqual(409, self.call('POST', 'execute', self.request()).status_code)
            writer.assert_not_called()

    def test_single_action_contract_rejects_batches(self):
        self.assertEqual(422, self.call('POST', 'execute', self.request(action=[{'kind': 'set_controldict'}])).status_code)
        self.assertEqual([], service.operation_rows())

    def test_mesh_seed_trust_does_not_impersonate_tutorial(self):
        request = {'name': 'seed', 'request_id': 'seed'}
        self.call('POST', 'cases', request)
        case = self.cases / 'seed'
        self.assertTrue(blockmesh_import.is_curated_case(case))
        entry = json.loads((self.root / 'trust.json').read_text())['cases'][str(case)]
        self.assertEqual('workbench-mesh-smoke-v1', entry['template_id'])
        self.assertFalse((case / '.prepfoam_tutorial.json').exists())
        from core.plugin_case_seed import BLOCK
        block = case / 'system/blockMeshDict'
        self.assertIn('    inlet\n    {\n        type patch;', block.read_text())
        block.write_text(BLOCK)
        self.assertTrue(blockmesh_import.is_curated_case(case))
        block.write_text('different')
        self.assertFalse(blockmesh_import.is_curated_case(case))

    def test_geometry_reads_are_authorized_case_scoped_and_sidecar_revision_excludes_drafts(self):
        from core import geometry_studio
        start = case_access.revision(self.case)
        root = self.case / 'geometry'; (root / 'sessions' / ('gs_' + 'a' * 32)).mkdir(parents=True)
        (root / 'sessions' / ('gs_' + 'a' * 32) / 'session.json').write_text('{}')
        self.assertEqual(case_access.revision(self.case), start)
        with patch.object(geometry_studio, 'adapters', return_value={'build123d': type('Kernel', (), {'get_capabilities': lambda self: {'available': False, 'reason': 'fixture'}})()}):
            result = self.call('GET', f"cases/{self.record['case_id']}/geometry")
        self.assertEqual(result.status_code, 200, result.text)
        self.assertIsNone(result.json()['active']['revision'])
        self.assertFalse(result.json()['capabilities']['available'])
        self.assertEqual(result.json()['sessions'][0]['status'], 'unreadable')
        self.assertEqual(self.client.get(f"/codex-bridge/cases/{self.record['case_id']}/geometry").status_code, 403)
        self.assertEqual(self.call('GET', 'cases/outside/geometry').status_code, 404)
        (root / 'active.json').write_text(json.dumps({'revision': 'r000001', 'geometry_hash': 'a' * 64}))
        adopted = case_access.revision(self.case)
        self.assertNotEqual(adopted, start)
        (root / 'sessions' / ('gs_' + 'a' * 32) / 'session.json').write_text('{"edited": true}')
        self.assertEqual(case_access.revision(self.case), adopted)

    def test_revision_cache_detects_same_size_external_edits(self):
        before = case_access.revision(self.case)
        control = self.case / 'system/controlDict'
        stamp = control.stat().st_mtime_ns
        control.write_text(control.read_text().replace('endTime 1', 'endTime 2'))
        os.utime(control, ns=(stamp, stamp))
        self.assertNotEqual(before, case_access.revision(self.case))

    def test_shared_input_history_for_editor_and_authenticated_edits(self):
        case_path = str(self.case)
        endpoint = f"cases/{self.record['case_id']}"
        baseline = self.client.get('/codex-bridge/binding', headers=self.ui, params={'case_path': case_path}).json()
        self.assertEqual(baseline['input_changes']['events'], [])
        control = self.case / 'system/controlDict'
        control.write_text(control.read_text() + '\n// External editor saved this line.\n')
        external = self.call('GET', endpoint).json()
        row = external['input_changes']['events'][0]
        self.assertEqual((row['before_revision'], row['revision']), (baseline['revision'], external['revision']))
        change = row['files'][0]
        self.assertEqual((change['path'], change['origin'], change['status']), ('system/controlDict', 'external', 'modified'))
        self.assertIn('+// External editor saved this line.', change['diff'])

        data = self.request(expected_revision=external['revision'], request_id='change-preview', preview=True,
                            action={'kind': 'edit_case_inputs', 'files': {'system/controlDict': control.read_text() + '// Codex saved this line.\n'}})
        preview = self.call('POST', 'execute', data)
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(self.call('GET', endpoint).json()['input_changes'], external['input_changes'])
        data.update(request_id='change-apply', preview=False)
        data['action']['preview_id'] = preview.json()['preview_id']
        applied = self.call('POST', 'execute', data)
        self.assertEqual(applied.status_code, 200, applied.text)
        codex_view = self.call('GET', endpoint).json()
        browser_view = self.client.get('/codex-bridge/binding', headers=self.ui, params={'case_path': case_path}).json()
        self.assertEqual(codex_view['input_changes'], browser_view['input_changes'])
        events = codex_view['input_changes']['events']
        control_changes = [next(file for file in event['files'] if file['path'] == 'system/controlDict') for event in events]
        self.assertEqual([change['origin'] for change in control_changes], ['codex', 'external'])
        self.assertIn('+// Codex saved this line.', control_changes[0]['diff'])
        self.assertEqual(self.client.get('/codex-bridge/' + endpoint).status_code, 403)

    def test_checkpoint_tracks_only_its_own_sidecar_as_workbench(self):
        from api.case import checkpoint_workflow, WorkflowCheckpointRequest
        from core.input_changes import observe_inputs

        observe_inputs(self.case)
        control = self.case / 'system/controlDict'
        control.write_text(control.read_text() + '\n// Saved by the editor before the checkpoint.\n')
        req = WorkflowCheckpointRequest(case_path=str(self.case), workflow={'caseName': self.case.name},
                                        label='case loaded', expected_revision=case_access.revision(self.case))
        receipt = checkpoint_workflow(req)
        history = observe_inputs(self.case)
        self.assertEqual(receipt['saved_revision'], history['revision'])
        rows = [[(f['path'], f['origin']) for f in event['files']] for event in history['events']]
        self.assertEqual(rows, [[('.viscfd_metadata.json', 'workbench')], [('system/controlDict', 'external')]])
        self.assertIn('+// Saved by the editor', history['events'][1]['files'][0]['diff'])

    def test_ui_checkpoint_uses_same_revision_guard(self):
        from api.case import checkpoint_workflow, WorkflowCheckpointRequest
        from fastapi import HTTPException
        with patch('api.case._checkpoint_workflow') as writer:
            with self.assertRaises(HTTPException) as error:
                checkpoint_workflow(WorkflowCheckpointRequest(case_path=str(self.case), workflow={}, expected_revision='0' * 64))
            self.assertEqual(409, error.exception.status_code); writer.assert_not_called()

    def test_ui_properties_uses_same_revision_guard(self):
        from api.solver import write_source_properties, SourcePropertiesRequest
        from fastapi import HTTPException
        with patch('api.solver._write_source_properties_locked') as writer:
            with self.assertRaises(HTTPException) as error:
                write_source_properties(SourcePropertiesRequest(case_path=str(self.case), name='controlDict', properties={'end_time': 4}, expected_revision='0' * 64))
            self.assertEqual(409, error.exception.status_code); writer.assert_not_called()

    def test_operation_crash_is_unknown_and_never_replayed(self):
        request = self.request(preview=False, confirm=False)
        with service.db() as c:
            service.put(c, 'operation', self.credentials['identity_id'] + ':request-one', {
                'operation_id': 'unfinished', 'identity_id': self.credentials['identity_id'], 'case_id': self.record['case_id'], 'request': request, 'status': 'started', 'at': time.time()})
        with patch.object(service, 'apply_control') as writer:
            self.assertEqual('unknown', self.call('POST', 'execute', request).json()['status'])
            writer.assert_not_called()

    def test_other_grant_cannot_cancel_owned_job(self):
        job = jobs.new(str(self.case), str(self.case / 'log.mesh'), kind='plugin-blockmesh')
        with service.db() as c:
            service.put(c, 'operation', 'other:job', {'identity_id': 'other', 'job_id': job.id, 'status': 'running', 'at': time.time()})
        self.assertEqual(403, self.call('POST', 'jobs/' + job.id + '/cancel', {}).status_code)

    def test_cancel_validates_worker_identity_before_signal(self):
        job = jobs.JobRecord('owned', 'running', str(self.case / 'log.mesh'), str(self.case), time.time(), process_pid=12345, extra={'worker_start_ticks': 99})
        process = jobs._ProcessInfo(12345, 100, 'S', str(self.case), 'plugin_mesh_job.py owned')
        with patch.object(api, 'owned_job', return_value=job), patch.object(jobs, '_process_info', return_value=process), patch.object(api.os, 'kill') as kill:
            self.assertEqual(409, self.call('POST', 'jobs/owned/cancel', {}).status_code)
            kill.assert_not_called()

    def test_reconstructed_router_retains_identity_and_case(self):
        fresh = FastAPI(); fresh.include_router(api.router)
        with TestClient(fresh, client=('127.0.0.1', 50000)) as other:
            self.assertEqual(200, other.post('/codex-bridge/session', json=self.credentials).status_code)
            self.assertEqual(self.record['case_id'], other.get('/codex-bridge/cases', headers=self.headers).json()['cases'][0]['case_id'])


if __name__ == '__main__':
    unittest.main()
