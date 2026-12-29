"""Case-owned solver Systems, independent input migration and explicit review."""
from __future__ import annotations

from contextlib import ExitStack
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
import uuid
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit

from fastapi import HTTPException

from core import case_access, case_paths, custom_systems as systems, project_environment
from core.case_documents import document_revision, read_bytes, write_bytes
from core.case_fields import literal_dictionary, native_regions
from core.openfoam_compatibility import probe_runtime, runtime_inventory, version_name
from core.runtime_solver_catalog import discover

TYPE = 'workbench.solver-plan'
MARKER = '.prepfoam/solver-change.json'
OP_ROOT = '.prepfoam/solver-changes/'
MAX_FILES = 4000
MAX_BYTES = 512 * 1024 * 1024
FLOW = {'simpleFoam', 'pimpleFoam'}
APPLICATION = re.compile(r'^[A-Za-z][A-Za-z0-9_]{0,79}$')
GEOMETRY_SUFFIXES = {'.scad', '.msh', '.stl', '.obj', '.ply', '.step', '.stp', '.iges', '.igs', '.brep', '.fcstd', '.prt', '.glb', '.gltf'}
REQUEST_ID = re.compile(r'^[a-f0-9-]{36}$')


def _fail(status, message):
    raise HTTPException(status, message)


def _json(case, name):
    raw = read_bytes(case, name)
    if not raw:
        return {}
    try:
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError()
        return value
    except ValueError:
        _fail(409, f'{name} is invalid; preserve it before repair.')


def _write(case, name, value):
    raw = read_bytes(case, name)
    write_bytes(case, name, (json.dumps(value, indent=2) + '\n').encode(), document_revision(raw))


def _application(case):
    values, _ = literal_dictionary(case, 'system/controlDict')
    application = values.get(('application',), '')
    if not APPLICATION.fullmatch(application):
        _fail(422, 'A literal native application is required for solver selection.')
    return application


def _version(case):
    from core.solver_context import case_solver_context
    return version_name(case_solver_context(case)['solver']['version'])


def _instance(project, instance_id):
    row = next((row for row in project['instances'] if row['id'] == instance_id and not row['archived']), None)
    if not row or row['type_id'] != TYPE:
        _fail(404, 'Select an active solver System.')
    return row


def _bound_case(binding):
    case = case_paths.validate_case_path(binding['case_path'], require_openfoam_case=True)
    if _application(case) != binding['application']:
        _fail(409, 'The bound Case application changed. Review and relink the solver System.')
    return case


def source_case(owner, project, instance_id):
    if instance_id in {'simplefoam', 'firefoam', 'foam-generic'}:
        application = _application(owner)
        active = 'simplefoam' if application == 'simpleFoam' else 'firefoam' if application == 'fireFoam' else 'foam-generic'
        if instance_id != active or instance_id in project['hidden_systems']:
            _fail(409, 'The selected native solver card is no longer active.')
        return owner
    _instance(project, instance_id)
    binding = project['solver_bindings'].get(instance_id)
    return _bound_case(binding) if binding else owner


def options(owner, instance_id, runtime_id=''):
    saved = systems.read_project(owner)
    source = source_case(owner, saved['document'], instance_id)
    inventory = runtime_inventory()['runtimes']
    record = project_environment.stored(source)
    preferred = runtime_id or (record or {}).get('selection', {}).get('runtime_id')
    if not preferred:
        version = _version(source)
        preferred = next((row['id'] for row in inventory if row['configured'] and row['version'] == version), '')
    if not preferred:
        preferred = next((row['id'] for row in inventory if row['configured'] and row['in_target_range']), '')
    catalog, runtime = [], None
    if preferred:
        runtime = probe_runtime(preferred, 'simpleFoam')
        if runtime['status'] != 'identity_verified' or not runtime.get('solver_available'):
            _fail(409, 'This stock installation cannot provide a verified solver catalog.')
        try:
            catalog = discover(runtime, 'simpleFoam')['solvers']
        except ValueError as error:
            _fail(409, str(error))
    return {'project_revision': saved['revision'], 'input_revision': saved['input_revision'],
            'source_case_path': str(source), 'source_revision': case_access.revision(source),
            'source_application': _application(source), 'source_version': _version(source),
            'runtime_id': preferred, 'runtime': runtime, 'runtimes': inventory, 'solvers': catalog}


