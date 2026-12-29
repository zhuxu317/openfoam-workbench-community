#!/usr/bin/env python3
"""Detached worker with a single owned process group and fixed execution bounds."""
import os
from pathlib import Path
import resource
import signal
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from core import jobs


def main():
    job_id=sys.argv[1]
    job=jobs.get(job_id)
    if not job or job.extra.get('kind')!='cht-verification':raise SystemExit('Unknown owned CHT job')
    def stop(signum,frame):
        jobs.finish(job_id,-1,'Cancelled' if signum==signal.SIGTERM else '120 second wall-time limit reached')
        os.killpg(os.getpgrp(),signal.SIGKILL)
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGALRM,stop);signal.alarm(120)
    resource.setrlimit(resource.RLIMIT_CPU,(100,110));resource.setrlimit(resource.RLIMIT_AS,(3*1024**3,3*1024**3))
    try:
        from core.cht_verification import run
        run(job_id);jobs.finish(job_id,0)
    except Exception as exc:
        print(str(getattr(exc,'detail',exc)),flush=True);jobs.finish(job_id,1,str(getattr(exc,'detail',exc))[-4000:])
    finally:signal.alarm(0)


if __name__=='__main__':main()
