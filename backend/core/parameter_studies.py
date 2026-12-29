"""Case-owned parameter studies and observed design-point comparisons."""
from __future__ import annotations

import copy
import hashlib
import itertools
import json
import math
from pathlib import Path
import re
import time
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import Field, model_validator
from core import case_access, case_paths, custom_systems as systems
from core.case_documents import read_bytes, write_bytes, document_revision

TYPE = 'workbench.parameter-study'
ID = r'^[A-Za-z][A-Za-z0-9_-]{0,63}$'
MAX_POINTS = 256
Scalar = Annotated[float, Field(strict=True)]
SCOPE = 'Study definitions and observed Case results. No CAD, mesh, solver or optimizer is started.'
TEMPLATE = systems.Plugin.model_validate_json(Path(__file__).with_name('parameter_study_system.json').read_text()).model_dump(mode='json')


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


class Parameter(systems.Strict):
    id: str = Field(pattern=ID)
    name: str = Field(min_length=1, max_length=100)
    unit: str = Field(default='', max_length=40)
    values: list[Scalar] = Field(min_length=1, max_length=32)
    configuration_path: str = Field(default='', max_length=200, pattern=r'^[A-Za-z0-9_.-]*$')

    @model_validator(mode='after')
    def unique(self):
        if len(set(self.values)) != len(self.values):
            raise ValueError('Parameter values must be distinct')
        return self


class Point(systems.Strict):
    id: str = Field(pattern=ID)
    name: str = Field(min_length=1, max_length=100)
    values: dict[str, Scalar] = Field(max_length=12)


class Metric(systems.Strict):
    id: str = Field(pattern=ID)
    name: str = Field(min_length=1, max_length=100)
    unit: str = Field(default='', max_length=40)
    source: Literal['latest-native', 'case'] = 'latest-native'
    path: str = Field(min_length=1, max_length=300)
    series: str = Field(min_length=1, max_length=160)
    coordinate: float | None = None
    goal: Literal['observe', 'minimize', 'maximize'] = 'observe'
    lower: float | None = None
    upper: float | None = None

    @model_validator(mode='after')
    def bounds(self):
        if Path(self.path).is_absolute() or '..' in Path(self.path).parts or '\\' in self.path:
            raise ValueError('Metric paths must be relative to the selected result source')
        if self.lower is not None and self.upper is not None and self.lower > self.upper:
            raise ValueError('Metric lower bound exceeds upper bound')
        return self


class Definition(systems.Strict):
    schema_version: Literal[1] = 1
    name: str = Field(min_length=1, max_length=100)
    baseline_case_path: str = Field(min_length=1, max_length=4096)
    baseline_revision: str = Field(pattern=systems.REV)
    parameters: list[Parameter] = Field(default_factory=list, max_length=12)
    points: list[Point] = Field(default_factory=list, max_length=MAX_POINTS)
    metrics: list[Metric] = Field(default_factory=list, max_length=12)
    max_parallel: int = Field(default=1, ge=1, le=32, strict=True)
    notes: str = Field(default='', max_length=2000)

    @model_validator(mode='after')
    def references(self):
        for rows in (self.parameters, self.points, self.metrics):
            if len({row.id for row in rows}) != len(rows):
                raise ValueError('Parameter, design-point and metric IDs must be unique within each list')
        variables = {p.id: p for p in self.parameters}
        for point in self.points:
            if set(point.values) != set(variables):
                raise ValueError('Every design point must specify exactly the declared parameters')
            if any(value not in variables[key].values for key, value in point.values.items()):
                raise ValueError('Design point values must belong to the declared parameter values')
        return self


class Binding(systems.Strict):
    case_path: str = Field(min_length=1,max_length=4096)
    input_revision: str = Field(pattern=systems.REV)
    point_basis: str = Field(pattern=systems.REV)
    parameters_reviewed: bool = Field(strict=True)
    review_method: Literal['declared_configuration','explicit_review','unverified']
    at: float