def review_status(case):
    marker = _json(case, MARKER)
    if not marker:
        return None
    current = case_access.revision(case)
    reviewed = marker.get('status') == 'reviewed' and marker.get('reviewed_revision') == current
    return {**marker, 'case_path':str(case), 'requires_review': not reviewed, 'input_revision': current,
            'marker_revision': document_revision(read_bytes(case, MARKER))}


def require_review(case):
    status = review_status(case)
    if status and status['requires_review']:
        _fail(409, 'This solver change needs review of its current target inputs before solving. Open Solver change review in the target Case.')


def states(owner):
    from core.case_check import build_case_check, saved_case_status
    from core.simulation_plan import read_plan
    saved = systems.read_project(owner)
    result, observed = {}, {}
    for instance in saved['document']['instances']:
        if instance['archived'] or instance['type_id'] != TYPE:
            continue
        binding = saved['document']['solver_bindings'].get(instance['id'])
        if not binding:
            result[instance['id']] = {'status': 'unbound'}
            continue
        try:
            case = _bound_case(binding)
            if str(case) not in observed:
                report = build_case_check(case)
                revision = case_access.revision(case)
                pending = review_status(case)
                stage = lambda key, label: {'key': key, 'label': label}
                mesh = report['mesh']['exists']
                geometry = mesh or (case / 'geometry/active.json').is_file() or (case / 'constant/triSurface').is_dir() or (case / 'system/blockMeshDict').is_file()
                setup_errors = [issue for issue in report['issues'] if issue['severity'] == 'error' and not issue['code'].startswith(('mesh-', 'checkmesh-'))]
                facts = saved_case_status(case, _json(case, '.viscfd_metadata.json').get('workflow', {}), revision, None)
                task = facts.get('native_startup_task')
                results = float(report['results']['latest_time'] or 0) > 0 or facts['has_native_results']
                stale = facts['has_native_results'] and facts['native_results_current'] is False
                solution = stage('stale' if stale else 'complete' if results else 'waiting',
                                 'Target results use earlier inputs; inspect before reuse' if stale else
                                 'Target Case results present; convergence is separate' if results else 'No target solver run is recorded')
                if task:
                    state = task['status']
                    if state == 'observation_unknown':
                        solution = stage('review', 'Target task observation is unknown; inspect the existing task')
                    elif task['execution'].get('blocking') or state in {'queued', 'running'}:
                        solution = stage('update', 'Target solver task: ' + state)
                    elif state in {'failed', 'cancelled'}:
                        solution = stage('conflict' if state == 'failed' else 'review', 'Target solver task: ' + state)
                    elif state == 'done' and not task['current']:
                        solution = stage('stale', 'Target task completed against earlier saved inputs')
                observed[str(case)] = {'status': 'bound', 'case_path': str(case), 'case_name': case.name,
                    'application': binding['application'], 'revision': revision, 'review': pending,
                    'native_task': {key: task[key] for key in ('job_id', 'status', 'current')} | {'blocking': task['execution'].get('blocking', False)} if task else None,
                    'stages': {
                        'Plan': stage('complete' if read_plan(case)['status'] == 'authored' else 'waiting', 'Review the target Case study plan'),
                        'Geometry': stage('complete' if geometry else 'waiting', 'Target Case geometry source' if geometry else 'Choose target geometry'),
                        'Mesh': stage('review' if mesh else 'waiting', 'Target mesh present; quality and physics compatibility require separate review' if mesh else 'Generate a target mesh'),
                        'Setup': stage('update' if pending and pending['requires_review'] else 'conflict' if setup_errors else 'review', 'Complete and review target solver inputs' if setup_errors or pending and pending['requires_review'] else 'Inspect the target native inputs'),
                        'Solution': solution,
                        'Results': stage('stale' if stale else 'complete' if results else 'waiting', 'Target results use earlier inputs' if stale else 'Target Case results only' if results else 'No target results; source results were not inherited'),
                    }}
            result[instance['id']] = observed[str(case)]
        except HTTPException as error:
            result[instance['id']] = {'status': 'unavailable', 'error': str(error.detail)}
    return {'case_path': str(owner), 'project_revision': saved['revision'], 'systems': result}


