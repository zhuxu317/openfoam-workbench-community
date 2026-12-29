"""Literal evidence and eligible engineering draft edits. No native preparation."""
from __future__ import annotations

import math
from pathlib import Path
import re

from core.case_configuration import read_config
from core.case_fields import literal_dictionary, native_regions, field_time
from core.case_paths import safe_case_file
from core.project_environment import recorded_case_version, retired_fm, stored
from core.solvers import get_solver

PROFILES = {'pimpleFoam-v2206', 'simpleFoam-v2206', 'buoyantPimpleFoam-v2206',
            'chtMultiRegionSimpleFoam-v2306'}
MODELS = {'laminar': ['laminar'], 'RAS': ['kOmegaSST', 'kEpsilon'], 'LES': ['WALE', 'Smagorinsky']}
FIELD_DIMENSIONS = {'U': '0 1 -1', 'k': '0 2 -2', 'omega': '0 0 -1', 'epsilon': '0 2 -3', 'nut': '0 2 -1'}
THERMO = {'rho': ('equationOfState', 'kg/m3'), 'Cp': ('thermodynamics', 'J/(kg K)'),
          'mu': ('transport', 'Pa s'), 'Pr': ('transport', '1'), 'kappa': ('transport', 'W/(m K)')}


def number(value):
    if isinstance(value, str):
        try:
            value = float(value.removeprefix('uniform '))
        except ValueError:
            return None
    if type(value) in (int, float) and math.isfinite(value):
        return value
    return None


def _value(parameters, key):
    return parameters[key].value if key in parameters else None


def _native(case: Path, region: str) -> dict:
    suffix = f'{region}/' if region else ''
    root = 'constant/' + suffix
    initial = field_time(case, None, region) + '/' + suffix
    issues = []

    def read(path):
        data, unresolved = literal_dictionary(case, path)
        if unresolved or safe_case_file(case, path + '.gz').exists():
            issues.append(path)
        return data

    models = []
    for filename in ('turbulenceProperties', 'momentumTransport'):
        path = root + filename
        data = read(path)
        if not safe_case_file(case, path).exists():
            continue
        family = data.get(('simulationType',), '')
        model = 'laminar' if family == 'laminar' else data.get((family, family + 'Model'), data.get((family, 'model')))
        if model not in MODELS.get(family, []) or data.get((family, 'turbulence'), 'on') not in ('on', 'yes', 'true'):
            issues.append(path)
        if any(key[-1] == 'Cmu' and number(value) != .09 for key, value in data.items()):
            issues.append(path)
        models.append(model or family)
    if len(models) > 1:
        issues.append(root + 'turbulenceProperties')
    thermo = read(root + 'thermophysicalProperties')
    material = {name: {'value': number(thermo['mixture', section, name]), 'unit': unit}
                for name, (section, unit) in THERMO.items() if ('mixture', section, name) in thermo}
    field = {name: read(initial + name) for name in (*FIELD_DIMENSIONS, 'T')}
    for name, data in field.items():
        expected = '0 0 0 1 0 0 0' if name == 'T' else FIELD_DIMENSIONS[name] + ' 0 0 0 0'
        if data and data.get(('dimensions',)) != f'[ {expected} ]':
            issues.append(initial + name)
            field[name] = {}
    inlet = ('boundaryField', 'inlet')
    speed = None
    if field['U'].get((*inlet, 'type')) == 'fixedValue':
        vector = re.fullmatch(r'uniform\s*\(([^()]*)\)', field['U'].get((*inlet, 'value'), ''))
        components = [number(n) for n in vector[1].split()] if vector else []
        if len(components) == 3 and None not in components:
            speed = number(math.hypot(*components))
    inlet_values = {n: number(field[n].get((*inlet, 'value'))) for n in ('k', 'omega', 'epsilon')
                    if field[n].get((*inlet, 'type')) == 'fixedValue'}
    walls = {n: sorted({v for path, v in field[n].items()
                        if path[0] == 'boundaryField' and path[-1] == 'type' and v.endswith('WallFunction')})[:4]
             for n in ('k', 'omega', 'epsilon', 'nut')}
    t = field['T']
    source = ('boundaryField', 'heat_source')
    power = number(t.get((*source, 'Q'))) if t.get((*source, 'type')) == 'externalWallHeatFluxTemperature' and t.get((*source, 'mode')) == 'power' else None
    if region in ('air', 'aluminium'):
        method = 'fluidThermo' if region == 'air' else 'solidThermo'
        for key, value in t.items():
            if len(key) == 3 and key[0] == 'boundaryField' and key[-1] == 'type' and 'Coupled' in value:
                if t.get((*key[:2], 'Tnbr')) != 'T' or t.get((*key[:2], 'kappaMethod')) != method:
                    issues.append(initial + 'T')
        if power is not None and t.get((*source, 'kappaMethod')) != method:
            issues.append(initial + 'T')
    scheme = read(f'system/{suffix}fvSchemes').get(('ddtSchemes', 'default'))
    radiation = read(root + 'radiationProperties').get(('radiationModel',))
    mrf = read(root + 'MRFProperties')
    zones = [value for key, value in mrf.items() if key[-1] == 'cellZone'][:8]
    return {'model': models[0] if models else None, 'speed': speed, 'inlet': inlet_values,
            'walls': walls, 'properties': material, 'thermo': {k[1]: v for k, v in thermo.items() if len(k) == 2 and k[0] == 'thermoType'},
            'power': power, 'temperature': number(t.get(('internalField',))),
            'interfaces': {k[1]: v for k, v in t.items() if len(k) == 3 and k[0] == 'boundaryField'
                           and k[-1] == 'type' and 'Coupled' in v},
            'fields': [key for key, data in field.items() if data], 'scheme': scheme,
            'radiation': radiation, 'mrf_zones': zones, 'initial': initial, 'unresolved': issues}


