"""Bounded advice and exact chat-confirmed application through canonical Save."""
from __future__ import annotations

from copy import deepcopy
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, JsonValue, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class Target(Strict):
    kind: Literal['mesh', 'solver', 'body', 'face', 'patch', 'surface_sample', 'parameter', 'dimension', 'geometry', 'boundaries', 'initial', 'materials', 'sprinklers', 'ignition', 'film', 'monitor', 'results']
    id: str = Field(min_length=1, max_length=160)
    label: str = Field(min_length=1, max_length=160)


class TargetContext(Strict):
    value: JsonValue = None
    unit: str | None = Field(default=None, max_length=80)
    source: str | None = Field(default=None, max_length=160)
    details: dict[str, JsonValue] = Field(default_factory=dict, max_length=16)

    @model_validator(mode='after')
    def bounded_observation(self):
        if len(json.dumps(self.model_dump(mode='json'), ensure_ascii=False)) > 8192:
            raise ValueError('Target observation exceeds 8 KiB.')
        return self


class Change(Strict):
    key: Literal['mesh.cells_x', 'mesh.cells_y', 'mesh.cells_z', 'solver.delta_t', 'solver.end_time', 'solver.write_interval']
    before: StrictInt | StrictFloat
    after: StrictInt | StrictFloat
    unit: Literal['cells', 's', 'steps']
    reason: str = Field(min_length=1, max_length=500)


class Proposal(Strict):
    schema_version: Literal[1] = 1
    suggestion_request_id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,80}$')
    case_id: str = Field(min_length=1, max_length=80)
    base_revision: str = Field(pattern=r'^[a-f0-9]{64}$')
    draft_hash: str = Field(pattern=r'^[a-f0-9]{64}$')
    target: Target
    changes: list[Change] = Field(default_factory=list, max_length=6)
    advice: str = Field(min_length=1, max_length=2000)


LABELS = {'mesh.cells_x': 'Cells X', 'mesh.cells_y': 'Cells Y', 'mesh.cells_z': 'Cells Z',
          'solver.delta_t': 'Time step', 'solver.end_time': 'End time', 'solver.write_interval': 'Write interval'}
NATIVE_IMPACT = 'Explicit chat-confirmed application saves canonical settings only. Native files and mesh become stale; reviewed native preparation, mesh and solver are separate actions.'


def generator_eligibility(configuration):
    from core.case_configuration import Configuration
    from core.case_preparation import assess
    try:
        document = Configuration.model_validate(configuration)
        if document.solver_profile != 'pimpleFoam-v2206' or document.solver_selection:
            return False
        assessment = assess(document, index={'tutorials': []})
        return bool(assessment['can_generate'] and assessment['selected_profile']['adapter'] == 'pimple-laminar-box-v1')
    except ValueError:
        return False


def supported_keys(configuration, target):
    geometry = configuration.get('geometry') or {}
    if (configuration.get('solver_profile') != 'pimpleFoam-v2206' or not geometry
            or geometry.get('boxes') or not generator_eligibility(configuration)):
        return []
    if target['kind'] == 'mesh' and target['id'] in ('mesh', 'mesh_overview'):
        return list(LABELS)[:3]
    if target['kind'] == 'solver' and target['id'] in ('solver', 'solver_controlDict', 'solver_select'):
        return list(LABELS)[3:]
    return []


def setting(configuration, key):
    if key.startswith('mesh.'):
        cells = configuration.get('parameters', {}).get('mesh_cells', {}).get('value')
        return (cells['xyz'.index(key[-1])] if isinstance(cells, list) and len(cells) == 3 else None), 'cells'
    name = key.split('.')[1]
    if name == 'write_interval' and (configuration.get('field_output') or {}).get('enabled'):
        return configuration['field_output'].get('interval_steps'), 'steps'
    return configuration.get('parameters', {}).get(name, {}).get('value'), 's'


def review(configuration, target):
    return [{'key': key, 'label': LABELS[key], 'value': setting(configuration, key)[0],
             'unit': setting(configuration, key)[1]} for key in supported_keys(configuration, target)]


