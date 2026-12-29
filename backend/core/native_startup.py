"""Revision-checked, serial native startup in retained independent run folders."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from core import case_access, jobs, native_case
from core.case_paths import safe_case_file
from core.config import PROJECT_ROOT

KIND = 'native-startup'
RELATIVE = '.prepfoam/results/native'


class Command(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    mode: Literal['preview', 'start', 'status'] = 'preview'
    steps: int = Field(default=5, ge=1, le=100, strict=True)
    delta_t: float = Field(default=0.00001, gt=0, le=1, strict=True)
    wall_seconds: int = Field(default=120, ge=10, le=300, strict=True)
    memory_mb: int = Field(default=4096, ge=512, le=8192, strict=True)
    allow_mesh_warnings: bool = False
    preview_hash: str = Field(default='', pattern=r'^(|[a-f0-9]{64})$')


def plan(case, command):
    observed = native_case.preflight(case)
    limits = command.model_dump(exclude={'mode', 'preview_hash'})
    limits['run_bytes'] = min(3_000_000_000, observed['snapshot_bytes'] + max(512_000_000, observed['snapshot_bytes'] * 2))
    from core.case_check import _mesh_evidence
    mesh = _mesh_evidence(case, {})
    from core.managed_native import availability
    admission=availability(limits)
    value = {'admission':admission,'input_revision': case_access.revision(case), 'preflight': observed, 'limits': limits,
             'mesh': mesh, 'scope': 'Serial startup from prepared 0 fields in an independent folder. Existing inputs and results are retained. checkMesh runs first; startup is not a convergence or engineering qualification.'}
    value['preview_hash'] = hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return value


def status(case, job=None):
    job = job or jobs.latest_for_case(case, kinds={KIND})
    if not job: return {'status': 'not_run'}
    path = Path(job.log_path)
    tail = ''
    if path.is_file():
        with path.open('rb') as handle:
            handle.seek(max(0, path.stat().st_size - 16000)); tail = handle.read(16000).decode(errors='replace')
    if job.extra.get('stage') in ('checkMesh', 'solver'):
        native_log = safe_case_file(case, f'{RELATIVE}/{job.id}/log.{job.extra["stage"]}')
        if native_log.is_file():
            with native_log.open('rb') as handle:
                handle.seek(max(0, native_log.stat().st_size - 16000))
                tail = (tail + '\n' + handle.read(16000).decode(errors='replace'))[-16000:]
    from core.compute_queue import job_execution
    from core.native_supervision import projection
    execution = job_execution(job)
    if job.extra.get('managed_admission') is True:
        from core.managed_native import projection
    lifecycle = projection(job)
    return {'execution': execution, 'blocking': lifecycle['blocking'], 'job_id': job.id, 'status': lifecycle['state'], 'stage': job.extra.get('stage'),
            'input_revision': job.extra['input_revision'], 'current': job.extra['input_revision'] == case_access.revision(case),
            'elapsed_seconds': max(0, (job.finished_at or time.time()) - job.started_at),
            'error': job.error, 'return_code': job.return_code, 'log_tail': tail, 'result': job.extra.get('result'),
            'limits': job.extra['plan']['limits'], 'cancel_requested': lifecycle.get('cancel_requested',False),
            'admission':lifecycle if job.extra.get('managed_admission') is True else None}


def operate(identity, operation):
    from core import plugin_workspace as store
    case = store.resolve_case(operation['case_id'])
    command = Command.model_validate(operation['action']['command'])
    key = identity + ':' + operation['request_id']
    with case_access.case_lock(case):
        with store.db() as connection:
            previous = store.get(connection, 'operation', key)
            if store.get(connection, 'creation', key): store.fail(409, 'request_id_conflict', 'Request ID belongs to Case creation.')
        if previous:
            if previous['request'] != operation: store.fail(409, 'request_id_conflict', 'Request ID belongs to different startup limits.')
            return previous
        case_access.check_revision(case, operation['expected_revision'])
        if command.mode == 'status':
            return {'status': 'read', 'case_id': operation['case_id'], 'task': status(case), 'case_inputs_changed': False}
        reviewed = plan(case, command)
        if operation.get('preview') or command.mode == 'preview':
            return {'status': 'validated', 'case_id': operation['case_id'], 'revision': reviewed['input_revision'],
                    'plan': reviewed, 'case_inputs_changed': False}
        if not operation.get('confirm'):
            store.fail(409, 'confirmation_required', 'Review and explicitly start this bounded native task.')
        if not reviewed['preflight']['ready']:
            store.fail(422, 'native_preflight', 'Resolve native input requirements before startup.', findings=reviewed['preflight']['findings'])
        if command.preview_hash != reviewed['preview_hash']:
            store.fail(409, 'preview_changed', 'Native inputs, runtime or limits changed; preview again.')
        if not reviewed['admission']['can_queue']:
            store.fail(422, 'native_resource_unavailable', reviewed['admission']['reason'], admission=reviewed['admission'])
        case_access.check_idle(case)
        if shutil.disk_usage(case).free < reviewed['limits']['run_bytes'] + 1_100_000_000:
            store.fail(422, 'native_disk_space', 'Retain 1.1 GB free beyond the reviewed run-folder budget before startup.')
        op_id = str(uuid4())
        log = safe_case_file(case, f'{RELATIVE}/logs/{op_id}.log'); log.parent.mkdir(parents=True, exist_ok=True)
        job = jobs.new(str(case), str(log), kind=KIND, operation_id=op_id,
                       input_revision=reviewed['input_revision'], plan=reviewed, stage='queued', managed_admission=True)
        receipt = {'operation_id': op_id, 'identity_id': identity, 'request': operation,
                   'at': time.time(), 'case_id': operation['case_id'], 'revision': reviewed['input_revision'],
                   'status': 'started', 'job_id': job.id, 'case_inputs_changed': False}
        with store.db() as connection: store.put(connection, 'operation', key, receipt)
        from core import managed_native
        try:
            managed_native.create(jobs._REGISTRY,job)
            receipt.update(status='queued')
        except Exception as exc:
            managed_native.reject_unsubmitted(jobs._REGISTRY,job,str(exc))
            receipt.update(status='failed',error=str(exc))
        with store.db() as connection:store.put(connection,'operation',key,receipt)
        return receipt


def run(job_id):
    from core.case_check import mesh_log_evidence
    from core.solver_sources import apply_source_properties
    job = jobs.get(job_id)
    if not job or job.extra.get('kind') != KIND: raise ValueError('Unknown native startup task')
    case = Path(job.case_path); reviewed = job.extra['plan']; preflight = reviewed['preflight']; limits = reviewed['limits']
    root = safe_case_file(case, f'{RELATIVE}/{job.id}')
    root.mkdir(parents=True, exist_ok=False)
    jobs.update_extra(job.id, stage='copying_inputs')
    with case_access.case_lock(case):
        case_access.check_revision(case, job.extra['input_revision'])
        observed = native_case.preflight(case)
        if observed != preflight: raise ValueError('Native dependencies or runtime changed after review; preview again')
        for directory in ('0', 'constant', 'system'):
            if (case / directory).is_dir(): shutil.copytree(case / directory, root / directory)
        for name, expected in preflight['input_hashes'].items():
            if name.startswith('OpenFOAM/etc/'): continue
            destination = safe_case_file(root, name)
            if not destination.is_file():
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(safe_case_file(case, name), destination)
            digest = hashlib.sha256()
            with destination.open('rb') as handle:
                while data := handle.read(1024 * 1024): digest.update(data)
            if digest.hexdigest() != expected: raise ValueError('Native inputs changed while copying: ' + name)
        case_access.check_revision(case, job.extra['input_revision'])
    control = root / 'system/controlDict'
    physical = preflight['axis']['kind'] == 'time'
    dt = limits['delta_t'] if physical else 1
    overrides = {'start_from': 'startTime', 'start_time': 0, 'end_time': limits['steps'] * dt,
                 'delta_t': dt, 'write_control': 'timeStep', 'write_interval': limits['steps'],
                 'purge_write': 0, 'adjust_time_step': False}
    control.write_text(apply_source_properties('controlDict', control.read_text(), overrides))
    content = control.read_text()
    content, count = re.subn(r'(?m)^([ \t]*stopAt[ \t]+)[^;]+;', r'\g<1>endTime;', content, count=1)
    control.write_text(content if count else content.rstrip() + '\nstopAt endTime;\n')
    (root / 'startup-manifest.json').write_text(json.dumps({'schema_version': 1, 'plan': reviewed,
                                                          'control_overrides': overrides}, separators=(',', ':')))
    result = {'directory': f'{RELATIVE}/{job.id}', 'axis': preflight['axis'], 'limits': limits,
              'startup_only': True, 'scientific_review': 'pending', 'commands': []}
    def command(arguments, label):
        jobs.update_extra(job.id, stage=label, result=result)
        print('[stage] ' + ' '.join(arguments), flush=True)
        logfile = root / ('log.' + label)
        shell = 'source "$1" "" >/dev/null 2>&1 || exit; cd "$2" || exit; shift 2; exec "$@"'
        environment = {**os.environ, 'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1', 'FOAM_FILEHANDLER': 'uncollated'}
        with logfile.open('w') as output:
            completed = subprocess.run(['bash', '-c', shell, 'native-startup', preflight['runtime']['bashrc'],
                                        str(root), *arguments], env=environment, stdout=output, stderr=subprocess.STDOUT)
        text = logfile.read_text(errors='replace')
        print(text[-12000:], flush=True)
        result['commands'].append({'command': arguments, 'return_code': completed.returncode, 'log': logfile.name})
        jobs.update_extra(job.id, result=result)
        if completed.returncode: raise ValueError(label + ' failed; inspect the retained native log')
        return text
    text = command(['checkMesh', '-allRegions', '-allGeometry', '-allTopology'], 'checkMesh')
    mesh = mesh_log_evidence(text); result['mesh'] = mesh
    jobs.update_extra(job.id, result=result)
    if mesh['check_mesh_ok'] is not True:
        if not (limits['allow_mesh_warnings'] and mesh['failed_checks'] is not None and 'FOAM FATAL' not in text):
            raise ValueError('checkMesh did not pass. Review the retained failed checks; diagnostic startup requires explicit acknowledgement.')
        result['mesh_warning_acknowledged'] = True
    log = command([preflight['application']], 'solver')
    if 'FOAM FATAL' in log or '\nEnd' not in log:
        raise ValueError('Solver did not report a normal native completion')
    times = sorted([p.name for p in root.iterdir() if p.is_dir() and re.fullmatch(r'\d+(?:\.\d*)?(?:e[-+]?\d+)?', p.name, re.I)], key=float)
    observed_steps = re.findall(r'(?m)^Time = ([0-9.eE+-]+)\s*$', log)
    if len(observed_steps) > limits['steps']: raise ValueError('Observed native steps exceeded the reviewed bound')
    result.update(times=times, observed_steps=len(observed_steps), last_native_coordinate=observed_steps[-1] if observed_steps else None, status='startup_completed')
    from core.result_evidence import capture_tables
    result['table_receipts'] = capture_tables(root)
    (root / 'startup-result.json').write_text(json.dumps(result, indent=2) + '\n')
    jobs.update_extra(job.id, stage='completed', result=result)


def check_run_size(directory, limit):
    size = 0; count = 0
    for folder, _, names in os.walk(directory, followlinks=False):
        for name in names:
            count += 1
            try: size += (Path(folder) / name).lstat().st_size
            except FileNotFoundError: continue
            if count > 20000 or size > limit: raise ValueError('Native startup run-folder size limit reached; partial evidence is retained')
    return size
