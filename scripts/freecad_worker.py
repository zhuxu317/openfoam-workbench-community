#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
from pathlib import Path

import FreeCAD as App
import Import
import MeshPart
import Part


SUPPORTED_EXTENSIONS = {".fcstd", ".step", ".stp", ".iges", ".igs", ".brep", ".brp"}


def safe_name(value: str, fallback: str) -> str:
    parts = re.findall(r"[A-Za-z0-9]+", value)
    clean = "".join(part[:1].upper() + part[1:] for part in parts)
    if not clean or not clean[0].isalpha():
        clean = re.sub(r"[^A-Za-z0-9]+", "", fallback) or "Body"
    return clean[:60]


def source_shapes(source: Path) -> tuple[object, list[tuple[str, object]]]:
    suffix = source.suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"unsupported FreeCAD import type: {suffix}")
    if suffix == ".fcstd":
        document = App.openDocument(str(source))
    else:
        document = App.newDocument("PrepFoamImport")
        if suffix in {".step", ".stp", ".iges", ".igs"}:
            Import.insert(str(source), document.Name)
        else:
            shape = Part.Shape()
            shape.read(str(source))
            feature = document.addObject("Part::Feature", "ImportedShape")
            feature.Label = source.stem
            feature.Shape = shape

    bodies: list[tuple[str, object]] = []
    seen: set[tuple[float, ...]] = set()
    objects = sorted(
        document.Objects,
        key=lambda obj: (
            len(getattr(getattr(obj, "Shape", None), "Solids", [])) != 1,
            len(getattr(obj, "OutList", [])),
            str(getattr(obj, "Name", "")),
        ),
    )
    for obj in objects:
        shape = getattr(obj, "Shape", None)
        if shape is None or shape.isNull():
            continue
        solids = list(shape.Solids)
        if solids:
            for index, solid in enumerate(solids, 1):
                box = solid.BoundBox
                signature = tuple(round(value, 7) for value in (
                    solid.Volume, box.XMin, box.YMin, box.ZMin,
                    box.XMax, box.YMax, box.ZMax,
                ))
                if solid.Volume <= 0 or signature in seen:
                    continue
                seen.add(signature)
                label = str(getattr(obj, "Label", "") or getattr(obj, "Name", "Body"))
                if label.startswith("Open CASCADE STEP translator"):
                    label = f"{source.stem}_{len(bodies) + 1:03d}"
                if len(solids) > 1:
                    label = f"{label}_{index:03d}"
                bodies.append((label, solid.copy()))
        elif shape.isClosed() and shape.Volume > 0:
            bodies.append((str(getattr(obj, "Label", "Body")), shape.copy()))
    if not bodies:
        raise ValueError("the CAD document contains no closed solid bodies")
    return document, bodies


def finite_vector(value, size: int, field: str) -> list[float]:
    if (
        not isinstance(value, list)
        or len(value) != size
        or not all(isinstance(item, (int, float)) and math.isfinite(item) for item in value)
    ):
        raise ValueError(f"{field} must contain {size} finite numbers")
    return [float(item) for item in value]


def validated_transform(name: str, value: object) -> dict:
    transform = value if isinstance(value, dict) else {}
    allowed = {"schema_version", "translation_m", "quaternion_xyzw", "center_m", "enabled"}
    unknown = sorted(set(transform) - allowed)
    if unknown:
        raise ValueError(f"{name}: unsupported transform fields: {', '.join(unknown)}")
    if transform.get("schema_version", 1) != 1:
        raise ValueError(f"{name}: unsupported Transform3D schema version")
    translation = finite_vector(transform.get("translation_m", [0.0, 0.0, 0.0]), 3, f"{name}: translation_m")
    center = finite_vector(transform.get("center_m", [0.0, 0.0, 0.0]), 3, f"{name}: center_m")
    quaternion = finite_vector(transform.get("quaternion_xyzw", [0.0, 0.0, 0.0, 1.0]), 4, f"{name}: quaternion_xyzw")
    magnitude = math.sqrt(sum(component * component for component in quaternion))
    if magnitude <= 1.0e-12:
        raise ValueError(f"{name}: quaternion_xyzw must not be zero")
    quaternion = [component / magnitude for component in quaternion]
    if quaternion[3] < 0:
        quaternion = [-component for component in quaternion]
    enabled = transform.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ValueError(f"{name}: enabled must be boolean")
    return {
        "schema_version": 1,
        "translation_m": translation,
        "quaternion_xyzw": quaternion,
        "center_m": center,
        "enabled": enabled,
    }


