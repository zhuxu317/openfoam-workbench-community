"""LLM-driven multimodal reference → OpenSCAD → snappyHexMesh pipeline.

AI Freeform accepts text directly, persists mixed reference files through
``/from_references_stream``, and keeps the resulting SCAD source editable
before quick preview, exact STL compilation, and meshing.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import mimetypes
import re
import secrets
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from time import monotonic, time
from typing import Annotated, Any, Literal
from xml.etree import ElementTree

from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field, ValidationError, model_validator

from api.chat import Message
from api.geometry import GeometryResponse, MESH_KIND_MARKER
from api.materials import remove_material_targets
from core import jobs
from core.case_artifacts import geometry_artifacts_dir, geometry_source, migrate_legacy_geometry_artifacts
from core.freecad_geometry import freecad_surface_files, load_freecad_manifest
from core.case_paths import (
    DEFAULT_CASES_ROOT,
    activate_workspace_case_root,
    current_workspace_case_root,
    reset_workspace_case_root,
    validate_case_path,
)
from core.config import PROJECT_ROOT, settings
from core.scene_diagnostics import scene_validation_detail, scene_validation_issues
from core.harness_context import (
    activate_harness,
    apply_mesh_harness,
    available_harnesses,
    harness_inventory,
    clear_selection,
    compile_harness_stage,
    is_display_only_module,
    load_selection,
    stage_prompt,
    surface_film_plan,
)
from core.scene_parameters import resolve_parameters
from core.llm_providers import ChatMessage, cancel_active, get_provider
from core.rack_conformal_mesh import (
    conformal_eligibility,
    write_rack_block_mesh,
)
from core.openscad_csg import parse_csg_primitives
from core.solvers import LEGACY_FIRE_PROFILE, get_solver


router = APIRouter(prefix="/openscad", tags=["openscad"])

CASES_ROOT = DEFAULT_CASES_ROOT
DATABASE_ROOT = (PROJECT_ROOT / "database").resolve()
OPENSCAD_BIN = Path(settings.prepfoam_openscad_cmd)
SNAPPY_SETUP_SCRIPT = PROJECT_ROOT / "scripts" / "snappy_setup_freeform.py"
SNAPPY_RUN_SCRIPT = PROJECT_ROOT / "scripts" / "snappy_run.py"
VIZ_PYTHON = Path(settings.prepfoam_viz_python)
REFERENCE_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
REFERENCE_OFFICE_SUFFIXES = {".ppt", ".pptx", ".odp", ".doc", ".docx"}
REFERENCE_TEXT_SUFFIXES = {".txt", ".md", ".csv"}
REFERENCE_UPLOAD_SUFFIXES = (
    REFERENCE_IMAGE_SUFFIXES
    | REFERENCE_OFFICE_SUFFIXES
    | REFERENCE_TEXT_SUFFIXES
    | {".pdf"}
)
MAX_REFERENCE_FILES = 12
MAX_REFERENCE_VISUALS = 24
MAX_REFERENCE_FILE_BYTES = 40 * 1024 * 1024
REFERENCE_MANIFEST = "source_references.json"
REFERENCE_CONTEXT = "source_reference_context.txt"
CASE_RESERVATION_MARKER = ".prepfoam_ai_freeform_reservation"
CASE_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")


def _database_reference_path(relative_path: str, *, file_required: bool = False) -> Path:
    raw = (relative_path or "").strip().replace("\\", "/")
    if "\x00" in raw or Path(raw).is_absolute():
        raise HTTPException(403, "Database reference path is outside the shared library.")
    candidate = (DATABASE_ROOT / raw).resolve()
    try:
        candidate.relative_to(DATABASE_ROOT)
    except ValueError as exc:
        raise HTTPException(403, "Database reference path is outside the shared library.") from exc
    if not candidate.exists():
        raise HTTPException(404, "Database reference does not exist.")
    if file_required and not candidate.is_file():
        raise HTTPException(422, "Select a file, not a directory.")
    if not file_required and not candidate.is_dir():
        raise HTTPException(422, "Database reference browser path is not a directory.")
    return candidate


@router.get("/database/entries")
def database_reference_entries(path: str = "") -> dict:
    directory = _database_reference_path(path)
    entries: list[dict] = []
    for child in directory.iterdir():
        if child.name.startswith("."):
            continue
        resolved = child.resolve()
        try:
            relative = resolved.relative_to(DATABASE_ROOT).as_posix()
        except ValueError:
            continue
        if resolved.is_dir():
            entries.append({
                "name": child.name,
                "path": relative,
                "kind": "directory",
                "selectable": False,
            })
            continue
        suffix = resolved.suffix.lower()
        if not resolved.is_file() or suffix not in REFERENCE_UPLOAD_SUFFIXES:
            continue
        size = resolved.stat().st_size
        entries.append({
            "name": child.name,
            "path": relative,
            "kind": "file",
            "suffix": suffix,
            "size": size,
            "content_type": mimetypes.guess_type(child.name)[0] or "application/octet-stream",
            "selectable": 20 <= size <= MAX_REFERENCE_FILE_BYTES,
            "reason": "" if 20 <= size <= MAX_REFERENCE_FILE_BYTES else "File must be between 20 bytes and 40 MB.",
        })
    entries.sort(key=lambda item: (item["kind"] != "directory", item["name"].casefold()))
    relative_directory = directory.relative_to(DATABASE_ROOT).as_posix()
    if relative_directory == ".":
        relative_directory = ""
    parent = Path(relative_directory).parent.as_posix() if relative_directory else ""
    if parent == ".":
        parent = ""
    return {
        "root": "database",
        "path": relative_directory,
        "parent": parent,
        "entries": entries,
        "supported_suffixes": sorted(REFERENCE_UPLOAD_SUFFIXES),
        "max_file_bytes": MAX_REFERENCE_FILE_BYTES,
        "max_files": MAX_REFERENCE_FILES,
    }


@router.get("/database/file")
def database_reference_file(path: str) -> FileResponse:
    reference = _database_reference_path(path, file_required=True)
    if reference.suffix.lower() not in REFERENCE_UPLOAD_SUFFIXES:
        raise HTTPException(415, "This file type is not supported as an AI Freeform reference.")
    size = reference.stat().st_size
    if size < 20:
        raise HTTPException(400, "The selected reference file is empty.")
    if size > MAX_REFERENCE_FILE_BYTES:
        raise HTTPException(413, "The selected reference exceeds 40 MB.")
    return FileResponse(
        reference,
        media_type=mimetypes.guess_type(reference.name)[0] or "application/octet-stream",
        filename=reference.name,
    )


# ---------------------------------------------------------------------------
# LLM prompt — generates SCAD from text.
# ---------------------------------------------------------------------------

SCAD_SYSTEM_PROMPT = """\
You are an OpenSCAD code generator specialised for **CFD pre-processing
inside prepFoam**. The user describes a scene; you emit OpenSCAD that
compiles into one or more watertight solids the snappyHexMesh stage
will wrap a hex mesh around for a fire / flow simulation.

OUTPUT FORMAT
Respond with a JSON object exactly like:
  {"narration": "<one short paragraph in the user's language>",
   "scad_code": "<the full SCAD program as a single string>",
   "scene_settings": {
     "sprinklers": [],
     "ignitors": [],
     "initial_regions": [],
     "probes": [{"name": "sensor_1", "position": [0,0,2.0],
       "fields": ["T","U"], "provenance": "user instruction"}]
   }}
No prose outside the JSON. No markdown fences.

============================================================
1. STRUCTURE — ONE TOP-LEVEL MODULE PER MATERIAL / BC GROUP
============================================================
This is the SINGLE MOST IMPORTANT rule. Each material / boundary-condition
group MUST be one top-level zero-argument module. Repeated identical objects
with the same role and material MUST be generated inside that module with
OpenSCAD `for` loops. The mesher splits one STL per module, so a module is a
CFD patch group, not one module per box, pallet, rack post, or shelf.

NEVER emit per-instance modules such as `Fuel_Wood_PalletR1C2T3()` or
`Fuel_Cardboard_Box17()`. Use `Fuel_Wood_PalletArray()` and
`Fuel_Cardboard_BoxArray()` with nested ROW/COLUMN/TIER loops instead. Keep the
scene to at most 12 physical top-level modules unless distinct materials or
boundary conditions genuinely require more.

Before any module definitions, declare editable engineering inputs as
top-level numeric literal assignments, one per line:

    LENGTH = 1.0;  // syntax example only; use the source dimension

Counts, principal dimensions, spacing/flue, roof/rack height, and other values
the user may vary MUST be top-level parameters. Do not bake repeated coordinates
or dimensions directly into module bodies. Complex derived expressions may
reference these parameters.

Naming convention (split on underscore, exactly 3 fields):

    <Role>_<Material>_<Name>

  Role     ∈ {Solid, Fuel, Visual}
             Solid = inert obstruction (rack, wall, structural steel)
             Fuel  = combustible (cardboard, wood, plastic) — flags
                     fireFoam ignition / pyrolysis candidates
             Visual = engineering context shown in Three.js but deliberately
                      excluded from snappyHexMesh and OpenFOAM patches
  Material : single CamelCase word; common picks:
             Steel, Aluminum, Concrete, Wood, Cardboard, HDPE,
             Polystyrene, Glass, PVC, Rubber. Invent new ones if
             needed but keep them one word.
             The renderer uses this field for material-semantic colour, so
             identify the visible material faithfully. Do not use OpenSCAD
             color() as a substitute; STL export does not preserve it.
  Name     : descriptive CamelCase, unique within the scene.

Examples:
  module Solid_Steel_RackSystem()      { ...nested loops... }
  module Solid_Concrete_Ceiling()      { ... }
  module Fuel_Cardboard_BoxArray()     { ...nested loops... }
  module Fuel_Wood_PalletArray()       { ...nested loops... }
  module Visual_Steel_RackSystem()     { ...nested loops... }

End the file with one zero-arg call per module:
  Solid_Steel_RackSystem();
  Fuel_Cardboard_BoxArray();
  ...

If the scene is genuinely one piece, still wrap it in a single module
like `Solid_Steel_SingleShape()`.

============================================================
2. MESH-FRIENDLY GEOMETRY (snappyHexMesh chokes otherwise)
============================================================
  - Use SI metres and the coordinate frame supplied by the user or reference.
    Do not impose a room-scale upper bound on outdoor or industrial geometry.
  - Every module must contain watertight solids — wrap composite parts in
    `union()`. An array module may contain repeated disconnected watertight
    components that share one material and boundary condition.
  - Boolean cutters must penetrate the intended solid. Choose tolerances
    relative to the source dimensions and intended mesh, not a fixed gap.
  - z is up unless an explicit source frame requires conversion. Preserve
    terrain elevations, below-floor ducts and the stated scene origin.
  - NEVER `import(...)` — the compiler runs in a sandbox.
  - Set `$fn=32;` at the top of the file (NOT inside modules). For
    smoother curves use 48 — NEVER higher (mesh cell count explodes).
  - Avoid `minkowski()`, `offset()`, raw `polyhedron()` — slow/fragile.
  - No `echo`, no `assert`, no `*` prefix.
  - Detect and report coincident or overlapping surfaces between modules.
    Do not impose a universal clearance: preserve intentional contact or
    explicitly propose a domain-appropriate simplification using the Harness.
    Put all geometry transforms INSIDE each module. The mesher invokes bare
    zero-argument modules separately, so top-level wrapper transforms are lost.

============================================================
3. CFD PHYSICS RULES (this is what makes prepFoam different)
============================================================
  - Use the active stage Harness for domain-specific geometry and resolution
    guidance. Reference dimensions outrank illustrative Harness suggestions.
  - Preserve physical gaps and wall thicknesses. Report unresolved features
    for local refinement or an explicitly approved simplification; do not
    silently thicken walls or open artificial gaps.
  - The background mesh can supply a planar floor; explicit terrain, separate
    floor materials or below-floor fluid connections may require geometry.
  - **No interior voids inside a Fuel module** unless the user
    explicitly asks for a hollow container — snappy treats fuels as
    solid pyrolysis sources.
  - Represent geometric openings where needed; their CFD boundary assignment
    is a separate step. Initial conditions do not replace physical openings.

  - **Sprinklers are source terms, never CAD solids.** A visible sprinkler
    head, nozzle, spray cone or associated schematic marker must NOT become an
    OpenSCAD module or mesh patch. Put each head in
    `scene_settings.sprinklers` instead. Use the same SI, z-up coordinates as
    the geometry; use source-backed mounting clearance and direction, or the
    selected illustrative device profile. When the user requests sprinklers
    and the source supports their placement, always return each head with
    `name`, `position`, `direction` and a non-empty `provenance`. Include every
    source-backed operating field that is available, but OMIT unavailable
    fields instead of inventing values or omitting the whole head. prepFoam
    will materialize explicit illustrative placeholders for missing fields and
    block validation until they are replaced. If a source gives total flow for
    N identical heads, convert it to per-head `mass_flow_rate = total/N` and
    state that derivation in provenance.
  - **Ignition is a physical source setup, never decorative CAD.** When the user
    requests an ignitor, or a reference explicitly shows a pilot burner/fuel
    inlet, return it in `scene_settings.ignitors`; do not create a decorative
    OpenSCAD flame and do not substitute a CH4/T initial sphere. Each new entry
    must include `name`, source-backed `position`, inward `direction`, the exact
    generated module name in `parent_patch`, and non-empty `provenance`.
    Include source-backed inlet radius, timing, fuel, HRR/mass flow, heat of
    combustion and temperature when available; OMIT unknown fields. prepFoam
    supplies visibly marked illustrative placeholders until the inlet is mapped
    to final mesh faces and validated. A physical burner, pool or fuel crib may
    remain geometry when it is apparatus independent of the ignition source.
  - **Sensors are sampling points, never CAD solids.** Thermocouples, heat or
    smoke detectors, measurement dots and generic sensors must NOT become
    OpenSCAD modules or mesh patches. Put them in `scene_settings.probes`.
    Require an explicit position, field list and non-empty provenance for every
    new probe; do not fill fields from the response example.
  - Return the COMPLETE current `scene_settings` on iterative edits. If a
    device is removed by the user, remove it from the corresponding list.

============================================================
4. PRIMITIVE CHEAT-SHEET
============================================================
  cube([dx,dy,dz], center=true)
  sphere(r=0.5)
  cylinder(h=1, r=0.3)                 base at z=0 by default
  translate([x,y,z]) <child>
  rotate([rx,ry,rz]) <child>
  difference() { base; cutter; }
  union()       { a; b; }
  intersection(){ a; b; }
  hull() { p1; p2; ... }

============================================================
PARAMETER EXAMPLE (syntax only, not a scenario default)
Expose a supplied length as a top-level numeric assignment such as LENGTH.
Reference that parameter inside the geometry module, then call the module
without a transform wrapper. Domain examples belong in the active Harness.

EXISTING SCAD (only present on iterative edit requests)
{prior_scad}

EXISTING NON-MESH SCENE SETTINGS
{prior_scene_settings}

PERSISTED REFERENCE PACKAGE
{reference_images}

When reference visuals or extracted document text are attached, inspect them
whenever the user refers to the original material, a visible part, or a
mismatch between the references and SCAD. Do not claim that the original
material is unavailable when it is attached.

ITERATIVE EDIT RULES
- When EXISTING SCAD is present, edit that exact program and return the full
  updated program. Do not merely describe the requested change.
- Treat module names mentioned by the user as exact targets. The body of every
  mentioned module must materially change when the user asks to change it.
- Preserve unrelated modules, global dimensions, module names, and top-level
  calls unless the request explicitly requires changing them.
- Before replying, compare the requested module body against EXISTING SCAD and
  make sure the returned geometry actually implements the request.

