"""Versioned engineering drafts shared by the workspace API and browser.

Preparation delegates to the explicit adapter, without physics defaults or AI.
"""
from __future__ import annotations

from contextlib import ExitStack
import difflib
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from typing import Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StrictInt, model_validator
from core import case_access
from core import plugin_workspace as store

CONFIG_FILE = '.prepfoam_configuration.json'
META_FILE = '.viscfd_metadata.json'
LIMIT = 1_000_000
ID = r'^[A-Za-z][A-Za-z0-9_]{0,79}$'


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class Parameter(Strict):
    value: JsonValue = None
    unit: str | None = Field(None, max_length=64)
    status: Literal['paper', 'derived', 'user', 'example', 'unknown'] = 'unknown'
    source: str | None = Field(None, max_length=1000)
    page: str | None = Field(None, max_length=80)
    note: str = Field('', max_length=2000)

    @model_validator(mode='after')
    def evidence(self):
        if self.status == 'unknown' and self.value is not None:
            raise ValueError('unknown parameters must have null values')
        if self.status != 'unknown' and self.value is None:
            raise ValueError('known parameters need a value')
        if self.status in ('paper', 'derived') and not self.source:
            raise ValueError('paper/derived parameters need a source')
        return self


class Component(Strict):
    name: str = Field(pattern=ID)
    object_id: str | None = Field(None, pattern=r'^[A-Za-z][A-Za-z0-9_]{0,159}$', exclude_if=lambda value: value is None)
    target: str | None = Field(None, max_length=128)
    parameters: dict[str, Parameter] = Field(default_factory=dict, max_length=100)


class Box(Strict):
    name: str = Field(pattern=ID)
    position_m: tuple[float, float, float]
    size_m: tuple[float, float, float]
    purpose: Literal['obstacle', 'combustible', 'visual'] = 'obstacle'

    @model_validator(mode='after')
    def dimensions(self):
        if any(not 0.0001 <= n <= 10000 for n in self.size_m) or any(abs(n) > 10000 for n in self.position_m):
            raise ValueError('Box dimensions/coordinates exceed the preview limits in metres')
        return self


class Geometry(Strict):
    units: Literal['m'] = 'm'
    boxes: list[Box] = Field(default_factory=list, max_length=500)
    domain_min_m: tuple[float, float, float]
    domain_max_m: tuple[float, float, float]

    @model_validator(mode='after')
    def bounds(self):
        if any(not 0 < b-a <= 20000 for a, b in zip(self.domain_min_m, self.domain_max_m)):
            raise ValueError('Invalid domain extents')
        if len({b.name for b in self.boxes}) != len(self.boxes):
            raise ValueError('Geometry names must be unique')
        for box in self.boxes:
            if any(p < lo or p+s > hi for p, s, lo, hi in zip(box.position_m, box.size_m, self.domain_min_m, self.domain_max_m)):
                raise ValueError('Box outside the declared preview domain')
        return self


class GeometryGroup(Strict):
    group_id: str = Field(pattern=ID)
    name: str = Field(min_length=1, max_length=80)
    member_ids: list[str] = Field(min_length=1, max_length=500)
    semantic_role: str | None = Field(None, pattern=ID)


class SolverSelection(Strict):
    capability_bundle: str | None = Field(None, max_length=100)
    fire_phase: Literal['startup', 'free_burn', 'suppression', 'regression'] | None = None


class InletFunction(Strict):
    patch: str = Field(pattern=ID)
    field: Literal['U'] = 'U'
    direction: Literal['positive_x'] = 'positive_x'
    spatial_profile: Literal['uniform', 'parabolic_y']
    temporal_profile: Literal['constant', 'table']
    time_values_s_mps: list[tuple[float, float]] = Field(min_length=1, max_length=16)
    origin_y_m: float
    height_m: float = Field(gt=0)
    source: Literal['example', 'user', 'native'] = 'user'

    @model_validator(mode='after')
    def valid_schedule(self):
        values = self.time_values_s_mps
        if values[0][0] != 0 or any(t < 0 or speed < 0 or speed > 10 for t, speed in values):
            raise ValueError('Inlet time table must start at 0 s with speeds in [0, 10] m/s')
        if any(values[i][0] <= values[i-1][0] for i in range(1, len(values))):
            raise ValueError('Inlet table times must be strictly increasing')
        if (self.temporal_profile == 'constant') != (len(values) == 1):
            raise ValueError('Constant inlet needs one time value; table inlet needs at least two')
        if self.spatial_profile == 'parabolic_y' and self.temporal_profile != 'table':
            raise ValueError('Parabolic inlet currently requires an explicit time table')
        return self


class FieldOutput(Strict):
    enabled: bool = Field(strict=True)
    interval_steps: int = Field(gt=0, strict=True)


class BackwardStep(Strict):
    template: Literal['backwardFacingStep2D-v2206']
    step_height_m: float = Field(gt=0, le=10, strict=True)
    cells: tuple[StrictInt, StrictInt, StrictInt, StrictInt, StrictInt, StrictInt]

    @model_validator(mode='after')
    def mesh_limits(self):
        a, b, c, d, upper, lower = self.cells
        if any(type(n) is not int or not 1 <= n <= 200 for n in self.cells) or (a+b+c+d)*upper+(c+d)*lower > 100000:
            raise ValueError('Step mesh requires six counts in [1,200] and <=100000 cells')
        return self


class RunExecution(Strict):
    target: Literal['local', 'remote', 'hpc'] = 'local'
    working_directory: str = Field('', max_length=4096, strict=True)
    cpu_processes: int = Field(1, ge=1, le=128, strict=True)
    double_precision: bool = Field(False, strict=True)
    gpu_enabled: bool = Field(False, strict=True)

    @model_validator(mode='after')
    def valid_directory(self):
        if any(char in self.working_directory for char in ('\0', '\n', '\r')):
            raise ValueError('Working directory must be a single path')
        return self


class GeometryBoundarySet(Strict):
    set_id: str = Field(pattern=ID)
    name: str = Field(min_length=1, max_length=80)
    geometry_revision: str = Field(pattern=r'^r[0-9]{6}$')
    face_ids: list[str] = Field(min_length=1, max_length=10000)
    role: Literal['wall', 'inlet', 'outlet', 'symmetry', 'movingWall']

    @model_validator(mode='after')
    def distinct_faces(self):
        if len(set(self.face_ids)) != len(self.face_ids) or any(not face or len(face) > 200 for face in self.face_ids):
            raise ValueError('Surface boundary sets require distinct bounded CAD face IDs')
        return self


from core.region_model import RegionModel


