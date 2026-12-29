from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from core.case_paths import DEFAULT_CASES_ROOT, validate_case_path
from core.config import PROJECT_ROOT, settings
from core.materials import load_material_library, material_by_id, recommend_material
from core.solid_reactions import SolidReactionNetwork
from core.source_boundaries import replace_patch_field


router = APIRouter(prefix="/materials", tags=["materials"])
CASES_ROOT = DEFAULT_CASES_ROOT
CASE_METADATA = ".viscfd_metadata.json"
ASSIGNMENTS_FILE = ".prepfoam_materials.json"
MATERIAL_WRITER = PROJECT_ROOT / "scripts" / "configure_coupled_pyrolysis.py"
FOAM_BASHRC = str(Path(settings.prepfoam_openfoam_root) / "etc/bashrc")
INERT_SOLID_TUTORIAL = Path(
    settings.prepfoam_openfoam_root
) / "tutorials/combustion/fireFoam/LES/compartmentFire"


class MaterialAssignment(BaseModel):
    target: str = Field(..., min_length=1, max_length=200)
    material_id: str = Field(..., min_length=1, max_length=120)
    region: str | None = Field(None, max_length=120)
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
    gas_species: str = Field("CH4", pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    reaction_equation: str | None = Field(None, min_length=3, max_length=300)
    reaction_network: SolidReactionNetwork | None = None
    calibration_note: str = Field("", max_length=1000)

    @field_validator("reaction_equation")
    @classmethod
    def validate_reaction_equation(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if (
            value.count("=") != 1
            or not re.fullmatch(r"[A-Za-z0-9_ .^+*()=-]+", value)
        ):
            raise ValueError(
                "reaction_equation must be one OpenFOAM single-step equation"
            )
        return value.strip()


class ApplyMaterialsRequest(BaseModel):
    case_path: str
    assignments: list[MaterialAssignment] = Field(default_factory=list, max_length=500)


class BuildRegionsRequest(ApplyMaterialsRequest):
    overwrite_regions: bool = False


class AutoAssignMaterialsRequest(BaseModel):
    case_path: str
    targets: list[str] = Field(..., min_length=1, max_length=100)


class ExternalHeatFluxBoundary(BaseModel):
    target: str = Field(..., min_length=1, max_length=200)
    region: str = Field(..., pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    flux_w_m2: float = Field(..., gt=0, le=5_000_000)
    patch_name: str | None = Field(None, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    provenance: str = Field(..., min_length=1, max_length=2000)


class ExternalHeatFluxRequest(BaseModel):
    case_path: str
    boundaries: list[ExternalHeatFluxBoundary] = Field(..., min_length=1, max_length=100)


def _case(case_path: str) -> Path:
    return validate_case_path(case_path)


def _assignment_status(case: Path, assignment: MaterialAssignment, material: dict) -> dict:
    region_mesh = (
        case / "constant" / assignment.region / "polyMesh" / "points"
        if assignment.region
        else None
    )
    region_ready = bool(region_mesh and region_mesh.is_file())
    if material["behaviour"] == "pyrolyzing":
        status = "ready_to_write" if region_ready else "assigned_pending_region_mesh"
        note = (
            "The solid region exists and can be written by the coupled-pyrolysis setup."
            if region_ready
            else "Assignment is saved, but a matching solid region mesh is required before reactingOneDim can use it."
        )
    else:
        status = "assigned_region_ready" if region_ready else "assigned_pending_region_mesh"
        note = (
            "The solid region exists; conjugate inert-solid setup is required when the solver case is prepared."
            if region_ready
            else "Assignment is saved, but a matching conjugate solid region mesh is required before fireFoam can use it."
        )
    unmapped_properties = []
    if material["behaviour"] == "pyrolyzing":
        pyrolysis = material.get("pyrolysis", {})
        unmapped_properties = [
            name for name in (
                "heat_of_pyrolysis",
                "char_heat_of_combustion",
                "pyrolysate_heat_of_combustion",
                "virgin_heat_of_combustion",
            )
            if pyrolysis.get(name) is not None
        ]
    return {
        **assignment.model_dump(mode="json"),
        "material_name": material["name"],
        "behaviour": material["behaviour"],
        "calibration": (
            "user_supplied_with_provenance"
            if assignment.calibration_note.strip()
            else material["calibration"]
        ),
        "status": status,
        "note": note,
        "solver_mapping": (
            "validated_reaction_network"
            if assignment.reaction_network is not None
            else (
                "approximate_single_gas"
                if unmapped_properties else "direct_constant_property"
            )
        ),
        "unmapped_properties": unmapped_properties,
    }


def _with_library_defaults(assignment: MaterialAssignment) -> MaterialAssignment:
    material = material_by_id(assignment.material_id)
    thermal = material["thermal"]
    values = assignment.model_dump()
    for field in ("rho", "cp", "kappa", "absorptivity", "emissivity"):
        if values.get(field) is None:
            values[field] = thermal.get(field)
    if not values.get("region"):
        values["region"] = material.get("default_region")
    if material["behaviour"] == "pyrolyzing":
        pyrolysis = material["pyrolysis"]
        defaults = {
            "thickness": pyrolysis.get("default_thickness"),
            "layers": pyrolysis.get("default_layers"),
            "char_rho": pyrolysis.get("char_rho"),
            "char_cp": pyrolysis.get("char_cp"),
            "char_kappa": pyrolysis.get("char_kappa"),
            "pre_exponential_factor": pyrolysis.get("pre_exponential_factor"),
            "activation_energy": pyrolysis.get("activation_energy"),
            "activation_temperature": pyrolysis.get("activation_temperature"),
            "critical_temperature": pyrolysis.get("critical_temperature"),
            "reaction_order": pyrolysis.get("reaction_order"),
            "heat_of_pyrolysis": pyrolysis.get("heat_of_pyrolysis"),
            "char_heat_of_combustion": pyrolysis.get("char_heat_of_combustion"),
            "pyrolysate_heat_of_combustion": pyrolysis.get("pyrolysate_heat_of_combustion"),
            "virgin_heat_of_combustion": pyrolysis.get("virgin_heat_of_combustion"),
            "reaction_equation": pyrolysis.get("reaction_equation"),
            "reaction_network": pyrolysis.get("reaction_network"),
        }
        for field, default in defaults.items():
            if values.get(field) is None:
                values[field] = default
        if values.get("reaction_network"):
            network = SolidReactionNetwork.model_validate(values["reaction_network"])
            values["gas_species"] = network.gas_species[0].name
        else:
            values["gas_species"] = pyrolysis.get(
                "gas_species", pyrolysis.get("gas_surrogate", "CH4"),
            )
    elif material["behaviour"] == "inert_solid":
        solid = material.get("solid", {})
        values["thickness"] = values.get("thickness") or solid.get("default_thickness")
        values["layers"] = values.get("layers") or solid.get("default_layers")
    return MaterialAssignment.model_validate(values)


def _persist(case: Path, rows: list[dict]) -> None:
    payload = {
        "schema_version": 5,
        "case_name": case.name,
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "assignments": rows,
    }
    (case / ASSIGNMENTS_FILE).write_text(json.dumps(payload, indent=2) + "\n")

    metadata_path = case / CASE_METADATA
    try:
        metadata = json.loads(metadata_path.read_text()) if metadata_path.is_file() else {}
    except json.JSONDecodeError:
        metadata = {}
    metadata.setdefault("schema_version", "1")
    metadata.setdefault("case_name", case.name)
    metadata.setdefault("workflow", {})["materials"] = {
        "assignments": rows,
        "library_schema": 5,
    }
    metadata_path.write_text(json.dumps(metadata, indent=2) + "\n")


def remove_material_targets(case: Path, targets: set[str]) -> tuple[list[dict], list[dict]]:
    assignments_path = case / ASSIGNMENTS_FILE
    rows: list[dict] = []
    if assignments_path.is_file():
        try:
            payload = json.loads(assignments_path.read_text())
            rows = list(payload.get("assignments", []))
        except (OSError, json.JSONDecodeError, TypeError, AttributeError):
            rows = []
    if not rows:
        metadata_path = case / CASE_METADATA
        try:
            metadata = json.loads(metadata_path.read_text())
            rows = list(
                metadata.get("workflow", {})
                .get("materials", {})
                .get("assignments", [])
            )
        except (OSError, json.JSONDecodeError, TypeError, AttributeError):
            rows = []
    removed = [row for row in rows if row.get("target") in targets]
    kept = [row for row in rows if row.get("target") not in targets]
    if removed:
        _persist(case, kept)
    return removed, kept


def _active_pyrolysis_regions(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    text = path.read_text(errors="replace")
    regions: set[str] = set()
    for match in re.finditer(
        r"^[A-Za-z_][A-Za-z0-9_]*\s*\n\{(?P<body>.*?)^\}",
        text,
        re.MULTILINE | re.DOTALL,
    ):
        body = match.group("body")
        if not re.search(r"^\s*active\s+(?:true|yes|on|1)\s*;", body, re.MULTILINE):
            continue
        model = re.search(
            r"^\s*pyrolysisModel\s+([^;]+);",
            body,
            re.MULTILINE,
        )
        if model and model.group(1).strip() in {"thermo", "none", "noPyrolysis"}:
            continue
        region = re.search(
            r"^\s*region\s+([A-Za-z][A-Za-z0-9_]*)\s*;",
            body,
            re.MULTILINE,
        )
        if region:
            regions.add(region.group(1))
    return regions


@router.get("/library")
def get_library() -> dict:
    return load_material_library()


@router.post("/auto-assign")
def auto_assign_materials(req: AutoAssignMaterialsRequest) -> dict:
    case = _case(req.case_path)
    assignments = []
    warnings = []
    used_regions: set[str] = set()
    for target in dict.fromkeys(str(item).strip() for item in req.targets if str(item).strip()):
        material = recommend_material(target)
        if material is None:
            warnings.append(f"{target}: no material-library target hint matched")
            continue
        base_region = str(material.get("default_region") or "")
        region = base_region
        suffix = 2
        while region and region in used_regions:
            region = f"{base_region}{suffix}"
            suffix += 1
        if region:
            used_regions.add(region)
        assignments.append(_with_library_defaults(MaterialAssignment(
            target=target,
            material_id=material["id"],
            region=region or None,
        )))
    if not assignments:
        raise HTTPException(422, {
            "msg": "No geometry target matched the material library.",
            "warnings": warnings,
        })
    applied = apply_materials(ApplyMaterialsRequest(
        case_path=str(case),
        assignments=assignments,
    ))
    return {**applied, "warnings": [*applied["warnings"], *warnings]}


@router.get("/assignments")
def get_assignments(case_path: str) -> dict:
    case = _case(case_path)
    path = case / ASSIGNMENTS_FILE
    if not path.is_file():
        return {"case_path": str(case), "assignments": []}
    try:
        payload = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        raise HTTPException(500, f"invalid material assignments: {path}") from exc
    return {"case_path": str(case), "assignments": payload.get("assignments", [])}


@router.post("/apply")
def apply_materials(req: ApplyMaterialsRequest) -> dict:
    case = _case(req.case_path)
    try:
        assignments = [_with_library_defaults(item) for item in req.assignments]
    except KeyError as exc:
        raise HTTPException(422, f"unknown material: {exc.args[0]}") from exc
    seen: set[str] = set()
    pyrolysis_regions: set[str] = set()
    rows = []
    for assignment in assignments:
        if assignment.target in seen:
            raise HTTPException(422, f"duplicate material target: {assignment.target}")
        seen.add(assignment.target)
        try:
            material = material_by_id(assignment.material_id)
        except KeyError as exc:
            raise HTTPException(422, f"unknown material: {assignment.material_id}") from exc
        if material["behaviour"] == "pyrolyzing" and assignment.region:
            if assignment.region in pyrolysis_regions:
                raise HTTPException(422, f"duplicate pyrolysis region: {assignment.region}")
            pyrolysis_regions.add(assignment.region)
        rows.append(_assignment_status(case, assignment, material))

    pyrolysis_rows = [
        (assignment, material_by_id(assignment.material_id))
        for assignment in assignments
        if material_by_id(assignment.material_id)["behaviour"] == "pyrolyzing"
        and assignment.region
        and (case / "constant" / assignment.region / "polyMesh" / "points").is_file()
    ]
    if pyrolysis_rows:
        zones_path = case / "constant" / "pyrolysisZones"
        existing_regions = _active_pyrolysis_regions(zones_path)
        if existing_regions:
            assigned_regions = {
                assignment.region for assignment, _ in pyrolysis_rows if assignment.region
            }
            unassigned_regions = sorted(existing_regions - assigned_regions)
            if unassigned_regions:
                raise HTTPException(
                    409,
                    "material save would remove existing pyrolysis regions; assign every existing "
                    f"region first: {', '.join(unassigned_regions)}",
                )
        command = [
            sys.executable,
            str(MATERIAL_WRITER),
            "--case",
            str(case),
            "--materials-only",
        ]
        for assignment, material in pyrolysis_rows:
            pyrolysis = material["pyrolysis"]
            overrides = {
                key: value
                for key, value in assignment.model_dump(mode="json").items()
                if key in {
                    "rho", "cp", "kappa", "char_rho", "char_cp", "char_kappa",
                    "pre_exponential_factor", "activation_temperature",
                    "critical_temperature", "absorptivity", "emissivity",
                    "gas_species",
                    "reaction_equation",
                    "reaction_network",
                }
                and value is not None
            }
            command.extend([
                "--material",
                "|".join([
                    assignment.material_id,
                    assignment.region or "",
                    str(assignment.thickness or pyrolysis["default_thickness"]),
                    str(assignment.layers or pyrolysis["default_layers"]),
                ]),
                "--override",
                json.dumps(overrides),
            ])
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired as exc:
            raise HTTPException(504, "material dictionary writer timed out") from exc
        if result.returncode:
            raise HTTPException(
                500,
                f"material dictionary writer failed: {(result.stderr or result.stdout).strip()}",
            )
        applied_targets = {assignment.target for assignment, _ in pyrolysis_rows}
        for row in rows:
            if row["target"] in applied_targets:
                row["status"] = "properties_written"
                row["note"] = (
                    "Thermal, radiation and reactingOneDim material dictionaries were written "
                    "for the existing solid region."
                )
    inert_rows = [
        (assignment, material_by_id(assignment.material_id))
        for assignment in assignments
        if material_by_id(assignment.material_id)["behaviour"] == "inert_solid"
        and assignment.region
        and (case / "constant" / assignment.region / "polyMesh" / "points").is_file()
    ]
    for assignment, material in inert_rows:
        _write_inert_region(case, assignment, material)
        for row in rows:
            if row["target"] == assignment.target:
                row["status"] = "properties_written"
                row["note"] = (
                    "Thermal properties and a one-dimensional inert conduction "
                    "region were written without inventing pyrolysis."
                )
    _persist(case, rows)
    return {
        "case_path": str(case),
        "assignments": rows,
        "warnings": [
            f"{row['target']}: {row['note']}"
            for row in rows
            if row["status"] in {"assigned_pending_region_mesh", "assigned_region_ready"}
        ],
    }


@router.post("/external-heat-flux/apply")
def apply_external_heat_flux(req: ExternalHeatFluxRequest) -> dict:
    case = _case(req.case_path)
    applied = _apply_external_heat_flux_boundaries(case, req.boundaries)
    _write_external_flux_metadata(case, applied)
    return {"case_path": str(case), "applied": applied}


def _apply_external_heat_flux_boundaries(
    case: Path,
    boundaries: list[ExternalHeatFluxBoundary],
) -> list[dict]:
    applied = []
    for boundary_config in boundaries:
        boundary_path = (
            case / "constant" / boundary_config.region / "polyMesh" / "boundary"
        )
        temperature_path = case / "0" / boundary_config.region / "T"
        if not boundary_path.is_file() or not temperature_path.is_file():
            raise HTTPException(
                409,
                f"{boundary_config.region}: build the solid region and material fields before applying external heat flux",
            )
        names, _ = _region_patch_data(case, boundary_config.region)
        candidates = [
            name
            for name in names
            if name.startswith(f"region0_to_{boundary_config.region}_")
        ]
        patch = boundary_config.patch_name
        if patch is not None and patch not in names:
            raise HTTPException(
                422,
                f"{boundary_config.region}: patch {patch!r} is absent from the region mesh",
            )
        if patch is None:
            target_matches = [name for name in candidates if boundary_config.target in name]
            if len(target_matches) == 1:
                patch = target_matches[0]
            elif len(candidates) == 1:
                patch = candidates[0]
            else:
                raise HTTPException(
                    422,
                    f"{boundary_config.region}: external heat-flux interface is ambiguous; "
                    f"choose patch_name from {candidates}",
                )
        replace_patch_field(
            temperature_path,
            patch,
            "\n".join([
                "type            fixedIncidentRadiation;",
                "kappaMethod     solidThermo;",
                "kappa           none;",
                f"qrIncident      uniform {boundary_config.flux_w_m2:.12g};",
                "value           uniform 298.15;",
            ]),
        )
        gas_temperature_path = case / "0" / "T"
        if not gas_temperature_path.is_file():
            raise HTTPException(
                409,
                f"{boundary_config.region}: gas-region 0/T is required for an incident-radiation interface",
            )
        replace_patch_field(
            gas_temperature_path,
            patch,
            "type            zeroGradient;",
        )
        applied.append({
            **boundary_config.model_dump(mode="json"),
            "patch_name": patch,
            "temperature_file": str(temperature_path),
            "gas_temperature_file": str(gas_temperature_path),
            "mapping": (
                "FireFOAM-v2206 simplePMMApanel pattern: solid fixedIncidentRadiation "
                "+ gas zeroGradient"
            ),
        })

    return applied


def reapply_external_heat_flux(case: Path) -> list[dict]:
    path = case / ".prepfoam_external_heat_flux.json"
    if not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text())
        boundaries = [
            ExternalHeatFluxBoundary.model_validate(item)
            for item in payload.get("boundaries", [])
        ]
    except (json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"invalid external heat-flux metadata: {path}") from exc
    applied = _apply_external_heat_flux_boundaries(case, boundaries)
    _write_external_flux_metadata(case, applied)
    return applied


def _write_external_flux_metadata(case: Path, applied: list[dict]) -> None:
    payload = {"schema_version": 1, "boundaries": applied}
    (case / ".prepfoam_external_heat_flux.json").write_text(
        json.dumps(payload, indent=2) + "\n"
    )
    workflow_path = case / CASE_METADATA
    try:
        metadata = json.loads(workflow_path.read_text()) if workflow_path.is_file() else {}
    except json.JSONDecodeError:
        metadata = {}
    metadata.setdefault("schema_version", "1")
    metadata.setdefault("case_name", case.name)
    metadata.setdefault("workflow", {})["externalHeatFluxes"] = applied
    workflow_path.write_text(json.dumps(metadata, indent=2) + "\n")


def _run_foam(case: Path, command: str, log) -> None:
    full = (
        f"cd '{case}' && source {FOAM_BASHRC} >/dev/null 2>&1 && {command}"
    )
    result = subprocess.run(
        ["bash", "-c", full],
        stdout=log,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=600,
    )
    if result.returncode:
        raise HTTPException(500, {
            "stage": command.split()[0],
            "command": command,
            "log_tail": (case / "log.materialRegions").read_text(errors="replace")[-4000:],
        })


def _write_region_mesh_dicts(
    case: Path,
    assignment: MaterialAssignment,
) -> None:
    zone = re.sub(r"[^A-Za-z0-9_]", "_", f"{assignment.target}_zone")
    face_set = f"{zone}_faces"
    system = case / "system"
    system.mkdir(exist_ok=True)
    (system / "topoSetDict").write_text(f"""FoamFile
{{
    version 2.0;
    format ascii;
    class dictionary;
    object topoSetDict;
}}
actions
(
    {{
        name {face_set};
        type faceSet;
        action new;
        source patchToFace;
        sourceInfo {{ patch {assignment.target}; }}
    }}
    {{
        name {zone};
        type faceZoneSet;
        action new;
        source setToFaceZone;
        sourceInfo {{ faceSet {face_set}; }}
    }}
);
""")
    (system / "extrudeToRegionMeshDict").write_text(f"""FoamFile
{{
    version 2.0;
    format ascii;
    class dictionary;
    object extrudeToRegionMeshDict;
}}
region {assignment.region};
faceZones ({zone});
oneD true;
sampleMode nearestPatchFace;
extrudeModel linearNormal;
oneDPolyPatchType empty;
nLayers {assignment.layers};
expansionRatio 1;
adaptMesh true;
linearNormalCoeffs
{{
    thickness {assignment.thickness};
}}
// ************************************************************************* //
""")


def _foam_header(cls: str, obj: str) -> str:
    return f"""FoamFile
{{
    version     2.0;
    format      ascii;
    class       {cls};
    object      {obj};
}}

"""


def _region_patch_data(case: Path, region: str) -> tuple[list[str], dict[str, str]]:
    boundary = case / "constant" / region / "polyMesh" / "boundary"
    text = boundary.read_text(errors="replace")
    names = re.findall(r"^    ([A-Za-z_][A-Za-z0-9_]*)\s*$", text, re.MULTILINE)
    types = {}
    for name in names:
        match = re.search(
            rf"^    {re.escape(name)}\s*\n    \{{(.*?)^    \}}",
            text,
            re.MULTILINE | re.DOTALL,
        )
        patch_type = re.search(
            r"^\s*type\s+([^;]+);",
            match.group(1) if match else "",
            re.MULTILINE,
        )
        types[name] = patch_type.group(1).strip() if patch_type else "patch"
    return names, types


def _write_inert_region(case: Path, assignment: MaterialAssignment, material: dict) -> None:
    if not assignment.region:
        raise RuntimeError("inert solid requires a region name")
    thermal = material["thermal"]
    constant = case / "constant" / assignment.region
    zero = case / "0" / assignment.region
    system = case / "system" / assignment.region
    constant.mkdir(parents=True, exist_ok=True)
    zero.mkdir(parents=True, exist_ok=True)
    system.mkdir(parents=True, exist_ok=True)
    (constant / "thermophysicalProperties").write_text(
        _foam_header("dictionary", "thermophysicalProperties")
        + f"""thermoType
{{
    type            heSolidThermo;
    mixture         pureMixture;
    transport       constIso;
    thermo          hConst;
    energy          sensibleEnthalpy;
    equationOfState rhoConst;
    specie          specie;
}}

mixture
{{
    specie {{ molWeight 100; }}
    transport {{ kappa {thermal["kappa"]}; }}
    thermodynamics {{ Hf 0; Cp {thermal["cp"]}; }}
    equationOfState {{ rho {thermal["rho"]}; }}
}}
"""
    )
    (constant / "radiationProperties").write_text(
        _foam_header("dictionary", "radiationProperties")
        + """radiation       on;
radiationModel  opaqueSolid;
absorptionEmissionModel none;
scatterModel    none;
sootModel       none;
"""
    )
    names, patch_types = _region_patch_data(case, assignment.region)
    t_entries = []
    for name in names:
        if name.startswith("region0_to_"):
            body = """        type            compressible::turbulentTemperatureRadCoupledMixed;
        neighbourField  T;
        kappaMethod     solidThermo;
        qrNbr           qr;
        qr              none;
        value           uniform 298;"""
        elif patch_types.get(name) in {"empty", "symmetry", "symmetryPlane", "wedge"}:
            body = f"        type            {patch_types[name]};"
        else:
            body = """        type            externalWallHeatFluxTemperature;
        mode            coefficient;
        Ta              uniform 298;
        h               uniform 10;
        kappaMethod     solidThermo;
        value           uniform 298;"""
        t_entries.append(f"    {name}\n    {{\n{body}\n    }}")
    (zero / "T").write_text(
        _foam_header("volScalarField", "T")
        + "dimensions [0 0 0 1 0 0 0];\n"
        + "internalField uniform 298;\n"
        + "boundaryField\n{\n"
        + "\n".join(t_entries)
        + "\n}\n"
    )
    p_entries = "\n".join(
        f"    {name}\n    {{\n"
        f"        type {patch_types[name] if patch_types.get(name) in {'empty', 'symmetry', 'symmetryPlane', 'wedge'} else 'zeroGradient'};\n"
        "    }"
        for name in names
    )
    (zero / "p").write_text(
        _foam_header("volScalarField", "p")
        + "dimensions [1 -1 -2 0 0 0 0];\n"
        + "internalField uniform 101325;\n"
        + f"boundaryField\n{{\n{p_entries}\n}}\n"
    )
    shutil.copy2(INERT_SOLID_TUTORIAL / "system" / "panelRegion" / "fvSchemes", system)
    shutil.copy2(INERT_SOLID_TUTORIAL / "system" / "panelRegion" / "fvSolution", system)

    zones = case / "constant" / "pyrolysisZones"
    text = zones.read_text(errors="replace") if zones.is_file() else _foam_header(
        "dictionary", "pyrolysisZones"
    )
    begin = f"// PREPFOAM-INERT-{assignment.region}-BEGIN"
    end = f"// PREPFOAM-INERT-{assignment.region}-END"
    block = f"""{begin}
{assignment.region}Conduction
{{
    active          true;
    pyrolysisModel  thermo;
    region          {assignment.region};
    noPyrolysisCoeffs {{}}
}}
{end}"""
    if begin in text and end in text:
        text = text.split(begin, 1)[0].rstrip() + "\n\n" + block + "\n" + text.split(end, 1)[1].lstrip()
    else:
        text = text.rstrip() + "\n\n" + block + "\n"
    zones.write_text(text)


def _poly_mesh_size(points_path: Path) -> int:
    if not points_path.is_file():
        return 0
    match = re.search(r"\n(\d+)\s*\n\(", points_path.read_text(errors="replace"))
    return int(match.group(1)) if match else 0


@router.post("/build-regions")
def build_material_regions(req: BuildRegionsRequest) -> dict:
    case = _case(req.case_path)
    try:
        assignments = [_with_library_defaults(item) for item in req.assignments]
    except KeyError as exc:
        raise HTTPException(422, f"unknown material: {exc.args[0]}") from exc
    patches = set()
    boundary = case / "constant" / "polyMesh" / "boundary"
    if boundary.is_file():
        patches = set(re.findall(
            r"^\s{4}([A-Za-z_][A-Za-z0-9_]*)\s*$",
            boundary.read_text(errors="replace"),
            re.MULTILINE,
        ))
    rows = []
    built_inert: set[str] = set()
    for assignment in assignments:
        material = material_by_id(assignment.material_id)
        if material["behaviour"] not in {"pyrolyzing", "inert_solid"}:
            continue
        if material["behaviour"] == "inert_solid" and (
            assignment.thickness is None or assignment.layers is None
        ):
            continue
        region_mesh = (
            case / "constant" / (assignment.region or "") / "polyMesh"
        )
        existing_coupled_patch = any(
            patch.startswith(f"region0_to_{assignment.region}_")
            and assignment.target in patch
            for patch in patches
        )
        if (
            not assignment.region
            or (
                assignment.target not in patches
                and not (region_mesh.exists() and existing_coupled_patch)
            )
        ):
            raise HTTPException(
                422,
                f"{assignment.target}: a valid target patch and solid region name are required",
            )
        if assignment.thickness is None or assignment.layers is None:
            raise HTTPException(
                422,
                f"{assignment.target}: thickness and layers are required",
            )
        if region_mesh.exists():
            if not req.overwrite_regions:
                if material["behaviour"] == "inert_solid":
                    _write_inert_region(case, assignment, material)
                    built_inert.add(assignment.target)
                rows.append({
                    "target": assignment.target,
                    "region": assignment.region,
                    "status": "existing",
                    "behaviour": material["behaviour"],
                })
                continue
            shutil.rmtree(region_mesh.parent)
        _write_region_mesh_dicts(case, assignment)
        with (case / "log.materialRegions").open("a", buffering=1) as log:
            log.write(f"[region] {assignment.target} -> {assignment.region}\n")
            _run_foam(case, "topoSet -case .", log)
            _run_foam(case, "extrudeToRegionMesh -overwrite -case .", log)
            _run_foam(
                case,
                f"checkMesh -noTopology -case . -region {assignment.region}",
                log,
            )
        shutil.rmtree(region_mesh / "sets", ignore_errors=True)
        point_count = _poly_mesh_size(
            case / "constant" / assignment.region / "polyMesh" / "points"
        )
        if point_count == 0:
            raise HTTPException(
                500,
                {
                    "stage": "extrudeToRegionMesh",
                    "msg": f"{assignment.region} contains no points",
                    "log_tail": (case / "log.materialRegions").read_text(errors="replace")[-4000:],
                },
            )
        if material["behaviour"] == "inert_solid":
            _write_inert_region(case, assignment, material)
            built_inert.add(assignment.target)
        rows.append({
            "target": assignment.target,
            "region": assignment.region,
            "status": "built",
            "points": point_count,
            "behaviour": material["behaviour"],
        })
    applied = apply_materials(ApplyMaterialsRequest(
        case_path=req.case_path,
        assignments=assignments,
    ))
    for assignment in assignments:
        if assignment.target in built_inert:
            _write_inert_region(
                case,
                assignment,
                material_by_id(assignment.material_id),
            )
    for row in applied["assignments"]:
        if row["target"] in built_inert:
            row["status"] = "properties_written"
            row["note"] = (
                "A one-dimensional inert conduction region and noPyrolysis "
                "thermo model were written and coupled to the gas interface."
            )
    if built_inert:
        _persist(case, applied["assignments"])
    return {
        **applied,
        "regions": rows,
        "log_path": str(case / "log.materialRegions"),
    }
