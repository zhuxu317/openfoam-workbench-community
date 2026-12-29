"""Solver stage endpoints — solver selection, controlDict / BC overrides,
and background `gmshToFoam → fireFoam` execution.

The pipeline is broken into in-process Python steps (case bootstrap,
controlDict edit, boundary-type fix, BC rewrite) and shelled-out steps
(`gmshToFoam`, `fireFoam`) — the latter need OpenFOAM's runtime env.
Everything writes to a single combined log file in the case directory.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from math import exp, sqrt
from pathlib import Path
from typing import Literal, cast
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, model_validator

from api.initial import (
    InitialConditions,
    apply_uniform as ic_apply_uniform,
    write_set_fields_dicts as ic_write_set_fields_dicts,
)
from core import jobs
from core.solver_sources import (
    SOURCE_FILES,
    SourceReadRequest,
    SourceWriteRequest,
    SourcePropertiesRequest,
    SourceFileResponse,
    solver_profile_for_case,
    source_path,
    source_revision,
    source_properties,
    apply_source_properties,
    validated_source_write,
    write_source as write_solver_source,
    _foam_entry,
    _foam_block,
    _replace_entry,
    _replace_block_entry,
    _number,
)
from core.case_paths import DEFAULT_CASES_ROOT, validate_case_path
from core.solver_source_catalog import (
    catalog_for_context as _catalog_for_context,
    related_source_editable as _related_source_editable,
    related_source_language as _related_source_language,
)
from core.solver_field_catalog import boundary_field_catalog as _boundary_field_catalog, change_boundary_type, mesh_patch_fields
from core.case_fields import field_time, native_regions
from core.case_access import revision as input_revision
from core.input_changes import record_write
from core.navigation_advice import advisor_enabled, section_advice
from core.foam_boundary import (
    _boundary_patch_type_map,
    _field_patch_entries,
    _field_patch_selectors,
    _foam_top_blocks,
    _ui_boundary_type,
)
from core.case_validation import record_validation, validation_status
from core.config import PROJECT_ROOT, settings
from core.fds_sprinklers import extract_fds_sprinklers
from core.gas_chemistry import FuelSpecies, install_single_step_gas_chemistry
from core.harness_context import load_selection, surface_film_plan
from core.firefoam_v2306 import (
    PHYSICS_ZONE_TYPES,
    REQUIRED_FILM_FIELDS,
    audit_fm_v2306_case,
    detect_firefoam_profile,
    surface_film_interface_audit,
    write_mesh_plan,
)
from core.fire_acceptance import evaluate_source_off_gate, suppression_gate_status
from core.source_boundaries import (
    BurnerSourceConfig,
    apply_surface_fuel_sources,
    boundary_patch_names,
    effective_mass_flow,
)
from core.solvers import (
    DEFAULT_FIRE_PROFILE,
    FM_CHARRING_RACK_BUNDLE,
    FM_V2306_TUTORIAL,
    get_solver,
    legacy_solver,
    shell_prefix,
)
from core.solver_catalog import (
    navigation_payload,
    physics_model_catalog_payload,
    solver_context_payload,
    solver_list_payload,
)
from core.solver_execution import (
    SolverLaunchValidationError,
    apply_legacy_control_overrides,
    validate_solver_launch,
)
from core.solver_pipeline import (
    SolverPipelineConfig,
    build_solver_execution_plan,
    build_solver_pipeline_context,
    solver_invocation as _solver_invocation,
    parallel_decomposition_invocations as _parallel_decomposition_invocations,
    parallel_reconstruction_invocations as _parallel_reconstruction_invocations,
    solver_job_metadata,
    validation_control_entries as _validation_control_entries,
)
from core.solver_runtime import latest_solver_log as _latest_solver_log
from core.suppression_rti import predict_activation
from core.solver_pause import update_stop_at
from core.physical_model_status import physical_model_readiness, runtime_status_from_log
from core.solver_parallel import (
    missing_decomposed_region_restart_fields as _missing_decomposed_region_restart_fields,
    parallel_resume_decomposition_error as _parallel_resume_decomposition_error,
)
from core.suppression_rendering import (
    effective_activation_time as _effective_activation_time,
    foam_vector as _foam_vector,
    normalised_direction as _normalised_direction,
    render_reacting_cloud as _render_reacting_cloud,
    validate_sprinkler as _validate_sprinkler,
)
from core.surface_film import (
    SURFACE_FILM_AXIS_GROUPS as _SURFACE_FILM_AXIS_GROUPS,
    film_field as _film_field,
    normalise_film_boundary_coupling as _normalise_film_boundary_coupling,
    surface_film_orientation_groups as _surface_film_orientation_groups,
    surface_film_zone_sources as _surface_film_zone_sources,
    mapping_quality_from_log as _mapping_quality_from_log,
    mesh_quality_from_log as _mesh_quality_from_log,
    surface_film_topology_from_log as _surface_film_topology_from_log,
    surface_film_readiness_projection as _surface_film_readiness_projection,
    surface_orientation_from_patch as _surface_orientation_from_patch,
    film_checkmesh_registry_only_failure as _film_checkmesh_registry_only_failure,
    last_int as _last_int,
)
from core.solver_job_views import (
    all_jobs_payload,
    case_residuals_payload,
    job_log_payload,
    job_residual_payload,
    job_status_payload,
    tail_log as _tail,
)
from openfoam_dict import format_openfoam_dictionary

router = APIRouter(prefix="/solver", tags=["solver"])

FOAM_BASHRC = str(Path(settings.prepfoam_openfoam_root) / "etc/bashrc")
_SOLVER_RUNTIME = threading.local()
RTI_MODEL_SOURCE = PROJECT_ROOT / "openfoam" / "RTIModel"
RTI_MODEL_LIBRARY = "libprepFoamRTIModel.so"
DEFAULT_TUTORIAL = Path(
    settings.prepfoam_openfoam_root
) / "tutorials/combustion/fireFoam/LES/smallPoolFire3D"
CASES_ROOT = DEFAULT_CASES_ROOT
REWRITE_BCS_SCRIPT = PROJECT_ROOT / "scripts" / "_rewrite_bcs.py"
PYROLYSIS_TUTORIAL = Path(
    settings.prepfoam_openfoam_root
) / "tutorials/combustion/fireFoam/LES/simplePMMApanel"
PHYSICS_METADATA = ".prepfoam_physics.json"
CASE_METADATA = ".viscfd_metadata.json"
_POLYMESH_FINGERPRINT_CACHE: dict[Path, tuple[tuple[tuple[str, int, int], ...], dict]] = {}


class ControlDictOverrides(BaseModel):
    application: str = "fireFoam"
    start_from: Literal["firstTime", "latestTime", "startTime"] = "latestTime"
    start_time: float = 0.0
    end_time: float = 0.05
    delta_t: float = 0.001
    write_control: Literal["timeStep", "runTime", "adjustable", "adjustableRunTime", "cpuTime"] = "adjustable"
    write_interval: float = 0.05
    purge_write: int = 0
    write_format: Literal["ascii", "binary"] = "binary"
    write_precision: int = 6
    adjust_time_step: bool = True
    max_co: float = 0.6
    max_di: float = 0.25
    max_delta_t: float = 0.1


class FirePhysicalModelOverrides(BaseModel):
    radiative_fraction: float | None = Field(None, ge=0, le=1)
    gravity: tuple[float, float, float] | None = None
    provenance: str = Field("", max_length=1000)

    @model_validator(mode="after")
    def require_provenance(self):
        if (
            self.radiative_fraction is not None or self.gravity is not None
        ) and not self.provenance.strip():
            raise ValueError("physical-model overrides require provenance")
        return self


class BCValueOverride(BaseModel):
    """Per-patch field value override (e.g. inlet T or U).

    Applied AFTER the default BC rewrite — overwrites just the listed fields.
    """
    patch: str
    field: str                       # 'T', 'U', 'p_rgh' ...
    bc_type: str                     # 'fixedValue', 'inletOutlet', 'noSlip' ...
    value: str                       # raw OpenFOAM-syntax value, e.g. "(0 0.05 0)" or "300"


class SprinklerHead(BaseModel):
    name: str = Field(..., pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    enabled: bool = True
    position: tuple[float, float, float]
    direction: tuple[float, float, float] = (0.0, 0.0, -1.0)
    activation_mode: Literal[
        "scheduled", "rti_predicted", "rti_runtime", "live_temperature"
    ] = "scheduled"
    activation_time: float = Field(0.0, ge=0)
    response_time_index: float = Field(50.0, gt=0, le=1000)
    activation_temperature: float = Field(341.15, ge=273.15, le=1000)
    ambient_temperature: float = Field(293.15, ge=200, le=373.15)
    conduction_factor: float = Field(0.0, ge=0, le=10)
    predicted_activation_time: float | None = Field(None, ge=0)
    design_gas_temperature: float = Field(473.15, ge=200, le=4000)
    design_gas_velocity: float = Field(2.0, gt=0, le=200)
    prediction_horizon: float = Field(300.0, gt=0, le=100_000)
    rti_prediction_note: str = Field("", max_length=1000)
    feedback_interval: float = Field(1.0, gt=0, le=60)
    triggered_activation_time: float | None = Field(None, ge=0)
    duration: float = Field(30.0, gt=0)
    flow_input_mode: Literal["mass_flow", "k_factor"] = "mass_flow"
    operating_pressure_bar: float | None = Field(None, gt=0, le=1000)
    k_factor_lpm_bar_sqrt: float | None = Field(None, gt=0, le=1000)
    mass_flow_rate: float = Field(0.1, gt=0, le=10)
    injection_velocity: float = Field(8.0, gt=0, le=100)
    cone_inner_angle: float = Field(0.0, ge=0, lt=89)
    cone_outer_angle: float = Field(55.0, gt=0, lt=89)
    droplet_min_diameter: float = Field(2.0e-4, gt=0)
    droplet_max_diameter: float = Field(1.2e-3, gt=0)
    droplet_mean_diameter: float = Field(5.0e-4, gt=0)
    volume_median_diameter: float | None = Field(None, gt=0, le=0.02)
    distribution_spread: float = Field(2.5, gt=0)
    parcels_per_injector: int = Field(4000, ge=100, le=2_000_000)
    water_temperature: float = Field(300.0, ge=273.15, le=373.15)
    parameter_status: Literal[
        "source_backed", "user_supplied", "illustrative_default", "unknown"
    ] = "unknown"
    profile_id: str = Field("", max_length=200)
    profile_provenance: str = Field("", max_length=1000)

    @model_validator(mode="after")
    def derive_engineering_inputs(self):
        if self.flow_input_mode == "k_factor":
            if self.operating_pressure_bar is None or self.k_factor_lpm_bar_sqrt is None:
                raise ValueError(
                    "k-factor flow requires operating_pressure_bar and "
                    "k_factor_lpm_bar_sqrt"
                )
            litres_per_minute = (
                self.k_factor_lpm_bar_sqrt * sqrt(self.operating_pressure_bar)
            )
            self.mass_flow_rate = litres_per_minute / 60.0
        if self.volume_median_diameter is not None:
            if "droplet_mean_diameter" not in self.model_fields_set:
                self.droplet_mean_diameter = self.volume_median_diameter
            if "droplet_min_diameter" not in self.model_fields_set:
                self.droplet_min_diameter = self.volume_median_diameter * 0.35
            if "droplet_max_diameter" not in self.model_fields_set:
                self.droplet_max_diameter = self.volume_median_diameter * 3.0
        if not (
            self.droplet_min_diameter <= self.droplet_mean_diameter
            <= self.droplet_max_diameter
        ):
            raise ValueError("droplet diameters must satisfy min <= mean <= max")
        return self


class SuppressionConfig(BaseModel):
    enabled: bool = True
    wall_interaction: Literal["rebound", "stick", "escape"] = "rebound"
    surface_film: bool = False
    sprinklers: list[SprinklerHead] = Field(default_factory=list)


BurnerSource = BurnerSourceConfig


class RTISample(BaseModel):
    time: float = Field(..., ge=0)
    gas_temperature: float = Field(..., ge=200, le=4000)
    gas_velocity: float = Field(..., ge=0, le=200)


class RTIPredictionRequest(BaseModel):
    response_time_index: float = Field(50.0, gt=0, le=1000)
    activation_temperature: float = Field(341.15, ge=273.15, le=1000)
    ambient_temperature: float = Field(293.15, ge=200, le=373.15)
    conduction_factor: float = Field(0.0, ge=0, le=10)
    samples: list[RTISample] = Field(..., min_length=2, max_length=200_000)


class SolverRequest(BaseModel):
    case_path: str = Field(..., description="Absolute path to the OpenFOAM case directory")
    bootstrap_template: bool = True
    control_dict: ControlDictOverrides | None = None
    physical_model: FirePhysicalModelOverrides | None = None
    bc_overrides: list[BCValueOverride] = []
    patch_types: dict[str, Literal["wall", "patch", "symmetry", "empty"]] = Field(
        default_factory=dict
    )
    initial: InitialConditions | None = None
    suppression: SuppressionConfig | None = None
    sources: list[BurnerSource] = Field(default_factory=list, max_length=100)
    solver_profile: str | None = None
    normalized_context: dict | None = Field(None, description="Confirmed normalized solver/physics context used by the Run page")
    capability_bundle: str | None = None
    fire_phase: Literal["startup", "free_burn", "suppression", "regression"] | None = None
    # parallel decomposition (1 = serial, current behaviour). Anything > 1
    # writes decomposeParDict, runs decomposePar, mpirun, reconstructPar.
    n_procs: int = Field(1, ge=1, le=128)
    # Execution metadata is accepted alongside the legacy local request shape.
    # Remote/HPC dispatch remains an explicit future adapter; local is the safe default.
    execution_target: Literal["local", "remote", "hpc"] = "local"
    working_directory: str | None = Field(None, max_length=1000)
    double_precision: bool = False
    gpu_enabled: bool = False
    # Resume an existing run from its latestTime. When true the pipeline
    # forces startFrom=latestTime + stopAt=endTime in controlDict and
    # skips bootstrap/gmshToFoam/BC-rewrite/setFields (already applied).
    # For parallel runs decomposePar is skipped only when the existing
    # processor decomposition exactly matches n_procs; in-flight time data
    # must never be read with a different MPI size.
    resume: bool = False
    # backwards-compat (the old short form still accepted)
    end_time: float | None = None
    write_interval: float | None = None


class JobResponse(BaseModel):
    job_id: str
    status: str
    log_path: str
    case_path: str


class SolverContextResponse(BaseModel):
    case_path: str
    solver: dict
    physics: dict
    resolvedPhysicsContext: dict
    solverConfig: dict
    profile: str | None = None


class StatusResponse(BaseModel):
    job_id: str
    status: str
    return_code: int | None = None
    log_tail: str = ""
    error: str | None = None
    execution: dict | None = None


class PhysicsMeshZone(BaseModel):
    name: str = Field(..., pattern=r"^[A-Za-z][A-Za-z0-9_.-]*$")
    zone_type: Literal[
        "ignitor_inlet",
        "gas_solid_interface",
        "flame_spread_path",
        "fire_plume",
        "spray_cone",
        "film_receiver",
    ]
    target_cell_size_m: float = Field(..., gt=0)
    smallest_feature_m: float | None = Field(None, gt=0)
    patches: list[str] = Field(default_factory=list, max_length=200)
    bounds: tuple[tuple[float, float, float], tuple[float, float, float]] | None = None
    provenance: str = Field(..., min_length=1, max_length=2000)


class PhysicsMeshPlanRequest(BaseModel):
    case_path: str
    zones: list[PhysicsMeshZone] = Field(..., min_length=1, max_length=100)


class SourceOffGateRequest(BaseModel):
    free_burn_case_path: str
    suppression_case_path: str
    pilot_off_time_s: float = Field(..., ge=0)
    evaluation_end_time_s: float = Field(..., gt=0)
    minimum_mean_hrr_w: float = Field(..., ge=0)
    minimum_final_hrr_w: float = Field(..., ge=0)
    minimum_retention_fraction: float = Field(..., ge=0, le=2)
    provenance: str = Field(..., min_length=1, max_length=2000)

    @model_validator(mode="after")
    def validate_window(self):
        if self.evaluation_end_time_s <= self.pilot_off_time_s:
            raise ValueError("evaluation end must be after pilot cutoff")
        return self


class RelatedSourceCatalogRequest(BaseModel):
    case_path: str
    context: str = Field(..., pattern=r"^[A-Za-z0-9_.:-]+$")


class RelatedSourceItem(BaseModel):
    relative_path: str
    label: str
    group: str
    editable: bool
    description: str = ""
    path: str | None = None
    role: str = ""
    source: str = ""
    status: Literal["present", "missing", "generated", "unsupported"] = "present"
    generatedBy: str | None = None
    relatedModelId: str | None = None


class RelatedSourceCatalogResponse(BaseModel):
    context: str
    files: list[RelatedSourceItem]


class BoundaryTypeParameter(BaseModel):
    name: str
    shape: Literal['scalar', 'vector']


class BoundaryTypeOption(BaseModel):
    type: str
    parameters: list[BoundaryTypeParameter]


class BoundaryFieldItem(BaseModel):
    internal_field: str | None = None
    field: str
    relative_path: str
    field_class: str | None = None
    patch_type: str | None = None
    summary: str = ""
    status: Literal["present", "missing", "unsupported"]
    reason: str = ""
    editable: bool = False
    source: str = "native"
    region: str = ""
    time_name: str = "0"
    dimensions: str | None = None
    required: bool = False
    selector: str | None = None
    selector_kind: Literal['explicit', 'group', 'pattern'] | None = None
    line: int | None = None
    source_revision: str | None = None
    entries: list[dict[str, str]] = Field(default_factory=list)
    raw_block: str | None = None
    truncated: bool = False
    type_choices: list[BoundaryTypeOption] = Field(default_factory=list)


class BoundaryFieldsRequest(RelatedSourceCatalogRequest):
    region: str = Field('', pattern=r'^[A-Za-z0-9_.-]*$', max_length=100)
    time_name: str | None = Field(None, max_length=100)
    inspect_patch: bool = False


class BoundaryFieldCatalogResponse(BaseModel):
    context: str
    patch: str = ""
    fields: list[BoundaryFieldItem]
    region: str = ''
    time_name: str | None = None
    regions: list[str] = Field(default_factory=list)
    patches: list[dict] = Field(default_factory=list)
    input_revision: str | None = None


class BoundaryTypeChange(BaseModel):
    case_path: str
    patch: str = Field(pattern=r'^[A-Za-z0-9_][A-Za-z0-9_.-]*$', max_length=100)
    region: str = Field('', pattern=r'^[A-Za-z0-9_.-]*$', max_length=100)
    time_name: Literal['0', '0.orig']
    relative_path: str = Field(min_length=1, max_length=500)
    expected_revision: str = Field(pattern=r'^[a-f0-9]{64}$')
    source_revision: str = Field(pattern=r'^[a-f0-9]{64}$')
    new_type: str = Field(pattern=r'^[A-Za-z][A-Za-z0-9_]*$', max_length=100)
    values: dict[str, str] = Field(default_factory=dict, max_length=8)
    preview_id: str | None = Field(None, pattern=r'^[a-f0-9]{64}$')

    @model_validator(mode='after')
    def bound_values(self):
        if any(len(key) > 100 or len(value) > 200 for key, value in self.values.items()):
            raise ValueError('Boundary parameter exceeds the length limit')
        return self


class CaseNavigationResponse(BaseModel):
    schemaVersion: int
    registryVersion: int = 1
    casePath: str
    nodes: list[dict]
    fileRefs: list[dict]
    compatibility: dict = Field(default_factory=dict)


class RelatedSourceReadRequest(RelatedSourceCatalogRequest):
    relative_path: str = Field(..., min_length=1, max_length=500)


class RelatedSourceWriteRequest(RelatedSourceReadRequest):
    content: str = Field(..., min_length=1, max_length=2_000_000)
    revision: str


class RelatedSourceFileResponse(BaseModel):
    relative_path: str
    label: str
    path: str
    content: str
    revision: str
    editable: bool
    language: str
    description: str = ""
    properties: dict = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class PyrolysisMaterial(BaseModel):
    name: str = Field("PMMA", pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    rho: float = Field(1114.7, gt=0)
    cp: float = Field(1462.0, gt=0)
    kappa: float = Field(0.135, gt=0)
    pre_exponential_factor: float = Field(1.2e6, gt=0)
    activation_temperature: float = Field(11300.57, gt=0)
    critical_temperature: float = Field(400.0, gt=0)
    thickness: float = Field(0.0234, gt=0)
    layers: int = Field(8, ge=2, le=40)
    incident_heat_flux: float = Field(60000.0, ge=0)


class PyrolysisValidationRequest(BaseModel):
    case_name: str = Field(
        "pyrolysis_pmma_validation",
        pattern=r"^[A-Za-z][A-Za-z0-9_.-]{1,80}$",
    )
    material: PyrolysisMaterial = Field(default_factory=PyrolysisMaterial)
    end_time: float = Field(120.0, gt=0, le=3000)
    delta_t: float = Field(0.5, gt=0, le=10)
    write_interval: float = Field(10.0, gt=0)
    overwrite: bool = False


class PyrolysisValidationResponse(BaseModel):
    case_name: str
    case_path: str
    workflow_patch: dict
    physical_model: dict
    setup_log: str


class SuppressionPreviewRequest(BaseModel):
    suppression: SuppressionConfig


class FDSSprinklerImportRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=10_000_000)


class SurfaceFilmPrepareRequest(BaseModel):
    case_path: str
    patches: list[str] = Field(default_factory=list, max_length=100)
    use_harness_profile: bool = False
    profile_id: str | None = Field(None, max_length=200)
    thickness: float = Field(0.001, gt=0, le=0.02)
    bounds: tuple[
        tuple[float, float, float],
        tuple[float, float, float],
    ] | None = None
    normal: tuple[float, float, float] | None = None
    normal_tolerance: float = Field(0.05, gt=0, le=1)
    exclude_normal: tuple[float, float, float] | None = None
    exclude_normal_tolerance: float = Field(1.0, gt=0, le=1)
    meshing_strategy: Literal[
        "single_zone", "axis_split_no_downward", "connected_carrier_zones"
    ] = "single_zone"

    @model_validator(mode="after")
    def validate_bounds(self):
        if not self.patches and not self.use_harness_profile:
            raise ValueError("surface film requires patches or use_harness_profile=true")
        if self.bounds and any(
            upper <= lower for lower, upper in zip(*self.bounds)
        ):
            raise ValueError("surface-film bounds require min < max on every axis")
        if self.normal and sum(component * component for component in self.normal) <= 0:
            raise ValueError("surface-film normal must be non-zero")
        if self.exclude_normal and sum(
            component * component for component in self.exclude_normal
        ) <= 0:
            raise ValueError("surface-film exclude_normal must be non-zero")
        if self.meshing_strategy == "axis_split_no_downward" and (
            self.normal or self.exclude_normal
        ):
            raise ValueError(
                "axis_split_no_downward defines its own directional face groups"
            )
        return self


@router.post("/suppression/preview")
def preview_suppression(req: SuppressionPreviewRequest) -> dict:
    active = [head for head in req.suppression.sprinklers if head.enabled]
    return {
        "active": req.suppression.enabled and bool(active),
        "sprinkler_count": len(active),
        "activation_times": {
            head.name: _effective_activation_time(head) for head in active
        },
        "surface_film_requested": req.suppression.surface_film,
        "reacting_cloud_properties": _render_reacting_cloud(req.suppression),
    }


@router.post("/suppression/import-fds")
def import_fds_sprinklers(req: FDSSprinklerImportRequest) -> dict:
    imported = extract_fds_sprinklers(req.content)
    return {
        **imported.model_dump(mode="json"),
        "prepfoam_sprinklers": [
            sprinkler.prepfoam_patch() for sprinkler in imported.sprinklers
        ],
    }


@router.post("/suppression/rti-predict")
def predict_rti_activation(req: RTIPredictionRequest) -> dict:
    samples = [
        (row.time, row.gas_temperature, row.gas_velocity)
        for row in req.samples
    ]
    try:
        return predict_activation(
            samples,
            response_time_index=req.response_time_index,
            activation_temperature=req.activation_temperature,
            ambient_temperature=req.ambient_temperature,
            conduction_factor=req.conduction_factor,
        )
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.get("/suppression/capabilities")
def suppression_capabilities(case_path: str) -> dict:
    case = _case_under_root(case_path)
    film = _surface_film_readiness(case)
    plan = surface_film_plan(case, list(_boundary_patch_type_map(case)))
    return {
        "case_path": str(case),
        "gas_cloud_coupling": True,
        "rti_prediction": True,
        "rti_runtime_model": True,
        "rti_runtime_library": RTI_MODEL_LIBRARY,
        "closed_loop_activation": True,
        "closed_loop_method": (
            "Serial segmented fireFoam run with live T/U probes and an RTI thermal-link controller"
        ),
        "closed_loop_parallel": False,
        "closed_loop_resume": False,
        "surface_film": {**film, "harness_plan": plan},
    }


@router.post("/suppression/surface-film/prepare")
def prepare_surface_film(req: SurfaceFilmPrepareRequest) -> dict:
    case = _case_under_root(req.case_path)
    plan = surface_film_plan(case, list(_boundary_patch_type_map(case)))
    if req.use_harness_profile:
        if not plan:
            raise HTTPException(409, "The active Case harness has no surface-film profile")
        if req.profile_id and req.profile_id != plan.get("profile_id"):
            raise HTTPException(409, "The requested surface-film profile is not active for this Case")
        if not plan["patches"]:
            raise HTTPException(
                422,
                "The active surface-film profile found no matching receiver wall Patch in the current mesh",
            )
    patches = req.patches or (plan or {}).get("patches") or []
    thickness = req.thickness
    meshing_strategy = req.meshing_strategy
    profile_id = req.profile_id
    if req.use_harness_profile and plan:
        thickness = float(plan["thickness"])
        meshing_strategy = plan["meshing_strategy"]
        profile_id = plan.get("profile_id")
    return _prepare_surface_film_region(
        case,
        patches,
        thickness,
        bounds=req.bounds,
        normal=req.normal,
        normal_tolerance=req.normal_tolerance,
        exclude_normal=req.exclude_normal,
        exclude_normal_tolerance=req.exclude_normal_tolerance,
        meshing_strategy=meshing_strategy,
        setup_profile=profile_id,
        profile_plan=plan if req.use_harness_profile else None,
    )


# --- catalogue --------------------------------------------------------------

@router.get("/list")
def list_solvers() -> dict:
    return solver_list_payload()


@router.get("/context", response_model=SolverContextResponse)
def solver_context(case_path: str) -> SolverContextResponse:
    """Return the saved Case's normalized solver/physics context for Run."""
    case = _case_under_root(case_path)
    return SolverContextResponse(case_path=str(case), **solver_context_payload(case))


