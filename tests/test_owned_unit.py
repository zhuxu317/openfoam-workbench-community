"""Portable owned-unit contracts. No real service, process, D-Bus, flock or CFD calls."""
import copy
import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts import owned_unit as unit
from scripts.compute_pool_policy import ExecutionBudget
from scripts.managed_service_protocol import ControllerProtocol, service_properties

ROOT=Path(__file__).parents[1]
spec=importlib.util.spec_from_file_location('owned_unit_scheduler_contract',ROOT/'scripts/benchmark_rank_scheduler.py')
scheduler=importlib.util.module_from_spec(spec)
with patch.dict(sys.modules,{'fcntl':SimpleNamespace(LOCK_EX=1,LOCK_UN=2,flock=lambda *_:None)}):spec.loader.exec_module(scheduler)


def policy(root):
    return SimpleNamespace(canonical_state_root=str(root.resolve()),canonical_scheduler_path=str(ROOT/'scripts/benchmark_rank_scheduler.py'),
        pool_id='b'*32,policy_id='host-policy',revision=1,host_id='fixture',rank_limit=4)


def facts(guard,empty=False):
    manager=dict(boot_id='11111111-1111-1111-1111-111111111111',uid=1000,bus_id='b'*32,owner=':1.9')
    group=f"/user.slice/user-1000.slice/user@1000.service/app.slice/{guard['unit_name']}"
    controller=dict(pid=90,start_ticks=100,uid=1000,control_group=group,state='S')
    observer=dict(pid=80,start_ticks=99,uid=1000,control_group='/user.slice/user-1000.slice/session-7.scope',state='S')
    record=dict(name=guard['unit_name'],description=guard['description'],invocation_id='c'*32,
        control_group=group,main_pid=0 if empty else 90,remain_after_exit=True,collect_mode='inactive',
        restart='no',active_state='active',sub_state='exited' if empty else 'running',result='success',exec_main_status=0)
    cg=dict(device=1,inode=11,populated=0 if empty else 1,resolved_cgroup='/sys/fs/cgroup'+group,
        mount=dict(mount_id=36,device='0:1',root='/',mount_point='/sys/fs/cgroup',fs_type='cgroup2'),mount_namespace=123)
    return dict(manager_before=copy.deepcopy(manager),manager_after=copy.deepcopy(manager),
        unit_before=copy.deepcopy(record),unit_after=copy.deepcopy(record),
        cgroup_before=copy.deepcopy(cg),cgroup_after=copy.deepcopy(cg),controller=None if empty else controller,
        observer_before=copy.deepcopy(observer),observer_after=copy.deepcopy(observer),worker=None)


class Reader:
    def __init__(self,value):self.value=value;self.calls=0
    def capture(self,_):
        self.calls+=1
        if isinstance(self.value,Exception):raise self.value
        return copy.deepcopy(self.value)


def parent(guard,code=0):
    return dict(kind='supervisor_parent_wait',observer=copy.deepcopy(guard['identity']['controller']),
        worker=copy.deepcopy(guard.get('owned_worker') or dict(pid=91,start_ticks=101,uid=1000)),
        os_exit_code_known=True,exit_code=code)


