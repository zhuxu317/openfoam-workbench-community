"""Compile supported, confirmed designs into reviewed, bounded edits."""
import hashlib
import json
import re
from uuid import uuid4

from fastapi import HTTPException
from pydantic import StrictBool

from core import case_access, ventola_mesh
from core.case_configuration import commit_files, diff, safe_path
from core.case_fields import literal_dictionary
from core.input_changes import record_write
from core.interactive_plan import Revision, shared
from core.physics_presets import physics_presets
from core.plan_design import Strict
from core.simulation_plan import PLAN_FILE, read_plan_record
from openfoam_dict import dictionary_evidence


class PlanPreparation(Strict):
    case_path: str
    case_revision: Revision
    plan_revision: Revision
    shared_revision: Revision
    preview_hash: Revision | None = None
    confirm: StrictBool = False


METRICS = {'aluminium · max(T)': 'volume', 'aluminium/heat_source · max(T)': 'patch'}
FIELDS = {
    'heat_source_power_w': ('0/aluminium/T', 'heat_source', 'Q', 'externalWallHeatFluxTemperature'),
    'inlet_speed_m_s': ('0/air/U', 'inlet', 'value', 'fixedValue'),
    'inlet_temperature_k': ('0/air/T', 'inlet', 'value', 'fixedValue'),
}
NUMBER = r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?'


def _require(ok, message):
    if not ok:
        raise HTTPException(422, message)


def _block(text, keys):
    evidence = dictionary_evidence(text, block_spans=True)
    blocks = [b for b in evidence['blocks'] if b['path'] == keys]
    _require(len(blocks) == 1 and not evidence['unresolved'] and not blocks[0]['quoted'],
             'Review non-literal or ambiguous input at ' + '/'.join(keys))
    return blocks[0]


def _update_value(case, field, value):
    name, patch, key, kind = FIELDS[field]
    source = safe_path(case, name)
    _require(source.is_file() and source.stat().st_size < 256000 and not safe_path(case, name+'.gz').exists(),
             'Review missing, compressed or oversized input ' + name)
    text = source.read_bytes().decode()
    block = _block(text, ['boundaryField', patch])
    body = text[block['body_start']:block['body_end']]
    # Limit rewriting to literal tutorial blocks. Never match inside a comment or an include.
    _require(not re.search(r'//|/\*|[{}#$"]', body) and len(re.findall(r'\btype\s',body)) == 1
             and re.search(r'\btype\s+'+kind+r'\s*;', body),
             'Review the custom boundary at ' + name)
    if key == 'Q':
        _require(len(re.findall(r'\bmode\s',body)) == 1 and re.search(r'\bmode\s+power\s*;', body),
                 'Select total power for the underside heat source.')
        pattern = r'\bQ\s+('+NUMBER+r')\s*;'
    elif name.endswith('/U'):
        _require(value > 0, 'Use a positive +X inlet speed for the Ventola template.')
        pattern = r'\bvalue\s+uniform\s*\(\s*('+NUMBER+r')\s+0(?:\.0+)?\s+0(?:\.0+)?\s*\)\s*;'
    else:
        pattern = r'\bvalue\s+uniform\s+('+NUMBER+r')\s*;'
    matches = list(re.finditer(pattern, body))
    _require(len(matches) == 1 and len(re.findall(r'\b'+key+r'\s', body)) == 1,
             'Review the literal +X velocity, temperature or heating power in ' + name)
    match = matches[0]
    if float(match[1]) == value:
        return text
    start = block['body_start']
    return text[:start+match.start(1)] + str(value) + text[start+match.end(1):]


def _monitor(target):
    mode = 'surfaceFieldValue' if target == 'patch' else 'volFieldValue'
    region = 'patch;\n        name heat_source' if target == 'patch' else 'all'
    return f'''ofw_plan_max_T
    {{
        type {mode};
        libs (fieldFunctionObjects);
        region aluminium;
        regionType {region};
        operation max;
        fields (T);
        writeControl timeStep;
        writeInterval 10;
        log true;
        writeFields false;
    }}'''


def _with_monitor(text, target):
    parent = _block(text, ['functions'])
    name = 'ofw_plan_max_T'
    if re.search(r'\b'+name+r'\b', text):
        block = _block(text, ['functions', name])
        start, end = block['start'], block['end']
        _require(text[start:end] in [_monitor(k) for k in METRICS.values()],
                 'A custom monitor already uses ofw_plan_max_T. Review controlDict.')
        return text[:start] + _monitor(target) + text[end:]
    pos = parent['body_end']
    return text[:pos].rstrip() + '\n\n    ' + _monitor(target) + '\n' + text[pos:]