def grid(parameters):
    rows = [Parameter.model_validate(row) for row in parameters]
    if not rows or len({p.id for p in rows}) != len(rows):
        raise HTTPException(422, 'Declare distinct parameters before generating design points')
    if math.prod(len(p.values) for p in rows) > MAX_POINTS:
        raise HTTPException(422, f'This grid exceeds {MAX_POINTS} design points; reduce the selected values')
    points = []
    for index, combination in enumerate(itertools.product(*(p.values for p in rows))):
        values = dict(zip((p.id for p in rows), combination))
        points.append({'id': 'dp_' + digest(values)[:16], 'name': f'DP{index + 1:03}', 'values': values})
    return points


def _name(instance_id):
    if not re.fullmatch(systems.ID, instance_id):
        raise HTTPException(422, 'Select a parameter study instance')
    return '.prepfoam/parameter-studies/' + instance_id + '.json'


def _instance(case, instance_id):
    saved = systems.read_project(case)
    instance = next((i for i in saved['document']['instances'] if i['id'] == instance_id and i['type_id'] == TYPE and not i['archived']), None)
    if not instance:
        raise HTTPException(404, 'Select an active parameter study System')
    return saved, instance


def _linked_baseline(case, project, instance_id):
    link = next((row for row in project['links'] if row['target'] == instance_id + ':case'), None)
    if not link: return None
    builtin = next((row['id'] for row in systems.CATALOG['systems'] if any(port['id'] == link['source'] for port in row['ports'])), None)
    if builtin in ('simplefoam', 'firefoam', 'foam-generic'): return case
    binding = project['solver_bindings'].get(link['source'].split(':', 1)[0])
    return case_paths.validate_case_path(binding['case_path']) if binding else None


def read(case, instance_id):
    project, instance = _instance(case, instance_id)
    linked = _linked_baseline(case, project['document'], instance_id)
    raw = read_bytes(case, _name(instance_id))
    if raw:
        try:
            record = json.loads(raw)
            definition = Definition.model_validate(record['definition']).model_dump(mode='json')
            bindings = record['bindings']
            if not isinstance(bindings, dict) or any(not re.fullmatch(ID,key) for key in bindings): raise ValueError()
            bindings = {key: Binding.model_validate(value).model_dump(mode='json') for key,value in bindings.items()}
        except (ValueError, KeyError, TypeError):
            raise HTTPException(409, 'Saved study is invalid; preserve it before repair')
    else:
        source = linked or case
        definition = Definition(name=instance['title'], baseline_case_path=str(source), baseline_revision=case_access.revision(source)).model_dump(mode='json')
        bindings = {}
    active = {point['id'] for point in definition['points']}
    bindings = {key: value for key, value in bindings.items() if key in active}
    return {'definition': definition, 'bindings': bindings, 'document_revision': document_revision(raw),
            'linked_baseline_case_path': str(linked) if linked else None,
            'input_revision': case_access.revision(case), 'instance_id': instance_id, 'case_path': str(case), 'scope': SCOPE}


def basis(definition, point):
    parameters = sorted(({key: parameter[key] for key in ('id', 'unit', 'configuration_path')} for parameter in definition['parameters']), key=lambda p:p['id'])
    return digest([definition['baseline_case_path'], definition['baseline_revision'], parameters, point['values']])


def save(case, instance_id, definition, expected, input_revision, preview=False):
    definition = Definition.model_validate(definition).model_dump(mode='json')
    source = case_paths.validate_case_path(definition['baseline_case_path'])
    definition['baseline_case_path'] = str(source)
    with case_access.case_lock(case):
        case_access.check_revision(case, input_revision)
        current = read(case, instance_id)
        if current['document_revision'] != expected:
            raise HTTPException(409, 'Study changed elsewhere; retain or export the local draft before reloading')
        case_access.check_revision(source, definition['baseline_revision'])
        if preview:
            return {'status': 'validated', 'definition': definition, 'scope': SCOPE}
        active = {point['id'] for point in definition['points']}
        record = {'definition': definition, 'bindings': {
            key: value for key, value in current['bindings'].items() if key in active}}
        write_bytes(case, _name(instance_id), (json.dumps(record, indent=2) + '\n').encode(), expected)
        return read(case, instance_id)


