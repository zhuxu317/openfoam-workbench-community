"""Persistent plugin grants and guarded operations over the existing Case services."""
from __future__ import annotations

from contextlib import closing, contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import time
import uuid

from fastapi import HTTPException
from core import case_access, case_paths, jobs
from core.config import PROJECT_ROOT

PROTOCOL = 2
VERSION = json.loads((PROJECT_ROOT / 'release.json').read_text())['version']
SUPPORTED = ("parameter_study", "surface_regions", "native_startup", "channel_verification", "custom_systems", "post_processing", "stage_status_assessment", "resolve_settings_reference", "read_settings_request", "stage_settings_proposal", "stage_plan_change", "apply_settings_proposal", "stage_solver_review", "accept_solver_review", "project_diagrams", "set_controldict", "generate_blockmesh", "save_case_configuration", "edit_case_inputs", "prepare_case", "geometry_draft")


def fail(status, code, message, **extra):
    raise HTTPException(status, {"code": code, "message": message, **extra})


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def db_path():
    return Path(os.environ.get("PREPFOAM_PLUGIN_DB", str(PROJECT_ROOT / "data/.prepfoam/plugin.sqlite3")))


@contextmanager
def db():
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with case_access.operation_lock, sqlite3.connect(path, timeout=20) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("CREATE TABLE IF NOT EXISTS records (kind TEXT, key TEXT, value TEXT, PRIMARY KEY(kind,key))")
        connection.execute("BEGIN IMMEDIATE")
        yield connection
    path.chmod(0o600)


def get(c, kind, key):
    row = c.execute("SELECT value FROM records WHERE kind=? AND key=?", (kind, key)).fetchone()
    return json.loads(row[0]) if row else None


def put(c, kind, key, value):
    c.execute("INSERT OR REPLACE INTO records VALUES (?,?,?)", (kind, key, json.dumps(value, allow_nan=False)))


def rows(c, kind):
    return [json.loads(row[0]) for row in c.execute("SELECT value FROM records WHERE kind=?", (kind,))]


def workspace():
    root = str(case_paths.DEFAULT_CASES_ROOT.resolve())
    with db() as c:
        value = get(c, "workspace", root)
        if not value:
            value = {"workspace_id": str(uuid.uuid4()), "root": root}
            put(c, "workspace", root, value)
    return value


def public_workspace_id():
    """Read the committed gateway identity without joining a Case mutation.

    A preparation can spend seconds validating files under operation_lock.
    Probes must not start a write transaction or wait for that lock. Keep
    initialization serialized, and never cache an identity across DB changes.
    """
    path = db_path().resolve()
    if path.is_file():
        root = str(case_paths.DEFAULT_CASES_ROOT.resolve())
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=1)) as connection:
            if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='records'").fetchone():
                record = get(connection, 'workspace', root)
                if record:
                    return record['workspace_id']
    return workspace()['workspace_id']


def resolve_case(case_id):
    with db() as c:
        record = get(c, "case", case_id)
    if not record:
        fail(404, "case_not_found", "Choose a Case from this workspace.")
    path = Path(record["path"])
    root = case_paths.DEFAULT_CASES_ROOT.resolve()
    if path.parent != root or path.resolve() != path or path.is_symlink() or path.name == "Templates" or not path.is_dir():
        fail(403, "case_outside_workspace", "The Case was moved or is outside this workspace.")
    return path


def bind_case(path):
    path = Path(path)
    if path.parent != case_paths.DEFAULT_CASES_ROOT.resolve() or path.is_symlink() or path.name.startswith('.') or path.name == 'Templates':
        fail(403, "case_outside_workspace", "Only direct non-symlink workspace Cases are shared.")
    with db() as c:
        existing = next((r for r in rows(c, "case") if r["path"] == str(path)), None)
        if existing:
            return existing
        # Reuse a saved Workbench identity when available, without rebuilding all Cases.
        manifest = path / '.prepfoam/agent/manifest.json'
        identity = json.loads(manifest.read_text()).get('case_id') if manifest.is_file() else None
        if not identity or get(c, "case", identity):
            identity = str(uuid.uuid4())
        value = {"case_id": identity, "path": str(path), "name": path.name}
        put(c, "case", identity, value)
        return value


