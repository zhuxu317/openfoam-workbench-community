from __future__ import annotations

import csv
import json
import math
import re
import shutil
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from core.case_paths import DEFAULT_CASES_ROOT, validate_case_path
from core.config import PROJECT_ROOT, settings
from core.llm_providers import ChatMessage, get_provider


router = APIRouter(prefix="/paper", tags=["paper"])

CASES_ROOT = DEFAULT_CASES_ROOT
SPEC_FILE = ".prepfoam_paper_specification.json"
REFERENCE_MANIFEST = "source_references.json"
REFERENCE_CONTEXT = "source_reference_context.txt"
PRODUCT_CONTEXT = PROJECT_ROOT / "backend" / "core" / "copilot_product_context.md"
VALIDATION_TARGETS = PROJECT_ROOT / "backend" / "core" / "paper_validation_targets.json"
QUANTITATIVE_REPORT = ".prepfoam_quantitative_validation.json"


class SpecificationValue(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    value: Any = None
    unit: str = Field("", max_length=60)
    category: Literal[
        "geometry", "mesh", "boundary", "material", "source",
        "suppression", "physics", "monitor", "run",
    ]
    source: str = Field("", max_length=300)
    confidence: Literal["high", "medium", "low"] = "medium"
    status: Literal["confirmed", "inferred", "assumed", "missing"] = "confirmed"
    note: str = Field("", max_length=1000)


class FidelityItem(BaseModel):
    feature: str = Field(..., min_length=1, max_length=160)
    status: Literal["exact", "approximate", "unsupported", "missing"]
    reason: str = Field(..., max_length=1200)
    recommended_action: str = Field("", max_length=1200)


class PaperSpecification(BaseModel):
    schema_version: int = 1
    title: str = Field(..., min_length=1, max_length=300)
    variant: str = Field("", max_length=200)
    summary: str = Field("", max_length=2000)
    references: list[str] = Field(default_factory=list, max_length=24)
    parameters: list[SpecificationValue] = Field(default_factory=list, max_length=300)
    fidelity: list[FidelityItem] = Field(default_factory=list, max_length=100)
    warnings: list[str] = Field(default_factory=list, max_length=100)


class ExtractRequest(BaseModel):
    case_path: str
    prompt: str = Field("", max_length=20_000)
    title: str = Field("", max_length=300)


class SaveRequest(BaseModel):
    case_path: str
    specification: PaperSpecification


class CompareRequest(BaseModel):
    case_path: str
    profile_id: str = Field(..., min_length=1, max_length=160)


class PrepareQuantitativeRequest(BaseModel):
    case_path: str
    profile_id: str = Field(..., min_length=1, max_length=160)
    reset_results: bool = False


SPECIFICATION_PROMPT = """\
You are the paper-to-case extraction stage in prepFoam. Read all attached
figures and extracted PDF text, then return one JSON object matching this
shape:
{
  "schema_version": 1,
  "title": "...",
  "variant": "...",
  "summary": "...",
  "references": ["original filename"],
  "parameters": [
    {
      "name": "door_width",
      "value": 0.91,
      "unit": "m",
      "category": "geometry",
      "source": "Fig. 1 or page/table",
      "confidence": "high",
      "status": "confirmed",
      "note": ""
    }
  ],
  "fidelity": [
    {
      "feature": "reactive-volume-fraction extinction",
      "status": "unsupported",
      "reason": "...",
      "recommended_action": "..."
    }
  ],
  "warnings": ["..."]
}

Extract geometry, computational domain, mesh resolution/refinement, boundary
conditions, material/kinetic properties, burner or ignition sources, spray
and activation properties, combustion/turbulence/radiation models, requested
run duration/cadence, and every reported measurement or numerical diagnostic
that should become a monitor.

Do not turn sprinklers, burners, ignition regions, probes or sensors into CAD
unless the reference explicitly describes a real physical obstruction.
Do not invent values. Mark absent values as status "missing". Preserve the
source page, table or figure in each item. Use SI values where possible and
record conversions in note. A visually plausible geometry is not an exact
physical reproduction: use fidelity "approximate" or "unsupported" honestly.
The category field must be exactly one of: geometry, mesh, boundary, material,
source, suppression, physics, monitor, run. Map computational domains to
geometry, ignition/burners to source, and computational cost to run.
Return JSON only, with no markdown fences.
"""


def _case(case_path: str) -> Path:
    return validate_case_path(case_path)


def _references(case: Path) -> tuple[list[str], list[str]]:
    manifest_path = case / REFERENCE_MANIFEST
    names: list[str] = []
    images: list[str] = []
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text())
        except json.JSONDecodeError as exc:
            raise HTTPException(500, f"invalid reference manifest: {manifest_path}") from exc
        for item in manifest.get("files", []):
            if item.get("name"):
                names.append(str(item["name"]))
            for visual in item.get("visuals", []):
                path = (case / str(visual)).resolve()
                if path.is_file() and path.is_relative_to(case):
                    images.append(str(path))
    return names, list(dict.fromkeys(images))


def _json_object(raw: str) -> dict:
    clean = raw.strip()
    if clean.startswith("```"):
        clean = clean.split("\n", 1)[-1]
        clean = clean.rsplit("```", 1)[0]
    try:
        value = json.loads(clean)
        return value if isinstance(value, dict) else {}
    except json.JSONDecodeError:
        start = clean.find("{")
        end = clean.rfind("}")
        if start < 0 or end <= start:
            return {}
        try:
            value = json.loads(clean[start:end + 1])
        except json.JSONDecodeError:
            return {}
        return value if isinstance(value, dict) else {}