class OwnedUnitObservationTests(unittest.TestCase):
    def setUp(self):
        self.intent=unit.intent(policy(Path('/fixture')),'a'*32,'d'*32,1)
        self.full=unit.bind_identity(self.intent,facts(self.intent))
        self.full['owned_worker']=dict(pid=91,start_ticks=101,uid=1000)

    def test_intent_or_broken_identity_is_unknown_without_querying_unit_name(self):
        for guard in (None,{},self.intent,{**self.full,'identity':None},{**self.full,'schema_version':2},
                      {**self.full,'version':True},{**self.full,'binding':None}):
            reader=Reader(AssertionError('must not query'))
            self.assertEqual(unit.observe(guard,reader)['state'],'unknown');self.assertEqual(reader.calls,0)

    def test_binding_requires_stable_controller_uid_mainpid_and_retention(self):
        for key,value in [('main_pid',99),('description','wrong'),('remain_after_exit',False),('collect_mode','inactive-or-failed'),('restart','always')]:
            record=facts(self.intent)
            for name in ('unit_before','unit_after'):record[name][key]=value
            with self.subTest(key=key),self.assertRaises(unit.UnitProtocolError):unit.bind_identity(self.intent,record)

    def test_mainpid_exit_with_populated_descendants_keeps_reservation(self):
        record=facts(self.full);record['controller']=None
        for name in ('unit_before','unit_after'):record[name].update(main_pid=0,sub_state='exited')
        observed=unit.observe(self.full,Reader(record))
        self.assertEqual(observed['state'],'live');self.assertTrue(observed['safe_to_signal'])

    def test_stable_empty_proof_has_outside_uid_manager_identity_not_exit_code(self):
        observed=unit.observe(self.full,Reader(facts(self.full,True)))
        self.assertEqual(observed['state'],'gone')
        proof=observed['empty_proof'];self.assertEqual(proof['observed_by']['uid'],1000)
        self.assertEqual(proof['identity']['manager']['owner'],':1.9')
        self.assertEqual(proof['controller_exit_observation'],'pid_absent')
        terminal=unit.terminal(self.full,{},observed)
        self.assertEqual(terminal['state'],'failed');self.assertIsNone(terminal['exit_code'])
        self.assertIsInstance(terminal['finished_at'],str);self.assertIn('+00:00',terminal['finished_at'])
        self.assertFalse(terminal['terminal_receipt']['os_exit_code_known'])

    def test_manager_restart_bus_restart_boot_and_uid_change_are_unknown(self):
        for key,value in [('owner',':1.10'),('bus_id','e'*32),('boot_id','22222222-2222-2222-2222-222222222222'),('uid',1001)]:
            record=facts(self.full,True)
            for name in ('manager_before','manager_after'):record[name][key]=value
            with self.subTest(key=key):self.assertEqual(unit.observe(self.full,Reader(record))['state'],'unknown')

    def test_invocation_or_cgroup_inode_reuse_never_looks_empty(self):
        for key,value in [('invocation_id','f'*32),('control_group',self.full['identity']['control_group']+'-reused')]:
            record=facts(self.full,True)
            for name in ('unit_before','unit_after'):record[name][key]=value
            self.assertEqual(unit.observe(self.full,Reader(record))['state'],'unknown')
        record=facts(self.full,True)
        for name in ('cgroup_before','cgroup_after'):record[name]['inode']=12
        self.assertEqual(unit.observe(self.full,Reader(record))['state'],'unknown')

    def test_missing_gc_cgroup_or_unreadable_manager_is_unknown(self):
        for error in (FileNotFoundError('unit GC'),PermissionError('manager'),ValueError('cgroup missing')):
            result=unit.observe(self.full,Reader(error));self.assertEqual(result['state'],'unknown');self.assertFalse(result['safe_to_signal'])

    def test_controller_pid_reuse_even_zombie_is_unknown(self):
        record=facts(self.full,True)
        record['controller']=dict(pid=90,start_ticks=999,uid=1000,state='Z',control_group=self.full['identity']['control_group'])
        self.assertEqual(unit.observe(self.full,Reader(record))['state'],'unknown')

    def test_stable_controller_zombie_is_exit_observation_without_wait_code(self):
        record=facts(self.full,True)
        record['controller']=dict(pid=90,start_ticks=100,uid=1000,state='Z',control_group=self.full['identity']['control_group'])
        observed=unit.observe(self.full,Reader(record))
        self.assertEqual(observed['state'],'gone');self.assertEqual(observed['empty_proof']['controller_exit_observation'],'same_identity_zombie')
        self.assertIsNone(unit.terminal(self.full,{},observed)['exit_code'])

    def test_cached_empty_does_not_survive_a_fresh_failed_observation(self):
        reader=Reader(facts(self.full,True));self.assertEqual(unit.observe(self.full,reader)['state'],'gone')
        reader.value=PermissionError('fresh read denied')
        self.assertEqual(unit.observe(self.full,reader)['state'],'unknown');self.assertEqual(reader.calls,2)

    def test_inside_observer_or_changing_observer_is_not_an_empty_proof(self):
        record=facts(self.full,True)
        for name in ('observer_before','observer_after'):record[name]['control_group']=self.full['identity']['control_group']
        self.assertEqual(unit.observe(self.full,Reader(record))['state'],'unknown')
        record=facts(self.full,True);record['observer_after']['start_ticks']=1
        self.assertEqual(unit.observe(self.full,Reader(record))['state'],'unknown')

    def test_worker_escape_or_reuse_keeps_unknown_even_empty_cgroup(self):
        guard={**self.full,'owned_worker':dict(pid=91,start_ticks=101,uid=1000)}
        for changes in ({'control_group':'/escaped'},{'start_ticks':999}):
            record=facts(guard,True);record['worker']={**guard['owned_worker'],'state':'S',
                'control_group':guard['identity']['control_group'],**changes}
            self.assertEqual(unit.observe(guard,Reader(record))['state'],'unknown')

    def test_parent_wait7_is_separate_from_service_success0(self):
        observed=unit.observe(self.full,Reader(facts(self.full,True)))
        terminal=unit.terminal(self.full,{'parent_wait_receipt':parent(self.full,7)},observed)
        self.assertEqual(terminal['exit_code'],7);self.assertEqual(terminal['state'],'failed')
        self.assertEqual(terminal['terminal_receipt']['controller_exit_status'],0)
        self.assertEqual(terminal['terminal_receipt']['unit_result'],'success')

    def test_unit_oom_and_cancel_preserve_actual_parent_zero(self):
        record=facts(self.full,True)
        for name in ('unit_before','unit_after'):record[name]['result']='oom-kill'
        observed=unit.observe(self.full,Reader(record))
        result=unit.terminal(self.full,{'parent_wait_receipt':parent(self.full)},observed)
        self.assertEqual((result['state'],result['exit_code']),('failed',0))
        result=unit.terminal(self.full,{'parent_wait_receipt':parent(self.full),'stop_reason':'cancelled'},observed)
        self.assertEqual(result['reason'],'cancelled');self.assertEqual(result['exit_code'],0)

    def test_mismatched_parent_observer_and_unknown_os_code_are_not_parent_wait(self):
        for changes in ({'observer':dict(pid=99,start_ticks=100,uid=1000)}, {'exit_code':True},{'os_exit_code_known':False}):
            with self.assertRaises(unit.UnitProtocolError):unit.validate_parent_wait(self.full,{**parent(self.full),**changes})
        unbound=dict(self.full);unbound.pop('owned_worker')
        with self.assertRaises(unit.UnitProtocolError):unit.validate_parent_wait(unbound,parent(unbound))

    def test_only_unescaped_real_unified_cgroup2_root_mapping_is_supported(self):
        target='/sys/fs/cgroup/user.slice/example.service'
        valid='36 25 0:1 / /sys/fs/cgroup rw - cgroup2 cgroup rw\n'
        self.assertEqual(unit._cgroup_mapping(valid,target)['root'],'/')
        for text in (valid.replace('0:1 / ','0:1 /nested '),valid.replace('cgroup2','tmpfs'),
                     valid.replace('/sys/fs/cgroup','/sys/fs/cgroup\\040other'),
                     valid+'37 36 0:2 / /sys/fs/cgroup/user.slice rw - tmpfs none rw\n'):
            with self.subTest(text=text),self.assertRaises(ValueError):unit._cgroup_mapping(text,target)
        with patch.object(unit,'Path') as path:
            path.return_value.__truediv__.return_value.resolve.return_value=unit.PurePosixPath('/outside')
            with self.assertRaisesRegex(ValueError,'realpath mismatch'):
                unit.ReadOnlySystemd()._cgroup(facts(self.full)['unit_before'])

    def test_changed_empty_proof_cannot_finalize_other_allocation(self):
        observed=unit.observe(self.full,Reader(facts(self.full,True)));observed['empty_proof']['identity']['inode']=999
        with self.assertRaises(unit.UnitProtocolError):unit.terminal(self.full,{},observed)

    def test_reader_property_parser_is_typed_and_does_not_confuse_variant_array(self):
        reader=unit.ReadOnlySystemd()
        with patch.object(reader,'_call',return_value=['v','ay','16',*['1']*16]):
            self.assertEqual(reader._property(':1.9','/path','Unit','InvocationID'),'01'*16)
        with patch.object(reader,'_call',return_value=['v','b','true']):
            self.assertTrue(reader._property(':1.9','/path','Service','RemainAfterExit'))
        with patch.object(reader,'_call',return_value=['v','ay','0']):
            with self.assertRaises(ValueError):reader._property(':1.9','/path','Unit','InvocationID')

    def test_transport_call_is_bounded_read_only_and_no_public_unit_selector(self):
        with patch.object(unit.subprocess,'run',return_value=SimpleNamespace(stdout='s ":1.9"')) as run:
            reader=unit.ReadOnlySystemd();reader._call('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','GetNameOwner','s','org.freedesktop.systemd1')
            with self.assertRaises(unit.UnitProtocolError):
                reader._call(':1.9','/org/freedesktop/systemd1','org.freedesktop.systemd1.Manager','StartTransientUnit')
        command=run.call_args.args[0];self.assertEqual(command[0],'busctl');self.assertIn('--timeout=250ms',command)
        self.assertLessEqual(run.call_args.kwargs['timeout'],.35)


class ServiceProtocolTests(unittest.TestCase):
    def setUp(self):
        self.intent=unit.intent(policy(Path('/fixture')),'a'*32,'d'*32,1)
        self.full=unit.bind_identity(self.intent,facts(self.intent))
        self.budget=ExecutionBudget(280,2,3,300,5,5,5)
        self.protocol=ControllerProtocol(self.intent,self.budget,accepted_at=0,admitted_at=280,memory_mib=2560,ranks=1)

    def ready(self):
        self.protocol.bound(self.full,unit_active_at=282,observed_at=282)
        worker=dict(pid=91,start_ticks=101,uid=1000,control_group=self.full['identity']['control_group'])
        self.protocol.ready(worker,dict(identity_validated=True,memory_max_bytes=2684354560,swap_max_bytes=0,affinity=[0]),observed_at=285)

    def test_retention_properties_are_planned_not_actual_enforcement(self):
        props=service_properties(self.intent,self.budget,2560)
        self.assertTrue(props['RemainAfterExit']);self.assertEqual(props['CollectMode'],'inactive');self.assertEqual(props['Restart'],'no')
        self.assertNotIn('ExecStart',props);self.assertNotIn('Environment',props)
        with self.assertRaises(unit.UnitProtocolError):service_properties(self.intent,self.budget,4096)

    def test_phase_getters_use_only_recorded_actual_events(self):
        self.assertEqual(self.protocol.deadline(),282)
        self.protocol.bound(self.full,unit_active_at=282,observed_at=282);self.assertEqual(self.protocol.deadline(),285)
        worker=dict(pid=91,start_ticks=101,uid=1000,control_group=self.full['identity']['control_group'])
        self.protocol.ready(worker,dict(identity_validated=True,memory_max_bytes=2684354560,swap_max_bytes=0,affinity=[0]),observed_at=285)
        self.assertEqual(self.protocol.deadline(),585)

    def test_late_ready_and_duplicate_binding_cannot_revive_stopped_controller(self):
        self.protocol.stop('cancelled',observed_at=281)
        with self.assertRaises(unit.UnitProtocolError):self.protocol.bound(self.full,unit_active_at=282,observed_at=282)
        self.assertEqual(self.protocol.stop_reason,'cancelled')

    def test_handoff_parent_zero_after_cancel_never_claims_own_unit_empty(self):
        self.ready();self.protocol.stop('cancelled',observed_at=286);self.protocol.parent_wait(parent(self.full))
        handoff=self.protocol.handoff();self.assertFalse(handoff['unit_empty_proven'])
        self.assertEqual(handoff['parent_wait_receipt']['exit_code'],0);self.assertEqual(handoff['stop_reason'],'cancelled')
        with self.assertRaises(unit.UnitProtocolError):self.protocol.parent_wait(parent(self.full,7))

    def test_expired_compute_does_not_prevent_cleanup_event(self):
        self.ready();self.protocol.stop('wall_timeout',observed_at=586)
        self.assertEqual(self.protocol.deadline(),591)

    def test_stop_rejects_nonfinite_bool_and_earlier_events_but_allows_overrun(self):
        self.ready()
        for value in (float('nan'),float('inf'),True,284):
            with self.subTest(value=value),self.assertRaises(unit.UnitProtocolError):
                self.protocol.stop('wall_timeout',observed_at=value)
        self.protocol.stop('wall_timeout',observed_at=1000);self.assertEqual(self.protocol.deadline(),1005)


class OwnedUnitLeaseTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve();self.policy=policy(self.root)
        self.state=self.root/'state.json'
        self.state.write_text(json.dumps(dict(schema_version=2,rank_limit=4,leases=[],requests=[],events=[],
            pool_identity=dict(schema_version=1,pool_id='b'*32,canonical_state_root=str(self.root),rank_limit=4),
            host_policy=dict(policy_id='host-policy',revision=1))))
        patches=[patch.dict(os.environ,{'PREPFOAM_RANK_STATE':str(self.root),'PREPFOAM_RANK_LIMIT':'4','PREPFOAM_PHYSICAL_CORES':'4'}),
            patch.object(scheduler,'resource_guard',return_value={}),patch.object(scheduler,'external_mpi_processes',return_value=[]),
            patch.object(scheduler,'request_owner_alive',return_value=True),patch.object(scheduler,'process_start_ticks',return_value=123),
            patch.object(scheduler,'process_alive',return_value=True)]
        for item in patches:item.start();self.addCleanup(item.stop)
        sync_patch=patch.object(scheduler,'sync_state_directory');self.sync=sync_patch.start();self.addCleanup(sync_patch.stop)
        self.lease=scheduler.RankLease(1,'owned-unit-fixture',self.root).acquire()
        self.intent=self.lease.bind_owned_unit_intent(self.policy,'a'*32,'d'*32)
        self.record=facts(self.intent)
        capture_patch=patch.object(unit.ReadOnlySystemd,'capture',side_effect=lambda *_:copy.deepcopy(self.record))
        self.capture=capture_patch.start();self.addCleanup(capture_patch.stop)

    def full(self):
        self.guard=self.lease.bind_owned_unit_identity(self.intent,dict(pid=90,start_ticks=100,uid=1000))
        return self.guard

    def worker(self):
        guard=self.full();self.record['worker']=dict(pid=91,start_ticks=101,uid=1000,state='S',control_group=guard['identity']['control_group'])
        self.lease.bind_owned_worker(self.record['worker']);self.guard=self.read()['leases'][0]['process_guard']
        return self.guard

    def empty(self):self.record=facts(self.intent,True)
    def read(self):return json.loads(self.state.read_bytes())

    def test_durable_intent_retains_slot_and_never_queries_name_without_identity(self):
        self.assertTrue(self.sync.called)
        self.assertFalse(self.lease.release());self.capture.assert_not_called()
        with patch.object(scheduler,'request_owner_alive',return_value=False):
            with scheduler.locked_state() as (_,state):self.assertEqual(len(state['leases']),1)

    def test_default_or_other_pool_cannot_bind_managed_guard(self):
        second=scheduler.RankLease(1,'other',self.root).acquire();wrong=policy(self.root/'other')
        with self.assertRaises(unit.UnitProtocolError):second.bind_owned_unit_intent(wrong,'e'*32,'f'*32)
        self.assertNotIn('process_guard',next(row for row in self.read()['leases'] if row['lease_id']==second.lease_id))

    def test_generic_guard_clear_or_terminal_observe_cannot_bypass_owned_unit(self):
        with self.assertRaises(unit.UnitProtocolError):self.lease.bind_process_guard(None)
        with self.assertRaises(unit.UnitProtocolError):self.lease.observe(state='finished',exit_code=0)
        with self.assertRaises(unit.UnitProtocolError):self.lease.observe(parent_wait_receipt={'fake':'wait0'})
        self.lease.request_owned_stop('cancelled')
        with self.assertRaises(unit.UnitProtocolError):self.lease.observe(state='running')
        self.assertEqual(len(self.read()['leases']),1)

    def test_managed_terminal_cannot_be_revived_after_real_release(self):
        guard=self.worker();self.lease.record_owned_parent_wait(parent(guard,7));self.empty()
        self.assertTrue(self.lease.release());before=self.state.read_bytes()
        self.assertEqual(self.read()['leases'],[])
        self.assertEqual(self.read()['requests'][0]['exit_code'],7)
        for values in ({'state':'running'},{'state':'finished','exit_code':0},{'reason':'replace actual result'}):
            with self.subTest(values=values),self.assertRaises(unit.UnitProtocolError):self.lease.observe(**values)
            self.assertEqual(before,self.state.read_bytes())

    def test_live_observe_cannot_clear_marker_or_reassign_then_revive_after_release(self):
        guard=self.worker();before=self.state.read_bytes()
        for key in ('managed_allocation','request_id','lease_id','owner_pid','owner_start_ticks','ranks',
                    'workdir','label','submitted_at','acquired_at','wait_seconds','rank_reservation',
                    'allocation_id','job_id','binding','policy_id','policy_revision'):
            with self.subTest(key=key),self.assertRaises(unit.UnitProtocolError):self.lease.observe(**{key:None})
            self.assertEqual(before,self.state.read_bytes())
        marker=copy.deepcopy(self.read()['requests'][0]['managed_allocation'])
        self.lease.record_owned_parent_wait(parent(guard,7));self.empty()
        self.assertTrue(self.lease.release());terminal=self.state.read_bytes()
        self.assertEqual(self.read()['requests'][0]['managed_allocation'],marker)
        self.assertEqual(self.read()['requests'][0]['exit_code'],7)
        with self.assertRaises(unit.UnitProtocolError):self.lease.observe(state='running',exit_code=0)
        self.assertEqual(terminal,self.state.read_bytes())

    def test_semantically_broken_existing_pool_is_not_cleaned_or_rewritten(self):
        initial=self.read();cases=[]
        for key in ('schema_version','leases','events','requests'):
            state=copy.deepcopy(initial);state.pop(key);cases.append(state)
        for key,value in [('schema_version',True),('schema_version',3),('leases',None),('events',{}),('requests',None)]:
            cases.append({**copy.deepcopy(initial),key:value})
        for state in cases:
            before=(json.dumps(state)+'\n').encode();self.state.write_bytes(before)
            with self.subTest(state=state),self.assertRaises(scheduler.PoolIdentityError):
                with scheduler.locked_state():self.fail('corrupt pool yielded')
            self.assertEqual(before,self.state.read_bytes())

    def test_main_exit_with_live_descendants_keeps_slot_after_parent_wait(self):
        guard=self.worker();self.lease.record_owned_parent_wait(parent(guard,7))
        self.record['controller']=None;self.record['worker']=None
        for name in ('unit_before','unit_after'):self.record[name].update(main_pid=0,sub_state='exited')
        self.assertFalse(self.lease.release());self.assertEqual(len(self.read()['leases']),1)
        self.empty();self.assertTrue(self.lease.release());request=self.read()['requests'][0]
        self.assertEqual(request['exit_code'],7);self.assertEqual(request['state'],'failed')

    def test_release_before_parent_handoff_preserves_late_actual_zero_and_cancel(self):
        guard=self.worker();self.empty();self.assertFalse(self.lease.release())
        self.lease.request_owned_stop('cancelled');self.lease.record_owned_parent_wait(parent(guard))
        self.assertTrue(self.lease.release());request=self.read()['requests'][0]
        self.assertEqual((request['state'],request['exit_code'],request['reason']),('failed',0,'cancelled'))

    def test_owner_loss_reconciles_only_fresh_empty_and_unknown_code_stays_unknown(self):
        self.full();self.empty()
        with patch.object(scheduler,'request_owner_alive',return_value=False):
            with scheduler.locked_state() as (_,state):self.assertEqual(state['leases'],[])
        request=self.read()['requests'][0];self.assertEqual(request['state'],'failed');self.assertIsNone(request['exit_code'])

    def test_unreadable_manager_after_cached_empty_does_not_free_slot(self):
        self.full();self.empty();self.assertFalse(self.lease.release())
        self.capture.side_effect=PermissionError('fresh manager unreadable')
        with patch.object(scheduler,'request_owner_alive',return_value=False):
            with scheduler.locked_state() as (_,state):self.assertEqual(len(state['leases']),1)
        self.assertEqual(self.read()['requests'][0]['process_state'],'unknown')

    def test_explicit_monitor_failure_can_finish_empty_without_fabricating_wait(self):
        self.full();self.empty();self.assertTrue(self.lease.release('failed'))
        request=self.read()['requests'][0];self.assertIsNone(request['exit_code']);self.assertEqual(request['state'],'failed')

    def test_broken_or_unsupported_guards_never_expire_as_plain_dead_owner(self):
        for guard in (None,{},[],{'kind':'unsupported','start_ticks':1}):
            state=self.read();state['leases'][0]['process_guard']=guard;self.state.write_text(json.dumps(state))
            with patch.object(scheduler,'request_owner_alive',return_value=False):
                with scheduler.locked_state() as (_,current):self.assertEqual(len(current['leases']),1)
            self.assertFalse(self.lease.release())

    def test_group_guard_dispatch_preserves_existing_behavior(self):
        with patch.object(scheduler,'process_group_observation',return_value={'state':'live','members':[]}) as observed:
            value=scheduler.guard_observation(dict(kind='owned_group',pid=1,start_ticks=1),self.read())
        observed.assert_called_once();self.assertEqual(value['state'],'live')

    def test_durability_failure_produces_no_intent_ack(self):
        second=scheduler.RankLease(1,'sync-failure',self.root).acquire()
        self.sync.side_effect=OSError('directory fsync failed')
        with self.assertRaises(OSError):second.bind_owned_unit_intent(self.policy,'e'*32,'f'*32)

    def test_cached_get_counts_broken_reservation_and_never_reconciles(self):
        spec=importlib.util.spec_from_file_location('owned_unit_queue_projection',ROOT/'backend/core/compute_queue.py')
        projection=importlib.util.module_from_spec(spec);spec.loader.exec_module(projection)
        state=self.read();state['leases'][0]['process_guard']=None;state['leases'][0]['owner_pid']=9999999
        self.state.write_text(json.dumps(state));before=self.state.read_bytes()
        with patch.object(projection,'alive',return_value=False),patch.object(unit,'ReadOnlySystemd',side_effect=AssertionError('GET queried OS')):
            result=projection.snapshot(ROOT,self.root)
        self.assertEqual(result['active_ranks'],1);self.assertEqual(result['state'],'unknown')
        self.assertEqual(self.state.read_bytes(),before)