def apply_proposal(configuration, request, proposal):
    from core.case_configuration import Configuration
    proposal = Proposal.model_validate(proposal).model_dump(mode='json')
    for field in ('suggestion_request_id', 'case_id', 'base_revision', 'draft_hash', 'target'):
        if proposal[field] != request[field]:
            raise ValueError('Proposal scope differs from the selected request: ' + field)
    allowed = supported_keys(configuration, request['target'])
    candidate = deepcopy(configuration)
    seen = set()
    for change in proposal['changes']:
        key, after = change['key'], change['after']
        if key not in allowed or key in seen:
            raise ValueError('Unsupported or repeated setting: ' + key)
        seen.add(key)
        before, unit = setting(configuration, key)
        if type(before) not in (int, float) or change['before'] != before or change['unit'] != unit:
            raise ValueError('Current value or unit does not match: ' + key)
        if after <= 0 or after == before:
            raise ValueError('Proposed values must be positive and different: ' + key)
        if unit in ('cells', 'steps') and (type(after) is not int or after > 200_000):
            raise ValueError('Cells/steps require bounded integers: ' + key)
        if key.startswith('mesh.'):
            candidate['parameters']['mesh_cells']['value']['xyz'.index(key[-1])] = after
        elif unit == 'steps':
            candidate['field_output']['interval_steps'] = after
        else:
            candidate['parameters'][key.split('.')[1]]['value'] = after
    if seen:
        cells = candidate.get('parameters', {}).get('mesh_cells', {}).get('value')
        if not isinstance(cells, list) or len(cells) != 3 or any(type(n) is not int or n <= 0 for n in cells) or cells[0]*cells[1]*cells[2] > 200_000:
            raise ValueError('Mesh must contain 1..200000 cells in total.')
        dt, end = (setting(candidate, key)[0] for key in ('solver.delta_t', 'solver.end_time'))
        interval, unit = setting(candidate, 'solver.write_interval')
        if not dt or not end or dt > end or (unit == 's' and (not interval or interval < dt or interval > end)):
            raise ValueError('Check time step, end time and write cadence together.')
        # Validate without serializing: preserve every original field and provenance.
        if not generator_eligibility(candidate):
            raise ValueError('Proposed settings exceed the canonical pimpleFoam native generator capabilities.')
        record_acceptance(configuration, candidate, request, proposal)
        Configuration.model_validate(candidate)
    return candidate



def record_acceptance(configuration, candidate, request, proposal):
    parameters = sorted({('mesh_cells' if change['key'].startswith('mesh.') else change['key'].split('.')[1])
                         for change in proposal['changes'] if change['unit'] != 'steps'})
    record = {'schema_version': 1, 'suggestion_request_id': request['suggestion_request_id'],
              'target': request['target'], 'changes': proposal['changes'],
              'previous_parameters': {key: configuration['parameters'][key] for key in parameters}}
    if any(change['unit'] == 'steps' for change in proposal['changes']):
        record['previous_field_output'] = configuration['field_output']
    candidate.setdefault('notes', []).append('Workbench AI settings acceptance: ' + json.dumps(record, ensure_ascii=False, separators=(',', ':')))
    for key in parameters:
        reasons = [change['reason'] for change in proposal['changes']
                   if ('mesh_cells' if change['key'].startswith('mesh.') else change['key'].split('.')[1]) == key]
        candidate['parameters'][key].update(status='user', source='Workbench AI suggestion ' + request['suggestion_request_id'] + '; human reviewed',
                                            page=None, note='Accepted suggestion: ' + '; '.join(reasons))

def _read(c, suggestion_request_id, case_id, workspace_id):
    from core import plugin_workspace as store
    row = store.get(c, 'settings_request', suggestion_request_id)
    if not row or row['case_id'] != case_id or row['workspace_id'] != workspace_id:
        store.fail(404, 'suggestion_not_found', 'Select an exact request for this authorized Case/workspace.')
    return row


