"""Pure managed allocator fixtures only: no real admission pool, service or worker process."""
from pathlib import Path
from contextlib import contextmanager
import copy,json,os,sys,tempfile,threading,types,unittest
from unittest.mock import patch
try:import fcntl
except ImportError:sys.modules.setdefault('fcntl',types.SimpleNamespace(LOCK_EX=2,LOCK_UN=8,flock=lambda *args:None))
from scripts import benchmark_rank_scheduler as scheduler
from scripts.compute_pool_policy import HostPolicy
from scripts.owned_unit import UnitProtocolError

class ManagedCanonicalContracts(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve();self.state_path=self.root/'state.json'
        self.policy=HostPolicy(3,'native-policy',1,'pserver',str(self.root),str(Path(scheduler.__file__).resolve()),
            'b'*32,4,2560,0,3*1024**3,600,590,5,5)
        self.initial=dict(schema_version=2,rank_limit=4,leases=[],requests=[],events=[],
            pool_identity=dict(schema_version=1,pool_id='b'*32,canonical_state_root=str(self.root),rank_limit=4),
            host_policy=dict(policy_id='native-policy',revision=1))
        self.state_path.write_text(json.dumps(self.initial))
        locks=threading.RLock();original=scheduler.locked_state
        @contextmanager
        def serial(*args,**kwargs):
            with locks:
                with original(*args,**kwargs) as value:yield value
        patches=[patch.dict(os.environ,{'PREPFOAM_RANK_STATE':str(self.root),'PREPFOAM_RANK_LIMIT':'4','PREPFOAM_PHYSICAL_CORES':'4'}),
            patch.object(scheduler,'locked_state',serial),patch.object(scheduler,'process_start_ticks',return_value=123),
            patch.object(scheduler,'process_alive',return_value=True),
            patch.object(scheduler,'request_owner_alive',return_value=True),
            patch.object(scheduler,'resource_guard',return_value=dict(available_memory_bytes=32*1024**3)),
            patch.object(scheduler,'external_mpi_processes',return_value=[])]
        if os.name == 'nt':patches.append(patch.object(scheduler,'sync_state_directory'))
        for item in patches:item.start();self.addCleanup(item.stop)
    def read(self):return json.loads(self.state_path.read_bytes())
    def request(self,label='one',ranks=1,memory=2048,wait=120):
        lease=scheduler.RankLease(ranks,label,self.root,wait_seconds=wait);token=__import__('uuid').uuid4().hex
        budget=dict(queue_seconds=wait,controller_seconds=8,bootstrap_seconds=10,compute_seconds=120,cleanup_seconds=10)
        lease.submit_owned(self.policy,token,__import__('uuid').uuid4().hex,__import__('uuid').uuid4().hex,
            memory_mib=memory,budget=budget,log=self.root/'log')
        return lease,token

    def test_actual_queued_record_has_no_lease_or_unit_then_atomic_lease_intent(self):
        lease,token=self.request();queued=self.read();self.assertEqual(queued['leases'],[])
        self.assertEqual(queued['requests'][0]['state'],'queued');self.assertFalse(queued['requests'][0]['dispatch_started'])
        result=lease.try_acquire_owned(self.policy,token);self.assertEqual(result['state'],'leased')
        stored=self.read();self.assertEqual(stored['leases'][0]['process_guard']['stage'],'intent')
        self.assertTrue(stored['leases'][0]['held_release_required']);self.assertTrue(stored['requests'][0]['held_release_required'])

    def test_capacity_contention_is_real_queued_then_acquire_after_other_lease_left(self):
        first,one=self.request('first',4);first.try_acquire_owned(self.policy,one)
        second,two=self.request('second');self.assertEqual(second.try_acquire_owned(self.policy,two)['state'],'queued')
        self.assertEqual(self.read()['requests'][1]['reason'],'rank_capacity_occupied')
        first.abandon_owned_before_dispatch(self.policy,one)
        self.assertEqual(second.try_acquire_owned(self.policy,two)['state'],'leased')

    def test_queued_cancel_never_reserves_or_dispatches_and_cannot_revive(self):
        lease,token=self.request();result=lease.cancel_owned_request(self.policy,token)
        self.assertEqual(result['state'],'cancelled');self.assertEqual(self.read()['leases'],[])
        self.assertEqual(lease.try_acquire_owned(self.policy,token)['state'],'cancelled')
        before=self.state_path.read_bytes()
        with self.assertRaises(UnitProtocolError):lease.observe(state='running')
        self.assertEqual(before,self.state_path.read_bytes())

    def test_cancel_acquire_race_has_one_linearized_winner_no_dispatch(self):
        for index in range(6):
            lease,token=self.request('race'+str(index));barrier=threading.Barrier(2);results=[]
            def acquire():barrier.wait();results.append(lease.try_acquire_owned(self.policy,token)['state'])
            def cancel():barrier.wait();lease.cancel_owned_request(self.policy,token)
            threads=[threading.Thread(target=acquire),threading.Thread(target=cancel)]
            for thread in threads:thread.start()
            for thread in threads:thread.join(2);self.assertFalse(thread.is_alive())
            rows=[row for row in self.read()['leases'] if row['lease_id']==lease.lease_id]
            if rows:lease.abandon_owned_before_dispatch(self.policy,token)
            request=next(row for row in self.read()['requests'] if row['request_id']==lease.lease_id)
            self.assertFalse(request['dispatch_started']);self.assertIn(request['state'],{'cancelled','failed'})

    def test_cancel_after_lease_stays_held_and_dispatch_is_fenced(self):
        lease,token=self.request();lease.try_acquire_owned(self.policy,token);lease.cancel_owned_request(self.policy,token)
        self.assertEqual(len(self.read()['leases']),1)
        before=self.state_path.read_bytes()
        with self.assertRaises(UnitProtocolError):lease.begin_owned_dispatch(self.policy,token)
        self.assertEqual(before,self.state_path.read_bytes())
        result=lease.abandon_owned_before_dispatch(self.policy,token);self.assertEqual(result['terminal_receipt']['kind'],'managed_owner_no_dispatch')

    def test_ambiguous_dispatch_cannot_use_no_dispatch_release(self):
        lease,token=self.request();lease.try_acquire_owned(self.policy,token);lease.begin_owned_dispatch(self.policy,token)
        before=self.state_path.read_bytes()
        with self.assertRaises(UnitProtocolError):lease.abandon_owned_before_dispatch(self.policy,token)
        with self.assertRaises(UnitProtocolError):lease.release()
        self.assertEqual(before,self.state_path.read_bytes());self.assertEqual(len(self.read()['leases']),1)

    def test_dead_owner_even_named_empty_never_auto_releases_strict_guard(self):
        lease,token=self.request();lease.try_acquire_owned(self.policy,token)
        with patch.object(scheduler,'request_owner_alive',return_value=False),patch.object(scheduler,'guard_observation',return_value=dict(state='gone')) as observe:
            with scheduler.locked_state():pass
        observe.assert_not_called();stored=self.read();self.assertEqual(len(stored['leases']),1)
        self.assertEqual(stored['requests'][0]['state'],'monitor_ended');self.assertIsNone(stored['requests'][0]['finished_at'])

    def test_strict_request_identity_and_marker_are_not_generic_mutable(self):
        lease,token=self.request();lease.try_acquire_owned(self.policy,token);before=self.state_path.read_bytes()
        for values in ({'held_release_required':None},{'admission_token':'wrong'},{'state':'finished','exit_code':0}):
            with self.subTest(values=values),self.assertRaises(UnitProtocolError):lease.observe(**values)
        self.assertEqual(before,self.state_path.read_bytes())

    def test_exact_policy_path_and_owner_epoch_mismatch_reject_without_write(self):
        lease,token=self.request();before=self.state_path.read_bytes()
        with patch.object(scheduler,'process_start_ticks',return_value=999):
            with self.assertRaises(UnitProtocolError):lease.try_acquire_owned(self.policy,token)
        wrong=copy.copy(self.policy);object.__setattr__(wrong,'canonical_scheduler_path',str(self.root/'candidate.py'))
        with self.assertRaises(UnitProtocolError):lease.try_acquire_owned(wrong,token)
        self.assertEqual(before,self.state_path.read_bytes())

    def test_resource_unavailable_is_not_queued_or_fake_running(self):
        lease,token=self.request()
        with patch.object(scheduler,'resource_guard',side_effect=RuntimeError('low memory')):
            result=lease.try_acquire_owned(self.policy,token)
        self.assertEqual(result['state'],'resource_unavailable');self.assertEqual(self.read()['leases'],[])

    def test_legacy_workload_unknown_caps_and_reserved_headroom_are_real_wait_reasons(self):
        lease,token=self.request()
        with scheduler.locked_state() as (_,state):state['leases']=[dict(lease_id='legacy',owner_pid=os.getpid(),ranks=1,label='old',workdir=str(self.root))]
        self.assertEqual(lease.try_acquire_owned(self.policy,token)['request']['reason'],'active_workload_aggregate_limits_unknown')
        with scheduler.locked_state() as (_,state):state['leases']=[]
        first,other=self.request('known');first.try_acquire_owned(self.policy,other)
        with patch.object(scheduler,'resource_guard',return_value=dict(available_memory_bytes=5*1024**3)):
            self.assertEqual(lease.try_acquire_owned(self.policy,token)['request']['reason'],'reserved_memory_headroom_occupied')

    def test_default4096_rejected_not_clamped_and_duplicate_dispatch_refused(self):
        before=self.state_path.read_bytes()
        with self.assertRaises(UnitProtocolError):self.request(memory=4096)
        self.assertEqual(before,self.state_path.read_bytes())
        lease,token=self.request();lease.try_acquire_owned(self.policy,token);lease.begin_owned_dispatch(self.policy,token)
        before=self.state_path.read_bytes()
        with self.assertRaises(UnitProtocolError):lease.begin_owned_dispatch(self.policy,token)
        self.assertEqual(before,self.state_path.read_bytes())

    def test_same_id_token_resubmit_compares_all_fixed_bounds_without_resetting_queue_deadline(self):
        lease,token=self.request();request=self.read()['requests'][0];intent=request['intent']
        budget={key:request['budget'][key] for key in ('queue_seconds','controller_seconds','bootstrap_seconds','compute_seconds','cleanup_seconds')}
        kwargs=dict(memory_mib=2048,budget=budget,log=self.root/'log')
        before=self.state_path.read_bytes();deadline=request['queue_deadline_monotonic']
        lease.submit_owned(self.policy,token,intent['allocation_id'],intent['job_id'],**kwargs)
        self.assertEqual(before,self.state_path.read_bytes());self.assertEqual(deadline,self.read()['requests'][0]['queue_deadline_monotonic'])
        for changes in (dict(budget={**budget,'compute_seconds':300}),dict(log=self.root/'other.log'),dict(memory_mib=2560)):
            with self.subTest(changes=changes),self.assertRaises(UnitProtocolError):
                lease.submit_owned(self.policy,token,intent['allocation_id'],intent['job_id'],**{**kwargs,**changes})
            self.assertEqual(before,self.state_path.read_bytes())
        lease.wait_seconds=119
        with self.assertRaises(UnitProtocolError):
            lease.submit_owned(self.policy,token,intent['allocation_id'],intent['job_id'],**{**kwargs,'budget':{**budget,'queue_seconds':119}})
        self.assertEqual(before,self.state_path.read_bytes())

    def test_existing_lease_pairing_corruption_is_rejected_by_acquire_dispatch_and_abandon(self):
        lease,token=self.request();lease.try_acquire_owned(self.policy,token);initial=self.read()
        for key,value in [('owner_pid',99),('owner_start_ticks',999),('ranks',True),('workdir','/other'),
                          ('label','hijack'),('memory_mib',512),('held_release_required',False)]:
            for action in (lease.try_acquire_owned,lease.begin_owned_dispatch,lease.abandon_owned_before_dispatch):
                changed=copy.deepcopy(initial);changed['leases'][0][key]=value;self.state_path.write_text(json.dumps(changed));before=self.state_path.read_bytes()
                with self.subTest(key=key,action=action.__name__),self.assertRaises(UnitProtocolError):action(self.policy,token)
                self.assertEqual(before,self.state_path.read_bytes())
        for key,value in [('allocation_id','f'*32),('job_id','e'*32),('completion_mode','generic'),('ranks',2)]:
            changed=copy.deepcopy(initial);changed['leases'][0]['process_guard'][key]=value;self.state_path.write_text(json.dumps(changed));before=self.state_path.read_bytes()
            with self.subTest(guard=key),self.assertRaises(UnitProtocolError):lease.try_acquire_owned(self.policy,token)
            self.assertEqual(before,self.state_path.read_bytes())

    def test_queued_owner_exit_does_not_claim_a_captured_handle_or_release_any_lease(self):
        lease,token=self.request()
        with patch.object(scheduler,'request_owner_alive',return_value=False):
            with scheduler.locked_state():pass
        request=self.read()['requests'][0];self.assertEqual(request['state'],'owner_exited')
        self.assertNotIn('handle',request['reason'].lower());self.assertEqual(self.read()['leases'],[])

if __name__=='__main__':unittest.main(verbosity=2)
