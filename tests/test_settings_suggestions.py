from __future__ import annotations
import copy
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from core.settings_suggestions import apply_proposal, review, advice_context
from core.channel_teaching import configuration
from tests import test_case_preparation as preparation_helpers


class SettingsSchemaTests(unittest.TestCase):
    def setUp(self):
        runtime = patch.object(preparation_helpers.preparation, 'runtime_evidence', side_effect=preparation_helpers.observed_runtime)
        runtime.start(); self.addCleanup(runtime.stop)
        self.config = configuration('ramp_parabolic').model_dump(mode='json')
        self.request = {'suggestion_request_id': 'request-a', 'case_id': 'case-a', 'base_revision': 'a'*64,
                        'draft_hash': 'b'*64, 'target': {'kind': 'mesh', 'id': 'mesh', 'label': 'Mesh'}}
        self.proposal = {'schema_version': 1, **self.request, 'advice': 'Compare mesh sensitivity.',
                         'changes': [{'key': 'mesh.cells_x', 'before': 24, 'after': 48, 'unit': 'cells', 'reason': 'Resolve axial gradients.'}]}

    def test_exact_patch_preserves_document(self):
        expected = copy.deepcopy(self.config); expected['parameters']['mesh_cells']['value'][0] = 48
        actual = apply_proposal(self.config, self.request, self.proposal)
        accepted = actual['parameters']['mesh_cells']
        self.assertEqual(accepted['value'], expected['parameters']['mesh_cells']['value'])
        self.assertEqual(accepted['status'], 'user')
        self.assertIn('request-a', accepted['source'])
        record = json.loads(actual['notes'][-1].split(': ', 1)[1])
        self.assertEqual(record['previous_parameters']['mesh_cells'], self.config['parameters']['mesh_cells'])
        self.assertEqual(actual['notes'][:-1], self.config['notes'])
        self.assertEqual(actual['inlet_function'], self.config['inlet_function'])
        self.assertEqual(actual['intent'], self.config['intent'])
        self.assertEqual(self.config['parameters']['mesh_cells']['value'][0], 24)

    def test_scope_and_untrusted_response_rejection(self):
        for field in ('suggestion_request_id', 'case_id', 'base_revision', 'draft_hash', 'target'):
            bad = copy.deepcopy(self.proposal); bad[field] = 'wrong'
            with self.subTest(field=field), self.assertRaises(ValueError): apply_proposal(self.config, self.request, bad)
        for field in ('approved', 'shell', 'configuration'):
            with self.subTest(field=field), self.assertRaises(ValueError): apply_proposal(self.config, self.request, {**self.proposal, field: True})
        for change in ({'key': 'solver.delta_t'}, {'after': True}, {'after': 0}, {'after': 2.5}, {'after': float('nan')}, {'unit': 's'}, {'before': 12}, {'after': 200001}):
            bad = copy.deepcopy(self.proposal); bad['changes'][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError): apply_proposal(self.config, self.request, bad)
        with self.assertRaises(ValueError): apply_proposal(self.config, self.request, {**self.proposal, 'changes': self.proposal['changes']*2})

    def test_inlet_sampling_and_full_time_validation(self):
        bad = copy.deepcopy(self.proposal); bad['changes'][0].update(key='mesh.cells_y', before=12, after=600)
        with self.assertRaises(ValueError): apply_proposal(self.config, self.request, bad)
        self.request['target'] = {'kind': 'solver', 'id': 'solver', 'label': 'Solver'}
        self.proposal['target'] = self.request['target']
        self.proposal['changes'][0].update(key='solver.end_time', before=.04, after=.01, unit='s')
        with self.assertRaises(ValueError): apply_proposal(self.config, self.request, self.proposal)

    def test_canonical_native_capability_rejects_custom_physics_components_bounds_and_units(self):
        variants = []
        for mutate in (
            lambda c: c['parameters']['mesh_cells'].update(value=[201, 12, 2]),
            lambda c: c['parameters']['kinematic_viscosity'].update(unit='Pa s'),
            lambda c: c['parameters']['turbulence_model'].update(value='kEpsilon'),
            lambda c: c['materials'].append({'name': 'custom', 'parameters': {}}),
            lambda c: c['intent']['combustion'].update(value=True),
            lambda c: c['boundaries'].pop(),
        ):
            candidate = copy.deepcopy(self.config); mutate(candidate); variants.append(candidate)
        for candidate in variants:
            with self.subTest(configuration=candidate):
                self.assertEqual([], review(candidate, self.request['target']))
        bad = copy.deepcopy(self.proposal); bad['changes'][0]['after'] = 201
        with self.assertRaises(ValueError): apply_proposal(self.config, self.request, bad)

    def test_unsupported_target_profile_advice_and_cadence(self):
        for target in ({'kind': 'patch', 'id': 'boundary_xmin'}, {'kind': 'solver', 'id': 'solver_schemes'}):
            self.assertEqual(review(self.config, target), [])
        self.config['solver_profile'] = 'buoyantPimpleFoam-v2206'
        self.assertEqual(review(self.config, self.request['target']), [])
        self.config['solver_profile'] = 'pimpleFoam-v2206'
        self.config['field_output'] = {'enabled': True, 'interval_steps': 5}
        self.request['target'] = {'kind': 'solver', 'id': 'solver', 'label': 'Solver'}
        self.proposal['target'] = self.request['target']
        self.proposal['changes'][0].update(key='solver.write_interval', before=5, after=10, unit='steps')
        result = apply_proposal(self.config, self.request, self.proposal)
        self.assertEqual(result['field_output']['interval_steps'], 10)
        self.assertEqual(result['parameters']['write_interval'], self.config['parameters']['write_interval'])


from tests import test_codex_bridge as helpers
from tests import test_case_preparation as preparation_helpers
from core import case_access, plugin_workspace as store, case_configuration as config, case_preparation
from core import settings_suggestions as suggestions
from fastapi.testclient import TestClient


