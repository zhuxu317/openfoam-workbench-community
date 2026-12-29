from __future__ import annotations

import copy
import base64
import hashlib
import json
import struct
import zlib
from pathlib import Path
import unittest
from xml.etree import ElementTree as ET
from fastapi import HTTPException

from tests import test_codex_bridge as helpers
from api import case as case_api
from core import case_access, project_diagrams as diagrams
from core.case_schematic import observe, delivery_svg
from core.simulation_plan import PlanDocument, read_plan, save_plan


class ProjectDiagramTests(unittest.TestCase):
    pair=helpers.CodexBridgeTests.pair
    call=helpers.CodexBridgeTests.call

    def setUp(self):
        helpers.CodexBridgeTests.setUp(self)
        self.client.app.include_router(case_api.router)

    def execute(self,mode='generate',**extra):
        return diagrams.execute(self.case,{'mode':mode,'document_revision':diagrams.status(self.case)['document_revision'],**extra},case_access.revision(self.case))

    def captures(self):
        def chunk(kind,payload):return struct.pack('>I',len(payload))+kind+payload+struct.pack('>I',zlib.crc32(kind+payload))
        raw=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',64,64,8,2,0,0,0))+chunk(b'IDAT',zlib.compress((b'\0'+b'\xc0\xd0\xe0'*64)*64))+chunk(b'IEND',b'')
        return {view['id']:{'image_data_url':'data:image/png;base64,'+base64.b64encode(raw).decode(),
            'width':64,'height':64,'renderer':'three','source_mode':'geometry','source_basis':view['source_basis'],
            'camera':{'position':[0,0,10],'focalPoint':[0,0,0],'viewUp':[0,1,0],'parallelProjection':True,'parallelScale':1},
            'visible_entities':['actual-body'],'plane':'xy','annotations':[]} for view in diagrams.status(self.case)['views']}

    def test_real_surface_delivery_keeps_small_json_and_exports_self_contained_images(self):
        revision=case_access.revision(self.case);captures=self.captures()
        result=self.execute(captures=captures)
        self.assertEqual('real_surfaces',result['documentation']['rendering'])
        frozen=diagrams.frozen(self.case);record=frozen['record']
        self.assertEqual(2,record['schema_version']);self.assertLess(len(json.dumps(record)),60_000)
        self.assertNotIn('image_data_url',json.dumps(record))
        for capture in record['captures'].values():
            self.assertTrue(diagrams.image_asset(self.case,capture['sha256']).startswith(b'\x89PNG'))
            response=self.client.get('/case/diagrams/image',params={'case_path':str(self.case),'sha256':capture['sha256']})
            self.assertEqual(200,response.status_code);self.assertEqual('image/png',response.headers['content-type'])
        for name in ('engineering_plan.svg','spatial_overview.svg','source.drawio'):
            exported=diagrams.artifact(self.case,name)
            self.assertIn('data:image/png',exported);self.assertNotIn('/api/case/diagrams/image',exported);ET.fromstring(exported)
        response=self.client.get('/case/guide',params={'case_path':str(self.case)})
        self.assertEqual(200,response.status_code);self.assertIn('img-src data:',response.headers['content-security-policy'])
        self.assertIn('href="data:image/png;base64,',response.text);self.assertNotIn('href="/api/case/diagrams/image',response.text)
        from core import study_documents
        draft=study_documents.read_document(self.case,'report')
        report=study_documents.freeze_report(self.case,revision,draft['revision'])
        self.assertLess(len(json.dumps(report).encode()),512_000)
        self.execute()
        self.assertIn('real surfaces',diagrams.render_frozen(frozen))
        self.assertIn('href="data:image/png;base64,',diagrams.render_frozen(frozen,self.case))
        self.assertIn('href="data:image/png;base64,',study_documents.render_report(report,self.case))
        self.assertEqual(revision,case_access.revision(self.case))

    def test_real_capture_rejects_stale_sources_unknown_anchors_and_mismatched_pixels(self):
        for transform,status in [(lambda c:c['engineering_plan'].update(source_basis='a'*64),409),
            (lambda c:c['engineering_plan'].update(width=128),422),
            (lambda c:c['engineering_plan'].update(image_data_url='data:image/svg+xml;base64,PHN2Zz4='),422),
            (lambda c:c['engineering_plan'].update(annotations=[{'marker_id':'invented','entity':'invented','point':[0,0,0],'screen':[.5,.5],'kind':'body_surface'}]),422)]:
            captures=self.captures();transform(captures)
            with self.assertRaises(HTTPException) as failure:self.execute(captures=captures)
            self.assertEqual(status,failure.exception.status_code)
        self.assertFalse((self.case/diagrams.MANIFEST).exists())

    def test_anchor_world_point_must_project_to_the_saved_pixel(self):
        save_plan(self.case,PlanDocument(schematic={'markers':[{'id':'supply','label':'Supply','position_m':[0,0,0]}]}),read_plan(self.case)['revision'])
        captures=self.captures()
        anchor={'marker_id':'supply','entity':'supply','point':[0,0,0],'screen':[.5,.5],'kind':'declared_coordinate'}
        captures['engineering_plan']['annotations']=[anchor]
        self.execute(captures=captures)
        captures=self.captures();captures['engineering_plan']['annotations']=[{**anchor,'screen':[.2,.5]}]
        with self.assertRaises(HTTPException) as failure:self.execute(captures=captures)
        self.assertEqual(422,failure.exception.status_code)

    def test_rendered_mesh_freshness_detects_point_changes_and_assets_detect_tampering(self):
        target=self.case/'constant/polyMesh/points';target.parent.mkdir(parents=True,exist_ok=True);target.write_text('first points')
        self.execute(captures=self.captures())
        target.write_text('changed points')
        self.assertEqual({'stale'},{view['status'] for view in diagrams.status(self.case)['views']})
        record=diagrams.frozen(self.case)['record'];sha=next(iter(record['captures'].values()))['sha256']
        (self.case/f'.prepfoam/project-diagrams/assets/{sha}.png').write_bytes(b'bad')
        with self.assertRaises(HTTPException) as failure:diagrams.status(self.case)
        self.assertEqual(409,failure.exception.status_code)

    def test_creation_records_two_tasks_and_empty_geometry_waits_without_native_work(self):
        created=self.call('POST','cases',{'name':'diagram-blank','preset':'blank','request_id':'diagram-create'})
        self.assertEqual(200,created.status_code,created.text)
        value=created.json();self.assertEqual(2,len(value['documentation']['tasks']))
        self.assertEqual({'waiting_geometry'},{row['status'] for row in value['documentation']['views']})
        self.assertTrue((self.cases/'diagram-blank'/diagrams.MANIFEST).is_file())
        self.assertEqual('real-surface-project-documentation',value['documentation']['policy']['id'])
        self.assertFalse(value['documentation']['policy']['constraints']['generate_mesh'])
        self.assertEqual('waiting_for_surfaces',value['documentation']['capture_recipe']['status'])
        self.assertEqual(value,self.call('POST','cases',{'name':'diagram-blank','preset':'blank','request_id':'diagram-create'}).json())

    def test_generic_policy_prefers_actual_sources_and_requires_explicit_approximation(self):
        metadata=self.case/'.viscfd_metadata.json'
        document=json.loads(metadata.read_text()) if metadata.exists() else {}
        document['workflow']={'geometry':{'params':{'modules':[{'name':'unseen_part','stl_url':'/results/static/unseen_part.stl'}]}}}
        metadata.write_text(json.dumps(document))
        before=metadata.read_bytes();state=diagrams.status(self.case)
        self.assertEqual('geometry',state['capture_recipe']['source'])
        self.assertEqual('real_surfaces_required',state['capture_status'])
        self.assertEqual('real-surface-project-documentation',state['policy']['id'])
        self.assertEqual(before,metadata.read_bytes())
        with self.assertRaises(HTTPException) as failure:self.execute()
        self.assertEqual(409,failure.exception.status_code)
        self.execute(allow_envelope=True)
        self.assertEqual('real_surfaces_required',diagrams.status(self.case)['capture_status'])

    def test_unseen_native_mesh_case_gets_mesh_recipe_without_cad_or_automatic_work(self):
        target=self.cases/'arbitrary_new_project_29'
        mesh=target/'constant/polyMesh';mesh.mkdir(parents=True)
        (target/'system').mkdir();(target/'system/controlDict').write_text('application simpleFoam;')
        for name in ('points','faces','boundary'):(mesh/name).write_text('saved '+name)
        before={p.relative_to(target).as_posix():p.read_bytes() for p in target.rglob('*') if p.is_file()}
        state=diagrams.status(target)
        self.assertEqual('mesh',state['capture_recipe']['source'])
        self.assertEqual(['mesh'],state['capture_recipe']['available_sources'])
        self.assertEqual({'not_generated'},{view['status'] for view in state['views']})
        self.assertEqual(before,{p.relative_to(target).as_posix():p.read_bytes() for p in target.rglob('*') if p.is_file()})

    def test_plan_plane_uses_extents_and_not_case_names(self):
        data=observe(self.case)
        data['domain_m']={'min':[0,0,0],'max':[4,.1,3]}
        self.assertEqual('xz',diagrams.capture_recipe(self.case,data)['plane'])
        data['domain_m']={'min':[0,0,0],'max':[.1,4,3]}
        self.assertEqual('yz',diagrams.capture_recipe(self.case,data)['plane'])

    def test_legacy_reads_are_pure_and_generation_preserves_scientific_revision(self):
        before={p.relative_to(self.case).as_posix():p.read_bytes() for p in self.case.rglob('*') if p.is_file()}
        revision=case_access.revision(self.case)
        state=diagrams.status(self.case);self.assertFalse(state['registered'])
        self.assertEqual({'not_generated'},{row['status'] for row in state['views']})
        self.assertEqual(before,{p.relative_to(self.case).as_posix():p.read_bytes() for p in self.case.rglob('*') if p.is_file()})
        preview=diagrams.execute(self.case,{'mode':'generate','document_revision':state['document_revision']},revision,preview=True)
        self.assertFalse(preview['persisted']);self.assertFalse((self.case/diagrams.MANIFEST).exists())
        receipt=self.execute()
        self.assertFalse(receipt['case_inputs_changed']);self.assertEqual(revision,case_access.revision(self.case))
        self.assertEqual({'needs_review'},{row['status'] for row in receipt['documentation']['views']})
        for name in ('engineering_plan.svg','spatial_overview.svg','source.drawio'):ET.fromstring(diagrams.artifact(self.case,name))
        for relative,raw in before.items():self.assertEqual(raw,(self.case/relative).read_bytes())

    def test_named_review_is_separate_and_stale_inputs_reject_review(self):
        self.execute()
        with self.assertRaises(HTTPException) as failure:self.execute('review')
        self.assertEqual(422,failure.exception.status_code)
        reviewed=self.execute('review',reviewer='Human reviewer')
        self.assertEqual({'reviewed'},{row['status'] for row in reviewed['documentation']['views']})
        doc=PlanDocument(schematic={'markers':[{'id':'supply','label':'Supply','role':'inlet','position_m':[0,0,0],'direction':[1,0,0],'condition':'2 m/s'}]})
        save_plan(self.case,doc,read_plan(self.case)['revision'])
        state=diagrams.status(self.case)
        self.assertEqual(['stale','reviewed'],[row['status'] for row in state['views']])
        with self.assertRaises(HTTPException) as failure:self.execute('review',reviewer='Human reviewer')
        self.assertEqual(409,failure.exception.status_code)

    def test_narrative_only_edit_does_not_stale_the_images_but_geometry_changes_do(self):
        self.execute();original=diagrams.status(self.case)
        save_plan(self.case,PlanDocument(background='A new explanatory paragraph'),read_plan(self.case)['revision'])
        self.assertEqual([r['source_basis'] for r in original['views']],[r['source_basis'] for r in diagrams.status(self.case)['views']])
        path=self.case/'system/blockMeshDict';path.write_text(path.read_text().replace('(1 0 0)','(2 0 0)'))
        if observe(self.case)['domain_m']=={'min':[0,0,0],'max':[1,1,1]}:self.fail('Fixture edit did not change the geometric extent')
        self.assertEqual({'stale'},{row['status'] for row in diagrams.status(self.case)['views']})

    def test_unknown_outlet_has_a_visible_label_without_a_guessed_location(self):
        save_plan(self.case,PlanDocument(schematic={'markers':[{'id':'outlet','label':'Return port','role':'outlet','condition':'0 Pa','note':'Not located'}]}),read_plan(self.case)['revision'])
        data=observe(self.case);self.assertIsNone(data['markers'][0]['anchor_m'])
        for view in diagrams.VIEWS:
            figure=delivery_svg(data,view)
            self.assertIn('Outlet',figure);self.assertIn('Return port',figure);self.assertIn('Location not defined',figure)
            self.assertNotIn('data-marker-id="outlet"',figure)

    def test_exact_document_revision_and_case_revision_are_required(self):
        before=diagrams.status(self.case)['document_revision'];self.execute()
        with self.assertRaises(HTTPException) as failure:diagrams.execute(self.case,{'mode':'generate','document_revision':before},case_access.revision(self.case))
        self.assertEqual(409,failure.exception.status_code)
        with self.assertRaises(HTTPException) as failure:diagrams.execute(self.case,{'mode':'generate','document_revision':diagrams.status(self.case)['document_revision']},'a'*64)
        self.assertEqual(409,failure.exception.status_code)

    def test_api_artifacts_and_generic_plugin_transport_are_scoped_and_idempotent(self):
        identifier=self.record['case_id'];revision=case_access.revision(self.case)
        status=self.call('GET','cases/'+identifier+'/harness').json()['documentation']
        payload={'case_id':identifier,'expected_revision':revision,'request_id':'generate-pictures',
            'action':{'kind':'project_diagrams','mode':'generate','document_revision':status['document_revision']}}
        first=self.call('POST','execute',payload);self.assertEqual(200,first.status_code,first.text)
        self.assertEqual(first.json(),self.call('POST','execute',payload).json())
        history=self.client.get('/codex-bridge/connections',headers={'X-Workbench-UI':'1'})
        self.assertEqual(200,history.status_code,history.text)
        self.assertIn(first.json()['operation_id'],[row.get('operation_id') for row in history.json()['operations']])
        response=self.client.get('/case/diagrams/artifact',params={'case_path':str(self.case),'name':'source.drawio'})
        self.assertEqual(200,response.status_code,response.text);self.assertIn('attachment',response.headers['content-disposition'])
        self.assertEqual(2,len(ET.fromstring(response.text).findall('diagram')))
        self.assertEqual(404,self.client.get('/case/diagrams/artifact',params={'case_path':str(self.case),'name':'../../outside'}).status_code)
        changed=copy.deepcopy(payload);changed['action']['mode']='review'
        self.assertEqual(409,self.call('POST','execute',changed).status_code)

    def test_legacy_receipt_cannot_break_connections_or_leak_into_client_history(self):
        from core import plugin_workspace as store
        legacy={'status':'diagram_generated','request':{'action':{'kind':'project_diagrams'}}}
        with store.db() as connection:store.put(connection,'operation','legacy-documentation',legacy)
        response=self.client.get('/codex-bridge/connections',headers={'X-Workbench-UI':'1'})
        self.assertEqual(200,response.status_code,response.text)
        self.assertIn(legacy,response.json()['operations'])
        self.assertEqual([],store.operation_rows('different-client'))
        with store.db() as connection:self.assertEqual(legacy,store.get(connection,'operation','legacy-documentation'))

    def test_html_escapes_authored_labels_and_has_both_live_preview_styles(self):
        from core.case_guide import render
        save_plan(self.case,PlanDocument(schematic={'markers':[{'id':'note','label':'<script>bad</script>','condition':'<img onerror=x>'}]}),read_plan(self.case)['revision'])
        html=render(self.case)
        self.assertIn('Engineering plan',html);self.assertIn('Spatial overview',html)
        self.assertNotIn('<script>bad',html);self.assertNotIn('<img onerror',html)

    def test_tampered_bundle_and_symlinked_document_never_overwrite_sources(self):
        self.execute();manifest=json.loads((self.case/diagrams.MANIFEST).read_text())
        path=self.case/f'.prepfoam/project-diagrams/bundles/{manifest["bundle"]}.json'
        record=json.loads(path.read_text());record['files']['engineering_plan.svg']='tampered';path.write_text(json.dumps(record))
        with self.assertRaises(HTTPException) as failure:diagrams.status(self.case)
        self.assertEqual(409,failure.exception.status_code)
        target=self.case/diagrams.MANIFEST;target.unlink();outside=self.root/'outside';outside.write_text('{}')
        try:target.symlink_to(outside)
        except OSError:self.skipTest('Symlinks unavailable')
        with self.assertRaises(HTTPException) as failure:diagrams.status(self.case)
        self.assertEqual(403,failure.exception.status_code)
        self.assertEqual('{}',outside.read_text())

    def test_copied_case_requires_fresh_document_review_and_svg_is_bounded(self):
        self.execute();self.execute('review',reviewer='Human reviewer')
        data=observe(self.case);data['case_name']='different-case'
        self.assertEqual({'stale'},{row['status'] for row in diagrams.status(self.case,data)['views']})
        for svg in ('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
                    '<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>',
                    '<svg xmlns="http://www.w3.org/2000/svg"><rect fill="url(https://example.com)"/></svg>'):
            with self.assertRaises(ValueError):diagrams.validate_svg(svg)

    def test_colocated_marker_callouts_share_a_legible_reference_without_moving_anchors(self):
        from core.case_schematic import delivery_scene
        document=PlanDocument(schematic={'markers':[{'id':'a','label':'Authored supply','position_m':[0,0,0]},
            {'id':'b','label':'Other source at same point','position_m':[0,0,0]}]})
        save_plan(self.case,document,read_plan(self.case)['revision'])
        for view in diagrams.VIEWS:
            marks=delivery_scene(observe(self.case),view)
            self.assertEqual(['B1, B2'],[row['label'] for row in marks if row['kind']=='text' and row.get('marker_id')])
            self.assertEqual(1,len([row for row in marks if row['kind']=='circle']))