class Configuration(Strict):
    schema_version: Literal[1, 2] = 2
    solver_profile: str | None = Field(None, max_length=100)
    editor_origin: Literal['manual_box_v1', 'backward_step_v1'] | None = None
    backward_step: BackwardStep | None = None
    inlet_function: InletFunction | None = None
    solver_selection: SolverSelection | None = None
    field_output: FieldOutput | None = None
    run_execution: RunExecution | None = None
    geometry: Geometry | None = None
    geometry_groups: list[GeometryGroup] = Field(default_factory=list, max_length=100)
    geometry_boundary_sets: list[GeometryBoundarySet] = Field(default_factory=list, max_length=100)
    region_model: RegionModel | None = None
    intent: dict[str, Parameter] = Field(default_factory=dict, max_length=50)
    boundaries: list[Component] = Field(default_factory=list, max_length=200)
    materials: list[Component] = Field(default_factory=list, max_length=100)
    ignitors: list[Component] = Field(default_factory=list, max_length=100)
    sprinklers: list[Component] = Field(default_factory=list, max_length=100)
    monitors: list[Component] = Field(default_factory=list, max_length=100)
    surface_film: Component | None = None
    parameters: dict[str, Parameter] = Field(default_factory=dict, max_length=500)
    notes: list[str] = Field(default_factory=list, max_length=50)

    @model_validator(mode='before')
    @classmethod
    def versioned_groups(cls, data):
        if isinstance(data, dict) and data.get('schema_version') == 1 and 'geometry_groups' in data:
            raise ValueError('geometry_groups require schema_version 2')
        if isinstance(data, dict) and data.get('schema_version') == 1 and 'geometry_boundary_sets' in data:
            raise ValueError('geometry_boundary_sets require schema_version 2')
        return data

    @model_validator(mode='after')
    def validate_field_output(self):
        if self.field_output is not None and self.solver_profile not in ('pimpleFoam-v2206', 'buoyantPimpleFoam-v2206'):
            raise ValueError('Volume field-output scheduling is supported only for pimpleFoam-v2206 and buoyantPimpleFoam-v2206; no cadence was saved for this profile.')
        return self

    @model_validator(mode='after')
    def validate_solver_selection(self):
        selection = self.solver_selection
        if not selection:
            return self
        if not selection.capability_bundle and not selection.fire_phase:
            self.solver_selection = None
            return self
        if selection.fire_phase and not selection.capability_bundle:
            raise ValueError('solver_fire_phase requires solver_capability_bundle')
        if selection.capability_bundle:
            from core.solvers import get_solver
            preset = get_solver(self.solver_profile) if self.solver_profile else None
            if not preset or selection.capability_bundle not in preset.atomic_bundles:
                raise ValueError('solver_capability_bundle is not available in solver_profile')
        return self

    def model_dump(self, *args, **kwargs):
        data = super().model_dump(*args, **kwargs)
        if not self.geometry_boundary_sets:
            data.pop('geometry_boundary_sets', None)
        if self.schema_version == 1:
            data.pop('geometry_groups', None)
        if self.solver_selection is None:
            data.pop('solver_selection', None)
        if self.editor_origin is None:
            data.pop('editor_origin', None)
        if self.field_output is None:
            data.pop('field_output', None)
        if self.run_execution is None:
            data.pop('run_execution', None)
        if self.inlet_function is None:
            data.pop('inlet_function', None)
        if self.backward_step is None:
            data.pop('backward_step', None)
        if self.region_model is None:
            data.pop('region_model', None)
        return data

    @model_validator(mode='after')
    def identities(self):
        if self.geometry_boundary_sets:
            if self.schema_version != 2 or self.editor_origin:
                raise ValueError('CAD surface roles cannot replace managed box or step boundaries')
            if len({item.set_id for item in self.geometry_boundary_sets}) != len(self.geometry_boundary_sets):
                raise ValueError('Duplicate surface boundary set IDs')
            assigned = set()
            for item in self.geometry_boundary_sets:
                targets = {(item.geometry_revision, face) for face in item.face_ids}
                if assigned.intersection(targets):
                    raise ValueError('A CAD face cannot belong to multiple boundary sets in the same revision')
                assigned.update(targets)
            if len(assigned) > 20000:
                raise ValueError('Surface boundary assignments exceed the Case limit')
        if self.backward_step and (self.solver_profile != 'simpleFoam-v2206' or self.geometry is not None or self.inlet_function is not None or self.editor_origin != 'backward_step_v1'):
            raise ValueError('The step contract requires simpleFoam-v2206/backward_step_v1 and its native topology; boxes and function inlets are unsupported')
        if self.backward_step:
            for key in ('max_iterations', 'write_interval'):
                parameter = self.parameters.get(key)
                if parameter and parameter.value is not None and (type(parameter.value) is not int or not 1 <= parameter.value <= 200000):
                    raise ValueError(f'{key} must be an integer in [1,200000] iterations')
        inlet = self.inlet_function
        if inlet:
            if self.solver_profile != 'pimpleFoam-v2206' or not self.geometry:
                raise ValueError('Inlet functions require a pimpleFoam-v2206 rectangular domain')
            boundary = next((row for row in self.boundaries if row.name == inlet.patch), None)
            if not boundary or boundary.target != 'xmin' or boundary.parameters.get('role', Parameter()).value != 'inlet':
                raise ValueError('Inlet function patch must be the +X inlet on xmin')
            nominal = boundary.parameters.get('velocity')
            if not nominal or nominal.unit != 'm/s' or nominal.value != [inlet.time_values_s_mps[-1][1], 0, 0]:
                raise ValueError('Inlet velocity must record the final mean speed in m/s')
            ymin, ymax = self.geometry.domain_min_m[1], self.geometry.domain_max_m[1]
            if not math.isclose(inlet.origin_y_m, ymin, abs_tol=1e-9) or not math.isclose(inlet.height_m, ymax-ymin, abs_tol=1e-9):
                raise ValueError('Inlet origin and height must match the saved Y domain')
            end = self.parameters.get('end_time')
            if end and isinstance(end.value, (int, float)) and inlet.time_values_s_mps[-1][0] > end.value:
                raise ValueError('Inlet table extends beyond end_time')
            cells = self.parameters.get('mesh_cells')
            if cells and isinstance(cells.value, list) and len(cells.value) == 3 and all(type(n) is int for n in cells.value):
                if cells.value[1] * cells.value[2] > 1024:
                    raise ValueError('Inlet face sampling is limited to 1024 points')
        if self.schema_version == 1 and self.geometry_groups:
            raise ValueError('geometry_groups require schema_version 2')
        if self.geometry_groups:
            known = {box.name for box in self.geometry.boxes} if self.geometry else set()
            if len({group.group_id for group in self.geometry_groups}) != len(self.geometry_groups):
                raise ValueError('Duplicate geometry group IDs')
            owned = set()
            for group in self.geometry_groups:
                if len(set(group.member_ids)) != len(group.member_ids):
                    raise ValueError(f'Duplicate members in geometry group {group.group_id}')
                if any(member not in known for member in group.member_ids):
                    raise ValueError(f'Unknown geometry member in group {group.group_id}')
                if owned.intersection(group.member_ids):
                    raise ValueError(f'Geometry member belongs to multiple groups: {group.group_id}')
                owned.update(group.member_ids)
        group_ids = {group.group_id for group in self.geometry_groups}
        for material in self.materials:
            if self.schema_version == 2 and material.target and material.target.startswith('group:') and material.target[6:] not in group_ids:
                raise ValueError(f'Unknown material target group: {material.target}')
        for key in ('materials', 'ignitors', 'sprinklers', 'monitors', 'boundaries'):
            items = getattr(self, key)
            if len({i.name for i in items}) != len(items):
                raise ValueError(f'Duplicate {key} names')
        object_ids = [item.object_id for key in ('materials', 'ignitors', 'sprinklers', 'monitors', 'boundaries')
                      for item in getattr(self, key) if item.object_id]
        if self.surface_film and self.surface_film.object_id:
            object_ids.append(self.surface_film.object_id)
        if len(object_ids) != len(set(object_ids)):
            raise ValueError('Duplicate engineering object IDs')
        if len(encode(self)) > LIMIT:
            raise ValueError('Configuration exceeds 1 MB')
        return self