@router.get("/physics-models")
def physics_models() -> dict:
    """Return the backend-owned physics vocabulary and semantic file metadata."""
    return physics_model_catalog_payload()


@router.get('/runtimes')
def configured_openfoam_runtimes() -> dict:
    from core.openfoam_compatibility import runtime_inventory
    return runtime_inventory()


@router.get('/runtime-catalog')
def runtime_solver_catalog(case_path: str) -> dict:
    from core.runtime_solver_catalog import runtime_solver_catalog_payload
    return {**runtime_solver_catalog_payload(_case_under_root(case_path)), 'requested_case_path': case_path}


@router.get('/runtime-compatibility')
def inspect_openfoam_runtime(case_path: str, runtime_id: str) -> dict:
    from core.openfoam_compatibility import case_compatibility, probe_runtime, version_name
    case = _case_under_root(case_path)
    context = solver_context_payload(case)
    declared = case_compatibility(case, context['solver'])
    runtime = probe_runtime(runtime_id, declared['application'])
    matches = declared['distribution'] == 'openfoam-com' and declared['declared_version'] != 'unknown' and declared['declared_version'] == version_name(runtime['version'])
    return {'case': declared, 'runtime': runtime, 'version_match': matches,
            'status': 'identity_matches' if matches and runtime['status'] == 'identity_verified' else 'needs_review',
            'execution_verified': False}


@router.get("/navigation", response_model=CaseNavigationResponse)
def case_navigation(case_path: str, request: Request, advise_sections: bool = False) -> CaseNavigationResponse:
    """Return registry-driven tree nodes and safe, read-only file references."""
    case = _case_under_root(case_path)
    payload = navigation_payload(case)
    region = next(node for node in payload['nodes'] if node['id'] == 'regions_interfaces')
    evidence = region['sectionEvidence']
    evidence['advisorAvailable'] = advisor_enabled() and bool(evidence['facts']['application'])
    if advise_sections and request.headers.get('X-Workbench-UI') == '1':
        region['codexAdvice'] = section_advice(evidence)
    return CaseNavigationResponse(**payload)


@router.get("/capability-status")
def capability_status(
    case_path: str,
    solver_profile: str = DEFAULT_FIRE_PROFILE,
    capability_bundle: str | None = None,
) -> dict:
    requested = Path(case_path).expanduser().resolve()
    case = (
        requested
        if requested == Path(get_solver(DEFAULT_FIRE_PROFILE).bootstrap_tutorial_path).resolve()
        else _case_under_root(case_path)
    )
    profile = get_solver(solver_profile)
    if profile is None:
        raise HTTPException(404, f"unknown solver capability profile: {solver_profile}")
    result = {
        "case_path": str(case),
        "profile": profile.key,
        "application": profile.application,
        "openfoam_version": profile.openfoam_version,
        "available": profile.available(),
        "capabilities": list(profile.capabilities),
        "atomic_bundles": list(profile.atomic_bundles),
        "detected_profile": (
            detect_firefoam_profile(case) if profile.application == "fireFoam" else profile.key
        ),
    }
    if capability_bundle:
        if capability_bundle not in profile.atomic_bundles:
            raise HTTPException(422, f"{profile.key} does not provide {capability_bundle}")
        result["bundle_audit"] = audit_fm_v2306_case(case, capability_bundle)
    return result


@router.post("/physics-mesh-plan")
def set_physics_mesh_plan(req: PhysicsMeshPlanRequest) -> dict:
    case = _case_under_root(req.case_path)
    return write_mesh_plan(case, [zone.model_dump(mode="json") for zone in req.zones])


@router.post("/free-burn-gate")
def evaluate_free_burn_gate(req: SourceOffGateRequest) -> dict:
    free_burn = _case_under_root(req.free_burn_case_path)
    suppression_case = _case_under_root(req.suppression_case_path)
    return evaluate_source_off_gate(
        free_burn,
        suppression_case,
        pilot_off_time_s=req.pilot_off_time_s,
        evaluation_end_time_s=req.evaluation_end_time_s,
        minimum_mean_hrr_w=req.minimum_mean_hrr_w,
        minimum_final_hrr_w=req.minimum_final_hrr_w,
        minimum_retention_fraction=req.minimum_retention_fraction,
        provenance=req.provenance,
    )


@router.get("/physical-model-status")
def physical_model_status(case_path: str) -> dict:
    case = _case_under_root(case_path)
    return _physical_model_status(case)


@router.get("/validation-status")
def get_validation_status(case_path: str) -> dict:
    case = _case_under_root(case_path)
    return {"case_path": str(case), **validation_status(case)}


@router.post("/pyrolysis/validation-case", response_model=PyrolysisValidationResponse)
def create_pyrolysis_validation_case(
    req: PyrolysisValidationRequest,
) -> PyrolysisValidationResponse:
    """Create a small, editable fireFoam reactingOneDim reference case."""
    if not PYROLYSIS_TUTORIAL.is_dir():
        raise HTTPException(500, f"fireFoam tutorial is missing: {PYROLYSIS_TUTORIAL}")
    target = CASES_ROOT / req.case_name
    if target.exists():
        if not req.overwrite:
            raise HTTPException(409, f"case already exists: {target}")
        shutil.rmtree(target)

    shutil.copytree(PYROLYSIS_TUTORIAL, target)
    for child in list(target.iterdir()):
        if child.is_dir():
            try:
                float(child.name)
            except ValueError:
                continue
            shutil.rmtree(child)
    for path in target.glob("processor*"):
        if path.is_dir():
            shutil.rmtree(path)
    for name in ("VTK", "postProcessing"):
        shutil.rmtree(target / name, ignore_errors=True)
    for path in target.glob("log.*"):
        path.unlink(missing_ok=True)

    _configure_pyrolysis_validation_case(target, req)
    shutil.copytree(target / "0.orig", target / "0")

    setup_log = target / "log.pyrolysisSetup"
    with setup_log.open("w", buffering=1) as log:
        for stage, command in (
            ("blockMesh", "blockMesh -case ."),
            ("topoSet", "topoSet -case ."),
            ("extrudeToRegionMesh", "extrudeToRegionMesh -overwrite -case ."),
            ("checkMesh", "checkMesh -case ."),
            ("checkMesh panelRegion", "checkMesh -case . -region panelRegion"),
        ):
            _say(log, f"[stage] {stage}")
            rc = _shell(log, command, cwd=target)
            if rc != 0:
                raise HTTPException(500, {
                    "stage": stage,
                    "msg": f"{command} failed with rc={rc}",
                    "log_tail": _tail(setup_log, 4000),
                })

    material = req.material.model_dump()
    physics_metadata = {
        "schema_version": 1,
        "solver": "fireFoam",
        "source": "OpenFOAM-v2206 simplePMMApanel",
        "model": "reactingOneDim",
        "materials": [{
            **material,
            "role": "pyrolyzing_solid",
            "region": "panelRegion",
            "gas_surrogate": "CH4",
        }],
        "validation": {
            "status": "prepared",
            "incident_heat_flux": req.material.incident_heat_flux,
            "expected_evidence": [
                "Evolving pyrolysis in region: panelRegion",
                "pyrolysis min/max(T)",
                "Total gas mass produced",
            ],
        },
    }
    (target / PHYSICS_METADATA).write_text(json.dumps(physics_metadata, indent=2) + "\n")

    physical = _physical_model_status(target)
    geometry = _validation_geometry(target, physical)
    boundary_types = _boundary_patch_type_map(target)
    control_dict = {
        "application": "fireFoam",
        "start_from": "startTime",
        "start_time": 0.0,
        "end_time": req.end_time,
        "delta_t": req.delta_t,
        "write_control": "adjustable",
        "write_interval": req.write_interval,
        "purge_write": 0,
        "write_format": "ascii",
        "write_precision": 6,
        "adjust_time_step": False,
        "max_co": 1.0,
        "max_delta_t": req.delta_t,
    }
    workflow_patch = {
        "caseName": target.name,
        "geometry": geometry,
        "solverConfig": {
            "application": "fireFoam",
            "transient": True,
            "description": "Active reactingOneDim PMMA pyrolysis validation",
        },
        "controlDict": control_dict,
        "physicalModel": physical,
        "labels": [
            {
                "patch": patch,
                "bc_type": _ui_boundary_type(boundary_types.get(patch, "wall")),
                "role": "opening" if boundary_types.get(patch) == "patch" else "wall",
                "confidence": 1.0,
            }
            for patch in geometry["patches"]
        ],
        "initial": {"uniform_defaults": [], "regions": []},
        "monitors": {"cross_sections": [], "patch_monitors": [], "probes": [], "iso_surfaces": []},
        "snapshots": {"enabled": False, "interval": 10},
        "jobId": None,
    }
    metadata = {
        "schema_version": "1",
        "case_name": target.name,
        "workflow": workflow_patch,
    }
    (target / CASE_METADATA).write_text(json.dumps(metadata, indent=2) + "\n")
    return PyrolysisValidationResponse(
        case_name=target.name,
        case_path=str(target),
        workflow_patch=workflow_patch,
        physical_model=physical,
        setup_log=str(setup_log),
    )


def _related_source_catalog(case: Path, context: str) -> list[RelatedSourceItem]:
    return _catalog_for_context(case, context, RelatedSourceItem)


def _related_source_item(case: Path, context: str, relative_path: str) -> tuple[Path, RelatedSourceItem]:
    relative = Path(relative_path)
    if relative.is_absolute() or ".." in relative.parts:
        raise HTTPException(400, "source path must stay inside the case")
    items = {item.relative_path: item for item in _related_source_catalog(case, context)}
    item = items.get(relative.as_posix())
    if item is None:
        raise HTTPException(404, "file is not available for this Simulation Tree node")
    path = (case / relative).resolve()
    if not path.is_file() or not path.is_relative_to(case):
        raise HTTPException(404, f"source file not found: {relative.as_posix()}")
    return path, item


def _read_related_source(case: Path, context: str, relative_path: str) -> RelatedSourceFileResponse:
    path, item = _related_source_item(case, context, relative_path)
    raw = path.read_bytes()
    if b"\0" in raw:
        raise HTTPException(415, "selected file is binary and cannot be shown as text")
    content = raw.decode(errors="replace")
    properties, warnings = ({}, [])
    if path.name in SOURCE_FILES:
        properties, warnings = source_properties(path.name, content)
    if item.editable and path.name not in SOURCE_FILES and path.name != "blockMeshDict":
        warnings.append("Direct source edits can be overwritten by a later Properties Apply; reload the case after saving.")
    return RelatedSourceFileResponse(
        relative_path=item.relative_path,
        label=item.label,
        path=str(path),
        content=content,
        revision=source_revision(content),
        editable=item.editable,
        language=_related_source_language(Path(item.relative_path)),
        description=item.description,
        properties=properties,
        warnings=warnings,
    )


@router.post("/source/catalog", response_model=RelatedSourceCatalogResponse)
def related_source_catalog(req: RelatedSourceCatalogRequest) -> RelatedSourceCatalogResponse:
    case = _case_under_root(req.case_path)
    return RelatedSourceCatalogResponse(
        context=req.context,
        files=_related_source_catalog(case, req.context),
    )


@router.post("/source/fields", response_model=BoundaryFieldCatalogResponse)
def boundary_field_catalog(req: BoundaryFieldsRequest) -> BoundaryFieldCatalogResponse:
    case = _case_under_root(req.case_path)
    if req.context.startswith("bc:"):
        patch = req.context.removeprefix("bc:")
    elif req.context.startswith("bc_") and req.context != "bc_overview":
        patch = req.context.removeprefix("bc_")
    else:
        patch = ""
    time = field_time(case, req.time_name, req.region)
    patches = mesh_patch_fields(case, req.region)
    details = {}
    if req.inspect_patch:
        details = dict(region=req.region, time_name=time,
                       regions=[row['name'] for row in native_regions(case)],
                       patches=patches, input_revision=input_revision(case))
    fields = _boundary_field_catalog(case, patch, region=req.region, time_name=time, topology=patches,
                                     detailed=req.inspect_patch) if patch or not req.inspect_patch else []
    return BoundaryFieldCatalogResponse(context=req.context, patch=patch, fields=fields, **details)


@router.post("/source/fields/change")
def update_boundary_type(req: BoundaryTypeChange) -> dict:
    case = _case_under_root(req.case_path)
    if not req.preview_id:
        return change_boundary_type(case, req)
    with record_write(case, 'workbench', paths={req.relative_path}):
        return change_boundary_type(case, req)


@router.post("/source/file/read", response_model=RelatedSourceFileResponse)
def read_related_source(req: RelatedSourceReadRequest) -> RelatedSourceFileResponse:
    case = _case_under_root(req.case_path)
    return _read_related_source(case, req.context, req.relative_path)


@router.post("/source/file/write", response_model=RelatedSourceFileResponse)
def write_related_source(req: RelatedSourceWriteRequest) -> RelatedSourceFileResponse:
    case = _case_under_root(req.case_path)
    from core.case_access import check_idle
    with record_write(case, 'workbench', paths={req.relative_path}):
        check_idle(case)
        path, item = _related_source_item(case, req.context, req.relative_path)
        if not item.editable:
            raise HTTPException(403, "this generated metadata/result file is read-only")
        current = path.read_text(errors="replace")
        if source_revision(current) != req.revision:
            raise HTTPException(409, "source file changed on disk; reload it before saving")
        validated_source_write(path, path.name, req.content, expected_source_revision=req.revision, case=case)
        return _read_related_source(case, req.context, item.relative_path)


