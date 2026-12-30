"""Read bounded native evidence, existing studies and explicitly shared Plan drafts."""
from __future__ import annotations

import hashlib
import math
import re
from typing import Annotated
from urllib.parse import quote

from fastapi import HTTPException
from pydantic import Field

from core import case_access
from core.case_documents import document_revision, read_bytes, write_bytes
from core.case_fields import _dictionary_snapshot, literal_dictionary
from core.case_paths import DEFAULT_CASES_ROOT, safe_case_file
from core.plan_design import CATALOG, Design, Strict, check_value
from core.simulation_plan import read_plan
from core.tutorial_projects import read_project

SHARED = '.prepfoam/plan-review-draft.json'
Revision = Annotated[str, Field(pattern=r'^[a-f0-9]{64}$')]


class SharedDraft(Strict):
    case_revision: Revision
    plan_revision: Revision
    design: Design


class ShareRequest(SharedDraft):
    case_path: str
    expected_revision: Revision


class SketchRequest(Strict):
    case_path: str
    case_revision: Revision
    annotation_document: dict
    view_source: str = Field('unknown', pattern=r'^(unknown|geometry|heat_source|field|diagram|blocks|image|blank)$')
    user_intent: str = Field('', max_length=8000)
    image_data_url: str = Field(max_length=12_000_000)
    original_image_data_url: str = Field(max_length=12_000_000)


def shared(case, plan_revision, case_revision):
    data = read_bytes(case, SHARED)
    active = None
    if data:
        try:
            draft = SharedDraft.model_validate_json(data)
        except ValueError as exc:
            raise HTTPException(409, 'Review the unreadable shared draft before editing.') from exc
        if (draft.plan_revision, draft.case_revision) == (plan_revision, case_revision):
            active = draft.design.model_dump()
    return {'revision': document_revision(data), 'design': active}


def share(case, request):
    from core.geometry_annotations import check_plan_sketch
    with case_access.case_lock(case):
        case_access.check_revision(case, request.case_revision)
        saved = read_plan(case)
        if saved['status'] == 'invalid' or saved['revision'] != request.plan_revision:
            raise HTTPException(409, 'Plan changed. Keep this draft and review the current Plan.')
        data = SharedDraft(**request.model_dump(include=set(SharedDraft.model_fields)))
        check_plan_sketch(case, data.design)
        write_bytes(case, SHARED, data.model_dump_json().encode(), request.expected_revision)
        return shared(case, saved['revision'], request.case_revision)


def _number(text):
    try:
        n = float(text)
        return n if math.isfinite(n) and abs(n) <= 1e12 else None
    except (ValueError, TypeError):
        return None


def _uniform_patch(values, patch, dimensions, *, vector=False):
    root = ('boundaryField', patch)
    if values.get(('dimensions',), '').split() != f'[ {dimensions} ]'.split() or values.get((*root, 'type')) != 'fixedValue':
        return None
    entry = values.get((*root, 'value'), '')
    if not vector:
        words = entry.split()
        return _number(words[1]) if len(words) == 2 and words[0] == 'uniform' else None
    match = re.fullmatch(r'uniform\s*\(([^()]*)\)', entry)
    parts = list(map(_number, match[1].split())) if match else []
    return math.hypot(*parts) if len(parts) == 3 and None not in parts else None


def _block_points(block):
    scale = _number(block.get(('scale',), block.get(('convertToMeters',), '1')))
    points = [tuple(map(_number, s.split())) for s in re.findall(r'\(([^()]*)\)', block.get(('vertices',), ''))]
    return scale, points if all(len(p) == 3 and None not in p for p in points) else []


def _block_patches(block):
    return dict(re.findall(r'(\w+)\s*\{([^{}]*)\}', block.get(('boundary',), '')))


