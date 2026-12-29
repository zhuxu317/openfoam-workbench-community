"""Isolated geometry kernels. No Case or OpenFOAM knowledge lives here."""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import math
import os
import struct
from pathlib import Path

BUILD123D_OPERATIONS = ["box", "cylinder", "sphere", "gear", "extrude", "translate", "rotate", "scale", "clean", "remove", "union", "cut", "intersection"]


def source_engine():
    definition = importlib.util.spec_from_file_location('workbench_cad_source', Path(__file__).with_name('geometry_source.py'))
    engine = importlib.util.module_from_spec(definition)
    definition.loader.exec_module(engine)
    return engine


def capabilities(adapter):
    if adapter != "build123d":
        raise ValueError("build123d is the only Geometry Studio authoring worker")
    try:
        module = importlib.import_module("build123d")
        formats = {name: {'available': True, 'kind': 'cad' if name in {'step', 'stp', 'brep', 'iges', 'igs'} else 'mesh'} for name in ['step', 'stp', 'brep', 'iges', 'igs', 'stl', 'obj', 'ply']}
        for names, dependency in [(['3mf'], 'lxml'), (['vtk', 'vtu'], 'pyvista')]:
            ready = importlib.util.find_spec(dependency) is not None
            for name in names:
                formats[name] = {'available': ready, 'kind': 'mesh', 'reason': None if ready else f'Configured CAD Python lacks {dependency}'}
        return {"adapter": adapter, "available": True, "kernel": "OpenCascade / build123d", "version": module.__version__, "operations": BUILD123D_OPERATIONS, "cad_faces": True, "mesh_assets": "inspection and placement only", "import_formats": formats,
                'source_language': 'build123d-safe-v1', 'source_available': os.name == 'posix', 'source_calls': [name for name in source_engine().CONSTRUCTORS if hasattr(module, name)],
                'source_execution': 'bounded CAD AST interpreter; no Python exec, filesystem or process interfaces',
                "reason": "Configured build123d worker is ready"}
    except (ImportError, OSError, RuntimeError) as error:
        return {"adapter": adapter, "available": False, "operations": [], "reason": str(error)}