def _hash_file(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def _root_geometry(path):
    name = path.name.lower()
    return path.suffix.lower() in GEOMETRY_SUFFIXES or any(name.endswith(ext + '.gz') for ext in ('.stl', '.obj', '.msh'))


def _inputs(case):
    selected, total = [], 0
    def add(path):
        nonlocal total
        if path.is_symlink():
            _fail(403, 'Resolve source input symlinks before migrating a Case.')
        if not path.is_file():
            return
        size = path.stat().st_size
        total += size
        if total > MAX_BYTES or len(selected) >= MAX_FILES:
            _fail(413, 'Selected geometry and native inputs exceed the 512 MiB / 4000-file migration limit.')
        selected.append({'path': path.relative_to(case).as_posix(), 'size': size, 'sha256': _hash_file(path)})
    for root in ('0', '0.orig', 'system', 'constant', 'geometry', 'LICENSES'):
        base = case / root
        if base.is_symlink():
            _fail(403, 'Resolve source input symlinks before migrating a Case.')
        if not base.is_dir():
            continue
        for current, dirs, files in os.walk(base, followlinks=False):
            if any((Path(current) / name).is_symlink() for name in dirs + files):
                _fail(403, 'Source inputs contain symbolic links; no migration was created.')
            if root == 'geometry' and Path(current) == base:
                dirs[:] = [name for name in dirs if name not in ('sessions', 'drafts', 'cache')]
            for name in sorted(files):
                add(Path(current) / name)
    for path in sorted(case.iterdir()):
        if _root_geometry(path):
            add(path)
    return sorted(selected, key=lambda item: item['path'])


def _geometry(source, destination, copies):
    geometry = _json(source, '.viscfd_metadata.json').get('workflow', {}).get('geometry') or {}
    active = {item['path'] for item in copies if item['target'] == item['path']}
    def relative(value):
        path = Path(value)
        if path.is_absolute() or '..' in path.parts:
            _fail(422, 'Geometry references must stay inside the selected source Case.')
        name = path.as_posix().rstrip('/')
        if name not in {'', '.'} and name not in active and not any(item.startswith(name + '/') for item in active):
            _fail(422, f'Geometry reference is not in the migration inputs: {name}. Save the asset inside the Case geometry directory and preview again.')
        return '' if name == '.' else name
    def relocate(value, key=''):
        if isinstance(value, list):
            return [relocate(item) for item in value]
        if isinstance(value, dict):
            return {key: item if key in {'provenance', 'origin', 'history', 'source_case_path', 'origin_case_path', 'original_case_path'} else relocate(item, key)
                    for key, item in value.items()}
        if not isinstance(value, str):
            return value
        if value == str(source) or value.startswith(str(source) + '/'):
            name = relative(value[len(str(source)):].lstrip('/'))
            return str(destination / name)
        url = urlsplit(value)
        if not url.scheme and not url.netloc:
            for prefix in ('/results/static/', '/api/results/static/'):
                head = prefix + source.name + '/'
                if unquote(url.path).startswith(head):
                    name = relative(unquote(url.path)[len(head):])
                    return urlunsplit(('', '', prefix + quote(destination.name) + '/' + quote(name, safe='/'), url.query, url.fragment))
            query = parse_qsl(url.query, keep_blank_values=True)
            if any(key == 'case_path' and item == str(source) for key, item in query):
                return urlunsplit(('', '', url.path, urlencode([(key, str(destination) if key == 'case_path' and item == str(source) else item) for key, item in query]), url.fragment))
        if (key in {'path', 'file', 'source_file'} or key.endswith(('_path', '_url'))) and not url.scheme and not url.netloc and not value.startswith('/') and _root_geometry(Path(value)):
            relative(value)
        return value
    value = relocate(geometry)
    value.update(case_path=str(destination), case_name=destination.name)
    value.setdefault('params', {})['migration_mesh_review'] = True
    return value


def _block(text, key, body):
    from core.solver_sources import _foam_block
    current = _foam_block(text, key)
    if current is None:
        return text + '\n' + key + '\n{\n' + body + '\n}\n'
    pattern = re.search(r'(?m)^\s*' + re.escape(key) + r'\s*\{', text)
    start = text.find('{', pattern.start())
    end = start + 1 + len(current)
    return text[:pattern.start()] + '\n' + key + '\n{\n' + body + '\n}' + text[end + 1:]


def _flow_changes(source, application, version):
    from core.native_case import strip_comments, UNSAFE
    from core.solver_sources import _foam_block
    reasons = []
    if _application(source) not in FLOW or application not in FLOW:
        reasons.append('The target changes solver family; source physical fields and models remain reference material.')
    if _version(source) != version:
        reasons.append('The target OpenFOAM version differs; native physics dictionaries need version-specific review.')
    if native_regions(source):
        reasons.append('Regional meshes/models require an explicit target-region mapping.')
    if (source / 'constant/dynamicMeshDict').exists():
        reasons.append('Moving-mesh settings cannot be converted to another solver automatically.')
    values, unresolved = literal_dictionary(source, '0/p')
    if unresolved or values.get(('dimensions',), '').split() != '[ 0 2 -2 0 0 0 0 ]'.split() or values.get(('FoamFile', 'class')) != 'volScalarField':
        reasons.append('Kinematic pressure could not be verified; pressure must be rebuilt for the target physics.')
    velocity, unresolved = literal_dictionary(source, '0/U')
    if unresolved or velocity.get(('dimensions',), '').split() != '[ 0 1 -1 0 0 0 0 ]'.split() or velocity.get(('FoamFile', 'class')) != 'volVectorField':
        reasons.append('The source initial velocity field could not be verified.')
    texts = {}
    for name in ('fvSchemes', 'fvSolution'):
        path = source / 'system' / name
        if not path.is_file() or path.stat().st_size > 2_000_000:
            reasons.append(name + ' is missing or exceeds literal conversion limits.')
            continue
        raw = path.read_bytes()
        texts[name] = strip_comments(raw.decode(errors='replace'))
        if b'#' in raw or UNSAFE.search(raw):
            reasons.append(name + ' contains directives/code; inspect its target form explicitly.')
    if reasons:
        return {}, reasons
    schemes = _block(texts['fvSchemes'], 'ddtSchemes', '    default ' + ('steadyState' if application == 'simpleFoam' else 'Euler') + ';')
    solution = texts['fvSolution']
    old = 'SIMPLE' if _application(source) == 'simpleFoam' else 'PIMPLE'
    values, unresolved = literal_dictionary(source, 'system/fvSolution')
    if unresolved or _foam_block(solution, old) is None:
        return {}, ['The original pressure-velocity algorithm is not a literal supported dictionary.']
    old_body = _foam_block(solution, old)
    match = re.search(r'(?m)^\s*' + old + r'\s*\{', solution)
    start = solution.find('{', match.start()); end = start + len(old_body) + 2
    solution = solution[:match.start()] + solution[end:]
    entries = '    nNonOrthogonalCorrectors 0;\n'
    for key in ('pRefCell', 'pRefValue'):
        value = values.get((old, key))
        if value is not None:
            try:
                if not math.isfinite(float(value)):
                    raise ValueError()
            except ValueError:
                return {}, ['Pressure reference values require manual review.']
            entries += f'    {key} {value};\n'
    if application == 'pimpleFoam':
        entries += '    nOuterCorrectors 1;\n    nCorrectors 2;\n'
    solution = _block(solution, 'SIMPLE' if application == 'simpleFoam' else 'PIMPLE', entries)
    return {'system/fvSchemes': schemes, 'system/fvSolution': solution}, []


def _control(request):
    interval = 'timeStep' if request['time_mode'] == 'iteration' else 'runTime'
    return ('FoamFile\n{\n    version 2.0;\n    format ascii;\n    class dictionary;\n    object controlDict;\n}\n'
            f"application {request['application']};\nstartFrom startTime;\nstartTime 0;\nstopAt endTime;\n"
            f"endTime {request['end_time']:g};\ndeltaT {request['delta_t']:g};\nwriteControl {interval};\n"
            f"writeInterval {request['write_interval']:g};\npurgeWrite 0;\nwriteFormat ascii;\nwritePrecision 8;\nrunTimeModifiable true;\n")


def _plan(source, request, runtime):
    files = _inputs(source)
    changes, reasons = _flow_changes(source, request['application'], runtime['version'])
    changes['system/controlDict'] = _control(request)
    automatic = not reasons
    mesh_dicts = {'blockMeshDict', 'snappyHexMeshDict', 'surfaceFeatureExtractDict', 'surfaceFeaturesDict', 'meshQualityDict'}
    copies = []
    for item in files:
        path = Path(item['path'])
        geometry = len(path.parts) == 1 and _root_geometry(path) or path.parts[0] in ('geometry', 'LICENSES') or path.parts[0] == 'constant' and ('polyMesh' in path.parts or 'triSurface' in path.parts)
        native = automatic and path.parts[0] in ('0', '0.orig', 'constant', 'system') or path.parts[0] == 'system' and path.name in mesh_dicts
        target = item['path'] if geometry or native else '.prepfoam/solver-source/' + item['path']
        if target in changes:
            target = '.prepfoam/solver-source/' + item['path']
        copies.append({**item, 'target': target})
    geometry = _geometry(source, case_paths.DEFAULT_CASES_ROOT / request['name'], copies)
    summary = {'recipe': 'literal-incompressible' if automatic else 'target-setup-draft',
        'reasons': reasons, 'source_manifest': project_environment.digest(files),
        'copy_bytes': sum(item['size'] for item in files), 'copy_files': len(files),
        'retained': ['Published geometry and Case-root CAD/Gmsh inputs with relocated active references', 'Saved mesh topology (quality/physics review required)', 'Source input references'],
        'rebuilt': ['Solver application and time controls', 'SIMPLE/PIMPLE and temporal schemes' if automatic else 'Target physics setup; no fuel, density, temperature or species values guessed'],
        'excluded': ['Source results and time directories', 'Run/validation receipts and jobs', 'Source solver functions and control libraries', 'Old report/result connections'],
        'required_review': ['Target material and physical models', 'Pressure units and initial fields', 'Every target mesh patch boundary condition', 'Time/iteration controls and numerical schemes', 'Mesh quality and target run support'],
        'changes': [{'path': path, 'after': text} for path, text in changes.items()],
        'output_digest': project_environment.digest([copies, changes, geometry])}
    return summary, copies, changes


def _op_name(request_id):
    if not REQUEST_ID.fullmatch(request_id):
        _fail(422, 'Use the original UUID request ID for this solver operation.')
    return OP_ROOT + request_id + '.json'


def preview(owner, request):
    name = _op_name(request['request_id'])
    previous = _json(owner, name)
    if previous:
        if previous['request'] != request:
            _fail(409, 'This request ID belongs to another solver change.')
        return previous
    saved = systems.read_project(owner)
    if saved['revision'] != request['expected_revision']:
        _fail(409, 'Project Systems changed. Refresh them before previewing the solver change.')
    case_access.check_revision(owner, request['input_revision'])
    source = source_case(owner, saved['document'], request['instance_id'])
    case_access.check_idle(source)
    runtime = probe_runtime(request['runtime_id'], request['application'])
    if runtime['status'] != 'identity_verified' or not runtime.get('solver_available') or runtime['version'] not in project_environment.VERSIONS:
        _fail(422, 'Choose an installed, verified stock target solver and runtime.')
    if runtime.get('release_channel') == 'prerelease' and not request['accept_prerelease']:
        _fail(422, 'Explicitly accept the RC-labelled target installation before creating its Case.')
    discovered = discover(runtime, request['application'])
    if not any(row['application'] == request['application'] for row in discovered['solvers']):
        _fail(422, 'The target executable was not identified as an installed solver.')
    if request['application'] in FLOW | {'fireFoam', 'buoyantPimpleFoam'}:
        expected_mode = 'iteration' if request['application'] == 'simpleFoam' else 'time'
        if request['time_mode'] != expected_mode:
            _fail(422, 'The target time/iteration mode does not match this solver.')
    if request['time_mode'] == 'iteration' and (request['delta_t'] != 1 or not request['end_time'].is_integer() or not request['write_interval'].is_integer()):
        _fail(422, 'Steady controls require integer iteration limits/output intervals and deltaT=1.')
    target = case_paths.DEFAULT_CASES_ROOT / request['name']
    if request['name'] == 'Templates':
        _fail(422, 'Templates is reserved; choose a new target Case name.')
    if target.exists() or target.is_symlink():
        _fail(409, 'The destination already exists. Choose a new Case name; existing Cases are never replaced.')
    summary, _, _ = _plan(source, request, runtime)
    value = {'request': request, 'source_case_path': str(source), 'source_revision': case_access.revision(source),
        'source_application': _application(source), 'source_version': _version(source),
        'destination': str(target), 'runtime_fingerprint': runtime['fingerprint'], 'target_version': runtime['version'],
        'plan': summary, 'scope': 'Create an independent target Case and rebind this card. The original Case, drafts and results remain unchanged; no computation is started.'}
    value['preview_hash'] = project_environment.digest(value)
    value.update(status='previewed', created_at=time.time())
    _write(owner, name, value)
    return value


def _solver_plugin():
    return systems.Plugin(manifest=systems.Manifest(id=TYPE, version='1.0.0', name='Solver plan',
        description='A solver choice for project planning. Open a matching Case to configure or run the solver.',
        category='solvers', icon='analysis', ports=[
            systems.Port(id='geometry', label='Geometry', direction='in', data_type='geometry'),
            systems.Port(id='results', label='Results', direction='out', data_type='results')],
        parameters=[systems.Parameter(name='application', label='Solver', kind='string'),
                    systems.Parameter(name='runtime', label='Observed runtime', kind='string')]), origin='Workbench').model_dump(mode='json')


def _attach(owner, request, record, runtime, operation_id=''):
    saved = systems.read_project(owner)
    if saved['revision'] != request['expected_revision']:
        _fail(409, 'Project Systems changed before the new Case could be attached.')
    case_access.check_revision(owner, request['input_revision'])
    document = copy.deepcopy(saved['document'])
    old_id = request['instance_id']
    if old_id in {'simplefoam', 'firefoam', 'foam-generic'}:
        source_case(owner, document, old_id)
        plugin = next((row for row in document['plugins'] if row['manifest']['id'] == TYPE), None)
        if not plugin:
            document['plugins'].append(_solver_plugin())
        new_id = 'sys_' + uuid.uuid4().hex[:16]
        document['instances'].append(systems.Instance(id=new_id, type_id=TYPE, title=request['application'], host='server',
            values={'application': request['application'], 'runtime': runtime['version']}).model_dump(mode='json'))
        document['positions'][new_id] = request['position']
        document['hidden_systems'] = list(dict.fromkeys([*document['hidden_systems'], old_id]))
    else:
        row = _instance(document, old_id)
        new_id = old_id
        if row['title'] == row['values'].get('application'):
            row['title'] = request['application']
        row['values'].update(application=request['application'], runtime=runtime['version'])
        row['host'] = 'server'
    touches = lambda port: port.startswith(old_id + ':') or port.startswith(old_id + '-')
    incoming = [link for link in document['links'] if touches(link['target']) and link['target'].endswith((':geometry', '-geometry-in'))]
    document['links'] = [link for link in document['links'] if not touches(link['source']) and not touches(link['target'])]
    document['links'].extend({'source': link['source'], 'target': new_id + ':geometry'} for link in incoming)
    document['solver_bindings'][new_id] = systems.SolverBinding(case_path=record['path'], case_id=record['case_id'],
        application=request['application'], runtime_id=request['runtime_id'], version=runtime['version'], operation_id=operation_id).model_dump(mode='json')
    value = systems.Project.model_validate(document).model_dump(mode='json')
    write_bytes(owner, systems.DOCUMENT, (json.dumps(value, indent=2) + '\n').encode(), saved['revision'])
    return {'instance_id': new_id, 'project': systems.read_project(owner)}


def _populate(source, staging, destination, request, runtime, copies, changes, operation_id, owner):
    for item in copies:
        target = staging / item['target']
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / item['path'], target)
        if _hash_file(target) != item['sha256']:
            _fail(409, 'A source input changed while it was being copied. Preview the current saved inputs again.')
    for name, text in changes.items():
        target = staging / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    for name in ('0', 'constant', 'system'):
        (staging / name).mkdir(exist_ok=True)
    from core.solvers import SOLVERS
    profile = next((row for row in SOLVERS if not row.key.startswith('fm-') and row.application == request['application'] and row.openfoam_version == runtime['version']), None)
    geometry = _geometry(source, destination, copies)
    workflow = {'caseName': destination.name, 'geometry': geometry,
        'solverConfig': {'application': request['application'], 'profile': profile.key if profile else None,
                         'openfoam_version': runtime['version'], 'distribution': 'openfoam-com',
                         'transient': request['time_mode'] == 'time'},
        'controlDict': {'application': request['application'], 'end_time': request['end_time'],
                        'delta_t': request['delta_t'], 'write_interval': request['write_interval']},
        'configurationStatus': {'runnable': False, 'dictionaries': 'review_required'}, 'jobId': None}
    (staging / '.viscfd_metadata.json').write_text(json.dumps({'schema_version': '1', 'case_name': destination.name, 'workflow': workflow}, indent=2) + '\n')
    capabilities = set(project_environment.required_capabilities(staging, request['application']))
    packages = project_environment.catalog()
    covering = next((row['id'] for row in packages['capabilities'] if request['application'] in row.get('applications', [])), None)
    if covering:
        capabilities.add(covering)
    environment = {'schema_version': 1, 'selection': {'runtime_id': request['runtime_id'], 'capabilities': sorted(capabilities), 'knowledge': [],
                   'accept_prerelease': request['accept_prerelease']},
        'binding': {key: runtime.get(key) for key in ('id', 'version', 'patch', 'distribution', 'package_version', 'release_channel', 'fingerprint', 'application')},
        'packages': {'capabilities': [row for row in packages['capabilities'] if row['id'] in capabilities], 'knowledge': []}}
    # Discovery for unsupported solvers grants no fabricated execution capability.
    if covering:
        _write(staging, project_environment.FILE, environment)
    _write(staging, MARKER, {'schema_version': 1, 'operation_id': operation_id, 'owner_case_path': str(owner),
        'source_case_path': str(source), 'source_revision': case_access.revision(source), 'application': request['application'],
        'runtime_id': request['runtime_id'], 'version': runtime['version'], 'status': 'review_required',
        'created_at': time.time(), 'scope': 'Independent target setup; source outputs and validation are not inherited.'})
    (staging / 'README_SOLVER_CHANGE.md').write_text(
        '# Solver change setup\n\nTarget: ' + request['application'] + ' / ' + runtime['version'] + '\n\n'
        'Source Case: ' + str(source) + '\n\nThe original Case is retained. Source physics not compatible with the target is stored under '
        '`.prepfoam/solver-source/`. Review all target physics, pressure units, patch conditions, numerical and time settings. '
        'No source results, jobs or validation were inherited. Complete Solver change review before using supported run controls.\n')
    from core.case_guide import write_initial_guide
    write_initial_guide(staging, name=destination.name, case_path=str(destination))
    from core.project_diagrams import initialize
    initialize(staging)