class SystemdPropertyRouting(unittest.TestCase):
    def test_service_cgroup_property_uses_service_interface(self):
        name='prepfoam-owned-'+'a'*32+'.service'
        schema={('Unit','Description'):['s','owned descriptor'],
            ('Unit','InvocationID'):['ay','16',*['0x12']*16],
            ('Unit','ActiveState'):['s','active'],('Unit','SubState'):['s','running'],
            ('Unit','CollectMode'):['s','inactive'],
            ('Service','ControlGroup'):['s','/user.slice/user-1000.slice/user@1000.service/app.slice/'+name],
            ('Service','MainPID'):['u','123'],('Service','RemainAfterExit'):['b','true'],
            ('Service','Restart'):['s','no'],('Service','Result'):['s','success'],
            ('Service','ExecMainStatus'):['i','0']}
        class SchemaEndpoint(unit.ReadOnlySystemd):
            def __init__(self):self.calls=[]
            def _call(endpoint,destination,path,interface,method,*args):
                endpoint.calls.append((interface,method,args))
                if (interface,method,args)==('org.freedesktop.systemd1.Manager','GetUnit',('s',name)):
                    return ['o','/org/freedesktop/systemd1/unit/fixed']
                if interface!='org.freedesktop.DBus.Properties' or method!='Get' or len(args)!=3 or args[0]!='ss':
                    raise AssertionError('Unexpected readonly endpoint call')
                key=(args[1].removeprefix('org.freedesktop.systemd1.'),args[2])
                if key not in schema:raise ValueError('Unknown property/interface '+repr(key))
                return ['v',*schema[key]]
        reader=SchemaEndpoint();observed=reader._unit({'owner':':1.17'},{'unit_name':name})
        self.assertEqual(observed['control_group'],schema[('Service','ControlGroup')][1])
        self.assertEqual(observed['main_pid'],123);self.assertEqual(observed['invocation_id'],'12'*16)
        self.assertEqual(len(reader.calls),12)
        self.assertIn(('org.freedesktop.DBus.Properties','Get',('ss','org.freedesktop.systemd1.Service','ControlGroup')),reader.calls)




class HeldReader(Reader):
    def capture_unit_anchors(self,guard):return self.capture(guard)


FIXTURE_BOOT = '11111111-1111-1111-1111-111111111111'
SECOND_BOOT = '22222222-2222-2222-2222-222222222222'