def read(suggestion_request_id, case_id):
    from core import plugin_workspace as store, case_access
    case = store.resolve_case(case_id)
    workspace_id = store.workspace()['workspace_id']
    with case_access.case_lock(case):
        with store.db() as c:
            row = _read(c, suggestion_request_id, case_id, workspace_id)
        if row.get('solver_review'):
            from core.solver_review import study_basis
            row['solver_review']['basis_stale'] = row['solver_review']['study_basis'] != study_basis(case)
        if row.get('status_assessment'):
            from core.status_assessment import current_basis
            row['status_assessment']['basis_stale'] = row['status_assessment']['basis_hash'] != current_basis(case)[1]
        environment = row.get('ai_context', {}).get('project_environment')
        if environment:
            from core.case_deployment import recommendation_revisions
            environment['stale'] = any(environment[key] != revision
                                       for key, revision in recommendation_revisions(case).items())
        return {**row, 'stale': case_access.revision(case) != row['base_revision'] or bool(environment and environment['stale'])}


REFERENCE_PATTERN = r'^WB-[A-Za-z0-9_-]{22}$'
CANONICAL_LIMIT = 1_048_576


def reference_token(request_id):
    import base64, uuid
    try:
        return 'WB-' + base64.urlsafe_b64encode(uuid.UUID(request_id).bytes).decode().rstrip('=')
    except ValueError:
        return None


def public_request(row):
    # Full saved inputs remain internal for exact equality and canonical application.
    private = {'saved_configuration', 'creation_digest', 'workspace_id', 'case_path'}
    context = row['ai_context'] if row.get('reference_only') else advice_context(row['saved_configuration'], row['target'])
    return {**{key: value for key, value in row.items() if key not in private},
            'reference': reference_token(row['suggestion_request_id']),
            'ai_context': context}


