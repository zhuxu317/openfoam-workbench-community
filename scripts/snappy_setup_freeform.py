"""snappyHexMesh setup for LLM-generated freeform STLs.

Sibling to ``snappy_setup.py`` (the gmsh-meshed rack path). Each
top-level module from the LLM's SCAD becomes its own STL → its own
refinementSurface → its own patch with a name encoding role + material:

    Solid_Steel_RackFrame   → patch "Solid_Steel_RackFrame"  (type wall)
    Fuel_Cardboard_BoxA     → patch "Fuel_Cardboard_BoxA"    (type wall)

Pipeline this script writes:
  1. Reads N STLs (one per module, or one fallback "Freeform.stl")
  2. Computes the UNION bounding box across all STLs
  3. Pads it to form the atmosphere/open-air domain
  4. Copies each STL into ``constant/triSurface/<name>.stl``
  5. Writes ``system/blockMeshDict`` for the padded background hex mesh
     (Floor / Ceiling / Atmosphere_Open patches — unchanged)
  6. Writes ``system/snappyHexMeshDict`` with N geometry entries + N
     refinementSurfaces

The OpenFOAM stages (blockMesh, snappyHexMesh, checkMesh) are run by
the companion ``snappy_run.py``.
"""

from __future__ import annotations

import argparse
import json
import shutil
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from openfoam_dict import format_openfoam_dictionary


def semantic_surface_levels(name: str, strategy: str,
                            fallback: tuple[int, int]) -> list[int]:
    normalized = name.lower()
    broad_surface = any(token in normalized for token in (
        "ceiling", "roof", "floor", "atmosphere", "domain", "concrete",
        "enclosure",
    ))
    steel_structure = any(token in normalized for token in (
        "steel", "rack", "frame", "beam", "post",
    ))
    detailed_fuel_surface = any(token in normalized for token in (
        "wood", "pallet",
    ))
    fuel_surface = any(token in normalized for token in (
        "fuel", "cardboard", "carton", "box",
    ))
    if strategy == "draft":
        return [2, 2]
    if strategy == "fine":
        if broad_surface:
            return [3, 4]
        if detailed_fuel_surface or fuel_surface:
            return [3, 5]
        if steel_structure:
            return [3, 4]
        return [3, 4]
    if strategy == "balanced":
        if broad_surface:
            return [2, 2]
        if detailed_fuel_surface:
            return [2, 3]
        if fuel_surface or steel_structure:
            return [2, 3]
        return [2, 3]
    return [fallback[0], fallback[1]]


# ---------------------------------------------------------------------------
# STL parsing — handles ASCII + binary so the visioncfd env doesn't need
# meshio. The first STL parsed gives bounds; we union all STLs' bounds.
# ---------------------------------------------------------------------------

def stl_bounds(stl_path: Path) -> tuple[np.ndarray, np.ndarray, int]:
    """Return (min_xyz, max_xyz, n_triangles) for an STL on disk."""
    data = stl_path.read_bytes()

    head = data[:512].lower()
    is_ascii = head.startswith(b"solid") and b"facet" in head

    pts = []
    if is_ascii:
        text = data.decode("ascii", errors="ignore")
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("vertex"):
                _, x, y, z = line.split()
                pts.append((float(x), float(y), float(z)))
        if not pts:
            raise ValueError(f"{stl_path.name}: declared ASCII but no `vertex` lines")
        arr = np.array(pts, dtype=np.float64)
        n_tri = len(pts) // 3
    else:
        if len(data) < 84:
            raise ValueError(f"{stl_path.name}: too short for binary STL")
        (n_tri,) = struct.unpack_from("<I", data, 80)
        if 84 + 50 * n_tri != len(data):
            raise ValueError(
                f"{stl_path.name}: size mismatch — header says {n_tri} triangles "
                f"({84 + 50 * n_tri} bytes) but file is {len(data)} bytes")
        dt = np.dtype([
            ("normal", "<f4", 3),
            ("v1", "<f4", 3),
            ("v2", "<f4", 3),
            ("v3", "<f4", 3),
            ("attr", "<u2"),
        ])
        records = np.frombuffer(data, dtype=dt, count=n_tri, offset=84)
        arr = np.concatenate([records["v1"], records["v2"], records["v3"]], axis=0).astype(np.float64)

    return arr.min(axis=0), arr.max(axis=0), n_tri


