"""Inspect literal OpenFOAM boundary dictionaries and edit one explicit field patch."""
from __future__ import annotations

import json
import math
from pathlib import Path
import re
from stat import S_IMODE

from fastapi import HTTPException

from core import case_access
from core.blockmesh_import import _poly_mesh_patch_catalog, parse_blockmesh_summary
from core.case_documents import document_path
from core.case_fields import MAX_TEXT, field_catalog, literal_dictionary
from core.solver_source_catalog import related_source_editable
from core.solver_sources import source_revision

BOUNDARY = ['boundaryField']
NUMBER = r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?'
RAW_LIMIT = 12_000
PRESETS = {
    'fixedValue': {'value': 'field'},
    'zeroGradient': {},
    'fixedGradient': {'gradient': 'field'},
    'inletOutlet': {'inletValue': 'field', 'value': 'field'},
    'noSlip': {},
    'calculated': {'value': 'field'},
    'fixedDisplacement': {'value': 'field'},
    'solidTraction': {'traction': 'vector', 'pressure': 'scalar', 'value': 'field'},
}
OPTIONAL = {'inletOutlet': {'phi'}, 'noSlip': {'value'}}


def mesh_patch_fields(case: Path, region: str) -> list[dict]:
    rows = _poly_mesh_patch_catalog(case, region=region)
    if rows:
        return rows
    if region:
        from core.boundary_review import boundary_review
        return [row for row in boundary_review(case, fields=False)['patches'] if row['region'] == region]
    path = document_path(case, 'system/blockMeshDict')
    if path.is_file():
        try:
            return [{**row, 'provenance': 'system/blockMeshDict'} for row in parse_blockmesh_summary(path)['patches']]
        except (OSError, HTTPException, ValueError):
            pass
    return []


def simple_pattern_matches(pattern: str, patch: str) -> bool:
    """Recognize common selectors without executing an arbitrary regular expression."""
    alternatives = pattern[1:-1].split('|') if pattern.startswith('(') and pattern.endswith(')') else [pattern]
    for alternative in alternatives:
        parts = alternative.split('.*')
        if len(parts) <= 2 and all(not part or re.fullmatch(r'[A-Za-z0-9_.-]+', part) for part in parts):
            if len(parts) == 1 and alternative == patch:
                return True
            if len(parts) == 2 and len(patch) >= sum(map(len, parts)) and patch.startswith(parts[0]) and patch.endswith(parts[1]):
                return True
    return False


def matching_block(blocks: list[dict], patch: str, topology: dict, mesh_names: set[str]):
    candidates = [row for row in blocks if row['path'][:1] == BOUNDARY and len(row['path']) == 2 and 'end' in row]
    explicit = [row for row in candidates if not row['quoted'] and row['path'][-1] == patch]
    if explicit:
        return explicit[-1], 'explicit'
    groups = set(topology.get('groups', [])) - mesh_names
    for row in reversed(candidates):
        if not row['quoted'] and row['path'][-1] in groups:
            return row, 'group'
    for row in reversed(candidates):
        if row['quoted'] and simple_pattern_matches(row['path'][-1], patch):
            return row, 'pattern'
    return None, ''


def _read_field(case: Path, relative: str) -> str:
    path = document_path(case, relative)
    if not path.is_file():
        raise HTTPException(404, 'The saved field file is missing.')
    with path.open('rb') as handle:
        raw = handle.read(MAX_TEXT + 1)
    if len(raw) > MAX_TEXT or b'\0' in raw:
        raise HTTPException(415, 'Open this large or binary field in the native editor.')
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError as error:
        raise HTTPException(415, 'Open this field in its native text encoding.') from error