class SuggestionRoundTripTests(unittest.TestCase):
    setUp = preparation_helpers.PreparationTests.setUp
    pair = helpers.CodexBridgeTests.pair
    call = helpers.CodexBridgeTests.call
    draft = preparation_helpers.PreparationTests.draft
    request = preparation_helpers.PreparationTests.request
    prepare = preparation_helpers.PreparationTests.prepare

    def create_request(self, target=None, **extra):
        self.saved = self.draft('suggested', configuration('ramp_parabolic').model_dump(mode='json'))
        self.folder = store.resolve_case(self.saved['case_id'])
        self.assertEqual(self.folder.parent, self.cases)
        payload = {'suggestion_request_id': 'suggestion-one', 'case_id': self.saved['case_id'],
                   'base_revision': self.saved['revision'], 'draft_hash': 'c'*64,
                   'target': target or {'kind': 'mesh', 'id': 'mesh', 'label': 'Mesh'},
                   'instruction': 'Suggest a mesh sensitivity change.', **extra}
        response = self.call('POST', 'suggestions', payload, headers=self.ui)
        self.assertEqual(200, response.status_code, response.text)
        self.context = response.json()
        return payload

    def proposal(self):
        return {'schema_version': 1, **{field: self.context[field] for field in ('suggestion_request_id', 'case_id', 'base_revision', 'draft_hash', 'target')},
                'advice': 'Compare resolution before drawing conclusions.',
                'changes': [{'key': 'mesh.cells_x', 'before': 24, 'after': 48, 'unit': 'cells', 'reason': 'Compare axial resolution.'}]}

    def stage(self, proposal=None, **extra):
        return {'case_id': self.saved['case_id'], 'expected_revision': self.saved['revision'],
                'request_id': 'stage-one', 'preview': False,
                'action': {'kind': 'stage_settings_proposal', 'proposal': proposal or self.proposal()}, **extra}

    def bytes(self):
        return {p.relative_to(self.folder).as_posix(): p.read_bytes() for p in self.folder.rglob('*') if p.is_file()}

    def test_authenticated_old_client_round_trip_is_durable_and_never_writes_case(self):
        payload = self.create_request(target_context={'value': [24, 12, 2], 'unit': 'cells', 'source': 'openscad', 'details': {'selection': 'mesh'}}, view_id='selected-view')
        before = self.bytes()
        self.assertEqual(self.context, self.call('POST', 'suggestions', payload, headers=self.ui).json())
        self.assertEqual(409, self.call('POST', 'suggestions', {**payload, 'instruction': 'other'}, headers=self.ui).status_code)
        req = {'case_id': self.saved['case_id'], 'expected_revision': self.saved['revision'], 'request_id': 'read-one',
               'action': {'kind': 'read_settings_request', 'suggestion_request_id': self.context['suggestion_request_id']}}
        retrieved = self.call('POST', 'execute', req)
        self.assertEqual(200, retrieved.status_code, retrieved.text)
        self.assertEqual(self.context['draft_hash'], retrieved.json()['suggestion']['draft_hash'])
        self.assertNotIn('saved_configuration', retrieved.json()['suggestion'])
        self.assertIn('parameters', retrieved.json()['suggestion']['ai_context'])
        self.assertIn('inlet_function', suggestions.read('suggestion-one', self.saved['case_id'])['saved_configuration'])
        self.assertEqual(payload['target_context'], retrieved.json()['suggestion']['target_context'])
        self.assertEqual('selected-view', retrieved.json()['suggestion']['view_id'])
        self.assertEqual('absent', retrieved.json()['suggestion']['findings_context']['status'])
        self.assertEqual(422, self.call('POST', 'suggestions', {**payload, 'suggestion_request_id': 'oversized', 'target_context': {'value': 'x'*8193}}, headers=self.ui).status_code)
        preview = self.call('POST', 'execute', self.stage(preview=True))
        self.assertEqual('validated', preview.json()['status'], preview.text)
        self.assertIsNone(suggestions.read('suggestion-one', self.saved['case_id'])['proposal'])
        first = self.call('POST', 'execute', self.stage())
        self.assertEqual(200, first.status_code, first.text)
        self.assertEqual('proposal_staged', first.json()['status'])
        self.assertFalse(first.json()['human_approval'])
        self.assertEqual(first.json(), self.call('POST', 'execute', self.stage()).json())
        self.assertEqual(first.json(), self.call('GET', 'requests/stage-one').json())
        # Rebuild the HTTP client and clear ephemeral views: durable request still exists.
        helpers.api._VIEWS.clear()
        with TestClient(self.client.app, client=('127.0.0.1', 40002)) as reconnect:
            response = reconnect.get('/codex-bridge/suggestions/suggestion-one', params={'case_id': self.saved['case_id']}, headers=self.headers)
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual('proposed', response.json()['status'])
        self.assertEqual(before, self.bytes())

    def test_fake_approval_wrong_scope_repeat_and_revision_races_reject(self):
        self.create_request()
        before = self.bytes()
        for patch_proposal in ({'approved': True}, {'case_id': 'another'}, {'draft_hash': 'd'*64}, {'target': {'kind': 'solver', 'id': 'solver', 'label': 'Solver'}}):
            bad = {**self.proposal(), **patch_proposal}
            response = self.call('POST', 'execute', self.stage(bad))
            self.assertEqual(422, response.status_code, response.text)
        staged = self.call('POST', 'execute', self.stage())
        self.assertEqual(200, staged.status_code, staged.text)
        different = self.proposal(); different['changes'][0]['after'] = 72
        self.assertEqual(409, self.call('POST', 'execute', self.stage(different)).status_code)
        self.assertEqual(409, self.call('POST', 'execute', self.stage(different, request_id='stage-other')).status_code)
        self.assertEqual(before, self.bytes())
        (self.folder / 'system').mkdir(exist_ok=True)
        (self.folder / 'system/controlDict').write_text('// external editor\n')
        self.assertTrue(self.call('GET', 'suggestions/suggestion-one?case_id=' + self.saved['case_id']).json()['stale'])
        self.assertEqual(409, self.call('POST', 'execute', self.stage(request_id='stage-after-edit')).status_code)

    def test_unauthorized_case_workspace_and_receipt_writes_reject(self):
        payload = self.create_request()
        route = 'suggestions/suggestion-one?case_id=' + self.saved['case_id']
        for h in ({'Authorization': 'Bearer fake'}, {'Origin': 'https://evil.example', **self.ui}):
            self.assertEqual(403, self.call('GET', route, headers=h).status_code)
            self.assertEqual(403, self.call('POST', 'execute', self.stage(), headers=h).status_code)
        self.assertEqual(403, self.call('POST', 'suggestions', payload).status_code)
        self.assertEqual(403, self.call('GET', 'suggestions?case_id=' + self.saved['case_id']).status_code)
        other = self.call('POST', 'cases', {'name': 'other', 'request_id': 'new-other'}).json()
        self.assertEqual(404, self.call('GET', 'suggestions/suggestion-one?case_id=' + other['case_id']).status_code)
        self.assertEqual(200, self.call('POST', 'execute', self.stage()).status_code)
        row = suggestions.read('suggestion-one', self.saved['case_id'])
        # The removed browser-draft review endpoint cannot mutate receipts.
        self.assertEqual(404, self.call('POST', 'suggestions/suggestion-one/review', {'case_id': row['case_id']}, headers=self.ui).status_code)
        self.assertEqual('proposed', row['status'])
        with store.db() as c:
            identity = store.get(c, 'identity', self.credentials['identity_id']); identity['workspace_id'] = 'other-workspace'
            store.put(c, 'identity', self.credentials['identity_id'], identity)
        self.assertEqual(403, self.call('GET', route).status_code)

    def test_human_reviewed_patch_saves_and_prepares_through_existing_pipeline(self):
        self.create_request()
        self.assertEqual(200, self.call('POST', 'execute', self.stage()).status_code)
        row = suggestions.read('suggestion-one', self.saved['case_id'])
        candidate = apply_proposal(row['saved_configuration'], row, row['proposal'])
        req = {'case_id': row['case_id'], 'expected_revision': row['base_revision'], 'request_id': 'human-save-preview',
               'preview': True, 'action': {'kind': 'save_case_configuration', 'configuration': candidate}}
        preview = self.call('POST', 'execute', req, headers=self.ui)
        self.assertEqual(200, preview.status_code, preview.text)
        req.update(preview=False, request_id='human-save-apply')
        req['action']['preview_id'] = preview.json()['preview_id']
        saved = self.call('POST', 'execute', req, headers=self.ui).json()
        self.assertEqual('applied', saved['status'], saved)
        reloaded = self.call('GET', 'cases/' + row['case_id']).json()
        self.assertEqual(candidate, reloaded['configuration']['configuration'])
        _, prepared = self.prepare(saved)
        self.assertEqual('applied', prepared['status'])
        files = case_preparation.pimple_files(config.Configuration.model_validate(candidate))
        for name, content in files.items():
            self.assertEqual(content.encode(), (self.folder / name).read_bytes(), name)
        self.assertIn('(48 12 2)', (self.folder / 'system/blockMeshDict').read_text())
        self.assertFalse((self.folder / 'constant/polyMesh').exists())
        self.assertFalse((self.folder / 'log.solver').exists())

    def test_unsupported_and_dirty_context_are_advice_only_and_bounded(self):
        self.create_request(target={'kind': 'patch', 'id': 'boundary_xmin', 'label': 'Inlet'}, draft_dirty=True)
        self.assertFalse(self.context['apply_supported'])
        self.assertEqual([], self.context['settings'])
        advice = self.proposal(); advice['changes'] = []
        self.assertEqual(200, self.call('POST', 'execute', self.stage(advice)).status_code)
        self.assertEqual(422, self.call('POST', 'execute', self.stage(request_id='bad-patch-settings')).status_code)
        payload = {**self.context, 'suggestion_request_id': 'different'}
        for key in set(payload) - set(helpers.api.SuggestionRequest.model_fields): del payload[key]
        payload.update(draft_overlay={'arbitrary.key': 1})
        self.assertEqual(422, self.call('POST', 'suggestions', payload, headers=self.ui).status_code)

    def test_builtin_codex_structured_adaptation_is_mocked_and_idempotent(self):
        from core import llm_providers
        self.create_request()
        before = self.bytes()
        class Provider:
            calls = 0
            def complete(provider, system, history, **options):
                provider.calls += 1
                self.assertIn('never execute tools', system)
                context = json.loads(history[0].content)
                self.assertNotIn('saved_configuration', context)
                self.assertLessEqual(len(json.dumps(context['ai_context'], ensure_ascii=False).encode()), 4096)
                self.assertEqual('settings-suggestion-one', options['cancel_key'])
                return '```json\n' + json.dumps(self.proposal()) + '\n```'
        provider = Provider()
        with patch.object(llm_providers, 'get_provider', return_value=provider):
            for _ in range(2):
                response = self.call('POST', 'suggestions/suggestion-one/generate', {'case_id': self.saved['case_id']}, headers=self.ui)
                self.assertEqual(200, response.status_code, response.text)
                self.assertEqual('proposed', response.json()['status'])
        self.assertEqual(1, provider.calls)
        self.assertEqual(before, self.bytes())
        self.assertEqual(403, self.call('POST', 'suggestions/suggestion-one/generate', {'case_id': self.saved['case_id']}).status_code)

    def test_dynamic_catalog_truthfully_advertises_schema_and_no_host_injection(self):
        self.create_request()
        catalog = self.call('GET', 'catalog?case_id=' + self.saved['case_id']).json()
        for kind in ('read_settings_request', 'stage_settings_proposal', 'apply_settings_proposal'):
            self.assertTrue(catalog['action_availability'][kind]['implemented'])
            self.assertIn(kind, catalog['input_schemas'])
        self.assertFalse(catalog['suggestion_capabilities']['external_composer_injection'])
        self.assertEqual(False, catalog['settings_proposal_schema']['additionalProperties'])


    def test_cancel_archive_refinement_and_bounded_retention_keep_inputs(self):
        payload = self.create_request()
        before = self.bytes()
        closed = self.call('POST', 'suggestions/suggestion-one/lifecycle', {'case_id': self.saved['case_id'], 'action': 'cancel'}, headers=self.ui)
        self.assertEqual('cancelled', closed.json()['status'], closed.text)
        self.assertEqual(410, self.call('POST', 'execute', self.stage()).status_code)
        self.assertEqual(410, self.call('POST', 'suggestions/suggestion-one/generate', {'case_id': self.saved['case_id']}, headers=self.ui).status_code)
        self.assertEqual([], self.call('GET', 'suggestions?case_id=' + self.saved['case_id'], headers=self.ui).json()['requests'])
        self.assertEqual('cancelled', self.call('GET', 'suggestions?include_closed=true&case_id=' + self.saved['case_id'], headers=self.ui).json()['requests'][0]['status'])
        with store.db() as c:
            original = store.get(c, 'settings_request', 'suggestion-one')
            for i in range(32):
                row = {**original, 'suggestion_request_id': 'active-' + str(i), 'status': 'pending', 'created_at': i + original['created_at']}
                store.put(c, 'settings_request', row['suggestion_request_id'], row)
        self.assertEqual(429, self.call('POST', 'suggestions', {**payload, 'suggestion_request_id': 'over-limit'}, headers=self.ui).status_code)
        for i in range(32):
            response = self.call('POST', 'suggestions/active-' + str(i) + '/lifecycle', {'case_id': self.saved['case_id'], 'action': 'archive'}, headers=self.ui)
            self.assertEqual(200, response.status_code, response.text)
        with store.db() as c:
            records = [row for row in store.rows(c, 'settings_request') if row['case_id'] == self.saved['case_id']]
        self.assertEqual(32, len(records))
        self.assertEqual(200, self.call('POST', 'suggestions', {**payload, 'suggestion_request_id': 'refinement'}, headers=self.ui).status_code)
        self.assertEqual(403, self.call('POST', 'suggestions/refinement/lifecycle', {'case_id': self.saved['case_id'], 'action': 'archive'}).status_code)
        self.assertEqual(before, self.bytes())

    def test_generation_failure_is_retryable_and_cancellation_blocks_late_proposal(self):
        from core import llm_providers
        self.create_request()
        class BrokenProvider:
            def complete(provider, *args, **kwargs): raise RuntimeError('mock provider disconnected')
        with patch.object(llm_providers, 'get_provider', return_value=BrokenProvider()):
            self.assertEqual(503, self.call('POST', 'suggestions/suggestion-one/generate', {'case_id': self.saved['case_id']}, headers=self.ui).status_code)
        row = suggestions.read('suggestion-one', self.saved['case_id'])
        self.assertEqual('pending', row['status']); self.assertIn('disconnected', row['generation_error'])
        class Provider:
            def complete(provider, *args, **kwargs): return json.dumps(self.proposal())
        with patch.object(llm_providers, 'get_provider', return_value=Provider()):
            response = self.call('POST', 'suggestions/suggestion-one/generate', {'case_id': self.saved['case_id']}, headers=self.ui)
            self.assertEqual(200, response.status_code, response.text)
        self.assertEqual('proposed', response.json()['status'])
        self.call('POST', 'suggestions/suggestion-one/lifecycle', {'case_id': self.saved['case_id'], 'action': 'archive'}, headers=self.ui)
        self.assertEqual(410, self.call('POST', 'execute', self.stage(request_id='late-response')).status_code)

    def test_provenance_and_native_conflict_refusal_preserve_unrelated_temp_inputs(self):
        payload = self.create_request()
        external = self.folder / '0/U'; external.parent.mkdir(exist_ok=True); external.write_text('// external native input kept\n')
        unrelated = self.folder / 'system/unrelated'; unrelated.parent.mkdir(exist_ok=True); unrelated.write_text('unknown native option 123;\n')
        refreshed = {**payload, 'suggestion_request_id': 'fresh-after-native', 'base_revision': case_access.revision(self.folder)}
        response = self.call('POST', 'suggestions', refreshed, headers=self.ui)
        self.assertEqual(200, response.status_code, response.text)
        self.context = response.json(); self.saved['revision'] = refreshed['base_revision']
        proposal = self.proposal(); proposal['suggestion_request_id'] = 'fresh-after-native'
        self.assertEqual(200, self.call('POST', 'execute', self.stage(proposal)).status_code)
        candidate = apply_proposal(suggestions.read(self.context['suggestion_request_id'], self.saved['case_id'])['saved_configuration'], self.context, proposal)
        req = {'case_id': self.saved['case_id'], 'expected_revision': self.saved['revision'], 'request_id': 'conflict-save-preview',
               'preview': True, 'action': {'kind': 'save_case_configuration', 'configuration': candidate}}
        preview = self.call('POST', 'execute', req, headers=self.ui).json()
        req.update(preview=False, request_id='conflict-save-apply'); req['action']['preview_id'] = preview['preview_id']
        saved = self.call('POST', 'execute', req, headers=self.ui).json()
        self.assertEqual('applied', saved['status'], saved)
        readback = self.call('GET', 'cases/' + self.saved['case_id']).json()['configuration']['configuration']
        self.assertEqual('user', readback['parameters']['mesh_cells']['status'])
        self.assertIn('fresh-after-native', readback['parameters']['mesh_cells']['source'])
        previous = json.loads(readback['notes'][-1].split(': ', 1)[1])['previous_parameters']['mesh_cells']
        self.assertEqual(previous, suggestions.read(self.context['suggestion_request_id'], self.saved['case_id'])['saved_configuration']['parameters']['mesh_cells'])
        before = self.bytes()
        refused = self.call('POST', 'execute', self.request(saved, request_id='native-conflict-after-reviewed-save'), headers=self.ui)
        self.assertEqual(409, refused.status_code, refused.text)
        self.assertEqual('native_input_conflict', refused.json()['detail']['code'])
        self.assertEqual(before, self.bytes())
        self.assertEqual('// external native input kept\n', external.read_text())
        self.assertEqual('unknown native option 123;\n', unrelated.read_text())


