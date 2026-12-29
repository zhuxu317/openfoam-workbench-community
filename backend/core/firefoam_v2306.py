"""Static FM FireFOAM v2306 bundle and multi-region readiness audit."""

from __future__ import annotations

import json
import hashlib
import re
from pathlib import Path
from typing import Any

from core.solvers import FM_CHARRING_RACK_BUNDLE
from core.solvers import FM_V2306_TUTORIAL


REQUIRED_MODEL_TOKENS = {
    "0/U": (
        "pyrolysisVelocityCoupled",
        "hocVirgin",
        "hocChar",
        "charring",
    ),
    "0/T": (
        "filmPyrolysisTemperatureCoupledFF",
        "filmRegion",
    ),
    "constant/pyrolysisZones": (
        "reactingOneDimFF",
        "filmCoupled",
        "region",
    ),
    "constant/surfaceFilmProperties": (
        "thermoSingleLayer",
        "filmRegion",
    ),
}

REQUIRED_FILM_FIELDS = ("Tf", "Twf", "Uf", "charFrac", "deltaf", "omega", "p", "qemPyro")
PHYSICS_ZONE_TYPES = (
    "ignitor_inlet",
    "gas_solid_interface",
    "flame_spread_path",
    "fire_plume",
    "spray_cone",
    "film_receiver",
)
MESH_PLAN_PATH = ".prepfoam/physics-mesh-plan.json"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _check(checks: list[dict[str, Any]], name: str, passed: bool, detail: Any) -> None:
    checks.append({"name": name, "passed": passed, "detail": detail})


def _mesh_cells(log_path: Path) -> int | None:
    if not log_path.is_file():
        return None
    values = re.findall(r"(?m)^\s*cells:\s+(\d+)\s*$", _read(log_path))
    return int(values[-1]) if values else None