def advice_context(configuration, target):
    """Selected saved values for discussion; never transaction authority."""
    limit = 4096
    omitted = False

    def size(value):
        return len(json.dumps(value, ensure_ascii=False).encode('utf-8'))

    def compact(value, depth=0):
        nonlocal omitted
        if depth > 4:
            omitted = True
            return {'omitted': 'nested value; request details on demand'}
        if isinstance(value, str) and len(value) > 160:
            omitted = True
            return value[:159] + '…'
        if isinstance(value, list):
            if len(value) > 16:
                omitted = True
                return {'count': len(value), 'sample': [compact(v, depth+1) for v in value[:3]], 'omitted': 'remaining values'}
            return [compact(v, depth+1) for v in value]
        if isinstance(value, dict):
            keys = sorted(k for k in value if k not in ('scad_code', 'scad', 'source_code', 'text', 'source_text'))
            if len(keys) != len(value) or len(keys) > 16:
                omitted = True
            return {k: compact(value[k], depth+1) for k in keys[:16]}
        return value

    eligible = bool(supported_keys(configuration, target))
    context = {'solver_profile': None, 'target': dict(target),
               'parameters': {}, 'sections': {},
               'capability': 'Bounded Mesh/Solver confirmation only' if eligible
                             else 'Advice only; no automatic physics application',
               'scope': 'Selected saved context; browser observations are separate. More details on demand.'}

    if eligible:
        context['limits'] = {'total_cells_max': 200_000} if target['kind'] == 'mesh' else {
            'time_step': '0 < delta_t <= end_time', 'seconds_cadence': 'delta_t <= write_interval <= end_time'}

    def add(container, key, value):
        nonlocal omitted
        container[key] = compact(value)
        # Reserve room for a truthful omission marker.
        if size(context) > limit - 120:
            container.pop(key)
            omitted = True
            return False
        return True

    add(context, 'solver_profile', configuration.get('solver_profile'))

    def parameters(values, destination, keys=None):
        nonlocal omitted
        priority = ['native_patch', 'physical_role', 'role', 'geometry_group', 'solid_region',
                    'operation', 'fields', 'virgin_emissivity', 'char_emissivity', 'position_m',
                    'positions_m', 'velocity', 'mesh_cells', 'delta_t', 'end_time', 'write_interval']
        names = list(keys) if keys is not None else sorted(values, key=lambda k: (priority.index(k) if k in priority else len(priority), k))
        for key in names:
            if key not in values:
                continue
            entry = values[key]
            selected = {k: entry[k] for k in ('value', 'unit', 'status') if k in entry} if isinstance(entry, dict) else entry
            if not add(destination, key, selected):
                destination[key] = {'omitted': 'value exceeds advice budget; request this key on demand'}
                if size(context) > limit - 120:
                    destination.pop(key)

    kind, target_id = target['kind'], target['id']
    for prefix in ('draft_monitor:', 'draft_material:', 'draft_materials:', 'draft_sprinkler:', 'draft_ignitor:'):
        if target_id.startswith(prefix):
            target_id = target_id[len(prefix):]
            break
    saved = configuration.get('parameters') or {}
    geometry = configuration.get('geometry') or {}
    sections = context['sections']

    def domain():
        add(sections, 'domain', {k: geometry[k] for k in ('units', 'domain_min_m', 'domain_max_m') if k in geometry})

    if kind in ('parameter', 'dimension'):
        if target_id in saved:
            parameters(saved, context['parameters'], [target_id])
        elif target_id in ('domain_min_m', 'domain_max_m') and target_id in geometry:
            add(sections, target_id, {'value': geometry[target_id], 'unit': 'm'})
        else:
            sections['selection'] = 'No exact saved parameter association'
    elif kind == 'mesh':
        domain()
        parameters(saved, context['parameters'], ['mesh_cells'] + sorted(k for k in saved if k != 'mesh_cells' and
                   (k.startswith(('mesh_', 'refinement_', 'snappy_')) or k in ('cell_size_m', 'base_cell_size_m'))))
    elif kind == 'solver':
        if target_id in ('solver', 'solver_controlDict', 'solver_select'):
            parameters(saved, context['parameters'], ['delta_t', 'end_time', 'write_interval', 'adjust_time_step',
                       'max_courant', 'max_co', 'max_delta_t', 'turbulence_model'])
            add(sections, 'field_output', configuration.get('field_output'))
        else:
            sections['selection'] = 'No saved dictionary settings association; request exact source on demand'
    elif kind == 'initial':
        parameters(saved, context['parameters'], sorted(k for k in saved if k.startswith('initial_')))
    elif kind == 'results':
        add(sections, 'field_output', configuration.get('field_output'))
    else:
        section = {'body': 'boxes', 'geometry': 'geometry', 'face': 'boundaries', 'patch': 'boundaries',
                   'boundaries': 'boundaries', 'materials': 'materials', 'sprinklers': 'sprinklers',
                   'ignition': 'ignitors', 'film': 'surface_film', 'monitor': 'monitors',
                   'surface_sample': 'monitors'}.get(kind)
        rows = geometry.get('boxes', []) if section == 'boxes' else configuration.get(section)
        if section == 'geometry':
            domain()
            sections['geometry'] = {'box_count': len(geometry.get('boxes') or [])}
        else:
            rows = rows if isinstance(rows, list) else [rows] if isinstance(rows, dict) else []
            matches = [row for row in rows if target_id in (row.get('object_id'), row.get('name'), row.get('patch'), row.get('id'))
                       or (kind in ('patch', 'face') and (row.get('parameters', {}).get('native_patch') or {}).get('value') == target_id)]
            overview_ids = {'boundaries': ('boundaries', 'bc_overview'), 'materials': ('materials', 'geom_materials'),
                            'sprinklers': ('sprinklers', 'sprinklers_list'), 'ignition': ('ignition', 'ignition_list'),
                            'monitor': ('monitor',), 'film': ('film', 'surface_film')}
            if len(matches) == 1 or (kind == 'film' and target_id in overview_ids['film'] and len(rows) == 1):
                selected = matches[0] if matches else rows[0]
                sections[section] = {'selection': 'exact saved association', 'parameters': {}}
                destination = sections[section]
                parameters(selected.get('parameters') or {}, destination['parameters'])
                for key in ('position_m', 'size_m', 'object_id', 'name', 'target', 'patch', 'id'):
                    if key in selected:
                        add(destination, key, selected[key])
            elif len(matches) > 1:
                sections['selection'] = {'status': 'ambiguous saved association', 'matches': len(matches)}
            elif target_id in overview_ids.get(kind, ()):
                sections[section] = {'count': len(rows), 'omitted': 'Select an exact item for its values'}
            else:
                sections['selection'] = 'No exact saved association; no other item substituted'
    if omitted:
        context['omitted'] = 'Additional saved values/text omitted; request exact keys on demand.'
    return context


