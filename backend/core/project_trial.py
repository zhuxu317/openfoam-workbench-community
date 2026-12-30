"""Local, opt-in teaching trials. This capability never runs the active Case."""
from __future__ import annotations

import base64
from functools import lru_cache
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import threading
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from fastapi.responses import Response
from pydantic import StrictBool

from core import case_access, plan_preparation
from core.case_paths import DEFAULT_CASES_ROOT
from core.config import PROJECT_ROOT
from core.interactive_plan import Revision, shared
from core.plan_design import Strict
from core.project_trial_series import series
from core.simulation_plan import read_plan_record
from core.tutorial_projects import read_project

SCRIPTS = PROJECT_ROOT/'scripts'
GUEST = SCRIPTS/'project_trial_guest.py'
KINDS = {'electronics-cooling-ventola': 'ventola', 'simple-rotor-tutorial': 'rotor', 'channel-teaching': 'channel'}
READERS = {kind: SCRIPTS/f'{kind}_trial_surface.py' for kind in ('ventola', 'rotor')}
_lock = threading.RLock()
_active = None
_instance = uuid4().hex


class Trial(Strict):
    case_path: str
    case_revision: Revision
    plan_revision: Revision
    shared_revision: Revision
    action: Literal['status', 'surface', 'mesh', 'solve', 'cancel']
    ticket: Revision | None = None
    confirm: StrictBool = False


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


@lru_cache(maxsize=len(KINDS))
def _adapter(kind):
    path = SCRIPTS/f'project_{kind}_trial.py'
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _check(ok, detail):
    if not ok:
        raise ValueError(detail)


def _local(cli, home, vm):
    _check(re.fullmatch('[a-z0-9-]{1,32}', vm), 'Invalid guest name.')
    config = Path(home)/vm/'lima.yaml'
    _check(Path(cli).is_absolute() and config.is_absolute() and config.is_file(), 'Review the trial host.')
    paths = [Path(cli), config, Path(__file__), GUEST, *READERS.values(),
             Path(__file__).with_name('channel_teaching.py'), Path(__file__).with_name('case_preparation.py'),
             *(SCRIPTS/f'project_{k}_trial.py' for k in KINDS.values())]
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def _env(review):
    return dict(HOME=str(Path.home()), LIMA_HOME=review['home'], LC_ALL='C',
                PATH=str(Path(review['cli']).parent)+':/usr/bin:/bin:/usr/sbin:/sbin')


def _machine(review):
    result = subprocess.run([review['cli'], 'list', review['vm'], '--json'], capture_output=True,
                            check=True, timeout=10, env=_env(review))
    info = json.loads(result.stdout)
    config = info['config']
    _check(info['name'] == review['vm'] and info['status'] == 'Running' and info['sshAddress'] == '127.0.0.1'
           and not config.get('mounts') and not config['ssh']['forwardAgent']
           and not config['ssh']['forwardX11'] and not config['ssh']['loadDotSSHPubKeys']
           and not any(config['containerd'][k] for k in ('user', 'system'))
           and len(config['portForwards']) == 1 and config['portForwards'][0]['ignore']
           and config['portForwards'][0]['guestPortRange'] == [1, 65535],
           'Start the reviewed, unmounted teaching VM with ports and agent forwarding disabled.')


def _guest(review, packet, progress=None):
    _machine(review)
    source = GUEST.read_text()
    if packet['stage'] == 'solve' and packet['kind'] in READERS:
        source = READERS[packet['kind']].read_text() + '\n' + source
    argv = [review['cli'], 'shell', '--workdir', '/tmp', review['vm'], '--', '/usr/bin/setpriv',
            '--no-new-privs', '--', '/usr/bin/env', '-i', 'HOME=/tmp', 'PATH=/usr/bin:/bin',
            'LC_ALL=C', '/usr/bin/python3', '-I', '-c', source]
    with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          env=_env(review)) as job:
        timer = threading.Timer(535 if progress else 20, job.kill)
        timer.start()
        result = {}
        try:
            job.stdin.write(json.dumps(packet).encode())
            job.stdin.close()
            for raw in job.stdout:
                message = json.loads(raw)
                if 'current' in message and progress:
                    progress(message['current'])
                else:
                    result = message
            _check(job.wait() == 0, result.get('error', 'Check the teaching VM and its staged mesh.'))
        finally:
            timer.cancel()
            if job.poll() is None:
                job.kill()
        return result


