"""One process-local, host-reviewed capability for the Ventola mesh recipe only."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time

from fastapi import HTTPException

from core import case_access, case_paths, channel_host, jobs, project_environment
from core import ventola_mesh as mesh
from core.case_documents import document_path
from core.channel_sandbox import VENTOLA_COMMANDS as COMMANDS, VENTOLA_LIMITS as LIMITS
from core.config import settings
from core.openfoam_compatibility import runtime_roots

_slot = threading.Lock()
_stops = {}
_review = None


def inspect(names):
    if not settings.prepfoam_openfoam_cht_root:
        raise ValueError('Configure the stock PREPFOAM_OPENFOAM_CHT_ROOT first.')
    root = Path(settings.prepfoam_openfoam_cht_root)
    return channel_host.inspect_deployment(names, root, 'v2306', COMMANDS, LIMITS,
                                           mesh.recipe(), 'scripts/ventola_service.py')


@dataclass(frozen=True)
class Review:
    names: tuple[str, ...]
    sha: str

    def verify(self):
        observed = inspect(self.names)
        if observed['review_sha256'] != self.sha:
            raise ValueError('Ventola deployment changed. Repeat the operator review.')
        return observed


def install(review):
    global _review
    if type(review) is not Review or _review is not None:
        raise ValueError('An independent Ventola deployment review is required.')
    review.verify()
    _review = review


def shutdown():
    global _review
    with case_access.operation_lock:
        _review = None
        for stop in _stops.values():
            stop.set()
    with _slot:
        pass


def _authorized(case):
    return _review and case.parent == case_paths.DEFAULT_CASES_ROOT and case.name in _review.names


def _runtime(case, review):
    if not _authorized(case) or review is not _review:
        raise ValueError('Operator permission expired.')
    approved = review.verify()
    record = project_environment.stored(case)
    if (not record or record['binding']['version'] != 'v2306'
            or runtime_roots().get(record['binding']['id']) != approved['root']):
        raise ValueError('The bound installation does not match the reviewed host.')
    project_environment.require_tool_runtime(case, {'version': 'v2306', 'bashrc': str(Path(approved['root']) / 'etc/bashrc')})
    return approved


def _admission(case):
    try:
        mesh.validate_case(case)
        mesh.empty_target(case)
        case_access.check_idle(case)
        if _slot.locked():
            return 'busy', 'Wait for the active Ventola mesh job.'
        if project_environment.runtime_target(case)['blocker']:
            return 'location', 'Connect to the Workbench on the selected compute host and open the same Case.'
        record = project_environment.stored(case)
        if not record:
            return 'binding_required', 'Bind stock OpenCFD v2306 on this host first.'
        if record['binding']['version'] != 'v2306' or record['binding']['application'] != 'chtMultiRegionSimpleFoam':
            return 'runtime_mismatch', 'Review the v2306 application and environment binding.'
        if not _authorized(case):
            return 'host_review_required', 'A Linux operator must review this Ventola mesh service.'
        _runtime(case, _review)
        if shutil.disk_usage(case).free < LIMITS['output_bytes'] + 1024**3:
            return 'disk_space', 'Reserve at least 2.5 GiB for staging and publication.'
    except HTTPException as exc:
        detail = exc.detail
        return 'case_blocked', detail if isinstance(detail, str) else detail.get('message', 'Review the saved Case.')
    except (OSError, KeyError):
        return 'unavailable', 'Review the Case files and bound installation.'
    except ValueError as exc:
        return 'review_inputs', str(exc)[:280]
    return None, ''


def preview(case):
    with case_access.case_lock(case):
        revision = case_access.revision(case)
        code, message = _admission(case)
        previous = jobs.latest_for_case(case, kinds={mesh.KIND})
        plan = {'revision': revision, 'commands': COMMANDS, 'limits': LIMITS, 'runtime': 'v2306',
                'native_input_hashes': channel_host.hashes(mesh.recipe()), 'can_queue': code is None,
                'reason': code, 'message': message, 'review_sha256': _review.sha if _authorized(case) else None,
                'previous_job': previous.id if previous else None, 'case_path': str(case)}
        return {**plan, 'preview_hash': channel_host.digest(plan)}


def status(case, job=None):
    job = job or jobs.latest_for_case(case, kinds={mesh.KIND})
    if not job:
        return {'status': 'not_run'}
    return {'status': job.status, 'job_id': job.id, 'error': job.error, 'stage': job.extra['stage'],
            'request_id': job.extra['request_id'], 'input_revision': job.extra['input_revision'],
            'current': job.extra.get('published_revision') == case_access.revision(case)}


def start(case, req):
    with case_access.case_lock(case):
        previous = next((job for job in jobs.all_jobs() if job.case_path == str(case) and job.extra.get('kind') == mesh.KIND
                         and job.extra.get('request_id') == req.request_id), None)
        if previous:
            if (previous.extra['input_revision'], previous.extra['plan']['preview_hash']) != (req.expected_revision, req.preview_hash):
                raise HTTPException(409, 'Request ID was already used for another mesh preview.')
            return status(case, previous)
        case_access.check_revision(case, req.expected_revision)
        case_access.check_idle(case)
        plan = preview(case)
        if not plan['can_queue']:
            raise HTTPException(422, {'code': plan['reason'], 'message': plan['message']})
        if not req.confirm or req.preview_hash != plan['preview_hash']:
            raise HTTPException(409, 'Confirm a fresh preview for this Case and host.')
        if not _slot.acquire(blocking=False):
            raise HTTPException(409, 'A Ventola mesh is already running.')
        job = output = None
        try:
            path = document_path(case, f'.prepfoam/ventola-logs/{req.request_id}.log')
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                output = os.fdopen(os.open(path, os.O_EXCL | os.O_CREAT | os.O_WRONLY, 0o600), 'w')
            except FileExistsError as exc:
                raise HTTPException(409, 'Existing mesh log protected. Review a new request.') from exc
            job = jobs.new(str(case), str(path), kind=mesh.KIND, input_revision=req.expected_revision,
                           plan=plan, request_id=req.request_id, stage='queued')
            stop = _stops[job.id] = threading.Event()
            threading.Thread(target=_worker, args=(job, stop, _review, output), daemon=False).start()
        except Exception:
            if output:
                output.close()
            if job:
                jobs.finish(job.id, -1, 'Mesh supervisor could not start.')
                _stops.pop(job.id, None)
            _slot.release()
            raise
        return status(case, job)


def _worker(job, stop, review, output):
    from core.channel_verification import supervised_stage
    case = Path(job.case_path)
    revision = job.extra['input_revision']
    deadline = time.monotonic() + LIMITS['wall_seconds']
    error = None

    def verify():
        case_access.check_revision(case, revision)
        active = jobs.latest_for_case(case)
        if not active or active.id != job.id or active.status != 'running':
            raise ValueError('The active mesh job changed.')
        approved = _runtime(case, review)
        if stop.is_set() or time.monotonic() >= deadline:
            raise ValueError('Mesh cancelled or wall-time limit reached.')
        return approved

    try:
        parent = document_path(case.parent, '.prepfoam')
        parent.mkdir(mode=0o700, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.ventola-', dir=parent) as work:
            directory = Path(work) / 'mesh'
            directory.mkdir(mode=0o700)
            files = mesh.recipe()
            if channel_host.hashes(files) != job.extra['plan']['native_input_hashes']:
                raise ValueError('The mesh recipe changed. Review again.')
            for name, text in files.items():
                target = directory / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text)
            for command in COMMANDS:
                approved = verify()
                jobs.update_extra(job.id, stage=command[0])
                code, text = supervised_stage(directory, command, approved, stop, deadline, ('--ventola',), LIMITS)
                output.write(text)
                output.flush()
                if code or 'FOAM FATAL' in text:
                    raise ValueError(f'{command[0]} failed. Inspect the mesh job log.')
                if sum(p.lstat().st_size for p in directory.rglob('*')) > LIMITS['output_bytes']:
                    raise ValueError('Mesh output limit exceeded.')
            jobs.update_extra(job.id, stage='checking')
            record = mesh.publish(case, directory, revision, job=job, recheck=verify)
            jobs.update_extra(job.id, stage='published', published_revision=record['revision'])
    except HTTPException:
        error = 'Case or environment changed. Reopen the saved inputs.'
    except Exception as exc:
        error = str(exc)[:300] if isinstance(exc, ValueError) else type(exc).__name__
    finally:
        try:
            output.close()
        except OSError:
            error = 'Failed to close the mesh job log.'
        with case_access.operation_lock:
            try:
                jobs.finish(job.id, -1 if error else 0, error)
            finally:
                _stops.pop(job.id, None)
                _slot.release()
