from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from core.blockmesh_import import detect_dimensionality, parse_blockmesh_summary
from core.case_validation import validation_status


_WORD = r"[A-Za-z_][A-Za-z0-9_.:-]*"


def _read(path: Path) -> str:
    try:
        return path.read_text(errors="replace")
    except OSError:
        return ""


def _load_json(path: Path) -> dict:
    try:
        payload = json.loads(path.read_text())
        return payload if isinstance(payload, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _balanced_block(text: str, key: str) -> str:
    match = re.search(rf"\b{re.escape(key)}\b\s*\{{", text)
    if not match:
        return ""
    start = text.find("{", match.start())
    depth = 0
    for index in range(start, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[start + 1:index]
    return ""


def _named_blocks(text: str) -> dict[str, str]:
    blocks: dict[str, str] = {}
    cursor = 0
    entry = re.compile(rf"(?m)^\s*({_WORD})\s*\{{")
    while match := entry.search(text, cursor):
        name = match.group(1)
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
            break
        blocks[name] = text[start + 1:end]
        cursor = end + 1
    return blocks


def _entry(text: str, key: str) -> str:
    match = re.search(rf"(?m)^\s*{re.escape(key)}\s+([^;]+);", text)
    return match.group(1).strip() if match else ""


def _patch_catalog(case: Path) -> list[dict]:
    boundary = _read(case / "constant/polyMesh/boundary")
    if boundary:
        count = re.search(r"(?m)^\s*\d+\s*\(", boundary)
        if count:
            start = boundary.find("(", count.start())
            depth = 0
            end = -1
            for index in range(start, len(boundary)):
                if boundary[index] == "(":
                    depth += 1
                elif boundary[index] == ")":
                    depth -= 1
                    if depth == 0:
                        end = index
                        break
            if end > start:
                boundary = boundary[start + 1:end]
        patches = []
        for name, body in _named_blocks(boundary).items():
            patch = {"name": name, "mesh_patch_type": _entry(body, "type") or "unknown"}
            group = re.search(r'\binGroups\s*(?:\d+\s*)?\(([^()]*)\)\s*;', body)
            if group:
                patch["groups"] = group[1].split()
            patches.append(patch)
        return patches
    block = case / "system/blockMeshDict"
    if block.is_file():
        try:
            return [
                {"name": row["name"], "mesh_patch_type": row["mesh_patch_type"]}
                for row in parse_blockmesh_summary(block)["patches"]
            ]
        except (OSError, ValueError):
            return []
    return []


def _field_catalog(case: Path, patches: list[dict]) -> list[dict]:
    from core.solver_field_catalog import matching_block
    from openfoam_dict import dictionary_evidence

    mesh_names = {patch["name"] for patch in patches}
    root = case / "0"
    if not root.is_dir():
        root = case / "0.orig"
    if not root.is_dir():
        return []
    fields = []
    for path in sorted(root.iterdir()):
        if not path.is_file() or path.name.startswith("."):
            continue
        text = _read(path)
        boundary = _balanced_block(text, "boundaryField")
        if not boundary:
            continue
        # A nonuniform internalField may be much larger than the patch dictionary.
        evidence = dictionary_evidence("boundaryField {" + boundary + "}", block_spans=True)
        entries = {}
        for row in evidence["entries"]:
            keys = row["path"]
            if len(keys) == 3 and keys[0] == "boundaryField" and keys[2] in (
                    "type", "value", "inletValue", "freestreamValue"):
                entries.setdefault(keys[1], {})[keys[2]] = row["value"]
        conditions = {
            block["path"][1]: entries.get(block["path"][1], {})
            for block in evidence["blocks"]
            if len(block["path"]) == 2 and "end" in block and not block["quoted"]
        }
        for patch in patches:
            name = patch["name"]
            if name not in conditions:
                block, _ = matching_block(evidence["blocks"], name, patch, mesh_names)
                if block:
                    conditions[name] = entries.get(block["path"][1], {})
        fields.append({
            "name": path.name,
            "source_file": path.relative_to(case).as_posix(),
            "class": _entry(_balanced_block(text, "FoamFile"), "class") or "unknown",
            "dimensions": _entry(text, "dimensions"),
            "internal_field": _entry(text, "internalField"),
            "boundary_types": {name: data.get("type") or "unknown" for name, data in conditions.items()},
            "boundary_conditions": conditions,
        })
    return fields


def _latest_checkmesh(case: Path) -> tuple[Path | None, str]:
    candidates = [
        case / "log.checkMesh",
        case / ".prepfoam/blockmesh/final-checkMesh.log",
    ]
    run_root = case / ".prepfoam/blockmesh/runs"
    if run_root.is_dir():
        candidates.extend(run_root.glob("*/log.checkMesh"))
    existing = [path for path in candidates if path.is_file()]
    if not existing:
        return None, ""
    latest = max(existing, key=lambda path: path.stat().st_mtime_ns)
    return latest, _read(latest)


def _number(text: str, patterns: tuple[str, ...]) -> float | int | None:
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            value = float(match.group(1))
            return int(value) if value.is_integer() else value
    return None


def mesh_log_evidence(text: str) -> dict:
    """Aggregate all physical regions; checkMesh may exit0 after failed checks."""
    markers = list(re.finditer(r'(?m)^Mesh stats(?:[ \t]+([^\r\n]+))?[ \t]*$', text))
    regions = []
    for i, match in enumerate(markers):
        block = text[match.end():markers[i + 1].start() if i + 1 < len(markers) else len(text)]
        failed = _number(block, (r'Failed\s+(\d+)\s+mesh checks?',))
        ok = 'Mesh OK.' in block and failed is None and 'FOAM FATAL' not in block
        regions.append({'region': (match[1] or '').strip(),
                        'cells': _number(block, (r'\bcells:\s*(\d+)',)),
                        'points': _number(block, (r'\bpoints:\s*(\d+)',)),
                        'faces': _number(block, (r'\bfaces:\s*(\d+)',)),
                        'check_mesh_ok': ok if ok or failed is not None else None,
                        'failed_checks': failed if failed is not None else 0 if ok else None})
    failures = re.findall(r'Failed\s+(\d+)\s+mesh checks?', text)
    ok = bool(text and 'Mesh OK.' in text and not failures and 'FOAM FATAL' not in text
              and all(r['check_mesh_ok'] is True for r in regions))
    def count(label):
        values = re.findall(r'(?m)^\s*' + label + r':\s*(\d+)\s*$', text)
        return sum(map(int, values)) if values else None
    def maximum(pattern):
        values = re.findall(pattern + r'\s*([-+0-9.eE]+)', text, re.I)
        return max(map(float, values)) if values else None
    return {'cells': count('cells'), 'points': count('points'), 'faces': count('faces'),
            'check_mesh_ok': False if failures or 'FOAM FATAL' in text else True if ok else None,
            'failed_checks': sum(map(int, failures)) if failures else 0 if ok else None,
            'regions': regions,
            'max_non_orthogonality': maximum(r'(?:Max non-orthogonality\s*=|Mesh non-orthogonality Max:)'),
            'max_skewness': maximum(r'Max skewness\s*='),
            'max_aspect_ratio': maximum(r'Max aspect ratio\s*='),
            'findings': [line.strip()[:500] for line in text.splitlines() if line.lstrip().startswith('***')][:24]}


def _mesh_evidence(case: Path, workflow: dict) -> dict:
    from core.ventola_mesh import evidence
    checked = evidence(case)
    if checked and checked.get('preview'):
        return checked
    mesh_exists = (case / "constant/polyMesh/points").is_file()
    from core.case_fields import native_regions
    from core.native_geometry_preview import native_mesh_files
    regions = native_regions(case)
    regional_meshes = [{'region': row['name'], 'exists': bool(native_mesh_files(case, region=row['name']))}
                       for row in regions]
    mesh_exists = all(row['exists'] for row in regional_meshes) if regional_meshes else mesh_exists
    from core import case_access, jobs
    native = jobs.latest_for_case(case, kinds={'native-startup'}, result_key='mesh')
    if native and native.extra.get('input_revision') == case_access.revision(case):
        recorded = native.extra['result']['mesh']
        return {**recorded, 'exists': mesh_exists, 'regions': regional_meshes,
                'regional_checks': recorded.get('regions', []), 'job_id': native.id,
                'check_mesh_log': f'.prepfoam/results/native/{native.id}/log.checkMesh',
                'freshness': 'recorded_inputs_current'}
    path, log = _latest_checkmesh(case)
    state = _load_json(case / ".prepfoam/blockmesh-state.json")
    observed = mesh_log_evidence(log)
    cells = observed['cells']
    if cells is None:
        cells = (workflow.get("caseStatus") or {}).get("cells")
    return {
        **observed,
        "exists": mesh_exists,
        "cells": cells,
        "check_mesh_log": str(path.relative_to(case)) if path else None,
        "regions": regional_meshes,
        "regional_checks": observed['regions'],
        "freshness": 'stale' if checked else state.get("mesh_freshness") or "unknown",
    }


def _solver_family(application: str) -> str:
    lower = application.lower()
    if lower.startswith('chtmultiregion'):
        return 'conjugate-heat-transfer'
    if lower == "simplefoam":
        return "steady-incompressible"
    if "firefoam" in lower:
        return "fire"
    if "interfoam" in lower:
        return "multiphase"
    if "buoyant" in lower:
        return "buoyant"
    if application in {"", "unknown", "blockMesh"}:
        return "unselected"
    return "generic"


def _required_inputs(family: str) -> dict[str, list[tuple[str, ...]]]:
    common = {
        "system": [("system/controlDict",), ("system/fvSchemes",), ("system/fvSolution",)],
    }
    if family == "steady-incompressible":
        return {
            **common,
            "fields": [("0/U", "0.orig/U"), ("0/p", "0.orig/p")],
            "physics": [
                ("constant/transportProperties", "constant/physicalProperties"),
                ("constant/turbulenceProperties", "constant/momentumTransport"),
            ],
        }
    if family == "fire":
        return {
            **common,
            "fields": [
                ("0/U", "0.orig/U"), ("0/T", "0.orig/T"),
                ("0/p_rgh", "0.orig/p_rgh"),
            ],
            "physics": [
                ("constant/thermophysicalProperties",),
                ("constant/combustionProperties",),
                ("constant/radiationProperties",),
                ("constant/turbulenceProperties", "constant/momentumTransport"),
            ],
        }
    if family == "multiphase":
        return {
            **common,
            "fields": [
                ("0/U", "0.orig/U"), ("0/p_rgh", "0.orig/p_rgh"),
                ("0/alpha.water", "0.orig/alpha.water"),
            ],
            "physics": [("constant/transportProperties",), ("constant/g",)],
        }
    if family == "buoyant":
        return {
            **common,
            "fields": [
                ("0/U", "0.orig/U"), ("0/T", "0.orig/T"),
                ("0/p_rgh", "0.orig/p_rgh"),
            ],
            "physics": [("constant/thermophysicalProperties",), ("constant/g",)],
        }
    return common


def _missing_paths(case: Path, groups: list[tuple[str, ...]]) -> list[str]:
    missing = []
    for alternatives in groups:
        if not any((case / relative).is_file() for relative in alternatives):
            missing.append(" or ".join(alternatives))
    return missing


def _count_workflow_items(workflow: dict, section: str) -> int:
    rows = workflow.get(section) or {}
    if isinstance(rows, list):
        return len(rows)
    if not isinstance(rows, dict):
        return 0
    return sum(len(value) for value in rows.values() if isinstance(value, list))


def _display_dimension(value: Any) -> str | None:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        return None
    try:
        dimensions = [float(item) for item in value]
    except (TypeError, ValueError):
        return None
    if not all(item > 0 for item in dimensions):
        return None
    return " x ".join(f"{item:g}" for item in dimensions) + " m"


def _setup_guide(
    workflow: dict,
    geometry_source: str,
    application: str,
    family: str,
    mesh: dict,
    patches: list[dict],
    fields: list[dict],
    controls: dict,
    required_inputs_complete: bool,
) -> dict:
    geometry = workflow.get("geometry") or {}
    params = geometry.get("params") or {}
    stack = geometry.get("stack") or []
    physical_modules = [
        row for row in stack
        if isinstance(row, dict)
        and not str(row.get("name") or "").startswith("Visual_")
    ]
    domain = _display_dimension(geometry.get("domain"))
    cell_size = next((
        params.get(key) for key in ("cell_size", "base_cell_size", "base_mesh_size")
        if isinstance(params.get(key), (int, float)) and params[key] > 0
    ), None)
    mesh_method = (
        params.get("mesh_strategy")
        or params.get("mesh_backend")
        or geometry.get("mesh_kind")
    )
    geometry_ready = geometry_source != "unknown"
    solver_selected = family != "unselected"

    if not geometry_ready:
        return {
            "stage": "geometry",
            "title": "Geometry preparation",
            "summary": "Define or import the physical geometry before preparing a mesh.",
            "questions": [
                {"id": "geometry", "label": "Physical geometry", "current": "Not defined", "status": "required", "node": "geom_params"},
                {"id": "scenario", "label": "Simulation objective", "current": "Not confirmed", "status": "required", "node": "solver_select"},
            ],
            "primary_action": {"label": "Open Geometry settings", "node": "geom_params"},
        }

    if not mesh["exists"]:
        module_text = (
            f"{len(physical_modules)} physical module(s)"
            if physical_modules else "Geometry source available"
        )
        return {
            "stage": "mesh",
            "title": "Mesh preparation",
            "summary": "The geometry is available, but a computational mesh has not been generated yet.",
            "questions": [
                {"id": "geometry", "label": "Physical geometry", "current": module_text, "status": "ready", "node": "geom_params"},
                {"id": "domain", "label": "Calculation domain", "current": domain or "Not confirmed", "status": "ready" if domain else "required", "node": "mesh_overview"},
                {"id": "resolution", "label": "Base mesh size", "current": f"{cell_size:g} m" if cell_size else "Not confirmed", "status": "review" if cell_size else "required", "node": "mesh_overview"},
                {"id": "method", "label": "Mesh method", "current": str(mesh_method) if mesh_method else "Not confirmed", "status": "review" if mesh_method else "required", "node": "mesh_overview"},
                {"id": "solver", "label": "Simulation type", "current": application if solver_selected else "Can be selected after mesh planning", "status": "review" if solver_selected else "later", "node": "solver_select"},
            ],
            "primary_action": {"label": "Open Mesh setup", "node": "mesh_overview"},
        }

    if not solver_selected:
        return {
            "stage": "solver",
            "title": "Physics preparation",
            "summary": "The mesh exists. Select the simulation type before generating fields and physical-model dictionaries.",
            "questions": [
                {"id": "mesh", "label": "Computational mesh", "current": f"{mesh['cells']:,} cells" if isinstance(mesh.get("cells"), int) else "Generated", "status": "ready", "node": "mesh_overview"},
                {"id": "solver", "label": "Simulation type / solver", "current": "Not selected", "status": "required", "node": "solver_select"},
                {"id": "boundaries", "label": "Boundary roles", "current": f"{len(patches)} mesh patch(es) to review", "status": "later", "node": "bc_overview"},
                {"id": "initial", "label": "Initial conditions", "current": "Generated after solver selection", "status": "later", "node": "ic_overview"},
            ],
            "primary_action": {"label": "Select Simulation type", "node": "solver_select"},
        }

    setup_complete = required_inputs_complete and bool(fields) and all(controls.values())
    if not setup_complete:
        primary_node = "bc_overview" if not fields else "solver_select"
        primary_label = "Review Boundary conditions" if not fields else "Review Solver controls"
        return {
            "stage": "setup",
            "title": "Case setup",
            "summary": "The mesh and solver are known. Complete boundary, initial and run controls before executable validation.",
            "questions": [
                {"id": "mesh", "label": "Computational mesh", "current": "Generated", "status": "ready", "node": "mesh_overview"},
                {"id": "solver", "label": "Simulation type / solver", "current": application, "status": "ready", "node": "solver_select"},
                {"id": "boundaries", "label": "Boundary conditions", "current": f"{len(fields)} field file(s)" if fields else "Not generated", "status": "review" if fields else "required", "node": "bc_overview"},
                {"id": "initial", "label": "Initial conditions", "current": f"{len(fields)} field file(s)" if fields else "Not generated", "status": "review" if fields else "required", "node": "ic_overview"},
                {"id": "controls", "label": "Run and output controls", "current": "Configured" if all(controls.values()) else "Incomplete", "status": "ready" if all(controls.values()) else "required", "node": "solver_select"},
            ],
            "primary_action": {"label": primary_label, "node": primary_node},
        }

    return {
        "stage": "validation",
        "title": "Validation readiness",
        "summary": "The main setup is present. Review warnings, then run Prepare & Validate.",
        "questions": [
            {"id": "mesh", "label": "Mesh quality evidence", "current": "Mesh OK" if mesh.get("check_mesh_ok") else "Needs review", "status": "ready" if mesh.get("check_mesh_ok") else "review", "node": "mesh_overview"},
            {"id": "solver", "label": "Simulation type / solver", "current": application, "status": "ready", "node": "solver_select"},
            {"id": "boundaries", "label": "Boundary and initial fields", "current": f"{len(fields)} field file(s)", "status": "review", "node": "bc_overview"},
        ],
        "primary_action": {"label": "Review Solver setup", "node": "solver_select"},
    }


def build_case_check(case: Path, workflow: dict | None = None, *, mesh_exists: bool | None = None, include_solver_change: bool = True) -> dict:
    workflow = workflow or {}
    control = _read(case / "system/controlDict")
    application = (
        _entry(control, "application")
        or (workflow.get("solverConfig") or {}).get("application")
        or "unknown"
    )
    family = _solver_family(application)
    patches = _patch_catalog(case)
    fields = _field_catalog(case, patches)
    patch_names = {row["name"] for row in patches}
    empty_patches = {
        row["name"] for row in patches if row["mesh_patch_type"] == "empty"
    }
    mesh = _mesh_evidence(case, workflow)
    if mesh_exists is not None:
        mesh["exists"] = mesh_exists
    validation = validation_status(case)
    transport = _read(case / "constant/transportProperties") or _read(case / "constant/physicalProperties")
    turbulence = _read(case / "constant/turbulenceProperties") or _read(case / "constant/momentumTransport")
    combustion = _read(case / "constant/combustionProperties")
    radiation = _read(case / "constant/radiationProperties")
    gravity = _read(case / "constant/g")
    solution = _read(case / "system/fvSolution")
    geometry_source = ((workflow.get("geometry") or {}).get("params") or {}).get("source")
    dimensionality: dict[str, Any] | None = None
    block = case / "system/blockMeshDict"
    if block.is_file():
        geometry_source = geometry_source or "openfoam-blockmesh"
        try:
            detected = detect_dimensionality(parse_blockmesh_summary(block))
            dimensionality = {
                key: value for key, value in detected.items() if key != "possible_2d"
            }
            dimensionality["status"] = (
                "confirmed" if detected.get("dimensionality") == 2
                else "possible" if detected.get("possible_2d") else "three-dimensional-or-unknown"
            )
        except (OSError, ValueError):
            dimensionality = {"dimensionality": "unknown", "confidence": "conflict"}
    if not geometry_source and any((case / name).is_file() for name in ("freeform.scad", ".preview.csg")):
        geometry_source = "openscad"
    geometry_source = geometry_source or ("imported-polymesh" if mesh["exists"] else "unknown")

    issues: list[dict] = []
    missing_inputs: list[str] = []
    confirmations: list[str] = []
    recommendations: list[str] = []

    draft_before_mesh = not mesh["exists"] and not control
    if family == "unselected":
        if draft_before_mesh:
            confirmations.append("Confirm the intended simulation type before generating solver fields and physical-model dictionaries.")
        else:
            issues.append({"severity": "error", "code": "solver-unselected", "message": "A simulation solver has not been selected."})
            missing_inputs.append("Select the intended simulation type and OpenFOAM solver.")
    if not draft_before_mesh:
        requirements = _required_inputs(family)
        for category, groups in requirements.items():
            for missing in _missing_paths(case, groups):
                issues.append({"severity": "error", "code": f"missing-{category}",
                               "message": f"Missing required input: {missing}.",
                               "sources": missing.split(" or ")})
                missing_inputs.append(f"Provide or generate {missing}.")

    if not mesh["exists"]:
        issues.append({"severity": "error", "code": "mesh-absent", "message": "A computational mesh has not been generated yet."})
        missing_inputs.append("Confirm the calculation domain and target resolution, then generate the mesh.")
    elif mesh["check_mesh_ok"] is False:
        issues.append({"severity": "error", "code": "checkmesh-failed", "message": "The latest checkMesh log does not report Mesh OK."})
    elif mesh["check_mesh_ok"] is None:
        issues.append({"severity": "warning", "code": "checkmesh-unknown", "message": "No checkMesh evidence was found for the current mesh."})
        recommendations.append("Run Prepare & Validate or checkMesh before a formal calculation.")
    if mesh["freshness"] in {"possibly-stale", "stale"}:
        issues.append({"severity": "warning", "code": "mesh-stale", "message": "The mesh may predate the current geometry source."})
        recommendations.append("Preview the source changes and regenerate the formal mesh after review.")

    for field in fields:
        present = set(field["boundary_types"])
        for patch in sorted(patch_names - present):
            issues.append({
                "severity": "error", "code": "field-patch-missing",
                "message": f"Field {field['name']} has no boundary entry for patch {patch}.",
                "field": field['name'], "patch": patch, "source_file": field['source_file'],
            })
        for patch in sorted(empty_patches):
            field_type = field["boundary_types"].get(patch)
            if field_type and field_type != "empty":
                issues.append({
                    "severity": "error", "code": "empty-patch-mismatch",
                    "message": f"Field {field['name']} uses {field_type} on empty patch {patch}; it must be empty.",
                    "field": field['name'], "patch": patch, "source_file": field['source_file'],
                })

    end_time = _entry(control, "endTime")
    delta_t = _entry(control, "deltaT")
    write_interval = _entry(control, "writeInterval")
    if not draft_before_mesh and (not end_time or not delta_t or not write_interval):
        issues.append({"severity": "warning", "code": "time-control-incomplete", "message": "One or more time/write controls could not be read from controlDict."})
        missing_inputs.append("Confirm endTime, deltaT and writeInterval.")

    materials = workflow.get("materials") or {}
    material_count = len(materials.get("assignments") or []) if isinstance(materials, dict) else 0
    source_count = _count_workflow_items(workflow, "sources")
    sprinkler_count = len(((workflow.get("suppression") or {}).get("sprinklers") or []))
    monitor_count = _count_workflow_items(workflow, "monitors")
    physical = workflow.get("physicalModel") or {}
    if family == "fire":
        reactive_zones = ((physical.get("pyrolysis") or {}).get("zones") or [])
        if not source_count and not reactive_zones:
            confirmations.append("Confirm whether this is a cold-flow case or provide the intended burner/ignition/pyrolysis source definition.")
        if material_count and not reactive_zones:
            recommendations.append("Material assignments exist, but confirm whether any solid regions should participate in conjugate heat transfer or pyrolysis.")
        if sprinkler_count:
            confirmations.append("Confirm sprinkler provenance, activation model, flow rate and droplet distribution before treating suppression results as predictive.")
    if not monitor_count:
        recommendations.append("Add monitors for the quantities and locations needed to judge convergence or compare with experiments.")
    if mesh["exists"] and validation.get("status") != "ready":
        recommendations.append("Run Prepare & Validate after resolving blocking inputs; the current validation record is absent or stale.")

    numeric_times = sorted(
        float(path.name) for path in case.iterdir()
        if path.is_dir() and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", path.name) and float(path.name) > 0
    )
    if mesh["exists"] and not numeric_times:
        recommendations.append("No computed time directories were found; this audit verifies setup only, not numerical behavior.")

    from core.solver_systems import review_status
    transition = review_status(case)
    if transition:
        from core.case_fields import field_catalog, native_regions
        regions = [row['name'] for row in native_regions(case)] or ['']
        for region in regions:
            catalog = field_catalog(case, region=region, time_name='0')
            for row in catalog['fields']:
                if row['required'] and row['status'] != 'present':
                    issues.append({'severity':'error','code':'solver-change-field',
                        'message':'Required target field is missing or unsupported: '+row['relative_path'], 'sources':[row['relative_path']]})
            if not catalog['fields']:
                issues.append({'severity':'error','code':'solver-change-fields-empty',
                    'message':'Target initial fields have not been configured.', 'sources':['0/'+region]})
    if include_solver_change:
        if transition and transition['requires_review']:
            issues.append({'severity': 'error', 'code': 'solver-change-review',
                           'message': 'The solver changed. Complete and review the current target inputs before solving.'})
    errors = sum(issue["severity"] == "error" for issue in issues)
    warnings = sum(issue["severity"] == "warning" for issue in issues)
    readiness = (
        "needs-setup" if draft_before_mesh
        else "blocked" if errors
        else "needs-review" if warnings or confirmations
        else "ready-for-validation"
    )
    controls = {
        "end_time": end_time or None,
        "delta_t": delta_t or None,
        "write_interval": write_interval or None,
        "adjust_time_step": _entry(control, "adjustTimeStep") or None,
        "max_co": _entry(control, "maxCo") or None,
    }
    setup_guide = _setup_guide(
        workflow, geometry_source, application, family, mesh, patches, fields,
        {key: controls[key] for key in ("end_time", "delta_t", "write_interval")},
        not any(issue["code"].startswith("missing-") for issue in issues),
    )
    return {
        "schema_version": 1,
        "audit_scope": "static-case-setup",
        "case": {"name": case.name, "path": str(case)},
        "classification": {
            "application": application,
            "solver_family": family,
            "geometry_source": geometry_source,
            "dimensionality": dimensionality,
        },
        "geometry": {
            "source": geometry_source,
            "patch_count": len(patches),
            "patches": patches,
        },
        "mesh": mesh,
        "fields": fields,
        "controls": controls,
        "physics": {
            "material_assignments": material_count,
            "sources": source_count,
            "sprinklers": sprinkler_count,
            "pyrolysis_zones": len(((physical.get("pyrolysis") or {}).get("zones") or [])),
            "transport": {
                "model": _entry(transport, "transportModel") or None,
                "kinematic_viscosity": _entry(transport, "nu") or None,
            },
            "turbulence": {
                "simulation_type": _entry(turbulence, "simulationType") or None,
                "model": _entry(turbulence, "RASModel") or _entry(turbulence, "LESModel") or _entry(turbulence, "model") or None,
                "enabled": _entry(turbulence, "turbulence") or None,
            },
            "combustion": {
                "model": _entry(combustion, "combustionModel") or None,
                "active": _entry(combustion, "active") or None,
            },
            "radiation": {
                "model": _entry(radiation, "radiationModel") or None,
                "enabled": _entry(radiation, "radiation") or None,
            },
            "gravity": _entry(gravity, "value") or None,
        },
        "numerics": {
            "n_non_orthogonal_correctors": _entry(solution, "nNonOrthogonalCorrectors") or None,
            "consistent_simple": _entry(solution, "consistent") or None,
            "residual_control": " ".join(_balanced_block(solution, "residualControl").split())[:1000] or None,
        },
        "monitor_count": monitor_count,
        "results": {"time_count": len(numeric_times), "latest_time": numeric_times[-1] if numeric_times else None},
        "validation": validation,
        "issues": issues,
        "missing_user_inputs": list(dict.fromkeys(missing_inputs)),
        "confirmations_needed": list(dict.fromkeys(confirmations)),
        "recommendations": list(dict.fromkeys(recommendations)),
        "setup_guide": setup_guide,
        "overall": {"readiness": readiness, "errors": errors, "warnings": warnings},
        "limitations": [
            "This is a read-only static audit; it does not run checkMesh or a solver step.",
            "Physical reasonableness still depends on the user's intended scenario and source-backed parameter values.",
        ],
    }


def saved_case_status(case: Path, workflow: dict, revision: str, inspection: dict | None) -> dict:
    """Lightweight summary of saved evidence; not a second validation engine."""
    geometry = workflow.get("geometry") or {}
    params = geometry.get("params") or {}
    mesh = _mesh_evidence(case, workflow)
    has_mesh = mesh['exists'] or (case / "mesh.msh").is_file()
    control = _read(case / "system/controlDict")
    application = _entry(control, "application") or "unknown"
    family = _solver_family(application)
    source = params.get("source") or ("openfoam-blockmesh" if (case / "system/blockMeshDict").is_file() else "openscad" if (case / "freeform.scad").is_file() else "unknown")
    controls = {name: _entry(control, name) for name in ("endTime", "deltaT", "writeInterval")}
    fields = [{"name": p.name} for root in ("0", "0.orig") if (case / root).is_dir()
              for p in (case / root).iterdir() if p.is_file() and not p.name.startswith(".")]
    required = not any(_missing_paths(case, groups) for groups in _required_inputs(family).values())
    guide = _setup_guide(workflow, source, application, family,
                         {"exists": has_mesh, "check_mesh_ok": None}, [], fields, controls, required)
    channel = False
    if (case / '.prepfoam_configuration.json').is_file():
        from core.case_configuration import read_document
        from core.channel_verification import teaching
        state = read_document(case)
        channel = teaching(state['configuration'])
        guide = {**guide, 'stage': state['stage'],
                 'primary_action': {'node': 'geom_params', 'label': 'Review engineering draft'}}
    from core.case_inspection import inspection_current
    check_state = "not_checked" if not inspection else "current" if inspection_current(case, revision, inspection) else "stale"
    managed_mesh = params.get("managed_mesh") or {}
    mesh_sync = "absent" if not has_mesh else "recorded_inputs_current" if managed_mesh.get("status") == "current" else "stale_or_pending" if params.get("mesh_pending") else "unknown"
    findings = []
    if check_state == "current":
        mesh_sync = inspection["mesh"]["synchronization"]
        guide = {**guide, "stage": inspection["preparation_stage"]}
        findings = inspection["findings"]
    primary = next((f for f in findings if f["severity"] == "error"), None)
    quality_state = 'failed' if mesh['check_mesh_ok'] is False else 'observed_pass' if mesh['check_mesh_ok'] is True else 'not_checked'
    from core import jobs
    native_task = jobs.latest_for_case(case, kinds={'native-startup'})
    native_output = jobs.latest_for_case(case, kinds={'native-startup', 'channel-verification'}, result_key='times')
    has_native_results = bool(native_output and native_output.status == 'done' and any(
        float(value) > 0 and (case / '.prepfoam/results/native' / native_output.id / value).is_dir()
        for value in native_output.extra['result']['times']))
    from core.native_case import eligible, time_axis
    from core.native_supervision import projection as native_projection
    from core.boundary_review import boundary_review
    boundaries = boundary_review(case, include_surfaces=True)
    if boundaries['adapter'] == 'ventola-v1':
        guide = {**guide, 'primary_action': {'node': 'mesh_overview', 'label': 'Review Ventola mesh'}}
        mesh_sync = mesh['freshness'] if has_mesh else 'absent'
    return {"has_geometry": source != "unknown" or has_mesh, "has_mesh": has_mesh,
            'boundary_review': boundaries,
            'has_native_results': has_native_results,
            'native_results_current': native_output.extra.get('input_revision') == revision if has_native_results else None,
            'native_startup_task': {'job_id': native_task.id, 'status': native_projection(native_task)['state'],
                                    'execution': native_projection(native_task), 'stage': native_task.extra.get('stage'), 'error': native_task.error,
                                    'current': native_task.extra.get('input_revision') == revision} if native_task else None,
            'channel_verification': channel,
            'native_startup_eligible': eligible(case), 'time_axis': time_axis(case),
            'mesh_cells': mesh['cells'], 'mesh_points': mesh.get('points'), 'mesh_evidence': mesh,
            **({"mesh_cells": geometry.get("tets"), "mesh_points": geometry.get("nodes"),
                "mesh_boundary_patches": params.get("mesh_boundary_patches", [])} if managed_mesh else {}),
            "preparation_stage": guide["stage"], "saved_revision": revision,
            "mesh_synchronization": mesh_sync, "mesh_quality": quality_state,
            "inspection_status": check_state, "checked_at": inspection.get("checked_at") if inspection else None,
            "primary_blocker": primary, "next_action": guide["primary_action"],
            "inspection_result": inspection["overall"] if check_state == "current" else None}


def format_case_check(audit: dict) -> str:
    overall = audit["overall"]
    classification = audit["classification"]
    mesh = audit["mesh"]
    lines = [
        f"Case check: {audit['case']['name']}",
        f"Readiness: {overall['readiness']} · {overall['errors']} errors · {overall['warnings']} warnings",
        f"Solver: {classification['application']} ({classification['solver_family']})",
        f"Geometry: {classification['geometry_source']} · {audit['geometry']['patch_count']} patches",
        f"Mesh: {'present' if mesh['exists'] else 'absent'}"
        + (f" · {mesh['cells']:,} cells" if isinstance(mesh.get("cells"), int) else "")
        + (f" · checkMesh={'OK' if mesh['check_mesh_ok'] else 'not OK'}" if mesh.get("check_mesh_ok") is not None else " · checkMesh=unknown"),
    ]
    guide = audit.get("setup_guide") or {}
    if guide:
        lines.extend([f"\nCurrent stage: {guide.get('title')}", str(guide.get("summary") or "")])
        for question in guide.get("questions") or []:
            lines.append(
                f"- [{str(question.get('status') or 'review').upper()}] "
                f"{question.get('label')}: {question.get('current')}"
            )
        action = guide.get("primary_action") or {}
        if action.get("label"):
            lines.append(f"Next UI action: {action['label']}")
    sections = (
        ("Blocking findings", [
            row["message"] for row in audit.get("issues", [])
            if row["severity"] == "error"
        ]),
        ("Warnings", [
            row["message"] for row in audit.get("issues", [])
            if row["severity"] == "warning"
        ]),
        ("Inputs needed", audit.get("missing_user_inputs") or []),
        ("Confirm with the user", audit.get("confirmations_needed") or []),
        ("Recommendations", audit.get("recommendations") or []),
    )
    for title, rows in sections:
        if rows:
            lines.append(f"\n{title}:")
            lines.extend(f"- {row}" for row in rows)
    if guide.get("stage") in {"geometry", "mesh"}:
        lines.append("\nThis is an expected preparation stage. OpenFOAM dictionaries are checked after mesh and physics setup.")
    else:
        lines.append("\nStatic audit only; use Prepare & Validate for an executable one-step gate.")
    return "\n".join(lines)
