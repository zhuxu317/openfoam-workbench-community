"""Export per-patch boundary triangles as compact JSON for Three.js.

For each named physical group (Floor, Ceiling, Atmosphere_Open, Stack),
gather only the points referenced by that patch's triangles, remap the
indices into a local point array, and emit:

    {
      "patches": [
        {"name": "...", "color": [r, g, b], "vertices": [x0,y0,z0, ...], "indices": [i0,i1,i2, ...]},
        ...
      ],
      "bounds": {"min": [x, y, z], "max": [x, y, z]}
    }

Boundary surfaces are small (a few thousand triangles) so JSON is fine.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np


PATCH_COLORS = {
    "Floor":           [0.78, 0.78, 0.78],
    "Ceiling":         [0.55, 0.65, 0.75],
    "Atmosphere_Open": [0.95, 0.95, 0.45],
    "Stack":           [0.78, 0.32, 0.15],
    "internal":        [0.70, 0.78, 0.86],
}
PATCH_PALETTE = [
    [0.231, 0.510, 0.965],
    [0.925, 0.286, 0.286],
    [0.063, 0.725, 0.506],
    [0.961, 0.620, 0.043],
    [0.545, 0.361, 0.965],
    [0.925, 0.392, 0.659],
    [0.024, 0.714, 0.831],
    [0.518, 0.573, 0.651],
]

MATERIAL_COLORS = [
    (r"(^|[_\s-])cardboard([_\s-]|$)", [0.72, 0.52, 0.27]),
    (r"(^|[_\s-])wood([_\s-]|$)", [0.55, 0.30, 0.12]),
    (r"(^|[_\s-])steel([_\s-]|$)", [0.14, 0.16, 0.18]),
    (r"(^|[_\s-])aluminum([_\s-]|$)", [0.68, 0.71, 0.74]),
    (r"(^|[_\s-])concrete([_\s-]|$)", [0.58, 0.60, 0.62]),
    (r"(^|[_\s-])glass([_\s-]|$)", [0.52, 0.75, 0.84]),
    (r"(^|[_\s-])hdpe([_\s-]|$)", [0.16, 0.42, 0.68]),
    (r"(^|[_\s-])polystyrene([_\s-]|$)", [0.90, 0.84, 0.62]),
    (r"(^|[_\s-])pvc([_\s-]|$)", [0.72, 0.75, 0.78]),
    (r"(^|[_\s-])rubber([_\s-]|$)", [0.12, 0.13, 0.14]),
    (r"corrugated", [0.72, 0.52, 0.27]),
    (r"pallet", [0.55, 0.30, 0.12]),
    (r"rack|sprinkler|pipe", [0.14, 0.16, 0.18]),
    (r"floor|ceiling", [0.58, 0.60, 0.62]),
    (r"atmosphere|inlet|outlet|open", [0.38, 0.67, 0.88]),
]


def patch_color(name: str) -> list[float]:
    for pattern, color in MATERIAL_COLORS:
        if re.search(pattern, name, re.I):
            return color
    if name in PATCH_COLORS:
        return PATCH_COLORS[name]
    value = 2166136261
    for byte in name.encode("utf-8"):
        value = ((value ^ byte) * 16777619) & 0xFFFFFFFF
    return PATCH_PALETTE[value % len(PATCH_PALETTE)]


def _faces_to_triangles(flat: np.ndarray) -> np.ndarray:
    triangles: list[list[int]] = []
    i = 0
    n_values = int(flat.size)
    while i < n_values:
        n = int(flat[i])
        face = flat[i + 1:i + 1 + n].astype(np.int32)
        if n >= 3:
            for j in range(1, n - 1):
                triangles.append([int(face[0]), int(face[j]), int(face[j + 1])])
        i += n + 1
    return np.asarray(triangles, dtype=np.int32)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--case", required=True, type=Path)
    p.add_argument("--mode", choices=["smooth", "mesh"], default="smooth",
                   help="smooth = STL/parametric (clean look); "
                        "mesh = actual polyMesh boundary triangulation (cell-face accurate)")
    args = p.parse_args()

    if args.mode == "mesh":
        # Force the cell-face accurate path — uses foamToVTK boundary .vtp
        return _export_from_vtk(args.case)

    msh = args.case / "mesh.msh"
    if not msh.exists():
        # snappyHexMesh case — prefer reading the original smooth STL we wrote
        # in constant/triSurface/ + generating flat domain-box faces, so the
        # Three.js viewer shows clean 6-faced cubes rather than the stair-
        # stepped cell-face approximation in the polyMesh.
        tri_surf = args.case / "constant" / "triSurface"
        if tri_surf.exists() and any(tri_surf.glob("*.stl")):
            return _export_from_stl(args.case, tri_surf)
        return _export_from_vtk(args.case)

    import meshio

    m = meshio.read(str(msh))
    name_to_id = {n: vals[0] for n, vals in m.field_data.items()}

    tri_block = next((b for b in m.cells if b.type == "triangle"), None)
    tet_block = next((b for b in m.cells if b.type == "tetra"), None)
    if tri_block is None:
        print("no triangle cells in mesh", file=sys.stderr)
        return 2
    tri_phys = None
    for cd_type, vals in zip([c.type for c in m.cells], m.cell_data["gmsh:physical"]):
        if cd_type == "triangle":
            tri_phys = vals
            break

    points = m.points

    patches = []
    names = list(PATCH_COLORS) + sorted(set(name_to_id) - set(PATCH_COLORS))
    for name in names:
        if name not in name_to_id:
            continue
        pid = name_to_id[name]
        mask = tri_phys == pid
        tris = tri_block.data[mask]
        if tris.size == 0:
            continue

        used = np.unique(tris)
        remap = np.full(points.shape[0], -1, dtype=np.int64)
        remap[used] = np.arange(used.shape[0])
        local_pts = points[used].astype(np.float32)
        local_tris = remap[tris].astype(np.int32)

        patches.append({
            "name": name,
            "patch_id": name,
            "body_id": name,
            "color": patch_color(name),
            "vertices": local_pts.flatten().tolist(),
            "indices": local_tris.flatten().tolist(),
        })

    bounds = {
        "min": [float(points[:, i].min()) for i in range(3)],
        "max": [float(points[:, i].max()) for i in range(3)],
    }

    payload = {
        "patches": patches,
        "bounds": bounds,
        "n_nodes": int(points.shape[0]),
        "n_tets": int(tet_block.data.shape[0]) if tet_block is not None else 0,
    }
    json.dump(payload, sys.stdout)
    sys.stdout.write("\n")
    return 0


def _box_faces(bnds: dict, axis: int, side: int) -> tuple[np.ndarray, np.ndarray]:
    """Return (points (4,3), tris (2,3)) for one face of the bounding box."""
    mn, mx = bnds["min"], bnds["max"]
    val = mn[axis] if side == 0 else mx[axis]
    others = [a for a in (0, 1, 2) if a != axis]
    a, b = others
    corners = []
    for u in (mn[a], mx[a]):
        for v in (mn[b], mx[b]):
            pt = [0.0, 0.0, 0.0]
            pt[axis] = val
            pt[a] = u
            pt[b] = v
            corners.append(pt)
    return np.array(corners, dtype=np.float32), np.array([[0, 1, 3], [0, 3, 2]], dtype=np.int32)


def _box_patch(name: str, faces: list[tuple[int, int]], bnds: dict) -> dict | None:
    """Build a patch entry covering one or more domain-box faces.

    `faces` is a list of (axis, side) tuples. e.g. Floor = [(2,0)],
    Atmosphere_Open = [(0,0),(0,1),(1,0),(1,1)] (the four lateral walls).
    """
    all_pts: list[np.ndarray] = []
    all_tris: list[np.ndarray] = []
    offset = 0
    for axis, side in faces:
        pts, tris = _box_faces(bnds, axis, side)
        all_pts.append(pts)
        all_tris.append(tris + offset)
        offset += pts.shape[0]
    if not all_pts:
        return None
    pts = np.vstack(all_pts).astype(np.float32)
    tris = np.vstack(all_tris).astype(np.int32)
    return {
        "name": name,
        "patch_id": name,
        "body_id": name,
        "color": patch_color(name),
        "vertices": pts.flatten().tolist(),
        "indices": tris.flatten().tolist(),
    }


def _export_from_stl(case: Path, tri_surf: Path) -> int:
    """Build patch data from the original STLs (smooth) + bounding-box faces
    for the patches that came from blockMesh and have no STL."""
    import pyvista as pv

    stl_patches: dict[str, dict] = {}
    big_pts: list[np.ndarray] = []
    for stl in sorted(tri_surf.glob("*.stl")):
        name = stl.stem
        poly = pv.read(str(stl))
        pts = np.asarray(poly.points, dtype=np.float32)
        flat = np.asarray(poly.faces)
        if flat.size == 0:
            continue
        tris = _faces_to_triangles(flat)
        if tris.size == 0:
            continue
        big_pts.append(pts.astype(np.float64))
        stl_patches[name] = {
            "name": name,
            "patch_id": name,
            "body_id": name,
            "color": patch_color(name),
            "vertices": pts.flatten().tolist(),
            "indices": tris.flatten().tolist(),
        }

    # Domain bounds — prefer log.blockMesh / log.checkMesh; fall back to STL extent
    bnds = _read_bounds(case)
    if bnds is None and big_pts:
        all_pts = np.vstack(big_pts)
        bnds = {
            "min": [float(all_pts[:, i].min()) for i in range(3)],
            "max": [float(all_pts[:, i].max()) for i in range(3)],
        }
    if bnds is None:
        bnds = {"min": [0.0, 0.0, 0.0], "max": [1.0, 1.0, 1.0]}

    # Generate flat box-face patches for the outer boundary (only the names
    # the rack-storage workflow expects — additional patches stay STL-derived).
    OUTER = {
        "Floor":           [(2, 0)],
        "Ceiling":         [(2, 1)],
        "Atmosphere_Open": [(0, 0), (0, 1), (1, 0), (1, 1)],
    }
    patches: list[dict] = list(stl_patches.values())
    for name, faces in OUTER.items():
        if name in stl_patches:
            continue            # STL already covers it; trust the user
        p = _box_patch(name, faces, bnds)
        if p:
            patches.append(p)

    n_nodes = sum(len(p["vertices"]) // 3 for p in patches)
    json.dump({
        "patches": patches,
        "bounds": bnds,
        "n_nodes": n_nodes,
        "n_tets": 0,
        "source": "STL+bounds",
    }, sys.stdout)
    sys.stdout.write("\n")
    return 0


def _read_bounds(case: Path) -> dict | None:
    """Parse the domain bounding box from one of the OpenFOAM logs."""
    import re as _re
    for log_name in ("log.checkMesh", "log.blockMesh", "log.snappyHexMesh"):
        log = case / log_name
        if not log.exists():
            continue
        text = log.read_text(errors="replace")
        m = _re.search(
            r"(?:overall domain )?bounding box\s+"
            r"\(([-+0-9.eE\s]+)\)\s*\(([-+0-9.eE\s]+)\)",
            text,
            flags=_re.IGNORECASE,
        )
        if m:
            mn = [float(x) for x in m.group(1).split()]
            mx = [float(x) for x in m.group(2).split()]
            if len(mn) == 3 and len(mx) == 3:
                return {"min": mn, "max": mx}
    return None


def _export_from_vtk(case: Path) -> int:
    """Snappy fallback — read VTK/<case>_0/boundary/<patch>.vtp."""
    # A multi-region export can contain only VTK/<region>/<snapshot>.
    # Never infer a default region, including one named e.g. fluid_2.
    vtk_root = case / "VTK"
    snapshots = []
    if vtk_root.is_dir():
        for directory in vtk_root.iterdir():
            _, separator, suffix = directory.name.rpartition("_")
            if separator and suffix.isdecimal() and (directory / "boundary").is_dir():
                snapshots.append((int(suffix), directory))
    if not snapshots:
        print(f"No global boundary preview under {vtk_root}", file=sys.stderr)
        return 3  # No geometry source. Other exporter failures remain errors.

    import pyvista as pv

    _, snap = min(snapshots)
    bnd = snap / "boundary"
    patches: list[dict] = []
    all_pts: list[np.ndarray] = []
    for vtp in sorted(bnd.glob("*.vtp")):
        name = vtp.stem
        poly = pv.read(str(vtp))
        pts = np.asarray(poly.points, dtype=np.float64)
        # PolyData faces are a flat array: [n0, i00, i01, ..., n1, i10, ...].
        # foamToVTK writes triangles, so n_k = 3.
        flat = np.asarray(poly.faces)
        if flat.size == 0:
            continue
        tris = _faces_to_triangles(flat)
        if tris.size == 0:
            continue
        all_pts.append(pts)
        color = patch_color(name)
        patches.append({
            "name": name,
            "patch_id": name,
            "body_id": name,
            "color": color,
            "vertices": pts.astype(np.float32).flatten().tolist(),
            "indices": tris.flatten().tolist(),
        })

    if not patches:
        print(f"no patch vtp files in {bnd}", file=sys.stderr)
        return 2

    all_points = np.vstack(all_pts)
    bounds = {
        "min": [float(all_points[:, i].min()) for i in range(3)],
        "max": [float(all_points[:, i].max()) for i in range(3)],
    }
    internal_patch = _internal_surface_patch(snap, bounds, patches)
    if internal_patch:
        patches.insert(0, internal_patch)
    json.dump({
        "patches": patches,
        "bounds": bounds,
        "n_nodes": int(all_points.shape[0]),
        "n_tets": 0,                       # cell count not known here
        "source": "polyMesh+VTK",
    }, sys.stdout)
    sys.stdout.write("\n")
    return 0


def _internal_surface_patch(snapshot: Path, bounds: dict, boundary_patches: list[dict]) -> dict | None:
    names = {p["name"] for p in boundary_patches}
    dims = [abs(bounds["max"][i] - bounds["min"][i]) for i in range(3)]
    positive = [d for d in dims if d > 1e-12]
    is_planar = (
        "frontAndBack" in names
        or "empty" in names
        or (len(positive) == 3 and min(positive) / max(positive) <= 0.12)
    )
    if not is_planar:
        return None
    internal = snapshot / "internal.vtu"
    if not internal.exists():
        return None
    import pyvista as pv

    mesh = pv.read(str(internal))
    if mesh.n_cells > 100_000:
        return None
    # Extract the boundary envelope of the internal volume only.  Do not call
    # separate_cells() here: it duplicates every cell before surface extraction,
    # which preserves internal cell faces and makes the Three.js geometry look
    # like a mosaic.  extract_surface() on the dataset removes shared internal
    # faces and returns the clean outer shell.
    surface = mesh.extract_surface()
    if not surface.n_points:
        return None
    flat = np.asarray(surface.faces)
    tris = _faces_to_triangles(flat)
    if tris.size == 0:
        return None
    pts = np.asarray(surface.points, dtype=np.float32)
    return {
        "name": "internal",
        "patch_id": "internal",
        "body_id": "internal",
        "color": PATCH_COLORS["internal"],
        "vertices": pts.flatten().tolist(),
        "indices": tris.flatten().tolist(),
    }


if __name__ == "__main__":
    raise SystemExit(main())
