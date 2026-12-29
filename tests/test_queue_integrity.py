"""Real inert Linux process groups; temporary state is never used for CFD."""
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

from scripts import benchmark_rank_scheduler as scheduler

ROOT = Path(__file__).resolve().parents[1]


class QueueIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.state = self.root / 'state'
        self.processes = []
        self.environment = patch.dict(os.environ, {'PREPFOAM_RANK_STATE': str(self.state),
            'PREPFOAM_PHYSICAL_CORES': '1', 'PREPFOAM_RANK_LIMIT': '1'})
        self.environment.start()
        self.guard = patch.object(scheduler, 'resource_guard', return_value={})
        self.guard.start()
        self.external = patch.object(scheduler, 'external_mpi_processes', return_value=[])
        self.external.start()
        self.runner = self.root / 'runner.py'
        self.runner.write_text(f'''import os,sys
sys.path.insert(0, {str(ROOT)!r})
from scripts import benchmark_rank_scheduler as scheduler
scheduler.resource_guard=lambda *args: {{}}
scheduler.external_mpi_processes=lambda: [{{'pid':int(os.environ['INERT_ADOPT_PID']), 'ppid':0, 'command':'mpirun', 'args':'mpirun -np 1 inert-fixture'}}] if os.environ.get('INERT_ADOPT_PID') else []
raise SystemExit(scheduler.main())
''')

    def tearDown(self):
        # Only identities owned by this inert fixture may be signalled.
        for lease in self.read().get('leases', []):
            guard = lease.get('process_guard')
            observed = scheduler.process_group_observation(guard)
            if observed.get('safe_to_signal'):
                try: os.killpg(guard['pgid'], signal.SIGKILL)
                except ProcessLookupError: pass
        for process in self.processes:
            if process.poll() is None:
                try: os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError: pass
            process.wait(timeout=5)
        self.external.stop()
        self.guard.stop()
        self.environment.stop()
        self.temporary.cleanup()

    def read(self):
        try: return json.loads((self.state / 'state.json').read_text())
        except FileNotFoundError: return {}

    def until(self, predicate, timeout=8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate(): return
            time.sleep(.02)
        self.fail('Inert process fixture condition timed out')

    def spawn(self, command, environment=None):
        process = subprocess.Popen(command, cwd=self.root, env=environment, start_new_session=True,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.processes.append(process)
        return process

    def run_inert(self, script, timeout=3, label='owned'):
        path = self.root / (label + '.py')
        path.write_text(script)
        return self.spawn([sys.executable, str(self.runner), 'run', '--ranks', '1', '--label', label,
            '--workdir', str(self.root), '--log', str(self.root / (label + '.log')), '--timeout', str(timeout),
            '--', sys.executable, str(path)])

    def assert_capacity_held(self):
        with self.assertRaises(TimeoutError):
            scheduler.RankLease(1, 'contender', self.root).acquire()

    def test_delayed_sigterm_keeps_reservation_until_real_group_exit(self):
        process = self.run_inert('''import signal,time
from pathlib import Path
def stop(*args):
 Path('term-seen').touch()
 while not Path('allow-exit').exists(): time.sleep(.01)
 raise SystemExit(23)
signal.signal(signal.SIGTERM,stop)
Path('ready').touch()
while True: time.sleep(.02)
''', timeout=.5)
        self.until(lambda: (self.root / 'term-seen').exists())
        state = self.read()
        request = next(r for r in state['requests'] if r['label'] == 'owned')
        self.assertEqual(request['state'], 'terminating')
        self.assertNotIn('exit_code', request)
        self.assertEqual(len(state['leases']), 1)
        self.assertIsNone(process.poll())
        self.assert_capacity_held()
        (self.root / 'allow-exit').touch()
        self.assertEqual(process.wait(timeout=8), 124)
        state = self.read()
        self.assertEqual(state['leases'], [])
        request = next(r for r in state['requests'] if r['label'] == 'owned')
        self.assertEqual(request['exit_code'], 124)
        expected = -signal.SIGTERM if Path('/usr/bin/time').is_file() else 23
        self.assertEqual(request['terminal_receipt']['leader_exit_code'], expected)
        self.assertTrue(request['terminal_receipt']['process_group_gone'])

    def test_leader_exit_does_not_release_live_descendant(self):
        process = self.run_inert('''import os,time
from pathlib import Path
if os.fork()==0:
 Path('descendant-ready').touch()
 while not Path('allow-exit').exists(): time.sleep(.01)
 os._exit(0)
os._exit(0)
''', timeout=5)
        self.until(lambda: (self.root / 'descendant-ready').exists())
        self.until(lambda: self.read().get('leases') and
            scheduler.process_identity(self.read()['leases'][0]['process_guard']['pid'])['state'] == 'Z')
        self.assertIsNone(process.poll())
        self.assert_capacity_held()
        (self.root / 'allow-exit').touch()
        self.assertEqual(process.wait(timeout=8), 0)
        self.assertEqual(self.read()['leases'], [])
        receipt = next(r for r in self.read()['requests'] if r['label'] == 'owned')['terminal_receipt']
        self.assertTrue(receipt['process_group_gone'])

    def test_real_nonzero_receipt_and_timeout_124_remain_terminal(self):
        process = self.run_inert('raise SystemExit(7)', label='nonzero')
        self.assertEqual(process.wait(timeout=8), 7)
        process = self.run_inert('import time;time.sleep(30)', timeout=.15, label='timeout')
        self.assertEqual(process.wait(timeout=8), 124)
        with scheduler.locked_state() as (_, state):
            for request in state['requests']: request['owner_pid'] = 99999999
        with scheduler.locked_state() as (_, state):
            rows = {r['label']: r for r in state['requests']}
            self.assertEqual(rows['nonzero']['exit_code'], 7)
            self.assertEqual(rows['timeout']['exit_code'], 124)
            self.assertEqual(rows['timeout']['state'], 'failed')
            self.assertEqual(state['leases'], [])

    def test_sigterm_ignoring_group_is_killed_before_reservation_release(self):
        process = self.run_inert('''import signal,time
from pathlib import Path
signal.signal(signal.SIGTERM,signal.SIG_IGN)
Path('ignore-ready').touch()
while True: time.sleep(.05)
''', timeout=.5, label='ignore-term')
        self.until(lambda: (self.root / 'ignore-ready').exists())
        self.until(lambda: any(r['state'] == 'terminating' for r in self.read().get('requests', [])))
        self.assert_capacity_held()
        self.assertEqual(process.wait(timeout=38), 124)
        request = next(r for r in self.read()['requests'] if r['label'] == 'ignore-term')
        self.assertTrue(request['terminal_receipt']['process_group_gone'])
        self.assertEqual(request['enforced_limits']['termination_grace_seconds'], 30)
        self.assertEqual(request['kill_signal'], signal.SIGKILL)
        self.assertEqual(self.read()['leases'], [])

    def test_owned_owner_exit_retains_live_group_until_observed_gone(self):
        owner = self.run_inert('''import time
from pathlib import Path
Path('owner-ready').touch()
while not Path('allow-exit').exists(): time.sleep(.01)
''', timeout=20, label='owner-exit')
        self.until(lambda: (self.root / 'owner-ready').exists())
        owner.kill(); owner.wait(timeout=5)
        self.assert_capacity_held()
        request = next(r for r in self.read()['requests'] if r['label'] == 'owner-exit')
        self.assertEqual(request['state'], 'monitor_ended')
        self.assertNotIn('exit_code', request)
        (self.root / 'allow-exit').touch()
        def group_gone():
            with scheduler.locked_state() as (_, state):
                return not state['leases']
        self.until(group_gone)
        request = next(r for r in self.read()['requests'] if r['label'] == 'owner-exit')
        self.assertIsNone(request['terminal_receipt']['exit_code'])

    def test_adopt_timeout_returns_without_kill_but_keeps_stable_reservation(self):
        # Two inert bookkeeping slots exercise used>0. All processes still inherit one real CPU.
        with patch.dict(os.environ, {'PREPFOAM_PHYSICAL_CORES': '2', 'PREPFOAM_RANK_LIMIT': '2'}):
            tracked = scheduler.RankLease(1, 'other-bookkeeping', self.root).acquire()
            external = self.spawn([sys.executable, '-c', "import time;from pathlib import Path;Path('external-ready').touch();\nwhile not Path('external-exit').exists():time.sleep(.01)"])
            self.until(lambda: (self.root / 'external-ready').exists())
            started = time.monotonic()
            monitor = self.spawn([sys.executable, str(self.runner), 'adopt', '--ranks', '1', '--label', 'adopted',
                '--workdir', str(self.root), '--log', str(self.root / 'adopt.log'), '--pid', str(external.pid),
                '--timeout', '.2', '--poll', '10'], {**os.environ, 'INERT_ADOPT_PID': str(external.pid)})
            self.assertEqual(monitor.wait(timeout=5), 124)
            self.assertLess(time.monotonic() - started, 3)
            self.assertIsNone(external.poll())
            state = self.read()
            lease = next(r for r in state['leases'] if r['label'] == 'adopted')
            self.assertEqual(lease['process_guard']['start_ticks'], scheduler.process_start_ticks(external.pid))
            self.assertEqual(lease['process_guard']['pgid'], external.pid)
            self.assertTrue(lease['process_guard']['release_requested'])
            self.assertEqual(next(r for r in state['requests'] if r['label'] == 'adopted')['state'], 'monitor_ended')
            self.assert_capacity_held()
            (self.root / 'external-exit').touch()
            external.wait(timeout=5)
            successor = scheduler.RankLease(1, 'after-external-exit', self.root).acquire()
            state = self.read()
            request = next(r for r in state['requests'] if r['label'] == 'adopted')
            self.assertEqual(request['reason'], 'guarded_group_exit_observed')
            self.assertIsNone(request['terminal_receipt']['exit_code'])
            successor.release()
            tracked.release()

    def test_unknown_guard_is_retained_and_legacy_dead_owner_still_expires(self):
        with scheduler.locked_state() as (_, state):
            state['leases'] = [
                {'lease_id': 'guarded', 'owner_pid': 99999999, 'ranks': 1, 'process_guard': {'start_ticks': None}},
                {'lease_id': 'legacy', 'owner_pid': 99999999, 'ranks': 1}]
            state['requests'] = [{'request_id': 'guarded', 'owner_pid': 99999999, 'state': 'running'}]
        with scheduler.locked_state() as (_, state):
            self.assertEqual([r['lease_id'] for r in state['leases']], ['guarded'])
            self.assertEqual(state['requests'][0]['state'], 'monitor_ended')
            self.assertEqual(state['requests'][0]['process_state'], 'unknown')
        self.assert_capacity_held()
        with patch.object(scheduler, 'process_identity', return_value={
                'pid': 123, 'start_ticks': 999, 'pgid': 123, 'session_id': 123, 'state': 'S'}):
            observed = scheduler.process_group_observation({'pid': 123, 'start_ticks': 1, 'pgid': 123, 'session_id': 123})
            self.assertEqual(observed['state'], 'unknown')
            self.assertFalse(observed['safe_to_signal'])

    def test_normal_adopt_exit_records_group_receipt_without_inventing_exit_code(self):
        external = self.spawn([sys.executable, '-c', 'import time;time.sleep(.3)'])
        arguments = type('Arguments', (), dict(ranks=1, label='normal-adopt', workdir=str(self.root),
            log=str(self.root / 'normal-adopt.log'), pid=external.pid, wait=0, timeout=2, poll=.02, manifest=None))()
        with patch.object(scheduler, 'external_mpi_processes', return_value=[{
            'pid': external.pid, 'ppid': os.getpid(), 'command': 'mpirun', 'args': 'mpirun -np 1 inert-fixture'}]):
            self.assertEqual(scheduler.monitor_adopted(arguments), 0)
        external.wait(timeout=5)
        request = next(r for r in self.read()['requests'] if r['label'] == 'normal-adopt')
        self.assertEqual(request['state'], 'released')
        self.assertEqual(request['terminal_receipt']['kind'], 'group_exit_observation')
        self.assertIsNone(request['terminal_receipt']['exit_code'])
        self.assertEqual(self.read()['leases'], [])

    def test_disabled_command_timeout_is_not_reported_as_zero_second_enforcement(self):
        process = self.run_inert('raise SystemExit(0)', timeout=0, label='no-timeout')
        self.assertEqual(process.wait(timeout=8), 0)
        request = next(r for r in self.read()['requests'] if r['label'] == 'no-timeout')
        self.assertFalse(request['enforced_limits']['timeout_enabled'])
        self.assertIsNone(request['enforced_limits']['command_timeout_seconds'])

    def test_same_group_adoption_is_unsupported_without_signalling_external(self):
        external = subprocess.Popen([sys.executable, '-c', 'import time;time.sleep(20)'], cwd=self.root)
        try:
            self.assertEqual(os.getpgid(external.pid), os.getpgrp())
            arguments = type('Arguments', (), dict(ranks=1, label='same-group', workdir=str(self.root),
                log=str(self.root / 'same-group.log'), pid=external.pid, wait=0, timeout=0, poll=10, manifest=None))()
            started = time.monotonic()
            with patch.object(scheduler, 'external_mpi_processes', return_value=[{
                    'pid': external.pid, 'ppid': os.getpid(), 'command': 'mpirun', 'args': 'mpirun -np 1 inert-fixture'}]):
                with self.assertRaises(scheduler.UnsupportedProcessGroup): scheduler.monitor_adopted(arguments)
            self.assertLess(time.monotonic() - started, 2)
            self.assertIsNone(external.poll())
            self.assertEqual(self.read()['leases'], [])
            request = next(r for r in self.read()['requests'] if r['label'] == 'same-group')
            self.assertEqual(request['state'], 'unsupported')
            self.assertIn('isolated external process group', request['reason'])
        finally:
            external.terminate()
            external.wait(timeout=5)


if __name__ == '__main__': unittest.main()
