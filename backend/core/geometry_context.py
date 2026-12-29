"""Stable Geometry Studio context projected into Workbench revisions."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any


UNIT_SCALE = {"m": 1.0, "mm": 0.001, "cm": 0.01}


def geometry_parameters(spec: dict, units: str) -> list[dict]:
    """Flatten the modeling graph into a stable, agent-friendly contract."""
    parameters: list[dict] = []

    def add(name: str, value: float, *, label: str, operation_id: str = "", unit: str | None = None, integer: bool = False):
        numeric = float(value)
        magnitude = abs(numeric)
        step = 1.0 if integer or numeric.is_integer() else (0.05 if magnitude >= 1 else 0.01 if magnitude >= 0.1 else 0.005)
        parameters.append({
            "name": name,
            "label": label,
            "value": numeric,
            "step": step,
            "integer": integer,
            "unit": unit or units,
            "kind": "number",
            "source": "geometry-studio",
            "operation_id": operation_id,
        })

    add("geometry.tolerance", spec.get("tolerance", 0.05), label="Geometry tolerance", unit=units)
    for name, parameter in (spec.get('source') or {}).get('parameters', {}).items():
        add('source.' + name, parameter['value'], label=parameter.get('label') or name, operation_id='source', unit=parameter['unit'], integer=parameter['unit'] == 'count')
    for operation in spec.get("operations", []):
        operation_id = str(operation.get("id", "operation"))
        operation_type = str(operation.get("type", "operation"))
        fields = {
            "box": ("origin", "size"), "extrude": ("origin", "size"),
            "cylinder": ("origin", "direction"), "sphere": ("origin",), "gear": ("origin",),
            "translate": ("vector",), "rotate": ("origin", "axis"), "scale": ("origin", "vector"),
        }.get(operation_type, ())
        for field in fields:
            values = operation.get(field)
            if values is None:
                continue
            for axis, value in zip(("x", "y", "z"), values):
                dimensionless = field in {"axis", "direction"} or (field == "vector" and operation_type == "scale")
                add(f"{operation_id}.{field}_{axis}", value, label=f"{operation_id} {field} {axis}", operation_id=operation_id, unit="1" if dimensionless else units)
        for field, label, unit in (("radius", "radius", units), ("height", "height", units), ("module", "module", units), ("bore_radius", "bore radius", units), ("angle", "angle", "deg")):
            applicable = {"radius": {"cylinder", "sphere"}, "height": {"cylinder", "gear"},
                          "module": {"gear"}, "bore_radius": {"gear"}, "angle": {"rotate"}}
            if field in operation and operation[field] is not None and operation_type in applicable[field]:
                add(f"{operation_id}.{field}", operation[field], label=f"{operation_id} {label}", operation_id=operation_id, unit=unit)
        if operation_type == "gear" and operation.get("teeth") is not None:
            add(f"{operation_id}.teeth", operation["teeth"], label=f"{operation_id} teeth", operation_id=operation_id, unit="count", integer=True)
    return parameters


def semantic_role(name: str, explicit: dict[str, str] | None = None) -> str:
    if explicit and name in explicit:
        return explicit[name]
    token = name.casefold()
    for role in ("inlet", "outlet", "symmetry", "cyclic", "ami", "porous", "rotating", "wall"):
        if role in token:
            return role
    if "region" in token or "fluid" in token or "solid" in token:
        return "region"
    return "boundary"


def _round_vector(values: list[float] | tuple[float, ...] | None) -> list[float] | None:
    return [round(float(value), 9) for value in values] if values is not None else None


def _face_descriptors(preview: dict) -> dict[str, dict]:
    points = preview.get("points") or []
    triangles = preview.get("triangles") or []
    triangle_face_ids = preview.get("triangle_face_ids") or []
    grouped: dict[str, list[list[int]]] = {}
    for index, face_id in enumerate(triangle_face_ids):
        if index < len(triangles):
            grouped.setdefault(face_id, []).append(triangles[index])
    descriptors: dict[str, dict] = {}
    for face in preview.get("faces") or []:
        face_id = face.get("id")
        triangles_for_face = grouped.get(face_id, [])
        area = 0.0
        centroid = [0.0, 0.0, 0.0]
        normal = [0.0, 0.0, 0.0]
        count = 0
        for triangle in triangles_for_face:
            try:
                a, b, c = ([float(value) for value in points[index]] for index in triangle)
            except (IndexError, TypeError, ValueError):
                continue
            ab = [b[index] - a[index] for index in range(3)]
            ac = [c[index] - a[index] for index in range(3)]
            cross = [ab[1] * ac[2] - ab[2] * ac[1], ab[2] * ac[0] - ab[0] * ac[2], ab[0] * ac[1] - ab[1] * ac[0]]
            triangle_area = 0.5 * math.sqrt(sum(value * value for value in cross))
            area += triangle_area
            normal = [normal[index] + cross[index] for index in range(3)]
            centroid = [centroid[index] + (a[index] + b[index] + c[index]) / 3 for index in range(3)]
            count += 1
        if count:
            centroid = [value / count for value in centroid]
        normal_length = math.sqrt(sum(value * value for value in normal))
        if normal_length:
            normal = [value / normal_length for value in normal]
        bounds = face.get("bounds")
        descriptor = {
            "face_id": face_id,
            "body_id": face.get("body_id"),
            "label": face.get("label", face_id),
            "center": _round_vector(face.get("center", centroid)),
            "normal": _round_vector(face.get("normal", normal)),
            "area": round(face.get("area", area), 9),
            "bounds": {key: _round_vector(value) for key, value in bounds.items()} if isinstance(bounds, dict) else _round_vector(bounds),
            "surface_type": face.get("surface_type"),
        }
        signature_data = {key: descriptor.get(key) for key in ("body_id", "center", "normal", "area", "bounds", "surface_type")}
        descriptor["topology_signature"] = hashlib.sha256(json.dumps(signature_data, sort_keys=True).encode()).hexdigest()[:20]
        descriptors[face_id] = descriptor
    return descriptors


def geometry_groups(spec: dict, preview: dict, patch_map: dict) -> list[dict]:
    """Convert draft-local patch IDs into named groups with stable selectors."""
    descriptors = _face_descriptors(preview)
    explicit = spec.get("groups") if isinstance(spec.get("groups"), dict) else {}
    groups = []
    for patch in patch_map.get("patches") or []:
        name = patch.get("name", "walls")
        faces = [descriptors[face_id] for face_id in patch.get("face_ids", []) if face_id in descriptors]
        groups.append({
            "name": name,
            "role": semantic_role(name, explicit),
            "classification": "explicit" if all(face["face_id"] in spec.get("patches", {}) for face in faces) else "includes_unassigned",
            "selector": {
                "faces": [face.get("face_id") for face in faces],
                "body_ids": sorted({face.get("body_id") for face in faces if face.get("body_id")}),
                "descriptors": faces,
            },
        })
    return groups


def revision_impact(previous: dict | None, current: dict, *, base_revision: str | None = None) -> dict:
    previous = previous or {}
    old_parameters = {item.get("name"): item.get("value") for item in previous.get("parameters", [])}
    new_parameters = {item.get("name"): item.get("value") for item in current.get("parameters", [])}
    old_groups = {item.get("name"): item for item in previous.get("groups", [])}
    new_groups = {item.get("name"): item for item in current.get("groups", [])}
    changed_parameters = sorted(name for name in set(old_parameters) | set(new_parameters) if old_parameters.get(name) != new_parameters.get(name))
    added_groups = sorted(set(new_groups) - set(old_groups))
    removed_groups = sorted(set(old_groups) - set(new_groups))
    changed_groups = sorted(name for name in set(old_groups) & set(new_groups) if old_groups[name] != new_groups[name])
    old_solids = previous.get('body_count', previous.get("solid_count"))
    new_solids = current.get('body_count', current.get("solid_count"))
    geometry_changed = previous.get('geometry_hash') != current.get('geometry_hash')
    return {
        "base_revision": base_revision,
        "geometry_changed": previous.get("geometry_hash") != current.get("geometry_hash"),
        "shape_changed": previous.get('shape_hash') != current.get('shape_hash') if current.get('shape_hash') and previous.get('shape_hash') else None,
        "discretization_changed": previous.get('discretization_hash') != current.get('discretization_hash') if current.get('discretization_hash') and previous.get('discretization_hash') else None,
        "semantic_changed": previous.get('semantic_hash') != current.get('semantic_hash') if current.get('semantic_hash') and previous.get('semantic_hash') else None,
        "changed_parameters": changed_parameters,
        "added_groups": added_groups,
        "removed_groups": removed_groups,
        "changed_groups": changed_groups,
        "bodies_added": max(int(new_solids or 0) - int(old_solids or 0), 0),
        "bodies_removed": max(int(old_solids or 0) - int(new_solids or 0), 0),
        "mesh": "stale" if previous.get('geometry_hash') != current.get('geometry_hash') else 'unchanged',
        "boundary_conditions": "stale" if geometry_changed or added_groups or removed_groups or changed_groups else "unchanged",
        "solver_setup": "needs_review" if geometry_changed else "not_rechecked",
    }
