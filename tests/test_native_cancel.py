from pathlib import Path
import signal
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).parents[1]/'backend'))
from fastapi import HTTPException
from api import codex_bridge as bridge
from core import native_supervision as native,process_evidence as evidence


@unittest.skipUnless(sys.platform=='linux','POSIX cancellation contracts')
class NativeCancelTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.case=str(Path(self.temp.name).resolve())
        self.sup={'pid':333,'start_ticks':4,'pgid':333,'session_id':333,'boot_id':'fixture','state':'S'}
        self.value={'token':'execution-token','supervisor':self.sup}
        self.job = bridge.jobs.JobRecord(
            id='job-id', status='running', case_path=self.case, started_at=1,
            log_path=str(Path(self.case) / 'log'), extra={'kind': 'native-startup'},
            native_execution=self.value,
        )
        self.info=SimpleNamespace(command='python native_startup_job.py job-id execution-token',cwd=self.case)
        for target,name,options in [(bridge,'owned_job',{'return_value':self.job}),
                (evidence,'identity',{'return_value':dict(self.sup)}),(bridge.jobs,'_process_info',{'return_value':self.info}),
                (native,'request_stop',{}),(bridge.os,'kill',{}),(bridge.os,'killpg',{})]:
            mock=patch.object(target,name,**options);setattr(self,name,mock.start());self.addCleanup(mock.stop)
        self.request_stop.return_value={'phase':'terminating'}

    def test_owned_supervisor_cancel_records_intent_before_sigterm(self):
        ordered=Mock();ordered.attach_mock(self.request_stop,'stop');ordered.attach_mock(self.kill,'signal')
        self.assertEqual(bridge.cancel('job-id',{})['status'],'cancellation_requested')
        self.assertEqual([call[0] for call in ordered.mock_calls],['stop','signal'])
        self.kill.assert_called_once_with(333,signal.SIGTERM);self.killpg.assert_not_called()

    def test_wrong_role_or_cwd_cannot_signal(self):
        self.info.command='python unrelated.py'
        with self.assertRaises(HTTPException):bridge.cancel('job-id',{})
        self.kill.assert_not_called();self.killpg.assert_not_called();self.request_stop.assert_not_called()

    def test_pid_reuse_cannot_signal(self):
        self.identity.return_value={**self.sup,'start_ticks':999}
        with self.assertRaises(HTTPException):bridge.cancel('job-id',{})
        self.kill.assert_not_called();self.killpg.assert_not_called()

    def test_ownership_denied_before_any_process_observation(self):
        self.owned_job.side_effect=HTTPException(403,'denied')
        with self.assertRaises(HTTPException):bridge.cancel('job-id',{})
        self.identity.assert_not_called();self.kill.assert_not_called();self.killpg.assert_not_called()

    def test_missing_supervisor_can_only_cancel_verified_bound_group(self):
        self.identity.return_value=None
        self.value['worker']={'pgid':444}
        self._process_info.return_value=SimpleNamespace(cwd=self.case+'/owned-run',command='inert-child')
        with patch.object(evidence,'group',return_value={'safe_to_signal':True,'state':'live','members':[{'pid':445}]}):
            bridge.cancel('job-id',{})
        self.kill.assert_not_called();self.killpg.assert_called_once_with(444,signal.SIGKILL)


if __name__=='__main__':unittest.main()