# ---------------------------------------------------------------------------
# Dictionary templates
# ---------------------------------------------------------------------------

BLOCK_MESH_DICT = """\
FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      blockMeshDict;
}}

convertToMeters 1;

vertices
(
    ({xmin:.4f} {ymin:.4f} {zmin:.4f})
    ({xmax:.4f} {ymin:.4f} {zmin:.4f})
    ({xmax:.4f} {ymax:.4f} {zmin:.4f})
    ({xmin:.4f} {ymax:.4f} {zmin:.4f})
    ({xmin:.4f} {ymin:.4f} {zmax:.4f})
    ({xmax:.4f} {ymin:.4f} {zmax:.4f})
    ({xmax:.4f} {ymax:.4f} {zmax:.4f})
    ({xmin:.4f} {ymax:.4f} {zmax:.4f})
);

blocks
(
    hex (0 1 2 3 4 5 6 7) ({nx} {ny} {nz}) simpleGrading (1 1 1)
);

edges ();

boundary
(
    Floor
    {{
        type wall;
        faces ((0 3 2 1));
    }}
    Ceiling
    {{
        type wall;
        faces ((4 5 6 7));
    }}
    Atmosphere_Open
    {{
        type patch;
        faces
        (
            (0 1 5 4)
            (1 2 6 5)
            (2 3 7 6)
            (3 0 4 7)
        );
    }}
);

mergePatchPairs ();
"""


SNAPPY_HEADER = """\
FoamFile
{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      snappyHexMeshDict;
}

castellatedMesh true;
snap            {surface_snap};
addLayers       false;

"""

SNAPPY_GEOMETRY_ENTRY = """\
    {name}
    {{
        type triSurfaceMesh;
        file "{name}.stl";
    }}
"""

SNAPPY_BOX_ENTRY = """\
    {name}
    {{
        type searchableBox;
        min ({xmin} {ymin} {zmin});
        max ({xmax} {ymax} {zmax});
    }}
"""

SNAPPY_REFINEMENT_ENTRY = """\
        {name}
        {{
            level ({surf_lo} {surf_hi});
            patchInfo {{ type wall; }}
        }}
"""

SNAPPY_REGION_ENTRY = """\
        {name}
        {{
            mode inside;
            levels ((1E15 {level}));
        }}
"""

SNAPPY_FEATURE_ENTRY = """\
        {{
            file "{name}.eMesh";
            level {level};
        }}
"""

SURFACE_FEATURE_HEADER = """\
FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      surfaceFeatureExtractDict;
}}

"""

SURFACE_FEATURE_ENTRY = """\
{name}.stl
{{
    extractionMethod extractFromSurface;
    extractFromSurfaceCoeffs
    {{
        includedAngle 150;
    }}
    writeObj false;
}}

"""

SNAPPY_BODY = """\
castellatedMeshControls
{{
    maxLocalCells       2000000;
    maxGlobalCells      8000000;
    minRefinementCells  {min_refinement_cells};
    maxLoadUnbalance    0.10;
    nCellsBetweenLevels {n_cells_between_levels};

    features
    (
{feature_entries}    );

    refinementSurfaces
    {{
{refinement_entries}    }}

    resolveFeatureAngle 30;
    planarAngle         30;

    refinementRegions
    {{
{refinement_regions}    }}

    locationInMesh ({loc_x:.4f} {loc_y:.4f} {loc_z:.4f});
    allowFreeStandingZoneFaces true;
}}

snapControls
{{
    nSmoothPatch       5;
    tolerance          2.0;
    nSolveIter         30;
    nRelaxIter         5;
    nFeatureSnapIter   10;
    implicitFeatureSnap false;
    explicitFeatureSnap true;
    multiRegionFeatureSnap true;
}}

addLayersControls
{{
    relativeSizes true;
    layers {{}}
    expansionRatio 1.2;
    finalLayerThickness 0.4;
    minThickness 0.1;
    nGrow 0;
    featureAngle 80;
    nRelaxIter 5;
    nSmoothSurfaceNormals 1;
    nSmoothNormals 3;
    nSmoothThickness 10;
    maxFaceThicknessRatio 0.5;
    maxThicknessToMedialRatio 0.3;
    minMedianAxisAngle 90;
    nBufferCellsNoExtrude 0;
    nLayerIter 50;
}}

meshQualityControls
{{
    maxNonOrtho               65;
    maxBoundarySkewness       4;
    maxInternalSkewness       4;
    maxConcave                80;
    minVol                    1e-13;
    minTetQuality             1e-15;
    minArea                   -1;
    minTwist                  0.02;
    minDeterminant            0.001;
    minFaceWeight             0.05;
    minVolRatio               0.01;
    minTriangleTwist          -1;
    nSmoothScale              4;
    errorReduction            0.75;
}}

mergeTolerance 1e-6;
"""


