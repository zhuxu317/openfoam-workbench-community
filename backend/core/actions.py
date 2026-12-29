"""Action vocabulary the AI Co-Pilot can emit.

The agent never mutates server state directly. Instead it returns a
sequence of typed *actions*, and the frontend dispatcher replays each one
against the live workflow — same `emit('update', …)` plumbing the user
hits when they click buttons by hand.

Why a discriminated union (not free-form text):
  * deterministic execution — every action maps to a well-tested code
    path that already powers the manual flow
  * visual feedback per step — each action carries enough context for
    TreeNav to light up the right section while it runs
 * provider agnostic — Codex and OpenAI-compatible APIs both output
    the same JSON shape; only the textual planner prompt changes

Each action carries an optional `narration` so the LLM can talk while
acting. The dispatcher shows narration in the chat panel; an empty
narration means "do it silently".
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from types import MappingProxyType
from typing import Any, Literal, Mapping, Union

from pydantic import BaseModel, Field, model_validator

from core.freecad_geometry import CadFaceSelector, CadPrimitive, EditablePrimitiveParameter

from core.source_boundaries import (
    BurnerSourceConfig,
    SourceTimePoint,
    SurfacePatchSelection,
)
from core.solid_reactions import SolidReactionNetwork
from core.geometry_studio import GeometryCommand


# ---------------------------------------------------------------------------
# Each action is a Pydantic model. The discriminator is the `kind` field —
# matches Vue's `actionKind` in the dispatcher.
# ---------------------------------------------------------------------------


class _BaseAction(BaseModel):
    """Common fields shared by every action."""
    narration: str = ""           # what to say in the chat panel while running
    # Optional override of the tree section to highlight while running.
    # When empty the dispatcher infers it from `kind` (most actions have
    # an obvious owning section).
    highlight_section: str | None = None


# ---- Conversational / navigational ----------------------------------------

class NarrateAction(_BaseAction):
    kind: Literal["narrate"] = "narrate"
    # `narration` carries the text; this action has no side effect.


class NavigateAction(_BaseAction):
    kind: Literal["navigate"] = "navigate"
    # tree node id, e.g. "geom_params", "bc_overview", "solver_run", …
    node: str


# ---- Geometry --------------------------------------------------------------

class PickTemplateAction(_BaseAction):
    """Use one of the seeded geometry presets."""
    kind: Literal["pick_template"] = "pick_template"
    key: Literal["fm_paper", "datacenter", "warehouse", "tall_stack"]


class AddExampleCaseAction(_BaseAction):
    """Register an existing Case or Tutorial in the user's local gallery."""
    kind: Literal["add_example_case"] = "add_example_case"
    source_type: Literal["case", "tutorial"] = "case"
    source_path: str = Field(..., min_length=1)
    title: str | None = Field(None, max_length=120)
    favorite: bool = False


class SetExampleCaseFavoriteAction(_BaseAction):
    kind: Literal["set_example_case_favorite"] = "set_example_case_favorite"
    entry_key: str | None = None
    source_type: Literal["case", "tutorial"] = "case"
    source_path: str | None = None
    favorite: bool = True
    builtin: bool = False

    @model_validator(mode="after")
    def require_gallery_reference(self):
        if not self.entry_key and not self.source_path:
            raise ValueError("entry_key or source_path is required")
        return self


class RemoveExampleCaseAction(_BaseAction):
    """Remove a gallery registration or hide a built-in card without deleting files."""
    kind: Literal["remove_example_case"] = "remove_example_case"
    entry_key: str | None = None
    source_type: Literal["case", "tutorial"] = "case"
    source_path: str | None = None
    builtin: bool = False

    @model_validator(mode="after")
    def require_gallery_reference(self):
        if not self.entry_key and not self.source_path:
            raise ValueError("entry_key or source_path is required")
        return self


class SetGeometryParamAction(_BaseAction):
    """Edit a single field in the geometry parameter form."""
    kind: Literal["set_geometry_param"] = "set_geometry_param"
    param: str               # e.g. "pad_y", "unit", "shelf_thickness"
    value: float | int       # numeric value


class SetOpenScadParametersAction(_BaseAction):
    """Atomically edit existing top-level numeric controls in freeform.scad."""
    kind: Literal["set_openscad_parameters"] = "set_openscad_parameters"
    values: dict[str, float | int] = Field(min_length=1)