USER MESSAGES (most recent last)
"""


class GeneratedSprinkler(BaseModel):
    name: str
    position: tuple[float, float, float]
    direction: tuple[float, float, float] = (0.0, 0.0, -1.0)
    enabled: bool = True
    activation_mode: str = "scheduled"
    activation_time: float = 1.0
    response_time_index: float = 50.0
    activation_temperature: float = 341.15
    ambient_temperature: float = 293.15
    conduction_factor: float = 0.0
    duration: float = 30.0
    mass_flow_rate: float = 0.1
    injection_velocity: float = 8.0
    cone_inner_angle: float = 0.0
    cone_outer_angle: float = 55.0
    droplet_min_diameter: float = 0.0002
    droplet_mean_diameter: float = 0.0005
    droplet_max_diameter: float = 0.0012
    distribution_spread: float = 2.5
    parcels_per_injector: int = 4000
    water_temperature: float = 300.0
    parameter_status: Literal[
        "source_backed", "user_supplied", "illustrative_default", "unknown"
    ] = "unknown"
    profile_id: str = ""
    profile_provenance: str = ""
    provenance: str = ""
    source_fields: list[str] = Field(default_factory=list)
    defaulted_fields: list[str] = Field(default_factory=list)
    parameter_origins: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def valid_values(self):
        if not all(math.isfinite(value) for value in (*self.position, *self.direction)):
            raise ValueError("sprinkler coordinates must be finite")
        if sum(value * value for value in self.direction) <= 1e-12:
            self.direction = (0.0, 0.0, -1.0)
        self.activation_time = max(0.0, self.activation_time)
        self.duration = max(0.001, self.duration)
        self.mass_flow_rate = max(1e-6, self.mass_flow_rate)
        self.injection_velocity = max(1e-6, self.injection_velocity)
        minimum = max(1e-7, self.droplet_min_diameter)
        maximum = max(minimum, self.droplet_max_diameter)
        self.droplet_min_diameter = minimum
        self.droplet_max_diameter = maximum
        self.droplet_mean_diameter = min(maximum, max(minimum, self.droplet_mean_diameter))
        return self


class GeneratedProbe(BaseModel):
    name: str
    position: tuple[float, float, float]
    fields: list[str] = Field(default_factory=lambda: ["T", "U"])

    @model_validator(mode="after")
    def valid_values(self):
        if not all(math.isfinite(value) for value in self.position):
            raise ValueError("probe coordinates must be finite")
        self.fields = [str(field).strip() for field in self.fields if str(field).strip()] or ["T", "U"]
        return self


class GeneratedIgnitor(BaseModel):
    name: str
    position: tuple[float, float, float]
    direction: tuple[float, float, float] = (0.0, 0.0, 1.0)
    parent_patch: str
    patch_name: str = ""
    enabled: bool = True
    radius: float = 0.0127
    half_thickness: float = 0.01
    start_time: float = 0.0
    duration: float = 30.0
    target_hrr: float = 10_000.0
    fuel_species: Literal["CH4", "C3H8", "C3H6"] = "CH4"
    heat_of_combustion: float = 50_000_000.0
    fuel_mass_flow_rate: float | None = None
    inlet_temperature: float = 300.0
    parameter_status: Literal[
        "source_backed", "user_supplied", "illustrative_default", "unknown"
    ] = "unknown"
    profile_id: str = ""
    profile_provenance: str = ""
    provenance: str = ""
    source_fields: list[str] = Field(default_factory=list)
    defaulted_fields: list[str] = Field(default_factory=list)
    parameter_origins: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def accept_workflow_source_shape(cls, value):
        if not isinstance(value, dict):
            return value
        normalized = dict(value)
        selection = normalized.get("patch_creation")
        if not isinstance(selection, dict):
            return normalized
        if not normalized.get("parent_patch") and selection.get("parent_patch"):
            normalized["parent_patch"] = selection["parent_patch"]
        if not normalized.get("position") and selection.get("center"):
            normalized["position"] = selection["center"]
        if not normalized.get("direction") and selection.get("normal"):
            normalized["direction"] = selection["normal"]
        if normalized.get("radius") is None and selection.get("radius") is not None:
            normalized["radius"] = selection["radius"]
        if normalized.get("half_thickness") is None and selection.get("half_thickness") is not None:
            normalized["half_thickness"] = selection["half_thickness"]
        return normalized

    @model_validator(mode="after")
    def valid_values(self):
        if not all(math.isfinite(value) for value in (*self.position, *self.direction)):
            raise ValueError("ignitor coordinates must be finite")
        if sum(value * value for value in self.direction) <= 1e-12:
            self.direction = (0.0, 0.0, 1.0)
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", self.parent_patch):
            raise ValueError("ignitor parent_patch must name a generated geometry module")
        if not self.patch_name:
            safe_name = re.sub(r"[^A-Za-z0-9_]", "_", self.name)
            self.patch_name = f"{safe_name}_Inlet"
        self.radius = max(1e-4, self.radius)
        self.half_thickness = max(1e-4, self.half_thickness)
        self.start_time = max(0.0, self.start_time)
        self.duration = max(0.001, self.duration)
        self.target_hrr = max(1.0, self.target_hrr)
        self.heat_of_combustion = max(1.0, self.heat_of_combustion)
        self.inlet_temperature = min(4000.0, max(200.0, self.inlet_temperature))
        return self


class GeneratedInitialRegion(BaseModel):
    name: str = "ignition_spark"
    role: str = "ignition"
    target_region: str = "region0"
    shape: Literal["sphere"] = "sphere"
    sphere_center: tuple[float, float, float]
    sphere_radius: float = 0.2
    field_values: list[dict] = Field(default_factory=lambda: [
        {"field": "T", "value": "1200"},
        {"field": "CH4", "value": "0.02"},
    ])

    @model_validator(mode="after")
    def valid_values(self):
        if not all(math.isfinite(value) for value in self.sphere_center):
            raise ValueError("ignition coordinates must be finite")
        self.sphere_radius = max(0.001, float(self.sphere_radius))
        self.role = "ignition"
        self.shape = "sphere"
        return self


class GeneratedSceneSettings(BaseModel):
    sprinklers: list[GeneratedSprinkler] = Field(default_factory=list)
    ignitors: list[GeneratedIgnitor] = Field(default_factory=list)
    initial_regions: list[GeneratedInitialRegion] = Field(default_factory=list)
    probes: list[GeneratedProbe] = Field(default_factory=list)


_SPRINKLER_PLACEMENT_FIELDS = {"name", "position", "direction", "provenance"}
_SPRINKLER_PHYSICS_FIELDS = {
    "activation_mode", "activation_time",
    "response_time_index", "activation_temperature", "ambient_temperature",
    "conduction_factor", "duration", "mass_flow_rate", "injection_velocity",
    "cone_inner_angle", "cone_outer_angle", "droplet_min_diameter",
    "droplet_mean_diameter", "droplet_max_diameter", "distribution_spread",
    "parcels_per_injector", "water_temperature",
}
_IGNITOR_PLACEMENT_FIELDS = {
    "name", "position", "direction", "parent_patch", "provenance",
}
_IGNITOR_PHYSICS_FIELDS = {
    "radius", "half_thickness", "start_time", "duration", "target_hrr",
    "fuel_species", "heat_of_combustion", "fuel_mass_flow_rate",
    "inlet_temperature",
}
_EXPLICIT_INITIAL_REGION_FIELDS = {
    "name", "role", "target_region", "shape", "sphere_center",
    "sphere_radius", "field_values", "provenance",
}
_EXPLICIT_PROBE_FIELDS = {"name", "position", "fields", "provenance"}


def _parse_generated_scene_settings(
    raw: object, fallback: GeneratedSceneSettings | None = None,
) -> tuple[GeneratedSceneSettings, list[dict[str, object]]]:
    previous = fallback.model_copy(deep=True) if fallback else GeneratedSceneSettings()
    if raw is None:
        return previous, []
    if not isinstance(raw, dict):
        return previous, [{"collection": "scene_settings", "code": "object_required",
                           "reason": "Expected a scene settings object."}]
    models = {
        "sprinklers": (GeneratedSprinkler, "sprinkler"),
        "ignitors": (GeneratedIgnitor, "ignitor"),
        "probes": (GeneratedProbe, "sensor"),
        "initial_regions": (GeneratedInitialRegion, "ignition"),
    }
    settings = previous.model_copy(deep=True)
    rejections = []
    for collection, (model, prefix) in models.items():
        source = "sensors" if collection == "probes" and "probes" not in raw else collection
        if source not in raw:
            continue
        items = raw[source]
        if not isinstance(items, list):
            rejections.append({"collection": collection, "code": "list_required",
                               "reason": "Expected an array; use [] to clear this collection."})
            continue
        accepted, names = [], set()
        for index, item in enumerate(items):
            location = {"collection": collection, "index": index}
            if not isinstance(item, dict):
                rejections.append({**location, "code": "object_required", "reason": "Expected a device object."})
                continue
            candidate = {"name": f"{prefix}_{index + 1}", **item}
            location["name"] = str(candidate["name"])[:120]
            try:
                device = model.model_validate(candidate)
            except ValidationError as exc:
                issues = scene_validation_issues(exc)
                rejections.append({**location, "code": "invalid_device",
                                   "reason": "Device failed schema validation.", "issues": issues})
                continue
            if not device.name.strip() or device.name in names:
                rejections.append({**location, "code": "invalid_name",
                                   "reason": "Device names must be nonblank and unique within a collection."})
                continue
            names.add(device.name)
            accepted.append(device)
        setattr(settings, collection, accepted)
    # A generated scene is one draft edit, not a per-device partial transaction.
    return (previous if rejections else settings), rejections


def _generated_scene_settings(raw: object, fallback: GeneratedSceneSettings | None = None) -> GeneratedSceneSettings:
    settings, rejections = _parse_generated_scene_settings(raw, fallback)
    if rejections:
        raise HTTPException(422, scene_validation_detail(rejections))
    return settings


def _explicit_generated_scene_settings(
    raw: object,
    fallback: GeneratedSceneSettings | None = None,
) -> tuple[GeneratedSceneSettings, list[dict[str, object]]]:
    """Validate placement and provenance before resolving existing illustrative defaults."""
    if not isinstance(raw, dict):
        return _parse_generated_scene_settings(raw, fallback)
    raw = dict(raw)
    if "sensors" in raw and "probes" not in raw:
        raw["probes"] = raw.pop("sensors")
    filtered = dict(raw)
    rejections: list[dict[str, object]] = []
    requirements = {
        "sprinklers": _SPRINKLER_PLACEMENT_FIELDS,
        "ignitors": _IGNITOR_PLACEMENT_FIELDS,
        "initial_regions": _EXPLICIT_INITIAL_REGION_FIELDS,
        "probes": _EXPLICIT_PROBE_FIELDS,
    }
    prior_names = {
        "sprinklers": {item.name for item in (fallback.sprinklers if fallback else [])},
        "ignitors": {item.name for item in (fallback.ignitors if fallback else [])},
        "initial_regions": {item.name for item in (fallback.initial_regions if fallback else [])},
        "probes": {item.name for item in (fallback.probes if fallback else [])},
    }
    for collection, required in requirements.items():
        if collection not in raw:
            continue
        if not isinstance(raw[collection], list):
            continue  # The schema parser reports collection-level errors.
        accepted = []
        for index, item in enumerate(raw[collection]):
            if not isinstance(item, dict):
                accepted.append(item)
                continue
            name = str(item.get("name") or f"{collection}_{index + 1}")
            missing = sorted(required - item.keys())
            provenance = str(item.get("provenance") or "").strip()
            if name not in prior_names[collection] and (missing or not provenance):
                rejections.append({
                    "collection": collection,
                    "index": index,
                    "name": name,
                    "code": "missing_source_inputs",
                    "missing_fields": missing,
                    "reason": "new scene device lacks explicit source-backed inputs",
                })
                # Keep the slot so schema diagnostics retain original array indices.
                accepted.append(item)
                continue
            if collection == "sprinklers" and name not in prior_names[collection]:
                item = dict(item)
                resolved = resolve_parameters(item, [("generated_scene_default", {
                    key: GeneratedSprinkler.model_fields[key].get_default()
                    for key in _SPRINKLER_PHYSICS_FIELDS
                })], fields=_SPRINKLER_PHYSICS_FIELDS)
                source_fields, defaulted_fields = resolved.source_fields, resolved.defaulted_fields
                item["parameter_origins"] = resolved.origins
                mean_diameter = item.get("droplet_mean_diameter")
                if isinstance(mean_diameter, (int, float)) and mean_diameter > 0:
                    if "droplet_min_diameter" in defaulted_fields:
                        item["droplet_min_diameter"] = max(1e-7, mean_diameter * 0.5)
                        item["parameter_origins"]["droplet_min_diameter"] = "derived_from_mean_illustrative"
                    if "droplet_max_diameter" in defaulted_fields:
                        item["droplet_max_diameter"] = mean_diameter * 2.0
                        item["parameter_origins"]["droplet_max_diameter"] = "derived_from_mean_illustrative"
                item["source_fields"] = source_fields
                item["defaulted_fields"] = defaulted_fields
                item["provenance"] = provenance
                if defaulted_fields:
                    item["parameter_status"] = "illustrative_default"
                    item["profile_id"] = "ai-freeform-partial-sprinkler-v1"
                    item["profile_provenance"] = (
                        f"{provenance}; prepFoam illustrative placeholders pending "
                        f"replacement: {', '.join(defaulted_fields)}"
                    )
                else:
                    item["parameter_status"] = (
                        "user_supplied" if "user" in provenance.lower()
                        else "source_backed"
                    )
                    item["profile_provenance"] = provenance
            if collection == "ignitors" and name not in prior_names[collection]:
                item = dict(item)
                resolved = resolve_parameters(item, [("generated_scene_default", {
                    key: GeneratedIgnitor.model_fields[key].get_default()
                    for key in _IGNITOR_PHYSICS_FIELDS
                })], fields=_IGNITOR_PHYSICS_FIELDS)
                source_fields, defaulted_fields = resolved.source_fields, resolved.defaulted_fields
                item["parameter_origins"] = resolved.origins
                item["source_fields"] = source_fields
                item["defaulted_fields"] = defaulted_fields
                item["provenance"] = provenance
                if defaulted_fields:
                    item["parameter_status"] = "illustrative_default"
                    item["profile_id"] = "ai-freeform-partial-ignitor-v1"
                    item["profile_provenance"] = (
                        f"{provenance}; prepFoam illustrative placeholders pending "
                        f"replacement: {', '.join(defaulted_fields)}"
                    )
                else:
                    item["parameter_status"] = (
                        "user_supplied" if "user" in provenance.lower()
                        else "source_backed"
                    )
                    item["profile_provenance"] = provenance
            accepted.append(item)
        filtered[collection] = accepted
    settings, validation_rejections = _parse_generated_scene_settings(filtered, fallback)
    rejections.extend(validation_rejections)
    if rejections:
        settings = fallback.model_copy(deep=True) if fallback else GeneratedSceneSettings()
    return settings, rejections


def _scene_settings_narration(
    narration: str,
    settings: GeneratedSceneSettings,
    rejections: list[dict[str, object]],
) -> str:
    notes = []
    if rejections:
        return scene_validation_detail(rejections)["msg"]
    partial = [head for head in settings.sprinklers if head.defaulted_fields]
    if partial:
        missing = sorted({field for head in partial for field in head.defaulted_fields})
        notes.append(
            f"Draft contains {len(partial)} sprinkler head(s) with source-backed "
            "placement and available operating data. Missing fields use visible "
            f"illustrative placeholders pending replacement: {', '.join(missing)}."
        )
    partial_ignitors = [source for source in settings.ignitors if source.defaulted_fields]
    if partial_ignitors:
        missing = sorted({
            field for source in partial_ignitors for field in source.defaulted_fields
        })
        notes.append(
            f"Draft contains {len(partial_ignitors)} ignitor(s) with source-backed "
            "placement and available operating data. Missing fields use visible "
            f"illustrative placeholders pending replacement: {', '.join(missing)}."
        )
    return "\n".join(filter(None, (narration.strip(), *notes))).strip()


class GenerateRequest(BaseModel):
    prompt: str = Field(..., min_length=3, description="User's natural-language description")
    history: list[Message] = Field(default_factory=list,
                                   description="Prior chat in this session (for iterative refinement)")
    prior_scad: str = Field("", description="Existing SCAD to refine; empty for first generation")
    prior_scene_settings: GeneratedSceneSettings = Field(default_factory=GeneratedSceneSettings)
    case_name: str = Field("ai_freeform_case",
                           description="Used only as the cancel key so /openscad/cancel_generate can terminate the LLM subprocess.")
    case_path: str = ""
    harness_id: str | None = None


class ParameterizeRequest(BaseModel):
    case_name: str
    case_path: str = ""


class GenerateResponse(BaseModel):
    provider: str
    narration: str = ""
    scad_code: str = ""
    raw: str = ""
    code_changed: bool = False
    changed_modules: list[str] = Field(default_factory=list)
    reference_files_attached: int = 0
    scene_settings: GeneratedSceneSettings = Field(default_factory=GeneratedSceneSettings)
    scene_rejections: list[dict[str, object]] = Field(default_factory=list)
    harness_context: dict = Field(default_factory=dict)


class ScadSourceResponse(BaseModel):
    case_name: str
    case_path: str
    scad_path: str
    scad_code: str
    saved_revision: str | None = None
    reference_files: int = 0


class CaseReservationRequest(BaseModel):
    case_name: str
    reservation_token: str = ""
    case_path: str = ""


class HarnessSelectionRequest(BaseModel):
    case_name: str
    case_path: str = ""
    harness_id: str | None = None
    expected_hash: str | None = None
    stage: Literal["geometry", "mesh", "physics", "acceptance"] = "mesh"


class InstructionDraftResponse(BaseModel):
    provider: str
    draft: str
    image_count: int


DRAFT_INSTRUCTIONS_SYSTEM_PROMPT = """\
You prepare a short, editable first draft for prepFoam's AI Freeform geometry
instructions from ordered reference images.

Return only the draft text. Do not use JSON, markdown fences, headings or
OpenSCAD. Write in the same language as any existing user notes; otherwise use
clear English.

Describe only what the images support:
- scene layout, repeated-object counts and major dimensions;
- likely materials and structural relationships;
- relevant enclosure or computational-domain dimensions when visible;
- ambiguities that the human should verify.

Preserve useful existing notes. Do not invent precise values that are not
visible. Sprinklers are suppression sources, explicit pilot burners/fuel
inlets are temporary surface ignitors, and sensors/detectors are monitor
probes. None of these are dedicated mesh geometry; describe their positions,
directions and parent apparatus separately when they appear. A numerical hot
spot is an initial region only when the user explicitly requests that
sensitivity model. Keep the result concise enough for a human to edit before
asking the geometry generator to run.
"""


def _strict_case_name(name: str) -> str:
    clean = str(name or "").strip()
    if not clean:
        raise HTTPException(422, "Case name is required before starting AI Freeform.")
    if not CASE_NAME_PATTERN.fullmatch(clean) or clean.startswith("_tpl_") or clean in {".", ".."}:
        raise HTTPException(
            422,
            "Case name must be 1–80 ASCII letters, numbers, dots, underscores or hyphens, "
            "and must start with a letter or number.",
        )
    return clean


def _case_dir(case_name: str, case_path: str = "") -> Path:
    if case_path:
        case = validate_case_path(case_path)
        if case.name != _sanitize(case_name):
            raise HTTPException(400, "case_name does not match case_path")
        return case
    workspace = current_workspace_case_root()
    if workspace is not None and workspace.name == _sanitize(case_name):
        return workspace
    return CASES_ROOT / _sanitize(case_name)


def _check_input_revision(case_dir: Path, expected_revision: str | None) -> None:
    if expected_revision:
        from core.case_access import check_revision
        check_revision(case_dir, expected_revision)


def _mesh_input_hashes(case_dir: Path) -> dict[str, str]:
    from core.case_context import source_hashes
    return {name: digest for name, digest in source_hashes(case_dir).items()
            if name == 'freeform.scad' or name.startswith(('0/', '0.orig/', 'system/')) or
            (name.startswith('constant/') and not name.startswith('constant/polyMesh'))}


def _case_asset_url(case_dir: Path, filename: str) -> str:
    workspace = current_workspace_case_root()
    if workspace is not None and case_dir == workspace:
        return f"/results/workspace-static/{filename}"
    return f"/results/static/{case_dir.relative_to(CASES_ROOT).as_posix()}/{filename}"


@router.get("/harnesses")
def list_harnesses() -> dict:
    rows, diagnostics = harness_inventory()
    return {"harnesses": available_harnesses(rows), "diagnostics": diagnostics}


@router.get("/device-presets")
def device_presets() -> dict:
    from core.device_presets import load_device_presets
    return load_device_presets()


@router.post("/harness/select")
def select_harness(req: HarnessSelectionRequest) -> dict:
    case_dir = _case_dir(req.case_name, req.case_path)
    if not case_dir.is_dir():
        raise HTTPException(404, f"case not found: {req.case_name!r}")
    if req.harness_id is None:
        clear_selection(case_dir, expected_hash=req.expected_hash)
        return {"selection": None}
    selection = activate_harness(
        case_dir,
        stage=req.stage,
        explicit_id=req.harness_id,
        refresh=True,
        expected_hash=req.expected_hash,
    )
    if selection is None:
        raise HTTPException(404, f"unknown harness: {req.harness_id!r}")
    return {"selection": selection}


def _materialize_reserved_case(case_dir: Path) -> None:
    (case_dir / CASE_RESERVATION_MARKER).unlink(missing_ok=True)


@router.post("/reserve_case")
def reserve_ai_freeform_case(req: CaseReservationRequest) -> dict:
    case_name = _strict_case_name(req.case_name)
    case_dir = _case_dir(case_name, req.case_path)
    if req.case_path:
        return {
            "case_name": case_name,
            "case_path": str(case_dir),
            "reservation_token": "",
            "workspace_case": True,
        }
    try:
        case_dir.mkdir(parents=True, exist_ok=False)
    except FileExistsError as exc:
        raise HTTPException(
            409,
            f'Case name "{case_name}" already exists. Choose a unique name.',
        ) from exc
    token = secrets.token_urlsafe(24)
    (case_dir / CASE_RESERVATION_MARKER).write_text(token)
    return {"case_name": case_name, "case_path": str(case_dir), "reservation_token": token}


@router.post("/release_case_reservation")
def release_ai_freeform_case_reservation(req: CaseReservationRequest) -> dict:
    case_name = _strict_case_name(req.case_name)
    case_dir = _case_dir(case_name, req.case_path)
    marker = case_dir / CASE_RESERVATION_MARKER
    try:
        stored_token = marker.read_text()
    except OSError:
        return {"case_name": case_name, "released": False}
    if not req.reservation_token or not secrets.compare_digest(stored_token, req.reservation_token):
        raise HTTPException(409, "The AI Freeform case reservation belongs to another session.")
    remaining = [path for path in case_dir.iterdir() if path != marker]
    if remaining:
        return {"case_name": case_name, "released": False}
    marker.unlink()
    case_dir.rmdir()
    return {"case_name": case_name, "released": True}


@router.post("/draft_instructions", response_model=InstructionDraftResponse)
async def draft_ai_freeform_instructions(
    image: list[UploadFile] = File(...),
    existing_prompt: str = Form(""),
    case_name: str = Form(""),
    x_llm_provider: str | None = Header(default=None),
    x_llm_model: str | None = Header(default=None),
    x_llm_reasoning: str | None = Header(default=None),
    x_llm_fast: bool = Header(default=False),
) -> InstructionDraftResponse:
    if not image:
        raise HTTPException(422, "Attach at least one image before creating an instruction draft.")
    if len(image) > MAX_REFERENCE_FILES:
        raise HTTPException(413, f"At most {MAX_REFERENCE_FILES} images can be drafted at once.")
    provider = get_provider(x_llm_provider)
    if provider.name != "codex":
        raise HTTPException(400, "Image drafting requires the Codex provider.")

    with tempfile.TemporaryDirectory(prefix="prepfoam_instruction_draft_") as temp:
        temp_dir = Path(temp)
        image_paths: list[Path] = []
        ordered_names: list[str] = []
        for index, upload in enumerate(image):
            suffix = Path(upload.filename or "").suffix.lower()
            if suffix not in REFERENCE_IMAGE_SUFFIXES or not (upload.content_type or "").startswith("image/"):
                raise HTTPException(422, f"{upload.filename or 'upload'} is not a supported image.")
            payload = await upload.read(MAX_REFERENCE_FILE_BYTES + 1)
            if len(payload) > MAX_REFERENCE_FILE_BYTES:
                raise HTTPException(413, f"{upload.filename or 'image'} exceeds 40 MB.")
            path = temp_dir / f"{index + 1:02d}{suffix}"
            path.write_bytes(payload)
            image_paths.append(path)
            ordered_names.append(upload.filename or path.name)

        notes = existing_prompt.strip() or "(none)"
        user_message = (
            "Reference images in intentional order:\n"
            + "\n".join(f"{index + 1}. {name}" for index, name in enumerate(ordered_names))
            + f"\n\nExisting human notes to preserve or improve:\n{notes}"
        )
        cancel_key = f"llm:{_sanitize(case_name)}"
        try:
            raw = await asyncio.to_thread(
                provider.complete,
                DRAFT_INSTRUCTIONS_SYSTEM_PROMPT,
                [ChatMessage(role="user", content=user_message)],
                120,
                cancel_key,
                x_llm_model,
                x_llm_reasoning,
                x_llm_fast,
                [str(path) for path in image_paths],
            )
        except Exception as exc:
            msg = str(exc)
            if "cancelled" in msg.lower():
                raise HTTPException(499, {"stage": "cancelled_by_user", "msg": msg}) from exc
            raise HTTPException(502, f"Instruction draft failed: {exc}") from exc
    draft = raw.strip()
    if not draft:
        raise HTTPException(502, "Codex returned an empty instruction draft.")
    return InstructionDraftResponse(provider=provider.name, draft=draft, image_count=len(image_paths))


def _case_reference_images(case_name: str, case_path: str = "") -> list[Path]:
    try:
        case_dir = _case_dir(case_name, case_path)
    except HTTPException:
        return []
    return sorted(
        path
        for pattern in ("source_reference_*", "source_image_*")
        for path in case_dir.glob(pattern)
        if path.is_file() and path.suffix.lower() in REFERENCE_IMAGE_SUFFIXES
    )[:MAX_REFERENCE_VISUALS]


def _case_reference_context(case_name: str, case_path: str = "") -> str:
    path = _case_dir(case_name, case_path) / REFERENCE_CONTEXT
    try:
        return path.read_text(errors="replace")[:40_000]
    except OSError:
        return ""


def _case_reference_count(case_name: str, case_path: str = "") -> int:
    path = _case_dir(case_name, case_path) / REFERENCE_MANIFEST
    try:
        payload = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return 0
    return len(payload.get("files", []))


@router.get("/source", response_model=ScadSourceResponse)
def open_scad_source(case_name: str, case_path: str = "") -> ScadSourceResponse:
    case_dir = _case_dir(case_name, case_path)
    scad_path = case_dir / "freeform.scad"
    if not scad_path.is_file():
        raise HTTPException(404, f"freeform.scad not found for {case_name!r}")
    from core.case_access import revision
    before = revision(case_dir)
    code = scad_path.read_text()
    after = revision(case_dir)
    if before != after:
        raise HTTPException(409, {'stage': 'case_changed_during_read', 'msg': 'Case inputs changed while reading the OpenSCAD source.'})
    return ScadSourceResponse(
        case_name=case_dir.name,
        case_path=str(case_dir),
        scad_path=str(scad_path),
        scad_code=code,
        saved_revision=after,
        reference_files=_case_reference_count(case_dir.name, str(case_dir)),
    )


@router.post("/parameterize", response_model=GenerateResponse)
def parameterize_scad_source(
    req: ParameterizeRequest,
    x_llm_provider: str | None = Header(default=None),
    x_llm_model: str | None = Header(default=None),
    x_llm_reasoning: str | None = Header(default=None),
    x_llm_fast: bool = Header(default=False),
) -> GenerateResponse:
    case_dir = _case_dir(req.case_name, req.case_path)
    scad_path = case_dir / "freeform.scad"
    if not scad_path.is_file():
        raise HTTPException(404, f"freeform.scad not found for {req.case_name!r}")
    original = scad_path.read_text()
    provider = get_provider(x_llm_provider)
    attached_images = _case_reference_images(case_dir.name, str(case_dir)) if provider.name == "codex" else []
    cancel_key = f"llm:{case_dir.name}"
    try:
        code, narration, _ = _parameterize_scad_code(
            original,
            provider,
            model=x_llm_model,
            reasoning_effort=x_llm_reasoning,
            fast_mode=x_llm_fast,
            image_paths=[str(path) for path in attached_images],
            cancel_key=cancel_key,
            force=True,
        )
    except Exception as exc:
        raise HTTPException(502, {
            "stage": "scad_parameterization",
            "msg": str(exc),
            "issues": _scad_authoring_issues(original),
        }) from exc
    return GenerateResponse(
        provider=provider.name,
        narration=narration or "OpenSCAD refactored into editable engineering parameters.",
        scad_code=code,
        code_changed=_normalized_scad(code) != _normalized_scad(original),
        changed_modules=_changed_modules(original, code),
        reference_files_attached=_case_reference_count(case_dir.name, str(case_dir)),
        harness_context=load_selection(case_dir) or {},
    )


@router.post("/generate_code", response_model=GenerateResponse)
def generate_code(req: GenerateRequest,
                  x_llm_provider: str | None = Header(default=None),
                  x_llm_model: str | None = Header(default=None),
                  x_llm_reasoning: str | None = Header(default=None),
                  x_llm_fast: bool = Header(default=False)) -> GenerateResponse:
    """Ask the LLM for an OpenSCAD program matching the user's prompt."""
    provider = get_provider(x_llm_provider)
    case_dir = _case_dir(req.case_name, req.case_path)
    reference_images = _case_reference_images(req.case_name, req.case_path)
    attached_images = reference_images if provider.name == "codex" else []
    reference_context = _case_reference_context(req.case_name, req.case_path)
    reference_count = _case_reference_count(req.case_name, req.case_path)
    reference_block = "\n".join(
        f"- attached as {path.resolve()}" for path in attached_images
    ) or "(none attached for this request)"
    if reference_context:
        reference_block += f"\n\nExtracted reference text:\n{reference_context}"
    harness = activate_harness(
        case_dir,
        stage="geometry",
        evidence=f"{req.prompt}\n{reference_context}\n{req.prior_scad}",
        explicit_id=req.harness_id,
    )
    system = SCAD_SYSTEM_PROMPT.replace(
        "{prior_scad}",
        f"```\n{req.prior_scad}\n```" if req.prior_scad.strip() else "(none — first generation)",
    ).replace(
        "{prior_scene_settings}",
        json.dumps(req.prior_scene_settings.model_dump(), ensure_ascii=False, indent=2),
    ).replace("{reference_images}", reference_block) + stage_prompt(harness)
    history = [ChatMessage(role=m.role, content=m.content) for m in req.history]
    history.append(ChatMessage(role="user", content=req.prompt))

    cancel_key = f"llm:{_sanitize(req.case_name)}"
    try:
        raw = provider.complete(
            system, history, timeout=180, cancel_key=cancel_key,
            model=x_llm_model, reasoning_effort=x_llm_reasoning,
            fast_mode=x_llm_fast,
            image_paths=[str(path) for path in attached_images],
        )
    except Exception as exc:
        msg = str(exc)
        if "cancelled" in msg.lower():
            raise HTTPException(499, {"stage": "cancelled_by_user", "msg": msg}) from exc
        raise HTTPException(502, f"LLM upstream error: {exc}") from exc

    obj = _extract_json_object(raw)
    if obj is None:
        # Fallback: maybe the LLM returned bare SCAD without JSON wrapping.
        # Treat anything containing typical SCAD tokens as the code.
        if any(tok in raw for tok in ("cube(", "sphere(", "cylinder(", "union(")):
            code = raw.strip()
            try:
                code, parameterization_note, _ = _parameterize_scad_code(
                    code,
                    provider,
                    model=x_llm_model,
                    reasoning_effort=x_llm_reasoning,
                    fast_mode=x_llm_fast,
                    image_paths=[str(path) for path in attached_images],
                    cancel_key=cancel_key,
                )
            except Exception as exc:
                raise HTTPException(502, {
                    "stage": "scad_parameterization",
                    "msg": str(exc),
                    "issues": _scad_authoring_issues(code),
                }) from exc
            code, removed_non_mesh = _strip_non_mesh_modules(code)
            narration = parameterization_note or "(LLM returned bare SCAD; rendering as-is)"
            if removed_non_mesh:
                narration = (
                    f"{narration}\nMoved non-mesh devices out of OpenSCAD: "
                    f"{', '.join(removed_non_mesh)}."
                )
            return GenerateResponse(
                provider=provider.name, raw=raw,
                narration=narration,
                scad_code=code,
                code_changed=_normalized_scad(code) != _normalized_scad(req.prior_scad),
                changed_modules=_changed_modules(req.prior_scad, code),
                reference_files_attached=reference_count,
                scene_settings=req.prior_scene_settings,
                harness_context=harness or {},
            )
        return GenerateResponse(
            provider=provider.name, raw=raw, narration=raw[:1000], scad_code="",
            reference_files_attached=reference_count,
            scene_settings=req.prior_scene_settings,
            harness_context=harness or {},
        )
    code = str(obj.get("scad_code", "") or "").strip()
    narration = str(obj.get("narration", "") or "").strip()
    scene_settings, scene_rejections = _explicit_generated_scene_settings(
        obj.get("scene_settings"),
        req.prior_scene_settings,
    )
    if scene_rejections:
        raise HTTPException(422, scene_validation_detail(scene_rejections))
    narration = _scene_settings_narration(
        narration,
        scene_settings,
        scene_rejections,
    )
    if code:
        try:
            code, parameterization_note, repaired = _parameterize_scad_code(
                code,
                provider,
                model=x_llm_model,
                reasoning_effort=x_llm_reasoning,
                fast_mode=x_llm_fast,
                image_paths=[str(path) for path in attached_images],
                cancel_key=cancel_key,
            )
        except Exception as exc:
            raise HTTPException(502, {
                "stage": "scad_parameterization",
                "msg": str(exc),
                "issues": _scad_authoring_issues(code),
            }) from exc
        if repaired and parameterization_note:
            narration = f"{narration}\n{parameterization_note}".strip()
    code, removed_non_mesh = _strip_non_mesh_modules(code)
    if removed_non_mesh:
        narration = (
            f"{narration}\nMoved non-mesh devices out of OpenSCAD: "
            f"{', '.join(removed_non_mesh)}."
        ).strip()
    changed = _normalized_scad(code) != _normalized_scad(req.prior_scad)
    changed_modules = _changed_modules(req.prior_scad, code)
    settings_changed = scene_settings.model_dump() != req.prior_scene_settings.model_dump()
    if req.prior_scad.strip() and code and not changed and not settings_changed:
        raise HTTPException(422, {
            "stage": "unchanged_scad",
            "msg": "The model returned unchanged OpenSCAD and non-mesh settings. Rephrase the requested change or increase reasoning effort.",
        })
    return GenerateResponse(
        provider=provider.name, raw=raw,
        narration=narration,
        scad_code=code,
        code_changed=changed,
        changed_modules=changed_modules,
        reference_files_attached=reference_count,
        scene_settings=scene_settings,
        scene_rejections=scene_rejections,
        harness_context=harness or {},
    )


