"""Qualified OpenCFD2306 two-layer thermal teaching adapter, not a CAD mesher."""
from __future__ import annotations

import math

from openfoam_dict import format_generated_foam

PROFILE = 'chtMultiRegionSimpleFoam-v2306'
ADAPTER = 'cht-two-layer-v1'


def inputs(config):
    from core.case_preparation import value
    required = {'hot_temperature': 'K', 'cold_temperature': 'K', 'end_time': 'iterations'}
    values, findings = {}, []
    expected_intent={'time_mode':'steady','density_assumption':'variable','heat_transfer':True,'multi_region':True,'fluid':'air',
                     **{key:False for key in ('buoyancy','combustion','pyrolysis','droplets','surface_film','phase_change','free_surface','particles','moving_boundaries')}}
    for key, required_value in expected_intent.items():
        if value(config.intent,key)!=required_value:
            findings.append({'field':'intent.'+key,'severity':'error','code':'qualified_physics_required','next_question':f'This teaching adapter requires {key}={required_value}; select a different adapter for other physics.'})
    if config.geometry or config.geometry_groups or config.geometry_boundary_sets or config.monitors or set(config.parameters)-set(required):
        findings.append({'field':'configuration','severity':'error','code':'qualified_inputs_only','next_question':'This fixed teaching adapter does not consume additional CAD geometry, monitors or parameters. Use a separately reviewed native Case for these extensions.'})
    for name, unit in required.items():
        number = value(config.parameters, name)
        parameter = config.parameters.get(name)
        if not isinstance(number, (float, int)) or isinstance(number, bool) or not math.isfinite(number) or number <= 0 or parameter.unit != unit:
            findings.append({'field': 'parameters.' + name, 'severity': 'error', 'code': 'explicit_input_required', 'next_question': f'Set a positive {name} in {unit}.'})
        else:
            values[name] = number
    if 'end_time' in values and (values['end_time'] != int(values['end_time']) or not 20 <= values['end_time'] <= 2000):
        findings.append({'field': 'parameters.end_time', 'severity': 'error', 'code': 'iteration_limit', 'next_question': 'Use 20–2000 steady iterations for this teaching adapter.'})
    if all(k in values for k in ('hot_temperature', 'cold_temperature')) and not 250 <= values['cold_temperature'] < values['hot_temperature'] <= 600:
        findings.append({'field': 'parameters.hot_temperature', 'severity': 'error', 'code': 'temperature_range', 'next_question': 'Use 250 <= cold < hot <= 600 K.'})
    model = config.region_model
    if not model or {r.name: r.kind for r in model.regions} != {'air': 'fluid', 'plate': 'solid'} or len(model.interfaces) != 1:
        findings.append({'field': 'region_model', 'severity': 'error', 'code': 'qualified_topology_required', 'next_question': 'This adapter requires one air region, one plate region and one thermal interface.'})
    else:
        pair = model.interfaces[0]
        if pair.kind != 'thermal' or pair.model != 'compressible::turbulentTemperatureCoupledBaffleMixed' or {(s.region, s.patch) for s in (pair.side_a, pair.side_b)} != {('air', 'air_to_plate'), ('plate', 'plate_to_air')} or pair.parameters:
            findings.append({'field': 'region_model.interfaces', 'severity': 'error', 'code': 'qualified_interface_required', 'next_question': 'Review the adapter’s exact mapped temperature interface; custom interface laws need a separate adapter.'})
        for region in model.regions:
            expected_physics={'laminar','energy'} if region.kind=='fluid' else {'heat_conduction'}
            if set(region.physics)!=expected_physics or region.body_ids or region.cell_zone:
                findings.append({'field':f'region_model.{region.name}','severity':'error','code':'qualified_region_required','next_question':'Review the fixed region physics and topology; this generator does not mesh CAD body or cell-zone assignments.'})
            expected = {'Cp': (1000, 'J/(kg K)'), 'mu': (1.8e-5, 'Pa s'), 'Pr': (0.72, '1')} if region.kind == 'fluid' else {'Cp': (1000, 'J/(kg K)'), 'rho': (1000, 'kg/m3'), 'kappa': (1, 'W/(m K)')}
            for key, (number, unit) in expected.items():
                recorded = region.properties.get(key)
                if not recorded or recorded.value != number or recorded.unit != unit:
                    findings.append({'field': f'region_model.{region.name}.{key}', 'severity': 'error', 'code': 'qualified_material_required', 'next_question': f'This teaching adapter is qualified for {key}={number} {unit}; retain it or use a reviewed custom native Case.'})
    return values, findings


def header(name, kind='dictionary'):
    return f'FoamFile {{ version 2.0; format ascii; class {kind}; object {name}; }}\n'