def encode(value):
    if isinstance(value, BaseModel):
        value = value.model_dump(mode='json')
    return json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + '\n'


def safe_path(case, name):
    relative = Path(name)
    if relative.is_absolute() or not relative.parts or any(p in ('.', '..') for p in name.split('/')) or '\\' in name:
        store.fail(403, 'path_denied', 'Use a relative Case input path.')
    path = case
    for part in relative.parts:
        path = path / part
        if path.is_symlink() or (path.exists() and not path.is_dir() and (not path.is_file() or path.stat().st_nlink != 1)):
            store.fail(403, 'link_denied', 'Symlinks, hardlinked files and special files are not writable or clonable inputs.')
    return path


def editable(name):
    if name == 'freeform.scad':
        return True
    parts = name.split('/')
    return (2 <= len(parts) <= 3 and parts[0] in ('0', '0.orig', 'system', 'constant')
            and 'polyMesh' not in parts and all(re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', p) for p in parts[1:]))


def boundary_data_name(name):
    return bool(re.fullmatch(
        r'constant/boundaryData/[A-Za-z][A-Za-z0-9_]*/(?:points|(?:0|[1-9]\d*)(?:\.\d+)?(?:e[+-]?\d+)?/U)', name))


def configured_boundary_data_names(config):
    inlet = config.inlet_function if config else None
    if not inlet or config.solver_profile != 'pimpleFoam-v2206' or inlet.spatial_profile != 'parabolic_y':
        return set()
    prefix = f'constant/boundaryData/{inlet.patch}'
    return {prefix + '/points', *(f'{prefix}/{format(t, ".15g")}/U' for t, _ in inlet.time_values_s_mps)}


def readable_managed_boundary_data(case, name):
    if not boundary_data_name(name):
        return False
    receipt = safe_path(case, '.prepfoam/preparation.json')
    if not receipt.is_file():
        return name in configured_boundary_data_names(read_config(case))
    if receipt.stat().st_size > 1_000_000:
        return False
    try:
        files = json.loads(receipt.read_text()).get('native_files', {})
    except (OSError, ValueError, TypeError):
        return False
    return isinstance(files, dict) and name in files


def read_config(case):
    p = safe_path(case, CONFIG_FILE)
    return Configuration.model_validate_json(p.read_text()) if p.exists() else None


def selected_solver_workflow(config, previous):
    if config.solver_selection is None:
        return previous
    workflow = solver_profile_workflow(config, previous)
    selection = config.solver_selection
    if selection.capability_bundle:
        workflow['capability_bundle'] = selection.capability_bundle
    if selection.fire_phase:
        workflow['fire_phase'] = selection.fire_phase
    return workflow


def solver_profile_workflow(config, previous):
    from core.solvers import get_solver
    preset = get_solver(config.solver_profile) if config.solver_profile else None
    workflow = {**(previous or {}), 'profile': config.solver_profile,
            'application': preset.application if preset else None,
            'openfoam_version': preset.openfoam_version if preset else None,
            'transient': preset.transient if preset else None,
            'description': preset.description if preset else None}
    workflow.pop('capability_bundle', None)
    workflow.pop('fire_phase', None)
    return workflow


def snapshot_workflow(config):
    output = config.field_output
    return {'enabled': output.enabled, 'interval': output.interval_steps} if output else {'enabled': False, 'interval': 100}


def step_mesh_geometry_fingerprint(config):
    return hashlib.sha256(encode(config.backward_step).encode()).hexdigest() if config and config.backward_step else None


def step_mesh_file_fingerprints(case):
    from core.blockmesh_import import sha256_file
    return {name: sha256_file(safe_path(Path(case), 'constant/polyMesh/' + name))
            for name in ('points', 'faces', 'owner', 'neighbour', 'boundary')}


def step_mesh_status(case, config=None, *, publishing=False):
    from core.blockmesh_import import STATE_PATH, _poly_mesh_exists, sha256_file
    case = Path(case)
    config = config if config is not None else read_config(case)
    if not config or not config.backward_step:
        return None
    status = {'status': 'absent' if not _poly_mesh_exists(case) else 'stale', 'qualified_to_run': False}
    state_path = safe_path(case, STATE_PATH.as_posix())
    try:
        state = json.loads(state_path.read_text()) if state_path.is_file() else {}
        receipt_path = state.get('last_mesh_manifest')
        if not receipt_path:
            return status
        receipt = json.loads(safe_path(case, receipt_path).read_text())
        proof = receipt.get('managed_step_mesh') or {}
        check = receipt.get('check_mesh') or {}
        if (not proof or check.get('mesh_ok') is not True or check != state.get('last_check_mesh')
                or any(type(check.get(key)) is not int or check[key] <= 0 for key in ('points', 'cells'))
                or proof != state.get('managed_step_mesh')):
            return status
        if proof.get('job_id'):
            from core import jobs
            job = jobs.get(proof['job_id'])
            if (not job or Path(job.case_path).resolve() != case.resolve()
                    or job.extra.get('kind') != 'plugin-blockmesh' or job.extra.get('cancel_requested')
                    or (job.extra.get('managed_admission') is True and (job.managed_admission or {}).get('stop_reason'))
                    or not (job.status == 'done' and job.return_code == 0
                            or publishing and job.status == 'running' and not job.extra.get('cancel_requested'))):
                return status
        matches = (config.solver_profile == 'simpleFoam-v2206'
                   and proof['geometry_fingerprint'] == step_mesh_geometry_fingerprint(config)
                   and _poly_mesh_exists(case) and proof['mesh_sha256'] == step_mesh_file_fingerprints(case)
                   and receipt['source_fingerprint'] == proof['recipe_sha256']['system/blockMeshDict']
                   and proof['recipe_sha256'] == {name: sha256_file(safe_path(case, name))
                       for name in ('system/blockMeshDict', 'system/topoSetDict', 'system/createPatchDict')
                       if safe_path(case, name).is_file()})
        return {**status, 'status': 'current' if matches else status['status'],
                'receipt': receipt_path, 'geometry_fingerprint': proof['geometry_fingerprint'],
                'source_fingerprint': receipt['source_fingerprint'], 'mesh_fingerprint': proof['mesh_fingerprint'],
                'check_mesh': receipt['check_mesh']}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return status


def reconcile_step_mesh_workflow(case, workflow, config=None, mesh_status=None):
    config = config if config is not None else read_config(case)
    if not config or not config.backward_step:
        return workflow
    status = mesh_status if mesh_status is not None else step_mesh_status(case, config)
    geometry = {**(workflow.get('geometry') or {})}
    params = {**(geometry.get('params') or {}), 'mesh_pending': status['status'] != 'current',
              'managed_mesh': status}
    if status['status'] == 'current':
        from core.blockmesh_import import _poly_mesh_patch_catalog
        patches = _poly_mesh_patch_catalog(Path(case))
        geometry.update(mesh_kind='blockMesh', mesh_path=str(Path(case) / 'constant/polyMesh'),
                        nodes=status['check_mesh']['points'], tets=status['check_mesh']['cells'],
                        patches=[row['name'] for row in patches])
        params['mesh_boundary_patches'] = patches
    return {**workflow, 'geometry': {**geometry, 'params': params},
            'configurationStatus': {**(workflow.get('configurationStatus') or {}),
                'mesh': status['status'], 'runnable': False}}


def hydrate_workflow(case, workflow):
    config = read_config(case)
    if config is None:
        return workflow
    workflow = reconcile_step_mesh_workflow(case, workflow, config)
    return {**workflow,
            'configurationDraft': config.model_dump(mode='json'),
            'snapshots': snapshot_workflow(config),
            'runExecution': (config.run_execution or RunExecution()).model_dump(mode='json'),
            'solverConfig': selected_solver_workflow(config, workflow.get('solverConfig')),
            'managedGeometryGroups': [group.model_dump(mode='json') for group in config.geometry_groups]}


def read_document(case):
    config = read_config(case)
    from core.case_preparation import preparation_status
    preparation = preparation_status(case, config)
    generated = preparation['status'] == 'native_generated'
    return {'schema_version': 1, 'configuration': config.model_dump(mode='json') if config else None,
            'stage': 'native_generated' if generated else 'configuration_draft' if config else 'not_managed',
            'qualification': 'not_runtime_validated' if generated else 'not_prepared', 'execution': 'not_executed',
            'preparation': preparation, 'mesh': step_mesh_status(case, config),
            'note': 'Saved intentions are not generated dictionaries, material regions, film or run qualification.'}


def block_draft_execution(case):
    if safe_path(Path(case), CONFIG_FILE).is_file():
        if read_document(Path(case))['stage'] == 'native_generated':
            store.fail(409, 'managed_execution_not_enabled', 'Native input preparation does not authorize this solver or geometry execution path.')
        store.fail(409, 'configuration_not_prepared', 'This versioned draft has not been translated and validated for computation. Preview/save is supported; meshing and solving require a later explicit preparation workflow.')


def require_managed_blockmesh(case):
    case = Path(case)
    config = read_config(case)
    if config is None:
        return False
    from core.case_preparation import ADAPTERS, preparation_status, profile_data
    status = preparation_status(case, config)
    profile = next((p for p in profile_data().profiles if p.profile_id == config.solver_profile), None)
    if status['status'] != 'native_generated' or not profile or profile.adapter not in ADAPTERS or status['adapter'] != profile.adapter:
        store.fail(409, 'configuration_not_prepared', 'Current native inputs, adapter and configuration must match before this bounded mesh task.', preparation=status)
    return True


def geometry_artifacts(geometry):
    source = ['// Generated from versioned geometry parameters. Coordinates are metres.']
    modules = []
    for b in geometry.boxes:
        source.append(f'module {b.name}() {{ translate({json.dumps(b.position_m)}) cube({json.dumps(b.size_m)}); }}\n{b.name}();')
        x, y, z = b.position_m
        primitive = {'kind': 'cube', 'size': b.size_m, 'center': False,
                     'matrix': [1, 0, 0, x, 0, 1, 0, y, 0, 0, 1, z, 0, 0, 0, 1]}
        modules.append({'name': b.name, 'entity_id': b.name, 'role': b.purpose, 'label': b.name,
                        'primitives': [primitive], 'stl_url': None})
    return '\n'.join(source) + '\n', modules


def geometry_preview(config):
    if not config.geometry or not config.geometry.boxes:
        return {'status': 'not_requested', 'modules': []}
    from core.config import settings
    source, modules = geometry_artifacts(config.geometry)
    executable = settings.prepfoam_openscad_cmd
    if not shutil.which(executable):
        store.fail(503, 'dependency_unavailable', 'Configured OpenSCAD is unavailable. Configuration can still be saved without geometry changes.')
    # Execute only compiler-owned numeric box grammar, never caller SCAD or uploaded code.
    with tempfile.TemporaryDirectory(prefix='workbench-geometry-') as tmp:
        p = Path(tmp); (p / 'preview.scad').write_text(source)
        try:
            result = subprocess.run([executable, '-o', str(p / 'preview.csg'), str(p / 'preview.scad')],
                cwd=p, env={**os.environ, 'QT_QPA_PLATFORM': 'offscreen'}, capture_output=True, text=True, timeout=25)
        except subprocess.TimeoutExpired:
            store.fail(504, 'geometry_timeout', 'OpenSCAD preview exceeded 25 seconds; no AI recovery or Case writes.')
        except OSError:
            store.fail(503, 'geometry_start_failed', 'Could not launch configured OpenSCAD.')
        output = p / 'preview.csg'
        if result.returncode or not output.is_file() or not output.stat().st_size or 'ERROR:' in result.stderr:
            store.fail(422, 'geometry_preview_failed', 'OpenSCAD rejected the deterministic geometry.', diagnostics=result.stderr[-4000:])
        return {'status': 'validated_preview', 'source_sha256': hashlib.sha256(source.encode()).hexdigest(),
                'csg_sha256': hashlib.sha256(output.read_bytes()).hexdigest(), 'modules': modules,
                'validation': 'OpenSCAD CSG export only; no mesh, overlap or CFD quality certification.'}


def validate_geometry_boundary_sets(case, config):
    if not config.geometry_boundary_sets:
        return
    before = read_config(case)
    previous = {item.set_id: item.model_dump() for item in before.geometry_boundary_sets} if before else {}
    changed = [item for item in config.geometry_boundary_sets if item.model_dump() != previous.get(item.set_id)]
    if not changed:
        return
    from core.case_paths import safe_case_file
    active = safe_case_file(case, 'geometry/active.json')
    if not active.is_file():
        store.fail(422, 'geometry_boundary_targets', 'Adopt a CAD revision before assigning surface roles.')
    revision = json.loads(active.read_text()).get('revision')
    if any(item.geometry_revision != revision for item in changed):
        store.fail(409, 'geometry_boundary_revision', 'Geometry changed. Review surface targets before saving.')
    entities = safe_case_file(case, f'geometry/revisions/{revision}/entity-map.json')
    if not entities.is_file():
        store.fail(422, 'geometry_boundary_targets', 'Current CAD face topology is unavailable.')
    known = {face['id'] for face in json.loads(entities.read_text()).get('faces', []) if face.get('entity_kind') == 'cad_face'}
    if any(set(item.face_ids) - known for item in changed):
        store.fail(422, 'geometry_boundary_targets', 'Boundary targets must reference current CAD faces.')


def plan_configuration(case, config, *, rebuild_geometry=False):
    validate_geometry_boundary_sets(case, config)
    metadata_path = safe_path(case, META_FILE)
    meta = json.loads(metadata_path.read_text()) if metadata_path.exists() else {}
    workflow = meta.setdefault('workflow', {})
    old = read_config(case)
    if old and not rebuild_geometry and old.model_dump(exclude={'run_execution'}) == config.model_dump(exclude={'run_execution'}):
        workflow['configurationDraft'] = config.model_dump(mode='json')
        workflow['runExecution'] = (config.run_execution or RunExecution()).model_dump(mode='json')
        return {CONFIG_FILE: encode(config), META_FILE: encode(meta)}
    workflow.update(caseName=case.name, configurationDraft=config.model_dump(mode='json'), jobId=None)
    if config.solver_selection is not None:
        workflow['solverConfig'] = selected_solver_workflow(config, workflow.get('solverConfig'))
    elif config.solver_profile != (old.solver_profile if old else None) or (old and old.solver_selection is not None):
        workflow['solverConfig'] = solver_profile_workflow(config, workflow.get('solverConfig')) if config.solver_profile else None
    workflow['snapshots'] = snapshot_workflow(config)
    workflow['runExecution'] = (config.run_execution or RunExecution()).model_dump(mode='json')
    workflow['managedGeometryGroups'] = [group.model_dump(mode='json') for group in config.geometry_groups]
    workflow['configurationStatus'] = {'saved': True, 'dictionaries': 'stale_or_not_generated',
        'mesh': 'stale_or_not_generated', 'regions': 'not_generated', 'inspection': 'stale', 'runnable': False}
    if old and old.geometry and config.geometry is None:
        store.fail(422, 'geometry_removal_unsupported', 'Omit no existing geometry: retain it or replace with a reviewed geometry preview.')
    changes = {CONFIG_FILE: encode(config)}
    if config.backward_step:
        geometry_changed = rebuild_geometry or old is None or old.backward_step != config.backward_step
        if geometry_changed or not workflow.get('geometry'):
            h = config.backward_step.step_height_m
            geometry = workflow.setdefault('geometry', {})
            geometry.update(case_path=str(case), case_name=case.name, success=True, mesh_kind='blockMesh',
                domain=[180*h, 9*h, h], stack=[180*h, 9*h, h])
            for key, default in (('mesh_path', ''), ('nodes', 0), ('tets', 0), ('patches', [])):
                geometry.setdefault(key, default)
            geometry.setdefault('params', {}).update(source='blockmesh', mesh_pending=True,
                domain_bounds={'min': [-130*h, 0, 0], 'max': [50*h, 9*h, h]},
                topology='backwardFacingStep2D-v2206', modules=[])
        workflow['configurationStatus']['mesh'] = ('stale_or_not_generated'
            if workflow['geometry'].get('params', {}).get('mesh_pending', True) else 'unchanged_geometry')
    elif config.editor_origin == 'manual_box_v1' and config.geometry is not None and not config.geometry.boxes:
        g = config.geometry
        workflow['geometry'] = {'case_path': str(case), 'case_name': case.name, 'success': True,
            'mesh_path': '', 'nodes': 0, 'tets': 0, 'patches': [],
            'domain': [b-a for a, b in zip(g.domain_min_m, g.domain_max_m)],
            'stack': [b-a for a, b in zip(g.domain_min_m, g.domain_max_m)], 'mesh_kind': 'blockMesh',
            'params': {'source': 'blockmesh', 'mesh_pending': True,
                'domain_bounds': {'min': g.domain_min_m, 'max': g.domain_max_m}, 'modules': []}}
    elif config.geometry is not None and (rebuild_geometry or old is None or old.geometry != config.geometry):
        source, modules = geometry_artifacts(config.geometry)
        group_by_member = {member: group for group in config.geometry_groups for member in group.member_ids}
        for module in modules:
            group = group_by_member.get(module['entity_id'])
            if group:
                module['group_id'] = group.group_id
                module['semantic_role'] = group.semantic_role
        g = config.geometry
        bounds_min = [min(b.position_m[i] for b in g.boxes) for i in range(3)] if g.boxes else list(g.domain_min_m)
        bounds_max = [max(b.position_m[i]+b.size_m[i] for b in g.boxes) for i in range(3)] if g.boxes else list(g.domain_max_m)
        workflow['geometry'] = {'case_path': str(case), 'case_name': case.name, 'success': True,
            'mesh_path': '', 'nodes': 0, 'tets': 0, 'patches': [m['name'] for m in modules],
            'domain': [b-a for a, b in zip(g.domain_min_m, g.domain_max_m)],
            'stack': [b-a for a, b in zip(bounds_min, bounds_max)], 'mesh_kind': 'snappyHexMesh',
            'params': {'source': 'openscad', 'mesh_pending': True, 'preview_mode': 'quick', 'scad_code': source,
                'preview_bounds': {'min': bounds_min, 'max': bounds_max},
                'domain_bounds': {'min': g.domain_min_m, 'max': g.domain_max_m},
                'L': g.domain_max_m[0]-g.domain_min_m[0], 'W': g.domain_max_m[1]-g.domain_min_m[1],
                'H': g.domain_max_m[2]-g.domain_min_m[2], 'modules': modules}}
        meta['openscad'] = {'scad_path': str(case / 'freeform.scad'), 'modules': modules}
        changes['freeform.scad'] = source
    elif workflow.get('geometry'):
        workflow['geometry'].setdefault('params', {})['mesh_pending'] = True
        group_by_member = {member: group for group in config.geometry_groups for member in group.member_ids}
        for module in workflow['geometry'].get('params', {}).get('modules', []):
            group = group_by_member.get(module.get('entity_id') or module.get('name'))
            module['group_id'] = group.group_id if group else None
            module['semantic_role'] = group.semantic_role if group else None
    meta['workflow'] = reconcile_step_mesh_workflow(case, workflow, config)
    changes[META_FILE] = encode(meta)
    return changes


def file_plan(case, files):
    if not 1 <= len(files) <= 20 or sum(len(v.encode()) for v in files.values()) > LIMIT:
        store.fail(413, 'file_limit', 'At most 20 text inputs and 1 MB per transaction.')
    for name, text in files.items():
        if not editable(name):
            store.fail(403, 'input_denied', 'Only bounded text dictionaries under 0/system/constant and freeform.scad are editable.', name=name)
        safe_path(case, name)
        if '\x00' in text or (name != 'freeform.scad' and re.search(r'#|\b(?:libs|code|coded\w*|systemCall)\b', text)):
            store.fail(422, 'executable_input_denied', 'Includes, dynamic code and libraries are not allowed in this data-only interface.', name=name)
    config = read_config(case) or Configuration(notes=['Advanced inputs saved as a draft; execution not authorized by file editing.'])
    plan = plan_configuration(case, config)
    plan.update(files)
    if 'freeform.scad' in files:
        meta = json.loads(plan[META_FILE]); meta['workflow'].setdefault('geometry', {}).setdefault('params', {})['source_preview_stale'] = True
        plan[META_FILE] = encode(meta)
    return plan


def diff(case, files):
    result = []
    for name, content in sorted(files.items()):
        path = safe_path(case, name)
        old = path.read_text() if path.exists() else ''
        if len(old.encode()) > LIMIT:
            store.fail(413, 'input_too_large', 'Existing input exceeds edit limit.', name=name)
        result.append({'name': name, 'before_sha256': hashlib.sha256(old.encode()).hexdigest(),
            'after_sha256': hashlib.sha256(content.encode()).hexdigest() if content is not None else None,
            'operation': 'remove' if content is None else 'write',
            'diff': ''.join(difflib.unified_diff(old.splitlines(True), (content or '').splitlines(True), fromfile=name, tofile=name))[:16000]})
    return result


def check_input_baseline(case, expected_inputs):
    for name, expected in expected_inputs.items():
        path = safe_path(case, name)
        current = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        if current != expected or (expected is None and path.exists()):
            store.fail(409, 'native_input_conflict',
                'An input changed during native preparation. Preserve the external edit and preview again.',
                name=name, expected_sha256=expected, current_sha256=current)


def commit_files(case, files, operation_id, guard_hashes=None, *, expected_inputs=None):
    """Journal before writes; cooperating readers lock. Not crash-atomic filesystem IO."""
    check_input_baseline(case, expected_inputs or {})
    snapshot = store.db_path().parent / 'configuration-snapshots' / operation_id
    snapshot.mkdir(parents=True, mode=0o700)
    before = {}; staged = {}; created_dirs = []
    for i, (name, text) in enumerate(files.items()):
        path = safe_path(case, name)
        before[name] = path.read_text() if path.exists() else None
        if text is not None:
            staged[name] = snapshot / f'{i}.new'
            staged[name].write_text(text)
    (snapshot / 'before.json').write_text(encode(before))
    applied = []
    try:
        def check_guards():
            for guarded_name, expected in (guard_hashes or {}).items():
                guarded = safe_path(case, guarded_name)
                if not guarded.is_file() or hashlib.sha256(guarded.read_bytes()).hexdigest() != expected:
                    store.fail(409, 'native_adoption_stale', 'A reviewed native input changed before settings commit.', name=guarded_name)
            # A successful write advances only its own baseline, never an editor's.
            remaining = dict(expected_inputs or {})
            for name in applied:
                remaining[name] = hashlib.sha256(files[name].encode()).hexdigest() if files[name] is not None else None
            check_input_baseline(case, remaining)
        check_guards()
        for name, text in files.items():
            check_guards()
            path = safe_path(case, name)
            current = path.read_text() if path.exists() else None
            if current != before[name]:
                store.fail(409, 'external_input_conflict', 'A Case input changed after planning. Review the external edit before regenerating.', name=name)
            if text is None:
                if path.is_file():
                    remove_input(case, name)
            else:
                if not path.parent.exists():
                    path.parent.mkdir(parents=True); created_dirs.append(path.parent)
                replace_input(case, name, staged[name].read_bytes())
            applied.append(name)
        check_guards()
    except Exception:
        conflict_during_rollback = False
        for name in reversed(applied):
            path = safe_path(case, name)
            expected = files[name]
            if (path.exists() if expected is None else not path.exists() or path.read_bytes() != expected.encode()):
                conflict_during_rollback = True
                continue
            if before[name] is None:
                path.unlink()
            else:
                replace_input(case, name, before[name].encode())
        for path in reversed(created_dirs):
            if not any(path.iterdir()):
                path.rmdir()
        if conflict_during_rollback:
            store.fail(409, 'rollback_conflict', 'An external edit arrived during rollback. Workbench preserved it; inspect the snapshot and Case files.')
        raise


def replace_input(case, name, content):
    fd = os.open(case, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    temp = '.workbench-' + uuid.uuid4().hex
    try:
        for part in Path(name).parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd); fd = child
        with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd), 'wb') as stream:
            stream.write(content); stream.flush(); os.fsync(stream.fileno())
        os.replace(temp, Path(name).name, src_dir_fd=fd, dst_dir_fd=fd)
        os.fsync(fd)
    finally:
        try:
            os.unlink(temp, dir_fd=fd)
        except FileNotFoundError:
            pass
        os.close(fd)