class RemoveOpenScadModuleAction(_BaseAction):
    """Remove one existing semantic OpenSCAD geometry module by exact name."""
    kind: Literal["remove_openscad_module"] = "remove_openscad_module"
    module_name: str = Field(..., pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")


class EditOpenScadGeometryAction(_BaseAction):
    """Apply a bounded natural-language edit to the current OpenSCAD source."""
    kind: Literal["edit_openscad_geometry"] = "edit_openscad_geometry"
    instruction: str = Field(..., min_length=3, max_length=4000)


class CadTranslateAction(_BaseAction):
    kind: Literal["cad.translate"] = "cad.translate"
    entity_id: str = Field(..., min_length=1, max_length=120, pattern=r"^[A-Za-z][A-Za-z0-9_.-]*$")
    delta_m: tuple[float, float, float]
    coordinate_system: Literal["world"] = "world"

    @model_validator(mode="after")
    def validate_delta(self):
        if not all(math.isfinite(value) for value in self.delta_m):
            raise ValueError("delta_m must contain finite metre values")
        return self


class CadRotateAction(_BaseAction):
    kind: Literal["cad.rotate"] = "cad.rotate"
    entity_id: str = Field(..., min_length=1, max_length=120, pattern=r"^[A-Za-z][A-Za-z0-9_.-]*$")
    axis: tuple[float, float, float]
    angle_deg: float
    center_m: tuple[float, float, float] = (0.0, 0.0, 0.0)
    coordinate_system: Literal["world"] = "world"

    @model_validator(mode="after")
    def validate_axis_angle(self):
        values = (*self.axis, self.angle_deg, *self.center_m)
        if not all(math.isfinite(value) for value in values):
            raise ValueError("rotation axis, angle and center must be finite")
        if math.sqrt(sum(value * value for value in self.axis)) <= 1.0e-12:
            raise ValueError("rotation axis must not be zero")
        return self


class CadRenameAction(_BaseAction):
    kind: Literal["cad.rename"] = "cad.rename"
    entity_id: str = Field(..., pattern=r"^cad_entity_[a-f0-9]{16}$")
    name: str = Field(..., pattern=r"^[A-Za-z_][A-Za-z0-9 _.-]{0,79}$")


class CadSetVisibilityAction(_BaseAction):
    kind: Literal["cad.set_visibility"] = "cad.set_visibility"
    entity_ids: list[str] = Field(..., min_length=1, max_length=100)
    visible: bool


class CadValidateAction(_BaseAction):
    kind: Literal["cad.validate"] = "cad.validate"


class CadInspectAction(_BaseAction):
    kind: Literal["cad.inspect"] = "cad.inspect"
    entity_ids: list[str] = Field(default_factory=list, max_length=100)
    include_faces: bool = True


class CadMeasureAction(_BaseAction):
    kind: Literal["cad.measure"] = "cad.measure"
    target_ids: list[str] = Field(..., min_length=1, max_length=100)
    quantities: list[Literal["area", "centroid", "normal", "bounds", "volume"]] = Field(..., min_length=1)


class CadSelectEntitiesAction(_BaseAction):
    kind: Literal["cad.select_entities"] = "cad.select_entities"
    entity_ids: list[str] = Field(..., min_length=1, max_length=100)
    replace: bool = True


class CadSelectFacesAction(_BaseAction):
    kind: Literal["cad.select_faces"] = "cad.select_faces"
    face_ids: list[str] = Field(..., min_length=1, max_length=500)
    replace: bool = True


class CadAssignPatchAction(_BaseAction):
    kind: Literal["cad.assign_patch"] = "cad.assign_patch"
    face_ids: list[str] = Field(..., min_length=1, max_length=500)
    patch_id: str | None = Field(None, pattern=r"^cad_patch_[a-z0-9_]{1,64}$")
    patch_name: str = Field(..., pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,79}$")
    semantic: Literal["inlet", "outlet", "wall", "symmetry", "movingWall"]
    selectors: list[CadFaceSelector] = Field(default_factory=list, max_length=20)


class CadUndoAction(_BaseAction):
    kind: Literal["cad.undo"] = "cad.undo"


class CadDiffAction(_BaseAction):
    kind: Literal["cad.diff"] = "cad.diff"
    left_revision_id: str = Field(..., pattern=r"^r[0-9]{6}_[a-f0-9]{12}$")
    right_revision_id: str = Field(..., pattern=r"^r[0-9]{6}_[a-f0-9]{12}$")


class CadCreatePrimitiveAction(_BaseAction):
    kind: Literal["cad.create_primitive"] = "cad.create_primitive"
    primitive: CadPrimitive


class CadBooleanPreviewAction(_BaseAction):
    kind: Literal["cad.boolean_preview"] = "cad.boolean_preview"
    operation: Literal["cut", "fuse", "common"]
    operand_entity_ids: list[str] = Field(..., min_length=2, max_length=100)
    result_name: str = Field(..., pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,79}$")


class CadBooleanApplyAction(_BaseAction):
    kind: Literal["cad.boolean_apply"] = "cad.boolean_apply"
    preview_id: str = Field(..., pattern=r"^cad_preview_[a-f0-9]{24}$")
    rematch_confirmations: dict[str, str] = Field(default_factory=dict)


class CadExtractFluidDomainAction(_BaseAction):
    kind: Literal["cad.extract_fluid_domain"] = "cad.extract_fluid_domain"
    enclosure_entity_id: str
    obstacle_entity_ids: list[str] = Field(..., min_length=1, max_length=99)
    result_name: str = Field("fluid_domain", pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,79}$")


class CadExportAction(_BaseAction):
    kind: Literal["cad.export"] = "cad.export"
    revision_id: str | None = Field(None, pattern=r"^r[0-9]{6}_[a-f0-9]{12}$")
    format: Literal["fcstd", "step", "brep"] = "fcstd"


class CadEditParameterAction(_BaseAction):
    kind: Literal["cad.edit_parameter"] = "cad.edit_parameter"
    entity_id: str = Field(..., pattern=r"^cad_entity_[a-f0-9]{16}$")
    parameter_name: EditablePrimitiveParameter
    value_m: float = Field(..., ge=0, le=1.0e6)


class CadApplyParameterEditAction(_BaseAction):
    kind: Literal["cad.apply_parameter_edit"] = "cad.apply_parameter_edit"
    preview_id: str = Field(..., pattern=r"^cad_param_preview_[a-f0-9]{24}$")
    rematch_confirmations: dict[str, str] = Field(default_factory=dict)


class SetBlockMeshDimensionsAction(_BaseAction):
    """Atomically edit dimensions exposed by the active blockMesh adapter."""
    kind: Literal["set_blockmesh_dimensions"] = "set_blockmesh_dimensions"
    values: dict[str, float | int] = Field(min_length=1)


class GenerateBlockMeshAction(_BaseAction):
    """Stage, validate and atomically install the active blockMesh recipe."""
    kind: Literal["generate_blockmesh"] = "generate_blockmesh"


class SetCaseNameAction(_BaseAction):
    kind: Literal["set_case_name"] = "set_case_name"
    case_name: str


class SetMeshMethodAction(_BaseAction):
    kind: Literal["set_mesh_method"] = "set_mesh_method"
    method: Literal["snappy", "gmsh"]


class GenerateGeometryAction(_BaseAction):
    """Run the geometry endpoint with the current form state — equivalent
    to clicking the blue 'Generate mesh' button."""
    kind: Literal["generate_geometry"] = "generate_geometry"


# ---- BCs -------------------------------------------------------------------

class AutoLabelBcsAction(_BaseAction):
    """Review unresolved boundaries from metadata with optional visual assistance."""
    kind: Literal["auto_label_bcs"] = "auto_label_bcs"
    view: Literal["three_quarter", "top", "side"] = "three_quarter"
    strategy: Literal["auto", "metadata", "visual"] = "auto"


# ---- Initial Conditions ---------------------------------------------------

class LoadIcDefaultsAction(_BaseAction):
    """Populate uniform_defaults from solver-aware presets."""
    kind: Literal["load_ic_defaults"] = "load_ic_defaults"


class AddIcRegionAction(_BaseAction):
    """Free-form add — caller specifies shape and overrides."""
    kind: Literal["add_ic_region"] = "add_ic_region"
    name: str
    role: Literal["ignition", "hot_spot", "cold_pocket", "tracer", "custom"] = "custom"
    target_region: str = Field("region0", pattern=r"^[A-Za-z][A-Za-z0-9_]*$|^region0$")
    shape: Literal["box", "sphere"] = "sphere"
    sphere_center: list[float] | None = None
    sphere_radius: float | None = None
    box_min: list[float] | None = None
    box_max: list[float] | None = None
    # field overrides — list of {field: str, value: str}
    field_values: list[dict] = Field(default_factory=list)


# ---- Monitor ---------------------------------------------------------------

class EnableVolumeSnapshotsAction(_BaseAction):
    kind: Literal["enable_volume_snapshots"] = "enable_volume_snapshots"
    interval: int = 100   # time-steps between snapshots


class AddCrossSectionAction(_BaseAction):
    kind: Literal["add_cross_section"] = "add_cross_section"
    name: str
    origin: list[float]
    normal: list[float]
    fields: list[str] = Field(default_factory=lambda: ["T", "U"])


class AddProbeAction(_BaseAction):
    kind: Literal["add_probe"] = "add_probe"
    name: str = Field(..., pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    position: list[float]
    fields: list[str] = Field(default_factory=lambda: ["T", "U"])


class UpdateProbeAction(_BaseAction):
    kind: Literal["update_probe"] = "update_probe"
    name: str = Field(..., pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    position: list[float] | None = None
    fields: list[str] | None = None


class RemoveProbeAction(_BaseAction):
    kind: Literal["remove_probe"] = "remove_probe"
    name: str = Field(..., pattern=r"^[A-Za-z][A-Za-z0-9_]*$")


class AddVolumeMonitorAction(_BaseAction):
    kind: Literal["add_volume_monitor"] = "add_volume_monitor"
    name: str = Field(..., pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    operation: Literal[
        "sum", "average", "volAverage", "volIntegrate",
        "weightedVolIntegrate", "min", "max",
    ] = "volIntegrate"
    fields: list[str] = Field(default_factory=lambda: ["Qdot"])
    region_type: Literal["all", "cellZone"] = "all"
    region_name: str = ""
    weight_field: str = ""
    write_interval: int = Field(1, ge=1)

    @model_validator(mode="after")
    def validate_weight_field(self):
        if self.operation == "weightedVolIntegrate" and not self.weight_field:
            raise ValueError("weightedVolIntegrate requires weight_field")
        return self


class AddCloudMonitorAction(_BaseAction):
    kind: Literal["add_cloud_monitor"] = "add_cloud_monitor"
    name: str = Field("water_inventory", pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    cloud: str = Field("reactingCloud1", pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    write_interval: int = Field(1, ge=1)


# ---- Solver ----------------------------------------------------------------

class SetSolverAction(_BaseAction):
    kind: Literal["set_solver"] = "set_solver"
    application: str          # "fireFoam", "buoyantPimpleFoam", …
    solver_profile: str | None = None
    capability_bundle: str | None = None
    fire_phase: Literal["startup", "free_burn", "suppression", "regression"] | None = None


class PhysicsMeshZoneAction(BaseModel):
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


class SetPhysicsMeshPlanAction(_BaseAction):
    kind: Literal["set_physics_mesh_plan"] = "set_physics_mesh_plan"
    zones: list[PhysicsMeshZoneAction] = Field(..., min_length=1, max_length=100)


class EvaluateFreeBurnGateAction(_BaseAction):
    kind: Literal["evaluate_free_burn_gate"] = "evaluate_free_burn_gate"
    free_burn_case_path: str
    pilot_off_time_s: float = Field(..., ge=0)
    evaluation_end_time_s: float = Field(..., gt=0)
    minimum_mean_hrr_w: float = Field(..., ge=0)
    minimum_final_hrr_w: float = Field(..., ge=0)
    minimum_retention_fraction: float = Field(..., ge=0, le=2)
    provenance: str = Field(..., min_length=1, max_length=2000)


class AddSprinklerAction(_BaseAction):
    kind: Literal["add_sprinkler"] = "add_sprinkler"
    name: str = Field(..., pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    position: list[float]
    direction: list[float] = Field(default_factory=lambda: [0, 0, -1])
    activation_mode: Literal[
        "scheduled", "rti_predicted", "rti_runtime", "live_temperature"
    ] = "scheduled"
    activation_time: float = Field(0.0, ge=0)
    response_time_index: float = Field(50.0, gt=0)
    activation_temperature: float = Field(341.15, ge=273.15)
    ambient_temperature: float = Field(293.15, ge=200)
    conduction_factor: float = Field(0.0, ge=0)
    predicted_activation_time: float | None = Field(None, ge=0)
    feedback_interval: float = Field(1.0, gt=0, le=60)
    duration: float = Field(30.0, gt=0)
    flow_input_mode: Literal["mass_flow", "k_factor"] = "mass_flow"
    operating_pressure_bar: float | None = Field(None, gt=0, le=1000)
    k_factor_lpm_bar_sqrt: float | None = Field(None, gt=0, le=1000)
    mass_flow_rate: float = Field(0.1, gt=0)
    injection_velocity: float = Field(8.0, gt=0)
    cone_inner_angle: float = Field(0.0, ge=0, lt=89)
    cone_outer_angle: float = Field(55.0, gt=0, lt=89)
    droplet_min_diameter: float = Field(2.0e-4, gt=0)
    droplet_mean_diameter: float = Field(5.0e-4, gt=0)
    droplet_max_diameter: float = Field(1.2e-3, gt=0)
    volume_median_diameter: float | None = Field(None, gt=0, le=0.02)
    distribution_spread: float = Field(2.5, gt=0)
    parcels_per_injector: int = Field(4000, ge=100, le=2_000_000)
    water_temperature: float = Field(300.0, ge=273.15, le=373.15)
    parameter_status: Literal[
        "source_backed", "user_supplied", "illustrative_default", "unknown"
    ] = "unknown"
    profile_id: str = Field("", max_length=200)
    profile_provenance: str = Field("", max_length=1000)


class UpdateSprinklerAction(_BaseAction):
    kind: Literal["update_sprinkler"] = "update_sprinkler"
    name: str = Field(..., pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    enabled: bool | None = None
    position: list[float] | None = None
    direction: list[float] | None = None
    activation_mode: Literal[
        "scheduled", "rti_predicted", "rti_runtime", "live_temperature"
    ] | None = None
    activation_time: float | None = Field(None, ge=0)
    response_time_index: float | None = Field(None, gt=0)
    activation_temperature: float | None = Field(None, ge=273.15)
    ambient_temperature: float | None = Field(None, ge=200)
    conduction_factor: float | None = Field(None, ge=0)
    predicted_activation_time: float | None = Field(None, ge=0)
    feedback_interval: float | None = Field(None, gt=0, le=60)
    duration: float | None = Field(None, gt=0)
    flow_input_mode: Literal["mass_flow", "k_factor"] | None = None
    operating_pressure_bar: float | None = Field(None, gt=0, le=1000)
    k_factor_lpm_bar_sqrt: float | None = Field(None, gt=0, le=1000)
    mass_flow_rate: float | None = Field(None, gt=0)
    injection_velocity: float | None = Field(None, gt=0)
    cone_inner_angle: float | None = Field(None, ge=0, lt=89)
    cone_outer_angle: float | None = Field(None, gt=0, lt=89)
    droplet_min_diameter: float | None = Field(None, gt=0)
    droplet_mean_diameter: float | None = Field(None, gt=0)
    droplet_max_diameter: float | None = Field(None, gt=0)
    volume_median_diameter: float | None = Field(None, gt=0, le=0.02)
    distribution_spread: float | None = Field(None, gt=0)
    parcels_per_injector: int | None = Field(None, ge=100, le=2_000_000)
    water_temperature: float | None = Field(None, ge=273.15, le=373.15)
    parameter_status: Literal[
        "source_backed", "user_supplied", "illustrative_default", "unknown"
    ] | None = None
    profile_id: str | None = Field(None, max_length=200)
    profile_provenance: str | None = Field(None, max_length=1000)


class RemoveSprinklerAction(_BaseAction):
    kind: Literal["remove_sprinkler"] = "remove_sprinkler"
    name: str = Field(..., pattern=r"^[A-Za-z][A-Za-z0-9_]*$")


class PrepareSurfaceFilmAction(_BaseAction):
    """Build and validate a one-cell filmRegion from exact mesh patches."""
    kind: Literal["prepare_surface_film"] = "prepare_surface_film"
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
    meshing_strategy: Literal["single_zone", "axis_split_no_downward"] = "single_zone"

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


class AddBurnerSourceAction(_BaseAction):
    kind: Literal["add_burner_source"] = "add_burner_source"
    name: str = Field(..., pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    source_mode: Literal["fuel", "prescribed_heat"] = "fuel"
    delivery_mode: Literal["volume", "surface_patch"] = "surface_patch"
    patch_name: str | None = Field(None, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    patch_creation: SurfacePatchSelection | None = None
    shape: Literal["sphere", "box"] = "sphere"
    position: list[float] = Field(default_factory=lambda: [0, 0, 0.2])
    radius: float = Field(0.15, gt=0)
    box_min: list[float] | None = None
    box_max: list[float] | None = None
    start_time: float = Field(..., ge=0)
    duration: float = Field(..., gt=0)
    target_hrr: float | None = Field(None, gt=0)
    fuel_species: Literal["CH4", "C3H8", "C3H6"]
    heat_of_combustion: float | None = Field(None, gt=0)
    fuel_mass_flow_rate: float | None = Field(None, gt=0)
    inlet_temperature: float = Field(..., ge=200, le=4000)
    time_series: list[SourceTimePoint] = Field(default_factory=list, max_length=10_000)
    profile_storage: Literal["inline_table", "csv_file"] = "inline_table"
    pilot_power: float = Field(0, ge=0)
    parameter_status: Literal[
        "source_backed", "user_supplied", "illustrative_default", "unknown"
    ] = "unknown"
    profile_id: str = Field("", max_length=200)
    profile_provenance: str = Field("", max_length=1000)
    note: str = Field("", max_length=1000)

    @model_validator(mode="after")
    def validate_delivery(self):
        BurnerSourceConfig.model_validate(
            self.model_dump(
                exclude={"kind", "narration", "highlight_section"},
            )
        )
        return self


class RemoveBurnerSourceAction(_BaseAction):
    kind: Literal["remove_burner_source"] = "remove_burner_source"
    name: str = Field(..., pattern=r"^[A-Za-z][A-Za-z0-9_]*$")


class AssignMaterialAction(_BaseAction):
    kind: Literal["assign_material"] = "assign_material"
    target: str = Field(..., min_length=1, max_length=200)
    material_id: str = Field(..., pattern=r"^[A-Za-z][A-Za-z0-9_.-]*$")
    region: str | None = None
    thickness: float | None = Field(None, gt=0)
    layers: int | None = Field(None, ge=1, le=200)
    rho: float | None = Field(None, gt=0)
    cp: float | None = Field(None, gt=0)
    kappa: float | None = Field(None, gt=0)
    char_rho: float | None = Field(None, gt=0)
    char_cp: float | None = Field(None, gt=0)
    char_kappa: float | None = Field(None, gt=0)
    pre_exponential_factor: float | None = Field(None, gt=0)
    activation_energy: float | None = Field(None, gt=0)
    activation_temperature: float | None = Field(None, gt=0)
    critical_temperature: float | None = Field(None, gt=0)
    reaction_order: float | None = Field(None, gt=0)
    heat_of_pyrolysis: float | None = Field(None, ge=0)
    char_heat_of_combustion: float | None = Field(None, ge=0)
    pyrolysate_heat_of_combustion: float | None = Field(None, ge=0)
    virgin_heat_of_combustion: float | None = Field(None, ge=0)
    absorptivity: float | None = Field(None, ge=0, le=1)
    emissivity: float | None = Field(None, ge=0, le=1)
    reaction_equation: str | None = Field(None, min_length=3, max_length=300)
    reaction_network: SolidReactionNetwork | None = None
    calibration_note: str = Field("", max_length=1000)


class AutoAssignMaterialsAction(_BaseAction):
    kind: Literal["auto_assign_materials"] = "auto_assign_materials"
    targets: list[str] = Field(default_factory=list, max_length=100)


class BuildMaterialRegionsAction(_BaseAction):
    kind: Literal["build_material_regions"] = "build_material_regions"
    overwrite_regions: bool = False


class CreatePyrolysisValidationCaseAction(_BaseAction):
    """Create a small active reactingOneDim PMMA case and switch to it."""
    kind: Literal["create_pyrolysis_validation_case"] = "create_pyrolysis_validation_case"
    case_name: str = Field(
        "pyrolysis_pmma_validation",
        pattern=r"^[A-Za-z][A-Za-z0-9_.-]{1,80}$",
    )
    end_time: float = Field(120.0, gt=0, le=3000)


class SetControlDictAction(_BaseAction):
    """One field at a time so the LLM doesn't have to know the whole schema."""
    kind: Literal["set_controldict"] = "set_controldict"
    field: Literal[
        "end_time", "delta_t", "write_interval", "write_control",
        "max_co", "max_di", "max_delta_t", "adjust_time_step",
    ]
    value: float | int | str | bool


class SetNProcsAction(_BaseAction):
    kind: Literal["set_n_procs"] = "set_n_procs"
    n: int


class RunSolverAction(_BaseAction):
    """Triggers /solver/run and waits for completion via residuals polling."""
    kind: Literal["run_solver"] = "run_solver"


class PauseSolverAction(_BaseAction):
    kind: Literal["pause_solver"] = "pause_solver"


class ResumeSolverAction(_BaseAction):
    kind: Literal["resume_solver"] = "resume_solver"


# ---- Results ---------------------------------------------------------------

class SetColormapAction(_BaseAction):
    kind: Literal["set_colormap"] = "set_colormap"
    name: Literal["BlackBody", "Inferno", "CoolWarm", "Viridis"]


class SetFieldAction(_BaseAction):
    """Switch the field being visualised in the results viewer."""
    kind: Literal["set_field"] = "set_field"
    field: str


class ToggleFlameAction(_BaseAction):
    """Turn the volumetric Qdot iso-surface overlay on or off."""
    kind: Literal["toggle_flame"] = "toggle_flame"
    on: bool = True


class SetViewportModeAction(_BaseAction):
    kind: Literal["set_viewport_mode"] = "set_viewport_mode"
    mode: Literal["geometry", "mesh", "results"]


class ReportPatchTemperatureAction(_BaseAction):
    kind: Literal["report_patch_temperature"] = "report_patch_temperature"
    monitor_name: str = Field(..., pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    patch: str = Field(..., pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")


# ---------------------------------------------------------------------------
# Discriminated union — used by /copilot/plan response validation.
# ---------------------------------------------------------------------------

class ResolveSettingsReferenceAction(_BaseAction):
    model_config = {'extra': 'forbid'}
    kind: Literal['resolve_settings_reference'] = 'resolve_settings_reference'
    reference: str = Field(pattern=r'^WB-[A-Za-z0-9_-]{22}$')


class ReadSettingsRequestAction(_BaseAction):
    kind: Literal['read_settings_request'] = 'read_settings_request'
    suggestion_request_id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,80}$')


class StageSettingsProposalAction(_BaseAction):
    kind: Literal['stage_settings_proposal'] = 'stage_settings_proposal'
    proposal: dict


from core.simulation_plan_changes import Proposal as PlanChangeProposal


class StagePlanChangeAction(_BaseAction):
    model_config = {'extra': 'forbid'}
    kind: Literal['stage_plan_change'] = 'stage_plan_change'
    proposal: PlanChangeProposal


from core.solver_review import Review as SolverReview
from core.project_diagrams import DiagramCommand
from core.status_assessment import Assessment as StatusAssessment
from core.post_processing import Command as PostProcessingCommand
from core.custom_systems import Command as SystemsCommand
from core.parameter_studies import Command as ParameterStudyCommand
from core.native_startup import Command as NativeStartupCommand
from core.channel_verification import Command as ChannelVerificationCommand


class ChannelVerificationAction(_BaseAction):
    kind: Literal['channel_verification'] = 'channel_verification'
    command: ChannelVerificationCommand


class NativeStartupAction(_BaseAction):
    kind: Literal['native_startup'] = 'native_startup'
    command: NativeStartupCommand


class ParameterStudyAction(_BaseAction):
    kind: Literal['parameter_study'] = 'parameter_study'
    command: ParameterStudyCommand


class CustomSystemsAction(_BaseAction):
    kind: Literal['custom_systems'] = 'custom_systems'
    command: SystemsCommand


class PostProcessingAction(_BaseAction):
    kind: Literal['post_processing'] = 'post_processing'
    command: PostProcessingCommand


class StageStatusAssessmentAction(_BaseAction):
    kind: Literal['stage_status_assessment'] = 'stage_status_assessment'
    assessment: StatusAssessment


class ProjectDiagramsAction(_BaseAction, DiagramCommand):
    kind: Literal['project_diagrams'] = 'project_diagrams'


class StageSolverReviewAction(_BaseAction):
    kind: Literal['stage_solver_review'] = 'stage_solver_review'
    review: SolverReview


class AcceptSolverReviewAction(_BaseAction):
    kind: Literal['accept_solver_review'] = 'accept_solver_review'
    suggestion_request_id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,80}$')
    decision_hash: str = Field(pattern=r'^[a-f0-9]{64}$')
    review_digest: str = Field(pattern=r'^[a-f0-9]{64}$')
    human_confirmation: str = Field(min_length=1, max_length=2000)


from core.settings_suggestions import Target as SettingsTarget, Change as SettingsChange


class ApplySettingsProposalAction(_BaseAction):
    kind: Literal['apply_settings_proposal'] = 'apply_settings_proposal'
    suggestion_request_id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,80}$')
    base_revision: str = Field(pattern=r'^[a-f0-9]{64}$')
    draft_hash: str = Field(pattern=r'^[a-f0-9]{64}$')
    target: SettingsTarget
    proposal_digest: str = Field(pattern=r'^[a-f0-9]{64}$')
    confirmed_changes: list[SettingsChange] = Field(min_length=1, max_length=6)
    human_confirmation: str = Field(min_length=1, max_length=2000)


class SaveCaseConfigurationAction(_BaseAction):
    kind: Literal['save_case_configuration'] = 'save_case_configuration'
    configuration: dict
    preview_id: str | None = None


class EditCaseInputsAction(_BaseAction):
    kind: Literal['edit_case_inputs'] = 'edit_case_inputs'
    files: dict[str, str]
    preview_id: str | None = None


from core.surface_region_authoring import RegionCommand

class SurfaceRegionsAction(_BaseAction):
    kind: Literal['surface_regions'] = 'surface_regions'
    command: RegionCommand


class GeometryDraftAction(_BaseAction):
    kind: Literal['geometry_draft'] = 'geometry_draft'
    command: GeometryCommand
    preview_id: str | None = None


class PrepareCaseAction(_BaseAction):
    kind: Literal['prepare_case'] = 'prepare_case'
    preview_id: str | None = None
    approved_overwrites: dict[str, str] = Field(default_factory=dict, max_length=20)


Action = Union[
    SurfaceRegionsAction,
    NativeStartupAction,
    ChannelVerificationAction,
    CustomSystemsAction,
    ParameterStudyAction,
    PostProcessingAction,
    StageStatusAssessmentAction,
    GeometryDraftAction,
    ResolveSettingsReferenceAction,
    ReadSettingsRequestAction,
    StageSettingsProposalAction,
    StagePlanChangeAction,
    StageSolverReviewAction,
    AcceptSolverReviewAction,
    ProjectDiagramsAction,
    ApplySettingsProposalAction,
    PrepareCaseAction,
    SaveCaseConfigurationAction,
    EditCaseInputsAction,
    NarrateAction,
    NavigateAction,
    PickTemplateAction,
    AddExampleCaseAction,
    SetExampleCaseFavoriteAction,
    RemoveExampleCaseAction,
    SetGeometryParamAction,
    SetOpenScadParametersAction,
    RemoveOpenScadModuleAction,
    EditOpenScadGeometryAction,
    CadTranslateAction,
    CadRotateAction,
    CadRenameAction,
    CadSetVisibilityAction,
    CadValidateAction,
    CadInspectAction,
    CadMeasureAction,
    CadSelectEntitiesAction,
    CadSelectFacesAction,
    CadAssignPatchAction,
    CadUndoAction,
    CadDiffAction,
    CadCreatePrimitiveAction,
    CadBooleanPreviewAction,
    CadBooleanApplyAction,
    CadExtractFluidDomainAction,
    CadExportAction,
    CadEditParameterAction,
    CadApplyParameterEditAction,
    SetBlockMeshDimensionsAction,
    GenerateBlockMeshAction,
    SetCaseNameAction,
    SetMeshMethodAction,
    GenerateGeometryAction,
    AutoLabelBcsAction,
    LoadIcDefaultsAction,
    AddIcRegionAction,
    EnableVolumeSnapshotsAction,
    AddCrossSectionAction,
    AddProbeAction,
    UpdateProbeAction,
    RemoveProbeAction,
    AddVolumeMonitorAction,
    AddCloudMonitorAction,
    SetSolverAction,
    SetPhysicsMeshPlanAction,
    EvaluateFreeBurnGateAction,
    AddSprinklerAction,
    UpdateSprinklerAction,
    RemoveSprinklerAction,
    PrepareSurfaceFilmAction,
    AddBurnerSourceAction,
    RemoveBurnerSourceAction,
    AssignMaterialAction,
    AutoAssignMaterialsAction,
    BuildMaterialRegionsAction,
    CreatePyrolysisValidationCaseAction,
    SetControlDictAction,
    SetNProcsAction,
    RunSolverAction,
    PauseSolverAction,
    ResumeSolverAction,
    SetColormapAction,
    SetFieldAction,
    ToggleFlameAction,
    SetViewportModeAction,
    ReportPatchTemperatureAction,
]


# ---------------------------------------------------------------------------
# Action Catalog — authoritative serializable metadata for every action.
# ---------------------------------------------------------------------------

ACTION_CATALOG_SCHEMA_VERSION = 1
ACTION_SCHEMA_VERSION = 1
ExecutionTarget = Literal[
    "backend_case", "frontend_ui", "frontend_navigation", "narration"
]
CapabilityDomain = Literal["solver", "geometry"]


def _freeze_json(value: Any) -> Any:
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze_json(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze_json(item) for item in value)
    return value


def _thaw_json(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: _thaw_json(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw_json(item) for item in value]
    return value


@dataclass(frozen=True)
class ActionDefinition:
    type: str
    model: type[BaseModel]
    execution_target: ExecutionTarget
    description: str
    section: str | None
    node_type: str | None
    required_capabilities: tuple[str, ...]
    capability_domain: CapabilityDomain
    mutates_case: bool
    requires_section: bool
    requires_frontend_handler: bool
    frontend_handler_key: str | None
    backend_executor_key: str | None
    version_adapter_key: str | None
    guide_example: Mapping[str, Any]
    compatibility_note: str = ""


def _definition(
    model: type[BaseModel],
    execution_target: ExecutionTarget,
    description: str,
    example: dict[str, Any],
    *,
    section: str | None = None,
    node_type: str | None = None,
    required_capabilities: tuple[str, ...] = (),
    capability_domain: CapabilityDomain = "solver",
    mutates_case: bool = False,
    requires_section: bool | None = None,
    requires_frontend_handler: bool = True,
    frontend_handler_key: str | None = None,
    backend_executor_key: str | None = None,
    version_adapter_key: str | None = None,
    compatibility_note: str = "",
) -> ActionDefinition:
    action_type = model.model_fields["kind"].default
    if example.get("kind") != action_type:
        raise ValueError(f"guide example kind does not match {action_type}")
    return ActionDefinition(
        type=action_type,
        model=model,
        execution_target=execution_target,
        description=description,
        section=section,
        node_type=node_type,
        required_capabilities=tuple(sorted(required_capabilities)),
        capability_domain=capability_domain,
        mutates_case=mutates_case,
        requires_section=section is not None if requires_section is None else requires_section,
        requires_frontend_handler=requires_frontend_handler,
        frontend_handler_key=(
            frontend_handler_key or action_type if requires_frontend_handler else None
        ),
        backend_executor_key=backend_executor_key,
        version_adapter_key=version_adapter_key,
        guide_example=_freeze_json(example),
        compatibility_note=compatibility_note,
    )


_ACTION_DEFINITIONS = (
    _definition(SurfaceRegionsAction, 'backend_case',
                'Inspect real STL coordinates and candidate planes; preview named complete-triangle boundary regions with plane, connected, spatial-box or explicit-triangle selectors. Source and Case revisions are pinned. Confirm a reviewed preview before applying labels and invalidating the mesh. Spatial limits follow original triangle edges, not exact arbitrary cuts. Inlet/outlet intent requires an explicitly identified fluid boundary. Field BCs remain separate; no mesh or solver is run.',
                {'kind':'surface_regions','command':{'mode':'inspect','body_name':'Body'}},
                mutates_case=True, requires_frontend_handler=False, capability_domain='geometry', backend_executor_key='surface_region_authoring.operate'),
    _definition(ChannelVerificationAction, 'backend_case',
                'Check one unchanged constant_uniform channel-teaching copy with a bound v2206 runtime and prepared inputs. Only explicitly reviewed hosts and Cases can run. Use command.mode=preview first, then confirm=true with mode=start and the exact preview_hash. Serial blockMesh, strict checkMesh and eight pimpleFoam steps in an independent folder. Query workbench_job after disconnect. No generic solver execution or convergence claim.',
                {'kind': 'channel_verification', 'command': {'mode': 'preview'}},
                requires_frontend_handler=False, backend_executor_key='channel_verification.operate'),
    _definition(NativeStartupAction, 'backend_case',
                'Preview native input closure, the Case-bound stock OpenCFD runtime identity and serial startup limits. Supported binding targets are v2206/v2306/v2406/v2506/v2606; unbound startup uses stock v2306. Start only after explicit confirmation with the exact preview_hash. Runs prepared 0/system/constant in a retained independent folder, checks mesh first, preserves native inputs and existing results. Failed mesh checks need explicit diagnostic acknowledgement. Persistent task supports logs, stop and reconnect. Never establishes convergence or physical validity. Managed generators and FM execution are excluded.',
                {'kind':'native_startup','command':{'mode':'preview','steps':5,'wall_seconds':120}},
                requires_frontend_handler=False, backend_executor_key='native_startup.operate'),
    _definition(GeometryDraftAction, 'backend_case',
                'Preview then explicitly edit one exact build123d geometry draft. Open/operation/settings/source/undo/redo/commit do not adopt Case geometry. Adopt requires a matching current Commit and separately reviewed command. Preview validates saved revision/session/syntax only and never builds geometry or runs native mesh/solver. The source command interprets bounded build123d-safe-v1 CAD statements in a resource-limited worker. Read actual geometry capabilities and resulting draft before adoption.',
                {'kind': 'geometry_draft', 'command': {'mode': 'open', 'base_revision': None}},
                mutates_case=True, requires_frontend_handler=False, capability_domain='geometry',
                backend_executor_key='geometry_operations.operate'),
    _definition(ResolveSettingsReferenceAction, 'backend_case',
                'Read an exact WB reference in its original authorized Case. Generic execute envelope: case_id=reference, expected_revision=64 zeroes, preview=true, confirm=false, headless=true. Never uses current UI Case or writes inputs. Unknown preparation, stale and closed requests are explicit.',
                {'kind': 'resolve_settings_reference', 'reference': 'WB-AAAAAAAAAAAAAAAAAAAAAA'},
                requires_frontend_handler=False, backend_executor_key='settings_suggestions.resolve_reference'),
    _definition(ReadSettingsRequestAction, 'backend_case',
                'Read one durable settings suggestion request for an exact Case. Advice context only; no approval or Case writes.',
                {'kind': 'read_settings_request', 'suggestion_request_id': 'selected-request'},
                requires_frontend_handler=False, backend_executor_key='settings_suggestions.stage'),
    _definition(StageSettingsProposalAction, 'backend_case',
                'Validate and stage an immutable strict settings proposal for explicit human selection in the current chat. Never approves, saves inputs, meshes or solves. Read the exact request and proposal schema first.',
                {'kind': 'stage_settings_proposal', 'proposal': {}},
                requires_frontend_handler=False, backend_executor_key='settings_suggestions.stage'),
    _definition(StagePlanChangeAction, 'backend_case',
                'Read the exact Case and current interactive Plan. Stage selected text sections or a complete JSON-string design with stable IDs and catalog units, or external_flow separately. Include draft_revision for a shared design. Only browser confirmation saves the Plan. Native inputs and execution are separate.',
                {'kind': 'stage_plan_change', 'proposal': {'plan_revision': 'a'*64,
                 'summary': 'Record the agreed comparison.', 'sections': {'objectives': 'Compare the archived operating points.'}}},
                requires_frontend_handler=False, backend_executor_key='simulation_plan_changes.stage'),
    _definition(StageStatusAssessmentAction, 'backend_case',
                'Stage short evidence-based advice for an exact status reference and basis_hash. Read status_assessment context, configuration, current inspection and native evidence. Up to three root causes; preserve custom-version unknowns. Never changes inputs, module status, execution eligibility or validation. Preview is read-only.',
                {'kind':'stage_status_assessment','assessment':{'suggestion_request_id':'selected-request','basis_hash':'a'*64,
                 'summary':'Review the meshing targets.','findings':[{'summary':'Explain the observed root cause.','next_step':'Review the referenced settings.','sources':[]}],
                 'limitations':['Advice only; native validation remains separate.']}},
                requires_frontend_handler=False,backend_executor_key='status_assessment.operate'),
    _definition(PostProcessingAction, 'backend_case',
                'Read exact Case/native-run result inventory and numeric tables, or preview/save named locations, quantities and scene intent with document CAS. Read catalog first. To inspect an exact saved plane, use mode section with location_id and document_revision. This returns a v2206 velocity dictionary and, for supported static Cartesian ASCII meshes, a read-only area average of the latest positive-time U. Use stage-metric-review to return a proposed quantity or window criterion to its requesting browser draft for explicit review. Use stage-location-review to display an unsaved point or section in Workbench. After the user confirms its placement, save the exact location with its review_revision. Save records intent without preparing function objects, running sampling, certifying convergence or changing native inputs.',
                {'kind':'post_processing','command':{'mode':'catalog'}},
                requires_frontend_handler=False,backend_executor_key='post_processing.operate'),
    _definition(ParameterStudyAction, 'backend_case',
                'For explicit parameter study, parameter learning, sweep, multi-operating-point or optimization intent: create a parameter study System, save declared parameter values/design points and metric definitions, bind independent configured Cases and read observed task/result comparisons. Read catalog first. Baseline, document and Case revisions are pinned. Grid generation is bounded to256 points. No CAD, Case creation, sampling, solver or optimization execution is implied; use separately advertised Case and compute tools within their original authorization.',
                {'kind':'parameter_study','command':{'mode':'catalog'}},
                requires_frontend_handler=False,backend_executor_key='parameter_studies.operate'),
    _definition(CustomSystemsAction, 'backend_case',
                'Inspect declarative System types/instances, read an exact external exchange request, or preview/save the Case-owned System graph with document CAS. Read catalog first and preserve artifact receipts. Manual file exchange only; no CAD software, plugin code, mesher or solver is executed.',
                {'kind':'custom_systems','command':{'mode':'catalog'}},
                requires_frontend_handler=False,backend_executor_key='custom_systems.operate'),
    _definition(StageSolverReviewAction, 'backend_case',
                'Stage an immutable external-chat physical-context review for an exact saved request and decision hash. Read its Case, Plan and harness schematic. Never accepts or writes Case inputs.',
                {'kind': 'stage_solver_review', 'review': {'suggestion_request_id': 'selected-request', 'decision_hash': 'a'*64,
                 'verdict': 'ready_for_context', 'rationale': 'Explain the physics/version fit.', 'checks': ['Exact requested choices reviewed.'], 'limitations': ['Context review is not native validation.']}},
                requires_frontend_handler=False, backend_executor_key='solver_review.operate'),
    _definition(ProjectDiagramsAction, 'backend_case',
                'Generate the two Case-owned diagram deliverables or record a named human document review. Read Harness documentation tasks/revision first. Empty geometry waits; unknown boundaries stay explicit. No scientific inputs or jobs change. Preview is read-only; review requires a named reviewer and current figures.',
                {'kind':'project_diagrams','mode':'generate','document_revision':'a'*64},
                requires_frontend_handler=False, backend_executor_key='project_diagrams.operate'),
    _definition(AcceptSolverReviewAction, 'backend_case',
                'Record human acceptance of the exact physical decision/review displayed in the current chat. Requires confirm=true, fresh clean linked page and exact hashes. No Case inputs change; the browser can adopt the reviewed context into its draft separately.',
                {'kind': 'accept_solver_review', 'suggestion_request_id': 'selected-request', 'decision_hash': 'a'*64,
                 'review_digest': 'b'*64, 'human_confirmation': 'Human explicitly confirmed this exact physical-context review in chat.'},
                requires_frontend_handler=False, backend_executor_key='solver_review.operate'),
    _definition(ApplySettingsProposalAction, 'backend_case',
                'Save one exact immutable settings proposal only after explicit human chat confirmation of its displayed changes. Requires confirm=true and a fresh synced clean interaction; headless is forbidden. Native conflicts block; no native preparation, mesh or solve.',
                {'kind': 'apply_settings_proposal', 'suggestion_request_id': 'selected-request',
                 'base_revision': 'a'*64, 'draft_hash': 'b'*64, 'target': {'kind': 'mesh', 'id': 'mesh', 'label': 'Mesh'},
                 'proposal_digest': 'c'*64, 'confirmed_changes': [{'key': 'mesh.cells_x', 'before': 24, 'after': 48, 'unit': 'cells', 'reason': 'Selected resolution.'}],
                 'human_confirmation': 'Human explicitly selected this exact displayed proposal in the current chat.'},
                mutates_case=True, requires_frontend_handler=False, backend_executor_key='case_configuration.operate'),
    _definition(PrepareCaseAction, 'backend_case',
                'Preview then generate native inputs from the saved engineering configuration using an implemented version adapter. Never meshes or solves; missing physics remain blocking.',
                {'kind': 'prepare_case'}, mutates_case=True, requires_frontend_handler=False,
                backend_executor_key='case_configuration.operate'),
    _definition(SaveCaseConfigurationAction, 'backend_case',
                'Save a versioned engineering draft with parameter provenance; geometry changes need deterministic preview. Not physics preparation.',
                {'kind': 'save_case_configuration', 'configuration': {'schema_version': 1}},
                mutates_case=True, requires_frontend_handler=False, backend_executor_key='case_configuration.operate'),
    _definition(EditCaseInputsAction, 'backend_case',
                'Preview then save bounded Case text inputs with a snapshot; no script execution or compute qualification.',
                {'kind': 'edit_case_inputs', 'files': {'system/controlDict': 'endTime 3;'}},
                mutates_case=True, requires_frontend_handler=False, backend_executor_key='case_configuration.operate'),
    _definition(NarrateAction, "narration", "Say something without changing UI or Case state.",
                {"kind": "narrate", "narration": "Geometry looks good — moving on to BCs."}),
    _definition(NavigateAction, "frontend_navigation", "Navigate to the tree node supplied in the action.",
                {"kind": "navigate", "node": "geom_params"}),
    _definition(PickTemplateAction, "backend_case", "Create a Case from a seeded geometry template.",
                {"kind": "pick_template", "key": "fm_paper"}, section="geometry",
                node_type="geom_params", mutates_case=True),
    _definition(AddExampleCaseAction, "backend_case", "Register an existing internal Case or server Tutorial in the local Example Cases gallery without copying it.",
                {"kind": "add_example_case", "source_type": "case", "source_path": "current_case", "title": "Validated rack trial", "favorite": True},
                section="geometry"),
    _definition(SetExampleCaseFavoriteAction, "backend_case", "Add or remove one exact Example Cases entry from favorites; set builtin=true when the key identifies a seeded card.",
                {"kind": "set_example_case_favorite", "source_type": "case", "source_path": "current_case", "favorite": True},
                section="geometry"),
    _definition(RemoveExampleCaseAction, "backend_case", "Remove a user gallery registration or, with builtin=true and an exact key, hide a seeded Tutorial card; never delete Case files.",
                {"kind": "remove_example_case", "source_type": "case", "source_path": "current_case"},
                section="geometry"),
    _definition(SetGeometryParamAction, "frontend_ui", "Edit one current geometry form parameter.",
                {"kind": "set_geometry_param", "param": "pad_y", "value": 2.5},
                section="geometry", node_type="geom_params"),
    _definition(SetOpenScadParametersAction, "backend_case", "Atomically update existing editable OpenSCAD parameters.",
                {"kind": "set_openscad_parameters", "values": {"TIERS": 3, "RACK_HEIGHT": 4.2}},
                section="geometry", node_type="geom_params", mutates_case=True),
    _definition(RemoveOpenScadModuleAction, "backend_case", "Remove one exact semantic OpenSCAD module and invalidate derived assets.",
                {"kind": "remove_openscad_module", "module_name": "Solid_Steel_LinerArray"},
                section="geometry", mutates_case=True,
                compatibility_note="Current dispatcher intentionally preserves the active node during removal."),
    _definition(EditOpenScadGeometryAction, "backend_case", "Apply a bounded natural-language edit to the current OpenSCAD source.",
                {"kind": "edit_openscad_geometry", "instruction": "Keep adjacent box pairs joined along x only; restore the existing y-direction flue separation and leave all other dimensions and modules unchanged."},
                section="geometry", node_type="geom_params", mutates_case=True),
    _definition(CadTranslateAction, "backend_case", "Translate one exact CAD entity by a world-coordinate offset in metres.",
                {"kind": "cad.translate", "entity_id": "Solid_Imported_Box", "delta_m": [0.25, 0.0, 0.0]},
                section="geometry", node_type="geom_params", required_capabilities=("cad.transform3d",),
                capability_domain="geometry", mutates_case=True),
    _definition(CadRotateAction, "backend_case", "Rotate one exact CAD entity around a world-coordinate axis and center.",
                {"kind": "cad.rotate", "entity_id": "Solid_Imported_Box", "axis": [0.0, 0.0, 1.0], "angle_deg": 90.0, "center_m": [0.0, 0.0, 0.0]},
                section="geometry", node_type="geom_params", required_capabilities=("cad.transform3d",),
                capability_domain="geometry", mutates_case=True),
    _definition(CadRenameAction, "backend_case", "Assign a revisioned semantic display name to one stable CAD entity without changing its source label or identity.",
                {"kind": "cad.rename", "entity_id": "cad_entity_0123456789abcdef", "name": "supply_plenum"},
                section="geometry", node_type="geom_params", required_capabilities=("cad.metadata",),
                capability_domain="geometry", mutates_case=True),
    _definition(CadSetVisibilityAction, "frontend_ui", "Show or hide exact CAD entities in the current Geometry viewport without changing the Case.",
                {"kind": "cad.set_visibility", "entity_ids": ["cad_entity_0123456789abcdef"], "visible": False},
                section="geometry", node_type="geom_params", required_capabilities=("cad.geometry",),
                capability_domain="geometry"),
    _definition(CadValidateAction, "backend_case", "Validate current CAD artifacts, B-rep status and CFD patch readiness without changing the Case.",
                {"kind": "cad.validate"}, section="geometry", node_type="geom_params",
                required_capabilities=("cad.geometry",), capability_domain="geometry", mutates_case=False),
    _definition(CadInspectAction, "backend_case", "Inspect exact CAD entities and their stable face metadata without changing geometry.",
                {"kind": "cad.inspect", "entity_ids": ["cad_entity_example"], "include_faces": True},
                section="geometry", node_type="geom_params", required_capabilities=("cad.geometry",),
                capability_domain="geometry", mutates_case=False),
    _definition(CadMeasureAction, "backend_case", "Read exact B-rep-derived measurements for CAD entities or faces.",
                {"kind": "cad.measure", "target_ids": ["cad_entity_example_face_example"], "quantities": ["area", "centroid", "normal"]},
                section="geometry", node_type="geom_params", required_capabilities=("cad.geometry",),
                capability_domain="geometry", mutates_case=False),
    _definition(CadSelectEntitiesAction, "frontend_ui", "Select exact CAD entities in the Geometry viewport.",
                {"kind": "cad.select_entities", "entity_ids": ["cad_entity_example"]},
                section="geometry", node_type="geom_params", required_capabilities=("cad.geometry",),
                capability_domain="geometry"),
    _definition(CadSelectFacesAction, "frontend_ui", "Select exact stable CAD faces in the Geometry viewport.",
                {"kind": "cad.select_faces", "face_ids": ["cad_entity_example_face_example"]},
                section="geometry", node_type="geom_params", required_capabilities=("cad.geometry",),
                capability_domain="geometry"),
    _definition(CadAssignPatchAction, "backend_case", "Assign exact CAD faces to one named CFD patch group.",
                {"kind": "cad.assign_patch", "face_ids": ["cad_entity_example_face_example"], "patch_name": "cooling_inlet", "semantic": "inlet"},
                section="geometry", node_type="geom_params", required_capabilities=("cad.geometry",),
                capability_domain="geometry", mutates_case=True),
    _definition(CadUndoAction, "backend_case", "Move the active CAD revision pointer to its immutable parent revision.",
                {"kind": "cad.undo"}, section="geometry", node_type="geom_params",
                required_capabilities=("cad.geometry",), capability_domain="geometry", mutates_case=True),
    _definition(CadDiffAction, "backend_case", "Compare two immutable CAD geometry revisions without changing the Case.",
                {"kind": "cad.diff", "left_revision_id": "r000001_0123456789ab", "right_revision_id": "r000002_abcdef012345"},
                section="geometry", node_type="geom_params", required_capabilities=("cad.geometry",),
                capability_domain="geometry", mutates_case=False),
    _definition(CadCreatePrimitiveAction, "backend_case", "Create one schema-validated FreeCAD primitive in explicit metre units.",
                {"kind": "cad.create_primitive", "primitive": {"kind": "box", "name": "equipment_plinth", "size_m": [1.0, 0.6, 0.2], "origin_m": [0.0, 0.0, 0.0]}},
                section="geometry", node_type="geom_params", required_capabilities=("cad.primitives",),
                capability_domain="geometry", mutates_case=True),
    _definition(CadBooleanPreviewAction, "backend_case", "Preview a bounded CAD cut, fuse or common operation without mutating the active revision.",
                {"kind": "cad.boolean_preview", "operation": "cut", "operand_entity_ids": ["cad_entity_0123456789abcdef", "cad_entity_abcdef0123456789"], "result_name": "vented_enclosure"},
                section="geometry", node_type="geom_params", required_capabilities=("cad.booleans",),
                capability_domain="geometry", mutates_case=False),
    _definition(CadBooleanApplyAction, "backend_case", "Apply one exact, current-revision CAD boolean preview after patch rematch checks.",
                {"kind": "cad.boolean_apply", "preview_id": "cad_preview_0123456789abcdef01234567"},
                section="geometry", node_type="geom_params", required_capabilities=("cad.booleans",),
                capability_domain="geometry", mutates_case=True),
    _definition(CadExtractFluidDomainAction, "backend_case", "Preview extraction of a CFD fluid volume from an enclosure and obstacle entities.",
                {"kind": "cad.extract_fluid_domain", "enclosure_entity_id": "cad_entity_0123456789abcdef", "obstacle_entity_ids": ["cad_entity_abcdef0123456789"], "result_name": "fluid_domain"},
                section="geometry", node_type="geom_params", required_capabilities=("cad.fluid_domain",),
                capability_domain="geometry", mutates_case=False),
    _definition(CadExportAction, "backend_case", "Export one immutable CAD revision as an independent external working copy.",
                {"kind": "cad.export", "format": "fcstd"},
                section="geometry", node_type="geom_params", required_capabilities=("cad.external_exchange",),
                capability_domain="geometry", mutates_case=True),
    _definition(CadEditParameterAction, "backend_case", "Preview one allowlisted metre-unit parameter edit on a Workbench-created CAD primitive.",
                {"kind": "cad.edit_parameter", "entity_id": "cad_entity_0123456789abcdef", "parameter_name": "size_x_m", "value_m": 1.5},
                section="geometry", node_type="geom_params", required_capabilities=("cad.parameters",),
                capability_domain="geometry", mutates_case=False),
    _definition(CadApplyParameterEditAction, "backend_case", "Apply one exact current-revision CAD parameter preview after rematching checks.",
                {"kind": "cad.apply_parameter_edit", "preview_id": "cad_param_preview_0123456789abcdef01234567"},
                section="geometry", node_type="geom_params", required_capabilities=("cad.parameters",),
                capability_domain="geometry", mutates_case=True),
    _definition(SetBlockMeshDimensionsAction, "backend_case", "Update dimensions exposed by the active blockMesh adapter.",
                {"kind": "set_blockmesh_dimensions", "values": {"side_length": 0.5}},
                section="geometry", node_type="geom_params", mutates_case=True),
    _definition(GenerateBlockMeshAction, "backend_case", "Stage, validate and install the active blockMesh recipe.",
                {"kind": "generate_blockmesh"}, section="geometry", node_type="mesh_overview",
                mutates_case=True),
    _definition(SetCaseNameAction, "frontend_ui", "Set the Case name used by the next generation operation.",
                {"kind": "set_case_name", "case_name": "my_fire_run"},
                section="geometry", node_type="geom_params"),
    _definition(SetMeshMethodAction, "frontend_ui", "Select the mesh method in the current geometry form.",
                {"kind": "set_mesh_method", "method": "snappy"},
                section="geometry", node_type="geom_params"),
    _definition(GenerateGeometryAction, "backend_case", "Generate the current geometry and mesh Case.",
                {"kind": "generate_geometry"}, section="geometry", node_type="geom_params",
                mutates_case=True),
    _definition(AutoLabelBcsAction, "backend_case", "Label unresolved mesh boundaries from source metadata and the selected harness; preserve existing labels and use images only as needed. Does not configure field BCs.",
                {"kind": "auto_label_bcs", "view": "three_quarter"},
                section="bcs", node_type="bc_overview", mutates_case=True),
    _definition(LoadIcDefaultsAction, "frontend_ui", "Load solver-aware uniform initial-condition defaults.",
                {"kind": "load_ic_defaults"}, section="ics", node_type="ic_defaults"),
    _definition(AddIcRegionAction, "frontend_ui", "Add one localized initial-condition region to workflow state.",
                {"kind": "add_ic_region", "name": "warm_pocket", "role": "hot_spot", "target_region": "region0", "shape": "sphere", "sphere_center": [2.0, 2.0, 1.0], "sphere_radius": 0.3, "field_values": [{"field": "T", "value": "400"}]},
                section="ics", node_type="ic_regions"),
    _definition(EnableVolumeSnapshotsAction, "frontend_ui", "Enable volume snapshots at a time-step interval.",
                {"kind": "enable_volume_snapshots", "interval": 100},
                section="monitor", node_type="monitor_snapshots"),
    _definition(AddCrossSectionAction, "frontend_ui", "Add one cross-section monitor to workflow state.",
                {"kind": "add_cross_section", "name": "mid_y", "origin": [2.5, 2.5, 0.0], "normal": [0, 1, 0], "fields": ["T", "U"]},
                section="monitor", node_type="monitor_xsections"),
    _definition(AddProbeAction, "frontend_ui", "Add one named point probe to workflow state.",
                {"kind": "add_probe", "name": "ceiling_O2", "position": [0.2, 3.4, 3.3], "fields": ["T", "U", "O2", "H2O"]},
                section="monitor", node_type="monitor_probes"),
    _definition(UpdateProbeAction, "frontend_ui", "Update one existing named point probe.",
                {"kind": "update_probe", "name": "ceiling_O2", "position": [0.2, 3.4, 3.5]},
                section="monitor", node_type="monitor_probes"),
    _definition(RemoveProbeAction, "frontend_ui", "Remove one existing named point probe.",
                {"kind": "remove_probe", "name": "ceiling_O2"},
                section="monitor", node_type="monitor_probes"),
    _definition(AddVolumeMonitorAction, "frontend_ui", "Add a domain or cellZone volume statistic, including weighted species integrals.",
                {"kind": "add_volume_monitor", "name": "total_HRR", "operation": "volIntegrate", "fields": ["Qdot"], "region_type": "all"},
                section="monitor", node_type="monitor_volumes"),
    _definition(AddCloudMonitorAction, "frontend_ui", "Add parcel-count, liquid-mass and droplet-statistics monitoring.",
                {"kind": "add_cloud_monitor", "name": "water_inventory", "cloud": "reactingCloud1"},
                section="monitor", node_type="monitor_clouds"),
    _definition(SetSolverAction, "frontend_ui", "Select a solver application and explicit capability profile.",
                {"kind": "set_solver", "application": "fireFoam", "solver_profile": "fm-firefoam-v2306", "capability_bundle": "fm-charring-rack", "fire_phase": "free_burn"},
                section="solver", node_type="solver_select"),
    _definition(SetPhysicsMeshPlanAction, "backend_case", "Persist case-specific physical mesh intent and refinement zones.",
                {"kind": "set_physics_mesh_plan", "zones": [{"name": "pilot_zone", "zone_type": "ignitor_inlet", "target_cell_size_m": 0.025, "smallest_feature_m": 0.05, "patches": ["Pilot_Inlet"], "bounds": [[-0.1, -0.1, 0], [0.1, 0.1, 0.3]], "provenance": "case geometry and inlet diameter"}]},
                section="geometry", node_type="geom_mesh", mutates_case=True),
    _definition(EvaluateFreeBurnGateAction, "backend_case", "Evaluate and bind a source-off free-burn acceptance gate.",
                {"kind": "evaluate_free_burn_gate", "free_burn_case_path": "/absolute/path/to/matched-free-burn", "pilot_off_time_s": 30, "evaluation_end_time_s": 40, "minimum_mean_hrr_w": 45000, "minimum_final_hrr_w": 45000, "minimum_retention_fraction": 0.25, "provenance": "project acceptance plan revision 2"},
                section="solver", node_type="solver_select", mutates_case=True),
    _definition(AddSprinklerAction, "frontend_ui", "Add one physical water-spray head to suppression workflow state.",
                {"kind": "add_sprinkler", "name": "sprinkler_1", "position": [2.5, 2.5, 4.8], "direction": [0, 0, -1], "activation_time": 2.0, "duration": 30, "mass_flow_rate": 0.1, "injection_velocity": 8, "cone_outer_angle": 55, "droplet_min_diameter": 0.0002, "droplet_mean_diameter": 0.0005, "droplet_max_diameter": 0.0012, "parameter_status": "user_supplied", "profile_provenance": "user-entered nozzle settings"},
                section="geometry", node_type="geom_sprinklers"),
    _definition(UpdateSprinklerAction, "frontend_ui", "Update one existing spray head, including RTI or droplet settings.",
                {"kind": "update_sprinkler", "name": "sprinkler_1", "activation_mode": "rti_runtime", "response_time_index": 50, "activation_temperature": 341.15, "ambient_temperature": 293.15, "conduction_factor": 0},
                section="geometry", node_type="geom_sprinklers"),
    _definition(RemoveSprinklerAction, "frontend_ui", "Remove one existing physical sprinkler.",
                {"kind": "remove_sprinkler", "name": "sprinkler_1"},
                section="geometry", node_type="geom_sprinklers"),
    _definition(PrepareSurfaceFilmAction, "frontend_ui", "Schedule harness- or Patch-selected surface-film generation for the next mesh build.",
                {"kind": "prepare_surface_film", "patches": [], "use_harness_profile": True, "profile_id": "fm-v2306-rack-surface-film-v1"},
                section="geometry", node_type="geom_sprinklers",
                required_capabilities=("thermoSingleLayer",)),
    _definition(AddBurnerSourceAction, "frontend_ui", "Add a temporary resolved inlet or explicit volumetric burner, with optional time ramp.",
                {"kind": "add_burner_source", "name": "pilot_1", "source_mode": "fuel", "delivery_mode": "surface_patch", "patch_name": "Pilot_Inlet", "patch_creation": {"parent_patch": "Floor", "center": [0, 0, 0], "normal": [0, 0, 1], "radius": 0.0127, "half_thickness": 0.01}, "target_hrr": 22500, "heat_of_combustion": 46400000, "start_time": 0, "duration": 30, "fuel_species": "CH4", "inlet_temperature": 293.15, "pilot_power": 0, "parameter_status": "user_supplied", "profile_provenance": "user-entered pilot settings"},
                section="geometry", node_type="geom_ignitors"),
    _definition(RemoveBurnerSourceAction, "frontend_ui", "Remove one existing burner or ignitor.",
                {"kind": "remove_burner_source", "name": "pilot_1"},
                section="geometry", node_type="geom_ignitors"),
    _definition(AssignMaterialAction, "backend_case", "Assign one registered thermal or pyrolysis material to a geometry target.",
                {"kind": "assign_material", "target": "Fuel_Cardboard_CorrugatedCartonArray", "material_id": "corrugated_cardboard_demo", "region": "cardboardRegion", "thickness": 0.012, "layers": 2},
                section="geometry", node_type="geom_materials", mutates_case=True),
    _definition(AutoAssignMaterialsAction, "backend_case", "Apply registered material-library matches to current geometry targets.",
                {"kind": "auto_assign_materials", "targets": []},
                section="geometry", node_type="geom_materials", mutates_case=True),
    _definition(BuildMaterialRegionsAction, "backend_case", "Build missing one-dimensional pyrolysis regions from material assignments.",
                {"kind": "build_material_regions", "overwrite_regions": False},
                section="geometry", node_type="geom_materials", mutates_case=True),
    _definition(CreatePyrolysisValidationCaseAction, "backend_case", "Create a prepared reactingOneDim PMMA validation Case.",
                {"kind": "create_pyrolysis_validation_case", "case_name": "pyrolysis_pmma_validation", "end_time": 120},
                section="solver", node_type="solver_physics", mutates_case=True),
    _definition(SetControlDictAction, "frontend_ui", "Set one supported controlDict form field.",
                {"kind": "set_controldict", "field": "end_time", "value": 8.0},
                section="solver", node_type="solver_controlDict"),
    _definition(SetNProcsAction, "frontend_ui", "Set requested MPI parallelism in solver workflow state.",
                {"kind": "set_n_procs", "n": 32}, section="solver", node_type="solver_run"),
    _definition(RunSolverAction, "backend_case", "Launch the configured solver and wait for completion evidence.",
                {"kind": "run_solver", "narration": "Launching fireFoam on 32 cores."},
                section="solver", node_type="solver_log", mutates_case=True),
    _definition(PauseSolverAction, "backend_case", "Request a clean solver pause through controlDict.",
                {"kind": "pause_solver"}, section="solver", node_type="solver_log", mutates_case=True),
    _definition(ResumeSolverAction, "backend_case", "Resume the configured solver from latestTime.",
                {"kind": "resume_solver"}, section="solver", node_type="solver_log", mutates_case=True),
    _definition(SetColormapAction, "frontend_ui", "Select the Results viewer colour map.",
                {"kind": "set_colormap", "name": "BlackBody"},
                section="results", node_type="results_vtk",
                compatibility_note="The explicit handler retains its current viewer-not-mounted narration fallback."),
    _definition(SetFieldAction, "frontend_ui", "Select a scalar field in the Results viewer.",
                {"kind": "set_field", "field": "T"}, section="results", node_type="results_vtk",
                compatibility_note="The explicit handler retains its current viewer-not-mounted narration fallback."),
    _definition(ToggleFlameAction, "frontend_ui", "Toggle the Results flame iso-surface overlay.",
                {"kind": "toggle_flame", "on": True}, section="results", node_type="results_vtk",
                compatibility_note="The explicit handler retains its current viewer-not-mounted narration fallback."),
    _definition(SetViewportModeAction, "frontend_navigation", "Switch the central viewport mode using payload-selected navigation.",
                {"kind": "set_viewport_mode", "mode": "results"}),
    _definition(ReportPatchTemperatureAction, "backend_case", "Create PNG and Markdown evidence from an existing Patch temperature monitor.",
                {"kind": "report_patch_temperature", "monitor_name": "existing_monitor_name", "patch": "existing_patch_name"},
                section="results", node_type="results_vtk", mutates_case=True),
)


ACTION_CATALOG: Mapping[str, ActionDefinition] = MappingProxyType({
    definition.type: definition
    for definition in sorted(_ACTION_DEFINITIONS, key=lambda item: item.type)
})

_union_models = set(Action.__args__)
_catalog_models = {definition.model for definition in ACTION_CATALOG.values()}
if _catalog_models != _union_models:
    missing = sorted(model.__name__ for model in _union_models - _catalog_models)
    extra = sorted(model.__name__ for model in _catalog_models - _union_models)
    raise RuntimeError(f"Action Catalog model mismatch: missing={missing}, extra={extra}")

ACTION_GUIDE: list[dict[str, Any]] = [
    {
        "example": _thaw_json(definition.guide_example),
        "use": definition.description,
    }
    for definition in ACTION_CATALOG.values()
]
DESCRIPTION_OF_KIND = MappingProxyType({
    action_type: definition.description
    for action_type, definition in ACTION_CATALOG.items()
})
SECTION_OF_KIND = MappingProxyType({
    action_type: definition.section
    for action_type, definition in ACTION_CATALOG.items()
})
NODE_OF_KIND = MappingProxyType({
    action_type: definition.node_type
    for action_type, definition in ACTION_CATALOG.items()
})


def action_catalog_document() -> dict[str, Any]:
    return {
        "catalog_version": ACTION_CATALOG_SCHEMA_VERSION,
        "action_schema_version": ACTION_SCHEMA_VERSION,
        "actions": [
            {
                "type": definition.type,
                "model": definition.model.__name__,
                "execution_target": definition.execution_target,
                "description": definition.description,
                "section": definition.section,
                "node_type": definition.node_type,
                "required_capabilities": list(definition.required_capabilities),
                "capability_domain": definition.capability_domain,
                "mutates_case": definition.mutates_case,
                "requires_section": definition.requires_section,
                "requires_frontend_handler": definition.requires_frontend_handler,
                "frontend_handler_key": definition.frontend_handler_key,
                "backend_executor_key": definition.backend_executor_key,
                "version_adapter_key": definition.version_adapter_key,
                "guide_example": _thaw_json(definition.guide_example),
                "compatibility_note": definition.compatibility_note,
            }
            for definition in ACTION_CATALOG.values()
        ],
    }


@dataclass(frozen=True)
class ActionSupportResult:
    supported: bool
    code: Literal["unsupported_action", "missing_capability"] | None
    action_type: str
    profile_id: str | None
    required_capabilities: tuple[str, ...]
    missing_capabilities: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "supported": self.supported,
            "code": self.code,
            "action_type": self.action_type,
            "profile_id": self.profile_id,
            "required_capabilities": list(self.required_capabilities),
            "missing_capabilities": list(self.missing_capabilities),
        }


def resolve_action_support(
    action_type: str,
    *,
    profile_id: str | None,
    profile_capabilities: tuple[str, ...] | list[str] | set[str] = (),
) -> ActionSupportResult:
    definition = ACTION_CATALOG.get(action_type)
    if definition is None:
        return ActionSupportResult(
            supported=False,
            code="unsupported_action",
            action_type=action_type,
            profile_id=profile_id,
            required_capabilities=(),
            missing_capabilities=(),
        )
    available = set(profile_capabilities)
    missing = tuple(
        capability
        for capability in definition.required_capabilities
        if capability not in available
    )
    return ActionSupportResult(
        supported=not missing,
        code="missing_capability" if missing else None,
        action_type=action_type,
        profile_id=profile_id,
        required_capabilities=definition.required_capabilities,
        missing_capabilities=missing,
    )