def _boundary_patches(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    text = _read(path)
    rows: dict[str, dict[str, Any]] = {}
    for match in re.finditer(r"(?m)^\s*([A-Za-z_][A-Za-z0-9_]*)\s*\{", text):
        start = text.find("{", match.start())
        depth = 0
        end = -1
        for index in range(start, len(text)):
            if text[index] == "{":
                depth += 1
            elif text[index] == "}":
                depth -= 1
                if depth == 0:
                    end = index
                    break
        if end < 0:
            continue
        block = text[start + 1:end]
        n_faces = re.search(r"\bnFaces\s+(\d+)\s*;", block)
        patch_type = re.search(r"\btype\s+([^;\s]+)\s*;", block)
        sample_region = re.search(r"\bsampleRegion\s+([^;\s]+)\s*;", block)
        sample_patch = re.search(r"\bsamplePatch\s+([^;\s]+)\s*;", block)
        start_face = re.search(r"\bstartFace\s+(\d+)\s*;", block)
        if n_faces:
            rows[match.group(1)] = {
                "type": patch_type.group(1) if patch_type else "",
                "n_faces": int(n_faces.group(1)),
                "sample_region": sample_region.group(1) if sample_region else "",
                "sample_patch": sample_patch.group(1) if sample_patch else "",
                "start_face": int(start_face.group(1)) if start_face else None,
            }
    return rows


def _region_boundaries(case: Path) -> dict[str, dict[str, dict[str, Any]]]:
    regions = {"region0": _boundary_patches(case / "constant/polyMesh/boundary")}
    for boundary in sorted((case / "constant").glob("*/polyMesh/boundary")):
        region = boundary.parent.parent.name
        regions[region] = _boundary_patches(boundary)
    return regions


def surface_film_interface_audit(case: Path) -> dict[str, Any]:
    regions = _region_boundaries(case)
    gas = regions.get("region0", {})
    film = regions.get("filmRegion", {})
    film_mapped = {
        name: row
        for name, row in film.items()
        if row["type"] == "mappedWall" and row["sample_region"] == "region0"
    }
    rows = []
    for film_patch, film_row in film_mapped.items():
        carrier_patch = film_row["sample_patch"]
        carrier = gas.get(carrier_patch)
        solid_region = carrier.get("sample_region", "") if carrier else ""
        solid_patch = carrier.get("sample_patch", "") if carrier else ""
        has_solid_relation = bool(
            carrier
            and carrier["type"] == "mappedWall"
            and solid_region not in {"", "region0", "filmRegion"}
            and solid_patch
        )
        solid = regions.get(solid_region, {}).get(solid_patch) if has_solid_relation else None
        carrier_faces = carrier["n_faces"] if carrier else None
        solid_faces = solid["n_faces"] if solid else None
        film_faces = film_row["n_faces"]
        carrier_match = carrier_faces == film_faces
        solid_match = bool(
            has_solid_relation
            and solid
            and solid_faces == carrier_faces == film_faces
        )
        solid_reciprocal = bool(
            solid
            and solid.get("sample_region") in {"", "region0"}
            and solid.get("sample_patch") in {"", carrier_patch}
        )
        rows.append({
            "film_patch": film_patch,
            "film_faces": film_faces,
            "carrier_patch": carrier_patch,
            "carrier_faces": carrier_faces,
            "carrier_match": carrier_match,
            "solid_region": solid_region or None,
            "solid_patch": solid_patch or None,
            "solid_faces": solid_faces,
            "solid_relation_declared": has_solid_relation,
            "solid_match": solid_match if has_solid_relation else None,
            "solid_reciprocal": solid_reciprocal if has_solid_relation else None,
        })
    declared_solid_rows = [row for row in rows if row["solid_relation_declared"]]
    carrier_complete = bool(rows) and all(row["carrier_match"] for row in rows)
    three_way_complete = bool(declared_solid_rows) and all(
        row["solid_match"] and row["solid_reciprocal"]
        for row in declared_solid_rows
    )
    return {
        "interfaces": rows,
        "carrier_complete": carrier_complete,
        "solid_relations_declared": len(declared_solid_rows),
        "three_way_complete": three_way_complete,
        "pending_solid_coupling": carrier_complete and not declared_solid_rows,
        "film_mapped_faces": sum(row["film_faces"] for row in rows),
        "carrier_source_faces": sum(int(row["carrier_faces"] or 0) for row in rows),
    }


def _mapped_interfaces(case: Path) -> dict[str, Any]:
    regions = _region_boundaries(case)
    gas = regions.get("region0", {})
    film = regions.get("filmRegion", {})
    gas_mapped = {name: row for name, row in gas.items() if row["type"] == "mappedWall"}
    film_mapped = {name: row for name, row in film.items() if row["type"] == "mappedWall"}
    pairs = []
    for name, source in gas_mapped.items():
        target_name = source["sample_patch"]
        target_region = source["sample_region"]
        target = regions.get(target_region, {}).get(target_name)
        pairs.append({
            "gas_patch": name,
            "solid_region": target_region,
            "solid_patch": target_name,
            "gas_faces": source["n_faces"],
            "solid_faces": target["n_faces"] if target else None,
            "matching_faces": bool(target and target["n_faces"] == source["n_faces"]),
            "reciprocal": bool(
                target
                and target.get("sample_region") in {"region0", ""}
                and target.get("sample_patch") in {name, ""}
            ),
        })
    film_interfaces = surface_film_interface_audit(case)
    return {
        "gas": gas,
        "solids": {
            name: patches
            for name, patches in regions.items()
            if name not in {"region0", "filmRegion"}
        },
        "film": film,
        "gas_solid_pairs": pairs,
        "film_mapped_patches": film_mapped,
        "film_interfaces": film_interfaces,
        "complete": bool(pairs) and all(row["matching_faces"] and row["reciprocal"] for row in pairs),
    }


def _runtime_mapping(case: Path) -> dict[str, Any]:
    for name in (
        "log.checkMesh.surfaceFilm.allRegions",
        "log.prepareValidate.txt",
        "log.fireFoam",
        "log.solver.txt",
    ):
        path = case / name
        if not path.is_file():
            continue
        text = _read(path)
        source = re.findall(
            r"AMI: Patch source sum\(weights\) min:([0-9.eE+-]+) max:([0-9.eE+-]+) average:([0-9.eE+-]+)",
            text,
        )
        target = re.findall(
            r"AMI: Patch target sum\(weights\) min:([0-9.eE+-]+) max:([0-9.eE+-]+) average:([0-9.eE+-]+)",
            text,
        )
        if not source or not target:
            continue
        source_rows = [[float(value) for value in row] for row in source]
        target_rows = [[float(value) for value in row] for row in target]
        source_values = source_rows[-1]
        target_values = target_rows[-1]
        finite_unit_weights = all(
            abs(value - 1.0) <= 1.0e-6
            for row in source_rows + target_rows
            for value in row
        )
        return {
            "available": True,
            "log": str(path),
            "source_min_max_average": source_values,
            "target_min_max_average": target_values,
            "all_source_min_max_average": source_rows,
            "all_target_min_max_average": target_rows,
            "finite_unit_weights": finite_unit_weights,
            "normal_search_warnings": text.count("Invalid normal for source face"),
            "note": (
                "Candidate-face normal warnings are reported separately; final "
                "source/target weight sums determine mapped coverage."
            ),
        }
    return {"available": False, "finite_unit_weights": False, "normal_search_warnings": None}


def _surface_film_fingerprint_status(case: Path) -> dict[str, Any]:
    metadata_path = case / ".prepfoam_surface_film.json"
    try:
        metadata = json.loads(_read(metadata_path)) if metadata_path.is_file() else {}
    except json.JSONDecodeError:
        metadata = {}
    recorded = metadata.get("mesh_fingerprints") or {}
    rows = []
    for label, region in (("carrier", "region0"), ("film", "filmRegion")):
        expected = recorded.get(label) or {}
        poly_mesh = (
            case / "constant/polyMesh"
            if region == "region0"
            else case / "constant" / region / "polyMesh"
        )
        expected_files = expected.get("files") or {}
        quick_match = expected.get("algorithm") == "sha256-polyMesh-v1" and all(
            (poly_mesh / name).is_file()
            and (poly_mesh / name).stat().st_size == (expected_files.get(name) or {}).get("size")
            and (poly_mesh / name).stat().st_mtime_ns == (expected_files.get(name) or {}).get("mtime_ns")
            for name in ("points", "faces", "boundary")
        )
        if quick_match:
            rows.append({
                "region": region,
                "recorded": expected.get("value"),
                "actual": expected.get("value"),
                "matching": True,
                "verification": "stat_signature",
            })
            continue
        digest = hashlib.sha256()
        complete = expected.get("algorithm") == "sha256-polyMesh-v1"
        for name in ("points", "faces", "boundary"):
            path = poly_mesh / name
            if not path.is_file():
                complete = False
                continue
            file_digest = hashlib.sha256()
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    file_digest.update(chunk)
            digest.update(f"{name}:{file_digest.hexdigest()}\n".encode())
        actual = digest.hexdigest() if complete else None
        rows.append({
            "region": region,
            "recorded": expected.get("value"),
            "actual": actual,
            "matching": bool(actual and actual == expected.get("value")),
            "verification": "content_sha256",
        })
    return {"passed": all(row["matching"] for row in rows), "regions": rows}


def _mesh_plan(case: Path) -> dict[str, Any]:
    path = case / MESH_PLAN_PATH
    if not path.is_file():
        return {"path": str(path), "zones": [], "coverage": [], "complete": False}
    try:
        payload = json.loads(_read(path))
    except json.JSONDecodeError:
        return {"path": str(path), "zones": [], "coverage": [], "complete": False, "error": "invalid JSON"}
    zones = payload.get("zones") if isinstance(payload, dict) else []
    zones = zones if isinstance(zones, list) else []
    present = {row.get("zone_type") for row in zones if isinstance(row, dict)}
    coverage = [{"zone_type": zone_type, "present": zone_type in present} for zone_type in PHYSICS_ZONE_TYPES]
    valid = all(
        isinstance(row, dict)
        and row.get("zone_type") in PHYSICS_ZONE_TYPES
        and isinstance(row.get("target_cell_size_m"), (int, float))
        and row["target_cell_size_m"] > 0
        and row.get("provenance")
        for row in zones
    )
    return {
        "path": str(path),
        "zones": zones,
        "coverage": coverage,
        "complete": bool(zones) and valid,
    }


def _is_reference_tutorial(case: Path) -> bool:
    if case.resolve() == FM_V2306_TUTORIAL.resolve():
        return True
    provenance = case / ".prepfoam/tutorial-source.json"
    if not provenance.is_file():
        return False
    try:
        source = Path(str(json.loads(_read(provenance)).get("source_path", "")))
    except (json.JSONDecodeError, ValueError):
        return False
    return source.name == "burningBoxesSuppression"


def write_mesh_plan(case: Path, zones: list[dict[str, Any]]) -> dict[str, Any]:
    invalid = [row for row in zones if row.get("zone_type") not in PHYSICS_ZONE_TYPES]
    if invalid:
        raise ValueError(f"unsupported physics zone type: {invalid[0].get('zone_type')}")
    path = case / MESH_PLAN_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "scope": "case-specific mesh intent; tutorial dimensions are not defaults",
        "zones": zones,
    }
    path.write_text(json.dumps(payload, indent=2) + "\n")
    return _mesh_plan(case)