def remove_input(case, name):
    fd = os.open(case, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in Path(name).parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd); fd = child
        os.unlink(Path(name).name, dir_fd=fd)
        os.fsync(fd)
    finally:
        os.close(fd)


def operate(identity, request):
    case = store.resolve_case(request['case_id'])
    key = identity + ':' + request['request_id']
    with case_access.case_lock(case):
        with store.db() as c:
            old = store.get(c, 'operation', key)
            legacy_creation = store.get(c, 'creation', key)
        if legacy_creation:
            store.fail(409, 'request_id_conflict', 'Request ID already used to create a template Case.')
        if old:
            if old['request'] != request:
                store.fail(409, 'request_id_conflict', 'Same request_id requires identical contents.')
            return {**old, 'status': 'unknown'} if old['status'] == 'started' else old
        case_access.check_revision(case, request['expected_revision']); case_access.check_idle(case)
        action = request['action']; kind = action['kind']
        expected_inputs = {}
        if kind == 'apply_settings_proposal':
            from core.settings_suggestions import prepare_application
            suggestion, candidate, expected_inputs = prepare_application(identity, request)
            config = Configuration.model_validate(candidate)
            files = plan_configuration(case, config)
            if 'freeform.scad' in files:
                store.fail(409, 'geometry_review_required', 'Settings application cannot change geometry source. Use its manual preview.')
        elif kind == 'save_case_configuration':
            config = Configuration.model_validate(action['configuration'])
            files = plan_configuration(case, config)
        elif kind == 'edit_case_inputs':
            files = file_plan(case, action['files'])
        elif kind == 'prepare_case':
            from core.case_preparation import plan
            from core.project_environment import stored, teaching_profile
            if not stored(case) and teaching_profile(case):
                store.fail(409, 'environment_required', 'Review and bind the teaching Case environment before preparing native inputs.')
            expected_inputs = {}
            files, preparation = plan(case, action.get('approved_overwrites'), expected_inputs=expected_inputs)
        elif kind == 'adopt_native_values':
            from core.native_value_adoption import plan, planned_writes
            candidate, adoption, native_hashes = plan(case)
            files = planned_writes(case, candidate, native_hashes) if not request.get('preview') else {}
        else:
            store.fail(422, 'unsupported_action', 'No configuration executor for this action.')
        changes = diff(case, files)
        if request.get('preview'):
            if kind in ('save_case_configuration', 'apply_settings_proposal'):
                if 'freeform.scad' in files:
                    evidence = geometry_preview(config)
                elif config.backward_step:
                    evidence = {'status': 'step_settings_only', **config.backward_step.model_dump(mode='json'),
                        'validation': 'Versioned step definition only; native files and mesh remain pending reviewed preparation.'}
                elif config.editor_origin == 'manual_box_v1' and config.geometry and not config.geometry.boxes:
                    evidence = {'status': 'blockmesh_domain', 'domain_min_m': config.geometry.domain_min_m,
                        'domain_max_m': config.geometry.domain_max_m,
                        'validation': 'Parameters only; blockMesh has not been run or checked.'}
                else:
                    evidence = {'status': 'unchanged_geometry' if config.geometry else 'not_requested'}
            elif kind == 'prepare_case':
                evidence = preparation
            elif kind == 'adopt_native_values':
                evidence = adoption
            else:
                evidence = {'status': 'stored_text_only'}
            preview_id = str(uuid.uuid4())
            with store.db() as c:
                store.put(c, 'configuration-preview', preview_id, {'identity': identity, 'case_id': request['case_id'],
                    'revision': request['expected_revision'], 'action': {k:v for k,v in action.items() if k != 'preview_id'},
                    'files_digest': hashlib.sha256(encode(files).encode()).hexdigest(), 'evidence': evidence, 'at': time.time()})
                if kind == 'adopt_native_values':
                    stored = store.get(c, 'configuration-preview', preview_id)
                    stored['native_hashes'] = native_hashes
                    store.put(c, 'configuration-preview', preview_id, stored)
            result = {'status': 'not_executed', 'preview_id': preview_id, 'changes': changes, 'geometry': evidence,
                    'expected_revision': request['expected_revision'], 'case_id': request['case_id'],
                    'request': request, 'identity_id': identity, 'at': time.time()}
            if kind == 'prepare_case':
                result['preparation'] = preparation
            if kind == 'adopt_native_values':
                result['adoption'] = adoption
            with store.db() as c:
                store.put(c, 'operation', key, result)
            return result
        with store.db() as c:
            preview = store.get(c, 'configuration-preview', action.get('preview_id', ''))
        clean_action = {k: v for k, v in action.items() if k != 'preview_id'}
        geometry_changed = kind == 'save_case_configuration' and 'freeform.scad' in files
        if (geometry_changed or kind in ('edit_case_inputs', 'prepare_case', 'adopt_native_values')) and (not preview or preview['identity'] != identity or
                preview['case_id'] != request['case_id'] or preview['revision'] != request['expected_revision'] or
                preview['action'] != clean_action):
            store.fail(409, 'preview_required', 'Preview this exact input and revision first.')
        if kind == 'prepare_case' and preview.get('files_digest') != hashlib.sha256(encode(files).encode()).hexdigest():
            store.fail(409, 'preparation_preview_stale', 'Generator, rules or installation evidence changed. Preview again.')
        if kind == 'adopt_native_values' and (preview.get('native_hashes') != native_hashes or
                preview['evidence'] != adoption):
            store.fail(409, 'native_adoption_stale', 'Native inputs or supported values changed after review. Preview again.')
        op = {'operation_id': str(uuid.uuid4()), 'identity_id': identity, 'case_id': request['case_id'], 'request': request,
            'status': 'started', 'at': time.time(), 'changes': changes,
            'transaction': 'cooperative_lock_with_compensating_rollback; crash may require snapshot recovery'}
        with store.db() as c:
            store.put(c, 'operation', key, op)
        try:
            if kind == 'apply_settings_proposal':
                from core import interaction_sessions as interaction
                binding = request['interaction']
                interaction.require_settings_display(identity, binding, request['case_id'], request['expected_revision'], action['draft_hash'])
            commit_files(case, files, op['operation_id'], native_hashes if kind == 'adopt_native_values' else None,
                expected_inputs=expected_inputs if kind in ('prepare_case', 'apply_settings_proposal') else None)
            op.update(status='applied', revision=case_access.revision(case), persisted=read_document(case), committed_at=time.time())
        except Exception as exc:
            detail = exc.detail if isinstance(getattr(exc, 'detail', None), dict) else {}
            op.update(status='failed' if case_access.revision(case) == request['expected_revision'] else 'partial_failure',
                      error=detail.get('code', type(exc).__name__),
                      recovery='Inspect the operation and snapshot before retrying with a new ID.')
        if kind == 'apply_settings_proposal':
            op.update(suggestion_request_id=suggestion['suggestion_request_id'], proposal_digest=suggestion['proposal_digest'],
                      before_after=suggestion['proposal']['changes'], native_files_updated=False, mesh_run=False, solver_run=False,
                      configuration_saved=True if op['status'] == 'applied' else False if op['status'] == 'failed' else None,
                      native_status='stale_or_not_generated' if op['status'] == 'applied' else 'not_certified')
        with store.db() as c:
            if kind == 'apply_settings_proposal':
                from core.settings_suggestions import record_application
                record_application(c, suggestion, op)
            store.put(c, 'operation', key, op)
        return op