def mesh_result(points, triangles, face_ids, bodies, faces, edges, output, spec):
    import numpy as np
    import trimesh

    points = np.asarray(points, dtype=float).reshape((-1, 3))
    triangles = np.asarray(triangles, dtype=int).reshape((-1, 3))
    mesh = trimesh.Trimesh(points, triangles, process=False)
    mesh.merge_vertices()
    # OCCT already orients cavity shells inward; normal repair can invert them.
    points = np.asarray(mesh.vertices, dtype=float)
    if len(mesh.faces) == len(face_ids):
        triangles = np.asarray(mesh.faces, dtype=int)
    degenerate = int(np.sum(mesh.area_faces < 1e-18))
    edge_counts = {}
    for triangle in triangles:
        for a, b in ((triangle[0], triangle[1]), (triangle[1], triangle[2]), (triangle[2], triangle[0])):
            edge = tuple(sorted((int(a), int(b))))
            edge_counts[edge] = edge_counts.get(edge, 0) + 1
    non_manifold_edges = sum(1 for count in edge_counts.values() if count > 2)
    try:
        self_intersection = bool(mesh.is_self_intersecting)
    except (AttributeError, TypeError, ValueError):
        self_intersection = None
    try:
        components = len(mesh.split(only_watertight=False))
    except (AttributeError, TypeError, ValueError, ModuleNotFoundError):
        components = None
    def finite_scalar(value, fallback=0.0):
        try:
            value = float(value)
        except (TypeError, ValueError):
            return fallback
        return value if math.isfinite(value) else fallback

    def finite_vector(value, fallback):
        try:
            candidate = [finite_scalar(item, float(default)) for item, default in zip(value, fallback)]
        except (TypeError, ValueError):
            return list(fallback)
        return candidate if all(math.isfinite(item) for item in candidate) else list(fallback)

    point_centroid = points.mean(axis=0).tolist() if len(points) else [0.0, 0.0, 0.0]
    validation = {"watertight": bool(mesh.is_watertight), "normals_consistent": bool(mesh.is_winding_consistent), "invalid_faces": degenerate, "empty": len(triangles) == 0, "bounds": {"min": points.min(axis=0).tolist() if len(points) else [0, 0, 0], "max": points.max(axis=0).tolist() if len(points) else [0, 0, 0]}, "units": spec["units"], "coordinate_system": "right-handed", "surface_area": finite_scalar(mesh.area), "volume": finite_scalar(abs(mesh.volume)), "centroid": finite_vector(mesh.center_mass, point_centroid) if len(points) else point_centroid, "non_manifold_edges": non_manifold_edges, "self_intersection": self_intersection, "region_connectivity": components, "meshability": "ready" if bool(mesh.is_watertight) and not degenerate else "review", "errors": [], "warnings": []}
    if validation["empty"] or not bodies:
        validation["errors"].append("Geometry contains no solid")
    if not validation["watertight"]:
        validation["errors"].append("Export surface is not watertight")
    if not validation["normals_consistent"]:
        validation["errors"].append("Surface normals are inconsistent")
    if degenerate:
        validation["errors"].append(f"{degenerate} degenerate triangles")
    validation["status"] = "failed" if validation["errors"] else "passed"
    validation['meshability'] = 'requires-native-mesh-check'
    validation['body_count'] = len(bodies)
    validation['solid_count'] = sum(body.get('solid_count', 0) for body in bodies)
    validation['mesh_body_count'] = sum(body.get('source_kind') == 'mesh' for body in bodies)
    validation['checked'] = ['surface closure', 'triangle degeneracy', 'edge incidence', 'winding consistency']
    validation['not_checked'] = ['CFD volume mesh quality', 'boundary condition compatibility', 'solver readiness']
    if self_intersection is None:
        validation['not_checked'].append('surface self-intersection')
    scale = {"m": 1.0, "mm": 0.001, "cm": 0.01}[spec["units"]]
    patches = {}
    for face_id in face_ids:
        name = spec.get("patches", {}).get(face_id, "walls")
        patches.setdefault(name, {"name": name, "face_ids": [], "triangle_indices": []})
    for index, face_id in enumerate(face_ids):
        patch = patches[spec.get("patches", {}).get(face_id, "walls")]
        if face_id not in patch["face_ids"]:
            patch["face_ids"].append(face_id)
        patch["triangle_indices"].append(index)
    assigned = spec.get("patches", {})
    validation["patch_coverage"] = round(sum(face_id in assigned for face_id in face_ids) / max(len(triangles), 1), 6)
    validation["boundary_review_required"] = len(set(face_ids) - assigned.keys()) > 0 or bool(spec.get("unresolved_patches"))
    def write_solid(stream, name, indices):
        stream.write(f"solid {name}\n")
        for index in indices:
            triangle = points[triangles[index]] * scale
            normal = np.cross(triangle[1] - triangle[0], triangle[2] - triangle[0])
            length = np.linalg.norm(normal)
            normal = normal / length if length else normal
            stream.write("facet normal " + " ".join(map(str, normal)) + "\nouter loop\n")
            for vertex in triangle:
                stream.write("vertex " + " ".join(map(str, vertex)) + "\n")
            stream.write("endloop\nendfacet\n")
        stream.write(f"endsolid {name}\n")
    with (output / "surface.stl").open("w") as stream:
        for patch in patches.values():
            write_solid(stream, patch["name"], patch["triangle_indices"])
    by_id = {face["id"]: face for face in faces}
    triangles_by_face = {}
    for index, face_id in enumerate(face_ids):
        triangles_by_face.setdefault(face_id, []).append(index)
    for body in bodies:
        filename = "body-" + hashlib.sha256(body["id"].encode()).hexdigest()[:16] + ".stl"
        start = 0
        with (output / filename).open('wb') as stream:
            body_indices = [index for face_id in body['face_ids'] for index in triangles_by_face.get(face_id, [])]
            stream.write(('Workbench display body ' + body['id']).encode('utf-8')[:80].ljust(80, b'\0'))
            stream.write(struct.pack('<I', len(body_indices)))
            for face_id in body["face_ids"]:
                indices = triangles_by_face.get(face_id, [])
                by_id[face_id]["triangle_start"] = start
                by_id[face_id]["triangle_count"] = len(indices)
                for index in indices:
                    vertices = points[triangles[index]] * scale
                    normal = np.cross(vertices[1] - vertices[0], vertices[2] - vertices[0])
                    length = np.linalg.norm(normal)
                    normal = normal / length if length else normal
                    stream.write(struct.pack('<12fH', *normal, *vertices.reshape(-1), 0))
                start += len(indices)
        body["surface_artifact"] = filename
        body["triangle_count"] = start
    patch_map = {"schema_version": 2, "units": "m", "source_units": spec["units"], "faces": faces, "patches": list(patches.values()), "unassigned_faces": [f["id"] for f in faces if f["id"] not in assigned], "unresolved_patches": spec.get("unresolved_patches", []), "default_patch": "walls", "default_patch_is_classification": False, "identity_scope": "revision-scoped CAD faces; only verified matches carry assignments"}
    preview = {"points": points.tolist(), "triangles": triangles.tolist(), "triangle_face_ids": face_ids, "bodies": bodies, "faces": faces, "edges": edges, "bounds": validation["bounds"]}
    for face in faces:
        if face.get('entity_kind') == 'mesh_surface':
            indices = triangles_by_face.get(face['id'], [])
            face['area'] = float(sum(mesh.area_faces[index] for index in indices))
    entities = {key: value for key, value in preview.items() if key not in {'points', 'triangles', 'triangle_face_ids'}}
    entities.update(point_count=len(points), triangle_count=len(triangles))
    for filename, payload in (("preview.json", preview), ("validation.json", validation), ("patch-map.json", patch_map), ("model-spec.json", spec)):
        (output / filename).write_text(json.dumps(payload, allow_nan=False))
    (output / 'entity-map.json').write_text(json.dumps(entities, allow_nan=False))
    return preview, validation


