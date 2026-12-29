"""Read boundary surface metadata or render patch-coloured PNGs for labeling.

Reads either `mesh.msh` or a snappyHexMesh case's original triSurface files,
colours each boundary patch distinctly, and writes one or more PNG views to
`<case>/preview/`. Prints a JSON summary on stdout for the FastAPI caller.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

import meshio
import numpy as np


PATCH_COLORS = {
    "Floor":           (0.78, 0.78, 0.78),  # light gray
    "Ceiling":         (0.55, 0.65, 0.75),  # cool blue-gray
    "Atmosphere_Open": (0.95, 0.95, 0.45),  # yellow
    "Stack":           (0.78, 0.32, 0.15),  # rack-brown
}
PATCH_PALETTE = [
    (0.231, 0.510, 0.965), (0.925, 0.286, 0.286),
    (0.063, 0.725, 0.506), (0.961, 0.620, 0.043),
    (0.545, 0.361, 0.965), (0.925, 0.392, 0.659),
    (0.024, 0.714, 0.831), (0.518, 0.573, 0.651),
]

MATERIAL_COLORS = [
    (r"(^|[_\s-])cardboard([_\s-]|$)", (0.72, 0.52, 0.27)),
    (r"(^|[_\s-])wood([_\s-]|$)", (0.55, 0.30, 0.12)),
    (r"(^|[_\s-])steel([_\s-]|$)", (0.14, 0.16, 0.18)),
    (r"(^|[_\s-])aluminum([_\s-]|$)", (0.68, 0.71, 0.74)),
    (r"(^|[_\s-])concrete([_\s-]|$)", (0.58, 0.60, 0.62)),
    (r"(^|[_\s-])glass([_\s-]|$)", (0.52, 0.75, 0.84)),
    (r"(^|[_\s-])hdpe([_\s-]|$)", (0.16, 0.42, 0.68)),
    (r"(^|[_\s-])polystyrene([_\s-]|$)", (0.90, 0.84, 0.62)),
    (r"(^|[_\s-])pvc([_\s-]|$)", (0.72, 0.75, 0.78)),
    (r"(^|[_\s-])rubber([_\s-]|$)", (0.12, 0.13, 0.14)),
    (r"corrugated", (0.72, 0.52, 0.27)),
    (r"pallet", (0.55, 0.30, 0.12)),
    (r"rack|sprinkler|pipe", (0.14, 0.16, 0.18)),
    (r"floor|ceiling", (0.58, 0.60, 0.62)),
    (r"atmosphere|inlet|outlet|open", (0.38, 0.67, 0.88)),
]


def patch_color(name: str) -> tuple[float, float, float]:
    for pattern, color in MATERIAL_COLORS:
        if re.search(pattern, name, re.I):
            return color
    if name in PATCH_COLORS:
        return PATCH_COLORS[name]
    value = 2166136261
    for char in name:
        value ^= ord(char)
        value = (value * 16777619) & 0xFFFFFFFF
    return PATCH_PALETTE[value % len(PATCH_PALETTE)]


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--case", required=True, type=Path)
    p.add_argument("--out-dir", type=Path, default=None,
                   help="output dir for PNGs (default: <case>/preview/)")
    p.add_argument("--views", default="three_quarter,top,side",
                   help="comma-separated view names")
    p.add_argument("--catalog-only", action="store_true", help="read surface metadata without rendering or writing")
    p.add_argument("--prefer-polymesh", action="store_true", help="prefer the formal mesh over an older mesh.msh")
    args = p.parse_args()

    os.environ.setdefault("PYVISTA_OFF_SCREEN", "true")
    import pyvista as pv
    pv.OFF_SCREEN = True

    case = args.case
    msh = case / "mesh.msh"
    has_poly_mesh = (case / "constant" / "polyMesh" / "points").exists()
    if not msh.exists() and not has_poly_mesh:
        print(f"no mesh found in {case}", file=sys.stderr)
        return 2
    out_dir = args.out_dir or (case / "preview")
    if not args.catalog_only:
        out_dir.mkdir(parents=True, exist_ok=True)

    points, surfaces, fluid_meta = (
        _load_patches(msh) if msh.exists() and not (args.prefer_polymesh and has_poly_mesh)
        else _load_snappy_patches(case, pv)
    )
    bounds = _points_bounds(points)
    centre = ((bounds[0] + bounds[1]) / 2,
              (bounds[2] + bounds[3]) / 2,
              (bounds[4] + bounds[5]) / 2)
    span = max(bounds[1] - bounds[0], bounds[3] - bounds[2], bounds[5] - bounds[4])

    rendered = []
    for view in ([] if args.catalog_only else [v.strip() for v in args.views.split(",") if v.strip()]):
        png = out_dir / f"preview_{view}.png"
        _render_view(pv, view, points, surfaces, centre, span, png)
        rendered.append({
            "view": view,
            "path": str(png),
            "static_url": f"/results/static/{case.name}/preview/{png.name}",
        })

    summary = {
        "case_path": str(case),
        "case_name": case.name,
        "views": rendered,
        "patches": [
            {
                "name": name,
                "color": list(patch_color(name)),
                "n_triangles": int(tris.shape[0]),
            }
            for name, tris in surfaces.items()
        ],
        "domain_bounds": list(bounds),
        "fluid_volume_tets": int(fluid_meta.get("n_tets", 0)),
    }
    json.dump(summary, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


def _load_patches(msh: Path) -> tuple[np.ndarray, dict[str, np.ndarray], dict]:
    m = meshio.read(str(msh))
    name_to_id = {n: vals[0] for n, vals in m.field_data.items()}

    triangles = m.cells_dict.get("triangle")
    tetrahedra = m.cells_dict.get("tetra")
    if triangles is None:
        raise SystemExit("no triangle (boundary) cells in mesh")
    tri_phys = m.cell_data_dict.get("gmsh:physical", {}).get("triangle")
    if tri_phys is None:
        raise SystemExit("no named physical boundary groups in mesh")

    surfaces: dict[str, np.ndarray] = {}
    for patch_name, (_, dimension) in m.field_data.items():
        if dimension != 2:
            continue
        pid = name_to_id[patch_name]
        mask = tri_phys == pid
        surfaces[patch_name] = triangles[mask]

    fluid_meta = {
        "n_tets": int(tetrahedra.shape[0]) if tetrahedra is not None else 0,
    }
    return m.points, surfaces, fluid_meta


def _load_snappy_patches(case: Path, pv) -> tuple[np.ndarray, dict[str, np.ndarray], dict]:
    boundary = case / "constant" / "polyMesh" / "boundary"
    lines = boundary.read_text().splitlines()
    names = [
        line.strip() for index, line in enumerate(lines[:-1])
        if lines[index + 1].strip() == "{" and line.strip() not in {"FoamFile", "("}
    ]
    tri_surface = case / "constant" / "triSurface"
    point_blocks: list[np.ndarray] = []
    surfaces: dict[str, np.ndarray] = {}
    offset = 0
    for name in names:
        stl = tri_surface / f"{name}.stl"
        if not stl.exists():
            continue
        poly = pv.read(str(stl))
        points = np.asarray(poly.points, dtype=np.float64)
        faces = np.asarray(poly.faces, dtype=np.int64).reshape(-1, 4)[:, 1:]
        point_blocks.append(points)
        surfaces[name] = faces + offset
        offset += points.shape[0]

    bounds = _snappy_bounds(case)
    if bounds:
        outer_points, outer = _outer_box_patches(bounds, offset)
        point_blocks.append(outer_points)
        for name, faces in outer.items():
            if name in names and name not in surfaces:
                surfaces[name] = faces

    if not point_blocks or not surfaces:
        raise RuntimeError(f"no renderable snappy patches in {case}")
    points = np.vstack(point_blocks)
    return points, surfaces, {"n_tets": 0}


def _snappy_bounds(case: Path) -> tuple[float, ...] | None:
    import re
    for log_name in ("log.checkMesh", "log.blockMesh"):
        path = case / log_name
        if not path.exists():
            continue
        match = re.search(r"Overall domain bounding box\s*\(([^)]+)\)\s*\(([^)]+)\)", path.read_text(), re.I)
        if match:
            lo = [float(value) for value in match.group(1).split()]
            hi = [float(value) for value in match.group(2).split()]
            return (lo[0], hi[0], lo[1], hi[1], lo[2], hi[2])
    return None


def _outer_box_patches(bounds: tuple[float, ...], offset: int) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    xmin, xmax, ymin, ymax, zmin, zmax = bounds
    points = np.asarray([
        [xmin, ymin, zmin], [xmax, ymin, zmin], [xmax, ymax, zmin], [xmin, ymax, zmin],
        [xmin, ymin, zmax], [xmax, ymin, zmax], [xmax, ymax, zmax], [xmin, ymax, zmax],
    ], dtype=np.float64)
    return points, {
        "Floor": np.asarray([[0, 2, 1], [0, 3, 2]], dtype=np.int64) + offset,
        "Ceiling": np.asarray([[4, 5, 6], [4, 6, 7]], dtype=np.int64) + offset,
        "Atmosphere_Open": np.asarray([
            [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5],
            [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7],
        ], dtype=np.int64) + offset,
    }


def _points_bounds(points: np.ndarray) -> tuple[float, ...]:
    return (
        float(points[:, 0].min()), float(points[:, 0].max()),
        float(points[:, 1].min()), float(points[:, 1].max()),
        float(points[:, 2].min()), float(points[:, 2].max()),
    )


def _render_view(
    pv,
    view: str,
    points: np.ndarray,
    surfaces: dict[str, np.ndarray],
    centre: tuple[float, float, float],
    span: float,
    png: Path,
) -> None:
    plotter = pv.Plotter(off_screen=True, window_size=(1280, 900))
    plotter.set_background("white")

    for name, tris in surfaces.items():
        if tris.shape[0] == 0:
            continue
        pd = _polydata(pv, points, tris)
        col = patch_color(name)
        opacity = 0.45 if name in {"Ceiling", "Atmosphere_Open"} else 0.95
        plotter.add_mesh(
            pd, color=col, opacity=opacity,
            show_edges=name == "Stack", edge_color="#1f1208", line_width=0.4,
            label=name,
        )

    plotter.add_text(
        " | ".join(surfaces.keys()),
        position="upper_left", font_size=8, color="black",
    )
    plotter.add_axes(line_width=2, color="black")

    cx, cy, cz = centre
    if view == "top":
        cam = (cx, cy, cz + 2.5 * span)
        up = (0.0, 1.0, 0.0)
    elif view == "side":
        cam = (cx + 2.5 * span, cy, cz)
        up = (0.0, 0.0, 1.0)
    else:  # three_quarter (default)
        cam = (cx + 1.5 * span, cy + 1.4 * span, cz + 1.1 * span)
        up = (0.0, 0.0, 1.0)
    plotter.camera_position = [cam, centre, up]
    plotter.screenshot(str(png))
    plotter.close()


def _polydata(pv, points: np.ndarray, tris: np.ndarray):
    faces = np.hstack([
        np.full((tris.shape[0], 1), 3, dtype=np.int64), tris,
    ]).flatten()
    return pv.PolyData(points.astype(np.float64), faces)


if __name__ == "__main__":
    raise SystemExit(main())