def create(case, title, expected, input_revision, instance_id, position=(50., 50.), preview=False):
    if not re.fullmatch(systems.ID, instance_id): raise HTTPException(422, 'Use a distinct study instance ID')
    current = systems.read_project(case)
    document = copy.deepcopy(current['document'])
    if any(i['id'] == instance_id for i in document['instances']): raise HTTPException(409, 'Study instance ID already exists')
    if not any(p['manifest']['id'] == TYPE for p in document['plugins']): document['plugins'].append(TEMPLATE)
    document['instances'].append(systems.Instance(id=instance_id, type_id=TYPE, title=title, host='server').model_dump(mode='json'))
    document['positions'][instance_id] = list(position)
    result = systems.save_project(case, document, expected, input_revision, preview)
    return {'instance_id': instance_id, 'project': result, 'scope': SCOPE}


def _fixed_velocity(case, config, patch, component):
    """Require literal native velocity and, for managed Cases, a matching inlet draft."""
    from core.case_fields import literal_dictionary
    velocity = None
    if config:
        boundary = next((b for b in config.boundaries if b.name == patch), None)
        if not boundary or 'role' not in boundary.parameters or boundary.parameters['role'].value != 'inlet':
            return None
        velocity = boundary.parameters.get('velocity')
        if not velocity or velocity.unit != 'm/s' or not isinstance(velocity.value, list) or len(velocity.value) != 3:
            return None
        inlet = config.inlet_function
        if inlet and inlet.patch == patch and (inlet.spatial_profile != 'uniform' or inlet.temporal_profile != 'constant'):
            return None
    values, unresolved = literal_dictionary(case, '0/U')
    key = ('boundaryField', patch)
    if (unresolved or values.get(key + ('type',)) != 'fixedValue'
            or values.get(('FoamFile', 'class')) != 'volVectorField'
            or values.get(('dimensions',)) != '[ 0 1 -1 0 0 0 0 ]'):
        return None
    match = re.fullmatch(r'uniform\s*\(\s*([^()]+)\s*\)', values.get(key + ('value',), ''))
    try:
        actual = list(map(float, match[1].split())) if match else []
        if len(actual) != 3 or not all(map(math.isfinite, actual)):
            return None
        if velocity and not all(math.isclose(x, y, rel_tol=1e-10, abs_tol=1e-12)
                                for x, y in zip(actual, velocity.value)):
            return None
        return actual[int(component)]
    except (ValueError, TypeError):
        return None


def _parameter_check(case, definition, point):
    from core.case_configuration import read_config
    config = read_config(case)
    document = config.model_dump(mode='json') if config else None
    missing, conflicts = [], []
    for parameter in definition['parameters']:
        path = parameter['configuration_path']
        if not path:
            missing.append(parameter['id']); continue
        vector = re.fullmatch(r'boundaries\.(.+)\.parameters\.velocity\.value\.([012])', path)
        if vector:
            document_value = _fixed_velocity(case, config, *vector.groups())
            if document_value is None or parameter['unit'] != 'm/s' or not math.isclose(
                    document_value, point['values'][parameter['id']], rel_tol=1e-10, abs_tol=1e-12):
                missing.append(parameter['id'])
                conflicts.append(parameter['id'])
            continue
        value, parent = document, None
        for key in path.split('.'):
            parent = value
            value = value.get(key) if isinstance(value, dict) else None
        unit = None
        if isinstance(value, dict):
            unit, value = value.get('unit'), value.get('value')
        elif path.endswith('.value') and isinstance(parent, dict):
            unit = parent.get('unit')
        mismatch = isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isclose(value, point['values'][parameter['id']], rel_tol=1e-10, abs_tol=1e-12)
        if mismatch or unit != parameter['unit']:
            missing.append(parameter['id'])
            if mismatch or unit is not None: conflicts.append(parameter['id'])
    return missing, conflicts


