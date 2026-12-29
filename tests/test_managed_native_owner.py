"""Portable protocol contracts. No CFD, real unit, real pool or process is launched."""
import copy
import gc
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from core import jobs,managed_native as admission,native_supervision as native
from core import managed_native_transport as transport


class ManagedNativeOwnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.registry=jobs.JobRegistry(self.root/'jobs.db')
        self.addCleanup(gc.collect)
        self.job=self.registry.new(str(self.root),str(self.root/'log'),kind='native-startup',managed_admission=True,
            input_revision='reviewed',plan={'limits':{'memory_mb':2048,'wall_seconds':300,'run_bytes':1000000},
                'admission':{'state':'available','can_queue':True}})
        self.me=dict(pid=123,start_ticks=10,pgid=123,session_id=123,boot_id='boot',state='S',uid=1000)
        self.worker=dict(pid=456,start_ticks=20,pgid=456,session_id=456,boot_id='boot',state='S',uid=1000)

    def lifecycle(self):
        value=native.create_managed(self.registry,self.job,'a'*32,bootstrap_deadline=1000,controller_deadline=108,overall_deadline=558)
        with patch.object(native.evidence,'identity',return_value=self.me),patch.object(native.time,'monotonic',return_value=100):
            native.bind_managed_unit(self.registry,self.job.id,value['token'],self.me,bound_at=100,bootstrap_deadline=110,
                guard={'identity':{}},affinity=[0])
        return native.read(self.registry,self.job.id)

    def test_compute_clock_not_started_by_admission_or_binding(self):
        value=self.lifecycle()
        self.assertIsNone(value['deadline']);self.assertFalse(value['execution_ready'])
        self.assertEqual(110,native._managed_deadline(value))
        self.assertEqual('running',self.registry.get(self.job.id).status)

    def test_legacy_projection_entry_delegates_managed_none_deadline_without_typeerror(self):
        self.lifecycle()
        admission.reject_unsubmitted(self.registry,self.job,'Fixture never dispatched a unit')
        record=self.registry.get(self.job.id)
        self.assertIsNone(record.native_execution['deadline'])
        actual=native.projection(record)
        self.assertEqual('failed',actual['state']);self.assertFalse(actual['blocking'])
        self.assertEqual('managed',actual['queue_management'])

    def test_managed_generic_finish_and_get_reconcile_are_fenced(self):
        value=self.lifecycle();before=native.read(self.registry,self.job.id)
        with self.assertRaises(ValueError):native.finish(self.registry,self.job.id,value['token'],{'outcome':'failed'})
        with self.assertRaises(ValueError):self.registry.finish(self.job.id,0)
        with patch.object(native,'observe',side_effect=AssertionError('GET cannot reconcile')),patch.object(jobs,'_find_case_process',side_effect=AssertionError('No legacy recovery')):
            record=self.registry.get(self.job.id)
        self.assertEqual('running',record.status);self.assertEqual(before,record.native_execution)

    def test_parent_wait_seven_is_handoff_not_job_terminal(self):
        value=self.lifecycle()
        native.update(self.registry,self.job.id,value['token'],lambda state:state.update(worker=self.worker,worker_spawn_intent=True))
        with patch.object(native,'_managed_identity',return_value=self.me):
            result=native._managed_handoff(self.registry,self.job.id,value['token'],7)
        self.assertEqual(7,result['worker_handoff']['os_exit_code']);self.assertFalse(result['worker_handoff']['unit_empty_proof'])
        self.assertNotIn('terminal_receipt',result);self.assertEqual('running',self.registry.get(self.job.id).status)
        with patch.object(native,'_managed_identity',return_value=self.me),self.assertRaises(ValueError):
            native._managed_handoff(self.registry,self.job.id,value['token'],0)

    def test_parent_wait_requires_same_supervisor_and_real_integer(self):
        value=self.lifecycle();native.update(self.registry,self.job.id,value['token'],lambda state:state.update(worker=self.worker))
        for observer,code in [({**self.me,'start_ticks':11},0),(self.me,True),(self.me,None)]:
            before=native.read(self.registry,self.job.id)
            with patch.object(native,'_managed_identity',return_value=observer),self.assertRaises(ValueError):
                native._managed_handoff(self.registry,self.job.id,value['token'],code)
            self.assertEqual(before,native.read(self.registry,self.job.id))

    def test_supervisor_records_direct_wait_and_holds_for_cgroup_descendants(self):
        value=self.lifecycle()
        native.update(self.registry,self.job.id,value['token'],lambda state:state.update(controller_deadline=10**12,bootstrap_deadline=10**12,overall_deadline=10**12,worker_ready=True,allocation_worker_ack=True))
        process=Mock(pid=456);process.poll.side_effect=[None,7];process.wait.return_value=7
        with patch.object(native,'_managed_identity',side_effect=lambda pid:self.worker if pid==456 else self.me),\
             patch.object(native.evidence,'identity',side_effect=lambda pid:self.worker if pid==456 else self.me),patch.object(native,'apply_limits',return_value={}),\
             patch.object(native,'managed_resources',return_value={'scope':'owned_service_aggregate'}),\
             patch.object(native.signal,'signal'),patch.object(native,'_managed_owner_current',return_value=True),patch.object(native.os,'getpid',return_value=123),\
             patch.object(native.os,'getpgrp',return_value=123,create=True),patch.object(native.time,'sleep'),\
             patch.object(native,'_managed_cgroup_members',side_effect=[{123,789},OSError('child census vanished'),{123}]) as census:
            result=native.managed_supervisor(self.registry,self.job.id,value['token'],worker_factory=lambda:process)
        self.assertEqual(0,result);process.wait.assert_called_once_with();self.assertEqual(3,census.call_count)
        current=native.read(self.registry,self.job.id)
        self.assertEqual(7,current['worker_handoff']['os_exit_code']);self.assertIsNotNone(current['execution_ready_monotonic'])
        self.assertEqual('running',self.registry.get(self.job.id).status)

    def test_resource_unknown_never_launches_worker_or_fakes_wait(self):
        value=self.lifecycle();factory=Mock()
        native.update(self.registry,self.job.id,value['token'],lambda state:state.update(controller_deadline=10**12))
        with patch.object(native,'_managed_identity',return_value=self.me),patch.object(native,'apply_limits',return_value={}),\
             patch.object(native,'managed_resources',side_effect=ValueError('aggregate memory unknown')),patch.object(native.signal,'signal'),patch.object(native,'_managed_owner_current',return_value=True):
            self.assertEqual(1,native.managed_supervisor(self.registry,self.job.id,value['token'],worker_factory=factory))
        factory.assert_not_called();current=native.read(self.registry,self.job.id)
        self.assertEqual('observation_unknown',current['phase']);self.assertNotIn('worker_handoff',current)

    def test_cancel_before_worker_ack_retains_bind_window_then_real_wait(self):
        value=self.lifecycle()
        native.update(self.registry,self.job.id,value['token'],lambda row:row.update(controller_deadline=10**12,
            bootstrap_deadline=10**12,overall_deadline=10**12,stop_reason='cancelled',allocation_worker_ack=False))
        process=Mock(pid=456);process.poll.side_effect=[None,None,-9];process.wait.return_value=-9
        signal_worker=Mock()
        def acknowledge_after_first_sleep(seconds):
            if seconds==.2:raise AssertionError('Unexpected quarantine: '+str(native.read(self.registry,self.job.id).get('observation_reason')))
            if not native.read(self.registry,self.job.id)['allocation_worker_ack']:
                signal_worker.assert_not_called()
                native.update(self.registry,self.job.id,value['token'],lambda row:row.update(allocation_worker_ack=True))
        with patch.object(native,'_managed_identity',side_effect=lambda pid:self.worker if pid==456 else self.me),\
             patch.object(native.evidence,'identity',side_effect=lambda pid:self.worker if pid==456 else self.me),\
             patch.object(native,'apply_limits',return_value={}),patch.object(native,'managed_resources',return_value={}),\
             patch.object(native,'_managed_owner_current',return_value=True),patch.object(native.signal,'signal'),\
             patch.object(native.os,'getpid',return_value=123),patch.object(native.os,'getpgrp',return_value=123,create=True),\
             patch.object(native.os,'killpg',signal_worker,create=True),patch.object(native.signal,'SIGKILL',9,create=True),patch.object(native.time,'sleep',side_effect=acknowledge_after_first_sleep),\
             patch.object(native,'_managed_cgroup_members',return_value={123}):
            self.assertEqual(0,native.managed_supervisor(self.registry,self.job.id,value['token'],worker_factory=lambda:process))
        signal_worker.assert_called_once();record=native.read(self.registry,self.job.id)
        self.assertFalse(record['execution_ready']);self.assertEqual(-9,record['worker_handoff']['os_exit_code'])
        self.assertEqual('cancelled',record['stop_reason']);self.assertEqual('running',self.registry.get(self.job.id).status)

    def test_stop_before_binding_does_not_revive_running(self):
        value=native.create_managed(self.registry,self.job,'a'*32,bootstrap_deadline=1000,controller_deadline=108,overall_deadline=558)
        native.request_stop(self.registry,self.job.id,value['token'],'cancelled')
        with patch.object(native.evidence,'identity',return_value=self.me),patch.object(native.time,'monotonic',return_value=100):
            result=native.bind_managed_unit(self.registry,self.job.id,value['token'],self.me,bound_at=100,bootstrap_deadline=110,guard={},affinity=[0])
        self.assertEqual('terminating',result['phase']);self.assertEqual('cancelled',result['stop_reason'])

    def test_missing_runtime_and_4096_do_not_silently_clamp(self):
        with patch.object(admission,'_RUNTIME',None):
            value=admission.availability({'memory_mb':4096,'wall_seconds':120})
        self.assertFalse(value['can_queue']);self.assertEqual('unsupported',value['state'])
        policy=SimpleNamespace(check_request=lambda **kw:(_ for _ in ()).throw(ValueError('memory exceeds profile')),
            max_unit_runtime_seconds=590)
        runtime=admission.HostRuntime(None,policy,None,None,'x','pserver',(),None)
        with self.assertRaisesRegex(ValueError,'memory exceeds profile'):runtime.budget({'memory_mb':4096,'wall_seconds':120})
        self.assertEqual(328,admission.NativeBudget(120,8,10,300,10,5,5,2048).service_runtime_seconds)
        self.assertEqual(458,admission.NativeBudget(120,8,10,300,10,5,5,2048).total_seconds)
        self.assertEqual(466,admission.NativeBudget(120,8,10,300,10,5,5,2048).os_envelope_seconds)

    def test_no_owner_json_revival_and_dead_thread_is_unknown_held(self):
        value={'phase':'running','token':'x','owner':{'pid':123},'updated_at':0,'requested_limits':{},'budget':{},
            'policy_id':'p','policy_revision':1,'host_id':'pserver','pool_id':'pool','log_path':'log',
            'rank_reservation':{'state':'held','slots':1}}
        self.job.managed_admission=value
        with patch.object(admission,'_OWNERS',{}):
            actual=admission.projection(self.job)
            with self.assertRaises(ValueError):admission.resume_held_observation(self.registry,self.job.id)
        self.assertEqual('observation_unknown',actual['state']);self.assertTrue(actual['blocking'])
        self.assertEqual({'state':'held','slots':1},actual['rank_reservation'])

    def test_live_but_stalled_owner_is_unknown_despite_fresh_cancel_timestamp(self):
        value={'phase':'running','token':'x','owner':{'pid':123},'updated_at':1000,'heartbeat_monotonic':10,
            'requested_limits':{},'budget':{},'policy_id':'p','policy_revision':1,'host_id':'pserver','pool_id':'pool','log_path':'log'}
        self.job.managed_admission=value
        owner=SimpleNamespace(token='x',thread=Mock(),accepted=0,budget=SimpleNamespace(total_seconds=458));owner.thread.is_alive.return_value=True
        with patch.object(admission,'_OWNERS',{self.job.id:owner}),patch.object(admission.time,'monotonic',return_value=20),\
             patch.object(admission.time,'time',return_value=1000):
            result=admission.projection(self.job)
        self.assertEqual('observation_unknown',result['state']);self.assertTrue(result['blocking'])

    def test_cross_api_cancel_does_not_mask_stale_same_boot_owner_heartbeat(self):
        value={'phase':'queued','token':'fixed','owner':{'pid':999999},'boot_id':'boot','updated_at':0,'heartbeat_monotonic':10,
            'requested_limits':{},'budget':{},'policy_id':'p','policy_revision':1,'host_id':'pserver','pool_id':'pool','log_path':'log','version':0,
            'rank_reservation':{'state':'held','slots':1},'terminal_receipt':None}
        with self.registry._connect() as connection:connection.execute('INSERT INTO managed_native_admissions VALUES(?,?)',(self.job.id,json.dumps(value)))
        runtime=SimpleNamespace(semantics=SimpleNamespace(boot_id='boot'))
        with patch.object(admission,'_RUNTIME',runtime),patch.object(admission,'_OWNERS',{}),\
             patch.object(admission.time,'time',return_value=1000),patch.object(admission.time,'monotonic',return_value=20):
            admission.cancel(self.registry,self.job)
            self.job.managed_admission=admission.read(self.registry,self.job.id)
            result=admission.projection(self.job)
        self.assertEqual(1000,self.job.managed_admission['updated_at']);self.assertEqual(10,self.job.managed_admission['heartbeat_monotonic'])
        self.assertEqual('observation_unknown',result['state']);self.assertTrue(result['blocking'])
        self.assertEqual('held',result['rank_reservation']['state']);self.assertIsNone(self.job.managed_admission['terminal_receipt'])

    def test_actual_registry_must_match_both_reviewed_owner_and_transport_paths(self):
        runtime=SimpleNamespace(registry_path=self.registry.db_path.resolve(),transport=SimpleNamespace(registry_path=self.registry.db_path.resolve()))
        admission._require_registry(runtime,self.registry)
        for wrong in [self.root/'other.db',self.root/'bad\nname.db']:
            changed=SimpleNamespace(registry_path=wrong,transport=SimpleNamespace(registry_path=wrong))
            with self.assertRaises(ValueError):admission._require_registry(changed,self.registry)
        runtime.transport.registry_path=self.root/'different.db'
        with self.assertRaises(ValueError):admission._require_registry(runtime,self.registry)

    def test_reviewed_profile_source_and_typed_budget_must_match_before_owner_creation(self):
        budget=admission.NativeBudget(120,8,10,300,10,5,5,2048)
        runtime=SimpleNamespace(validate=Mock(),registry_path=self.registry.db_path.resolve(),transport=SimpleNamespace(registry_path=self.registry.db_path.resolve()),
            budget=lambda limits:budget,host_id='pserver',policy=SimpleNamespace(policy_id='policy',revision=1,pool_id='pool'),implementation_revision='new-source')
        baseline={'can_queue':True,'host_id':'pserver','policy_id':'policy','policy_revision':1,'pool_id':'pool',
            'implementation_revision':'new-source','budget':budget.public()}
        for key,bad in [('implementation_revision','old-source'),('policy_revision',True),('budget',{**budget.public(),'compute_seconds':299})]:
            job=self.registry.new(str(self.root),str(self.root/'log'),kind='native-startup',managed_admission=True,
                input_revision='reviewed',plan={'limits':{'memory_mb':2048,'wall_seconds':300},'admission':{**baseline,key:bad}})
            with patch.object(admission,'_RUNTIME',runtime),patch.object(admission.threading,'Thread') as thread,\
                 self.assertRaisesRegex(ValueError,'preview again'):admission.create(self.registry,job)
            thread.assert_not_called();self.assertIsNone(admission.read(self.registry,job.id))

    @unittest.skipUnless(sys.platform=='linux','Fixed unit registry environment uses Linux absolute paths')
    def test_manager_db_environment_cannot_redirect_fixed_worker_job_or_token(self):
        value=self.lifecycle();assignment=transport._registry_assignment(self.registry.db_path.resolve())
        # Only the reviewed fixed unit assignment overrides the one conflicting inherited key.
        inherited={'PREPFOAM_JOB_DB':'/not-the-reviewed-registry.db'}
        unit_environment=dict([assignment.split('=',1)])
        with patch.dict(__import__('os').environ,{**inherited,**unit_environment}):
            worker_registry=jobs.JobRegistry(jobs._default_db_path())
            record=worker_registry.get(self.job.id)
        self.assertEqual(self.registry.db_path,worker_registry.db_path)
        self.assertEqual(self.job.id,record.id);self.assertEqual(value['token'],record.native_execution['token'])

    def test_terminal_publication_retry_never_repeats_finalizer(self):
        owner=SimpleNamespace(registry=self.registry,lock=__import__('threading').RLock(),thread=Mock(),token='token',
            committed={'terminal_committed':True,'fd_cleanup':{'state':'unknown'}},native_handoff={'actual':7},
            observed_terminal={'state':'gone'},publish=Mock(),finish_after_release=Mock(),lease=Mock())
        owner.thread.is_alive.return_value=False
        with patch.object(admission,'_OWNERS',{self.job.id:owner}),patch.object(admission,'read',return_value={'token':'token','owner':self.me}),\
             patch.object(admission.evidence,'identity',return_value=self.me):
            result=admission.resume_held_observation(self.registry,self.job.id)
        self.assertFalse(result['canonical_retry']);owner.lease.finalize_owned_with_handle.assert_not_called()
        owner.publish.assert_called_once_with(canonical_committed=True,fd_cleanup={'state':'unknown'})

    def test_unsubmitted_rejection_cannot_override_existing_admission(self):
        value=admission.reject_unsubmitted(self.registry,self.job,'source changed')
        self.assertEqual('managed_native_not_submitted',value['terminal_receipt']['kind'])
        self.assertEqual('failed',self.registry.get(self.job.id).status)
        with self.assertRaises(ValueError):admission.reject_unsubmitted(self.registry,self.job,'other')


    def test_late_activation_never_launches_worker_even_with_old_ack(self):
        value=self.lifecycle();factory=Mock()
        with patch.object(native,'_managed_identity',return_value=self.me),patch.object(native.time,'monotonic',return_value=109):
            self.assertEqual(1,native.managed_supervisor(self.registry,self.job.id,value['token'],worker_factory=factory))
        factory.assert_not_called()

    def test_dead_outside_owner_before_ack_never_launches_worker(self):
        value=self.lifecycle();factory=Mock()
        with patch.object(native,'_managed_identity',return_value=self.me),patch.object(native.time,'monotonic',return_value=101),\
             patch.object(native,'_managed_owner_current',return_value=False):
            self.assertEqual(1,native.managed_supervisor(self.registry,self.job.id,value['token'],worker_factory=factory))
        factory.assert_not_called()

    def test_cancel_cannot_refresh_owner_heartbeat_or_late_ready_revive(self):
        value=admission.reject_unsubmitted(self.registry,self.job,'no source')
        with self.registry._connect() as connection:
            value.update(phase='worker_bootstrap',stop_reason='cancelled',heartbeat_monotonic=1)
            connection.execute('UPDATE managed_native_admissions SET payload_json=?',(json.dumps(value),))
        result=admission._update(self.registry,self.job.id,value['token'],lambda row:row.update(phase='running'))
        self.assertEqual('terminating',result['phase']);self.assertEqual(1,result['heartbeat_monotonic'])

    def test_wall300_running_beyond20_does_not_start_cleanup_clock(self):
        owner=admission._Owner.__new__(admission._Owner);owner.stop_started=None;owner.bound=100
        owner.budget=admission.NativeBudget(120,8,10,300,10,5,5,2048)
        with patch.object(admission.time,'monotonic',return_value=125):
            self.assertIsNone(owner.cleanup_deadline({'execution_ready':True},None))
        with patch.object(admission.time,'monotonic',return_value=200):
            self.assertIsNone(owner.cleanup_deadline({'execution_ready':True},None))
            self.assertEqual(210,owner.cleanup_deadline({'execution_ready':True},'cancelled'))
        with patch.object(admission.time,'monotonic',return_value=209):
            self.assertEqual(210,owner.cleanup_deadline({},'cancelled'))
        self.assertEqual(200,owner.stop_started)

    def test_actual_handoff_starts_cleanup_and_future_event_is_rejected(self):
        owner=admission._Owner.__new__(admission._Owner);owner.stop_started=None;owner.bound=100
        owner.budget=admission.NativeBudget(120,8,10,300,10,5,5,2048)
        with patch.object(admission.time,'monotonic',return_value=125):
            self.assertEqual(130,owner.cleanup_deadline({'worker_handoff':{'observed_monotonic':120}},None))
            for invalid in [True,99,126,float('nan'),float('inf')]:
                with self.assertRaises(ValueError):owner.cleanup_deadline({'worker_handoff':{'observed_monotonic':invalid}},None)

    def test_cancel_at_submit_and_publish_boundaries_never_loses_intent_or_dispatches(self):
        for point in ['before_submit','during_submit','after_publish']:
            with self.subTest(point=point):
                job=self.registry.new(str(self.root),str(self.root/'log'),kind='native-startup',managed_admission=True,
                    input_revision='reviewed',plan={'preview_hash':'f'*64,'limits':{'memory_mb':2048,'wall_seconds':300}})
                budget=admission.NativeBudget(120,8,10,300,10,5,5,2048)
                lease=Mock(lease_id='fixture-lease');lease.cancel_owned_request.return_value={'state':'cancelled'}
                lease.try_acquire_owned.return_value={'state':'cancelled','request':{'reason':'cancelled'}}
                runtime=SimpleNamespace(validate=Mock(),budget=lambda limits:budget,semantics=SimpleNamespace(boot_id='boot'),
                    host_id='pserver',registry_path=self.registry.db_path.resolve(),policy=SimpleNamespace(policy_id='policy',revision=1,pool_id='pool'),canonical_source_sha256='a'*64,
                    implementation_revision='pin',scheduler=SimpleNamespace(RankLease=Mock(return_value=lease),owned_unit=SimpleNamespace()),transport=Mock(registry_path=self.registry.db_path.resolve()))
                thread=Mock();thread.is_alive.return_value=False
                with patch.object(admission,'_RUNTIME',runtime),patch.object(admission,'_OWNERS',{}),\
                     patch.object(admission.threading,'Thread',return_value=thread),patch.object(admission.evidence,'identity',return_value=self.me):
                    job.extra['plan']['admission']={'can_queue':True,'host_id':'pserver','policy_id':'policy','policy_revision':1,
                        'pool_id':'pool','implementation_revision':'pin','budget':budget.public()}
                    admission.create(self.registry,job);owner=admission._OWNERS[job.id]
                    if point=='before_submit':admission.cancel(self.registry,job)
                    if point=='during_submit':lease.submit_owned.side_effect=lambda *args,**kwargs:admission.cancel(self.registry,job)
                    if point=='after_publish':
                        original=owner.publish
                        def publish(**values):
                            result=original(**values)
                            if 'lease_id' in values:admission.cancel(self.registry,job)
                            return result
                        owner.publish=publish
                    owner.run()
                    result=admission.read(self.registry,job.id)
                self.assertEqual('cancelled',result['phase']);self.assertEqual('cancelled',result['stop_reason'])
                self.assertFalse(result['terminal_receipt']['unit_dispatched']);runtime.transport.prepare.assert_not_called()
                lease.begin_owned_dispatch.assert_not_called();lease.cancel_owned_request.assert_called()

    def test_admitted_cancel_becomes_cancelled_only_after_actual_wait_and_release(self):
        value=admission.reject_unsubmitted(self.registry,self.job,'fixture construction')
        value.update(phase='terminating',stop_reason='cancelled',token='fixed')
        with self.registry._connect() as connection:
            connection.execute('UPDATE managed_native_admissions SET payload_json=?',(json.dumps(value),))
            connection.execute("UPDATE jobs SET status='running',finished_at=NULL WHERE id=?",(self.job.id,))
        owner=admission._Owner.__new__(admission._Owner);owner.registry=self.registry;owner.job=self.job;owner.token='fixed';owner.lease=SimpleNamespace(lease_id='lease')
        native_wait={'worker_handoff':{'os_exit_code':-9,'worker_reaped':True},'worker_result':{}}
        observed={'state':'gone','empty_proof':{'fixture':'held original object'}}
        owner.committed=None;owner.observed_terminal=observed
        self.assertEqual('running',self.registry.get(self.job.id).status)
        with self.assertRaises(ValueError):owner.finish_after_release(native_wait,observed)
        owner.committed={'terminal_committed':True,'lease_released':True,'terminal':{
            'state':'failed','reason':'cancelled','terminal_receipt':{'kind':'original_owned_cgroup_removed','exit_code':-9}}}
        # This private publication seam is called only after the owner receives committed held-FD finalization.
        owner.finish_after_release(native_wait,observed)
        current=self.registry.get(self.job.id)
        self.assertEqual('cancelled',current.managed_admission['phase']);self.assertEqual('failed',current.status)
        self.assertEqual(-9,current.return_code);self.assertEqual(0,current.managed_admission['rank_reservation']['slots'])
        self.assertEqual(-9,current.managed_admission['terminal_receipt']['actual_worker_exit_code'])

    def test_cancel_after_canonical_terminal_does_not_rewrite_cause(self):
        value=admission.reject_unsubmitted(self.registry,self.job,'fixture construction')
        value.update(phase='handoff',token='fixed',lease_id='lease',canonical_label='native',budget={'queue_seconds':120})
        with self.registry._connect() as connection:connection.execute('UPDATE managed_native_admissions SET payload_json=?',(json.dumps(value),))
        lease=Mock();lease.cancel_owned_request.return_value={'state':'finished','terminal_receipt':{'exit_code':0}}
        runtime=SimpleNamespace(scheduler=SimpleNamespace(RankLease=Mock(return_value=lease)),policy=object())
        with patch.object(admission,'_RUNTIME',runtime):result=admission.cancel(self.registry,self.job)
        self.assertTrue(result['cancel_not_applied']);self.assertNotIn('stop_reason',admission.read(self.registry,self.job.id))

    def test_valid2048_driver_queues_bootstraps_and_publishes_only_after_commit(self):
        """SQLite is real; unit/worker/FD/pool are declared protocol fakes, not resource evidence."""
        import time
        from contextlib import ExitStack,nullcontext
        import os
        from core import case_access,native_case
        # These are real saved-Case bytes and the real revision/check_revision functions.
        control=self.root/'system/controlDict';control.parent.mkdir(exist_ok=True)
        control.write_text('application pimpleFoam;\nendTime 1;\n')
        for code,cancelled,expected,stale in [(0,False,'done',False),(7,False,'failed',False),
                (0,True,'cancelled',False),(0,False,'failed',True)]:
            with self.subTest(code=code,cancelled=cancelled,stale=stale):
                reviewed_revision=case_access.revision(self.root)
                job=self.registry.new(str(self.root),str(self.root/'log'),kind='native-startup',managed_admission=True,
                    input_revision=reviewed_revision,plan={'preview_hash':'f'*64,'preflight':{'ready':True},'limits':{'memory_mb':2048,'wall_seconds':300}})
                budget=admission.NativeBudget(120,8,10,300,10,5,5,2048);events=[]
                manager={'owner':':1.2'};controller={**self.me,'pid':789,'pgid':789,'session_id':789}
                guard={'stage':'intent'};bound={'stage':'bound','identity':{'manager':manager,'invocation_id':'a'*32,'control_group':'/unit'}}
                session=SimpleNamespace(file_fact={'fixture':True},manager=manager,deadline=None,stop_attempts=0,
                    start=Mock(return_value={'fixture':'one Start ack'}),close=Mock(return_value={'state':'closed'}),stop=Mock())
                session.frame=lambda:{'MainPID':789,'ActiveEnterTimestampMonotonic':int(time.monotonic()*1e6),'InvocationID':'a'*32,'ControlGroup':'/unit'}
                lease=Mock(lease_id='fixture-real-request-id');lease.try_acquire_owned.side_effect=lambda *args:({'state':'queued','request':{'reason':'rank_capacity_occupied'}} if not events else {'state':'leased','guard':copy.deepcopy(bound if 'worker_bound' in events else guard)})
                lease.submit_owned.side_effect=lambda *a,**kw:self.assertEqual(2048,kw['memory_mib'])
                lease.bind_owned_unit_identity.return_value=copy.deepcopy(bound)
                lease.bind_owned_worker.side_effect=lambda *a:events.append('worker_bound')
                lease.cancel_owned_request.return_value={'state':'terminating'}
                def parent_receipt(receipt):
                    self.assertEqual(code,receipt['exit_code']);events.append('parent_wait')
                lease.record_owned_parent_wait.side_effect=parent_receipt
                observed={'state':'gone','unit_result':'success','empty_proof':{'fixture':True}}
                handle=SimpleNamespace(observe=Mock(return_value=observed))
                def finalize(actual_guard,actual_handle):
                    self.assertIn('parent_wait',events);self.assertIs(actual_handle,handle)
                    self.assertEqual('running',self.registry.get(job.id).status);events.append('committed')
                    return {'terminal_committed':True,'lease_released':True,'fd_cleanup':{'state':'closed'},'terminal':{
                        'state':'failed' if code or cancelled else 'finished','reason':'cancelled' if cancelled else 'worker_nonzero' if code else 'worker_completed',
                        'terminal_receipt':{'kind':'fixture_held_completion','exit_code':code}}}
                lease.finalize_owned_with_handle.side_effect=finalize
                fake_unit=SimpleNamespace(ReadOnlySystemd=lambda:SimpleNamespace(_process=lambda pid:controller if pid==789 else self.worker),
                    capture_owned_cgroup=Mock(return_value=handle))
                runtime=SimpleNamespace(validate=Mock(),budget=lambda limits:budget,semantics=SimpleNamespace(boot_id='boot'),
                    host_id='pserver',registry_path=self.registry.db_path.resolve(),policy=SimpleNamespace(policy_id='policy',revision=1,pool_id='pool'),canonical_source_sha256='a'*64,
                    implementation_revision='pin',scheduler=SimpleNamespace(RankLease=Mock(return_value=lease),owned_unit=fake_unit),
                    transport=SimpleNamespace(prepare=Mock(return_value=session),affinity=(0,),registry_path=self.registry.db_path.resolve()))
                def advance(*_):
                    events.append('waited')
                    native_value=native.read(self.registry,job.id)
                    if not native_value:return
                    if not native_value.get('worker'):
                        native.update(self.registry,job.id,native_value['token'],lambda row:row.update(worker=self.worker,worker_ready=True,worker_spawn_intent=True))
                    elif native_value.get('allocation_worker_ack'):
                        if cancelled:admission.cancel(self.registry,job)
                        now=time.monotonic()
                        native.update(self.registry,job.id,native_value['token'],lambda row:row.update(execution_ready=True,
                            execution_ready_monotonic=now,deadline=now+300,worker_result={'complete':code==0},worker_handoff={
                            'observer_identity':controller,'worker_identity':self.worker,'worker_reaped':True,'os_exit_code':code,'observed_monotonic':now}))
                if stale:control.write_text('application pimpleFoam;\nendTime 20;\n')
                with ExitStack() as fixtures, patch.dict(os.environ,{'PREPFOAM_PLUGIN_DB':str(self.root/'protocol-plugin.db')}), \
                     patch.object(native_case,'preflight',return_value={'ready':True}), \
                     patch.object(admission,'_RUNTIME',runtime),patch.object(admission,'_OWNERS',{}),\
                     patch.object(admission.threading,'Thread',return_value=Mock()),\
                     patch.object(admission.evidence,'identity',side_effect=lambda pid:controller if pid==789 else self.worker if pid==456 else self.me),\
                     patch.object(native,'_managed_identity',return_value=self.worker),patch.object(native,'managed_resources',return_value={'scope':'owned_service_aggregate'}):
                    # Windows cannot take the Linux flock; revision validation remains real on every platform.
                    if sys.platform!='linux':fixtures.enter_context(patch.object(case_access,'case_lock',lambda *a:nullcontext()))
                    job.extra['plan']['admission']={'can_queue':True,'host_id':'pserver','policy_id':'policy','policy_revision':1,
                        'pool_id':'pool','implementation_revision':'pin','budget':budget.public()}
                    admission.create(self.registry,job);owner=admission._OWNERS[job.id];owner.wake=Mock();owner.wake.wait.side_effect=advance
                    owner.run();result=self.registry.get(job.id)
                self.assertEqual(expected,result.managed_admission['phase'],result.managed_admission.get('reason'))
                if stale:
                    self.assertIsNone(result.return_code);self.assertIn('revision_conflict',result.managed_admission['reason'])
                    self.assertNotEqual(reviewed_revision,case_access.revision(self.root))
                    lease.abandon_owned_before_dispatch.assert_called_once()
                    runtime.transport.prepare.assert_not_called();session.start.assert_not_called()
                    fake_unit.capture_owned_cgroup.assert_not_called();lease.finalize_owned_with_handle.assert_not_called()
                    self.assertNotIn('committed',events);continue
                self.assertEqual(code,result.return_code);self.assertIn('committed',events)
                self.assertIn('worker_bound',events);self.assertIn('parent_wait',events)
                self.assertGreaterEqual(lease.try_acquire_owned.call_count,2)
                session.start.assert_called_once_with();fake_unit.capture_owned_cgroup.assert_called_once()
                lease.release.assert_not_called();self.assertEqual(0,result.managed_admission['rank_reservation']['slots'])

    def resource_sample(self,*,memory=None,cpu_error=None,reused=False):
        class FakePath:
            def __init__(self,value):self.value=str(value)
            def __str__(self):return self.value
            def __truediv__(self,name):return FakePath(self.value+'/'+name)
            def __eq__(self,other):return str(self)==str(other)
            def resolve(self,strict=False):return self
            def stat(self):return SimpleNamespace(st_dev=30,st_ino=20 if self.value.endswith('/ns/mnt') else 10)
        mount='35 20 0:30 / /sys/fs/cgroup rw - cgroup2 cgroup rw'
        values={'/proc/456/cgroup':'0::/owned','/proc/self/mountinfo':mount,
            '/sys/fs/cgroup/owned/memory.max':str(memory or 2048*1024**2),'/sys/fs/cgroup/owned/memory.swap.max':'0'}
        def read(path):
            if str(path).endswith('/cpu.max'):raise cpu_error or FileNotFoundError('absent controller')
            return values[str(path)]
        value={'limits':{'memory_mb':2048},'allocation_affinity':[0],'allocation_guard':{'identity':{
            'device':30,'inode':10,'mount_namespace':20,'control_group':'/owned','manager':{'uid':1000},
            'mount':{'mount_id':35,'device':'0:30'}}}}
        with patch.object(native,'Path',FakePath),patch.object(native,'_managed_identity',return_value=self.worker),\
             patch.object(native.evidence,'identity',return_value={**self.worker,'start_ticks':21} if reused else self.worker),\
             patch.object(native.evidence,'read_bounded',side_effect=read),patch.object(native.evidence,'observe_limits',return_value={'state':'partial'}),\
             patch.object(native.os,'sched_getaffinity',return_value={0},create=True):
            return native.managed_resources(self.worker,value)

    def test_actual_aggregate_memory_swap_affinity_with_missing_cpuquota_stays_unknown(self):
        observed=self.resource_sample()
        self.assertEqual(2048*1024**2,observed['memory_max_bytes']);self.assertEqual(0,observed['memory_swap_max_bytes'])
        self.assertEqual([0],observed['affinity']);self.assertIsNone(observed['cpu_max'])
        self.assertEqual('unknown_request_only',observed['cpu_quota_state'])

    def test_requested_memory_is_not_enforced_and_unreadable_cpuquota_is_not_absent(self):
        for options in [{'memory':4096*1024**2},{'cpu_error':PermissionError('inaccessible')},{'reused':True}]:
            with self.subTest(options=options),self.assertRaises((ValueError,OSError)):self.resource_sample(**options)


