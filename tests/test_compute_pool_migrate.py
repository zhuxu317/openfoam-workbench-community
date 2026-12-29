"""Portable offline migration transactions; no live lock/process/service/CFD calls."""
from contextlib import contextmanager
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import compute_pool_migrate as module


@contextmanager
def test_lock(_root): yield


class PoolMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name).resolve();self.pool=self.base/'canonical';self.pool.mkdir()
        self.state=self.pool/'state.json'
        self.original=b'{"schema_version":1,"leases":[],"events":[{"event":"history"}],"custom":"keep"}\n'
        self.state.write_bytes(self.original)
        policy=dict(schema_version=3,policy_id='test-policy',revision=1,host_id='fixture-host',
            canonical_state_root=str(self.pool),canonical_scheduler_path=str(self.base/'candidate.py'),
            pool_id='b'*32,rank_limit=4,memory_per_rank_mib=2560,
            swap_max_bytes=0,headroom_bytes=3*1024**3,max_total_seconds=600,
            max_unit_runtime_seconds=590,unit_stop_seconds=5,outer_overhead_seconds=5)
        quiescence=dict(schema_version=1,host_id='fixture-host',canonical_state_root=str(self.pool),
            freeze_id='main-frozen-fixture',launch_sources_frozen=True,all_old_clients_stopped=True,
            checked_at=1000,expires_at=1200,old_owner_identities=[])
        files={'policy.json':json.dumps(policy).encode(),'quiescence.json':json.dumps(quiescence).encode(),
            'candidate.py':b'# pinned candidate, never executed\n','old-backup.py':b'# pinned old, never executed\n'}
        for name,payload in files.items():(self.base/name).write_bytes(payload)
        self.spec=dict(state_root=str(self.pool),state_sha256=module.digest(self.original),pool_id='b'*32,
            policy_path=str(self.base/'policy.json'),policy_sha256=module.digest(files['policy.json']),
            host_id='fixture-host',policy_id='test-policy',revision=1,
            scheduler_path=str(self.base/'candidate.py'),scheduler_sha256=module.digest(files['candidate.py']),
            old_scheduler_backup=str(self.base/'old-backup.py'),old_scheduler_sha256=module.digest(files['old-backup.py']),
            quiescence_path=str(self.base/'quiescence.json'),quiescence_sha256=module.digest(files['quiescence.json']),
            evidence_dir=str(self.base/'transaction'),confirm_frozen_pool=True)
        mock=patch.object(module,'sync_directory');mock.start();self.addCleanup(mock.stop)

    def call(self,mode='plan',process_check=lambda *_:None):
        return module.transaction(self.spec,mode,lock_factory=test_lock,process_check=process_check,now=1050)

    def rewrite(self,**changes):
        state=json.loads(self.state.read_bytes());state.update(changes)
        self.state.write_text(json.dumps(state));self.spec['state_sha256']=module.digest(self.state.read_bytes())
        return self.state.read_bytes()

    def test_plan_does_not_create_evidence_or_change_state(self):
        plan=self.call()
        self.assertEqual(self.state.read_bytes(),self.original)
        self.assertFalse(Path(self.spec['evidence_dir']).exists())
        self.assertEqual(plan['before_state_sha256'],module.digest(self.original))

    def test_explicit_missing_capacity_enrollment_preserves_history_and_exact_backup(self):
        result=self.call('commit');state=json.loads(self.state.read_bytes())
        self.assertEqual(state['rank_limit'],4);self.assertEqual(state['pool_identity']['pool_id'],'b'*32)
        self.assertEqual(state['host_policy'],dict(policy_id='test-policy',revision=1))
        self.assertEqual(state['events'],[{'event':'history'}]);self.assertEqual(state['custom'],'keep')
        self.assertEqual((Path(self.spec['evidence_dir'])/'before-state.json').read_bytes(),self.original)
        self.assertEqual(module.digest(self.state.read_bytes()),result['after_state_sha256'])

    def test_existing_wrong_capacity_cannot_be_resized(self):
        before=self.rewrite(rank_limit=8)
        with self.assertRaisesRegex(module.MigrationRefused,'resize'):self.call('commit')
        self.assertEqual(before,self.state.read_bytes())

    def test_semantic_corrupt_state_is_not_inferred_idle_and_preserves_exact_bytes(self):
        valid=json.loads(self.original)
        cases=[]
        for key in ('schema_version','leases','events'):
            state=dict(valid);state.pop(key);cases.append(state)
        for key,value in [('schema_version',True),('schema_version','1'),('schema_version',3),
                          ('leases',None),('events',None),('events',{}),('events',False)]:
            cases.append({**valid,key:value})
        cases.append({**valid,'schema_version':2})
        for state in cases:
            before=(json.dumps(state)+'\n').encode();self.state.write_bytes(before)
            self.spec['state_sha256']=module.digest(before)
            with self.subTest(state=state),self.assertRaises(module.MigrationRefused):self.call('commit')
            self.assertEqual(before,self.state.read_bytes())
            self.assertFalse(Path(self.spec['evidence_dir']).exists())

    def test_identical_staged_source_cannot_impersonate_policy_canonical_path(self):
        staged=self.base/'staged';staged.mkdir()
        copy=staged/'candidate.py';copy.write_bytes(Path(self.spec['scheduler_path']).read_bytes())
        self.spec['scheduler_path']=str(copy)
        for mode in ('plan','commit'):
            with self.subTest(mode=mode),self.assertRaisesRegex(module.MigrationRefused,'canonical deployment path'):
                self.call(mode)
            self.assertEqual(self.original,self.state.read_bytes())
            self.assertFalse(Path(self.spec['evidence_dir']).exists())

    def test_rollback_also_requires_actual_policy_canonical_path(self):
        result=self.call('commit');evidence=Path(self.spec['evidence_dir']);before=self.state.read_bytes()
        self.spec['transaction_sha256']=module.digest((evidence/'transaction.json').read_bytes())
        self.spec['state_sha256']=result['after_state_sha256']
        staged=self.base/'staged';staged.mkdir();copy=staged/'candidate.py'
        copy.write_bytes(Path(self.spec['scheduler_path']).read_bytes());self.spec['scheduler_path']=str(copy)
        with self.assertRaisesRegex(module.MigrationRefused,'canonical deployment path'):self.call('rollback')
        self.assertEqual(before,self.state.read_bytes());self.assertFalse((evidence/'rollback.json').exists())

    def test_active_or_unknown_requests_and_leases_block_migration(self):
        for data in ({'leases':[{'owner_pid':123,'ranks':1}]},
                     {'requests':[{'state':'queued'}]},{'requests':[{'state':'unknown'}]}):
            self.state.write_bytes(self.original);before=self.rewrite(**data)
            with self.subTest(data=data),self.assertRaises(module.MigrationRefused):self.call('commit')
            self.assertEqual(before,self.state.read_bytes())

    def test_state_cas_mismatch_never_overwrites(self):
        self.state.write_bytes(self.original+b' ')
        with self.assertRaisesRegex(module.MigrationRefused,'CAS input changed'):self.call('commit')
        self.assertEqual(self.state.read_bytes(),self.original+b' ')

    def test_scheduler_source_cas_mismatch_never_changes_state(self):
        Path(self.spec['scheduler_path']).write_bytes(b'changed')
        with self.assertRaises(module.MigrationRefused):self.call('commit')
        self.assertEqual(self.state.read_bytes(),self.original)

    def test_live_old_owner_or_writer_refuses_without_any_kill(self):
        def live(*_):raise module.MigrationRefused('old owner still live')
        with self.assertRaisesRegex(module.MigrationRefused,'old owner'):self.call('commit',process_check=live)
        self.assertEqual(self.state.read_bytes(),self.original)

    def test_expired_or_unfrozen_evidence_is_not_operator_authority(self):
        for changes in ({'expires_at':1049},{'all_old_clients_stopped':False},{'launch_sources_frozen':False}):
            path=Path(self.spec['quiescence_path']);data=json.loads(path.read_bytes());data.update(changes)
            path.write_text(json.dumps(data));self.spec['quiescence_sha256']=module.digest(path.read_bytes())
            with self.subTest(changes=changes),self.assertRaises(module.MigrationRefused):self.call('commit')
            self.assertEqual(self.state.read_bytes(),self.original)

    def test_commit_requires_explicit_main_confirmation(self):
        self.spec['confirm_frozen_pool']=False
        with self.assertRaisesRegex(module.MigrationRefused,'confirm'):self.call('commit')
        self.assertEqual(self.state.read_bytes(),self.original)

    def test_late_writer_after_backup_does_not_get_overwritten(self):
        count=[0];late=self.original+b' '
        def late_writer(*_):
            count[0]+=1
            if count[0]==2:self.state.write_bytes(late)
        with self.assertRaises(module.MigrationRefused):self.call('commit',process_check=late_writer)
        self.assertEqual(self.state.read_bytes(),late)
        self.assertEqual((Path(self.spec['evidence_dir'])/'before-state.json').read_bytes(),self.original)

    def test_rollback_restores_original_bytes_only_at_exact_posthash(self):
        result=self.call('commit');evidence=Path(self.spec['evidence_dir'])
        self.spec['transaction_sha256']=module.digest((evidence/'transaction.json').read_bytes())
        self.spec['state_sha256']=result['after_state_sha256']
        self.call('rollback')
        self.assertEqual(self.state.read_bytes(),self.original)
        self.assertTrue((evidence/'rollback.json').exists())

    def test_rollback_refuses_new_postcommit_history_instead_of_erasing_it(self):
        result=self.call('commit');evidence=Path(self.spec['evidence_dir'])
        self.spec['transaction_sha256']=module.digest((evidence/'transaction.json').read_bytes())
        self.spec['state_sha256']=result['after_state_sha256']
        state=json.loads(self.state.read_bytes());state['events'].append({'event':'new activity'})
        self.state.write_text(json.dumps(state));changed=self.state.read_bytes()
        with self.assertRaises(module.MigrationRefused):self.call('rollback')
        self.assertEqual(changed,self.state.read_bytes())


if __name__=='__main__':unittest.main()