def _type_choices(field: dict, topology: dict, application: str, evidence: dict, kind: str, block: dict, body: str, entries: dict):
    field_class = field['field_class']
    current = entries.get('type')
    keys = set(entries) - {'type'}
    if (kind != 'explicit' or not field['editable'] or current not in PRESETS
            or topology.get('mesh_patch_type') not in {'wall', 'patch'} or len(body) > RAW_LIMIT):
        return []
    if not re.fullmatch(r'(vol|point)(Scalar|Vector)Field', field_class):
        return []
    # Keep shared selectors, includes and custom/nested fields intact.
    if any(issue['code'] != 'macro' for issue in evidence['unresolved']) or any(
        len(row['path']) > 2 and row['path'][:2] == block['path'] for row in evidence['blocks']
    ) or not keys <= (PRESETS[current].keys() | OPTIONAL.get(current, set())) or re.search(r'//|/\*', body):
        return []
    candidates = ['fixedValue', 'zeroGradient', 'fixedGradient', 'inletOutlet']
    if field_class.startswith('point'):
        candidates = ['fixedValue', 'calculated']
    elif field['field'] == 'U' and field_class == 'volVectorField' and topology.get('mesh_patch_type') == 'wall':
        candidates.append('noSlip')
    if application.lower() == 'solids4foam' and field['field'] in {'D', 'DD'} and field_class == 'volVectorField':
        candidates = ['fixedDisplacement', 'solidTraction', 'fixedValue', 'zeroGradient']
    if current not in candidates:
        return []
    scalar = field_class.endswith('ScalarField')
    # Same-type edits only replace a simple, literal uniform value.
    if current == 'fixedValue' and keys == {'value'} and entries['value'].startswith('uniform '):
        try:
            _uniform(entries['value'], 'scalar' if scalar else 'vector')
        except HTTPException:
            pass
        else:
            current = None
    return [{'type': item, 'parameters': [{'name': name, 'shape': ('scalar' if scalar else 'vector') if shape == 'field' else shape}
            for name, shape in PRESETS[item].items()]} for item in candidates if item != current]


def _field_patch(text: str, evidence: dict, field: dict, patch: str, topology: dict,
                 mesh_names: set[str], application: str, *, detailed: bool = True):
    block, kind = matching_block(evidence['blocks'], patch, topology, mesh_names)
    if not block:
        return {'status': 'unsupported', 'reason': 'No literal boundary block was resolved. Check shared selectors and includes in the source.'}, None
    entries = [row for row in evidence['entries'] if row['path'][:2] == block['path']]
    direct = {row['path'][-1]: row for row in entries if len(row['path']) == 3}
    type_entry = direct.get('type', {})
    condition = type_entry.get('value') if type_entry.get('literal') else None
    summary = {'patch_type': condition, 'status': 'present' if condition else 'unsupported',
               'reason': '' if condition else 'This block does not declare a literal field type.'}
    if not detailed:
        return summary, block
    body = text[block['body_start']:block['body_end']]
    raw = text[block['start']:block['end']]
    changes = _type_choices(field, topology, application, evidence, kind, block, body, {name: row['value'] for name, row in direct.items()})
    if len(direct) != len(entries):
        changes = []
    rows = []
    budget = RAW_LIMIT
    for row in entries[:128]:
        key = '/'.join(row['path'][2:])
        if len(key) + len(row['value']) > budget:
            break
        rows.append({'key': key, 'value': row['value']})
        budget -= len(key) + len(row['value'])
    return {**summary, 'selector': block['path'][-1], 'selector_kind': kind, 'line': block['line'],
            'entries': rows,
            'raw_block': raw[:RAW_LIMIT], 'truncated': len(raw)>RAW_LIMIT,
            'source_revision': source_revision(text), 'type_choices': changes}, block


def boundary_field_catalog(case: Path, patch: str, *, region: str = '', time_name: str | None = None,
                           topology: list[dict] | None = None, detailed: bool = True) -> list[dict]:
    patches = mesh_patch_fields(case, region) if topology is None else topology
    mesh_names = {row['name'] for row in patches}
    mesh = next((row for row in patches if row['name'] == patch), {})
    control, _ = literal_dictionary(case, 'system/controlDict')
    application = control.get(('application',), '')
    owned = _owned_inputs(case) if detailed else set()
    def inspect(metadata, text, evidence):
        if text is None:
            return {'status': 'unsupported', 'reason': 'Open the field source for full native inspection.'}
        internal = next((row['value'] for row in evidence['entries']
                         if row['path'] == ['internalField'] and row.get('literal') and len(row['value']) <= 160), None)
        if not patch:
            return {'internal_field': internal, 'status': 'unsupported',
                    'reason': 'Choose a patch to see its field conditions.'}
        field = {**metadata, 'editable': related_source_editable(Path(metadata['relative_path']))}
        detail, _ = _field_patch(text, evidence, field, patch, mesh, mesh_names, application, detailed=detailed)
        if detailed and (owned is None or metadata['relative_path'] in owned):
            detail.update(type_choices=[], reason='This field is generated from managed Workbench settings.')
        return {**detail, 'internal_field': internal, 'summary': detail.get('patch_type') or field['field_class']}

    rows = field_catalog(case, region=region, time_name=time_name, inspect=inspect)['fields']
    for row in rows:
        row['editable'] = related_source_editable(Path(row['relative_path']))
        if row['status'] == 'missing':
            row['reason'] = 'The model expects this field file.'
        elif row['status'] == 'unsupported':
            row.setdefault('reason', 'This field cannot be inspected as bounded OpenFOAM text.')
    return rows