@router.post("/source/read", response_model=SourceFileResponse)
def read_source(req: SourceReadRequest) -> SourceFileResponse:
    path = source_path(req.case_path, req.name)
    if not path.is_file():
        _ensure_solver_sources(path.parent.parent, req.application, req.solver_profile)
    if not path.is_file():
        raise HTTPException(404, f"system/{req.name} does not exist yet")
    content = path.read_text(errors="replace")
    properties, warnings = source_properties(req.name, content)
    return SourceFileResponse(
        name=req.name,
        path=str(path),
        content=content,
        revision=source_revision(content),
        properties=properties,
        warnings=warnings,
    )


@router.post("/source/write", response_model=SourceFileResponse)
def write_source(req: SourceWriteRequest) -> SourceFileResponse:
    path = source_path(req.case_path, req.name)
    with record_write(path.parent.parent, 'workbench', paths={'system/' + path.name}):
        return write_solver_source(req)


@router.post("/source/properties", response_model=SourceFileResponse)
def write_source_properties(req: SourcePropertiesRequest) -> SourceFileResponse:
    from core.case_access import check_revision, check_idle, revision
    path = source_path(req.case_path, req.name)
    with record_write(path.parent.parent, 'workbench', paths={'system/' + path.name}):
        check_idle(Path(req.case_path))
        if req.expected_revision is not None:
            check_revision(Path(req.case_path), req.expected_revision)
        result = _write_source_properties_locked(req)
        return result.model_copy(update={'saved_revision': revision(Path(req.case_path))})


def _write_source_properties_locked(req: SourcePropertiesRequest) -> SourceFileResponse:
    path = source_path(req.case_path, req.name)
    if not path.is_file():
        _ensure_solver_sources(path.parent.parent, req.application, req.solver_profile)
    if not path.is_file():
        raise HTTPException(404, f"system/{req.name} does not exist yet")
    current = path.read_text(errors="replace")
    updated = apply_source_properties(req.name, current, req.properties)
    return validated_source_write(path, req.name, updated, req.solver_profile,
                                  expected_source_revision=source_revision(current), case=path.parent.parent)


def _ensure_solver_sources(
    case: Path,
    application: str,
    solver_profile: str | None = None,
) -> None:
    solver = solver_profile_for_case(case, application, solver_profile)
    control = case / "system" / "controlDict"
    marker = case / ".visioncfd_solver_sources"
    files_ready = all((case / "system" / filename).is_file() for filename in SOURCE_FILES.values())
    if files_ready and marker.is_file() and marker.read_text(errors="ignore").strip() == solver.key:
        return
    current_application = _foam_entry(control.read_text(errors="replace"), "application") if control.is_file() else None
    if current_application == application and files_ready:
        marker.write_text(f"{solver.key}\n")
        return
    if solver and solver.bootstrap_tutorial_path:
        _bootstrap_template(case, solver.bootstrap_tutorial_path)
        marker.write_text(f"{solver.key}\n")
        return
    if files_ready:
        marker.write_text(f"{solver.key}\n")
        return
    raise HTTPException(409, f"No editable solver dictionaries are available for {application}")


def _case_under_root(case_path: str) -> Path:
    return validate_case_path(case_path)


def _foam_bool(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"true", "yes", "on", "1"}


def _solver_fields_match_mesh(case: Path) -> bool:
    mesh_patches = set(_boundary_patch_type_map(case))
    if not mesh_patches:
        return False
    owner = case / "constant" / "polyMesh" / "owner"
    try:
        owner_header = owner.read_bytes()[:4096].decode(errors="ignore")
    except OSError:
        return False
    cell_match = re.search(r"\bnCells\s*:\s*(\d+)", owner_header)
    if not cell_match:
        return False
    mesh_cells = int(cell_match.group(1))
    zero = case / "0"
    for path in zero.iterdir() if zero.is_dir() else []:
        if not path.is_file():
            continue
        try:
            header = path.read_bytes()[:16_384]
        except OSError:
            return False
        internal = re.search(
            rb"\binternalField\s+nonuniform\s+List<[^>]+>\s+(\d+)",
            header,
        )
        if internal and int(internal.group(1)) != mesh_cells:
            return False
    for field in ("U", "T", "p", "p_rgh"):
        selectors = _field_patch_selectors(case / "0" / field)
        covered = set()
        for patch in mesh_patches:
            for selector in selectors:
                try:
                    matches = selector == patch or re.fullmatch(selector, patch)
                except re.error:
                    matches = selector == patch
                if matches:
                    covered.add(patch)
                    break
        if covered != mesh_patches:
            return False
    return True


def _requested_patch_type_changes(
    case: Path,
    patch_types: dict[str, Literal["wall", "patch", "symmetry", "empty"]],
) -> dict[str, Literal["wall", "patch", "symmetry", "empty"]]:
    current = _boundary_patch_type_map(case)
    return {
        name: patch_type
        for name, patch_type in patch_types.items()
        if current.get(name) != patch_type
    }


def _preserve_solver_boundary_fields(
    case: Path,
    patch_type_changes: dict[str, Literal["wall", "patch", "symmetry", "empty"]],
) -> bool:
    return not patch_type_changes and _solver_fields_match_mesh(case)


def _registered_tutorial_fuel_inlet_errors(case: Path) -> list[str]:
    provenance_path = case / ".prepfoam/tutorial-source.json"
    try:
        provenance = json.loads(provenance_path.read_text())
    except (OSError, json.JSONDecodeError):
        return []
    if Path(str(provenance.get("source_path", ""))).name != "smallPoolFire2D":
        return []

    errors: list[str] = []
    for field in ("U", "CH4"):
        path = case / "0" / field
        try:
            text = path.read_text(errors="replace")
        except OSError:
            errors.append(f"0/{field} is missing")
            continue
        inlet = _foam_block(text, "inlet") or ""
        if _foam_entry(inlet, "type") != "fixedValue":
            errors.append(f"0/{field}: inlet must remain fixedValue")
            continue
        value = _foam_entry(inlet, "value") or ""
        numbers = [float(item) for item in re.findall(r"[-+]?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?", value)]
        if not numbers or not any(abs(number) > 0 for number in numbers):
            errors.append(f"0/{field}: inlet value must remain non-zero")
    return errors


def _boundary_radiation_errors(case: Path) -> list[str]:
    radiation_path = case / "constant" / "radiationProperties"
    if not radiation_path.is_file():
        return []
    radiation = radiation_path.read_text(errors="replace")
    model = (_foam_entry(radiation, "radiationModel") or "").strip().lower()
    if model in {"none", "off", "noradiation"}:
        return []
    properties_path = case / "constant" / "boundaryRadiationProperties"
    if not properties_path.is_file():
        return ["constant/boundaryRadiationProperties is missing"]
    properties = properties_path.read_text(errors="replace")
    if re.search(r'(?m)^\s*"\.\*"\s*\{', properties):
        return []
    covered = set(_foam_top_blocks(properties))
    ignored_types = {
        "empty", "symmetry", "symmetryplane", "wedge",
        "cyclic", "cyclicami", "processor",
    }
    required = {
        name for name, patch_type in _boundary_patch_type_map(case).items()
        if patch_type.lower() not in ignored_types
    }
    missing = sorted(required - covered)
    if not missing:
        return []
    return [
        "constant/boundaryRadiationProperties has no entry for Patch(es): "
        + ", ".join(missing)
    ]


def _physical_model_status(case: Path) -> dict:
    control = (case / "system" / "controlDict").read_text(errors="replace") \
        if (case / "system" / "controlDict").is_file() else ""
    combustion = (case / "constant" / "combustionProperties").read_text(errors="replace") \
        if (case / "constant" / "combustionProperties").is_file() else ""
    radiation = (case / "constant" / "radiationProperties").read_text(errors="replace") \
        if (case / "constant" / "radiationProperties").is_file() else ""
    pyrolysis_path = case / "constant" / "pyrolysisZones"
    pyrolysis_text = pyrolysis_path.read_text(errors="replace") if pyrolysis_path.is_file() else ""
    metadata_path = case / PHYSICS_METADATA
    try:
        metadata = json.loads(metadata_path.read_text()) if metadata_path.is_file() else {}
    except json.JSONDecodeError:
        metadata = {}
    materials = list(metadata.get("materials") or [])
    materials_path = case / ".prepfoam_materials.json"
    if materials_path.is_file():
        try:
            material_metadata = json.loads(materials_path.read_text())
        except json.JSONDecodeError:
            material_metadata = {}
        persisted_assignments = material_metadata.get("assignments") or []
        if persisted_assignments:
            materials = persisted_assignments
    cloud_path = case / "constant" / "reactingCloud1Properties"
    cloud_text = cloud_path.read_text(errors="replace") if cloud_path.is_file() else ""
    cloud_active = _foam_bool(_foam_entry(_foam_block(cloud_text, "solution") or "", "active"))
    workflow_path = case / CASE_METADATA
    try:
        workflow_metadata = json.loads(workflow_path.read_text()) if workflow_path.is_file() else {}
    except json.JSONDecodeError:
        workflow_metadata = {}
    suppression = (workflow_metadata.get("workflow") or {}).get("suppression") or {}
    sprinkler_count = sum(
        1 for head in suppression.get("sprinklers", []) if head.get("enabled", True)
    )

    zones = []
    for name in _foam_top_blocks(pyrolysis_text):
        block = _foam_block(pyrolysis_text, name) or ""
        region = _foam_entry(block, "region") or ""
        model = _foam_entry(block, "pyrolysisModel") or "none"
        active = _foam_bool(_foam_entry(block, "active")) and model != "none"
        reactive = active and model not in {"thermo", "noPyrolysis"}
        region_root = case / "constant" / region
        material = next(
            (item for item in materials if item.get("region") == region),
            None,
        )
        zones.append({
            "name": name,
            "active": active,
            "reactive": reactive,
            "model": model,
            "region": region,
            "region_mesh": (region_root / "polyMesh" / "points").is_file(),
            "thermophysical_properties": (region_root / "thermophysicalProperties").is_file(),
            "chemistry_properties": (region_root / "chemistryProperties").is_file(),
            "reactions": (region_root / "reactions").is_file(),
            "material": material,
        })

    boundary = case / "constant" / "polyMesh" / "boundary"
    boundary_text = boundary.read_text(errors="replace") if boundary.is_file() else ""
    patches = re.findall(r"^\s{4}([A-Za-z_][A-Za-z0-9_]*)\s*$", boundary_text, re.MULTILINE)
    fuel_patches = [
        patch for patch in patches
        if patch.lower().startswith("fuel_") or "fuel" in patch.lower()
    ]

    log_path = _latest_solver_log(case)
    log_text = log_path.read_text(errors="replace") if log_path.is_file() else ""
    active_zones = [zone for zone in zones if zone["reactive"]]
    inert_zones = [zone for zone in zones if zone["active"] and not zone["reactive"]]
    runtime = runtime_status_from_log(
        log_text,
        len(active_zones),
        log_path=str(log_path) if log_path.is_file() else "",
    )
    radiation_enabled = _foam_bool(_foam_entry(radiation, "radiation"))
    has_incident_radiation = any(
        "fixedIncidentRadiation" in (case / "0" / zone["region"] / "T").read_text(errors="replace")
        for zone in active_zones
        if (case / "0" / zone["region"] / "T").is_file()
    )
    readiness = physical_model_readiness(
        active_zones,
        inert_zones,
        fuel_patches,
        radiation_enabled,
        has_incident_radiation,
    )
    return {
        "case_path": str(case),
        "application": _foam_entry(control, "application") or "unknown",
        "gas_combustion": {
            "enabled": _foam_bool(_foam_entry(combustion, "active")),
            "model": _foam_entry(combustion, "combustionModel") or "none",
        },
        "radiation": {
            "enabled": radiation_enabled,
            "model": _foam_entry(radiation, "radiationModel") or "none",
        },
        "pyrolysis": readiness["pyrolysis"],
        "conjugate_solids": readiness["conjugate_solids"],
        "water_suppression": {
            "enabled": cloud_active,
            "sprinkler_count": sprinkler_count,
            "cloud_properties": str(cloud_path) if cloud_path.is_file() else "",
            "coupled": _foam_bool(
                _foam_entry(_foam_block(cloud_text, "solution") or "", "coupled")
            ),
            "liquid": "H2O" if re.search(r"\bliquids\s*\{[^}]*\bH2O\b", (
                (case / "constant" / "thermophysicalProperties").read_text(errors="replace")
                if (case / "constant" / "thermophysicalProperties").is_file() else ""
            ), re.DOTALL) else "",
        },
        "patches": patches,
        "fuel_patches": fuel_patches,
        "materials": materials,
        "runtime": runtime,
        "warnings": readiness["warnings"],
    }


def _configure_pyrolysis_validation_case(
    case: Path,
    req: PyrolysisValidationRequest,
) -> None:
    material = req.material
    solid_thermo = case / "constant" / "panelRegion" / "thermo.solid"
    text = solid_thermo.read_text()
    text = _replace_entry(text, "kappa", material.kappa)
    text = _replace_entry(text, "Cp", material.cp)
    text = _replace_entry(text, "rho", material.rho)
    if material.name != "PMMA":
        text = re.sub(r"\bPMMA\b", material.name, text)
    solid_thermo.write_text(text)

    reactions = case / "constant" / "panelRegion" / "reactions"
    text = reactions.read_text()
    text = _replace_entry(text, "A", material.pre_exponential_factor)
    text = _replace_entry(text, "Ta", material.activation_temperature)
    text = _replace_entry(text, "Tcrit", material.critical_temperature)
    if material.name != "PMMA":
        text = re.sub(r"\bPMMA\b", material.name, text)
    reactions.write_text(text)

    if material.name != "PMMA":
        old_field = case / "0.orig" / "panelRegion" / "PMMA"
        new_field = old_field.with_name(material.name)
        field_text = re.sub(r"\bPMMA\b", material.name, old_field.read_text())
        new_field.write_text(field_text)
        old_field.unlink()

    extrude = case / "system" / "extrudeToRegionMeshDict"
    text = _replace_entry(extrude.read_text(), "nLayers", material.layers)
    text = _replace_block_entry(text, "linearNormalCoeffs", "thickness", material.thickness)
    extrude.write_text(text)

    solid_t = case / "0.orig" / "panelRegion" / "T"
    solid_t.write_text(_replace_entry(
        solid_t.read_text(), "qrIncident", f"uniform {material.incident_heat_flux}",
    ))

    control = case / "system" / "controlDict"
    text = control.read_text()
    for key, value in (
        ("startFrom", "startTime"),
        ("startTime", 0),
        ("stopAt", "endTime"),
        ("endTime", req.end_time),
        ("deltaT", req.delta_t),
        ("writeControl", "adjustable"),
        ("writeInterval", req.write_interval),
        ("adjustTimeStep", False),
        ("maxDeltaT", req.delta_t),
    ):
        text = _replace_entry(text, key, value, append=True)
    control.write_text(text)
    (case / ".viscfd_mesh_kind").write_text("blockMesh\n")


def _validation_geometry(case: Path, physical: dict) -> dict:
    boundary = case / "constant" / "polyMesh" / "boundary"
    text = boundary.read_text(errors="replace") if boundary.is_file() else ""
    patches = re.findall(r"^\s{4}([A-Za-z_][A-Za-z0-9_]*)\s*$", text, re.MULTILINE)
    setup = (case / "log.pyrolysisSetup").read_text(errors="replace")
    cells = _number((re.search(r"cells:\s+(\d+)", setup) or [None, "0"])[1], True) or 0
    bounds = re.search(
        r"bounding box\s*:\s*\(([^)]+)\)\s*\(([^)]+)\)", setup, re.IGNORECASE,
    )
    domain = [0.0, 0.0, 0.0]
    if bounds:
        lo = [float(value) for value in bounds.group(1).split()]
        hi = [float(value) for value in bounds.group(2).split()]
        domain = [hi[index] - lo[index] for index in range(3)]
    return {
        "case_path": str(case),
        "mesh_path": "",
        "nodes": 0,
        "tets": cells,
        "domain": domain,
        "stack": domain,
        "patches": patches,
        "mesh_kind": "blockMesh",
        "params": {
            "source": "pyrolysis_validation",
            "reference": "OpenFOAM-v2206 simplePMMApanel",
            "materials": physical.get("materials", []),
            "solid_regions": [
                zone["region"] for zone in physical["pyrolysis"]["zones"] if zone["active"]
            ],
        },
    }


# --- run / status -----------------------------------------------------------

@router.post("/run", response_model=JobResponse)
def run(req: SolverRequest) -> JobResponse:
    return _start_solver_job(req, validation_only=False)


@router.post("/prepare", response_model=JobResponse)
def prepare(req: SolverRequest) -> JobResponse:
    return _start_solver_job(req, validation_only=True)


def _start_solver_job(req: SolverRequest, validation_only: bool) -> JobResponse:
    case = validate_case_path(req.case_path)
    from core.solver_systems import require_review, review_status
    require_review(case)
    if review_status(case):
        raise HTTPException(409, 'Independent solver Cases use supported saved-input native startup. Legacy preparation would regenerate the reviewed target dictionaries and is unavailable for these Cases.')
    from core.case_configuration import block_draft_execution
    block_draft_execution(case)
    # A runnable case needs either mesh.msh (gmsh path → gmshToFoam will run)
    # or constant/polyMesh (snappy path → gmshToFoam will be skipped).
    has_msh = (case / "mesh.msh").exists()
    has_poly = (case / "constant" / "polyMesh" / "points").exists()
    if not (has_msh or has_poly):
        raise HTTPException(404, detail=f"no mesh found in {case} (need mesh.msh or constant/polyMesh)")

    cd = req.control_dict or ControlDictOverrides()
    profile = solver_profile_for_case(case, cd.application, req.solver_profile)
    requested_solver = (req.normalized_context or {}).get("solver") or {}
    requested_application = requested_solver.get("application")
    if requested_application and requested_application != profile.application:
        raise HTTPException(
            409,
            detail=f"Run context application {requested_application} does not match selected solver {profile.application}",
        )
    try:
        validate_solver_launch(
            req,
            profile,
            validation_only=validation_only,
            capability_audit=lambda bundle: audit_fm_v2306_case(case, bundle),
            suppression_gate=lambda _case_path: suppression_gate_status(case),
        )
    except SolverLaunchValidationError as error:
        raise HTTPException(error.status_code, error.detail) from error
    apply_legacy_control_overrides(cd, req)

    job_metadata = solver_job_metadata(validation_only)
    log_path = case / job_metadata.log_name
    rec = jobs.new(
        case_path=str(case),
        log_path=str(log_path),
        application=cd.application,
        end_time=cd.end_time,
        write_interval=cd.write_interval,
        kind=job_metadata.kind,
        n_procs=req.n_procs,
    )

    pipeline_config = SolverPipelineConfig.from_request(
        req,
        control_dict=cd,
        validation_only=validation_only,
        solver_profile=profile.key,
    )
    threading.Thread(
        target=_pipeline,
        args=(rec.id, case, log_path, pipeline_config),
        daemon=True,
    ).start()
    return JobResponse(
        job_id=rec.id, status=rec.status,
        log_path=rec.log_path, case_path=rec.case_path,
    )


@router.get("/status/{job_id}", response_model=StatusResponse)
def status(job_id: str) -> StatusResponse:
    return StatusResponse(**job_status_payload(job_id))


@router.get("/log/{job_id}")
def log(job_id: str) -> dict:
    payload = job_log_payload(job_id)
    if payload is None:
        raise HTTPException(404, "job not found")
    return payload


@router.get("/residuals/{job_id}")
def residuals(job_id: str, max_points: int = 2000) -> dict:
    payload = job_residual_payload(job_id, max_points)
    if payload is None:
        raise HTTPException(404, "job not found")
    return payload


@router.get("/residuals_by_case")
def residuals_by_case(case_path: str, max_points: int = 2000) -> dict:
    """Read residuals from the current registered solver job or case log."""
    return case_residuals_payload(_case_under_root(case_path), max_points)