def _ventola(regions, model):
    if len(model.interfaces) != 1:
        return False
    contact = model.interfaces[0]
    expected = {('air', 'air_to_aluminium'), ('aluminium', 'aluminium_to_air')}
    if (contact.kind != 'thermal' or contact.model != 'compressible::turbulentTemperatureCoupledBaffleMixed'
            or {(s.region, s.patch) for s in (contact.side_a, contact.side_b)} != expected):
        return False
    for name, patch in expected:
        row = regions[name]
        values = row['native']
        if values['interfaces'].get(patch) != contact.model:
            return False
        if (values['thermo'].get('equationOfState') != 'rhoConst'
                or values['thermo'].get('transport') != ('const' if name == 'air' else 'constIso')
                or values['thermo'].get('thermo') != 'hConst'):
            return False
        for key in (('rho', 'Cp', 'mu', 'Pr') if name == 'air' else ('rho', 'Cp', 'kappa')):
            if (values['properties'].get(key, {}).get('value') or 0) <= 0:
                return False
    air = regions['air']['native']
    return (air['model'] == 'kOmegaSST' and air['scheme'] == 'steadyState'
            and set(regions['air']['physics']) == {'kOmegaSST', 'energy'}
            and regions['aluminium']['physics'] == ['heat_conduction']
            and all((air['inlet'].get(n) or 0) > 0 for n in ('k', 'omega'))
            and air['walls']['k'] == ['kqRWallFunction']
            and air['walls']['omega'] == ['omegaWallFunction']
            and air['walls']['nut'] == ['nutkWallFunction']
            and (air['speed'] or 0) > 0 and regions['aluminium']['native']['power'] is not None)


