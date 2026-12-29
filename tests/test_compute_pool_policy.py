"""Portable policy/state contracts. No real processes, CFD, flock or systemd calls."""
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

from scripts.compute_pool_policy import (
    HostPolicyUnavailable, PoolIdentityError, bind_existing_pool, load_host_policy,
)

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location('pool_policy_scheduler_contract', ROOT / 'scripts/benchmark_rank_scheduler.py')
scheduler = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {'fcntl': SimpleNamespace(LOCK_EX=1, LOCK_UN=2, flock=lambda *_: None)}):
    spec.loader.exec_module(scheduler)


class ComputePoolPolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.state_path = self.root / 'state.json'
        self.env = patch.dict(os.environ, {'PREPFOAM_RANK_STATE': str(self.root),
            'PREPFOAM_PHYSICAL_CORES': '8', 'PREPFOAM_RANK_LIMIT': '4'})
        self.env.start(); self.addCleanup(self.env.stop)
        self.payload = dict(schema_version=3, policy_id='pserver-bounded-compute', revision=1,
            host_id='test-host', canonical_state_root=str(self.root),
            canonical_scheduler_path=str(self.root/'canonical-scheduler.py'),pool_id='a'*32,
            rank_limit=4, memory_per_rank_mib=2560, swap_max_bytes=0,
            headroom_bytes=3*1024**3, max_total_seconds=600,
            max_unit_runtime_seconds=590,unit_stop_seconds=5,outer_overhead_seconds=5)

    def write_state(self, **updates):
        state = dict(schema_version=1, rank_limit=4, leases=[], requests=[], events=[])
        state.update(updates); self.state_path.write_text(json.dumps(state))
        return self.state_path.read_bytes()

    def load(self, **overrides):
        path = self.root / 'policy.json'
        path.write_text(json.dumps(self.payload))
        args = dict(expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            expected_host_id='test-host', expected_policy_id='pserver-bounded-compute',
            expected_revision=1, expected_state_root=self.root, expected_pool_id='a'*32)
        args.update(overrides)
        return load_host_policy(path, **args)

    def bound_state(self):
        return self.write_state(pool_identity=dict(schema_version=1,pool_id='a'*32,
            canonical_state_root=str(self.root),rank_limit=4),
            host_policy=dict(policy_id='pserver-bounded-compute',revision=1))

    def test_existing_four_rejects_default64_effective8_without_cleanup_or_write(self):
        before = self.write_state(leases=[{'owner_pid':99999999,'ranks':4}])
        os.environ.pop('PREPFOAM_RANK_LIMIT')
        with patch.object(scheduler, 'process_alive', side_effect=AssertionError('cleanup before validation')):
            with self.assertRaisesRegex(PoolIdentityError, 'capacity mismatch'):
                with scheduler.locked_state(): self.fail('yielded mismatched pool')
        self.assertEqual(before, self.state_path.read_bytes())

    def test_existing_four_rejects_explicit_other_capacity_without_write(self):
        before = self.write_state(); os.environ['PREPFOAM_RANK_LIMIT']='2'
        with self.assertRaises(PoolIdentityError):
            with scheduler.locked_state(): pass
        self.assertEqual(before, self.state_path.read_bytes())

    def test_matching_legacy_state_enrolls_stable_identity_without_losing_history(self):
        self.write_state(events=[{'event':'old'}])
        with scheduler.locked_state() as (_,state): first=dict(state['pool_identity'])
        with scheduler.locked_state() as (_,state):
            self.assertEqual(first,state['pool_identity']); self.assertEqual(state['events'],[{'event':'old'}])
        self.assertEqual(first['canonical_state_root'],str(self.root))

    def test_legacy_new_pool_keeps_original_cli_capacity_scope(self):
        os.environ['PREPFOAM_RANK_LIMIT']='6'
        with scheduler.locked_state() as (_,state): self.assertEqual(state['rank_limit'],6)

    def test_copied_pool_path_is_rejected_without_write(self):
        before=self.write_state(pool_identity=dict(schema_version=1,pool_id='a'*32,
            canonical_state_root=str(self.root/'other'),rank_limit=4))
        with self.assertRaises(PoolIdentityError):
            with scheduler.locked_state(): pass
        self.assertEqual(before,self.state_path.read_bytes())

    def test_corrupt_existing_state_is_not_reset(self):
        for payload in (b'{broken', b'[]'):
            self.state_path.write_bytes(payload)
            with self.assertRaises(PoolIdentityError):
                with scheduler.locked_state(): pass
            self.assertEqual(payload,self.state_path.read_bytes())

    def test_legacy_active_pool_without_capacity_is_not_guessed(self):
        before=self.write_state(leases=[{'owner_pid':99999999,'ranks':1}])
        state=json.loads(before);state.pop('rank_limit');self.state_path.write_text(json.dumps(state));before=self.state_path.read_bytes()
        with self.assertRaises(PoolIdentityError):
            with scheduler.locked_state(): pass
        self.assertEqual(before,self.state_path.read_bytes())

    def test_existing_idle_pool_without_capacity_and_with_history_is_not_guessed(self):
        for history in ([],[{'request_id':'old','state':'failed','owner_pid':99999999}]):
            self.write_state(requests=history)
            state=json.loads(self.state_path.read_bytes());state.pop('rank_limit')
            self.state_path.write_text(json.dumps(state));before=self.state_path.read_bytes()
            os.environ.pop('PREPFOAM_RANK_LIMIT',None)
            with patch.object(scheduler,'request_owner_alive',side_effect=AssertionError('cleanup before validation')):
                with self.assertRaisesRegex(PoolIdentityError,'explicit migration'):
                    with scheduler.locked_state(): self.fail('yielded unknown-capacity pool')
            self.assertEqual(before,self.state_path.read_bytes())

    def test_valid_policy_and_exact_pool_binding_are_read_only(self):
        policy=self.load();before=self.bound_state()
        self.assertEqual(bind_existing_pool(policy)['pool_id'],'a'*32)
        self.assertEqual(before,self.state_path.read_bytes())

    def test_missing_policy_does_not_make_direct_execution_available(self):
        with self.assertRaises(HostPolicyUnavailable):
            load_host_policy(self.root/'absent',expected_sha256='a'*64,expected_host_id='test-host',
                expected_policy_id='test',expected_revision=1,expected_state_root=self.root,expected_pool_id='a'*32)

    def test_policy_digest_host_id_revision_and_path_are_pinned(self):
        for changes in ({'expected_sha256':'0'*64},{'expected_host_id':'other'},
                        {'expected_policy_id':'other'},{'expected_revision':2},
                        {'expected_state_root':self.root/'other'},{'expected_pool_id':'b'*32}):
            with self.subTest(changes=changes),self.assertRaises(HostPolicyUnavailable): self.load(**changes)

    def test_policy_resource_schema_cannot_enlarge_or_remove_constraints(self):
        original=dict(self.payload)
        for key,value in [('rank_limit',8),('rank_limit',True),('memory_per_rank_mib',4096),
                ('swap_max_bytes',-1),('headroom_bytes',0),('max_total_seconds',601),('max_unit_runtime_seconds',591),
                ('unit_stop_seconds',0),('outer_overhead_seconds',0),('unknown',1)]:
            self.payload={**original,key:value}
            with self.subTest(key=key,value=value),self.assertRaises(HostPolicyUnavailable): self.load()

    def test_policy_scheduler_path_is_required_absolute_and_normalized(self):
        original=dict(self.payload)
        for path in (None,'relative/candidate.py',str(self.root/'folder'/'..'/'candidate.py')):
            self.payload={**original,'canonical_scheduler_path':path}
            with self.subTest(path=path),self.assertRaises(HostPolicyUnavailable):self.load()
        self.payload=dict(original);self.payload.pop('canonical_scheduler_path')
        with self.assertRaises(HostPolicyUnavailable):self.load()

    def test_default_native4096_is_rejected_without_silent_clamping(self):
        policy=self.load()
        with self.assertRaisesRegex(HostPolicyUnavailable,'memory_policy'):
            policy.check_request(ranks=1,memory_mib=4096,controller_seconds=2,bootstrap_seconds=3,queue_seconds=100,compute_seconds=300,cleanup_seconds=10)
        self.assertEqual(policy.memory_per_rank_mib,2560)

    def test_oversized_ranks_are_resource_rejection_not_waiting(self):
        for ranks in (0,5,16,128,True):
            with self.subTest(ranks=ranks),self.assertRaisesRegex(HostPolicyUnavailable,'rank_capacity'):
                self.load().check_request(ranks=ranks,memory_mib=2560,controller_seconds=2,bootstrap_seconds=3,queue_seconds=0,compute_seconds=100,cleanup_seconds=5)

    def test_all_time_phases_and_outer_reserve_fit_total600_without_clamping(self):
        policy=self.load()
        budget=policy.check_request(ranks=1,memory_mib=2560,queue_seconds=280,
            controller_seconds=2,bootstrap_seconds=3,compute_seconds=300,cleanup_seconds=5)
        self.assertEqual(budget.total_seconds,600);self.assertEqual(budget.compute_seconds,300)
        for bounds in [(281,2,3,300,5),(280,3,3,300,5),(280,2,4,300,5),
                       (280,2,3,301,5),(280,2,3,300,6),(295,2,3,300,5),
                       (0,0,3,300,5),(0,2,0,300,5),(0,2,3,0,5),(-1,2,3,300,5)]:
            with self.subTest(bounds=bounds),self.assertRaises(HostPolicyUnavailable):
                policy.check_request(ranks=1,memory_mib=2560,queue_seconds=bounds[0],
                    controller_seconds=bounds[1],bootstrap_seconds=bounds[2],
                    compute_seconds=bounds[3],cleanup_seconds=bounds[4])

    def test_unit_runtime590_stop5_outer5_also_accounts_for_controller_time(self):
        policy=self.load()
        budget=policy.check_request(ranks=1,memory_mib=2560,queue_seconds=0,
            controller_seconds=1,bootstrap_seconds=3,compute_seconds=581,cleanup_seconds=5)
        self.assertEqual(budget.unit_runtime_seconds,589);self.assertEqual(budget.total_seconds,600)
        with self.assertRaises(HostPolicyUnavailable):
            policy.check_request(ranks=1,memory_mib=2560,queue_seconds=0,
                controller_seconds=1,bootstrap_seconds=3,compute_seconds=582,cleanup_seconds=5)
        with self.assertRaises(TypeError):
            policy.check_request(ranks=1,memory_mib=2560,queue_seconds=0,compute_seconds=300,cleanup_seconds=5)

    def test_phase_deadlines_start_at_their_actual_events(self):
        budget=self.load().check_request(ranks=1,memory_mib=2560,queue_seconds=280,
            controller_seconds=2,bootstrap_seconds=3,compute_seconds=300,cleanup_seconds=5)
        starts=dict(accepted_at=0,admitted_at=280,unit_active_at=282,execution_ready_at=285,termination_started_at=585)
        self.assertEqual(budget.deadlines(**starts),dict(queue=280,controller=282,bootstrap=285,
            compute=585,cleanup=590,unit_runtime=590,unit_stop=595,overall=600))
        for field,value in [('admitted_at',281),('unit_active_at',283),('execution_ready_at',286),
                            ('termination_started_at',586),('accepted_at',float('nan'))]:
            with self.subTest(field=field),self.assertRaises(HostPolicyUnavailable):
                budget.deadlines(**{**starts,field:value})

    def test_missing_or_legacy_unbound_pool_never_creates_state(self):
        policy=self.load()
        with self.assertRaises(HostPolicyUnavailable): bind_existing_pool(policy)
        self.assertFalse(self.state_path.exists())
        before=self.write_state()
        with self.assertRaises(HostPolicyUnavailable): bind_existing_pool(policy)
        self.assertEqual(before,self.state_path.read_bytes())

    def test_wrong_state_policy_revision_rejected_without_mutation(self):
        policy=self.load();self.bound_state()
        state=json.loads(self.state_path.read_bytes());state['host_policy']['revision']=2
        self.state_path.write_text(json.dumps(state));before=self.state_path.read_bytes()
        with self.assertRaises(HostPolicyUnavailable): bind_existing_pool(policy)
        self.assertEqual(before,self.state_path.read_bytes())


if __name__=='__main__': unittest.main()