def transformed(shape, transform: dict):
    result = shape.copy()
    x, y, z, w = transform["quaternion_xyzw"]
    rotation = App.Rotation(x, y, z, w)
    center_mm = App.Vector(*(value * 1000.0 for value in transform["center_m"]))
    translation_mm = App.Vector(*(value * 1000.0 for value in transform["translation_m"]))
    base = center_mm.sub(rotation.multVec(center_mm)).add(translation_mm)
    result.Placement = App.Placement(base, rotation).multiply(result.Placement)
    return result


def scaled_to_metres(shape):
    matrix = App.Matrix()
    matrix.A11 = 0.001
    matrix.A22 = 0.001
    matrix.A33 = 0.001
    return shape.transformGeometry(matrix)


def bounds(shape) -> list[list[float]]:
    box = shape.BoundBox
    return [
        [float(box.XMin), float(box.YMin), float(box.ZMin)],
        [float(box.XMax), float(box.YMax), float(box.ZMax)],
    ]


def vector_values(vector, scale: float = 1.0) -> list[float]:
    return [float(vector.x) * scale, float(vector.y) * scale, float(vector.z) * scale]


def shape_center_of_mass(shape):
    center = getattr(shape, "CenterOfMass", None)
    if center is not None:
        return center
    solids = [solid for solid in shape.Solids if solid.Volume > 0]
    total = sum(solid.Volume for solid in solids)
    if total <= 0:
        raise ValueError("shape has no positive-volume centre of mass")
    return App.Vector(*(
        sum(solid.Volume * getattr(solid.CenterOfMass, axis) for solid in solids) / total
        for axis in ("x", "y", "z")
    ))


def rounded_values(values, digits: int = 8):
    if isinstance(values, list):
        return [rounded_values(value, digits) for value in values]
    if isinstance(values, float):
        return round(values, digits)
    return values


def surface_descriptor(face, *, scale: float) -> dict:
    surface = face.Surface
    surface_type = str(getattr(surface, "TypeId", type(surface).__name__)).removeprefix("Part::Geom")
    parameter_range = list(face.ParameterRange)
    u = (parameter_range[0] + parameter_range[1]) * 0.5
    v = (parameter_range[2] + parameter_range[3]) * 0.5
    try:
        normal = vector_values(face.normalAt(u, v))
    except Exception:
        normal = None
    descriptor = {
        "surface_type": surface_type,
        "area": float(face.Area) * scale * scale,
        "centroid": vector_values(face.CenterOfMass, scale),
        "bounds": [[value * scale for value in corner] for corner in bounds(face)],
        "normal": normal,
    }
    radius = getattr(surface, "Radius", None)
    if isinstance(radius, (int, float)) and math.isfinite(radius):
        descriptor["radius"] = float(radius) * scale
    axis = getattr(surface, "Axis", None)
    if axis is not None:
        descriptor["axis"] = vector_values(axis)
    return rounded_values(descriptor)


