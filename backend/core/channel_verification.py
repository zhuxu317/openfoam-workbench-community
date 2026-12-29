"""One reviewed, compiler-owned v2206 channel recipe. No generic solver path."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from core import case_access, channel_host as host, channel_sandbox as sandbox, jobs
from core.case_documents import document_path

KIND = 'channel-verification'
RELATIVE = '.prepfoam/results/native'
_slot = threading.Lock()
_stops = {}


class Command(BaseModel):
    model_config = ConfigDict(extra='forbid')
    mode: Literal['preview', 'start', 'status'] = 'preview'
    preview_hash: str = Field(default='', pattern='^(|[a-f0-9]{64})$')


def teaching(config):
    from core.channel_teaching import NOTE
    return bool(config and config.get('solver_profile') == 'pimpleFoam-v2206'
                and NOTE in config.get('notes', []))


def admission(case):
    from core import case_configuration, case_preparation, project_environment
    from core.channel_teaching import configuration
    review = host.reviewed(case)
    if not review:
        return 'reviewed_channel_host_required'
    if _slot.locked():
        return 'channel_busy'
    try:
        if case_configuration.read_config(case) != configuration('constant_uniform'):
            return 'channel_template_required'
        record = project_environment.stored(case)
        if not record or record['binding']['version'] != 'v2206':
            return 'channel_environment_required'
        files = host.recipe()
        for folder in ('0', 'constant', 'system'):
            base = case_configuration.safe_path(case, folder)
            if not base.is_dir():
                return 'channel_preparation_required'
            found = {str(path.relative_to(case)) for path in base.iterdir()}
            if found != {name for name in files if name.startswith(folder + '/')}:
                return 'channel_inputs_changed'
        for name, text in files.items():
            path = case_configuration.safe_path(case, name)
            if path.stat().st_size != len(text.encode()) or path.read_bytes() != text.encode():
                return 'channel_inputs_changed'
        config = configuration('constant_uniform')
        if case_preparation.preparation_status(case, config)['status'] != 'native_generated':
            return 'channel_preparation_required'
        # Check the selected runtime root before invoking the existing installation probe.
        from core.openfoam_compatibility import runtime_roots
        from core.solvers import V2206_ROOT
        root = runtime_roots().get(record['binding']['id'])
        if not root or Path(root).resolve() != V2206_ROOT:
            return 'channel_environment_required'
        review.verify()
        current = project_environment.bound_runtime(case, 'pimpleFoam')
        if not current or current['version'] != 'v2206' or Path(current['root']) != V2206_ROOT:
            return 'channel_environment_required'
        if shutil.disk_usage(case).free < sandbox.LIMITS['output_bytes'] + 1_100_000_000:
            return 'channel_disk_space'
        document_path(case, RELATIVE)
    except HTTPException as error:
        return 'channel_environment_required' if error.status_code != 403 else 'channel_inputs_changed'
    except (OSError, ValueError, KeyError):
        return 'channel_review_changed'
    return None


def plan(case):
    reason = admission(case)
    review = host.reviewed(case)
    previous = jobs.latest_for_case(case, kinds={KIND})
    value = {'admission': {'can_queue': reason is None, 'reason': reason},
             'input_revision': case_access.revision(case), 'commands': sandbox.COMMANDS,
             'native_input_hashes': host.hashes(host.recipe()), 'limits': sandbox.LIMITS,
             'runtime': 'v2206', 'review_sha256': review.review_sha256 if review else None,
             'previous_job_id': previous.id if previous else None,
             'scope': 'Isolated fixed channel verification only. No Case mesh replacement or convergence qualification.'}
    if reason == 'reviewed_channel_host_required':
        value['admission']['diagnostic'] = host.diagnostics()
    return {**value, 'preview_hash': host.digest(value)}


def state(job):
    if job.status == 'running' and job.extra.get('stage') == 'queued':
        return 'queued'
    return 'cancelled' if job.status == 'failed' and job.error == 'Cancelled' else job.status


def status(job):
    if not job:
        return {'status': 'not_run'}
    case = Path(job.case_path)
    return {'status': state(job), 'job_id': job.id, 'operation_id': job.extra['operation_id'],
            'input_revision': job.extra['input_revision'], 'current': case_access.revision(case) == job.extra['input_revision'],
            'stage': job.extra.get('stage'), 'blocking': job.status == 'running',
            'events': job.extra['events'], 'result': job.extra.get('result'),
            'log_tail': job.extra.get('log_tail', ''), 'return_code': job.return_code, 'error': job.error}


def cancel(job):
    with case_access.operation_lock:
        current = jobs.get(job.id)
        if current.status != 'running':
            return {'job_id': job.id, 'status': state(current)}
        event = _stops.get(job.id)
        if event is None:
            raise HTTPException(409, 'No live owner for this task. No signal sent.')
        event.set()
        return {'job_id': job.id, 'status': 'cancellation_requested'}


def shutdown():
    """Stop only this supervisor's work before giving up the workspace lock."""
    with case_access.operation_lock:
        host.revoke()
        for stop in _stops.values():
            stop.set()
    # Workers acquire operation_lock to finish and release the slot.
    with _slot:
        pass