def clone_boundary_data_inputs(source, candidates):
    present = {path.relative_to(source).as_posix() for path in candidates
               if path.relative_to(source).as_posix().startswith('constant/boundaryData/')}
    required = configured_boundary_data_names(read_config(source))
    if not present and not (required and safe_path(source, '0/U').is_file()):
        return set()
    if not required or present != required or any(not boundary_data_name(name) for name in required):
        store.fail(422, 'clone_dependency_unsupported',
            'Resolve unsupported or missing function inlet dependencies before cloning inputs.',
            missing=sorted(required - present), unsupported=sorted(present - required))
    return required


def create(identity, request):
    root = Path(store.workspace()['root']); root.mkdir(parents=True, exist_ok=True)
    case = root / request['name']; key = identity + ':' + request['request_id']
    source = store.resolve_case(request['source_case_id']) if request.get('source_case_id') else None
    include_mesh = bool(request.get('include_mesh'))
    with ExitStack() as stack:
        for path in sorted({case, source} - {None}):
            stack.enter_context(case_access.case_lock(path))
        with store.db() as c:
            previous = store.get(c, 'operation', key)
            legacy_creation = store.get(c, 'creation', key)
        if legacy_creation:
            store.fail(409, 'request_id_conflict', 'Request ID already used to create a template Case.')
        if previous:
            if previous['request'] != request:
                store.fail(409, 'request_id_conflict', 'Request ID already used.')
            return {**previous, 'status': 'unknown'} if previous['status'] == 'started' else previous
        if case.exists() or case.is_symlink():
            store.fail(409, 'case_exists', 'No existing Case is overwritten.')
        if source:
            case_access.check_revision(source, request['source_revision']); case_access.check_idle(source)
        operation = {'operation_id': str(uuid.uuid4()), 'identity_id': identity, 'request': request, 'at': time.time(), 'status': 'started'}
        with store.db() as c:
            store.put(c, 'operation', key, operation)
        try:
            with tempfile.TemporaryDirectory(prefix='.draft-', dir=root) as temp:
                staging = Path(temp) / 'case'; staging.mkdir()
                skipped = []
                if source:
                    total = 0
                    from core.simulation_plan import PLAN_FILE
                    candidates = [source / name for name in (CONFIG_FILE, META_FILE, 'freeform.scad', PLAN_FILE) if (source / name).exists()]
                    for directory in ('0', '0.orig', 'system', 'constant'):
                        base = safe_path(source, directory)
                        for current, dirs, names in os.walk(base, followlinks=False):
                            if any((Path(current) / n).is_symlink() for n in dirs + names):
                                store.fail(403, 'link_denied', 'Source inputs contain symlinks.')
                            if not include_mesh:
                                dirs[:] = [d for d in dirs if d != 'polyMesh']
                            candidates.extend(Path(current) / n for n in names)
                            if len(candidates) > 2000:
                                store.fail(413, 'clone_limit', 'Too many input files.')
                    licenses = source / 'LICENSES'
                    if licenses.exists():
                        if licenses.is_symlink() or not licenses.is_dir():
                            store.fail(403, 'link_denied', 'Source license directory is not a regular directory.')
                        for current, dirs, names in os.walk(licenses, followlinks=False):
                            if any((Path(current) / n).is_symlink() for n in dirs + names):
                                store.fail(403, 'link_denied', 'Source licenses contain symlinks.')
                            candidates.extend(Path(current) / n for n in names)
                        if (source / 'README.md').is_file():
                            candidates.append(source / 'README.md')
                    boundary_data = clone_boundary_data_inputs(source, candidates)
                    for path in sorted(candidates):
                        relative = path.relative_to(source).as_posix()
                        if path.is_symlink():
                            store.fail(403, 'link_denied', 'Source contains symlinks; explicitly resolve inputs before cloning.')
                        if not path.is_file():
                            continue
                        if relative in boundary_data or (include_mesh and relative.startswith(('0/', '0.orig/', 'constant/', 'system/'))) or relative.startswith('LICENSES/') or (relative == 'README.md' and licenses.is_dir()) or editable(relative) or relative in (CONFIG_FILE, META_FILE, PLAN_FILE):
                            safe_path(source, relative)
                            total += path.stat().st_size
                            if total > (128_000_000 if include_mesh else 10_000_000):
                                store.fail(413, 'clone_limit', 'Selected inputs exceed the bounded copy limit.')
                            destination = staging / relative; destination.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copyfile(path, destination)
                        else:
                            if len(skipped) < 50:
                                skipped.append(relative)
                from core.tutorial_projects import TUTORIAL_KEYS, install_tutorial
                tutorial_workflow = None
                if request.get('preset') in TUTORIAL_KEYS:
                    tutorial_workflow = install_tutorial(staging, request['preset'])
                    config = read_config(staging)
                    if config is None:
                        raise ValueError('Tutorial configuration is missing')
                elif request.get('preset') == 'backward-step-teaching':
                    from core.rans_step import example_configuration
                    config = Configuration.model_validate(example_configuration())
                    (staging / 'LICENSES').mkdir(exist_ok=True)
                    from core.harness_context import HARNESS_ROOT
                    shutil.copyfile(HARNESS_ROOT / 'common/backward_step_COPYING', staging / 'LICENSES/OpenFOAM-v2206-COPYING')
                    (staging / 'README.md').write_text('Stock OpenCFD v2206 backwardFacingStep2D SST teaching setup. Settings only; review Properties and controlled native preparation. Uniform mesh grading; no convergence, y+ or reattachment validation. See LICENSES/OpenFOAM-v2206-COPYING.\n')
                elif request.get('preset') == 'channel-teaching':
                    from core.channel_teaching import configuration as channel_configuration
                    config = channel_configuration(request['teaching_variant'])
                else:
                    config = read_config(staging) or Configuration()
                # Copy scientific inputs, never old Case identity, URLs, jobs or embedded workflow paths.
                (staging / META_FILE).write_text(encode({'schema_version': '1', 'case_name': case.name, 'workflow': {'caseName': case.name}}))
                for name, text in plan_configuration(staging, config, rebuild_geometry=True).items():
                    (staging / name).write_text(text.replace(str(staging), str(case)))
                meta = json.loads((staging / META_FILE).read_text())
                meta['workflow']['caseName'] = case.name
                if tutorial_workflow:
                    meta['workflow'].update(tutorial_workflow)
                if config.solver_profile:
                    meta['workflow']['solverConfig'] = selected_solver_workflow(
                        config, solver_profile_workflow(config, None))
                if config.geometry or config.backward_step:
                    meta['workflow']['geometry']['case_name'] = case.name
                if isinstance(meta['workflow'].get('geometry'), dict):
                    meta['workflow']['geometry'].update(case_path=str(case), case_name=case.name)
                (staging / META_FILE).write_text(encode(meta))
                from core.case_guide import write_initial_guide
                write_initial_guide(staging, name=case.name, case_path=str(case))
                (staging / '.prepfoam/creation-receipt.json').write_text(
                    encode({'operation_id': operation['operation_id']}))
                if source:
                    case_access.check_revision(source, request['source_revision'])
                    from core.simulation_plan import read_plan
                    if read_plan(source)['revision'] != read_plan(staging)['revision']:
                        store.fail(409, 'plan_changed_during_clone', 'Source Simulation Plan changed during cloning; retry from its current version.')
                os.rename(staging, case)
            from core.project_diagrams import status as diagram_status
            record = {**store.bind_case(case),'documentation':diagram_status(case)}
            operation.update(status='applied', **record, revision=case_access.revision(case), committed_at=time.time(),
                copy_policy={'mesh': 'copied_unverified' if include_mesh else 'excluded', 'results': 'excluded',
                             'runtime_validation': 'not_inherited', 'state_identity': 'new', 'symlinks': 'reject',
                             'external_dependencies': 'supported_function_inlet_copied; other_external_inputs_not_resolved',
                             'omitted_sample': skipped}, persisted=read_document(case))
        except Exception as exc:
            operation.update(status='partial_failure' if case.exists() else 'failed', error=getattr(exc, 'detail', type(exc).__name__))
        with store.db() as c:
            store.put(c, 'operation', key, operation)
        return operation
