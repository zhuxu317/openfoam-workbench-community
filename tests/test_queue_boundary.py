"""Queue-only Case boundary and honest reservation metadata contracts."""
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'backend'))
from fastapi import HTTPException
from api import solver
from core import case_paths
from core.compute_queue import job_execution, snapshot


class QueueBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cases = self.root / 'cases'; self.cases.mkdir()
        self.case = self.cases / 'Case-A'; self.case.mkdir()
        (self.case / 'constant').mkdir(); (self.case / 'system').mkdir()
        (self.case / 'system/controlDict').write_text('application inert;')
        for target in (solver, case_paths):
            mock = patch.object(target, 'DEFAULT_CASES_ROOT', self.cases)
            mock.start(); self.addCleanup(mock.stop)
        mock = patch.dict(os.environ, {'PREPFOAM_RANK_STATE': str(self.root)})
        mock.start(); self.addCleanup(mock.stop)

    def test_container_outside_case_and_symlink_escape_are_rejected(self):
        for path in (self.cases, self.root):
            with self.assertRaises(HTTPException): solver.compute_queue(str(path))
        outside = self.root / 'outside'; outside.mkdir()
        (outside / 'constant').mkdir(); (outside / 'system').mkdir()
        (outside / 'system/controlDict').touch()
        link = self.cases / 'escape'; link.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(HTTPException): solver.compute_queue(str(link))

    def test_true_case_run_descendant_is_scoped_without_writing_snapshot(self):
        run = self.case / '.prepfoam/results/native/owned'
        state = {'rank_limit': 4, 'leases': [], 'requests': [
            {'request_id': 'owned', 'state': 'failed', 'ranks': 1, 'workdir': str(run), 'exit_code': 7},
            {'request_id': 'foreign', 'state': 'failed', 'ranks': 1, 'workdir': str(self.cases / 'Case-B')}]}
        path = self.root / 'state.json'; path.write_text(json.dumps(state))
        before = path.read_bytes()
        result = solver.compute_queue(str(self.case))
        self.assertEqual([r['request_id'] for r in result['requests']], ['owned'])
        self.assertEqual(result['entry_queue_management'], 'unsupported')
        self.assertEqual(before, path.read_bytes())

    def test_native_unsupported_legacy_uncorrelated_not_managed(self):
        record = SimpleNamespace(extra={'kind': 'native-startup', 'stage': 'queued'}, status='running',
            return_code=None, error=None, log_path='actual/log')
        self.assertEqual(job_execution(record)['queue_management'], 'unsupported')
        self.assertEqual(job_execution(record)['state'], 'observation_unknown')
        self.assertEqual(job_execution(record)['proof'], 'legacy_unknown')
        record.extra = {}
        self.assertEqual(job_execution(record)['queue_management'], 'uncorrelated')

    def test_guarded_owner_loss_still_counts_reserved_slots_not_cpu_enforcement(self):
        path = self.root / 'state.json'
        path.write_text(json.dumps({'rank_limit': 1, 'leases': [
            {'lease_id': 'held', 'owner_pid': 99999999, 'ranks': 1, 'process_guard': {'start_ticks': None}}],
            'requests': [{'request_id': 'held', 'lease_id': 'held', 'acquired_at': 'fixture', 'workdir': str(self.case),
                'ranks': 1, 'owner_pid': 99999999, 'state': 'terminating', 'enforced_limits': {'ranks': 1, 'command_timeout_seconds': 0}}]}))
        result = snapshot(self.root, self.case)
        self.assertEqual(result['state'], 'unknown')
        self.assertEqual(result['active_ranks'], 1)
        self.assertEqual(result['requests'][0]['state'], 'monitor_ended')
        self.assertEqual(result['requests'][0]['rank_reservation']['slots'], 1)
        self.assertNotIn('ranks', result['requests'][0]['enforced_limits'])
        self.assertIsNone(result['requests'][0]['enforced_limits']['command_timeout_seconds'])
        self.assertFalse(result['requests'][0]['enforced_limits']['timeout_enabled'])


if __name__ == '__main__': unittest.main()