def geometry_digest(payload: dict, length: int = 16) -> str:
    encoded = json.dumps(rounded_values(payload), sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()[:length]


def entity_identity(label: str, index: int, shape) -> str:
    descriptor = {
        "label": label,
        "source_order": index,
        "volume_mm3": float(shape.Volume),
        "bounds_mm": bounds(shape),
        "face_count": len(shape.Faces),
    }
    return f"cad_entity_{geometry_digest(descriptor)}"


def edge_signature(edge) -> str:
    descriptor = {
        "length_mm": float(edge.Length),
        "bounds_mm": bounds(edge),
        "vertices_mm": sorted(rounded_values(vector_values(vertex.Point)) for vertex in edge.Vertexes),
    }
    return geometry_digest(descriptor, 20)


def face_records(
    original_shape,
    transformed_shape,
    entity_id: str,
    faces_dir: Path,
    linear_deflection: float,
    angular_deflection: float,
) -> list[dict]:
    source_faces = list(original_shape.Faces)
    output_faces = list(transformed_shape.Faces)
    if len(source_faces) != len(output_faces):
        raise ValueError(f"{entity_id}: rigid transform changed face count")
    source_descriptors = [surface_descriptor(face, scale=0.001) for face in source_faces]
    face_ids = [
        f"{entity_id}_face_{geometry_digest(descriptor)}"
        for descriptor in source_descriptors
    ]
    if len(set(face_ids)) != len(face_ids):
        raise ValueError(f"{entity_id}: face fingerprints are ambiguous")
    edge_to_faces: dict[str, set[str]] = {}
    face_edges = []
    for face_id, face in zip(face_ids, source_faces):
        signatures = [edge_signature(edge) for edge in face.Edges]
        face_edges.append(signatures)
        for signature in signatures:
            edge_to_faces.setdefault(signature, set()).add(face_id)

    records = []
    for face_id, source_descriptor, signatures, face in zip(face_ids, source_descriptors, face_edges, output_faces):
        output_shape = scaled_to_metres(face)
        stl_path = faces_dir / f"{face_id}.stl"
        mesh = MeshPart.meshFromShape(
            Shape=output_shape,
            LinearDeflection=linear_deflection,
            AngularDeflection=angular_deflection,
            Relative=False,
        )
        mesh.write(str(stl_path))
        current = surface_descriptor(face, scale=0.001)
        neighbors = sorted({
            neighbor
            for signature in signatures
            for neighbor in edge_to_faces.get(signature, set())
            if neighbor != face_id
        })
        records.append({
            "face_id": face_id,
            "entity_id": entity_id,
            "surface_type": current["surface_type"],
            "area_m2": current["area"],
            "centroid_m": current["centroid"],
            "bbox_min": current["bounds"][0],
            "bbox_max": current["bounds"][1],
            "normal": current.get("normal"),
            "axis": current.get("axis"),
            "radius_m": current.get("radius"),
            "adjacent_face_ids": neighbors,
            "source_fingerprint": geometry_digest(source_descriptor, 32),
            "n_triangles": int(mesh.CountFacets),
            "stl_path": f".prepfoam/freecad/faces/{face_id}.stl",
        })
    return records


def load_transforms(path: Path | None) -> dict:
    if path is None:
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("transforms must be a JSON object")
    return payload


def load_model_spec(path: Path | None) -> dict:
    if path is None:
        return {"schema_version": 1, "primitives": [], "operations": []}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or set(payload) - {"schema_version", "primitives", "operations"}:
        raise ValueError("model spec contains unsupported fields")
    if payload.get("schema_version") != 1:
        raise ValueError("unsupported model spec schema version")
    if not isinstance(payload.get("primitives", []), list) or not isinstance(payload.get("operations", []), list):
        raise ValueError("model spec primitives and operations must be lists")
    operations = payload.get("operations", [])
    normalized_operations = []
    for operation in operations:
        required = {"operation_id", "kind", "operand_entity_ids", "result_entity_id", "result_name"}
        if not isinstance(operation, dict) or set(operation) != required:
            raise ValueError("boolean operation has unsupported or missing fields")
        if not isinstance(operation["operation_id"], str) or not re.fullmatch(r"cad_op_[a-f0-9]{16}", operation["operation_id"]):
            raise ValueError("boolean operation_id is invalid")
        if operation["kind"] not in {"cut", "fuse", "common", "extract_fluid_domain"}:
            raise ValueError("boolean kind is not allowed")
        operands = operation["operand_entity_ids"]
        if not isinstance(operands, list) or len(operands) < 2 or len(operands) > 100 or len(set(operands)) != len(operands):
            raise ValueError("boolean operands must contain 2-100 unique entity IDs")
        if not all(isinstance(value, str) and re.fullmatch(r"cad_entity_[a-f0-9]{16}", value) for value in operands):
            raise ValueError("boolean operand identity is invalid")
        if not isinstance(operation["result_entity_id"], str) or not re.fullmatch(r"cad_entity_[a-f0-9]{16}", operation["result_entity_id"]):
            raise ValueError("boolean result identity is invalid")
        if not isinstance(operation["result_name"], str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,79}", operation["result_name"]):
            raise ValueError("boolean result name is invalid")
        normalized_operations.append(operation)
    return {"schema_version": 1, "primitives": payload.get("primitives", []), "operations": normalized_operations}


def positive(value, field: str, *, allow_zero: bool = False) -> float:
    if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0 or (value == 0 and not allow_zero):
        raise ValueError(f"{field} must be {'non-negative' if allow_zero else 'positive'}")
    return float(value)


def primitive_shape(record: object):
    if not isinstance(record, dict) or set(record) != {"entity_id", "definition"}:
        raise ValueError("primitive record must contain only entity_id and definition")
    entity_id = record["entity_id"]
    if not isinstance(entity_id, str) or not re.fullmatch(r"cad_entity_[a-f0-9]{16}", entity_id):
        raise ValueError("primitive entity_id is invalid")
    definition = record["definition"]
    if not isinstance(definition, dict):
        raise ValueError("primitive definition must be an object")
    kind = definition.get("kind")
    common = {"kind", "name"}
    name = definition.get("name")
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,79}", name):
        raise ValueError("primitive name is invalid")
    if kind == "box":
        allowed = common | {"size_m", "origin_m"}
        size = finite_vector(definition.get("size_m"), 3, "box size_m")
        if any(value <= 0 for value in size):
            raise ValueError("box size_m values must be positive")
        origin = finite_vector(definition.get("origin_m", [0, 0, 0]), 3, "box origin_m")
        shape = Part.makeBox(*(value * 1000 for value in size), App.Vector(*(value * 1000 for value in origin)))
    elif kind in {"cylinder", "cone", "pipe"}:
        origin = finite_vector(definition.get("origin_m", [0, 0, 0]), 3, f"{kind} origin_m")
        axis = finite_vector(definition.get("axis", [0, 0, 1]), 3, f"{kind} axis")
        if math.sqrt(sum(value * value for value in axis)) <= 1.0e-12:
            raise ValueError(f"{kind} axis must not be zero")
        origin_vector = App.Vector(*(value * 1000 for value in origin))
        axis_vector = App.Vector(*axis)
        if kind == "cylinder":
            allowed = common | {"radius_m", "height_m", "origin_m", "axis"}
            shape = Part.makeCylinder(
                positive(definition.get("radius_m"), "cylinder radius_m") * 1000,
                positive(definition.get("height_m"), "cylinder height_m") * 1000,
                origin_vector, axis_vector,
            )
        elif kind == "cone":
            allowed = common | {"radius1_m", "radius2_m", "height_m", "origin_m", "axis"}
            shape = Part.makeCone(
                positive(definition.get("radius1_m"), "cone radius1_m") * 1000,
                positive(definition.get("radius2_m"), "cone radius2_m", allow_zero=True) * 1000,
                positive(definition.get("height_m"), "cone height_m") * 1000,
                origin_vector, axis_vector,
            )
        else:
            allowed = common | {"inner_radius_m", "outer_radius_m", "length_m", "origin_m", "axis"}
            inner = positive(definition.get("inner_radius_m"), "pipe inner_radius_m")
            outer = positive(definition.get("outer_radius_m"), "pipe outer_radius_m")
            if inner >= outer:
                raise ValueError("pipe inner radius must be less than outer radius")
            length = positive(definition.get("length_m"), "pipe length_m")
            shape = Part.makeCylinder(outer * 1000, length * 1000, origin_vector, axis_vector).cut(
                Part.makeCylinder(inner * 1000, length * 1000, origin_vector, axis_vector)
            )
    elif kind == "sphere":
        allowed = common | {"radius_m", "center_m"}
        center = finite_vector(definition.get("center_m", [0, 0, 0]), 3, "sphere center_m")
        shape = Part.makeSphere(
            positive(definition.get("radius_m"), "sphere radius_m") * 1000,
            App.Vector(*(value * 1000 for value in center)),
        )
    elif kind == "enclosure":
        allowed = common | {"inner_size_m", "wall_thickness_m", "origin_m"}
        inner = finite_vector(definition.get("inner_size_m"), 3, "enclosure inner_size_m")
        if any(value <= 0 for value in inner):
            raise ValueError("enclosure inner_size_m values must be positive")
        thickness = positive(definition.get("wall_thickness_m"), "enclosure wall_thickness_m")
        origin = finite_vector(definition.get("origin_m", [0, 0, 0]), 3, "enclosure origin_m")
        outer = Part.makeBox(
            *((value + 2 * thickness) * 1000 for value in inner),
            App.Vector(*(value * 1000 for value in origin)),
        )
        inner_origin = App.Vector(*((value + thickness) * 1000 for value in origin))
        shape = outer.cut(Part.makeBox(*(value * 1000 for value in inner), inner_origin))
    else:
        raise ValueError(f"unsupported primitive kind: {kind}")
    unknown = sorted(set(definition) - allowed)
    if unknown:
        raise ValueError(f"{kind} contains unsupported fields: {', '.join(unknown)}")
    if shape.isNull() or not shape.isClosed() or not shape.isValid() or shape.Volume <= 0:
        raise ValueError(f"{name}: primitive did not produce a valid closed solid")
    return entity_id, name, definition, shape