def operate(identity, operation):
    from core import plugin_workspace as store
    case = store.resolve_case(operation['case_id'])
    command = Command.model_validate(operation['action']['command'])
    key = identity + ':' + operation['request_id']
    with case_access.case_lock(case):
        with store.db() as connection:
            previous = store.get(connection, 'operation', key)
            if store.get(connection, 'creation', key):
                store.fail(409, 'request_id_conflict', 'Request ID belongs to Case creation.')
        if previous:
            if previous.get('request') != operation:
                store.fail(409, 'request_id_conflict', 'Request ID belongs to a different operation.')
            prior = jobs.get(previous['job_id'])
            return {**previous, 'status': state(prior) if prior else 'unknown'}
        case_access.check_revision(case, operation['expected_revision'])
        base = {'case_id': operation['case_id'], 'revision': operation['expected_revision'], 'case_inputs_changed': False}
        if command.mode == 'status':
            job = jobs.latest_for_case(case, kinds={KIND})
            if job and identity != 'workbench-ui' and job.extra['identity_id'] != identity:
                store.fail(403, 'job_denied', 'This connection did not submit that task.')
            return {**base, 'status': 'read', 'task': status(job)}
        reviewed = plan(case)
        if command.mode == 'preview' or operation.get('preview'):
            return {**base, 'status': 'validated' if reviewed['admission']['can_queue'] else 'unavailable', 'plan': reviewed}
        if not operation.get('confirm'):
            store.fail(409, 'confirmation_required', 'Confirm the reviewed channel verification first.')
        if reviewed['admission']['reason']:
            store.fail(422, reviewed['admission']['reason'], 'Review channel verification availability.')
        if command.preview_hash != reviewed['preview_hash']:
            store.fail(409, 'preview_changed', 'Preview the current Case and verification history again.')
        case_access.check_revision(case, reviewed['input_revision'])
        case_access.check_idle(case)
        if not _slot.acquire(blocking=False):
            store.fail(409, 'channel_busy', 'One verification is already active.')
        job = log_stream = None
        try:
            op_id = str(uuid4())
            log = document_path(case, f'{RELATIVE}/logs/{op_id}.log')
            log.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            log_stream = os.fdopen(os.open(log, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'w')
            job = jobs.new(str(case), str(log), kind=KIND, operation_id=op_id, identity_id=identity,
                           input_revision=reviewed['input_revision'], plan=reviewed, stage='queued',
                           events=[{'stage': 'queued', 'at': time.time()}])
            receipt = {**base, 'operation_id': op_id, 'identity_id': identity, 'request': operation,
                       'at': time.time(), 'status': 'queued', 'job_id': job.id}
            with store.db() as connection:
                store.put(connection, 'operation', key, receipt)
            stop = _stops[job.id] = threading.Event()
            threading.Thread(target=_worker, args=(job, stop, host.reviewed(case), log_stream), daemon=False).start()
            return receipt
        except Exception:
            _slot.release()
            if log_stream:
                log_stream.close()
            if job:
                _stops.pop(job.id, None)
                jobs.finish(job.id, -1, 'Channel supervisor could not start')
            raise


def _stage(directory, command, review, stop, deadline):
    return supervised_stage(directory, command, review, stop, deadline, (), sandbox.LIMITS)


def supervised_stage(directory, command, review, stop, deadline, flags, limits):
    stage = command[0]
    args = [sys.executable, '-I', '-S', str(Path(sandbox.__file__).resolve()), *flags,
            review['root'], stage, str(os.getpid()), str(review['cpu'])]
    log = directory / ('log.' + stage)
    with log.open('xb') as output:
        with subprocess.Popen(args, cwd=directory, env={'LANG': 'C'}, stdin=subprocess.DEVNULL,
                              stdout=output, stderr=subprocess.STDOUT, close_fds=True) as process:
            try:
                while process.poll() is None:
                    if stop.wait(.025) or time.monotonic() >= deadline:
                        raise ValueError('Cancelled' if stop.is_set() else 'Wall time exceeded')
                    if sum(p.lstat().st_size for p in directory.rglob('*')) > limits['output_bytes']:
                        raise ValueError('Output budget exceeded')
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
    return process.returncode, log.read_text(errors='replace')


def _validate(directory, result, stage, text):
    if 'FOAM FATAL' in text or not re.search(r'(?m)^End\s*$', text):
        raise ValueError(f'{stage} did not finish normally')
    if stage == 'checkMesh':
        from core.case_check import mesh_log_evidence
        mesh = result['mesh'] = mesh_log_evidence(text)
        if mesh['cells'] != 576 or mesh['check_mesh_ok'] is not True:
            raise ValueError('Strict mesh check failed')
    elif stage == 'pimpleFoam':
        times = [f'{i / 200:g}' for i in range(1, 9)]
        if re.findall(r'(?m)^Time = ([0-9.eE+-]+)\s*$', text) != times:
            raise ValueError('Incomplete eight-step channel result')
        for t in times:
            for field in ('U', 'p', 'phi'):
                if not (directory / t / field).stat().st_size:
                    raise ValueError('Missing written channel field')
        result.update(times=times, observed_steps=8, last_native_coordinate='0.04')


def _worker(job, stop, review, log_stream):
    case = Path(job.case_path)
    error = None
    events = job.extra['events']
    result = {'commands': [], 'native_input_hashes': job.extra['plan']['native_input_hashes'],
              'review_sha256': review.review_sha256, 'scientific_review': 'pending'}
    deadline = time.monotonic() + sandbox.LIMITS['wall_seconds']
    code = -1
    try:
        parent = document_path(case.parent, '.prepfoam')
        with tempfile.TemporaryDirectory(prefix='.channel-', dir=parent) as work:
            directory = Path(work) / 'channel'
            directory.mkdir(mode=0o700)
            files = host.recipe()
            if host.hashes(files) != result['native_input_hashes']:
                raise ValueError('Input generator changed')
            for name, text in files.items():
                target = directory / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text)
            for command in sandbox.COMMANDS:
                approved = review.verify()
                case_access.check_revision(case, job.extra['input_revision'])
                if stop.is_set() or time.monotonic() >= deadline:
                    raise ValueError('Cancelled' if stop.is_set() else 'Wall time exceeded')
                stage = command[0]
                events.append({'stage': stage, 'at': time.time()})
                jobs.update_extra(job.id, stage=stage, events=events)
                code, text = _stage(directory, command, approved, stop, deadline)
                result['commands'].append({'command': command, 'return_code': code})
                if os.fstat(log_stream.fileno()).st_nlink != 1:
                    raise ValueError('Unsafe log link')
                log_stream.write(text)
                log_stream.flush()
                jobs.update_extra(job.id, log_tail=text[-16000:])
                if code:
                    raise ValueError(f'{stage} exited with code {code}')
                _validate(directory, result, stage, text)
            if sum(p.lstat().st_size for p in directory.rglob('*')) > sandbox.LIMITS['output_bytes']:
                raise ValueError('Output budget exceeded')
            with case_access.case_lock(case):
                case_access.check_revision(case, job.extra['input_revision'])
                if stop.is_set():
                    raise ValueError('Cancelled')
                target = document_path(case, f'{RELATIVE}/{job.id}')
                if target.exists():
                    raise ValueError('Result path already exists')
                (directory / 'verification.json').write_text(json.dumps(result, indent=2))
                directory.rename(target)
                _stops.pop(job.id, None)
    except Exception as exc:
        error = str(exc) if isinstance(exc, ValueError) else (
            'Saved inputs changed' if isinstance(exc, HTTPException) else type(exc).__name__)
    finally:
        with case_access.operation_lock:
            try:
                if error:
                    result.pop('times', None)  # Do not mask an earlier published result.
                last = 'failed' if error else 'done'
                events.append({'stage': 'cancelled' if error == 'Cancelled' else last, 'at': time.time()})
                jobs.update_extra(job.id, events=events, stage=events[-1]['stage'], result=result)
                jobs.finish(job.id, code if code or not error else -1, error)
            finally:
                _stops.pop(job.id, None)
                _slot.release()
                log_stream.close()
