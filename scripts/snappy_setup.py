"""Convert a gmsh-meshed prepFoam case into a snappyHexMesh case.

End-to-end:
  * read mesh.msh from the source case
  * write `constant/triSurface/Stack.stl` (the obstacle to snap to)
  * write `system/blockMeshDict` (hex background mesh sized to the domain
    bounding box, with Floor/Ceiling/Atmosphere_Open named patches)
  * write `system/snappyHexMeshDict` with `Stack` as the refinement surface

Subsequent steps (blockMesh → snappyHexMesh → checkMesh) are kicked off by
the companion `snappy_run.py` script — kept separate so debug iterations
are quick.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import meshio
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from openfoam_dict import format_openfoam_dictionary


def stl_from_patch(points: np.ndarray, tris: np.ndarray, solid_name: str) -> str:
    """ASCII STL string from (N,3) verts + (M,3) triangle indices."""
    out = [f"solid {solid_name}"]
    p0 = points[tris[:, 0]]
    p1 = points[tris[:, 1]]
    p2 = points[tris[:, 2]]
    normals = np.cross(p1 - p0, p2 - p0)
    norms = np.linalg.norm(normals, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    normals = normals / norms
    for n, a, b, c in zip(normals, p0, p1, p2):
        out.append(f"  facet normal {n[0]:.6f} {n[1]:.6f} {n[2]:.6f}")
        out.append("    outer loop")
        out.append(f"      vertex {a[0]:.6f} {a[1]:.6f} {a[2]:.6f}")
        out.append(f"      vertex {b[0]:.6f} {b[1]:.6f} {b[2]:.6f}")
        out.append(f"      vertex {c[0]:.6f} {c[1]:.6f} {c[2]:.6f}")
        out.append("    endloop")
        out.append("  endfacet")
    out.append(f"endsolid {solid_name}")
    return "\n".join(out) + "\n"


def export_patches(msh: Path, dst: Path) -> dict[str, dict]:
    """Read msh and emit one STL per named physical group (Stack only by
    default since Floor/Ceiling/Atmosphere_Open come from blockMesh)."""
    m = meshio.read(str(msh))
    name_to_id = {n: vals[0] for n, vals in m.field_data.items()}
    tri = next(b for b in m.cells if b.type == "triangle")
    tri_phys = None
    for ct, vals in zip([c.type for c in m.cells], m.cell_data["gmsh:physical"]):
        if ct == "triangle":
            tri_phys = vals
            break

    dst.mkdir(parents=True, exist_ok=True)
    info: dict[str, dict] = {}
    for name in ("Stack",):
        if name not in name_to_id:
            continue
        pid = name_to_id[name]
        mask = tri_phys == pid
        tris = tri.data[mask]
        if tris.size == 0:
            continue
        path = dst / f"{name}.stl"
        path.write_text(stl_from_patch(m.points, tris, name))
        info[name] = {
            "path": str(path),
            "n_triangles": int(tris.shape[0]),
        }

    # Domain bounds
    info["__bounds__"] = {
        "min": [float(m.points[:, i].min()) for i in range(3)],
        "max": [float(m.points[:, i].max()) for i in range(3)],
    }
    return info


# ---- dictionary templates -------------------------------------------------

BLOCK_MESH_DICT = """\
/*--------------------------------*- C++ -*----------------------------------*\\
| =========                 |                                                 |
| \\\\      /  F ield         | OpenFOAM                                        |
|  \\\\    /   O peration     |                                                 |
|   \\\\  /    A nd           |                                                 |
|    \\\\/     M anipulation  |                                                 |
\\*---------------------------------------------------------------------------*/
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

edges
(
);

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