@router.get("/queue")
def compute_queue(case_path: str, requested_ranks: int = 1) -> dict:
    if not 1 <= requested_ranks <= 128:
        raise HTTPException(422, "Requested ranks must be in 1..128")
    from core.compute_queue import snapshot
    case = validate_case_path(case_path, require_openfoam_case=True)
    if case == DEFAULT_CASES_ROOT.resolve():
        raise HTTPException(400, "Queue observations require a Case, not the Cases container")
    return snapshot(PROJECT_ROOT, case, requested_ranks)


@router.get("/jobs")
def list_jobs(case_path: str | None = None) -> dict:
    return all_jobs_payload(validate_case_path(case_path) if case_path else None)


# ---- pause -----------------------------------------------------------------

class PauseRequest(BaseModel):
    case_path: str
    mode: Literal["writeNow", "nextWrite"] = "writeNow"


class ParallelRecoveryRequest(BaseModel):
    case_path: str


@router.post("/pause")
def pause(req: PauseRequest) -> dict:
    """Ask the running solver to stop cleanly at the next opportunity.

    Edits `system/controlDict`'s `stopAt` entry — the running solver
    detects the change via `runTimeModifiable yes` at the next outer
    iteration, writes the current state to disk, and exits with `End`.
    No SIGTERM, no half-written time directory, no decomposition damage.

      writeNow   → stop immediately, write current step then exit
      nextWrite  → stop at the upcoming writeInterval boundary

    Resume is then a normal /solver/run with `resume=true` (forces
    startFrom=latestTime + stopAt=endTime, skips bootstrap/IC steps).
    """
    case = validate_case_path(req.case_path)
    cd_path = case / "system" / "controlDict"
    if not cd_path.exists():
        raise HTTPException(404, f"controlDict not found in {case}")
    txt = cd_path.read_text()
    cd_path.write_text(update_stop_at(txt, req.mode))
    return {"ok": True, "stopAt": req.mode,
            "controlDict": str(cd_path),
            "note": "Solver will stop at the next outer iteration."}


@router.post("/recover-parallel-results", response_model=JobResponse)
def recover_parallel_results(req: ParallelRecoveryRequest) -> JobResponse:
    case = validate_case_path(req.case_path)
    processor_dirs = sorted(case.glob("processor[0-9]*"))
    if not processor_dirs:
        raise HTTPException(422, "No processor* decomposition exists to recover")
    if _running_case_solver(case):
        raise HTTPException(
            409,
            "The case still has an active OpenFOAM/MPI process; wait for it to exit "
            "before reconstructing results",
        )
    log_path = case / "log.recoverParallel.txt"
    rec = jobs.new(
        case_path=str(case),
        log_path=str(log_path),
        application="reconstructPar",
        kind="parallel_results_recovery",
        n_procs=len(processor_dirs),
    )
    threading.Thread(
        target=_recover_parallel_pipeline,
        args=(rec.id, case, log_path),
        daemon=True,
    ).start()
    return JobResponse(
        job_id=rec.id,
        status=rec.status,
        log_path=rec.log_path,
        case_path=rec.case_path,
    )


def _running_case_solver(case: Path) -> bool:
    case = case.resolve()
    for process in Path("/proc").iterdir():
        if not process.name.isdigit():
            continue
        try:
            cwd = (process / "cwd").resolve()
            command = (process / "cmdline").read_bytes().replace(b"\0", b" ").decode(
                errors="replace"
            )
        except (FileNotFoundError, PermissionError, ProcessLookupError, OSError):
            continue
        if cwd != case:
            continue
        if re.search(r"(?:^|[ /])(fireFoam|mpirun|mpiexec)(?: |$)", command):
            return True
    return False


def _recover_parallel_pipeline(job_id: str, case: Path, log_path: Path) -> None:
    jobs.bind_current(job_id)
    log = log_path.open("w", buffering=1)
    try:
        _say(log, "[stage] recover reconstructPar -newTimes")
        rc = _shell(log, "reconstructPar -newTimes", cwd=case)
        if rc == 0:
            for region in _solid_mesh_regions(case):
                missing_times = _missing_reconstructed_region_times(case, region)
                if not missing_times:
                    _say(log, f"[stage] recover region {region} already reconstructed")
                    continue
                selected_times = ",".join(missing_times)
                _say(
                    log,
                    f"[stage] recover reconstructPar -region {region} "
                    f"({selected_times})",
                )
                rc = _shell(
                    log,
                    f"reconstructPar -region {region} -time '{selected_times}'",
                    cwd=case,
                )
                if rc != 0:
                    break
        if rc == 0:
            _sync_physical_model_metadata(case)
            _say(log, "[ready] parallel results recovered and reconstructed")
        jobs.finish(
            job_id,
            rc,
            error=None if rc == 0 else "parallel results reconstruction failed",
        )
    except Exception as exc:
        _say(log, f"[error] {type(exc).__name__}: {exc}")
        jobs.finish(job_id, -1, error=f"{type(exc).__name__}: {exc}")
    finally:
        log.close()
        jobs.unbind_current()


def _missing_reconstructed_region_times(case: Path, region: str) -> list[str]:
    processor_zero = case / "processor0"
    missing = []
    if not processor_zero.is_dir():
        return missing
    candidates = []
    for time_dir in processor_zero.iterdir():
        if not time_dir.is_dir() or not (time_dir / region).is_dir():
            continue
        try:
            numeric = float(time_dir.name)
        except ValueError:
            continue
        candidates.append((numeric, time_dir.name))
    for _, time_name in sorted(candidates):
        target = case / time_name / region
        if not target.is_dir() or not any(target.iterdir()):
            missing.append(time_name)
    return missing


# --- pipeline ---------------------------------------------------------------

def _pipeline(
    job_id: str,
    case: Path,
    log_path: Path,
    config: SolverPipelineConfig,
) -> None:
    """Run a captured solver job without depending on the HTTP request object."""
    jobs.bind_current(job_id)
    cd = config.cd
    physical_model = config.physical_model
    bc_overrides = config.bc_overrides
    patch_types = config.patch_types
    bootstrap = config.bootstrap
    initial = config.initial
    suppression = config.suppression
    sources = config.sources
    n_procs = config.n_procs
    resume = config.resume
    validation_only = config.validation_only
    solver_profile = config.solver_profile
    capability_bundle = config.capability_bundle
    fire_phase = config.fire_phase
    log = log_path.open("w", buffering=1)
    try:
        solver = solver_profile_for_case(case, cd.application, solver_profile)
        pipeline_context = build_solver_pipeline_context(
            config, solver, atomic_bundle=FM_CHARRING_RACK_BUNDLE,
        )
        _SOLVER_RUNTIME.profile = solver
        atomic_fm_bundle = pipeline_context.atomic_fm_bundle
        patch_types = pipeline_context.patch_types
        suppression = pipeline_context.suppression
        sources = pipeline_context.sources
        active_sprinklers = pipeline_context.active_sprinklers
        execution_plan = build_solver_execution_plan(
            config, suppression=suppression,
        )
        _say(
            log,
            f"[profile] {solver.key} ({solver.openfoam_version}, app={solver.application})"
            + (f" bundle={capability_bundle}" if capability_bundle else "")
            + (f" phase={fire_phase}" if fire_phase else ""),
        )
        profile_path = case / ".prepfoam/solver-profile.json"
        profile_path.parent.mkdir(parents=True, exist_ok=True)
        profile_path.write_text(json.dumps(pipeline_context.profile_metadata, indent=2) + "\n")
        if active_sprinklers and solver.application != "fireFoam":
            jobs.finish(job_id, 2, error="Water suppression currently requires fireFoam")
            return

        # Resume short-circuits all the setup steps — the BCs, IC, mesh, and
        # decomposition are already on disk from the original run; we only
        # need to flip controlDict back to "run to endTime" and resume.
        if resume:
            _say(log, "[stage] resume — keep mesh/BCs/IC, only patch controlDict")
            _patch_controlDict_resume(case, cd)
        else:
            has_solver_skeleton = (
                (case / "0" / "T").exists()
                and (case / "constant" / "thermophysicalProperties").exists()
                and (case / "system" / "fvSolution").exists()
            )
            if bootstrap and not has_solver_skeleton:
                if solver.bootstrap_tutorial_path is None:
                    jobs.finish(
                        job_id,
                        2,
                        error=(
                            f"{solver.application} has no prepFoam bootstrap template; "
                            "load a complete solver-specific OpenFOAM setup first"
                        ),
                    )
                    return
                _say(log, f"[stage] bootstrap_template ({solver.application})")
                _bootstrap_template(case, solver.bootstrap_tutorial_path)
            _say(log, f"[stage] controlDict patch (app={cd.application} endTime={cd.end_time})")
            _apply_control_dict(case, cd)
            if physical_model is not None:
                _say(log, "[stage] case-specific fire physical-model overrides")
                _apply_fire_physical_model(case, physical_model)

            # Mesh conversion: snappy cases already have constant/polyMesh from
            # blockMesh + snappyHexMesh — running gmshToFoam would overwrite the
            # hex mesh with the (lower-quality) gmsh tet mesh.
            mesh_kind = _detect_mesh_kind(case)
            if mesh_kind in {"snappyHexMesh", "blockMesh"}:
                _say(log, f"[stage] gmshToFoam SKIPPED (mesh_kind={mesh_kind}, polyMesh present)")
            else:
                _say(log, "[stage] gmshToFoam")
                rc = _shell(log, "gmshToFoam mesh.msh -case .", cwd=case)
                if rc != 0:
                    jobs.finish(job_id, rc, error="gmshToFoam failed")
                    return

            patch_type_changes = _requested_patch_type_changes(case, patch_types)
            type_note = f", {len(patch_type_changes)} override" if patch_type_changes else ""
            _say(log, f"[stage] patch boundary types (safe defaults{type_note})")
            _patch_boundary_types(
                case / "constant" / "polyMesh" / "boundary", patch_types
            )

            active_sources = [source for source in (sources or []) if source.enabled]
            try:
                chemistry = _ensure_source_chemistry(case, active_sources)
            except (FileNotFoundError, ValueError) as error:
                jobs.finish(job_id, 2, error=str(error))
                return
            if chemistry is not None:
                _say(
                    log,
                    f"[stage] install single-step gas chemistry ({chemistry['fuel']})",
                )
            try:
                _ensure_surface_source_patches(case, active_sources, log)
            except (RuntimeError, ValueError) as error:
                jobs.finish(job_id, 2, error=str(error))
                return

            preserve_solver_bcs = _preserve_solver_boundary_fields(case, patch_type_changes)
            _say(
                log,
                (
                    "[stage] preserve existing solver-specific 0/ BCs"
                    if preserve_solver_bcs
                    else "[stage] rewrite 0/ BCs"
                ),
            )
            patch_types_flag = ""
            if patch_types:
                patch_types_path = case / "system" / "prepFoamPatchTypes.json"
                patch_types_path.write_text(json.dumps(patch_types, indent=2) + "\n")
                patch_types_flag = f" --patch-types-file {patch_types_path}"
            if not preserve_solver_bcs:
                rc = _shell(
                    log,
                    f"{sys.executable} {REWRITE_BCS_SCRIPT} --case {case}"
                    f"{patch_types_flag}",
                    cwd=case,
                )
                if rc != 0:
                    jobs.finish(job_id, rc, error="BC rewrite failed")
                    return

            if bc_overrides:
                _say(log, f"[stage] apply {len(bc_overrides)} BC value overrides")
                _apply_bc_overrides(case, bc_overrides)

            if suppression is not None:
                active_heads = [head for head in suppression.sprinklers if head.enabled]
                _say(log, f"[stage] water suppression ({len(active_heads)} active sprinkler(s))")
                _write_water_suppression(case, suppression)
                _persist_suppression(case, suppression)

            if atomic_fm_bundle:
                _say(log, "[stage] preserve validated native FM burner/spray/film package")
            else:
                _say(log, f"[stage] burner/ignitor sources ({len(active_sources)} active)")
                _write_burner_sources(case, active_sources)
                _persist_sources(case, sources or [])
            volume_sources = [
                source
                for source in active_sources
                if source.delivery_mode == "volume"
            ]
            if volume_sources:
                _say(log, "[stage] topoSet burner/ignitor source regions")
                rc = _shell(log, "topoSet -case .", cwd=case)
                if rc != 0:
                    jobs.finish(job_id, rc, error="topoSet failed for burner sources")
                    return
                empty_sources = [
                    source.name
                    for source in volume_sources
                    if _cell_set_size(
                        case
                        / "constant"
                        / "polyMesh"
                        / "sets"
                        / f"prepFoam_{_foam_name(source.name)}_cells"
                    ) == 0
                ]
                if empty_sources:
                    jobs.finish(
                        job_id,
                        2,
                        error=(
                            "Burner/ignitor regions selected no mesh cells: "
                            f"{', '.join(empty_sources)}. Increase the source radius/"
                            "box or refine the local mesh."
                        ),
                    )
                    return

        # ---- Initial Conditions --------------------------------------------
        # Step 1 (always): rewrite the everywhere-default for each listed
        # field by patching `internalField uniform <…>` in 0/<field>.
        # Step 2 (only when regions present): write setFieldsDict + run
        # `setFields` to overlay localised spark / hot-spot / cold-pocket
        # values on top of the uniform field.
        # On resume the solver reads from latestTime/, not 0/, so IC is
        # already baked into the in-progress state — skip both steps.
        if initial is not None and not resume:
            if initial.uniform_defaults:
                written = ic_apply_uniform(case, initial)
                _say(log, f"[stage] apply IC uniform defaults: {written or '(no matching 0/ files)'}")
            if initial.regions:
                _say(log, f"[stage] write setFieldsDict ({len(initial.regions)} region(s))")
                try:
                    targets = ic_write_set_fields_dicts(case, initial)
                except ValueError as exc:
                    jobs.finish(job_id, 2, error=str(exc))
                    return
                for target in targets:
                    target_note = "fluid region0" if target == "region0" else target
                    _say(log, f"[stage] setFields ({target_note})")
                    command = "setFields -case ." if target == "region0" \
                        else f"setFields -case . -region {target}"
                    rc = _shell(log, command, cwd=case)
                    if rc != 0:
                        jobs.finish(job_id, rc, error=f"setFields failed for {target}")
                        return

        tutorial_inlet_errors = _registered_tutorial_fuel_inlet_errors(case)
        if tutorial_inlet_errors:
            jobs.finish(
                job_id,
                2,
                error=(
                    "Registered smallPoolFire2D fuel inlet contract failed: "
                    + "; ".join(tutorial_inlet_errors)
                    + ". Regenerate the formal mesh to restore authored 0.orig "
                    "boundary conditions before running or resuming."
                ),
            )
            return

        boundary_radiation_errors = _boundary_radiation_errors(case)
        if boundary_radiation_errors:
            jobs.finish(
                job_id,
                2,
                error=(
                    "Radiation boundary contract failed: "
                    + "; ".join(boundary_radiation_errors)
                    + ". Regenerate the formal mesh so new wall Patches inherit "
                    "the tutorial radiation properties before running or resuming."
                ),
            )
            return

        if not resume:
            for region in _solid_mesh_regions(case):
                prepared_dict = case / "system" / region / "setFieldsDict"
                if (
                    prepared_dict.is_file()
                    and "PREPFOAM PAPER SOLID IGNITION" in prepared_dict.read_text()
                ):
                    _say(log, f"[stage] setFields ({region}, prepared paper solid ignition)")
                    rc = _shell(
                        log,
                        f"setFields -case . -region {region}",
                        cwd=case,
                    )
                    if rc != 0:
                        jobs.finish(job_id, rc, error=f"prepared setFields failed for {region}")
                        return

            external_flux_path = case / ".prepfoam_external_heat_flux.json"
            if external_flux_path.is_file():
                _say(log, "[stage] reapply external incident-radiation interfaces")
                try:
                    from api.materials import reapply_external_heat_flux

                    applied_fluxes = reapply_external_heat_flux(case)
                    _say(log, f"[stage] external heat flux ({len(applied_fluxes)} interface(s))")
                except (ValueError, OSError, KeyError) as exc:
                    jobs.finish(job_id, 2, error=f"external heat-flux mapping failed: {exc}")
                    return

        if execution_plan.mode == 'validation':
            solid_regions = _solid_mesh_regions(case)
            if solid_regions:
                check_mesh_mode = "mapped-multiregion geometry"
                _say(
                    log,
                    "[stage] checkMesh primary + solid regions "
                    "(mapped multi-region geometry)",
                )
                rc = _shell(log, "checkMesh -noTopology -case .", cwd=case)
                for region in solid_regions:
                    if rc != 0:
                        break
                    rc = _shell(
                        log,
                        f"checkMesh -noTopology -region {region} -case .",
                        cwd=case,
                    )
            else:
                check_mesh_mode = "allTopology+allGeometry"
                _say(log, "[stage] checkMesh -allTopology -allGeometry")
                rc = _shell(
                    log,
                    "checkMesh -allTopology -allGeometry -case .",
                    cwd=case,
                )
            if rc != 0:
                jobs.finish(job_id, rc, error="checkMesh failed during preparation")
                return
            control_path = case / "system" / "controlDict"
            original_control = control_path.read_text()
            check_mesh_mode += "+one real solver step"
            _say(
                log,
                f"[stage] {solver.application} one real validation step "
                "(original mesh; function objects disabled)",
            )
            validation_start = (
                _latest_numeric_time(case)
                if cd.start_from == "latestTime"
                else cd.start_time
            )
            validation_control = original_control
            for key, value in _validation_control_entries(
                start_time=_fmt(validation_start),
                end_time=_fmt(validation_start + cd.delta_t),
                delta_t=_fmt(cd.delta_t),
            ):
                validation_control = _replace_entry(
                    validation_control,
                    key,
                    value,
                    append=True,
                )
            control_path.write_text(validation_control)
            try:
                rc = _shell(
                    log,
                    _solver_invocation(solver.application, "validation"),
                    cwd=case,
                )
            finally:
                control_path.write_text(original_control)
            if rc != 0:
                jobs.finish(
                    job_id,
                    rc,
                    error=f"{solver.application} one-step validation failed",
                )
                return
            if atomic_fm_bundle:
                log.flush()
                post_startup_audit = audit_fm_v2306_case(
                    case,
                    capability_bundle,
                    require_runtime_mapping=True,
                )
                if not post_startup_audit["passed"]:
                    jobs.finish(
                        job_id,
                        2,
                        error=(
                            "FM v2306 one-step coupling audit failed: "
                            + ", ".join(post_startup_audit["failures"])
                        ),
                    )
                    return
            record_validation(
                case,
                solver.application,
                check_mesh_mode,
                "solver_real_one_step",
            )
            _say(log, "[ready] OpenFOAM setup validated for export")
            jobs.finish(job_id, 0)
            return

        if execution_plan.mode == 'live_feedback':
            _say(log, "[stage] closed-loop sprinkler temperature feedback (serial)")
            rc = _run_live_sprinkler_feedback(
                case,
                solver.application,
                cd,
                suppression,
                log,
            )
            if rc == 0:
                log.flush()
                _sync_physical_model_metadata(case)
            jobs.finish(
                job_id,
                rc,
                error=None if rc == 0 else "closed-loop sprinkler solver failed",
            )
        elif execution_plan.mode == 'parallel':
            # Skip decomposePar on resume — the processor*/ directories
            # contain the in-flight time data; -force would wipe them.
            existing_procs = sorted(case.glob("processor*"))
            if resume and existing_procs:
                decomposition_error = _parallel_resume_decomposition_error(
                    existing_procs, n_procs
                )
                if decomposition_error:
                    jobs.finish(
                        job_id,
                        2,
                        error=decomposition_error,
                    )
                    return
                _say(log, f"[stage] decomposePar SKIPPED (resume — {len(existing_procs)} processor* dirs present)")
            else:
                _say(log, f"[stage] decomposePar (n_procs={n_procs}, method=scotch)")
                _write_decompose_par_dict(case, n_procs)
                solid_regions = _solid_mesh_regions(case)
                decomposition_commands = _parallel_decomposition_invocations(
                    n_procs=n_procs,
                    resume=resume,
                    existing_processor_count=len(existing_procs),
                    solid_regions=solid_regions,
                )
                latest_option = " -latestTime" if resume else ""
                for index, command in enumerate(decomposition_commands):
                    if index == 0:
                        stage = f"[stage] {command}"
                    elif command.startswith("decomposePar -fields"):
                        stage = "[stage] decomposePar -fields (synchronise primary fields)"
                    else:
                        region = command.split("-region ", 1)[1]
                        if latest_option and region.endswith(latest_option):
                            region = region[:-len(latest_option)]
                        _write_region_decompose_par_dict(case, region, n_procs)
                        stage = f"[stage] {command}"
                    _say(log, stage)
                    rc = _shell(log, command, cwd=case)
                    if rc != 0:
                        if index == 0:
                            error = "decomposePar failed"
                        elif command.startswith("decomposePar -fields"):
                            error = "decomposePar -fields failed"
                        else:
                            error = f"decomposePar failed for region {region}"
                        jobs.finish(job_id, rc, error=error)
                        return
                processor_dirs = sorted(case.glob("processor*"))
                if (
                    (case / "0" / "ph_rgh").is_file()
                    and processor_dirs
                    and any(
                        not (processor / "0" / "ph_rgh").is_file()
                        for processor in processor_dirs
                    )
                ):
                    _say(log, "[stage] decomposePar -fields -time 0 (hydrostatic field)")
                    rc = _shell(log, "decomposePar -fields -time 0", cwd=case)
                    if rc != 0:
                        jobs.finish(
                            job_id,
                            rc,
                            error="decomposePar failed to synchronise 0/ph_rgh",
                        )
                        return

            processor_dirs = sorted(case.glob("processor*"))
            if (
                (case / "0" / "ph_rgh").is_file()
                and any(
                    not (processor / "0" / "ph_rgh").is_file()
                    for processor in processor_dirs
                )
            ):
                jobs.finish(
                    job_id,
                    2,
                    error="Parallel decomposition is incomplete: processor*/0/ph_rgh is missing",
                )
                return
            if resume:
                restart_time = _latest_numeric_time(case)
                missing_region_fields = _missing_decomposed_region_restart_fields(
                    case,
                    processor_dirs,
                    _solid_mesh_regions(case),
                    restart_time,
                )
                if missing_region_fields:
                    jobs.finish(
                        job_id,
                        2,
                        error=(
                            "Multi-region restart decomposition is incomplete: "
                            + ", ".join(missing_region_fields[:12])
                        ),
                    )
                    return

            _say(log, _solver_invocation(
                solver.application,
                "parallel",
                n_procs=n_procs,
            ))
            rc = _shell(
                log,
                _solver_invocation(solver.application, "parallel", n_procs=n_procs),
                cwd=case,
            )
            if rc != 0:
                jobs.finish(job_id, rc, error=f"{solver.application} (parallel) failed")
                return

            _say(log, "[stage] reconstructPar (merge processor*/ → constant time series)")
            # -newTimes: only reconstruct times that aren't already reconstructed,
            # so re-runs don't redo all of history.
            for index, command in enumerate(
                _parallel_reconstruction_invocations(_solid_mesh_regions(case))
            ):
                if index > 0:
                    _say(log, f"[stage] {command}")
                rc = _shell(log, command, cwd=case)
                if rc != 0:
                    break
            if rc == 0:
                log.flush()
                _sync_physical_model_metadata(case)
                _say(log, "[ready] solver completed and parallel results reconstructed")
            jobs.finish(job_id, rc,
                error=None if rc == 0 else "reconstructPar failed")
        else:
            _say(log, f"[stage] {solver.application}")
            rc = _shell(log, f"{solver.application} -case .", cwd=case)
            if rc == 0:
                log.flush()
                _sync_physical_model_metadata(case)
                _say(log, "[ready] solver completed")
            jobs.finish(job_id, rc, error=None if rc == 0 else f"{solver.application} failed")

    except Exception as exc:
        _say(log, f"[error] {type(exc).__name__}: {exc}")
        jobs.finish(job_id, -1, error=f"{type(exc).__name__}: {exc}")
    finally:
        if hasattr(_SOLVER_RUNTIME, "profile"):
            del _SOLVER_RUNTIME.profile
        log.close()
        jobs.unbind_current()


