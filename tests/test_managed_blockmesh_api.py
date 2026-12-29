"""Actual typed API/revision/flock/SQLite and publication; fixed processes/CFD/pool are declared fakes."""
import copy
import gc
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
import time
import unittest
from unittest.mock import Mock,patch

from tests import test_codex_bridge as fixture
from core import case_access,blockmesh_import as mesh,jobs,managed_native as admission,managed_blockmesh as adapter,native_supervision as native


class ManagedMeshApiTests(unittest.TestCase):
    call=fixture.CodexBridgeTests.call
    pair=fixture.CodexBridgeTests.pair
    request=fixture.CodexBridgeTests.request

    def setUp(self):
        fixture.CodexBridgeTests.setUp(self);self.addCleanup(gc.collect)
        foam=self.root/'foam';(foam/'etc').mkdir(parents=True);(foam/'bin').mkdir()
        bashrc=foam/'etc/bashrc';bashrc.write_text('# inert runtime fixture, never sourced\n')
        rows=[]
        for role in adapter.ROLES:
            path=foam/'bin'/role;path.write_text('inert fixture');rows.append((role,path,hashlib.sha256(path.read_bytes()).hexdigest()))
        self.binding=adapter.MeshBinding(self.root/'grants.sqlite3',foam,hashlib.sha256(bashrc.read_bytes()).hexdigest(),self.root/'cache',tuple(rows))
        for item in [patch.object(mesh,'FOAM_BASHRC',bashrc),patch.object(mesh,'CACHE_ROOT',self.binding.cache_root)]:
            item.start();self.addCleanup(item.stop)
        mesh.register_curated_case(self.case,template_id='workbench-mesh-smoke-v1')
        self.me=dict(pid=123,start_ticks=10,pgid=123,session_id=123,boot_id='boot',state='S',uid=1000)
        self.worker=dict(pid=456,start_ticks=20,pgid=456,session_id=456,boot_id='boot',state='S',uid=1000)

    def deployment(self):
        budget=admission.NativeBudget(120,8,10,120,10,5,5,2560)
        self.runtime=SimpleNamespace(validate=Mock(),mesh_budget=lambda limits:budget,registry_path=jobs._REGISTRY.db_path.resolve(),
            semantics=SimpleNamespace(boot_id='boot'),host_id='pserver',canonical_source_sha256='a'*64,implementation_revision='fixed',
            policy=SimpleNamespace(policy_id='policy',revision=1,pool_id='pool',memory_per_rank_mib=2560,swap_max_bytes=0),
            transport=SimpleNamespace(mesh_binding=self.binding,registry_path=jobs._REGISTRY.db_path.resolve(),prepare=Mock(),affinity=(0,)))
        self.thread=Mock();self.thread.is_alive.return_value=True
        for item in [patch.object(admission,'_RUNTIME',self.runtime),patch.object(admission,'_OWNERS',{}),
                patch.object(admission.threading,'Thread',return_value=self.thread)]:
            item.start();self.addCleanup(item.stop)
        return self.runtime

    def submit(self,**changes):return self.call('POST','execute',self.request(action={'kind':'generate_blockmesh'},confirm=True,**changes))

    def test_complete_binding_enrolls_one_real_api_job_with_unchanged_scientific_guards(self):
        self.deployment();request=self.request(action={'kind':'generate_blockmesh'},confirm=True)
        before=case_access.revision(self.case)
        preview=self.call('POST','execute',{**request,'preview':True,'request_id':'preview'}).json()
        self.assertEqual('not_executed',preview['status']);self.assertTrue(preview['plan']['admission']['can_queue'])
        self.assertEqual(64,preview['plan']['preflight']['requested_cells']);self.assertEqual([],jobs.all_jobs())
        first=self.call('POST','execute',request);again=self.call('POST','execute',request)
        self.assertEqual('queued',first.json()['status'],first.text);self.assertEqual(first.json(),again.json())
        self.thread.start.assert_called_once_with();self.runtime.transport.prepare.assert_not_called()
        record=jobs.get(first.json()['job_id']);self.assertEqual('plugin-blockmesh',record.extra['kind'])
        self.assertTrue(record.extra['managed_admission']);self.assertEqual(before,record.extra['input_revision'])
        self.assertEqual(before,case_access.revision(self.case));self.assertIsNone(record.native_execution)
        self.assertEqual(adapter.LIMITS,record.extra['plan']['limits'])

    def test_missing_policy_preview_is_explicit_and_start_has_no_legacy_fallback(self):
        with patch.object(admission,'_RUNTIME',None),patch('subprocess.Popen',side_effect=AssertionError('No legacy worker')):
            preview=self.call('POST','execute',self.request(action={'kind':'generate_blockmesh'},preview=True)).json()
            self.assertEqual('unsupported',preview['plan']['admission']['state'])
            result=self.submit(request_id='missing-deployment').json()
        self.assertEqual('failed',result['status']);self.assertEqual('mesh_resource_unavailable',result['error']['code'])
        self.assertEqual([],jobs.all_jobs())

    def test_revision_confirm_extra_fields_results_and_ownership_still_reject(self):
        self.deployment()
        for changes,status in [({'confirm':False},409),({'expected_revision':'0'*64},409),
            ({'action':{'kind':'generate_blockmesh','command':'arbitrary'}},422)]:
            request=self.request(action={'kind':'generate_blockmesh'},confirm=True);request.update(changes)
            self.assertEqual(status,self.call('POST','execute',request).status_code)
        self.assertEqual([],jobs.all_jobs());self.thread.start.assert_not_called()
        (self.case/'processor0').mkdir()
        self.assertEqual(409,self.submit().status_code)
        (self.case/'processor0').rmdir()
        first=self.submit().json();record=jobs.get(first['job_id'])
        self.assertEqual(409,self.submit(request_id='busy').status_code)
        self.assertEqual(403,self.client.post('/codex-bridge/jobs/'+record.id+'/cancel').status_code)

    def test_saved_prepared_profile_rejects_mismatched_runtime_without_dictionary_conversion(self):
        from dataclasses import replace
        from core import case_configuration,solvers
        (self.case/case_configuration.CONFIG_FILE).write_text(json.dumps({'schema_version':2,'solver_profile':'simpleFoam-v2206'}))
        metadata=self.binding.foam_root/'META-INFO';metadata.mkdir();(metadata/'api-info').write_text('api=2306\n')
        # Relocate only the installed preset for this filesystem fixture; real saved config and version guard remain.
        preset=replace(solvers.get_solver('simpleFoam-v2206'),bashrc=str(self.binding.foam_root/'etc/bashrc'))
        with patch.object(solvers,'get_solver',return_value=preset):
            with self.assertRaisesRegex(ValueError,'runtime version differs'):adapter.case_runtime(self.case,self.binding)
            (metadata/'api-info').write_text('api=2206\n')
            actual=adapter.case_runtime(self.case,self.binding)
            self.assertEqual('v2206',actual['required_version']);self.assertEqual('prepared_profile',actual['required_by'])
            self.assertEqual('matching_declared_version',actual['compatibility'])
        self.assertEqual('simpleFoam-v2206',case_configuration.read_config(self.case).solver_profile)

    def test_status_operations_request_get_are_pure_and_queued_cancel_never_signals(self):
        self.deployment();receipt=self.submit().json();identifier=receipt['job_id'];before=admission.read(jobs._REGISTRY,identifier)
        with patch.object(jobs.JobRegistry,'finish',side_effect=AssertionError('GET cannot finish')),\
             patch.object(jobs.JobRegistry,'_reconcile',side_effect=AssertionError('GET cannot reconcile')),\
             patch.object(native,'observe',side_effect=AssertionError('GET cannot observe')):
            for route in ['jobs/'+identifier,'operations','requests/request-one']:
                self.assertEqual(200,self.call('GET',route).status_code)
        self.assertEqual(before,admission.read(jobs._REGISTRY,identifier))
        with patch('os.kill',side_effect=AssertionError('Queued cancel cannot signal')):
            cancelled=self.call('POST','jobs/'+identifier+'/cancel',{})
        self.assertEqual('cancellation_requested',cancelled.json()['status'])
        value=admission.read(jobs._REGISTRY,identifier);self.assertEqual('cancelled',value['stop_reason'])
        self.assertIsNone(value.get('lease_id'));self.assertIsNone(native.read(jobs._REGISTRY,identifier))
        self.runtime.transport.prepare.assert_not_called()

    def test_owned_stage_tail_is_bounded_and_ignores_serialized_receipt_path(self):
        from core import plugin_workspace as store
        self.deployment();receipt=self.submit().json();job=jobs.get(receipt['job_id'])
        secret=self.root/'private';secret.write_text('outside content must not be read')
        stage=self.case/f'.prepfoam/plugin-jobs/runs/{job.id}/mesh/worker/log.blockMesh'
        stage.parent.mkdir(parents=True);stage.write_text('x'*20000+'actual owned stage tail')
        jobs.update_extra(job.id,mesh_stage_receipts=[{'stage':'blockMesh','log_path':str(secret),'exit_code':7}])
        with patch.object(store,'operation_rows',side_effect=AssertionError('Ownership cannot reconcile other jobs')):
            result=self.call('GET','jobs/'+job.id).json()
        self.assertLessEqual(len(result['stage_log_tail']),16000);self.assertTrue(result['stage_log_tail'].endswith('actual owned stage tail'))
        self.assertNotIn('outside content',result['stage_log_tail']);self.assertEqual(7,result['stage_receipts'][0]['exit_code'])
        jobs.update_extra(job.id,mesh_stage_receipts=[{'stage':'../../private','log_path':str(secret)}])
        self.assertIsNone(self.call('GET','jobs/'+job.id).json()['stage_log_tail'])

    def test_owner_matrix_uses_real_case_revision_before_fixed_protocol_dispatch(self):
        runtime=self.deployment();budget=runtime.mesh_budget(adapter.LIMITS)
        from core import plugin_workspace as store
        for code,cancelled,stale,expected in [(0,False,False,'done'),(7,False,False,'failed'),
                (0,True,False,'cancelled'),(0,False,True,'failed')]:
            with self.subTest(code=code,cancelled=cancelled,stale=stale):
                mesh.register_curated_case(self.case,template_id='workbench-mesh-smoke-v1')
                reviewed=adapter.plan(self.case)
                log=self.case/'.prepfoam/plugin-jobs/fixture.log';log.parent.mkdir(parents=True,exist_ok=True);log.touch(exist_ok=True)
                job=jobs.new(str(self.case),str(log),kind=adapter.KIND,managed_admission=True,
                    input_revision=reviewed['input_revision'],plan=reviewed)
                events=[];controller={**self.me,'pid':789,'pgid':789,'session_id':789};manager={'owner':':1.2'}
                guard={'stage':'intent'};bound={'stage':'bound','identity':{'manager':manager,'invocation_id':'a'*32,'control_group':'/unit'}}
                lease=Mock(lease_id='receipt-only-fixture')
                lease.try_acquire_owned.side_effect=lambda *a:({'state':'queued','request':{'reason':'rank_capacity_occupied'}} if not events else {'state':'leased','guard':copy.deepcopy(bound if 'worker_bound' in events else guard)})
                lease.bind_owned_unit_identity.return_value=copy.deepcopy(bound)
                lease.bind_owned_worker.side_effect=lambda *a:events.append('worker_bound')
                lease.record_owned_parent_wait.side_effect=lambda *a:events.append('parent_wait')
                lease.cancel_owned_request.return_value={'state':'terminating'}
                session=SimpleNamespace(file_fact={'fixture':True},manager=manager,deadline=None,stop_attempts=0,
                    start=Mock(return_value={'fixture':'one Start ack'}),close=Mock(return_value={'state':'closed'}),stop=Mock())
                session.frame=lambda:{'MainPID':789,'ActiveEnterTimestampMonotonic':int(time.monotonic()*1e6),'InvocationID':'a'*32,'ControlGroup':'/unit'}
                runtime.transport.prepare=Mock(return_value=session)
                handle=SimpleNamespace(observe=Mock(return_value={'state':'gone','empty_proof':{'fixture':True}}))
                unit=SimpleNamespace(ReadOnlySystemd=lambda:SimpleNamespace(_process=lambda pid:controller if pid==789 else self.worker),
                    capture_owned_cgroup=Mock(return_value=handle))
                runtime.scheduler=SimpleNamespace(RankLease=Mock(return_value=lease),owned_unit=unit)
                def finalize(*_):
                    self.assertIn('parent_wait',events);self.assertEqual('running',jobs.get(job.id).status);events.append('committed')
                    return {'terminal_committed':True,'lease_released':True,'fd_cleanup':{'state':'closed'},'terminal':{
                        'state':'failed' if code or cancelled else 'finished','reason':'cancelled' if cancelled else 'worker_nonzero' if code else 'worker_completed',
                        'terminal_receipt':{'exit_code':code}}}
                lease.finalize_owned_with_handle.side_effect=finalize
                def advance(*_):
                    events.append('waited');state=native.read(jobs._REGISTRY,job.id)
                    if not state:return
                    if not state.get('worker'):
                        native.update(jobs._REGISTRY,job.id,state['token'],lambda row:row.update(worker=self.worker,worker_ready=True,worker_spawn_intent=True))
                    elif state.get('allocation_worker_ack'):
                        if cancelled:admission.cancel(jobs._REGISTRY,job)
                        jobs.update_extra(job.id,mesh_publication={'state':'committed' if code==0 else 'intent'})
                        now=time.monotonic()
                        native.update(jobs._REGISTRY,job.id,state['token'],lambda row:row.update(execution_ready=True,execution_ready_monotonic=now,
                            deadline=now+120,worker_result={'complete':code==0},worker_handoff={'observer_identity':controller,
                                'worker_identity':self.worker,'worker_reaped':True,'os_exit_code':code,'observed_monotonic':now}))
                if stale:
                    with (self.case/'system/controlDict').open('a') as f:f.write('\n// changed after real review\n')
                with patch.object(admission.evidence,'identity',side_effect=lambda pid:controller if pid==789 else self.worker if pid==456 else self.me),\
                     patch.object(native,'_managed_identity',return_value=self.worker),patch.object(native,'managed_resources',return_value={'scope':'fixture'}):
                    admission.create(jobs._REGISTRY,job);actor=admission._OWNERS[job.id];actor.wake=Mock();actor.wake.wait.side_effect=advance
                    actor.run()
                result=jobs.get(job.id);self.assertEqual(expected,result.managed_admission['phase'],result.managed_admission.get('reason'))
                if stale:
                    self.assertIn('revision_conflict',result.error);runtime.transport.prepare.assert_not_called()
                    session.start.assert_not_called();unit.capture_owned_cgroup.assert_not_called();lease.finalize_owned_with_handle.assert_not_called()
                else:
                    self.assertEqual(code,result.return_code);self.assertIn('committed',events);self.assertIn('worker_bound',events)
                    session.start.assert_called_once();lease.release.assert_not_called()

    def publication_job(self):
        runtime=self.deployment();reviewed=adapter.plan(self.case);job=jobs.new(str(self.case),str(self.case/'log'),kind=adapter.KIND,
            managed_admission=True,input_revision=reviewed['input_revision'],plan=reviewed)
        admission.reject_unsubmitted(jobs._REGISTRY,job,'receipt-only publication fixture')
        with jobs._REGISTRY._connect() as c:
            record=admission.read(jobs._REGISTRY,job.id);record.update(phase='running')
            c.execute('UPDATE managed_native_admissions SET payload_json=? WHERE job_id=?',(json.dumps(record),job.id))
            c.execute("UPDATE jobs SET status='running',finished_at=NULL WHERE id=?",(job.id,))
        value=native.create_managed(jobs._REGISTRY,job,'a'*32,bootstrap_deadline=time.monotonic()+10,
            controller_deadline=time.monotonic()+8,overall_deadline=time.monotonic()+278)
        native.update(jobs._REGISTRY,job.id,value['token'],lambda row:row.update(deadline=time.monotonic()+120))
        return job

    def staged(self,case,**options):
        cache=options['_private_cache'];zero,snapshot=options['_prepare_worker'](case,cache/'worker')
        poly=cache/'constant/polyMesh';poly.mkdir(parents=True)
        for name in ('points','faces','owner','neighbour','boundary'):(poly/name).write_text('inert staged '+name)
        manifest={'source_fingerprint':mesh.sha256_file(case/'system/blockMeshDict'),
            'mesh_input_fingerprint':mesh.source_fingerprint(case,'blockMesh+checkMesh -allGeometry -allTopology',_runtime_identity=options['_runtime_identity']),
            'openfoam':options['_runtime_identity'],'managed_runtime_identity':options['_runtime_identity'],'managed_input_snapshot':snapshot,
            'commands':['blockMesh','checkMesh -allGeometry -allTopology'],'check_mesh':{'mesh_ok':True,'points':8,'cells':1},'log_files':[]}
        (cache/'manifest.json').write_text(json.dumps(manifest))
        return {'cache':cache,'manifest':manifest,'managed_step_geometry':None}

    def test_private_staging_publication_uses_real_install_and_is_not_job_terminal(self):
        job=self.publication_job();paths=[]
        def staged(case,**options):paths.append(options['_private_cache']);return self.staged(case,**options)
        with patch.dict(os.environ,{**dict(self.binding.environment()[i].split('=',1) for i in range(3))}),\
             patch.object(mesh,'build_staged_mesh',side_effect=staged):
            adapter.run(job.id)
        current=jobs.get(job.id)
        self.assertEqual('committed',current.extra['mesh_publication']['state']);self.assertEqual('running',current.status)
        self.assertEqual(self.case/'.prepfoam/plugin-jobs/runs'/job.id/'mesh',paths[0])
        self.assertNotEqual(mesh.CACHE_ROOT,paths[0]);self.assertTrue((self.case/'constant/polyMesh/points').is_file())
        receipt=json.loads((self.case/current.extra['mesh_publication']['manifest']).read_bytes())
        self.assertIsNone(receipt['openfoam']['build']);self.assertEqual('unknown',receipt['openfoam']['version_evidence'])
        copied=receipt['managed_input_snapshot']['copied_files']['system/blockMeshDict']
        self.assertEqual(mesh.sha256_file(self.case/'system/blockMeshDict'),copied)

    def test_actual_copied_input_hashes_reject_aba_even_when_case_revision_is_restored(self):
        job=self.publication_job();block=self.case/'system/blockMeshDict';original=block.read_bytes()
        changed=original.replace(b'(4 4 4)',b'(2 2 2)');self.assertNotEqual(original,changed)
        copy2=mesh.shutil.copy2;copied=[]
        def aba(source,target,*args,**kwargs):
            if Path(source)==block and not copied:
                block.write_bytes(changed)
                try:
                    result=copy2(source,target,*args,**kwargs);copied.append(Path(target));return result
                finally:block.write_bytes(original)
            return copy2(source,target,*args,**kwargs)
        utility=Mock(side_effect=AssertionError('A mismatched copied snapshot cannot run a utility'))
        identity=job.extra['plan']['preflight']['runtime_compatibility']['runtime']
        with patch.object(mesh.shutil,'copy2',side_effect=aba),self.assertRaisesRegex(ValueError,'copied mesh input hashes differ'):
            mesh.build_staged_mesh(self.case,_private_cache=self.case/'.prepfoam/aba'/job.id,_run_stage=utility,
                _runtime_identity=identity,_prepare_worker=lambda case,worker:adapter._copy_worker_inputs(case,worker,job,jobs._REGISTRY))
        self.assertEqual(original,block.read_bytes());self.assertEqual(job.extra['input_revision'],case_access.revision(self.case))
        self.assertEqual(1,len(copied));self.assertEqual(changed,copied[0].read_bytes());utility.assert_not_called()
        self.assertFalse((self.case/'constant/polyMesh/points').exists())

    @unittest.skipUnless(os.name=='posix' and Path('/bin/bash').is_file(),'Linux tiny inert utility exit/log contract')
    def test_failed_inert_stage_retains_actual_exit_and_file_log_without_job_terminal(self):
        from dataclasses import replace
        path=next(p for role,p,digest in self.binding.utilities if role=='blockMesh')
        path.write_text('#!/bin/sh\nprintf "retained inert utility failure\\n"\nexit 7\n');path.chmod(0o700)
        rows=tuple((role,p,hashlib.sha256(p.read_bytes()).hexdigest()) for role,p,digest in self.binding.utilities)
        self.binding=replace(self.binding,utilities=rows);job=self.publication_job()
        with patch.dict(os.environ,dict(v.split('=',1) for v in self.binding.environment())),self.assertRaisesRegex(ValueError,'actual stage exit 7'):
            adapter.run(job.id)
        current=jobs.get(job.id);receipt=current.extra['mesh_stage_receipts'][-1]
        self.assertEqual('blockMesh',receipt['stage']);self.assertEqual(7,receipt['exit_code']);self.assertTrue(receipt['os_exit_code_known'])
        self.assertIn('retained inert utility failure',Path(receipt['log_path']).read_text())
        self.assertEqual('running',current.status);self.assertIsNone(current.return_code)
        self.assertFalse((self.case/'constant/polyMesh/points').exists())

    def test_cancel_before_publish_preserves_case_and_never_qualifies(self):
        job=self.publication_job();before=case_access.revision(self.case)
        def stop_after_build(case,**options):
            staged=self.staged(case,**options);value=admission.read(jobs._REGISTRY,job.id)
            admission._update(jobs._REGISTRY,job.id,value['token'],lambda row:row.update(stop_reason='cancelled'));return staged
        env=dict(value.split('=',1) for value in self.binding.environment())
        with patch.dict(os.environ,env),patch.object(mesh,'build_staged_mesh',side_effect=stop_after_build),self.assertRaises(ValueError):adapter.run(job.id)
        self.assertEqual(before,case_access.revision(self.case));self.assertFalse((self.case/'constant/polyMesh/points').exists())
        self.assertNotEqual('done',jobs.get(job.id).status)

    def test_partial_install_and_missing_receipt_never_publish_committed(self):
        for missing in (False,True):
            with self.subTest(missing_receipt=missing):
                job=self.publication_job();env=dict(value.split('=',1) for value in self.binding.environment())
                def install(case,staged):
                    target=case/'constant/polyMesh';target.mkdir(parents=True,exist_ok=True)
                    (target/'points').write_text('manufactured partial publication')
                    if not missing:raise RuntimeError('manufactured interruption after first replace')
                    return {'state':{'last_mesh_manifest':'.prepfoam/missing-manifest.json'}}
                with patch.dict(os.environ,env),patch.object(mesh,'build_staged_mesh',side_effect=self.staged),\
                     patch.object(mesh,'_install_staged_mesh_locked',side_effect=install),self.assertRaises((RuntimeError,ValueError)):
                    adapter.run(job.id)
                record=jobs.get(job.id)
                self.assertNotEqual('committed',record.extra['mesh_publication']['state'])
                self.assertTrue(record.extra['mesh_publication']['partial_install_possible_if_interrupted'])
                self.assertNotEqual('done',record.status)


if __name__=='__main__':unittest.main()
