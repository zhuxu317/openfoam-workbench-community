from __future__ import annotations
import copy
import json
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch
from pydantic import ValidationError
from fastapi import HTTPException
from tests import test_solver_systems as solver_fixture
from core import parameter_studies as study, custom_systems as systems, case_access, jobs


class ParameterStudyTests(unittest.TestCase):
    def setUp(self):
        self.fixture = solver_fixture.SolverSystemTests(); self.fixture.setUp(); self.addCleanup(self.fixture.doCleanups)
        self.case = self.fixture.case; self.root = self.fixture.root; self.id = 'study_test'
        current = systems.read_project(self.case)
        study.create(self.case, 'Cooling study', current['revision'], current['input_revision'], self.id)
        self.parameters = [{'id':'speed','name':'Speed','unit':'m/s','values':[1.0,2.0],'configuration_path':''}]
        self.definition = study.read(self.case,self.id)['definition']
        self.definition.update(parameters=self.parameters,points=study.grid(self.parameters),metrics=[{'id':'T','name':'Peak T','unit':'K','source':'latest-native','path':'postProcessing/outlet/0/value.dat','series':'Tmax','coordinate':None,'goal':'minimize','lower':None,'upper':None}])
        self.save()

    def save(self, definition=None):
        current=study.read(self.case,self.id)
        return study.save(self.case,self.id,definition or self.definition,current['document_revision'],current['input_revision'])

    def target(self, name):
        target=self.root/name
        shutil.copytree(self.case,target,ignore=shutil.ignore_patterns('.prepfoam','1','postProcessing'))
        metadata=json.loads((target/'.viscfd_metadata.json').read_text())
        metadata['workflow']['geometry']['case_path']=str(target)
        (target/'.viscfd_metadata.json').write_text(json.dumps(metadata))
        return target

    def bind(self, target, index=0, reviewed=True):
        current=study.read(self.case,self.id)
        return study.bind(self.case,self.id,self.definition['points'][index]['id'],str(target),case_access.revision(target),current['document_revision'],current['input_revision'],reviewed)

    def output(self, target, value, coordinate=1):
        job=self.fixture.native_result(target)
        run=target/'.prepfoam/results/native'/job.id
        shutil.copytree(target/'system',run/'system')
        path=run/'postProcessing/outlet/0/value.dat'
        path.parent.mkdir(parents=True);path.write_text(f'# Time Tmax\n{coordinate} {value}\n')
        from core.result_evidence import capture_tables
        result = jobs.get(job.id).extra['result']
        jobs.update_extra(job.id, result={**result, 'table_receipts':capture_tables(run),
                                          'startup_only':False, 'scientific_review':'approved'})
        return job

    def test_modified_table_does_not_transfer_first_place_or_hide_unverified_outputs(self):
        a,b = self.target('a'),self.target('b')
        self.bind(a); self.bind(b, index=1)
        job = self.output(a,28); self.output(b,34)
        table = a/'.prepfoam/results/native'/job.id/'postProcessing/outlet/0/value.dat'
        table.write_text('# Time Tmax\n1 65\n')
        observed = study.observe(self.case, self.id)
        self.assertEqual('changed', observed['rows'][0]['output_evidence'])
        self.assertFalse(observed['rows'][0]['comparable'])
        self.assertIsNone(observed['summary']['best_point_id'])
        jobs.update_extra(job.id, result={'times':['1']})
        self.assertEqual('unverified', study.observe(self.case,self.id)['rows'][0]['output_evidence'])

    def test_short_runs_are_screening_only_and_metric_reads_are_shared(self):
        from core import post_processing as results
        target = self.target('a'); self.bind(target)
        job = self.output(target, 28)
        jobs.update_extra(job.id, result={**jobs.get(job.id).extra['result'], 'startup_only':True, 'scientific_review':'pending'})
        metric = self.definition['metrics'][0]
        self.definition['metrics'].extend([{**metric,'id':key,'goal':'observe'} for key in ('t2','t3')])
        self.save()
        with patch.object(results,'inspect_source',wraps=results.inspect_source) as inspect, \
             patch.object(results,'read_observed_table',wraps=results.read_observed_table) as read, \
             patch.object(jobs,'all_jobs',wraps=jobs.all_jobs) as history:
            observed = study.observe(self.case,self.id)
        self.assertEqual((1,1,1), (inspect.call_count,read.call_count,history.call_count))
        self.assertIsNone(observed['summary']['best_point_id'])
        self.assertEqual(self.definition['points'][0]['id'],observed['summary']['screening_point_id'])

    def test_shrinking_grid_releases_case_without_deleting_outputs(self):
        target = self.target('a'); self.bind(target,index=1)
        job = self.output(target, 28)
        self.definition['points'].pop()
        self.assertEqual({},self.save()['bindings'])
        self.bind(target)
        self.assertTrue((target/'.prepfoam/results/native'/job.id/'postProcessing/outlet/0/value.dat').exists())

    def test_grid_is_bounded_stable_and_rejects_invalid_values(self):
        points=study.grid(self.parameters)
        self.assertEqual(2,len(points));self.assertEqual(points,study.grid(self.parameters))
        reordered=copy.deepcopy(self.parameters);reordered[0]['values'].reverse()
        self.assertEqual({p['id'] for p in points},{p['id'] for p in study.grid(reordered)})
        with self.assertRaises(HTTPException):study.grid([{'id':'a','name':'A','values':list(range(32))},{'id':'b','name':'B','values':list(range(32))}])
        for values in ([1,1],[float('nan')],[True]):
            with self.assertRaises(ValidationError):study.Parameter(id='a',name='A',values=values)

    def test_save_rejects_document_and_baseline_races_and_starts_nothing(self):
        current=study.read(self.case,self.id);before=case_access.revision(self.case)
        changed=copy.deepcopy(self.definition);changed['notes']='Concurrent edit';self.save(changed)
        with self.assertRaises(HTTPException):study.save(self.case,self.id,self.definition,current['document_revision'],current['input_revision'])
        self.fixture.write('0/p',(self.case/'0/p').read_text()+'\n// change\n')
        current=study.read(self.case,self.id)
        with self.assertRaises(HTTPException):study.save(self.case,self.id,self.definition,current['document_revision'],current['input_revision'])
        self.assertFalse(study.observe(self.case,self.id)['baseline_current'])
        self.assertEqual([],jobs.all_jobs())

    def test_baseline_duplicate_case_and_stale_target_binding_reject(self):
        target=self.target('point');self.bind(target)
        with self.assertRaises(HTTPException):self.bind(target,index=1)
        with self.assertRaises(HTTPException):self.bind(self.case,index=1)
        current=study.read(self.case,self.id)
        with self.assertRaises(HTTPException):study.bind(self.case,self.id,self.definition['points'][1]['id'],str(target),'f'*64,current['document_revision'],current['input_revision'])

    def test_native_metrics_zero_and_constraints_use_only_current_independent_evidence(self):
        a=self.target('a');b=self.target('b');self.bind(a);self.bind(b,index=1)
        self.output(a,0);self.output(b,2)
        with patch('subprocess.run',side_effect=AssertionError('No compute during study observation')):
            observed=study.observe(self.case,self.id)
        self.assertEqual(2,observed['summary']['comparable'])
        self.assertEqual(0,observed['rows'][0]['metrics']['T']['value'])
        self.assertEqual(self.definition['points'][0]['id'],observed['summary']['best_point_id'])
        changed=copy.deepcopy(self.definition);changed['metrics'][0]['lower']=1
        self.save(changed)
        self.assertEqual(changed['points'][1]['id'],study.observe(self.case,self.id)['summary']['best_point_id'])
        self.assertEqual(case_access.revision(self.case),study.read(self.case,self.id)['input_revision'])

    def test_missing_stale_unreviewed_and_inconsistent_coordinates_never_rank(self):
        a=self.target('a');b=self.target('b');self.bind(a,reviewed=False);self.bind(b,index=1)
        self.output(a,0);self.output(b,2,coordinate=2)
        observed=study.observe(self.case,self.id)
        self.assertFalse(observed['rows'][0]['comparable'])
        self.bind(a,reviewed=True)
        observed=study.observe(self.case,self.id)
        self.assertTrue(observed['summary']['coordinate_mismatch']);self.assertIsNone(observed['summary']['best_point_id'])
        (a/'0/U').write_text((a/'0/U').read_text()+'\n// new inputs\n')
        observed=study.observe(self.case,self.id)
        self.assertEqual('stale',observed['rows'][0]['state']);self.assertFalse(observed['rows'][0]['comparable'])
        for path in (b/'.prepfoam/results/native').rglob('value.dat'):path.unlink()
        observed=study.observe(self.case,self.id)
        self.assertIsNone(observed['rows'][1]['metrics']['T']['value']);self.assertIsNone(observed['summary']['best_point_id'])

    def test_saved_case_values_remain_unverified_and_changed_parameters_do_not_reuse_a_binding(self):
        target=self.target('point');self.bind(target)
        path=target/'postProcessing/outlet/0/value.dat';path.parent.mkdir(parents=True,exist_ok=True);path.write_text('# Time Tmax\n1 0\n')
        changed=copy.deepcopy(self.definition);changed['metrics'][0]['source']='case';self.save(changed)
        observed=study.observe(self.case,self.id)
        self.assertEqual(0,observed['rows'][0]['metrics']['T']['value']);self.assertFalse(observed['rows'][0]['comparable'])
        changed['points'][0]['values']['speed']=2.0;self.save(changed)
        self.assertEqual('stale',study.observe(self.case,self.id)['rows'][0]['state'])
        self.assertTrue(target.is_dir())

    def test_configuration_readback_matches_values_and_units_without_a_manual_review(self):
        from core.case_configuration import Configuration
        target=self.target('configured')
        config=Configuration().model_dump(mode='json');config['parameters']['speed']={'value':1.0,'unit':'m/s','status':'user','source':'user','page':None}
        (target/'.prepfoam_configuration.json').write_text(json.dumps(config))
        changed=copy.deepcopy(self.definition);changed['parameters'][0]['configuration_path']='parameters.speed';self.save(changed);self.definition=changed
        self.bind(target,reviewed=False)
        self.assertTrue(study.read(self.case,self.id)['bindings'][changed['points'][0]['id']]['parameters_reviewed'])

    def test_reading_native_channel_does_not_invalidate_study_baseline(self):
        from api.case import _build_workflow_patch, _persist_reconciled_geometry
        from core.channel_teaching import configuration
        from core.case_preparation import pimple_files
        target = self.root/'channel'
        for path, content in pimple_files(configuration('constant_uniform')).items():
            (target/path).parent.mkdir(exist_ok=True, parents=True)
            (target/path).write_text(content)
        metadata = {'workflow': {'caseName': target.name}}
        (target/'.viscfd_metadata.json').write_text(json.dumps(metadata))
        revision = case_access.revision(target)
        workflow = _build_workflow_patch(target, metadata)
        self.assertEqual('openfoam-blockmesh', workflow['geometry']['params']['source'])
        self.assertFalse(_persist_reconciled_geometry(target, metadata, workflow))
        self.assertEqual(revision, case_access.revision(target))

    def test_inlet_component_requires_matching_saved_and_native_values(self):
        from core.channel_teaching import configuration
        from core.case_preparation import pimple_files
        config = configuration('constant_uniform')
        target = self.target('channel')
        (target/'.prepfoam_configuration.json').write_text(config.model_dump_json())
        native = pimple_files(config)['0/U']
        (target/'0/U').write_text(native)
        parameter = self.parameters[0]
        parameter.update(configuration_path='boundaries.boundary_xmin.parameters.velocity.value.0', values=[0.02])
        self.definition['points'] = study.grid(self.parameters)
        self.save()
        self.bind(target, reviewed=False)
        observed = study.observe(self.case, self.id)
        self.assertTrue(observed['rows'][0]['parameters_reviewed'])
        for invalid in [native.replace('0.02', '0.03'), native.replace('fixedValue', 'zeroGradient'), '']:
            (target/'0/U').write_text(invalid)
            with self.assertRaises(HTTPException):
                self.bind(target, reviewed=True)

    def test_imported_window_requires_original_monitors_and_distinguishes_no_feasible_point(self):
        from core.result_evidence import capture_tables
        target = self.target('channel')
        self.definition['points'] = self.definition['points'][:1]
        metric = self.definition['metrics'][0]
        metric['lower'] = 5
        self.save()
        self.bind(target)
        path = target/metric['path']
        path.parent.mkdir(parents=True)
        path.write_text('# Time Tmax\n60 4\n')
        raw = target/'postProcessing/raw.dat'
        raw.write_text('# Time p\n60 4\n')
        job = jobs.new(str(target), str(target/'log.pimpleFoam'), kind='channel-study-import',
                       input_revision=case_access.revision(target), stage='imported',
                       result={'table_dependencies': {metric['path']: ['postProcessing/raw.dat']},
                               'table_receipts': capture_tables(target), 'startup_only': False, 'scientific_review': 'pending'})
        jobs.finish(job.id, 0)
        observed = study.observe(self.case, self.id)
        self.assertTrue(observed['summary']['no_feasible_points'])
        self.assertEqual(1, study.observe(self.case, self.id, include_metrics=False)['summary']['done'])
        metric['lower'] = 1
        self.save()
        observed = study.observe(self.case, self.id)
        self.assertIsNotNone(observed['summary']['screening_point_id'])
        self.assertIsNone(observed['summary']['best_point_id'])
        raw.write_text('# Time p\n60 5\n')
        changed = study.observe(self.case, self.id)
        self.assertFalse(changed['summary']['no_feasible_points'])
        self.assertIsNone(changed['summary']['screening_point_id'])
        self.assertEqual('changed', changed['rows'][0]['output_evidence'])
        raw.unlink()
        missing = study.observe(self.case, self.id)
        self.assertEqual('changed', missing['rows'][0]['output_evidence'])
        self.assertTrue(missing['summary']['unverified_outputs'])
        self.assertFalse(missing['rows'][0]['comparable'])

    def test_typed_transport_discovery_creation_preview_and_replay(self):
        from core import plugin_workspace as store
        case_id=store.bind_case(self.case)['case_id']
        current=systems.read_project(self.case)
        request={'case_id':case_id,'expected_revision':current['input_revision'],'request_id':'create-study-replay',
                 'preview':True,'confirm':False,'action':{'kind':'parameter_study','command':{'mode':'create','instance_id':'study_other','title':'Other','project_revision':current['revision']}}}
        before=systems.read_project(self.case)['revision']
        self.assertEqual('validated',store.execute('study-test',request)['status'])
        self.assertEqual(before,systems.read_project(self.case)['revision'])
        request['preview']=False
        first=store.execute('study-test',request);second=store.execute('study-test',request)
        self.assertEqual(first,second)
        self.assertEqual(2,len(study.catalog(self.case)['studies']))
        request['action']['command']['title']='changed'
        with self.assertRaises(HTTPException):store.execute('study-test',request)
        from core.actions import ACTION_CATALOG
        self.assertIn('parameter learning',ACTION_CATALOG['parameter_study'].description)

    def test_extending_the_grid_keeps_unchanged_point_bindings_current(self):
        target=self.target('point');self.bind(target);self.output(target,1)
        changed=copy.deepcopy(self.definition);changed['parameters'][0]['values'].append(3.0);changed['parameters'][0]['name']='Renamed speed';changed['points']=study.grid(changed['parameters'])
        self.save(changed)
        self.assertTrue(study.observe(self.case,self.id)['rows'][0]['comparable'])

    def test_explicit_review_cannot_override_a_known_configuration_mismatch(self):
        from core.case_configuration import Configuration
        target=self.target('mismatch');config=Configuration().model_dump(mode='json')
        config['parameters']['speed']={'value':2.0,'unit':'m/s','status':'user','source':'user'}
        (target/'.prepfoam_configuration.json').write_text(json.dumps(config))
        changed=copy.deepcopy(self.definition);changed['parameters'][0]['configuration_path']='parameters.speed';self.save(changed);self.definition=changed
        with self.assertRaises(HTTPException) as error:self.bind(target,reviewed=True)
        self.assertEqual(422,error.exception.status_code)

    def test_http_write_and_original_request_receipt_are_case_scoped(self):
        current=systems.read_project(self.case)
        body={'case_path':str(self.case),'input_revision':current['input_revision'],'request_id':'ui-create-study',
              'command':{'mode':'create','instance_id':'study_http','project_revision':current['revision'],'title':'HTTP study'}}
        response=self.fixture.client.post('/systems/study',json=body)
        self.assertEqual(200,response.status_code,response.text)
        repeated=self.fixture.client.post('/systems/study',json=body)
        self.assertEqual(response.json(),repeated.json())
        receipt=self.fixture.client.get('/systems/study-operation',params={'case_path':str(self.case),'request_id':body['request_id']})
        self.assertEqual(200,receipt.status_code,receipt.text)
        other=self.target('other')
        self.assertEqual(404,self.fixture.client.get('/systems/study-operation',params={'case_path':str(other),'request_id':body['request_id']}).status_code)

    def test_metric_paths_and_unbounded_or_incomplete_point_definitions_reject(self):
        for path in ('/etc/passwd','../outside.dat','a/../../b','a\\b'):
            with self.assertRaises(ValidationError):study.Metric(id='m',name='Metric',path=path,series='T')
        changed=copy.deepcopy(self.definition);changed['points'][0]['values']={}
        with self.assertRaises(ValidationError):study.Definition.model_validate(changed)

    def test_changed_solver_runtime_is_visible_but_cannot_rank_against_the_baseline(self):
        target=self.target('versioned')
        metadata=json.loads((target/'.viscfd_metadata.json').read_text());metadata['workflow']['solverConfig']['openfoam_version']='v2606'
        (target/'.viscfd_metadata.json').write_text(json.dumps(metadata));self.bind(target);self.output(target,0)
        observed=study.observe(self.case,self.id)
        self.assertFalse(observed['rows'][0]['compatible_solver']);self.assertFalse(observed['rows'][0]['comparable'])
        self.assertIsNone(observed['summary']['best_point_id'])

    def test_native_case_output_connects_to_the_study_baseline_without_overlapping_parameter_ports(self):
        current=systems.read_project(self.case);document=copy.deepcopy(current['document'])
        document['links'].append({'source':'simplefoam-case-out','target':self.id+':case'})
        systems.save_project(self.case,document,current['revision'],current['input_revision'])
        self.assertEqual(str(self.case),study.read(self.case,self.id)['linked_baseline_case_path'])
        self.assertTrue(study.observe(self.case,self.id)['baseline_current'])

    def test_quantity_value_path_cannot_bypass_the_saved_unit(self):
        from core.case_configuration import Configuration
        target=self.target('units');config=Configuration().model_dump(mode='json')
        config['parameters']['speed']={'value':1.0,'unit':'K','status':'user','source':'user'}
        (target/'.prepfoam_configuration.json').write_text(json.dumps(config))
        changed=copy.deepcopy(self.definition);changed['parameters'][0]['configuration_path']='parameters.speed.value';self.save(changed);self.definition=changed
        with self.assertRaises(HTTPException) as error:self.bind(target,reviewed=True)
        self.assertEqual(422,error.exception.status_code)
