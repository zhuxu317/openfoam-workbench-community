"""Read supported OpenSCAD CSG primitives for fast geometry previews."""
from __future__ import annotations

import json
import re

_CSG_MATRIX_RE = re.compile(r"multmatrix\((\[\[.*\]\])\)\s*\{")
_CSG_CUBE_RE = re.compile(r"cube\(size\s*=\s*\[([^]]+)\],\s*center\s*=\s*(true|false)\)")
_CSG_SPHERE_RE = re.compile(r"sphere\([^;]*?r\s*=\s*([-+0-9.eE]+)[^;]*\)")
_CSG_CYLINDER_RE = re.compile(
    r"cylinder\([^;]*?h\s*=\s*([-+0-9.eE]+).*?r1\s*=\s*([-+0-9.eE]+).*?r2\s*=\s*([-+0-9.eE]+).*?center\s*=\s*(true|false)"
)


def _matrix_multiply(left: list[list[float]], right: list[list[float]]) -> list[list[float]]:
    return [[
        sum(left[row][k] * right[k][column] for k in range(4))
        for column in range(4)
    ] for row in range(4)]


def _transform_point(matrix: list[list[float]], point: list[float]) -> list[float]:
    vector = [*point, 1.0]
    return [sum(matrix[row][k] * vector[k] for k in range(4)) for row in range(3)]


def _primitive_bounds(primitive: dict) -> tuple[list[float], list[float]]:
    matrix = [primitive["matrix"][index:index + 4] for index in range(0, 16, 4)]
    if primitive["kind"] == "cube":
        size = primitive["size"]
        axes = [
            [-size[i] / 2, size[i] / 2] if primitive.get("center") else [0.0, size[i]]
            for i in range(3)
        ]
    elif primitive["kind"] == "sphere":
        radius = primitive["radius"]
        axes = [[-radius, radius], [-radius, radius], [-radius, radius]]
    else:
        radius = max(primitive["radius_top"], primitive["radius_bottom"])
        height = primitive["height"]
        z_axis = [-height / 2, height / 2] if primitive.get("center") else [0.0, height]
        axes = [[-radius, radius], [-radius, radius], z_axis]
    points = [
        _transform_point(matrix, [x, y, z])
        for x in axes[0] for y in axes[1] for z in axes[2]
    ]
    return (
        [min(point[axis] for point in points) for axis in range(3)],
        [max(point[axis] for point in points) for axis in range(3)],
    )


def parse_csg_primitives(csg: str) -> tuple[list[dict], list[float], list[float]]:
    identity = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0],
                [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]]
    stack = [identity]
    primitives: list[dict] = []
    for line in csg.splitlines():
        stripped = line.strip()
        matrix_match = _CSG_MATRIX_RE.search(stripped)
        if matrix_match:
            local = json.loads(matrix_match.group(1))
            stack.append(_matrix_multiply(stack[-1], local))
        elif stripped.endswith("{"):
            stack.append(stack[-1])

        cube = _CSG_CUBE_RE.search(stripped)
        sphere = _CSG_SPHERE_RE.search(stripped)
        cylinder = _CSG_CYLINDER_RE.search(stripped)
        flat_matrix = [value for row in stack[-1] for value in row]
        if cube:
            primitives.append({
                "kind": "cube", "matrix": flat_matrix,
                "size": [float(value.strip()) for value in cube.group(1).split(",")],
                "center": cube.group(2) == "true",
            })
        elif cylinder:
            primitives.append({
                "kind": "cylinder", "matrix": flat_matrix,
                "height": float(cylinder.group(1)),
                "radius_bottom": float(cylinder.group(2)),
                "radius_top": float(cylinder.group(3)),
                "center": cylinder.group(4) == "true",
            })
        elif sphere:
            primitives.append({
                "kind": "sphere", "matrix": flat_matrix,
                "radius": float(sphere.group(1)), "center": True,
            })

        for _ in range(stripped.count("}")):
            if len(stack) > 1:
                stack.pop()

    if not primitives:
        raise ValueError("OpenSCAD CSG contained no supported primitives")
    bounds = [_primitive_bounds(primitive) for primitive in primitives]
    lo = [min(item[0][axis] for item in bounds) for axis in range(3)]
    hi = [max(item[1][axis] for item in bounds) for axis in range(3)]
    return primitives, lo, hi
