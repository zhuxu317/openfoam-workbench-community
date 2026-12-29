import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import importlib.util
import sys
spec=importlib.util.spec_from_file_location('compute_queue',Path(__file__).parents[1]/'backend/core/compute_queue.py')
module=importlib.util.module_from_spec(spec);sys.modules['compute_queue']=module;spec.loader.exec_module(module)
snapshot,job_execution=module.snapshot,module.job_execution


class QueueObservationTests(unittest.TestCase):
    def test_missing_and_legacy_snapshots_do_not_invent_capacity_or_queue(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'PREPFOAM_RANK_STATE':directory}):
            root=Path(directory);case=root/'case'
            self.assertEqual(snapshot(root,case)['state'],'unknown')
            (root/'state.json').write_text(json.dumps({'leases':[]}))
            before=(root/'state.json').read_bytes()
            result=snapshot(root,case)
            self.assertEqual(result['queue_visibility'],'unknown')
            self.assertEqual(result['state'],'unknown')
            self.assertEqual(before,(root/'state.json').read_bytes())

    def test_real_queue_receipts_scoped_and_nonzero_terminal_preserved(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'PREPFOAM_RANK_STATE':directory}),patch('compute_queue.alive',return_value=True):
            root=Path(directory);case=root/'case'
            rows=[{'request_id':'wait','owner_pid':123,'workdir':str(case),'ranks':1,'state':'queued'}, {'request_id':'fail','owner_pid':123,'workdir':str(case),'ranks':1,'state':'failed','exit_code':124,'log':'actual/log'}, {'request_id':'foreign','owner_pid':123,'workdir':str(root/'other'),'ranks':1,'state':'queued'}]
            (root/'state.json').write_text(json.dumps({'rank_limit':4,'leases':[{'owner_pid':123,'ranks':4}],'requests':rows}))
            result=snapshot(root,case)
            self.assertEqual(result['state'],'queued_capacity')
            self.assertEqual([r['request_id'] for r in result['requests']],['wait','fail'])
            self.assertEqual(result['requests'][1]['exit_code'],124)
            self.assertEqual(snapshot(root,case,5)['state'],'resource_unavailable')

    def test_dead_owner_is_unknown_not_success_or_available(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'PREPFOAM_RANK_STATE':directory}),patch('compute_queue.alive',return_value=False):
            root=Path(directory);case=root/'case'
            (root/'state.json').write_text(json.dumps({'rank_limit':4,'leases':[{'owner_pid':123,'ranks':4}],'requests':[{'request_id':'dead','owner_pid':123,'workdir':str(case),'state':'running'}]}))
            result=snapshot(root,case)
            self.assertEqual(result['state'],'unknown')
            self.assertEqual(result['requests'][0]['state'],'owner_exited')

    def test_job_dispatch_is_preparation_not_resource_queue(self):
        record=SimpleNamespace(extra={'stage':'queued','plan':{'limits':{'wall_seconds':120}}},status='running',log_path='actual/log',mpi_ranks=1,return_code=None,error=None,finished_at=None)
        value=job_execution(record)
        self.assertEqual(value['state'],'preparing')
        self.assertEqual(value['requested_limits']['wall_seconds'],120)
        self.assertIsNone(value['enforced_limits'])
    def test_reused_pid_does_not_preserve_old_waiter(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'PREPFOAM_RANK_STATE':directory}),patch('compute_queue.os.kill'),patch.object(Path,'is_file',return_value=True):
            # Direct process identity inspection uses a proc fixture with a different start tick.
            stat='1 (worker) S '+' '.join(['0']*18+['999'])
            with patch.object(Path,'read_text',return_value=stat):
                self.assertFalse(module.alive(1,123))

if __name__=='__main__':unittest.main()