def bind(case, instance_id, point_id, target_path, target_revision, expected, input_revision, confirm_parameters=False, preview=False):
    target = case_paths.validate_case_path(target_path)
    with case_access.case_lock(case):
        case_access.check_revision(case, input_revision); case_access.check_revision(target, target_revision)
        current = read(case, instance_id)
        if current['document_revision'] != expected: raise HTTPException(409, 'Study changed; refresh before binding a design point')
        definition = current['definition']
        point = next((p for p in definition['points'] if p['id'] == point_id), None)
        if not point: raise HTTPException(404, 'Design point is no longer present')
        if target == case_paths.validate_case_path(definition['baseline_case_path']): raise HTTPException(422, 'Keep the baseline unchanged; bind an independent design-point Case')
        if any(key != point_id and b['case_path'] == str(target) for key, b in current['bindings'].items()):
            raise HTTPException(422, 'Each design point needs its own Case')
        missing, conflicts = _parameter_check(target, definition, point)
        if confirm_parameters and conflicts:
            raise HTTPException(422, 'Declared configuration values do not match this design point; fix the Case or parameter binding before review')
        if preview: return {'status': 'validated', 'unverified_parameters': missing, 'conflicting_parameters': conflicts, 'scope': SCOPE}
        current['bindings'][point_id] = {'case_path': str(target), 'input_revision': target_revision, 'point_basis': basis(definition, point),
            'parameters_reviewed': not missing or confirm_parameters, 'review_method': 'declared_configuration' if not missing else 'explicit_review' if confirm_parameters else 'unverified', 'at': time.time()}
        write_bytes(case, _name(instance_id), (json.dumps({'definition': definition, 'bindings': current['bindings']}, indent=2) + '\n').encode(), expected)
        return read(case, instance_id)


def _metric(case, metric, sources, result, cache):
    from core.case_documents import document_path
    from core.result_evidence import fingerprint, signature
    from core import post_processing as results
    rows = sources if metric['source'] == 'case' else [r for r in sources if r['id'].startswith('native:') and r['status'] == 'done']
    source = next((r for r in rows if r['id'] == 'case'), None) if metric['source'] == 'case' else next(iter(rows), None)
    if not source: return {'value': None, 'reason': 'no_completed_source'}
    source_id = source['id']
    if source_id not in cache:
        cache[source_id] = results.inspect_source(case, source)
    metadata = cache[source_id]
    table = next((r for r in metadata['tables'] if r['path'] == metric['path']), None)
    if not table: return {'value': None, 'reason': 'missing_table'}
    key = (source_id, table['id'])
    if key not in cache:
        root = document_path(case, source['relative']) if source['relative'] else case
        path = document_path(root, table['path'])
        before = signature(path.stat())
        data = results.read_observed_table(root, metadata, table['id'], series_limit=128)
        expected = result.get('table_receipts', {}).get(table['path']) if source_id.startswith('native:') else None
        evidence = 'unverified'
        if expected:
            dependencies = result.get('table_dependencies', {}).get(metric['path'], [])
            receipts = result['table_receipts']
            try:
                evidence = 'verified' if fingerprint(path) == expected and all(
                    receipts.get(name) and fingerprint(document_path(root, name)) == receipts[name]
                    for name in dependencies) else 'changed'
            except (OSError, HTTPException):
                # The derived table can survive removal of a raw monitor.
                evidence = 'changed'
        if signature(path.stat()) != before:
            evidence = 'changed'
        cache[key] = data, evidence
    data, evidence = cache[key]
    series = next((r for r in data['series'] if r['name'] == metric['series']), None)
    if not series or not series['points'] or data['head_only'] or data['omitted_or_invalid_rows']:
        return {'value': None, 'reason': 'missing_or_incomplete_series'}
    samples = series['points']
    sample = samples[-1] if metric['coordinate'] is None else next((p for p in samples if math.isclose(p[0], metric['coordinate'], rel_tol=0, abs_tol=1e-10)), None)
    if not sample: return {'value': None, 'reason': 'missing_coordinate'}
    return {'evidence': evidence, 'value': sample[1], 'coordinate': sample[0], 'source_id': source['id'], 'current': source['current'] is True,
            'path': metric['path'], 'series': metric['series'], 'data_fingerprint': data['data_fingerprint'], 'axis': data['axis'], 'axis_kind': metadata['time_axis']['kind']}


