"""Inert test runner only; production entry never imports or selects this file."""
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'backend'))
from core import jobs,native_supervision as native,process_evidence as evidence

role,job_id,token,scenario=sys.argv[1:]
if role=='supervisor':
    if scenario=='hold_signal':
        actual_kill=os.killpg
        def delayed(group,signum):
            Path('signal-pending').touch()
            while not Path('allow-signal').exists():time.sleep(.01)
            actual_kill(group,signum)
        native.os.killpg=delayed
    if scenario=='finish_barrier':
        actual_finish=native.finish
        def delayed_finish(registry,job_id,token,receipt):
            if receipt.get('worker_reaped') and receipt.get('os_exit_code')==0:
                Path('before-terminal').touch()
                while not Path('allow-terminal').exists():time.sleep(.01)
            return actual_finish(registry,job_id,token,receipt)
        native.finish=delayed_finish
    def factory():
        return subprocess.Popen([sys.executable,__file__,'worker',job_id,token,scenario],start_new_session=True)
    raise SystemExit(native.supervisor(jobs._REGISTRY,job_id,token,factory))

if scenario=='hold_signal':
    # A raw inert child lets the test hold signal delivery, independently of the production worker watchdog.
    me=evidence.identity(os.getpid())
    while not evidence.same(native.read(jobs._REGISTRY,job_id).get('worker'),me):time.sleep(.01)
    native.apply_limits(native.read(jobs._REGISTRY,job_id)['limits'])
    native.update(jobs._REGISTRY,job_id,token,lambda state:state.update(worker_ready=True))
    while not native.read(jobs._REGISTRY,job_id).get('execution_ready'):time.sleep(.01)
    Path('entered').touch()
    while True:time.sleep(.02)

def work():
    Path('entered').touch()
    if scenario=='seven':raise SystemExit(7)
    if scenario=='missing_result':os._exit(0)
    if scenario=='descendant':
        if os.fork()==0:
            Path('descendant').touch()
            while not Path('release-child').exists():time.sleep(.01)
            os._exit(0)
        return
    if scenario in ('zero','finish_barrier'):return
    while not Path('release-child').exists():time.sleep(.02)

raise SystemExit(native.worker(jobs._REGISTRY,job_id,token,work))
