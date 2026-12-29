"""Existing typed native routes/ownership with explicit mocked deployment. No worker launch."""
import copy
import gc
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

from tests import test_native_startup as native_fixture
from core import jobs,managed_native as managed,native_startup as startup,native_supervision as supervision
from core import plugin_workspace as store
from api import codex_bridge as bridge
from fastapi import HTTPException


class ManagedNativeApiTests(unittest.TestCase):
    setUp=native_fixture.NativeStartupTests.setUp
    write=native_fixture.NativeStartupTests.write

    def deployment(self):
        profile={'ranks':1,'memory_min_mib':512,'memory_max_mib':2560,'swap_max_bytes':0}
        def available(limits):
            allowed=limits['memory_mb']<=2560
            return {'state':'available' if allowed else 'resource_unavailable','reason':'reviewed_profile' if allowed else 'Requested memory exceeds profile',
                'can_queue':allowed,'profile':profile,'host_id':'pserver','policy_id':'policy','policy_revision':1,'pool_id':'pool',
                'implementation_revision':'reviewed','budget':managed.NativeBudget(120,8,10,limits['wall_seconds'],10,5,5,limits['memory_mb']).public()}
        runtime=SimpleNamespace(validate=Mock(),registry_path=jobs._REGISTRY.db_path.resolve(),transport=SimpleNamespace(registry_path=jobs._REGISTRY.db_path.resolve()),semantics=SimpleNamespace(boot_id='boot'),host_id='pserver',canonical_source_sha256='a'*64,
            policy=SimpleNamespace(policy_id='policy',revision=1,pool_id='pool'),implementation_revision='reviewed',
            budget=lambda limits:managed.NativeBudget(120,8,10,limits['wall_seconds'],10,5,5,limits['memory_mb']))
        fake_thread=Mock();fake_thread.is_alive.return_value=True
        patches=[patch.object(managed,'availability',side_effect=available),patch.object(managed,'_RUNTIME',runtime),
            patch.object(managed,'_OWNERS',{}),patch.object(managed.threading,'Thread',return_value=fake_thread),
            patch.object(store,'resolve_case',return_value=self.case)]
        for item in patches:item.start();self.addCleanup(item.stop)
        self.addCleanup(gc.collect)
        return fake_thread

    def request(self,memory=2048):
        command=startup.Command(mode='start',memory_mb=memory);reviewed=startup.plan(self.case,command)
        return {'case_id':'native-case','expected_revision':reviewed['input_revision'],'request_id':'managed-once',
            'action':{'kind':'native_startup','command':{**command.model_dump(),'preview_hash':reviewed['preview_hash']}},
            'preview':False,'confirm':True}

    def test_default4096_rejected_and_explicit2048_uses_managed_owner_once(self):
        thread=self.deployment()
        with self.assertRaises(HTTPException) as error:startup.operate('owner',self.request(4096))
        self.assertEqual(422,error.exception.status_code);self.assertEqual([],jobs.all_jobs())
        request=self.request(2048);first=startup.operate('owner',request);again=startup.operate('owner',request)
        self.assertEqual(first,again);self.assertEqual('queued',first['status']);thread.start.assert_called_once_with()
        job=jobs.get(first['job_id']);self.assertTrue(job.extra['managed_admission']);self.assertIsNone(job.native_execution)
        self.assertEqual(2048,job.managed_admission['requested_limits']['memory_mb'])
        self.assertEqual('confirmed',startup.status(self.case,job)['status'])
        self.assertTrue(startup.status(self.case,job)['blocking'])

    def test_managed_status_and_operations_get_do_not_reconcile_or_mutate(self):
        self.deployment();receipt=startup.operate('owner',self.request());job_id=receipt['job_id']
        before=managed.read(jobs._REGISTRY,job_id)
        with patch.object(supervision,'observe',side_effect=AssertionError('GET must be pure')),\
             patch.object(jobs,'_find_case_process',side_effect=AssertionError('No legacy End recovery')):
            first=bridge.job_status(job_id,{'identity_id':'owner'});second=bridge.job_status(job_id,{'identity_id':'owner'})
            rows=store.operation_rows('owner')
        self.assertEqual(first['status'],second['status']);self.assertTrue(first['blocking'])
        self.assertEqual('confirmed',rows[0]['status']);self.assertEqual(before,managed.read(jobs._REGISTRY,job_id))

    def test_queued_cancel_is_owned_intent_with_no_process_signal_or_worker(self):
        self.deployment();receipt=startup.operate('owner',self.request());job_id=receipt['job_id']
        with patch.object(bridge.os,'kill',side_effect=AssertionError('No queued signal')),\
             patch.object(bridge.os,'killpg',side_effect=AssertionError('No queued signal'),create=True):
            result=bridge.cancel(job_id,{'identity_id':'owner'})
        self.assertEqual('cancellation_requested',result['status']);self.assertIsNone(supervision.read(jobs._REGISTRY,job_id))
        record=managed.read(jobs._REGISTRY,job_id);self.assertEqual('cancelled',record['stop_reason'])
        self.assertIsNone(record.get('lease_id'));self.assertEqual('terminating',record['phase'])
        with self.assertRaises(HTTPException):bridge.cancel(job_id,{'identity_id':'other'})
        managed._OWNERS[job_id].finish_without_unit('cancelled','Fixture queued task never dispatched a unit')
        self.assertEqual('cancelled',bridge.cancel(job_id,{'identity_id':'owner'})['status'])

    def test_existing_revision_confirmation_preview_and_busy_guards_remain(self):
        self.deployment();request=self.request()
        for field,value in [('confirm',False),('expected_revision','0'*64)]:
            changed=copy.deepcopy(request);changed[field]=value
            with self.assertRaises(HTTPException):startup.operate('owner',changed)
        changed=copy.deepcopy(request);changed['action']['command']['preview_hash']='0'*64
        with self.assertRaises(HTTPException):startup.operate('owner',changed)
        self.assertEqual([],jobs.all_jobs())
        startup.operate('owner',request)
        another=copy.deepcopy(request);another['request_id']='second'
        with self.assertRaises(HTTPException):startup.operate('owner',another)
        self.assertEqual(1,len(jobs.all_jobs()))

    def test_dead_owner_thread_keeps_case_busy_even_when_api_pid_alive(self):
        thread=self.deployment();receipt=startup.operate('owner',self.request());job_id=receipt['job_id']
        thread.is_alive.return_value=False
        value=managed.read(jobs._REGISTRY,job_id)
        managed._update(jobs._REGISTRY,job_id,value['token'],lambda row:row.update(owner={'pid':__import__('os').getpid()},
            phase='running',rank_reservation={'state':'held','slots':1}))
        task=bridge.job_status(job_id,{'identity_id':'owner'})
        self.assertEqual('observation_unknown',task['status']);self.assertTrue(task['blocking'])
        self.assertEqual('running',jobs.get(job_id).status)

    def summary_fixture(self,phase):
        """Real Case summary/JobRegistry/lifecycle projection; no projection function is mocked."""
        import time
        thread=self.deployment();receipt=startup.operate('owner',self.request());job_id=receipt['job_id']
        record=jobs.get(job_id);value=record.managed_admission;now=time.monotonic()
        supervision.create_managed(jobs._REGISTRY,record,value['admission_id'],bootstrap_deadline=now+18,
            controller_deadline=now+8,overall_deadline=now+458)
        if phase=='cancelled':
            managed._OWNERS[job_id].finish_without_unit('cancelled','Fixture did not dispatch a unit')
        elif phase=='observation_unknown':
            thread.is_alive.return_value=False
            managed._update(jobs._REGISTRY,job_id,value['token'],lambda row:row.update(phase='worker_bootstrap',
                heartbeat_monotonic=now,owner={'pid':__import__('os').getpid()},rank_reservation={'state':'held','slots':1}))
        else:
            managed._update(jobs._REGISTRY,job_id,value['token'],lambda row:row.update(phase=phase,heartbeat_monotonic=now))
        self.assertIsNone(jobs.get(job_id).native_execution['deadline'])
        from core.case_check import saved_case_status
        direct=saved_case_status(self.case,{},record.extra['input_revision'],None)
        # workspace() only lists global host metadata; the Case binding/state/summary path below is real.
        with patch.object(store,'workspace',return_value={}):binding=store.state('native-case')
        self.assertEqual(direct['native_startup_task']['status'],binding['case_status']['native_startup_task']['status'])
        return binding['case_status']['native_startup_task']

    def test_case_summary_managed_bootstrap_with_none_native_deadline(self):
        task=self.summary_fixture('worker_bootstrap')
        self.assertEqual('worker_bootstrap',task['status']);self.assertTrue(task['execution']['blocking'])
        self.assertEqual('managed',task['execution']['queue_management'])

    def test_case_summary_managed_terminal_with_none_native_deadline(self):
        task=self.summary_fixture('cancelled')
        self.assertEqual('cancelled',task['status']);self.assertFalse(task['execution']['blocking'])
        self.assertEqual('managed_native_no_unit',task['execution']['terminal_receipt']['kind'])

    def test_case_summary_managed_unknown_with_none_native_deadline(self):
        task=self.summary_fixture('observation_unknown')
        self.assertEqual('observation_unknown',task['status']);self.assertTrue(task['execution']['blocking'])
        self.assertEqual('held',task['execution']['rank_reservation']['state'])


if __name__=='__main__':unittest.main()
