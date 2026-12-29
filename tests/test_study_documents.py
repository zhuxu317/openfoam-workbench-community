from __future__ import annotations

import hashlib
import json
import unittest
from unittest.mock import patch

from tests import test_codex_bridge as helpers
from api import study
from core import case_access
from core.study_documents import read_document, report_record, DOC_FILES


class StudyDocumentTests(unittest.TestCase):
    pair=helpers.CodexBridgeTests.pair
    call=helpers.CodexBridgeTests.call

    def setUp(self):
        helpers.CodexBridgeTests.setUp(self)
        self.client.app.include_router(study.router)

    def save(self,kind,document,revision=None):
        return self.client.put('/case/study/document',json={'case_path':str(self.case),'kind':kind,
            'expected_revision':revision or read_document(self.case,kind)['revision'],'document':document})

    def freeze(self,revision=None,draft_revision=None):
        return self.client.post('/case/study/reports',json={'case_path':str(self.case),
            'expected_revision':revision or case_access.revision(self.case),
            'draft_revision':draft_revision or read_document(self.case,'report')['revision']})

    def test_report_draft_and_freeze_keep_scientific_inputs_unchanged(self):
        before=case_access.revision(self.case)
        self.assertEqual(self.save('report',{'title':'Cooling','method':'Review actual inputs','limitations':'No result yet'}).status_code,200)
        with patch.object(study,'freeze_report',wraps=study.freeze_report),patch('subprocess.run') as run:
            response=self.freeze()
        self.assertEqual(200,response.status_code,response.text)
        run.assert_not_called()
        report=response.json()
        self.assertEqual(before,report['evidence']['input_revision'])
        self.assertEqual('no_result_fields',report['evidence']['results_status'])
        self.assertEqual(before,case_access.revision(self.case))
        self.assertEqual(report,report_record(self.case,report['id']))

    def test_frozen_schematic_retains_old_plan_and_can_be_cited_by_knowledge(self):
        from core.simulation_plan import PlanDocument, read_plan, save_plan, PLAN_FILE
        source=PlanDocument(schematic={'caption':'Reviewed supply arrangement','markers':[{'id':'supply','label':'Original supply','role':'inlet','position_m':[0,0,0],'direction':[1,0,0]}]})
        save_plan(self.case,source,read_plan(self.case)['revision'])
        self.save('report',{'title':'Frozen configuration diagram'})
        report=self.freeze().json()
        self.assertIn(PLAN_FILE,report['evidence']['files'])
        save_plan(self.case,PlanDocument(schematic={'caption':'Different arrangement'}),read_plan(self.case)['revision'])
        page=self.client.get('/case/study/report',params={'case_path':str(self.case),'report_id':report['id']})
        self.assertIn('Reviewed supply arrangement',page.text)
        self.assertNotIn('Different arrangement',page.text)
        entry={'title':'Supply reference','applicability':'Same arrangement only','report_id':report['id'],'evidence_paths':[PLAN_FILE]}
        response=self.save('knowledge',{'entries':[entry]})
        self.assertEqual(200,response.status_code,response.text)

    def test_frozen_delivered_diagrams_keep_original_sources_after_plan_changes(self):
        from core import project_diagrams as diagrams
        from core.simulation_plan import PlanDocument, read_plan, save_plan
        save_plan(self.case,PlanDocument(schematic={'markers':[{'id':'supply','label':'Original delivered supply','role':'inlet','position_m':[0,0,0]}]}),read_plan(self.case)['revision'])
        diagrams.execute(self.case,{'mode':'generate','document_revision':diagrams.status(self.case)['document_revision']},case_access.revision(self.case))
        self.save('report',{'title':'Frozen delivered views'})
        response=self.freeze();self.assertEqual(200,response.status_code,response.text)
        record=response.json();self.assertIn(diagrams.MANIFEST,record['evidence']['files'])
        save_plan(self.case,PlanDocument(schematic={'markers':[{'id':'new','label':'Changed supply'}]}),read_plan(self.case)['revision'])
        html=self.client.get('/case/study/report',params={'case_path':str(self.case),'report_id':record['id']}).text
        self.assertIn('Original delivered supply',html);self.assertNotIn('Changed supply',html)
        self.assertIn('Engineering plan',html);self.assertIn('Spatial overview',html)

    def test_independent_document_revision_conflicts_preserve_both_documents_and_frozen_history(self):
        base=read_document(self.case,'report')['revision']
        self.save('report',{'title':'First'},base)
        report=self.freeze().json()
        before=(self.case/DOC_FILES['report']).read_bytes()
        self.assertEqual(409,self.save('report',{'title':'Lost update'},base).status_code)
        self.assertEqual(before,(self.case/DOC_FILES['report']).read_bytes())
        self.save('report',{'title':'Second'})
        self.assertEqual('First',report_record(self.case,report['id'])['document']['title'])
        self.assertEqual(409,self.freeze(draft_revision=base).status_code)
        self.assertEqual(409,self.freeze(revision='0'*64).status_code)

    def test_report_freezes_source_surface_manifest_above_document_size_limit(self):
        directory=self.case/'geometry/revisions/r000001';directory.mkdir(parents=True)
        (self.case/'geometry/active.json').write_text(json.dumps({'revision':'r000001','geometry_hash':'a'*64}))
        manifest={'export_units':'m','bounds':{'min':[0,0,0],'max':[1,1,1]},'patches':[{'triangle_indices':list(range(250000))}]}
        path=directory/'manifest.json';path.write_text(json.dumps(manifest))
        (directory/'entity-map.json').write_text('{"bodies":[]}')
        original=path.read_bytes();before=case_access.revision(self.case)
        self.save('report',{'title':'Reference surface evidence'})
        result=self.freeze();self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.json()['evidence']['files']['geometry/revisions/r000001/manifest.json'],hashlib.sha256(original).hexdigest())
        self.assertEqual(path.read_bytes(),original)
        self.assertEqual(case_access.revision(self.case),before)

    def test_non_null_binary_result_freezes_bounded_diagnostics_and_original_bytes(self):
        header=b'FoamFile { format binary; class volScalarField; object rDeltaT; }\ndimensions [0 0 -1 0 0 0 0];\n'
        path=self.case/'10/rDeltaT';path.parent.mkdir()
        path.write_bytes(header+b'\xff$@()'*24000)
        before=path.read_bytes();revision=case_access.revision(self.case)
        self.save('report',{'title':'Binary native output'})
        response=self.freeze();self.assertEqual(200,response.status_code,response.text)
        record=response.json();row=record['evidence']['result_fields'][0]['fields'][0]
        self.assertEqual('binary',row['format'])
        self.assertEqual([{'code':'binary_input','source':'10/rDeltaT'}],row['unresolved'])
        self.assertEqual(hashlib.sha256(before).hexdigest(),record['evidence']['artifacts']['10/rDeltaT']['sha256'])
        self.assertEqual(record,report_record(self.case,record['id']))
        self.assertEqual(before,path.read_bytes());self.assertEqual(revision,case_access.revision(self.case))

    def test_named_native_quantity_freezes_definitions_and_samples_for_report_and_knowledge(self):
        from core import post_processing as post
        table=self.case/'postProcessing/flux/0/surfaceFieldValue.dat'
        table.parent.mkdir(parents=True)
        table.write_text('# Time min sum(phi)\n0 -1 0\n1 -5 -0.125\n')
        row=post.catalog(self.case)['sources'][0]['tables'][0]
        plan=post.Plan(quantities=[post.Quantity(id='mass',name='Mass flow <review>',unit='kg/s',table_id=row['id'],series='sum(phi)',operation='sum',field='phi')])
        post.save_plan(self.case,plan,post.read_plan(self.case)['revision'],case_access.revision(self.case))
        self.save('report',{'title':'Frozen engineering quantities'})
        response=self.freeze();self.assertEqual(200,response.status_code,response.text)
        record=response.json();self.assertIn(post.DOCUMENT,record['evidence']['files'])
        self.assertIn('postProcessing/flux/0/surfaceFieldValue.dat',record['evidence']['artifacts'])
        table.write_text('# Time sum(phi)\n0 0\n1 999\n')
        post.save_plan(self.case,post.Plan(),post.read_plan(self.case)['revision'],case_access.revision(self.case))
        html=self.client.get('/case/study/report',params={'case_path':str(self.case),'report_id':record['id']}).text
        self.assertIn('Mass flow &lt;review&gt;',html);self.assertIn('-0.125',html);self.assertNotIn('999 at 1',html);self.assertNotIn('min: -5',html)
        entry={'title':'Mass flow evidence','applicability':'This saved output only','report_id':record['id'],'evidence_paths':['postProcessing/flux/0/surfaceFieldValue.dat',post.DOCUMENT]}
        saved=self.save('knowledge',{'entries':[entry]});self.assertEqual(200,saved.status_code,saved.text)

    def test_html_is_escaped_navigable_and_downloadable_and_evidence_integrity_is_checked(self):
        self.save('report',{'title':'<script>alert(1)</script>','findings':'<img src=x onerror=x>'})
        record=self.freeze().json()
        page=self.client.get('/case/study/report',params={'case_path':str(self.case),'report_id':record['id'],'download':True})
        self.assertEqual(200,page.status_code,page.text)
        self.assertNotIn('<script>',page.text);self.assertIn('&lt;script&gt;',page.text)
        self.assertIn('href="#evidence"',page.text)
        self.assertIn('attachment;',page.headers['Content-Disposition'])
        path=self.case/f'.prepfoam/reports/{record["id"]}.json'
        changed=json.loads(path.read_text());changed['evidence']['input_revision']='0'*64;path.write_text(json.dumps(changed))
        refused=self.client.get('/case/study/report',params={'case_path':str(self.case),'report_id':record['id']})
        self.assertEqual(422,refused.status_code)

    def test_knowledge_requires_real_report_evidence_and_reviewed_entries_have_reviewer(self):
        record=self.freeze().json()
        entry={'title':'Pressure convention','applicability':'This solver/version only','observation':'Inspect native units',
               'recommendation':'Confirm dimensions before transfer','limitations':'Not universal','report_id':record['id'],
               'evidence_paths':[next(iter(record['evidence']['files']))]}
        self.assertEqual(200,self.save('knowledge',{'entries':[entry]}).status_code)
        scoped=self.call('GET',f'cases/{self.record["case_id"]}/study?kind=knowledge')
        self.assertEqual(200,scoped.status_code,scoped.text)
        self.assertEqual(entry['title'],scoped.json()['document']['entries'][0]['title'])
        self.assertEqual(404,self.call('GET','cases/00000000-0000-0000-0000-000000000001/study?kind=knowledge').status_code)
        self.assertEqual(422,self.save('knowledge',{'entries':[{**entry,'review':'reviewed'}]}).status_code)
        self.assertEqual(422,self.save('knowledge',{'entries':[{**entry,'evidence_paths':['/etc/passwd']}]}).status_code)
        entry.update(review='reviewed',reviewer='Human expert')
        self.assertEqual(200,self.save('knowledge',{'entries':[entry]}).status_code)
        found=self.client.get('/case/study/knowledge/search',params={'q':'Pressure'}).json()['matches']
        self.assertEqual(1,len(found));self.assertEqual(self.record['case_id'],found[0]['case_id'])
        self.assertEqual(200,self.client.get('/case/study/report/reference',params={'case_id':self.record['case_id'],'report_id':record['id']}).status_code)
        self.assertEqual(404,self.client.get('/case/study/report/reference',params={'case_id':'00000000-0000-0000-0000-000000000001','report_id':record['id']}).status_code)

    def test_traversal_and_oversized_or_invalid_documents_do_not_overwrite_saved_bytes(self):
        self.save('report',{'title':'Retained'})
        before=(self.case/DOC_FILES['report']).read_bytes()
        self.assertEqual(422,self.save('report',{'title':'x'*161}).status_code)
        self.assertEqual(400,self.client.get('/case/study/report',params={'case_path':str(self.case),'report_id':'../outside'}).status_code)
        self.assertEqual(before,(self.case/DOC_FILES['report']).read_bytes())

    def test_document_link_cannot_redirect_a_save_into_scientific_inputs(self):
        target=self.case/'system/controlDict'
        before=target.read_bytes()
        alias=self.case/DOC_FILES['report'];alias.parent.mkdir(exist_ok=True)
        alias.symlink_to(target)
        response=self.client.get('/case/study/document',params={'case_path':str(self.case),'kind':'report'})
        self.assertEqual(403,response.status_code)
        self.assertEqual(before,target.read_bytes())

    def test_actual_function_object_output_is_frozen_without_claiming_convergence(self):
        path=self.case/'postProcessing/forces/1/force.dat';path.parent.mkdir(parents=True);path.write_text('# Time Fx Fy Fz\n1 0.125 0 0\n')
        report=self.freeze().json()
        evidence=report['evidence']['artifacts'][path.relative_to(self.case).as_posix()]
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),evidence['sha256'])
        self.assertIn('0.125',evidence['tail'])
        self.assertEqual('artifacts_present_unvalidated',report['evidence']['results_status'])
        path.write_text('2 0.5 0 0\n')
        self.assertIn('0.125',report_record(self.case,report['id'])['evidence']['artifacts'][path.relative_to(self.case).as_posix()]['tail'])


if __name__=='__main__':unittest.main()
