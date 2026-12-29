import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from core import jobs,native_supervision as native,process_evidence as evidence

FIXTURE=Path(__file__).parent/'fixtures/native_supervision_inert.py'


@unittest.skipUnless(sys.platform=='linux','Linux inert process-group fixtures')
class NativeSupervisionTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory();self.root=Path(self.temporary.name)
        self.registry=jobs.JobRegistry(self.root/'jobs.db')
        self.environ=patch.dict(os.environ,{'PREPFOAM_JOB_DB':str(self.registry.db_path)})
        self.environ.start();self.processes=[]
        self.job=self.registry.new(str(self.root),str(self.root/'log.native'),kind='native-startup',input_revision='reviewed',
            plan={'limits':{'memory_mb':512,'wall_seconds':10,'run_bytes':10_000_000}})
        self.value=native.create(self.registry,self.job)

    def tearDown(self):
        current=native.read(self.registry,self.job.id)
        guard=current.get('worker')
        observed=evidence.group(guard) if guard else {}
        if observed.get('safe_to_signal'):
            try:os.killpg(guard['pgid'],signal.SIGKILL)
            except ProcessLookupError:pass
        for process in self.processes:
            if process.poll() is None:process.kill()
            process.wait(timeout=5)
        self.environ.stop();self.temporary.cleanup()

    def read(self):return native.read(self.registry,self.job.id)

    def until(self,predicate,timeout=8):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            if predicate():return
            time.sleep(.02)
        self.fail('inert condition timed out: '+json.dumps(self.read()))

    def spawn(self,scenario='hold',ack=True):
        with (self.root/'fixture.log').open('ab') as log:
            process=subprocess.Popen([sys.executable,str(FIXTURE),'supervisor',self.job.id,self.value['token'],scenario],
                cwd=self.root,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        self.processes.append(process)
        if ack:
            self.registry.attach_process(self.job.id,process.pid,cwd=self.root,command='inert-supervisor')
            native.ack_supervisor(self.registry,self.job.id,self.value['token'],evidence.identity(process.pid))
        return process

    def test_normal_zero_requires_group_exit_and_structured_result(self):
        process=self.spawn('zero');self.assertEqual(process.wait(timeout=8),0)
        value=self.read();self.assertEqual(value['phase'],'done')
        self.assertTrue(value['terminal_receipt']['worker_reaped'])
        self.assertEqual(value['terminal_receipt']['os_exit_code'],0)
        self.assertEqual(value['terminal_receipt']['kind'],'native_parent_wait')
        self.assertTrue(value['terminal_receipt']['os_exit_code_known'])
        self.assertEqual(self.registry.get(self.job.id).status,'done')

    def test_nonzero_seven_and_old_end_never_become_done(self):
        (self.root/'log.native').write_text('End\n[ready]\n')
        process=self.spawn('seven');process.wait(timeout=8)
        self.assertEqual(self.read()['terminal_receipt']['os_exit_code'],7)
        self.assertEqual(self.registry.get(self.job.id).status,'failed')
        for _ in range(2):self.assertEqual(self.registry.get(self.job.id).status,'failed')

    def test_zero_without_worker_result_is_failure(self):
        process=self.spawn('missing_result');process.wait(timeout=8)
        self.assertEqual(self.read()['phase'],'failed')
        self.assertEqual(self.read()['terminal_receipt']['os_exit_code'],0)

    def test_terminating_window_does_not_clear_identity_or_finish_early(self):
        process=self.spawn('hold_signal');self.until(lambda:(self.root/'entered').exists())
        native.request_stop(self.registry,self.job.id,self.value['token'],'cancelled')
        self.until(lambda:(self.root/'signal-pending').exists())
        current=self.registry.get(self.job.id)
        self.assertEqual(current.status,'running');self.assertIsNotNone(current.process_pid)
        self.assertEqual(current.native_execution['phase'],'terminating')
        self.assertNotIn('terminal_receipt',current.native_execution)
        from core import case_access
        from fastapi import HTTPException
        with patch.object(jobs,'_REGISTRY',self.registry):
            with self.assertRaises(HTTPException):case_access.check_idle(self.root)
        with self.assertRaises(ValueError):self.registry.finish(self.job.id,0)
        (self.root/'allow-signal').touch();process.wait(timeout=8)
        self.assertEqual(self.read()['terminal_receipt']['os_exit_code'],-signal.SIGKILL)
        self.assertEqual(self.registry.get(self.job.id).status,'failed')

    def test_dead_supervisor_with_live_api_owner_is_unknown_then_failed_null(self):
        process=self.spawn('hold');self.until(lambda:(self.root/'entered').exists())
        (self.root/'log.native').write_text('End\n[ready]\n')
        process.kill();process.wait(timeout=5)
        self.until(lambda:self.registry.get(self.job.id).status=='failed')
        current=self.registry.get(self.job.id)
        self.assertEqual(current.owner_pid,os.getpid())
        self.assertIsNone(current.return_code)
        self.assertFalse(current.native_execution['terminal_receipt']['worker_reaped'])
        self.assertEqual(current.native_execution['terminal_receipt']['kind'],'native_group_exit_observation')
        self.assertFalse(current.native_execution['terminal_receipt']['os_exit_code_known'])
        self.assertNotEqual(current.native_execution['phase'],'done')

    def test_leader_exited_but_descendant_keeps_job_nonterminal(self):
        process=self.spawn('descendant');self.until(lambda:(self.root/'descendant').exists())
        self.until(lambda:evidence.identity(self.read()['worker']['pid'])['state']=='Z')
        self.assertIsNone(process.poll());self.assertNotIn('terminal_receipt',self.read())
        self.assertEqual(self.registry.get(self.job.id).status,'running')
        (self.root/'release-child').touch();self.assertEqual(process.wait(timeout=8),0)
        self.assertTrue(self.read()['terminal_receipt']['group_gone'])

    def test_before_ack_and_duplicate_claim_cannot_spawn(self):
        process=self.spawn('hold',ack=False);time.sleep(.2)
        self.assertFalse((self.root/'entered').exists());self.assertFalse(self.read()['worker_spawn_intent'])
        native.ack_supervisor(self.registry,self.job.id,self.value['token'],evidence.identity(process.pid))
        self.until(lambda:(self.root/'entered').exists())
        worker=self.read()['worker']['pid'];duplicate=self.spawn('hold',ack=False)
        duplicate.wait(timeout=5);self.assertEqual(self.read()['worker']['pid'],worker)
        self.assertIsNone(process.poll())
        (self.root/'release-child').touch();process.wait(timeout=8)

    def test_pid_reuse_unknown_does_not_finish_or_signal(self):
        native.update(self.registry,self.job.id,self.value['token'],lambda state:state.update(api_ack=True,
            supervisor={'pid':99999999,'start_ticks':1},worker_spawn_intent=True,worker={'pid':88888888}))
        with patch.object(evidence,'group',return_value={'state':'unknown'}):current=self.registry.get(self.job.id)
        self.assertEqual(current.status,'running')
        self.assertEqual(native.projection(current)['state'],'observation_unknown')
        self.assertTrue(native.projection(current)['blocking'])
        with self.assertRaises(ValueError):native.finish(self.registry,self.job.id,self.value['token'],
            {'outcome':'failed','os_exit_code':None,'worker_reaped':False})

    def test_deadline_stops_real_worker_group(self):
        native.update(self.registry,self.job.id,self.value['token'],lambda state:state.update(deadline=time.monotonic()+.8))
        process=self.spawn('hold');process.wait(timeout=8)
        self.assertEqual(self.read()['phase'],'failed')
        self.assertEqual(self.read()['terminal_receipt']['os_exit_code'],-signal.SIGKILL)
        self.assertTrue(self.read()['terminal_receipt']['group_gone'])

    def test_resources_are_kernel_values_not_requested_and_terminal_is_immutable(self):
        process=self.spawn('hold');self.until(lambda:self.read().get('resources'))
        value=self.read();self.assertEqual(value['worker_rlimits']['address_space'],[512*1024**2]*2)
        self.assertEqual(value['resources']['rlimits']['address_space']['soft'],str(512*1024**2))
        self.assertEqual(value['supervisor_rlimits']['address_space'],[512*1024**2]*2)
        self.assertEqual(value['resources']['cgroup']['effective_host_limit'],'unknown')
        self.assertEqual(value['resources']['affinity']['cpus'],sorted(os.sched_getaffinity(0)))
        (self.root/'release-child').touch();process.wait(timeout=8)
        before=self.read()['terminal_receipt']
        native.update(self.registry,self.job.id,self.value['token'],lambda state:state.update(phase='running'))
        self.assertEqual(self.read()['terminal_receipt'],before)
        self.assertEqual(self.read()['phase'],'done')

    def test_stopped_supervisor_deadline_is_unknown_and_case_stays_busy(self):
        native.update(self.registry,self.job.id,self.value['token'],lambda state:state.update(deadline=time.monotonic()+3))
        process=self.spawn('hold');self.until(lambda:(self.root/'entered').exists())
        os.kill(process.pid,signal.SIGSTOP)
        try:
            self.until(lambda:evidence.group(self.read()['worker'])['state']=='gone')
            current=self.registry.get(self.job.id)
            self.assertEqual(current.status,'running')
            self.assertEqual(native.projection(current)['state'],'observation_unknown')
            self.assertTrue(native.projection(current)['blocking'])
            self.assertNotIn('terminal_receipt',current.native_execution)
        finally:os.kill(process.pid,signal.SIGCONT)
        process.wait(timeout=8)
        self.assertEqual(self.read()['terminal_receipt']['os_exit_code'],-signal.SIGKILL)

    def test_late_cancel_preserves_parent_wait_zero_and_chooses_failed_atomically(self):
        process=self.spawn('finish_barrier');self.until(lambda:(self.root/'before-terminal').exists())
        native.request_stop(self.registry,self.job.id,self.value['token'],'cancelled')
        self.assertNotIn('terminal_receipt',self.read())
        (self.root/'allow-terminal').touch();self.assertEqual(process.wait(timeout=8),1)
        current=self.read();self.assertEqual(current['phase'],'failed')
        self.assertEqual(current['terminal_receipt']['os_exit_code'],0)
        self.assertTrue(current['terminal_receipt']['os_exit_code_known'])
        self.assertEqual(current['terminal_receipt']['reason'],'cancelled')
        before=current['terminal_receipt']
        native.request_stop(self.registry,self.job.id,self.value['token'],'other-late-reason')
        self.assertEqual(self.read()['terminal_receipt'],before)

    def test_concurrent_stop_and_result_updates_do_not_lose_control_state(self):
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            first=pool.submit(native.request_stop,self.registry,self.job.id,self.value['token'],'cancelled')
            second=pool.submit(native.update,self.registry,self.job.id,self.value['token'],lambda state:state.update(worker_result={'complete':True}))
            first.result();second.result()
        current=self.read();self.assertEqual(current['stop_reason'],'cancelled')
        self.assertTrue(current['worker_result']['complete'])
        with self.assertRaises(ValueError):native.finish(self.registry,self.job.id,self.value['token'],
            {'outcome':'done','worker_reaped':True,'os_exit_code':0})

    def test_operation_rows_does_not_finish_native_from_worker_or_old_log(self):
        from core import plugin_workspace as store
        process=self.spawn('hold');self.until(lambda:(self.root/'entered').exists())
        with patch.object(jobs,'_REGISTRY',self.registry),patch.dict(os.environ,{'PREPFOAM_PLUGIN_DB':str(self.root/'plugin.db')}):
            with store.db() as connection:
                store.put(connection,'operation','inert-operation',{'job_id':self.job.id,'identity_id':'owner','status':'started','at':time.time()})
            process.kill();process.wait(timeout=5)
            (self.root/'log.native').write_text('End\n[ready]\n')
            rows=store.operation_rows('owner')
            self.assertIn(rows[0]['status'],('observation_unknown','failed'))
            self.until(lambda:self.registry.get(self.job.id).status=='failed')
            self.assertIsNone(self.registry.get(self.job.id).return_code)

    def test_stale_pre_ack_observation_cannot_finish_fresh_supervisor_claim(self):
        old=self.read()
        native.update(self.registry,self.job.id,self.value['token'],lambda state:state.update(api_ack=True,phase='preparing'))
        current=native.finish(self.registry,self.job.id,self.value['token'],
            {'outcome':'failed','worker_reaped':False,'os_exit_code':None,'reason':'stale observation'},expected_version=old['version'])
        self.assertEqual(current['phase'],'preparing')
        self.assertNotIn('terminal_receipt',current)

    def test_legacy_jobs_listing_does_not_expose_native_control_record(self):
        from core import solver_job_views
        with patch.object(jobs,'_REGISTRY',self.registry):
            payload=solver_job_views.all_jobs_payload()
        self.assertNotIn('native_execution',payload['jobs'][0])


if __name__=='__main__':unittest.main()