def _solver_key(case):
    from core.case_fields import literal_dictionary
    from core.project_environment import stored
    from core.openfoam_compatibility import version_name
    application = literal_dictionary(case, 'system/controlDict')[0].get(('application',), '')
    raw = read_bytes(case, '.viscfd_metadata.json')
    metadata = json.loads(raw) if raw else {}
    version = (stored(case) or {}).get('binding', {}).get('version') or metadata.get('workflow', {}).get('solverConfig', {}).get('openfoam_version')
    parsed = version_name(version) if version else 'unknown'
    return (application, parsed if parsed != 'unknown' else None)


def observe(case, instance_id, include_metrics=True):
    from core.case_check import saved_case_status
    from core import jobs, post_processing as results
    current = read(case, instance_id); definition = current['definition']
    try:
        baseline = case_paths.validate_case_path(definition['baseline_case_path'])
        baseline_current = case_access.revision(baseline) == definition['baseline_revision'] and (not current['linked_baseline_case_path'] or current['linked_baseline_case_path'] == str(baseline))
        baseline_solver = _solver_key(baseline)
    except HTTPException:
        baseline_current = False; baseline_solver = ('', None)
    rows, cache = [], {}
    records = {}
    if current['bindings']:
        for job in jobs.all_jobs():
            records.setdefault(job.case_path, {})[job.id] = job
    for point in definition['points']:
        row = {**point, 'state': 'unbound', 'case_path': '', 'metrics': {}, 'comparable': False}
        binding = current['bindings'].get(point['id'])
        if binding:
            row['case_path'] = binding['case_path']
            try:
                target = case_paths.validate_case_path(binding['case_path'])
                if str(target) not in cache:
                    revision = case_access.revision(target)
                    facts = saved_case_status(target, {}, revision, None)
                    owned = records.get(str(target), {})
                    sources = (results.source_roots(target, records=owned.values())
                               if include_metrics and definition['metrics'] else [])
                    cache[str(target)] = (revision, facts, sources)
                revision, facts, sources = cache[str(target)]
                stale = not baseline_current or binding['point_basis'] != basis(definition, point) or binding['input_revision'] != revision
                verified = binding['parameters_reviewed'] and (not include_metrics or binding['review_method'] == 'explicit_review' or not _parameter_check(target, definition, point)[0])
                task = facts.get('native_startup_task')
                history = records.get(str(target), {}).values()
                latest = max((j for j in history if j.extra.get('kind') in ('native-startup', 'channel-study-import')),
                             key=lambda j: j.started_at, default=None)
                if latest and latest.extra.get('kind') == 'channel-study-import':
                    task = {'job_id': latest.id, 'status': latest.status, 'execution': {'blocking': latest.status == 'running'},
                            'stage': latest.extra.get('stage'), 'error': latest.error,
                            'current': latest.extra.get('input_revision') == revision}
                state = task['status'] if task else 'not_run'
                compact = {key: task.get(key) for key in ('job_id', 'status', 'current', 'stage', 'error')} | {'execution': {'blocking': task['execution'].get('blocking', False)}} if task else None
                row.update(state='stale' if stale else state, input_revision=revision, parameters_reviewed=bool(verified), task=compact)
                job = records.get(str(target), {}).get(task['job_id']) if task else None
                result = (job.extra.get('result') or {}) if job else {}
                tables = {}
                row['metrics'] = {m['id']: _metric(target, m, sources, result, tables) for m in definition['metrics']} if include_metrics else {}
                evidence = {m.get('evidence', 'unverified') for m in row['metrics'].values()}
                row['output_evidence'] = ('changed' if 'changed' in evidence else
                                          'verified' if evidence == {'verified'} else 'unverified')
                row['screening_only'] = result.get('startup_only') is not False or result.get('scientific_review') != 'approved'
                complete = bool(task and state == 'done' and task['current'])
                compatible = bool(baseline_solver[0] and baseline_solver[1] and _solver_key(target) == baseline_solver)
                row['compatible_solver'] = compatible
                row['comparable'] = bool(include_metrics and compatible and not stale and verified and complete and definition['metrics'] and all(
                    value.get('evidence') == 'verified' and value.get('current') and value.get('axis_kind') in ('time','iteration','pseudo') and value.get('source_id') == 'native:' + task['job_id'] and value['value'] is not None for value in row['metrics'].values()))
                from core.case_fields import literal_dictionary
                row['application'] = literal_dictionary(target, 'system/controlDict')[0].get(('application',), '')
                row['feasible'] = row['comparable'] and all((m['lower'] is None or row['metrics'][m['id']]['value'] >= m['lower']) and (m['upper'] is None or row['metrics'][m['id']]['value'] <= m['upper']) for m in definition['metrics'])
                if case_access.revision(target) != revision:
                    row.update(state='stale',comparable=False,feasible=False)
            except (HTTPException, OSError, ValueError) as error:
                row.update(state='unavailable', comparable=False, feasible=False, error=str(getattr(error, 'detail', error)))
        rows.append(row)
    if baseline_current and case_access.revision(baseline) != definition['baseline_revision']:
        baseline_current = False
        for row in rows:
            if row['case_path']: row.update(state='stale',comparable=False,feasible=False)
    candidates = [row for row in rows if row.get('feasible')]
    coordinates = {tuple((row['metrics'][m['id']]['axis'], row['metrics'][m['id']]['coordinate'])
                         for m in definition['metrics']) for row in rows if row.get('comparable')}
    objective = next((m for m in definition['metrics'] if m['goal'] != 'observe'), None)
    best = None
    screening = None
    # A missing receipt must not silently award another point first place.
    invalid_output = bool(include_metrics and definition['metrics'] and any(
        r.get('task') and r['task']['status'] == 'done' and r.get('output_evidence') != 'verified'
        for r in rows))
    if objective and candidates and len(coordinates) == 1 and not invalid_output:
        best = (min if objective['goal'] == 'minimize' else max)(candidates, key=lambda row: row['metrics'][objective['id']]['value'])['id']
        if any(row['screening_only'] for row in candidates):
            screening, best = best, None
    return {**current, 'evaluation_digest': digest(definition['metrics']), 'baseline_current': baseline_current, 'rows': rows,
        'summary': {'total': len(rows), 'bound': sum(bool(r['case_path']) for r in rows), 'done': sum(r['state'] == 'done' for r in rows),
            'active': sum(bool(r.get('task', {}).get('execution', {}).get('blocking')) for r in rows if r.get('task')),
            'failed': sum(r['state'] in ('failed', 'cancelled') for r in rows), 'comparable': sum(r['comparable'] for r in rows),
            'no_feasible_points': bool(rows and not candidates and len(coordinates) == 1 and
                                       all(r.get('comparable') for r in rows)),
            'best_point_id': best, 'screening_point_id': screening, 'unverified_outputs': invalid_output, 'coordinate_mismatch': len(coordinates) > 1}}