def inspect(cli, home, vm):
    review = dict(cli=cli, home=home, vm=vm, workspace=str(DEFAULT_CASES_ROOT), local=_local(cli, home, vm))
    review['hashes'] = _guest(review, {'stage': 'inspect'})['hashes']
    return review


def _host():
    path = Path(os.environ['PREPFOAM_TUTORIAL_REVIEW'])
    _check(path.is_absolute() and not path.is_symlink() and not path.resolve().is_relative_to(DEFAULT_CASES_ROOT)
           and path.stat().st_uid == os.getuid() and not path.stat().st_mode & 0o077,
           'Use a private host review outside the workspace.')
    review = json.loads(path.read_text())
    _check(review['workspace'] == str(DEFAULT_CASES_ROOT) and
           review['local'] == _local(review['cli'], review['home'], review['vm']),
           'Review the updated teaching VM, workspace and runner.')
    return review, path.parent/'trial-state'


def _put(folder, row):
    tmp = folder/'next.json'
    tmp.write_text(json.dumps(row, allow_nan=False))
    tmp.replace(folder/'status.json')


def _read(folder):
    path = folder/'status.json'
    if not path.exists():
        return dict(state='ready', run_id='', current='', stage='')
    data = json.loads(path.read_text())
    if data['state'] == 'running' and data['instance'] != _instance:
        data.update(state='failed', error='The server restarted. Check the isolated trial before continuing.')
    return data


def _public(folder, row):
    ticket = digest([str(folder), row['state'], row['run_id'], row['stage']])
    data = {k: v for k, v in row.items() if k not in ('mesh_hash', 'instance', 'stop', 'inputs_digest', 'surface_hash')}
    if row.get('solve') and row['state'] == 'complete':
        data['has_surface'] = bool(row.get('surface_hash'))
        trace = series(folder/row['run_id']/'solve', row['kind'])
        if trace:
            data['solve'] = dict(row['solve'], series=trace)
    return dict(available=True, ticket=ticket, stopping=bool(row.get('stop') and row['state']=='running'), **data)


def _worker(review, folder, packet):
    global _active
    stage = packet['stage']

    def progress(current):
        with _lock:
            row = _read(folder)
            _put(folder, dict(row, current=current))

    try:
        response = _guest(review, packet, progress)
        logs = folder/packet['id']/stage
        logs.mkdir(mode=0o700, parents=True)
        for name, data in response['files'].items():
            _check(not Path(name).is_absolute() and '..' not in Path(name).parts, 'Invalid log path.')
            dest = logs/name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(base64.b64decode(data, validate=True))
        evidence = _adapter(packet['kind']).summarize(logs, stage)
        _check(stage != 'mesh' or evidence['mesh_ok'], 'Mesh checks did not pass.')
        update = {stage: evidence, 'state': 'mesh_ready' if stage == 'mesh' else 'complete',
                  'mesh_hash': response['mesh_hash']}
        if stage == 'solve' and packet['kind'] in READERS:
            update['surface_hash'] = hashlib.sha256((logs/'surface.json').read_bytes()).hexdigest()
    except Exception as e:
        update = dict(state='failed', error=str(e) if type(e) is ValueError else 'Trial failed. Check the local teaching VM and logs.')
    with _lock:
        try:
            row = _read(folder)
            if row.get('stop'):
                update = dict(state='cancelled', error='')
            row.update(update, current='')
            _put(folder, row)
        finally:
            _active = None


