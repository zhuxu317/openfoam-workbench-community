from __future__ import annotations
import copy, hashlib, json, tempfile, unittest
from unittest.mock import patch
from pathlib import Path
from tests import test_case_preparation as helpers
from tests.test_case_preparation import flow_configuration, parameter, syntax_pass
from core import case_configuration as config, case_preparation as prep
from core.rans_step import example_configuration, step_inputs, step_files, reference, native_findings
from core.native_value_adoption import plan as adoption_plan, _entries, _tokens
from core import case_access


def entries(text):
    return _entries(text)[0]


def assert_native(test, text, key, value):
    test.assertEqual(_tokens(value), _tokens(entries(text)[key]))


class StepContractTests(unittest.TestCase):
    def configuration(self):
        return config.Configuration.model_validate(example_configuration())

    def test_exact_source_geometry_and_patch_roles(self):
        c=self.configuration(); ref=reference(); files=step_files(c)
        self.assertEqual(26,len(ref['vertices_h'])); self.assertEqual(6,len(ref['blocks']))
        self.assertEqual(['patch','patch','symmetryPlane','symmetryPlane','wall','wall','empty','empty'],[p['type'] for p in ref['patches']])
        self.assertIn([0.,0.,1.],ref['vertices_h']); self.assertIn([0.,1.,1.],ref['vertices_h'])
        self.assertIn('(15 2 3 16)',files['system/blockMeshDict'])
        self.assertEqual(6,files['system/blockMeshDict'].count('hex '))
        self.assertIn('(4 16 1)',files['system/blockMeshDict']); self.assertIn('scale 0.0127;',files['system/blockMeshDict'])
        c.backward_step.step_height_m=0.0254
        changed=step_files(c)
        self.assertIn('scale 0.0254;',changed['system/blockMeshDict'])
        self.assertIn('(0.1016 0.0127 0.0127)',changed['system/controlDict'])

    def test_explicit_values_and_model_consistent_boundary_bundle(self):
        c=self.configuration(); c.parameters['inlet_velocity'].value=31.; c.parameters['inlet_k'].value=.003
        files=step_files(c)
        self.assertEqual({'0/U','0/p','0/k','0/omega','0/nut','constant/transportProperties','constant/turbulenceProperties','system/blockMeshDict','system/controlDict','system/fvSchemes','system/fvSolution'},set(files))
        assert_native(self, files['0/U'], 'boundaryField/inlet/value', 'uniform (31 0 0)')
        assert_native(self, files['0/k'], 'boundaryField/inlet/value', 'uniform 0.003')
        assert_native(self, files['0/p'], 'boundaryField/outlet/value', 'uniform 0')
        for field,wall in [('U','noSlip'),('k','kqRWallFunction'),('omega','omegaWallFunction'),('nut','nutUBlendedWallFunction')]:
            assert_native(self, files['0/'+field], 'boundaryField/lowerWall/type', wall)
            assert_native(self, files['0/'+field], 'boundaryField/lowerWallStartup/type', 'symmetryPlane')
            assert_native(self, files['0/'+field], 'boundaryField/front/type', 'empty')
        assert_native(self, files['0/p'], 'dimensions', '[0 2 -2 0 0 0 0]')
        assert_native(self, files['0/omega'], 'dimensions', '[0 0 -1 0 0 0 0]')
        assert_native(self, files['system/fvSchemes'], 'ddtSchemes/default', 'steadyState')
        assert_native(self, files['system/controlDict'], 'functions/residuals/type', 'solverInfo')
        assert_native(self, files['system/controlDict'], 'functions/inletFlow/fields', '(phi)')
        self.assertIn('(0.0508 0.00635 0.00635)',files['system/controlDict'])

    def test_missing_unit_model_geometry_and_patch_rejected_before_files(self):
        for key,v,unit,code in [('inlet_k',None,'m2/s2','missing_input'),('outlet_pressure',0,'Pa','unit_mismatch'),('turbulence_model','kEpsilon',None,'incompatible_turbulence_wall_treatment'),('wall_treatment','noSlip',None,'incompatible_turbulence_wall_treatment')]:
            c=self.configuration(); c.parameters[key]=config.Parameter.model_validate(parameter(v,unit,'unknown' if v is None else 'user'))
            self.assertIn(code,[f['code'] for f in step_inputs(c)[1]])
            with self.assertRaises(ValueError): step_files(c)
        c=self.configuration(); c.parameters['inlet_intensity']=config.Parameter.model_validate(parameter(0.05,'1'))
        self.assertIn('unsupported_step_input',[f['code'] for f in step_inputs(c)[1]])
        c=self.configuration(); c.boundaries[2].parameters['role'].value='wall'
        self.assertIn('step_patch_role_mismatch',[f['code'] for f in step_inputs(c)[1]])
        data=example_configuration(); data['geometry']=flow_configuration()['geometry']
        with self.assertRaises(ValueError): config.Configuration.model_validate(data)
        data=example_configuration(); data['backward_step']['cells']=[200]*6
        with self.assertRaises(ValueError): config.Configuration.model_validate(data)
        data=example_configuration(); data['backward_step']['template']='CAD'
        with self.assertRaises(ValueError): config.Configuration.model_validate(data)

    def test_existing_laminar_adapters_still_reject_rans(self):
        c=config.Configuration.model_validate(flow_configuration()); c.parameters['turbulence_model'].value='kOmegaSST'
        self.assertTrue(prep.pimple_inputs(c)[1])
        with self.assertRaises(ValueError): prep.pimple_files(c)

    def test_strict_numeric_mesh_iteration_and_finite_inputs(self):
        for bad in (True, False, 4.0, 4.5, '4'):
            data=example_configuration(); data['backward_step']['cells'][0]=bad
            with self.subTest(mesh_count=bad), self.assertRaises(ValueError): config.Configuration.model_validate(data)
        for key in ('max_iterations','write_interval'):
            for bad in (True, False, 50.0, 1.5, '50', 0, -1, 200001):
                data=example_configuration(); data['parameters'][key]['value']=bad
                with self.subTest(key=key,bad=bad), self.assertRaises(ValueError): config.Configuration.model_validate(data)
        for bad in (True, float('nan'), float('inf'), 0, 11):
            data=example_configuration(); data['backward_step']['step_height_m']=bad
            with self.subTest(height=bad), self.assertRaises(ValueError): config.Configuration.model_validate(data)
        for key in ('kinematic_viscosity','inlet_velocity','inlet_k','inlet_omega','initial_pressure'):
            for bad in (True,float('inf'),float('nan')):
                data=example_configuration(); data['parameters'][key]['value']=bad
                try: candidate=config.Configuration.model_validate(data)
                except ValueError: continue
                with self.subTest(key=key,bad=bad): self.assertTrue(step_inputs(candidate)[1])
        for key,value,unit in (('kinematic_viscosity',1.1,'m2/s'),('inlet_velocity',101,'m/s'),('inlet_k',0,'m2/s2'),('inlet_omega',-1,'1/s'),('initial_pressure',0,'Pa')):
            candidate=self.configuration();candidate.parameters[key]=config.Parameter.model_validate(parameter(value,unit))
            with self.subTest(key=key): self.assertTrue(step_inputs(candidate)[1])

    def test_owned_formatter_multiline_structure_and_semantics(self):
        files=step_files(self.configuration())
        for name,key in [('0/U','boundaryField'),('system/controlDict','functions'),('system/fvSolution','solvers'),('constant/turbulenceProperties','RAS')]:
            text=files[name]
            self.assertIn(key+'\n{\n    ',text)
            self.assertNotRegex(text,r'\{[^\n}]+\}')
            _entries(text)
        assert_native(self,files['system/fvSolution'],'SIMPLE/residualControl/omega','1e-6')
        assert_native(self,files['system/fvSolution'],'relaxationFactors/equations/k','0.7')


