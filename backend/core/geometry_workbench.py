"""OpenFOAM Workbench projection for committed Geometry Studio revisions."""

from __future__ import annotations

from pathlib import Path

from core.geometry_studio import active, read_json, revision_dir
from core.geometry_context import geometry_parameters
from core.surface_preview import case_asset_url, preview_module


def studio_modules(case, directory, manifest, scale):
    preview = read_json(directory / ("entity-map.json" if (directory / "entity-map.json").is_file() else "preview.json"))
    faces = {face["id"]: face for face in preview.get("faces", [])}
    bodies = preview.get("bodies", [])
    if not bodies or any(not body.get("surface_artifact") for body in bodies):
        return [preview_module(case, "studio_surface", directory / "surface.stl")]
    modules = []
    def face_in_metres(face):
        result = {**face, "face_id": face["id"], "units": "m"}
        if "center" in face:
            result["center"] = [value * scale for value in face["center"]]
        if isinstance(face.get("bounds"), dict):
            result["bounds"] = {key: [value * scale for value in vector] for key, vector in face["bounds"].items()}
        if "area" in face:
            result["area"] = face["area"] * scale * scale
        return result
    for body in bodies:
        artifact = body["surface_artifact"]
        relative = (directory / artifact).relative_to(case).as_posix()
        modules.append({
            "name": body["id"], "entity_id": body["id"], "body_id": body["id"],
            "display_name": body["label"], "source_label": body.get("source_label", body["label"]),
            "source_id": body.get("asset_id", "geometry-document"), "source_provider": "build123d",
            "source_kind": body.get("source_kind", "cad"), "role": "Surface" if body.get("source_kind") == "mesh" else "Solid", "material": "Unknown",
            "stl_url": case_asset_url(case, relative), "preview_key": manifest["revision"],
            "face_layout": "contiguous-triangles", "n_triangles": body["triangle_count"],
            "bbox_min": [value * scale for value in body["bounds"]["min"]],
            "bbox_max": [value * scale for value in body["bounds"]["max"]],
            "faces": [face_in_metres(faces[key]) for key in body["face_ids"]],
            "capabilities": body.get("capabilities", []),
        })
    return modules


def workflow_patch(case: Path) -> dict:
    current = active(case)
    if not current["revision"]:
        return {}
    directory = revision_dir(case, current["revision"])
    manifest = read_json(directory / "manifest.json")
    spec = read_json(directory / "model-spec.json")
    geometry_parameter_context = declared_geometry_parameters(case, spec, manifest)
    scale = {"m": 1.0, "mm": 0.001, "cm": 0.01}[manifest["units"]]
    bounds = {key: [value * scale for value in values] for key, values in manifest["bounds"].items()}
    modules = studio_modules(case, directory, manifest, scale)
    from core.geometry_mesh import status
    mesh = status(case)
    verified = mesh['status'] == 'current'
    mesh_evidence = mesh.get('evidence', {})
    quality = mesh_evidence.get('quality', {})
    mesh_plan = mesh_evidence.get('plan', {}) if verified else {}
    return {
        "geometry": {
            "case_path": str(case),
            "mesh_kind": "snappyHexMesh",
            "mesh_path": str(case / 'constant/polyMesh') if verified else '',
            "nodes": quality.get('points', 0) if verified else 0,
            "tets": quality.get('cells', 0) if verified else 0,
            "bounds": bounds,
            "domain": [mesh_plan['domain_max'][axis] - mesh_plan['domain_min'][axis] for axis in range(3)] if verified
                      else [bounds["max"][axis] - bounds["min"][axis] for axis in range(3)],
            "patches": [],
            "params": {
                "source": "geometry-studio",
                "studio_revision": current["revision"],
                "studio_geometry_hash": current["geometry_hash"],
                "mesh_pending": not verified,
                "mesh_freshness": 'current' if verified else 'stale',
                "geometry_mesh_evidence": mesh,
                "mesh_quality": quality if verified else None,
                "modules": modules,
                "preview_bounds": bounds,
                "studio_manifest": {key: manifest[key] for key in (
                    'revision', 'adapter', 'units', 'export_units', 'solid_count',
                    'face_count', 'body_count', 'geometry_hash', 'watertight', 'commit_scope'
                ) if key in manifest},
                "geometry_parameters": geometry_parameter_context,
                "parameter_context_enabled": bool(geometry_parameter_context),
                "design_study": read_design_study(case),
                "geometry_groups": manifest.get("groups", []),
                "geometry_impact": current.get('impact', manifest.get("impact", {})),
                "geometry_validation": manifest.get("validation_report", {}),
                "surface_path": str(directory / "surface.stl"),
                "mesh_dispatch_supported": True,
            },
        },
        "caseStatus": {
            "mesh_synchronization": 'current' if verified else 'stale_or_pending',
            "geometry_studio_revision": current["revision"],
        },
    }


def read_design_study(case: Path) -> dict:
    """Return the explicit design-study declaration, if the user created one.

    Geometry Studio operations remain editable regardless of this file.  The
    file is the opt-in boundary for exposing values to Workbench, Copilot and
    parameter sweeps.
    """
    path = case / ".prepfoam" / "design-study.json"
    if not path.is_file():
        return {}
    try:
        payload = read_json(path)
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def declared_geometry_parameters(case: Path, spec: dict, manifest: dict) -> list[dict]:
    study = read_design_study(case)
    declarations = study.get("design_variables")
    if not isinstance(declarations, list) or not declarations:
        return []
    generated = {item.get("name"): item for item in geometry_parameters(spec, manifest["units"])}
    result = []
    for declaration in declarations:
        if isinstance(declaration, str):
            declaration = {"name": declaration}
        if not isinstance(declaration, dict):
            continue
        name = str(declaration.get("name") or "")
        parameter = generated.get(name)
        if not parameter:
            continue
        parameter = {**parameter}
        for key in ("label", "unit", "step", "min", "max"):
            if key in declaration:
                parameter[key] = declaration[key]
        parameter["declared"] = True
        result.append(parameter)
    return result