def physics_presets(case: Path) -> dict:
    config = read_config(case)
    key = config.solver_profile if config else None
    profile = get_solver(key) if key in PROFILES else None
    control, unresolved = literal_dictionary(case, 'system/controlDict')
    application = control.get(('application',))
    binding = (stored(case) or {}).get('binding')
    version, source = recorded_case_version(case)
    mode = ('transient' if profile.transient else 'steady') if profile else None
    model = config.region_model if config else None
    assigned = {r.name: r for r in model.regions} if model else {}
    native = {r['name']: r['kind'] for r in native_regions(case)}
    out = {'profile': key, 'application': application, 'mode': mode,
           'version': version or (profile.openfoam_version if profile else None),
           'version_source': source or ('profile' if profile else None), 'adapter': None,
           'regions': [], 'issues': [], 'scope': 'configuration_only'}
    issues = out['issues']
    if retired_fm(case):
        issues.append('historical')
    elif not profile:
        issues.append('unsupported')
    elif ((version and version != profile.openfoam_version) or (binding and binding['application'] != profile.application)
          or (safe_case_file(case, 'system/controlDict').exists() and (unresolved or application != profile.application))
          or safe_case_file(case, 'system/controlDict.gz').exists()
          or _value(config.intent, 'time_mode') not in (None, mode)):
        issues.append('identity')
    if len(set(assigned) | set(native)) > 12:
        issues.append('region_limit')
        return out
    if native and {k: v.kind for k, v in assigned.items()} != native:
        issues.append('regions')
    regions = {}
    for name in dict.fromkeys([*assigned, *native] or ['']):
        obj = assigned.get(name)
        data = _native(case, name)
        regions[name] = {'name': name, 'kind': obj.kind if obj else native.get(name, 'fluid' if profile else 'unknown'),
                         'physics': obj.physics if obj else [], 'material': obj.material if obj else '',
                         'native': data, 'flow': [], 'thermal': [], 'other': []}
        if data['unresolved']:
            issues.append('unresolved')
        if data['scheme'] and (data['scheme'] == 'steadyState') != (mode == 'steady'):
            issues.append('identity')
    out['regions'] = list(regions.values())
    if issues:
        out['issues'] = list(dict.fromkeys(issues))
        return out

    params = config.parameters
    turbulence = _value(params, 'turbulence_model')
    thermal = profile.application in ('buoyantPimpleFoam', 'chtMultiRegionSimpleFoam')
    if (_value(config.intent, 'heat_transfer') not in (None, thermal)
            or _value(config.intent, 'multi_region') not in (None, bool(assigned))
            or any(_value(config.intent, k) for k in ('combustion', 'pyrolysis', 'particles', 'free_surface', 'phase_change'))):
        issues.append('unsupported')
    elif profile.application == 'chtMultiRegionSimpleFoam' and not config.editor_origin:
        kinds = {k: v.kind for k, v in assigned.items()}
        if kinds == {'air': 'fluid', 'plate': 'solid'}:
            from core.cht_plate import inputs
            if inputs(config)[1] or regions['air']['native']['model'] not in (None, 'laminar'):
                issues.append('plate')
            else:
                out['adapter'] = 'plate'
                regions['air']['flow'] = ['laminar']
                for row in regions.values():
                    row['thermal'] = ['conjugate']
        elif (kinds == native == {'air': 'fluid', 'aluminium': 'solid'} and application == profile.application
              and turbulence in (None, 'kOmegaSST') and _ventola(regions, model)):
            out['adapter'] = 'ventola'
            regions['air']['flow'] = ['kOmegaSST']
            for row in regions.values():
                row['thermal'] = ['conjugate']
            regions['aluminium']['other'] = ['heat_source']
        else:
            issues.append('regions')
    elif assigned or profile.application == 'chtMultiRegionSimpleFoam':
        issues.append('regions')
    else:
        single = regions['']
        native_model = single['native']['model']
        if native_model and turbulence and native_model != turbulence:
            issues.append('model')
        elif config.editor_origin == 'backward_step_v1':
            from core.rans_step import step_inputs
            if key != 'simpleFoam-v2206' or step_inputs(config)[1]:
                issues.append('step')
            else:
                out['adapter'] = 'step'
                single.update(flow=['kOmegaSST'], thermal=['isothermal'])
        elif config.editor_origin == 'manual_box_v1':
            if key not in {'pimpleFoam-v2206', 'buoyantPimpleFoam-v2206'} or turbulence != 'laminar' or not config.geometry or config.geometry.boxes:
                issues.append('box')
            else:
                out['adapter'] = 'box'
                single.update(flow=['laminar'], thermal=['single' if thermal else 'isothermal'])
        else:
            allowed = ['laminar', 'kOmegaSST', 'kEpsilon']
            bounds = [_value(params, name) for name in ('domain_min_m', 'domain_max_m')]
            if (profile.transient and all(isinstance(v, list) and len(v) == 3 for v in bounds)
                    and all(params[name].unit == 'm' for name in ('domain_min_m', 'domain_max_m'))
                    and all(number(b) is not None and number(a) is not None and number(b) > number(a) for a, b in zip(*bounds))):
                allowed += MODELS['LES']
            if (turbulence is not None and turbulence not in allowed) or (native_model and native_model not in allowed):
                issues.append('model')
            else:
                out['adapter'] = 'planning'
                single.update(flow=[native_model] if native_model else allowed, thermal=['single' if thermal else 'isothermal'])
                if thermal and 'rack_heat_load' in params:
                    single['other'] = ['rack_heat_load']
    return out