def _step_height(block):
    from core.rans_step import reference

    scale, points = _block_points(block)
    if not scale or scale < 0 or len(points) != 26:
        return None
    ref = reference()
    height = points[0][1]
    if not 0 < height * scale <= 1e12:
        return None
    if any(not math.isclose(x, y * height, rel_tol=1e-10, abs_tol=1e-14)
           for vertex, expected in zip(points, ref['vertices_h']) for x, y in zip(vertex, expected)):
        return None
    patches = _block_patches(block)
    for row in ref['patches']:
        body = patches.get(row['name'], '')
        faces = [list(map(int, face.split())) for face in re.findall(r'\(([\d\s]+)\)', body)]
        if faces != row['faces'] or not re.search(r'\btype\s+' + row['type'] + r'\s*;', body):
            return None
    return height * scale


def _layer_thickness(block, patch):
    scale, points = _block_points(block)
    wall = _block_patches(block).get(patch, '')
    faces = re.findall(r'\(([\d\s]+)\)', wall)
    if not scale or scale < 0 or len(set(points)) != 8 or len(faces) != 1:
        return None
    axes = list(map(set, zip(*points)))
    if any(len(axis) != 2 for axis in axes) or block.get(('blocks',), '').split().count('hex') != 1:
        return None
    if re.sub(r'\s+', '', block.get(('edges',), '')) != '()':
        return None
    corners = {int(i) for i in faces[0].split()}
    if len(corners) != 4 or max(corners) >= len(points):
        return None
    normal_axes = [axis for axis, coords in zip(axes, zip(*(points[i] for i in corners))) if len(set(coords)) == 1]
    return (max(normal_axes[0]) - min(normal_axes[0])) * scale if len(normal_axes) == 1 else None


def _channel(block, u, p):
    # Only the literal, axis-aligned teaching box supports this flow inference.
    if block.get(('blocks',), '').count('hex') != 1 or block.get(('edges',), '').replace(' ', '') != '()':
        return None
    scale, points = _block_points(block)
    if not scale or scale < 0 or len(points) != 8:
        return None
    axes = [sorted(set(group)) for group in zip(*points)]
    if len(set(points)) != 8 or any(len(axis) != 2 for axis in axes):
        return None
    boundary = re.sub(r'\s+', '', block.get(('boundary',), ''))
    for name, side in [('boundary_xmin', 0), ('boundary_xmax', 1)]:
        match = re.search(name + r'\{typepatch;faces\(\((\d{4})\)\);\}', boundary)
        ids = {int(i) for i in match[1]} if match else set()
        if ids != {i for i, v in enumerate(points) if v[0] == axes[0][side]}:
            return None
    dims = [(b-a)*scale for a, b in axes]
    if not all(0 < n <= 1e12 for n in dims):
        return None
    values = dict(zip(['length_m', 'width_m', 'height_m'], dims))
    inlet = ('boundaryField', 'boundary_xmin')
    outlet = ('boundaryField', 'boundary_xmax')
    if u.get(('dimensions',), '').split() == '[ 0 1 -1 0 0 0 0 ]'.split() and u.get((*inlet,'type')) == 'fixedValue':
        vector = re.fullmatch(r'uniform\s*\(([^()]*)\)', u.get((*inlet,'value'), ''))
        parts = list(map(_number, vector[1].split())) if vector else []
        if len(parts) == 3 and parts[1:] == [0, 0] and parts[0] is not None and parts[0] >= 0:
            flow = parts[0]*dims[1]*dims[2]
            if flow <= 1e12:
                values['flow_m3_s'] = float(f'{flow:.14g}')
    if p.get(('dimensions',), '').split() == '[ 0 2 -2 0 0 0 0 ]'.split() and p.get((*outlet,'type')) == 'fixedValue':
        pressure = p.get((*outlet,'value'), '').split()
        if len(pressure) == 2 and pressure[0] == 'uniform' and _number(pressure[1]) is not None:
            values['outlet_m2_s2'] = _number(pressure[1])
    return values


def _patch_rows(region, **fields):
    rows = {}
    for name, entries in fields.items():
        for key, value in entries.items():
            if len(key) == 3 and key[0] == 'boundaryField' and key[-1] == 'type':
                row = rows.setdefault(key[1], {'region': region, 'name': key[1]})
                row[name] = value
    return list(rows.values())


