import copy
import unittest
from unittest.mock import patch

from tests import test_settings_suggestions as helpers
from api import case as case_api
from core import status_assessment as status, settings_suggestions as suggestions
from core.case_access import revision


class StatusAssessmentTests(unittest.TestCase):
    pair=helpers.ChatApplyTests.pair
    call=helpers.ChatApplyTests.call
    draft=helpers.ChatApplyTests.draft
    create_request=helpers.SuggestionRoundTripTests.create_request
    bytes=helpers.ChatApplyTests.bytes

    def setUp(self):
        helpers.ChatApplyTests.setUp(self)
        self.client.app.include_router(case_api.router)

    def ready(self,**extra):
        self.create_request(target={'kind':'mesh','id':'status:mesh:generate','label':'Mesh Generate'},
            target_context={'details':{'section':'mesh','summary':'Review meshing targets.','draft_token':''}},**extra)
        self.advice={'suggestion_request_id':'suggestion-one','basis_hash':self.context['status_assessment']['basis_hash'],
            'summary':'Review the meshing targets.','findings':[{'summary':'Targets need review.','next_step':'Inspect Mesh controls.','sources':['system/blockMeshDict']}],
            'limitations':['Static advice, not native mesh validation.']}

    def stage(self,**extra):
        return self.call('POST','execute',{'case_id':self.saved['case_id'],'expected_revision':self.saved['revision'],
            'request_id':'stage-status','action':{'kind':'stage_status_assessment','assessment':self.advice},**extra})

    def test_advice_is_scoped_idempotent_and_never_changes_inputs_or_execution_state(self):
        self.ready();before=self.bytes()
        preview=self.stage(preview=True);self.assertEqual(200,preview.status_code,preview.text)
        self.assertIsNone(status.latest(self.folder,'status:mesh:generate')['assessment'])
        first=self.stage();self.assertEqual(200,first.status_code,first.text)
        self.assertFalse(first.json()['case_inputs_changed']);self.assertFalse(first.json()['native_validation'])
        self.assertEqual(first.json(),self.stage().json());self.assertEqual(before,self.bytes())
        history=self.client.get('/codex-bridge/connections',headers=self.ui)
        self.assertEqual(200,history.status_code,history.text)
        self.assertIn(first.json()['operation_id'],[row.get('operation_id') for row in history.json()['operations']])
        latest=status.latest(self.folder,'status:mesh:generate')
        self.assertEqual('current',latest['status']);self.assertEqual(self.advice,latest['assessment'])
        self.assertEqual('absent',status.latest(self.folder,'status:solver')['status'])
        page=self.client.get('/case/status-assessment',params={'case_path':str(self.folder),'target_id':'status:mesh:generate'})
        self.assertEqual(200,page.status_code,page.text);self.assertEqual(before,self.bytes())

    def test_plan_and_native_changes_invalidate_advice_and_reject_new_staging(self):
        from core.simulation_plan import read_plan,save_plan,PlanDocument
        self.ready();self.assertEqual(200,self.stage().status_code)
        save_plan(self.folder,PlanDocument(objectives='A different boundary study'),read_plan(self.folder)['revision'])
        self.assertEqual('stale',status.latest(self.folder,'status:mesh:generate')['status'])
        self.assertTrue(suggestions.read('suggestion-one',self.saved['case_id'])['status_assessment']['basis_stale'])
        self.assertEqual(409,self.stage(request_id='stale-advice').status_code)

    def test_installation_observation_changes_invalidate_the_saved_reasoning_basis(self):
        from dataclasses import replace
        from core.solvers import get_solver
        bashrc=self.cases/'observed-runtime-bashrc'
        profile=replace(get_solver('pimpleFoam-v2206'),bashrc=str(bashrc))
        with patch('core.solvers.get_solver',return_value=profile):
            self.ready();self.assertEqual(200,self.stage().status_code)
            bashrc.write_text('# synthetic installation observation\n')
            self.assertEqual('stale',status.latest(self.folder,'status:mesh:generate')['status'])
            self.assertEqual(409,self.stage(request_id='runtime-changed').status_code)

    def test_assessment_cannot_cross_case_or_change_an_immutable_conclusion(self):
        self.ready();self.assertEqual(200,self.stage().status_code)
        self.advice['summary']='Different conclusion'
        self.assertEqual(409,self.stage(request_id='different').status_code)
        foreign=self.call('POST','cases',{'preset':'blank','name':'other-status','request_id':'other-status'})
        self.assertEqual(200,foreign.status_code)
        self.assertEqual(404,self.stage(case_id=foreign.json()['case_id'],expected_revision=foreign.json()['revision'],request_id='foreign-status').status_code)
        self.assertEqual(404,self.call('GET','suggestions/suggestion-one?case_id=00000000-0000-0000-0000-000000000001').status_code)

    def test_unknown_or_dirty_browser_context_remains_advice_without_apply_permission(self):
        self.ready(draft_dirty=True)
        self.assertFalse(self.context['apply_supported']);self.assertEqual(200,self.stage().status_code)
        self.assertTrue(status.latest(self.folder,'status:mesh:generate')['draft_dirty'])
        for extra in ({'approved':True},{'command':'run'},{'qualified_to_run':True}):
            with self.assertRaises(ValueError):status.Assessment.model_validate({**self.advice,**extra})
        invalid=copy.deepcopy(self.advice);invalid['findings'][0]['sources']=['../../private']
        with self.assertRaises(ValueError):status.Assessment.model_validate(invalid)

    def test_read_absent_status_does_not_create_a_record_and_target_scope_is_validated(self):
        self.ready();before=self.bytes();self.assertEqual({'status':'absent','assessment':None},status.latest(self.folder,'status:physics'))
        self.assertEqual(before,self.bytes())
        with self.assertRaises(ValueError):status.latest(self.folder,'../../other')
        cancelled=self.call('POST','suggestions/suggestion-one/lifecycle',{'case_id':self.saved['case_id'],'action':'cancel'},headers=self.ui)
        self.assertEqual(200,cancelled.status_code,cancelled.text)
        self.assertEqual(410,self.stage().status_code)