def resolve_reference(operation):
    from core import plugin_workspace as store
    from core.actions import ResolveSettingsReferenceAction
    from pydantic import ValidationError
    import base64, uuid
    try:
        action = ResolveSettingsReferenceAction.model_validate(operation['action'])
        token = action.reference
        request_id = str(uuid.UUID(bytes=base64.urlsafe_b64decode(token[3:] + '==')))
        if reference_token(request_id) != token:
            raise ValueError('Noncanonical reference')
    except (ValueError, ValidationError) as exc:
        store.fail(422, 'invalid_reference', str(exc)[:500])
    if operation['case_id'] != token or operation['expected_revision'] != '0'*64 or not operation['preview'] or operation['confirm'] or operation.get('interaction'):
        store.fail(422, 'reference_envelope', 'Read-only reference resolution requires token case_id, zero revision, preview=true, confirm=false, headless=true.')
    with store.db() as c:
        row = store.get(c, 'settings_request', request_id)
    if not row or row.get('workspace_id') != store.workspace()['workspace_id']:
        store.fail(404, 'suggestion_not_found', 'Reference is not durably prepared in this authorized workspace.')
    row = read(request_id, row['case_id'])
    return {'status': 'read', 'case_inputs_changed': False, 'case_id': row['case_id'],
            'revision': row['base_revision'], 'suggestion': public_request(row)}


def _existing_request(c, request_id, fingerprint, workspace_id):
    from core import plugin_workspace as store

    prior = store.get(c, 'settings_request', request_id)
    if prior and (prior['workspace_id'] != workspace_id or prior['creation_digest'] != fingerprint):
        store.fail(409, 'suggestion_id_conflict', 'Request ID belongs to different context.')
    return prior


def _create_context_reference(case, workspace_id, payload, fingerprint):
    from core import plugin_workspace as store, case_access
    from core.case_configuration import read_document
    import time
    import uuid

    request_id = payload['suggestion_request_id']
    try:
        canonical = str(uuid.UUID(request_id))
    except ValueError:
        canonical = None
    if canonical != request_id:
        store.fail(422, 'invalid_reference', 'Use a canonical UUID for the reference.')
    case_access.check_revision(case, payload['base_revision'])
    configuration = read_document(case).get('configuration') or {}
    row = {**payload, 'schema_version': 1, 'workspace_id': workspace_id, 'case_path': str(case),
           'case_name': case.name, 'status': 'reference', 'created_at': time.time(),
           'creation_digest': fingerprint, 'apply_supported': False,
           'ai_context': advice_context(configuration, payload['target'])}
    target = payload['target']
    section = target['id'].removeprefix('project_environment_')
    if target['kind'] == 'parameter' and section != target['id'] and section in ('workbench', 'files', 'compute', 'runtime'):
        from core.case_deployment import recommendation_context
        row['ai_context']['project_environment'] = recommendation_context(case, section)
    if target['kind'] == 'parameter' and target['id'] == 'project_environment_tools':
        from core.external_tools import inventory
        row['ai_context']['external_tools'] = inventory()
    if target['kind'] == 'parameter' and target['id'].startswith('external_tool_'):
        from core.custom_systems import request_packet
        instance_id = target['id'].removeprefix('external_tool_')
        packet = request_packet(case, instance_id)
        if 'external_tool' in packet:
            row['ai_context']['external_tool_system'] = packet

    with store.db() as c:
        prior = _existing_request(c, request_id, fingerprint, workspace_id)
        if prior:
            return prior
        store.put(c, 'settings_request', request_id, row)
        older = sorted((item for item in store.rows(c, 'settings_request')
                        if item.get('reference_only') and item['case_id'] == row['case_id']
                        and item['workspace_id'] == workspace_id and item['suggestion_request_id'] != request_id),
                       key=lambda item: item['created_at'], reverse=True)
        for obsolete in older[REFERENCE_LIMIT - 1:]:
            c.execute('DELETE FROM records WHERE kind=? AND key=?', ('settings_request', obsolete['suggestion_request_id']))
    return row


