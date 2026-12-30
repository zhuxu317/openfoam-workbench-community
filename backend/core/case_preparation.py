"""Evidence-scoped preparation assessment and deterministic native input plans.

No template execution, model call, mesh or solver is invoked here. The native
parser is used only on compiler-owned files in an isolated temporary directory.
"""
from __future__ import annotations

import hashlib
import difflib
import json
import math
import os
import re
from pathlib import Path
import subprocess
import tempfile
import time
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Callable

from core import harness_context as harness
from core.harness_schema import PreparationProfiles
from core.solvers import get_solver
from openfoam_dict import format_generated_foam

if TYPE_CHECKING:
    from core.case_configuration import Configuration

RECEIPT = '.prepfoam/preparation.json'
PROFILE_DATA = 'common/preparation_profiles.json'
SIDES = {
    'xmin': (0, 4, 7, 3), 'xmax': (1, 2, 6, 5),
    'ymin': (0, 1, 5, 4), 'ymax': (3, 7, 6, 2),
    'zmin': (0, 3, 2, 1), 'zmax': (4, 5, 6, 7),
}


@dataclass(frozen=True)
class NativeAdapter:
    inputs: Callable[[Configuration], tuple[dict, list[dict]]]
    files: Callable[[Configuration], dict[str, str]]


def profile_data():
    path = harness.HARNESS_ROOT / PROFILE_DATA
    if path.is_symlink() or path.parent.is_symlink() or path.stat().st_size > 128 * 1024:
        raise ValueError('Preparation profiles must be bounded regular Harness data')
    return PreparationProfiles.model_validate_json(path.read_bytes())


def value(parameters, name):
    parameter = parameters.get(name)
    return parameter.value if parameter and parameter.status != 'unknown' else None


def fingerprint(configuration):
    return harness.definition_hash(configuration.model_dump(mode='json'))


def runtime_evidence(profile):
    """Observe configured installation only; file presence does not prove loadability."""
    preset = get_solver(profile.profile_id)
    missing = []
    if not preset or preset.key != profile.profile_id or preset.application != profile.application:
        return {'status': 'unavailable', 'reasons': ['profile_binding_missing'], 'identity': None}
    root = Path(preset.bashrc).parent.parent
    api_file = root / 'META-INFO/api-info'
    entries = dict(line.split('=', 1) for line in api_file.read_text().splitlines()
                   if '=' in line) if api_file.is_file() else {}
    version = 'v' + entries['api'].strip() if entries.get('api') else None
    if version != profile.version:
        missing.append('installed_release_mismatch')
    if not Path(preset.bashrc).is_file():
        missing.append('bashrc_missing')
    platforms = sorted(p for p in (root / 'platforms').glob('*Opt') if p.is_dir())
    if profile.distribution == 'fm-firefoam':
        executable = root.parent / 'FireFOAM-v2306/build/bin' / profile.application
        builds = [p for p in platforms if (p / 'bin/foamDictionary').is_file()]
    else:
        builds = [p for p in platforms if (p / 'bin' / profile.application).is_file()]
        executable = builds[0] / 'bin' / profile.application if len(builds) == 1 else None
    if len(builds) != 1:
        missing.append('build_missing_or_ambiguous')
    if executable is None or not executable.is_file() or not os.access(executable, os.X_OK):
        missing.append('solver_executable_missing')
    library_status = {name: len(builds) == 1 and (builds[0] / 'lib' / name).is_file()
                      for name in profile.required_libraries}
    if not all(library_status.values()):
        missing.append('required_library_missing')
    return {'status': 'unavailable' if missing else 'installation_observed', 'reasons': missing,
            'identity': {'distribution': profile.distribution, 'version': version},
            'libraries': library_status, 'application': profile.application,
            'binary_sha256': _hash_file(executable) if executable and executable.is_file() else None,
            'loadability': 'not_checked', 'runtime_validation': 'not_run'}


def generator_hash():
    paths = [Path(__file__), Path(__file__).parents[1] / 'openfoam_dict.py', Path(__file__).with_name('rans_step.py'), Path(__file__).with_name('cht_plate.py'),
             harness.HARNESS_ROOT / 'common/backward_step_reference.json']
    return hashlib.sha256(''.join(_hash_file(p) for p in paths).encode()).hexdigest()