def _uniform(value: str, shape: str) -> str:
    value = value.strip()
    if value.startswith('uniform '):
        value = value.removeprefix('uniform ').strip()
    pattern = NUMBER if shape == 'scalar' else rf'\(\s*({NUMBER})\s+({NUMBER})\s+({NUMBER})\s*\)'
    if shape == 'vector':
        comma = re.fullmatch(rf'\(\s*({NUMBER})\s*,\s*({NUMBER})\s*,\s*({NUMBER})\s*\)', value)
        if comma:
            value = '(' + ' '.join(comma.groups()) + ')'
    match = re.fullmatch(pattern, value)
    if not match or not all(math.isfinite(float(item)) for item in (match.groups() or (value,))):
        expected = 'a scalar' if shape == 'scalar' else 'a vector (x y z)'
        raise HTTPException(422, f'Enter a finite uniform value using {expected}.')
    return f'uniform {value}'


def _owned_inputs(case: Path) -> set[str] | None:
    from core.case_preparation import RECEIPT
    path = document_path(case, RECEIPT)
    if not path.is_file():
        return set()
    try:
        with path.open('rb') as handle:
            content = handle.read(1_000_001)
        files = json.loads(content)['native_files'] if len(content) <= 1_000_000 else None
        return set(files) if isinstance(files, dict) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def change_boundary_type(case: Path, req):
    from core.case_context import _atomic_text

    with case_access.case_lock(case):
        case_access.check_idle(case)
        case_access.check_revision(case, req.expected_revision)
        owned = _owned_inputs(case)
        if owned is None or req.relative_path in owned:
            raise HTTPException(422, 'Use the managed Workbench settings to change a generated field.')
        patches = mesh_patch_fields(case, req.region)
        mesh = next((row for row in patches if row['name'] == req.patch), {})
        target = document_path(case, req.relative_path)
        fields = field_catalog(case, region=req.region, time_name=req.time_name, relative_path=req.relative_path,
                               inspect=lambda _row, text, evidence: {'text': text, 'evidence': evidence})['fields']
        if not fields or not fields[0].get('text'):
            raise HTTPException(422, 'Choose a saved initial field in 0 or 0.orig.')
        field = fields[0]
        field['editable'] = related_source_editable(target.relative_to(case))
        text = field['text']
        if source_revision(text) != req.source_revision:
            raise HTTPException(409, 'The field file changed on disk. Refresh before previewing.')
        control, _ = literal_dictionary(case, 'system/controlDict')
        detail, block = _field_patch(text, field['evidence'], field, req.patch, mesh,
                                     {row['name'] for row in patches}, control.get(('application',), ''))
        option = next((item for item in detail.get('type_choices', []) if item['type'] == req.new_type), None)
        if not option or block is None:
            raise HTTPException(422, 'This field and mesh patch require editing the OpenFOAM source.')
        if set(req.values) != {row['name'] for row in option['parameters']}:
            raise HTTPException(422, 'Fill in all parameters for the selected boundary type.')
        values = [(row['name'], _uniform(req.values[row['name']], row['shape'])) for row in option['parameters']]
        prefix = text[text.rfind('\n', 0, block['start'])+1:block['start']]
        indent = prefix if not prefix.strip() else '    '
        newline = '\r\n' if '\r\n' in text else '\n'
        body = newline + ''.join(f'{indent}    {name:<16} {value};{newline}'
                                 for name, value in [('type', req.new_type), *values]) + indent
        candidate = text[:block['body_start']] + body + text[block['body_end']:]
        before = text[block['start']:block['end']]
        after = text[block['start']:block['body_start']] + body + '}'
        preview_id = source_revision(req.expected_revision + req.source_revision + req.relative_path + candidate)
        if req.preview_id:
            if req.preview_id != preview_id:
                raise HTTPException(409, 'The preview changed. Preview these exact values again.')
            case_access.check_revision(case, req.expected_revision)
            if _read_field(case, req.relative_path) != text:
                raise HTTPException(409, 'The field file changed during review.')
            _atomic_text(target, candidate, S_IMODE(target.stat().st_mode))
        return {'status': 'saved' if req.preview_id else 'preview', 'before': before, 'after': after,
                'preview_id': preview_id, 'case_path': str(case), 'relative_path': req.relative_path,
                'input_revision': case_access.revision(case), 'type': req.new_type}
