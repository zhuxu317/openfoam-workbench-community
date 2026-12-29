#!/usr/bin/env python3
"""Detached, bounded worker reusing the Workbench blockMesh backend."""
import os
from pathlib import Path
import resource
import signal
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from core import jobs


def main():
    if len(sys.argv) in (3,4):
        if len(sys.argv)==4 and sys.argv[3]!='--worker':raise SystemExit('Invalid fixed mesh worker mode')
        job_id,token=sys.argv[1:3];job=jobs.get(job_id)
        if not job or job.extra.get('kind')!='plugin-blockmesh' or job.extra.get('managed_admission') is not True:
            raise SystemExit('Unknown approved managed mesh task')
        value=job.native_execution
        if not value or value.get('token')!=token or not value.get('managed_admission_id'):raise SystemExit('Mesh execution token mismatch')
        from core.native_supervision import supervisor,worker
        return worker(jobs._REGISTRY,job_id,token) if len(sys.argv)==4 else supervisor(jobs._REGISTRY,job_id,token)
    if len(sys.argv)!=2:raise SystemExit('Existing owned mesh task required')
    job_id = sys.argv[1]
    job = jobs.get(job_id)
    if not job or job.extra.get('kind') != 'plugin-blockmesh':
        raise SystemExit('Unknown owned mesh job')
    if job.extra.get('managed_admission') is True:
        raise SystemExit('Managed mesh requires its supervisor execution token; no legacy dispatch')
    # All child utilities share this worker's new process group, never another Case's.
    def stop(signum, frame):
        jobs.finish(job_id, -1, 'cancelled' if signum == signal.SIGTERM else '120 s wall-time limit reached')
        os.killpg(os.getpgrp(), signal.SIGKILL)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGALRM, stop)
    signal.alarm(120)
    resource.setrlimit(resource.RLIMIT_CPU, (100, 110))
    resource.setrlimit(resource.RLIMIT_AS, (3 * 1024**3, 3 * 1024**3))
    try:
        from core import case_access
        case_access.check_revision(Path(job.case_path), job.extra['input_revision'])
        jobs.update_extra(job_id, stage='meshing')
        os.environ['PREPFOAM_MESH_JOB_ID'] = job_id
        from api.blockmesh import generate_mesh, GenerateRequest
        print('[stage] blockMesh recipe and strict checkMesh; one rank, 120 s limit.', flush=True)
        result = generate_mesh(GenerateRequest(case_path=job.case_path, confirm=True))
        manifest = result.get('state', {}).get('last_mesh_manifest')
        if manifest:
            check_log = Path(job.case_path) / Path(manifest).parent / 'log.checkMesh'
            if check_log.is_file():
                print(check_log.read_text(errors='replace')[-10000:], flush=True)
        jobs.update_extra(job_id, result=result)
        jobs.update_extra(job_id, stage='completed')
        print('[ready] Mesh generation and strict checkMesh completed.', flush=True)
        jobs.finish(job_id, 0)
    except Exception as exc:
        detail = getattr(exc, 'detail', str(exc))
        print(f'[error] {detail}', flush=True)
        jobs.finish(job_id, 1, str(detail)[-4000:])
    finally:
        signal.alarm(0)


if __name__ == '__main__':
    raise SystemExit(main())