def has_results(case):
    for path in case.iterdir():
        if not path.is_dir():
            continue
        try:
            value = float(path.name)
        except ValueError:
            continue
        if value > 0:
            return True
    return False


def state(case_id):
    from core.case_configuration import hydrate_workflow, read_document
    from core.solver_sources import source_properties
    case = resolve_case(case_id)
    metadata = case_paths.safe_case_file(case, '.viscfd_metadata.json')
    workflow = json.loads(metadata.read_text()).get('workflow', {}) if metadata.is_file() else {}
    workflow = hydrate_workflow(case, workflow)
    from core.geometry_workbench import workflow_patch as geometry_workflow_patch
    workflow.update(geometry_workflow_patch(case))
    from core.tutorial_projects import read_project
    workflow['projectDescription'] = read_project(case)
    control = case_paths.safe_case_file(case, 'system/controlDict')
    controls = source_properties('controlDict', control.read_text())[0] if control.is_file() else {}
    current_revision = case_access.revision(case)
    with db() as c:
        inspection = get(c, 'inspection', case_id)
    from core.case_check import saved_case_status
    summary = saved_case_status(case, workflow, current_revision, inspection)
    from core.project_environment import recorded_case_version
    return {**workspace(), 'host': socket.gethostname(), 'case_id': case_id, 'case_path': str(case), 'name': case.name,
            'revision': current_revision, 'openfoam_version': recorded_case_version(case)[0], 'workflow': workflow, 'controls': controls, 'case_status': summary,
            'has_mesh': summary['has_mesh'],
            'has_results': has_results(case) or summary['has_native_results'],
            'configuration': read_document(case), 'saved_state': True}


def state_with_input_changes(case_id):
    from core.input_changes import read_inputs
    case = resolve_case(case_id)
    with case_access.case_lock(case):
        saved = state(case_id)
        observed = read_inputs(case)
        if observed and observed['revision'] == saved['revision']:
            saved['input_changes'] = observed
        return saved


def note_target(identity, case_id, operation):
    if identity == 'workbench-ui':
        return
    resolve_case(case_id)
    with db() as c:
        put(c, 'target', identity + ':' + case_id, {'identity_id': identity, 'case_id': case_id,
            'operation': operation, 'at': time.time()})


def validate_action(action, case):
    from core.actions import ACTION_CATALOG, resolve_action_support
    from core.solvers import get_solver
    kind = action.get('kind')
    if kind not in SUPPORTED:
        fail(422, 'unsupported_action', 'This release executes only the listed Actions.', action_type=kind, supported=list(SUPPORTED))
    definition = ACTION_CATALOG[kind]
    if set(action) - set(definition.model.model_fields):
        fail(422, 'invalid_action', 'Unknown Action fields.')
    try:
        result = definition.model.model_validate(action).model_dump(mode='json')
        json.dumps(result, allow_nan=False)
    except ValueError:
        fail(422, 'invalid_action', 'Action parameters do not match the Catalog schema.')
    if kind == 'stage_plan_change':
        return result
    meta = case / '.viscfd_metadata.json'
    config = json.loads(meta.read_text()).get('workflow', {}).get('solverConfig', {}) if meta.is_file() else {}
    profile_id = config.get('profile')
    profile = get_solver(profile_id) if profile_id else None
    support = resolve_action_support(kind, profile_id=profile_id, profile_capabilities=profile.capabilities if profile else ())
    if not support.supported:
        fail(422, 'missing_capability', 'Selected profile lacks a required capability.', support=support.as_dict())
    if kind == 'set_controldict':
        field, value = result['field'], result['value']
        if field == 'write_control':
            valid = value in ('timeStep', 'runTime', 'adjustableRunTime', 'cpuTime', 'clockTime')
        elif field == 'adjust_time_step':
            valid = isinstance(value, bool)
        else:
            valid = isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value) and value > 0
        if not valid:
            fail(422, 'invalid_action', 'Invalid controlDict value; positive finite numeric values or the documented enum/bool are required.')
    return result