def create(payload):
    from core import plugin_workspace as store, case_access
    from core.case_configuration import read_document
    import time
    case = store.resolve_case(payload['case_id'])
    request_id = payload['suggestion_request_id']
    fingerprint = store.digest(json.dumps(payload, sort_keys=True))
    workspace_id = store.workspace()['workspace_id']
    with case_access.case_lock(case):
        with store.db() as c:
            prior = _existing_request(c, request_id, fingerprint, workspace_id)
            if prior:
                return prior
        if payload.get('reference_only'):
            return _create_context_reference(case, workspace_id, payload, fingerprint)
        with store.db() as c:
            active = [row for row in store.rows(c, 'settings_request') if row['case_id'] == payload['case_id']
                      and row['workspace_id'] == workspace_id and row['status'] in ACTIVE_STATUSES]
        if len(active) >= ACTIVE_LIMIT:
            store.fail(429, 'suggestion_request_limit', 'Archive or cancel existing requests before creating more (32 active per Case).')
        case_access.check_revision(case, payload['base_revision'])
        configuration = read_document(case).get('configuration') or {}
        if len(json.dumps(configuration, ensure_ascii=False).encode()) > CANONICAL_LIMIT:
            store.fail(422, 'suggestion_context_limit', 'Saved configuration exceeds the 1 MiB internal snapshot limit; use manual review.')
        settings = review(configuration, payload['target'])
        if set(payload['draft_overlay']) - {row['key'] for row in settings}:
            store.fail(422, 'suggestion_overlay', 'Draft overlay includes unrelated or unsupported keys.')
        with store.db() as c:
            report = store.get(c, 'inspection', payload['case_id']) or {}
        findings = [{'code': row.get('code') or row.get('id'), 'field': row.get('field'),
                     'message': str(row.get('message') or row.get('observed') or row.get('rationale') or row.get('basis') or '')[:500],
                     'severity': row.get('severity'), 'evidence': row.get('evidence',[])[:4]}
                    for row in report.get('findings', [])[:16]]
        row = {**payload, 'schema_version': 1, 'workspace_id': workspace_id,
               'case_path': str(case), 'case_name': case.name, 'settings': settings,
               'saved_configuration': configuration, 'findings': findings,
               'findings_context': {'input_revision': report.get('input_revision'), 'checked_at': report.get('checked_at'),
                                    'status': 'current' if report.get('input_revision') == payload['base_revision'] else 'stale' if report else 'absent'},
               'apply_supported': bool(settings) and not payload['draft_dirty'] and not payload['source_dirty'],
               'native_impact': NATIVE_IMPACT, 'status': 'pending', 'created_at': time.time(),
               'proposal': None, 'proposal_digest': None, 'creation_digest': fingerprint}
        if payload['target']['kind'] == 'solver' and payload['target']['id'] == 'solver_physics':
            from core.solver_review import prepare
            try:
                row['solver_review'] = prepare(row)
            except ValueError as exc:
                store.fail(422, 'invalid_solver_decision', str(exc)[:1000])
        if payload['target']['id'].startswith('status:'):
            from core.status_assessment import prepare
            try:row['status_assessment']=prepare(row)
            except ValueError as exc:store.fail(422,'invalid_status_reference',str(exc))
        with store.db() as c:
            prior = _existing_request(c, request_id, fingerprint, workspace_id)
            if prior:
                return prior
            store.put(c, 'settings_request', request_id, row)
        return row