def write_mesh_usda(output, preview, spec):
    points = ", ".join("(" + ", ".join(map(str, p)) + ")" for p in preview["points"])
    indices = ", ".join(str(i) for t in preview["triangles"] for i in t)
    counts = ", ".join("3" for _ in preview["triangles"])
    meters = {"m": 1, "mm": .001, "cm": .01}[spec["units"]]
    document = f'''#usda 1.0
# workbench-model-spec: {json.dumps(spec, separators=(',', ':'))}
(
    defaultPrim = "Geometry"
    metersPerUnit = {meters}
    upAxis = "Z"
)
def Mesh "Geometry"
{{
    uniform token subdivisionScheme = "none"
    point3f[] points = [{points}]
    int[] faceVertexCounts = [{counts}]
    int[] faceVertexIndices = [{indices}]
}}
'''
    (output / "model.usda").write_text(document)


def annotate_yacv_glb(path, faces=(), bodies=()):
    """Mark exported model nodes so YACV can compute their camera bounds.

    build123d's OCCT glTF writer does not emit YACV's optional node name
    metadata. YACV treats unnamed nodes as helper geometry when it fits the
    camera, which leaves a newly opened viewer centered on an empty scene.
    Keep the source GLB intact apart from adding the small JSON extras block.
    """
    import struct

    payload = Path(path).read_bytes()
    if len(payload) < 20 or payload[:4] != b"glTF":
        raise ValueError("build123d did not produce a valid binary glTF artifact")
    _, version, _ = struct.unpack_from("<4sII", payload, 0)
    if version != 2:
        raise ValueError("Unsupported glTF version")
    json_length, json_type = struct.unpack_from("<II", payload, 12)
    if json_type != 0x4E4F534A:
        raise ValueError("glTF JSON chunk is missing")
    json_start = 20
    document = json.loads(payload[json_start:json_start + json_length].decode("utf-8").rstrip(" "))
    face_by_id = {face["id"]: face for face in faces}
    body_by_id = {body["id"]: body for body in bodies}
    for node in document.get("nodes", []):
        extras = dict(node.get("extras") or {})
        extras.setdefault("__yacv_name", "model")
        identity = node.get("name")
        if identity in face_by_id:
            extras["workbench"] = {"kind": "face", "id": identity, "body_id": face_by_id[identity]["body_id"]}
        elif identity in body_by_id:
            extras["workbench"] = {"kind": "body", "id": identity}
        node["extras"] = extras
    # Give YACV a predictable engineering preview material.  The OCCT glTF
    # writer may omit materials for a plain solid; YACV then inherits a dark
    # default and back-face culling can make the artifact appear empty.
    materials = document.setdefault("materials", [])
    if not materials:
        materials.append({
            "name": "OpenFOAM Workbench preview",
            "pbrMetallicRoughness": {
                "baseColorFactor": [0.08, 0.72, 0.92, 1.0],
                "metallicFactor": 0.08,
                "roughnessFactor": 0.58,
            },
            "doubleSided": True,
        })
    for mesh in document.get("meshes", []):
        face_id = mesh.get("name")
        material_index = 0
        if face_id in face_by_id:
            material_index = len(materials)
            materials.append({
                "name": face_id,
                "pbrMetallicRoughness": {"baseColorFactor": [0.08, 0.72, 0.92, 1.0], "metallicFactor": 0.08, "roughnessFactor": 0.58},
                "doubleSided": True,
            })
        for primitive in mesh.get("primitives", []):
            primitive["material"] = material_index
    encoded = json.dumps(document, separators=(",", ":")).encode("utf-8")
    encoded += b" " * ((4 - len(encoded) % 4) % 4)
    json_chunk = struct.pack("<II", len(encoded), json_type) + encoded
    rest = payload[20 + json_length:]
    total_length = 12 + len(json_chunk) + len(rest)
    Path(path).write_bytes(struct.pack("<4sII", b"glTF", 2, total_length) + json_chunk + rest)