# ---------------------------------------------------------------------------
# STL bbox reader — stdlib-only (visioncfd env lacks numpy). Handles both
# ASCII and binary STL. Used by /openscad/preview_stl so the frontend can
# fit-camera and show dimensions without spinning up viz311.
# ---------------------------------------------------------------------------

def _stl_bbox(path: Path) -> tuple[list[float], list[float], int]:
    """Return (min_xyz, max_xyz, n_triangles) for a local STL file."""
    data = path.read_bytes()
    head = data[:512].lower()
    is_ascii = head.startswith(b"solid") and b"facet" in head
    lo = [float("inf")] * 3
    hi = [float("-inf")] * 3
    n_tri = 0

    if is_ascii:
        for line in data.decode("ascii", errors="ignore").splitlines():
            s = line.strip()
            if s.startswith("vertex"):
                _, x, y, z = s.split()
                fx, fy, fz = float(x), float(y), float(z)
                if fx < lo[0]: lo[0] = fx
                if fy < lo[1]: lo[1] = fy
                if fz < lo[2]: lo[2] = fz
                if fx > hi[0]: hi[0] = fx
                if fy > hi[1]: hi[1] = fy
                if fz > hi[2]: hi[2] = fz
        n_tri = sum(1 for l in data.decode("ascii", errors="ignore").splitlines()
                    if l.strip().startswith("facet normal"))
    else:
        if len(data) < 84:
            return [0, 0, 0], [0, 0, 0], 0
        (n_tri,) = struct.unpack_from("<I", data, 80)
        # Each 50-byte record: normal(3f) + 3 vertices(3f each) + attr(uint16).
        for i in range(n_tri):
            base = 84 + 50 * i + 12   # skip normal
            for v in range(3):
                fx, fy, fz = struct.unpack_from("<fff", data, base + 12 * v)
                if fx < lo[0]: lo[0] = fx
                if fy < lo[1]: lo[1] = fy
                if fz < lo[2]: lo[2] = fz
                if fx > hi[0]: hi[0] = fx
                if fy > hi[1]: hi[1] = fy
                if fz > hi[2]: hi[2] = fz

    if not (lo[0] < float("inf")):
        return [0, 0, 0], [0, 0, 0], n_tri
    return lo, hi, n_tri


# ---------------------------------------------------------------------------
# Coincident-face lint — the #1 way a plausible-looking SCAD kills snappy.
# When two per-module STL bounding boxes share a face (e.g. pallet top ==
# box bottom at the same z), snappy iterates level-N surface refinement on
# the coincident sliver forever, either burning ~15+ min for nothing or
# producing a mesh checkMesh rejects with sky-high skewness. Bounding-box
# equality is a strong-enough proxy for the OpenSCAD cube-stacking pattern
# the LLM keeps emitting; expensive triangle-level checks aren't needed.
# ---------------------------------------------------------------------------

COINCIDENT_TOL = 1e-3   # 1 mm — well under the 2 mm MICRO_GAP we recommend


def _extract_axis_faces(
    path: Path,
    coord_tol: float = COINCIDENT_TOL,
    normal_tol: float = 1e-3,
) -> dict[str, dict[tuple[float, int], tuple[list[float], list[float]]]]:
    """Group axis-aligned triangles by (axis, coord, normal_sign) plane.

    Returns {'x': {(coord, sign): (min_yz, max_yz)}, ...} where sign ∈
    {+1, -1} is the direction of the axis-aligned normal. Two modules
    with the SAME (coord, sign) are just two coplanar segments of the
    same outer surface (fine); two modules with OPPOSING signs on the
    same coord are the sliver-inducing pathology snappy chokes on.
    """
    result: dict[str, dict[tuple[float, int], tuple[list[float], list[float]]]] = {
        "x": {}, "y": {}, "z": {}
    }

    def add_tri(nx: float, ny: float, nz: float, verts: list[list[float]]) -> None:
        normals = (nx, ny, nz)
        axis = None
        for i, n in enumerate(normals):
            if abs(abs(n) - 1.0) <= normal_tol and all(
                abs(normals[j]) <= normal_tol for j in range(3) if j != i
            ):
                axis = i
                break
        if axis is None:
            return
        ax_name = "xyz"[axis]
        sign = 1 if normals[axis] > 0 else -1
        coord = round(
            (verts[0][axis] + verts[1][axis] + verts[2][axis]) / 3.0 / coord_tol
        ) * coord_tol
        others = [o for o in range(3) if o != axis]
        new_lo = [min(v[others[0]] for v in verts), min(v[others[1]] for v in verts)]
        new_hi = [max(v[others[0]] for v in verts), max(v[others[1]] for v in verts)]
        key = (coord, sign)
        prev = result[ax_name].get(key)
        if prev is None:
            result[ax_name][key] = (new_lo, new_hi)
        else:
            old_lo, old_hi = prev
            result[ax_name][key] = (
                [min(old_lo[k], new_lo[k]) for k in range(2)],
                [max(old_hi[k], new_hi[k]) for k in range(2)],
            )

    data = path.read_bytes()
    head = data[:512].lower()
    is_ascii = head.startswith(b"solid") and b"facet" in head

    if is_ascii:
        normal: tuple[float, float, float] | None = None
        verts: list[list[float]] = []
        for line in data.decode("ascii", errors="ignore").splitlines():
            s = line.strip()
            if s.startswith("facet normal"):
                parts = s.split()
                normal = (float(parts[2]), float(parts[3]), float(parts[4]))
                verts = []
            elif s.startswith("vertex"):
                parts = s.split()
                verts.append([float(parts[1]), float(parts[2]), float(parts[3])])
                if len(verts) == 3 and normal is not None:
                    add_tri(normal[0], normal[1], normal[2], verts)
                    normal = None
                    verts = []
    else:
        if len(data) < 84:
            return result
        (n_tri,) = struct.unpack_from("<I", data, 80)
        for i in range(n_tri):
            base = 84 + 50 * i
            nx, ny, nz = struct.unpack_from("<fff", data, base)
            tri_verts = []
            for v in range(3):
                fx, fy, fz = struct.unpack_from("<fff", data, base + 12 + 12 * v)
                tri_verts.append([fx, fy, fz])
            add_tri(nx, ny, nz, tri_verts)

    return result


def _check_coincident_faces(
    per_module_stls: list[tuple[str, "Path"]],
    coord_tol: float = COINCIDENT_TOL,
) -> list[dict]:
    """Detect module pairs whose axis-aligned face planes coincide with
    OPPOSING normals — the actual sliver-inducing pathology.

    Two coplanar faces with the SAME normal (e.g. two modules' shared
    outer x=−3.555 wall) are fine — snappy sees them as one continuous
    outer surface. Only OPPOSING normals (e.g. pallet top +z at z=0.14
    meeting box bottom -z at z=0.14) create the zero-thickness sliver
    snappy iterates on forever.
    """
    face_maps: list[tuple[str, dict[str, dict[tuple[float, int], tuple[list[float], list[float]]]]]] = []
    for name, path in per_module_stls:
        try:
            face_maps.append((name, _extract_axis_faces(path, coord_tol=coord_tol)))
        except Exception:
            continue

    issues: list[dict] = []
    for i, (a_name, a_faces) in enumerate(face_maps):
        for b_name, b_faces in face_maps[i + 1:]:
            for axis in ("x", "y", "z"):
                for (a_coord, a_sign), (a_lo, a_hi) in a_faces[axis].items():
                    for (b_coord, b_sign), (b_lo, b_hi) in b_faces[axis].items():
                        if a_sign == b_sign:
                            continue
                        if abs(a_coord - b_coord) > coord_tol:
                            continue
                        overlap0 = min(a_hi[0], b_hi[0]) - max(a_lo[0], b_lo[0])
                        overlap1 = min(a_hi[1], b_hi[1]) - max(a_lo[1], b_lo[1])
                        if overlap0 > coord_tol and overlap1 > coord_tol:
                            issues.append({
                                "module_a": a_name,
                                "module_b": b_name,
                                "axis": axis,
                                "plane_coord": round(a_coord, 4),
                                "a_normal": f"{'+' if a_sign > 0 else '-'}{axis}",
                                "b_normal": f"{'+' if b_sign > 0 else '-'}{axis}",
                            })
    return issues


def _coincident_issue_lines(issues: list[dict]) -> list[str]:
    """Human/LLM-readable one-liners for the mesh-repair prompt.

    Deduplicates per (module_a, module_b, axis) so a 5-tier rack
    with 5 coincident z-planes produces one summary line rather
    than five copies that just differ in coord.
    """
    seen: dict[tuple[str, str, str], list[float]] = {}
    for it in issues:
        key = (it["module_a"], it["module_b"], it["axis"])
        seen.setdefault(key, []).append(it["plane_coord"])
    lines: list[str] = []
    for (a, b, axis), coords in seen.items():
        coords_sorted = sorted(set(round(c, 4) for c in coords))
        if len(coords_sorted) == 1:
            where = f"{axis}={coords_sorted[0]}"
        else:
            where = f"{axis} ∈ {{{', '.join(str(c) for c in coords_sorted)}}}"
        lines.append(
            f"modules '{a}' and '{b}' share {len(coords_sorted)} coincident "
            f"face plane(s) at {where} — snappy will emit level-N slivers on "
            f"these planes and never converge. Insert 0.002 m MICRO_GAP between "
            f"them on the {axis} axis (shift the upper module's translate by "
            f"+ MICRO_GAP)."
        )
    return lines


# ---------------------------------------------------------------------------
# Self-healing repair loop — when openscad CLI rejects the code, feed
# stderr back to the LLM and ask it to fix the file. Each "outer" recovery
# attempt at the dispatcher level costs the user 1 of their 3 budget; this
# inner loop is cheaper (single repair call) and runs UNDERNEATH that
# budget, so transient syntax errors never burn a dispatcher attempt.
# ---------------------------------------------------------------------------

MAX_SCAD_REPAIRS = 2     # 3 total attempts (1 original + 2 repairs)
MAX_MESH_REPAIRS = 1     # one shot at fixing bad mesh quality


SCAD_REPAIR_PROMPT = """\
You are repairing OpenSCAD code that failed to compile. The user has not
edited anything — only the openscad CLI reported the error below.

Return EXACTLY this JSON shape and nothing else:
  {"narration": "<one short sentence>",
   "scad_code": "<the full fixed SCAD program>"}

Constraints (same as generation):
  - Keep the same structure: one top-level `module <Role>_<Material>_<Name>()`
    per physical object, then a zero-arg call per module at the end.
  - SI metres, z-up, `$fn=32;` at the top.
  - Don't introduce new modules unless absolutely necessary for the fix.
  - Don't change the user's geometric intent — fix the bug, don't rewrite.

If the error is unrecoverable, still emit valid JSON with the original
scad_code and a narration that explains why.
"""


_MODULE_DEF_RE = re.compile(
    r"^\s*module\s+([A-Za-z_][\w]*)\s*\(\s*\)\s*\{",
    re.MULTILINE,
)
_VALID_MODULE_NAME_RE = re.compile(
    r"^(Solid|Fuel|Visual)_([A-Z][a-zA-Z0-9]*)_([A-Z][a-zA-Z0-9]*)$"
)


def _parse_modules(scad: str) -> list[str]:
    """All top-level zero-arg module names declared in the SCAD source."""
    return _MODULE_DEF_RE.findall(scad)


def _normalized_scad(scad: str) -> str:
    return re.sub(r"\s+", "", scad or "")


def _module_blocks(scad: str) -> dict[str, str]:
    blocks: dict[str, str] = {}
    for match in _MODULE_DEF_RE.finditer(scad or ""):
        depth = 0
        end = match.end()
        for index in range(match.end() - 1, len(scad)):
            char = scad[index]
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    end = index + 1
                    break
        blocks[match.group(1)] = scad[match.start():end]
    return blocks


def _remove_scad_module(scad: str, module_name: str) -> str:
    block = _module_blocks(scad).get(module_name)
    if block is None:
        raise ValueError(f"OpenSCAD module '{module_name}' does not exist")
    cleaned = scad.replace(block, "", 1)
    call_pattern = re.compile(
        rf"(?m)^\s*{re.escape(module_name)}\s*\(\s*\)\s*;\s*(?://.*)?$"
    )
    cleaned, call_count = call_pattern.subn("", cleaned)
    if not call_count:
        raise ValueError(
            f"OpenSCAD module '{module_name}' has no removable bare top-level call"
        )
    code_without_comments = re.sub(r"/\*.*?\*/", "", cleaned, flags=re.DOTALL)
    code_without_comments = re.sub(r"//.*", "", code_without_comments)
    if re.search(rf"\b{re.escape(module_name)}\s*\(", code_without_comments):
        raise ValueError(
            f"OpenSCAD module '{module_name}' is referenced by another expression"
        )
    if not _parse_modules(cleaned):
        raise ValueError("cannot remove the only OpenSCAD geometry module")
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip() + "\n"


_NON_MESH_DEVICE_RE = re.compile(
    r"(sprinkler|sensor|probe|detector|thermocouple|thermistor|"
    r"ignition|igniter|ignitor|pilotflame|spark|matchstick|"
    r"firesource|fireorigin|heatsource)",
    re.IGNORECASE,
)


def _strip_non_mesh_modules(scad: str) -> tuple[str, list[str]]:
    removed = [
        name for name in _parse_modules(scad)
        if _NON_MESH_DEVICE_RE.search(name)
    ]
    cleaned = scad
    blocks = _module_blocks(scad)
    for name in removed:
        block = blocks.get(name)
        if block:
            cleaned = cleaned.replace(block, "", 1)
        cleaned = re.sub(
            rf"(?m)^\s*{re.escape(name)}\s*\(\s*\)\s*;\s*$",
            "",
            cleaned,
        )
    assignment = re.compile(
        r"(?m)^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*"
        r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?\s*;\s*$"
    )
    cleaned = assignment.sub(
        lambda match: "" if _NON_MESH_DEVICE_RE.search(match.group(1)) else match.group(0),
        cleaned,
    )
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip() + "\n", removed


def _changed_modules(before: str, after: str) -> list[str]:
    old = _module_blocks(before)
    new = _module_blocks(after)
    return [
        name for name in dict.fromkeys([*old, *new])
        if _normalized_scad(old.get(name, "")) != _normalized_scad(new.get(name, ""))
    ]


SCAD_PARAMETERIZATION_PROMPT = """\
You are refactoring an existing prepFoam OpenSCAD program without changing its
visible geometry or materials.

Return JSON only:
  {"narration": "<short explanation>",
   "scad_code": "<complete refactored OpenSCAD>"}

Requirements:
- Put user-editable counts, dimensions, pitches, gaps, rack/roof heights and
  other engineering controls at file scope as UPPER_SNAKE_CASE numeric literal
  assignments, one per line. Include at least counts and principal dimensions.
- Consolidate repeated per-instance modules into one zero-argument array module
  per Role/Material/BC group using nested `for` loops. Never retain names such
  as PalletR1C2T3 or Box17.
- Keep at most 12 physical top-level modules unless distinct materials or
  boundary conditions genuinely require more.
- Preserve all visible objects, dimensions, positions, clearances, materials,
  z-up coordinates, `$fn`, and `MICRO_GAP`.
- Keep physical or display module names in `<Role>_<Material>_<Name>` form,
  where Role is Solid, Fuel, or Visual. Preserve Visual modules as display-only
  engineering context, and finish with
  one bare zero-argument call per physical module.
- Do not add a floor and do not use import(), minkowski(), offset(), or raw
  polyhedron().
"""


def _scad_authoring_issues(scad: str) -> list[str]:
    modules = _parse_modules(scad)
    parameters = _scad_parameters(scad)
    minimum_parameters = 3 if len(modules) > 2 or re.search(r"\bfor\s*\(", scad) else 1
    issues: list[str] = []
    if len(parameters) < minimum_parameters:
        issues.append(
            f"only {len(parameters)} editable top-level numeric parameter(s); "
            f"at least {minimum_parameters} are required for this scene"
        )
    if len(modules) > 16:
        issues.append(
            f"{len(modules)} physical modules; repeated objects must be grouped "
            "into at most 12 material/BC array modules"
        )
    indexed = [
        name for name in modules
        if re.search(r"(?:R\d+C\d+(?:T\d+)?|(?:Box|Pallet|Crate|Shelf)\d+)$", name)
    ]
    if len(indexed) > 2:
        issues.append(
            f"{len(indexed)} per-instance module names detected; use nested "
            "loops inside material/BC array modules"
        )
    return issues


def _parameterize_scad_code(
    scad: str,
    provider,
    *,
    model: str | None = None,
    reasoning_effort: str | None = None,
    fast_mode: bool = False,
    image_paths: list[str] | None = None,
    cancel_key: str | None = None,
    force: bool = False,
) -> tuple[str, str, bool]:
    issues = _scad_authoring_issues(scad)
    if not issues and not force:
        return scad, "", False
    issue_text = "\n".join(f"- {issue}" for issue in issues) or (
        "- Refactor this source into explicit, user-friendly engineering "
        "parameters while preserving its geometry."
    )
    message = (
        f"AUTHORING ISSUES\n{issue_text}\n\n"
        f"EXISTING OPENSCAD\n```openscad\n{scad}\n```\n\n"
        "Return the complete parameterized program."
    )
    raw = provider.complete(
        SCAD_PARAMETERIZATION_PROMPT,
        [ChatMessage(role="user", content=message)],
        timeout=240,
        cancel_key=cancel_key,
        model=model,
        reasoning_effort=reasoning_effort,
        fast_mode=fast_mode,
        image_paths=image_paths,
    )
    obj = _extract_json_object(raw)
    candidate = str(obj.get("scad_code", "") or "").strip() if obj else ""
    if not candidate:
        raise ValueError("parameterization returned no OpenSCAD source")
    remaining = _scad_authoring_issues(candidate)
    if remaining:
        raise ValueError("parameterization still violates authoring rules: " + "; ".join(remaining))
    narration = str(obj.get("narration", "") or "").strip()
    return candidate, narration, True


def _module_meta(name: str) -> dict:
    """Decode the Role/Material/Name encoding. For non-conforming names
    we fall back to role='Solid', material='Unknown', label=<name>."""
    m = _VALID_MODULE_NAME_RE.match(name)
    if not m:
        return {"name": name, "role": "Solid", "material": "Unknown", "label": name,
                "well_formed": False}
    return {"name": name, "role": m.group(1), "material": m.group(2),
            "label": m.group(3), "well_formed": True}


def _stl_summary(stl_path: Path) -> tuple[list[float], list[float], int]:
    """Return (bbox_min, bbox_max, n_triangles) for an STL on disk."""
    return _stl_bbox(stl_path)


def _preview_module(case_dir: Path, name: str, stl_path: Path) -> dict:
    """Attach preview-only STL metadata to a module descriptor."""
    bbox_min, bbox_max, n_triangles = _stl_summary(stl_path)
    meta = _module_meta(name)
    version = str(stl_path.stat().st_mtime_ns)
    relative_path = stl_path.relative_to(case_dir).as_posix()
    meta.update({
        "stl_url": f"{_case_asset_url(case_dir, relative_path)}?v={version}",
        "preview_key": version,
        "bbox_min": bbox_min,
        "bbox_max": bbox_max,
        "n_triangles": n_triangles,
    })
    return meta


def _run_openscad(src: Path, out_stl: Path, *, timeout: int = 180) -> tuple[bool, str]:
    """Invoke the openscad CLI. Returns (ok, error_text). Error includes
    stderr plus stdout tail because OpenSCAD writes some diagnostics to
    stdout when it fails partway."""
    if out_stl.exists():
        out_stl.unlink()
    proc = subprocess.run(
        [str(OPENSCAD_BIN), "-o", str(out_stl), str(src)],
        capture_output=True, text=True, timeout=timeout,
    )
    err = (proc.stderr or "").strip()
    if proc.returncode != 0 and proc.stdout:
        err = (err + "\n" + proc.stdout.strip())[-4000:]
    ok = proc.returncode == 0 and out_stl.exists() and out_stl.stat().st_size >= 100
    if not ok and not err:
        err = f"openscad exited rc={proc.returncode} but produced no diagnostic output"
    return ok, err


def _repair_scad(broken: str, error: str, provider) -> str | None:
    """Ask the LLM to fix SCAD that failed to compile. Returns the fixed
    code or None if the LLM gave up / errored."""
    user_msg = (
        f"This SCAD program failed to compile:\n```openscad\n{broken}\n```\n\n"
        f"openscad CLI output:\n```\n{error[-2500:]}\n```\n\n"
        f"Return the fixed SCAD as the JSON object I specified."
    )
    try:
        raw = provider.complete(SCAD_REPAIR_PROMPT, [ChatMessage(role="user", content=user_msg)], timeout=120)
    except Exception:
        return None
    obj = _extract_json_object(raw)
    if obj and isinstance(obj.get("scad_code"), str) and obj["scad_code"].strip():
        return obj["scad_code"].strip()
    return None


def _compile_with_repair(scad_path: Path, out_stl: Path, provider,
                         max_repairs: int = MAX_SCAD_REPAIRS) -> tuple[bool, str, list[dict]]:
    """Try openscad; on failure ask the LLM to fix and retry up to
    max_repairs times. Returns (ok, last_error, repair_log).

    The SCAD file on disk is rewritten with each fixed version so the
    final, working code is what the case dir keeps."""
    log: list[dict] = []
    ok, err = _run_openscad(scad_path, out_stl)
    for attempt in range(max_repairs):
        if ok:
            break
        log.append({"attempt": attempt + 1, "error_tail": err[-400:]})
        fixed = _repair_scad(scad_path.read_text(), err, provider)
        if not fixed:
            log[-1]["repair"] = "LLM declined or errored"
            break
        scad_path.write_text(fixed)
        log[-1]["repair"] = f"rewrote SCAD ({len(fixed)} chars)"
        ok, err = _run_openscad(scad_path, out_stl)
    return ok, err, log