SNAPPY_DICT = """\
/*--------------------------------*- C++ -*----------------------------------*\\
| =========                 |                                                 |
| \\\\      /  F ield         | OpenFOAM                                        |
|  \\\\    /   O peration     |                                                 |
|   \\\\  /    A nd           |                                                 |
|    \\\\/     M anipulation  |                                                 |
\\*---------------------------------------------------------------------------*/
FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      snappyHexMeshDict;
}}

castellatedMesh true;
snap            true;
addLayers       false;

geometry
{{
    Stack
    {{
        type triSurfaceMesh;
        file "Stack.stl";
    }}
}};

castellatedMeshControls
{{
    maxLocalCells       2000000;
    maxGlobalCells      8000000;
    minRefinementCells  0;
    maxLoadUnbalance    0.10;
    nCellsBetweenLevels 3;

    features ();

    refinementSurfaces
    {{
        Stack
        {{
            level ({surf_lo} {surf_hi});
            patchInfo {{ type wall; }}
        }}
    }}

    resolveFeatureAngle 30;
    planarAngle         30;

    refinementRegions {{}}

    locationInMesh ({loc_x:.4f} {loc_y:.4f} {loc_z:.4f});
    allowFreeStandingZoneFaces true;
}}

snapControls
{{
    nSmoothPatch       3;
    tolerance          2.0;
    nSolveIter         30;
    nRelaxIter         5;
    nFeatureSnapIter   10;
    implicitFeatureSnap false;
    explicitFeatureSnap true;
    multiRegionFeatureSnap false;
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

// We inline the mesh-quality block instead of `#includeEtc "caseDicts/
// meshQualityDict"` because v2206's stock file omits `nSmoothScale` and
// `errorReduction`, both of which snappyHexMesh's snap phase requires.
meshQualityControls
{{
    maxNonOrtho               65;
    maxBoundarySkewness       20;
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


def write_dicts(case: Path, bounds: dict, nx: int, ny: int, nz: int,
                surf_lo: int, surf_hi: int) -> None:
    sys_dir = case / "system"
    sys_dir.mkdir(parents=True, exist_ok=True)
    bmin = bounds["min"]
    bmax = bounds["max"]
    # locationInMesh — must be strictly inside one of the base hex cells, NOT
    # on a cell face. We pick a corner of the aisle region (10% margin from
    # the wall, 27% up) and nudge by an irrational fraction so it can't be
    # accidentally aligned with the regular block-mesh grid for any common
    # nx/ny/nz choice.
    dx = (bmax[0] - bmin[0])
    dy = (bmax[1] - bmin[1])
    dz = (bmax[2] - bmin[2])
    loc_x = bmin[0] + 0.137 * dx
    loc_y = bmin[1] + 0.097 * dy
    loc_z = bmin[2] + 0.273 * dz

    (sys_dir / "blockMeshDict").write_text(format_openfoam_dictionary(BLOCK_MESH_DICT.format(
        xmin=bmin[0], ymin=bmin[1], zmin=bmin[2],
        xmax=bmax[0], ymax=bmax[1], zmax=bmax[2],
        nx=nx, ny=ny, nz=nz,
    )))
    (sys_dir / "snappyHexMeshDict").write_text(format_openfoam_dictionary(SNAPPY_DICT.format(
        loc_x=loc_x, loc_y=loc_y, loc_z=loc_z,
        surf_lo=surf_lo, surf_hi=surf_hi,
    )))


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--src", required=True, type=Path,
                   help="source case dir with mesh.msh")
    p.add_argument("--dst", required=True, type=Path,
                   help="destination case dir to create")
    p.add_argument("--nx", type=int, default=26)
    p.add_argument("--ny", type=int, default=26)
    p.add_argument("--nz", type=int, default=20)
    p.add_argument("--surf-lo", type=int, default=1,
                   help="snappy refinement min level on Stack surface")
    p.add_argument("--surf-hi", type=int, default=2,
                   help="snappy refinement max level on Stack surface")
    args = p.parse_args()

    msh = args.src / "mesh.msh"
    if not msh.exists():
        print(f"!! mesh.msh missing in {args.src}")
        return 2

    dst = args.dst
    info = export_patches(msh, dst / "constant" / "triSurface")
    write_dicts(dst, info["__bounds__"], args.nx, args.ny, args.nz,
                args.surf_lo, args.surf_hi)

    bnds = info["__bounds__"]
    print(f"[ok] STLs in {dst}/constant/triSurface/")
    for name, meta in info.items():
        if name.startswith("__"):
            continue
        print(f"      {name}.stl  ({meta['n_triangles']} triangles)")
    print(f"[ok] blockMeshDict + snappyHexMeshDict in {dst}/system/")
    print(f"      domain  {bnds['min']} → {bnds['max']}")
    print(f"      base mesh {args.nx}×{args.ny}×{args.nz} = "
          f"{args.nx*args.ny*args.nz:,} cells")
    print(f"      surface refinement levels ({args.surf_lo} {args.surf_hi})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