def _normalize_specification(payload: dict) -> dict:
    category_aliases = {
        "computational_domain": "geometry",
        "domain": "geometry",
        "run_control": "run",
        "computational_cost": "run",
        "runtime": "run",
        "ignition": "source",
        "burner": "source",
        "initial_condition": "boundary",
        "boundary_condition": "boundary",
        "sprinkler": "suppression",
        "spray": "suppression",
        "measurement": "monitor",
        "diagnostic": "monitor",
    }
    allowed_categories = {
        "geometry", "mesh", "boundary", "material", "source",
        "suppression", "physics", "monitor", "run",
    }
    status_aliases = {
        "known": "confirmed",
        "reported": "confirmed",
        "unknown": "missing",
        "not_reported": "missing",
        "estimated": "inferred",
        "approximate": "assumed",
        "unsupported": "confirmed",
    }
    confidence_aliases = {
        "certain": "high",
        "moderate": "medium",
        "uncertain": "low",
    }
    normalized = dict(payload)
    parameters = []
    for raw_item in payload.get("parameters", []):
        if not isinstance(raw_item, dict):
            continue
        item = dict(raw_item)
        category = str(item.get("category") or "physics").strip().lower()
        category = category_aliases.get(category, category)
        item["category"] = category if category in allowed_categories else "physics"
        status = str(item.get("status") or "confirmed").strip().lower()
        if status in {"unsupported", "approximate"}:
            implementation_note = f"Implementation status reported by extraction: {status}."
            item["note"] = " ".join(filter(None, [
                str(item.get("note") or "").strip(),
                implementation_note,
            ]))
        item["status"] = status_aliases.get(status, status)
        confidence = str(item.get("confidence") or "medium").strip().lower()
        item["confidence"] = confidence_aliases.get(confidence, confidence)
        if item.get("name"):
            parameters.append(item)
    normalized["parameters"] = parameters
    return normalized


def _ensure_fidelity(
    spec: PaperSpecification,
    source_text: str,
    case: Path | None = None,
) -> PaperSpecification:
    searchable = " ".join([
        spec.title, spec.variant, spec.summary, source_text,
        *(item.name for item in spec.parameters),
    ]).lower()
    existing = {item.feature.lower() for item in spec.fidelity}

    def add(feature: str, status: str, reason: str, action: str) -> None:
        if feature.lower() not in existing:
            spec.fidelity.append(FidelityItem(
                feature=feature,
                status=status,
                reason=reason,
                recommended_action=action,
            ))
            existing.add(feature.lower())

    if any(token in searchable for token in (
        "reactive volume fraction", "rvf", "mixed-quenched", "re-ignition",
    )):
        add(
            "Reactive-volume-fraction flame extinction",
            "unsupported",
            "The installed stock OpenFOAM-v2206 fireFoam does not include the paper's modified RVF extinction/re-ignition model.",
            "Use an author-supplied FireFOAM branch or implement and compile an RVF combustion model before claiming quantitative extinction fidelity.",
        )
    if any(token in searchable for token in ("surface film", "thin film", "water film")):
        add(
            "Arbitrary-surface thermodynamic water film",
            "missing",
            "prepFoam can couple an existing compatible filmRegion but does not yet create one on arbitrary generated solids.",
            "Build and validate a mapped filmRegion on the selected wetted patches.",
        )
    built_inert_regions = []
    if case is not None:
        material_path = case / ".prepfoam_materials.json"
        try:
            assignments = json.loads(material_path.read_text()).get("assignments", [])
        except (OSError, json.JSONDecodeError):
            assignments = []
        built_inert_regions = [
            item for item in assignments
            if item.get("behaviour") == "inert_solid"
            and item.get("status") == "properties_written"
        ]
    if built_inert_regions:
        for item in spec.fidelity:
            if any(token in item.feature.lower() for token in (
                "effective enclosure-wall", "inert-solid", "conjugate",
            )):
                item.status = "approximate"
                item.reason = (
                    "prepFoam constructed one-dimensional conjugate inert-solid "
                    "regions and wrote the registered thermal properties. The "
                    "paper's through-thickness resolution and any multi-layer "
                    "construction still require case-specific fidelity checks."
                )
                item.recommended_action = (
                    "Run Prepare & Validate, inspect region meshes and compare "
                    "the achieved layer count with the paper before predictive use."
                )
        add(
            "One-dimensional inert-solid conjugate regions",
            "exact",
            "The case contains generated inert-solid regions with coupled gas/solid temperature fields and registered thermal properties.",
            "Retain the validation record and separately disclose any reduced through-thickness layer count.",
        )
    if any(token in searchable for token in ("cardboard", "corrugated", "wood pallet", "pyrolysis")):
        add(
            "Product-calibrated solid pyrolysis",
            "approximate",
            "The current material catalog contains editable one-step reactingOneDim baselines; paper-specific kinetics must be entered and provenance recorded.",
            "Map every Table material property, reaction order and heat term before predictive use.",
        )
    add(
        "Monitor CSV and statistical summaries",
        "exact",
        "prepFoam writes OpenFOAM function objects and collects their numeric outputs into CSV plus summary JSON without altering solver values.",
        "",
    )
    return spec