def catalog(case):
    project = systems.read_project(case)
    return {'template': TEMPLATE, 'studies': [dict(instance_id=i['id'], name=i['title']) for i in project['document']['instances'] if i['type_id'] == TYPE and not i['archived']],
            'project_revision': project['revision'], 'input_revision': project['input_revision'], 'scope': SCOPE,
            'intent_terms': ['参数研究', '参数学习', '参数扫描', '参数优化', '多工况', 'parameter study', 'parameter sweep', 'design of experiments', 'optimization'],
            'workflow': ['create', 'save definitions with grid or explicit points', 'create/configure independent Cases using advertised Case tools', 'bind exact Case revisions', 'inspect current task evidence and native metrics']}


class Command(systems.Strict):
    mode: Literal['catalog', 'create', 'read', 'save', 'grid', 'bind'] = 'catalog'
    instance_id: str = Field(default='', max_length=80)
    title: str = Field(default='Parameter study', min_length=1, max_length=100)
    position: tuple[float, float] = (50., 50.)
    document_revision: str = Field(default='', max_length=64)
    project_revision: str = Field(default='', max_length=64)
    definition: Definition | None = None
    parameters: list[Parameter] = Field(default_factory=list, max_length=12)
    point_id: str = Field(default='', max_length=64)
    target_case_path: str = Field(default='', max_length=4096)
    target_revision: str = Field(default='', max_length=64)
    confirm_parameters: bool = Field(default=False, strict=True)

    @model_validator(mode='after')
    def required(self):
        if self.mode not in ('catalog', 'grid') and not re.fullmatch(systems.ID, self.instance_id): raise ValueError('Select a study instance ID')
        if self.mode == 'create' and not re.fullmatch(systems.REV, self.project_revision): raise ValueError('Create requires Project revision')
        if self.mode in ('save', 'bind') and not re.fullmatch(systems.REV, self.document_revision): raise ValueError('Write requires exact study document revision')
        if self.mode == 'save' and self.definition is None: raise ValueError('Save requires complete study definitions')
        if self.mode == 'bind' and (not re.fullmatch(ID, self.point_id) or not self.target_case_path or not re.fullmatch(systems.REV, self.target_revision)): raise ValueError('Bind requires an exact design point and target Case revision')
        return self