# ---------------------------------------------------------------------------
# Mesh-quality gate — parses checkMesh metrics AFTER snappy succeeds and
# decides whether the mesh is fit for a CFD run. This lives OUTSIDE the
# openscad-parse-error repair (that fixes SCAD syntax); this is about
# physics-relevant mesh quality.
# ---------------------------------------------------------------------------

MESH_QUALITY_THRESHOLDS = {
    "max_non_ortho_broken":   75.0,   # OpenFOAM stability really degrades past ~70
    "max_non_ortho_warn":     65.0,
    "max_skewness_broken":     5.0,
    "max_skewness_warn":       4.0,
    "min_cells":               500,   # below this mesh almost certainly missed features
    "concave_frac_broken":     0.30,  # >30% concave cells = pointy / thin geometry
    "concave_frac_warn":       0.10,
    "severe_non_ortho_broken":  20,
}


def _snappy_mesh_metrics(run_stats: dict, module_names: set[str]) -> dict:
    metrics = {
        key: run_stats.get(key)
        for key in (
            "n_cells", "n_points", "n_faces", "max_non_ortho",
            "avg_non_ortho", "max_skewness", "n_concave",
            "n_severely_non_ortho", "n_failed_checks", "check_mesh_returncode",
        )
    }
    metrics["zero_face_patches"] = sorted(
        name
        for name in run_stats.get("zero_face_patches", [])
        if name in module_names
    )
    return metrics


def _mesh_quality_gate(metrics: dict) -> tuple[str, list[str]]:
    """Classify mesh quality.

    Returns (severity, issue_list) where severity ∈ {'clean','warn','broken'}.
    'clean'  → let the user run; 'warn' → let them run but surface the issues;
    'broken' → automatically try one LLM-driven repair before returning.
    """
    T = MESH_QUALITY_THRESHOLDS
    issues: list[str] = []
    severity = "clean"

    def bump(sev: str) -> None:
        nonlocal severity
        order = {"clean": 0, "warn": 1, "broken": 2}
        if order[sev] > order[severity]:
            severity = sev

    n_cells = int(metrics.get("n_cells", 0) or 0)
    if n_cells == 0:
        issues.append("mesh has zero cells — snappy failed to keep any cells inside the atmosphere")
        bump("broken")
        return severity, issues
    if n_cells < T["min_cells"]:
        issues.append(f"only {n_cells} cells — mesh probably didn't capture geometry (want ≥ {T['min_cells']})")
        bump("broken")

    zero_face_patches = list(metrics.get("zero_face_patches") or [])
    if zero_face_patches:
        issues.append(
            "snappy produced zero faces for: " + ", ".join(zero_face_patches)
            + " — those geometry modules cannot receive boundary conditions"
        )
        bump("broken")

    max_no = float(metrics.get("max_non_ortho", 0) or 0)
    if max_no >= T["max_non_ortho_broken"]:
        issues.append(f"max non-orthogonality {max_no:.1f}° exceeds {T['max_non_ortho_broken']:.0f}° — OpenFOAM will fight stability")
        bump("broken")
    elif max_no >= T["max_non_ortho_warn"]:
        issues.append(f"max non-orthogonality {max_no:.1f}° is tight (>{T['max_non_ortho_warn']:.0f}°)")
        bump("warn")

    max_sk = float(metrics.get("max_skewness", 0) or 0)
    if max_sk >= T["max_skewness_broken"]:
        issues.append(f"max skewness {max_sk:.2f} exceeds {T['max_skewness_broken']:.1f}")
        bump("broken")
    elif max_sk >= T["max_skewness_warn"]:
        issues.append(f"max skewness {max_sk:.2f} is tight (>{T['max_skewness_warn']:.1f})")
        bump("warn")

    n_severe = int(metrics.get("n_severely_non_ortho", 0) or 0)
    if n_severe >= T["severe_non_ortho_broken"]:
        issues.append(f"{n_severe} severely non-orthogonal faces")
        bump("broken")

    n_concave = int(metrics.get("n_concave", 0) or 0)
    concave_frac = n_concave / max(n_cells, 1)
    if concave_frac >= T["concave_frac_broken"]:
        issues.append(f"{100*concave_frac:.0f}% concave cells ({n_concave}/{n_cells}) — pointy / thin features in SCAD")
        bump("broken")
    elif concave_frac >= T["concave_frac_warn"]:
        issues.append(f"{100*concave_frac:.0f}% concave cells — geometry has some sharp features")
        bump("warn")
    elif n_concave:
        issues.append(
            f"{n_concave} concave cells ({100*concave_frac:.2f}%) — strict full-geometry check does not pass"
        )
        bump("warn")

    n_failed_checks = int(metrics.get("n_failed_checks", 0) or 0)
    if n_failed_checks:
        issues.append(
            f"checkMesh reports {n_failed_checks} failed check"
            f"{'' if n_failed_checks == 1 else 's'} — inspect log.checkMesh before solving"
        )
        bump("warn")

    return severity, issues


def _mesh_quality_score(severity: str, metrics: dict) -> tuple[float, ...]:
    rank = {"clean": 0, "warn": 1, "broken": 2}.get(severity, 3)
    return (
        float(rank),
        float(metrics.get("max_skewness") or 0),
        float(metrics.get("max_non_ortho") or 0),
        float(metrics.get("n_failed_checks") or 0),
    )


MESH_REPAIR_SYSTEM_PROMPT = """\
You are prepFoam repairing a snappyHexMesh case that survived compilation
but flunked quality checks. The user did NOT touch anything — only the
checkMesh utility reports the issues below. Your job is ONE small change
that turns the mesh from "broken" into "clean or warn".

Return exactly this JSON shape and NOTHING else:
  {"narration": "<one short sentence: what you changed and why>",
   "scad_code":  "<full fixed SCAD — INCLUDE ONLY IF you're editing geometry>",
   "params":     {"cell_size": <float?>, "surf_hi": <int?>, "surf_lo": <int?>}}

Rules:
  - AT LEAST ONE of "scad_code" or "params" must be present. If neither
    fix helps (e.g. mesh already at its limit), return actions_disabled
    reason in "narration" and both fields empty.
  - Prefer PARAMS for:
      * high non-orthogonality (bump surf_hi by 1, refines near surface)
      * low cell count (shrink cell_size to ~half)
      * high skewness (bump surf_hi)
  - Prefer SCAD for:
      * many concave cells (thin walls, pointy features → thicken to
        ≥ 0.05 m, blunt corners, add tiny fillets via hull() of two
        offset primitives)
      * missed geometry (fuel modules were merged into steel? → move
        modules apart, add flue gap)
      * pre-snappy lint reports **coincident faces** between modules
        → insert `MICRO_GAP = 0.002` m at every contact plane, but
        do it **INSIDE the offending module's cube(s)**, NOT at the
        top-level call site. The mesher compiles each module in a
        bare wrapper (`use <freeform.scad>; ModuleName();`), so a
        `translate(...) ModuleName();` at the top level is DROPPED
        before snappy sees the STL — that will look correct in the
        full-scene preview but leaves the per-module STLs coincident
        and snappy stalls. Modify the module body: shift the base
        coordinate of the offending cube by + MICRO_GAP on the axis
        the lint reported. The lint names each module pair + axis +
        coord — fix ALL of them in one go by editing the modules.
  - Never delete a user-visible module. Fix in place.
  - Keep the same module naming convention: <Role>_<Material>_<Name>.
  - Only one repair attempt — don't propose incremental "let's try..."
    changes; commit to ONE decisive fix.
"""


def _repair_mesh_quality(scad: str, params: dict, metrics: dict,
                         issues: list[str], provider) -> dict | None:
    """Ask the LLM to fix a mesh whose SCAD compiled fine but whose
    resulting hex mesh flunked quality checks. Returns
    {"scad_code": str?, "params": dict?, "narration": str} or None."""
    user_msg = (
        "Current SCAD:\n```openscad\n" + scad + "\n```\n\n" +
        "Current snappy params:\n```json\n" + json.dumps(params, indent=2) + "\n```\n\n" +
        "checkMesh metrics:\n```json\n" + json.dumps(metrics, indent=2) + "\n```\n\n" +
        "Issues flagged:\n" + "\n".join(f"  - {i}" for i in issues) + "\n\n" +
        "Propose ONE fix. Return the JSON."
    )
    try:
        raw = provider.complete(MESH_REPAIR_SYSTEM_PROMPT,
                                [ChatMessage(role="user", content=user_msg)],
                                timeout=180)
    except Exception:
        return None
    obj = _extract_json_object(raw)
    if not obj:
        return None
    out = {"narration": str(obj.get("narration", "") or "").strip()}
    if isinstance(obj.get("scad_code"), str) and obj["scad_code"].strip():
        out["scad_code"] = obj["scad_code"].strip()
    if isinstance(obj.get("params"), dict):
        clean_params = {}
        for k, v in obj["params"].items():
            if k in ("cell_size", "surf_lo", "surf_hi") and isinstance(v, (int, float)):
                clean_params[k] = v
        if clean_params:
            out["params"] = clean_params
    return out


# ---------------------------------------------------------------------------
# Multimodal SCAD generation. Documents are rendered to page/slide images and
# Codex receives those visuals through its native image attachment flag.
# ---------------------------------------------------------------------------

SCAD_FROM_REFERENCES_SYSTEM_PROMPT = """\
You are an OpenSCAD code generator specialised for **CFD pre-processing
inside prepFoam**. The user supplied a multimodal reference package that may
contain photographs, sketches, CAD screenshots, PDF pages, presentation
slides, Office documents, extracted text, and natural-language instructions.
Reproduce the intended scene as OpenSCAD that snappyHexMesh can wrap with a
hex mesh for a fire / flow simulation.

Inspect every attached visual. Treat the user's written instructions and
explicit dimensions as authoritative. If EXISTING OPENSCAD is present, update
that program to satisfy the request while preserving unrelated modules.

Then respond with a JSON object exactly like:
  {"narration": "<one short paragraph in the user's language explaining what you saw + what you built>",
   "scad_code": "<the full SCAD program as a single string>",
   "scene_settings": {
     "sprinklers": [],
     "ignitors": [],
     "initial_regions": [],
     "probes": [{"name": "sensor_1", "position": [0,0,2.0],
       "fields": ["T","U"], "provenance": "reference page/table"}]
   }}
No prose outside the JSON. No markdown fences.

============================================================
STRUCTURE — PARAMETRIC MATERIAL / BC GROUPS
============================================================
Every material / boundary-condition group gets one top-level zero-argument
module:

    <Role>_<Material>_<Name>()

  Role     ∈ {Solid, Fuel, Visual}
             Solid = inert obstruction (rack, wall, structural steel)
             Fuel  = combustible (cardboard, wood, plastic)
             Visual = engineering context visible in Three.js but excluded
                      from snappyHexMesh and OpenFOAM boundary patches
  Material : single CamelCase word — infer from image (Steel, Aluminum,
             Concrete, Wood, Cardboard, HDPE, Polystyrene, Glass, PVC,
             Rubber, etc.). The renderer derives material colour from this
             field, so preserve the visible material faithfully; OpenSCAD
             color() is not a substitute because STL does not retain it.
  Name     : descriptive CamelCase, unique.

End the file with one zero-arg call per module.

Repeated objects with the same role and material MUST be produced by nested
OpenSCAD loops inside a single array module. For example, sixty pallets belong
in `Fuel_Wood_PalletArray()`, not sixty `Fuel_Wood_PalletR1C1T1()` modules.
Likewise, cartons belong in one `Fuel_Cardboard_BoxArray()` module and rack
    members in one `Solid_Steel_RackSystem()` module. If the reference explicitly
    excludes rack steel from the numerical geometry, use
    `Visual_Steel_RackSystem()` instead. Keep the scene to at most 12
physical top-level modules unless distinct materials or BCs truly require more.

Declare editable engineering inputs before the modules as top-level numeric
literal assignments, one per line. At minimum expose array counts plus the
principal object dimensions and pitches, for example:

    LENGTH = 1.0;  // syntax example only; use the source dimension

Do not bake repeated coordinates or dimensions into hundreds of instance
definitions. These top-level values drive prepFoam's Geometry › Parameters UI.

============================================================
INFERRING SCALE
============================================================
Use explicit dimensions and scale references from the uploaded material.
When dimensions are missing, identify the unknowns. Use illustrative estimates
only when requested, label each estimate, and follow the selected Harness.
Do not transfer dimensions from an unrelated example or tutorial.

============================================================
GEOMETRY RULES (snappy chokes otherwise)
============================================================
  - SI metres, z up. Preserve the stated origin and source dimensions,
    including outdoor scales, terrain elevations and below-floor ducts.
  - Each module contains watertight solids (wrap composite parts in `union()`).
    Repeated disconnected watertight components may share an array module when
    they have the same material and boundary condition.
  - Boolean cutters must penetrate the intended solid; choose tolerances
    relative to source dimensions and the intended mesh, not a fixed gap.
  - `$fn=32;` at top of file.
  - NO `import(...)`, no `minkowski()`, no `offset()`, no `polyhedron()`.
  - Detect and report coincident or overlapping surfaces between modules.
    Do not impose a universal clearance: preserve intentional contact or
    explicitly propose a domain-appropriate simplification using the Harness.
    Put all geometry transforms INSIDE each module. The mesher invokes bare
    zero-argument modules separately, so top-level wrapper transforms are lost.

============================================================
CFD PHYSICS RULES
============================================================
  - Apply domain-specific geometry rules from the active stage Harness, not
    room-scale assumptions. Source dimensions outrank illustrative defaults.
  - Preserve physical gaps and wall thicknesses; report local refinement or
    simplification needs instead of silently changing the apparatus.
  - The background mesh can supply a planar floor. Terrain, floor materials
    and below-floor connections may require explicit geometry.
  - No interior voids inside a Fuel module unless the user asks.
  - A sprinkler head/nozzle/spray marker is a water source, NOT geometry.
    Never create an OpenSCAD sprinkler module or mesh patch. Put every visible
    head in `scene_settings.sprinklers` using the same SI, z-up frame. Mount a
    ceiling head at a source-backed position, normally directed [0,0,-1]. When
    the user requests sprinklers and the reference establishes placement,
    always create each entry with `name`, `position`, `direction` and a
    non-empty `provenance` identifying the page, table, figure or user
    instruction. Include activation, flow, velocity, cone, droplet and thermal
    fields only when the source supports them; OMIT unknown fields rather than
    inventing values or deleting the whole head. prepFoam will fill visibly
    marked illustrative placeholders and block validation until replacement.
    Convert a source-backed total flow across N identical heads to per-head
    `mass_flow_rate = total/N` and document the derivation in provenance.
  - An ignition point, fire origin, match or pilot flame is a physical source
    setup, NOT dedicated geometry. When the user requests ignition, or a
    reference explicitly shows a pilot burner/fuel inlet, return it in
    `scene_settings.ignitors`; never create a decorative flame module or infer
    a CH4/T initial sphere. Include `name`, source-backed `position`, inward
    `direction`, the exact generated module name in `parent_patch`, and
    non-empty `provenance`. Include radius, timing, fuel, HRR/mass flow, heat
    of combustion and inlet temperature only when supported; OMIT unknown
    fields. prepFoam fills visibly marked illustrative placeholders until the
    planned inlet is mapped to final mesh faces and validated. Keep a physical
    burner, pool or fuel crib as geometry when it is apparatus independent of
    the ignition instruction.
  - Sensors, thermocouples, heat/smoke detectors and measurement markers are
    post-processing sampling points, NOT geometry. Never create OpenSCAD
    modules for them. Put them in `scene_settings.probes` with their inferred
    position and fields only when the source supports them, and include a
    non-empty `provenance` string.
  - Return the COMPLETE current `scene_settings` on iterative edits.

REFERENCE VISUALS TO INSPECT
{image_path}

EXTRACTED DOCUMENT TEXT
{reference_text}

USER INSTRUCTIONS
{hint}

EXISTING OPENSCAD
{prior_scad}

EXISTING NON-MESH SCENE SETTINGS
{prior_scene_settings}

Read the supplied references, then reply with the JSON.
"""


def _pdf_reference_payload(pdf_path: Path, work_dir: Path,
                           visual_start: int) -> tuple[list[Path], str]:
    remaining = MAX_REFERENCE_VISUALS - visual_start
    if remaining <= 0:
        return [], ""
    prefix = work_dir / f"pages_{visual_start:03d}"
    rendered = subprocess.run(
        [
            "pdftoppm", "-png", "-r", "120", "-f", "1", "-l",
            str(remaining), str(pdf_path), str(prefix),
        ],
        capture_output=True, text=True, timeout=120,
    )
    if rendered.returncode != 0:
        raise HTTPException(422, f"could not render {pdf_path.name}: {rendered.stderr[-400:]}")
    text_result = subprocess.run(
        ["pdftotext", "-layout", str(pdf_path), "-"],
        capture_output=True, text=True, timeout=60,
    )
    text = text_result.stdout if text_result.returncode == 0 else ""
    return sorted(work_dir.glob(f"{prefix.name}-*.png")), text


def _office_pdf(path: Path, work_dir: Path) -> Path:
    converter = shutil.which("libreoffice") or shutil.which("soffice")
    if not converter:
        raise HTTPException(503, "LibreOffice is required to read this Office document")
    profile_dir = (work_dir / "libreoffice_profile").resolve()
    profile_dir.mkdir(exist_ok=True)
    converted = subprocess.run(
        [
            converter, f"-env:UserInstallation={profile_dir.as_uri()}",
            "--headless", "--convert-to", "pdf",
            "--outdir", str(work_dir), str(path),
        ],
        capture_output=True, text=True, timeout=120,
    )
    pdf_path = work_dir / f"{path.stem}.pdf"
    if converted.returncode != 0 or not pdf_path.is_file():
        detail = (converted.stderr or converted.stdout)[-500:]
        raise HTTPException(422, f"could not convert {path.name} to PDF: {detail}")
    return pdf_path


def _openxml_reference_payload(
    path: Path,
    case_dir: Path,
    visual_start: int,
) -> tuple[list[Path], str]:
    visuals: list[Path] = []
    text_parts: list[str] = []
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise HTTPException(422, f"{path.name} is not a readable Office document") from exc
    with archive:
        names = archive.namelist()
        xml_names = sorted(name for name in names if (
            name.startswith("ppt/slides/slide")
            or name in {"word/document.xml", "content.xml"}
        ) and name.endswith(".xml"))
        for xml_name in xml_names:
            try:
                root = ElementTree.fromstring(archive.read(xml_name))
            except ElementTree.ParseError:
                continue
            words = [
                (node.text or "").strip()
                for node in root.iter()
                if node.tag.endswith("}t") and (node.text or "").strip()
            ]
            if words:
                text_parts.append(f"[{Path(xml_name).stem}] " + " ".join(words))

        media_names = sorted(name for name in names if (
            name.startswith("ppt/media/")
            or name.startswith("word/media/")
            or name.startswith("Pictures/")
            or name == "docProps/thumbnail.jpeg"
        ))
        for media_name in media_names:
            if visual_start + len(visuals) >= MAX_REFERENCE_VISUALS:
                break
            suffix = Path(media_name).suffix.lower()
            if suffix not in REFERENCE_IMAGE_SUFFIXES:
                continue
            content = archive.read(media_name)
            if len(content) < 100:
                continue
            destination = case_dir / f"source_image_{visual_start + len(visuals) + 1:03d}{suffix}"
            destination.write_bytes(content)
            visuals.append(destination)
    return visuals, "\n".join(text_parts)


def _legacy_ppt_text(path: Path) -> str:
    extractor = shutil.which("catppt")
    if not extractor:
        raise HTTPException(503, "catppt is required to read legacy .ppt files")
    result = subprocess.run(
        [extractor, str(path)],
        capture_output=True, text=True, errors="replace", timeout=60,
    )
    if result.returncode != 0 or not result.stdout.strip():
        raise HTTPException(422, f"could not extract text from {path.name}")
    return result.stdout


async def _save_reference_files(
    case_dir: Path,
    uploads: list[UploadFile],
) -> tuple[list[Path], str, int]:
    if not uploads:
        raise HTTPException(400, "attach at least one reference file")
    if len(uploads) > MAX_REFERENCE_FILES:
        raise HTTPException(400, f"at most {MAX_REFERENCE_FILES} reference files are supported")

    for pattern in ("source_reference_*", "source_image_*"):
        for old_path in case_dir.glob(pattern):
            if old_path.is_file():
                old_path.unlink()
    for old_name in (REFERENCE_MANIFEST, REFERENCE_CONTEXT):
        (case_dir / old_name).unlink(missing_ok=True)
    work_dir = case_dir / ".reference_convert"
    shutil.rmtree(work_dir, ignore_errors=True)
    work_dir.mkdir(parents=True)

    originals: list[tuple[Path, str]] = []
    total_bytes = 0
    for index, upload in enumerate(uploads, start=1):
        original_name = Path(upload.filename or f"reference_{index}").name
        suffix = Path(original_name).suffix.lower()
        if suffix not in REFERENCE_UPLOAD_SUFFIXES:
            supported = ", ".join(sorted(REFERENCE_UPLOAD_SUFFIXES))
            raise HTTPException(415, f"unsupported reference type {suffix or '(none)'}; use {supported}")
        content = await upload.read()
        if len(content) < 20:
            raise HTTPException(400, f"reference {original_name} is empty")
        if len(content) > MAX_REFERENCE_FILE_BYTES:
            raise HTTPException(413, f"reference {original_name} exceeds 40 MB")
        total_bytes += len(content)
        if total_bytes > 120 * 1024 * 1024:
            raise HTTPException(413, "combined references exceed 120 MB")
        path = case_dir / f"source_reference_{index:03d}{suffix}"
        path.write_bytes(content)
        originals.append((path, original_name))

    visuals: list[Path] = []
    text_blocks: list[str] = []
    manifest_files: list[dict] = []
    try:
        for path, original_name in originals:
            suffix = path.suffix.lower()
            file_visuals: list[Path] = []
            extracted_text = ""
            if suffix in REFERENCE_IMAGE_SUFFIXES:
                file_visuals = [path]
            elif suffix in REFERENCE_TEXT_SUFFIXES:
                extracted_text = path.read_text(errors="replace")
            else:
                try:
                    pdf_path = path if suffix == ".pdf" else await asyncio.to_thread(
                        _office_pdf, path, work_dir,
                    )
                    rendered, extracted_text = await asyncio.to_thread(
                        _pdf_reference_payload, pdf_path, work_dir, len(visuals),
                    )
                    for rendered_path in rendered:
                        destination = case_dir / f"source_image_{len(visuals) + len(file_visuals) + 1:03d}.png"
                        shutil.move(str(rendered_path), destination)
                        file_visuals.append(destination)
                except HTTPException:
                    if suffix in {".pptx", ".docx", ".odp"}:
                        file_visuals, extracted_text = await asyncio.to_thread(
                            _openxml_reference_payload, path, case_dir, len(visuals),
                        )
                    elif suffix == ".ppt":
                        extracted_text = await asyncio.to_thread(_legacy_ppt_text, path)
                    else:
                        raise
            visuals.extend(file_visuals[:MAX_REFERENCE_VISUALS - len(visuals)])
            if extracted_text.strip():
                text_blocks.append(f"--- {original_name} ---\n{extracted_text.strip()}")
            manifest_files.append({
                "name": original_name,
                "stored": path.name,
                "visuals": [visual.name for visual in file_visuals],
                "text_extracted": bool(extracted_text.strip()),
            })
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)

    reference_text = "\n\n".join(text_blocks)[:40_000]
    if reference_text:
        (case_dir / REFERENCE_CONTEXT).write_text(reference_text)
    (case_dir / REFERENCE_MANIFEST).write_text(json.dumps(
        {"version": 1, "files": manifest_files, "visuals": len(visuals)},
        indent=2,
    ))
    return visuals, reference_text, len(manifest_files)