def _save(case: Path, specification: PaperSpecification) -> None:
    path = case / SPEC_FILE
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(json.dumps(
        specification.model_dump(mode="json"),
        ensure_ascii=False,
        indent=2,
    ) + "\n")
    temporary.replace(path)


def _validation_registry() -> dict:
    try:
        payload = json.loads(VALIDATION_TARGETS.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(500, f"invalid quantitative target registry: {VALIDATION_TARGETS}") from exc
    if not isinstance(payload.get("profiles"), dict):
        raise HTTPException(500, "quantitative target registry has no profiles")
    return payload


def _interpolate(rows: list[tuple[float, float]], target_time: float) -> float | None:
    if not rows or target_time < rows[0][0] or target_time > rows[-1][0]:
        return None
    for index, (time, value) in enumerate(rows):
        if math.isclose(time, target_time, rel_tol=0, abs_tol=1e-9):
            return value
        if time > target_time and index:
            left_time, left_value = rows[index - 1]
            fraction = (target_time - left_time) / (time - left_time)
            return left_value + fraction * (value - left_value)
    return rows[-1][1]


def _dataset_rows(case: Path, dataset_name: str, column_hint: str) -> tuple[list[tuple[float, float]], str]:
    summary_path = case / "postProcessing" / "prepFoamMonitorData" / "summary.json"
    if not summary_path.is_file():
        raise HTTPException(409, "Collect monitor outputs before quantitative comparison")
    try:
        summary = json.loads(summary_path.read_text())
    except json.JSONDecodeError as exc:
        raise HTTPException(500, f"invalid monitor summary: {summary_path}") from exc
    dataset = next(
        (item for item in summary.get("datasets", []) if item.get("name") == dataset_name),
        None,
    )
    if not dataset:
        return [], ""
    columns = [str(value) for value in dataset.get("columns", [])]
    hint = column_hint.lower()
    column = next((value for value in columns if hint == value.lower()), None)
    if column is None:
        token_matches = [
            value for value in columns
            if hint in {
                token.lower()
                for token in re.findall(r"[A-Za-z][A-Za-z0-9_]*", value)
            }
        ]
        column = token_matches[0] if len(token_matches) == 1 else None
    if column is None:
        contains_matches = [value for value in columns if hint in value.lower()]
        column = contains_matches[0] if len(contains_matches) == 1 else None
    if column is None:
        return [], ""
    csv_path = summary_path.parent / str(dataset.get("csv") or "")
    if not csv_path.is_file():
        return [], column
    rows: list[tuple[float, float]] = []
    with csv_path.open(newline="") as stream:
        for row in csv.DictReader(stream):
            try:
                time = float(row["time"])
                value = float(row[column])
            except (KeyError, TypeError, ValueError):
                continue
            if math.isfinite(time) and math.isfinite(value):
                rows.append((time, value))
    return sorted(dict(rows).items()), column


def _event_values(case: Path, series: dict[str, list[tuple[float, float]]]) -> dict[str, float]:
    values: dict[str, float] = {}
    total_hrr = series.get("total_hrr", [])
    if total_hrr:
        values["peak_suppressed_hrr"] = max(value for _, value in total_hrr)
        values["nominal_hrr"] = max(value for _, value in total_hrr)
        peak = values["nominal_hrr"]
        spray_start = 210.0
        for index, (time, value) in enumerate(total_hrr):
            if time < spray_start or value > max(0.01 * peak, 1000.0):
                continue
            if all(later <= max(0.01 * peak, 1000.0) for _, later in total_hrr[index:]):
                values["model_extinction_3cm"] = time
                break
    metadata_path = case / ".viscfd_metadata.json"
    try:
        metadata = json.loads(metadata_path.read_text()) if metadata_path.is_file() else {}
    except json.JSONDecodeError:
        metadata = {}
    activations = []
    for head in ((metadata.get("workflow") or {}).get("suppression") or {}).get("sprinklers", []):
        if not head.get("enabled", True):
            continue
        time = head.get("triggered_activation_time")
        if time is None:
            time = head.get("predicted_activation_time")
        if time is None and head.get("activation_mode") == "scheduled":
            time = head.get("activation_time")
        if isinstance(time, (int, float)):
            activations.append(float(time))
    activations.sort()
    if activations:
        values["first_sprinkler_activation"] = activations[0]
    if len(activations) > 1:
        values["second_sprinkler_activation"] = activations[1]
    return values


def _reset_case_results(case: Path) -> list[str]:
    removed = []
    for path in list(case.iterdir()):
        numeric_time = False
        if path.is_dir():
            try:
                numeric_time = float(path.name) > 0
            except ValueError:
                numeric_time = False
        if numeric_time or path.name.startswith("processor") or path.name in {"VTK", "postProcessing"}:
            shutil.rmtree(path)
            removed.append(path.name)
        elif path.is_file() and any(path.name.startswith(prefix) for prefix in (
            "log.solver", "log.prepareValidate", "log.foamToVTK",
            "log.postProcess", "log.setFields",
        )):
            path.unlink()
            removed.append(path.name)
    return sorted(removed)


def _replace_entry(text: str, name: str, value: str) -> str:
    updated, count = re.subn(
        rf"(?m)^(\s*{re.escape(name)}\s+)[^;]+;",
        rf"\g<1>{value};",
        text,
        count=1,
    )
    if not count:
        raise HTTPException(422, f"OpenFOAM entry is missing: {name}")
    return updated


def _write_combustion(case: Path, cedc: float = 4.0) -> None:
    (case / "constant" / "combustionProperties").write_text(f"""\
FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      combustionProperties;
}}

combustionModel  EDM;

EDMCoeffs
{{
    semiImplicit    no;
    Cd              1;
    CEDC            {cedc:g};
}}

active  on;

// ************************************************************************* //
""")


def _write_rack_turbulence(case: Path) -> None:
    (case / "constant" / "turbulenceProperties").write_text("""\
FoamFile
{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      turbulenceProperties;
}

simulationType LES;

LES
{
    LESModel        kEqn;
    delta           cubeRootVol;
    turbulence      on;
    printCoeffs     on;
    Ce              1.048;

    kEqnCoeffs
    {
        Ck          0.03;
    }

    cubeRootVolCoeffs
    {
        deltaCoeff  1;
    }
}

// ************************************************************************* //
""")


def _write_dynamic_lagrangian(case: Path) -> None:
    (case / "constant" / "turbulenceProperties").write_text("""\
FoamFile
{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      turbulenceProperties;
}

simulationType LES;

LES
{
    LESModel        dynamicLagrangian;
    delta           cubeRootVol;
    turbulence      on;
    printCoeffs     on;
    Ce              1.048;

    dynamicLagrangianCoeffs
    {
        theta       1.5;
        filter      simple;
    }

    cubeRootVolCoeffs
    {
        deltaCoeff  1;
    }
}

// ************************************************************************* //
""")
    k_path = case / "0" / "k"
    if not k_path.is_file():
        raise HTTPException(422, "0/k is required to derive dynamic-Lagrangian fields")
    template = k_path.read_text()
    for field, initial in (("flm", "1e-12"), ("fmm", "1e-10")):
        text = re.sub(r"(?m)^\s*object\s+\w+\s*;", f"    object      {field};", template, count=1)
        text = re.sub(r"(?m)^\s*dimensions\s+[^;]+;", "dimensions      [0 4 -4 0 0 0 0];", text, count=1)
        text = re.sub(r"(?m)^\s*internalField\s+[^;]+;", f"internalField   uniform {initial};", text, count=1)
        (case / "0" / field).write_text(text)

    solution_path = case / "system" / "fvSolution"
    solution = solution_path.read_text()
    solution = solution.replace("(U|Yi|k|h)", "(U|Yi|k|h|flm|fmm)")
    solution = solution.replace("(U|k).*", "(U|k|flm|fmm).*")
    solution_path.write_text(solution)

    schemes_path = case / "system" / "fvSchemes"
    schemes = schemes_path.read_text()
    if "div(phi,flm)" not in schemes:
        anchor = re.search(r"(?m)^\s*div\(phi,k\)[^;]+;", schemes)
        if not anchor:
            raise HTTPException(422, "fvSchemes has no div(phi,k) anchor")
        addition = "\n    div(phi,flm)    Gauss limitedLinear 1;\n    div(phi,fmm)    Gauss limitedLinear 1;"
        schemes = schemes[:anchor.end()] + addition + schemes[anchor.end():]
    schemes_path.write_text(schemes)


def _write_propane_chemistry(case: Path) -> None:
    tutorial = Path(
        settings.prepfoam_openfoam_root
    ) / "tutorials/combustion/fireFoam/LES/flameSpreadWaterSuppressionPanel/constant"
    for name in ("thermophysicalProperties", "thermo.compressibleGas", "reactions"):
        source = tutorial / name
        if not source.is_file():
            raise HTTPException(500, f"OpenFOAM propane reference is missing: {source}")
        shutil.copy2(source, case / "constant" / name)
    radiation_source = tutorial / "radiationProperties"
    shutil.copy2(radiation_source, case / "constant" / "radiationProperties")

    for zero_name in ("0", "0.orig"):
        zero = case / zero_name
        methane = zero / "CH4"
        if not methane.is_file():
            continue
        propane = methane.read_text().replace("object      CH4;", "object      C3H8;")
        (zero / "C3H8").write_text(propane)
        methane.unlink()

    for relative in ("system/fvSchemes", "system/fvSolution", "constant/fvOptions"):
        path = case / relative
        if path.is_file():
            path.write_text(path.read_text().replace("CH4", "C3H8"))

    for relative in (".prepfoam_sources.json", ".viscfd_metadata.json"):
        path = case / relative
        if not path.is_file():
            continue
        try:
            payload = json.loads(path.read_text())
        except json.JSONDecodeError:
            continue
        sources = (
            payload.get("sources")
            if path.name == ".prepfoam_sources.json"
            else (payload.get("workflow") or {}).get("sources")
        )
        for source in sources or []:
            source["fuel_species"] = "C3H8"
            source["note"] = (
                "Paper burner is 685 kW propane. prepFoam injects matched rho and C3H8 "
                "mass into a resolved volume plus a 1 kW pilot; this is a conservative "
                "volumetric inlet approximation, while the paper-specific RVF extinction "
                "closure remains unavailable."
            )
        rendered = json.dumps(payload, ensure_ascii=False, indent=2)
        rendered = rendered.replace('"fuel_species": "CH4"', '"fuel_species": "C3H8"')
        rendered = rendered.replace("CH4 volumetric fuel-source surrogate", "C3H8 propane fuel source")
        path.write_text(rendered + "\n")


def _patch_control_for_paper(
    case: Path,
    end_time: float,
    write_interval: float,
    *,
    max_co: float,
    max_di: float,
    max_delta_t: float,
) -> None:
    path = case / "system" / "controlDict"
    text = path.read_text()
    for name, value in (
        ("startFrom", "startTime"),
        ("startTime", "0"),
        ("endTime", f"{end_time:g}"),
        ("writeControl", "adjustableRunTime"),
        ("writeInterval", f"{write_interval:g}"),
        ("purgeWrite", "0"),
        ("maxCo", f"{max_co:g}"),
        ("maxDi", f"{max_di:g}"),
        ("maxDeltaT", f"{max_delta_t:g}"),
    ):
        try:
            text = _replace_entry(text, name, value)
        except HTTPException:
            if name == "maxDi":
                text = text.rstrip() + f"\n{name} {value};\n"
            else:
                raise
    path.write_text(text)


def _update_source_duration(case: Path, duration: float, fuel: str | None = None) -> None:
    metadata_paths = (case / ".prepfoam_sources.json", case / ".viscfd_metadata.json")
    for path in metadata_paths:
        if not path.is_file():
            continue
        try:
            payload = json.loads(path.read_text())
        except json.JSONDecodeError:
            continue
        sources = payload.get("sources") if path.name == ".prepfoam_sources.json" else (payload.get("workflow") or {}).get("sources")
        for source in sources or []:
            source["duration"] = duration
            if fuel:
                source["fuel_species"] = fuel
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    options = case / "constant" / "fvOptions"
    if options.is_file():
        text = re.sub(r"(?m)^(\s*duration\s+)[^;]+;", rf"\g<1>{duration:g};", options.read_text())
        options.write_text(text)


def _configure_profile_suppression(case: Path, profile_id: str) -> dict:
    metadata_path = case / ".viscfd_metadata.json"
    try:
        metadata = json.loads(metadata_path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(422, "Case workflow metadata is required for paper suppression setup") from exc
    workflow = metadata.setdefault("workflow", {})
    suppression = workflow.get("suppression") or {"enabled": True, "sprinklers": []}
    existing = suppression.get("sprinklers") or []
    if not existing:
        raise HTTPException(422, "The paper profile requires at least one sprinkler/nozzle template")
    film_ready = (
        (case / "constant" / "filmRegion" / "polyMesh" / "points").is_file()
        and (case / "constant" / "surfaceFilmProperties").is_file()
    )

    if profile_id == "ren2017_rack_2x6x5_suppression":
        activation_times = [61, 119, 122, 125, 126, 140, 142, 150, 151, 178, 179, 182, 190, 210, 210]
        heads = []
        for index, (x, y) in enumerate(
            (x, y) for x in (-6.10, -3.05, 0.0, 3.05, 6.10) for y in (-3.05, 0.0, 3.05)
        ):
            head = dict(existing[min(index, len(existing) - 1)])
            head.update({
                "name": f"rack_sprinkler_{index + 1:02d}",
                "position": [x, y, 10.58],
                "activation_mode": "scheduled",
                "activation_time": activation_times[index],
                "predicted_activation_time": None,
                "triggered_activation_time": None,
                "duration": 350 - activation_times[index],
                "parcels_per_injector": max(100, round(1000 * (350 - activation_times[index]))),
                "profile_provenance": "Ren et al. (2017) Fig. 14 activation map; scheduled baseline with 1,000 computational parcels/s/head (30x cost reduction from the reported 30,000/s)",
            })
            heads.append(head)
        suppression.update({"enabled": True, "surface_film": film_ready, "wall_interaction": "stick", "sprinklers": heads})
    else:
        heads = []
        for head in existing:
            item = dict(head)
            item.update({
                "activation_mode": "scheduled",
                "activation_time": 210.0,
                "predicted_activation_time": None,
                "triggered_activation_time": None,
                "duration": 90.0,
                "mass_flow_rate": 0.418 / 9.0,
                "injection_velocity": 80.0,
                "volume_median_diameter": 88e-6,
                "droplet_min_diameter": 30.8e-6,
                "droplet_mean_diameter": 88e-6,
                "droplet_max_diameter": 264e-6,
                "parcels_per_injector": 45000,
                "profile_provenance": "Ren et al. full-scale 41.4 bar case: total 0.418 kg/s, Dv50 88 µm, 80 m/s; 500 computational parcels/s/head cost-scaled sampling",
            })
            heads.append(item)
        suppression.update({"enabled": True, "surface_film": film_ready, "wall_interaction": "stick", "sprinklers": heads})

    workflow["suppression"] = suppression
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n")
    from api.solver import SuppressionConfig, _persist_suppression, _write_water_suppression
    validated = SuppressionConfig.model_validate(suppression)
    _write_water_suppression(case, validated)
    _persist_suppression(case, validated)
    return {"heads": len(heads), "surface_film": film_ready, "wall_interaction": "stick"}


def _configure_profile_monitors(case: Path, profile_id: str) -> dict:
    path = case / ".prepfoam_monitors.json"
    try:
        payload = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(422, "Paper profile requires saved monitor definitions") from exc
    monitors = payload.get("monitors") or {}
    monitors.setdefault("derived_fields", [])
    if profile_id == "ren2026_water_mist_685kw":
        monitors["derived_fields"] = [{
            "name": "O2_dry",
            "expression": "O2/(1-H2O)",
            "dimensions": "[0 0 0 0 0 0 0]",
        }]
        for monitor in monitors.get("volume_monitors", []):
            if monitor.get("name") in {"total_HRR", "species_mass"}:
                monitor.update({
                    "region_type": "box",
                    "region_name": "",
                    "box_min": [-1.83, -1.83, 0.0],
                    "box_max": [1.83, 1.83, 3.66],
                })
        for probe in monitors.get("probes", []):
            fields = list(probe.get("fields") or [])
            if "O2_dry" not in fields:
                fields.append("O2_dry")
            probe["fields"] = fields
    from api.monitor import ApplyRequest, apply_monitors
    result = apply_monitors(ApplyRequest.model_validate({
        "case_path": str(case),
        "monitors": monitors,
    }))
    return {
        "cross_sections": result.n_cross_sections,
        "volume_monitors": result.n_volume_monitors,
        "derived_fields": result.n_derived_fields,
        "probes": result.n_probes,
    }


def _stabilise_water_mist_energy(case: Path) -> None:
    schemes = case / "system" / "fvSchemes"
    text = schemes.read_text()
    if re.search(r"(?m)^\s*h\s+upwind\s*;", text):
        scheme_count = 1
    else:
        text, scheme_count = re.subn(
            r"(?m)^(\s*h\s+)limitedLinear\s+1\s*;",
            r"\1upwind;",
            text,
            count=1,
        )
    if scheme_count != 1:
        raise HTTPException(422, "Could not locate the gas enthalpy convection scheme")
    schemes.write_text(text)

    solution = case / "system" / "fvSolution"
    text = solution.read_text()
    text, relaxation_count = re.subn(
        r'(?m)^(\s*"\([^"\n]*\|h\)[^"\n]*"\s+)1\s*;',
        r"\g<1>0.7;",
        text,
        count=1,
    )
    if relaxation_count != 1 and not re.search(
        r'(?m)^\s*"\([^"\n]*\|h\)[^"\n]*"\s+0\.7\s*;', text
    ):
        raise HTTPException(422, "Could not locate the gas enthalpy relaxation entry")
    solution.write_text(text)

    options = case / "constant" / "fvOptions"
    text = options.read_text() if options.is_file() else ""
    begin = "// PREPFOAM PAPER TEMPERATURE BOUNDS BEGIN"
    end = "// PREPFOAM PAPER TEMPERATURE BOUNDS END"
    block = f"""{begin}
prepFoamGasTemperatureBounds
{{
    type            limitTemperature;
    active          yes;
    selectionMode   all;
    min             250;
    max             4000;
}}
{end}"""
    if begin not in text:
        text = re.sub(
            r"(?ms)^prepFoamGasTemperatureBounds\s*\{.*?^\}\s*",
            "",
            text,
        )
    if begin in text and end in text:
        text = text.split(begin, 1)[0].rstrip() + "\n\n" + block + "\n" + text.split(end, 1)[1].lstrip("\n")
    else:
        text = text.rstrip() + "\n\n" + block + "\n"
    options.write_text(text)


def _write_rack_solid_ignition(case: Path) -> dict:
    region = "cardboardRegion"
    if not (case / "constant" / region / "polyMesh" / "points").is_file():
        raise HTTPException(422, "Rack quantitative profile requires cardboardRegion")
    target = case / "system" / region / "setFieldsDict"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("""FoamFile
{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      setFieldsDict;
}

// PREPFOAM PAPER SOLID IGNITION
defaultFieldValues
(
    volScalarFieldValue T 300
);

regions
(
    boxToCell
    {
        box (-0.75 -1.25 0.15) (0.75 -0.25 0.75);
        fieldValues
        (
            volScalarFieldValue T 450
        );
    }
);
""")
    return {
        "region": region,
        "temperature": 450.0,
        "box_min": [-0.75, -1.25, 0.15],
        "box_max": [0.75, -0.25, 0.75],
        "provenance": "Cost-scaled local solid preheat between the outer bottom third/fourth cartons; numerical ignition surrogate, not a reported paper input.",
    }


def _prepare_profile(case: Path, profile_id: str, reset_results: bool) -> dict:
    if not (case / "constant" / "polyMesh" / "points").is_file():
        raise HTTPException(422, "A generated OpenFOAM mesh is required")
    removed = _reset_case_results(case) if reset_results else []
    numeric_times = [
        path.name for path in case.iterdir() if path.is_dir()
        and re.fullmatch(r"(?:0|[1-9]\d*)(?:\.\d+)?", path.name)
        and float(path.name) > 0
    ]
    if numeric_times:
        raise HTTPException(409, "Existing result times would be inconsistent; enable reset_results")

    _write_combustion(case, 4.0)
    limitations = []
    if profile_id == "ren2017_rack_2x6x5_suppression":
        _write_rack_turbulence(case)
        radiation = case / "constant" / "radiationProperties"
        if radiation.is_file():
            text = radiation.read_text()
            text = re.sub(r"(?m)^(\s*EhrrCoeff\s+)[^;]+;", r"\g<1>0.22;", text)
            radiation.write_text(text)
        _patch_control_for_paper(
            case, 350.0, 1.0, max_co=0.3, max_di=0.1, max_delta_t=0.005,
        )
        _update_source_duration(case, 350.0)
        solid_ignition = _write_rack_solid_ignition(case)
        suppression = _configure_profile_suppression(case, profile_id)
        monitors = _configure_profile_monitors(case, profile_id)
        limitations.append("The stock EDM is the closest available implementation of the paper's EDC-style infinitely-fast mixing closure.")
        limitations.append("A 450 K localized cardboard preheat is used to couple ignition directly into the coarse solid region; its extent requires sensitivity testing.")
    elif profile_id == "ren2026_water_mist_685kw":
        _write_propane_chemistry(case)
        _write_dynamic_lagrangian(case)
        _patch_control_for_paper(
            case, 300.0, 1.0, max_co=0.1, max_di=0.1, max_delta_t=0.0005,
        )
        _stabilise_water_mist_energy(case)
        _update_source_duration(case, 300.0, "C3H8")
        suppression = _configure_profile_suppression(case, profile_id)
        monitors = _configure_profile_monitors(case, profile_id)
        solid_ignition = None
        limitations.append("The author-modified RVF extinction and delayed re-ignition model is unavailable in stock OpenFOAM-v2206; EDM CEDC=4 remains a runnable non-predictive fallback for extinction.")
        limitations.append("The 685 kW burner uses matched rho+C3H8 volumetric mass injection and a 1 kW pilot, not a geometrically resolved propane inlet patch.")
    else:
        raise HTTPException(404, f"unknown quantitative validation profile: {profile_id}")

    physics_path = case / ".prepfoam_physics.json"
    try:
        physics = json.loads(physics_path.read_text()) if physics_path.is_file() else {}
    except json.JSONDecodeError:
        physics = {}
    physics["paper_validation"] = {
        "profile_id": profile_id,
        "target_registry": str(VALIDATION_TARGETS),
        "limitations": limitations,
        "suppression": suppression,
        "monitors": monitors,
        "solid_ignition": solid_ignition,
        "results_invalidated": bool(removed),
    }
    physics_path.write_text(json.dumps(physics, ensure_ascii=False, indent=2) + "\n")
    return {
        "prepared": True,
        "profile_id": profile_id,
        "case_path": str(case),
        "removed_outputs": removed,
        "limitations": limitations,
        "physics_metadata": str(physics_path),
    }


@router.post("/extract", response_model=PaperSpecification)
def extract_specification(
    req: ExtractRequest,
    x_llm_provider: str | None = Header(default=None),
    x_llm_model: str | None = Header(default=None),
    x_llm_reasoning: str | None = Header(default=None),
    x_llm_fast: bool = Header(default=False),
) -> PaperSpecification:
    case = _case(req.case_path)
    names, images = _references(case)
    reference_text = (
        (case / REFERENCE_CONTEXT).read_text(errors="replace")
        if (case / REFERENCE_CONTEXT).is_file() else ""
    )
    if not names and not reference_text:
        raise HTTPException(422, "No persisted AI Freeform references were found for this case.")
    product_context = PRODUCT_CONTEXT.read_text(errors="replace") if PRODUCT_CONTEXT.is_file() else ""
    user = "\n\n".join(filter(None, [
        f"Requested title: {req.title}" if req.title else "",
        f"Human instructions:\n{req.prompt}" if req.prompt else "",
        f"Reference filenames:\n" + "\n".join(f"- {name}" for name in names),
        f"Extracted document text:\n{reference_text[:80_000]}",
        f"Current prepFoam capability context:\n{product_context[:20_000]}",
    ]))
    provider = get_provider(x_llm_provider)
    try:
        raw = provider.complete(
            SPECIFICATION_PROMPT,
            [ChatMessage(role="user", content=user)],
            timeout=420,
            cancel_key=f"paper:{case.name}",
            model=x_llm_model,
            reasoning_effort=x_llm_reasoning,
            fast_mode=x_llm_fast,
            image_paths=images if provider.name == "codex" else None,
        )
    except Exception as exc:
        raise HTTPException(502, f"paper specification extraction failed: {exc}") from exc
    parsed = _normalize_specification(_json_object(raw))
    if not parsed:
        raise HTTPException(502, "paper specification extraction returned invalid JSON")
    if not parsed.get("title"):
        parsed["title"] = req.title or case.name
    parsed["references"] = names
    try:
        spec = PaperSpecification.model_validate(parsed)
    except ValueError as exc:
        raise HTTPException(502, f"invalid paper specification: {exc}") from exc
    spec = _ensure_fidelity(spec, reference_text, case)
    _save(case, spec)
    return spec


@router.get("/specification", response_model=PaperSpecification)
def read_specification(case_path: str) -> PaperSpecification:
    case = _case(case_path)
    path = case / SPEC_FILE
    if not path.is_file():
        raise HTTPException(404, "No paper specification has been extracted for this case.")
    try:
        return PaperSpecification.model_validate_json(path.read_text())
    except ValueError as exc:
        raise HTTPException(500, f"invalid paper specification: {path}") from exc


@router.put("/specification", response_model=PaperSpecification)
def save_specification(req: SaveRequest) -> PaperSpecification:
    case = _case(req.case_path)
    _save(case, req.specification)
    return req.specification


@router.get("/validation-profiles")
def validation_profiles() -> dict:
    registry = _validation_registry()
    return {
        "schema_version": registry.get("schema_version", 1),
        "profiles": [
            {
                "id": profile_id,
                "title": profile.get("title", profile_id),
                "variant": profile.get("variant", ""),
                "reference": profile.get("reference", ""),
                "required_models": profile.get("required_models", []),
                "series_count": len(profile.get("series", [])),
                "event_count": len(profile.get("events", [])),
            }
            for profile_id, profile in registry["profiles"].items()
        ],
    }


@router.post("/prepare-quantitative-profile")
def prepare_quantitative_profile(req: PrepareQuantitativeRequest) -> dict:
    registry = _validation_registry()
    if req.profile_id not in registry["profiles"]:
        raise HTTPException(404, f"unknown quantitative validation profile: {req.profile_id}")
    return _prepare_profile(_case(req.case_path), req.profile_id, req.reset_results)


@router.post("/compare")
def compare_quantitative_results(req: CompareRequest) -> dict:
    case = _case(req.case_path)
    profile = _validation_registry()["profiles"].get(req.profile_id)
    if profile is None:
        raise HTTPException(404, f"unknown quantitative validation profile: {req.profile_id}")

    comparisons = []
    raw_series: dict[str, list[tuple[float, float]]] = {}
    for target in profile.get("series", []):
        rows, column = _dataset_rows(
            case,
            str(target.get("dataset") or ""),
            str(target.get("column_contains") or ""),
        )
        target_id = str(target.get("id") or "series")
        raw_series[target_id] = rows
        samples = []
        squared_errors = []
        relative_errors = []
        tolerance = float(target.get("uncertainty_fraction") or 0)
        within = 0
        for time, expected in target.get("points", []):
            actual = _interpolate(rows, float(time))
            if actual is None:
                continue
            expected = float(expected)
            error = actual - expected
            squared_errors.append(error * error)
            scale = max(abs(expected), max((abs(value) for _, value in target.get("points", [])), default=1.0) * 0.01)
            relative = abs(error) / scale
            relative_errors.append(relative)
            accepted = relative <= tolerance
            within += int(accepted)
            samples.append({
                "time": float(time),
                "target": expected,
                "actual": actual,
                "error": error,
                "relative_error": relative,
                "within_uncertainty": accepted,
            })
        target_range = max(
            (abs(float(value)) for _, value in target.get("points", [])),
            default=0.0,
        )
        rmse = math.sqrt(sum(squared_errors) / len(squared_errors)) if squared_errors else None
        comparisons.append({
            "id": target_id,
            "label": target.get("label", target_id),
            "unit": target.get("unit", ""),
            "source": target.get("source", ""),
            "dataset": target.get("dataset", ""),
            "column": column,
            "available_time_range": [rows[0][0], rows[-1][0]] if rows else [],
            "target_points": len(target.get("points", [])),
            "compared_points": len(samples),
            "coverage": len(samples) / max(len(target.get("points", [])), 1),
            "rmse": rmse,
            "normalized_rmse": rmse / target_range if rmse is not None and target_range > 0 else None,
            "mean_relative_error": sum(relative_errors) / len(relative_errors) if relative_errors else None,
            "within_uncertainty_fraction": within / len(samples) if samples else None,
            "samples": samples,
        })

    observed_events = _event_values(case, raw_series)
    events = []
    for event in profile.get("events", []):
        event_id = str(event.get("id") or "event")
        target_value = float(event.get("target"))
        actual = observed_events.get(event_id)
        events.append({
            **event,
            "actual": actual,
            "error": actual - target_value if actual is not None else None,
            "relative_error": abs(actual - target_value) / max(abs(target_value), 1e-12) if actual is not None else None,
        })

    missing_models = [
        model for model in profile.get("required_models", [])
        if str(model.get("status", "")).startswith("unsupported")
    ]
    approximate_models = [
        model for model in profile.get("required_models", [])
        if str(model.get("status", "")) != "available"
    ]
    compared = [item for item in comparisons if item["compared_points"]]
    mean_coverage = sum(item["coverage"] for item in comparisons) / max(len(comparisons), 1)
    error_values = [
        item["normalized_rmse"] for item in compared
        if item["normalized_rmse"] is not None
    ]
    mean_error = sum(error_values) / max(len(error_values), 1)
    if missing_models:
        claim_level = "physics-incomplete engineering approximation"
    elif mean_coverage < 0.8:
        claim_level = "partial quantitative run"
    elif mean_error > 0.2:
        claim_level = "quantitative reproduction not achieved"
    elif approximate_models:
        claim_level = "candidate engineering reproduction"
    else:
        claim_level = "candidate quantitative reproduction"
    payload = {
        "schema_version": 1,
        "case_name": case.name,
        "case_path": str(case),
        "profile_id": req.profile_id,
        "title": profile.get("title", req.profile_id),
        "reference": profile.get("reference", ""),
        "time_basis": profile.get("time_basis", ""),
        "required_models": profile.get("required_models", []),
        "unsupported_required_models": missing_models,
        "approximate_or_conditional_models": approximate_models,
        "series": comparisons,
        "events": events,
        "summary": {
            "series_available": len(compared),
            "series_total": len(comparisons),
            "mean_coverage": mean_coverage,
            "mean_normalized_rmse": mean_error,
            "claim_level": claim_level,
        },
    }
    report_path = case / QUANTITATIVE_REPORT
    report_path.write_text(json.dumps(payload, indent=2) + "\n")
    return {**payload, "report_path": str(report_path)}
