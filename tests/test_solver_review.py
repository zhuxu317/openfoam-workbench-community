import copy
import unittest

from tests import test_settings_suggestions as helpers
from core import settings_suggestions as suggestions


class SolverReviewTests(unittest.TestCase):
    setUp = helpers.ChatApplyTests.setUp
    pair = helpers.ChatApplyTests.pair
    call = helpers.ChatApplyTests.call
    draft = helpers.ChatApplyTests.draft
    create_request = helpers.SuggestionRoundTripTests.create_request
    bytes = helpers.ChatApplyTests.bytes
    begin = helpers.ChatApplyTests.begin
    page = helpers.ChatApplyTests.page
    present = helpers.ChatApplyTests.present
    state = helpers.ChatApplyTests.state
    ack = helpers.ChatApplyTests.ack
    poll = helpers.ChatApplyTests.poll

    def ready(self, **extra):
        decision = {'flow_mode': 'transient', 'compressibility': 'incompressible', 'phase_model': 'single',
                    'turbulence': 'laminar', 'enabled_models': ['transport.newtonian', 'turbulence.laminar'],
                    'candidate': {'profile': 'pimpleFoam-v2206', 'application': 'pimpleFoam', 'version': 'v2206', 'distribution': 'OpenCFD'}}
        self.create_request(target={'kind': 'solver', 'id': 'solver_physics', 'label': 'Solver physical decision'},
                            target_context={'details': {'decision': decision}}, **extra)
        self.review = {'suggestion_request_id': 'suggestion-one', 'decision_hash': self.context['solver_review']['decision_hash'],
                       'verdict': 'ready_for_context', 'rationale': 'The proposed laminar transient context matches this declared family.',
                       'checks': ['Reviewed exact requested time, density, phase and closure choices.'],
                       'limitations': ['Native dictionaries, runtime and mesh require independent validation.']}

    def stage_review(self, **extra):
        return self.call('POST', 'execute', {'case_id': self.saved['case_id'], 'expected_revision': self.saved['revision'],
                    'request_id': 'stage-review', 'preview': False, 'action': {'kind': 'stage_solver_review', 'review': self.review}, **extra})

    def link(self, dirty=False):
        self.record = self.saved
        self.task = self.begin()
        self.ui_page = self.page(self.task)
        self.present(self.task)
        self.snapshot = self.poll(dirty=dirty)
        self.assertEqual(200, self.ack(self.ui_page, self.snapshot).status_code)

    def accept(self, **extra):
        current = suggestions.read('suggestion-one', self.saved['case_id'])
        payload = {'case_id': self.saved['case_id'], 'expected_revision': self.saved['revision'],
                   'request_id': 'accept-review', 'confirm': True,
                   'action': {'kind': 'accept_solver_review', 'suggestion_request_id': 'suggestion-one',
                              'decision_hash': current['solver_review']['decision_hash'],
                              'review_digest': current['solver_review']['review_digest'],
                              'human_confirmation': 'The human selected this exact review in the current chat.'}}
        if hasattr(self, 'snapshot'):
            payload['interaction'] = {'client_session_id': self.task['client_session_id'],
                                      'binding_version': self.snapshot['binding']['binding_version']}
        return self.call('POST', 'execute', {**payload, **extra})

    def test_review_acceptance_is_durable_idempotent_and_never_writes_case(self):
        self.ready()
        before = self.bytes()
        preview = self.stage_review(preview=True)
        self.assertEqual(200, preview.status_code, preview.text)
        self.assertIsNone(suggestions.read('suggestion-one', self.saved['case_id'])['solver_review']['review'])
        staged = self.stage_review()
        self.assertEqual(200, staged.status_code, staged.text)
        self.assertFalse(staged.json()['human_approval'])
        self.assertEqual(staged.json(), self.stage_review().json())
        self.link()
        receipt = self.accept()
        self.assertEqual(200, receipt.status_code, receipt.text)
        self.assertEqual('solver_review_accepted', receipt.json()['status'])
        self.assertFalse(receipt.json()['case_inputs_changed'])
        self.assertFalse(receipt.json()['native_validation'])
        self.assertEqual(receipt.json(), self.accept().json())
        observed = self.call('GET', 'suggestions/suggestion-one?case_id='+self.saved['case_id'])
        self.assertEqual('review_accepted', observed.json()['status'])
        self.assertTrue(observed.json()['solver_review']['acceptance']['human_confirmation'])
        self.assertEqual(before, self.bytes())

    def test_confirmation_and_exact_linked_clean_display_are_required(self):
        self.ready(); self.assertEqual(200, self.stage_review().status_code)
        before = self.bytes()
        self.assertEqual(409, self.accept().status_code)
        self.link()
        self.assertEqual(409, self.accept(confirm=False).status_code)
        self.poll(dirty=True)
        self.assertEqual(409, self.accept().status_code)
        self.assertIsNone(suggestions.read('suggestion-one', self.saved['case_id'])['solver_review']['acceptance'])
        self.assertEqual(before, self.bytes())

    def test_needs_changes_and_changed_decision_never_accept(self):
        self.ready()
        original = self.review['decision_hash']
        self.review['decision_hash'] = 'd'*64
        self.assertEqual(409, self.stage_review().status_code)
        self.review['decision_hash'] = original
        self.review['verdict'] = 'needs_changes'
        self.assertEqual(200, self.stage_review().status_code)
        self.link()
        self.assertEqual(409, self.accept().status_code)

    def test_immutable_review_and_saved_input_changes_reject(self):
        self.ready(); self.assertEqual(200, self.stage_review().status_code)
        self.review['rationale'] = 'Different assessment'
        self.assertEqual(409, self.stage_review(request_id='different-review').status_code)
        self.link()
        (self.folder/'system').mkdir(exist_ok=True)
        (self.folder/'system/controlDict').write_text('// external input change\n')
        self.assertEqual(409, self.accept().status_code)

    def test_dirty_snapshot_and_other_case_cannot_acquire_acceptance(self):
        self.ready(draft_dirty=True)
        self.assertEqual(200, self.stage_review().status_code)
        self.link()
        self.assertEqual(409, self.accept().status_code)
        foreign = self.call('POST','cases',{'name':'other-physics','request_id':'other-physics','preset':'blank'}).json()
        payload={'case_id':foreign['case_id'],'expected_revision':foreign['revision'],'request_id':'foreign-review',
                 'action':{'kind':'stage_solver_review','review':self.review}}
        self.assertEqual(404,self.call('POST','execute',payload).status_code)

    def test_review_schema_preserves_custom_versions_but_rejects_fake_authority(self):
        from core.solver_review import Decision, Review
        self.ready()
        custom=copy.deepcopy(self.context['solver_review']['decision'])
        custom['candidate'].update(profile='my-openfoam-2412',version='v2412-custom')
        custom['enabled_models'].append('custom.myModel')
        self.assertEqual('v2412-custom',Decision.model_validate(custom).candidate.version)
        for extra in ({'approved':True},{'configuration':{}},{'command':'run'}):
            with self.assertRaises(ValueError):Review.model_validate({**self.review,**extra})

    def test_plan_change_invalidates_review_even_without_a_scientific_input_change(self):
        from core.simulation_plan import PlanDocument, read_plan, save_plan
        self.ready();self.assertEqual(200,self.stage_review().status_code);self.link()
        save_plan(self.folder,PlanDocument(objectives='A different study objective'),read_plan(self.folder)['revision'])
        self.assertTrue(suggestions.read('suggestion-one',self.saved['case_id'])['solver_review']['basis_stale'])
        self.assertEqual(409,self.accept().status_code)

    def test_harness_exposes_the_same_read_only_plan_and_sketch_basis(self):
        from core.case_schematic import observe
        self.ready();before=self.bytes()
        response=self.call('GET','cases/'+self.saved['case_id']+'/harness')
        self.assertEqual(200,response.status_code,response.text)
        self.assertEqual(observe(self.folder)['fingerprint'],response.json()['schematic']['fingerprint'])
        self.assertEqual(self.context['solver_review']['study_basis']['plan_revision'],response.json()['simulation_plan']['revision'])
        self.assertEqual(before,self.bytes())
