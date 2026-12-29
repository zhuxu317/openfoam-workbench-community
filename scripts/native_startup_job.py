#!/usr/bin/env python3
"""Fixed native supervisor/worker entry; lifecycle results require group-exit evidence."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from core import jobs
from core.native_supervision import supervisor, worker


def main():
    if len(sys.argv) not in (3, 4) or (len(sys.argv) == 4 and sys.argv[3] != '--worker'):
        raise SystemExit('Expected an existing approved job and its execution token')
    job_id, token = sys.argv[1:3]
    job = jobs.get(job_id)
    if not job or job.extra.get('kind') != 'native-startup': raise SystemExit('Unknown native startup job')
    value = job.native_execution
    if not value or value['token'] != token: raise SystemExit('Native execution token mismatch')
    return worker(jobs._REGISTRY, job_id, token) if len(sys.argv) == 4 else supervisor(jobs._REGISTRY, job_id, token)


if __name__ == '__main__': raise SystemExit(main())