def operation(owner, request_id):
    value = _json(owner, _op_name(request_id))
    if not value:
        _fail(404, 'No saved solver change exists for this request ID.')
    name = value.get('request', {}).get('name', '')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,99}', name) or value.get('destination') != str(case_paths.DEFAULT_CASES_ROOT / name):
        _fail(409, 'The saved solver change destination is invalid; preserve its record before repair.')
    if value['status'] == 'started':
        target = Path(value['destination'])
        marker = _json(target, MARKER) if target.is_dir() else {}
        if case_paths.is_openfoam_case(target) and marker.get('operation_id') == request_id and marker.get('owner_case_path') == str(owner):
            binding = next(((key, binding) for key, binding in systems.read_project(owner)['document']['solver_bindings'].items()
                            if binding['operation_id'] == request_id and binding['case_path'] == str(target)), None)
            value.update(status='applied' if binding else 'created_unlinked', case_path=str(target),
                         instance_id=binding[0] if binding else '', reason='Recovered the original request; no new Case was created.')
        else:
            value.update(status='unknown', reason='The original request has no confirmed target. Inspect it before retrying; do not create a second request automatically.')
    return value


def apply(owner, request_id, preview_hash, confirm):
    if not confirm:
        _fail(422, 'Confirm the reviewed solver change explicitly.')
    record = operation(owner, request_id)
    if record['preview_hash'] != preview_hash:
        _fail(409, 'The submitted preview does not match the frozen solver change.')
    if record['status'] != 'previewed':
        return record
    request = record['request']
    target = case_paths.DEFAULT_CASES_ROOT / request['name']
    source = case_paths.validate_case_path(record['source_case_path'], require_openfoam_case=True)
    with ExitStack() as stack:
        for case in sorted({owner, source, target}):
            stack.enter_context(case_access.case_lock(case))
        current = operation(owner, request_id)
        if current['status'] != 'previewed':
            return current
        saved = systems.read_project(owner)
        if saved['revision'] != request['expected_revision']:
            _fail(409, 'Project Systems changed since preview. Keep the source and preview the current state again.')
        if source_case(owner, saved['document'], request['instance_id']) != source:
            _fail(409, 'The solver System was rebound after preview.')
        case_access.check_revision(owner, request['input_revision'])
        case_access.check_revision(source, record['source_revision'])
        case_access.check_idle(source)
        if target.exists() or target.is_symlink():
            _fail(409, 'The target Case already exists; it will not be overwritten.')
        runtime = probe_runtime(request['runtime_id'], request['application'])
        if runtime.get('fingerprint') != record['runtime_fingerprint'] or runtime['status'] != 'identity_verified' or not runtime.get('solver_available'):
            _fail(409, 'The target runtime changed since preview. Inspect it and preview again.')
        plan, copies, changes = _plan(source, request, runtime)
        if plan['output_digest'] != record['plan']['output_digest']:
            _fail(409, 'Source inputs or the migration recipe changed after preview.')
        record.update(status='started')
        _write(owner, _op_name(request_id), record)
        owned_target = False
        try:
            root = case_paths.DEFAULT_CASES_ROOT
            with tempfile.TemporaryDirectory(prefix='.solver-change-', dir=root) as temp:
                staging = Path(temp) / 'case'; staging.mkdir()
                _populate(source, staging, target, request, runtime, copies, changes, request_id, owner)
                case_access.check_revision(source, record['source_revision'])
                if _plan(source, request, runtime)[0]['output_digest'] != record['plan']['output_digest']:
                    _fail(409, 'Source geometry or inputs changed during creation; no target was published.')
                if target.exists() or target.is_symlink():
                    _fail(409, 'A target appeared while the Case was being prepared. It was not replaced.')
                target.mkdir()
                owned_target = True
                # Publish system last so a partially moved folder is not an OpenFOAM Case.
                for child in sorted(staging.iterdir(), key=lambda path: (path.name == 'system', path.name)):
                    os.rename(child, target / child.name)
            from core import plugin_workspace
            bound = plugin_workspace.bind_case(target)
            record['case_id'] = bound['case_id']
            result = _attach(owner, request, bound, runtime, request_id)
            record.update(status='applied', case_path=str(target), case_id=bound['case_id'], instance_id=result['instance_id'],
                          completed_at=time.time(), source_inputs_changed=False, mesh_started=False, solver_started=False)
        except Exception as error:
            status = 'created_unlinked' if owned_target and case_paths.is_openfoam_case(target) else 'partial_failure' if owned_target else 'failed'
            record.update(status=status, case_path=str(target) if owned_target else '', error=str(getattr(error, 'detail', error)))
        _write(owner, _op_name(request_id), record)
        return record


