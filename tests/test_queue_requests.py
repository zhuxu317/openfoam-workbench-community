import json,os,tempfile,unittest,threading,time
from pathlib import Path
from unittest.mock import patch
from scripts import benchmark_rank_scheduler as scheduler

class QueueRequestTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.env=patch.dict(os.environ,{'PREPFOAM_RANK_STATE':self.tmp.name,'PREPFOAM_PHYSICAL_CORES':'4','PREPFOAM_RANK_LIMIT':'4'})
        self.env.start()
        self.guard=patch.object(scheduler,'resource_guard',return_value={'available_memory_bytes':999});self.guard.start()
        self.external=patch.object(scheduler,'external_mpi_processes',return_value=[]);self.external.start()
    def tearDown(self):
        self.external.stop();self.guard.stop();self.env.stop();self.tmp.cleanup()
    def state(self):return json.loads((Path(self.tmp.name)/'state.json').read_text())
    def test_waiting_observable_under_contention_then_acquired(self):
        first=scheduler.RankLease(4,'one',Path(self.tmp.name)).acquire()
        second=scheduler.RankLease(1,'two',Path(self.tmp.name),wait_seconds=3)
        errors=[]
        def work():
            try:second.acquire()
            except Exception as e:errors.append(e)
        thread=threading.Thread(target=work);thread.start()
        deadline=time.monotonic()+2
        while time.monotonic()<deadline:
            rows=self.state().get('requests',[])
            if any(r['request_id']==second.lease_id and r['state']=='queued' for r in rows):break
            time.sleep(.01)
        else:self.fail('No queued observation')
        first.release();thread.join(4);self.assertFalse(thread.is_alive());self.assertFalse(errors)
        self.assertEqual(next(r for r in self.state()['requests'] if r['request_id']==second.lease_id)['state'],'running')
        second.release()
    def test_rejection_timeout_and_resource_failure_distinct(self):
        with self.assertRaises(ValueError):scheduler.RankLease(5,'over',Path(self.tmp.name)).acquire()
        first=scheduler.RankLease(4,'full',Path(self.tmp.name)).acquire()
        with self.assertRaises(TimeoutError):scheduler.RankLease(1,'wait',Path(self.tmp.name)).acquire()
        first.release()
        with patch.object(scheduler,'resource_guard',side_effect=RuntimeError('low memory')):
            with self.assertRaises(RuntimeError):scheduler.RankLease(1,'memory',Path(self.tmp.name)).acquire()
        states={r['label']:r['state'] for r in self.state()['requests']}
        self.assertEqual((states['over'],states['wait'],states['memory']),('rejected','queue_timeout','resource_unavailable'))
    def test_expired_request_preserved_unknown_and_known_capacity_state_enrolls(self):
        path=Path(self.tmp.name)/'state.json';path.write_text(json.dumps({'schema_version':1,'rank_limit':4,'leases':[],'events':[]}))
        with scheduler.locked_state() as (_,state):state['requests'].append({'request_id':'gone','state':'queued','owner_pid':99999999})
        with scheduler.locked_state() as (_,state):self.assertEqual(state['requests'][0]['state'],'owner_exited')
        self.assertEqual(self.state()['rank_limit'],4)
    def test_terminal_nonzero_and_timeout_never_revive_after_owner_exit(self):
        import argparse,sys
        for code,command,timeout in [(7,[sys.executable,'-c','raise SystemExit(7)'],2),(124,[sys.executable,'-c','import time;time.sleep(2)'],.02)]:
            args=argparse.Namespace(command=command,workdir=self.tmp.name,log=str(Path(self.tmp.name)/f'log{code}'),ranks=1,label=f'exit{code}',wait=0,timeout=timeout,manifest=None)
            self.assertEqual(scheduler.run_controlled(args),code)
        with scheduler.locked_state() as (_,state):
            for row in state['requests']:row['owner_pid']=99999999
        with scheduler.locked_state() as (_,state):
            self.assertEqual([r['state'] for r in state['requests']],['failed','failed'])
            self.assertEqual([r['exit_code'] for r in state['requests']],[7,124])
            self.assertEqual(state['requests'][1]['reason'],'wall_timeout')
    def test_reused_pid_marks_old_active_request_unknown(self):
        lease=scheduler.RankLease(1,'token',Path(self.tmp.name)).acquire()
        with scheduler.locked_state() as (_,state):
            row=next(r for r in state['requests'] if r['request_id']==lease.lease_id)
            self.assertIsNotNone(row['owner_start_ticks'])
            row['owner_start_ticks']=-1
        with scheduler.locked_state() as (_,state):
            self.assertEqual(next(r for r in state['requests'] if r['request_id']==lease.lease_id)['state'],'owner_exited')
        lease.release()

if __name__=='__main__':unittest.main()
