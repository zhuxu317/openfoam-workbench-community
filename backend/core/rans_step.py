"""One source-backed steady SST step adapter; uses the shared preparation writer."""
from __future__ import annotations

import json
import math
import re
from core import harness_context as harness

REFERENCE = 'common/backward_step_reference.json'


def reference():
    return json.loads((harness.HARNESS_ROOT / REFERENCE).read_text())


def step_inputs(config):
    from core.case_preparation import value
    findings, result = [], {}
    def issue(code, field, required):
        findings.append({'code': code, 'field': field, 'severity': 'error', 'question': required})
    if not config.backward_step or config.geometry is not None or config.editor_origin != 'backward_step_v1':
        issue('unsupported_step_geometry', 'backward_step', 'Use the versioned six-block backwardFacingStep2D geometry, without boxes or CAD.')
    specs = {
        'kinematic_viscosity': ('m2/s', lambda v: 0 < v <= 1),
        'inlet_velocity': ('m/s', lambda v: 0 < v <= 100),
        'inlet_k': ('m2/s2', lambda v: v > 0),
        'inlet_omega': ('1/s', lambda v: v > 0),
        'initial_velocity': ('m/s', lambda v: 0 <= v <= 100),
        'initial_pressure': ('m2/s2', lambda v: True),
        'outlet_pressure': ('m2/s2', lambda v: True),
        'initial_k': ('m2/s2', lambda v: v > 0),
        'initial_omega': ('1/s', lambda v: v > 0),
        'max_iterations': ('iterations', lambda v: type(v) is int and 1 <= v <= 200000),
        'write_interval': ('iterations', lambda v: type(v) is int and 1 <= v <= 200000),
        'residual_tolerance': ('1', lambda v: 0 < v < 1),
        'velocity_relaxation': ('1', lambda v: 0 < v <= 1),
        'turbulence_relaxation': ('1', lambda v: 0 < v <= 1),
    }
    unknown = set(config.parameters) - set(specs) - {'turbulence_model', 'wall_treatment'}
    for name in sorted(unknown):
        issue('unsupported_step_input', 'parameters.' + name, 'This parameter is not represented by the narrow step adapter; retain advanced inputs in native editing.')
    for name, (unit, valid) in specs.items():
        parameter = config.parameters.get(name); v = value(config.parameters, name)
        code = ('missing_input' if v is None else 'unit_mismatch' if parameter.unit != unit else
                'invalid_input' if type(v) not in (int, float) or not math.isfinite(v) or not valid(v) else None)
        if code:
            issue(code, 'parameters.' + name, f'Supply {name} in {unit}; review its supported range.')
        result[name] = v
    for name, required in [('turbulence_model', 'kOmegaSST'), ('wall_treatment', 'source_blended_wall_functions')]:
        if value(config.parameters, name) != required:
            issue('incompatible_turbulence_wall_treatment', 'parameters.' + name, f'Only {required} is supported by this step adapter.')
    if result.get('write_interval') and result.get('max_iterations') and result['write_interval'] > result['max_iterations']:
        issue('invalid_input', 'parameters.write_interval', 'Write interval must not exceed maximum iterations.')
    expected = {p['name']: {'patch': 'inlet' if p['name'] == 'inlet' else 'outlet', 'wall': 'wall',
                           'symmetryPlane': 'symmetry', 'empty': 'empty'}[p['type']] for p in reference()['patches']}
    for boundary in config.boundaries:
        if set(boundary.parameters) != {'role'}:
            issue('unsupported_step_input', 'boundaries.' + boundary.name, 'Patch role is fixed by source topology; use the supported dimensional inlet/outlet settings, not additional patch parameters.')
    observed = {b.name: (b.target, value(b.parameters, 'role')) for b in config.boundaries}
    for name, role in expected.items():
        if observed.get(name) != (name, role):
            issue('step_patch_role_mismatch', 'boundaries.' + name, f'Keep source patch {name} with its {role} role and matching target.')
    if set(observed) != set(expected):
        issue('unsupported_step_patches', 'boundaries', 'All eight source patch identities are required; no additional patches supported.')
    for section in ('materials', 'ignitors', 'sprinklers', 'monitors', 'geometry_groups'):
        if getattr(config, section):
            issue('unsupported_model_combination', section, 'This contract owns its Newtonian transport and three fixed monitors; remove unsupported component requests.')
    if config.surface_film or config.inlet_function or config.field_output:
        issue('unsupported_model_combination', 'solver_profile', 'Film, function inlet and transient field scheduling are unsupported here.')
    return result, findings