from tests.test_interaction_sessions import InteractionTests
from core import interaction_sessions as interaction
from concurrent.futures import ThreadPoolExecutor


class ChatApplyTests(unittest.TestCase):
    setUp = SuggestionRoundTripTests.setUp
    call = SuggestionRoundTripTests.call
    pair = SuggestionRoundTripTests.pair
    draft = SuggestionRoundTripTests.draft
    create_request = SuggestionRoundTripTests.create_request
    proposal = SuggestionRoundTripTests.proposal
    stage = SuggestionRoundTripTests.stage
    bytes = SuggestionRoundTripTests.bytes
    prepare = SuggestionRoundTripTests.prepare
    begin = InteractionTests.begin
    page = InteractionTests.page
    state = InteractionTests.state
    present = InteractionTests.present
    ack = InteractionTests.ack

    def ready(self, **capture):
        self.create_request(**capture)
        self.assertEqual(200, self.call('POST', 'execute', self.stage()).status_code)
        self.record = self.saved
        self.task = self.begin()
        self.ui_page = self.page(self.task)
        self.present(self.task)
        self.snapshot = self.poll()
        self.assertEqual(200, self.ack(self.ui_page, self.snapshot).status_code)
        self.row = suggestions.read('suggestion-one', self.saved['case_id'])

    def poll(self, dirty=False, context=None):
        payload = {**self.ui_page, 'dirty': dirty, 'settings_context': context or {
            'case_id': self.saved['case_id'], 'base_revision': self.saved['revision'], 'draft_hash': self.context['draft_hash']}}
        response = self.call('POST', 'ui/poll', payload, headers=self.ui)
        self.assertEqual(200, response.status_code, response.text)
        return response.json()

    def apply_request(self, **extra):
        return {'case_id': self.row['case_id'], 'expected_revision': self.row['base_revision'],
                'request_id': 'chat-apply', 'confirm': True, 'interaction': {
                    'client_session_id': self.task['client_session_id'], 'binding_version': self.snapshot['binding']['binding_version']},
                'action': {'kind': 'apply_settings_proposal',
                    **{key: self.row[key] for key in ('suggestion_request_id', 'base_revision', 'draft_hash', 'target', 'proposal_digest')},
                    'confirmed_changes': self.row['proposal']['changes'],
                    'human_confirmation': 'The human chose the displayed Cells X 24 to 48 cells option in this chat.'}, **extra}

    def rejected_unchanged(self, req, code=409):
        before = self.bytes()
        response = self.call('POST', 'execute', req)
        self.assertEqual(code, response.status_code, response.text)
        self.assertEqual(before, self.bytes())
        return response

    def test_exact_chat_confirmation_saves_canonical_provenance_and_ui_receipt(self):
        self.ready()
        # Recover a cached event emitted by the old metadata-staging observer.
        with store.db() as c:
            event = store.get(c, 'case_event', self.saved['case_id'])
            event.update(type='case_requires_review', operation_status='proposal_staged')
            store.put(c, 'case_event', self.saved['case_id'], event)
            for i in range(32):
                closed = {**self.row, 'suggestion_request_id': 'previous-closed-' + str(i), 'status': 'archived',
                          'closed_at': self.row['created_at'] - i - 1}
                store.put(c, 'settings_request', closed['suggestion_request_id'], closed)
        snapshot = self.poll(); self.assertEqual('case_changed', snapshot['event']['type'])
        self.assertEqual(200, self.ack(self.ui_page, snapshot).status_code)
        before = self.bytes()
        candidate = apply_proposal(self.row['saved_configuration'], self.row, self.row['proposal'])
        result = self.call('POST', 'execute', self.apply_request())
        self.assertEqual(200, result.status_code, result.text)
        result = result.json()
        self.assertEqual('applied', result['operation_status'])
        self.assertIn(result['ui_status'], ('pending', 'offline'))
        self.assertEqual(self.row['base_revision'], result['displayed_revision'])
        self.assertTrue(result['configuration_saved'])
        self.assertFalse(result['native_files_updated'])
        self.assertFalse(result['mesh_run']); self.assertFalse(result['solver_run'])
        self.assertEqual(self.row['proposal']['changes'], result['before_after'])
        self.assertNotEqual(self.saved['revision'], result['saved_revision'])
        canonical = self.call('GET', 'cases/' + self.row['case_id']).json()
        self.assertEqual(candidate, canonical['configuration']['configuration'])
        changed = {name for name in before.keys() | self.bytes().keys() if before.get(name) != self.bytes().get(name)}
        self.assertEqual({config.CONFIG_FILE, config.META_FILE}, changed)
        persisted = suggestions.read('suggestion-one', self.row['case_id'])
        self.assertEqual('saved_applied', persisted['status'])
        with store.db() as c:
            retained = [r for r in store.rows(c, 'settings_request') if r['case_id'] == self.row['case_id']]
        self.assertEqual(32, len(retained))
        self.assertEqual(result['revision'], persisted['application']['saved_revision'])
        self.assertEqual([], self.call('GET', 'suggestions?case_id=' + self.row['case_id'], headers=self.ui).json()['requests'])
        snapshot = self.poll(context={'case_id': canonical['case_id'], 'base_revision': canonical['revision'], 'draft_hash': 'd'*64})
        self.assertEqual(200, self.ack(self.ui_page, snapshot).status_code)
        self.assertEqual('synced', self.state(self.task)['ui_status'])
        self.assertEqual(canonical['revision'], self.state(self.task)['displayed_revision'])
        self.assertEqual(409, self.call('POST', 'suggestions/suggestion-one/lifecycle', {'case_id': self.row['case_id'], 'action': 'cancel'}, headers=self.ui).status_code)
        self.assertEqual(result['operation_id'], persisted['application']['operation_id'])

    def test_confirmation_exact_identity_before_values_and_units_are_required(self):
        self.ready()
        self.rejected_unchanged(self.apply_request(confirm=False))
        req = self.apply_request(); req.pop('interaction'); self.rejected_unchanged(req)
        for field, wrong in [('suggestion_request_id', 'missing'), ('base_revision', 'f'*64), ('draft_hash', 'e'*64),
                             ('proposal_digest', 'f'*64), ('target', {'kind': 'mesh', 'id': 'mesh', 'label': 'Other Mesh'})]:
            req = self.apply_request(); req['action'][field] = wrong
            with self.subTest(field=field): self.rejected_unchanged(req, 404 if field == 'suggestion_request_id' else 409)
        for changed in ({'after': 72}, {'before': 12}, {'unit': 's'}, {'reason': 'Another option'}):
            req = copy.deepcopy(self.apply_request()); req['action']['confirmed_changes'][0].update(changed)
            self.rejected_unchanged(req)
        req = self.apply_request(); req['action']['human_confirmation'] = '   '; self.rejected_unchanged(req)
        snap = self.poll(); self.assertEqual(200, self.ack(self.ui_page, snap).status_code)
        req = self.apply_request(); req['action']['approved'] = True; self.rejected_unchanged(req, 422)
        req = self.apply_request(); req['action']['configuration'] = {}; self.rejected_unchanged(req, 422)

    def test_dirty_fingerprint_offline_binding_case_switch_and_other_page_block(self):
        self.ready()
        self.poll(dirty=True); self.rejected_unchanged(self.apply_request())
        snap = self.poll(); self.assertEqual(200, self.ack(self.ui_page, snap).status_code)
        self.poll(context={'case_id': self.saved['case_id'], 'base_revision': self.saved['revision'], 'draft_hash': 'e'*64})
        self.rejected_unchanged(self.apply_request())
        self.poll()
        with store.db() as c:
            ui = store.get(c, 'ui_session', self.ui_page['ui_session_id']); ui['seen_tick'] = -10
            store.put(c, 'ui_session', ui['ui_session_id'], ui)
        self.rejected_unchanged(self.apply_request())
        snap = self.poll(); self.assertEqual(200, self.ack(self.ui_page, snap).status_code)
        other = self.page(name='other-page', doc='other-document')
        self.call('POST', 'ui/poll', {**other, 'dirty': True, 'settings_context': {
            'case_id': self.saved['case_id'], 'base_revision': self.saved['revision'], 'draft_hash': 'f'*64}}, headers=self.ui)
        self.rejected_unchanged(self.apply_request())
        self.call('POST', 'ui/poll', {**other, 'dirty': False}, headers=self.ui)
        req = self.apply_request(); req['interaction']['binding_version'] += 1; self.rejected_unchanged(req)
        self.call('POST', 'ui/select', {**self.ui_page, 'binding_version': self.snapshot['binding']['binding_version'], 'case_id': None}, headers=self.ui)
        self.rejected_unchanged(self.apply_request())

    def test_closed_dirty_and_legacy_staged_context_cannot_apply(self):
        for status in ('cancelled', 'archived', 'draft_staged', 'pending', 'generating'):
            self.ready()
            with store.db() as c:
                row = store.get(c, 'settings_request', 'suggestion-one'); row['status'] = status
                store.put(c, 'settings_request', 'suggestion-one', row)
            with self.subTest(status=status): self.rejected_unchanged(self.apply_request())
            # New isolated Case identity each round, without mutating real Cases.
            with store.db() as c:
                c.execute("DELETE FROM records WHERE kind IN ('settings_request','interaction_request','interaction','ui_session','ui_command')")
            self.saved = None
            # create_request uses the same name; reset only the isolated test Case.
            import shutil
            shutil.rmtree(self.folder)
            with store.db() as c:
                c.execute("DELETE FROM records WHERE kind IN ('case','creation','operation','configuration-preview')")
        self.ready(draft_dirty=True, draft_overlay={'mesh.cells_x': 48})
        self.rejected_unchanged(self.apply_request())

    def test_manual_native_conflict_even_captured_after_edit_blocks_before_save(self):
        self.create_request()
        external = self.folder / '0/U'; external.parent.mkdir(exist_ok=True); external.write_text('// manual native input kept\n')
        unrelated = self.folder / 'system/unrelated'; unrelated.parent.mkdir(exist_ok=True); unrelated.write_text('custom 123;\n')
        payload = {key: self.context[key] for key in helpers.api.SuggestionRequest.model_fields if key in self.context}
        payload.update(suggestion_request_id='fresh-after-native', base_revision=case_access.revision(self.folder))
        self.context = self.call('POST', 'suggestions', payload, headers=self.ui).json(); self.saved['revision'] = payload['base_revision']
        self.assertEqual(200, self.call('POST', 'execute', self.stage()).status_code)
        self.row = suggestions.read('fresh-after-native', self.saved['case_id']); self.record = self.saved
        self.task = self.begin(); self.ui_page = self.page(self.task); self.present(self.task); self.snapshot = self.poll()
        self.assertEqual(200, self.ack(self.ui_page, self.snapshot).status_code)
        result = self.rejected_unchanged(self.apply_request())
        self.assertEqual('native_input_conflict', result.json()['detail']['code'])
        self.assertEqual('// manual native input kept\n', external.read_text())
        self.assertEqual('custom 123;\n', unrelated.read_text())

    def test_native_race_during_transaction_rolls_back_preserving_external_edit(self):
        self.ready()
        saved_bytes = (self.folder / config.CONFIG_FILE).read_bytes()
        replace = config.replace_input
        external = self.folder / '0/U'
        def arriving_edit(case, name, content):
            replace(case, name, content)
            if name == config.CONFIG_FILE:
                external.parent.mkdir(exist_ok=True); external.write_text('// arrived during save\n')
        with patch.object(config, 'replace_input', side_effect=arriving_edit):
            response = self.call('POST', 'execute', self.apply_request())
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual('partial_failure', response.json()['status'])
        self.assertEqual('native_input_conflict', response.json()['error'])
        self.assertIsNone(response.json()['configuration_saved'])
        self.assertEqual('not_certified', response.json()['native_status'])
        self.assertEqual(saved_bytes, (self.folder / config.CONFIG_FILE).read_bytes())
        self.assertEqual('// arrived during save\n', external.read_text())
        self.assertEqual('proposed', suggestions.read('suggestion-one', self.saved['case_id'])['status'])
        self.assertEqual('partial_failure', self.call('POST', 'execute', self.apply_request()).json()['status'])

    def test_lost_response_exact_retry_duplicate_and_concurrent_applies_never_double_save(self):
        self.ready(); req = self.apply_request()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.call('POST', 'execute', req), range(2)))
        self.assertTrue(all(response.status_code == 200 for response in results))
        receipts = [response.json() for response in results]
        self.assertEqual(receipts[0]['operation_id'], receipts[1]['operation_id'])
        before = self.bytes()
        # Identical retries can recover receipts while offline, without replaying writes.
        with store.db() as c:
            ui = store.get(c, 'ui_session', self.ui_page['ui_session_id']); ui['seen_tick'] = -10
            store.put(c, 'ui_session', ui['ui_session_id'], ui)
        retry = self.call('POST', 'execute', req)
        self.assertEqual(200, retry.status_code, retry.text)
        self.assertEqual(receipts[0]['operation_id'], retry.json()['operation_id'])
        self.assertEqual('offline', retry.json()['ui_status'])
        self.assertEqual(before, self.bytes())
        different = copy.deepcopy(req); different['action']['human_confirmation'] = 'Different selection'
        self.rejected_unchanged(different)
        self.assertEqual(receipts[0]['operation_id'], self.call('GET', 'requests/chat-apply').json()['operation_id'])
        self.assertEqual(1, len([note for note in config.read_document(self.folder)['configuration']['notes'] if 'Workbench AI settings acceptance:' in note]))

    def test_revision_race_and_two_distinct_concurrent_operations_have_one_commit(self):
        self.ready()
        a = self.apply_request(request_id='apply-one'); b = self.apply_request(request_id='apply-two')
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda req: self.call('POST', 'execute', req), [a, b]))
        self.assertEqual([200, 409], sorted(response.status_code for response in responses))
        self.assertEqual(48, config.read_document(self.folder)['configuration']['parameters']['mesh_cells']['value'][0])
        self.assertEqual(1, len([note for note in config.read_document(self.folder)['configuration']['notes'] if 'Workbench AI settings acceptance:' in note]))