def _saved_configuration(case):
    from core.case_configuration import CONFIG_FILE, Configuration

    try:
        data = read_bytes(case, CONFIG_FILE)
        return Configuration.model_validate_json(data) if data else None
    except (ValueError, HTTPException):
        return None


def _configured_channel(config):
    from core.case_preparation import pimple_inputs

    inlet = config.inlet_function
    geometry = config.geometry
    if (config.editor_origin != 'manual_box_v1' or config.solver_profile != 'pimpleFoam-v2206'
            or not inlet or inlet.patch != 'boundary_xmin' or not geometry or geometry.boxes):
        return []
    data, issues = pimple_inputs(config)
    if issues:
        return []
    sides = {b['side']: b for b in data['boundaries']}
    if (sides['xmin']['role'] != 'inlet' or sides['xmax']['role'] != 'outlet'
            or sides['xmax']['name'] != 'boundary_xmax'):
        return []
    length, width, height = (b-a for a, b in zip(geometry.domain_min_m, geometry.domain_max_m))
    values = [('length_m', length, 'geometry.X'), ('width_m', width, 'geometry.Y'),
              ('height_m', height, 'geometry.Z'), ('outlet_m2_s2', sides['xmax']['pressure'], 'boundary_xmax.pressure')]
    if inlet.temporal_profile == 'constant' and inlet.spatial_profile == 'uniform':
        flow = inlet.time_values_s_mps[0][1] * width * height
        values.append(('flow_m3_s', float(f'{flow:.14g}'), 'inlet_function × Y × Z'))
    return values


