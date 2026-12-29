"""Read-only boundary evidence and conservative preservation of label choices."""

from __future__ import annotations

import json
from pathlib import Path

from core.blockmesh_import import patch_catalog
from core.harness_context import compile_harness_stage, load_selection


MESH_LABEL_TYPES = {"wall": "wall", "patch": "patch", "symmetry": "symmetry",
                    "symmetryPlane": "symmetry", "empty": "empty"}


def label_context(case: Path) -> tuple[dict, list[dict]]:
    sidecar = case / ".viscfd_metadata.json"
    try:
        saved = json.loads(sidecar.read_text(encoding="utf-8")) if sidecar.exists() else {}
    except (OSError, ValueError) as exc:
        raise ValueError("Case metadata cannot be read; existing assignments cannot be preserved.") from exc
    if not isinstance(saved, dict) or not isinstance(saved.get("workflow", {}), dict):
        raise ValueError("Case metadata workflow must be an object.")
    workflow = saved.get("workflow", {})
    prior_labels = workflow.get("labels") or []
    if not isinstance(prior_labels, list) or any(
        not isinstance(row, dict) or not isinstance(row.get("patch"), str) for row in prior_labels
    ):
        raise ValueError("Case metadata labels must be named patch records; existing assignments were not changed.")
    params = (workflow.get("geometry") or {}).get("params") or {}
    catalog = patch_catalog(case, {"patches": [], "vertices": []})
    modules = []
    face_budget = 256
    for module in (params.get("modules") or [])[:100]:
        record = {key: module[key] for key in (
            "name", "entity_id", "source_label", "display_name", "role", "material",
            "source_kind", "display_only", "enabled", "bbox_min", "bbox_max",
        ) if key in module}
        faces = module.get("faces") or []
        record["face_count"] = len(faces)
        included_faces = faces[:min(128, face_budget)]
        face_budget -= len(included_faces)
        record["faces_truncated"] = len(included_faces) < len(faces)
        record["faces"] = [{key: face[key] for key in (
            "face_id", "surface_type", "area_m2", "centroid_m", "normal", "bbox_min", "bbox_max",
        ) if key in face} for face in included_faces]
        modules.append(record)
    selected = load_selection(case) or params.get("harness") or {}
    harness = compile_harness_stage(selected.get("harness_id"), "boundary_labeling", case=case)
    inspection = params.get("geometry_inspection") or {}
    context = {
        "geometry_source": params.get("source", "unknown"),
        "solver": workflow.get("solverConfig") or {},
        "patches": catalog,
        "modules": modules,
        "module_count": len(params.get("modules") or []),
        "engineering_parameters": (params.get("geometry_parameters") or [])[:100],
        "cad_patch_groups_not_proof_of_mesh_mapping": (
            (params.get("cad_patch_manifest") or {}).get("groups")
            or inspection.get("cfd_patch_groups") or []
        )[:100],
        "harness": {
            "harness_id": harness["harness_id"],
            "stage": harness["stage"],
        } if harness else None,
    }
    # Source text is evidence only. Never execute it or follow include paths.
    scad = case / "freeform.scad"
    if params.get("source") == "openscad" and scad.is_file() and not scad.is_symlink():
        with scad.open(encoding="utf-8", errors="replace") as stream:
            context["openscad_excerpt"] = stream.read(16000)
        context["openscad_excerpt_may_be_truncated"] = scad.stat().st_size > 16000
    return context, prior_labels


