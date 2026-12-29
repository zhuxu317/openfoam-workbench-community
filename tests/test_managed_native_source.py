"""Authority/entry source contracts, portable and independent of app dependencies."""
import ast
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
def source(name):return (ROOT/name).read_text()
def function(name,identifier):return next(node for node in ast.walk(ast.parse(source(name))) if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) and node.name==identifier)


class ManagedNativeSourceContracts(unittest.TestCase):
    def test_existing_start_keeps_guards_before_only_managed_dispatch(self):
        node=function('backend/core/native_startup.py','operate');text=ast.get_source_segment(source('backend/core/native_startup.py'),node)
        boundary=text.index('managed_native.create(')
        for requirement in ['check_revision(',"confirmation_required","native_preflight","preview_changed","can_queue","check_idle(","native_disk_space"]:
            self.assertLess(text.index(requirement),boundary)
        self.assertNotIn('Popen(',text);self.assertNotIn('supervision.create(',text)
        worker=source('scripts/native_startup_job.py')
        self.assertIn("sys.argv[3] != '--worker'",worker);self.assertIn("value['token'] != token",worker)

    def test_new_owner_uses_real_factory_and_never_mutates_global_environment(self):
        for name in ['backend/core/managed_native.py','backend/core/managed_native_transport.py']:
            tree=ast.parse(source(name))
            for node in ast.walk(tree):
                if isinstance(node,(ast.Assign,ast.AugAssign)):
                    for target in node.targets if isinstance(node,ast.Assign) else [node.target]:
                        self.assertNotIn('os.environ',ast.unparse(target))
                if isinstance(node,ast.Call):
                    self.assertNotIn(ast.unparse(node.func),{'os.system','subprocess.Popen','subprocess.run','os.putenv','os.environ.update'})
                    if ast.unparse(node.func).endswith('capture_owned_cgroup'):
                        self.assertFalse({'_io','_reader'}&{keyword.arg for keyword in node.keywords})
        text=source('backend/core/managed_native.py')
        self.assertLess(text.index('self.lease.submit_owned('),text.index('self.publish(lease_id='))
        self.assertNotIn('self.lease.release(',text)

    def test_get_and_legacy_payload_do_not_expose_or_reconcile_managed_control(self):
        read=function('backend/core/managed_native.py','read');projection=function('backend/core/managed_native.py','projection')
        for node in ast.walk(ast.Module(body=[read,projection],type_ignores=[])):
            if isinstance(node,ast.Call):self.assertNotIn(ast.unparse(node.func).rsplit('.',1)[-1],{'Popen','run','observe','finalize_owned_with_handle','locked_state','cancel_owned_request'})
        text=source('backend/core/jobs.py');self.assertIn('Managed GET is a persisted projection',text)
        listing=ast.get_source_segment(source('backend/core/solver_job_views.py'),function('backend/core/solver_job_views.py','all_jobs_payload'))
        self.assertIn('"managed_admission"',listing);self.assertIn('"native_execution"',listing)

    def test_fixed_transport_and_cancel_cannot_select_new_command_unit_or_pool(self):
        text=source('backend/core/managed_native_transport.py')
        self.assertIn("entry='scripts/plugin_mesh_job.py' if mesh else 'scripts/native_startup_job.py'",text)
        self.assertIn("self.argv=[transport.python,str(transport.project/entry),job.id,token]",text)
        self.assertIn("job.extra.get('kind') not in ('native-startup','plugin-blockmesh')",text)
        self.assertIn("'ExecStart=:'",text);self.assertIn("'StartUnit','ss',[self.unit,'fail']",text)
        self.assertNotIn('StartTransientUnit',text);self.assertEqual(1,text.count(r'\nEnvironment='))
        self.assertIn("return 'PREPFOAM_JOB_DB='+text",text)
        cancel=ast.get_source_segment(source('backend/api/codex_bridge.py'),function('backend/api/codex_bridge.py','cancel'))
        self.assertLess(cancel.index('owned_job('),cancel.index('managed_native.cancel('))
        self.assertLess(cancel.index('managed_native.cancel('),cancel.index('os.kill('))
        tree=ast.parse(source('backend/core/managed_native.py'))
        setter=next(node for node in tree.body if isinstance(node,ast.Assign) and any(isinstance(target,ast.Name) and target.id=='CRITICAL_SOURCE_PATHS' for target in node.targets))
        required=ast.literal_eval(setter.value.args[0])
        self.assertTrue({'scripts/owned_unit.py','scripts/compute_pool_policy.py','scripts/managed_service_protocol.py',
            'backend/core/jobs.py','backend/core/process_evidence.py','backend/api/codex_bridge.py'}<=required)
        self.assertTrue(all((ROOT/path).is_file() for path in required))


if __name__=='__main__':unittest.main()