def _reference_prompt(
    image_paths: list[Path],
    reference_text: str,
    prompt: str,
    prior_scad: str,
    prior_scene_settings: GeneratedSceneSettings,
    harness: dict[str, Any] | None = None,
) -> tuple[str, str]:
    resolved = [str(path.resolve()) for path in image_paths]
    path_block = "\n".join(f"- {path}" for path in resolved) or "(no visual pages)"
    cleaned_prompt = (prompt or "(infer the intended geometry from the references)").strip()
    system = (
        SCAD_FROM_REFERENCES_SYSTEM_PROMPT
        .replace("{image_path}", path_block)
        .replace("{reference_text}", reference_text or "(none extracted)")
        .replace("{hint}", cleaned_prompt)
        .replace(
            "{prior_scad}",
            f"```\n{prior_scad}\n```" if prior_scad.strip() else "(none — create a new program)",
        )
        .replace(
            "{prior_scene_settings}",
            json.dumps(prior_scene_settings.model_dump(), ensure_ascii=False, indent=2),
        )
    ) + stage_prompt(harness)
    user_msg = (
        f"Use all {len(resolved)} attached visual reference(s), the extracted "
        f"document text, and these instructions to produce the complete SCAD: {cleaned_prompt}"
    )
    return system, user_msg


# ---------------------------------------------------------------------------
# Reference generation maps Codex JSONL into compact NDJSON progress events.
# ---------------------------------------------------------------------------


@router.post("/from_references_stream")
async def from_references_stream(
    reference: list[UploadFile] = File(...),
    prompt: str = Form(""),
    prior_scad: str = Form(""),
    prior_scene_settings: str = Form("{}"),
    case_name: str = Form("ai_freeform_case"),
    case_path: str = Form(""),
    x_llm_provider: str | None = Header(default=None),
    x_llm_model: str | None = Header(default=None),
    x_llm_reasoning: str | None = Header(default=None),
    x_llm_fast: bool = Header(default=False),
):
    """Generate SCAD from mixed files and text as an NDJSON progress stream."""
    case_dir = _case_dir(case_name, case_path)
    try:
        prior_settings_raw = json.loads(prior_scene_settings or "{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(422, "prior_scene_settings must be valid JSON") from exc
    prior_settings = _generated_scene_settings(prior_settings_raw)
    case_dir.mkdir(parents=True, exist_ok=True)
    image_paths, reference_text, reference_count = await _save_reference_files(
        case_dir, reference,
    )
    _materialize_reserved_case(case_dir)
    harness = activate_harness(
        case_dir,
        stage="geometry",
        evidence=f"{prompt}\n{reference_text}\n{prior_scad}",
    )
    system, user_msg = _reference_prompt(
        image_paths, reference_text, prompt, prior_scad, prior_settings, harness,
    )

    codex_prompt = (f"<SYSTEM_PROMPT>\n{system}\n</SYSTEM_PROMPT>\n\n"
                    f"<USER>\n{user_msg}\n</USER>\n")

    from core.llm_providers import _register_proc, _unregister_proc
    provider = get_provider(x_llm_provider)

    cancel_key = f"llm:{_sanitize(case_name)}"

    binary = getattr(provider, "_binary", None)
    if not binary:
        raise HTTPException(500, "Codex CLI not found on PATH")

    selected_model, selected_effort, selected_fast = provider.resolve_options(
        x_llm_model, x_llm_reasoning, x_llm_fast,
    )

    async def codex_event_stream():
        command = [
            binary, "exec", "--json", "--ephemeral", "--sandbox", "read-only",
            "-C", str(PROJECT_ROOT),
        ]
        if selected_model:
            command.extend(["--model", selected_model])
        if selected_effort:
            command.extend(["-c", f'model_reasoning_effort="{selected_effort}"'])
        if selected_fast:
            command.extend(["-c", 'service_tier="fast"'])
        for path in image_paths:
            command.extend(["--image", str(path.resolve())])
        command.append("-")
        proc = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, bufsize=1,
        )
        _register_proc(cancel_key, proc)
        assistant_texts: list[str] = []
        try:
            yield json.dumps({
                "kind": "start", "provider": "codex",
                "model": selected_model, "reasoning_effort": selected_effort,
                "fast_mode": selected_fast,
                "reference_files": reference_count,
                "reference_visuals": len(image_paths),
                "harness_context": harness or {},
            }) + "\n"

            def feed_prompt() -> None:
                try:
                    proc.stdin.write(codex_prompt)
                    proc.stdin.close()
                except (BrokenPipeError, OSError):
                    pass

            await asyncio.to_thread(feed_prompt)
            while True:
                line = await asyncio.to_thread(proc.stdout.readline)
                if not line:
                    break
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                event_type = event.get("type", "")
                item = event.get("item") or {}
                if event_type == "turn.started":
                    yield json.dumps({"kind": "phase", "phase": "thinking"}) + "\n"
                elif event_type == "item.started" and item.get("type") == "command_execution":
                    yield json.dumps({
                        "kind": "tool_use", "name": "Command",
                        "args": {"command": str(item.get("command", ""))[:120]},
                    }) + "\n"
                elif event_type == "item.completed" and item.get("type") == "agent_message":
                    text = str(item.get("text", "") or "")
                    assistant_texts.append(text)
                    if text:
                        yield json.dumps({"kind": "text", "text": text}) + "\n"
                elif event_type == "item.completed" and item.get("type") == "reasoning":
                    text = str(item.get("text", "") or "")
                    if text:
                        yield json.dumps({"kind": "thinking", "text": text[:500]}) + "\n"
                elif event_type == "turn.completed":
                    yield json.dumps({"kind": "result", "usage": event.get("usage", {})}) + "\n"
                elif event_type in ("turn.failed", "error"):
                    yield json.dumps({"kind": "error", "msg": str(event.get("error") or event)[:800]}) + "\n"
        finally:
            _unregister_proc(cancel_key, proc)

        rc = await asyncio.to_thread(proc.wait)
        if rc is not None and (rc < 0 or rc in (130, 137, 143)):
            yield json.dumps({"kind": "error", "msg": "cancelled", "returncode": rc}) + "\n"
            return
        if rc != 0:
            stderr_tail = await asyncio.to_thread(proc.stderr.read) if proc.stderr else ""
            yield json.dumps({
                "kind": "error", "msg": f"Codex exit {rc}",
                "stderr_tail": stderr_tail[-800:],
            }) + "\n"
            return

        combined = "".join(assistant_texts).strip()
        obj = _extract_json_object(combined)
        if obj:
            scad_code = str(obj.get("scad_code", "") or "").strip()
            narration = str(obj.get("narration", "") or "").strip()
            scene_settings, scene_rejections = _explicit_generated_scene_settings(
                obj.get("scene_settings"),
                prior_settings,
            )
        elif any(token in combined for token in ("cube(", "sphere(", "cylinder(", "union(", "module ")):
            scad_code = combined
            narration = "(Codex returned bare SCAD; rendering as-is)"
            scene_settings = prior_settings
            scene_rejections = []
        else:
            scad_code = ""
            narration = combined[:1000]
            scene_settings = prior_settings
            scene_rejections = []
        if scene_rejections:
            detail = scene_validation_detail(scene_rejections)
            yield json.dumps({"kind": "error", "msg": detail["msg"], "detail": detail}) + "\n"
            return
        narration = _scene_settings_narration(
            narration,
            scene_settings,
            scene_rejections,
        )
        if scad_code and _scad_authoring_issues(scad_code):
            yield json.dumps({
                "kind": "phase",
                "phase": "parameterizing repeated geometry",
            }) + "\n"
            try:
                scad_code, note, _ = await asyncio.to_thread(
                    _parameterize_scad_code,
                    scad_code,
                    provider,
                    model=selected_model,
                    reasoning_effort=selected_effort,
                    fast_mode=selected_fast,
                    image_paths=[str(path) for path in image_paths],
                    cancel_key=cancel_key,
                )
            except Exception as exc:
                yield json.dumps({
                    "kind": "error",
                    "msg": f"OpenSCAD parameterization failed: {exc}",
                }) + "\n"
                return
            if note:
                narration = f"{narration}\n{note}".strip()
        scad_code, removed_non_mesh = _strip_non_mesh_modules(scad_code)
        if removed_non_mesh:
            narration = (
                f"{narration}\nMoved non-mesh devices out of OpenSCAD: "
                f"{', '.join(removed_non_mesh)}."
            ).strip()
        yield json.dumps({
            "kind": "done", "provider": "codex",
            "scad_code": scad_code, "narration": narration,
            "scene_settings": scene_settings.model_dump(),
            "scene_rejections": scene_rejections,
            "reference_files": reference_count,
            "reference_visuals": len(image_paths),
            "harness_context": harness or {},
        }) + "\n"

    return StreamingResponse(codex_event_stream(), media_type="application/x-ndjson")

# ---------------------------------------------------------------------------
# Compile — SCAD → per-module STLs → multi-surface snappy → GeometryResponse
# ---------------------------------------------------------------------------

class ScadParameter(BaseModel):
    name: str
    value: float
    step: float
    integer: bool = False


class PreviewPrimitive(BaseModel):
    kind: str
    matrix: list[float]
    size: list[float] | None = None
    radius: float | None = None
    radius_top: float | None = None
    radius_bottom: float | None = None
    height: float | None = None
    center: bool = False


class PreviewRequest(BaseModel):
    """Stage-1 request — just SCAD → STL, no meshing. Fast (~5-10 s) so
    the user can iterate on the SCAD before committing to snappy."""
    scad_code: str = Field(..., min_length=5)
    case_name: str = Field("ai_freeform_case", description="Subdirectory under data/cases/")
    case_path: str = ""
    expected_revision: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")
    pad_xy: float = Field(1.5, ge=0.1, le=20.0)
    pad_z_bottom: float = Field(0.5, ge=0.0, le=20.0)
    pad_z_top: float = Field(2.0, ge=0.1, le=30.0)
    cell_size: float = Field(0.20, ge=0.02, le=2.0)
    surf_lo: int = Field(2, ge=2, le=6)
    surf_hi: int = Field(3, ge=2, le=6)
    nproc: int = Field(16, ge=1, le=128)


class ParameterUpdateRequest(BaseModel):
    case_name: str
    case_path: str = ""
    expected_revision: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")
    values: dict[str, float]


class RemoveModuleRequest(BaseModel):
    case_name: str
    case_path: str = ""
    expected_revision: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")
    module_name: str = Field(..., pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    pad_xy: float = Field(1.5, ge=0.1, le=20.0)
    pad_z_bottom: float = Field(0.5, ge=0.0, le=20.0)
    pad_z_top: float = Field(2.0, ge=0.1, le=30.0)
    cell_size: float = Field(0.20, ge=0.02, le=2.0)
    surf_lo: int = Field(2, ge=2, le=6)
    surf_hi: int = Field(3, ge=2, le=6)
    nproc: int = Field(16, ge=1, le=128)


class ModulePreview(BaseModel):
    """One entry per SCAD module (or a single 'Freeform' fallback)."""
    name: str
    role: str
    material: str
    label: str
    well_formed: bool
    n_triangles: int
    bbox_min: list[float]
    bbox_max: list[float]
    stl_url: str = ""      # served from the case-scoped prepFOAM artifact directory
    preview_key: str = ""
    primitives: list[PreviewPrimitive] = Field(default_factory=list)


class PreviewResponse(BaseModel):
    case_path: str
    case_name: str
    scad_url: str
    modules: list[ModulePreview]
    bbox_min: list[float]
    bbox_max: list[float]
    repair_log: list[dict]      # SCAD-level repairs the LLM did on the way
    parameters: list[ScadParameter] = Field(default_factory=list)
    preview_kind: str = "stl"
    harness_context: dict = Field(default_factory=dict)
    saved_revision: str | None = None


class RemoveModuleResponse(BaseModel):
    removed_module: str
    removed_material_assignments: list[dict]
    material_assignments: list[dict]
    scad_code: str
    preview: PreviewResponse


def _preview_geometry_response(preview: PreviewResponse, req: PreviewRequest) -> GeometryResponse:
    stack = [
        preview.bbox_max[axis] - preview.bbox_min[axis]
        for axis in range(3)
    ]
    domain = [
        stack[0] + 2 * req.pad_xy,
        stack[1] + 2 * req.pad_xy,
        stack[2] + req.pad_z_bottom + req.pad_z_top,
    ]
    return GeometryResponse(
        case_path=preview.case_path,
        mesh_path="",
        nodes=0,
        tets=0,
        domain=domain,
        stack=stack,
        patches=[module.name for module in preview.modules],
        params={
            "source": "openscad",
            "scad_path": str(Path(preview.case_path) / "freeform.scad"),
            "modules": [module.model_dump() for module in preview.modules],
            "module_count": len(preview.modules),
            "geometry_parameters": [parameter.model_dump() for parameter in preview.parameters],
            "preview_bounds": {"min": preview.bbox_min, "max": preview.bbox_max},
            "mesh_pending": True,
            "pad_xy": req.pad_xy,
            "pad_z_bottom": req.pad_z_bottom,
            "pad_z_top": req.pad_z_top,
            "cell_size": req.cell_size,
            "surf_lo": req.surf_lo,
            "surf_hi": req.surf_hi,
            "nproc": req.nproc,
            "harness": preview.harness_context,
        },
        mesh_kind="snappyHexMesh",
    )


def _persist_preview_workflow(preview: PreviewResponse, req: PreviewRequest) -> None:
    case_dir = Path(preview.case_path)
    geometry = _preview_geometry_response(preview, req)
    sidecar = case_dir / ".viscfd_metadata.json"
    try:
        metadata = json.loads(sidecar.read_text()) if sidecar.exists() else {
            "schema_version": "1",
            "case_name": preview.case_name,
        }
        metadata["workflow"] = {
            **metadata.get("workflow", {}),
            "caseName": preview.case_name,
            "geometry": geometry.model_dump(),
            "labels": None,
            "labelsViewUrl": None,
            "jobId": None,
        }
        metadata["openscad"] = {
            "scad_path": str(case_dir / "freeform.scad"),
            "modules": [module.model_dump() for module in preview.modules],
        }
        sidecar.write_text(json.dumps(metadata, indent=2))
    except (OSError, json.JSONDecodeError):
        pass


_TOP_LEVEL_NUMBER_RE = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)\s*;"
)


def _scad_parameters(scad: str) -> list[ScadParameter]:
    depth = 0
    result: list[ScadParameter] = []
    for line in scad.splitlines():
        if depth == 0:
            match = _TOP_LEVEL_NUMBER_RE.match(line)
            if match and match.group(1) != "MICRO_GAP":
                raw = match.group(2)
                value = float(raw)
                integer = "." not in raw and "e" not in raw.lower()
                magnitude = abs(value)
                step = 1.0 if integer else (0.05 if magnitude >= 1 else 0.01 if magnitude >= 0.1 else 0.005)
                result.append(ScadParameter(
                    name=match.group(1), value=value, step=step, integer=integer,
                ))
        depth += line.count("{") - line.count("}")
    return result


RefinementLevel = Annotated[int, Field(ge=0, le=6)]
SurfaceRefinementLevel = Annotated[int, Field(ge=2, le=6)]
MESH_STRATEGY_DEFAULTS = {
    "draft": {
        "cell_size": 0.4, "surf_lo": 2, "surf_hi": 2,
        "min_refinement_cells": 1000, "n_cells_between_levels": 1,
        "check_mesh_mode": "basic",
    },
    "balanced": {
        "cell_size": 0.2, "surf_lo": 2, "surf_hi": 3,
        "min_refinement_cells": 1000, "n_cells_between_levels": 2,
        "check_mesh_mode": "full",
    },
    "fine": {
        "cell_size": 0.1, "surf_lo": 3, "surf_hi": 5,
        "min_refinement_cells": 100, "n_cells_between_levels": 3,
        "check_mesh_mode": "full",
    },
}


def _mesh_strategy_defaults(data):
    if not isinstance(data, dict):
        return data
    values = dict(data)
    strategy = values.get("mesh_strategy", "balanced")
    for name, value in MESH_STRATEGY_DEFAULTS.get(strategy, {}).items():
        values.setdefault(name, value)
    return values


class RefinementBox(BaseModel):
    name: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    min_corner: tuple[float, float, float]
    max_corner: tuple[float, float, float]
    level: RefinementLevel = 2

    @model_validator(mode="after")
    def ordered_corners(self):
        if any(self.min_corner[axis] >= self.max_corner[axis] for axis in range(3)):
            raise ValueError("each refinement-box min coordinate must be below max")
        return self


def _validate_mesh_controls(model):
    if model.surf_lo > model.surf_hi:
        raise ValueError("surf_lo must not exceed surf_hi")
    for name, levels in model.surface_levels.items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise ValueError(f"invalid surface name: {name!r}")
        if levels[0] > levels[1]:
            raise ValueError(f"{name}: minimum refinement level must not exceed maximum")
    box_names = [box.name for box in model.refinement_boxes]
    if len(box_names) != len(set(box_names)):
        raise ValueError("refinement-box names must be unique")
    collisions = sorted(set(box_names) & set(model.surface_levels))
    if collisions:
        raise ValueError(f"refinement-box names collide with surfaces: {collisions}")
    if model.location_in_mesh is not None and not all(
        math.isfinite(value) for value in model.location_in_mesh
    ):
        raise ValueError("location_in_mesh coordinates must be finite")
    return model


class MeshRequest(BaseModel):
    """Stage-2 request — run snappy on the already-generated STLs.

    Caller must have previously hit /openscad/preview_stl for this
    case_name so the per-module STLs are on disk."""
    case_name: str = Field(..., description="Case previously prepared by /openscad/preview_stl")
    case_path: str = ""
    expected_revision: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")
    pad_xy: float = Field(1.5, ge=0.1, le=20.0)
    pad_z_bottom: float = Field(0.5, ge=0.0, le=10.0)
    pad_z_top: float = Field(2.0, ge=0.1, le=20.0)
    cell_size: float = Field(0.20, ge=0.02, le=2.0)
    surf_lo: int = Field(2, ge=2, le=6)
    surf_hi: int = Field(3, ge=2, le=6)
    nproc: int = Field(16, ge=1, le=128)
    mesh_strategy: Literal["custom", "draft", "balanced", "fine"] = "balanced"
    min_refinement_cells: int = Field(1000, ge=0, le=1_000_000)
    n_cells_between_levels: int = Field(2, ge=1, le=10)
    check_mesh_mode: Literal["basic", "full"] = "full"
    surface_snap: bool | None = None
    surface_levels: dict[str, tuple[SurfaceRefinementLevel, SurfaceRefinementLevel]] = Field(default_factory=dict)
    refinement_boxes: list[RefinementBox] = Field(default_factory=list)
    location_in_mesh: tuple[float, float, float] | None = None
    harness_id: str | None = None
    use_harness_defaults: bool = True
    solver_profile: str | None = None
    mesh_backend: Literal["auto", "snappy", "rack_conformal"] = "auto"
    conformal_contact_tolerance: float = Field(0.005, ge=0.0, le=0.05)
    surface_film: bool = False
    surface_film_profile_id: str | None = Field(None, max_length=200)

    @model_validator(mode="before")
    @classmethod
    def strategy_defaults(cls, data):
        return _mesh_strategy_defaults(data)

    @model_validator(mode="after")
    def valid_controls(self):
        return _validate_mesh_controls(self)


class MeshJobResponse(BaseModel):
    job_id: str
    status: str
    case_path: str
    log_path: str


class MeshJobStatus(BaseModel):
    job_id: str
    status: str
    stage: str = ""
    progress: int = 0
    elapsed_seconds: float = 0
    nproc: int = 1
    error: str | None = None
    result: dict | None = None


class CompileRequest(BaseModel):
    """One-shot request — legacy shortcut that does preview + mesh in one call."""
    scad_code: str = Field(..., min_length=5)
    case_name: str = Field("ai_freeform_case", description="Subdirectory under data/cases/")
    case_path: str = ""
    pad_xy: float = Field(1.5, ge=0.1, le=20.0)
    pad_z_bottom: float = Field(0.5, ge=0.0, le=10.0)
    pad_z_top: float = Field(2.0, ge=0.1, le=20.0)
    cell_size: float = Field(0.20, ge=0.02, le=2.0)
    surf_lo: int = Field(2, ge=2, le=6)
    surf_hi: int = Field(3, ge=2, le=6)
    nproc: int = Field(16, ge=1, le=128)
    mesh_strategy: Literal["custom", "draft", "balanced", "fine"] = "balanced"
    min_refinement_cells: int = Field(1000, ge=0, le=1_000_000)
    n_cells_between_levels: int = Field(2, ge=1, le=10)
    check_mesh_mode: Literal["basic", "full"] = "full"
    surface_snap: bool | None = None
    surface_levels: dict[str, tuple[SurfaceRefinementLevel, SurfaceRefinementLevel]] = Field(default_factory=dict)
    refinement_boxes: list[RefinementBox] = Field(default_factory=list)
    location_in_mesh: tuple[float, float, float] | None = None
    harness_id: str | None = None
    use_harness_defaults: bool = True
    solver_profile: str | None = None
    mesh_backend: Literal["auto", "snappy", "rack_conformal"] = "auto"
    conformal_contact_tolerance: float = Field(0.005, ge=0.0, le=0.05)
    surface_film: bool = False
    surface_film_profile_id: str | None = Field(None, max_length=200)

    @model_validator(mode="before")
    @classmethod
    def strategy_defaults(cls, data):
        return _mesh_strategy_defaults(data)

    @model_validator(mode="after")
    def valid_controls(self):
        return _validate_mesh_controls(self)


def _render_all_modules(case_dir: Path, scad_path: Path, provider,
                        ) -> tuple[list[tuple[str, Path]], list[dict], Path]:
    """Render module STLs in parallel, falling back to full-file repair on error."""
    module_names = _parse_modules(scad_path.read_text())
    artifacts_dir = migrate_legacy_geometry_artifacts(case_dir, module_names)
    full_stl = artifacts_dir / "_freeform_full.stl"
    per_module_stls: list[tuple[str, Path]] = []
    module_logs: list[dict] = []

    if module_names:
        render_jobs = []
        for mod in module_names:
            wrapper = artifacts_dir / f"_render_{mod}.scad"
            wrapper.write_text(
                f"$fn=32;\n"
                f"use <{scad_path.resolve().as_posix()}>;\n"
                f"{mod}();\n"
            )
            mod_stl = artifacts_dir / f"{mod}.stl"
            render_jobs.append((mod, wrapper, mod_stl))
        failures = []
        with ThreadPoolExecutor(max_workers=min(4, len(render_jobs))) as pool:
            futures = {
                pool.submit(_run_openscad, wrapper, mod_stl): (mod, wrapper, mod_stl)
                for mod, wrapper, mod_stl in render_jobs
            }
            for future in as_completed(futures):
                mod, wrapper, mod_stl = futures[future]
                m_ok, m_err = future.result()
                module_logs.append({"module": mod, "ok": m_ok, "repairs": []})
                if m_ok:
                    per_module_stls.append((mod, mod_stl))
                else:
                    failures.append((mod, m_err))
        if failures:
            ok, err, repair_log = _compile_with_repair(scad_path, full_stl, provider)
            if not ok:
                raise HTTPException(500, {
                    "stage": "openscad_compile", "error_tail": err[-2000:],
                    "repair_log": repair_log, "scad_path": str(scad_path),
                })
            per_module_stls = []
            module_logs = list(repair_log)
            for mod, wrapper, mod_stl in render_jobs:
                wrapper.write_text(
                    f"$fn=32;\nuse <{scad_path.resolve().as_posix()}>;\n{mod}();\n"
                )
                m_ok, m_err, m_log = _compile_with_repair(
                    wrapper, mod_stl, provider, max_repairs=1,
                )
                module_logs.append({"module": mod, "ok": m_ok, "repairs": m_log})
                if not m_ok:
                    raise HTTPException(500, {
                        "stage": "openscad_module_render", "module": mod,
                        "error_tail": m_err[-1500:], "modules_attempted": module_logs,
                    })
                per_module_stls.append((mod, mod_stl))
        order = {name: index for index, name in enumerate(module_names)}
        per_module_stls.sort(key=lambda item: order[item[0]])
        module_logs.sort(key=lambda item: order[item["module"]])
    else:
        ok, err, repair_log = _compile_with_repair(scad_path, full_stl, provider)
        if not ok:
            raise HTTPException(500, {
                "stage": "openscad_compile", "error_tail": err[-2000:],
                "repair_log": repair_log, "scad_path": str(scad_path),
            })
        module_logs.extend(repair_log)
        per_module_stls.append(("Freeform", full_stl))
    return per_module_stls, module_logs, full_stl


def _mesh_module_stls(per_module_stls: list[tuple[str, Path]]) -> list[tuple[str, Path]]:
    return [item for item in per_module_stls if not is_display_only_module(item[0])]