def format_owned_dictionary(body):
    """Indent adapter-owned literal text without changing its native tokens."""
    lines, pending, depth = [], '', 0
    def flush(suffix=''):
        nonlocal pending, depth
        text = pending.strip() + suffix
        pending = ''
        for row in text.splitlines():
            row = row.strip()
            if not row:
                continue
            if row.startswith(')'):
                depth -= 1
            lines.append('    ' * depth + row)
            if row == '(':
                depth += 1
    for part in re.findall(r'"(?:\\.|[^"\\])*"|[{};]|[^{};"]+', body):
        if part == '{':
            flush(); lines.append('    ' * depth + '{'); depth += 1
        elif part == '}':
            flush(); depth -= 1; lines.append('    ' * depth + '}')
        elif part == ';':
            flush(';')
        else:
            pending += part
    flush()
    return '\n'.join(lines)


def input_location(field):
    key = field.removeprefix('parameters.')
    nodes = {
        'kinematic_viscosity': 'geom_materials', 'intent.fluid': 'geom_materials',
        'max_iterations': 'solver_controlDict', 'write_interval': 'solver_controlDict',
        'residual_tolerance': 'solver_solution', 'velocity_relaxation': 'solver_solution',
        'turbulence_relaxation': 'solver_solution',
        'turbulence_model': 'solver_select', 'wall_treatment': 'solver_select',
        'backward_step': 'geom_params', 'boundaries': 'bc_overview',
    }
    if key in nodes:
        return {'node': nodes[key], 'field': key}
    if key.startswith('inlet_'):
        return {'node': 'bc_inlet', 'entity': 'inlet', 'field': key}
    if key == 'outlet_pressure':
        return {'node': 'bc_outlet', 'entity': 'outlet', 'field': key}
    if key.startswith('initial_'):
        return {'node': 'ic_defaults', 'field': key}
    if field.startswith('boundaries.'):
        name = field.split('.')[1]
        if name in {p['name'] for p in reference()['patches']}:
            return {'node': 'bc_' + name, 'entity': name}
    if field.startswith('backward_step'):
        return {'node': 'geom_params', 'field': field}
    return {'file': '.prepfoam_configuration.json', 'field': field}


