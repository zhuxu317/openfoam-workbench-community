"""Deterministic multi-block mesh generation for axis-aligned rack solids."""

from __future__ import annotations

import math
from collections import defaultdict
from pathlib import Path
from typing import Any


TOLERANCE = 1e-8

MINIMUM_DICTIONARIES = {
    "controlDict": """FoamFile
{
    version 2.0;
    format ascii;
    class dictionary;
    object controlDict;
}
application blockMesh;
startFrom startTime;
startTime 0;
stopAt endTime;
endTime 1;
deltaT 1;
writeControl timeStep;
writeInterval 1;
runTimeModifiable true;
""",
    "fvSchemes": """FoamFile
{
    version 2.0;
    format ascii;
    class dictionary;
    object fvSchemes;
}
ddtSchemes { default Euler; }
gradSchemes { default Gauss linear; }
divSchemes { default none; }
laplacianSchemes { default Gauss linear corrected; }
interpolationSchemes { default linear; }
snGradSchemes { default corrected; }
""",
    "fvSolution": """FoamFile
{
    version 2.0;
    format ascii;
    class dictionary;
    object fvSolution;
}
solvers {}
""",
}


def axis_aligned_cube_bounds(primitive: dict[str, Any]) -> tuple[list[float], list[float]] | None:
    if primitive.get("kind") != "cube" or len(primitive.get("matrix") or []) != 16:
        return None
    matrix = [primitive["matrix"][offset:offset + 4] for offset in range(0, 16, 4)]
    if not all(math.isfinite(float(value)) for row in matrix for value in row):
        return None
    linear = [row[:3] for row in matrix[:3]]
    occupied_rows: set[int] = set()
    for column in range(3):
        entries = [abs(float(linear[row][column])) for row in range(3)]
        nonzero = [row for row, value in enumerate(entries) if value > TOLERANCE]
        if len(nonzero) != 1 or nonzero[0] in occupied_rows:
            return None
        occupied_rows.add(nonzero[0])
    size = [float(value) for value in primitive.get("size") or []]
    if len(size) != 3 or any(value <= 0 or not math.isfinite(value) for value in size):
        return None
    axes = [
        (-value / 2, value / 2) if primitive.get("center") else (0.0, value)
        for value in size
    ]
    corners = []
    for x in axes[0]:
        for y in axes[1]:
            for z in axes[2]:
                local = [x, y, z, 1.0]
                corners.append([
                    sum(float(matrix[row][column]) * local[column] for column in range(4))
                    for row in range(3)
                ])
    return (
        [min(point[axis] for point in corners) for axis in range(3)],
        [max(point[axis] for point in corners) for axis in range(3)],
    )