def _tutorial_evidence(case, model, cad_revision, read, u, p, step_height):
    from core.case_configuration import CONFIG_FILE

    facts, patches = {}, []
    config = _saved_configuration(case) if model in {'backward_step', 'cht_two_layer', 'car_aero'} else None

    def record(field, value, source, selector, basis='native'):
        if value is None or field in facts or abs(value) > 1e12:
            return
        try:
            check_value(CATALOG['models'][model]['fields'], field, value)
        except ValueError:
            return
        facts[field] = {'field': field, 'value': value, 'source': source, 'selector': selector, 'basis': basis}

    def configured(field, name, unit):
        entry = config.parameters.get(name) if config else None
        if entry and entry.unit == unit and type(entry.value) in (int, float):
            record(field, _number(entry.value), CONFIG_FILE, f'parameters.{name}', 'configuration')

    if model in {'backward_step', 'car_aero'}:
        record('inlet_speed_m_s', _uniform_patch(u, 'inlet', '0 1 -1 0 0 0 0', vector=True), '0/U', 'inlet.value')
        record('outlet_m2_s2', _uniform_patch(p, 'outlet', '0 2 -2 0 0 0 0'), '0/p', 'outlet.value')
        source = 'constant/transportProperties'
        transport = read(source)
        nu = transport.get(('nu',), '').split()
        if (len(nu) == 1 and transport.get(('transportModel',)) == 'Newtonian') or nu[:-1] == '[ 0 2 -1 0 0 0 0 ]'.split():
            record('viscosity_m2_s', _number(nu[-1]), source, 'nu')
    if model == 'backward_step':
        record('step_height_m', step_height, 'system/blockMeshDict', 'vertices × scale')
        for field, name, dimensions in [('inlet_k_m2_s2', 'k', '0 2 -2 0 0 0 0'),
                                         ('inlet_omega_s_inv', 'omega', '0 0 -1 0 0 0 0')]:
            source = f'0/{name}'
            data, issues, _, parsed, _ = _dictionary_snapshot(safe_case_file(case, source), source)
            selector = 'inlet.value'
            target = ('boundaryField', 'inlet', 'value')
            # The imported NASA step uses this exact local alias for k and omega.
            if issues and all(row['code'] == 'macro' and row['expression'] == '$internalField' for row in issues):
                if any(tuple(row['path']) == target and row['value'] == '$internalField' for row in parsed['entries']):
                    data[target] = data.get(('internalField',), '')
                    selector += ' → internalField'
            elif issues:
                data = {}
            record(field, _uniform_patch(data, 'inlet', dimensions), source, selector)
        if config and config.editor_origin == 'backward_step_v1' and config.backward_step:
            if not safe_case_file(case, 'system/blockMeshDict').is_file():
                record('step_height_m', _number(config.backward_step.step_height_m), CONFIG_FILE,
                       'backward_step.step_height_m', 'configuration')
            for field, path, key, unit in [
                ('inlet_speed_m_s', '0/U', 'inlet_velocity', 'm/s'),
                ('outlet_m2_s2', '0/p', 'outlet_pressure', 'm2/s2'),
                ('viscosity_m2_s', 'constant/transportProperties', 'kinematic_viscosity', 'm2/s'),
                ('inlet_k_m2_s2', '0/k', 'inlet_k', 'm2/s2'),
                ('inlet_omega_s_inv', '0/omega', 'inlet_omega', '1/s'),
            ]:
                if not safe_case_file(case, path).is_file():
                    configured(field, key, unit)
    elif model == 'cht_two_layer':
        for region, wall, temperature, thickness in [('air', 'cold', 'cold_wall_k', 'air_layer_m'),
                                                       ('plate', 'hot', 'hot_wall_k', 'plate_layer_m')]:
            source = f'0/{region}/T'
            t = read(source)
            patches.extend(_patch_rows(region, T=t))
            record(temperature, _uniform_patch(t, wall, '0 0 0 1 0 0 0'), source, wall + '.value')
            mesh = f'system/{region}/blockMeshDict'
            record(thickness, _layer_thickness(read(mesh), wall), mesh, 'vertices × scale')
        source = 'constant/plate/thermophysicalProperties'
        thermo = read(source)
        if thermo.get(('thermoType', 'transport')) == 'constIso':
            record('solid_conductivity_w_m_k', _number(thermo.get(('mixture', 'transport', 'kappa'))), source, 'mixture.transport.kappa')
        if not any(safe_case_file(case, f'0/{region}/T').is_file() for region in ('air', 'plate')):
            configured('hot_wall_k', 'hot_temperature', 'K')
            configured('cold_wall_k', 'cold_temperature', 'K')
    elif model == 'cooling':
        u, t, solid = [read(source) for source in ('0/air/U', '0/air/T', '0/aluminium/T')]
        patches.extend(_patch_rows('air', U=u, T=t))
        patches.extend(_patch_rows('aluminium', T=solid))
        record('inlet_speed_m_s', _uniform_patch(u, 'inlet', '0 1 -1 0 0 0 0', vector=True), '0/air/U', 'inlet.value')
        record('inlet_temperature_k', _uniform_patch(t, 'inlet', '0 0 0 1 0 0 0'), '0/air/T', 'inlet.value')
        root = ('boundaryField', 'heat_source')
        if (solid.get((*root, 'type')) == 'externalWallHeatFluxTemperature' and solid.get((*root, 'mode')) == 'power'
            and solid.get(('dimensions',), '').split() == '[ 0 0 0 1 0 0 0 ]'.split()):
            record('heat_source_power_w', _number(solid.get((*root, 'Q'))), '0/aluminium/T', 'heat_source.Q')
    elif model == 'car_aero':
        if not safe_case_file(case, '0/U').is_file():
            configured('inlet_speed_m_s', 'inlet_speed', 'm/s')
        if not safe_case_file(case, 'constant/transportProperties').is_file():
            configured('viscosity_m2_s', 'kinematic_viscosity', 'm2/s')
        configured('reference_area_m2', 'reference_area', 'm2')
        if isinstance(cad_revision, str) and re.fullmatch(r'r[0-9]{6}', cad_revision):
            from core.geometry_studio import ModelSpec
            source = f'geometry/revisions/{cad_revision}/model-spec.json'
            try:
                data = read_bytes(case, source)
                model_spec = ModelSpec.model_validate_json(data) if data else None
            except (ValueError, HTTPException):
                model_spec = None
            cad = model_spec.source if model_spec else None
            for name, field in [('body_length', 'body_length_m'), ('cabin_height', 'cabin_height_m')]:
                parameter = cad.parameters.get(name) if cad else None
                if parameter and parameter.unit == 'm':
                    record(field, _number(parameter.value), source, f'source.parameters.{name}', 'cad')
    return list(facts.values()), patches


