"""Strict literal reverse mapping for managed rectangular and SST step v2206 adapters."""
from __future__ import annotations

import difflib
import hashlib
import json
import re
from decimal import Decimal, InvalidOperation

from core import case_preparation as preparation
from core.case_configuration import encode, read_config, safe_path
from openfoam_dict import dictionary_evidence


def _tokens(value):
    result = []
    for token in re.findall(r'\(|\)|\[|\]|[^\s()\[\]]+', value):
        try:
            result.append(('number', Decimal(token).normalize()))
        except InvalidOperation:
            result.append(('literal', token))
    return tuple(result)


def _entries(text):
    evidence = dictionary_evidence(text)
    if evidence['unresolved']:
        raise ValueError('Includes, macros, duplicate keys or malformed dictionaries cannot enter the manual form.')
    return ({'/'.join(row['path']): row['value'] for row in evidence['entries']},
            {'/'.join(row['path']) for row in evidence['blocks']})


def _number(value):
    match = re.fullmatch(r'(?:uniform\s+)?([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?)', value)
    if not match:
        raise ValueError('Expected a literal scalar for a supported field.')
    return float(match.group(1))


def _vector(value):
    match = re.fullmatch(r'(?:uniform\s+)?\(\s*([^()]*)\s*\)', value)
    if not match:
        raise ValueError('Expected a literal three-component vector.')
    parts = match.group(1).split()
    if len(parts) != 3:
        raise ValueError('Expected a three-component vector.')
    return [_number(part) for part in parts]


def _time_table(value):
    numbers = r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?'
    sample = re.compile(rf'\(\s*({numbers})\s+\(\s*({numbers})\s+({numbers})\s+({numbers})\s*\)\s*\)')
    match = re.fullmatch(r'table\s*\((.*)\)', value, re.S)
    if not match:
        raise ValueError('Only an explicit v2206 uniformValue table can enter the manual form.')
    body = match.group(1).strip()
    rows = list(sample.finditer(body))
    if not rows or re.sub(sample, '', body).strip():
        raise ValueError('Unsupported inlet time table syntax.')
    if any(float(row[3]) != 0 or float(row[4]) != 0 for row in rows):
        raise ValueError('Only a +X inlet vector is supported.')
    return [[float(row[1]), float(row[2])] for row in rows]


def _point_field(content):
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    if len(lines) < 4 or not lines[0].isdigit() or lines[1] != '(' or lines[-1] != ')' or int(lines[0]) != len(lines)-3:
        raise ValueError('Only a bounded native point vector list is supported.')
    return [_vector(line) for line in lines[2:-1]]


def _adopt_inlet(updated, current, changes):
    inlet = updated.inlet_function
    if not inlet:
        return
    prefix = f'boundaryField/{inlet.patch}/'
    if inlet.temporal_profile == 'constant':
        speed = _vector(_literal(current['0/U'][0], prefix + 'value'))
        if speed[1:] != [0, 0]:
            raise ValueError('Only +X inlet vectors can be adopted.')
        schedule = [[0, speed[0]]]
    elif inlet.spatial_profile == 'uniform':
        schedule = _time_table(_literal(current['0/U'][0], prefix + 'uniformValue'))
    else:
        from core.case_preparation import inlet_sample_points
        points = inlet_sample_points(updated)
        root = f'constant/boundaryData/{inlet.patch}'
        actual_points = _point_field(current[root + '/points'][2])
        if len(actual_points) != len(points) or any(any(abs(a-b) > 1e-11 for a, b in zip(row, target))
                                                     for row, target in zip(actual_points, points)):
            raise ValueError('Mapped inlet points no longer match the saved face centres.')
        schedule = []
        for t, _ in inlet.time_values_s_mps:
            field = current[f'{root}/{format(t, ".15g")}/U'][2]
            rows = _point_field(field)
            if len(rows) != len(points) or any(row[1:] != [0, 0] for row in rows):
                raise ValueError('Mapped inlet values are not +X vectors at all face centres.')
            eta = (points[0][1] - inlet.origin_y_m) / inlet.height_m
            speed = float(format(rows[0][0] / (6 * eta * (1-eta)), '.12g'))
            schedule.append([t, speed])
    if schedule != [list(row) for row in inlet.time_values_s_mps]:
        updated.inlet_function = inlet.model_copy(update={'time_values_s_mps': [tuple(row) for row in schedule], 'source': 'native'})
        changes.append({'name': 'inlet_function.time_values_s_mps', 'field': '0/U:boundaryField/' + inlet.patch,
                        'before': [list(row) for row in inlet.time_values_s_mps], 'after': schedule})
    change = _set_parameter(next(row.parameters for row in updated.boundaries if row.name == inlet.patch),
                            'velocity', [schedule[-1][1], 0, 0], '0/U:boundaryField/' + inlet.patch)
    if change:
        changes.append({'name': inlet.patch + '.velocity', **change})