def _write_snappy_dict(case: Path, surface_names: list[str],
                       loc: tuple[float, float, float],
                       surf_lo: int, surf_hi: int,
                       surface_levels: dict[str, list[int]],
                       refinement_boxes: list[dict],
                       min_refinement_cells: int,
                       n_cells_between_levels: int,
                       surface_snap: bool, partitions: dict | None = None) -> None:
    partitions = partitions or {}
    geom_block = "geometry\n{\n"
    for name in surface_names:
        if name in partitions:
            named = " ".join(f"{r['name']} {{ name {r['name']}; }}" for r in partitions[name]["regions"])
            geom_block += f'    {name} {{ type triSurfaceMesh; file "{name}.stl"; regions {{ {named} }} }}\n'
        else:
            geom_block += SNAPPY_GEOMETRY_ENTRY.format(name=name)
    for box in refinement_boxes:
        lo = box["min_corner"]
        hi = box["max_corner"]
        geom_block += SNAPPY_BOX_ENTRY.format(
            name=box["name"],
            xmin=lo[0], ymin=lo[1], zmin=lo[2],
            xmax=hi[0], ymax=hi[1], zmax=hi[2],
        )
    geom_block += "};\n\n"

    refinement = ""
    for name in surface_names:
        levels = surface_levels.get(name, [surf_lo, surf_hi])
        if name in partitions:
            entries = []
            for region in partitions[name]["regions"]:
                mesh_type = "patch" if region["role"] in {"inlet", "outlet"} else "symmetryPlane" if region["role"] == "symmetry" else "wall"
                entries.append(f"{region['name']} {{ level ({levels[0]} {levels[1]}); patchInfo {{ type {mesh_type}; }} }}")
            refinement += f"{name} {{ level ({levels[0]} {levels[1]}); regions {{ {' '.join(entries)} }} }}\n"
        else:
            refinement += SNAPPY_REFINEMENT_ENTRY.format(name=name, surf_lo=levels[0], surf_hi=levels[1])
    regions = "".join(
        SNAPPY_REGION_ENTRY.format(name=box["name"], level=box["level"])
        for box in refinement_boxes
    )
    feature_entries = "".join(
        SNAPPY_FEATURE_ENTRY.format(
            name=name,
            level=surface_levels.get(name, [surf_lo, surf_hi])[1],
        )
        for name in surface_names
    )
    body = SNAPPY_BODY.format(
        refinement_entries=refinement,
        refinement_regions=regions,
        feature_entries=feature_entries,
        min_refinement_cells=min_refinement_cells,
        n_cells_between_levels=n_cells_between_levels,
        loc_x=loc[0], loc_y=loc[1], loc_z=loc[2],
    )
    header = SNAPPY_HEADER.replace(
        "{surface_snap}", "true" if surface_snap else "false"
    )
    (case / "system" / "snappyHexMeshDict").write_text(
        format_openfoam_dictionary(header + geom_block + body)
    )
    feature_dictionary = SURFACE_FEATURE_HEADER.format() + "".join(
        SURFACE_FEATURE_ENTRY.format(name=name) for name in surface_names
    )
    (case / "system" / "surfaceFeatureExtractDict").write_text(
        format_openfoam_dictionary(feature_dictionary)
    )