def evidence(case):
    from core.geometry_studio import active

    project = read_project(case) or {}
    template = project.get('tutorial_id')
    cad_revision = active(case).get('revision')
    app = literal_dictionary(case, 'system/controlDict')[0].get(('application',), '')
    motion, unresolved = literal_dictionary(case, 'constant/dynamicMeshDict')
    model = {'electronics-cooling-ventola':'cooling', 'datacenter-cooling-tutorial':'cooling',
             'urban-heatwave-campus':'urban', 'fm-cartons-tutorial':'fire',
             'cht-two-layer-tutorial':'cht_two_layer', 'car-aero-tutorial':'car_aero'}.get(template, 'general')
    values, axis = {}, ''
    partial = False

    def read(source):
        nonlocal partial
        data, issues = literal_dictionary(case, source)
        partial = partial or bool(issues)
        return {} if issues else data

    raw_u, u_issues = literal_dictionary(case, '0/U')
    raw_p, p_issues = literal_dictionary(case, '0/p')
    partial = bool(u_issues or p_issues)
    u, p = ({} if u_issues else raw_u), ({} if p_issues else raw_p)
    patches = _patch_rows('', U=raw_u, p=raw_p)
    step_height = None
    channel_config = []
    if app == 'fireFoam':
        model = 'fire'
    elif (model == 'general' and motion.get(('solidBodyMotionFunction',)) == 'rotatingMotion'
          and motion.get(('cellZone',)) == 'rotor' and any(v.get('U') == 'cyclicAMI' for v in patches)):
        model = 'mixer'
        axis = motion.get(('axis',), '')[:80]
        omega = _number(motion.get(('omega',)))
        if not unresolved and omega is not None:
            values['omega_rad_s'] = omega
    elif model == 'general':
        block, issues = literal_dictionary(case, 'system/blockMeshDict')
        if (app == 'simpleFoam' or not app) and all(issue['code'] == 'macro' for issue in issues):
            step_height = _step_height(block)
        if step_height:
            model = 'backward_step'
            partial = partial or bool(issues)
        elif app in ('chtMultiRegionSimpleFoam', 'chtMultiRegionFoam'):
            regions = read('constant/regionProperties').get(('regions',), '')
            if re.sub(r'\s+', '', regions) in ('(fluid(air)solid(plate))', '(solid(plate)fluid(air))'):
                model = 'cht_two_layer'
        elif not issues and (box := _channel(block, u, p)):
            model, values = 'channel', box
        elif not block and safe_case_file(case, '.prepfoam_configuration.json').is_file():
            config = _saved_configuration(case)
            if config and config.editor_origin == 'backward_step_v1' and config.backward_step:
                model = 'backward_step'
            elif config and not cad_revision and not any(safe_case_file(case, path).exists() for path in
                    ('system/blockMeshDict', 'system/controlDict', '0/U', '0/p', 'constant/polyMesh/boundary')):
                channel_config = _configured_channel(config)
                if channel_config:
                    model = 'channel'
                    from core.channel_teaching import matches_plan
                    if not template and matches_plan(config):
                        template = 'channel-teaching'
    facts, regional_patches = _tutorial_evidence(case, model, cad_revision, read, u, p, step_height)
    for key, value, selector in channel_config:
        facts.append({'field': key, 'value': value, 'source': '.prepfoam_configuration.json',
                      'selector': selector, 'basis': 'configuration'})
    values.update((row['field'], row['value']) for row in facts)
    patches += regional_patches
    return {'initial': Design(model=model, values=values).model_dump(), 'solver': app,
            'cad_revision': cad_revision, 'axis': axis, 'template': template, 'facts': facts,
            'patches': patches[:40], 'partial': partial or len(patches) > 40}