def apply_control(case, action):
    from core.solver_sources import SourceWriteRequest, apply_source_properties, source_revision, write_source
    path = case_paths.safe_case_file(case, 'system/controlDict')
    current = path.read_text()
    updated = apply_source_properties('controlDict', current, {action['field']: action['value']})
    # The same validated dictionary writer used by Properties; no bootstrap or nested AI.
    response = write_source(SourceWriteRequest(case_path=str(case), name='controlDict',
        content=updated, revision=source_revision(current)))
    return {'properties': response.properties, 'warnings': response.warnings}


def execute(identity, request):
    if request['action'].get('kind') == 'stage_plan_change':
        from core.simulation_plan_changes import Proposal, stage
        case = resolve_case(request['case_id'])
        action = validate_action(request['action'], case)
        if request.get('confirm'):
            fail(422, 'review_in_workbench', 'Confirm Simulation Plan changes in the Workbench review panel.')
        change = stage(case, identity, request['request_id'], request['expected_revision'],
                       Proposal.model_validate(action['proposal']), preview=request.get('preview', False))
        return {**change, 'case_id': request['case_id'], 'case_inputs_changed': False}
    if request['action'].get('kind') == 'surface_regions':
        from core.surface_region_authoring import operate
        action = validate_action(request['action'], resolve_case(request['case_id']))
        return operate(identity, {**request, 'action': action})
    if request['action'].get('kind') == 'channel_verification':
        from core.channel_verification import operate
        action = validate_action(request['action'], resolve_case(request['case_id']))
        return operate(identity, {**request, 'action': action})
    if request['action'].get('kind') == 'native_startup':
        from core.native_startup import operate
        action = validate_action(request['action'], resolve_case(request['case_id']))
        return operate(identity, {**request, 'action': action})
    if request['action'].get('kind') == 'parameter_study':
        from core.parameter_studies import operate
        action=validate_action(request['action'],resolve_case(request['case_id']))
        return operate(identity,{**request,'action':action})
    if request['action'].get('kind') == 'custom_systems':
        from core.custom_systems import operate
        action=validate_action(request['action'],resolve_case(request['case_id']))
        return operate(identity,{**request,'action':action})
    if request['action'].get('kind') == 'post_processing':
        from core.post_processing import operate
        action=validate_action(request['action'],resolve_case(request['case_id']))
        return operate(identity,{**request,'action':action})
    if request['action'].get('kind') == 'stage_status_assessment':
        from core.status_assessment import operate
        action=validate_action(request['action'],resolve_case(request['case_id']))
        return operate(identity,{**request,'action':action})
    if request['action'].get('kind') == 'project_diagrams':
        from core.project_diagrams import operate
        action=validate_action(request['action'],resolve_case(request['case_id']))
        return operate(identity,{**request,'action':action})
    if request['action'].get('kind') in ('stage_solver_review', 'accept_solver_review'):
        from core.solver_review import operate
        action = validate_action(request['action'], resolve_case(request['case_id']))
        return operate(identity, {**request, 'action': action})
    if request['action'].get('kind') == 'geometry_draft':
        from core.geometry_operations import operate
        action = validate_action(request['action'], resolve_case(request['case_id']))
        return operate(identity, {**request, 'action': action})
    if request['action'].get('kind') in ('read_settings_request', 'stage_settings_proposal'):
        from core.settings_suggestions import stage
        action = validate_action(request['action'], resolve_case(request['case_id']))
        return stage(identity, {**request, 'action': action})
    if request['action'].get('kind') in ('save_case_configuration', 'edit_case_inputs', 'prepare_case', 'apply_settings_proposal'):
        from core.actions import ACTION_CATALOG
        from core.case_configuration import Configuration, operate
        from pydantic import ValidationError
        try:
            model = ACTION_CATALOG[request['action']['kind']].model
            if set(request['action']) - set(model.model_fields):
                fail(422, 'invalid_action', 'Unknown Action fields.')
            model.model_validate(request['action'])
            if request['action']['kind'] == 'save_case_configuration':
                Configuration.model_validate(request['action'].get('configuration'))
        except ValidationError as exc:
            fail(422, 'invalid_configuration', 'Configuration schema validation failed.', errors=json.loads(exc.json(include_url=False)))
        return operate(identity, request)
    case = resolve_case(request['case_id'])
    key = identity + ':' + request['request_id']
    with case_access.case_lock(case):
        with db() as c:
            previous = get(c, 'operation', key)
            creation = get(c, 'creation', key)
        if creation:
            fail(409, 'request_id_conflict', 'Request ID already used to create a Case.')
        if previous:
            if previous['request'] != request:
                fail(409, 'request_id_conflict', 'Use a new request_id for a different operation.')
            return {**previous, 'status': 'unknown'} if previous['status'] == 'started' else previous
        case_access.check_revision(case, request['expected_revision'])
        case_access.check_idle(case)
        if request['action'].get('kind') == 'generate_blockmesh':
            from core.case_configuration import require_managed_blockmesh
            require_managed_blockmesh(case)
        action = validate_action(request['action'], case)
        if action['kind'] == 'generate_blockmesh':
            mesh_preflight(case)
            if not request.get('confirm') and not request.get('preview'):
                fail(409, 'confirmation_required', 'Mesh generation needs confirm=true for an explicitly requested task.')
            mesh_dependents = any(p.is_dir() and (p.name == 'postProcessing' or re.fullmatch(r'processors?\d+(?:_\d+-\d+)?', p.name)) for p in case.iterdir())
            if has_results(case) or mesh_dependents:
                fail(409, 'results_present', 'Mesh replacement with results, decomposition or postProcessing directories is not supported by this release. Use a new Case.')
        if request.get('preview'):
            extra={}
            if action['kind']=='generate_blockmesh':
                from core.managed_blockmesh import plan
                extra={'plan':plan(case)}
            return {'status': 'not_executed', 'action': action, 'revision': request['expected_revision'], 'validation': 'parameters-and-preconditions',**extra}
        record = {'operation_id': str(uuid.uuid4()), 'identity_id': identity, 'request': request,
                  'case_id': request['case_id'], 'status': 'started', 'at': time.time()}
        with db() as c:
            put(c, 'operation', key, record)
        try:
            if action['kind'] == 'set_controldict':
                record['result'] = apply_control(case, action)
                record['status'] = 'applied'
                record['revision'] = case_access.revision(case)
                record['committed_at'] = time.time()
            else:
                record['job_id'] = start_mesh_job(case, record['operation_id'], request['expected_revision'])
                record['status'] = 'queued' if (jobs.get(record['job_id']) and jobs.get(record['job_id']).extra.get('managed_admission') is True) else 'running'
        except Exception as exc:
            record['status'] = 'failed'
            record['error'] = exc.detail if isinstance(exc, HTTPException) else {'code': 'operation_failed', 'message': type(exc).__name__}
            record['revision'] = case_access.revision(case)
            if record['revision'] != request['expected_revision']:
                record['status'] = 'partial_failure'
                record['recovery'] = 'Saved inputs changed before the error. Inspect the Case; no rollback is claimed.'
        with db() as c:
            put(c, 'operation', key, record)
        return record