def step_files(config):
    from core.case_preparation import foam_file, foam_vector
    p, findings = step_inputs(config)
    if findings:
        raise ValueError('Step adapter requirements have not been satisfied')
    ref = reference(); step = config.backward_step; h = step.step_height_m
    a,b,c,d,upper,lower = step.cells
    cells = [(a,upper,1),(b,upper,1),(c,lower,1),(d,lower,1),(c,upper,1),(d,upper,1)]
    def native(name, body, kind='dictionary'):
        return '// OpenCFD OpenFOAM v2206; adapted backwardFacingStep2D (GPL-3.0-or-later).\n' + foam_file(name, format_owned_dictionary(body), kind)
    patches = '\n'.join(f'{row["name"]}\n{{\n    type {row["type"]};\n    faces\n(\n' + '\n'.join(foam_vector(face) for face in row['faces']) + '\n);\n}' for row in ref['patches'])
    blocks = '\n'.join('hex '+foam_vector(ids)+' '+foam_vector(counts)+' simpleGrading (1 1 1)' for ids,counts in zip(ref['blocks'],cells))
    files = {'system/blockMeshDict': native('blockMeshDict', f'scale {h:.15g};\nvertices\n(\n' + '\n'.join(foam_vector(v) for v in ref['vertices_h']) + '\n);\nblocks\n(\n'+blocks+'\n);\nedges ();\nboundary\n(\n'+patches+'\n);\nmergePatchPairs ();')}
    dims = {'U':'0 1 -1 0 0 0 0','p':'0 2 -2 0 0 0 0','k':'0 2 -2 0 0 0 0','omega':'0 0 -1 0 0 0 0','nut':'0 2 -1 0 0 0 0'}
    initial = {'U':foam_vector([p['initial_velocity'],0,0]),'p':p['initial_pressure'],'k':p['initial_k'],'omega':p['initial_omega'],'nut':0}
    for field in dims:
        rows=[]
        for patch in ref['patches']:
            name,kind = patch['name'],patch['type']
            if kind in ('symmetryPlane','empty'):
                bc=f'type {kind};'
            elif kind == 'wall':
                wall={'U':'noSlip','p':'zeroGradient','k':'kqRWallFunction','omega':'omegaWallFunction','nut':'nutUBlendedWallFunction'}[field]
                bc=f'type {wall};' + (f' value uniform {initial[field]};' if field in ('k','omega','nut') else '')
            elif field == 'nut':
                bc='type calculated; value uniform 0;'
            elif name == 'inlet':
                v={'U':foam_vector([p['inlet_velocity'],0,0]),'k':p['inlet_k'],'omega':p['inlet_omega']}.get(field)
                bc='type zeroGradient;' if field == 'p' else f'type fixedValue; value uniform {v};'
            else:
                bc=f'type fixedValue; value uniform {p["outlet_pressure"]};' if field == 'p' else 'type zeroGradient;'
            rows.append(f'{name} {{ {bc} }}')
        files['0/'+field]=native(field,f'dimensions [{dims[field]}];\ninternalField uniform {initial[field]};\nboundaryField\n{{\n'+'\n'.join(rows)+'\n}', 'volVectorField' if field=='U' else 'volScalarField')
    files.update({
        'constant/transportProperties':native('transportProperties',f'transportModel Newtonian;\nnu [0 2 -1 0 0 0 0] {p["kinematic_viscosity"]};'),
        'constant/turbulenceProperties':native('turbulenceProperties','simulationType RAS;\nRAS { RASModel kOmegaSST; turbulence on; printCoeffs on; }'),
        'system/fvSchemes':native('fvSchemes','ddtSchemes { default steadyState; }\ngradSchemes { default Gauss linear; }\ndivSchemes { default none; div(phi,U) bounded Gauss upwind; div(phi,k) bounded Gauss upwind; div(phi,omega) bounded Gauss upwind; div((nuEff*dev2(T(grad(U))))) Gauss linear; }\nlaplacianSchemes { default Gauss linear corrected; }\ninterpolationSchemes { default linear; }\nsnGradSchemes { default corrected; }\nwallDist { method meshWave; }'),
        'system/fvSolution':native('fvSolution',f'solvers\n{{\np {{ solver GAMG; tolerance 1e-10; relTol 0.1; smoother DICGaussSeidel; }}\n"(U|k|omega)" {{ solver smoothSolver; smoother symGaussSeidel; tolerance 1e-10; relTol 0.1; }}\n}}\nSIMPLE {{ nNonOrthogonalCorrectors 0; consistent yes; residualControl {{ p {p["residual_tolerance"]}; U {p["residual_tolerance"]}; k {p["residual_tolerance"]}; omega {p["residual_tolerance"]}; }} }}\nrelaxationFactors {{ equations {{ U {p["velocity_relaxation"]}; k {p["turbulence_relaxation"]}; omega {p["turbulence_relaxation"]}; }} }}'),
        'system/controlDict':native('controlDict',f'application simpleFoam;\nstartFrom startTime;\nstartTime 0;\nstopAt endTime;\nendTime {p["max_iterations"]};\ndeltaT 1;\nwriteControl timeStep;\nwriteInterval {p["write_interval"]};\npurgeWrite 0;\nwriteFormat ascii;\nwritePrecision 10;\nwriteCompression off;\ntimeFormat general;\ntimePrecision 10;\nrunTimeModifiable false;\nfunctions\n{{\nresiduals {{ type solverInfo; libs ("libutilityFunctionObjects.so"); fields (p U k omega); writeControl timeStep; writeInterval 1; }}\n' + '\n'.join(f'{name}Flow {{ type surfaceFieldValue; libs ("libfieldFunctionObjects.so"); regionType patch; name {name}; operation sum; fields (phi); writeFields false; writeControl timeStep; writeInterval 1; }}' for name in ('inlet','outlet')) + '\ndownstream { type probes; libs ("libsampling.so"); fields (U p); writeControl timeStep; writeInterval 1; probeLocations ('+foam_vector([4*h,0.5*h,0.5*h])+'); }\n}'),
    })
    return files