def _register_film_region(case: Path) -> bool:
    path = case / "constant" / "regionProperties"
    if not path.is_file():
        path.write_text("""\
FoamFile
{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      regionProperties;
}

regions
(
    fluid (region0)
    film  (filmRegion)
);
""")
        return True
    text = path.read_text(errors="replace")
    if re.search(r"\bfilmRegion\b", text):
        return False
    match = re.search(r"(?ms)(\bregions\s*\()(.*?)(\)\s*;)", text)
    if not match:
        raise HTTPException(422, "constant/regionProperties has no writable regions list")
    updated = text[:match.start(3)] + "    film  (filmRegion)\n" + text[match.start(3):]
    path.write_text(updated)
    return True


def _unregister_film_region(case: Path) -> None:
    path = case / "constant" / "regionProperties"
    if not path.is_file():
        return
    text = path.read_text(errors="replace")
    updated = re.sub(r"(?m)^\s*film\s*\(\s*filmRegion\s*\)\s*$\n?", "", text)
    if updated != text:
        path.write_text(updated)


def _install_surface_film_files(
    case: Path,
    film_patches: dict[str, str],
    *,
    setup_profile: str | None,
    profile_plan: dict | None,
) -> dict:
    solver_profile = str(
        (profile_plan or {}).get("solver_profile") or detect_firefoam_profile(case)
    )
    fm_v2306 = solver_profile == DEFAULT_FIRE_PROFILE
    tutorial = FM_V2306_TUTORIAL if fm_v2306 else Path(
        settings.prepfoam_openfoam_root
    ) / "tutorials/combustion/fireFoam/LES/flameSpreadWaterSuppressionPanel"
    if not tutorial.is_dir():
        raise HTTPException(409, f"Surface-film tutorial is unavailable: {tutorial}")
    film_system = case / "system" / "filmRegion"
    film_system.mkdir(parents=True, exist_ok=True)
    for name in ("fvSchemes", "fvSolution"):
        shutil.copy2(tutorial / "system" / "filmRegion" / name, film_system / name)
    shutil.copy2(
        tutorial / "constant" / "surfaceFilmProperties",
        case / "constant" / "surfaceFilmProperties",
    )
    film_zero = case / "0" / "filmRegion"
    film_zero.mkdir(parents=True, exist_ok=True)
    field_specs = {
        "Tf": ("volScalarField", "[0 0 0 1 0 0 0]", "293.15"),
        "Uf": ("volVectorField", "[0 1 -1 0 0 0 0]", "(0 0 0)"),
        "deltaf": ("volScalarField", "[0 1 0 0 0 0 0]", "1e-6"),
    }
    if fm_v2306:
        field_specs.update({
            "Twf": ("volScalarField", "[0 0 0 1 0 0 0]", "293.15"),
            "charFrac": ("volScalarField", "[0 0 0 0 0 0 0]", "0"),
            "contactLine": ("volVectorField", "[0 0 0 0 0 0 0]", "(0 0 0)"),
            "omega": ("volScalarField", "[0 0 0 0 0 0 0]", "0"),
            "p": ("volScalarField", "[1 -1 -2 0 0 0 0]", "100000"),
            "qemPyro": ("volScalarField", "[1 0 -3 0 0 0 0]", "0"),
        })
    for field_name, (field_class, dimensions, internal) in field_specs.items():
        (film_zero / field_name).write_text(
            _film_field(field_name, field_class, dimensions, internal, film_patches)
        )
    return {
        "setup_profile": setup_profile,
        "solver_profile": solver_profile,
        "profile_plan": profile_plan,
        "tutorial_reference": str(tutorial),
        "tutorial_parameter_status": (
            "illustrative_regression_reference" if fm_v2306 else "legacy_tutorial_reference"
        ),
        "region_registered": _register_film_region(case),
        "field_validation": _validate_film_initial_fields(
            film_zero, film_patches, tuple(field_specs)
        ),
        "coupling": (
            "thermoSingleLayer film mesh and initial fields prepared; full FM v2306 "
            "gas-solid-film and thermoSurfaceFilm coupling remains subject to the atomic bundle audit"
            if fm_v2306 else
            "thermoSingleLayer; gas/cloud coupling enabled; lower-wall heat transfer uses the configured constant coefficient"
        ),
    }


def _split_connected_film_mapping(
    case: Path,
    source_patches: list[str],
    zone_name: str,
    log_path: Path,
) -> dict[str, str]:
    orientations = {
        "Xp": (1, 0, 0),
        "Xm": (-1, 0, 0),
        "Yp": (0, 1, 0),
        "Ym": (0, -1, 0),
        "Zp": (0, 0, 1),
    }
    rows = []
    for source_patch in source_patches:
        orientation = _surface_orientation_from_patch(source_patch)
        if orientation not in orientations:
            raise HTTPException(422, {
                "stage": "split connected film mapping",
                "reason": "Connected rack film requires directional carrier Patch lineage",
                "patch": source_patch,
            })
        rows.append((source_patch, orientation, orientations[orientation]))
    if len({orientation for _patch, orientation, _normal in rows}) != len(rows):
        raise HTTPException(422, {
            "stage": "split connected film mapping",
            "reason": "Each connected film source Patch must have a unique orientation",
            "patches": source_patches,
        })

    mapped_source = f"region0_to_filmRegion_{zone_name}"
    film_system = case / "system" / "filmRegion"
    film_system.mkdir(parents=True, exist_ok=True)
    topo_actions = []
    patch_actions = []
    mapped_patches = {}
    for source_patch, orientation, normal in rows:
        face_set = f"prepFoamFilmMapped{orientation}"
        mapped_patch = f"filmTo_{source_patch}"
        mapped_patches[mapped_patch] = source_patch
        topo_actions.append(f"""\
    {{
        name    {face_set};
        type    faceSet;
        action  new;
        source  patchToFace;
        patch   {mapped_source};
    }}
    {{
        name    {face_set};
        type    faceSet;
        action  subset;
        source  normalToFace;
        normal  ({normal[0]} {normal[1]} {normal[2]});
        cos     0.99;
    }}""")
        patch_actions.append(f"""\
    {{
        name {mapped_patch};
        patchInfo
        {{
            type mappedWall;
            sampleMode nearestPatchFace;
            sampleRegion region0;
            samplePatch {source_patch};
            offsetMode uniform;
            offset (0 0 0);
        }}
        constructFrom set;
        set {face_set};
    }}""")
    (film_system / "topoSetDict").write_text(f"""\
FoamFile
{{
    version 2.0;
    format ascii;
    class dictionary;
    object topoSetDict;
}}
actions
(
{chr(10).join(topo_actions)}
);
""")
    (film_system / "createPatchDict").write_text(f"""\
FoamFile
{{
    version 2.0;
    format ascii;
    class dictionary;
    object createPatchDict;
}}
pointSync false;
patches
(
{chr(10).join(patch_actions)}
);
""")
    with log_path.open("a", buffering=1) as log:
        for label, command in (
            ("split connected film mapping faces", "topoSet -case . -region filmRegion"),
            ("create directional film mapped patches", "createPatch -case . -region filmRegion -overwrite"),
        ):
            _say(log, f"[stage] {label}")
            if _shell(log, command, cwd=case) != 0:
                raise HTTPException(500, {
                    "stage": label,
                    "log_path": str(log_path),
                    "log_tail": _tail(log_path, 5000),
                })
    return mapped_patches


def _prepare_surface_film_region(
    case: Path,
    patches: list[str],
    thickness: float,
    *,
    bounds: tuple[
        tuple[float, float, float],
        tuple[float, float, float],
    ] | None = None,
    normal: tuple[float, float, float] | None = None,
    normal_tolerance: float = 0.05,
    exclude_normal: tuple[float, float, float] | None = None,
    exclude_normal_tolerance: float = 1.0,
    meshing_strategy: Literal[
        "single_zone", "axis_split_no_downward", "connected_carrier_zones"
    ] = "single_zone",
    setup_profile: str | None = None,
    profile_plan: dict | None = None,
) -> dict:
    def build() -> dict:
        previous_profile = getattr(_SOLVER_RUNTIME, "profile", None)
        requested_profile = get_solver(str((profile_plan or {}).get("solver_profile") or ""))
        if requested_profile is not None:
            _SOLVER_RUNTIME.profile = requested_profile
        try:
            if meshing_strategy == "axis_split_no_downward":
                return _run_surface_film_meshing_harness(
                    case,
                    patches,
                    thickness,
                    bounds=bounds,
                    normal_tolerance=normal_tolerance,
                    setup_profile=setup_profile,
                    profile_plan=profile_plan,
                )
            return _build_surface_film_region(
                case,
                patches,
                thickness,
                bounds=bounds,
                normal=normal,
                normal_tolerance=normal_tolerance,
                exclude_normal=exclude_normal,
                exclude_normal_tolerance=exclude_normal_tolerance,
                meshing_strategy=meshing_strategy,
                setup_profile=setup_profile,
                profile_plan=profile_plan,
            )
        finally:
            if previous_profile is None:
                if hasattr(_SOLVER_RUNTIME, "profile"):
                    del _SOLVER_RUNTIME.profile
            else:
                _SOLVER_RUNTIME.profile = previous_profile

    metadata = case / ".prepfoam_surface_film.json"
    existing = case / "constant" / "filmRegion" / "polyMesh" / "points"
    if not existing.is_file() or not metadata.is_file():
        return build()

    backup = case / ".prepfoam" / "surfaceFilmBackups" / uuid4().hex
    managed_paths = (
        Path("constant/filmRegion"),
        Path("system/filmRegion"),
        Path("0/filmRegion"),
        Path("constant/surfaceFilmProperties"),
        Path("constant/regionProperties"),
        Path(".prepfoam/surface-film/surfaceFilmProperties.disabled"),
        Path(".prepfoam_surface_film.json"),
        Path(".prepfoam/surfaceFilm"),
        Path("constant/polyMesh/faceZones"),
        Path("constant/polyMesh/sets"),
        Path("constant/polyMesh/boundary"),
    )
    for relative in managed_paths:
        source = case / relative
        if not source.exists():
            continue
        target = backup / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target)
        else:
            shutil.copy2(source, target)
    try:
        return build()
    except Exception:
        _cleanup_managed_surface_film(case)
        for relative in managed_paths:
            current = case / relative
            saved = backup / relative
            if current.is_dir():
                shutil.rmtree(current)
            else:
                current.unlink(missing_ok=True)
            if not saved.exists():
                continue
            current.parent.mkdir(parents=True, exist_ok=True)
            if saved.is_dir():
                shutil.copytree(saved, current)
            else:
                shutil.copy2(saved, current)
        raise
    finally:
        shutil.rmtree(backup, ignore_errors=True)


def _run_surface_film_meshing_harness(
    case: Path,
    patches: list[str],
    thickness: float,
    *,
    bounds: tuple[
        tuple[float, float, float],
        tuple[float, float, float],
    ] | None,
    normal_tolerance: float,
    setup_profile: str | None = None,
    profile_plan: dict | None = None,
) -> dict:
    harness_dir = case / ".prepfoam" / "surfaceFilmHarness" / "latest"
    shutil.rmtree(harness_dir, ignore_errors=True)
    harness_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "schema_version": 1,
        "strategy": "axis_split_no_downward",
        "patches": list(dict.fromkeys(patches)),
        "thickness": thickness,
        "normal_tolerance": normal_tolerance,
        "orientation_groups": [group[0] for group in _SURFACE_FILM_AXIS_GROUPS],
        "candidates": [],
        "combined": None,
        "passed": False,
    }
    report_path = harness_dir / "report.json"
    orientation_exclusions: dict[
        str, list[tuple[tuple[float, float, float], float]]
    ] = {}

    def persist() -> None:
        report_path.write_text(json.dumps(report, indent=2) + "\n")

    def archive(label: str) -> None:
        candidate_dir = harness_dir / label
        candidate_dir.mkdir(parents=True, exist_ok=True)
        for source in (
            case / "log.surfaceFilmSetup",
            case / ".prepfoam" / "surfaceFilm" / "preflight.log",
        ):
            if source.is_file():
                shutil.copy2(source, candidate_dir / source.name)
        for source in (case / ".prepfoam" / "surfaceFilm").glob("wettedSurface*.obj"):
            shutil.copy2(source, candidate_dir / source.name)

    def failure_record(label: str, error: HTTPException) -> dict:
        detail = error.detail
        diagnostics = detail.get("diagnostics", {}) if isinstance(detail, dict) else {}
        return {
            "label": label,
            "passed": False,
            "status_code": error.status_code,
            "reason": detail.get("reason", detail) if isinstance(detail, dict) else detail,
            "diagnostics": diagnostics,
        }

    for label, _carrier_normal in _SURFACE_FILM_AXIS_GROUPS:
        try:
            prepared = _build_surface_film_region(
                case,
                patches,
                thickness,
                bounds=bounds,
                normal_tolerance=normal_tolerance,
                meshing_strategy="axis_split_no_downward",
                orientation_groups=(label,),
                orientation_exclusions=orientation_exclusions,
                setup_profile=setup_profile,
                profile_plan=profile_plan,
            )
        except HTTPException as error:
            detail = error.detail if isinstance(error.detail, dict) else {}
            intersections = detail.get("self_intersection_points", [])
            max_edge = float(detail.get("max_edge_length") or 0)
            if detail.get("self_intersecting") and 0 < len(intersections) <= 4 and max_edge > 0:
                radius = max(4 * thickness, 0.75 * max_edge)
                orientation_exclusions[label] = [
                    (tuple(float(value) for value in point), radius)
                    for point in intersections
                ]
                archive(f"{label}_unrepaired")
                try:
                    prepared = _build_surface_film_region(
                        case,
                        patches,
                        thickness,
                        bounds=bounds,
                        normal_tolerance=normal_tolerance,
                        meshing_strategy="axis_split_no_downward",
                        orientation_groups=(label,),
                        orientation_exclusions=orientation_exclusions,
                        setup_profile=setup_profile,
                        profile_plan=profile_plan,
                    )
                except HTTPException as repaired_error:
                    report["candidates"].append(failure_record(label, repaired_error))
                    report["candidates"][-1]["attempted_dry_seams"] = [
                        {"centre": list(point), "radius": seam_radius}
                        for point, seam_radius in orientation_exclusions[label]
                    ]
                    archive(label)
                    persist()
                    raise HTTPException(repaired_error.status_code, {
                        "stage": "surface-film directional harness",
                        "reason": f"Directional candidate '{label}' failed after local dry-seam repair",
                        "candidate": label,
                        "diagnostics": report["candidates"][-1].get("diagnostics", {}),
                        "harness_report": str(report_path),
                    }) from repaired_error
            else:
                report["candidates"].append(failure_record(label, error))
                archive(label)
                persist()
                raise HTTPException(error.status_code, {
                    "stage": "surface-film directional harness",
                    "reason": f"Directional candidate '{label}' failed validation",
                    "candidate": label,
                    "diagnostics": report["candidates"][-1].get("diagnostics", {}),
                    "harness_report": str(report_path),
                }) from error
        report["candidates"].append({
            "label": label,
            "passed": True,
            "film_cells": prepared.get("film_cells"),
            "surface_preflight": prepared.get("surface_preflight", {}),
            "mesh_quality": prepared.get("mesh_quality", {}),
            "dry_seams": [
                {"centre": list(point), "radius": seam_radius}
                for point, seam_radius in orientation_exclusions.get(label, [])
            ],
        })
        archive(label)
        persist()

    try:
        prepared = _build_surface_film_region(
            case,
            patches,
            thickness,
            bounds=bounds,
            normal_tolerance=normal_tolerance,
            meshing_strategy="axis_split_no_downward",
            orientation_exclusions=orientation_exclusions,
            setup_profile=setup_profile,
            profile_plan=profile_plan,
        )
    except HTTPException as error:
        report["combined"] = failure_record("combined", error)
        archive("combined")
        persist()
        raise HTTPException(error.status_code, {
            "stage": "surface-film directional harness",
            "reason": "Individual directions passed but their combined film mesh failed validation",
            "diagnostics": report["combined"].get("diagnostics", {}),
            "harness_report": str(report_path),
        }) from error

    candidate_cells = sum(
        int(candidate.get("film_cells") or 0)
        for candidate in report["candidates"]
        if candidate.get("passed")
    )
    combined_cells = int(prepared.get("film_cells") or 0)
    edge_seam_omitted_faces = max(candidate_cells - combined_cells, 0)
    report["combined"] = {
        "label": "combined",
        "passed": True,
        "film_cells": prepared.get("film_cells"),
        "surface_preflight": prepared.get("surface_preflight", {}),
        "mesh_quality": prepared.get("mesh_quality", {}),
        "dry_seams": {
            label: [
                {"centre": list(point), "radius": seam_radius}
                for point, seam_radius in seams
            ]
            for label, seams in orientation_exclusions.items()
        },
        "candidate_faces": candidate_cells,
        "edge_seam_omitted_faces": edge_seam_omitted_faces,
        "coverage_fraction": (
            combined_cells / candidate_cells if candidate_cells else None
        ),
    }
    report["passed"] = True
    archive("combined")
    persist()
    prepared["meshing_harness"] = {
        "passed": True,
        "strategy": report["strategy"],
        "report_path": str(report_path),
        "candidate_count": len(report["candidates"]),
        "dry_seam_count": sum(len(seams) for seams in orientation_exclusions.values()),
        "edge_seam_omitted_faces": edge_seam_omitted_faces,
        "coverage_fraction": report["combined"]["coverage_fraction"],
    }
    metadata_path = case / ".prepfoam_surface_film.json"
    metadata = json.loads(metadata_path.read_text())
    metadata["meshing_harness"] = prepared["meshing_harness"]
    metadata_path.write_text(json.dumps(metadata, indent=2) + "\n")
    return prepared