def mesh_preflight(case):
    import re
    from core.blockmesh_import import assert_execution_allowed, parse_blockmesh_summary, scan_blockmesh_source, FOAM_BASHRC, _section, _strip_comments
    if not FOAM_BASHRC.is_file():
        fail(409, 'missing_runtime', 'Configure the stock OpenFOAM mesh runtime first.')
    assert_execution_allowed(case)
    summary = parse_blockmesh_summary(case / 'system/blockMeshDict')
    blocks = _section(_strip_comments((case / 'system/blockMeshDict').read_text()), 'blocks')
    if len(re.findall(r'\bhex\b', blocks)) != len(summary['blocks']):
        fail(422, 'unsupported_mesh_recipe', 'Every block must have explicit literal cell counts for the plugin resource limit.')
    count = sum(math.prod(b['cell_counts']) for b in summary['blocks'])
    if count <= 0 or count > 200_000:
        fail(422, 'resource_limit', 'Plugin blockMesh is limited to 200,000 requested cells.', requested_cells=count)
    for name in ('topoSetDict', 'createPatchDict'):
        path = case / 'system' / name
        if path.exists() and not scan_blockmesh_source(path)['safe_for_mvp']:
            fail(422, 'unsafe_mesh_recipe', 'Executable/include directives are not supported in plugin mesh recipes.')


