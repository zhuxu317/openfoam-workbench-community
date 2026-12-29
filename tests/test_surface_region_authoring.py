from __future__ import annotations
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from fastapi import HTTPException
from tests import test_codex_bridge as helpers
from core import case_access, surface_partitions
from core.surface_region_authoring import RegionCommand,inspect,preview,apply,operate
from scripts.stl_boundary_fixture import create

class SurfaceRegionAuthoringTests(unittest.TestCase):
    pair=helpers.CodexBridgeTests.pair
    call=helpers.CodexBridgeTests.call
    def setUp(self):
        helpers.CodexBridgeTests.setUp(self)
        self.case=self.cases/'partition';create(self.case)
        from core import plugin_workspace
        self.record=plugin_workspace.bind_case(self.case)
        self.base=case_access.revision(self.case)
        self.context=inspect(self.case,RegionCommand(body_name='Flow'))
    def proposal(self,**extra):
        return RegionCommand(mode='preview',body_name='Flow',source_hash=self.context['source_hash'],domain_kind='fluid_boundary',regions=[{'name':'inlet','role':'inlet','selector':{'mode':'plane','normal':[-1,0,0],'point':[0,0,0]}},{'name':'outlet','role':'outlet','selector':{'mode':'plane','normal':[1,0,0],'point':[3,0,0]}}],remainder={'name':'walls'},**extra)
    def test_real_stl_typed_preview_apply_read_and_export_retains_original(self):
        source=self.case/'geometry/Flow.stl';original=source.read_bytes()
        request={'case_id':self.record['case_id'],'expected_revision':self.base,'request_id':'region-preview','preview':True,'confirm':False,'action':{'kind':'surface_regions','command':self.proposal().model_dump(mode='json')}}
        response=self.call('POST','execute',request)
        self.assertEqual(200,response.status_code,response.text);r=response.json()['result']
        self.assertEqual([32,32,128],[g['triangle_count'] for g in r['regions']])
        self.assertNotIn('triangles',r['regions'][0])
        req={**request,'request_id':'region-apply','preview':False,'confirm':True,'action':{'kind':'surface_regions','command':{'mode':'apply','body_name':'Flow','preview_id':r['preview_id']}}}
        response=self.call('POST','execute',req);self.assertEqual(200,response.status_code,response.text)
        self.assertEqual('applied',response.json()['status']);self.assertEqual('not_modified',response.json()['result']['field_conditions'])
        self.assertEqual(response.json(),self.call('POST','execute',req).json())
        self.assertEqual(original,source.read_bytes());self.assertNotEqual(self.base,case_access.revision(self.case))
        self.assertEqual(3,len(surface_partitions.mesh_regions(self.case,[('Flow',source)])['Flow']['regions']))
    def test_overlaps_empty_omissions_and_names_rejected_before_save(self):
        for change in ('overlap','empty','missing','name'):
            cmd=self.proposal()
            if change=='overlap':cmd.regions[1].selector=cmd.regions[0].selector
            if change=='empty':cmd.regions[0].selector.point=(10,0,0)
            if change=='missing':cmd.remainder=None
            if change=='name':cmd.regions[1].name='inlet'
            with self.assertRaises(ValueError):preview(self.case,cmd,self.base)
            self.assertFalse((self.case/surface_partitions.STORE/'current.json').exists())
    def test_stale_source_and_other_body_are_refused(self):
        record=preview(self.case,self.proposal(),self.base)
        cmd=RegionCommand(mode='apply',body_name='Other',preview_id=record['preview_id'])
        with self.assertRaises(HTTPException):apply(self.case,cmd,self.base)
        cmd.body_name='Flow'
        (self.case/'geometry/Flow.stl').write_text('changed')
        with self.assertRaises(HTTPException):apply(self.case,cmd,self.base)
        self.assertFalse((self.case/surface_partitions.STORE/'current.json').exists())
    def test_manifest_tamper_rejected_without_writing(self):
        record=preview(self.case,self.proposal(),self.base);p=self.case/surface_partitions.STORE/'previews'/record['preview_id']/'preview.json';d=json.loads(p.read_text());d['regions'][0]['role']='wall';p.write_text(json.dumps(d))
        with self.assertRaises(HTTPException):apply(self.case,RegionCommand(mode='apply',body_name='Flow',preview_id=record['preview_id']),self.base)
        self.assertFalse((self.case/surface_partitions.STORE/'current.json').exists())
    def test_solid_ports_pending_and_running_jobs_are_blocked(self):
        cmd=self.proposal();cmd.domain_kind='solid_surface';r=preview(self.case,cmd,self.base)
        self.assertTrue(r['pending_intent'])
        with self.assertRaises(HTTPException):apply(self.case,RegionCommand(mode='apply',body_name='Flow',preview_id=r['preview_id']),self.base)
        r=preview(self.case,self.proposal(),self.base)
        with patch('core.case_access.check_idle',side_effect=HTTPException(409,'running')):
            with self.assertRaises(HTTPException):apply(self.case,RegionCommand(mode='apply',body_name='Flow',preview_id=r['preview_id']),self.base)
    def test_coplanar_spatial_range_reports_actual_triangle_extent(self):
        from core.surface_region_authoring import mesh,select,summary,Selector
        m=mesh(self.case,'Flow');s=Selector(mode='plane',normal=(0,0,1),point=(0,0,1),lower=(.4,.2,.99),upper=(2.1,.8,1.01));ids=select(m,s);bounds=summary(m,sorted(ids))['bounds']
        self.assertTrue(ids);self.assertLess(bounds['min'][0],s.lower[0]);self.assertEqual('original_triangle_edges',self.context['precision'])
        huge=select(m,Selector(mode='plane',normal=(1e308,0,0),point=(3,0,0)))
        self.assertEqual(32,len(huge))

    def test_exact_proposal_read_is_scoped_and_revision_bound(self):
        from core.surface_region_authoring import proposals
        record=preview(self.case,self.proposal(),self.base)
        self.assertEqual(record['preview_id'],proposals(self.case,'Flow')[0]['preview_id'])
        self.assertEqual(record,proposals(self.case,'Flow',record['preview_id']))
        self.assertEqual([],proposals(self.case,'Other'))
        with self.assertRaises(HTTPException):proposals(self.case,'Other',record['preview_id'])
        (self.case/'.viscfd_metadata.json').write_text((self.case/'.viscfd_metadata.json').read_text()+'\n')
        self.assertEqual([],proposals(self.case,'Flow'))
        with self.assertRaises(HTTPException):proposals(self.case,'Flow',record['preview_id'])

    def test_preview_and_apply_artifact_tamper_and_active_job_guards(self):
        with patch('core.case_access.check_idle',side_effect=HTTPException(409,'running')):
            with self.assertRaises(HTTPException):preview(self.case,self.proposal(),self.base)
        self.assertFalse((self.case/surface_partitions.STORE).exists())
        record=preview(self.case,self.proposal(),self.base)
        (self.case/record['surface_path']).write_text('tampered')
        with self.assertRaises(HTTPException):apply(self.case,RegionCommand(mode='apply',body_name='Flow',preview_id=record['preview_id']),self.base)
        self.assertFalse((self.case/surface_partitions.STORE/'current.json').exists())

    def test_metadata_write_failure_rolls_back_and_retry_does_not_double_apply(self):
        from core import plugin_workspace as store
        record=preview(self.case,self.proposal(),self.base)
        request={'case_id':self.record['case_id'],'expected_revision':self.base,'request_id':'failed-apply','preview':False,'confirm':True,'action':{'kind':'surface_regions','command':{'mode':'apply','body_name':'Flow','preview_id':record['preview_id']}}}
        import os
        replace=os.replace
        def fail_once(src,dst):
            if Path(dst).name=='.viscfd_metadata.json' and not getattr(fail_once,'failed',False):
                fail_once.failed=True
                raise OSError('injected metadata failure')
            return replace(src,dst)
        with patch('core.surface_region_authoring.os.replace',side_effect=fail_once):
            with self.assertRaises(OSError):operate('test-client',request)
        self.assertEqual(self.base,case_access.revision(self.case))
        self.assertFalse((self.case/surface_partitions.STORE/'current.json').exists())
        self.assertEqual('failed',operate('test-client',request)['status'])

    def test_gui_and_typed_contract_share_exact_proposal_and_reject_unknown_fields(self):
        from api.surface_regions import context,region_proposals,command,Request
        from pydantic import ValidationError
        record=preview(self.case,self.proposal(),self.base)
        result=context(str(self.case),'Flow')
        self.assertEqual(192,len(result['result']['triangles']))
        self.assertEqual(record,region_proposals(str(self.case),'Flow',record['preview_id'])['proposals'])
        with self.assertRaises(HTTPException):region_proposals(str(self.case),'Flow','../other')
        with self.assertRaises(ValidationError):RegionCommand(body_name='Flow',shell='forbidden')
        response=command(Request(case_path=str(self.case),expected_revision=self.base,request_id='gui-save',confirm=True,command=RegionCommand(mode='apply',body_name='Flow',preview_id=record['preview_id'])))
        self.assertEqual('applied',response['status'])
        self.assertTrue(context(str(self.case),'Flow')['result']['saved'])

    def test_previous_labels_are_only_restorable_for_identical_source_triangles(self):
        record=preview(self.case,self.proposal(),self.base)
        apply(self.case,RegionCommand(mode='apply',body_name='Flow',preview_id=record['preview_id']),self.base)
        current=self.case/surface_partitions.STORE/'current.json'
        saved=json.loads(current.read_text());saved['previous_revision']='earlier';current.write_text(json.dumps(saved))
        history=self.case/surface_partitions.STORE/'revisions/earlier.json'
        history.write_text(json.dumps({'bodies':{'Flow':record}}))
        self.assertEqual(record,inspect(self.case,RegionCommand(body_name='Flow'))['previous'])
        record['source_hash']='f'*64;history.write_text(json.dumps({'bodies':{'Flow':record}}))
        observed=inspect(self.case,RegionCommand(body_name='Flow'))
        self.assertNotIn('previous',observed);self.assertTrue(observed['previous_stale'])

    def test_gui_retry_of_started_and_failed_operations_is_not_an_applied_receipt(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from api.surface_regions import router
        from core import plugin_workspace as store
        app=FastAPI();app.include_router(router)
        with TestClient(app) as client:
            for status in ('started','failed'):
                request_id='review-'+status
                request={'case_id':self.record['case_id'],'expected_revision':self.base,'request_id':request_id,'preview':False,'confirm':True,
                    'action':{'kind':'surface_regions','command':RegionCommand(mode='apply',body_name='Flow',preview_id='d'*32).model_dump(mode='json')}}
                with store.db() as db:store.put(db,'operation','workbench-ui:'+request_id,{'status':status,'request':request,'error':'fixture failure' if status=='failed' else ''})
                payload={'case_path':str(self.case),'expected_revision':self.base,'request_id':request_id,'confirm':True,'command':request['action']['command']}
                first=client.post('/surface-regions/command',json=payload);second=client.post('/surface-regions/command',json=payload)
                self.assertEqual(200,first.status_code,first.text);self.assertEqual(first.json(),second.json())
                self.assertEqual('unknown' if status=='started' else 'failed',first.json()['status']);self.assertNotIn('revision',first.json())
                self.assertEqual(self.base,case_access.revision(self.case));self.assertFalse((self.case/surface_partitions.STORE/'current.json').exists())