def audit_fm_v2306_case(
    case: Path,
    bundle: str = FM_CHARRING_RACK_BUNDLE,
    *,
    require_runtime_mapping: bool = False,
) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    if bundle != FM_CHARRING_RACK_BUNDLE:
        return {
            "profile": "fm-firefoam-v2306",
            "bundle": bundle,
            "passed": False,
            "failures": ["bundle"],
            "checks": [{"name": "bundle", "passed": False, "detail": "unsupported atomic bundle"}],
        }

    for relative, tokens in REQUIRED_MODEL_TOKENS.items():
        path = case / relative
        missing = list(tokens) if not path.is_file() else [token for token in tokens if token not in _read(path)]
        _check(checks, f"model:{relative}", not missing, {"missing": missing})

    solid_temperature = case / "0/solidFuelRegion/T"
    solid_missing = (
        ["0/solidFuelRegion/T"] if not solid_temperature.is_file()
        else [token for token in ("filmPyrolysisTemperatureCoupledFF", "filmRegion") if token not in _read(solid_temperature)]
    )
    _check(checks, "model:0/solidFuelRegion/T", not solid_missing, {"missing": solid_missing})

    cloud = case / "constant/suppressionCloudProperties"
    cloud_missing = (
        ["constant/suppressionCloudProperties"] if not cloud.is_file()
        else [token for token in ("thermoSurfaceFilm",) if token not in _read(cloud)]
    )
    _check(checks, "model:spray-film-coupling", not cloud_missing, {"missing": cloud_missing})

    missing_film_fields = [name for name in REQUIRED_FILM_FIELDS if not (case / "0/filmRegion" / name).is_file()]
    _check(checks, "fields:filmRegion", not missing_film_fields, {"missing": missing_film_fields})

    solid_regions = sorted(
        path.parent.parent.name
        for path in (case / "constant").glob("*/polyMesh/points")
        if path.parent.parent.name != "filmRegion"
    ) or ["solidFuelRegion"]
    mesh_rows = {}
    mesh_specs = [
        ("gas", "log.checkMesh"),
        ("filmRegion", "log.checkMesh.filmRegion"),
        *((region, f"log.checkMesh.{region}") for region in solid_regions),
    ]
    for region, log_name in mesh_specs:
        path = case / log_name
        cells = _mesh_cells(path)
        mesh_ok = path.is_file() and "Mesh OK." in _read(path)
        mesh_rows[region] = {"cells": cells, "mesh_ok": mesh_ok, "log": str(path)}
        _check(checks, f"mesh:{region}", bool(cells and mesh_ok), mesh_rows[region])

    interfaces = _mapped_interfaces(case)
    _check(
        checks,
        "coupling:gas-solid",
        interfaces["complete"],
        interfaces["gas_solid_pairs"],
    )
    film_faces = sum(row["n_faces"] for row in interfaces["film_mapped_patches"].values())
    _check(checks, "coupling:film", film_faces > 0, {"mapped_faces": film_faces})
    film_interfaces = interfaces["film_interfaces"]
    _check(
        checks,
        "coupling:film-carrier-face-lineage",
        film_interfaces["carrier_complete"],
        film_interfaces,
    )
    _check(
        checks,
        "coupling:film-solid-three-way",
        film_interfaces["three_way_complete"],
        film_interfaces,
    )
    fingerprint_status = (
        {"passed": True, "regions": [], "reference_tutorial": True}
        if _is_reference_tutorial(case)
        else _surface_film_fingerprint_status(case)
    )
    _check(
        checks,
        "mesh:surface-film-fingerprint",
        fingerprint_status["passed"],
        fingerprint_status,
    )
    runtime_mapping = _runtime_mapping(case)
    _check(
        checks,
        "coupling:runtime-weights",
        runtime_mapping["finite_unit_weights"] or not require_runtime_mapping,
        {
            **runtime_mapping,
            "required": require_runtime_mapping,
            "status": (
                "verified"
                if runtime_mapping["finite_unit_weights"]
                else "pending one-step startup"
                if not require_runtime_mapping
                else "failed"
            ),
        },
    )

    solid_cells = sum(
        int(mesh_rows[region]["cells"] or 0)
        for region in solid_regions
    ) or None
    coupled_faces = sum(row["gas_faces"] for row in interfaces["gas_solid_pairs"] if row["matching_faces"])
    layers = solid_cells / coupled_faces if solid_cells and coupled_faces else None
    integral_layers = layers is not None and layers >= 2 and abs(layers - round(layers)) < 1.0e-9
    _check(checks, "solid:layers", integral_layers, {"cells_per_coupled_face": layers})

    mesh_plan = _mesh_plan(case)
    reference_tutorial = _is_reference_tutorial(case)
    _check(
        checks,
        "mesh:physics-zone-plan",
        mesh_plan["complete"] or reference_tutorial,
        {
            "path": mesh_plan["path"],
            "zones": len(mesh_plan["zones"]),
            "coverage": mesh_plan["coverage"],
            "required_for_new_rack": True,
            "reference_tutorial_recipe": reference_tutorial,
        },
    )

    failures = [row["name"] for row in checks if not row["passed"]]
    return {
        "profile": "fm-firefoam-v2306",
        "bundle": bundle,
        "passed": not failures,
        "failures": failures,
        "checks": checks,
        "mesh": mesh_rows,
        "interfaces": interfaces,
        "runtime_mapping": runtime_mapping,
        "physics_mesh_plan": mesh_plan,
        "scope": "setup readiness, not physical validation",
    }


def detect_firefoam_profile(case: Path) -> str:
    marker = case / ".prepfoam/solver-profile.json"
    if marker.is_file():
        try:
            profile = str(json.loads(_read(marker)).get("profile", ""))
        except json.JSONDecodeError:
            profile = ""
        if profile in {"fm-firefoam-v2306", "openfoam-firefoam-v2206"}:
            return profile
    provenance = case / ".prepfoam/tutorial-source.json"
    if provenance.is_file():
        try:
            version = str(json.loads(_read(provenance)).get("openfoam_version", ""))
        except json.JSONDecodeError:
            version = ""
    pyrolysis = case / "constant/pyrolysisZones"
    if pyrolysis.is_file() and "reactingOneDimFF" in _read(pyrolysis):
        return "fm-firefoam-v2306"
    return "openfoam-firefoam-v2206"