def _location_in_atmosphere(stl_min: np.ndarray,
                            dom_min: np.ndarray) -> tuple[float, float, float]:
    """A seed point inside the air domain, outside any freeform surface.

    snappy's castellated phase keeps cells whose centre this point can
    reach — i.e. the air pocket. Picking the lower padding corner with
    irrational offsets guarantees we land OUTSIDE every freeform STL
    and OFF the regular block-mesh grid lines."""
    x = dom_min[0] + 0.137 * (stl_min[0] - dom_min[0] + 1e-3)
    y = dom_min[1] + 0.097 * (stl_min[1] - dom_min[1] + 1e-3)
    z = dom_min[2] + 0.273 * (stl_min[2] - dom_min[2] + 1e-3)
    return float(x), float(y), float(z)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--stl", action="append", required=True,
                   help="STL to include — pass as `name=path` for a multi-patch "
                        "setup, or just `path` to use the file's stem as patch name. "
                        "Repeat the flag once per module.")
    p.add_argument("--dst", required=True, type=Path,
                   help="destination case dir to create")
    p.add_argument("--pad-xy", type=float, default=1.5)
    p.add_argument("--pad-z-bottom", type=float, default=0.5)
    p.add_argument("--pad-z-top", type=float, default=2.0)
    p.add_argument("--cell-size", type=float, default=0.20)
    p.add_argument("--surf-lo", type=int, default=2)
    p.add_argument("--surf-hi", type=int, default=3)
    p.add_argument("--mesh-strategy",
                   choices=("custom", "draft", "balanced", "fine"),
                   default="balanced")
    p.add_argument("--surface-levels-json", default="{}")
    p.add_argument("--partition-regions-json", default="{}")
    p.add_argument("--refinement-boxes-json", default="[]")
    p.add_argument("--min-refinement-cells", type=int, default=1000)
    p.add_argument("--n-cells-between-levels", type=int, default=2)
    p.add_argument("--surface-snap", choices=("on", "off"), default="on")
    p.add_argument(
        "--location-in-mesh",
        type=float,
        nargs=3,
        metavar=("X", "Y", "Z"),
        help="explicit fluid-region seed point; required for enclosed rooms when the exterior must be discarded",
    )
    args = p.parse_args()

    try:
        surface_levels = json.loads(args.surface_levels_json)
        refinement_boxes = json.loads(args.refinement_boxes_json)
    except json.JSONDecodeError as exc:
        print(f"!! invalid refinement JSON: {exc}")
        return 2
    if not isinstance(surface_levels, dict) or not isinstance(refinement_boxes, list):
        print("!! surface levels must be an object and refinement boxes must be a list")
        return 2
    if args.min_refinement_cells < 0:
        print("!! min refinement cells must be non-negative")
        return 2
    if args.surf_lo < 2 or args.surf_hi < 2:
        print("!! surface refinement levels must be at least 2")
        return 2
    if not 1 <= args.n_cells_between_levels <= 10:
        print("!! nCellsBetweenLevels must be between 1 and 10")
        return 2
    for name, levels in surface_levels.items():
        if not isinstance(levels, list) or len(levels) != 2 or not all(isinstance(v, int) and 2 <= v <= 6 for v in levels):
            print(f"!! invalid surface levels for {name!r}: {levels!r}")
            return 2
        if levels[0] > levels[1]:
            print(f"!! surface min level exceeds max for {name!r}")
            return 2
    for box in refinement_boxes:
        if not isinstance(box, dict) or not str(box.get("name", "")).replace("_", "").isalnum():
            print(f"!! invalid refinement box: {box!r}")
            return 2
        lo, hi = box.get("min_corner"), box.get("max_corner")
        if not isinstance(lo, list) or not isinstance(hi, list) or len(lo) != 3 or len(hi) != 3:
            print(f"!! refinement box {box['name']!r} needs three min/max coordinates")
            return 2
        if any(float(lo[i]) >= float(hi[i]) for i in range(3)):
            print(f"!! refinement box {box['name']!r} has min >= max")
            return 2

    surfaces: list[tuple[str, Path]] = []
    for raw in args.stl:
        if "=" in raw:
            name, path = raw.split("=", 1)
        else:
            path = raw
            name = Path(path).stem
        p_path = Path(path)
        if not p_path.exists():
            print(f"!! STL missing: {p_path}")
            return 2
        if not name.replace("_", "").isalnum():
            print(f"!! invalid patch name {name!r} — must be alnum + underscore")
            return 2
        surfaces.append((name, p_path))

    # Union bounding box across all STLs
    all_min = np.array([np.inf, np.inf, np.inf])
    all_max = np.array([-np.inf, -np.inf, -np.inf])
    per_module_info: list[dict] = []
    for name, p_path in surfaces:
        smin, smax, n_tri = stl_bounds(p_path)
        all_min = np.minimum(all_min, smin)
        all_max = np.maximum(all_max, smax)
        per_module_info.append({
            "name": name,
            "n_triangles": n_tri,
            "bbox_min": smin.tolist(),
            "bbox_max": smax.tolist(),
        })

    pad = np.array([args.pad_xy, args.pad_xy, 0.0])
    dom_min = all_min - pad - np.array([0, 0, args.pad_z_bottom])
    dom_max = all_max + pad + np.array([0, 0, args.pad_z_top])
    dom_size = dom_max - dom_min

    if args.location_in_mesh is not None:
        requested_location = np.asarray(args.location_in_mesh, dtype=float)
        if not np.all(np.isfinite(requested_location)):
            print("!! locationInMesh coordinates must be finite")
            return 2
        if np.any(requested_location <= dom_min) or np.any(requested_location >= dom_max):
            print(
                "!! locationInMesh must be strictly inside the background domain "
                f"{dom_min.tolist()} .. {dom_max.tolist()}"
            )
            return 2

    cell = max(args.cell_size, 0.02)
    nx = max(8, int(np.ceil(dom_size[0] / cell)))
    ny = max(8, int(np.ceil(dom_size[1] / cell)))
    nz = max(8, int(np.ceil(dom_size[2] / cell)))

    dst = args.dst
    partitions = json.loads(args.partition_regions_json)
    tri_dir = dst / "constant" / "triSurface"
    tri_dir.mkdir(parents=True, exist_ok=True)
    for name, p_path in surfaces:
        shutil.copy(str(partitions.get(name, {}).get("surface_path", p_path)), str(tri_dir / f"{name}.stl"))

    sys_dir = dst / "system"
    sys_dir.mkdir(parents=True, exist_ok=True)
    (sys_dir / "blockMeshDict").write_text(format_openfoam_dictionary(BLOCK_MESH_DICT.format(
        xmin=dom_min[0], ymin=dom_min[1], zmin=dom_min[2],
        xmax=dom_max[0], ymax=dom_max[1], zmax=dom_max[2],
        nx=nx, ny=ny, nz=nz,
    )))
    loc = (
        tuple(float(value) for value in args.location_in_mesh)
        if args.location_in_mesh is not None
        else _location_in_atmosphere(all_min, dom_min)
    )
    surface_names = [n for n, _ in surfaces]
    unknown_surfaces = sorted(set(surface_levels) - set(surface_names))
    if unknown_surfaces:
        print(f"!! surface levels reference unknown patches: {unknown_surfaces}")
        return 2
    effective_surface_levels = {
        name: surface_levels.get(
            name,
            semantic_surface_levels(
                name, args.mesh_strategy, (args.surf_lo, args.surf_hi),
            ),
        )
        for name in surface_names
    }
    _write_snappy_dict(
        dst, surface_names, loc, args.surf_lo, args.surf_hi,
        effective_surface_levels, refinement_boxes,
        args.min_refinement_cells, args.n_cells_between_levels,
        args.surface_snap == "on",
        partitions,
    )

    summary = {
        "case_path": str(dst.resolve()),
        "n_surfaces": len(surfaces),
        "modules": per_module_info,
        "stl_bounds_min": all_min.tolist(),
        "stl_bounds_max": all_max.tolist(),
        "domain_min": dom_min.tolist(),
        "domain_max": dom_max.tolist(),
        "domain_size": dom_size.tolist(),
        "nx": nx, "ny": ny, "nz": nz,
        "mesh_strategy": args.mesh_strategy,
        "base_cells": nx * ny * nz,
        "surf_lo": args.surf_lo, "surf_hi": args.surf_hi,
        "surface_levels": effective_surface_levels,
        "refinement_boxes": refinement_boxes,
        "min_refinement_cells": args.min_refinement_cells,
        "n_cells_between_levels": args.n_cells_between_levels,
        "surface_snap": args.surface_snap == "on",
        "location_in_mesh": list(loc),
        "location_in_mesh_mode": "custom" if args.location_in_mesh is not None else "automatic_exterior",
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