def _compile_channel(case, design):
    from core.case_configuration import CONFIG_FILE, META_FILE, read_config, plan_configuration
    from core.channel_teaching import matches_plan, from_plan

    _require(not design.objects and not design.sweep, 'Prepare one uniform channel per design point.')
    try:
        original = read_config(case)
        _require(matches_plan(original), 'Keep custom channel settings. Start a fresh uniform teaching copy.')
        for folder in ('system', '0', 'constant'):
            path = safe_path(case, folder)
            _require(not path.exists() or path.is_dir() and not any(path.iterdir()),
                     'Existing native files need a separate review. Use a fresh teaching copy.')
        updated = from_plan(design.values)
        if updated == original:
            return {}
        files = plan_configuration(case, updated)
        _require(set(files) == {CONFIG_FILE, META_FILE}, 'Review geometry changes separately.')
        return files
    except (ValueError, OSError, OverflowError) as exc:
        raise HTTPException(422, 'Check dimensions, volume flow and outlet pressure for the uniform channel.') from exc


def _compile(case, design):
    if design and design.model == 'channel':
        return _compile_channel(case, design)
    if design and design.model in ('backward_step', 'car_aero', 'fire'):
        from core.tutorial_plan_inputs import compile_tutorial
        return compile_tutorial(case, design)
    if design and design.model == 'mixer':
        from core.rotor_plan import compile_rotor
        return compile_rotor(case, design)
    _require(design and design.model == 'cooling' and set(design.values) == set(FIELDS),
             'Confirm a Ventola Plan with inlet velocity, temperature and source power.')
    _require(not design.objects and not design.sweep,
             'Additional components and multi-point studies require a separate setup.')
    goals = [g for g in design.goals if g.name in METRICS]
    _require(len(goals) == 1 and goals[0].unit == '°C' and goals[0].mode == 'lt'
             and goals[0].source is None and goals[0].limit > -273.15,
             'Choose one Ventola maximum temperature location and its upper limit in °C.')
    try:
        ventola_mesh.validate_case(case)
        profile = physics_presets(case)
        _require(profile['adapter'] == 'ventola' and not profile['issues'],
                 'Review the Ventola physics, regions and runtime compatibility.')
        pressure, issues = literal_dictionary(case, '0/air/p_rgh')
        _require(not issues and pressure.get(('boundaryField', 'outlet', 'type')) == 'fixedValue',
                 'Review the outlet pressure boundary.')
        files = {FIELDS[k][0]: _update_value(case, k, design.values[k]) for k in FIELDS}
        path = safe_path(case, 'system/controlDict')
        _require(path.stat().st_size < 256000, 'Review large controlDict manually.')
        files['system/controlDict'] = _with_monitor(path.read_bytes().decode(), METRICS[goals[0].name])
    except (ValueError, OSError) as exc:
        raise HTTPException(422, 'Review Ventola template inputs. '+str(exc)) from exc
    return {k: v for k,v in files.items() if safe_path(case,k).read_bytes() != v.encode()}


def prepare(case, req):
    with case_access.case_lock(case):
        case_access.check_idle(case)
        revision, hashes = case_access.revision_manifest(case)
        plan_revision, record = read_plan_record(case)
        draft = shared(case, plan_revision, revision)
        if (revision, plan_revision, draft['revision']) != (req.case_revision, req.plan_revision, req.shared_revision):
            raise HTTPException(409, 'Inputs, Plan or shared draft changed. Review again.')
        _require(record and not draft['design'], 'Resolve the open shared draft before preparing inputs.')
        files = _compile(case, record.document.design)
        changes = diff(case, files)
        identity = [str(case), revision, plan_revision, draft['revision'], changes]
        digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        case_access.check_revision(case, revision)
        if req.confirm or req.preview_hash:
            if req.confirm is not True or req.preview_hash != digest:
                raise HTTPException(409, 'Review and confirm this exact preview.')
            if files:
                with record_write(case, 'workbench', paths=list(files)):
                    baseline = {k:v for k,v in hashes.items() if k.startswith(('0/', 'constant/', 'system/')) and '/polyMesh/' not in k}
                    baseline.update({k:hashes.get(k) for k in ('.prepfoam_configuration.json','.viscfd_metadata.json')})
                    commit_files(case, files, uuid4().hex, guard_hashes={PLAN_FILE:plan_revision}, expected_inputs=baseline)
        return {'changes': changes, 'preview_hash': digest, 'applied': bool(req.confirm and files),
                'case_revision': case_access.revision(case)}