def example_configuration():
    from core.case_preparation import profile_data
    def param(v,unit=None,source=None):
        return {'value':v,'unit':unit,'status':'example','source':source or 'Declared editable teaching value; review before use.'}
    source=reference()['source']
    intent={q.field:param(False) for q in profile_data().questions if q.value_type=='boolean'}
    intent.update(predicted_quantities=param(['velocity','kinematic pressure']),fluid=param('air'),time_mode=param('steady'),density_assumption=param('constant'))
    values={'kinematic_viscosity':(1.56e-5,'m2/s'),'inlet_velocity':(44.2,'m/s'),'inlet_k':(1.09e-3,'m2/s2'),'inlet_omega':(181728,'1/s'),'initial_velocity':(1e-8,'m/s'),'initial_pressure':(0,'m2/s2'),'outlet_pressure':(0,'m2/s2'),'initial_k':(1.09e-3,'m2/s2'),'initial_omega':(181728,'1/s')}
    parameters={k:param(v,u,source) for k,(v,u) in values.items()}
    parameters.update({k:param(v,u) for k,(v,u) in {'max_iterations':(50,'iterations'),'write_interval':(50,'iterations'),'residual_tolerance':(1e-6,'1'),'velocity_relaxation':(0.7,'1'),'turbulence_relaxation':(0.7,'1')}.items()})
    parameters.update(turbulence_model=param('kOmegaSST',source=source),wall_treatment=param('source_blended_wall_functions',source=source))
    boundaries=[{'name':p['name'],'target':p['name'],'parameters':{'role':param({'patch':'inlet' if p['name']=='inlet' else 'outlet','wall':'wall','symmetryPlane':'symmetry','empty':'empty'}[p['type']])}} for p in reference()['patches']]
    return {'schema_version':2,'solver_profile':'simpleFoam-v2206','editor_origin':'backward_step_v1','backward_step':{'template':'backwardFacingStep2D-v2206','step_height_m':0.0127,'cells':[4,44,32,42,16,8]},'intent':intent,'parameters':parameters,'boundaries':boundaries,'notes':['Source geometry retained; uniform grading and coarse cells are teaching adaptations. Direct k/omega inputs, no inferred intensity/length. Not convergence, y+ or reattachment validation.']}


def native_findings(case, config):
    from core.native_value_adoption import _entries, _tokens
    expected = step_files(config)
    findings = []
    for name, content in expected.items():
        path = case / name
        location = {'section':'boundary_conditions' if name.startswith('0/') else 'solver',
                    'file':name,'field':name[2:] if name.startswith('0/') else None,'entity':None,'line':None}
        if not path.is_file():
            findings.append({'code':'rans_missing_native_file','field':name,'question':f'Prepare required {name}.','location':location})
            continue
        try:
            actual, actual_blocks = _entries(path.read_text()); target, blocks = _entries(content)
        except ValueError:
            findings.append({'code':'rans_advanced_native_input','field':name,'question':f'Review unresolved includes, custom entries or boundary expressions in {name}; keep advanced inputs in the native editor.','location':location})
            continue
        for key in sorted(set(actual) | set(target)):
            if key in actual and key in target and _tokens(actual[key]) == _tokens(target[key]):
                continue
            parts = key.split('/')
            loc = dict(location)
            if parts[0]=='boundaryField' and len(parts)>1:
                loc['entity']=parts[1]
            message = (f'Missing field/patch BC entry {name}:{key}; prepare or edit that file.' if key not in actual else
                       f'{name}:{key} differs from the saved supported SST contract; review Read/Adopt for literal values or keep advanced native editing.')
            findings.append({'code':'rans_native_entry_mismatch','field':name+':'+key,'question':message,'location':loc})
        if blocks != actual_blocks:
            findings.append({'code':'rans_native_structure_mismatch','field':name,'question':f'Review missing/extra patch or model blocks in {name}; preserve the eight source patch identities.','location':location})
    return findings
