"""Compile a reviewed tutorial plan to engineering settings only.

Native preparation owns the dictionaries and receipt. The caller owns revision
checks, preview, confirmation and the configuration + metadata transaction.
"""
from pathlib import Path

from fastapi import HTTPException

from core import rans_step
from core.case_configuration import (
    CONFIG_FILE, LIMIT, META_FILE, Configuration, Parameter, plan_configuration, read_config, safe_path,
)
from core.case_preparation import _native_input_baseline, preparation_status
from core.interactive_plan import evidence
from core.physics_presets import physics_presets
from core.plan_design import Design
from core.project_environment import retired_fm
from core.simulation_plan import read_plan_record, validate_flow_target
from core.tutorial_projects import read_project


STEP_FIELDS = {
    'inlet_speed_m_s': ('inlet_velocity', 'm/s'),
    'outlet_m2_s2': ('outlet_pressure', 'm2/s2'),
    'inlet_k_m2_s2': ('inlet_k', 'm2/s2'),
    'inlet_omega_s_inv': ('inlet_omega', '1/s'),
    'viscosity_m2_s': ('kinematic_viscosity', 'm2/s'),
}


def _require(condition, message):
    if not condition:
        raise HTTPException(422, message)


def _set(parameters, name, unit, value):
    previous = parameters.get(name)
    _require(previous and previous.unit == unit and previous.value is not None,
             f'Review {name} in {unit} in the engineering settings first.')
    if previous.value != value:
        parameters[name] = Parameter(value=value, unit=unit, status='user', source='Simulation Plan')


def _step(case, config, values):
    _require(config.editor_origin == 'backward_step_v1' and config.backward_step,
             'Start from Project → Backward-facing step with the six-block teaching geometry.')
    _require(set(values) == {*STEP_FIELDS, 'step_height_m'},
             'Review step height, inlet speed, k, omega, outlet kinematic pressure and viscosity in the Plan.')
    _require(0 < values['step_height_m'] <= 10, 'Set step_height_m above 0 and at most 10 m.')
    files = rans_step.step_files(config)
    for name in files:
        path = safe_path(case, name)
        _require(not path.exists() or (path.is_file() and path.stat().st_size <= LIMIT),
                 f'Review the nonstandard native input {name}.')
        _require(not safe_path(case, name + '.gz').exists(), f'Review the compressed native input {name}.gz.')
    status = preparation_status(case, config)
    _require(status['status'] != 'invalid_receipt', 'Review the native preparation record before editing settings.')
    if set(files).intersection(status.get('changed_inputs', [])):
        raise HTTPException(409, 'Native files changed. Review or adopt the external edits in the workspace first.')
    # Run ownership checks without requesting a native preparation or requiring an installation.
    _native_input_baseline(case, files, safe_path(case, CONFIG_FILE).read_bytes())
    config.backward_step.step_height_m = values['step_height_m']
    for field, (name, unit) in STEP_FIELDS.items():
        _set(config.parameters, name, unit, values[field])
    _, issues = rans_step.step_inputs(config)
    if issues:
        raise HTTPException(422, issues[0]['question'])