def stage(identity, operation):
    from core import plugin_workspace as store, case_access
    from pydantic import ValidationError
    import time, uuid
    case_id, action = operation['case_id'], operation['action']
    request_id = action.get('suggestion_request_id') or action.get('proposal', {}).get('suggestion_request_id')
    case = store.resolve_case(case_id)
    with case_access.case_lock(case):
        row = read(request_id, case_id)
        if action['kind'] == 'read_settings_request':
            return {'status': 'read', 'case_id': case_id, 'revision': case_access.revision(case), 'suggestion': public_request(row)}
        if row.get('reference_only'):
            store.fail(409, 'reference_only', 'Start a separate settings request to stage a proposal.')
        key = identity + ':' + operation['request_id']
        with store.db() as c:
            prior = store.get(c, 'operation', key)
            if store.get(c, 'creation', key):
                store.fail(409, 'request_id_conflict', 'Request ID already used for Case creation.')
        if prior:
            if prior['request'] != operation:
                store.fail(409, 'request_id_conflict', 'Use a new operation ID for different parameters.')
            return prior
        if row['status'] not in ACTIVE_STATUSES:
            store.fail(410, 'suggestion_closed', 'This request is cancelled or archived. Create a new request for refinement.')
        case_access.check_revision(case, operation['expected_revision'])
        if row['base_revision'] != operation['expected_revision']:
            store.fail(409, 'suggestion_stale', 'Saved inputs changed; select a new request.')
        try:
            proposal = Proposal.model_validate(action['proposal']).model_dump(mode='json')
            apply_proposal(row['saved_configuration'], row, proposal)
        except (ValidationError, ValueError) as exc:
            store.fail(422, 'invalid_settings_proposal', str(exc)[:2000])
        proposal_digest = store.digest(json.dumps(proposal, sort_keys=True))
        if row['proposal_digest'] and row['proposal_digest'] != proposal_digest:
            store.fail(409, 'proposal_already_staged', 'This request already has an immutable reviewed proposal. Create a new request.')
        result = {'operation_id': str(uuid.uuid4()), 'identity_id': identity, 'request': operation,
                  'case_id': case_id, 'revision': row['base_revision'], 'status': 'proposal_staged',
                  'at': time.time(), 'suggestion_request_id': request_id, 'proposal_digest': proposal_digest,
                  'case_inputs_changed': False, 'human_approval': False}
        if operation.get('preview'):
            return {**result, 'status': 'validated', 'persisted': False}
        row.update(proposal=proposal, proposal_digest=proposal_digest,
                   status='proposed',
                   proposed_by=identity)
        with store.db() as c:
            store.put(c, 'settings_request', request_id, row)
            store.put(c, 'operation', key, result)
        return result


def prepare_application(identity, operation):
    from core import plugin_workspace as store, case_access, interaction_sessions as interaction
    from core.case_configuration import read_document
    from core.case_preparation import native_input_baseline
    action, case_id = operation['action'], operation['case_id']
    binding = operation.get('interaction')
    if not binding:
        store.fail(409, 'interaction_required', 'Chat-confirmed application requires a fresh linked page; headless application is forbidden.')
    if operation.get('confirm') is not True or not action['human_confirmation'].strip():
        store.fail(409, 'confirmation_required', 'Show this exact proposal in chat and obtain explicit human selection before confirm=true.')
    interaction.require_settings_display(identity, binding, case_id, operation['expected_revision'], action['draft_hash'])
    row = read(action['suggestion_request_id'], case_id)
    if row['status'] != 'proposed':
        store.fail(409, 'suggestion_not_applicable', 'Select a current proposed request.')
    if row['stale'] or row['base_revision'] != operation['expected_revision']:
        store.fail(409, 'suggestion_stale', 'Saved inputs changed. Select the target again and confirm a new exact proposal.')
    for field in ('base_revision', 'draft_hash', 'target', 'proposal_digest'):
        if action[field] != row[field]:
            store.fail(409, 'suggestion_identity_conflict', 'The confirmed selection differs from the exact request: ' + field)
    if (not row['apply_supported'] or row['draft_dirty'] or row['source_dirty'] or row['draft_overlay']
            or not row['proposal'] or not row['proposal']['changes']):
        store.fail(409, 'suggestion_advice_only', 'Captured drafts or unsupported settings require manual review and a new clean request.')
    if action['confirmed_changes'] != row['proposal']['changes']:
        store.fail(409, 'suggestion_confirmation_conflict', 'Confirm the exact displayed before/after values, units and reasons; do not substitute another option.')
    if store.digest(json.dumps(row['proposal'], sort_keys=True)) != row['proposal_digest']:
        store.fail(409, 'suggestion_identity_conflict', 'The immutable proposal digest could not be verified.')
    case = store.resolve_case(case_id)
    current = read_document(case).get('configuration')
    if current != row['saved_configuration']:
        store.fail(409, 'suggestion_stale', 'Canonical configuration changed; capture a new request.')
    try:
        candidate = apply_proposal(current, row, row['proposal'])
    except ValueError as exc:
        store.fail(422, 'invalid_settings_proposal', str(exc)[:2000])
    return row, candidate, native_input_baseline(case)