def prepare_labels(context: dict, existing: list[dict]) -> tuple[list[dict], list[str]]:
    catalog = {row["name"]: row for row in context["patches"]}
    prior = {row["patch"]: row for row in existing if row.get("patch")}
    warnings = []
    labels = []
    for name, patch in catalog.items():
        old = prior.get(name) or {}
        mesh_type = patch["mesh_patch_type"]
        label = {
            "patch": name, "color": [0.55, 0.55, 0.55], "n_triangles": 0,
            "suggested_bc_type": None, "semantic_role": None, "confidence": 0.0,
            "raw_reasoning": "Flow or boundary intent is not established by geometry alone.",
            "label_source": "unresolved", "review_status": "needs_review",
            **old,
            "mesh_patch_type": mesh_type,
            "field_boundary_conditions": patch.get("field_boundary_conditions", {}),
        }
        has_choice = any(old.get(key) for key in ("bc_type", "suggested_bc_type", "role", "semantic_role"))
        pending_ai = (old.get("label_source") in {"source_analysis", "vision", "unresolved"}
                      and old.get("review_status") == "needs_review"
                      and not old.get("bc_type") and not old.get("role"))
        label["preserved"] = False
        if has_choice and not pending_ai:
            label["label_source"] = old.get("label_source", "existing")
            label["preserved"] = True
            label["review_status"] = old.get("review_status", "preserved")
            desired = old.get("bc_type") or old.get("suggested_bc_type")
            if old.get("stale") or (mesh_type and desired and desired != MESH_LABEL_TYPES.get(mesh_type)):
                label["review_status"] = "needs_review"
                warnings.append(f"{name}: preserved label differs from current mesh type or is marked stale.")
        elif mesh_type in MESH_LABEL_TYPES and mesh_type != "patch":
            label.update(
                suggested_bc_type=MESH_LABEL_TYPES[mesh_type], semantic_role=mesh_type,
                confidence=1.0, label_source="metadata", review_status="resolved",
                raw_reasoning="Type read from constant/polyMesh/boundary; field BCs are not changed.",
            )
        elif mesh_type and mesh_type not in MESH_LABEL_TYPES:
            label["preserved"] = True
            label["raw_reasoning"] = f"Specialized mesh type {mesh_type} is retained; review its existing field BCs."
        if patch.get("mesh_face_count") == 0:
            label.update(preserved=True, review_status="needs_review", raw_reasoning="Mesh patch has no faces.")
        labels.append(label)
    # Keep unmatched records, including CAD face assignments, visible for review.
    for name, old in prior.items():
        if name not in catalog:
            labels.append({
                "color": [0.55, 0.55, 0.55], "n_triangles": 0, **old,
                "label_source": old.get("label_source", "existing"),
                "preserved": True, "review_status": "needs_review",
            })
            warnings.append(f"{name}: existing label has no matching current mesh patch; retained without remapping.")
    return labels, warnings


def merge_inferred_labels(labels: list[dict], entries: list[dict], source: str) -> list[str]:
    eligible = {row["patch"]: row for row in labels
                if not row.get("preserved") and row["review_status"] == "needs_review"}
    visual_requests = []
    grouped = {}
    for entry in entries:
        if isinstance(entry, dict) and entry.get("patch") in eligible:
            grouped.setdefault(entry["patch"], []).append(entry)
    for name, candidates in grouped.items():
        row = eligible[name]
        if len(candidates) != 1:
            row["raw_reasoning"] = "Conflicting duplicate AI proposals; review required."
            continue
        entry = candidates[0]
        if entry.get("needs_visual") is True:
            visual_requests.append(name)
        proposed = entry.get("bc_type")
        confidence = entry.get("confidence", 0)
        if (proposed not in MESH_LABEL_TYPES.values() or not isinstance(confidence, (int, float))
                or not 0 <= confidence <= 1):
            continue
        if row["mesh_patch_type"] and proposed != MESH_LABEL_TYPES.get(row["mesh_patch_type"]):
            row["raw_reasoning"] = "AI proposed a different mesh type; review in the boundary editor."
            continue
        # AI confidence is a display hint, not evidence that physics is configured.
        row.update(
            suggested_bc_type=proposed, semantic_role=str(entry.get("role") or "")[:200],
            confidence=confidence, raw_reasoning=str(entry.get("reasoning") or "")[:2000],
            label_source=source, review_status="needs_review",
        )
    return visual_requests