def reviewed_records(boot=FIXTURE_BOOT):
    def file(text):
        raw=text.encode('ascii')
        return {'state':'read','content_base64':base64.b64encode(raw).decode(),
            'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}
    keys=('binary_package','version','architecture','status_abbrev','status','source_package','source_version')
    rows=[dict(zip(keys,[prefix+'5.15.0-133-generic','5.15.0-133.144','amd64','ii ','install ok installed',source,'5.15.0-133.144']))
        for prefix,source in [('linux-image-','linux-signed'),('linux-modules-','linux')]]
    uname=dict(sysname='Linux',release='5.15.0-133-generic',machine='x86_64',version='#144-Ubuntu fixture')
    metadata={'state':'metadata_collected','release_stable':True,'uname_before':uname,'uname_after':copy.deepcopy(uname),
        'files':{'/proc/sys/kernel/random/boot_id':file(boot+chr(10)),
            '/proc/version_signature':file('Ubuntu 5.15.0-133.144-generic 5.15.173'+chr(10)),
            '/usr/lib/os-release':file(chr(10).join(['ID=ubuntu','VERSION_ID="22.04"','VERSION_CODENAME=jammy','UBUNTU_CODENAME=jammy'])+chr(10))},
        'packages':{'state':'metadata_returned','exit_code':0,'rows':rows,
            'stdout':chr(10).join(chr(9).join(row[key] for key in keys) for row in rows)+chr(10)}}
    raw=json.dumps(metadata,sort_keys=True).encode()
    provenance={'status':unit._EPOCH_REVIEW_STATUS,'source_review_id':unit._KERNEL_REVIEW,'ubuntu_commit':unit._KERNEL_COMMIT,
        'ubuntu_tag':'Ubuntu-5.15.0-133.144','source_package':'linux','source_version':'5.15.0-133.144',
        'metadata_stdout_sha256':hashlib.sha256(raw).hexdigest(),'boot_id':boot,'kernel_release':uname['release'],
        'kernel_machine':uname['machine'],'version_signature':'Ubuntu 5.15.0-133.144-generic 5.15.173',
        'image_package':rows[0],'modules_package':rows[1],'scope':'manufactured reviewed-data fixture, not a host approval'}
    return raw,json.dumps(provenance,sort_keys=True).encode()


def reviewed_semantics(boot=FIXTURE_BOOT):
    metadata,provenance=reviewed_records(boot)
    return unit.ReviewedKernelSemantics(implementation_review_sha256=unit._KERNEL_REVIEW,
        reviewed_metadata_bytes=metadata,reviewed_provenance_bytes=provenance)


def reviewed_facts(guard,empty=False,boot=FIXTURE_BOOT):
    record=facts(guard,empty)
    for key in ('manager_before','manager_after'):record[key]['boot_id']=boot
    return record


class InertDescriptorIO:
    """Manufactured fixed FD operations only; never calls the host's OS transport."""
    def __init__(self,guard):
        import stat
        self.guard=guard;self.path=guard['identity']['resolved_cgroup'];self.removed=False;self.closed=[];self.open_calls=0
        self.fds={'directory':10,'events':11,'procs':12};self.changes={};self.reads={};self.children_missing=True;self.root_missing=True
        self.mount_value={'namespace':123,'mapping':copy.deepcopy(guard['identity']['mount']),'mountinfo_sha256':'a'*64}
        self.kernel_value={'boot_id':FIXTURE_BOOT,'release':'5.15.0-133-generic','machine':'x86_64','version_signature':'Ubuntu 5.15.0-133.144-generic 5.15.173'}
        self.values={name:{'device':1,'inode':11+index,'mode':(stat.S_IFDIR|0o755) if name=='directory' else (stat.S_IFREG|0o644),'uid':1000,'mount_id':36,'nlink':2 if name=='directory' else 1} for index,name in enumerate(self.fds)}
    def kernel(self):return copy.deepcopy(self.kernel_value)
    def mount(self,_):return copy.deepcopy(self.mount_value)
    def open(self,_):self.open_calls+=1;return dict(self.fds)
    def fd(self,descriptor):
        name=next(key for key,value in self.fds.items() if value==descriptor)
        value={**self.values[name],**self.changes.get(name,{})}
        value['path']=value.get('path',self.path+('' if name=='directory' else '/cgroup.'+name)+(' (deleted)' if self.removed else ''))
        return value
    def read_zero(self,descriptor,_):
        name=next(key for key,value in self.fds.items() if value==descriptor)
        if name in self.reads:return copy.deepcopy(self.reads[name])
        return {'operation':'read','reset':0,'errno':19} if self.removed else {'operation':'read','reset':0,'text':'populated 1\nfrozen 0\n' if name=='events' else '90\n91\n'}
    def missing_child(self,*_):return self.children_missing
    def missing_root(self,*_):return self.root_missing
    def close(self,descriptor):self.closed.append(descriptor)


class ReviewedEpochPolicyContracts(unittest.TestCase):
    def construct(self,raw,provenance):
        return unit.ReviewedKernelSemantics(implementation_review_sha256=unit._KERNEL_REVIEW,
            reviewed_metadata_bytes=raw,reviewed_provenance_bytes=provenance)
    def test_same_implementation_supports_two_explicitly_reviewed_boots_without_module_change(self):
        first=reviewed_semantics(FIXTURE_BOOT);second=reviewed_semantics(SECOND_BOOT)
        self.assertNotEqual(first.root_review_sha256,second.root_review_sha256)
        self.assertNotEqual(first.reviewed_metadata_sha256,second.reviewed_metadata_sha256)
        for boot,policy_object in [(FIXTURE_BOOT,first),(SECOND_BOOT,second)]:
            intent=unit.intent(policy(Path('/fixture')),'a'*32,'d'*32,1);live=reviewed_facts(intent,boot=boot);guard=unit.bind_identity(intent,live)
            io=InertDescriptorIO(guard);io.kernel_value['boot_id']=boot
            handle=unit.capture_owned_cgroup(guard,policy_object,_io=io,_reader=HeldReader(live))
            self.assertEqual(handle._semantics.boot_id,boot);self.assertEqual(handle.close()['state'],'closed')
        self.assertFalse(first.matches({'boot_id':SECOND_BOOT,'release':unit._KERNEL_RELEASE,'machine':'x86_64','version_signature':unit._KERNEL_SIGNATURE}))
    def test_old_provenance_cannot_approve_new_boot_metadata(self):
        old,old_provenance=reviewed_records();new,new_provenance=reviewed_records(SECOND_BOOT)
        with self.assertRaises(unit.UnitProtocolError):self.construct(new,old_provenance)
        with self.assertRaises(unit.UnitProtocolError):self.construct(old,new_provenance)
    def test_wrong_epoch_manager_is_rejected_before_open_even_same_release(self):
        intent=unit.intent(policy(Path('/fixture')),'a'*32,'d'*32,1);live=reviewed_facts(intent,boot=SECOND_BOOT);guard=unit.bind_identity(intent,live);io=InertDescriptorIO(guard)
        io.kernel_value['boot_id']=SECOND_BOOT
        with self.assertRaises(unit.UnitProtocolError):unit.capture_owned_cgroup(guard,reviewed_semantics(),_io=io,_reader=HeldReader(live))
        self.assertEqual(io.open_calls,0)
    def test_arbitrary_hash_strings_or_serialized_dicts_are_not_review_objects(self):
        raw,provenance=reviewed_records()
        for bad in ('a'*64,dict(json.loads(raw)),bytearray(raw),b''):
            with self.subTest(kind=type(bad)),self.assertRaises(unit.UnitProtocolError):self.construct(bad,provenance)
        for bad in ('b'*64,dict(json.loads(provenance)),bytearray(provenance),b'{}'):
            with self.subTest(kind=type(bad)),self.assertRaises(unit.UnitProtocolError):self.construct(raw,bad)
    def test_critical_metadata_types_base64_hash_and_release_are_checked_deeply(self):
        raw,provenance=reviewed_records();initial=json.loads(raw)
        changes=[lambda d:d.update(release_stable=1),lambda d:d.update(state='unknown'),
            lambda d:d['uname_after'].update(release='other'),lambda d:d['files']['/proc/version_signature'].update(bytes=True),
            lambda d:d['files']['/proc/version_signature'].update(content_base64='not base64'),
            lambda d:d['files']['/proc/version_signature'].update(sha256='f'*64),
            lambda d:d['packages'].update(exit_code=True)]
        for change in changes:
            data=copy.deepcopy(initial);change(data);body=json.dumps(data).encode();review=json.loads(provenance);review['metadata_stdout_sha256']=hashlib.sha256(body).hexdigest()
            with self.subTest(change=change),self.assertRaises(unit.UnitProtocolError):self.construct(body,json.dumps(review).encode())
    def test_package_rows_stdout_duplicates_and_installed_source_are_consistent(self):
        raw,provenance=reviewed_records();initial=json.loads(raw)
        changes=[lambda d:d['packages']['rows'][0].update(status='unknown ok not-installed'),
            lambda d:d['packages']['rows'][1].update(source_package='linux-hwe-5.15'),
            lambda d:d['packages']['rows'][0].update(architecture='arm64'),
            lambda d:d['packages']['rows'].append(copy.deepcopy(d['packages']['rows'][0])),
            lambda d:d['packages'].update(stdout='different query'),lambda d:d['packages'].update(rows=[None])]
        for change in changes:
            data=copy.deepcopy(initial);change(data);body=json.dumps(data).encode();review=json.loads(provenance);review['metadata_stdout_sha256']=hashlib.sha256(body).hexdigest()
            with self.subTest(change=change),self.assertRaises(unit.UnitProtocolError):self.construct(body,json.dumps(review).encode())
    def test_self_consistent_wrong_distro_or_installed_family_is_still_unreviewed(self):
        raw,provenance=reviewed_records();initial=json.loads(raw);keys=('binary_package','version','architecture','status_abbrev','status','source_package','source_version')
        changes=[lambda d:d['packages']['rows'][1].update(source_package='linux-hwe-5.15'),
            lambda d:d['packages']['rows'][0].update(status='unknown ok not-installed'),
            lambda d:d['packages']['rows'][1].update(architecture='arm64')]
        for change in changes:
            data=copy.deepcopy(initial);change(data);data['packages']['stdout']=chr(10).join(chr(9).join(row[key] for key in keys) for row in data['packages']['rows'])+chr(10)
            body=json.dumps(data).encode();review=json.loads(provenance);review.update(metadata_stdout_sha256=hashlib.sha256(body).hexdigest(),image_package=data['packages']['rows'][0],modules_package=data['packages']['rows'][1])
            with self.subTest(change=change),self.assertRaises(unit.UnitProtocolError):self.construct(body,json.dumps(review).encode())
        data=copy.deepcopy(initial);row=data['files']['/usr/lib/os-release'];text=base64.b64decode(row['content_base64']).replace(b'jammy',b'focal')
        row.update(content_base64=base64.b64encode(text).decode(),bytes=len(text),sha256=hashlib.sha256(text).hexdigest())
        body=json.dumps(data).encode();review=json.loads(provenance);review['metadata_stdout_sha256']=hashlib.sha256(body).hexdigest()
        with self.assertRaises(unit.UnitProtocolError):self.construct(body,json.dumps(review).encode())
    def test_provenance_must_bind_source_and_exact_metadata_facts_not_only_digest(self):
        raw,provenance=reviewed_records();initial=json.loads(provenance)
        for key,value in [('source_review_id','f'*64),('ubuntu_commit','f'*40),('boot_id',SECOND_BOOT),
                          ('metadata_stdout_sha256','f'*64),('kernel_machine','aarch64'),('status','rejected'),('image_package',{})]:
            review=copy.deepcopy(initial);review[key]=value
            with self.subTest(key=key),self.assertRaises(unit.UnitProtocolError):self.construct(raw,json.dumps(review).encode())
    def test_duplicate_JSON_fields_and_nonfinite_values_are_rejected(self):
        raw,provenance=reviewed_records()
        for body in (b'{"state":"metadata_collected","state":"unknown"}',b'{"value":NaN}'):
            with self.assertRaises(unit.UnitProtocolError):self.construct(body,provenance)
    def test_policy_instance_is_immutable_and_hashes_are_derived_from_bytes(self):
        from dataclasses import FrozenInstanceError
        raw,provenance=reviewed_records();value=self.construct(raw,provenance)
        self.assertEqual(value.reviewed_metadata_sha256,hashlib.sha256(raw).hexdigest());self.assertEqual(value.root_review_sha256,hashlib.sha256(provenance).hexdigest())
        with self.assertRaises(FrozenInstanceError):value.boot_id=SECOND_BOOT
        self.assertFalse(hasattr(value,'__dict__'));self.assertNotIn(raw.decode(),repr(value))


class HeldOwnedCgroupContracts(unittest.TestCase):
    def setUp(self):
        self.intent=unit.intent(policy(Path('/fixture')),'a'*32,'d'*32,1)
        self.live=reviewed_facts(self.intent);self.guard=unit.bind_identity(self.intent,self.live)
        self.guard['owned_worker']=dict(pid=91,start_ticks=101,uid=1000)
        self.io=InertDescriptorIO(self.guard);self.reader=HeldReader(self.live)
        self.handle=unit.capture_owned_cgroup(self.guard,reviewed_semantics(),_io=self.io,_reader=self.reader)
        self.terminal=reviewed_facts(self.guard,True)
        for key in ('unit_before','unit_after'):self.terminal[key]['control_group']=''
        self.io.removed=True;self.reader.value=self.terminal
    def observe(self):return self.handle.observe(self.guard,_reader=self.reader)
    def test_explicit_object_and_review_pin_required_before_open(self):
        for cap in (None,{},dict(boot_id=FIXTURE_BOOT,source_review_sha256=unit._KERNEL_REVIEW)):
            io=InertDescriptorIO(self.guard)
            with self.assertRaises(unit.UnitProtocolError):unit.capture_owned_cgroup(self.guard,cap,_io=io,_reader=self.reader)
            self.assertEqual(io.open_calls,0)
    def test_source_boot_metadata_contract_is_exact_not_version_only(self):
        raw,provenance=reviewed_records()
        with self.assertRaises(unit.UnitProtocolError):unit.ReviewedKernelSemantics(
            implementation_review_sha256='0'*64,reviewed_metadata_bytes=raw,reviewed_provenance_bytes=provenance)
        for value in ('0'*64,dict(json.loads(raw)),bytearray(raw)):
            with self.assertRaises(unit.UnitProtocolError):unit.ReviewedKernelSemantics(
                implementation_review_sha256=unit._KERNEL_REVIEW,reviewed_metadata_bytes=value,reviewed_provenance_bytes=provenance)
    def test_initial_fixed_file_device_mismatch_is_not_original_cgroup(self):
        io=InertDescriptorIO(self.guard);io.values['events']['device']=2
        with self.assertRaises(unit.UnitProtocolError):unit.capture_owned_cgroup(self.guard,reviewed_semantics(),_io=io,_reader=HeldReader(self.live))
        self.assertEqual(io.closed,[10,11,12])
    def test_positive_runtime_proof_preserves_nlink2_without_populated0_claim(self):
        observed=self.observe();self.assertEqual(observed['state'],'gone');proof=observed['empty_proof']
        self.assertEqual(proof['kind'],'original_owned_cgroup_removed');self.assertNotIn('populated',proof)
        result=unit.terminal_from_held(self.guard,{'parent_wait_receipt':parent(self.guard)},observed)
        self.assertEqual((result['state'],result['exit_code']),('finished',0));self.assertIn('original_cgroup_removed_proof',result['terminal_receipt'])
    def test_JSON_or_old_stable_empty_path_cannot_mint_removed_witness(self):
        observed=self.observe();serial=json.loads(json.dumps({k:v for k,v in observed.items() if k!='_runtime_witness'}))
        with self.assertRaises(unit.UnitProtocolError):unit.terminal_from_held(self.guard,{},serial)
        with self.assertRaises(unit.UnitProtocolError):unit.terminal(self.guard,{},serial)
        with self.assertRaises(TypeError):copy.deepcopy(self.handle)
        with self.assertRaises(TypeError):copy.deepcopy(observed)
    def test_mutating_returned_proof_or_result_does_not_mutate_private_witness(self):
        for key in ('empty_proof','unit_result'):
            observed=self.observe()
            if key=='empty_proof':observed[key]['identity']['inode']=999
            else:observed[key]='changed'
            with self.assertRaises(unit.UnitProtocolError):unit.terminal_from_held(self.guard,{},observed)
    def test_handle_close_and_reobserve_invalidate_old_witness(self):
        old=self.observe();self.observe()
        with self.assertRaises(unit.UnitProtocolError):unit.terminal_from_held(self.guard,{},old)
        self.handle.close();self.assertEqual(self.observe()['state'],'unknown');self.assertEqual(len(self.io.closed),3)
    def test_same_number_reused_fd_is_unknown_and_not_closed_as_owned(self):
        self.io.changes['events']={'inode':999};self.assertEqual(self.observe()['state'],'unknown')
        self.handle.close();self.assertNotIn(11,self.io.closed)
    def test_exact_suffix_and_whole_path_are_required(self):
        for value in ('/elsewhere (deleted)',self.io.path+' (deleted) suffix',self.io.path):
            self.io.changes['directory']={'path':value};self.assertEqual(self.observe()['state'],'unknown')
    def test_nonfresh_error_EOF_and_wrong_errno_never_prove_removed(self):
        for value in ({'operation':'seek','errno':19},{'operation':'read','reset':1,'errno':19},{'operation':'read','reset':0,'text':''},{'operation':'read','reset':0,'errno':13}):
            self.io.reads['events']=value;self.assertEqual(self.observe()['state'],'unknown')
    def test_root_present_or_child_only_absence_is_unknown(self):
        self.io.root_missing=False;self.assertEqual(self.observe()['state'],'unknown')
        self.io.root_missing=True;self.io.children_missing=False;self.assertEqual(self.observe()['state'],'unknown')
    def test_mount_tree_kernel_or_observer_change_invalidates_capture(self):
        self.io.mount_value['mountinfo_sha256']='changed';self.assertEqual(self.observe()['state'],'unknown')
        self.io.mount_value['mountinfo_sha256']='a'*64;self.io.kernel_value['boot_id']='changed';self.assertEqual(self.observe()['state'],'unknown')
        self.io.kernel_value['boot_id']=FIXTURE_BOOT
        for key in ('observer_before','observer_after'):self.reader.value[key]['start_ticks']=999
        self.assertEqual(self.observe()['state'],'unknown')
    def test_missing_unit_manager_or_replaced_invocation_stays_unknown(self):
        self.reader.value=FileNotFoundError('NoSuchUnit');self.assertEqual(self.observe()['state'],'unknown')
        self.reader.value=self.terminal
        for key in ('unit_before','unit_after'):self.reader.value[key]['invocation_id']='f'*32
        self.assertEqual(self.observe()['state'],'unknown')
    def test_live_escaped_or_reused_anchor_remains_unknown(self):
        for change in ({'state':'S'},{'state':'Z','start_ticks':999},{'state':'Z','control_group':'/escaped'}):
            self.reader.value['worker']={**self.guard['owned_worker'],'state':'Z','control_group':self.guard['identity']['control_group'],**change}
            self.assertEqual(self.observe()['state'],'unknown')
    def test_leader_exit_with_remaining_named_group_does_not_release(self):
        self.io.removed=False;self.assertEqual(self.observe()['state'],'unknown')
    def test_parent_nonzero_unknown_and_cancel_remain_independent(self):
        for request,expected in [({'parent_wait_receipt':parent(self.guard,7)},('failed',7)),({},('failed',None)),({'parent_wait_receipt':parent(self.guard),'stop_reason':'cancelled'},('failed',0))]:
            result=unit.terminal_from_held(self.guard,request,self.observe());self.assertEqual((result['state'],result['exit_code']),expected)
    def test_controller_capture_can_precede_one_canonical_worker_binding(self):
        guard=copy.deepcopy(self.guard);guard.pop('owned_worker');live=reviewed_facts(guard);io=InertDescriptorIO(guard);reader=HeldReader(live)
        handle=unit.capture_owned_cgroup(guard,reviewed_semantics(),_io=io,_reader=reader)
        io.removed=True;reader.value=self.terminal
        self.assertEqual(handle.observe(guard,_reader=reader)['state'],'unknown')
        guard['owned_worker']=copy.deepcopy(self.guard['owned_worker'])
        observed=handle.observe(guard,_reader=reader);self.assertEqual(observed['state'],'gone')
        self.assertEqual(unit.terminal_from_held(guard,{'parent_wait_receipt':parent(guard)},observed)['exit_code'],0)
    def test_stateless_reader_without_handle_remains_unknown(self):
        self.assertEqual(unit.observe(self.guard,Reader(FileNotFoundError('pruned')))['state'],'unknown')


class HeldFinalizeContracts(unittest.TestCase):
    def test_committed_return_carries_fresh_atomic_terminal_cause(self):
        guard,handle,io=self.prepare();self.lease.record_owned_parent_wait(parent(guard,0))
        self.lease.request_owned_stop('cancelled')
        result=self.lease.finalize_owned_with_handle(guard,handle)
        row=self.read()['requests'][0]
        self.assertEqual(result['terminal']['state'],row['state'])
        self.assertEqual(result['terminal']['reason'],'cancelled')
        self.assertEqual(result['terminal']['exit_code'],0)
        self.assertEqual(result['terminal']['terminal_receipt'],row['terminal_receipt'])
    setUp=OwnedUnitLeaseTests.setUp
    full=OwnedUnitLeaseTests.full
    worker=OwnedUnitLeaseTests.worker
    empty=OwnedUnitLeaseTests.empty
    read=OwnedUnitLeaseTests.read
    def prepare(self):
        for key in ('manager_before','manager_after'):self.record[key]['boot_id']=FIXTURE_BOOT
        guard=self.worker();io=InertDescriptorIO(guard);reader=HeldReader(copy.deepcopy(self.record))
        handle=unit.capture_owned_cgroup(guard,reviewed_semantics(),_io=io,_reader=reader)
        self.record=reviewed_facts(guard,True)
        for key in ('unit_before','unit_after'):self.record[key]['control_group']=''
        io.removed=True
        extra=patch.object(unit.ReadOnlySystemd,'capture_unit_anchors',side_effect=lambda *_:copy.deepcopy(self.record));extra.start();self.addCleanup(extra.stop)
        return guard,handle,io
    def test_finalizer_commits_bound_terminal_lease_and_event_then_closes(self):
        guard,handle,io=self.prepare();self.lease.record_owned_parent_wait(parent(guard,7))
        result=self.lease.finalize_owned_with_handle(guard,handle);self.assertTrue(result['terminal_committed']);self.assertEqual(result['fd_cleanup']['state'],'closed');state=self.read()
        self.assertEqual(state['leases'],[]);self.assertEqual(state['requests'][0]['exit_code'],7);self.assertEqual(state['events'][-1]['event'],'owned_unit_finalized');self.assertEqual(len(io.closed),3)
        before=self.state.read_bytes()
        with self.assertRaises(unit.UnitProtocolError):self.lease.finalize_owned_with_handle(guard,handle)
        self.assertEqual(self.state.read_bytes(),before)
    def test_handle_mutex_is_held_until_atomic_commit_finishes(self):
        import threading
        guard,handle,io=self.prepare();entered=threading.Event();proceed=threading.Event();errors=[]
        original=scheduler.atomic_write_json
        def writing(*args,**kwargs):
            entered.set()
            if not proceed.wait(2):raise RuntimeError('fixture barrier timed out')
            return original(*args,**kwargs)
        def finalize():
            try:self.lease.finalize_owned_with_handle(guard,handle)
            except BaseException as error:errors.append(error)
        with patch.object(scheduler,'atomic_write_json',side_effect=writing):
            thread=threading.Thread(target=finalize);thread.start()
            try:
                self.assertTrue(entered.wait(2));self.assertEqual(len(self.read()['leases']),1);self.assertEqual(io.closed,[])
                acquired=handle._lock.acquire(blocking=False)
                if acquired:handle._lock.release()
                self.assertFalse(acquired)
            finally:proceed.set();thread.join(2)
        self.assertFalse(thread.is_alive());self.assertEqual(errors,[]);self.assertEqual(len(io.closed),3)
    def test_JSON_and_stale_guard_CAS_preserve_exact_bytes(self):
        guard,handle,io=self.prepare();before=self.state.read_bytes()
        with self.assertRaises(unit.UnitProtocolError):self.lease.finalize_owned_with_handle(guard,{})
        self.assertEqual(self.state.read_bytes(),before)
        changed=copy.deepcopy(guard);changed['job_id']='e'*32
        with self.assertRaises(unit.UnitProtocolError):self.lease.finalize_owned_with_handle(changed,handle)
        self.assertEqual(self.state.read_bytes(),before);self.assertEqual(io.closed,[])
    def test_changed_request_ownership_or_managed_marker_rejects_without_write(self):
        guard,handle,io=self.prepare();original=self.read()
        for key,value in [('owner_pid',999),('owner_start_ticks',999),('ranks',2),('workdir','/other'),('label','other'),('managed_allocation',None)]:
            state=copy.deepcopy(original);state['requests'][0][key]=value;self.state.write_text(json.dumps(state));before=self.state.read_bytes()
            with self.subTest(key=key),self.assertRaises(unit.UnitProtocolError):self.lease.finalize_owned_with_handle(guard,handle)
            self.assertEqual(self.state.read_bytes(),before);self.assertEqual(io.closed,[])
    def test_owner_lease_and_request_need_stable_current_positive_typed_identity(self):
        guard,handle,io=self.prepare();original=self.read()
        for key,value in [('owner_start_ticks',None),('owner_start_ticks',999),('owner_start_ticks',True),('owner_start_ticks',0),('owner_pid',True),('ranks',True)]:
            state=copy.deepcopy(original)
            for row in (state['leases'][0],state['requests'][0]):row[key]=value
            self.state.write_text(json.dumps(state));before=self.state.read_bytes()
            with self.subTest(key=key,value=value),self.assertRaises(unit.UnitProtocolError):self.lease.finalize_owned_with_handle(guard,handle)
            self.assertEqual(self.state.read_bytes(),before);self.assertEqual(io.closed,[])
    def test_unreadable_current_owner_epoch_is_not_pid_only_authority(self):
        guard,handle,io=self.prepare();before=self.state.read_bytes()
        with patch.object(scheduler,'process_start_ticks',return_value=None):
            with self.assertRaises(unit.UnitProtocolError):self.lease.finalize_owned_with_handle(guard,handle)
        self.assertEqual(self.state.read_bytes(),before);self.assertEqual(len(self.read()['leases']),1);self.assertEqual(io.closed,[])
    def test_duplicate_or_terminal_request_rows_cannot_overwrite_terminal_or_release(self):
        guard,handle,io=self.prepare();initial=self.read()
        changes=[lambda d:d['requests'].append(copy.deepcopy(d['requests'][0])),
            lambda d:d['requests'][0].update(terminal_receipt={}),lambda d:d['requests'][0].update(terminal_receipt=False),
            lambda d:d['requests'][0].update(terminal_receipt=0),lambda d:d['requests'][0].update(finished_at=''),
            lambda d:d['requests'][0].update(finished_at='2026-11-04T00:00:00+00:00'),
            lambda d:d['requests'][0].update(state='finished'),lambda d:d['requests'][0].update(state='failed'),
            lambda d:d['requests'][0].update(lease_id='wrong'),lambda d:d['requests'][0].pop('lease_id')]
        for change in changes:
            state=copy.deepcopy(initial);change(state);self.state.write_text(json.dumps(state));before=self.state.read_bytes()
            with self.subTest(change=change),self.assertRaises(unit.UnitProtocolError):self.lease.finalize_owned_with_handle(guard,handle)
            self.assertEqual(self.state.read_bytes(),before);self.assertEqual(len(self.read()['leases']),1);self.assertEqual(io.closed,[])
    def test_guard_rank_must_match_actual_one_rank_reservation(self):
        guard,handle,io=self.prepare();other=copy.deepcopy(guard);other['ranks']=2
        other_io=InertDescriptorIO(other);other_handle=unit.capture_owned_cgroup(other,reviewed_semantics(),_io=other_io,_reader=HeldReader(reviewed_facts(other)))
        state=self.read();state['leases'][0]['process_guard']=other;state['requests'][0]['managed_allocation']['ranks']=2
        self.state.write_text(json.dumps(state));before=self.state.read_bytes()
        with self.assertRaises(unit.UnitProtocolError):self.lease.finalize_owned_with_handle(other,other_handle)
        self.assertEqual(self.state.read_bytes(),before);self.assertEqual(other_io.closed,[])
    def test_postcommit_close_failure_is_visible_without_rollback_or_blind_retry(self):
        guard,handle,io=self.prepare();attempts=[];original=io.close
        def closing(descriptor):
            attempts.append(descriptor)
            if descriptor==11:raise OSError(5,'manufactured descriptor close failure')
            return original(descriptor)
        io.close=closing
        result=self.lease.finalize_owned_with_handle(guard,handle)
        self.assertTrue(result['terminal_committed']);self.assertTrue(result['lease_released']);self.assertEqual(result['fd_cleanup']['state'],'unknown')
        self.assertEqual(result['fd_cleanup']['closed_count'],2);self.assertEqual(result['fd_cleanup']['errors'][0]['name'],'events')
        self.assertEqual(self.read()['leases'],[]);self.assertIn('terminal_receipt',self.read()['requests'][0])
        before=self.state.read_bytes();cached=handle.close();self.assertEqual(cached,result['fd_cleanup']);self.assertEqual(attempts,[10,11,12])
        with self.assertRaises(unit.UnitProtocolError):self.lease.finalize_owned_with_handle(guard,handle)
        self.assertEqual(self.state.read_bytes(),before);self.assertEqual(attempts,[10,11,12])
    def test_unexpected_close_exception_does_not_hide_committed_state(self):
        guard,handle,io=self.prepare()
        with patch.object(handle,'close',side_effect=RuntimeError('manufactured close transport exception')) as close:
            result=self.lease.finalize_owned_with_handle(guard,handle)
        self.assertTrue(result['terminal_committed']);self.assertTrue(result['lease_released']);self.assertEqual(result['fd_cleanup']['state'],'unknown');close.assert_called_once()
        self.assertEqual(self.read()['leases'],[]);self.assertEqual(io.closed,[])
    def test_unknown_keeps_lease_and_handles(self):
        guard,handle,io=self.prepare();io.root_missing=False
        result=self.lease.finalize_owned_with_handle(guard,handle);self.assertEqual(result['state'],'held_unknown');self.assertFalse(result['lease_released']);self.assertEqual(len(self.read()['leases']),1);self.assertEqual(io.closed,[])
    def test_cancel_with_known_wait0_uses_fresh_stop_reason(self):
        guard,handle,io=self.prepare();self.lease.record_owned_parent_wait(parent(guard));self.lease.request_owned_stop('cancelled')
        result=self.lease.finalize_owned_with_handle(guard,handle);self.assertTrue(result['terminal_committed']);row=self.read()['requests'][0]
        self.assertEqual((row['state'],row['exit_code'],row['reason']),('failed',0,'cancelled'))
    def test_pre_replace_failure_readback_retains_original_lease_and_handles(self):
        guard,handle,io=self.prepare();before=self.state.read_bytes()
        with patch.object(scheduler,'atomic_write_json',side_effect=OSError('before replace')):
            with self.assertRaises(scheduler.OwnedFinalizeCommitError) as caught:self.lease.finalize_owned_with_handle(guard,handle)
        self.assertEqual(caught.exception.commit_observation['phase'],'not_published');self.assertEqual(self.state.read_bytes(),before);self.assertEqual(io.closed,[])
    def test_post_replace_fsync_failure_is_visible_uncertain_not_blind_restored(self):
        guard,handle,io=self.prepare();self.sync.side_effect=OSError('after replace directory fsync')
        with self.assertRaises(scheduler.OwnedFinalizeCommitError) as caught:self.lease.finalize_owned_with_handle(guard,handle)
        self.assertEqual(caught.exception.commit_observation['phase'],'published_visible_durability_unknown');self.assertEqual(self.read()['leases'],[])
        self.assertIn('terminal_receipt',self.read()['requests'][0]);self.assertFalse(caught.exception.commit_observation['blind_restore']);self.assertEqual(io.closed,[])
    def test_readback_error_stays_unknown_and_does_not_close(self):
        guard,handle,io=self.prepare()
        before=self.state.read_bytes();calls=0;original=Path.read_bytes
        def reads(path):
            nonlocal calls
            if path==self.state:
                calls+=1
                if calls>1:raise PermissionError('readback inaccessible')
            return original(path)
        with patch.object(scheduler,'atomic_write_json',side_effect=OSError('failed write')),patch.object(Path,'read_bytes',reads):
            with self.assertRaises(scheduler.OwnedFinalizeCommitError) as caught:self.lease.finalize_owned_with_handle(guard,handle)
        self.assertEqual(caught.exception.commit_observation['phase'],'readback_unknown');self.assertEqual(io.closed,[]);self.assertEqual(self.state.read_bytes(),before)


if __name__=='__main__':unittest.main()