def _set_parameter(parameters, name, value, location):
    old = parameters[name]
    if old.value == value:
        return None
    parameters[name] = old.model_copy(update={'value': value, 'status': 'user',
        'source': f'Adopted from native input {location}', 'page': None,
        'note': 'Native file value adopted after hash-bound review.'})
    return {'field': location, 'before': old.value, 'after': value}


def _literal(entries, path):
    if path not in entries:
        raise ValueError(f'Missing supported entry: {path}')
    return entries[path]


def _extract_values(config, current):
    updated = config.model_copy(deep=True)
    changes = []

    def adopt(parameters, name, file, path, parser):
        value = parser(_literal(current[file][0], path))
        change = _set_parameter(parameters, name, value, f'{file}:{path}')
        if change:
            changes.append({'name': name, **change})

    adopt(updated.parameters, 'end_time', 'system/controlDict', 'endTime', _number)
    adopt(updated.parameters, 'delta_t', 'system/controlDict', 'deltaT', _number)
    if updated.field_output and updated.field_output.enabled:
        steps = _number(_literal(current['system/controlDict'][0], 'writeInterval'))
        if not steps.is_integer() or steps <= 0:
            raise ValueError('Volume field-output interval must be a positive integer time-step count.')
        if steps != updated.field_output.interval_steps:
            changes.append({'name': 'field_output.interval_steps', 'field': 'system/controlDict:writeInterval',
                            'before': updated.field_output.interval_steps, 'after': int(steps)})
            updated.field_output = updated.field_output.model_copy(update={'interval_steps': int(steps)})
    else:
        adopt(updated.parameters, 'write_interval', 'system/controlDict', 'writeInterval', _number)
    adopt(updated.parameters, 'initial_velocity', '0/U', 'internalField', _vector)
    adopt(updated.parameters, 'initial_pressure', '0/p', 'internalField', _number)
    thermal = config.solver_profile == 'buoyantPimpleFoam-v2206'
    if thermal:
        for name, file, path, parser in (
            ('initial_temperature', '0/T', 'internalField', _number),
            ('gravity', 'constant/g', 'value', _vector),
            ('reference_height', 'constant/hRef', 'value', _number),
            ('molecular_weight', 'constant/thermophysicalProperties', 'mixture/specie/molWeight', _number),
            ('specific_heat_cp', 'constant/thermophysicalProperties', 'mixture/thermodynamics/Cp', _number),
            ('formation_enthalpy', 'constant/thermophysicalProperties', 'mixture/thermodynamics/Hf', _number),
            ('dynamic_viscosity', 'constant/thermophysicalProperties', 'mixture/transport/mu', _number),
            ('prandtl_number', 'constant/thermophysicalProperties', 'mixture/transport/Pr', _number),
        ):
            adopt(updated.parameters, name, file, path, parser)
        if 'reference_cell' in updated.parameters:
            adopt(updated.parameters, 'reference_cell', 'system/fvSolution', 'PIMPLE/pRefCell', lambda v: int(_number(v)))
            adopt(updated.parameters, 'reference_pressure', 'system/fvSolution', 'PIMPLE/pRefValue', _number)
    else:
        nu = _literal(current['constant/transportProperties'][0], 'nu')
        match = re.fullmatch(r'\[\s*0 2 -1 0 0 0 0\s*\]\s*(.*)', nu)
        if not match:
            raise ValueError('Unsupported kinematic viscosity dimensions.')
        change = _set_parameter(updated.parameters, 'kinematic_viscosity', _number(match.group(1)),
                                'constant/transportProperties:nu')
        if change:
            changes.append({'name': 'kinematic_viscosity', **change})

    for row in updated.boundaries:
        name = row.name
        role = row.parameters['role'].value
        if role == 'inlet':
            if not updated.inlet_function or updated.inlet_function.patch != name:
                adopt(row.parameters, 'velocity', '0/U', f'boundaryField/{name}/value', _vector)
            if thermal:
                adopt(row.parameters, 'temperature', '0/T', f'boundaryField/{name}/value', _number)
        elif role == 'outlet':
            file, path = ('0/p_rgh', f'boundaryField/{name}/p') if thermal else ('0/p', f'boundaryField/{name}/value')
            adopt(row.parameters, 'pressure', file, path, _number)
            if thermal:
                adopt(row.parameters, 'backflow_temperature', '0/T', f'boundaryField/{name}/inletValue', _number)
        elif role == 'wall' and thermal and row.parameters['thermal_condition'].value == 'fixed_temperature':
            adopt(row.parameters, 'temperature', '0/T', f'boundaryField/{name}/value', _number)

    _adopt_inlet(updated, current, changes)
    from core.blockmesh_import import parse_blockmesh_summary
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory(prefix='ofw-native-read-') as temp:
        path = Path(temp) / 'blockMeshDict'
        path.write_text(current['system/blockMeshDict'][2])
        mesh = parse_blockmesh_summary(path)
    if mesh['scale'] != 1 or len(mesh['vertices']) != 8 or len(mesh['blocks']) != 1:
        raise ValueError('Only a single unscaled rectangular block is supported.')
    vertices = mesh['vertices']
    low = vertices[0]
    high = vertices[6]
    if low != [0.0, 0.0, 0.0]:
        raise ValueError('The simple form only represents domains starting at the origin.')
    cells = mesh['blocks'][0]['cell_counts']
    for key, value in (('domain_min_m', low), ('domain_max_m', high)):
        before = list(getattr(updated.geometry, key))
        if before != value:
            setattr(updated.geometry, key, tuple(value))
            changes.append({'name': key, 'field': 'system/blockMeshDict:vertices', 'before': before, 'after': value})
    change = _set_parameter(updated.parameters, 'mesh_cells', cells, 'system/blockMeshDict:blocks')
    if change:
        changes.append({'name': 'mesh_cells', **change})
    return updated, changes