def record_application(c, row, operation):
    from core import plugin_workspace as store
    if operation['status'] == 'applied':
        row.update(status='saved_applied', closed_at=operation['committed_at'], application={
            'operation_id': operation['operation_id'], 'request_id': operation['request']['request_id'],
            'proposal_digest': row['proposal_digest'], 'saved_revision': operation['revision'],
            'committed_at': operation['committed_at'], 'changes': row['proposal']['changes'],
            'human_confirmation': operation['request']['action']['human_confirmation']})
        store.put(c, 'settings_request', row['suggestion_request_id'], row)
        trim_closed(c, row)


ACTIVE_STATUSES = ('pending', 'generating', 'proposed')
ACTIVE_LIMIT = 32
CLOSED_LIMIT = 32
REFERENCE_LIMIT = 64


def trim_closed(c, row):
    from core import plugin_workspace as store
    closed = sorted([item for item in store.rows(c, 'settings_request')
                     if item['case_id'] == row['case_id'] and item['workspace_id'] == row['workspace_id']
                     and not item.get('reference_only') and item['status'] not in ACTIVE_STATUSES],
                    key=lambda item: item.get('closed_at', item['created_at']), reverse=True)
    for obsolete in closed[CLOSED_LIMIT:]:
        c.execute('DELETE FROM records WHERE kind=? AND key=?', ('settings_request', obsolete['suggestion_request_id']))


def lifecycle(suggestion_request_id, case_id, action):
    from core import plugin_workspace as store, case_access
    import time
    case = store.resolve_case(case_id)
    with case_access.case_lock(case):
        row = read(suggestion_request_id, case_id)
        if row.get('reference_only'):
            store.fail(409, 'reference_only', 'This reference is context for a conversation.')
        if row['status'] == 'archived' or (row['status'] == 'cancelled' and action == 'cancel'):
            return row
        if row.get('application') and action == 'cancel':
            store.fail(409, 'suggestion_already_applied', 'These settings are already saved. Cancelling cannot undo them; request a new explicit change.')
        row.update(status='cancelled' if action == 'cancel' else 'archived', closed_at=time.time())
        with store.db() as c:
            store.put(c, 'settings_request', suggestion_request_id, row)
            trim_closed(c, row)
        return row


def begin_generation(suggestion_request_id, case_id):
    from core import plugin_workspace as store, case_access
    import time
    case = store.resolve_case(case_id)
    with case_access.case_lock(case):
        row = read(suggestion_request_id, case_id)
        if row.get('reference_only'):
            store.fail(409, 'reference_only', 'Start a separate settings request to generate a proposal.')
        if row['status'] not in ACTIVE_STATUSES:
            store.fail(410, 'suggestion_closed', 'This request is closed. Create a new request for refinement.')
        if row['stale']:
            store.fail(409, 'suggestion_stale', 'Inputs changed; create a new request.')
        if row['proposal']:
            return row
        if row['status'] == 'generating':
            store.fail(409, 'suggestion_generation_pending', 'Completion is pending or unknown after disconnection. Cancel this request and create a new one.')
        row.update(status='generating', provider='builtin', generation_requested_at=time.time(), generation_error=None)
        with store.db() as c:
            store.put(c, 'settings_request', suggestion_request_id, row)
        return row


def generation_failed(suggestion_request_id, case_id, error):
    from core import plugin_workspace as store, case_access
    case = store.resolve_case(case_id)
    with case_access.case_lock(case):
        row = read(suggestion_request_id, case_id)
        if row['status'] == 'generating':
            row.update(status='pending', generation_error=str(error)[:1000])
            with store.db() as c:
                store.put(c, 'settings_request', suggestion_request_id, row)