def run(args: argparse.Namespace) -> dict:
    source = args.source.resolve()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    geometry_dir = output / "geometry"
    geometry_dir.mkdir(parents=True, exist_ok=True)
    faces_dir = output / "faces"
    faces_dir.mkdir(parents=True, exist_ok=True)
    transforms = load_transforms(args.transforms)
    model_spec = load_model_spec(args.model_spec)
    imported_document, source_bodies = source_shapes(source)
    output_document = App.newDocument("PrepFoamModel")
    used_names: set[str] = set()
    manifest_bodies = []

    records = []
    for index, (label, original_shape) in enumerate(source_bodies, 1):
        base = safe_name(label, f"Body_{index:03d}")
        name = f"Solid_Imported_{base}"
        suffix = 2
        while name in used_names:
            name = f"Solid_Imported_{base}_{suffix}"
            suffix += 1
        used_names.add(name)
        records.append({
            "label": label, "name": name, "entity_id": entity_identity(label, index, original_shape),
            "shape": original_shape, "role": "Solid", "material": "Imported", "source_kind": "imported",
        })
    for primitive in model_spec["primitives"]:
        entity_id, semantic_name, definition, original_shape = primitive_shape(primitive)
        name = f"Solid_Primitive_{safe_name(semantic_name, 'Primitive')}"
        if name in used_names or any(item["entity_id"] == entity_id for item in records):
            raise ValueError(f"duplicate primitive identity or name: {semantic_name}")
        used_names.add(name)
        records.append({
            "label": semantic_name, "name": name, "entity_id": entity_id,
            "shape": original_shape, "role": "Solid", "material": "Generated",
            "source_kind": "primitive", "primitive": definition,
        })

    for record in records:
        original_shape = record["shape"]
        transform = validated_transform(record["name"], transforms.get(record["name"]))
        record["identity_shape"] = original_shape
        record["transform"] = transform
        record["shape"] = transformed(original_shape, transform)
        record["enabled"] = transform["enabled"]
        record["consumed"] = False

    for operation in model_spec["operations"]:
        available = {record["entity_id"]: record for record in records if not record["consumed"]}
        missing = [entity_id for entity_id in operation["operand_entity_ids"] if entity_id not in available]
        if missing:
            raise ValueError(f"{operation['operation_id']}: unavailable operands: {', '.join(missing)}")
        operands = [available[entity_id] for entity_id in operation["operand_entity_ids"]]
        if not all(record["enabled"] for record in operands):
            raise ValueError(f"{operation['operation_id']}: disabled entities cannot be boolean operands")
        if operation["kind"] == "extract_fluid_domain" and operands[0].get("primitive", {}).get("kind") == "enclosure":
            definition = operands[0]["primitive"]
            thickness = float(definition["wall_thickness_m"])
            inner_origin = [float(value) + thickness for value in definition.get("origin_m", [0, 0, 0])]
            base_shape = Part.makeBox(
                *(float(value) * 1000 for value in definition["inner_size_m"]),
                App.Vector(*(value * 1000 for value in inner_origin)),
            )
            result_shape = transformed(base_shape, operands[0]["transform"])
        else:
            result_shape = operands[0]["shape"].copy()
        for operand in operands[1:]:
            if operation["kind"] in {"cut", "extract_fluid_domain"}:
                result_shape = result_shape.cut(operand["shape"])
            elif operation["kind"] == "fuse":
                result_shape = result_shape.fuse(operand["shape"])
            else:
                result_shape = result_shape.common(operand["shape"])
        result_shape = result_shape.removeSplitter()
        if result_shape.isNull() or not result_shape.isClosed() or not result_shape.isValid() or result_shape.Volume <= 0:
            raise ValueError(f"{operation['operation_id']}: boolean result is not a valid closed solid")
        for operand in operands:
            operand["consumed"] = True
        name = f"Solid_Boolean_{safe_name(operation['result_name'], 'Result')}"
        if name in used_names or any(record["entity_id"] == operation["result_entity_id"] for record in records):
            raise ValueError(f"{operation['operation_id']}: duplicate result identity or name")
        used_names.add(name)
        result_transform = validated_transform(name, transforms.get(name))
        records.append({
            "label": operation["result_name"], "name": name,
            "entity_id": operation["result_entity_id"], "identity_shape": result_shape,
            "shape": transformed(result_shape, result_transform), "transform": result_transform,
            "enabled": result_transform["enabled"], "consumed": False,
            "role": "Fluid" if operation["kind"] == "extract_fluid_domain" else "Solid",
            "material": "Generated", "source_kind": "boolean",
            "source_entity_ids": operation["operand_entity_ids"],
            "topology_operation": operation,
        })

    for record in (item for item in records if not item["consumed"]):
        label = record["label"]
        name = record["name"]
        original_shape = record["identity_shape"]
        transform = validated_transform(name, transforms.get(name))
        enabled = record["enabled"]
        shape = record["shape"]
        entity_id = record["entity_id"]
        feature = output_document.addObject("Part::Feature", name)
        feature.Label = label
        feature.Shape = shape

        output_shape = scaled_to_metres(shape)
        stl_path = geometry_dir / f"{name}.stl"
        mesh = MeshPart.meshFromShape(
            Shape=output_shape,
            LinearDeflection=args.linear_deflection,
            AngularDeflection=args.angular_deflection,
            Relative=False,
        )
        mesh.write(str(stl_path))
        source_bounds = bounds(shape)
        output_bounds = [[value * 0.001 for value in corner] for corner in source_bounds]
        faces = face_records(
            original_shape,
            shape,
            entity_id,
            faces_dir,
            args.linear_deflection,
            args.angular_deflection,
        )
        manifest_bodies.append({
            "name": name,
            "entity_id": entity_id,
            "label": label,
            "role": record["role"],
            "material": record["material"],
            "source_kind": record["source_kind"],
            "primitive": record.get("primitive"),
            "source_entity_ids": record.get("source_entity_ids", []),
            "topology_operation": record.get("topology_operation"),
            "enabled": enabled,
            "closed": bool(shape.isClosed()),
            "valid": bool(shape.isValid()),
            "volume_m3": float(shape.Volume) * 1.0e-9,
            "surface_area_m2": float(shape.Area) * 1.0e-6,
            "centroid_m": vector_values(shape_center_of_mass(shape), 0.001),
            "source_bounds_mm": source_bounds,
            "bbox_min": output_bounds[0],
            "bbox_max": output_bounds[1],
            "n_triangles": int(mesh.CountFacets),
            "stl_path": f".prepfoam/geometry/{name}.stl",
            "transform": {
                "schema_version": transform["schema_version"],
                "translation_m": transform["translation_m"],
                "quaternion_xyzw": transform["quaternion_xyzw"],
                "center_m": transform["center_m"],
            },
            "faces": faces,
        })

    output_document.recompute()
    output_document.saveAs(str(output / "model.FCStd"))
    enabled_features = [obj for obj, body in zip(output_document.Objects, manifest_bodies) if body["enabled"]]
    Import.export(enabled_features, str(output / "model.step"))
    Part.makeCompound([obj.Shape for obj in enabled_features]).exportBrep(str(output / "model.brep"))
    App.closeDocument(output_document.Name)
    App.closeDocument(imported_document.Name)
    enabled_bodies = [body for body in manifest_bodies if body["enabled"]]
    if not enabled_bodies:
        raise ValueError("all imported FreeCAD bodies are disabled")
    manifest = {
        "schema_version": 1,
        "provider": "freecad",
        "provider_status": "experimental",
        "freecad_version": ".".join(App.Version()[:3]),
        "source_name": source.name,
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "freecad_internal_unit": "mm",
        "openfoam_coordinate_unit": "m",
        "tessellation": {
            "linear_deflection_m": args.linear_deflection,
            "angular_deflection_rad": args.angular_deflection,
        },
        "bodies": manifest_bodies,
        "exports": {"fcstd": "model.FCStd", "step": "model.step", "brep": "model.brep"},
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (output / "model-spec.json").write_text(json.dumps(model_spec, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=os.environ.get("PREPFOAM_FREECAD_SOURCE"))
    parser.add_argument("--output", type=Path, default=os.environ.get("PREPFOAM_FREECAD_OUTPUT"))
    parser.add_argument("--transforms", type=Path, default=os.environ.get("PREPFOAM_FREECAD_TRANSFORMS"))
    parser.add_argument("--model-spec", type=Path, default=os.environ.get("PREPFOAM_FREECAD_MODEL_SPEC"))
    parser.add_argument("--linear-deflection", type=float, default=float(os.environ.get("PREPFOAM_FREECAD_LINEAR_DEFLECTION", "0.005")))
    parser.add_argument("--angular-deflection", type=float, default=float(os.environ.get("PREPFOAM_FREECAD_ANGULAR_DEFLECTION", "0.35")))
    args, unknown = parser.parse_known_args()
    unexpected = [value for value in unknown if Path(value).name != Path(__file__).name]
    if unexpected:
        parser.error(f"unrecognized arguments: {' '.join(unexpected)}")
    if args.source is None or args.output is None:
        parser.error("source and output are required")
    if args.linear_deflection <= 0 or args.angular_deflection <= 0:
        parser.error("tessellation tolerances must be positive")
    try:
        manifest = run(args)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}), flush=True)
        return 2
    print(json.dumps({"ok": True, "manifest": manifest}))
    return 0


raise SystemExit(main())