def gear_points(op):
    """Return a compact parametric tooth outline for a standard spur gear."""
    import math
    teeth = int(op["teeth"])
    module = float(op["module"])
    pitch = module * teeth / 2.0
    root = max(module * 0.25, pitch - 1.25 * module)
    tip = pitch + module
    points = []
    for index in range(teeth):
        center = 2 * math.pi * index / teeth
        half = math.pi / teeth
        for radius, angle in ((root, center - half), (root, center - half * .55), (tip, center - half * .42), (tip, center + half * .42), (root, center + half * .55), (root, center + half)):
            points.append((op.get("origin", [0, 0, 0])[0] + radius * math.cos(angle), op.get("origin", [0, 0, 0])[1] + radius * math.sin(angle)))
    return points


def reconcile_patches(spec, faces, previous):
    if not previous:
        return spec
    old_spec = previous["spec"]
    old_faces = {face["id"]: face for face in previous["faces"]}
    scales = {"m": 1.0, "mm": .001, "cm": .01}
    def signature(face, units):
        if face.get("entity_kind") != "cad_face" or not all(key in face for key in ("bounds", "center", "area", "normal")):
            return None
        scale = scales[units]
        return (face["body_id"], face["surface_type"],
                tuple(round(value * scale, 8) for value in face["center"]),
                tuple(round(value, 8) for value in face["normal"]), round(face["area"] * scale * scale, 8),
                tuple(round(value * scale, 8) for key in ("min", "max") for value in face["bounds"][key]))
    candidates = {}
    for face in faces:
        candidates.setdefault(signature(face, spec["units"]), []).append(face["id"])
    patches, unresolved = {}, list(spec.get("unresolved_patches", []))
    for face_id, patch in spec.get("patches", {}).items():
        if old_spec.get("patches", {}).get(face_id) != patch:
            if face_id in {face["id"] for face in faces}:
                patches[face_id] = patch
            continue
        face = old_faces.get(face_id)
        key = signature(face, old_spec["units"]) if face else None
        matches = candidates.get(key, []) if key is not None else []
        if len(matches) == 1:
            patches[matches[0]] = patch
        else:
            record = {"face_id": face_id, "patch": patch, "reason": "Face changed or has no unique verified CAD match", "descriptor": face}
            if record not in unresolved:
                unresolved.append(record)
    return {**spec, "patches": patches, "unresolved_patches": unresolved}