def _hash_file(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def _valid_answer(question, parameter):
    answer = None if not parameter or parameter.status == 'unknown' else parameter.value
    if answer is None:
        return 'missing_input'
    kind = question.value_type
    valid = ((kind == 'boolean' and isinstance(answer, bool))
             or (kind == 'text' and isinstance(answer, str) and bool(answer.strip()))
             or (kind == 'choice' and answer in question.choices)
             or (kind == 'string_list' and isinstance(answer, list) and bool(answer)
                 and all(isinstance(v, str) and v.strip() for v in answer))
             or (kind == 'positive_number' and type(answer) in (int, float) and answer > 0))
    if not valid:
        return 'invalid_input'
    if question.unit and parameter.unit != question.unit:
        return 'unit_mismatch'
    return None


def assess(configuration, *, index=None):
    data = profile_data()
    questions, findings = [], []
    for question in data.questions:
        reason = _valid_answer(question, configuration.intent.get(question.field))
        if reason:
            row = {**question.model_dump(mode='json'), 'reason': reason,
                   'observed': value(configuration.intent, question.field)}
            questions.append(row)
            if question.required or reason != 'missing_input':
                findings.append({'code': reason, 'field': 'intent.' + question.field,
                                 'severity': 'error', 'question': question.question})
    active = {q.field for q in data.questions if q.value_type == 'boolean'
              and value(configuration.intent, q.field) is True}
    candidates = []
    for profile in data.profiles:
        mismatches = [{'field': k, 'observed': value(configuration.intent, k), 'required': v}
                      for k, v in profile.matches.items() if value(configuration.intent, k) is not None
                      and harness.definition_hash(value(configuration.intent, k)) != harness.definition_hash(v)]
        unsupported = sorted(active - set(profile.allowed_physics))
        environment = runtime_evidence(profile)
        reasons = ([{'code': 'physics_mismatch', 'differences': mismatches}] if mismatches else [])
        if unsupported:
            reasons.append({'code': 'unsupported_model_combination', 'physics': unsupported})
        if environment['status'] == 'unavailable':
            reasons.append({'code': 'installation_unavailable', 'details': environment['reasons']})
        implemented = profile.adapter in ADAPTERS
        regions = configuration.region_model
        if (profile.adapter == cht_plate.ADAPTER and regions
                and {region.name for region in regions.regions} == {'air', 'aluminium'}):
            implemented = False
            reasons.append({'code': 'regional_mesh_review', 'next_question':
                            'Keep the native air and aluminium dictionaries. Open Mesh › Overview for the Ventola mesh-only review. Solver preparation is separate.'})
        elif not implemented:
            reasons.append({'code': 'generator_not_implemented', 'adapter': profile.adapter})
        candidates.append({**profile.model_dump(mode='json'), 'environment': environment,
                           **({'adapter': None} if any(r['code'] == 'regional_mesh_review' for r in reasons) else {}),
                           'implemented': implemented, 'compatible': not reasons,
                           'reasons': reasons, 'selected': configuration.solver_profile == profile.profile_id})
    selected = next((c for c in candidates if c['selected']), None)
    if configuration.solver_profile and selected is None:
        findings.append({'code': 'unsupported_profile', 'field': 'solver_profile', 'severity': 'error'})
    elif selected:
        findings.extend({**reason, 'field': 'solver_profile', 'severity': 'error'} for reason in selected['reasons'])
    else:
        questions.append({'field': 'solver_profile', 'question': 'Select a supported profile after reviewing its limitations.',
                          'reason': 'selection_required', 'required': True})
        findings.append({'code': 'selection_required', 'field': 'solver_profile', 'severity': 'error'})

    physics = {q.field: value(configuration.intent, q.field) for q in data.questions if q.value_type == 'boolean'}
    physics['incompressible'] = (value(configuration.intent, 'density_assumption') == 'constant'
                                 if value(configuration.intent, 'density_assumption') is not None else None)
    configuration_data = configuration.model_dump(mode='json')
    context = {'intent': configuration_data['intent'], 'physics': physics,
               'parameters': configuration_data['parameters'],
               'profile': {'id': configuration.solver_profile,
                           'identity': selected['environment']['identity'] if selected else None}}
    packs, diagnostics = harness.configuration_harness_inventory()
    rules = harness.compose_configuration_rules(packs, context)
    findings.extend(rules['findings'])
    findings.extend({**r, 'severity': 'error'} for r in rules['conflicts'] + diagnostics)
    inputs = None
    if selected and selected['implemented']:
        inputs, adapter_findings = ADAPTERS[selected['adapter']].inputs(configuration)
        findings.extend(adapter_findings)
    reference_evidence = {'status': 'not_indexed', 'references': [], 'diagnostics': []}
    if selected:
        from core.tutorial_evidence import select_references, installed_references
        query = dict(distribution=selected['distribution'], version=selected['version'],
                     application=selected['application'], model_selectors=tuple(selected['reference_models']),
                     boundary_types=tuple(selected['reference_boundary_types']))
        if index is None:
            reference_evidence = installed_references(**query)
        else:
            references = select_references(index, **query)
            reference_evidence = {'status': 'candidates_found' if references else 'no_matching_tutorial',
                                  'references': references, 'diagnostics': []}
    if reference_evidence['status'] in ('review_required', 'index_unavailable'):
        findings.append({'code': 'reference_evidence_needs_review', 'field': 'references', 'severity': 'warning',
                         'rationale': 'Reference sources are incomplete, changed or unavailable; they do not establish compatibility.',
                         'next_question': 'Review or refresh tutorial evidence. Generated files use explicit Case inputs, not tutorial values.'})
    return {'schema_version': 1, 'configuration_fingerprint': fingerprint(configuration),
            'profile_rules': {'version': data.version, 'definition_hash': harness.definition_hash(data.model_dump(mode='json'))},
            'questions': questions, 'findings': findings, 'selected_profile': selected,
            'candidates': [c for c in sorted(candidates, key=lambda c: (not c['selected'], not c['compatible'], c['profile_id']))
                           if c['selected'] or not any(r['code'] == 'physics_mismatch' for r in c['reasons'])][:2],
            'rules': rules, 'references': reference_evidence['references'],
            'reference_status': reference_evidence['status'], 'reference_evidence': reference_evidence,
            'can_generate': bool(selected and selected['compatible'] and inputs and
                                 not any(f['severity'] == 'error' for f in findings)),
            'qualification': 'not_prepared', 'runtime_validation': 'not_run'}


def pimple_inputs(config):
    return box_inputs(config, thermal=False)


def buoyant_inputs(config):
    return box_inputs(config, thermal=True)


def box_inputs(config, *, thermal):
    findings, result = [], {}

    def required(parameters, name, unit, predicate, field=None):
        val = value(parameters, name)
        parameter = parameters.get(name)
        code = 'missing_input' if val is None else 'unit_mismatch' if unit and parameter.unit != unit else None
        if code is None and not predicate(val):
            code = 'invalid_input'
        if code:
            findings.append({'code': code, 'field': field or 'parameters.' + name, 'severity': 'error',
                             'required_unit': unit, 'observed': val})
        return val

    number = lambda v: type(v) in (int, float) and math.isfinite(v)
    positive = lambda v: number(v) and v > 0
    vector = lambda v: isinstance(v, list) and len(v) == 3 and all(number(x) for x in v)
    required_inputs = [
        ('initial_velocity', 'm/s', vector),
        ('initial_pressure', 'Pa' if thermal else 'm2/s2', positive if thermal else number), ('end_time', 's', positive),
        ('delta_t', 's', positive), ('write_interval', 's', positive),
        ('turbulence_model', None, lambda v: v == 'laminar'),
        ('mesh_cells', '1', lambda v: isinstance(v, list) and len(v) == 3 and
         all(type(n) is int and 1 <= n <= 200 for n in v) and math.prod(v) <= 200000),
    ]
    if thermal:
        required_inputs.extend([
            ('initial_temperature', 'K', positive), ('gravity', 'm/s2', lambda v: vector(v) and any(v)),
            ('reference_height', 'm', number), ('molecular_weight', 'kg/kmol', positive),
            ('specific_heat_cp', 'J/(kg K)', positive), ('formation_enthalpy', 'J/kg', number),
            ('dynamic_viscosity', 'Pa s', positive), ('prandtl_number', '1', positive),
            ('radiation_model', None, lambda v: v == 'none'),
            ('thermodynamic_model', None, lambda v: v == 'perfect_gas_constant_cp'),
        ])
    else:
        required_inputs.append(('kinematic_viscosity', 'm2/s', positive))
    for name, unit, predicate in required_inputs:
        result[name] = required(config.parameters, name, unit, predicate)
    if thermal and positive(result['molecular_weight']) and positive(result['specific_heat_cp']):
        if result['specific_heat_cp'] <= 8314.46261815324 / result['molecular_weight']:
            findings.append({'code': 'nonpositive_ideal_gas_cv', 'field': 'parameters.specific_heat_cp', 'severity': 'error'})
    if not config.geometry:
        findings.append({'code': 'missing_geometry', 'field': 'geometry', 'severity': 'error'})
    elif any(b.purpose != 'visual' for b in config.geometry.boxes):
        findings.append({'code': 'obstacle_meshing_not_supported', 'field': 'geometry.boxes', 'severity': 'error'})
    for collection in ('materials', 'ignitors', 'sprinklers', 'monitors', 'surface_film'):
        if getattr(config, collection):
            findings.append({'code': 'component_not_supported_by_adapter', 'field': collection, 'severity': 'error'})
    for name in ('delta_t', 'write_interval'):
        if result[name] is not None and positive(result[name]):
            if result['end_time'] is not None and positive(result['end_time']) and result[name] > result['end_time']:
                findings.append({'code': 'time_interval_exceeds_horizon', 'field': 'parameters.' + name, 'severity': 'error'})
    boundaries = []
    for item in config.boundaries:
        prefix = f'boundaries.{item.name}.parameters.'
        role = required(item.parameters, 'role', None, lambda v: v in ('inlet', 'outlet', 'wall', 'symmetry', 'empty'), prefix + 'role')
        row = {'name': item.name, 'side': item.target, 'role': role}
        if role == 'inlet':
            row['velocity'] = required(item.parameters, 'velocity', 'm/s', vector, prefix + 'velocity')
        if role == 'outlet':
            row['pressure'] = required(item.parameters, 'pressure', 'Pa' if thermal else 'm2/s2',
                                       positive if thermal else number, prefix + 'pressure')
        if thermal:
            if role in ('inlet', 'outlet'):
                name = 'temperature' if role == 'inlet' else 'backflow_temperature'
                row[name] = required(item.parameters, name, 'K', positive, prefix + name)
            if role == 'wall':
                row['thermal_condition'] = required(item.parameters, 'thermal_condition', None,
                    lambda v: v in ('fixed_temperature', 'adiabatic'), prefix + 'thermal_condition')
                if row['thermal_condition'] == 'fixed_temperature':
                    row['temperature'] = required(item.parameters, 'temperature', 'K', positive, prefix + 'temperature')
        boundaries.append(row)
    if len(boundaries) != 6 or {b['side'] for b in boundaries} != set(SIDES):
        findings.append({'code': 'boundary_coverage', 'field': 'boundaries', 'severity': 'error',
                         'required_targets': sorted(SIDES)})
    if not any(b['role'] == 'outlet' for b in boundaries):
        if thermal:
            result['reference_pressure'] = required(config.parameters, 'reference_pressure', 'Pa', positive)
            result['reference_cell'] = required(config.parameters, 'reference_cell', '1', lambda v: type(v) is int and v >= 0)
            cells = result['mesh_cells']
            if (isinstance(cells, list) and len(cells) == 3 and all(type(v) is int and v > 0 for v in cells)
                    and type(result['reference_cell']) is int and result['reference_cell'] >= math.prod(cells)):
                findings.append({'code': 'pressure_reference_cell_outside_mesh', 'field': 'parameters.reference_cell', 'severity': 'error'})
            if any(b['role'] == 'inlet' for b in boundaries):
                findings.append({'code': 'inlet_without_outlet_not_supported', 'field': 'boundaries', 'severity': 'error'})
        else:
            findings.append({'code': 'pressure_reference_required', 'field': 'boundaries', 'severity': 'error'})
    empty = {b['side'] for b in boundaries if b['role'] == 'empty'}
    if empty and (empty != {'zmin', 'zmax'} or not isinstance(result['mesh_cells'], list)
                  or len(result['mesh_cells']) != 3 or result['mesh_cells'][2] != 1):
        findings.append({'code': 'empty_requires_paired_single_layer_z', 'field': 'boundaries', 'severity': 'error'})
    result['boundaries'] = boundaries
    return result, findings


def foam_file(name, content, kind='dictionary'):
    return format_generated_foam(f'FoamFile\n{{\n    version 2.0;\n    format ascii;\n    class {kind};\n    object {Path(name).name};\n}}\n\n{content}\n')


def foam_vector(values):
    return '(' + ' '.join(format(x, '.15g') for x in values) + ')'


def inlet_sample_points(config):
    inlet = config.inlet_function
    lo, hi = config.geometry.domain_min_m, config.geometry.domain_max_m
    ny, nz = value(config.parameters, 'mesh_cells')[1:]
    return [(lo[0], lo[1] + (j + 0.5) * (hi[1] - lo[1]) / ny,
             lo[2] + (k + 0.5) * (hi[2] - lo[2]) / nz)
            for k in range(nz) for j in range(ny)] if inlet else []


def inlet_boundary_data(config):
    inlet = config.inlet_function
    if not inlet or inlet.spatial_profile != 'parabolic_y':
        return {}
    points = inlet_sample_points(config)
    prefix = f'constant/boundaryData/{inlet.patch}'
    def field(rows):
        return f'{len(rows)}\n(\n' + '\n'.join(foam_vector(row) for row in rows) + '\n)\n'
    files = {prefix + '/points': field(points)}
    for time_value, mean_speed in inlet.time_values_s_mps:
        vectors = []
        for _, y, _ in points:
            eta = (y - inlet.origin_y_m) / inlet.height_m
            vectors.append((6 * mean_speed * eta * (1 - eta), 0, 0))
        files[f'{prefix}/{format(time_value, ".15g")}/U'] = field(vectors)
    return files


def box_files(config, p, application):
    cadence = config.field_output
    write_control = 'timeStep' if cadence and cadence.enabled else 'runTime'
    write_interval = cadence.interval_steps if cadence and cadence.enabled else p['write_interval']
    lo, hi = config.geometry.domain_min_m, config.geometry.domain_max_m
    vertices = [(lo[0], lo[1], lo[2]), (hi[0], lo[1], lo[2]), (hi[0], hi[1], lo[2]), (lo[0], hi[1], lo[2]),
                (lo[0], lo[1], hi[2]), (hi[0], lo[1], hi[2]), (hi[0], hi[1], hi[2]), (lo[0], hi[1], hi[2])]
    patches = []
    for boundary in sorted(p['boundaries'], key=lambda row: row['side']):
        name, role = boundary['name'], boundary['role']
        mesh_type = {'inlet': 'patch', 'outlet': 'patch', 'wall': 'wall', 'symmetry': 'symmetryPlane', 'empty': 'empty'}[role]
        patches.append(f'{name} {{ type {mesh_type}; faces ({foam_vector(SIDES[boundary["side"]])}); }}')
    return {
        'system/blockMeshDict': foam_file('blockMeshDict', 'scale 1;\nvertices\n(\n' + '\n'.join(map(foam_vector, vertices)) +
            f'\n);\nblocks (hex (0 1 2 3 4 5 6 7) {foam_vector(p["mesh_cells"])} simpleGrading (1 1 1));\n'
            + 'edges ();\nboundary\n(\n' + '\n'.join(patches) + '\n);\nmergePatchPairs ();'),
        'system/controlDict': foam_file('controlDict', f'application {application};\nstartFrom startTime;\nstartTime 0;\nstopAt endTime;\n'
            f'endTime {p["end_time"]};\ndeltaT {p["delta_t"]};\nwriteControl {write_control};\nwriteInterval {write_interval};\n'
            'purgeWrite 0;\nwriteFormat ascii;\nwritePrecision 10;\nwriteCompression off;\ntimeFormat general;\ntimePrecision 10;\n'
            'runTimeModifiable false;\nadjustTimeStep false;'),
        'constant/turbulenceProperties': foam_file('turbulenceProperties', 'simulationType laminar;'),
    }


def pimple_files(config):
    p, findings = pimple_inputs(config)
    if findings:
        raise ValueError('Adapter input requirements have not been satisfied')
    u, pressure = [], []
    for boundary in sorted(p['boundaries'], key=lambda row: row['side']):
        name, role = boundary['name'], boundary['role']
        mesh_type = 'symmetryPlane' if role == 'symmetry' else role
        inlet = config.inlet_function if role == 'inlet' and config.inlet_function and config.inlet_function.patch == name else None
        if inlet and inlet.spatial_profile == 'parabolic_y':
            u_value = 'type timeVaryingMappedFixedValue; mapMethod nearest; setAverage off; offset (0 0 0);'
        elif inlet and inlet.temporal_profile == 'table':
            samples = ' '.join(f'({format(t, ".15g")} {foam_vector((speed, 0, 0))})'
                               for t, speed in inlet.time_values_s_mps)
            u_value = f'type uniformFixedValue; uniformValue table ({samples}); value uniform {foam_vector((inlet.time_values_s_mps[0][1], 0, 0))};'
        else:
            velocity = (inlet.time_values_s_mps[0][1], 0, 0) if inlet else boundary.get('velocity')
            u_value = f'type fixedValue; value uniform {foam_vector(velocity)};' if role == 'inlet' else None
        u_value = (u_value if role == 'inlet'
                   else 'type zeroGradient;' if role == 'outlet' else 'type noSlip;' if role == 'wall' else f'type {mesh_type};')
        p_value = (f'type fixedValue; value uniform {boundary["pressure"]};' if role == 'outlet'
                   else 'type zeroGradient;' if role in ('inlet', 'wall') else f'type {mesh_type};')
        u.append(f'{name} {{ {u_value} }}'); pressure.append(f'{name} {{ {p_value} }}')
    files = {**box_files(config, p, 'pimpleFoam'),
        'constant/transportProperties': foam_file('transportProperties', f'transportModel Newtonian;\nnu [0 2 -1 0 0 0 0] {p["kinematic_viscosity"]};'),
        '0/U': foam_file('U', f'dimensions [0 1 -1 0 0 0 0];\ninternalField uniform {foam_vector(p["initial_velocity"])};\nboundaryField\n{{\n'
                         + '\n'.join(u) + '\n}', 'volVectorField'),
        '0/p': foam_file('p', f'dimensions [0 2 -2 0 0 0 0];\ninternalField uniform {p["initial_pressure"]};\nboundaryField\n{{\n'
                         + '\n'.join(pressure) + '\n}', 'volScalarField'),
        'system/fvSchemes': foam_file('fvSchemes', 'ddtSchemes { default Euler; }\ngradSchemes { default Gauss linear; }\n'
            'divSchemes { default none; div(phi,U) Gauss upwind; div((nuEff*dev2(T(grad(U))))) Gauss linear; }\n'
            'laplacianSchemes { default Gauss linear corrected; }\ninterpolationSchemes { default linear; }\n'
            'snGradSchemes { default corrected; }\nfluxRequired { default no; p; }'),
        'system/fvSolution': foam_file('fvSolution', 'solvers\n{\n'
            'p { solver GAMG; tolerance 1e-7; relTol 0.01; smoother GaussSeidel; }\n'
            'pFinal { solver GAMG; tolerance 1e-7; relTol 0; smoother GaussSeidel; }\n'
            'U { solver smoothSolver; smoother symGaussSeidel; tolerance 1e-8; relTol 0.01; }\n'
            'UFinal { solver smoothSolver; smoother symGaussSeidel; tolerance 1e-8; relTol 0; }\n}\n'
            'PIMPLE { momentumPredictor yes; nOuterCorrectors 1; nCorrectors 2; nNonOrthogonalCorrectors 0; }'),
    }
    files.update(inlet_boundary_data(config))
    return files


def buoyant_files(config):
    p, findings = buoyant_inputs(config)
    if findings:
        raise ValueError('Buoyant adapter input requirements have not been satisfied')
    fields = {'U': [], 'p': [], 'p_rgh': [], 'T': []}
    for boundary in sorted(p['boundaries'], key=lambda row: row['side']):
        name, role = boundary['name'], boundary['role']
        if role in ('symmetry', 'empty'):
            values = {key: 'type ' + ('symmetryPlane' if role == 'symmetry' else 'empty') + ';' for key in fields}
        else:
            values = {'p': f'type calculated; value uniform {p["initial_pressure"]};'}
            values['U'] = (f'type fixedValue; value uniform {foam_vector(boundary["velocity"])};' if role == 'inlet'
                           else 'type pressureInletOutletVelocity; value uniform (0 0 0);' if role == 'outlet' else 'type noSlip;')
            values['p_rgh'] = (f'type prghPressure; rho rho; p uniform {boundary["pressure"]}; value uniform {boundary["pressure"]};'
                               if role == 'outlet' else f'type fixedFluxPressure; value uniform {p["initial_pressure"]};')
            values['T'] = (f'type fixedValue; value uniform {boundary["temperature"]};' if 'temperature' in boundary
                           else f'type inletOutlet; inletValue uniform {boundary["backflow_temperature"]}; '
                                f'value uniform {boundary["backflow_temperature"]};' if role == 'outlet' else 'type zeroGradient;')
        for field, content in values.items():
            fields[field].append(f'{name} {{ {content} }}')
    files = box_files(config, p, 'buoyantPimpleFoam')
    for name, dimensions, initial, kind in (
        ('U', '0 1 -1 0 0 0 0', foam_vector(p['initial_velocity']), 'volVectorField'),
        ('p', '1 -1 -2 0 0 0 0', p['initial_pressure'], 'volScalarField'),
        ('p_rgh', '1 -1 -2 0 0 0 0', p['initial_pressure'], 'volScalarField'),
        ('T', '0 0 0 1 0 0 0', p['initial_temperature'], 'volScalarField'),
    ):
        files['0/' + name] = foam_file(name, f'dimensions [{dimensions}];\ninternalField uniform {initial};\nboundaryField\n{{\n'
                                      + '\n'.join(fields[name]) + '\n}', kind)
    files.update({
        'constant/thermophysicalProperties': foam_file('thermophysicalProperties',
            'thermoType { type heRhoThermo; mixture pureMixture; transport const; thermo hConst; '
            'equationOfState perfectGas; specie specie; energy sensibleEnthalpy; }\n'
            f'mixture {{ specie {{ molWeight {p["molecular_weight"]}; }} '
            f'thermodynamics {{ Cp {p["specific_heat_cp"]}; Hf {p["formation_enthalpy"]}; }} '
            f'transport {{ mu {p["dynamic_viscosity"]}; Pr {p["prandtl_number"]}; }} }}'),
        'constant/g': foam_file('g', f'dimensions [0 1 -2 0 0 0 0]; value {foam_vector(p["gravity"])};', 'uniformDimensionedVectorField'),
        'constant/hRef': foam_file('hRef', f'dimensions [0 1 0 0 0 0 0]; value {p["reference_height"]};', 'uniformDimensionedScalarField'),
        'constant/radiationProperties': foam_file('radiationProperties', 'radiationModel none;'),
        'system/fvSchemes': foam_file('fvSchemes', 'ddtSchemes { default Euler; }\ngradSchemes { default Gauss linear; }\n'
            'divSchemes { default none; div(phi,U) Gauss upwind; div(phi,h) Gauss upwind; div(phi,K) Gauss linear; '
            'div(((rho*nuEff)*dev2(T(grad(U))))) Gauss linear; }\n'
            'laplacianSchemes { default Gauss linear corrected; }\ninterpolationSchemes { default linear; }\n'
            'snGradSchemes { default corrected; }\nfluxRequired { default no; p_rgh; }'),
        'system/fvSolution': foam_file('fvSolution', 'solvers\n{\n'
            '"rho.*" { solver PCG; preconditioner DIC; tolerance 1e-9; relTol 0; }\n'
            'p_rgh { solver PCG; preconditioner DIC; tolerance 1e-8; relTol 0.01; }\n'
            'p_rghFinal { solver PCG; preconditioner DIC; tolerance 1e-8; relTol 0; }\n'
            '"(U|h)" { solver PBiCGStab; preconditioner DILU; tolerance 1e-8; relTol 0.01; }\n'
            '"(U|h)Final" { solver PBiCGStab; preconditioner DILU; tolerance 1e-8; relTol 0; }\n}\n'
            'PIMPLE { momentumPredictor yes; nOuterCorrectors 1; nCorrectors 2; nNonOrthogonalCorrectors 0; '
            + (f'pRefCell {p["reference_cell"]}; pRefValue {p["reference_pressure"]}; ' if 'reference_cell' in p else '') + '}'),
    })
    return files


from core.rans_step import step_inputs, step_files


from core import cht_plate

ADAPTERS = MappingProxyType({
    cht_plate.ADAPTER: NativeAdapter(cht_plate.inputs, cht_plate.files),
    'simple-sst-backward-step-v1': NativeAdapter(step_inputs, step_files),
    'pimple-laminar-box-v1': NativeAdapter(pimple_inputs, pimple_files),
    'buoyant-perfect-gas-box-v1': NativeAdapter(buoyant_inputs, buoyant_files),
})


def validate_native(files, profile_id):
    preset = get_solver(profile_id)
    if not preset:
        raise ValueError('Unknown solver profile')
    results = []
    deadline = time.monotonic() + 60
    with tempfile.TemporaryDirectory(prefix='ofw-native-inputs-') as directory:
        root = Path(directory)
        for name, content in sorted(files.items()):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        for name in sorted(files):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                results.append({'file': name, 'status': 'failed', 'reason': 'ValidationBudgetExceeded'})
                break
            if name.startswith('constant/boundaryData/'):
                content = files[name]
                lines = [line.strip() for line in content.splitlines() if line.strip()]
                expected = int(lines[0]) if lines and lines[0].isdigit() else -1
                valid = (0 < expected <= 1024 and len(lines) == expected + 3 and
                         lines[1] == '(' and lines[-1] == ')' and
                         all(re.fullmatch(r'\(\s*[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?(?:\s+[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?){2}\s*\)', line)
                             for line in lines[2:-1]))
                results.append({'file': name, 'status': 'passed' if valid else 'failed',
                                'reason': None if valid else 'InvalidBoundedVectorField'})
                continue
            try:
                # bashrc parses its positional arguments as setup overrides.
                proc = subprocess.run(['bash', '-c',
                    'unset DESTDIR; source "$1" "" >/dev/null 2>&1 || exit; cd "$2" || exit; '
                    'exec foamDictionary -disableFunctionEntries -keywords "$3"',
                    'native-validation', preset.bashrc, str(root), name],
                    cwd=root, capture_output=True, text=True, timeout=min(30, remaining))
            except (OSError, subprocess.TimeoutExpired) as exc:
                results.append({'file': name, 'status': 'failed', 'reason': type(exc).__name__})
                break
            results.append({'file': name, 'status': 'passed' if proc.returncode == 0 else 'failed',
                            'returncode': proc.returncode,
                            'diagnostics': (proc.stderr[-2000:] if proc.returncode else '').replace(str(root), '<validation-case>')})
    return {'status': 'passed' if len(results) == len(files) and all(r['status'] == 'passed' for r in results) else 'failed',
            'scope': 'foamDictionary syntax (functions disabled) and bounded boundaryData vector syntax; not mesh or solver validation',
            'files': results, 'runtime_validation': 'not_run'}


def preparation_status(case, config):
    from core.case_configuration import safe_path
    path = safe_path(case, RECEIPT)
    if not path.exists():
        return {'status': 'not_prepared', 'runtime_validation': 'not_run'}
    try:
        if path.stat().st_size > 1_000_000:
            raise ValueError('Oversized receipt')
        receipt = json.loads(path.read_text())
        if receipt['schema_version'] != 1 or receipt['adapter'] not in ADAPTERS or receipt['validation']['status'] != 'passed' or not receipt['native_files']:
            raise ValueError('Incomplete or unsupported preparation receipt')
        changed = [name for name, digest in receipt['native_files'].items()
                   if not safe_path(case, name).is_file() or _hash_file(safe_path(case, name)) != digest]
        if config is None or receipt['configuration_fingerprint'] != fingerprint(config):
            changed.append('configuration')
        profiles = profile_data()
        if receipt['profile_rules'] != {'version': profiles.version,
                'definition_hash': harness.definition_hash(profiles.model_dump(mode='json'))}:
            changed.append('profile_rules')
        packs, diagnostics = harness.configuration_harness_inventory()
        current_rules = {p['harness_id']: harness.definition_hash(p) for p in packs}
        if diagnostics or current_rules != {p['harness_id']: p['definition_hash'] for p in receipt['harnesses']}:
            changed.append('harness_rules')
        if receipt.get('generator_sha256') != generator_hash():
            changed.append('generator')
        from core.tutorial_evidence import review_reference_pins
        review = review_reference_pins(receipt['references'])
        if any(r['reason'] not in (None, 'incomplete_source_fingerprint') for r in review):
            changed.append('reference_evidence')
        return {'status': 'stale' if changed else 'native_generated', 'changed_inputs': changed,
                'static_validation': receipt['validation'], 'runtime_validation': 'not_run',
                'qualified_to_run': False, 'profile_id': receipt['profile_id'],
                'adapter': receipt['adapter'], 'evidence': receipt['references'], 'reference_review': review,
                'reference_status': receipt['reference_status']}
    except (OSError, ValueError, KeyError, TypeError):
        return {'status': 'invalid_receipt', 'runtime_validation': 'not_run', 'qualified_to_run': False}


def native_input_baseline(case):
    from core.case_configuration import read_config, safe_path, CONFIG_FILE, check_input_baseline
    from core.plugin_workspace import fail
    config_path = safe_path(case, CONFIG_FILE)
    config_bytes = config_path.read_bytes() if config_path.is_file() else None
    config = read_config(case)
    if config is None:
        fail(409, 'configuration_required', 'Save canonical configuration before applying a settings proposal.')
    assessment = assess(config)
    if not assessment['can_generate']:
        fail(422, 'preparation_requirements', 'This configuration requires manual capability review.', assessment=assessment)
    files = ADAPTERS[assessment['selected_profile']['adapter']].files(config)
    baseline, _, _ = _native_input_baseline(case, files, config_bytes)
    check_input_baseline(case, baseline)
    return baseline


def _native_input_baseline(case, files, config_bytes, approved_overwrites=None):
    from core.case_configuration import safe_path, META_FILE, CONFIG_FILE
    from core.plugin_workspace import fail
    previous_path = safe_path(case, RECEIPT)
    previous_bytes = previous_path.read_bytes() if previous_path.is_file() else None
    previous = json.loads(previous_bytes) if previous_bytes is not None else {}
    owned = previous.get('native_files', {})
    approved_overwrites = approved_overwrites or {}
    conflicts = []
    obsolete = [name for name in owned if (name.startswith('constant/boundaryData/') or name in ('0/k', '0/omega', '0/epsilon', '0/nut', '0/nuTilda')) and name not in files]
    baseline = {}
    existing_bytes = {}
    for name in (*files, *obsolete, RECEIPT, META_FILE, CONFIG_FILE):
        path = safe_path(case, name)
        content = path.read_bytes() if path.is_file() else None
        existing_bytes[name] = content
        baseline[name] = hashlib.sha256(content).hexdigest() if content is not None else None
    if existing_bytes[RECEIPT] != previous_bytes:
        fail(409, 'native_input_conflict', 'Preparation ownership changed during planning; preview again.', name=RECEIPT)
    if existing_bytes[CONFIG_FILE] != config_bytes:
        fail(409, 'native_input_conflict', 'Configuration changed during planning; preview again.', name=CONFIG_FILE)
    for name, content in files.items():
        current = existing_bytes[name]
        if current is not None and current != content.encode() and owned.get(name) != baseline[name]:
            existing = current.decode()
            conflicts.append({'name': name, 'current_sha256': baseline[name],
                              'diff': ''.join(difflib.unified_diff(existing.splitlines(True), content.splitlines(True),
                                      fromfile='existing/' + name, tofile='generated/' + name))[:16000]})
    for name in obsolete:
        current = existing_bytes[name]
        if current is not None and baseline[name] != owned[name]:
            conflicts.append({'name': name, 'current_sha256': baseline[name],
                              'diff': ''.join(difflib.unified_diff(current.decode().splitlines(True), [],
                                      fromfile='existing/' + name, tofile='remove-obsolete/' + name))[:16000]})
    if any(approved_overwrites.get(row['name']) != row['current_sha256'] for row in conflicts) or set(approved_overwrites) != {row['name'] for row in conflicts}:
        fail(409, 'native_input_conflict', 'Review each existing file and confirm its exact hash before replacing it.', files=conflicts)
    return baseline, existing_bytes, obsolete


def plan(case, approved_overwrites=None, *, expected_inputs=None):
    from core.case_configuration import read_config, safe_path, encode, META_FILE, CONFIG_FILE, check_input_baseline
    from core.project_environment import stored, require_tool_runtime, retired_fm
    if retired_fm(case):
        from fastapi import HTTPException
        raise HTTPException(422, 'FM FireFOAM support is retired; migrate an independent stock Case.')
    binding=stored(case)
    if binding:
        candidate=read_config(case)
        preset=get_solver(candidate.solver_profile) if candidate else None
        if not preset:raise ValueError('A reviewed solver adapter is required')
        require_tool_runtime(case,{'version':preset.openfoam_version,'bashrc':preset.bashrc})
    from core.plugin_workspace import fail
    config_path = safe_path(case, CONFIG_FILE)
    config_bytes = config_path.read_bytes() if config_path.is_file() else None
    config = read_config(case)
    if config is None:
        fail(409, 'configuration_required', 'Save a versioned configuration before native preparation.')
    assessment = assess(config)
    if not assessment['can_generate']:
        fail(422, 'preparation_requirements', 'Native generation is unavailable or requires explicit inputs.', assessment=assessment)
    adapter = assessment['selected_profile']['adapter']
    files = ADAPTERS[adapter].files(config)
    baseline, existing_bytes, obsolete = _native_input_baseline(case, files, config_bytes, approved_overwrites)
    validation = validate_native(files, config.solver_profile)
    check_input_baseline(case, baseline)
    if validation['status'] != 'passed':
        fail(422, 'native_dictionary_validation_failed', 'Generated inputs failed native syntax validation; no Case writes.', validation=validation)
    receipt = {'schema_version': 1, 'adapter': assessment['selected_profile']['adapter'],
               'generator_sha256': generator_hash(),
               'profile_id': config.solver_profile, 'configuration_fingerprint': fingerprint(config),
               'profile_rules': assessment['profile_rules'], 'harnesses': assessment['rules']['harnesses'],
               'references': [r for r in assessment['references'] if r.get('source_review', {}).get('status') == 'current'],
               'reference_candidates': assessment['references'], 'reference_status': assessment['reference_status'],
               'installation_evidence': assessment['selected_profile']['environment'],
               'native_files': {name: hashlib.sha256(content.encode()).hexdigest() for name, content in files.items()},
               'validation': validation, 'runtime_validation': 'not_run'}
    files[RECEIPT] = encode(receipt)
    for name in obsolete:
        if existing_bytes[name] is not None:
            files[name] = None
    meta = json.loads(existing_bytes[META_FILE]) if existing_bytes[META_FILE] is not None else {}
    workflow = meta.setdefault('workflow', {})
    workflow['configurationStatus'] = {'saved': True, 'dictionaries': 'generated', 'mesh': 'stale_or_not_generated',
                                        'regions': 'not_requested', 'inspection': 'stale', 'runnable': False}
    workflow['solverConfig'] = {**workflow.get('solverConfig', {}), 'application': assessment['selected_profile']['application'], 'profile': config.solver_profile}
    if workflow.get('geometry'):
        workflow['geometry']['params']['mesh_pending'] = True
    files[META_FILE] = encode(meta)
    if expected_inputs is not None:
        expected_inputs.update(baseline)
    return files, {'assessment': assessment, 'validation': validation, 'status': 'validated_native_preview',
                   'qualification': 'not_runtime_validated', 'runtime_validation': 'not_run'}