def _run_snappy_and_check(case_dir: Path, per_module_stls: list[tuple[str, Path]],
                          params: dict) -> tuple[dict, dict]:
    """Write dicts, run blockMesh + snappyHexMesh + checkMesh. Returns
    (setup_summary, run_stats). Raises HTTPException on hard failure."""
    setup_cmd = [
        str(VIZ_PYTHON), str(SNAPPY_SETUP_SCRIPT),
        "--dst", str(case_dir),
        "--pad-xy",       str(params["pad_xy"]),
        "--pad-z-bottom", str(params["pad_z_bottom"]),
        "--pad-z-top",    str(params["pad_z_top"]),
        "--cell-size",    str(params["cell_size"]),
        "--surf-lo",      str(params["surf_lo"]),
        "--surf-hi",      str(params["surf_hi"]),
        "--mesh-strategy", str(params.get("mesh_strategy", "balanced")),
        "--min-refinement-cells", str(params.get("min_refinement_cells", 1000)),
        "--n-cells-between-levels", str(params.get("n_cells_between_levels", 2)),
        "--surface-snap", "on" if params.get("surface_snap", True) else "off",
        "--surface-levels-json", json.dumps(params.get("surface_levels", {})),
        "--refinement-boxes-json", json.dumps(params.get("refinement_boxes", [])),
    ]
    from core.surface_partitions import mesh_regions, audit_mesh
    try:
        partitions = mesh_regions(case_dir, per_module_stls)
    except ValueError as exc:
        raise HTTPException(409, {"stage": "surface_partition_source", "message": str(exc)}) from exc
    setup_cmd += ["--partition-regions-json", json.dumps(partitions)]
    for name, path in per_module_stls:
        setup_cmd += ["--stl", f"{name}={path}"]
    if params.get("location_in_mesh") is not None:
        setup_cmd += [
            "--location-in-mesh",
            *(str(value) for value in params["location_in_mesh"]),
        ]

    proc = subprocess.run(setup_cmd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise HTTPException(500, {
            "stage": "snappy_setup_freeform",
            "stderr": proc.stderr[-2000:],
            "stdout_tail": proc.stdout[-1000:],
        })
    setup_summary = _last_json_blob(proc.stdout) or {}
    if setup_summary.get("surface_levels"):
        params["surface_levels"] = setup_summary["surface_levels"]
    params["resolved_location_in_mesh"] = setup_summary.get("location_in_mesh")
    params["location_in_mesh_mode"] = setup_summary.get("location_in_mesh_mode")

    proc = subprocess.run(
        [sys.executable, str(SNAPPY_RUN_SCRIPT), "--case", str(case_dir),
         "--nproc", str(params.get("nproc", 16)),
         "--check-mode", str(params.get("check_mesh_mode", "full")),
         "--bashrc", str(params.get("openfoam_bashrc") or get_solver(LEGACY_FIRE_PROFILE).bashrc)],
        capture_output=True, text=True, timeout=1200,
    )
    if proc.returncode != 0:
        tail = ""
        for name in (
            "log.checkMesh",
            "log.reconstructParMesh",
            "log.snappyHexMesh",
            "log.decomposePar",
            "log.surfaceFeatureExtract",
            "log.blockMesh",
        ):
            f = case_dir / name
            if f.exists():
                tail = f"\n----- {name} -----\n" + f.read_text()[-2000:]
                break
        raise HTTPException(500, {
            "stage": "snappy_run",
            "stderr": proc.stderr[-1000:],
            "log_tail": tail,
        })
    run_stats = _last_json_blob(proc.stdout) or {}
    if partitions:
        try:
            run_stats["surface_partition_audit"] = audit_mesh(case_dir, partitions)
        except ValueError as exc:
            raise HTTPException(422, {"stage": "surface_partition_mesh_audit", "message": str(exc)}) from exc
    return setup_summary, run_stats


def _primary_patch_names(case_dir: Path) -> list[str]:
    boundary = case_dir / "constant" / "polyMesh" / "boundary"
    if not boundary.is_file():
        return []
    return re.findall(
        r"(?m)^    ([A-Za-z_][A-Za-z0-9_]*)\s*\n    \{",
        boundary.read_text(errors="replace"),
    )


def _prepare_harness_region_topology(case_dir: Path, params: dict) -> dict | None:
    topology = dict(params.get("region_topology") or {})
    if topology.get("profile") != "tutorial_native_single_solid":
        return None
    merged_patch = str(topology.get("merged_carrier_patch") or "solidFuel")
    face_zone = str(topology.get("shared_face_zone") or merged_patch)
    prefixes = tuple(
        str(value) for value in topology.get("carrier_patch_prefixes", []) if value
    )
    current_patches = _primary_patch_names(case_dir)
    source_patches = [
        name for name in current_patches
        if name != merged_patch and (not prefixes or name.startswith(prefixes))
    ]
    if merged_patch not in current_patches and not source_patches:
        raise HTTPException(422, {
            "stage": "rack_tutorial_native_topology",
            "reason": "No final snappy cardboard Patch matches the active rack harness",
            "required_prefixes": list(prefixes),
            "available_patches": current_patches,
        })

    system = case_dir / "system"
    system.mkdir(parents=True, exist_ok=True)
    create_patch = system / "createPatchDict.prepfoamRack"
    topo_set = system / "topoSetDict.prepfoamRack"
    if source_patches:
        create_patch.write_text(f"""FoamFile
{{
    version 2.0;
    format ascii;
    class dictionary;
    object createPatchDict;
}}
pointSync false;
patches
(
    {{
        name {merged_patch};
        patchInfo {{ type wall; }}
        constructFrom patches;
        patches ({' '.join(source_patches)});
    }}
);
""", encoding="utf-8")
    topo_set.write_text(f"""FoamFile
{{
    version 2.0;
    format ascii;
    class dictionary;
    object topoSetDict;
}}
actions
(
    {{
        name {face_zone};
        type faceSet;
        action new;
        source patchToFace;
        sourceInfo {{ name {merged_patch}; }}
    }}
    {{
        name {face_zone};
        type faceZoneSet;
        action new;
        source setToFaceZone;
        sourceInfo {{ faceSet {face_zone}; }}
    }}
);
""", encoding="utf-8")

    bashrc = str(params.get("openfoam_bashrc") or get_solver(LEGACY_FIRE_PROFILE).bashrc)

    def run(command: str, log_name: str) -> str:
        full = (
            f"cd {shlex.quote(str(case_dir))} && unset DESTDIR && "
            f"source {shlex.quote(bashrc)} >/dev/null 2>&1 && {command}"
        )
        proc = subprocess.run(
            ["bash", "-c", full], capture_output=True, text=True, timeout=1200,
        )
        output = (proc.stdout or "") + (proc.stderr or "")
        (case_dir / log_name).write_text(output, encoding="utf-8")
        if proc.returncode:
            raise HTTPException(500, {
                "stage": "rack_tutorial_native_topology",
                "command": command,
                "log_path": str(case_dir / log_name),
                "log_tail": output[-4000:],
            })
        return output

    if source_patches:
        run(
            "createPatch -case . -overwrite -dict system/createPatchDict.prepfoamRack",
            "log.createPatch.rackTopology",
        )
    run(
        "topoSet -case . -dict system/topoSetDict.prepfoamRack",
        "log.topoSet.rackTopology",
    )
    check_command = (
        "checkMesh -case . -allTopology -allGeometry"
        if params.get("check_mesh_mode", "full") == "full"
        else "checkMesh -case ."
    )
    check_log = run(check_command, "log.checkMesh")
    final_patches = _primary_patch_names(case_dir)
    if merged_patch not in final_patches:
        raise HTTPException(500, {
            "stage": "rack_tutorial_native_topology",
            "reason": f"Merged carrier Patch {merged_patch!r} is absent after createPatch",
            "available_patches": final_patches,
        })
    face_zone_file = case_dir / "constant" / "polyMesh" / "faceZones"
    if not face_zone_file.is_file() or not re.search(
        rf"(?m)^\s*{re.escape(face_zone)}\s*$",
        face_zone_file.read_text(errors="replace"),
    ):
        raise HTTPException(500, {
            "stage": "rack_tutorial_native_topology",
            "reason": f"Shared faceZone {face_zone!r} was not generated",
        })
    return {
        **topology,
        "source_patches": source_patches or [merged_patch],
        "merged_carrier_patch": merged_patch,
        "shared_face_zone": face_zone,
        "patches": final_patches,
        "check_mesh": _check_mesh_stats(check_log, 0),
        "solid_region_status": "pending_case_parameters",
        "missing_case_parameters": list(topology.get("required_case_parameters") or []),
    }


@router.post("/cancel_generate")
def cancel_generate(case_name: str) -> dict:
    """Terminate any active Codex subprocess that a
    previous /openscad/generate_code or /openscad/from_references_stream call
    started for this case. Idempotent — returns {killed: false} if
    nothing was running (e.g. the request already finished on its own)."""
    key = f"llm:{_sanitize(case_name)}"
    killed = cancel_active(key)
    return {"killed": killed, "case_name": case_name}


def _store_scad_source(case_dir: Path, scad_code: str) -> bool:
    from core.case_configuration import block_draft_execution
    block_draft_execution(case_dir)
    scad_path = case_dir / "freeform.scad"
    previous = scad_path.read_text() if scad_path.exists() else ""
    changed = _normalized_scad(previous) != _normalized_scad(scad_code)
    if changed:
        active = next(
            (
                record for record in jobs.all_jobs()
                if record.status == "running" and Path(record.case_path) == case_dir
            ),
            None,
        )
        if active is not None:
            raise HTTPException(409, {
                "stage": "case_job_active",
                "job_id": active.id,
                "msg": "Stop the active case job before changing its geometry.",
            })
        for path in (
            case_dir / "constant" / "polyMesh",
            case_dir / "constant" / "triSurface",
            case_dir / "VTK",
            case_dir / "meshVTK",
            case_dir / "postProcessing",
        ):
            if path.is_dir():
                shutil.rmtree(path)
            elif path.exists():
                path.unlink()
        for region_mesh in (case_dir / "constant").glob("*Region/polyMesh"):
            if region_mesh.is_dir():
                shutil.rmtree(region_mesh)
        for child in case_dir.iterdir():
            numeric_time = False
            try:
                numeric_time = child.is_dir() and float(child.name) != 0.0
            except ValueError:
                pass
            if child.is_dir() and (numeric_time or child.name.startswith("processor")):
                shutil.rmtree(child)
        for pattern in (
            "*.stl",
            "*.csg",
            "_module_*.scad",
            "_preview_*.scad",
            "_render_*.scad",
        ):
            for path in case_dir.glob(pattern):
                if path.is_dir():
                    shutil.rmtree(path)
                elif path.exists():
                    path.unlink()
        shutil.rmtree(geometry_artifacts_dir(case_dir), ignore_errors=True)
        for path in (case_dir / MESH_KIND_MARKER, case_dir / "mesh.msh"):
            if path.exists():
                path.unlink()
        sidecar = case_dir / ".viscfd_metadata.json"
        try:
            metadata = json.loads(sidecar.read_text())
            workflow = metadata.setdefault("workflow", {})
            geometry = workflow.setdefault("geometry", {})
            geometry.update({"mesh_path": "", "nodes": 0, "tets": 0})
            geometry.setdefault("params", {})["mesh_pending"] = True
            workflow.update({"labels": None, "labelsViewUrl": None, "jobId": None})
            sidecar.write_text(json.dumps(metadata, indent=2))
        except (OSError, json.JSONDecodeError):
            pass
    scad_path.write_text(scad_code)
    _materialize_reserved_case(case_dir)
    return changed


def _render_quick_module(case_dir: Path, scad_path: Path, name: str) -> dict:
    artifacts_dir = geometry_artifacts_dir(case_dir, create=True)
    wrapper = artifacts_dir / f"_preview_{name}.scad"
    wrapper.write_text(
        f"$fn=24;\nuse <{scad_path.resolve().as_posix()}>;\n{name}();\n"
    )
    csg_path = artifacts_dir / f"{name}.preview.csg"
    proc = subprocess.run(
        [str(OPENSCAD_BIN), "-o", str(csg_path), str(wrapper)],
        capture_output=True, text=True, timeout=30,
    )
    if proc.returncode != 0 or not csg_path.exists():
        raise RuntimeError((proc.stderr or proc.stdout or "OpenSCAD CSG export failed")[-1500:])
    primitives, bbox_min, bbox_max = parse_csg_primitives(csg_path.read_text())
    meta = _module_meta(name)
    meta.update({
        "n_triangles": 0,
        "bbox_min": bbox_min,
        "bbox_max": bbox_max,
        "stl_url": "",
        "preview_key": hashlib.sha1(csg_path.read_bytes()).hexdigest()[:16],
        "primitives": primitives,
    })
    return meta


@router.post("/preview_csg", response_model=PreviewResponse)
def preview_csg(req: PreviewRequest) -> PreviewResponse:
    """Sub-second OpenCSG-style primitive preview for interactive editing."""
    unsupported = re.search(
        r"\b(difference|intersection|hull|minkowski|polyhedron)\s*\(", req.scad_code,
    )
    if unsupported:
        raise HTTPException(422, {
            "stage": "quick_preview_unsupported",
            "msg": f"{unsupported.group(1)} requires an exact STL preview",
        })
    case_dir = _case_dir(req.case_name, req.case_path)
    _check_input_revision(case_dir, req.expected_revision)
    case_dir.mkdir(parents=True, exist_ok=True)
    scad_path = case_dir / "freeform.scad"
    _store_scad_source(case_dir, req.scad_code)
    module_names = _parse_modules(req.scad_code)
    if not module_names:
        raise HTTPException(422, {
            "stage": "quick_preview_unsupported",
            "msg": "Quick preview requires named top-level modules",
        })
    modules: list[dict] = []
    try:
        with ThreadPoolExecutor(max_workers=min(6, len(module_names))) as pool:
            futures = {
                pool.submit(_render_quick_module, case_dir, scad_path, name): name
                for name in module_names
            }
            by_name = {}
            for future in as_completed(futures):
                module = future.result()
                by_name[module["name"]] = module
        modules = [by_name[name] for name in module_names]
    except (OSError, subprocess.TimeoutExpired, RuntimeError, ValueError) as exc:
        raise HTTPException(500, {
            "stage": "quick_preview", "msg": str(exc),
        }) from exc
    bbox_min = [min(module["bbox_min"][axis] for module in modules) for axis in range(3)]
    bbox_max = [max(module["bbox_max"][axis] for module in modules) for axis in range(3)]
    from core.case_access import revision
    return PreviewResponse(
        case_path=str(case_dir), case_name=case_dir.name,
        scad_url=_case_asset_url(case_dir, scad_path.name),
        modules=[ModulePreview(**module) for module in modules],
        bbox_min=bbox_min, bbox_max=bbox_max, repair_log=[],
        parameters=_scad_parameters(req.scad_code), preview_kind="csg",
        harness_context=load_selection(case_dir) or {},
        saved_revision=revision(case_dir),
    )


@router.post("/preview_stl", response_model=PreviewResponse)
def preview_stl(req: PreviewRequest,
                x_llm_provider: str | None = Header(default=None)) -> PreviewResponse:
    """SCAD → per-module STLs. No meshing. ~5-10 s for typical prompts.

    This is the stage the AI Freeform UI stops at so the user can rotate
    the STL in three.js and either accept it (→ /openscad/mesh) or edit
    the SCAD and re-preview. Keeping snappy OFF the critical path here
    lets the user iterate cheaply."""
    if not OPENSCAD_BIN.exists():
        raise HTTPException(500, {
            "stage": "openscad_missing",
            "msg": f"OpenSCAD binary not found at {OPENSCAD_BIN}. "
                   f"See tools/README.md for the one-line download.",
        })

    case_dir = _case_dir(req.case_name, req.case_path)
    _check_input_revision(case_dir, req.expected_revision)
    case_dir.mkdir(parents=True, exist_ok=True)
    scad_path = case_dir / "freeform.scad"
    _store_scad_source(case_dir, req.scad_code)

    provider = get_provider(x_llm_provider)
    per_module_stls, module_logs, _full_stl = _render_all_modules(case_dir, scad_path, provider)

    modules_out: list[ModulePreview] = []
    bbox_lo = [float("inf")] * 3
    bbox_hi = [float("-inf")] * 3
    for name, stl in per_module_stls:
        lo, hi, n_tri = _stl_summary(stl)
        for i in range(3):
            if lo[i] < bbox_lo[i]: bbox_lo[i] = lo[i]
            if hi[i] > bbox_hi[i]: bbox_hi[i] = hi[i]
        meta = _preview_module(case_dir, name, stl)
        modules_out.append(ModulePreview(**meta))

    if not (bbox_lo[0] < float("inf")):
        bbox_lo = [0, 0, 0]
        bbox_hi = [0, 0, 0]

    preview = PreviewResponse(
        case_path=str(case_dir),
        case_name=case_dir.name,
        scad_url=_case_asset_url(case_dir, scad_path.name),
        modules=modules_out,
        bbox_min=bbox_lo,
        bbox_max=bbox_hi,
        repair_log=module_logs,
        parameters=_scad_parameters(scad_path.read_text()),
        preview_kind="stl",
        harness_context=load_selection(case_dir) or {},
    )
    _persist_preview_workflow(preview, req)
    from core.case_access import revision
    preview.saved_revision = revision(case_dir)
    return preview


@router.post("/remove_module", response_model=RemoveModuleResponse)
def remove_module(
    req: RemoveModuleRequest,
    x_llm_provider: str | None = Header(default=None),
) -> RemoveModuleResponse:
    case_dir = _case_dir(req.case_name, req.case_path)
    _check_input_revision(case_dir, req.expected_revision)
    scad_path = case_dir / "freeform.scad"
    if not scad_path.is_file():
        raise HTTPException(404, f"freeform.scad not found for {req.case_name!r}")
    try:
        updated_code = _remove_scad_module(scad_path.read_text(), req.module_name)
    except ValueError as exc:
        raise HTTPException(422, {
            "stage": "remove_openscad_module",
            "msg": str(exc),
            "available_modules": _parse_modules(scad_path.read_text()),
        }) from exc
    preview = preview_stl(
        PreviewRequest(
            scad_code=updated_code,
            case_name=case_dir.name,
            case_path=str(case_dir),
            expected_revision=req.expected_revision,
            pad_xy=req.pad_xy,
            pad_z_bottom=req.pad_z_bottom,
            pad_z_top=req.pad_z_top,
            cell_size=req.cell_size,
            surf_lo=req.surf_lo,
            surf_hi=req.surf_hi,
            nproc=req.nproc,
        ),
        x_llm_provider=x_llm_provider,
    )
    removed_assignments, kept_assignments = remove_material_targets(
        case_dir,
        {req.module_name},
    )
    from core.case_access import revision
    preview.saved_revision = revision(case_dir)
    return RemoveModuleResponse(
        removed_module=req.module_name,
        removed_material_assignments=removed_assignments,
        material_assignments=kept_assignments,
        scad_code=updated_code,
        preview=preview,
    )


@router.post("/parameters", response_model=PreviewResponse)
def update_parameters(req: ParameterUpdateRequest) -> PreviewResponse:
    case_dir = _case_dir(req.case_name, req.case_path)
    _check_input_revision(case_dir, req.expected_revision)
    scad_path = case_dir / "freeform.scad"
    if not scad_path.exists():
        raise HTTPException(404, f"freeform.scad not found for {req.case_name!r}")
    code = scad_path.read_text()
    available = {parameter.name: parameter for parameter in _scad_parameters(code)}
    unknown = sorted(set(req.values) - set(available))
    if unknown:
        raise HTTPException(422, {"stage": "unknown_scad_parameters", "names": unknown})
    for name, raw_value in req.values.items():
        value = float(raw_value)
        if not math.isfinite(value):
            raise HTTPException(422, f"{name} must be finite")
        if available[name].integer and not value.is_integer():
            raise HTTPException(422, f"{name} must be an integer")
        rendered = str(int(value)) if available[name].integer else f"{value:g}"
        escaped = re.escape(name)
        assignment = re.compile(
            rf"(^\s*{escaped}\s*=\s*)"
            r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?(\s*;)",
            re.MULTILINE,
        )
        code, count = assignment.subn(rf"\g<1>{rendered}\g<2>", code, count=1)
        if count != 1:
            raise HTTPException(422, f"could not update {name}")

    preview = preview_csg(PreviewRequest(scad_code=code, case_name=case_dir.name,
                                         case_path=str(case_dir), expected_revision=req.expected_revision))
    sidecar = case_dir / ".viscfd_metadata.json"
    try:
        metadata = json.loads(sidecar.read_text()) if sidecar.exists() else {
            "schema_version": "1",
            "case_name": case_dir.name,
            "workflow": {"caseName": case_dir.name, "geometry": {}},
        }
        workflow = metadata.setdefault("workflow", {})
        geometry = workflow.setdefault("geometry", {})
        params = geometry.setdefault("params", {})
        stack = [
            preview.bbox_max[axis] - preview.bbox_min[axis]
            for axis in range(3)
        ]
        pad_xy = float(params.get("pad_xy", 1.5))
        pad_z_bottom = float(params.get("pad_z_bottom", 0.5))
        pad_z_top = float(params.get("pad_z_top", 2.0))
        geometry.update({
            "case_path": str(case_dir),
            "mesh_path": "",
            "nodes": 0,
            "tets": 0,
            "domain": [
                stack[0] + 2 * pad_xy,
                stack[1] + 2 * pad_xy,
                stack[2] + pad_z_bottom + pad_z_top,
            ],
            "stack": stack,
            "patches": [module.name for module in preview.modules],
            "mesh_kind": "snappyHexMesh",
        })
        params.update({
            "source": "openscad",
            "scad_path": str(scad_path),
            "modules": [module.model_dump() for module in preview.modules],
            "module_count": len(preview.modules),
            "geometry_parameters": [parameter.model_dump() for parameter in preview.parameters],
            "preview_bounds": {"min": preview.bbox_min, "max": preview.bbox_max},
            "mesh_pending": True,
        })
        workflow["caseName"] = case_dir.name
        workflow["labels"] = None
        workflow["labelsViewUrl"] = None
        workflow["jobId"] = None
        sidecar.write_text(json.dumps(metadata, indent=2))
    except (OSError, json.JSONDecodeError):
        pass
    from core.case_access import revision
    preview.saved_revision = revision(case_dir)
    return preview


@router.post("/mesh", response_model=GeometryResponse)
def mesh_from_preview(req: MeshRequest,
                      x_llm_provider: str | None = Header(default=None)) -> GeometryResponse:
    """Take the STLs already on disk from /openscad/preview_stl and run
    the snappy pipeline (block + snappy + checkMesh) + quality gate.

    Requires the case_name to have previously been through preview_stl —
    we check for constant/triSurface/*.stl and fail early if missing."""
    case_dir = _case_dir(req.case_name, req.case_path)
    _check_input_revision(case_dir, req.expected_revision)
    from core.case_configuration import block_draft_execution
    block_draft_execution(case_dir)
    if not case_dir.exists():
        raise HTTPException(404, f"case {req.case_name!r} not found — call /openscad/preview_stl first")

    source_kind = geometry_source(case_dir)
    provider = None if source_kind in {"freecad", "hybrid_imported_cad_openscad"} else get_provider(x_llm_provider)
    module_logs: list[dict] = []
    # Discover the STLs the preview stage left behind. We look at the
    # SCAD's top-level modules if any (name = module name); if none,
    # fall back to a single Freeform.stl.
    scad_path = case_dir / "freeform.scad"
    per_module_stls: list[tuple[str, Path]] = []
    if source_kind == "freecad":
        try:
            per_module_stls = freecad_surface_files(case_dir)
        except ValueError as exc:
            raise HTTPException(422, {"stage": "freecad_artifacts", "message": str(exc)}) from exc
    elif source_kind == "hybrid_imported_cad_openscad":
        from core.surface_partitions import inside
        saved = json.loads((case_dir / ".viscfd_metadata.json").read_text())
        per_module_stls = [(m["name"], inside(case_dir, m["stl_path"]))
                          for m in saved["workflow"]["geometry"]["params"]["modules"]
                          if m.get("enabled", True) and not m.get("display_only")]
    elif scad_path.exists():
        module_names = _parse_modules(scad_path.read_text())
        artifacts_dir = migrate_legacy_geometry_artifacts(case_dir, module_names)
        for mod in module_names:
            stl = artifacts_dir / f"{mod}.stl"
            if stl.exists():
                per_module_stls.append((mod, stl))
        stale = len(per_module_stls) != len(module_names) or any(
            scad_path.stat().st_mtime_ns > stl.stat().st_mtime_ns
            for _, stl in per_module_stls
        )
        if stale:
            per_module_stls, module_logs, _ = _render_all_modules(case_dir, scad_path, provider)
    if not per_module_stls:
        fallback = geometry_artifacts_dir(case_dir) / "_freeform_full.stl"
        if fallback.exists():
            per_module_stls.append(("Freeform", fallback))
    if not per_module_stls:
        raise HTTPException(400, {
            "stage": "mesh_no_stls",
            "msg": f"no STLs found in {case_dir} — did /openscad/preview_stl succeed?",
        })

    display_module_stls = list(per_module_stls)
    per_module_stls = _mesh_module_stls(display_module_stls)
    if not per_module_stls:
        raise HTTPException(422, {
            "stage": "mesh_no_physical_modules",
            "msg": "The geometry contains only Visual_* display modules; add at least one Solid_* or Fuel_* module.",
        })
    module_meta = [_preview_module(case_dir, name, path) for name, path in display_module_stls]
    current_params = {
        "cell_size":    req.cell_size,
        "surf_lo":      req.surf_lo,
        "surf_hi":      req.surf_hi,
        "mesh_strategy": req.mesh_strategy,
        "min_refinement_cells": req.min_refinement_cells,
        "n_cells_between_levels": req.n_cells_between_levels,
        "check_mesh_mode": req.check_mesh_mode,
        "surface_snap": req.surface_snap,
        "pad_xy":       req.pad_xy,
        "pad_z_bottom": req.pad_z_bottom,
        "pad_z_top":    req.pad_z_top,
        "nproc":        req.nproc,
        "surface_levels": {name: list(levels) for name, levels in req.surface_levels.items()},
        "refinement_boxes": [box.model_dump() for box in req.refinement_boxes],
        "location_in_mesh": list(req.location_in_mesh) if req.location_in_mesh is not None else None,
        "mesh_backend": req.mesh_backend,
        "conformal_contact_tolerance": req.conformal_contact_tolerance,
        "surface_film": req.surface_film,
        "surface_film_profile_id": req.surface_film_profile_id,
    }
    current_params, harness = apply_mesh_harness(
        case_dir,
        current_params,
        module_meta,
        explicit_id=req.harness_id,
        use_defaults=req.use_harness_defaults,
    )
    profile_key = req.solver_profile or (harness or {}).get("solver_profile") or LEGACY_FIRE_PROFILE
    profile = get_solver(profile_key)
    if profile is None or not profile.available():
        raise HTTPException(422, f"OpenFOAM mesh runtime is unavailable for solver profile {profile_key}")
    current_params["solver_profile"] = profile.key
    current_params["openfoam_bashrc"] = profile.bashrc
    if source_kind == "freecad":
        if current_params.get("mesh_backend") == "rack_conformal":
            raise HTTPException(422, {
                "stage": "freecad_mesh_backend",
                "message": "Experimental FreeCAD geometry currently supports snappyHexMesh only",
            })
        current_params["mesh_backend"] = "snappy"
    from contextlib import nullcontext
    from core.surface_partitions import mesh_regions, locked
    try:
        partitions = mesh_regions(case_dir, per_module_stls)
    except ValueError as exc:
        raise HTTPException(409, {"stage": "surface_partition_source", "message": str(exc)}) from exc
    with locked(case_dir) if partitions else nullcontext():
        return _finalize_mesh(
            case_dir, scad_path, per_module_stls, module_logs, current_params, provider,
            case_name=req.case_name, display_module_stls=display_module_stls, source_kind=source_kind,
        )


def _append_mesh_job_log(path: Path, message: str) -> None:
    with path.open("a") as handle:
        handle.write(f"{message.rstrip()}\n")


def _persist_mesh_surface_film(
    case_dir: Path,
    result: GeometryResponse,
    enabled: bool,
) -> None:
    sidecar = case_dir / ".viscfd_metadata.json"
    try:
        metadata = json.loads(sidecar.read_text()) if sidecar.is_file() else {}
    except json.JSONDecodeError:
        metadata = {}
    workflow = metadata.setdefault("workflow", {})
    workflow["geometry"] = result.model_dump()
    suppression = workflow.setdefault("suppression", {})
    suppression["surface_film"] = enabled
    sidecar.write_text(json.dumps(metadata, indent=2), encoding="utf-8")


def _finish_mesh_surface_film(
    case_dir: Path,
    result: GeometryResponse,
    req: MeshRequest,
    log_path: Path,
    job_id: str,
) -> dict | None:
    from api.solver import _cleanup_managed_surface_film, _prepare_surface_film_region

    if not req.surface_film:
        if (case_dir / ".prepfoam_surface_film.json").is_file():
            _cleanup_managed_surface_film(case_dir)
        return None
    plan = surface_film_plan(case_dir, result.patches)
    if not plan:
        raise HTTPException(409, {
            "stage": "surface_film_plan",
            "reason": "The active mesh harness has no surface-film profile",
        })
    if req.surface_film_profile_id and req.surface_film_profile_id != plan.get("profile_id"):
        raise HTTPException(409, {
            "stage": "surface_film_plan",
            "reason": "The requested surface-film profile is not active for this Case",
        })
    if not plan["patches"]:
        raise HTTPException(422, {
            "stage": "surface_film_plan",
            "reason": "No current carrier-mesh Patch matches the film receiver policy",
        })
    jobs.update_extra(job_id, stage="surface_film")
    _append_mesh_job_log(
        log_path,
        f"[prepFoam] Surface film · {plan['label']} · {', '.join(plan['patches'])}",
    )
    (case_dir / "log.surfaceFilmSetup").write_text(
        "[stage] surface film integrated with carrier mesh job\n",
        encoding="utf-8",
    )
    film = _prepare_surface_film_region(
        case_dir,
        plan["patches"],
        float(plan["thickness"]),
        meshing_strategy=str(plan["meshing_strategy"]),
        setup_profile=plan.get("profile_id"),
        profile_plan=plan,
    )
    coverage = float((film.get("meshing_harness") or {}).get("coverage_fraction") or 0)
    _append_mesh_job_log(
        log_path,
        f"[prepFoam] Surface film complete · {int(film.get('film_cells') or 0):,} cells "
        f"· {100 * coverage:.1f}% coverage",
    )
    return film


def _mesh_job_pipeline(job_id: str, req: MeshRequest, provider_name: str | None) -> None:
    rec = jobs.get(job_id)
    if rec is None:
        return
    log_path = Path(rec.log_path)
    workspace_token = None
    case_dir = Path(rec.case_path).resolve()
    if not case_dir.is_relative_to(CASES_ROOT):
        workspace_token = activate_workspace_case_root(str(case_dir), "127.0.0.1")
    try:
        if rec.extra.get('input_hashes') != _mesh_input_hashes(case_dir):
            raise HTTPException(409, {'stage': 'mesh_input_conflict',
                                      'msg': 'Case inputs changed after the mesh job was queued; review before retrying.'})
        jobs.update_extra(job_id, stage="preparing")
        backend = str(rec.extra.get("mesh_backend", req.mesh_backend))
        execution = "serial conformal blockMesh" if backend == "rack_conformal" else f"{req.nproc} MPI ranks"
        _append_mesh_job_log(
            log_path,
            f"[prepFoam] Preparing {req.mesh_strategy} mesh · {execution} "
            f"· {req.check_mesh_mode} checkMesh",
        )
        result = mesh_from_preview(req.model_copy(update={'expected_revision': None}), provider_name)
        film_result = _finish_mesh_surface_film(case_dir, result, req, log_path, job_id)
        if film_result:
            result.params["surface_film"] = film_result
            result.params["surface_film_revision"] = time()
            _persist_mesh_surface_film(case_dir, result, True)
        else:
            _persist_mesh_surface_film(case_dir, result, False)
        jobs.update_extra(job_id, stage="done", result=result.model_dump())
        _append_mesh_job_log(
            log_path,
            f"[prepFoam] Mesh complete · {result.tets:,} cells "
            f"· {len(result.patches)} patches "
            f"· {result.params.get('mesh_quality', {}).get('stage_timings', {}).get('total', 0):.1f}s",
        )
        jobs.finish(job_id, 0)
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, str) else json.dumps(exc.detail)
        jobs.update_extra(job_id, stage="failed")
        _append_mesh_job_log(log_path, f"[prepFoam] Mesh failed · {detail}")
        jobs.finish(job_id, 1, error=detail)
    except Exception as exc:
        detail = f"{type(exc).__name__}: {exc}"
        jobs.update_extra(job_id, stage="failed")
        _append_mesh_job_log(log_path, f"[prepFoam] Mesh failed · {detail}")
        jobs.finish(job_id, 1, error=detail)
    finally:
        if workspace_token is not None:
            reset_workspace_case_root(workspace_token)