def _build_surface_film_region(
    case: Path,
    patches: list[str],
    thickness: float,
    *,
    bounds: tuple[
        tuple[float, float, float],
        tuple[float, float, float],
    ] | None = None,
    normal: tuple[float, float, float] | None = None,
    normal_tolerance: float = 0.05,
    exclude_normal: tuple[float, float, float] | None = None,
    exclude_normal_tolerance: float = 1.0,
    meshing_strategy: Literal[
        "single_zone", "axis_split_no_downward", "connected_carrier_zones"
    ] = "single_zone",
    orientation_groups: tuple[str, ...] | None = None,
    orientation_exclusions: dict[
        str, list[tuple[tuple[float, float, float], float]]
    ] | None = None,
    setup_profile: str | None = None,
    profile_plan: dict | None = None,
) -> dict:
    managed_metadata = case / ".prepfoam_surface_film.json"
    existing_region = case / "constant" / "filmRegion" / "polyMesh" / "points"
    if existing_region.is_file():
        if not managed_metadata.is_file():
            raise HTTPException(
                409,
                "A native or manually prepared filmRegion already exists; prepFoam will not overwrite it",
            )
        _cleanup_managed_surface_film(case)
    available = _boundary_patch_type_map(case)
    missing = [patch for patch in patches if patch not in available]
    if missing:
        raise HTTPException(422, f"Unknown wetted patch(es): {', '.join(missing)}")
    invalid = [patch for patch in patches if available[patch] not in {"wall", "mappedWall"}]
    if invalid:
        raise HTTPException(422, f"Surface film requires wall patches: {', '.join(invalid)}")

    unique_patches = list(dict.fromkeys(patches))
    face_actions, zone_names = _surface_film_face_actions(
        unique_patches,
        bounds,
        normal=normal,
        normal_tolerance=normal_tolerance,
        exclude_normal=exclude_normal,
        exclude_normal_tolerance=exclude_normal_tolerance,
        meshing_strategy=meshing_strategy,
        orientation_groups=orientation_groups,
        orientation_exclusions=orientation_exclusions,
    )
    zone_sources = _surface_film_zone_sources(
        unique_patches,
        meshing_strategy=meshing_strategy,
        orientation_groups=orientation_groups,
    )
    topo_dict = case / "system" / "topoSetDictSurfaceFilm"
    topo_dict.write_text(f"""\
FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      topoSetDict;
}}

actions
(
{chr(10).join(face_actions)}
);

// ************************************************************************* //
""")
    extrude_dict = case / "system" / "extrudeToRegionMeshDictSurfaceFilm"
    extrude_dict.write_text(f"""\
FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      extrudeToRegionMeshDict;
}}

region          filmRegion;
faceZones       ({' '.join(zone_names)});
oneD            false;
sampleMode      nearestPatchFace;
extrudeModel    linearNormal;
nLayers         1;
expansionRatio  1;
adaptMesh       false;

linearNormalCoeffs
{{
    thickness   {thickness:.9g};
}}

// ************************************************************************* //
""")
    log_path = case / "log.surfaceFilmSetup"
    with log_path.open("w", buffering=1) as log:
        label = "topoSet wetted faces"
        _say(log, f"[stage] {label}")
        rc = _shell(
            log,
            f"topoSet -case . -dict {topo_dict.relative_to(case)}",
            cwd=case,
        )
        if rc != 0:
            raise HTTPException(500, {
                "stage": label,
                "log_path": str(log_path),
                "log_tail": _tail(log_path, 5000),
            })

    preflight = _surface_film_preflight(case, zone_names)
    with log_path.open("a", buffering=1) as log:
        for label, command in (
            ("extrude film region", f"extrudeToRegionMesh -case . -dict {extrude_dict.relative_to(case)} -overwrite"),
            (
                "check film region topology and geometry",
                "checkMesh -case . -region filmRegion -allTopology -allGeometry",
            ),
        ):
            _say(log, f"[stage] {label}")
            rc = _shell(log, command, cwd=case)
            if rc != 0:
                log.flush()
                if (
                    label == "check film region topology and geometry"
                    and _film_checkmesh_registry_only_failure(
                        log_path.read_text(errors="replace")
                    )
                ):
                    continue
                raise HTTPException(500, {
                    "stage": label,
                    "log_path": str(log_path),
                    "log_tail": _tail(log_path, 5000),
                })

    quality = _surface_film_mesh_quality(log_path)
    if not quality["acceptable"]:
        _cleanup_managed_surface_film(case)
        raise HTTPException(422, {
            "stage": "check film region geometry",
            "reason": "Extruded film mesh is not safe for FireFOAM",
            "diagnostics": quality,
            "log_path": str(log_path),
        })

    connected_mapped_patches = {}
    if meshing_strategy == "connected_carrier_zones":
        connected_mapped_patches = _split_connected_film_mapping(
            case,
            unique_patches,
            zone_names[0],
            log_path,
        )

    film_boundary = case / "constant" / "filmRegion" / "polyMesh" / "boundary"
    film_patches = {}
    if film_boundary.is_file():
        text = film_boundary.read_text(errors="replace")
        if connected_mapped_patches:
            primary_coupling_patches = set(connected_mapped_patches)
        else:
            primary_coupling_patches = {
                f"region0_to_filmRegion_{zone_name}"
                for zone_name in zone_names
            }
            for zone_name, source_patch in zip(zone_names, zone_sources):
                mapped_patch = f"region0_to_filmRegion_{zone_name}"
                match = re.search(
                    rf"(?m)^\s{{4}}{re.escape(mapped_patch)}\s*\n\s*\{{(.*?)^\s{{4}}\}}",
                    text,
                    re.DOTALL,
                )
                if not match:
                    raise HTTPException(500, f"Film extrusion did not create mapped patch {mapped_patch}")
                body = re.sub(
                    r"(?m)^(\s*samplePatch\s+)[^;]+;",
                    rf"\g<1>{source_patch};",
                    match.group(1),
                    count=1,
                )
                text = text[:match.start(1)] + body + text[match.end(1):]
            text = _normalise_film_boundary_coupling(text, primary_coupling_patches)
            film_boundary.write_text(text)
        for match in re.finditer(
            r"^\s{4}([A-Za-z_][A-Za-z0-9_]*)\s*\n\s*\{(.*?)^\s{4}\}",
            text,
            flags=re.MULTILINE | re.DOTALL,
        ):
            patch_type = re.search(r"^\s*type\s+([^;]+);", match.group(2), re.MULTILINE)
            film_patches[match.group(1)] = patch_type.group(1).strip() if patch_type else "patch"
    if not film_patches:
        raise HTTPException(500, "Film extrusion produced no boundary patches")

    installed = _install_surface_film_files(
        case,
        film_patches,
        setup_profile=setup_profile,
        profile_plan=profile_plan,
    )
    interface_audit = surface_film_interface_audit(case)
    if not interface_audit["carrier_complete"] or (
        interface_audit["solid_relations_declared"]
        and not interface_audit["three_way_complete"]
    ):
        _cleanup_managed_surface_film(case)
        raise HTTPException(422, {
            "stage": "surface-film interface lineage audit",
            "reason": "film, carrier and declared solid interfaces do not have matching face lineage",
            "diagnostics": interface_audit,
        })

    mapping_log_path = case / "log.checkMesh.surfaceFilm.allRegions"
    with mapping_log_path.open("w", buffering=1) as mapping_log:
        _say(mapping_log, "[stage] check film mapping in complete region registry")
        mapping_rc = _shell(
            mapping_log,
            "checkMesh -case . -allRegions -allTopology -allGeometry",
            cwd=case,
        )
    mapping_quality = _surface_film_mapping_quality(mapping_log_path)
    if mapping_rc != 0 or (
        mapping_quality["available"] and not mapping_quality["unit_coverage"]
    ):
        _cleanup_managed_surface_film(case)
        raise HTTPException(422, {
            "stage": "surface-film all-region mapping audit",
            "reason": "Surface-film mapped faces do not fully cover their source carrier patches",
            "diagnostics": mapping_quality,
            "log_path": str(mapping_log_path),
            "log_tail": _tail(mapping_log_path, 5000),
        })

    quality_requirements = (profile_plan or {}).get("quality_requirements") or {}
    dedicated_quality = {
        "n_layers": 1,
        "single_layer_all_hexahedra": quality["single_layer_all_hexahedra"],
        "expected_connected_parts": preflight.get("connected_parts"),
        "wrong_oriented_faces": quality["wrong_oriented_faces"],
        "negative_volume": quality["negative_volume"],
        "interface_face_pairing": interface_audit["carrier_complete"],
        "three_way_interface_pairing": interface_audit["three_way_complete"],
        "mapping_coverage": mapping_quality,
        "low_determinant_is_advisory": True,
    }
    max_non_orthogonality = quality.get("max_non_orthogonality")
    max_skewness = quality.get("max_skewness")
    dedicated_quality["non_orthogonality_ok"] = bool(
        max_non_orthogonality is not None
        and max_non_orthogonality <= float(quality_requirements.get("max_non_orthogonality_deg", 70))
    )
    dedicated_quality["skewness_ok"] = bool(
        max_skewness is not None
        and max_skewness <= float(quality_requirements.get("max_skewness", 4))
    )
    require_all_hex = bool(quality_requirements.get("require_all_hexahedra", False))
    dedicated_quality["passed"] = bool(
        dedicated_quality["interface_face_pairing"]
        and dedicated_quality["non_orthogonality_ok"]
        and dedicated_quality["skewness_ok"]
        and (not require_all_hex or dedicated_quality["single_layer_all_hexahedra"])
        and (not mapping_quality["available"] or mapping_quality["unit_coverage"])
    )
    if not dedicated_quality["passed"]:
        _cleanup_managed_surface_film(case)
        raise HTTPException(422, {
            "stage": "surface-film dedicated quality audit",
            "reason": "The one-cell film region failed its profile-specific quality gate",
            "diagnostics": dedicated_quality,
        })

    payload = {
        "schema_version": 5,
        "generated_by": "prepFoam carrier-wall surface-film extrusion",
        "region": "filmRegion",
        "wetted_patches": unique_patches,
        "bounds": bounds,
        "normal": normal,
        "normal_tolerance": normal_tolerance if normal else None,
        "exclude_normal": exclude_normal,
        "exclude_normal_tolerance": (
            exclude_normal_tolerance if exclude_normal else None
        ),
        "meshing_strategy": meshing_strategy,
        "orientation_groups": [
            group[0]
            for group in _surface_film_orientation_groups(orientation_groups)
        ] if meshing_strategy == "axis_split_no_downward" else [],
        "dry_seams": {
            label: [
                {"centre": list(point), "radius": radius}
                for point, radius in seams
            ]
            for label, seams in (orientation_exclusions or {}).items()
        },
        "thickness": thickness,
        **installed,
        "film_cells": next(
            (int(value) for value in re.findall(r"^\s*cells:\s+(\d+)", log_path.read_text(errors="replace"), re.MULTILINE)[-1:]),
            None,
        ),
        "boundary_patches": film_patches,
        "surface_preflight": preflight,
        "mesh_quality": quality,
        "film_quality": dedicated_quality,
        "interface_audit": interface_audit,
        "source_face_lineage": [
            {
                "face_zone": (
                    zone_names[0]
                    if meshing_strategy == "connected_carrier_zones"
                    else next(
                        (
                            zone for zone, source in zip(zone_names, zone_sources)
                            if source == row["carrier_patch"]
                        ),
                        None,
                    )
                ),
                "source_patch": row["carrier_patch"],
                **row,
            }
            for row in interface_audit["interfaces"]
        ],
        "mesh_fingerprints": _surface_film_mesh_fingerprints(case),
        "meshing_harness": {
            "passed": True,
            "strategy": "extrude_from_carrier_face_zones",
            "coverage_fraction": (
                interface_audit["film_mapped_faces"]
                / interface_audit["carrier_source_faces"]
                if interface_audit["carrier_source_faces"] else 0
            ),
            "edge_seam_omitted_faces": 0,
            "dry_seam_count": 0,
            "connected_top_to_sides": True,
        },
        "log_path": str(log_path),
        "all_regions_log_path": str(mapping_log_path),
    }
    (case / ".prepfoam_surface_film.json").write_text(json.dumps(payload, indent=2) + "\n")
    return {**payload, "readiness": _surface_film_readiness(case)}


def _validate_film_initial_fields(
    film_zero: Path,
    film_patches: dict[str, str],
    field_names: tuple[str, ...] = ("Tf", "Uf", "deltaf"),
) -> dict:
    expected = set(film_patches)
    fields = {}
    for name in field_names:
        selectors = _field_patch_selectors(film_zero / name)
        actual = set(selectors)
        missing = sorted(expected - actual)
        unexpected = sorted(actual - expected)
        if missing or unexpected or len(selectors) != len(actual):
            raise HTTPException(500, {
                "stage": "validate film initial fields",
                "field": name,
                "missing_patches": missing,
                "unexpected_patches": unexpected,
                "duplicate_patches": len(selectors) != len(actual),
            })
        fields[name] = {"patch_count": len(selectors), "complete": True}
    return {"passed": True, "fields": fields}


def _surface_film_face_actions(
    patches: list[str],
    bounds: tuple[
        tuple[float, float, float],
        tuple[float, float, float],
    ] | None,
    *,
    normal: tuple[float, float, float] | None = None,
    normal_tolerance: float = 0.05,
    exclude_normal: tuple[float, float, float] | None = None,
    exclude_normal_tolerance: float = 1.0,
    meshing_strategy: Literal[
        "single_zone", "axis_split_no_downward", "connected_carrier_zones"
    ] = "single_zone",
    orientation_groups: tuple[str, ...] | None = None,
    orientation_exclusions: dict[
        str, list[tuple[tuple[float, float, float], float]]
    ] | None = None,
) -> tuple[list[str], list[str]]:
    if meshing_strategy == "connected_carrier_zones":
        face_set = "prepFoamFilmFacesConnected"
        zone = "prepFoamFilmZoneConnected"
        actions = []
        for index, patch in enumerate(patches):
            actions.append(f"""\
    {{
        name    {face_set};
        type    faceSet;
        action  {'new' if index == 0 else 'add'};
        source  patchToFace;
        patch   {patch};
    }}""")
        actions.append(f"""\
    {{
        name    {zone};
        type    faceZoneSet;
        action  new;
        source  setToFaceZone;
        faceSet {face_set};
    }}""")
        return actions, [zone]

    if meshing_strategy == "axis_split_no_downward":
        groups = _surface_film_orientation_groups(orientation_groups)
        face_actions = []
        zone_names = []
        for patch_index, patch in enumerate(patches):
            descriptors = []
            for label, carrier_normal in groups:
                token = f"{patch_index}_{label}"
                face_set = f"prepFoamFilmFaces_{token}"
                zone = f"prepFoamFilmZone_{token}"
                zone_names.append(zone)
                descriptors.append((label, face_set, zone))
                subset = ""
                if bounds:
                    lower, upper = bounds
                    subset = f"""
    {{
        name    {face_set};
        type    faceSet;
        action  subset;
        source  boxToFace;
        box     ({_foam_vector(lower)[1:-1]}) ({_foam_vector(upper)[1:-1]});
    }}"""
                exclusions = ""
                for centre, radius in (orientation_exclusions or {}).get(label, []):
                    exclusions += f"""
    {{
        name    {face_set};
        type    faceSet;
        action  subtract;
        source  sphereToFace;
        origin  {_foam_vector(centre)};
        radius  {radius:.9g};
    }}"""
                face_actions.append(f"""\
    {{
        name    {face_set};
        type    faceSet;
        action  new;
        source  patchToFace;
        patch   {patch};
    }}{subset}
    {{
        name    {face_set};
        type    faceSet;
        action  subset;
        source  normalToFace;
        normal  {_foam_vector(carrier_normal)};
        cos     {normal_tolerance:.9g};
    }}{exclusions}""")

            if len(descriptors) > 1:
                for label, face_set, _zone in descriptors:
                    face_actions.append(f"""\
    {{
        name    prepFoamFilmPoints_{patch_index}_{label};
        type    pointSet;
        action  new;
        source  faceToPoint;
        set     {face_set};
        option  all;
    }}""")
                for first_index, first in enumerate(descriptors):
                    for second in descriptors[first_index + 1:]:
                        first_label, first_faces, _first_zone = first
                        second_label, second_faces, _second_zone = second
                        shared_points = (
                            f"prepFoamFilmShared_{patch_index}_"
                            f"{first_label}_{second_label}"
                        )
                        face_actions.append(f"""\
    {{
        name    {shared_points};
        type    pointSet;
        action  new;
        source  pointToPoint;
        set     prepFoamFilmPoints_{patch_index}_{first_label};
    }}
    {{
        name    {shared_points};
        type    pointSet;
        action  subset;
        source  pointToPoint;
        set     prepFoamFilmPoints_{patch_index}_{second_label};
    }}
    {{
        name    {second_faces};
        type    faceSet;
        action  subtract;
        source  pointToFace;
        set     {shared_points};
        option  edge;
    }}""")

            for _label, face_set, zone in descriptors:
                face_actions.append(f"""\
    {{
        name    {zone};
        type    faceZoneSet;
        action  new;
        source  setToFaceZone;
        faceSet {face_set};
    }}""")
        return face_actions, zone_names

    face_actions = []
    zone_names = []
    for index, patch in enumerate(patches):
        face_set = f"prepFoamFilmFaces_{index}"
        zone = f"prepFoamFilmZone_{index}"
        zone_names.append(zone)
        subset = ""
        if bounds:
            lower, upper = bounds
            subset = f"""
    {{
        name    {face_set};
        type    faceSet;
        action  subset;
        source  boxToFace;
        box     ({_foam_vector(lower)[1:-1]}) ({_foam_vector(upper)[1:-1]});
    }}"""
        normal_subset = ""
        if normal:
            normal_subset = f"""
    {{
        name    {face_set};
        type    faceSet;
        action  subset;
        source  normalToFace;
        normal  {_foam_vector(normal)};
        cos     {normal_tolerance:.9g};
    }}"""
        normal_exclusion = ""
        if exclude_normal:
            normal_exclusion = f"""
    {{
        name    {face_set};
        type    faceSet;
        action  subtract;
        source  normalToFace;
        normal  {_foam_vector(exclude_normal)};
        cos     {exclude_normal_tolerance:.9g};
    }}"""
        face_actions.append(f"""\
    {{
        name    {face_set};
        type    faceSet;
        action  new;
        source  patchToFace;
        patch   {patch};
    }}{subset}{normal_subset}{normal_exclusion}
    {{
        name    {zone};
        type    faceZoneSet;
        action  new;
        source  setToFaceZone;
        faceSet {face_set};
    }}""")
    return face_actions, zone_names