def dispatch(case, command, input_revision, preview=False):
    command = Command.model_validate(command)
    if command.mode == 'catalog': return catalog(case)
    if command.mode == 'grid': return {'points': grid([p.model_dump(mode='json') for p in command.parameters]), 'scope': SCOPE}
    if command.mode == 'read': return observe(case, command.instance_id)
    if command.mode == 'create': return create(case, command.title, command.project_revision, input_revision, command.instance_id, command.position, preview)
    if command.mode == 'save': return save(case, command.instance_id, command.definition, command.document_revision, input_revision, preview)
    return bind(case, command.instance_id, command.point_id, command.target_case_path, command.target_revision, command.document_revision, input_revision, command.confirm_parameters, preview)


def operate(identity, operation):
    from core import plugin_workspace as store
    case = store.resolve_case(operation['case_id']); command = Command.model_validate(operation['action']['command'])
    key = identity + ':' + operation['request_id']
    with case_access.case_lock(case):
        with store.db() as connection:
            previous = store.get(connection, 'operation', key)
            if store.get(connection, 'creation', key): store.fail(409, 'request_id_conflict', 'Request ID belongs to Case creation')
        if previous:
            if previous['request'] != operation: store.fail(409, 'request_id_conflict', 'Keep the original payload or use a new request ID')
            return previous
        case_access.check_revision(case, operation['expected_revision'])
        result = dispatch(case, command, operation['expected_revision'], operation.get('preview', False))
        receipt = {'status': 'read' if command.mode in ('catalog', 'grid', 'read') else 'validated' if operation.get('preview') else 'applied',
            'operation_id': str(uuid4()), 'case_id': operation['case_id'], 'revision': operation['expected_revision'], 'request': operation, 'result': result, 'case_inputs_changed': False, 'scope': SCOPE}
        if command.mode not in ('catalog', 'grid', 'read') and not operation.get('preview'):
            with store.db() as connection: store.put(connection, 'operation', key, receipt)
        return receipt