class ReferenceResolutionTests(unittest.TestCase):
    setUp = preparation_helpers.PreparationTests.setUp
    pair = helpers.CodexBridgeTests.pair
    call = helpers.CodexBridgeTests.call
    draft = preparation_helpers.PreparationTests.draft
    request = preparation_helpers.PreparationTests.request

    def capture(self, kind='mesh', large=False):
        import uuid
        document = configuration('ramp_parabolic').model_dump(mode='json')
        if large:
            document['solver_profile'] = 'fm-firefoam-v2306'
            document.pop('inlet_function', None); document.pop('field_output', None); document.pop('editor_origin', None)
            document['notes'] = ['rack evidence ' + 'x'*143468]
        self.saved = self.draft('reference_case', document)
        self.folder = store.resolve_case(self.saved['case_id'])
        self.assertEqual(self.folder.parent, self.cases)
        self.payload = {'suggestion_request_id': str(uuid.uuid4()), 'case_id': self.saved['case_id'],
                        'base_revision': self.saved['revision'], 'draft_hash': 'c'*64,
                        'target': {'kind':kind,'id':kind,'label':kind.title()},
                        'instruction':'Discuss saved engineering advice.'}
        result = self.call('POST','suggestions',self.payload,headers=self.ui)
        self.assertEqual(200,result.status_code,result.text)
        self.public = result.json()
        return document

    def envelope(self, token=None, **extra):
        token = token or self.public['reference']
        return {'case_id':token, 'expected_revision':'0'*64, 'request_id':'resolve-one',
                'preview':True,'confirm':False,'action':{'kind':'resolve_settings_reference','reference':token}, **extra}

    def test_exact_original_case_resolves_after_lost_response_without_inputs_or_operation_writes(self):
        self.capture()
        before = {p.relative_to(self.folder).as_posix():p.read_bytes() for p in self.folder.rglob('*') if p.is_file()}
        with store.db() as c: operation_before = store.rows(c,'operation')
        first = self.call('POST','execute',self.envelope())
        self.assertEqual(200,first.status_code,first.text)
        result = first.json()
        self.assertFalse(result['case_inputs_changed'])
        for key in ('suggestion_request_id','case_id','base_revision','draft_hash','target'):
            self.assertEqual(self.payload[key], result['suggestion'][key])
        other = self.draft('other_reference_case',configuration('constant_uniform').model_dump(mode='json'))
        self.assertNotEqual(other['case_id'],result['case_id'])
        with store.db() as c: operation_before = store.rows(c,'operation')
        with TestClient(self.client.app,client=('127.0.0.1',40002)) as reconnect:
            retry = reconnect.post('/codex-bridge/execute',json=self.envelope(),headers=self.headers)
        self.assertEqual(result,retry.json())
        self.assertEqual(before,{p.relative_to(self.folder).as_posix():p.read_bytes() for p in self.folder.rglob('*') if p.is_file()})
        with store.db() as c: self.assertEqual(operation_before,store.rows(c,'operation'))
        self.assertNotIn('saved_configuration',result['suggestion'])

    def test_malformed_noncanonical_unknown_and_cross_workspace_references_do_not_disclose(self):
        self.capture()
        token=self.public['reference']
        for bad in ['arbitrary', 'WB-'+'A'*21, token[:-1]+('B' if token[-1]!='B' else 'C')]:
            with self.subTest(token=bad): self.assertEqual(422,self.call('POST','execute',self.envelope(bad)).status_code)
        import uuid
        self.assertEqual(404,self.call('POST','execute',self.envelope(suggestions.reference_token(str(uuid.uuid4())))).status_code)
        with store.db() as c:
            row=store.get(c,'settings_request',self.payload['suggestion_request_id']); row['workspace_id']='different-workspace'
            store.put(c,'settings_request',row['suggestion_request_id'],row)
        response=self.call('POST','execute',self.envelope())
        self.assertEqual(404,response.status_code);self.assertNotIn('target',response.json())
        self.assertIn(self.client.post('/codex-bridge/execute',json=self.envelope()).status_code, (401,403))

    def test_read_only_envelope_rejects_mutation_confirmation_scope_and_unknown_fields(self):
        self.capture()
        for extra in [{'preview':False},{'confirm':True},{'case_id':self.saved['case_id']},
                      {'expected_revision':self.saved['revision']},
                      {'interaction':{'client_session_id':'another','binding_version':1}},
                      {'action':{**self.envelope()['action'],'configuration':{}}}]:
            with self.subTest(extra=extra):self.assertEqual(422,self.call('POST','execute',self.envelope(**extra)).status_code)
        response=self.call('POST','execute',{**self.envelope(),'action':{'kind':'apply_settings_proposal'}})
        self.assertNotEqual(200,response.status_code)

    def test_context_reference_keeps_exact_target_and_stale_draft_out_of_proposal_history(self):
        import uuid

        self.capture()
        case_id = self.saved['case_id']
        payload = {**self.payload, 'suggestion_request_id': str(uuid.uuid4()), 'reference_only': True,
                   'target': {'kind': 'patch', 'id': 'interface', 'label': 'interface'},
                   'target_context': {'source': '0/D', 'value': 0}, 'instruction': 'Structure › interface',
                   'source_dirty': True}
        with patch.object(suggestions, 'ACTIVE_LIMIT', 1):
            response = self.call('POST', 'suggestions', payload, headers=self.ui)
        self.assertEqual(200, response.status_code, response.text)
        created = response.json()
        self.assertEqual('reference', created['status'])
        self.assertFalse(created['apply_supported'])
        self.assertNotIn('saved_configuration', suggestions.read(payload['suggestion_request_id'], case_id))
        history = self.call('GET', f'suggestions?case_id={case_id}&include_closed=true', headers=self.ui).json()
        self.assertEqual([self.public['reference']], [row['reference'] for row in history['requests']])
        with self.assertRaises(HTTPException) as denied:
            suggestions.stage('test-client', {'case_id': case_id, 'action': {
                'kind': 'stage_settings_proposal', 'suggestion_request_id': payload['suggestion_request_id']}})
        self.assertEqual(409, denied.exception.status_code)
        (self.folder / 'system').mkdir(exist_ok=True)
        (self.folder / 'system/controlDict').write_text('// external saved edit')
        read = self.call('POST', 'execute', self.envelope(created['reference']))
        self.assertEqual(200, read.status_code, read.text)
        result = read.json()
        self.assertFalse(result['case_inputs_changed'])
        self.assertEqual(self.saved['revision'], result['revision'])
        self.assertEqual(payload['target'], result['suggestion']['target'])
        self.assertTrue(result['suggestion']['stale'])
        self.assertTrue(result['suggestion']['source_dirty'])
        self.assertEqual(0, result['suggestion']['target_context']['value'])
        self.assertEqual(created, self.call('POST', 'suggestions', payload, headers=self.ui).json())

    def test_closed_stale_and_unprepared_status_stays_explicit(self):
        self.capture()
        token=self.public['reference']
        with store.db() as c:
            row=store.get(c,'settings_request',self.payload['suggestion_request_id']); row['status']='archived'
            store.put(c,'settings_request',row['suggestion_request_id'],row)
        (self.folder/'system').mkdir(exist_ok=True)
        (self.folder/'system/controlDict').write_text('// external saved edit')
        result=self.call('POST','execute',self.envelope()).json()['suggestion']
        self.assertEqual('archived',result['status']);self.assertTrue(result['stale'])
        with store.db() as c: c.execute('DELETE FROM records WHERE kind=? AND key=?',('settings_request',self.payload['suggestion_request_id']))
        self.assertEqual(404,self.call('POST','execute',self.envelope(token)).status_code)

    def test_project_environment_reference_reads_saved_settings_and_detects_an_independent_edit(self):
        import uuid

        from core import case_access, case_deployment, project_environment

        self.capture()
        initial = case_deployment.read_deployment(self.folder)
        document = case_deployment.DeploymentDocument.model_validate(initial['document'])
        document.files.mode = 'remote'
        document.files.host = 'storage.example'
        document.files.case_directory = '/data/case'
        document.compute.mode = 'slurm'
        document.compute.instructions = 'Site instructions excluded from the context'
        saved = case_deployment.save_deployment(self.folder, document, initial['revision'])
        payload = {**self.payload, 'suggestion_request_id': str(uuid.uuid4()), 'reference_only': True,
                   'target': {'kind': 'parameter', 'id': 'project_environment_runtime', 'label': 'OpenFOAM'},
                   'instruction': 'Recommend an OpenFOAM installation for this Case.'}
        runtime = {'id': 'stock-2306', 'version': 'v2306', 'release_channel': 'unclassified',
                   'configured': True, 'execution_verified': False}
        with patch.object(project_environment, 'runtime_inventory', return_value={'runtimes': [runtime]}):
            response = self.call('POST', 'suggestions', payload, headers=self.ui)
        self.assertEqual(200, response.status_code, response.text)
        token = response.json()['reference']
        result = self.call('POST', 'execute', self.envelope(token)).json()['suggestion']
        context = result['ai_context']['project_environment']
        self.assertFalse(result['apply_supported'])
        self.assertFalse(result['stale'])
        self.assertEqual(context['deployment_revision'], saved['revision'])
        self.assertEqual(context['files']['case_directory'], '/data/case')
        self.assertEqual(context['compute']['mode'], 'slurm')
        self.assertNotIn('instructions', context['compute'])
        # Local runtimes must never be reported as observations on an unconnected scheduler.
        self.assertEqual(context['runtime_setup']['status'], 'remote_workbench_required')
        self.assertEqual(context['runtime_inventory'], [])
        self.assertEqual(case_deployment.read_deployment(self.folder), saved)

        document.compute.mode = 'workbench'
        case_deployment.save_deployment(self.folder, document, saved['revision'])
        self.assertEqual(case_access.revision(self.folder), self.saved['revision'])
        result = self.call('POST', 'execute', self.envelope(token)).json()['suggestion']
        self.assertTrue(result['stale'])
        self.assertEqual(result['ai_context']['project_environment']['compute']['mode'], 'slurm')

        current = case_deployment.read_deployment(self.folder)
        document.files.mode = 'workbench'
        document.files.case_directory = ''
        case_deployment.save_deployment(self.folder, document, current['revision'])
        payload['suggestion_request_id'] = str(uuid.uuid4())
        with patch.object(project_environment, 'runtime_inventory', return_value={'runtimes': [runtime]}):
            local = self.call('POST', 'suggestions', payload, headers=self.ui)
        self.assertEqual(200, local.status_code, local.text)
        result = self.call('POST', 'execute', self.envelope(local.json()['reference'])).json()['suggestion']
        self.assertEqual(result['ai_context']['project_environment']['runtime_inventory'], [runtime])

    def test_large_fm_advice_uses_small_public_context_and_full_immutable_snapshot(self):
        document=self.capture(large=True)
        self.assertGreater(len(json.dumps(document)),143468)
        internal=suggestions.read(self.payload['suggestion_request_id'],self.saved['case_id'])
        self.assertEqual(document,internal['saved_configuration'])
        for kind in ('geometry','boundaries','mesh','solver','initial','materials','sprinklers','ignition','film','monitor','results','body','face','patch','surface_sample','parameter','dimension'):
            from uuid import uuid4
            payload={**self.payload,'suggestion_request_id':str(uuid4()),'target':{'kind':kind,'id':kind,'label':kind.title()}}
            response=self.call('POST','suggestions',payload,headers=self.ui)
            self.assertEqual(200,response.status_code,response.text)
            row=response.json();self.assertFalse(row['apply_supported']);self.assertEqual([],row['settings'])
            self.assertLessEqual(len(json.dumps(row['ai_context'],ensure_ascii=False).encode()),4096)
            self.assertNotIn('saved_configuration',row);self.assertNotIn('x'*300,json.dumps(row))
            exact=self.call('POST','execute',self.envelope(row['reference'])).json()['suggestion']
            self.assertEqual(payload['target'],exact['target'])
        (self.folder/'system').mkdir(exist_ok=True)
        (self.folder/'system/controlDict').write_text('// later edit')
        replay=self.call('POST','suggestions',self.payload,headers=self.ui)
        self.assertEqual(self.public,replay.json())
        bad={**self.payload,'target':{'kind':'shell','id':'all','label':'Invalid'}}
        self.assertEqual(422,self.call('POST','suggestions',bad,headers=self.ui).status_code)