def plan(case):
    from core.plugin_workspace import fail
    config = read_config(case)
    if not config or not (config.backward_step or (config.editor_origin == 'manual_box_v1' and config.solver_profile in ('pimpleFoam-v2206', 'buoyantPimpleFoam-v2206'))):
        fail(422, 'native_adoption_unsupported', 'Only managed rectangular laminar or backward-step SST v2206 profiles support literal native value adoption.')
    try:
        assessment = preparation.assess(config)
        if not assessment['can_generate']:
            raise ValueError('The saved manual configuration is not supported by its native adapter.')
        adapter = preparation.ADAPTERS[assessment['selected_profile']['adapter']]
        expected = adapter.files(config)
        mapped = f'constant/boundaryData/{config.inlet_function.patch}' if config.inlet_function and config.inlet_function.spatial_profile == 'parabolic_y' else None
        if mapped:
            root = safe_path(case, mapped)
            actual = {path.relative_to(case).as_posix() for path in root.rglob('*') if path.is_file()}
            if actual != {name for name in expected if name.startswith(mapped + '/')}:
                raise ValueError('Mapped inlet files differ from the managed time table; keep them in the native editor.')
        current = {}
        hashes = {}
        for name in sorted(expected):
            path = safe_path(case, name)
            if not path.is_file() or path.stat().st_size > 1_000_000:
                raise ValueError(f'Missing or oversized native file: {name}')
            content = path.read_text()
            current[name] = (None, None, content) if name.startswith('constant/boundaryData/') else (*_entries(content), content)
            hashes[name] = hashlib.sha256(content.encode()).hexdigest()
        candidate, changes = _extract_step_values(config, current) if config.backward_step else _extract_values(config, current)
        candidate = type(config).model_validate(candidate.model_dump(mode='json'))
        candidate_assessment = preparation.assess(candidate)
        if not candidate_assessment['can_generate']:
            raise ValueError('Adopted values fail the selected adapter requirements.')
        regenerated = adapter.files(candidate)
        if set(regenerated) != set(current):
            raise ValueError('Inlet file structure changed; native adoption cannot remove or add files.')
        for name, content in regenerated.items():
            if name.startswith('constant/boundaryData/'):
                actual_rows = _point_field(current[name][2])
                expected_rows = _point_field(content)
                if len(actual_rows) != len(expected_rows) or any(any(abs(a-b) > 1e-10 for a, b in zip(row, expected))
                                                                  for row, expected in zip(actual_rows, expected_rows)):
                    raise ValueError(f'Unsupported mapped inlet values in {name}.')
                continue
            actual_entries, actual_blocks, _ = current[name]
            expected_entries, expected_blocks = _entries(content)
            if actual_blocks != expected_blocks or set(actual_entries) != set(expected_entries):
                raise ValueError(f'Unknown, missing or incompatible dictionary entries in {name}.')
            if any(_tokens(actual_entries[path]) != _tokens(value) for path, value in expected_entries.items()):
                raise ValueError(f'Unsupported native value or boundary type in {name}.')
        if not changes:
            return candidate, {'status': 'already_synchronized', 'fields': [], 'files': []}, hashes
        files = []
        for name in sorted(expected):
            path = safe_path(case, name)
            old = path.read_text()
            if _tokens(old) != _tokens(expected[name]):
                files.append({'name': name, 'sha256': hashes[name], 'diff': ''.join(difflib.unified_diff(
                    expected[name].splitlines(True), old.splitlines(True), fromfile='saved-settings/' + name,
                    tofile='native-file/' + name))[:16000]})
        return candidate, {'status': 'review_required', 'fields': changes, 'files': files}, hashes
    except (ValueError, KeyError, TypeError, OSError) as exc:
        fail(422, 'native_adoption_unsupported', str(exc))


