"""Build low-resolution boundary VTPs for the mesh viewer."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import time
from pathlib import Path

import pyvista as pv
import numpy as np


_SNAP_RE = re.compile(r"(\d+)$")
CACHE_VERSION = 10


def _snap_index(path: Path) -> int:
    match = _SNAP_RE.search(path.name)
    return int(match.group(1)) if match else -1


def _latest_snapshot(vtk_root: Path) -> Path:
    if not vtk_root.is_dir():
        raise RuntimeError(f"VTK root not found: {vtk_root}")
    snapshots = sorted(
        [d for d in vtk_root.iterdir() if d.is_dir() and (d / "boundary").is_dir()],
        key=_snap_index,
    )
    if not snapshots:
        raise RuntimeError("no VTK snapshots with boundary VTP files")
    return snapshots[-1]


def _decimate(mesh: pv.PolyData, max_points: int) -> pv.PolyData:
    if mesh.n_points <= max_points:
        return mesh
    tri = mesh.triangulate()
    reduction = max(0.0, min(0.98, 1.0 - (max_points / max(tri.n_points, 1))))
    try:
        decimated = tri.decimate_pro(reduction, preserve_topology=True)
    except Exception:
        decimated = tri.decimate(reduction)
    return decimated if decimated.n_points else tri


def build_cache(case: Path, vtk_root: Path, max_points: int, force: bool) -> dict:
    snapshot = _latest_snapshot(vtk_root)
    src_dir = snapshot / "boundary"
    out_dir = case / "postProcessing" / "meshPreview" / snapshot.name / "boundary"
    root_out_dir = out_dir.parent
    manifest = root_out_dir / "cache.json"
    cached_version = None
    cached_max_points = None
    if manifest.exists():
        try:
            cached_manifest = json.loads(manifest.read_text())
            cached_version = cached_manifest.get("cache_version")
            cached_max_points = cached_manifest.get("max_points_per_patch")
        except (OSError, json.JSONDecodeError):
            pass
    if root_out_dir.exists() and (
        force
        or cached_version != CACHE_VERSION
        or cached_max_points != max_points
    ):
        shutil.rmtree(root_out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    patches = []
    for src in sorted(src_dir.glob("*.vtp")):
        dst = out_dir / src.name
        if dst.exists() and not force:
            try:
                cached = pv.read(str(dst))
                patches.append({
                    "name": src.stem,
                    "file": src.name,
                    "source_points": None,
                    "preview_points": int(cached.n_points),
                    "reduced": None,
                })
                continue
            except Exception:
                dst.unlink(missing_ok=True)
        mesh = pv.read(str(src))
        preview = _decimate(mesh, max_points)
        preview.save(str(dst))
        patches.append({
            "name": src.stem,
            "file": src.name,
            "source_points": int(mesh.n_points),
            "preview_points": int(preview.n_points),
            "reduced": int(preview.n_points) < int(mesh.n_points),
            "source": "boundary_vtp",
        })

    internal_grid = _build_internal_grid_preview(snapshot, root_out_dir, max_points, force)
    surface_film = _build_surface_film_preview(case, root_out_dir, max_points, force)
    manifest.write_text(json.dumps({
        "cache_version": CACHE_VERSION,
        "snapshot": snapshot.name,
        "max_points_per_patch": max_points,
    }, indent=2))
    return {
        "cache_version": CACHE_VERSION,
        "case_path": str(case),
        "snapshot": snapshot.name,
        "cache_dir": str(out_dir),
        "max_points_per_patch": max_points,
        "patches": patches,
        "internal_grid": internal_grid,
        "surface_film": surface_film,
        "n_patches": len(patches),
    }


def _build_surface_film_preview(
    case: Path,
    out_dir: Path,
    max_points: int,
    force: bool,
) -> dict | None:
    metadata_path = case / ".prepfoam_surface_film.json"
    film_mesh = case / "constant" / "filmRegion" / "polyMesh" / "points"
    dst = out_dir / "surface_film.vtp"
    if not metadata_path.is_file() or not film_mesh.is_file():
        dst.unlink(missing_ok=True)
        return None
    sources = sorted(
        (case / ".prepfoam" / "surfaceFilm").glob("wettedSurface*.obj"),
        key=lambda path: path.stat().st_mtime_ns,
    )
    if not sources:
        dst.unlink(missing_ok=True)
        return None
    source = sources[-1]
    source_mtime_ns = source.stat().st_mtime_ns
    metadata = json.loads(metadata_path.read_text())
    recorded = metadata.get("mesh_fingerprints") or {}
    if not _mesh_fingerprint_stats_match(case, "region0", recorded.get("carrier")) \
            or not _mesh_fingerprint_stats_match(case, "filmRegion", recorded.get("film")):
        dst.unlink(missing_ok=True)
        return None
    harness = metadata.get("meshing_harness", {})
    if dst.exists() and not force and dst.stat().st_mtime_ns >= source_mtime_ns:
        preview = pv.read(str(dst))
    else:
        surface = pv.read(str(source))
        if not isinstance(surface, pv.PolyData):
            surface = surface.extract_surface()
        preview = _decimate(surface, max_points)
        out_dir.mkdir(parents=True, exist_ok=True)
        preview.save(str(dst))
    return {
        "file": dst.name,
        "region": metadata.get("region", "filmRegion"),
        "film_cells": metadata.get("film_cells"),
        "connected_parts": metadata.get("surface_preflight", {}).get("connected_parts"),
        "preview_points": int(preview.n_points),
        "preview_faces": int(preview.n_cells),
        "source_mtime_ns": source_mtime_ns,
        "source": "validated_wetted_surface",
        "meshing_strategy": metadata.get("meshing_strategy", "single_zone"),
        "coverage_fraction": harness.get("coverage_fraction"),
        "edge_seam_omitted_faces": harness.get("edge_seam_omitted_faces", 0),
        "dry_seam_count": harness.get("dry_seam_count", 0),
        "connected_top_to_sides": harness.get("connected_top_to_sides", False),
    }


def _mesh_fingerprint_stats_match(case: Path, region: str, recorded: dict | None) -> bool:
    if not isinstance(recorded, dict) or recorded.get("algorithm") != "sha256-polyMesh-v1":
        return False
    poly_mesh = (
        case / "constant" / "polyMesh"
        if region == "region0"
        else case / "constant" / region / "polyMesh"
    )
    files = recorded.get("files") or {}
    for name in ("points", "faces", "boundary"):
        path = poly_mesh / name
        row = files.get(name) or {}
        if not path.is_file():
            return False
        stat = path.stat()
        if stat.st_size != row.get("size") or stat.st_mtime_ns != row.get("mtime_ns"):
            return False
    return True


def _build_internal_grid_preview(snapshot: Path, out_dir: Path, max_points: int, force: bool) -> dict | None:
    internal = snapshot / "internal.vtu"
    if not internal.exists():
        return None
    dst = out_dir / "internal_cells.vtp"
    planar_dst = out_dir / "internal_planar.vtp"
    section_paths = {
        axis: out_dir / f"internal_slice_{axis}.vtp"
        for axis in ("x", "y", "z")
    }
    mesh = pv.read(str(internal))
    bounds = list(mesh.bounds)
    dims = [
        max(float(bounds[1] - bounds[0]), 0.0),
        max(float(bounds[3] - bounds[2]), 0.0),
        max(float(bounds[5] - bounds[4]), 0.0),
    ]
    span = max(dims, default=0.0)
    thin_axis_index = min(range(3), key=dims.__getitem__)
    # A shallow 3-D domain is not a single-layer extrusion. Require the
    # vertices to lie on its two bounding planes before using the 2-D preview.
    coordinates = mesh.points[:, thin_axis_index]
    tolerance = max(span * 1e-9, 1e-12)
    on_bounds = np.isclose(coordinates, bounds[2 * thin_axis_index], atol=tolerance, rtol=0) | np.isclose(
        coordinates, bounds[2 * thin_axis_index + 1], atol=tolerance, rtol=0,
    )
    is_planar = span > 0 and dims[thin_axis_index] / span <= 0.12 and bool(np.all(on_bounds))
    if is_planar:
        axis = ("x", "y", "z")[thin_axis_index]
        if planar_dst.exists() and not force:
            try:
                planar = pv.read(str(planar_dst))
                return {
                    "file": planar_dst.name,
                    "source_cells": int(mesh.n_cells),
                    "preview_points": int(planar.n_points),
                    "preview_faces": int(planar.n_cells),
                    "skipped": False,
                    "mode": "planar_grid",
                    "default_visible": True,
                    "plane_axis": axis,
                    "sections": [],
                }
            except Exception:
                planar_dst.unlink(missing_ok=True)
        normal = [0.0, 0.0, 0.0]
        normal[thin_axis_index] = 1.0
        planar = mesh.slice(normal=normal, origin=mesh.center)
        if not planar.n_points:
            planar = mesh.separate_cells().extract_surface()
        if not planar.n_points:
            return None
        out_dir.mkdir(parents=True, exist_ok=True)
        planar.save(str(planar_dst))
        return {
            "file": planar_dst.name,
            "source_cells": int(mesh.n_cells),
            "preview_points": int(planar.n_points),
            "preview_faces": int(planar.n_cells),
            "skipped": False,
            "mode": "planar_grid",
            "default_visible": True,
            "plane_axis": axis,
            "sections": [],
        }
    if all(path.exists() for path in section_paths.values()) and not force:
        try:
            sections = []
            for axis, path in section_paths.items():
                cached = pv.read(str(path))
                sections.append({
                    "axis": axis,
                    "file": path.name,
                    "preview_points": int(cached.n_points),
                    "preview_faces": int(cached.n_cells),
                })
            return {
                "source_cells": None,
                "preview_points": sum(section["preview_points"] for section in sections),
                "preview_faces": sum(section["preview_faces"] for section in sections),
                "skipped": False,
                "mode": "center_slices",
                "sections": sections,
            }
        except Exception:
            for path in section_paths.values():
                path.unlink(missing_ok=True)
    if dst.exists() and not force:
        try:
            cached = pv.read(str(dst))
            return {
                "file": dst.name,
                "source_cells": None,
                "preview_points": int(cached.n_points),
                "preview_faces": int(cached.n_cells),
                "skipped": False,
                "mode": "all_cells",
                "sections": [],
            }
        except Exception:
            dst.unlink(missing_ok=True)

    max_internal_cells = max(max_points, 100_000)
    if mesh.n_cells > max_internal_cells:
        center = mesh.center
        section_output = []
        for axis, normal in zip(("x", "y", "z"), ((1, 0, 0), (0, 1, 0), (0, 0, 1))):
            section = mesh.slice(normal=normal, origin=center)
            if not section.n_points:
                continue
            path = section_paths[axis]
            out_dir.mkdir(parents=True, exist_ok=True)
            section.save(str(path))
            section_output.append({
                "axis": axis,
                "file": path.name,
                "preview_points": int(section.n_points),
                "preview_faces": int(section.n_cells),
            })
        if not section_output:
            return None
        return {
            "source_cells": int(mesh.n_cells),
            "preview_points": sum(section["preview_points"] for section in section_output),
            "preview_faces": sum(section["preview_faces"] for section in section_output),
            "skipped": False,
            "mode": "center_slices",
            "sections": section_output,
        }
    else:
        cells = mesh.separate_cells().extract_surface()
    if not cells.n_points:
        return None
    out_dir.mkdir(parents=True, exist_ok=True)
    cells.save(str(dst))
    return {
        "file": dst.name,
        "source_cells": int(mesh.n_cells),
        "preview_points": int(cells.n_points),
        "preview_faces": int(cells.n_cells),
        "skipped": False,
        "mode": "all_cells",
        "sections": [],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True, type=Path)
    parser.add_argument("--vtk-root", type=Path)
    parser.add_argument("--max-points-per-patch", type=int, default=50_000)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    t0 = time.time()
    try:
        case = args.case.resolve()
        vtk_root = args.vtk_root.resolve() if args.vtk_root else case / "VTK"
        payload = build_cache(case, vtk_root, args.max_points_per_patch, args.force)
    except Exception as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    payload["elapsed_seconds"] = round(time.time() - t0, 2)
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
