import unittest
import time
from unittest.mock import patch

from tests import test_codex_bridge as baseline
from core import interaction_sessions as sessions, plugin_workspace as store, case_access


class InteractionTests(unittest.TestCase):
    setUp = baseline.CodexBridgeTests.setUp
    call = baseline.CodexBridgeTests.call
    pair = baseline.CodexBridgeTests.pair
    request = baseline.CodexBridgeTests.request

    def begin(self, name='task', ui=None, headers=None):
        response = self.call('POST', 'interactions', {'request_id': name, 'ui_session_id': ui}, headers=headers)
        self.assertEqual(200, response.status_code, response.text)
        return response.json()

    def page(self, task=None, name='tab', doc='document', **extra):
        data = {'ui_session_id': name, 'page_instance': doc, **extra}
        if task:
            data['client_session_id'] = task['client_session_id']
        response = self.call('POST', 'ui/register', data, headers=self.ui)
        self.assertEqual(200, response.status_code, response.text)
        return {'ui_session_id': name, 'page_instance': doc}

    def state(self, task):
        response = self.call('GET', 'interactions/' + task['client_session_id'])
        self.assertEqual(200, response.status_code, response.text)
        return response.json()

    def present(self, task, command='show', case_id=None):
        value = self.state(task)
        data = {'client_session_id': task['client_session_id'], 'binding_version': value['binding_version'],
                'case_id': case_id or self.record['case_id'], 'command_id': command}
        response = self.call('POST', 'present', data)
        self.assertEqual(200, response.status_code, response.text)
        return data

    def poll(self, page, dirty=False):
        response = self.call('POST', 'ui/poll', {**page, 'dirty': dirty}, headers={**self.ui, 'X-Workbench-Review': '1'})
        self.assertEqual(200, response.status_code, response.text)
        return response.json()

    def ack(self, page, snapshot, status='synced', **extra):
        return self.call('POST', 'ui/ack', {**page, 'binding_version': snapshot['binding']['binding_version'],
            'case_id': snapshot['saved']['case_id'], 'revision': snapshot['saved']['revision'],
            'sequence': snapshot['event']['sequence'], 'ui_status': status, **extra}, headers=self.ui)

    def ready(self):
        task = self.begin(); page = self.page(task); self.present(task)
        snapshot = self.poll(page)
        self.assertEqual(200, self.ack(page, snapshot).status_code)
        return task, page, snapshot

    def test_result_reads_match_only_the_acknowledged_case_and_revision(self):
        task, page, snapshot = self.ready()
        revision = snapshot['saved']['revision']
        payload = {'case_id': self.record['case_id'], 'expected_revision': revision, 'preview': True,
                   'request_id': 'read-active', 'action': {'kind': 'post_processing', 'command': {'mode': 'catalog'}},
                   'interaction': {'client_session_id': task['client_session_id'],
                                   'binding_version': snapshot['binding']['binding_version']}}
        def read(**changes):
            response = self.call('POST', 'execute', {**payload, **changes})
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()

        result = read()
        self.assertEqual(result['ui_status'], 'synced')
        self.assertEqual(result['case_id'], result['displayed_case_id'])
        self.assertEqual(result['revision'], revision)
        self.assertEqual(result['saved_revision'], result['displayed_revision'])
        self.assertFalse(result['case_inputs_changed'])
        self.poll(page, dirty=True)
        self.assertEqual(read(request_id='read-dirty')['ui_status'], 'conflict')
        stale = self.call('POST', 'execute', {**payload, 'request_id': 'read-stale', 'expected_revision': '0'*64})
        self.assertEqual(stale.status_code, 409, stale.text)

    def review(self, task, target='mesh', kind='focus_section', command_id='step', **params):
        current = self.state(task)
        data = dict(client_session_id=task['client_session_id'], binding_version=current['binding_version'],
                    case_id=self.record['case_id'], command_id=command_id, target=target, kind=kind,
                    step=dict(revision=current['saved_revision'], intent='Inspect ' + target, **params))
        return self.call('POST', 'present', data)

    def decide(self, page, snapshot, action):
        data = {**page, 'binding_version': snapshot['binding']['binding_version'], 'action': action}
        return self.call('POST', 'ui/follow', data, headers=self.ui)

    def test_idle_polls_reuse_diffs_but_refresh_results_and_external_inputs(self):
        _, page, initial = self.ready()
        with patch.object(sessions, '_event_hashes', wraps=sessions._event_hashes) as measure:
            (self.case / '0.125').mkdir()
            same = self.poll(page)
            self.assertEqual(initial['event'], same['event'])
            self.assertTrue(same['saved']['has_results'])
            measure.assert_not_called()
            control = self.case / 'system/controlDict'
            control.write_text(control.read_text() + '\n// external edit\n')
            changed = self.poll(page)
            self.assertIn('system/controlDict', changed['event']['changed_files'])
            self.assertGreater(changed['event']['sequence'], initial['event']['sequence'])
            self.assertNotIn('input_hashes', changed['event'])
            self.assertEqual(changed['event'], self.poll(page)['event'])
            measure.assert_called_once()

    def test_step_needs_page_consent_and_exact_display(self):
        task, page, _ = self.ready()
        self.assertEqual('paused', self.review(task).json()['ui_status'])
        self.assertIsNone(self.call('POST', 'ui/poll', page, headers=self.ui).json()['binding'])
        waiting = self.poll(page)
        selection = dict(node='mesh_overview', view='mesh')
        self.assertEqual(409, self.ack(page, waiting, selection=selection).status_code)
        self.assertEqual(409, self.review(task, 'solver', command_id='other').status_code)
        self.assertEqual(200, self.decide(page, waiting, 'once').status_code)
        active = self.poll(page)
        self.assertEqual(409, self.ack(page, active).status_code)
        self.assertEqual(409, self.ack(page, active, selection={**selection, 'view': 'geometry'}).status_code)
        self.assertEqual(200, self.ack(page, active, selection=selection).status_code)
        done = self.state(task)
        self.assertEqual('synced', done['ui_status'])
        self.assertEqual('paused', done['follow']['mode'])
        self.assertEqual('mesh_overview', done['follow']['shown']['selection']['node'])
        self.assertEqual('paused', self.review(task, 'solver', command_id='next').json()['ui_status'])

    def test_pause_invalidates_late_ack_and_takeover_stops_follow(self):
        task, page, _ = self.ready()
        self.review(task)
        self.decide(page, self.poll(page), 'follow')
        active = self.poll(page)
        self.assertEqual(200, self.decide(page, active, 'pause').status_code)
        self.assertEqual(409, self.ack(page, active, selection=dict(node='mesh_overview', view='mesh')).status_code)
        self.assertEqual(200, self.decide(page, self.poll(page), 'follow').status_code)
        self.assertEqual(200, self.decide(page, self.poll(page), 'takeover').status_code)
        self.assertIsNone(self.state(task)['command'])
        self.assertEqual(409, self.review(task, command_id='again').status_code)
        self.assertEqual(409, self.decide(page, self.poll(page, dirty=True), 'follow').status_code)
        self.decide(page, self.poll(page), 'follow')
        self.assertEqual(200, self.review(task, command_id='new').status_code)
        self.assertEqual('manual', self.poll(page, dirty=True)['binding']['follow']['mode'])
        self.assertIsNone(self.state(task)['command'])

    def test_supervised_page_rejects_new_case_before_creation(self):
        task, page, _ = self.ready()
        self.review(task)
        self.decide(page, self.poll(page), 'follow')
        active = self.poll(page)
        self.assertEqual(200, self.ack(page, active, selection=dict(node='mesh_overview', view='mesh')).status_code)
        req = {'name': 'unexpected', 'preset': 'blank', 'request_id': 'new',
               'interaction': {'client_session_id': task['client_session_id'],
                               'binding_version': active['binding']['binding_version']}}
        self.assertEqual(409, self.call('POST', 'cases', req).status_code)
        self.assertFalse((self.cases / 'unexpected').exists())

    def test_external_edit_cancels_supervised_selection(self):
        task, page, _ = self.ready()
        self.review(task)
        self.decide(page, self.poll(page), 'follow')
        stale = self.poll(page)
        path = self.case / 'system/controlDict'
        path.write_text(path.read_text().replace('endTime 1;', 'endTime 5;'))
        current = self.poll(page)
        self.assertIsNone(current['binding']['command'])
        self.assertEqual('manual', current['binding']['follow']['mode'])
        self.assertEqual(409, self.ack(page, stale, selection=dict(node='mesh_overview', view='mesh')).status_code)

    def test_rotor_patch_needs_both_faces_and_correct_normal(self):
        task, page, snapshot = self.ready()
        faces = [dict(face_id=key, surface_type='Plane', normal=[1, 0, 0]) for key in ['f1', 'f2', 'end']]
        params = dict(modules=[dict(faces=faces)], rotor37_faces=dict(blade=['f2','f1'], outlet=['end']))
        saved = snapshot['saved']
        saved['workflow']['geometry'] = dict(params=params, patches=['blade', 'outlet'])
        with patch.object(store, 'state', return_value=saved):
            params['rotor37_faces']['blade'] = ['f1']
            self.assertEqual(409, self.review(task, 'blade', 'focus_boundary').status_code)
            params['rotor37_faces']['blade'] = ['f2', 'f1']
            self.assertEqual(200, self.review(task, 'blade', 'focus_boundary').status_code)
            self.decide(page, self.poll(page), 'follow')
            active = self.poll(page)
            selection = dict(node='bc_blade', patch='blade', view='geometry', face_ids=['f1'])
            self.assertEqual(409, self.ack(page, active, selection=selection).status_code)
            selection['face_ids'].append('f2')
            self.assertEqual(200, self.ack(page, active, selection=selection).status_code)
            self.assertEqual(200, self.review(task, 'outlet', 'focus_boundary', 'wrong', expected_normal='-X').status_code)
            active = self.poll(page)
            selection = dict(node='bc_outlet', patch='outlet', view='geometry', face_ids=['end'], normal='+X')
            self.assertEqual(409, self.ack(page, active, selection=selection).status_code)
            self.assertEqual(200, self.ack(page, active, 'failed', detail='Expected -X', selection=selection).status_code)
            self.assertEqual('+X', self.state(task)['follow']['observed']['normal'])
            self.assertNotIn('shown', self.state(task)['follow'])
            self.assertEqual('failed', self.state(task)['ui_status'])
            self.assertEqual('paused', self.state(task)['follow']['mode'])

    def test_homepage_registers_without_case_or_view(self):
        page = self.page()
        self.assertIsNone(self.poll(page)['binding'])
        pages = self.call('GET', 'ui-sessions').json()['pages']
        self.assertEqual('tab', pages[0]['ui_session_id'])
        task = self.begin(ui='tab'); self.present(task)
        self.assertEqual(self.record['case_id'], self.poll(page)['saved']['case_id'])
        self.assertEqual([], self.call('GET', 'views?case_id=' + self.record['case_id']).json()['views'])
        self.assertEqual('pending', self.state(task)['ui_status'])

    def test_explicit_render_ack_not_heartbeat_means_synced(self):
        task, page, snap = self.ready()
        self.assertEqual('synced', self.state(task)['ui_status'])
        self.assertEqual(snap['saved']['revision'], self.state(task)['displayed_revision'])
        self.poll(page, dirty=True)
        self.assertEqual('conflict', self.state(task)['ui_status'])

    def test_session_id_is_not_authorization_and_owner_is_checked(self):
        task = self.begin()
        with patch.object(sessions, 'observe') as observe:
            self.assertEqual(403, self.client.get('/codex-bridge/interactions/' + task['client_session_id']).status_code)
            _, token = self.pair()
            self.assertEqual(403, self.call('GET', 'interactions/' + task['client_session_id'], headers={'Authorization': 'Bearer ' + token}).status_code)
            observe.assert_not_called()

    def test_failed_new_revision_retains_last_successful_display_evidence(self):
        task, page, old = self.ready()
        displayed = self.state(task)
        target = store.resolve_case(self.record['case_id']) / 'system/controlDict'
        target.write_text(target.read_text().replace('endTime 1;', 'endTime 2;'))
        fresh = self.poll(page)
        self.assertNotEqual(old['saved']['revision'], fresh['saved']['revision'])
        self.assertEqual(200, self.ack(page, fresh, 'failed').status_code)
        failed = self.state(task)
        self.assertEqual('failed', failed['ui_status'])
        self.assertEqual(fresh['saved']['revision'], failed['saved_revision'])
        self.assertEqual(displayed['displayed_revision'], failed['displayed_revision'])
        self.assertEqual(displayed['displayed_at'], failed['displayed_at'])
        self.assertEqual(200, self.ack(page, fresh).status_code)
        self.assertEqual(fresh['saved']['revision'], self.state(task)['displayed_revision'])

    def test_two_tasks_and_tabs_do_not_cross_targets(self):
        a = self.begin('a'); b = self.begin('b')
        pa = self.page(a, name='a'); pb = self.page(b, name='b')
        self.present(a)
        self.assertIsNone(self.poll(pb)['saved'])
        self.assertEqual(self.record['case_id'], self.poll(pa)['saved']['case_id'])
        response = self.call('POST', 'ui/register', {**pb, 'client_session_id': a['client_session_id']}, headers=self.ui)
        self.assertEqual(409, response.status_code)

    def test_manual_switch_invalidates_pending_commands_and_ack(self):
        task, page, old = self.ready()
        command = self.present(task, command='repeat-show')
        current = self.state(task)
        switch = self.call('POST', 'ui/select', {**page, 'binding_version': current['binding_version'], 'case_id': None}, headers=self.ui)
        self.assertEqual(200, switch.status_code)
        self.assertEqual(409, self.ack(page, old).status_code)
        repeat = self.call('POST', 'present', command)
        self.assertEqual(200, repeat.status_code)
        self.assertIsNone(repeat.json()['case_id'])
        self.assertEqual(409, self.call('POST', 'present', {**command, 'command_id': 'late-new'}).status_code)

    def test_commands_idempotent_and_payload_conflict(self):
        task = self.begin(); self.page(task)
        data = self.present(task)
        before = self.state(task)['binding_version']
        self.assertEqual(200, self.call('POST', 'present', data).status_code)
        self.assertEqual(before, self.state(task)['binding_version'])
        self.assertEqual(409, self.call('POST', 'present', {**data, 'target': 'different'}).status_code)

    def test_completed_focus_is_consumed_without_replaying_on_refresh(self):
        task, page, initial = self.ready()
        request = {'client_session_id': task['client_session_id'], 'binding_version': initial['binding']['binding_version'],
                   'case_id': self.record['case_id'], 'command_id': 'focus-materials',
                   'kind': 'focus_section', 'target': 'materials'}
        self.assertEqual(200, self.call('POST', 'present', request).status_code)
        snapshot = self.poll(page)
        self.assertEqual('focus_section', snapshot['binding']['command']['kind'])
        self.assertEqual(200, self.ack(page, snapshot, 'failed').status_code)
        self.assertIsNotNone(self.poll(page)['binding']['command'])
        self.assertEqual(200, self.ack(page, snapshot).status_code)
        self.assertIsNone(self.poll(page)['binding']['command'])
        repeated = self.call('POST', 'present', request)
        self.assertEqual(200, repeated.status_code)
        self.assertIsNone(repeated.json()['command'])
        refreshed = self.page(doc='refreshed', previous_page_instance='document')
        self.assertIsNone(self.poll(refreshed)['binding']['command'])
        self.assertEqual(self.record['case_id'], self.poll(refreshed)['saved']['case_id'])

    def test_refresh_rebinds_document_and_old_document_cannot_ack(self):
        task, old_page, snap = self.ready()
        new_page = self.page(doc='new-document', previous_page_instance='document')
        self.assertEqual(task['client_session_id'], self.poll(new_page)['binding']['client_session_id'])
        self.assertEqual(409, self.ack(old_page, snap).status_code)
        self.assertEqual('pending', self.state(task)['ui_status'])

    def test_live_uses_elapsed_time_not_wall_clock(self):
        task, page, _ = self.ready()
        with patch.object(time, 'time', return_value=time.time() + 10):
            self.assertEqual('synced', self.state(task)['ui_status'])
        with patch.object(sessions, '_heartbeat_clock', return_value=sessions._heartbeat_clock() + 3):
            self.assertEqual('offline', self.state(task)['ui_status'])
            self.assertTrue(self.poll(page)['resume_required'])

    def test_lost_heartbeat_invalidates_old_synced_ack(self):
        task, page, snap = self.ready()
        with store.db() as c:
            row = store.get(c, 'ui_session', page['ui_session_id'])
            row['seen_tick'] -= sessions.UI_TTL + 1
            store.put(c, 'ui_session', page['ui_session_id'], row)
        self.assertEqual('offline', self.state(task)['ui_status'])
        resumed = self.poll(page)
        self.assertTrue(resumed['resume_required'])
        self.assertEqual('pending', self.state(task)['ui_status'])
        self.assertIsNone(self.state(task)['displayed_revision'])
        self.assertEqual(200, self.ack(page, resumed).status_code)
        self.assertEqual('synced', self.state(task)['ui_status'])

    def test_failed_and_conflict_ack_do_not_contaminate_a_new_command(self):
        task, page, snap = self.ready()
        for status in ('failed', 'conflict'):
            self.assertEqual(200, self.ack(page, snap, status).status_code)
            self.assertEqual(status, self.state(task)['ui_status'])
            request = {'client_session_id': task['client_session_id'], 'binding_version': snap['binding']['binding_version'],
                       'case_id': self.record['case_id'], 'command_id': 'retry-' + status,
                       'kind': 'focus_section', 'target': 'materials'}
            self.assertEqual(200, self.call('POST', 'present', request).status_code)
            self.assertEqual('pending', self.state(task)['ui_status'])
            self.assertIsNone(self.state(task)['ui_detail'])
            snap = self.poll(page)
            self.assertEqual(200, self.ack(page, snap).status_code)
            self.assertEqual('synced', self.state(task)['ui_status'])

    def test_restart_requires_new_registration_no_false_sync(self):
        task, page, snap = self.ready()
        with patch.object(sessions, 'BOOT_ID', 'new-process'):
            self.assertEqual('offline', self.state(task)['ui_status'])
            self.assertEqual(409, self.call('POST', 'ui/poll', page, headers=self.ui).status_code)
            page = self.page()
            self.assertEqual('pending', self.state(task)['ui_status'])

    def test_revocation_stops_bound_page_without_new_authorization(self):
        task, page, snap = self.ready()
        self.call('POST', 'revoke/' + self.credentials['identity_id'], {})
        self.assertEqual(403, self.call('POST', 'ui/poll', page, headers=self.ui).status_code)

    def test_revoked_binding_refresh_is_unbound_not_reauthorized(self):
        task, page, snap = self.ready()
        self.call('POST', 'revoke/' + self.credentials['identity_id'], {})
        new_page = self.page(doc='after-revocation', previous_page_instance='document')
        self.assertIsNone(self.poll(new_page)['binding'])
        with store.db() as c:
            identities = store.rows(c, 'identity')
        self.assertEqual(1, len(identities))
        self.assertTrue(identities[0]['revoked'])
        _, token = self.pair()
        new_task = self.begin('explicit-new-grant', ui='tab', headers={'Authorization': 'Bearer ' + token})
        self.assertEqual(new_task['client_session_id'], self.poll(new_page)['binding']['client_session_id'])

    def test_offline_write_preflight_and_retry_does_not_duplicate(self):
        task, page, snap = self.ready()
        request = self.request(interaction={'client_session_id': task['client_session_id'], 'binding_version': snap['binding']['binding_version']})
        with patch.object(sessions, 'UI_TTL', -1), patch.object(store, 'apply_control') as writer:
            self.assertEqual(409, self.call('POST', 'execute', request).status_code)
            writer.assert_not_called()
        def apply(case, action):
            target = case / 'system/controlDict'
            target.write_text(target.read_text().replace('endTime 1;', 'endTime 2;'))
            return {}
        with patch.object(store, 'apply_control', side_effect=apply) as writer:
            response = self.call('POST', 'execute', request)
            self.assertEqual(200, response.status_code, response.text)
            self.assertEqual('applied', response.json()['operation_status'])
            self.assertEqual('pending', response.json()['ui_status'])
            with patch.object(sessions, 'UI_TTL', -1):
                retry = self.call('POST', 'execute', request)
                self.assertEqual('applied', retry.json()['operation_status'])
                self.assertEqual('offline', retry.json()['ui_status'])
            self.assertEqual(1, writer.call_count)
        self.assertEqual(409, self.ack(page, snap).status_code)
        fresh = self.poll(page)
        self.assertGreater(fresh['event']['sequence'], snap['event']['sequence'])
        self.assertEqual(response.json()['operation_id'], fresh['event']['operation_id'])
        self.assertEqual(200, self.ack(page, fresh).status_code)

    def test_create_requires_live_page_then_presents_without_load_click(self):
        task = self.begin()
        data = {'name': 'new-draft', 'preset': 'blank', 'request_id': 'new',
                'interaction': {'client_session_id': task['client_session_id'], 'binding_version': 0}}
        self.assertEqual(409, self.call('POST', 'cases', data).status_code)
        self.assertFalse((self.cases / 'new-draft').exists())
        page = self.page(task)
        data['interaction']['binding_version'] = self.state(task)['binding_version']
        response = self.call('POST', 'cases', data)
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual(response.json()['case_id'], self.poll(page)['saved']['case_id'])
        self.assertEqual('pending', response.json()['ui_status'])

    def test_read_case_does_not_present(self):
        task = self.begin(); page = self.page(task)
        self.call('GET', 'cases/' + self.record['case_id'])
        self.assertIsNone(self.poll(page)['saved'])

    def test_failed_display_not_synced(self):
        task, page, snap = self.ready()
        self.assertEqual(200, self.ack(page, snap, 'failed').status_code)
        self.assertEqual('failed', self.state(task)['ui_status'])

    def test_ack_cannot_claim_new_server_revision_without_fresh_observation(self):
        task, page, snap = self.ready()
        path = self.case / 'system/controlDict'
        path.write_text(path.read_text().replace('endTime 1;', 'endTime 5;'))
        self.assertEqual(409, self.ack(page, snap).status_code)

    def test_new_forwarding_origin_can_rebind_only_after_previous_page_offline(self):
        task, page, snap = self.ready()
        body = {'ui_session_id': 'new-origin', 'page_instance': 'new-document', 'client_session_id': task['client_session_id']}
        self.assertEqual(409, self.call('POST', 'ui/register', body, headers=self.ui).status_code)
        with patch.object(sessions, 'UI_TTL', -1):
            self.assertEqual(200, self.call('POST', 'ui/register', body, headers=self.ui).status_code)
        self.assertIsNone(self.poll(page)['binding'])
        self.assertEqual('new-origin', self.state(task)['ui_session_id'])

    def test_focus_and_highlight_validate_before_routing(self):
        task, page, snap = self.ready()
        before = self.state(task)['binding_version']
        base = {'client_session_id': task['client_session_id'], 'binding_version': before,
                'case_id': self.record['case_id'], 'command_id': 'focus'}
        for kind, target in [('focus_section', 'run_solver'), ('highlight_component', 'fabricated')]:
            self.assertEqual(422, self.call('POST', 'present', {**base, 'kind': kind, 'target': target}).status_code)
        self.assertEqual(before, self.state(task)['binding_version'])
        self.assertEqual(200, self.call('POST', 'present', {**base, 'kind': 'focus_section', 'target': 'materials'}).status_code)

    def test_published_view_does_not_fabricate_displayed_revision(self):
        self.call('PUT', 'views', {'view_id': 'view', 'case_id': self.record['case_id'], 'view': {'displayed_revision': 'older-observed-revision'}}, headers=self.ui)
        view = self.call('GET', 'views?case_id=' + self.record['case_id']).json()['views'][0]
        self.assertEqual('older-observed-revision', view['revision'])
        self.assertNotEqual(view['revision'], view['saved_revision'])


if __name__ == '__main__':
    unittest.main()