def files(config):
    values, findings = inputs(config)
    if findings:
        raise ValueError('Review explicit CHT inputs before generating native dictionaries')
    hot, cold, count = values['hot_temperature'], values['cold_temperature'], int(values['end_time'])
    mean = (hot + cold) / 2
    result = {'constant/regionProperties': header('regionProperties') + 'regions (fluid (air) solid (plate));\n',
              'constant/g': header('g', 'uniformDimensionedVectorField') + 'dimensions [0 1 -2 0 0 0 0]; value (0 0 0);\n',
              'system/controlDict': header('controlDict') + f'application chtMultiRegionSimpleFoam; startFrom startTime; startTime 0; stopAt endTime; endTime {count}; deltaT 1; writeControl timeStep; writeInterval {count}; purgeWrite 0; writeFormat ascii; writePrecision 10; writeCompression off; timeFormat general; timePrecision 8; runTimeModifiable false;\nfunctions {{\n' + '\n'.join(
                  f'flux_{region} {{ type wallHeatFlux; libs (fieldFunctionObjects); region {region}; patches ({region}_to_{other} {external}); writeControl timeStep; writeInterval {count}; }}'
                  for region, other, external in [('air', 'plate', 'cold'), ('plate', 'air', 'hot')]) + '\n}\n',
              'system/fvSchemes': header('fvSchemes') + 'ddtSchemes {} gradSchemes {} divSchemes {} laplacianSchemes {} interpolationSchemes {} snGradSchemes {}\n',
              'system/fvSolution': header('fvSolution') + 'SIMPLE { nOuterCorrectors 1; }\n'}
    for region, other in [('air', 'plate'), ('plate', 'air')]:
        fluid = region == 'air'
        lower, upper = (0, 0.01) if fluid else (-0.01, 0)
        interface, external = f'{region}_to_{other}', 'cold' if fluid else 'hot'
        interface_face, outer_face = ('(0 1 5 4)', '(3 7 6 2)') if fluid else ('(3 7 6 2)', '(0 1 5 4)')
        vertices = f'(0 {lower} 0) (.1 {lower} 0) (.1 {upper} 0) (0 {upper} 0) (0 {lower} .01) (.1 {lower} .01) (.1 {upper} .01) (0 {upper} .01)'
        mesh = f'scale 1; vertices ({vertices}); blocks (hex (0 1 2 3 4 5 6 7) (20 4 2) simpleGrading (1 1 1)); edges (); boundary (\n'
        mesh += f'{interface} {{ type mappedWall; sampleMode nearestPatchFace; sampleRegion {other}; samplePatch {other}_to_{region}; offsetMode uniform; offset (0 0 0); faces ({interface_face}); }}\n'
        mesh += f'{external} {{ type wall; faces ({outer_face}); }}\nsides {{ type wall; faces ((0 4 7 3) (1 2 6 5) (0 3 2 1) (4 5 6 7)); }}\n); mergePatchPairs ();\n'
        result[f'system/{region}/blockMeshDict'] = header('blockMeshDict') + mesh
        thermo = 'thermoType { type ' + ('heRhoThermo' if fluid else 'heSolidThermo') + '; mixture pureMixture; transport ' + ('const' if fluid else 'constIso') + '; thermo hConst; equationOfState ' + ('perfectGas' if fluid else 'rhoConst') + '; specie specie; energy sensibleEnthalpy; }\n'
        thermo += 'mixture { specie { molWeight 28.9; } thermodynamics { Cp 1000; Hf 0; } transport { ' + ('mu 1.8e-5; Pr 0.72;' if fluid else 'kappa 1;') + ' }' + ('' if fluid else ' equationOfState { rho 1000; }') + ' }\n'
        result[f'constant/{region}/thermophysicalProperties'] = header('thermophysicalProperties') + thermo
        result[f'constant/{region}/radiationProperties'] = header('radiationProperties') + 'radiationModel none;\n'
        schemes = 'ddtSchemes { default steadyState; } gradSchemes { default Gauss linear; } divSchemes { default none; div(phi,U) bounded Gauss upwind; div(phi,h) bounded Gauss upwind; div(phi,K) bounded Gauss upwind; div(((rho*nuEff)*dev2(T(grad(U))))) Gauss linear; } laplacianSchemes { default Gauss linear uncorrected; } interpolationSchemes { default linear; } snGradSchemes { default uncorrected; }\n'
        result[f'system/{region}/fvSchemes'] = header('fvSchemes') + schemes
        solvers = 'solvers { "(rho|p_rgh)" { solver PCG; preconditioner DIC; tolerance 1e-10; relTol 0; } "(U|h)" { solver PBiCGStab; preconditioner DILU; tolerance 1e-10; relTol 0; } }\n'
        if not fluid:
            solvers = 'solvers { h { solver PCG; preconditioner DIC; tolerance 1e-10; relTol 0; } }\n'
        result[f'system/{region}/fvSolution'] = header('fvSolution') + solvers + 'SIMPLE { momentumPredictor yes; nNonOrthogonalCorrectors 0; pRefCell 0; pRefValue 100000; } relaxationFactors { fields { p_rgh 0.7; rho 1; } equations { U 0.7; h 1; } }\n'
        coupled = f'{interface} {{ type compressible::turbulentTemperatureCoupledBaffleMixed; Tnbr T; kappaMethod {"fluidThermo" if fluid else "solidThermo"}; value uniform {mean}; }}'
        result[f'0/{region}/T'] = header('T', 'volScalarField') + f'dimensions [0 0 0 1 0 0 0]; internalField uniform {mean}; boundaryField {{ {coupled} {external} {{ type fixedValue; value uniform {cold if fluid else hot}; }} sides {{ type zeroGradient; }} }}\n'
        result[f'0/{region}/p'] = header('p', 'volScalarField') + 'dimensions [1 -1 -2 0 0 0 0]; internalField uniform 100000; boundaryField { ".*" { type zeroGradient; } }\n'
        if fluid:
            result[f'constant/{region}/turbulenceProperties'] = header('turbulenceProperties') + 'simulationType laminar;\n'
            result[f'0/{region}/U'] = header('U', 'volVectorField') + 'dimensions [0 1 -1 0 0 0 0]; internalField uniform (0 0 0); boundaryField { ".*" { type fixedValue; value uniform (0 0 0); } }\n'
            for name in ('p', 'p_rgh'):
                result[f'0/{region}/{name}'] = header(name, 'volScalarField') + 'dimensions [1 -1 -2 0 0 0 0]; internalField uniform 100000; boundaryField { ".*" { type zeroGradient; } }\n'
            result[f'0/{region}/alphat'] = header('alphat', 'volScalarField') + 'dimensions [1 -1 -1 0 0 0 0]; internalField uniform 0; boundaryField { ".*" { type calculated; value uniform 0; } }\n'
    return {name: format_generated_foam(text) for name, text in result.items()}