def _surface_film_preflight(case: Path, face_zones: list[str]) -> dict:
    directory = case / ".prepfoam" / "surfaceFilm"
    directory.mkdir(parents=True, exist_ok=True)
    surface_request = directory / "wettedSurface.obj"
    log_path = directory / "preflight.log"
    diagnostic_dir = directory / "surfaceCheck"
    shutil.rmtree(diagnostic_dir, ignore_errors=True)
    diagnostic_dir.mkdir(parents=True, exist_ok=True)
    zone_expression = "(" + " ".join(face_zones) + ")"
    with log_path.open("w", buffering=1) as log:
        label = "extract wetted surface"
        _say(log, f"[stage] {label}")
        rc = _shell(
            log,
            "surfaceMeshExtract -constant -excludePatches '(\".*\")' "
            f"-faceZones '{zone_expression}' '{surface_request}'",
            cwd=case,
        )
        if rc != 0:
            raise HTTPException(422, {
                "stage": label,
                "reason": "Selected wetted surface could not pass topology preflight",
                "log_path": str(log_path),
                "log_tail": _tail(log_path, 5000),
            })
        candidates = sorted(
            directory.glob("wettedSurface*.obj"),
            key=lambda path: path.stat().st_mtime_ns,
        )
        if not candidates:
            raise HTTPException(422, {
                "stage": label,
                "reason": "surfaceMeshExtract did not produce an OBJ surface",
                "log_path": str(log_path),
            })
        surface = candidates[-1]
        diagnostic_surface = diagnostic_dir / "wettedSurface.obj"
        shutil.copy2(surface, diagnostic_surface)
        label = "check wetted surface"
        _say(log, f"[stage] {label}")
        rc = _shell(
            log,
            f"cd '{diagnostic_dir}' && surfaceCheck -checkSelfIntersection "
            "-outputThreshold 1 wettedSurface.obj",
            cwd=case,
        )
        if rc != 0:
            raise HTTPException(422, {
                "stage": label,
                "reason": "Selected wetted surface could not pass topology preflight",
                "log_path": str(log_path),
                "log_tail": _tail(log_path, 5000),
            })
    text = log_path.read_text(errors="replace")
    intersection_points = _read_obj_vertices(diagnostic_dir / "selfInterPoints.obj")
    topology = _surface_film_topology_from_log(
        text,
        intersection_points,
        log_path=str(log_path),
    )
    if not topology["acceptable"]:
        raise HTTPException(422, {
            "stage": "surface topology preflight",
            "reason": "Surface film requires legal, non-self-intersecting, manifold patch triangles",
            "non_manifold_edges": topology["non_manifold_edges"],
            "illegal_triangles": topology["illegal_triangles"],
            "self_intersecting": topology["self_intersecting"],
            "self_intersection_points": topology["self_intersection_points"],
            "max_edge_length": topology["max_edge_length"],
            "log_path": str(log_path),
        })
    return {
        key: topology[key]
        for key in (
            "triangles",
            "open_edges",
            "non_manifold_edges",
            "connected_parts",
            "self_intersecting",
            "self_intersection_points",
            "max_edge_length",
            "log_path",
        )
    }


def _read_obj_vertices(path: Path) -> list[list[float]]:
    if not path.is_file():
        return []
    vertices = []
    for line in path.read_text(errors="replace").splitlines():
        values = line.split()
        if len(values) != 4 or values[0] != "v":
            continue
        try:
            vertices.append([float(value) for value in values[1:]])
        except ValueError:
            continue
    return vertices


def _poly_mesh_fingerprint(case: Path, region: str = "region0") -> dict | None:
    poly_mesh = (
        case / "constant" / "polyMesh"
        if region == "region0"
        else case / "constant" / region / "polyMesh"
    )
    paths = [poly_mesh / name for name in ("points", "faces", "boundary")]
    if not all(path.is_file() for path in paths):
        return None
    stat_key = tuple(
        (path.name, path.stat().st_size, path.stat().st_mtime_ns)
        for path in paths
    )
    cached = _POLYMESH_FINGERPRINT_CACHE.get(poly_mesh.resolve())
    if cached and cached[0] == stat_key:
        return cached[1]
    digest = hashlib.sha256()
    files = {}
    for path in paths:
        file_digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                file_digest.update(chunk)
        value = file_digest.hexdigest()
        digest.update(f"{path.name}:{value}\n".encode())
        stat = path.stat()
        files[path.name] = {
            "size": stat.st_size,
            "mtime_ns": stat.st_mtime_ns,
            "sha256": value,
        }
    payload = {
        "algorithm": "sha256-polyMesh-v1",
        "region": region,
        "value": digest.hexdigest(),
        "files": files,
    }
    _POLYMESH_FINGERPRINT_CACHE[poly_mesh.resolve()] = (stat_key, payload)
    return payload


def _surface_film_mesh_fingerprints(case: Path) -> dict:
    return {
        "carrier": _poly_mesh_fingerprint(case, "region0"),
        "film": _poly_mesh_fingerprint(case, "filmRegion"),
    }


def _surface_film_mapping_quality(log_path: Path) -> dict:
    text = log_path.read_text(errors="replace") if log_path.is_file() else ""
    return _mapping_quality_from_log(text)


def _surface_film_mesh_quality(log_path: Path) -> dict:
    text = log_path.read_text(errors="replace")
    return _mesh_quality_from_log(text)

def _cleanup_managed_surface_film(case: Path) -> None:
    for directory in (
        case / "constant" / "filmRegion",
        case / "system" / "filmRegion",
        case / "0" / "filmRegion",
        case / ".prepfoam" / "surfaceFilm",
    ):
        shutil.rmtree(directory, ignore_errors=True)
    for path in (
        case / "constant" / "surfaceFilmProperties",
        case / ".prepfoam" / "surface-film" / "surfaceFilmProperties.disabled",
        case / ".prepfoam_surface_film.json",
    ):
        path.unlink(missing_ok=True)
    _unregister_film_region(case)


def _surface_film_readiness(case: Path) -> dict:
    metadata = {}
    metadata_path = case / ".prepfoam_surface_film.json"
    if metadata_path.is_file():
        try:
            metadata = json.loads(metadata_path.read_text())
        except json.JSONDecodeError:
            metadata = {}
    solver_profile = str(metadata.get("solver_profile") or detect_firefoam_profile(case))
    declared_fields = ((metadata.get("profile_plan") or {}).get("required_fields") or [])
    field_names = tuple(declared_fields) or (
        REQUIRED_FILM_FIELDS if solver_profile == DEFAULT_FIRE_PROFILE else ("Tf", "Uf", "deltaf")
    )
    required = (
        case / "constant" / "surfaceFilmProperties",
        case / "constant" / "filmRegion" / "polyMesh" / "points",
        case / "system" / "filmRegion" / "fvSchemes",
        case / "system" / "filmRegion" / "fvSolution",
        case / "constant" / "regionProperties",
        *(case / "0" / "filmRegion" / name for name in field_names),
    )
    missing = [str(path.relative_to(case)) for path in required if not path.is_file()]
    recorded_fingerprints = metadata.get("mesh_fingerprints") or {}
    current_fingerprints = _surface_film_mesh_fingerprints(case)
    active = False
    properties = case / "constant" / "surfaceFilmProperties"
    if properties.is_file():
        active = bool(re.search(
            r"^\s*active\s+true\s*;",
            properties.read_text(errors="replace"),
            re.MULTILINE,
        ))
    atomic_audit = None
    if solver_profile == DEFAULT_FIRE_PROFILE and not missing and not stale_regions and active:
        result = audit_fm_v2306_case(case, FM_CHARRING_RACK_BUNDLE)
        atomic_audit = {
            "passed": result["passed"],
            "failures": result["failures"],
        }
    return _surface_film_readiness_projection(
        solver_profile=solver_profile,
        default_solver_profile=DEFAULT_FIRE_PROFILE,
        setup_profile=metadata.get("setup_profile"),
        tutorial_reference=metadata.get("tutorial_reference"),
        missing=missing,
        recorded_fingerprints=recorded_fingerprints,
        current_fingerprints=current_fingerprints,
        active=active,
        atomic_audit=atomic_audit,
    )


def _set_surface_film_active(case: Path, active: bool) -> bool:
    properties = case / "constant" / "surfaceFilmProperties"
    disabled = case / ".prepfoam" / "surface-film" / "surfaceFilmProperties.disabled"
    if active and not properties.is_file() and disabled.is_file():
        properties.parent.mkdir(parents=True, exist_ok=True)
        disabled.replace(properties)
    if not active and properties.is_file():
        disabled.parent.mkdir(parents=True, exist_ok=True)
        properties.replace(disabled)
        return True
    if not properties.is_file():
        return False
    text = properties.read_text(errors="replace")
    replacement = f"active          {'true' if active else 'false'};"
    updated, count = re.subn(
        r"(?m)^\s*active\s+(?:true|false)\s*;",
        replacement,
        text,
        count=1,
    )
    if count == 0:
        raise ValueError(
            "constant/surfaceFilmProperties has no root active true/false entry"
        )
    if updated != text:
        temporary = properties.with_name(f".{properties.name}.{uuid4().hex}.tmp")
        try:
            temporary.write_text(updated)
            temporary.replace(properties)
        finally:
            temporary.unlink(missing_ok=True)
    return True


def _write_water_suppression(case: Path, suppression: SuppressionConfig) -> None:
    if suppression.surface_film:
        required_region = case / "constant" / "filmRegion" / "polyMesh" / "points"
        if required_region.is_file():
            _set_surface_film_active(case, True)
        readiness = _surface_film_readiness(case)
        if readiness["missing"]:
            raise ValueError(
                "Thermodynamic surface film requires a prepared fireFoam filmRegion; "
                f"missing: {', '.join(readiness['missing'])}"
            )
        if not readiness["active"]:
            raise ValueError(
                "Thermodynamic surface film requires constant/surfaceFilmProperties with active true"
            )
    else:
        _set_surface_film_active(case, False)
    constant = case / "constant"
    constant.mkdir(parents=True, exist_ok=True)
    (constant / "reactingCloud1Properties").write_text(
        _render_reacting_cloud(suppression)
    )
    active_heads = [head for head in suppression.sprinklers if head.enabled]
    if (not suppression.enabled or not active_heads) and not suppression.surface_film:
        return
    runtime_heads = [
        head
        for head in suppression.sprinklers
        if head.enabled and head.activation_mode == "rti_runtime"
    ]
    if suppression.enabled and runtime_heads:
        _prepare_rti_runtime(case)
    thermo_path = constant / "thermophysicalProperties"
    if not thermo_path.is_file():
        raise ValueError("thermophysicalProperties is required for water injection")
    thermo = thermo_path.read_text()
    if not re.search(r"\bliquids\s*\{", thermo):
        thermo = thermo.rstrip() + "\n\nliquids\n{\n    H2O;\n}\n"
    elif not re.search(r"\bliquids\s*\{[^}]*\bH2O\b", thermo, re.DOTALL):
        thermo = re.sub(
            r"(\bliquids\s*\{)", r"\1\n    H2O;", thermo, count=1,
        )
    if not re.search(r"\bsolids\s*\{", thermo):
        thermo = thermo.rstrip() + "\n\nsolids\n{}\n"
    thermo_path.write_text(thermo)
    if not suppression.enabled or not active_heads:
        return


def _prepare_rti_runtime(case: Path) -> None:
    if not RTI_MODEL_SOURCE.is_dir():
        raise ValueError(f"prepFoam RTIModel source is missing: {RTI_MODEL_SOURCE}")

    build = subprocess.run(
        [
            "bash",
            "-c",
            (
                f"source '{FOAM_BASHRC}' >/dev/null 2>&1 && "
                f"cd '{RTI_MODEL_SOURCE}' && wmake libso"
            ),
        ],
        capture_output=True,
        text=True,
        timeout=180,
    )
    if build.returncode != 0:
        detail = (build.stderr or build.stdout).strip().splitlines()[-8:]
        raise ValueError("Unable to build prepFoam RTIModel:\n" + "\n".join(detail))

    staged_source = case / ".prepfoam" / "openfoam" / "RTIModel"
    shutil.copytree(
        RTI_MODEL_SOURCE,
        staged_source,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("lnInclude", "linux*", "*.dep"),
    )

    control_path = case / "system" / "controlDict"
    if not control_path.is_file():
        raise ValueError("system/controlDict is required for the RTI runtime model")
    control_path.write_text(
        _ensure_root_foam_list_value(
            control_path.read_text(),
            "libs",
            f'"{RTI_MODEL_LIBRARY}"',
        )
    )


def _ensure_root_foam_list_value(text: str, key: str, value: str) -> str:
    depth = 0
    offset = 0
    opening = None
    for line in text.splitlines(keepends=True):
        code = line.split("//", 1)[0]
        if depth == 0 and re.match(rf"^\s*{re.escape(key)}(?:\s*\(|\s*$)", code):
            opening = text.find("(", offset)
            if opening < 0:
                raise ValueError(f"unterminated OpenFOAM list: {key}")
            break
        depth += code.count("{") - code.count("}")
        offset += len(line)

    if opening is None:
        return text.rstrip() + f"\n\n{key}\n(\n    {value}\n);\n"

    closing = text.find(")", opening + 1)
    if closing < 0:
        raise ValueError(f"unterminated OpenFOAM list: {key}")
    if value.strip('"') in text[opening + 1:closing]:
        return text
    return text[:closing] + f"\n    {value}\n" + text[closing:]


def _persist_suppression(case: Path, suppression: SuppressionConfig) -> None:
    path = case / CASE_METADATA
    try:
        metadata = json.loads(path.read_text()) if path.is_file() else {}
    except json.JSONDecodeError:
        metadata = {}
    metadata.setdefault("schema_version", "1")
    metadata.setdefault("case_name", case.name)
    metadata.setdefault("workflow", {})["suppression"] = suppression.model_dump(mode="json")
    path.write_text(json.dumps(metadata, indent=2) + "\n")


def _upsert_foam_block(container: str, name: str, rendered: str) -> str:
    match = re.search(rf"(?m)^\s*{re.escape(name)}\s*\{{", container)
    if not match:
        return container.rstrip() + "\n\n" + rendered.strip() + "\n"
    opening = container.find("{", match.start())
    depth = 0
    closing = -1
    for index in range(opening, len(container)):
        if container[index] == "{":
            depth += 1
        elif container[index] == "}":
            depth -= 1
            if depth == 0:
                closing = index + 1
                break
    if closing < 0:
        raise ValueError(f"unterminated OpenFOAM block: {name}")
    return container[:match.start()] + rendered.strip() + container[closing:]


def _write_live_sprinkler_probes(
    case: Path,
    heads: list[SprinklerHead],
    interval: float,
) -> None:
    locations = "\n".join(
        f"            {_foam_vector(head.position)}"
        for head in heads
    )
    rendered = f"""    prepFoamSprinklerFeedback
    {{
        type            probes;
        libs            (sampling);
        writeControl    adjustableRunTime;
        writeInterval   {interval:.9g};
        probeLocations
        (
{locations}
        );
        fields          (T U);
    }}"""
    control = case / "system" / "controlDict"
    text = control.read_text()
    functions = _foam_block(text, "functions")
    if functions is None:
        text = text.rstrip() + f"\n\nfunctions\n{{\n{rendered}\n}}\n"
    else:
        updated = _upsert_foam_block(
            functions,
            "prepFoamSprinklerFeedback",
            rendered,
        )
        text = text.replace(functions, updated, 1)
    control.write_text(text)


def _latest_numeric_time(case: Path) -> float:
    values = []
    for path in case.iterdir():
        if not path.is_dir():
            continue
        try:
            values.append(float(path.name))
        except ValueError:
            continue
    return max(values, default=0.0)


def _probe_rows(path: Path, vector: bool) -> dict[float, list]:
    rows: dict[float, list] = {}
    if not path.is_file():
        return rows
    for line in path.read_text(errors="replace").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        try:
            time = float(stripped.split(maxsplit=1)[0])
        except (ValueError, IndexError):
            continue
        if vector:
            values = [
                tuple(float(component) for component in match.split())
                for match in re.findall(r"\(([^()]+)\)", stripped)
            ]
        else:
            try:
                values = [
                    float(value)
                    for value in stripped.split()[1:]
                ]
            except ValueError:
                continue
        rows[time] = values
    return rows


def _latest_live_probe_sample(case: Path, count: int) -> tuple[float, list[float], list[float]]:
    root = case / "postProcessing" / "prepFoamSprinklerFeedback"
    temperatures: dict[float, list] = {}
    velocities: dict[float, list] = {}
    for path in root.glob("*/T"):
        temperatures.update(_probe_rows(path, vector=False))
    for path in root.glob("*/U"):
        velocities.update(_probe_rows(path, vector=True))
    common = sorted(set(temperatures) & set(velocities))
    if not common:
        raise ValueError("sprinkler feedback probes produced no common T/U sample")
    time = common[-1]
    t_values = temperatures[time]
    u_vectors = velocities[time]
    if len(t_values) < count or len(u_vectors) < count:
        raise ValueError(
            f"sprinkler feedback expected {count} probes, got "
            f"T={len(t_values)} U={len(u_vectors)}"
        )
    speeds = [
        sqrt(sum(component * component for component in vector))
        for vector in u_vectors[:count]
    ]
    return time, t_values[:count], speeds


def _run_live_sprinkler_feedback(
    case: Path,
    application: str,
    cd: ControlDictOverrides,
    suppression: SuppressionConfig,
    log,
) -> int:
    heads = [
        head
        for head in suppression.sprinklers
        if head.enabled and head.activation_mode == "live_temperature"
    ]
    if not heads:
        return _shell(log, f"{application} -case .", cwd=case)
    for head in heads:
        _validate_sprinkler(head)
        head.triggered_activation_time = None

    interval = min(head.feedback_interval for head in heads)
    _write_live_sprinkler_probes(case, heads, interval)
    control_path = case / "system" / "controlDict"
    base_control = control_path.read_text()
    feedback_path = case / ".prepfoam_sprinkler_feedback.json"
    current_time = (
        _latest_numeric_time(case)
        if cd.start_from == "latestTime"
        else cd.start_time
    )
    target_time = cd.end_time
    element_temperatures = {
        head.name: head.ambient_temperature
        for head in heads
    }
    trace: list[dict] = []

    try:
        while current_time < target_time - 1.0e-12:
            for head in heads:
                if (
                    head.triggered_activation_time is None
                    and element_temperatures[head.name] >= head.activation_temperature
                ):
                    head.triggered_activation_time = current_time
            _write_water_suppression(case, suppression)
            _persist_suppression(case, suppression)

            segment_end = min(target_time, current_time + interval)
            segment_control = base_control
            for key, value in (
                ("startFrom", "latestTime"),
                ("stopAt", "endTime"),
                ("endTime", _fmt(segment_end)),
                ("writeControl", "adjustableRunTime"),
                ("writeInterval", _fmt(segment_end - current_time)),
            ):
                segment_control = _replace_entry(
                    segment_control,
                    key,
                    value,
                    append=True,
                )
            control_path.write_text(segment_control)
            _say(
                log,
                f"[feedback] solve {current_time:.6g} -> {segment_end:.6g} s",
            )
            rc = _shell(log, f"{application} -case .", cwd=case)
            if rc != 0:
                return rc

            sampled_time, gas_temperatures, gas_speeds = _latest_live_probe_sample(
                case,
                len(heads),
            )
            elapsed = max(sampled_time - current_time, 1.0e-12)
            for index, head in enumerate(heads):
                convective_rate = (
                    sqrt(max(gas_speeds[index], 1.0e-6))
                    / head.response_time_index
                )
                conductive_rate = (
                    head.conduction_factor / head.response_time_index
                )
                total_rate = convective_rate + conductive_rate
                equilibrium = (
                    convective_rate * gas_temperatures[index]
                    + conductive_rate * head.ambient_temperature
                ) / total_rate
                previous = element_temperatures[head.name]
                updated = equilibrium + (
                    previous - equilibrium
                ) * exp(-total_rate * elapsed)
                element_temperatures[head.name] = updated
                if (
                    head.triggered_activation_time is None
                    and updated >= head.activation_temperature
                ):
                    head.triggered_activation_time = sampled_time
                    _say(
                        log,
                        f"[feedback] {head.name} activated at {sampled_time:.6g} s "
                        f"(link {updated:.3f} K, gas {gas_temperatures[index]:.3f} K)",
                    )
                trace.append({
                    "time": sampled_time,
                    "head": head.name,
                    "gas_temperature": gas_temperatures[index],
                    "gas_speed": gas_speeds[index],
                    "element_temperature": updated,
                    "activated": head.triggered_activation_time is not None,
                    "activation_time": head.triggered_activation_time,
                })
            feedback_path.write_text(json.dumps({
                "schema_version": 1,
                "mode": "segmented_live_temperature_feedback",
                "sample_interval": interval,
                "trace": trace,
            }, indent=2) + "\n")
            if sampled_time <= current_time + 1.0e-12:
                raise ValueError(
                    "sprinkler feedback solver did not advance to a new written time"
                )
            current_time = sampled_time
    finally:
        control_path.write_text(base_control)

    _write_water_suppression(case, suppression)
    _persist_suppression(case, suppression)
    return 0