def start_mesh_job(case, operation_id, expected_revision):
    from core import managed_native,managed_blockmesh
    reviewed=managed_blockmesh.plan(case)
    if reviewed['input_revision']!=expected_revision:
        fail(409,'revision_conflict','Saved mesh inputs changed; review the current Case before retrying.')
    if not reviewed['admission']['can_queue']:
        fail(422,'mesh_resource_unavailable',reviewed['admission']['reason'],admission=reviewed['admission'])
    log_dir=case_paths.safe_case_file(case,'.prepfoam/plugin-jobs');log_dir.mkdir(parents=True,exist_ok=True)
    log=log_dir/f'{operation_id}.log';log.touch(exist_ok=False)
    job=jobs.new(str(case),str(log),kind='plugin-blockmesh',operation_id=operation_id,
        input_revision=expected_revision,plan=reviewed,stage='queued',managed_admission=True)
    try:managed_native.create(jobs._REGISTRY,job)
    except Exception as error:
        managed_native.reject_unsubmitted(jobs._REGISTRY,job,str(error));raise
    return job.id


def operation_rows(identity=None, limit=100):
    with db() as c:
        records = rows(c, 'operation')
    result = []
    # Older documentation receipts omitted audit metadata. Keep owner history
    # readable without inventing a time/identity or exposing it to another client.
    records = [r for r in records if identity is None or r.get('identity_id') == identity]
    for row in sorted(records, key=lambda r: r.get('at', 0), reverse=True)[:limit]:
        if row.get('job_id'):
            job = jobs.get(row['job_id'])
            if job and job.extra.get('managed_admission') is not True and job.extra.get('kind') != 'native-startup' and job.status == 'running' and job.process_pid:
                process = jobs._process_info(job.process_pid)
                if not process or process.state == 'Z' or process.start_ticks != job.extra.get('worker_start_ticks'):
                    jobs.finish(job.id, -1, 'Owned worker exited or changed identity before recording completion.')
                    job = jobs.get(job.id)
            if job and job.extra.get('managed_admission') is True:
                from core.managed_native import projection
                row['status']=projection(job)['state']
            elif job and job.extra.get('kind') == 'channel-verification':
                from core.channel_verification import state
                row['status'] = state(job)
            elif job and job.extra.get('kind') == 'native-startup':
                from core.native_supervision import projection
                row['status'] = projection(job)['state']
            else:
                row['status'] = ('completed' if job.status == 'done' else job.status) if job else 'unknown'
        elif row['status'] == 'started':
            row['status'] = 'unknown'
        if row.get('request', {}).get('action', {}).get('kind') == 'geometry_draft':
            request = row['request']; command = request['action']['command']; geometry_result = row.get('result', {})
            row = {key: value for key, value in row.items() if key not in {'request', 'result', 'plan'}}
            row['request'] = {'request_id': request['request_id'], 'action': {'kind': 'geometry_draft',
                'command': {key: command.get(key) for key in ('mode', 'session_id', 'version')}}}
            row['result'] = {'geometry_revision': geometry_result.get('geometry_revision'),
                'session': {key: geometry_result.get('session', {}).get(key) for key in ('session_id', 'version')}}
        elif row.get('request', {}).get('action', {}).get('kind') in ('save_case_configuration', 'edit_case_inputs', 'prepare_case', 'apply_settings_proposal'):
            request = row['request']
            row = {k: v for k, v in row.items() if k not in ('persisted', 'geometry', 'changes', 'request', 'preparation')}
            row['request'] = {'request_id': request['request_id'], 'action': {'kind': request['action']['kind']}}
        elif 'persisted' in row:
            row = {k: v for k, v in row.items() if k != 'persisted'}
        result.append(row)
    return result