def _mesh_job_stage(rec) -> tuple[str, int]:
    if rec.status == "done":
        return "done", 100
    if rec.status == "failed":
        return "failed", 100
    case = Path(rec.case_path)
    stages = [
        ("surface film · checkMesh", "log.checkMesh.filmRegion", 98),
        ("surface film · all-region mapping", "log.checkMesh.surfaceFilm.allRegions", 99),
        ("surface film · blockMesh", "log.blockMesh.filmRegion", 95),
        ("surface film · preparing", "log.surfaceFilmSetup", 94),
        ("rack topology · shared solidFuel faceZone", "log.topoSet.rackTopology", 94),
        ("rack topology · merge cardboard patches", "log.createPatch.rackTopology", 93),
        (f"checkMesh · {rec.extra.get('check_mesh_mode', 'full')}", "log.checkMesh", 92),
        ("reconstructParMesh", "log.reconstructParMesh", 84),
        ("snappyHexMesh", "log.snappyHexMesh", 42),
        ("decomposePar", "log.decomposePar", 25),
        ("blockMesh", "log.blockMesh", 12),
    ]
    for stage, filename, progress in stages:
        path = case / filename
        try:
            if path.stat().st_mtime >= rec.started_at - 0.5:
                if stage == "snappyHexMesh":
                    text = path.read_text(errors="replace")[-20_000:]
                    if "Layer mesh" in text or "Adding layers" in text:
                        return "snappyHexMesh · layers", 76
                    elif "Snapping to features" in text or "Snapping iteration" in text:
                        iteration = re.findall(r"Snapping iteration\s+(\d+)", text)
                        return (
                            f"snappyHexMesh · snapping {iteration[-1]}" if iteration
                            else "snappyHexMesh · snapping",
                            min(75, 62 + (int(iteration[-1]) if iteration else 0)),
                        )
                    elif "Castellated mesh" in text:
                        return "snappyHexMesh · castellated mesh complete", 60
                    refinement = re.findall(
                        r"(?:Shell|Surface|Feature) refinement iteration\s+(\d+)",
                        text,
                    )
                    if refinement:
                        iteration = int(refinement[-1])
                        cell_matches = re.findall(
                            r"After (?:refinement|balancing).*?cells:(\d+)",
                            text,
                        )
                        cell_note = (
                            f" · {int(cell_matches[-1]) / 1_000_000:.2f}M cells"
                            if cell_matches else ""
                        )
                        return (
                            f"snappyHexMesh · castellated refinement {iteration}{cell_note}",
                            min(59, 44 + iteration // 3),
                        )
                return stage, progress
        except OSError:
            continue
    return str(rec.extra.get("stage", "preparing")), 5


def _persist_mesh_pending(case_dir: Path) -> None:
    sidecar = case_dir / ".viscfd_metadata.json"
    try:
        metadata = json.loads(sidecar.read_text()) if sidecar.exists() else {
            "schema_version": "1",
            "case_name": case_dir.name,
            "workflow": {"caseName": case_dir.name, "geometry": {}},
        }
        workflow = metadata.setdefault("workflow", {})
        geometry = workflow.setdefault("geometry", {})
        geometry["mesh_path"] = ""
        geometry["nodes"] = 0
        geometry["tets"] = 0
        geometry.setdefault("params", {})["mesh_pending"] = True
        workflow["labels"] = None
        workflow["labelsViewUrl"] = None
        workflow["jobId"] = None
        sidecar.write_text(json.dumps(metadata, indent=2))
    except (OSError, json.JSONDecodeError):
        pass


def _tail_text(path: Path, limit: int) -> str:
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return ""
    return text[-limit:]


@router.post("/mesh/start", response_model=MeshJobResponse)
def start_mesh_job(
    req: MeshRequest,
    x_llm_provider: str | None = Header(default=None),
) -> MeshJobResponse:
    case_dir = _case_dir(req.case_name, req.case_path)
    _check_input_revision(case_dir, req.expected_revision)
    from core.case_configuration import block_draft_execution
    block_draft_execution(case_dir)
    req = req.model_copy(update={"case_path": str(case_dir)})
    source_kind = geometry_source(case_dir)
    if source_kind == "freecad":
        try:
            freecad_surface_files(case_dir)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
    elif source_kind == "hybrid_imported_cad_openscad":
        metadata = json.loads((case_dir / ".viscfd_metadata.json").read_text())
        physical = [m for m in metadata["workflow"]["geometry"]["params"]["modules"]
                    if m.get("enabled", True) and not m.get("display_only")]
        if not physical:
            raise HTTPException(422, "No physical imported surfaces")
        for module in physical:
            path = case_dir / module["stl_path"]
            if not path.resolve().is_relative_to(case_dir.resolve()) or not path.is_file():
                raise HTTPException(422, "Imported surface path is missing or outside the Case")
    elif not (case_dir / "freeform.scad").is_file():
        raise HTTPException(404, f"freeform.scad not found for {req.case_name!r}")
    active = next(
        (
            record for record in jobs.all_jobs()
            if record.status == "running"
            and record.extra.get("kind") == "mesh"
            and Path(record.case_path) == case_dir
        ),
        None,
    )
    if active is not None:
        raise HTTPException(409, {
            "stage": "mesh_already_running",
            "job_id": active.id,
            "msg": f"a mesh job is already running for {req.case_name!r}",
        })
    input_hashes = _mesh_input_hashes(case_dir)
    log_path = case_dir / "log.prepfoamMesh"
    harness = compile_harness_stage(
        req.harness_id or (load_selection(case_dir) or {}).get("harness_id"),
        "mesh",
        case=case_dir,
    )
    log_path.write_text("")
    mesh_defaults = (harness or {}).get("mesh_defaults", {})
    effective_backend = req.mesh_backend
    if req.use_harness_defaults and mesh_defaults.get("mesh_backend_policy") == "required":
        effective_backend = str(mesh_defaults.get("mesh_backend", "snappy"))
    elif effective_backend == "auto":
        effective_backend = str((harness or {}).get("mesh_defaults", {}).get("mesh_backend", "snappy"))
    effective_nproc = 1 if effective_backend == "rack_conformal" else req.nproc
    rec = jobs.new(
        case_path=str(case_dir),
        log_path=str(log_path),
        kind="mesh",
        stage="queued",
        nproc=effective_nproc,
        mesh_strategy=req.mesh_strategy,
        check_mesh_mode=req.check_mesh_mode,
        mesh_backend=effective_backend,
        surface_film=req.surface_film,
        input_hashes=input_hashes,
    )
    _persist_mesh_pending(case_dir)
    threading.Thread(
        target=_mesh_job_pipeline,
        args=(rec.id, req, x_llm_provider),
        daemon=True,
    ).start()
    return MeshJobResponse(
        job_id=rec.id,
        status=rec.status,
        case_path=rec.case_path,
        log_path=rec.log_path,
    )


@router.get("/mesh/status/{job_id}", response_model=MeshJobStatus)
def mesh_job_status(job_id: str) -> MeshJobStatus:
    rec = jobs.get(job_id)
    if rec is None or rec.extra.get("kind") != "mesh":
        return MeshJobStatus(job_id=job_id, status="not_found")
    stage, progress = _mesh_job_stage(rec)
    result = rec.extra.get("result")
    if rec.status == "done" and result is None:
        sidecar = Path(rec.case_path) / ".viscfd_metadata.json"
        try:
            metadata = json.loads(sidecar.read_text())
            geometry = (metadata.get("workflow") or {}).get("geometry")
            mesh_path = Path(str((geometry or {}).get("mesh_path") or ""))
            if geometry and mesh_path.is_dir() and (mesh_path / "points").is_file():
                result = geometry
                jobs.update_extra(job_id, result=result, stage="done")
        except (OSError, json.JSONDecodeError, TypeError):
            pass
    return MeshJobStatus(
        job_id=rec.id,
        status=rec.status,
        stage=stage,
        progress=progress,
        elapsed_seconds=max(0.0, (rec.finished_at or time()) - rec.started_at),
        nproc=int(rec.extra.get("nproc", 1)),
        error=rec.error,
        result=result,
    )


@router.get("/mesh/log/{job_id}")
def mesh_job_log(job_id: str) -> dict:
    rec = jobs.get(job_id)
    if rec is None or rec.extra.get("kind") != "mesh":
        raise HTTPException(404, "mesh job not found")
    case = Path(rec.case_path)
    chunks = [_tail_text(Path(rec.log_path), 8_000)]
    for filename in (
        "log.blockMesh",
        "log.surfaceFeatureExtract",
        "log.decomposePar",
        "log.snappyHexMesh",
        "log.reconstructParMesh",
        "log.checkMesh",
        "log.surfaceFilmSetup",
        "log.blockMesh.filmRegion",
        "log.checkMesh.filmRegion",
    ):
        path = case / filename
        try:
            fresh = path.stat().st_mtime >= rec.started_at - 0.5
        except OSError:
            fresh = False
        if fresh:
            chunks.append(f"\n===== {filename} =====\n{_tail_text(path, 12_000)}")
    return {"job_id": rec.id, "status": rec.status, "log": "".join(chunks)[-50_000:]}


def _check_mesh_stats(log_text: str, returncode: int) -> dict:
    stats: dict[str, Any] = {"check_mesh_returncode": returncode}
    patterns = {
        "n_points": r"points:\s+(\d+)",
        "n_faces": r"faces:\s+(\d+)",
        "n_cells": r"cells:\s+(\d+)",
        "max_skewness": r"Max skewness\s*=\s*([\d.eE+-]+)",
        "n_concave": r"Concave cells .*?number of cells:\s*(\d+)",
        "n_severely_non_ortho": r"Number of severely non-orthogonal.*?faces:\s*(\d+)",
        "n_failed_checks": r"Failed\s+(\d+)\s+mesh checks?",
    }
    for key, pattern in patterns.items():
        match = re.search(pattern, log_text, re.DOTALL)
        if match:
            stats[key] = float(match.group(1)) if key == "max_skewness" else int(match.group(1))
    non_ortho = re.search(
        r"Mesh non-orthogonality Max:\s*([\d.eE+-]+)\s+average:\s*([\d.eE+-]+)",
        log_text,
    )
    if non_ortho:
        stats["max_non_ortho"] = float(non_ortho.group(1))
        stats["avg_non_ortho"] = float(non_ortho.group(2))
    stats.setdefault("n_concave", 0)
    stats.setdefault("n_severely_non_ortho", 0)
    stats.setdefault("n_failed_checks", 0)
    stats["zero_face_patches"] = []
    return stats


def _run_conformal_mesh(case_dir: Path, boxes: list[dict], params: dict) -> tuple[dict, dict]:
    setup_started = monotonic()
    film_profile = (
        ((load_selection(case_dir) or {}).get("device_profiles") or {}).get("surface_film")
        if params.get("surface_film")
        else None
    )
    directional_patch_prefixes = tuple(
        str(value)
        for value in (film_profile or {}).get("receiver_patch_prefixes", [])
        if value
    )
    setup_summary = write_rack_block_mesh(
        case_dir,
        boxes,
        pad_xy=float(params["pad_xy"]),
        pad_z_bottom=float(params["pad_z_bottom"]),
        pad_z_top=float(params["pad_z_top"]),
        base_cell_size=float(params["cell_size"]),
        near_cell_size=float(
            ((params.get("harness") or {}).get("mesh_defaults") or {}).get(
                "near_field_target_m", min(float(params["cell_size"]), 0.05),
            )
        ),
        contact_tolerance=float(params.get("conformal_contact_tolerance", 0.005)),
        directional_patch_prefixes=directional_patch_prefixes,
    )
    timings = {"conformalSetup": monotonic() - setup_started}
    bashrc = str(params.get("openfoam_bashrc") or get_solver(LEGACY_FIRE_PROFILE).bashrc)

    def run_stage(command: str, log_name: str) -> tuple[int, float, str]:
        started = monotonic()
        full = (
            f"cd {shlex.quote(str(case_dir))} && unset DESTDIR && "
            f"source {shlex.quote(bashrc)} >/dev/null 2>&1 && {command}"
        )
        proc = subprocess.run(
            ["bash", "-c", full],
            capture_output=True,
            text=True,
            timeout=1200,
        )
        output = (proc.stdout or "") + (proc.stderr or "")
        (case_dir / log_name).write_text(output, encoding="utf-8")
        return proc.returncode, monotonic() - started, output

    block_rc, timings["blockMesh"], block_log = run_stage("blockMesh", "log.blockMesh")
    if block_rc != 0:
        raise HTTPException(500, {
            "stage": "rack_conformal_blockMesh",
            "log_tail": block_log[-3000:],
        })
    check_command = (
        "checkMesh -allTopology -allGeometry"
        if params.get("check_mesh_mode", "full") == "full"
        else "checkMesh"
    )
    check_rc, timings["checkMesh"], check_log = run_stage(check_command, "log.checkMesh")
    run_stats = _check_mesh_stats(check_log, check_rc)
    if check_rc != 0 or not run_stats.get("n_cells"):
        raise HTTPException(500, {
            "stage": "rack_conformal_checkMesh",
            "log_tail": check_log[-3000:],
        })
    run_stats["patches"] = setup_summary["patches"]
    run_stats["check_mesh_mode"] = params.get("check_mesh_mode", "full")
    timings["total"] = sum(timings.values())
    run_stats["stage_timings"] = timings
    return setup_summary, run_stats


def _conformal_geometry(
    case_dir: Path,
    scad_path: Path,
    per_module_stls: list[tuple[str, Path]],
) -> dict:
    module_primitives: dict[str, list[dict]] = {}
    errors: list[dict] = []
    for name, _ in per_module_stls:
        try:
            module_primitives[name] = _render_quick_module(case_dir, scad_path, name)["primitives"]
        except (OSError, subprocess.TimeoutExpired, RuntimeError, ValueError) as exc:
            errors.append({"module": name, "reason": str(exc)})
    eligibility = conformal_eligibility(module_primitives)
    eligibility["unsupported"] = errors + list(eligibility["unsupported"])
    eligibility["eligible"] = eligibility["eligible"] and not errors
    return eligibility


def _finalize_conformal_mesh(
    case_dir: Path,
    scad_path: Path,
    per_module_stls: list[tuple[str, Path]],
    display_module_stls: list[tuple[str, Path]],
    module_logs: list[dict],
    current_params: dict,
    *,
    case_name: str,
    eligibility: dict,
) -> GeometryResponse:
    setup_summary, run_stats = _run_conformal_mesh(
        case_dir, eligibility["boxes"], current_params,
    )
    module_names = {name for name, _ in per_module_stls}
    mesh_metrics = _snappy_mesh_metrics(run_stats, module_names)
    severity, issues = _mesh_quality_gate(mesh_metrics)
    mesh_quality = {
        "severity": severity,
        "issues": issues,
        "metrics": mesh_metrics,
        "strict_full_check_passed": (
            current_params.get("check_mesh_mode", "full") == "full"
            and int(mesh_metrics.get("n_failed_checks", 0) or 0) == 0
            and int(mesh_metrics.get("check_mesh_returncode", 0) or 0) == 0
        ),
        "engineering_gate_passed": severity != "broken",
        "check_mode": run_stats["check_mesh_mode"],
        "stage_timings": run_stats["stage_timings"],
        "repair_log": [],
        "lint_repair_log": [],
        "thresholds": MESH_QUALITY_THRESHOLDS,
    }
    (case_dir / MESH_KIND_MARKER).write_text("blockMesh\n", encoding="utf-8")
    module_meta = [_preview_module(case_dir, name, path) for name, path in display_module_stls]
    domain_min = setup_summary["domain_min"]
    domain_max = setup_summary["domain_max"]
    geometry_min = setup_summary["geometry_min"]
    geometry_max = setup_summary["geometry_max"]
    generated_params = {
        "scad_path": str(scad_path),
        "modules": module_meta,
        "module_count": len(display_module_stls),
        "mesh_module_count": len(per_module_stls),
        "mesh_modules": [name for name, _ in per_module_stls],
        "display_only_modules": [
            name for name, _ in display_module_stls if is_display_only_module(name)
        ],
        "geometry_parameters": [
            parameter.model_dump() for parameter in _scad_parameters(scad_path.read_text())
        ],
        "module_logs": module_logs,
        "mesh_quality": mesh_quality,
        "mesh_backend": "rack_conformal",
        "conformal_mesh": setup_summary,
        "conformal_contact_tolerance": current_params.get("conformal_contact_tolerance", 0.005),
        "pad_xy": current_params["pad_xy"],
        "pad_z_bottom": current_params["pad_z_bottom"],
        "pad_z_top": current_params["pad_z_top"],
        "domain_bounds": {"min": domain_min, "max": domain_max},
        "cell_size": current_params["cell_size"],
        "surf_lo": current_params["surf_lo"],
        "surf_hi": current_params["surf_hi"],
        "nproc": 1,
        "mesh_strategy": current_params.get("mesh_strategy", "balanced"),
        "check_mesh_mode": current_params.get("check_mesh_mode", "full"),
        "surface_levels": {},
        "refinement_boxes": [],
        "location_in_mesh": None,
        "resolved_location_in_mesh": None,
        "location_in_mesh_mode": "not_required",
        "surface_snap": None,
        "solver_profile": current_params.get("solver_profile"),
        "harness": current_params.get("harness") or {},
    }
    sidecar = case_dir / ".viscfd_metadata.json"
    try:
        metadata = json.loads(sidecar.read_text()) if sidecar.exists() else {}
    except json.JSONDecodeError:
        metadata = {}
    workflow = metadata.setdefault("workflow", {})
    previous_geometry = workflow.get("geometry") if isinstance(workflow.get("geometry"), dict) else {}
    previous_params = previous_geometry.get("params") if isinstance(previous_geometry.get("params"), dict) else {}
    response = GeometryResponse(
        case_path=str(case_dir),
        mesh_path=str(case_dir / "constant" / "polyMesh"),
        nodes=int(run_stats.get("n_points", 0)),
        tets=int(run_stats.get("n_cells", 0)),
        domain=[domain_max[axis] - domain_min[axis] for axis in range(3)],
        stack=[geometry_max[axis] - geometry_min[axis] for axis in range(3)],
        patches=list(run_stats["patches"]),
        params=_merge_meshed_geometry_params(previous_params, generated_params),
        param_annotations=[],
        mesh_kind="blockMesh",
    )
    for stale in (
        case_dir / "VTK",
        case_dir / "meshVTK",
        case_dir / "postProcessing" / "meshPreview",
    ):
        if stale.exists():
            shutil.rmtree(stale)
    metadata["schema_version"] = "1"
    metadata["case_name"] = case_name
    workflow["caseName"] = case_name
    workflow["geometry"] = response.model_dump()
    workflow["labels"] = None
    workflow["labelsViewUrl"] = None
    workflow["jobId"] = None
    metadata["openscad"] = {"scad_path": str(scad_path), "modules": module_meta}
    sidecar.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    from core.native_preview_jobs import request_native_preview
    request_native_preview(case_dir)
    return response


def _finalize_mesh(case_dir: Path, scad_path: Path,
                   per_module_stls: list[tuple[str, Path]],
                   module_logs: list[dict],
                   current_params: dict, provider,
                   *, case_name: str,
                   display_module_stls: list[tuple[str, Path]] | None = None,
                   source_kind: str = "openscad") -> GeometryResponse:
    """Shared tail: snappy run + quality gate + optional repair + response.

    Called by both /openscad/compile (one-shot) and /openscad/mesh
    (after preview). Owns the mesh-repair loop, the sidecar write,
    and the GeometryResponse construction."""
    display_module_stls = list(display_module_stls or per_module_stls)
    editable_scad_source = source_kind in {"openscad", "room_capture"}
    from core.surface_partitions import mesh_regions
    try:
        partitions = mesh_regions(case_dir, per_module_stls)
    except ValueError as exc:
        raise HTTPException(409, {"stage": "surface_partition_source", "message": str(exc)}) from exc
    if partitions:
        if current_params.get("mesh_backend") == "rack_conformal":
            raise HTTPException(422, {"stage": "surface_partition_backend", "message": "Confirmed triangle regions require snappy meshing"})
        current_params["mesh_backend"] = "snappy"
        # A repair would change the source beneath already-confirmed triangle IDs.
        editable_scad_source = False
    for child in list(case_dir.iterdir()):
        numeric_time = False
        try:
            numeric_time = child.is_dir() and float(child.name) != 0.0
        except ValueError:
            pass
        if child.is_dir() and (numeric_time or child.name.startswith("processor")):
            shutil.rmtree(child)
    for stale in (
        case_dir / "VTK",
        case_dir / "meshVTK",
        case_dir / "postProcessing",
        case_dir / "constant" / "filmRegion",
    ):
        if stale.exists():
            shutil.rmtree(stale)
    for region_mesh in (case_dir / "constant").glob("*Region/polyMesh"):
        if region_mesh.is_dir():
            shutil.rmtree(region_mesh)

    requested_backend = str(current_params.get("mesh_backend") or "auto")
    rack_harness = (current_params.get("harness") or {}).get("case_type") == "rack_fire"
    if editable_scad_source and (
        requested_backend == "rack_conformal" or (requested_backend == "auto" and rack_harness)
    ):
        eligibility = _conformal_geometry(case_dir, scad_path, per_module_stls)
        if eligibility["eligible"]:
            return _finalize_conformal_mesh(
                case_dir,
                scad_path,
                per_module_stls,
                display_module_stls,
                module_logs,
                current_params,
                case_name=case_name,
                eligibility=eligibility,
            )
        if current_params.get("mesh_backend_source") != "harness":
            raise HTTPException(422, {
                "stage": "rack_conformal_eligibility",
                "reason": "Rack conformal meshing supports axis-aligned cube modules only",
                "unsupported": eligibility["unsupported"],
            })
        current_params["mesh_backend"] = "snappy"
        current_params["mesh_backend_fallback"] = {
            "reason": "physical geometry is not composed only of axis-aligned cubes",
            "unsupported": eligibility["unsupported"],
        }

    # Pre-snappy lint — coincident faces between modules will hang the
    # surface-refinement loop for tens of minutes. Catch them from the
    # per-module STL bboxes and let the LLM auto-insert MICRO_GAPs before
    # we sink compute into a doomed snappy run. Up to MAX_LINT_REPAIRS
    # attempts — one turn is often insufficient because the LLM's first
    # instinct is to wrap the call site rather than edit the module body,
    # and per-module STL rendering drops call-site translates.
    lint_repair_log: list[dict] = []
    MAX_LINT_REPAIRS = 2
    for attempt in range(1, MAX_LINT_REPAIRS + 1):
        lint_issues = _check_coincident_faces(per_module_stls)
        if not lint_issues:
            break
        issue_lines = _coincident_issue_lines(lint_issues)
        fix = None
        if editable_scad_source:
            fix = _repair_mesh_quality(
                scad_path.read_text() if scad_path.exists() else "",
                current_params,
                {"lint": "coincident_faces", "n_issues": len(lint_issues),
                 "detail": lint_issues, "attempt": attempt},
                issue_lines,
                provider,
            )
        entry = {
            "attempt": attempt,
            "kind": "coincident_faces_pre_snappy",
            "issues_before": issue_lines,
            "narration": fix.get("narration", "") if fix else "",
            "changed_scad": bool(fix and fix.get("scad_code")),
        }
        if not (fix and fix.get("scad_code") and scad_path.exists()):
            entry["issues_after"] = issue_lines
            lint_repair_log.append(entry)
            break
        scad_path.write_text(fix["scad_code"])
        display_module_stls, more_logs, _ = _render_all_modules(
            case_dir, scad_path, provider)
        per_module_stls = _mesh_module_stls(display_module_stls)
        module_logs = module_logs + more_logs
        entry["issues_after"] = _coincident_issue_lines(
            _check_coincident_faces(per_module_stls))
        lint_repair_log.append(entry)

    # Fail-fast gate — if the LLM couldn't clear coincident faces after
    # MAX_LINT_REPAIRS attempts, don't burn 15+ min on a doomed snappy
    # run. Surface the last-attempt SCAD + lint issues so the user (or
    # their next SCAD edit) can act on it.
    remaining = _check_coincident_faces(per_module_stls)
    if remaining:
        raise HTTPException(500, {
            "stage": "coincident_faces_unrepaired",
            "attempts": len(lint_repair_log),
            "final_issues": _coincident_issue_lines(remaining),
            "hint": (
                "Repair and partition the source in external CAD, then explicitly re-import it before remeshing."
                if partitions else
                "Edit the FreeCAD source or move the reported bodies before meshing."
                if source_kind == "freecad"
                else "The LLM couldn't eliminate coincident faces after "
                     f"{len(lint_repair_log)} repair attempt(s). Edit the SCAD "
                     "manually to shift the offending cubes INSIDE the module body."
            ),
            "scad_path": str(scad_path),
            "lint_repair_log": lint_repair_log,
        })

    setup_summary, run_stats = _run_snappy_and_check(case_dir, per_module_stls, current_params)
    topology_summary = _prepare_harness_region_topology(case_dir, current_params)
    if topology_summary:
        current_params["region_topology_status"] = topology_summary
        run_stats.update(topology_summary["check_mesh"])
        run_stats["patches"] = topology_summary["patches"]
        from core.surface_partitions import mesh_regions, audit_mesh
        try:
            audit_mesh(case_dir, mesh_regions(case_dir, per_module_stls))
        except ValueError as exc:
            raise HTTPException(422, {"stage": "surface_partition_post_topology", "message": str(exc)}) from exc

    module_names = {name for name, _ in per_module_stls}
    mesh_metrics = _snappy_mesh_metrics(run_stats, module_names)
    severity, issues = _mesh_quality_gate(mesh_metrics)
    mesh_repair_log: list[dict] = []

    if (
        severity == "broken"
        and current_params.get("check_mesh_mode", "full") == "full"
        and MAX_MESH_REPAIRS > 0
        and editable_scad_source
    ):
        baseline_params = dict(current_params)
        baseline_run_stats = dict(run_stats)
        baseline_mesh_metrics = dict(mesh_metrics)
        baseline_severity = severity
        baseline_issues = list(issues)
        baseline_scad = scad_path.read_text() if scad_path.exists() else ""
        mesh_dir = case_dir / "constant" / "polyMesh"
        mesh_backup = case_dir / "constant" / ".polyMesh_before_repair"
        if mesh_backup.exists():
            shutil.rmtree(mesh_backup)
        if mesh_dir.exists():
            shutil.copytree(mesh_dir, mesh_backup)
        fix = _repair_mesh_quality(scad_path.read_text() if scad_path.exists() else "",
                                   current_params, mesh_metrics, issues, provider)
        if fix and (fix.get("scad_code") or fix.get("params")):
            entry = {
                "attempt": 1,
                "issues_before": issues,
                "severity_before": severity,
                "narration": fix.get("narration", ""),
                "changed_scad": bool(fix.get("scad_code")),
                "changed_params": fix.get("params", {}),
            }
            if fix.get("scad_code") and scad_path.exists():
                scad_path.write_text(fix["scad_code"])
                display_module_stls, more_logs, _ = _render_all_modules(
                    case_dir, scad_path, provider)
                per_module_stls = _mesh_module_stls(display_module_stls)
                module_logs = module_logs + more_logs
            if fix.get("params"):
                for k, v in fix["params"].items():
                    current_params[k] = v
            setup_summary, run_stats = _run_snappy_and_check(
                case_dir, per_module_stls, current_params)
            topology_summary = _prepare_harness_region_topology(case_dir, current_params)
            if topology_summary:
                current_params["region_topology_status"] = topology_summary
                run_stats.update(topology_summary["check_mesh"])
                run_stats["patches"] = topology_summary["patches"]
            mesh_metrics = _snappy_mesh_metrics(run_stats, module_names)
            severity, issues = _mesh_quality_gate(mesh_metrics)
            entry["severity_after"] = severity
            entry["issues_after"] = issues
            if _mesh_quality_score(severity, mesh_metrics) >= _mesh_quality_score(
                baseline_severity, baseline_mesh_metrics,
            ):
                if mesh_backup.exists():
                    if mesh_dir.exists():
                        shutil.rmtree(mesh_dir)
                    shutil.move(str(mesh_backup), str(mesh_dir))
                current_params.clear()
                current_params.update(baseline_params)
                run_stats = baseline_run_stats
                mesh_metrics = baseline_mesh_metrics
                severity = baseline_severity
                issues = baseline_issues
                if fix.get("scad_code") and baseline_scad:
                    scad_path.write_text(baseline_scad)
                    display_module_stls, more_logs, _ = _render_all_modules(
                        case_dir, scad_path, provider)
                    per_module_stls = _mesh_module_stls(display_module_stls)
                    module_logs = module_logs + more_logs
                entry["repair_selected"] = False
                entry["rollback_reason"] = "candidate mesh did not improve the quality score"
            else:
                entry["repair_selected"] = True
            mesh_repair_log.append(entry)
        elif fix:
            mesh_repair_log.append({
                "attempt": 1, "issues_before": issues,
                "severity_before": severity,
                "narration": fix.get("narration", ""),
                "changed_scad": False, "changed_params": {},
            })
        if mesh_backup.exists():
            shutil.rmtree(mesh_backup)

    try:
        (case_dir / MESH_KIND_MARKER).write_text("snappyHexMesh\n")
    except OSError:
        pass

    dom_min = setup_summary.get("domain_min", [0, 0, 0])
    dom_max = setup_summary.get("domain_max", [1, 1, 1])
    domain = [dom_max[i] - dom_min[i] for i in range(3)]
    stl_min = setup_summary.get("stl_bounds_min", [0, 0, 0])
    stl_max = setup_summary.get("stl_bounds_max", [1, 1, 1])
    stack = [stl_max[i] - stl_min[i] for i in range(3)]

    expected_patches = ["Floor", "Ceiling", "Atmosphere_Open"] + [n for n, _ in per_module_stls]
    actual_patches = list(run_stats.get("patches") or expected_patches)
    module_meta = [_preview_module(case_dir, n, p) for n, p in display_module_stls]

    mesh_quality = {
        "severity": severity,
        "surface_partition_audit": run_stats.get("surface_partition_audit"),
        "issues": issues,
        "metrics": mesh_metrics,
        "strict_full_check_passed": (
            int(mesh_metrics.get("n_failed_checks", 0) or 0) == 0
            and int(mesh_metrics.get("check_mesh_returncode", 0) or 0) == 0
        ),
        "engineering_gate_passed": severity != "broken",
        "check_mode": run_stats.get(
            "check_mesh_mode", current_params.get("check_mesh_mode", "full"),
        ),
        "stage_timings": run_stats.get("stage_timings", {}),
        "repair_log": mesh_repair_log,
        "lint_repair_log": lint_repair_log,
        "thresholds": MESH_QUALITY_THRESHOLDS,
    }

    sidecar = case_dir / ".viscfd_metadata.json"
    try:
        metadata = json.loads(sidecar.read_text()) if sidecar.exists() else {}
    except json.JSONDecodeError:
        metadata = {}
    workflow = metadata.setdefault("workflow", {})
    previous_geometry = workflow.get("geometry") if isinstance(workflow.get("geometry"), dict) else {}
    previous_params = previous_geometry.get("params") if isinstance(previous_geometry.get("params"), dict) else {}
    generated_params = {
        "modules":      module_meta,
        "module_count": len(display_module_stls),
        "mesh_module_count": len(per_module_stls),
        "mesh_modules": [name for name, _ in per_module_stls],
        "display_only_modules": [
            name for name, _ in display_module_stls if is_display_only_module(name)
        ],
        "geometry_parameters": (
            [parameter.model_dump() for parameter in _scad_parameters(scad_path.read_text())]
            if editable_scad_source else []
        ),
        "module_logs":  module_logs,
        "mesh_quality": mesh_quality,
        "pad_xy":       current_params["pad_xy"],
        "pad_z_bottom": current_params["pad_z_bottom"],
        "pad_z_top":    current_params["pad_z_top"],
        "domain_bounds": {"min": dom_min, "max": dom_max},
        "cell_size":    current_params["cell_size"],
        "surf_lo":      current_params["surf_lo"],
        "surf_hi":      current_params["surf_hi"],
        "nproc":        current_params.get("nproc", 16),
        "mesh_strategy": current_params.get("mesh_strategy", "balanced"),
        "min_refinement_cells": current_params.get("min_refinement_cells", 1000),
        "n_cells_between_levels": current_params.get("n_cells_between_levels", 2),
        "check_mesh_mode": current_params.get("check_mesh_mode", "full"),
        "surface_snap": bool(current_params.get("surface_snap", True)),
        "mesh_backend": current_params.get("mesh_backend", "snappy"),
        "mesh_backend_fallback": current_params.get("mesh_backend_fallback"),
        "conformal_contact_tolerance": current_params.get("conformal_contact_tolerance", 0.005),
        "surface_levels": current_params.get("surface_levels", {}),
        "refinement_boxes": current_params.get("refinement_boxes", []),
        "location_in_mesh": current_params.get("location_in_mesh"),
        "resolved_location_in_mesh": current_params.get("resolved_location_in_mesh"),
        "location_in_mesh_mode": current_params.get("location_in_mesh_mode"),
        "solver_profile": current_params.get("solver_profile"),
        "harness": current_params.get("harness") or {},
    }
    if editable_scad_source:
        generated_params["scad_path"] = str(scad_path)
    elif source_kind == "freecad":
        manifest = load_freecad_manifest(case_dir)
        generated_params.update({
            "freecad_manifest_path": str(case_dir / ".prepfoam" / "freecad" / "manifest.json"),
            "freecad_model_path": str(case_dir / ".prepfoam" / "freecad" / "model.FCStd"),
            "freecad_source_name": manifest.get("source_name", ""),
            "freecad_version": manifest.get("freecad_version", ""),
            "provider_status": "experimental",
        })

    response = GeometryResponse(
        case_path=str(case_dir),
        mesh_path=str(case_dir / "constant" / "polyMesh"),
        nodes=int(run_stats.get("n_points", 0)),
        tets=int(run_stats.get("n_cells", setup_summary.get("base_cells", 0))),
        domain=domain,
        stack=stack,
        patches=actual_patches,
        params=_merge_meshed_geometry_params(previous_params, generated_params),
        param_annotations=[],
        mesh_kind="snappyHexMesh",
    )

    for stale in (
        case_dir / "VTK",
        case_dir / "meshVTK",
        case_dir / "postProcessing" / "meshPreview",
    ):
        if stale.exists():
            shutil.rmtree(stale)

    metadata["schema_version"] = "1"
    metadata["case_name"] = case_name
    workflow["caseName"] = case_name
    workflow["geometry"] = response.model_dump()
    workflow["labels"] = None
    workflow["labelsViewUrl"] = None
    workflow["jobId"] = None
    if editable_scad_source:
        metadata["openscad"] = {
            "scad_path": str(scad_path),
            "modules": module_meta,
        }
    elif source_kind == "freecad":
        metadata["freecad"] = {
            "status": "experimental",
            "manifest": str(case_dir / ".prepfoam" / "freecad" / "manifest.json"),
            "modules": module_meta,
        }
    try:
        sidecar.write_text(json.dumps(metadata, indent=2))
    except OSError:
        pass

    from core.native_preview_jobs import request_native_preview
    request_native_preview(case_dir)
    return response


@router.post("/compile", response_model=GeometryResponse)
def compile_scad(req: CompileRequest,
                 x_llm_provider: str | None = Header(default=None)) -> GeometryResponse:
    """One-shot: SCAD → per-module STLs → snappyHexMesh → mesh-quality gate.

    Legacy shortcut equivalent to POST /preview_stl followed by POST /mesh.
    Kept because the AI Co-Pilot dispatcher and existing scripts hit it
    directly; the new AI Freeform UI uses the two-step flow instead."""
    if not OPENSCAD_BIN.exists():
        raise HTTPException(500, {
            "stage": "openscad_missing",
            "msg": f"OpenSCAD binary not found at {OPENSCAD_BIN}. "
                   f"See tools/README.md for the one-line download.",
        })

    case_dir = _case_dir(req.case_name, req.case_path)
    case_dir.mkdir(parents=True, exist_ok=True)
    scad_path = case_dir / "freeform.scad"
    _store_scad_source(case_dir, req.scad_code)
    provider = get_provider(x_llm_provider)

    display_module_stls, module_logs, _ = _render_all_modules(case_dir, scad_path, provider)
    per_module_stls = _mesh_module_stls(display_module_stls)
    if not per_module_stls:
        raise HTTPException(422, "The geometry contains only Visual_* display modules")
    current_params = {
        "cell_size":    req.cell_size,
        "surf_lo":      req.surf_lo,
        "surf_hi":      req.surf_hi,
        "mesh_strategy": req.mesh_strategy,
        "min_refinement_cells": req.min_refinement_cells,
        "n_cells_between_levels": req.n_cells_between_levels,
        "check_mesh_mode": req.check_mesh_mode,
        "surface_snap": req.surface_snap,
        "pad_xy":       req.pad_xy,
        "pad_z_bottom": req.pad_z_bottom,
        "pad_z_top":    req.pad_z_top,
        "nproc":        req.nproc,
        "surface_levels": {name: list(levels) for name, levels in req.surface_levels.items()},
        "refinement_boxes": [box.model_dump() for box in req.refinement_boxes],
        "location_in_mesh": list(req.location_in_mesh) if req.location_in_mesh is not None else None,
        "mesh_backend": req.mesh_backend,
        "conformal_contact_tolerance": req.conformal_contact_tolerance,
        "surface_film": req.surface_film,
        "surface_film_profile_id": req.surface_film_profile_id,
    }
    module_meta = [_preview_module(case_dir, name, path) for name, path in display_module_stls]
    current_params, harness = apply_mesh_harness(
        case_dir,
        current_params,
        module_meta,
        explicit_id=req.harness_id,
        use_defaults=req.use_harness_defaults,
    )
    profile_key = req.solver_profile or (harness or {}).get("solver_profile") or LEGACY_FIRE_PROFILE
    profile = get_solver(profile_key)
    if profile is None or not profile.available():
        raise HTTPException(422, f"OpenFOAM mesh runtime is unavailable for solver profile {profile_key}")
    current_params["solver_profile"] = profile.key
    current_params["openfoam_bashrc"] = profile.bashrc
    return _finalize_mesh(
        case_dir,
        scad_path,
        per_module_stls,
        module_logs,
        current_params,
        provider,
        case_name=req.case_name,
        display_module_stls=display_module_stls,
    )


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _sanitize(name: str) -> str:
    out = "".join(c if c.isalnum() or c in "._-" else "_" for c in name)
    if not out or out.startswith("_tpl_"):
        out = "ai_freeform_case"
    return out


def _last_json_blob(text: str) -> dict | None:
    """Find the last top-level `{...}` block in stdout."""
    depth = 0
    start = -1
    last = None
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start >= 0:
                try:
                    last = json.loads(text[start:i + 1])
                except json.JSONDecodeError:
                    pass
                start = -1
    return last


def _merge_meshed_geometry_params(previous: dict | None, generated: dict) -> dict:
    prior = previous if isinstance(previous, dict) else {}
    source = prior.get("source")
    if source not in {"openscad", "room_capture", "freecad", "hybrid_imported_cad_openscad"}:
        source = "openscad"
    if source == "hybrid_imported_cad_openscad":
        generated = {**generated, "modules": prior.get("modules", generated.get("modules", []))}
    return {
        **prior,
        **generated,
        "source": source,
        "mesh_pending": False,
    }


def _extract_json_object(text: str) -> dict | None:
    """Strip markdown fences then pull out the first {...} block."""
    import re
    t = re.sub(r"^```(?:json)?\s*", "", text.strip(), flags=re.MULTILINE)
    t = re.sub(r"\s*```\s*$", "", t)
    depth = 0
    start = -1
    for i, ch in enumerate(t):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start >= 0:
                try:
                    return json.loads(t[start:i + 1])
                except json.JSONDecodeError:
                    start = -1
    return None
