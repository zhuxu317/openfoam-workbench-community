"""Build lightweight internal-field result surfaces for the browser viewer."""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pyvista as pv


_SNAP_RE = re.compile(r"(\d+)$")


def _snap_index(path: Path) -> int:
    match = _SNAP_RE.search(path.name)
    return int(match.group(1)) if match else -1


def _snapshot_dirs(case: Path) -> list[Path]:
    vtk_root = case / "VTK"
    if vtk_root.is_symlink() or not vtk_root.is_dir():
        return []
    return sorted(
        [d for d in vtk_root.iterdir() if d.is_dir() and not d.is_symlink()
         and (d / "internal.vtu").is_file() and not (d / "internal.vtu").is_symlink()],
        key=_snap_index,
    )


def _slice_normal(bounds: tuple[float, ...], points: np.ndarray) -> str:
    x_span = bounds[1] - bounds[0]
    y_span = bounds[3] - bounds[2]
    z_span = bounds[5] - bounds[4]
    spans = {"x": x_span, "y": y_span, "z": z_span}
    max_span = max(spans.values())
    if max_span > 1e-12 and min(spans.values()) / max_span < 0.08:
        return min(spans, key=spans.get)
    # Match the mesh preview's one-layer criterion. The stock cavity's
    # thickness is 10% of its width, so the aspect ratio alone misses it.
    thin = min(spans, key=spans.get)
    if max_span > 1e-12 and spans[thin] / max_span <= 0.12:
        axis = "xyz".index(thin)
        low, high = bounds[2 * axis:2 * axis + 2]
        values = points[:, axis]
        tolerance = max(max_span * 1e-9, 1e-12)
        if np.all((values <= low + tolerance) | (values >= high - tolerance)):
            return thin
    if z_span > 1e-12 and max(x_span, y_span) > 1e-12:
        return "x" if x_span <= y_span else "y"
    return min(spans, key=spans.get)


def _center(bounds: tuple[float, ...]) -> tuple[float, float, float]:
    return (
        0.5 * (bounds[0] + bounds[1]),
        0.5 * (bounds[2] + bounds[3]),
        0.5 * (bounds[4] + bounds[5]),
    )


def _decimate(poly: pv.PolyData, max_points: int) -> pv.PolyData:
    if poly.n_points <= max_points:
        return poly
    tri = poly.triangulate()
    reduction = max(0.0, min(0.98, 1.0 - (max_points / max(tri.n_points, 1))))
    try:
        reduced = tri.decimate_pro(reduction, preserve_topology=True)
    except Exception:
        reduced = tri.decimate(reduction)
    return reduced if reduced.n_points else tri


def _build_surface(snapshot: Path, dst: Path, max_points: int, force: bool) -> dict | None:
    native = snapshot / "internal.vtu"
    if dst.is_symlink() or dst.parent.is_symlink():
        raise ValueError("Refusing a linked preview path")
    source_time = native.stat().st_mtime_ns
    if not force and dst.is_file() and dst.stat().st_mtime_ns >= source_time:
        try:
            cached = pv.read(str(dst))
            return {
                "snapshot": snapshot.name,
                "file": dst.name,
                "points": int(cached.n_points),
                "cells": int(cached.n_cells),
                "source": "cached",
            }
        except Exception:
            pass  # Replace only after a complete preview has been written.

    mesh = pv.read(str(native))
    if mesh.n_points == 0:
        return None
    plot_mesh = mesh.cell_data_to_point_data(pass_cell_data=True)
    normal = _slice_normal(plot_mesh.bounds, plot_mesh.points)
    surface = plot_mesh.slice(normal=normal, origin=_center(plot_mesh.bounds))
    source = f"center_slice_{normal}"
    if surface.n_points == 0:
        surface = plot_mesh.extract_surface()
        source = "extract_surface"
    if surface.n_points == 0:
        return None
    surface = _decimate(surface, max_points)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".prepfoam-preview-", dir=dst.parent) as tmp:
        staged = Path(tmp) / dst.name
        surface.save(str(staged))
        if native.stat().st_mtime_ns != source_time:
            raise ValueError("Volume changed during preview generation")
        staged.replace(dst)
    return {
        "snapshot": snapshot.name,
        "file": dst.name,
        "points": int(surface.n_points),
        "cells": int(surface.n_cells),
        "source": source,
    }


def build_cache(case: Path, max_points: int, force: bool) -> dict:
    root = case / "postProcessing" / "resultPreview"
    if root.is_symlink() or root.parent.is_symlink():
        raise ValueError("Refusing a linked preview directory")
    surfaces = []
    skipped = []
    for snapshot in _snapshot_dirs(case):
        # A legacy surface may have sliced across a one-cell extrusion.
        # Preserve it and publish a separate preview on explicit export.
        dst = root / snapshot.name / "internal_surface_v2.vtp"
        try:
            item = _build_surface(snapshot, dst, max_points, force)
            if item:
                surfaces.append(item)
        except Exception as exc:
            skipped.append({"snapshot": snapshot.name, "error": str(exc)})
    return {
        "case_path": str(case),
        "cache_dir": str(root),
        "max_points": max_points,
        "surfaces": surfaces,
        "skipped": skipped,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True, type=Path)
    parser.add_argument("--max-points", type=int, default=160_000)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    t0 = time.time()
    try:
        payload = build_cache(args.case.resolve(), args.max_points, args.force)
    except Exception as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    payload["elapsed_seconds"] = round(time.time() - t0, 2)
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