def studies(case):
    from core import parameter_studies as ps
    result = []
    try:
        for entry in ps.catalog(case)['studies'][:8]:
            doc = ps.read(case, entry['instance_id'])
            definition = doc['definition']
            result.append({**entry, 'revision':doc['document_revision'],
                           'points':definition['points'], 'parameters':definition['parameters'],
                           'metrics':definition['metrics']})
    except (HTTPException, ValueError):
        return {'available': False, 'items': result}
    return {'available': True, 'items': result}


def _heater_bounds(case):
    from core.blockmesh_import import parse_blockmesh_text
    from core.tutorial_projects import TUTORIAL_ROOT, format_generated_foam

    # Match both installed and compact forms, never infer patch ownership from an STL.
    try:
        raw = (TUTORIAL_ROOT / 'electronics-cooling-ventola/case/system/blockMeshDict').read_bytes()
        if hashlib.sha256(raw).hexdigest() != '9e6dc9cfe750a122ded590c866b7cb186da2cece02d62ebb4d4ec22953ac3110':
            return
        text = raw.decode()
        source = safe_case_file(case, 'system/blockMeshDict')
        if source.stat().st_size > 120000 or source.read_bytes() not in (raw, format_generated_foam(text).encode()):
            return
    except (OSError, HTTPException):
        return
    summary = parse_blockmesh_text(text)
    def footprint(name):
        patch = next(p for p in summary['patches'] if p['name'] == name)
        pts = [summary['vertices'][i] for face in patch['source_faces'] for i in face]
        return {'min': list(map(min, zip(*pts))), 'max': list(map(max, zip(*pts))),
                'source': 'system/blockMeshDict', 'name': name, 'faces': len(patch['source_faces'])}

    return {**footprint('heat_source'), 'ports': [footprint('inlet'), footprint('outlet')]}


def _ventola_surface(case):
    name = 'constant/triSurface/VentolaHeatSink.stl'
    if case.parent == DEFAULT_CASES_ROOT:
        try:
            stl = safe_case_file(case, name)
            if stl.is_file() and stl.stat().st_size == 2067884 and hashlib.sha256(stl.read_bytes()).hexdigest() == (
                    '27dd2c5bcf2833e8907034428c73805932da7aaf23e3431e7dcd6c18c9fc3c56'):
                return '/api/results/static/' + quote(case.name, safe='') + '/' + name
        except (OSError, HTTPException):
            return None


def context(case, change_id=''):
    from core.simulation_plan_changes import observe
    with case_access.case_lock(case):
        saved = read_plan(case)
        revision = case_access.revision(case)
        observed = evidence(case)
        if observed['initial']['model'] == 'backward_step':
            config = _saved_configuration(case)
            if config and config.editor_origin == 'backward_step_v1' and config.backward_step:
                observed['step_cells'] = list(config.backward_step.cells)
        if observed['template'] == 'car-aero-tutorial':
            from core.plan_cad import program
            observed['car_preview'] = bool(program())
        if observed['template'] == 'electronics-cooling-ventola':
            if not observed.get('cad_revision'):
                observed['ventola_surface_url'] = _ventola_surface(case)
                if observed['ventola_surface_url']:
                    heater = _heater_bounds(case)
                    if heater:
                        from core.ventola_mesh import locate_planes
                        observed['ventola_planes'] = locate_planes(case, heater)
                    observed['ventola_heater'] = heater
            pressure, issues = literal_dictionary(case, '0/air/p_rgh')
            key = ('boundaryField','outlet')
            if not issues and pressure.get((*key, 'type')) == 'fixedValue':
                observed['outlet_pressure'] = pressure.get((*key, 'value'), '')
            observed['guided_goals'] = ['aluminium · max(T)', 'aluminium/heat_source · max(T)']
        return {'case_path': str(case), 'case_revision': revision, 'plan': saved,
                'catalog': CATALOG, 'observed': observed, 'studies': studies(case),
                'shared': shared(case, saved['revision'], revision), 'review': observe(case, change_id),
                'capabilities': {'proposal_sections': ['design', 'external_flow'], 'save': 'review_in_browser',
                                 'guided_project': True,
                                 'native_write': False, 'execution': False, 'verified_results': False}}