class StepTransactionTests(unittest.TestCase):
    setUp=helpers.PreparationTests.setUp
    pair=helpers.PreparationTests.pair
    call=helpers.PreparationTests.call
    draft=helpers.PreparationTests.draft
    request=helpers.PreparationTests.request
    prepare=helpers.PreparationTests.prepare
    assert_validator_edit_preserved=helpers.PreparationTests.assert_validator_edit_preserved

    def step(self):
        return self.draft('steady_step',example_configuration())

    def staged_fixture(self, root):
        # Transaction fixture only; actual v2206 runner is covered by the task integration.
        from core import blockmesh_import as mesh
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); cache=Path(tmp.name)
        poly=cache/'constant/polyMesh'; poly.mkdir(parents=True)
        for name in ('points','faces','owner','neighbour'): (poly/name).write_text('fixture '+name+'\n')
        boundary='FoamFile { format ascii; class polyBoundaryMesh; object boundary; }\n8\n(\n'
        for row in reference()['patches']:
            boundary+=row['name']+'\n{\n type '+row['type']+';\n nFaces 1;\n startFace 0;\n}\n'
        (poly/'boundary').write_text(boundary+')\n')
        commands=['blockMesh','checkMesh -allGeometry -allTopology']
        manifest={'source_fingerprint':mesh.sha256_file(root/'system/blockMeshDict'),
            'mesh_input_fingerprint':mesh.source_fingerprint(root,'+'.join(commands)),
            'commands':commands,'log_files':[], 'check_mesh':{'mesh_ok':True,'points':5382,'cells':2544}}
        return {'cache':cache,'manifest':manifest,'managed_step_geometry':config.step_mesh_geometry_fingerprint(config.read_config(root))}

    def install_fixture(self, root):
        from core.blockmesh_import import install_staged_mesh
        return install_staged_mesh(root,self.staged_fixture(root))

    def test_mesh_success_updates_canonical_state_and_check_without_field_writes(self):
        case=self.step();self.prepare(case);root=config.store.resolve_case(case['case_id'])
        before={name:(root/name).read_bytes() for name in step_files(config.read_config(root))}
        installed=self.install_fixture(root)
        workflow=json.loads((root/config.META_FILE).read_text())['workflow']
        self.assertFalse(workflow['geometry']['params']['mesh_pending'])
        self.assertEqual(2544,workflow['geometry']['tets']);self.assertEqual(8,len(workflow['geometry']['patches']))
        self.assertEqual('current',workflow['configurationStatus']['mesh'])
        self.assertEqual(installed['state']['last_mesh_manifest'],config.read_document(root)['mesh']['receipt'])
        saved=self.call('GET',f'cases/{case["case_id"]}').json()
        self.assertEqual(2544,saved['case_status']['mesh_cells'])
        read_before={str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()}
        checked=self.call('GET',f'cases/{case["case_id"]}/check').json()
        self.assertEqual('recorded_inputs_current',checked['mesh']['synchronization'])
        self.assertNotIn('rans-mesh-evidence-stale',[f['id'] for f in checked['findings']])
        self.assertEqual(read_before,{str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()})
        self.assertEqual(before,{name:(root/name).read_bytes() for name in before})
        self.assertFalse(config.read_document(root)['mesh']['qualified_to_run'])

    def test_poly_mesh_receipt_recipe_and_content_must_all_match(self):
        case=self.step();self.prepare(case);root=config.store.resolve_case(case['case_id'])
        staged=self.staged_fixture(root)
        import shutil, os
        shutil.copytree(staged['cache']/'constant/polyMesh',root/'constant/polyMesh')
        self.assertEqual('stale',config.step_mesh_status(root)['status'])
        self.install_fixture(root)
        self.assertEqual('current',config.step_mesh_status(root)['status'])
        p=root/'constant/polyMesh/faces';stat=p.stat();original=p.read_bytes()
        p.write_bytes(original.replace(b'fixture',b'changed'));os.utime(p,ns=(stat.st_atime_ns,stat.st_mtime_ns))
        self.assertEqual('stale',config.step_mesh_status(root)['status'])
        p.write_bytes(original)
        self.assertEqual('current',config.step_mesh_status(root)['status'])
        recipe=root/'system/topoSetDict';recipe.write_text('// external recipe addition\n')
        self.assertEqual('stale',config.step_mesh_status(root)['status']);recipe.unlink()
        from core.blockmesh_import import STATE_PATH
        state=json.loads((root/STATE_PATH).read_text());receipt=root/state['last_mesh_manifest']
        data=json.loads(receipt.read_text());data['check_mesh']['cells']+=1;receipt.write_text(json.dumps(data))
        self.assertEqual('stale',config.step_mesh_status(root)['status'])
        data['check_mesh']['cells']-=1;data['check_mesh']['mesh_ok']=False;receipt.write_text(json.dumps(data))
        self.assertEqual('stale',config.step_mesh_status(root)['status'])
        self.assertTrue(config.hydrate_workflow(root,{})['geometry']['params']['mesh_pending'])

    def test_canonical_write_failure_rolls_back_mesh_receipt_state_and_fields(self):
        from core import blockmesh_import as mesh
        case=self.step();self.prepare(case);root=config.store.resolve_case(case['case_id']);self.install_fixture(root)
        protected=[config.META_FILE,mesh.STATE_PATH.as_posix(),'.viscfd_mesh_kind',
            *step_files(config.read_config(root)),*[f'constant/polyMesh/{n}' for n in ('points','faces','owner','neighbour','boundary')]]
        before={n:(root/n).read_bytes() for n in protected}
        state=json.loads((root/mesh.STATE_PATH).read_text());receipt=root/state['last_mesh_manifest'];old_receipt=receipt.read_bytes()
        staged=self.staged_fixture(root);(staged['cache']/'constant/polyMesh/points').write_text('changed fixture points\n')
        original=mesh._json_write_atomic
        def fail_canonical(path,value):
            if path==root/config.META_FILE: raise OSError('injected canonical write failure')
            return original(path,value)
        with patch.object(mesh,'_json_write_atomic',side_effect=fail_canonical):
            with self.assertRaisesRegex(OSError,'injected canonical'):mesh.install_staged_mesh(root,staged)
        self.assertEqual(before,{n:(root/n).read_bytes() for n in protected})
        self.assertEqual(old_receipt,receipt.read_bytes())
        self.assertEqual('current',config.step_mesh_status(root)['status'])

    def test_owned_receipt_requires_successful_persistent_job_outcome(self):
        import os
        from core import jobs
        case=self.step();self.prepare(case);root=config.store.resolve_case(case['case_id'])
        job=jobs.new(str(root),str(root/'log.owned-test'),kind='plugin-blockmesh')
        with patch.dict(os.environ,PREPFOAM_MESH_JOB_ID=job.id): self.install_fixture(root)
        self.assertEqual('stale',config.step_mesh_status(root)['status'])
        jobs.finish(job.id,0)
        self.assertEqual('current',config.step_mesh_status(root)['status'])
        jobs.update_extra(job.id,cancel_requested=True)
        self.assertEqual('stale',config.step_mesh_status(root)['status'])
        jobs.finish(job.id,-1,'cancelled')
        self.assertEqual('stale',config.step_mesh_status(root)['status'])
        self.assertTrue(config.hydrate_workflow(root,{})['geometry']['params']['mesh_pending'])

    def test_failed_build_or_failed_receipt_never_publishes_fresh_state(self):
        from core import blockmesh_import as mesh
        from fastapi import HTTPException
        case=self.step();self.prepare(case);root=config.store.resolve_case(case['case_id'])
        staged=self.staged_fixture(root);staged['manifest']['check_mesh']['mesh_ok']=False
        before={str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()}
        with self.assertRaises(HTTPException):mesh.install_staged_mesh(root,staged)
        self.assertEqual(before,{str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()})
        self.assertEqual('absent',config.step_mesh_status(root)['status'])
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        with patch.object(mesh,'CACHE_ROOT',Path(tmp.name)), patch.object(mesh,'_run_openfoam',side_effect=HTTPException(422,'injected native failure')):
            with self.assertRaises(HTTPException):mesh.build_staged_mesh(root,workspace_trusted=True,force=True)
        self.assertEqual(before,{str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()})
        self.assertTrue(config.hydrate_workflow(root,{})['geometry']['params']['mesh_pending'])

    def test_geometry_save_during_staging_is_rejected_without_install(self):
        from core import blockmesh_import as mesh
        case=self.step();self.prepare(case);root=config.store.resolve_case(case['case_id']);self.install_fixture(root)
        staged=self.staged_fixture(root);candidate=config.read_config(root);candidate.backward_step.cells=(candidate.backward_step.cells[0]+1,*candidate.backward_step.cells[1:])
        changes=config.plan_configuration(root,candidate)
        for name,value in changes.items(): (root/name).write_text(value)
        before={str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()}
        with self.assertRaises(Exception):mesh.install_staged_mesh(root,staged)
        self.assertEqual(before,{str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()})
        self.assertEqual('stale',config.step_mesh_status(root)['status'])
        with patch.object(mesh,'_run_openfoam') as native:
            with self.assertRaises(Exception):mesh.build_staged_mesh(root,workspace_trusted=True)
            native.assert_not_called()

    def test_save_preview_apply_exact_readback_and_idempotency(self):
        data=example_configuration(); data['parameters']['inlet_velocity']=parameter(40,'m/s'); data['parameters']['inlet_k']=parameter(0.003,'m2/s2')
        data['backward_step']['step_height_m']=0.02; data['backward_step']['cells'][0]=6
        data['parameters']['kinematic_viscosity']=parameter(2e-5,'m2/s')
        case=self.draft('steady_step',data); root=config.store.resolve_case(case['case_id'])
        self.assertFalse((root/'0/U').exists())
        request={'case_id':case['case_id'],'expected_revision':case['revision'],'request_id':'step-definition-preview','action':{'kind':'save_case_configuration','configuration':example_configuration()},'preview':True}
        response=self.call('POST','execute',request)
        self.assertEqual('step_settings_only',response.json()['geometry']['status'],response.text)
        self.assertFalse((root/'system/blockMeshDict').exists())
        saved=config.read_config(root); expected=step_files(saved)
        request,applied=self.prepare(case)
        for name,text in expected.items(): self.assertEqual(text,(root/name).read_text())
        from core.blockmesh_import import parse_blockmesh_summary
        mesh=parse_blockmesh_summary(root/'system/blockMeshDict')
        self.assertEqual(6,len(mesh['blocks'])); self.assertEqual([6,16,1],mesh['blocks'][0]['cell_counts'])
        assert_native(self,(root/'system/blockMeshDict').read_text(),'scale','0.02')
        assert_native(self,(root/'constant/transportProperties').read_text(),'nu','[0 2 -1 0 0 0 0] 2e-5')
        assert_native(self, (root/'0/U').read_text(), 'boundaryField/inlet/value', 'uniform (40 0 0)')
        assert_native(self, (root/'0/k').read_text(), 'boundaryField/inlet/value', 'uniform 0.003')
        self.assertEqual('native_generated',prep.preparation_status(root,saved)['status'])
        before={n:(root/n).read_bytes() for n in expected}
        replay=self.call('POST','execute',request)
        self.assertEqual('applied',replay.json()['status'])
        self.assertEqual(before,{n:(root/n).read_bytes() for n in expected})
        self.assertFalse(config.read_document(root).get('qualified_to_run',False))
        with self.assertRaises(Exception) as blocked: config.block_draft_execution(root)
        self.assertIn('managed_execution_not_enabled',str(blocked.exception))

    def test_external_edit_after_preview_and_validation_preserved_without_partial_write(self):
        case=self.step(); self.assert_validator_edit_preserved(case,'0/omega')

    def test_external_native_edit_requires_exact_review(self):
        case=self.step(); _,applied=self.prepare(case); root=config.store.resolve_case(case['case_id'])
        original=(root/'0/U').read_text(); (root/'0/U').write_text(original.replace('(44.2 0 0)','(40 0 0)'))
        request=self.request(applied,request_id='new-preview')
        before={p.relative_to(root).as_posix():p.read_bytes() for p in root.rglob('*') if p.is_file()}
        response=self.call('POST','execute',request)
        self.assertEqual(409,response.status_code,response.text)
        self.assertEqual('revision_conflict',response.json()['detail']['code'])
        request.update(expected_revision=case_access.revision(root),request_id='fresh-native-preview')
        response=self.call('POST','execute',request)
        self.assertEqual(409,response.status_code,response.text)
        self.assertEqual('native_input_conflict',response.json()['detail']['code'])
        self.assertEqual(before,{p.relative_to(root).as_posix():p.read_bytes() for p in root.rglob('*') if p.is_file()})
        self.assertIn('0/U',prep.preparation_status(root,config.read_config(root))['changed_inputs'])

    def test_literal_adopt_and_custom_bc_preservation(self):
        case=self.step(); _,applied=self.prepare(case); root=config.store.resolve_case(case['case_id'])
        path=root/'0/U'; path.write_text(path.read_text().replace('(44.2 0 0)','(40 0 0)'))
        before=path.read_bytes(); candidate,evidence,hashes=adoption_plan(root)
        self.assertEqual(40,candidate.parameters['inlet_velocity'].value); self.assertEqual('review_required',evidence['status']); self.assertEqual(before,path.read_bytes())
        preview=self.call('POST',f'cases/{case["case_id"]}/native-adoption',{'expected_revision':case_access.revision(root),'request_id':'adopt-preview','preview':True})
        self.assertEqual(200,preview.status_code,preview.text)
        apply=self.call('POST',f'cases/{case["case_id"]}/native-adoption',{'expected_revision':case_access.revision(root),'request_id':'adopt-apply','preview':False,'preview_id':preview.json()['preview_id']})
        self.assertEqual(200,apply.status_code,apply.text); self.assertEqual(before,path.read_bytes())
        self.assertEqual(40,config.read_config(root).parameters['inlet_velocity'].value)
        path.write_text(path.read_text().replace('type fixedValue','type codedFixedValue',1)); before=path.read_bytes()
        with self.assertRaises(Exception): adoption_plan(root)
        self.assertEqual(before,path.read_bytes())

    def test_check_exact_patch_missing_bc_wall_model_and_stale_mesh(self):
        case=self.step(); _,applied=self.prepare(case); root=config.store.resolve_case(case['case_id']); c=config.read_config(root)
        self.assertEqual([],native_findings(root,c))
        path=root/'0/omega'; path.write_text(path.read_text().replace('type omegaWallFunction;', 'type zeroGradient;'))
        mismatch=native_findings(root,c)
        row=next(f for f in mismatch if f['field']=='0/omega:boundaryField/lowerWall/type')
        self.assertEqual('lowerWall',row['location']['entity'])
        inlet=(root/'0/k').read_text(); (root/'0/k').write_text(inlet.replace('        value uniform 0.00109;\n','',1))
        missing=next(f for f in native_findings(root,c) if f['field']=='0/k:boundaryField/inlet/value')
        self.assertEqual('inlet',missing['location']['entity'])
        (root/'0/k').unlink()
        report=self.call('GET',f'cases/{case["case_id"]}/check').json()
        ids=[f['id'] for f in report['findings']]
        self.assertIn('rans_missing_native_file:0/k',ids)
        self.assertIn('rans-mesh-evidence-stale',ids); self.assertIn('rans-native-evidence-stale',ids)
        self.assertEqual(next(f for f in report['findings'] if f['id']=='rans-mesh-evidence-stale')['location']['node'],'mesh_overview')
        self.assertFalse(report['overall'].get('qualified_to_run',False))

    def test_owned_obsolete_fields_only_and_model_switch_conflict(self):
        case=self.step(); _,applied=self.prepare(case); root=config.store.resolve_case(case['case_id'])
        target=prep.pimple_files(config.Configuration.model_validate(flow_configuration()))
        (root/'0/epsilon').write_text('// user-owned native field\n')
        baseline,existing,obsolete=prep._native_input_baseline(root,target,(root/config.CONFIG_FILE).read_bytes())
        self.assertEqual({'0/k','0/omega','0/nut'},set(obsolete)); self.assertNotIn('0/epsilon',obsolete)
        (root/'0/omega').write_text('// external edited turbulence field\n')
        with self.assertRaises(Exception) as conflict: prep._native_input_baseline(root,target,(root/config.CONFIG_FILE).read_bytes())
        self.assertIn('native_input_conflict',str(conflict.exception))

    def test_new_step_example_uses_existing_creation_without_native_execution(self):
        response=self.call('POST','cases',{'name':'new_step','preset':'backward-step-teaching','request_id':'new-step-example'})
        self.assertEqual(200,response.status_code,response.text); result=response.json()
        self.assertEqual('applied',result['status'],result)
        root=config.store.resolve_case(result['case_id']); c=config.read_config(root)
        self.assertEqual('simpleFoam-v2206',c.solver_profile); self.assertEqual([],step_inputs(c)[1])
        self.assertFalse((root/'0/U').exists()); self.assertFalse((root/'system/blockMeshDict').exists())
        self.assertTrue((root/'LICENSES/OpenFOAM-v2206-COPYING').is_file())
        meta=json.loads((root/config.META_FILE).read_text())
        self.assertEqual('new_step',meta['workflow']['geometry']['case_name'])
        self.assertEqual(str(root),meta['workflow']['geometry']['case_path'])
        replay=self.call('POST','cases',{'name':'new_step','preset':'backward-step-teaching','request_id':'new-step-example'}).json()
        self.assertEqual(result['case_id'],replay['case_id'])

    def test_profile_switch_apply_removes_only_owned_turbulence_fields(self):
        case=self.step(); _,applied=self.prepare(case); root=config.store.resolve_case(case['case_id'])
        (root/'0/epsilon').write_text('// user-owned extra field\n')
        target=flow_configuration(); target['editor_origin']='manual_box_v1'
        request={'case_id':case['case_id'],'expected_revision':case_access.revision(root),'request_id':'switch-preview','action':{'kind':'save_case_configuration','configuration':target},'preview':True}
        response=self.call('POST','execute',request)
        self.assertEqual(200,response.status_code,response.text)
        request.update(request_id='switch-apply',preview=False); request['action']['preview_id']=response.json()['preview_id']
        saved=self.call('POST','execute',request)
        self.assertEqual(200,saved.status_code,saved.text)
        rejected = self.call('POST', 'execute', self.request(saved.json(), request_id='mismatched-application'))
        self.assertEqual(409, rejected.status_code)
        self.assertIn('application_conflict', rejected.text)
        self.assertIn('simpleFoam', (root/'system/controlDict').read_text())
        # Explicitly archive the previous dictionary in this disposable fixture and review the new binding.
        from core import project_environment as env
        (root/'system/controlDict').rename(root/'previous-controlDict')
        selected = env.Selection(runtime_id='fixture', capabilities=['native-flow', 'rans'])
        preview = env.preview(root, selected)
        reviewed = env.save(root, selected, env.get(root)['revision'], preview['case_revision'], preview['preview_hash'])
        self.prepare({**saved.json(), 'revision': reviewed['case_revision']},unique=True)
        for field in ('k','omega','nut'): self.assertFalse((root/'0'/field).exists(),field)
        self.assertEqual('// user-owned extra field\n',(root/'0/epsilon').read_text())
        self.assertIn('simulationType laminar;', (root/'constant/turbulenceProperties').read_text())

    def test_non_geometry_save_preserves_mesh_metadata_and_geometry_edit_invalidates(self):
        case=self.step();_,applied=self.prepare(case);root=config.store.resolve_case(case['case_id']);self.install_fixture(root)
        meta=json.loads((root/config.META_FILE).read_text());g=meta['workflow']['geometry']
        g.update(mesh_statistics={'cells':2544})
        g['params']['mesh_pending']=False;g['params']['generated_marker']='retained'
        meta['workflow']['patches']=g['patches'];meta['workflow']['labels']=[{'patch':'inlet','role':'inlet','mesh_patch_type':'patch'}]
        (root/config.META_FILE).write_text(json.dumps(meta));before=copy.deepcopy(g)
        for key,new in [('inlet_velocity',40),('write_interval',25)]:
            data=config.read_config(root).model_dump(mode='json');data['parameters'][key]['value']=new
            request={'case_id':case['case_id'],'expected_revision':case_access.revision(root),'request_id':'preserve-'+key,'action':{'kind':'save_case_configuration','configuration':data},'preview':False}
            response=self.call('POST','execute',request);self.assertEqual(200,response.status_code,response.text)
            saved=json.loads((root/config.META_FILE).read_text())['workflow']
            self.assertEqual(before,saved['geometry']);self.assertEqual(meta['workflow']['patches'],saved['patches']);self.assertEqual(meta['workflow']['labels'],saved['labels'])
            self.assertNotEqual('native_generated',prep.preparation_status(root,config.read_config(root))['status'])
        for key in ('step_height_m','cells'):
            data=config.read_config(root).model_dump(mode='json')
            if key=='cells': data['backward_step']['cells'][0]+=1
            else: data['backward_step'][key]=0.02
            response=self.call('POST','execute',{'case_id':case['case_id'],'expected_revision':case_access.revision(root),'request_id':'invalidate-'+key,'action':{'kind':'save_case_configuration','configuration':data},'preview':False})
            self.assertEqual(200,response.status_code,response.text)
            geometry=json.loads((root/config.META_FILE).read_text())['workflow']['geometry']
            self.assertTrue(geometry['params']['mesh_pending']);self.assertEqual(before['mesh_path'],geometry['mesh_path']);self.assertEqual(before['patches'],geometry['patches'])

    def test_check_missing_step_inputs_navigate_to_exact_settings(self):
        data=example_configuration()
        targets={'inlet_k':'bc_inlet','inlet_omega':'bc_inlet','outlet_pressure':'bc_outlet','kinematic_viscosity':'geom_materials','initial_pressure':'ic_defaults','max_iterations':'solver_controlDict','write_interval':'solver_controlDict','velocity_relaxation':'solver_solution'}
        for key in targets: data['parameters'][key].update(value=None,status='unknown')
        data['intent'].pop('fluid')
        case=self.draft('step_missing_inputs',data)
        report=self.call('GET',f'cases/{case["case_id"]}/check').json()
        fluid=next(f for f in report['findings'] if f['id']=='rans-input:missing_input:intent.fluid')
        self.assertEqual('geom_materials',fluid['location']['node'])
        for key,node in targets.items():
            row=next(f for f in report['findings'] if f['id']=='rans-input:missing_input:parameters.'+key)
            self.assertEqual(node,row['location']['node']);self.assertEqual(key,row['location']['field'])

    def test_api_strict_integer_rejection_preserves_every_case_file(self):
        case=self.step();root=config.store.resolve_case(case['case_id'])
        before={str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()}
        for key,bad in [('cells',True),('cells',4.0),('cells',4.5),('max_iterations',True),('max_iterations',50.0),('max_iterations',1.5),('write_interval',False),('write_interval',10.5)]:
            data=example_configuration()
            if key=='cells': data['backward_step']['cells'][0]=bad
            else: data['parameters'][key]['value']=bad
            response=self.call('POST','execute',{'case_id':case['case_id'],'expected_revision':case_access.revision(root),'request_id':'reject-'+key+'-'+str(bad),'action':{'kind':'save_case_configuration','configuration':data},'preview':False})
            self.assertEqual(422,response.status_code,response.text)
            self.assertEqual(before,{str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()})