class FixedTransportContracts(unittest.TestCase):
    def test_only_fixed_registry_assignment_is_escaped_and_extra_environment_rejects_start(self):
        self.assertEqual('PREPFOAM_JOB_DB=/trusted/a %/$x.db',transport._registry_assignment('/trusted/a %/$x.db'))
        self.assertEqual('"PREPFOAM_JOB_DB=/trusted/a %%/$x.db"',transport._argument(transport._registry_assignment('/trusted/a %/$x.db')))
        for path in ['/a/../other','relative','/bad\nname','/bad\\name']:
            with self.assertRaises(transport.TransportUnavailable):transport._registry_assignment(path)
        fixed=['PREPFOAM_JOB_DB=/trusted/ledger.db']
        for value in [[],['PREPFOAM_JOB_DB=/other.db'],fixed+['EXTRA=bad'],[True]]:
            session=transport._Session.__new__(transport._Session);session.start_attempts=0
            session.expected={'Environment':fixed};session.properties=Mock(return_value={'Environment':value})
            session.verify_file=Mock();session.unchanged=Mock();session.manager_call=Mock()
            with self.assertRaises(transport.TransportUnavailable):session.start()
            session.manager_call.assert_not_called();self.assertEqual(0,session.start_attempts)
    def test_live_frame_routes_controlgroup_to_service_and_pins_generation(self):
        session=transport._Session.__new__(transport._Session)
        session.dbus=SimpleNamespace(Boolean=bool);session.guard={'description':'owned'};session.invocation=None;session.main_pid=None
        session.unit='fixed.service';session.unit_path='/fixed';session.unchanged=Mock();session.manager_call=Mock(return_value='/fixed')
        expected={('Unit','Description'):'owned',('Unit','InvocationID'):[1]*16,('Unit','ActiveState'):'active',
            ('Unit','SubState'):'running',('Unit','ActiveEnterTimestampMonotonic'):100000000,
            ('Service','MainPID'):456,('Service','ControlGroup'):'/owned',('Service','Result'):'success',('Service','ExecMainStatus'):0}
        session.get=lambda path,interface,name:expected[(interface,name)]
        self.assertEqual('/owned',session.frame()['ControlGroup'])
        expected['Unit','InvocationID']=[2]*16
        with self.assertRaisesRegex(transport.TransportUnavailable,'Invocation changed'):session.frame()

    def test_execstart_and_affinity_normalizer_rejects_nested_bool(self):
        session=transport._Session.__new__(transport._Session);session.dbus=SimpleNamespace(Boolean=bool)
        session.argv=['/python','/fixed.py','job','token'];session.unit_path='/fixed'
        def raw(path,interface,key):
            if key=='CPUAffinity':return [1]
            if key=='ExecStart':return [[session.argv[0],session.argv,False,0,0,0,0,0,0,0]]
            return 'other'
        session.get=raw
        self.assertEqual([0],session.properties()['CPUAffinity']);self.assertEqual(session.argv,session.properties()['ExecStart'])
        session.get=lambda path,interface,key:[[session.argv[0],session.argv,False,0,0,0,0,True,0,0]] if key=='ExecStart' else raw(path,interface,key)
        with self.assertRaisesRegex(transport.TransportUnavailable,'ExecStart'):session.properties()

    def test_fixed_arguments_escape_specifiers_quotes_and_disable_environment_expansion(self):
        self.assertEqual('"/a/%%foo/$BAR\\\"x"',transport._argument('/a/%foo/$BAR"x'))
        self.assertEqual('/a/%%data/$HOME',transport._path('/a/%data/$HOME'))
        for path in ['/a\nExecStart=/bad','/a\\',' /a','relative']:
            with self.assertRaises(transport.TransportUnavailable):transport._path(path)

    def test_deep_types_do_not_accept_bool_as_limit(self):
        self.assertFalse(transport._equal(True,1));self.assertFalse(transport._equal([True],[1]))
        self.assertTrue(transport._equal([1,'x'],[1,'x']))

    def test_stop_is_single_attempt_even_ambiguous(self):
        session=transport._Session.__new__(transport._Session);session.start_attempts=1;session.stop_attempts=0
        session.invocation='a'*32;session.unit='fixed.service';session.frame=Mock(return_value={'InvocationID':'a'*32})
        session.manager_call=Mock(side_effect=TimeoutError('ambiguous'))
        with self.assertRaises(TimeoutError):session.stop()
        self.assertEqual('stop_already_requested',session.stop()['state']);self.assertEqual(1,session.manager_call.call_count)

    def test_bus_cleanup_error_is_explicit(self):
        session=transport._Session.__new__(transport._Session);session.referenced=False;session.bus=Mock()
        session.bus.close.side_effect=OSError('disconnect')
        result=session.close();self.assertEqual('unknown',result['state']);self.assertTrue(result['runtime_file_retained'])
        self.assertEqual(['bus_close:OSError'],result['errors'])


if __name__=='__main__':unittest.main()
