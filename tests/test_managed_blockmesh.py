"""Pure owned-mesh contracts: real files/SQLite, declared process/unit/resource fixtures; no launch."""
import ast
import gc
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

from core import jobs,managed_blockmesh as mesh,managed_native as owner,native_supervision as native
from core import managed_native_transport as transport

ROOT=Path(__file__).resolve().parents[1]


class ManagedMeshContracts(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name).resolve()
        foam=self.root/'foam';(foam/'etc').mkdir(parents=True);(foam/'bin').mkdir()
        (foam/'etc/bashrc').write_bytes(b'# fixed inert deployment fixture\n')
        utilities=[]
        for role in mesh.ROLES:
            path=foam/'bin'/role;path.write_bytes(('inert '+role).encode())
            utilities.append((role,path,hashlib.sha256(path.read_bytes()).hexdigest()))
        self.binding=mesh.MeshBinding(self.root/'plugin.db',foam,hashlib.sha256((foam/'etc/bashrc').read_bytes()).hexdigest(),
            self.root/'cache',tuple(utilities))
        self.registry=jobs.JobRegistry(self.root/'jobs.db')
        self.addCleanup(gc.collect)

    def test_binding_rejects_runtime_drift_and_missing_or_duplicate_utility_roles(self):
        self.assertTrue(self.binding.validate())
        first=self.binding.utilities[0][1];first.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'runtime file changed'):self.binding.validate()
        for rows in [self.binding.utilities[:3],self.binding.utilities[:3]+self.binding.utilities[:1]]:
            invalid=mesh.MeshBinding(self.binding.plugin_db_path,self.binding.foam_root,self.binding.bashrc_sha256,self.binding.cache_root,rows)
            with self.assertRaises(ValueError):invalid.validate()

    def test_binding_bashrc_tamper_and_unresolved_path_never_authorize(self):
        (self.binding.foam_root/'etc/bashrc').write_bytes(b'changed runtime')
        with self.assertRaisesRegex(ValueError,'runtime file changed'):self.binding.validate()
        for bad in [Path('relative'),self.root/'bad\nname',str(self.root)]:
            with self.assertRaises(ValueError):mesh._path(bad)

    def test_environment_has_only_fixed_deployment_fields_and_never_user_commands(self):
        values=self.binding.environment()
        self.assertEqual({'PREPFOAM_PLUGIN_DB','PREPFOAM_OPENFOAM_BASHRC','PREPFOAM_BLOCKMESH_CACHE'},
            {row.split('=',1)[0] for row in values})
        self.assertNotIn('PREPFOAM_RANK_STATE',','.join(values))
        for row in values:self.assertNotIn('\n',row)
        self.assertEqual(set(mesh.ROLES),set(self.binding.public()['utilities']))

    def test_runtime_metadata_is_unknown_until_read_and_never_legacy_build(self):
        first=self.binding.runtime_identity()
        frozen=self.binding.public()
        self.assertIsNone(first['version']);self.assertIsNone(first['build']);self.assertEqual('unknown',first['version_evidence'])
        directory=self.binding.foam_root/'META-INFO';directory.mkdir();(directory/'api-info').write_text('api=2306\n')
        actual=self.binding.runtime_identity()
        self.assertEqual('v2306',actual['version']);self.assertIsNone(actual['build'])
        self.assertEqual('installation_metadata',actual['version_evidence']);self.assertEqual('not_probed',actual['loaded_runtime_version'])
        self.assertNotIn('_76d719d1',json.dumps(actual))
        with self.assertRaisesRegex(ValueError,'metadata changed'):mesh._check_runtime_snapshot(frozen)
        current=self.binding.public();mesh._check_runtime_snapshot(current)
        (directory/'api-info').write_text('api=2406\n')
        with self.assertRaisesRegex(ValueError,'metadata changed'):mesh._check_runtime_snapshot(current)

    def test_only_stable_runtime_file_epochs_are_cached_and_changes_rehash(self):
        with patch.object(mesh,'_fingerprint',wraps=mesh._fingerprint) as hashing:
            self.binding.validate();self.assertEqual(5,hashing.call_count)
            self.binding.validate();self.assertEqual(5,hashing.call_count)
            self.binding.utilities[0][1].write_bytes(b'changed size and content')
            with self.assertRaises(ValueError):self.binding.validate()
            self.assertEqual(6,hashing.call_count)
        self.assertNotIn('_verified_files',self.binding.public())

    def test_managed_fingerprint_uses_runtime_binding_without_calling_legacy_identity(self):
        tree=ast.parse((ROOT/'backend/core/blockmesh_import.py').read_bytes())
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='source_fingerprint')
        legacy=Mock(side_effect=AssertionError('Managed fingerprint cannot consult legacy build literal'))
        space={'Path':Path,'hashlib':hashlib,'json':json,'ADAPTER_VERSION':'fixture','openfoam_identity':legacy,
            'sha256_file':lambda path:hashlib.sha256(path.read_bytes()).hexdigest()}
        exec(compile(ast.Module(body=[node],type_ignores=[]),'<actual fingerprint function>','exec'),space)
        a=space['source_fingerprint'](self.root,_runtime_identity={'root':'fixed','version':None})
        b=space['source_fingerprint'](self.root,_runtime_identity={'root':'fixed','version':'v2306'})
        self.assertNotEqual(a,b);legacy.assert_not_called()

    def test_managed_job_without_token_is_refused_before_any_legacy_worker_setup(self):
        tree=ast.parse((ROOT/'scripts/plugin_mesh_job.py').read_bytes())
        main=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='main')
        signal=Mock();resource=Mock()
        space={'sys':SimpleNamespace(argv=['plugin_mesh_job.py','fixture']),
            'jobs':SimpleNamespace(get=lambda _:SimpleNamespace(extra={'kind':'plugin-blockmesh','managed_admission':True})),
            'signal':signal,'resource':resource,'os':Mock(),'Path':Path}
        exec(compile(ast.Module(body=[main],type_ignores=[]),'<actual fixed plugin entry>','exec'),space)
        with self.assertRaisesRegex(SystemExit,'requires its supervisor execution token'):space['main']()
        signal.signal.assert_not_called();resource.setrlimit.assert_not_called()

    @unittest.skipUnless(os.name=='posix' and Path('/bin/bash').is_file(),'Linux tiny inert bash source argument contract')
    def test_fixed_bashrc_receives_only_blank_positional_argument(self):
        tree=ast.parse((ROOT/'backend/core/managed_blockmesh.py').read_bytes())
        script=next(n.value.elts[2].value for n in ast.walk(tree) if isinstance(n,ast.Assign)
            and any(isinstance(t,ast.Name) and t.id=='arguments' for t in n.targets))
        rc=self.root/'record-bashrc';observed=self.root/'source-args.txt'
        rc.write_text('printf "%s\\n" "$#" "${1-unset}" >"$RECORD"\n')
        result=subprocess.run(['/bin/bash','-c',script,'inert-source-fixture',str(rc),str(self.root),'/usr/bin/printf','<%s>','payload'],
            env={**os.environ,'RECORD':str(observed)},capture_output=True,text=True,timeout=3)
        self.assertEqual(0,result.returncode,result.stderr);self.assertEqual('<payload>',result.stdout)
        self.assertEqual(['1',''],observed.read_text().splitlines())

    def test_budget_preserves_mesh_ceiling_and_separate_queue_clocks(self):
        policy=SimpleNamespace(check_request=Mock())
        runtime=owner.HostRuntime(None,policy,None,SimpleNamespace(mesh_binding=self.binding),'x','pserver',(),self.root/'jobs.db')
        budget=runtime.mesh_budget(dict(mesh.LIMITS))
        self.assertEqual((120,148,278,286,2560),(budget.queue_seconds,budget.unit_runtime_seconds,budget.total_seconds,budget.os_envelope_seconds,budget.memory_mib))
        for changed in [{**mesh.LIMITS,'memory_mb':4096},{**mesh.LIMITS,'ranks':True},{**mesh.LIMITS,'wall_seconds':121},
            {**mesh.LIMITS,'arbitrary_command':'true'}]:
            with self.assertRaises(ValueError):runtime.mesh_budget(changed)
        self.assertEqual(1,policy.check_request.call_count)

    def test_missing_deployment_never_falls_back_to_old_detached_worker(self):
        with patch.object(owner,'_RUNTIME',None):
            value=owner.availability(dict(mesh.LIMITS),task_kind=mesh.KIND)
        self.assertEqual('unsupported',value['state']);self.assertFalse(value['can_queue'])
        self.assertIn('mesh recipe',value['scope'])

    def test_mesh_process_limits_keep_original_as_and_cpu_without_claiming_aggregate(self):
        calls=[];fake=SimpleNamespace(RLIMIT_AS=1,RLIMIT_CPU=2,RLIM_INFINITY=-1,
            getrlimit=lambda kind:(-1,-1) if not calls else next((v for k,v in reversed(calls) if k==kind),(-1,-1)),
            setrlimit=lambda kind,value:calls.append((kind,value)))
        with patch.dict(sys.modules,{'resource':fake}):value=mesh.apply_limits(dict(mesh.LIMITS))
        self.assertEqual([(1,(3*1024**3,3*1024**3)),(2,(100,110))],calls)
        self.assertEqual('not_set_by_mesh_profile',value['file_size']);self.assertNotIn('aggregate_memory_max',value)

    def test_closed_entry_selection_and_immutable_managed_finish(self):
        for kind,entry in [('plugin-blockmesh','scripts/plugin_mesh_job.py'),('native-startup','scripts/native_startup_job.py')]:
            job=self.registry.new(str(self.root),str(self.root/'log'),kind=kind,managed_admission=True)
            self.assertEqual(entry,native._managed_entry(self.registry,job.id))
            with patch.object(jobs,'_find_case_process',side_effect=AssertionError('GET must not recover')):
                self.assertEqual('running',self.registry.get(job.id).status)
            with self.assertRaisesRegex(ValueError,'held-FD'):self.registry.finish(job.id,0)
        job=self.registry.new(str(self.root),str(self.root/'log'),kind='arbitrary',managed_admission=True)
        with self.assertRaises(ValueError):native._managed_entry(self.registry,job.id)

    def test_zero_worker_exit_without_publication_cannot_be_done(self):
        for code,published,cancelled,expected in [(0,True,False,'done'),(7,True,False,'failed'),
                (0,False,False,'failed'),(0,True,True,'cancelled')]:
            with self.subTest(code=code,published=published,cancelled=cancelled):
                job=self.registry.new(str(self.root),str(self.root/'log'),kind=mesh.KIND,managed_admission=True,
                    plan={'limits':dict(mesh.LIMITS),'admission':{}},input_revision='fixture')
                record=owner.reject_unsubmitted(self.registry,job,'fixture only, no dispatch')
                record.update(phase='handoff',stop_reason='cancelled' if cancelled else None)
                with self.registry._connect() as c:
                    c.execute('UPDATE managed_native_admissions SET payload_json=? WHERE job_id=?',(json.dumps(record),job.id))
                    c.execute("UPDATE jobs SET status='running',finished_at=NULL WHERE id=?",(job.id,))
                self.registry.update_extra(job.id,mesh_publication={'state':'committed' if published else 'intent'})
                actor=owner._Owner.__new__(owner._Owner);actor.registry=self.registry;actor.job=job;actor.token=record['token']
                actor.lease=SimpleNamespace(lease_id='receipt-only-fixture');actor.observed_terminal={'state':'gone'}
                actor.committed={'terminal_committed':True,'lease_released':True,'terminal':{
                    'state':'failed' if code or cancelled else 'finished','reason':'cancelled' if cancelled else 'worker_completed',
                    'terminal_receipt':{'exit_code':code}}}
                actor.finish_after_release({'worker_handoff':{'os_exit_code':code},'worker_result':{'complete':code==0}},actor.observed_terminal)
                actual=self.registry.get(job.id)
                self.assertEqual(expected,actual.managed_admission['phase']);self.assertEqual(code,actual.return_code)
                self.assertEqual(expected,actual.extra['mesh_publication']['task_terminal'])

    def test_stage_cache_and_before_publish_hook_are_private_not_api_fields(self):
        source=(ROOT/'backend/core/blockmesh_import.py').read_text();tree=ast.parse(source)
        builder=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='build_staged_mesh')
        self.assertEqual(['_private_cache','_run_stage','_runtime_identity','_prepare_worker'],[n.arg for n in builder.args.kwonlyargs])
        installer=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='install_staged_mesh')
        text=ast.get_source_segment(source,installer)
        self.assertLess(text.index('with case_lock'),text.index('_before_publish()'))
        self.assertLess(text.index('_before_publish()'),text.index('_install_staged_mesh_locked'))
        action=ast.parse((ROOT/'backend/core/actions.py').read_bytes())
        model=next(n for n in action.body if isinstance(n,ast.ClassDef) and n.name=='GenerateBlockMeshAction')
        self.assertEqual(['kind'],[n.target.id for n in model.body if isinstance(n,ast.AnnAssign)])

    def test_managed_kind_uses_no_legacy_finish_and_get_projects_before_recovery(self):
        source=(ROOT/'backend/core/plugin_workspace.py').read_text();tree=ast.parse(source)
        start=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='start_mesh_job')
        body=ast.get_source_segment(source,start)
        self.assertIn('managed_native.create',body);self.assertNotIn('Popen',body);self.assertNotIn('jobs.finish(',body)
        rows=ast.get_source_segment(source,next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='operation_rows'))
        self.assertIn("job.extra.get('managed_admission') is not True",rows)
        self.assertIn("if job and job.extra.get('managed_admission') is True",rows)
        api=(ROOT/'backend/api/codex_bridge.py').read_text()
        self.assertIn("'status': execution['state'] if managed else job.status",api)


if __name__=='__main__':unittest.main()