def planned_writes(case, candidate, hashes):
    from core.case_configuration import META_FILE, CONFIG_FILE, plan_configuration
    from core.plugin_workspace import fail
    for name, digest in hashes.items():
        path = safe_path(case, name)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            fail(409, 'native_adoption_stale', 'A native input changed after the review. Preview current files again.', name=name)
    files = plan_configuration(case, candidate)
    files = {key: value for key, value in files.items() if key in (CONFIG_FILE, META_FILE)}
    old_receipt = safe_path(case, preparation.RECEIPT)
    if not old_receipt.is_file():
        fail(409, 'preparation_required', 'No managed native preparation receipt exists for this Case.')
    receipt = json.loads(old_receipt.read_text())
    if set(receipt.get('native_files', {})) != set(hashes):
        fail(409, 'preparation_mismatch', 'Native file ownership differs from the active adapter.')
    receipt['configuration_fingerprint'] = preparation.fingerprint(candidate)
    receipt['native_files'] = hashes
    receipt['validation'] = preparation.validate_native({name: safe_path(case, name).read_text() for name in hashes}, candidate.solver_profile)
    if receipt['validation']['status'] != 'passed':
        fail(422, 'native_dictionary_validation_failed', 'Edited native files failed syntax validation; no settings were changed.')
    files[preparation.RECEIPT] = encode(receipt)
    return files


def _extract_step_values(config, current):
    updated = config.model_copy(deep=True)
    changes = []
    def scalar_x(v):
        vector = _vector(v)
        if vector[1:] != [0, 0]:
            raise ValueError('Step inlet and initial velocity must remain along +X.')
        return vector[0]
    def integer(v):
        n = _number(v)
        if not n.is_integer():
            raise ValueError('Steady solver controls require integer iteration counts.')
        return int(n)
    maps = [
        ('inlet_velocity','0/U','boundaryField/inlet/value',scalar_x),
        ('initial_velocity','0/U','internalField',scalar_x),
        ('initial_pressure','0/p','internalField',_number),
        ('outlet_pressure','0/p','boundaryField/outlet/value',_number),
        ('inlet_k','0/k','boundaryField/inlet/value',_number),
        ('inlet_omega','0/omega','boundaryField/inlet/value',_number),
        ('initial_k','0/k','internalField',_number),
        ('initial_omega','0/omega','internalField',_number),
        ('max_iterations','system/controlDict','endTime',integer),
        ('write_interval','system/controlDict','writeInterval',integer),
        ('residual_tolerance','system/fvSolution','SIMPLE/residualControl/p',_number),
        ('velocity_relaxation','system/fvSolution','relaxationFactors/equations/U',_number),
        ('turbulence_relaxation','system/fvSolution','relaxationFactors/equations/k',_number),
    ]
    for name,file,key,parser in maps:
        change = _set_parameter(updated.parameters,name,parser(_literal(current[file][0],key)),file+':'+key)
        if change:
            changes.append({'name':name,**change})
    nu = _literal(current['constant/transportProperties'][0],'nu')
    match = re.fullmatch(r'\[\s*0 2 -1 0 0 0 0\s*\]\s*(.*)',nu)
    if not match:
        raise ValueError('Unsupported kinematic viscosity dimensions.')
    change = _set_parameter(updated.parameters,'kinematic_viscosity',_number(match[1]),'constant/transportProperties:nu')
    if change:
        changes.append({'name':'kinematic_viscosity',**change})
    return updated, changes