def _car(case, config, values):
    _require(not config.editor_origin and not config.inlet_function and not config.backward_step,
             'Review the custom inlet or geometry in the car workspace.')
    _require(set(values) <= {'body_length_m', 'cabin_height_m', 'inlet_speed_m_s', 'outlet_m2_s2',
                             'viscosity_m2_s', 'reference_area_m2'},
             'Review the car mesh strategy separately. Remove the cell size from this settings preview.')
    for name in ('0', '0.orig', 'system', 'constant'):
        folder = safe_path(case, name)
        _require(not folder.exists() or (folder.is_dir() and not any(folder.iterdir())),
                 'This car already has native inputs. Review them in the workspace or start a fresh car tutorial.')
    observed = evidence(case)['initial']['values']
    for key in ('body_length_m', 'cabin_height_m'):
        _require(key in observed and values.get(key) == observed[key],
                 'Confirm body length and cabin height in Geometry, then refresh the Plan from the saved CAD.')
    speed = values.get('inlet_speed_m_s')
    _require(speed and speed > 0 and 'reference_area_m2' in values,
             'Enter a positive +X speed and drag reference area in the car Plan.')
    _, record = read_plan_record(case)
    _require(record, 'Review the saved car Plan before preparing settings.')
    flow = record.document.external_flow
    if flow:
        validate_flow_target(case, flow)
    _require(not flow or (flow.speed == speed and flow.direction == (1, 0, 0) and flow.inlet_face == '-X'),
             'Align the external flow Plan with the car inlet speed, +X direction and −X inlet first.')
    patches = {row.name: row.parameters for row in config.boundaries}
    _require(len(config.boundaries) == 2 and set(patches) == {'inlet', 'outlet'}
             and set(patches['inlet']) == {'velocity'} and set(patches['outlet']) == {'pressure'},
             'Review the custom car boundaries in the workspace.')
    inlet = config.parameters.get('inlet_speed')
    _require(inlet and patches['inlet']['velocity'].value == [inlet.value, 0, 0],
             'Reconcile inlet speed with the +X inlet velocity in the car settings.')
    _set(config.parameters, 'inlet_speed', 'm/s', speed)
    _set(patches['inlet'], 'velocity', 'm/s', [speed, 0, 0])
    _set(config.parameters, 'reference_area', 'm2', values['reference_area_m2'])
    if 'viscosity_m2_s' in values:
        _set(config.parameters, 'kinematic_viscosity', 'm2/s', values['viscosity_m2_s'])
    if 'outlet_m2_s2' in values:
        _set(patches['outlet'], 'pressure', 'm2/s2', values['outlet_m2_s2'])


def compile_tutorial(case: Path, design: Design) -> dict[str, str]:
    """Return the two synchronized setting files, or no changes. Never write."""
    project = read_project(case)
    template = project and project.get('tutorial_id')
    if template == 'fm-cartons-tutorial' or retired_fm(case):
        raise HTTPException(422, 'Historical FM FireFOAM inputs are read-only. Keep this Plan and review migration '
                                 'in a separate stock OpenFOAM Case before preparing files, meshing or solving.')
    if design and design.model == 'fire':
        raise HTTPException(422, 'Keep the fire design in the Plan. Review a compatible stock fireFoam Case '
                                 'and its combustion, radiation and material inputs separately.')
    _require(design and not design.objects and not design.sweep,
             'Review a single tutorial design. Additional objects and parameter studies need a separate setup.')
    step = design.model == 'backward_step' and (project is None or template == 'backward-step-teaching')
    car = design.model == 'car_aero' and template == 'car-aero-tutorial'
    _require(step or car, 'Choose the Plan model matching the Backward-facing step or Car aerodynamics tutorial.')
    try:
        original = read_config(case)
        _require(original and original.solver_profile == 'simpleFoam-v2206' and original.geometry is None,
                 'Review the saved simpleFoam-v2206 tutorial settings in Project.')
        candidate = original.model_copy(deep=True)
        if step:
            _step(case, candidate, design.values)
        else:
            _car(case, candidate, design.values)
        profile = physics_presets(case)
        _require(profile['adapter'] == ('step' if step else 'planning') and not profile['issues'],
                 'Review the tutorial solver, turbulence model and boundary roles in the workspace.')
        if candidate == original:
            return {}
        updated = Configuration.model_validate(candidate.model_dump(mode='json'))
        files = plan_configuration(case, updated)
        _require(set(files) == {CONFIG_FILE, META_FILE}, 'Review geometry changes separately.')
        return files
    except (OSError, ValueError) as exc:
        raise HTTPException(422, 'Review the saved tutorial settings and native inputs in the workspace.') from exc
