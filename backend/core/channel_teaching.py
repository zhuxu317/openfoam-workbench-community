"""Bounded, reproducible pimpleFoam v2206 channel teaching inputs."""
from __future__ import annotations

from core.case_configuration import Configuration
from core.case_preparation import profile_data

NOTE = 'Laminar teaching example; inlet curves are boundary definitions, not a solved velocity field.'
VARIANTS = ('constant_uniform', 'ramp_uniform', 'ramp_parabolic')
PROMPTS = {
    'constant_uniform': 'Create a small laminar water channel with a steady, uniform 0.02 m/s +X inlet.',
    'ramp_uniform': 'Start the channel inlet at zero, ramp its uniform mean speed to 0.02 m/s between 0.01 and 0.02 s, then hold it.',
    'ramp_parabolic': 'Use the same startup, but give the inlet a parabolic Y profile with area mean 0.02 m/s and peak 0.03 m/s.',
}


def configuration(variant: str) -> Configuration:
    if variant not in VARIANTS:
        raise ValueError('Unknown channel teaching variant')

    def param(value, unit=None):
        return {'value': value, 'unit': unit, 'status': 'example',
                'source': 'Workbench laminar channel teaching example'}

    intent = {q.field: param(False) for q in profile_data().questions if q.value_type == 'boolean'}
    intent.update(fluid=param('water'), density_assumption=param('constant'), time_mode=param('transient'),
                  predicted_quantities=param(['velocity', 'pressure']))
    boundaries = []
    for side in ('xmin', 'xmax', 'ymin', 'ymax', 'zmin', 'zmax'):
        role = 'inlet' if side == 'xmin' else 'outlet' if side == 'xmax' else 'wall'
        parameters = {'role': param(role)}
        if role == 'inlet':
            parameters['velocity'] = param([0.02, 0, 0], 'm/s')
        elif role == 'outlet':
            parameters['pressure'] = param(0, 'm2/s2')
        boundaries.append({'name': 'boundary_' + side, 'target': side, 'parameters': parameters})
    values = [[0, 0.02]] if variant == 'constant_uniform' else [[0, 0], [0.01, 0], [0.02, 0.02], [0.04, 0.02]]
    return Configuration.model_validate({
        'schema_version': 2, 'editor_origin': 'manual_box_v1', 'solver_profile': 'pimpleFoam-v2206',
        'geometry': {'units': 'm', 'domain_min_m': [0, 0, 0], 'domain_max_m': [0.3, 0.04, 0.01], 'boxes': []},
        'intent': intent, 'boundaries': boundaries,
        'parameters': {'initial_velocity': param([0, 0, 0], 'm/s'), 'initial_pressure': param(0, 'm2/s2'),
                       'end_time': param(0.04, 's'), 'delta_t': param(0.005, 's'),
                       'write_interval': param(0.005, 's'), 'turbulence_model': param('laminar'),
                       'mesh_cells': param([24, 12, 2], '1'), 'kinematic_viscosity': param(1e-6, 'm2/s')},
        'inlet_function': {'patch': 'boundary_xmin', 'field': 'U', 'direction': 'positive_x',
                           'spatial_profile': 'parabolic_y' if variant == 'ramp_parabolic' else 'uniform',
                           'temporal_profile': 'constant' if variant == 'constant_uniform' else 'table',
                           'time_values_s_mps': values, 'origin_y_m': 0, 'height_m': 0.04, 'source': 'example'},
        'notes': [NOTE],
    })


def from_plan(values: dict) -> Configuration:
    """Materialize the five reviewed quantities of a uniform teaching channel."""
    import math
    from core.case_preparation import pimple_inputs

    axes = ('length_m', 'width_m', 'height_m')
    if set(values) != {*axes, 'flow_m3_s', 'outlet_m2_s2'} or not all(
            type(v) in (int, float) and math.isfinite(v) for v in values.values()):
        raise ValueError('Specify three lengths, volume flow and outlet kinematic pressure.')
    dimensions = [values[k] for k in axes]
    area = dimensions[1] * dimensions[2]
    if min(dimensions) <= 0 or area <= 0 or values['flow_m3_s'] <= 0:
        raise ValueError('Use positive channel dimensions and positive flow along +X.')
    speed = float(f"{values['flow_m3_s'] / area:.14g}")
    config = configuration('constant_uniform')
    config.geometry.domain_max_m = tuple(dimensions)
    inlet = config.inlet_function
    if speed != inlet.time_values_s_mps[0][1] or dimensions[1] != inlet.height_m:
        inlet.time_values_s_mps = [(0.0, speed)]
        inlet.height_m = dimensions[1]
        inlet.source = 'user'
    for b in config.boundaries:
        if b.target == 'xmin':
            item, value = b.parameters['velocity'], [speed, 0, 0]
        elif b.target == 'xmax':
            item, value = b.parameters['pressure'], values['outlet_m2_s2']
        else:
            continue
        if item.value != value:
            item.value, item.status, item.source = value, 'user', 'Confirmed channel plan'
    updated = Configuration.model_validate(config.model_dump(mode='json'))
    if pimple_inputs(updated)[1]:
        raise ValueError('Review channel dimensions and boundary values in the v2206 teaching profile.')
    return updated


def matches_plan(config: Configuration) -> bool:
    """Do not replace custom settings, even when the rectangular domain looks similar."""
    if not config or NOTE not in config.notes or not config.geometry or not config.inlet_function:
        return False
    length, width, height = config.geometry.domain_max_m
    pressure = next((b.parameters.get('pressure') for b in config.boundaries if b.target == 'xmax'), None)
    if not pressure:
        return False
    try:
        speed = config.inlet_function.time_values_s_mps[0][1]
        return config == from_plan(dict(length_m=length, width_m=width, height_m=height,
            flow_m3_s=speed * width * height, outlet_m2_s2=pressure.value))
    except (ValueError, OverflowError):
        return False