def example_configuration():
    parameter = lambda value, unit='': {'value': value, 'unit': unit, 'status': 'example', 'source': 'Two-layer teaching model; review assumptions'}
    region = lambda name, kind, props: {'name': name, 'kind': kind, 'material': 'Teaching air' if kind == 'fluid' else 'Teaching solid', 'physics': ['laminar', 'energy'] if kind == 'fluid' else ['heat_conduction'], 'properties': {key: {'value': v, 'unit': u, 'source': 'Two-layer teaching assumption'} for key, (v, u) in props.items()}}
    return {'schema_version': 2, 'solver_profile': PROFILE,
            'intent': {**{key: parameter(False) for key in ('buoyancy', 'combustion', 'pyrolysis', 'droplets', 'surface_film', 'phase_change', 'free_surface', 'particles', 'moving_boundaries')},
                       **{key: parameter(True) for key in ('heat_transfer', 'multi_region')}, 'predicted_quantities': parameter(['temperature', 'heat flux']), 'fluid': parameter('air'), 'time_mode': parameter('steady'), 'density_assumption': parameter('variable')},
            'parameters': {'hot_temperature': parameter(350, 'K'), 'cold_temperature': parameter(300, 'K'), 'end_time': parameter(1000, 'iterations')},
            'region_model': {'schema_version': 1, 'regions': [region('air', 'fluid', {'Cp': (1000, 'J/(kg K)'), 'mu': (1.8e-5, 'Pa s'), 'Pr': (0.72, '1')}), region('plate', 'solid', {'Cp': (1000, 'J/(kg K)'), 'rho': (1000, 'kg/m3'), 'kappa': (1, 'W/(m K)')})],
                             'interfaces': [{'name': 'thermal_contact', 'kind': 'thermal', 'side_a': {'region': 'air', 'patch': 'air_to_plate'}, 'side_b': {'region': 'plate', 'patch': 'plate_to_air'}}]},
            'notes': ['OpenCFD2306 only. Two 0.01 m layers; 0.1 m × 0.01 m interface. 320 cells total; zero gravity/velocity, fixed 350/300 K walls, laminar constant properties. This verifies thermal coupling and conservation, not forced convection or mechanical FSI. Analytical heat flux: (Th-Tc)/(0.01/0.025+0.01/1).']}