def conformal_eligibility(module_primitives: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    boxes: list[dict[str, Any]] = []
    unsupported: list[dict[str, Any]] = []
    for module, primitives in module_primitives.items():
        if not primitives:
            unsupported.append({"module": module, "reason": "no CSG primitives"})
            continue
        for index, primitive in enumerate(primitives):
            bounds = axis_aligned_cube_bounds(primitive)
            if bounds is None:
                unsupported.append({
                    "module": module,
                    "primitive": index,
                    "reason": "not an axis-aligned cube",
                })
                continue
            boxes.append({"module": module, "min": bounds[0], "max": bounds[1]})
    return {
        "eligible": bool(boxes) and not unsupported,
        "boxes": boxes,
        "unsupported": unsupported,
    }


def _unique_coordinates(values: list[float], merge_tolerance: float) -> list[float]:
    ordered = sorted(float(value) for value in values)
    result: list[float] = []
    for value in ordered:
        if not result or abs(value - result[-1]) > merge_tolerance:
            result.append(value)
    return result


def _contains(box: dict[str, Any], point: tuple[float, float, float]) -> bool:
    return all(
        float(box["min"][axis]) - TOLERANCE < point[axis]
        < float(box["max"][axis]) + TOLERANCE
        for axis in range(3)
    )


def _fmt(value: float) -> str:
    return f"{0.0 if abs(value) < 1e-14 else value:.12g}"


def build_rack_block_mesh(
    boxes: list[dict[str, Any]],
    *,
    pad_xy: float,
    pad_z_bottom: float,
    pad_z_top: float,
    base_cell_size: float,
    near_cell_size: float,
    contact_tolerance: float = 0.005,
    directional_patch_prefixes: tuple[str, ...] = (),
) -> tuple[str, dict[str, Any]]:
    if not boxes:
        raise ValueError("rack conformal meshing requires at least one solid cube")
    geometry_min = [min(float(box["min"][axis]) for box in boxes) for axis in range(3)]
    geometry_max = [max(float(box["max"][axis]) for box in boxes) for axis in range(3)]
    domain_min = [
        geometry_min[0] - pad_xy,
        geometry_min[1] - pad_xy,
        geometry_min[2] - pad_z_bottom,
    ]
    domain_max = [
        geometry_max[0] + pad_xy,
        geometry_max[1] + pad_xy,
        geometry_max[2] + pad_z_top,
    ]
    coordinates = [
        _unique_coordinates(
            [domain_min[axis], domain_max[axis]]
            + [float(box[edge][axis]) for box in boxes for edge in ("min", "max")],
            contact_tolerance,
        )
        for axis in range(3)
    ]
    minimum_interval = min(
        values[index + 1] - values[index]
        for values in coordinates
        for index in range(len(values) - 1)
    )
    quality_cell_cap = minimum_interval * 10
    effective_base_cell_size = min(base_cell_size, quality_cell_cap)
    effective_near_cell_size = min(near_cell_size, quality_cell_cap)
    near_min = [geometry_min[axis] - 0.3 for axis in range(3)]
    near_max = [geometry_max[axis] + (0.5 if axis == 2 else 0.3) for axis in range(3)]
    subdivisions: list[list[int]] = []
    for axis, values in enumerate(coordinates):
        counts = []
        for index in range(len(values) - 1):
            midpoint = (values[index] + values[index + 1]) / 2
            target = (
                effective_near_cell_size
                if near_min[axis] <= midpoint <= near_max[axis]
                else effective_base_cell_size
            )
            counts.append(max(1, math.ceil((values[index + 1] - values[index]) / target)))
        subdivisions.append(counts)

    occupied: dict[tuple[int, int, int], str] = {}
    fluid: set[tuple[int, int, int]] = set()
    for i in range(len(coordinates[0]) - 1):
        for j in range(len(coordinates[1]) - 1):
            for k in range(len(coordinates[2]) - 1):
                point = (
                    (coordinates[0][i] + coordinates[0][i + 1]) / 2,
                    (coordinates[1][j] + coordinates[1][j + 1]) / 2,
                    (coordinates[2][k] + coordinates[2][k + 1]) / 2,
                )
                owner = next((str(box["module"]) for box in boxes if _contains(box, point)), None)
                if owner:
                    occupied[(i, j, k)] = owner
                else:
                    fluid.add((i, j, k))

    if not fluid:
        raise ValueError("rack solids occupy the entire requested domain")

    vertex_ids: dict[tuple[int, int, int], int] = {}
    vertices: list[tuple[float, float, float]] = []

    def vertex(index: tuple[int, int, int]) -> int:
        if index not in vertex_ids:
            vertex_ids[index] = len(vertices)
            vertices.append(tuple(coordinates[axis][index[axis]] for axis in range(3)))
        return vertex_ids[index]

    patch_faces: dict[str, list[tuple[int, int, int, int]]] = defaultdict(list)
    blocks: list[tuple[tuple[int, ...], tuple[int, int, int]]] = []
    directions = (
        ((-1, 0, 0), "xmin"), ((1, 0, 0), "xmax"),
        ((0, -1, 0), "ymin"), ((0, 1, 0), "ymax"),
        ((0, 0, -1), "zmin"), ((0, 0, 1), "zmax"),
    )
    solid_orientation = {
        "xmin": "Xp",
        "xmax": "Xm",
        "ymin": "Yp",
        "ymax": "Ym",
        "zmin": "Zp",
        "zmax": "Zm",
    }
    patch_lineage: dict[str, dict[str, Any]] = {}
    for i, j, k in sorted(fluid):
        corners = (
            vertex((i, j, k)), vertex((i + 1, j, k)),
            vertex((i + 1, j + 1, k)), vertex((i, j + 1, k)),
            vertex((i, j, k + 1)), vertex((i + 1, j, k + 1)),
            vertex((i + 1, j + 1, k + 1)), vertex((i, j + 1, k + 1)),
        )
        blocks.append((corners, (subdivisions[0][i], subdivisions[1][j], subdivisions[2][k])))
        faces = {
            "xmin": (corners[0], corners[4], corners[7], corners[3]),
            "xmax": (corners[1], corners[2], corners[6], corners[5]),
            "ymin": (corners[0], corners[1], corners[5], corners[4]),
            "ymax": (corners[3], corners[7], corners[6], corners[2]),
            "zmin": (corners[0], corners[3], corners[2], corners[1]),
            "zmax": (corners[4], corners[5], corners[6], corners[7]),
        }
        for (di, dj, dk), face_name in directions:
            neighbor = (i + di, j + dj, k + dk)
            if neighbor in fluid:
                continue
            owner = occupied.get(neighbor)
            if owner:
                directional = bool(directional_patch_prefixes) and owner.startswith(
                    directional_patch_prefixes
                )
                patch_name = (
                    f"{owner}_{solid_orientation[face_name]}" if directional else owner
                )
                patch_faces[patch_name].append(faces[face_name])
                patch_lineage[patch_name] = {
                    "module": owner,
                    "orientation": solid_orientation[face_name] if directional else None,
                    "surface_film_receiver": directional,
                    "surface_film_wetted": directional and solid_orientation[face_name] != "Zm",
                }
            elif face_name == "zmin":
                patch_faces["Floor"].append(faces[face_name])
            elif face_name == "zmax":
                patch_faces["Ceiling"].append(faces[face_name])
            else:
                patch_faces["Atmosphere_Open"].append(faces[face_name])

    represented_modules = {
        str(row.get("module") or name) for name, row in patch_lineage.items()
    }
    missing_modules = sorted({str(box["module"]) for box in boxes} - represented_modules)
    if missing_modules:
        raise ValueError(f"solid modules have no exposed fluid boundary: {missing_modules}")

    vertex_text = "\n".join(
        f"    ({' '.join(_fmt(value) for value in point)})"
        for point in vertices
    )
    block_text = "\n".join(
        f"    hex ({' '.join(map(str, corners))}) ({' '.join(map(str, counts))}) simpleGrading (1 1 1)"
        for corners, counts in blocks
    )
    patch_order = ["Floor", "Ceiling", "Atmosphere_Open"] + sorted(
        name for name in patch_faces if name not in {"Floor", "Ceiling", "Atmosphere_Open"}
    )
    boundary_parts = []
    for name in patch_order:
        faces = patch_faces.get(name, [])
        if not faces:
            continue
        face_text = "\n".join(f"            ({' '.join(map(str, face))})" for face in faces)
        patch_type = "wall" if name != "Atmosphere_Open" else "patch"
        boundary_parts.append(
            f"    {name}\n    {{\n        type {patch_type};\n        faces\n        (\n{face_text}\n        );\n    }}"
        )
    dictionary = f"""FoamFile
{{
    version 2.0;
    format ascii;
    class dictionary;
    object blockMeshDict;
}}

scale 1;

vertices
(
{vertex_text}
);

blocks
(
{block_text}
);

edges ();

boundary
(
{chr(10).join(boundary_parts)}
);

mergePatchPairs ();
"""
    estimated_cells = sum(a * b * c for _, (a, b, c) in blocks)
    summary = {
        "domain_min": domain_min,
        "domain_max": domain_max,
        "geometry_min": geometry_min,
        "geometry_max": geometry_max,
        "coordinate_planes": [len(values) for values in coordinates],
        "macro_blocks": len(blocks),
        "solid_boxes": len(boxes),
        "estimated_cells": estimated_cells,
        "patches": [name for name in patch_order if patch_faces.get(name)],
        "patch_face_counts": {name: len(faces) for name, faces in patch_faces.items()},
        "patch_lineage": patch_lineage,
        "directional_patch_prefixes": list(directional_patch_prefixes),
        "base_cell_size": base_cell_size,
        "near_cell_size": near_cell_size,
        "effective_base_cell_size": effective_base_cell_size,
        "effective_near_cell_size": effective_near_cell_size,
        "quality_cell_cap": quality_cell_cap,
        "contact_tolerance": contact_tolerance,
    }
    return dictionary, summary


def write_rack_block_mesh(case: Path, boxes: list[dict[str, Any]], **controls: float) -> dict[str, Any]:
    dictionary, summary = build_rack_block_mesh(boxes, **controls)
    system = case / "system"
    system.mkdir(parents=True, exist_ok=True)
    for name, content in MINIMUM_DICTIONARIES.items():
        path = system / name
        if not path.exists():
            path.write_text(content, encoding="utf-8")
    (system / "blockMeshDict").write_text(dictionary, encoding="utf-8")
    return summary


def build_rack_film_block_mesh(
    boxes: list[dict[str, Any]],
    *,
    receiver_prefixes: tuple[str, ...],
    thickness: float,
    target_cell_size: float,
) -> tuple[str, dict[str, Any]]:
    receivers = [
        box for box in boxes
        if str(box.get("module", "")).startswith(receiver_prefixes)
    ]
    if not receivers:
        raise ValueError("rack film has no receiver boxes")
    if thickness <= 0 or target_cell_size <= 0:
        raise ValueError("rack film thickness and target cell size must be positive")

    vertices: list[tuple[float, float, float]] = []
    blocks: list[tuple[tuple[int, ...], tuple[int, int, int]]] = []
    boundary_faces: dict[str, list[tuple[int, int, int, int]]] = defaultdict(list)
    mapped_patches: dict[str, str] = {}
    receiver_rows = []

    for receiver_index, box in enumerate(receivers):
        lower = [float(value) for value in box["min"]]
        upper = [float(value) for value in box["max"]]
        extents = [upper[axis] - lower[axis] for axis in range(3)]
        if min(extents) <= 2 * thickness:
            raise ValueError(
                f"rack film thickness {thickness:g} is too large for {box['module']}"
            )
        coordinates = (
            (lower[0], lower[0] + thickness, upper[0] - thickness, upper[0]),
            (lower[1], lower[1] + thickness, upper[1] - thickness, upper[1]),
            (lower[2], upper[2] - thickness, upper[2]),
        )
        counts = (
            (1, max(1, math.ceil((coordinates[0][2] - coordinates[0][1]) / target_cell_size)), 1),
            (1, max(1, math.ceil((coordinates[1][2] - coordinates[1][1]) / target_cell_size)), 1),
            (max(1, math.ceil((coordinates[2][1] - coordinates[2][0]) / target_cell_size)), 1),
        )
        local_vertices: dict[tuple[int, int, int], int] = {}

        def vertex(index: tuple[int, int, int]) -> int:
            if index not in local_vertices:
                local_vertices[index] = len(vertices)
                vertices.append(tuple(coordinates[axis][index[axis]] for axis in range(3)))
            return local_vertices[index]

        occupied = {
            (i, j, k)
            for i in range(3)
            for j in range(3)
            for k in range(2)
            if k == 1 or i != 1 or j != 1
        }
        module = str(box["module"])
        mapped_name = f"filmTo_{module}"
        mapped_patches[mapped_name] = module
        for i, j, k in sorted(occupied):
            corners = (
                vertex((i, j, k)), vertex((i + 1, j, k)),
                vertex((i + 1, j + 1, k)), vertex((i, j + 1, k)),
                vertex((i, j, k + 1)), vertex((i + 1, j, k + 1)),
                vertex((i + 1, j + 1, k + 1)), vertex((i, j + 1, k + 1)),
            )
            blocks.append((corners, (counts[0][i], counts[1][j], counts[2][k])))
            faces = (
                ((-1, 0, 0), (corners[0], corners[4], corners[7], corners[3])),
                ((1, 0, 0), (corners[1], corners[2], corners[6], corners[5])),
                ((0, -1, 0), (corners[0], corners[1], corners[5], corners[4])),
                ((0, 1, 0), (corners[3], corners[7], corners[6], corners[2])),
                ((0, 0, -1), (corners[0], corners[3], corners[2], corners[1])),
                ((0, 0, 1), (corners[4], corners[5], corners[6], corners[7])),
            )
            for (di, dj, dk), face in faces:
                neighbor = (i + di, j + dj, k + dk)
                if neighbor in occupied:
                    continue
                if (di < 0 and i == 0) or (di > 0 and i == 2) \
                        or (dj < 0 and j == 0) or (dj > 0 and j == 2) \
                        or (dk > 0 and k == 1):
                    boundary_faces[mapped_name].append(face)
                elif dk < 0 and k == 0:
                    boundary_faces["filmDryBottom"].append(face)
                else:
                    boundary_faces["filmToSolid"].append(face)
        receiver_rows.append({
            "module": module,
            "receiver_index": receiver_index,
            "bounds": [lower, upper],
            "macro_blocks": len(occupied),
            "subdivisions": [list(values) for values in counts],
        })

    boundary_parts = []
    for name, faces in boundary_faces.items():
        face_text = "\n".join(f"            ({' '.join(map(str, face))})" for face in faces)
        if name in mapped_patches:
            settings = f"""type mappedWall;
        sampleMode nearestPatchFace;
        sampleRegion region0;
        samplePatch {mapped_patches[name]};
        offsetMode uniform;
        offset (0 0 0);"""
        else:
            settings = "type wall;"
        boundary_parts.append(
            f"    {name}\n    {{\n        {settings}\n        faces\n        (\n{face_text}\n        );\n    }}"
        )
    dictionary = f"""FoamFile
{{
    version 2.0;
    format ascii;
    class dictionary;
    object blockMeshDict;
}}

scale 1;

vertices
(
{chr(10).join(f"    ({' '.join(_fmt(value) for value in point)})" for point in vertices)}
);

blocks
(
{chr(10).join(f"    hex ({' '.join(map(str, corners))}) ({' '.join(map(str, count))}) simpleGrading (1 1 1)" for corners, count in blocks)}
);

edges ();

boundary
(
{chr(10).join(boundary_parts)}
);

mergePatchPairs ();
"""
    estimated_cells = sum(a * b * c for _, (a, b, c) in blocks)
    return dictionary, {
        "strategy": "rack_conformal_connected_shell",
        "receiver_boxes": receiver_rows,
        "receiver_count": len(receivers),
        "macro_blocks": len(blocks),
        "estimated_cells": estimated_cells,
        "thickness": thickness,
        "target_cell_size": target_cell_size,
        "mapped_patches": mapped_patches,
        "boundary_patches": {
            name: "mappedWall" if name in mapped_patches else "wall"
            for name in boundary_faces
        },
        "coverage_fraction": 1.0,
        "edge_seam_omitted_faces": 0,
        "dry_seam_count": 0,
        "connected_top_to_sides": True,
        "_preview_vertices": vertices,
        "_preview_faces": [
            face
            for name in mapped_patches
            for face in boundary_faces[name]
        ],
    }