def _run(case, req):
    global _active
    review, store = _host()
    revision = case_access.revision(case)
    version, plan = read_plan_record(case)
    draft = shared(case, version, revision)
    pin = (req.case_revision, req.plan_revision, req.shared_revision)
    folder = store/digest([str(case), pin, review])
    if _active and _active[0] == case and req.action in ('cancel', 'status'):
        running = _read(_active[1])
        status = _public(_active[1], running)
        status['prior_inputs'] = folder != _active[1] or pin != (revision, version, draft['revision'])
        if req.action == 'status':
            return status
        if not req.confirm or status['ticket'] != req.ticket:
            raise HTTPException(409, 'Confirm the active trial before stopping.')
        _guest(review, dict(stage='cancel', id=running['run_id']))
        _put(_active[1], dict(running, stop=True))
        return dict(status, stopping=True)
    if pin != (revision, version, draft['revision']):
        raise HTTPException(409, 'The Plan, shared draft or inputs changed. Refresh before starting a trial.')
    if not (plan and plan.document.design and case.parent == DEFAULT_CASES_ROOT):
        return {'available': False}
    project = read_project(case)
    kind = KINDS.get((project or {}).get('tutorial_id'))
    # The original channel preset predates tutorial manifests. Its exact config is checked below.
    if project is None and plan.document.design.model == 'channel':
        kind = 'channel'
    if not kind:
        return {'available': False}
    row = _read(folder)
    row.setdefault('kind', kind)
    status = _public(folder, row)
    if req.action == 'surface':
        if req.ticket != status['ticket'] or not status.get('has_surface'):
            raise HTTPException(409, 'Review the completed trial for these inputs.')
        source = folder/row['run_id']/'solve/surface.json'
        _check(not source.is_symlink() and source.stat().st_size < 4_000_000, 'Invalid trial surface.')
        raw = source.read_bytes()
        _check(hashlib.sha256(raw).hexdigest() == row['surface_hash'], 'Trial surface changed.')
        return Response(raw, media_type='application/json', headers={'Cache-Control':'no-store'})
    if req.action == 'status' and row['state'] != 'ready':
        return status
    if req.action != 'status' and (req.confirm is not True or status['ticket'] != req.ticket):
        raise HTTPException(409, 'Review this exact trial step before confirming.')
    if req.action == 'cancel':
        _reject('No current trial to cancel.')
    _check(not draft['design'], 'Review the open shared draft first.')
    try:
        pending = plan_preparation._compile(case, plan.document.design)
    except HTTPException as exc:
        if req.action == 'status' and exc.status_code == 422 and isinstance(exc.detail, str):
            return {'available': False, 'reason': exc.detail}
        raise
    if pending:
        if req.action == 'status':
            return {'available': False}
        _reject('Apply the confirmed inputs first.')
    if req.action == 'status':
        _machine(review)
        _adapter(kind).staged_files(case)
        return status
    stage = req.action
    if (stage, row['state']) not in (('mesh', 'ready'), ('mesh', 'failed'), ('mesh', 'cancelled'),
                                     ('solve', 'mesh_ready')) or _active is not None:
        raise HTTPException(409, 'Wait for the active trial or review the latest mesh check.')
    case_access.check_idle(case)
    adapter = _adapter(kind)
    staged = adapter.staged_files(case)
    inputs = {k: base64.b64encode(v).decode() for k,v in staged.items()}
    case_access.check_revision(case, revision)
    if stage == 'mesh':
        row = dict(run_id=uuid4().hex, inputs_digest=digest(inputs), kind=kind)
    else:
        _check(row['inputs_digest'] == digest(inputs), 'The staged inputs changed.')
    packet = dict(kind=kind, stage=stage, id=row['run_id'], files=inputs if stage=='mesh' else {},
                  commands=adapter.commands(stage), hashes=review['hashes'], mesh_hash=row.get('mesh_hash'))
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    row.update(stage=stage, current='', state='running', instance=_instance)
    _put(folder, row)
    _active = (case, folder)
    threading.Thread(target=_worker, args=(review, folder, packet), daemon=True).start()
    return _public(folder, row)


def _reject(detail):
    raise HTTPException(422, detail)


def trial(case, req):
    if not os.environ.get('PREPFOAM_TUTORIAL_REVIEW'):
        if req.action == 'status':
            return {'available': False}
        _reject('This service has no reviewed teaching VM.')
    try:
        with case_access.case_lock(case), _lock:
            return _run(case, req)
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as exc:
        message = str(exc) if type(exc) is ValueError else 'Check the reviewed local teaching VM.'
        if req.action == 'status':
            return {'available': False, 'reason': message}
        raise HTTPException(422, message) from exc


if __name__ == '__main__':
    import argparse
    p = argparse.ArgumentParser(description='Inspect a dedicated teaching VM. No case files are transferred.')
    p.add_argument('--cli', required=True)
    p.add_argument('--home', required=True)
    p.add_argument('--vm', required=True)
    a = p.parse_args()
    print(json.dumps(inspect(a.cli, a.home, a.vm), indent=2))
