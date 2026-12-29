"""Portable contract checks. They never install a runtime or execute OpenFOAM."""
from concurrent.futures import ThreadPoolExecutor
import os
from threading import Event
import unittest
from unittest.mock import patch, Mock

from tests import test_channel_teaching as teaching
from tests import test_codex_bridge as helpers
from core import case_access, case_preparation, channel_host as host, channel_verification as channel, jobs
from core import project_environment
from core import openfoam_compatibility, plugin_workspace as store, solvers


class ChannelVerificationTests(unittest.TestCase):
    setUp = teaching.ChannelTeachingEndpointTests.setUp
    pair = helpers.CodexBridgeTests.pair
    call = helpers.CodexBridgeTests.call
    request = helpers.CodexBridgeTests.request
    create = teaching.ChannelTeachingEndpointTests.create
    prepare = teaching.ChannelTeachingEndpointTests.execute

    def operation(self, mode='preview', preview_hash='', **kwargs):
        return self.request(action={'kind': 'channel_verification', 'command': {
            'mode': mode, 'preview_hash': preview_hash}},
            preview=mode != 'start', confirm=mode == 'start', **kwargs)

    def test_load_identifies_channel_before_binding_and_preparation(self):
        from api import case as case_api
        sample = self.create('first-load', 'channel-teaching', 'constant_uniform')
        path = self.cases / sample['name']
        self.assertFalse((path / 'system/controlDict').exists())
        with patch.object(case_api, 'CASES_ROOT', self.cases):
            loaded = case_api.load_case(case_api.LoadRequest(case_path=str(path)))
        self.assertIs(loaded.workflow_patch['caseStatus']['channel_verification'], True)
        self.assertIs(store.state(sample['case_id'])['case_status']['channel_verification'], True)
        self.assertFalse((path / 'system/controlDict').exists())

    def test_public_probe_bootstraps_once_and_follows_the_active_workspace(self):
        original = store.workspace()['workspace_id']
        with patch.dict(os.environ, {'PREPFOAM_PLUGIN_DB': str(self.root / 'fresh #1.sqlite3')}):
            first = self.client.get('/codex-bridge/info').json()['workspace_id']
            self.assertNotEqual(first, original)
            self.assertEqual(first, store.workspace()['workspace_id'])
            self.assertEqual(first, self.client.get('/codex-bridge/info').json()['workspace_id'])
        self.assertEqual(original, self.client.get('/codex-bridge/info').json()['workspace_id'])

    def test_identity_probes_finish_during_serialized_preview_and_apply(self):
        sample = self.create('slow-channel', 'channel-teaching', 'constant_uniform')
        folder = self.cases / sample['name']
        selection = project_environment.Selection(runtime_id='fixture', capabilities=['native-flow'])
        env = project_environment.preview(folder, selection)
        project_environment.save(folder, selection, project_environment.document_revision(b''),
                                 env['case_revision'], env['preview_hash'])
        request = dict(case_id=sample['case_id'], expected_revision=case_access.revision(folder),
                       action={'kind': 'prepare_case'}, request_id='slow-preview', preview=True)
        workspace_id = store.workspace()['workspace_id']
        validate = case_preparation.validate_native

        def pause_validation(*args):
            entered.set()
            if not release.wait(10):
                raise AssertionError('Preparation test did not release its validation barrier')
            return validate(*args)

        # Share one ASGI event loop. Both health probes must complete while
        # the in-flight mutation still owns the existing operation lock.
        with self.client, ThreadPoolExecutor(max_workers=3) as pool, \
                patch.object(case_preparation, 'validate_native', side_effect=pause_validation):
            for preview in (True, False):
                entered, release = Event(), Event()
                pending = pool.submit(self.call, 'POST', 'execute', request)
                try:
                    self.assertTrue(entered.wait(5))
                    if case_access.operation_lock.acquire(blocking=False):
                        case_access.operation_lock.release()
                        self.fail('Preparation lost its serialization guard')
                    probes = [pool.submit(self.client.get, '/codex-bridge/info') for _ in range(2)]
                    for probe in probes:
                        response = probe.result(timeout=3)
                        self.assertEqual(response.status_code, 200)
                        self.assertEqual(response.json()['workspace_id'], workspace_id)
                        self.assertEqual(response.json()['protocol'], store.PROTOCOL)
                    self.assertFalse(pending.done())
                finally:
                    release.set()
                result = pending.result(timeout=5)
                self.assertEqual(result.status_code, 200, result.text)
                if preview:
                    self.assertFalse((folder / 'system/controlDict').exists())
                    request = {**request, 'preview': False, 'request_id': 'slow-apply',
                               'action': {'kind': 'prepare_case', 'preview_id': result.json()['preview_id']}}
                else:
                    self.assertEqual(result.json()['status'], 'applied')
                    self.assertTrue((folder / 'system/controlDict').is_file())

    def test_denial_shared_by_ui_plugin_and_catalog_and_no_environment_override(self):
        with patch.dict(os.environ, {'PREPFOAM_CHANNEL_REVIEW': 'a' * 64}), patch.object(channel, '_stage') as stage:
            catalog = self.call('GET', 'catalog?case_id=' + self.record['case_id']).json()
            availability = catalog['action_availability']['channel_verification']
            self.assertFalse(availability['executable'])
            self.assertEqual('reviewed_channel_host_required', availability['reason'])
            for headers in (self.ui, self.headers):
                request = self.operation()
                preview = self.call('POST', 'execute', request, headers)
                self.assertEqual(200, preview.status_code, preview.text)
                plan = preview.json()['plan']
                self.assertFalse(plan['admission']['can_queue'])
                self.assertEqual(availability['reason'], plan['admission']['reason'])
                self.assertEqual([['blockMesh'], ['checkMesh', '-allGeometry', '-allTopology'], ['pimpleFoam']], plan['commands'])
                start = self.operation('start', plan['preview_hash'])
                denied = self.call('POST', 'execute', start, headers)
                self.assertEqual(422, denied.status_code)
                self.assertEqual(availability['reason'], denied.json()['detail']['code'])
            self.assertEqual([], jobs.all_jobs())
            stage.assert_not_called()

    def test_policy_is_not_part_of_the_action_schema(self):
        for key in ('root', 'runtime', 'files', 'commands', 'wall_seconds', 'review_sha256'):
            request = self.operation()
            request['action']['command'][key] = 'custom'
            rejected = self.call('POST', 'execute', request)
            self.assertEqual(422, rejected.status_code)
            self.assertEqual('invalid_action', rejected.json()['detail']['code'])
        with self.assertRaises(ValueError):
            host.install({'review_sha256': 'a' * 64})
        review = host.Review(('lesson',), 'a' * 64)
        with patch.object(host, 'inspect', return_value={'review_sha256': 'b' * 64}):
            with self.assertRaises(ValueError):
                host.install(review)
        self.assertIsNone(host.reviewed(self.case))
        with patch.object(host, '_review', review):
            self.assertIs(host.reviewed(self.case), review)
            self.assertIsNone(host.reviewed(self.root / self.case.name))
            self.assertIsNone(host.reviewed(self.cases / 'different'))

    def test_shutdown_revokes_review_and_signals_only_local_events(self):
        stop = Mock()
        with patch.object(host, '_review', host.Review(('lesson',), 'a' * 64)), \
                patch.dict(channel._stops, {'local': stop}):
            self.assertIsNotNone(host.reviewed(self.case))
            channel.shutdown()
            self.assertIsNone(host.reviewed(self.case))
            stop.set.assert_called_once_with()

    def test_prepared_template_is_exact_and_requires_matching_host(self):
        with patch.object(host, 'reviewed', return_value=Mock()) as reviewed:
            self.assertEqual('channel_template_required', channel.admission(self.case))
            sample = self.create('uniform-demo', 'channel-teaching', 'constant_uniform')
            case = self.cases / sample['name']
            self.assertEqual('channel_environment_required', channel.admission(case))
            self.prepare(sample, {'kind': 'prepare_case'}, 'prepare-constant')
            with patch.object(openfoam_compatibility, 'runtime_roots', return_value={'fixture': solvers.V2206_ROOT}):
                reviewed.return_value.verify.side_effect = ValueError('review changed')
                self.assertEqual('channel_review_changed', channel.admission(case))
            control = case / 'system/controlDict'
            untouched = control.read_bytes()
            control.write_bytes(untouched + b' ')
            self.assertEqual('channel_inputs_changed', channel.admission(case))
            control.write_bytes(untouched)
            extra = case / 'system/extra'
            extra.write_text('unexpected input')
            self.assertEqual('channel_inputs_changed', channel.admission(case))
            extra.unlink()
            control.rename(self.root / 'saved')
            control.symlink_to(self.root / 'saved')
            self.assertEqual('channel_inputs_changed', channel.admission(case))
            self.assertEqual([], jobs.all_jobs())

    def test_explicit_confirmation_revision_and_preview_guard_before_queue(self):
        with patch.object(channel, 'admission', return_value=None):
            preview = self.call('POST', 'execute', self.operation()).json()['plan']
            self.assertTrue(preview['admission']['can_queue'])
            request = self.operation('start', preview['preview_hash'])
            for change, code in (({'confirm': False}, 'confirmation_required'),
                                 ({'expected_revision': 'a' * 64}, 'revision_conflict'),
                                 ({'action': self.operation('start', 'f' * 64)['action']}, 'preview_changed')):
                response = self.call('POST', 'execute', {**request, **change})
                self.assertEqual(409, response.status_code)
                self.assertEqual(code, response.json()['detail']['code'])
            self.assertEqual([], jobs.all_jobs())

    def test_queue_recovery_scope_cancel_and_spent_preview(self):
        identity = self.credentials['identity_id']
        (self.cases / '.prepfoam').mkdir(exist_ok=True)
        with patch.object(channel, 'admission', return_value=None), \
                patch.object(host, 'reviewed', return_value=Mock(review_sha256='a' * 64)), \
                patch.object(channel, '_stage') as stage:
            request = self.operation('start', channel.plan(self.case)['preview_hash'])
            # Hold the supervisor at the queue until owner and cancellation
            # checks have completed. The worker must not reach a native stage.
            with patch.object(channel.threading, 'Thread') as thread:
                queued = store.execute(identity, request)
            job, stop, review, stream = thread.call_args.kwargs['args']
            endpoint = 'jobs/' + job.id
            try:
                self.assertEqual('queued', queued['status'])
                self.assertEqual(job.id, store.execute(identity, request)['job_id'])
                self.assertEqual(job.id, self.call('GET', 'requests/request-one').json()['job_id'])
                self.assertEqual('queued', self.call('GET', endpoint, headers=self.ui).json()['status'])
                other = {'Authorization': 'Bearer ' + self.pair()[1]}
                self.assertEqual(403, self.call('GET', endpoint, headers=other).status_code)
                self.assertEqual(403, self.call('POST', endpoint + '/cancel', {}, other).status_code)
                self.assertFalse(stop.is_set())
                self.assertEqual('cancellation_requested', self.call('POST', endpoint + '/cancel', {}).json()['status'])
                self.assertTrue(stop.is_set())
            finally:
                stop.set()
                channel._worker(job, stop, review, stream)
            stage.assert_not_called()
            self.assertTrue(stream.closed)
            self.assertFalse(channel._slot.locked())
            self.assertEqual('cancelled', self.call('GET', endpoint).json()['status'])
            self.assertEqual('cancelled', self.call('GET', 'requests/request-one').json()['status'])
            self.assertFalse((self.case / channel.RELATIVE / job.id).exists())
            replay = self.call('POST', 'execute', {**request, 'request_id': 'spent'})
            self.assertEqual(409, replay.status_code)
            self.assertEqual('preview_changed', replay.json()['detail']['code'])
            self.assertEqual(1, len(jobs.all_jobs()))

    def test_no_success_from_intermediate_log_after_owner_exits(self):
        path = self.root / 'log'
        path.write_text('Mesh OK.\nEnd\n')
        job = jobs.new(str(self.case), str(path), kind=channel.KIND)
        with jobs._REGISTRY._connect() as db:
            db.execute('UPDATE jobs SET owner_pid=NULL WHERE id=?', (job.id,))
        observed = jobs.get(job.id)
        self.assertEqual('failed', observed.status)
        self.assertIn('supervisor exited', observed.error)

    def test_return_code_zero_alone_never_proves_completion(self):
        for log in ('Mesh OK.\nEnd', 'cells: 575\nMesh OK.\nEnd',
                    'cells: 576\nMesh OK.\nFailed 1 mesh checks.\nEnd',
                    'cells: 576\nMesh OK.\nFOAM FATAL ERROR\nEnd'):
            with self.assertRaises(ValueError):
                channel._validate(self.root, {}, 'checkMesh', log)
        with self.assertRaises(ValueError):
            channel._validate(self.root, {}, 'pimpleFoam', 'Time = 0.04\nEnd')
        times = ''.join(f'Time = {i/200:g}\n' for i in range(1, 9))
        with self.assertRaises(FileNotFoundError):
            channel._validate(self.root, {}, 'pimpleFoam', times + 'End')
        self.assertEqual([], jobs.all_jobs())