def _shell(log, cmd: str, cwd: Path) -> int:
    profile = getattr(_SOLVER_RUNTIME, "profile", None) or legacy_solver("fireFoam")
    full = (
        f"cd '{cwd}' && "
        f"{shell_prefix(profile)} "
        f"{cmd}"
    )
    proc = subprocess.Popen(
        ["bash", "-c", full],
        cwd=str(cwd), stdout=log, stderr=subprocess.STDOUT,
        env={**os.environ, "OMP_NUM_THREADS": "1"},
    )
    jobs.attach_current_process(proc.pid, cwd=cwd, command=cmd)
    return proc.wait()


def _sync_physical_model_metadata(case: Path) -> None:
    if not (case / PHYSICS_METADATA).is_file():
        return
    physical = _physical_model_status(case)
    physics_path = case / PHYSICS_METADATA
    try:
        physics_metadata = json.loads(physics_path.read_text())
    except (OSError, json.JSONDecodeError):
        physics_metadata = {}
    physics_metadata["validation"] = {
        **physics_metadata.get("validation", {}),
        "status": "validated" if physical["runtime"]["validated"] else "completed_no_mass_loss",
        "runtime": physical["runtime"],
    }
    physics_path.write_text(json.dumps(physics_metadata, indent=2) + "\n")

    workflow_path = case / CASE_METADATA
    try:
        workflow_metadata = json.loads(workflow_path.read_text())
    except (OSError, json.JSONDecodeError):
        return
    workflow_metadata.setdefault("workflow", {})["physicalModel"] = physical
    workflow_path.write_text(json.dumps(workflow_metadata, indent=2) + "\n")


_DECOMPOSE_PAR_DICT = """\
FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      decomposeParDict;
}}

numberOfSubdomains  {n};

// scotch handles snappy hex / gmsh tet equally well — no need to nudge
// nx/ny/nz like simpleCoeffs would.
method              scotch;
"""


def _patch_controlDict_resume(case: Path, cd: ControlDictOverrides) -> None:
    """Apply the requested run controls and resume from the latest time."""
    cd_path = case / "system" / "controlDict"
    if not cd_path.exists():
        return
    _apply_control_dict(case, cd)
    txt = cd_path.read_text()
    txt = re.sub(r"startFrom\s+\w+\s*;",  "startFrom       latestTime;", txt, count=1)
    txt = re.sub(r"stopAt\s+\w+\s*;",     "stopAt          endTime;",    txt, count=1)
    cd_path.write_text(txt)


def _write_decompose_par_dict(case: Path, n_procs: int) -> None:
    sys_dir = case / "system"
    sys_dir.mkdir(parents=True, exist_ok=True)
    (sys_dir / "decomposeParDict").write_text(
        format_openfoam_dictionary(_DECOMPOSE_PAR_DICT.format(n=n_procs))
    )


def _solid_mesh_regions(case: Path) -> list[str]:
    constant = case / "constant"
    if not constant.is_dir():
        return []
    regions = sorted(
        child.name
        for child in constant.iterdir()
        if child.is_dir()
        and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", child.name)
        and (child / "polyMesh" / "points").is_file()
    )
    if "filmRegion" in regions and not _surface_film_readiness(case)["active"]:
        regions.remove("filmRegion")
    return regions


def _write_region_decompose_par_dict(case: Path, region: str, n_procs: int) -> None:
    region_system = case / "system" / region
    region_system.mkdir(parents=True, exist_ok=True)
    (region_system / "decomposeParDict").write_text(
        format_openfoam_dictionary(_DECOMPOSE_PAR_DICT.format(n=n_procs))
    )


def _ensure_surface_source_patches(case: Path, sources: list[BurnerSource], log) -> None:
    boundary = case / "constant" / "polyMesh" / "boundary"
    if not boundary.is_file():
        return
    existing = set(boundary_patch_names(boundary))
    missing = [
        source
        for source in sources
        if source.delivery_mode == "surface_patch" and source.patch_name not in existing
    ]
    creatable = [source for source in missing if source.patch_creation is not None]
    if not creatable:
        return
    topo_actions = []
    patch_blocks = []
    for source in creatable:
        selection = source.patch_creation
        if selection.parent_patch not in existing:
            raise ValueError(
                f"{source.name}: parent patch {selection.parent_patch!r} is missing"
            )
        magnitude = sqrt(sum(value * value for value in selection.normal))
        normal = tuple(value / magnitude for value in selection.normal)
        point1 = tuple(
            center - selection.half_thickness * direction
            for center, direction in zip(selection.center, normal)
        )
        point2 = tuple(
            center + selection.half_thickness * direction
            for center, direction in zip(selection.center, normal)
        )
        face_set = f"prepFoam_{_foam_name(source.name)}_faces"
        topo_actions.extend([
            f"""\
    {{
        name    {face_set};
        type    faceSet;
        action  new;
        source  patchToFace;
        patch   {selection.parent_patch};
    }}""",
            f"""\
    {{
        name    {face_set};
        type    faceSet;
        action  subset;
        source  cylinderToFace;
        point1  ({_vec(point1)});
        point2  ({_vec(point2)});
        radius  {_fmt(selection.radius)};
    }}""",
        ])
        patch_blocks.append(f"""\
    {{
        name {source.patch_name};
        patchInfo
        {{
            type patch;
        }}
        constructFrom set;
        set {face_set};
    }}""")
    topo_dict = case / "system" / "prepFoamSurfacePatchTopoSetDict"
    topo_dict.write_text(f"""\
FoamFile
{{
    version 2.0;
    format ascii;
    class dictionary;
    object topoSetDict;
}}

actions
(
{chr(10).join(topo_actions)}
);
""")
    create_dict = case / "system" / "prepFoamSurfacePatchCreatePatchDict"
    create_dict.write_text(f"""\
FoamFile
{{
    version 2.0;
    format ascii;
    class dictionary;
    object createPatchDict;
}}

pointSync false;
patches
(
{chr(10).join(patch_blocks)}
);
""")
    _say(log, f"[stage] create {len(creatable)} surface source patch(es) from wall faces")
    if _shell(log, f"topoSet -case . -dict {topo_dict}", cwd=case) != 0:
        raise RuntimeError("topoSet failed while selecting surface source faces")
    for source in creatable:
        face_set = f"prepFoam_{_foam_name(source.name)}_faces"
        if _cell_set_size(case / "constant" / "polyMesh" / "sets" / face_set) == 0:
            raise ValueError(
                f"{source.name}: patch_creation selected no faces on "
                f"{source.patch_creation.parent_patch}"
            )
    if _shell(log, f"createPatch -case . -overwrite -dict {create_dict}", cwd=case) != 0:
        raise RuntimeError("createPatch failed for surface source patch")


def _ensure_source_chemistry(
    case: Path,
    sources: list[BurnerSource],
) -> dict | None:
    requested = {
        source.fuel_species
        for source in sources
        if source.source_mode == "fuel"
    }
    if not requested:
        return None
    if len(requested) != 1:
        raise ValueError(
            "FireFOAM v2206 singleStepReactingMixture supports one primary fuel; "
            f"active sources request {', '.join(sorted(requested))}"
        )
    fuel = next(iter(requested))
    properties = case / "constant" / "thermophysicalProperties"
    current = ""
    if properties.is_file():
        match = re.search(
            r"^\s*fuel\s+([A-Za-z_][A-Za-z0-9_]*)\s*;",
            properties.read_text(errors="replace"),
            re.MULTILINE,
        )
        current = match.group(1) if match else ""
    field_ready = (case / "0" / fuel).is_file()
    if current == fuel and field_ready:
        return None
    return install_single_step_gas_chemistry(case, cast(FuelSpecies, fuel))


def _write_burner_sources(case: Path, sources: list[BurnerSource]) -> None:
    system = case / "system"
    constant = case / "constant"
    system.mkdir(parents=True, exist_ok=True)
    constant.mkdir(parents=True, exist_ok=True)

    volume_sources = [
        source for source in sources if source.delivery_mode == "volume"
    ]
    surface_sources = [
        source for source in sources if source.delivery_mode == "surface_patch"
    ]
    apply_surface_fuel_sources(case, surface_sources)

    actions = []
    option_blocks = []
    for source in volume_sources:
        cell_set = f"prepFoam_{_foam_name(source.name)}_cells"
        if source.shape == "box":
            box_min = source.box_min or tuple(
                value - source.radius for value in source.position
            )
            box_max = source.box_max or tuple(
                value + source.radius for value in source.position
            )
            selection = (
                "        source  boxToCell;\n"
                f"        box     ({_vec(box_min)}) ({_vec(box_max)});"
            )
        else:
            selection = (
                "        source  sphereToCell;\n"
                f"        centre  ({_vec(source.position)});\n"
                f"        radius  {_fmt(source.radius)};"
            )
        actions.append(f"""\
    {{
        name    {cell_set};
        type    cellSet;
        action  new;
{selection}
    }}""")

        if source.source_mode == "fuel":
            mass_flow = effective_mass_flow(source)
            option_blocks.append(f"""\
prepFoam_{source.name}_fuel
{{
    type            scalarSemiImplicitSource;
    active          yes;
    timeStart       {_fmt(source.start_time)};
    duration        {_fmt(source.duration)};
    selectionMode   cellSet;
    cellSet         {cell_set};
    volumeMode      absolute;
    sources
    {{
        rho         ({_fmt(mass_flow)} 0);
        {source.fuel_species}    ({_fmt(mass_flow)} 0);
    }}
}}""")
            power = source.pilot_power
        else:
            power = source.target_hrr or 0.0
        if power > 0:
            option_blocks.append(f"""\
prepFoam_{source.name}_heat
{{
    type            scalarSemiImplicitSource;
    active          yes;
    timeStart       {_fmt(source.start_time)};
    duration        {_fmt(source.duration)};
    selectionMode   cellSet;
    cellSet         {cell_set};
    volumeMode      absolute;
    sources
    {{
        h           ({_fmt(power)} 0);
    }}
}}""")

    (system / "topoSetDict").write_text(f"""\
FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      topoSetDict;
}}

actions
(
{chr(10).join(actions)}
);
""")

    begin = "// PREPFOAM-BURNER-SOURCES-BEGIN"
    end = "// PREPFOAM-BURNER-SOURCES-END"
    block = f"{begin}\n" + "\n\n".join(option_blocks) + f"\n{end}"
    path = constant / "fvOptions"
    if path.is_file():
        text = path.read_text()
    else:
        text = """\
FoamFile
{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      fvOptions;
}

// ************************************************************************* //
"""
    if begin in text and end in text:
        prefix = text.split(begin, 1)[0].rstrip()
        suffix = text.split(end, 1)[1].lstrip()
        text = f"{prefix}\n\n{block}\n\n{suffix}"
    else:
        footer = "// ************************************************************************* //"
        if footer in text:
            prefix, suffix = text.rsplit(footer, 1)
            text = f"{prefix.rstrip()}\n\n{block}\n\n{footer}{suffix}"
        else:
            text = f"{text.rstrip()}\n\n{block}\n"
    path.write_text(text)


def _persist_sources(case: Path, sources: list[BurnerSource]) -> None:
    payload = {
        "schema_version": 1,
        "sources": [
            {
                **source.model_dump(mode="json"),
                "effective_fuel_mass_flow_rate": (
                    effective_mass_flow(source)
                    if source.source_mode == "fuel" and not source.time_series
                    else None
                ),
                "mapping": (
                    "boundary_mass_flow"
                    if source.delivery_mode == "surface_patch"
                    else "volume_fvOption"
                ),
            }
            for source in sources
        ],
    }
    (case / ".prepfoam_sources.json").write_text(json.dumps(payload, indent=2) + "\n")


def _cell_set_size(path: Path) -> int:
    if not path.is_file():
        return 0
    match = re.search(r"\n(\d+)\s*\(", path.read_text(errors="replace"))
    return int(match.group(1)) if match else 0


def _foam_name(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", value)
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"set_{cleaned}"
    return cleaned


def _vec(values: list[float]) -> str:
    return " ".join(_fmt(float(v)) for v in values)


def _detect_mesh_kind(case: Path) -> str:
    """How was constant/polyMesh produced?

    Priority:
      1. `.viscfd_mesh_kind` marker (written by /geometry/generate).
      2. Existence of `constant/polyMesh/points` with NO `mesh.msh`
         (case loaded from a sidecar-less snappy bundle).
      3. Default to "gmsh" so legacy behaviour (gmshToFoam) still triggers.
    """
    marker = case / ".viscfd_mesh_kind"
    if marker.exists():
        kind = marker.read_text().strip()
        if kind in ("snappyHexMesh", "blockMesh", "gmsh"):
            return kind
    has_poly = (case / "constant" / "polyMesh" / "points").exists()
    has_msh = (case / "mesh.msh").exists()
    if has_poly and not has_msh:
        return "snappyHexMesh"
    return "gmsh"


def _say(log, msg: str) -> None:
    log.write(msg + "\n")
    log.flush()


def _bootstrap_template(case: Path, tutorial_path: str | None) -> None:
    src = Path(tutorial_path) if tutorial_path else DEFAULT_TUTORIAL
    (case / "0").mkdir(exist_ok=True)
    (case / "constant").mkdir(exist_ok=True)
    (case / "system").mkdir(exist_ok=True)
    material_setup = (case / ".prepfoam_materials.json").is_file()
    if (src / "constant").exists():
        for f in (src / "constant").iterdir():
            dst = case / "constant" / f.name
            if material_setup and f.name == "pyrolysisZones" and dst.is_file():
                continue
            if f.is_dir():
                shutil.copytree(f, dst, dirs_exist_ok=True)
            else:
                shutil.copy2(f, dst)
    if (src / "system").exists():
        for name in ("controlDict", "fvSchemes", "fvSolution", "decomposeParDict"):
            sp = src / "system" / name
            if sp.exists():
                shutil.copy2(sp, case / "system" / name)
    orig = src / "0.orig"
    if orig.exists():
        for f in orig.iterdir():
            shutil.copy2(f, case / "0" / f.name)


def _apply_fire_physical_model(case: Path, model: FirePhysicalModelOverrides) -> None:
    if model.radiative_fraction is not None:
        path = case / "constant" / "radiationProperties"
        if not path.is_file():
            raise RuntimeError("radiative fraction requires constant/radiationProperties")
        text, count = re.subn(
            r"(?m)^(\s*EhrrCoeff\s+)[^;]+;",
            rf"\g<1>{_fmt(model.radiative_fraction)};",
            path.read_text(),
            count=1,
        )
        if count != 1:
            raise RuntimeError(
                "radiationProperties does not expose greyMeanAbsorptionEmission EhrrCoeff"
            )
        path.write_text(text)
    if model.gravity is not None:
        path = case / "constant" / "g"
        if not path.is_file():
            raise RuntimeError("gravity override requires constant/g")
        vector = " ".join(_fmt(float(value)) for value in model.gravity)
        text, count = re.subn(
            r"(?m)^(\s*value\s+)\([^;]+\);",
            rf"\g<1>({vector});",
            path.read_text(),
            count=1,
        )
        if count != 1:
            raise RuntimeError("constant/g does not contain a vector value")
        path.write_text(text)
    metadata_path = case / PHYSICS_METADATA
    try:
        metadata = json.loads(metadata_path.read_text()) if metadata_path.is_file() else {}
    except json.JSONDecodeError:
        metadata = {}
    metadata["gas_phase_overrides"] = {
        "radiative_fraction": model.radiative_fraction,
        "gravity": list(model.gravity) if model.gravity is not None else None,
        "openfoam_mapping": {
            "radiative_fraction": "constant/radiationProperties greyMeanAbsorptionEmission.EhrrCoeff",
            "gravity": "constant/g value",
        },
        "provenance": model.provenance,
    }
    metadata_path.write_text(json.dumps(metadata, indent=2) + "\n")


def _apply_control_dict(case: Path, cd: ControlDictOverrides) -> None:
    """Patch system/controlDict scalar entries to the requested values."""
    cd_file = case / "system" / "controlDict"
    if not cd_file.exists():
        return
    t = cd_file.read_text()
    replacements = {
        "application":     cd.application,
        "startFrom":       cd.start_from,
        "stopAt":          "endTime",
        "startTime":       _fmt(cd.start_time),
        "endTime":         _fmt(cd.end_time),
        "deltaT":          _fmt(cd.delta_t),
        "writeControl":    cd.write_control,
        "writeInterval":   _fmt(cd.write_interval),
        "purgeWrite":      str(cd.purge_write),
        "writeFormat":     cd.write_format,
        "writePrecision":  str(cd.write_precision),
        "adjustTimeStep":  "yes" if cd.adjust_time_step else "no",
        "maxCo":           _fmt(cd.max_co),
        "maxDi":           _fmt(cd.max_di),
        "maxDeltaT":       _fmt(cd.max_delta_t),
    }
    for k, v in replacements.items():
        t = _replace_entry(t, k, v, append=True)
    cd_file.write_text(t)


def _fmt(v: float) -> str:
    if isinstance(v, float) and v.is_integer():
        return f"{int(v)}"
    return f"{v}"


def _patch_boundary_types(
    boundary_path: Path,
    patch_types: dict[str, Literal["wall", "patch", "symmetry", "empty"]] | None = None,
) -> None:
    if not boundary_path.exists():
        return
    t = boundary_path.read_text()
    requested = {"Floor": "wall", "Ceiling": "wall", "Stack": "wall"}
    requested.update(patch_types or {})
    for name, patch_type in requested.items():
        block_re = re.compile(
            rf"(^\s*{re.escape(name)}\s*\n\s*\{{)(.*?)(^\s*\}})",
            flags=re.MULTILINE | re.DOTALL,
        )

        def replace_type(match: re.Match[str]) -> str:
            body = re.sub(
                r"(^\s*type\s+)[^;]+;",
                rf"\g<1>{patch_type};",
                match.group(2),
                count=1,
                flags=re.MULTILINE,
            )
            body = re.sub(
                r"(^\s*physicalType\s+)[^;]+;",
                rf"\g<1>{patch_type};",
                body,
                count=1,
                flags=re.MULTILINE,
            )
            return f"{match.group(1)}{body}{match.group(3)}"

        t = block_re.sub(replace_type, t, count=1)
    boundary_path.write_text(t)


def _apply_bc_overrides(case: Path, overrides: list[BCValueOverride]) -> None:
    """Rewrite one patch entry in a 0/<field> file.

    Naive regex replacement — finds the patch's block and rewrites its
    `type`/`value`. Robust enough for the structured files produced by
    `_rewrite_bcs.py`.
    """
    zero_dir = case / "0"
    for ov in overrides:
        f = zero_dir / ov.field
        if not f.exists():
            continue
        t = f.read_text()
        # match  PatchName { ... }  block (non-greedy)
        block_re = re.compile(
            rf"({re.escape(ov.patch)}\s*\{{)([^{{}}]*?)(\}})",
            flags=re.DOTALL,
        )
        new_body = f"\n        type            {ov.bc_type};\n"
        if ov.bc_type not in ("noSlip", "zeroGradient", "empty", "symmetry"):
            new_body += f"        value           uniform {ov.value};\n    "
        else:
            new_body += "    "
        t_new, n = block_re.subn(rf"\g<1>{new_body}\g<3>", t, count=1)
        if n:
            f.write_text(t_new)