def build_build123d(spec, output):
    from build123d import Align, Axis, Box, Compound, Cylinder, Location, Part, Plane, Polygon, Pos, Rectangle, Sphere, Unit, export_brep, export_gltf, extrude, import_brep, import_step, import_stl
    solids = {}
    body_sources = {}
    mesh_sources = {}
    def mesh_shape(key, mesh):
        converted = output / ('.mesh-' + hashlib.sha256(key.encode()).hexdigest()[:16] + '.stl')
        mesh.export(str(converted), file_type='stl')
        shape = import_stl(str(converted))
        converted.unlink()
        return shape
    unit_scale = {"m": 1.0, "mm": 0.001, "cm": 0.01}
    for asset in spec.get("assets", []):
        source = output / asset["file"]
        source_format = asset["format"]
        if source_format in {"step", "stp"}:
            imported = import_step(str(source))
        elif source_format == "brep":
            imported = import_brep(str(source))
        elif source_format in {"iges", "igs"}:
            from OCP.IGESControl import IGESControl_Reader
            reader = IGESControl_Reader()
            if not reader.ReadFile(str(source)).name.endswith("RetDone") or not reader.TransferRoots():
                raise ValueError("Unable to read IGES source")
            imported = Part(reader.OneShape())
        elif source_format == "stl":
            imported = import_stl(str(source))
        elif source_format in {"obj", "3mf", "ply", "vtk", "vtu"}:
            if source_format in {"vtk", "vtu"}:
                import pyvista
                loaded = pyvista.read(str(source)).extract_surface().triangulate()
                import trimesh
                loaded = trimesh.Trimesh(vertices=loaded.points, faces=loaded.faces.reshape((-1, 4))[:, 1:], process=False)
            else:
                import trimesh
                loaded = trimesh.load_mesh(str(source), process=False)
                if hasattr(loaded, "geometry"):
                    loaded = loaded.to_geometry()
            converted = output / ".converted-source.stl"
            loaded.export(str(converted), file_type="stl")
            imported = import_stl(str(converted))
        else:
            raise ValueError("Unsupported build123d source format: " + source_format)
        # STEP/IGES readers normalize encoded file units to OCCT millimetres.
        normalized_units = "mm" if source_format in {"step", "stp", "iges", "igs"} else asset["units"]
        factor = unit_scale[normalized_units] / unit_scale[spec["units"]]
        is_mesh = source_format in {"stl", "obj", "3mf", "ply", "vtk", "vtu"}
        if is_mesh:
            import trimesh
            source_mesh = loaded if source_format != 'stl' else trimesh.load_mesh(str(source), process=False)
            source_mesh.apply_scale(factor)
            mesh_sources[asset['id']] = source_mesh
            imported = mesh_shape(asset['id'], source_mesh)
            factor = 1
        def named_solids(shape, parent_location):
            if shape.children:
                return [part for child in shape.children for part in named_solids(child, parent_location * shape.location)]
            parts = []
            for solid in shape.solids():
                part = parent_location * solid
                part.label = solid.label or shape.label
                parts.append(part)
            return parts
        imported_solids = named_solids(imported, Location()) if not is_mesh else []
        parts = imported_solids or [imported]
        for index, part in enumerate(parts):
            label = part.label
            if factor != 1:
                part = part.scale(factor, about=(0, 0, 0))
            body_id = asset["id"] if len(parts) == 1 else f"{asset['id']}_part_{index + 1:04d}"
            part.label = label or (asset["label"] if len(parts) == 1 else f"{asset['label']} · {index + 1}")
            solids[body_id] = part
            body_sources[body_id] = {"asset_id": asset["id"], "source_label": asset["label"], "source_kind": "mesh" if is_mesh else "cad", "source_units": normalized_units}
    if spec.get('source'):
        if mesh_sources or any(op['type'] not in {'translate', 'rotate', 'scale', 'clean', 'remove', 'union', 'cut', 'intersection'} for op in spec['operations']):
            raise ValueError('CAD source requires solid CAD inputs and supports only subsequent body operations')
        source = spec['source']
        code = (output / source['file']).read_bytes()
        if hashlib.sha256(code).hexdigest() != source['sha256']:
            raise ValueError('CAD source content hash changed')
        parameters = {}
        for name, parameter in source.get('parameters', {}).items():
            unit, value = parameter['unit'], parameter['value']
            parameters[name] = value * unit_scale[unit] / unit_scale[spec['units']] if unit in unit_scale else int(value) if unit == 'count' else value
        solids = source_engine().evaluate_source(code.decode('utf-8'), parameters, dict(solids))
        body_sources = {key: {**body_sources.get(key, {'source_kind': 'cad', 'source_label': shape.label or key}),
                              'source_authority': 'build123d-safe-v1'} for key, shape in solids.items()}
    for op in spec["operations"]:
        kind = op["type"]
        origin = op.get("origin", [0, 0, 0])
        if kind in {'clean', 'remove'}:
            target = op.get('target')
            if target not in solids:
                raise ValueError(f'{kind} target {target} is unavailable')
            if kind == 'remove':
                solids.pop(target)
                body_sources.pop(target, None)
                mesh_sources.pop(target, None)
            else:
                if body_sources.get(target, {}).get('source_kind') == 'mesh':
                    raise ValueError('CAD clean removes redundant splitters; it does not repair triangle meshes')
                solids[target] = solids[target].clean()
            continue
        if kind == "box":
            solid = Pos(*origin) * Box(*op["size"], align=(Align.MIN, Align.MIN, Align.MIN))
        elif kind == "extrude":
            profile = Rectangle(op["size"][0], op["size"][1], align=(Align.MIN, Align.MIN))
            solid = Pos(*origin) * extrude(profile, amount=op["size"][2])
        elif kind == "cylinder":
            plane = Plane(origin=origin, z_dir=op.get("direction") or [0, 0, 1])
            solid = plane.location * Cylinder(op["radius"], op["height"], align=(Align.CENTER, Align.CENTER, Align.MIN))
        elif kind == "sphere":
            solid = Pos(*origin) * Sphere(op["radius"])
        elif kind == "gear":
            if op.get("pressure_angle", 20) != 20:
                raise ValueError("Demonstration gear has a fixed tooth outline; pressure_angle editing is unsupported")
            outline = Polygon(*gear_points(op))
            solid = Pos(*origin) * extrude(outline.faces()[0], amount=op["height"])
            if op.get("bore_radius", 0) > 0:
                solid = solid - (Pos(origin[0], origin[1], origin[2]) * Cylinder(op["bore_radius"], op["height"], align=(Align.CENTER, Align.CENTER, Align.MIN)))
        elif kind == "translate":
            target = op.get("target")
            if target not in solids:
                raise ValueError(f"translate target {target} is unavailable")
            if target in mesh_sources:
                mesh_sources[target].apply_translation(op.get('vector', [0, 0, 0]))
                solids[target] = mesh_shape(target, mesh_sources[target])
            else:
                solids[target] = Pos(*op.get("vector", [0, 0, 0])) * solids[target]
            continue
        elif kind in {"rotate", "scale"}:
            target = op.get("target")
            if target not in solids:
                raise ValueError(f"{kind} target {target} is unavailable")
            if target in mesh_sources:
                import numpy as np
                import trimesh
                mesh = mesh_sources[target]
                if kind == 'rotate':
                    mesh.apply_transform(trimesh.transformations.rotation_matrix(math.radians(op.get('angle', 0)), op.get('axis', [0, 0, 1]), point=origin))
                else:
                    mesh.vertices = (mesh.vertices - np.array(origin)) * np.array(op.get('vector', [1, 1, 1])) + np.array(origin)
                solids[target] = mesh_shape(target, mesh)
                continue
            if kind == "rotate":
                solids[target] = solids[target].rotate(Axis(origin, op.get("axis", [0, 0, 1])), op.get("angle", 0))
            else:
                solids[target] = solids[target].scale(tuple(op.get("vector", [1, 1, 1])), about=origin)
            continue
        elif kind in {"union", "cut", "intersection"}:
            if any(body_sources.get(key, {}).get("source_kind") == "mesh" for key in op["operands"]):
                raise ValueError("Triangle assets support placement and inspection; CAD Boolean editing requires a solid CAD source")
            operands = [solids.pop(key) for key in op["operands"]]
            solid = operands[0]
            for right in operands[1:]:
                if kind == "union":
                    solid = solid + right
                elif kind == "cut":
                    solid = solid - right
                else:
                    solid = solid & right
        else:
            raise ValueError(f"build123d adapter does not support {kind} yet")
        solids[op["id"]] = solid
    if not solids:
        raise ValueError("Geometry contains no solid")
    from OCP.BRepTools import BRepTools
    from OCP.TopTools import TopTools_FormatVersion
    version = TopTools_FormatVersion.TopTools_FormatVersion_VERSION_3
    cad_solids = [solid for key, solid in solids.items() if key not in mesh_sources]
    shape = Compound(cad_solids)
    if cad_solids and not BRepTools.Write_s(shape.wrapped, str(output / 'model.brep'), False, False, version):
        raise ValueError('Canonical CAD export failed')
    canonical = shape.scale(unit_scale[spec['units']], about=(0, 0, 0)) if spec['units'] != 'm' else shape
    canonical_path = output / '.shape-metres.brep'
    BRepTools.Write_s(canonical.wrapped, str(canonical_path), False, False, version)
    shape_hash = hashlib.sha256(canonical_path.read_bytes()).hexdigest()
    if mesh_sources:
        shape_hash = hashlib.sha256(json.dumps({'cad_brep': shape_hash, 'mesh_bodies': {
            key: {'points_m': (mesh.vertices * unit_scale[spec['units']]).tolist(), 'triangles': mesh.faces.tolist()}
            for key, mesh in mesh_sources.items()}}, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    canonical_path.unlink()
    points, triangles, face_ids, bodies, faces = [], [], [], [], []
    display_bodies = []
    for key, solid in solids.items():
        body_faces, display_faces = [], []
        bounds = solid.bounding_box()
        vector = lambda v: [float(v.X), float(v.Y), float(v.Z)]
        is_mesh = body_sources.get(key, {}).get("source_kind") == "mesh"
        if not is_mesh and not solid.is_valid:
            raise ValueError(f'Body {key} fails the OpenCascade shape validity check')
        # Mesh shared CAD edges together; independent face meshing can leave cracks.
        if not is_mesh:
            solid.tessellate(spec['tolerance'])
        for index, face in enumerate(solid.faces()):
            face_id = f"{key}:face:{index:04d}"
            vertices, polygons = face.tessellate(spec["tolerance"])
            offset = len(points)
            points.extend([[float(v.X), float(v.Y), float(v.Z)] for v in vertices])
            triangles.extend([[offset + int(v) for v in polygon] for polygon in polygons])
            face_ids.extend([face_id] * len(polygons))
            box = face.bounding_box()
            if is_mesh:
                center = [(getattr(box.min, axis) + getattr(box.max, axis)) / 2 for axis in ("X", "Y", "Z")]
                normal, area, surface_type = [0., 0., 0.], None, "tessellated"
            else:
                center, normal = vector(face.center()), vector(face.normal_at())
                area, surface_type = float(face.area), face.geom_type.name.lower()
            faces.append({"id": face_id, "body_id": key, "label": f"{'Mesh surface' if is_mesh else surface_type.title()} {index + 1}", "surface_type": surface_type, "entity_kind": "mesh_surface" if is_mesh else "cad_face", "center": center, "normal": normal, **({"area": area} if area is not None else {}), "bounds": {"min": vector(box.min), "max": vector(box.max)}})
            body_faces.append(face_id)
            face.label = face_id
            display_faces.append(face)
        if not body_faces:
            raise ValueError(f"Body {key} has no usable surface")
        bodies.append({"id": key, "label": solid.label or key, "face_ids": body_faces, "bounds": {"min": vector(bounds.min), "max": vector(bounds.max)}, "volume": float(solid.volume), 'solid_count': 0 if is_mesh else len(solid.solids()), "capabilities": ["inspect", "placement"] + ([] if is_mesh else ["cad_boolean"]), **body_sources.get(key, {"source_kind": "cad", "source_label": key})})
        display_bodies.append(Compound(children=display_faces, label=key))
    previous_file = output / "previous-topology.json"
    previous = json.loads(previous_file.read_text()) if previous_file.is_file() else None
    spec = reconcile_patches(spec, faces, previous)
    mesh_result(points, triangles, face_ids, bodies, faces, [], output, spec)
    preview = json.loads((output / "preview.json").read_text())
    digest = lambda value: hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    fingerprints = {'schema_version': 1, 'shape_hash': shape_hash,
                    'discretization_hash': digest({'points_m': [[v * unit_scale[spec['units']] for v in p] for p in preview['points']], 'triangles': preview['triangles']}),
                    'semantic_hash': digest({key: spec.get(key, {}) for key in ['patches', 'groups', 'unresolved_patches']}),
                    'shape_units': 'm', 'shape_method': 'OCCT BREP v3 without triangulation plus original mesh topology; metre coordinates'}
    (output / 'geometry-fingerprints.json').write_text(json.dumps(fingerprints))
    export_gltf(Compound(children=display_bodies, label="geometry"), output / "model.glb", unit={"m": Unit.M, "mm": Unit.MM, "cm": Unit.CM}[spec["units"]], binary=True)
    annotate_yacv_glb(output / "model.glb", faces, bodies)
    write_mesh_usda(output, preview, spec)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--adapter", choices=["build123d"], required=True)
    parser.add_argument("--capabilities", action="store_true")
    parser.add_argument("--input")
    parser.add_argument("--output")
    args = parser.parse_args()
    if args.capabilities:
        print(json.dumps(capabilities(args.adapter)))
        return
    spec = json.loads(Path(args.input).read_text())
    if spec.get('source'):
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (4 * 1024**3, 4 * 1024**3))
        resource.setrlimit(resource.RLIMIT_CPU, (120, 125))
        resource.setrlimit(resource.RLIMIT_FSIZE, (512 * 1024**2, 512 * 1024**2))
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    build_build123d(spec, output)
    print(json.dumps({"status": "ok"}))


if __name__ == "__main__":
    main()