def link(owner, request):
    target = case_paths.validate_case_path(request['target_case_path'], require_openfoam_case=True)
    with ExitStack() as stack:
        for path in sorted({owner, target}):
            stack.enter_context(case_access.case_lock(path))
        case_access.check_revision(target, request['target_revision'])
        if _application(target) != request['application']:
            _fail(422, 'Choose a Case whose saved native application matches the solver System.')
        runtime = probe_runtime(request['runtime_id'], request['application'])
        if runtime['status'] != 'identity_verified' or not runtime.get('solver_available') or _version(target) != runtime['version']:
            _fail(422, 'The target Case version and installed runtime must match before linking.')
        from core import plugin_workspace
        bound = plugin_workspace.bind_case(target)
        return {'status': 'linked', 'case_path': str(target), **_attach(owner, request, bound, runtime), 'case_inputs_changed': False}


def matching_cases(owner, application):
    if not APPLICATION.fullmatch(application):
        _fail(422, 'Choose a literal solver application.')
    rows = []
    for index, path in enumerate(sorted(case_paths.DEFAULT_CASES_ROOT.iterdir())):
        if index > 500:
            break
        if not path.is_dir() or path.is_symlink() or path.name.startswith('.') or not (path / 'system/controlDict').is_file():
            continue
        try:
            if _application(path) == application:
                rows.append({'case_path': str(path), 'name': path.name, 'version': _version(path), 'revision': case_access.revision(path)})
        except HTTPException:
            continue
    return {'cases': rows}


def review(case, expected_revision, marker_revision, confirm):
    if not confirm:
        _fail(422, 'Explicitly confirm that the current target inputs were reviewed.')
    from core.case_check import build_case_check
    with case_access.case_lock(case):
        case_access.check_revision(case, expected_revision)
        status = review_status(case)
        if not status or status['marker_revision'] != marker_revision:
            _fail(409, 'The solver change review record changed. Inspect its current state first.')
        if _application(case) != status['application']:
            _fail(409, 'The native application differs from this solver change. Use Change solver again.')
        report = build_case_check(case, include_solver_change=False)
        if report['overall']['errors']:
            _fail(422, 'Resolve the static target setup errors before confirming review: ' + '; '.join(issue['message'] for issue in report['issues'] if issue['severity'] == 'error')[:1600])
        marker = _json(case, MARKER)
        marker.update(status='reviewed', reviewed_revision=expected_revision, reviewed_at=time.time(),
                      review_scope='Explicit input review and static checks only. Native preflight, supported startup and scientific qualification remain separate.')
        _write(case, MARKER, marker)
        return {'status': 'reviewed', 'review': review_status(case), 'case_inputs_changed': False, 'solver_started': False}
