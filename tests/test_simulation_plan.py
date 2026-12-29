from __future__ import annotations

import hashlib
import json
import unittest
from unittest.mock import patch

from tests import test_codex_bridge as helpers
from api import case as case_api
from core import case_access, case_guide
from core import simulation_plan_changes as plan_changes
from core.simulation_plan import PLAN_FILE, PlanDocument, read_plan, save_plan


class SimulationPlanTests(unittest.TestCase):
    pair = helpers.CodexBridgeTests.pair
    call = helpers.CodexBridgeTests.call

    def setUp(self):
        helpers.CodexBridgeTests.setUp(self)
        self.client.app.include_router(case_api.router)

    def save(self, document, revision=None):
        return self.client.put('/case/plan', json={'case_path': str(self.case),
            'expected_revision': revision or read_plan(self.case)['revision'], 'document': document})

    def stage(self, **overrides):
        body = {'case_id': self.record['case_id'], 'expected_revision': case_access.revision(self.case),
                'request_id': 'plan-discussion', 'action': {'kind': 'stage_plan_change', 'proposal': {
                    'plan_revision': read_plan(self.case)['revision'], 'summary': 'Record confirmed validation',
                    'sections': {'validation_plan': 'Check mapped traction at 0.5 s.'}}}, **overrides}
        return self.call('POST', 'execute', body)

    def observe_change(self, change_id):
        response = self.client.get('/case/plan/changes', params={'case_path': str(self.case), 'change_id': change_id})
        self.assertEqual(200, response.status_code, response.text)
        return response.json()

    def decide(self, change, decision='confirm', headers=None):
        return self.client.put('/case/plan/changes', headers=headers or self.ui, json={
            'case_path': str(self.case), 'change_id': change['id'], 'change_revision': change['revision'],
            'decision': decision,
        })

    def test_interactive_plan_round_trip_proposals_share_and_revision_guards(self):
        endpoint = f"cases/{self.record['case_id']}/plan"
        self.assertIn(self.call('GET', endpoint, headers={'X-Workbench-UI':'0'}).status_code, [401,403])
        self.assertEqual(self.save({'objectives':'Keep the study', 'schematic':{'caption':'Keep sketch'}}).status_code, 200)
        report = self.call('GET', endpoint).json()
        case_revision = report['case_revision']
        saved = report['plan']
        self.assertFalse(report['capabilities']['execution'])
        self.assertEqual('W', report['catalog']['fields']['power_w']['unit'])
        intent = {'model':'cooling','values':{'ambient_c':25}, 'objects':[
            {'id': 'chip_1', 'kind':'chip', 'name':'A','values':{'power_w':40}},
            {'id': 'chip_2', 'kind':'chip', 'name':'B','values':{'power_w':50}},
            {'id': 'fan_1', 'kind':'fan', 'name':'Fan A'}]}
        payload = {'case_path':str(self.case),'case_revision':case_revision, 'plan_revision':saved['revision'],
                   'expected_revision':report['shared']['revision'],'design':intent}
        publish = lambda: self.client.put('/case/plan/share',json=payload,headers=self.ui)
        self.assertEqual(403,self.client.put('/case/plan/share',json=payload).status_code)
        self.assertEqual(200,publish().status_code)
        self.assertEqual(409,publish().status_code)
        report = self.call('GET', endpoint).json()
        self.assertEqual(report['plan'],saved)
        design = report['shared']['design']
        design['objects'][1]['values']['power_w']=80
        design['objects'].append({'id':'fan_2','kind':'fan','name':'Fan B <b>'})
        design['sweep']={'target':'fan_2','field':'flow_m3_s','count':5,'constraint':'Tmax < 85 °C'}
        design['goals']=[{'name':'Chip <B>', 'mode':'lt', 'unit':'°C', 'limit':85}]
        action={'kind':'stage_plan_change','proposal':{'summary':'Fan study','plan_revision':saved['revision'],
                'sections':{'design':json.dumps(design)}}}
        self.assertEqual(409,self.stage(action=action).status_code)
        action['proposal']['draft_revision']=report['shared']['revision']
        proposed = self.stage(action=action,request_id='thermal')
        self.assertEqual(proposed.status_code,200,proposed.text)
        change=proposed.json()
        self.assertTrue(change['design'])
        self.assertEqual(change['changes'],self.call('GET',endpoint+'?change_id='+change['id']).json()['review']['changes'])
        self.assertEqual(read_plan(self.case),saved)
        payload['expected_revision']=report['shared']['revision']
        intent['values']['ambient_c']=26
        self.assertEqual(200,publish().status_code)
        self.assertEqual(409,self.decide(change).status_code)
        self.assertEqual(read_plan(self.case),saved)
        current=self.call('GET',endpoint).json()['shared']
        action['proposal']['draft_revision']=current['revision']
        design['values']['ambient_c']=26
        action['proposal']['sections']['design']=json.dumps(design)
        change=self.stage(action=action,request_id='thermal2').json()
        self.assertEqual(200,self.decide(change).status_code)
        updated=self.call('GET',endpoint).json()
        self.assertIsNone(updated['shared']['design'])
        doc=updated['plan']['document']
        self.assertEqual('Keep sketch',doc['schematic']['caption'])
        self.assertEqual('Keep the study',doc['objectives'])
        self.assertEqual(80,doc['design']['objects'][1]['values']['power_w'])
        self.assertEqual(5,doc['design']['sweep']['count'])
        self.assertEqual(85,doc['design']['goals'][0]['limit'])
        self.assertEqual(case_revision,case_access.revision(self.case))
        html=case_guide.render(self.case,snapshot=True)
        self.assertIn('80 W',html)
        self.assertIn('Tmax &lt; 85 °C',html)
        self.assertIn('Goal · Chip &lt;B&gt;',html)
        self.assertIn('&lt; 85.0 °C',html)
        self.assertIn('Fan B &lt;b&gt;',html)
        self.assertEqual(409,self.client.put('/case/plan',json={'case_path':str(self.case),'case_revision':'f'*64,
            'shared_revision':current['revision'],'expected_revision':updated['plan']['revision'],'document':doc}).status_code)

    def test_invalid_scenario_parameters_do_not_stage(self):
        chip={'kind':'chip','name':'A','id':'a','values':{'power_w':50}}
        for patch in [{'model':'other'}, {'values':{'ambient_c':-300}}, {'objects':[chip,chip]},
                      {'model':'channel','objects':[chip]}, {'values':{'power_w':5}}, {'values':{'ambient_c':True}},
                      {'sweep':{'target':'missing','field':'flow_m3_s','count':2}},
                      {'sweep':{'field':'ambient_c','count':2,'values':[3,3]}}]:
            action={'kind':'stage_plan_change','proposal':{'summary':'Invalid edit','plan_revision':read_plan(self.case)['revision'],
                    'sections':{'design':json.dumps({'model':'cooling',**patch})}}}
            self.assertEqual(422,self.stage(action=action).status_code,patch)
        self.assertFalse(plan_changes.observe(self.case)['changes'])

    def test_thermal_and_fire_projects_select_models_without_creating_plan_inputs(self):
        from core.tutorial_projects import install_tutorial
        from core.interactive_plan import evidence
        for tutorial,expected in [('electronics-cooling-ventola','cooling'),('urban-heatwave-campus','urban'),('fm-cartons-tutorial','fire')]:
            path=self.cases/tutorial
            path.mkdir()
            install_tutorial(path,tutorial)
            before=case_access.revision(path)
            initial=evidence(path)['initial']
            self.assertEqual(initial['model'],expected)
            self.assertFalse(initial['objects'])
            self.assertEqual(before,case_access.revision(path))


    def test_external_flow_is_reviewed_and_bound_to_the_cad_revision(self):
        flow = dict(revision='r000001', geometry_hash='a'*64, body_id='asset_1', direction=[1, 0, 0],
                    speed=3, upstream=.06, downstream=.106, clearance=.04, inlet_face='-X')
        directory = self.case / 'geometry/revisions/r000001'
        directory.mkdir(parents=True)
        active = self.case / 'geometry/active.json'
        active.write_text(json.dumps({key: flow[key] for key in ('revision','geometry_hash')}))
        (directory / 'entity-map.json').write_text(json.dumps({'bodies':[{'id':'asset_1','source_kind':'cad'}]}))
        for bad in [{'speed': 0}, {'direction':[0,0,0]}, {'inlet_face':'+X'}, {'upstream':-1}]:
            self.assertEqual(self.save({'external_flow':{**flow, **bad}}).status_code,422)
        self.assertEqual(self.save({'external_flow':{**flow,'body_id':'gone'}}).status_code,409)
        before = read_plan(self.case)
        inputs = case_access.revision(self.case)
        action = {'kind':'stage_plan_change', 'proposal':{'summary':'Preview inlet U',
                  'plan_revision':before['revision'], 'sections':{'external_flow':json.dumps(flow)}}}
        staged = self.stage(action=action)
        self.assertEqual(200,staged.status_code,staged.text)
        self.assertTrue(staged.json()['external_flow'])
        self.assertEqual(read_plan(self.case),before)
        result = self.decide(staged.json())
        self.assertEqual(200,result.status_code,result.text)
        self.assertEqual(read_plan(self.case)['document']['external_flow']['speed'],3)
        self.assertEqual(inputs,case_access.revision(self.case))
        self.assertIn('60 / 106 / 40', case_guide.render(self.case))
        self.assertEqual(self.save({'external_flow':flow},revision=before['revision']).status_code,409)
        active.write_text(json.dumps({'revision':'r000002','geometry_hash':'b'*64}))
        self.assertEqual(self.save({'external_flow':{**flow,'speed':5}}).status_code,409)

    def test_discussion_stays_pending_until_owner_confirms_and_history_survives_later_edits(self):
        self.save({'background': 'Document provenance', 'validation_plan': 'Compare interface faces.'})
        original = read_plan(self.case)
        inputs = case_access.revision(self.case)
        self.assertEqual(422, self.stage(confirm=True).status_code)
        staged = self.stage()
        self.assertEqual(200, staged.status_code, staged.text)
        change = staged.json()
        self.assertEqual(change, self.stage().json())
        self.assertEqual('pending', change['status'])
        self.assertEqual(original, read_plan(self.case))
        self.assertEqual(403, self.decide(change, headers=self.headers).status_code)
        receipt = self.decide(change)
        self.assertEqual(200, receipt.status_code, receipt.text)
        self.assertEqual(receipt.json(), self.decide(change).json())
        saved = read_plan(self.case)
        self.assertEqual(saved['revision'], receipt.json()['result_revision'])
        self.assertEqual('Document provenance', saved['document']['background'])
        self.assertEqual(inputs, case_access.revision(self.case))
        page = self.client.get('/case/guide', params={'case_path': str(self.case)})
        self.assertIn('Check mapped traction at 0.5 s.', page.text)
        self.save({**saved['document'], 'background': 'Subsequent author edit'})
        detail = self.observe_change(change['id'])
        self.assertEqual('confirmed', detail['status'])
        self.assertEqual({'before': 'Compare interface faces.', 'after': 'Check mapped traction at 0.5 s.'},
                         detail['changes']['validation_plan'])
        self.assertEqual(original['revision'], detail['base_revision'])
        self.assertEqual(saved['revision'], detail['result_revision'])

    def test_changed_case_prevents_confirmation_and_dismiss_preserves_plan(self):
        self.save({'background': 'Keep this'})
        prior = read_plan(self.case)
        change = self.stage().json()
        source = self.case / 'system/controlDict'
        source.write_text(source.read_text() + '\n// Changed Case input\n')
        detail = self.observe_change(change['id'])
        self.assertEqual('case', detail['stale'])
        self.assertEqual(409, self.decide(detail).status_code)
        self.assertEqual('dismissed', self.decide(detail, 'dismiss').json()['status'])
        self.assertEqual(prior, read_plan(self.case))

    def test_interrupted_confirmation_can_retry_from_observed_pending_receipt(self):
        self.save({'background': 'Keep this'})
        change = self.stage().json()
        write = plan_changes.write_bytes

        def fail_plan(case, name, data, expected):
            if name == PLAN_FILE:
                raise OSError('disk failure')
            return write(case, name, data, expected)

        with patch.object(plan_changes, 'write_bytes', side_effect=fail_plan):
            with self.assertRaises(OSError):
                self.decide(change)
        detail = self.observe_change(change['id'])
        self.assertEqual('pending', detail['status'])
        self.assertIsNone(detail['result_revision'])
        self.assertEqual('confirmed', self.decide(detail).json()['status'])

    def test_empty_read_does_not_create_files_and_save_does_not_change_physics_revision(self):
        before = {str(p): p.read_bytes() for p in self.case.rglob('*') if p.is_file()}
        observed = self.client.get('/case/plan', params={'case_path': str(self.case)})
        self.assertEqual('empty', observed.json()['status'])
        self.assertEqual(before, {str(p): p.read_bytes() for p in self.case.rglob('*') if p.is_file()})
        physics_revision = case_access.revision(self.case)
        saved = self.save({'title': 'Study', 'background': 'A real question', 'objectives': 'Compare two variants'})
        self.assertEqual(200, saved.status_code, saved.text)
        self.assertEqual('authored', saved.json()['status'])
        self.assertNotEqual(observed.json()['revision'], saved.json()['revision'])
        self.assertEqual(physics_revision, case_access.revision(self.case))
        self.assertTrue((self.case / PLAN_FILE).is_file())

    def test_html_retains_authored_narrative_across_configuration_updates_and_initial_snapshot(self):
        snapshot = self.case / case_guide.GUIDE_FILE
        case_guide.write_initial_guide(self.case)
        digest = hashlib.sha256(snapshot.read_bytes()).hexdigest()
        self.save({'title': 'Cooling study', 'background': 'Project background in Chinese: 热点研究',
                   'geometry_scope': 'Only move rack A', 'external_geometry': 'Edit STEP in an available CAD tool'})
        config = self.case / '.prepfoam_configuration.json'
        config.write_text(json.dumps({'parameters': {'end_time': {'value': 12.5}}}))
        page = self.client.get('/case/guide', params={'case_path': str(self.case)})
        self.assertEqual(200, page.status_code)
        for text in ['Cooling study', '热点研究', 'Only move rack A', '<code>12.5</code>', 'Current configuration appendix']:
            self.assertIn(text, page.text)
        self.assertEqual(digest, hashlib.sha256(snapshot.read_bytes()).hexdigest())
        self.assertEqual('Only move rack A', read_plan(self.case)['document']['geometry_scope'])

    def test_conflicting_writers_are_rejected_without_overwriting_either_saved_document_or_inputs(self):
        base = read_plan(self.case)['revision']
        self.assertEqual(200, self.save({'background': 'Writer one'}, base).status_code)
        before = (self.case / PLAN_FILE).read_bytes()
        refused = self.save({'background': 'Writer two'}, base)
        self.assertEqual(409, refused.status_code)
        self.assertEqual(before, (self.case / PLAN_FILE).read_bytes())
        self.assertFalse(list((self.case / '.prepfoam').glob('.simulation-plan-*.tmp')))

    def test_references_are_escaped_scoped_and_dangerous_links_rejected(self):
        ref = {'title': '<img src=x onerror=alert(1)>', 'kind': 'case', 'case_id': self.record['case_id'],
               'version': 'r000001', 'relevance': 'Reuse geometry', 'differences': 'New inlet'}
        self.assertEqual(200, self.save({'background': '<script>alert(1)</script>', 'references': [ref]}).status_code)
        html = self.client.get('/case/guide', params={'case_path': str(self.case)}).text
        self.assertIn('&lt;script&gt;', html); self.assertNotIn('<script', html)
        self.assertIn('/api/case/plan/reference?case_id=' + self.record['case_id'], html)
        linked = self.client.get('/case/plan/reference', params={'case_id': self.record['case_id']})
        self.assertEqual(200, linked.status_code)
        self.assertEqual(404, self.client.get('/case/plan/reference', params={'case_id': 'missing'}).status_code)
        choices = self.client.get('/case/plan/cases').json()['cases']
        self.assertEqual([{'case_id': self.record['case_id'], 'name': self.case.name}], choices)
        for url in ['javascript:alert(1)', 'file:///private/source', 'https://user:pass@example.com']:
            self.assertEqual(422, self.save({'references': [{'title': 'Unsafe', 'url': url}]}).status_code)
        self.assertEqual(422, self.save({'references': [{'title': 'Path', 'case_id': '/etc/passwd'}]}).status_code)

    def test_invalid_document_is_preserved_and_external_paths_or_symlinks_are_refused(self):
        target = self.case / PLAN_FILE; target.parent.mkdir(exist_ok=True)
        target.write_text('{broken')
        self.assertEqual('invalid', read_plan(self.case)['status'])
        self.assertEqual('{broken', target.read_text())
        self.assertEqual(400, self.client.get('/case/plan', params={'case_path': str(self.root)}).status_code)
        target.unlink(); secret = self.root / 'secret'; secret.write_text('private')
        target.symlink_to(secret)
        self.assertEqual(403, self.client.get('/case/plan', params={'case_path': str(self.case)}).status_code)
        refused = self.client.put('/case/plan', json={'case_path': str(self.case), 'expected_revision': '0' * 64, 'document': {'background': 'replace'}})
        self.assertEqual(403, refused.status_code)
        self.assertEqual('private', secret.read_text())

    def test_inputs_clone_carries_plan_as_an_independent_document(self):
        self.save({'background': 'Shared starting plan', 'references': [{'title': 'Source', 'case_id': self.record['case_id']}]})
        request = {'preset': 'clone-inputs', 'name': 'plan_copy', 'request_id': 'plan-clone',
                   'source_case_id': self.record['case_id'], 'source_revision': case_access.revision(self.case)}
        result = self.call('POST', 'cases', request)
        self.assertEqual(200, result.status_code, result.text)
        self.assertEqual('applied', result.json()['status'], result.text)
        copied = self.cases / 'plan_copy'
        self.assertEqual(read_plan(self.case)['document'], read_plan(copied)['document'])
        save_plan(copied, PlanDocument(background='Independent variant'), read_plan(copied)['revision'])
        self.assertEqual('Shared starting plan', read_plan(self.case)['document']['background'])
        self.assertNotEqual(self.record['case_id'], result.json()['case_id'])

    def test_interrupted_atomic_save_preserves_previous_plan(self):
        self.save({'background': 'Original'})
        before = (self.case / PLAN_FILE).read_bytes()
        with patch('core.case_documents.os.replace', side_effect=OSError('disk failure')):
            with self.assertRaises(OSError):
                save_plan(self.case, PlanDocument(background='Replacement'), read_plan(self.case)['revision'])
        self.assertEqual(before, (self.case / PLAN_FILE).read_bytes())
        self.assertFalse(list((self.case / '.prepfoam').glob('.document-*.tmp')))