class SelectedAdviceTests(unittest.TestCase):
    def setUp(self):
        self.config = configuration('ramp_parabolic').model_dump(mode='json')
        self.config['solver_profile'] = 'fm-firefoam-v2306'
        self.config['parameters']['unrelated_secret'] = {'value': 'UNRELATED GLOBAL', 'status': 'user'}
        self.config['materials'] = [{'name': 'Other' + str(i), 'object_id': 'other-' + str(i),
            'parameters': {'density': {'value': 'OTHER MATERIAL', 'status': 'user'}}} for i in range(12)]
        self.selected = {'name': 'Chosen', 'object_id': 'chosen-id', 'parameters': {
            'solid_region': {'value': 'woodRegion', 'status': 'example'},
            'virgin_emissivity': {'value': .9, 'unit': '1', 'status': 'example'},
            'char_emissivity': {'value': .9, 'unit': '1', 'status': 'paper'}}}
        self.config['materials'].append(self.selected)

    def context(self, kind, target_id):
        before = copy.deepcopy(self.config)
        target = {'kind': kind, 'id': target_id, 'label': '选定😀' * 40}
        result = advice_context(self.config, target)
        self.assertLessEqual(len(json.dumps(result, ensure_ascii=False).encode()), 4096)
        self.assertEqual(target, result['target'])
        self.assertEqual(before, self.config)
        self.assertNotIn('UNRELATED GLOBAL', json.dumps(result))
        self.assertNotIn('OTHER MATERIAL', json.dumps(result))
        return result

    def test_exact_component_beyond_first_six_omits_unrelated_values(self):
        result = self.context('materials', 'draft_material:chosen-id')
        selected = result['sections']['materials']
        self.assertEqual('Chosen', selected['name'])
        self.assertEqual(self.selected['parameters'], selected['parameters'])
        self.assertEqual({}, result['parameters'])
        self.assertNotIn('Other', json.dumps(result))

    def test_missing_ambiguous_and_explicit_patch_association_without_suffix_guess(self):
        self.config['boundaries'] = [{'name': 'wood', 'parameters': {'native_patch': {'value': 'exact-patch', 'status': 'user'},
            'physical_role': {'value': 'coupled', 'status': 'user'}}}]
        mapped = self.context('patch', 'exact-patch')['sections']['boundaries']
        self.assertEqual('wood', mapped['name'])
        missing = self.context('patch', 'region0_to_wood')['sections']['selection']
        self.assertIn('No exact', missing)
        self.config['boundaries'].append(copy.deepcopy(self.config['boundaries'][0]))
        self.assertEqual('ambiguous saved association', self.context('patch', 'exact-patch')['sections']['selection']['status'])

    def test_mesh_solver_and_selected_scalar_keep_only_relevant_values(self):
        self.config['parameters']['mesh_refinement'] = {'value': 2, 'status': 'user'}
        mesh = self.context('mesh', 'mesh_overview')
        self.assertEqual({k: self.config['parameters']['mesh_cells'][k] for k in ('value', 'unit', 'status')}, mesh['parameters']['mesh_cells'])
        self.assertEqual([0, 0, 0], mesh['sections']['domain']['domain_min_m'])
        self.assertNotIn('delta_t', mesh['parameters'])
        solver = self.context('solver', 'solver_controlDict')
        self.assertEqual({k: self.config['parameters']['delta_t'][k] for k in ('value', 'unit', 'status')}, solver['parameters']['delta_t'])
        self.assertNotIn('mesh_cells', solver['parameters'])
        scalar = self.context('parameter', 'delta_t')
        self.assertEqual(['delta_t'], list(scalar['parameters']))

    def test_large_selected_component_preserves_essential_values_and_reports_omissions(self):
        for i in range(80):
            self.selected['parameters']['long_%02d' % i] = {'value': '大😀' * 300, 'status': 'user'}
        self.config['notes'] = ['INTERNAL FULL CONFIG' * 10000]
        selected = self.context('materials', 'chosen-id')
        values = selected['sections']['materials']['parameters']
        self.assertEqual(.9, values['virgin_emissivity']['value'])
        self.assertEqual('woodRegion', values['solid_region']['value'])
        self.assertIn('omitted', selected)
        self.assertNotIn('INTERNAL FULL CONFIG', json.dumps(selected))


    def test_exact_monitor_and_body_keep_selected_location_without_section_samples(self):
        self.config['monitors'] = [{'name': 'OtherMonitor', 'parameters': {'fields': {'value': ['UNRELATED'], 'status': 'user'}}},
            {'name': 'ChosenMonitor', 'object_id': 'monitor-id', 'parameters': {'fields': {'value': ['T', 'U'], 'status': 'user'},
             'positions_m': {'value': [[1, 2, 3], [4, 5, 6]], 'unit': 'm', 'status': 'user'}}}]
        monitor = self.context('monitor', 'draft_monitor:monitor-id')['sections']['monitors']
        self.assertEqual('ChosenMonitor', monitor['name'])
        self.assertEqual([[1, 2, 3], [4, 5, 6]], monitor['parameters']['positions_m']['value'])
        self.config['geometry']['boxes'] = [{'name': 'ChosenBody', 'position_m': [1, 2, 3], 'size_m': [.2, .4, .6]},
                                            {'name': 'UNRELATED BODY', 'position_m': [4, 5, 6], 'size_m': [1, 1, 1]}]
        body = self.context('body', 'ChosenBody')['sections']['boxes']
        self.assertEqual([1, 2, 3], body['position_m'])
        self.assertEqual([.2, .4, .6], body['size_m'])
        self.assertNotIn('UNRELATED', json.dumps(body))


    def test_selected_metadata_cannot_bypass_utf8_budget_or_replace_exact_identity(self):
        self.selected.update(name='\x03' * 80, object_id='\x01' * 160, target='目标😀\n' * 3000,
                             patch='\x04' * 10000, id='unusual saved metadata ' * 10000)
        self.config['solver_profile'] = 'FM😀\t' * 10000
        target = {'kind': 'materials', 'id': self.selected['object_id'], 'label': '\x02' * 160}
        before = copy.deepcopy(self.config)
        result = advice_context(self.config, target)
        self.assertLessEqual(len(json.dumps(result, ensure_ascii=False).encode('utf-8')), 4096)
        self.assertEqual(target, result['target'])
        self.assertEqual(before, self.config)
        selected = result['sections']['materials']
        self.assertEqual('woodRegion', selected['parameters']['solid_region']['value'])
        self.assertEqual(.9, selected['parameters']['virgin_emissivity']['value'])
        self.assertEqual(.9, selected['parameters']['char_emissivity']['value'])
        self.assertIn('omitted', result)
        self.assertNotIn('目标😀\n' * 100, json.dumps(result, ensure_ascii=False))
