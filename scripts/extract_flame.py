"""Extract Qdot iso-surfaces from each VTK snapshot in a case.

The flame in a fireFoam result is *inside the fluid domain*, not on the
Stack walls — the warehouse walls just get hot. The visually meaningful
"flame shape" is the iso-surface where Qdot (volumetric heat release
rate) crosses some threshold.

For each `VTK/ui_case_<N>/internal.vtu` this script:
  * reads the unstructured grid with pyvista
  * extracts `contour()` iso-surfaces at the requested Qdot levels
  * writes one `flame_iso_<level>.vtp` per level next to internal.vtu

Levels default to a 3-stop ladder matching what a typical fire viz uses:
  5e4 (outer halo) · 2e5 (mid)  · 5e5 W/m³ (core)

Snapshots are processed in parallel via multiprocessing — pyvista's
contour() is single-threaded but the 161 snapshots in a typical run are
embarrassingly parallel. With 8 workers extraction finishes in ~1–2 min
where a serial walk would take ~10 min.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import re
import sys
import time
from pathlib import Path

import pyvista as pv


_SNAP_RE = re.compile(r"(\d+)$")


def _snap_index(name: str) -> int:
    """Sort by the trailing integer in `ui_case_<N>` so frames stay ordered."""
    m = _SNAP_RE.search(name)
    return int(m.group(1)) if m else -1


def _process_one(args: tuple[str, str, list[float]]) -> dict:
    """Worker — extract iso-surfaces for one snapshot directory."""
    snap_dir_str, field, levels = args
    snap_dir = Path(snap_dir_str)
    vtu = snap_dir / "internal.vtu"
    out: dict = {"name": snap_dir.name, "files": [], "error": None}
    try:
        mesh = pv.read(str(vtu))
    except Exception as exc:
        out["error"] = f"read: {exc}"
        return out
    if field not in mesh.array_names:
        if _snap_index(snap_dir.name) == 0:
            return out
        out["error"] = f"field {field!r} not in {sorted(mesh.array_names)[:6]}"
        return out
    for level in levels:
        try:
            iso = mesh.contour([level], scalars=field)
            if iso.n_points == 0:
                # No iso-surface at this level for this snapshot — leave the
                # slot empty, frontend treats missing file as "no flame here".
                continue
            fname = f"flame_iso_{_fmt_level(level)}.vtp"
            iso.save(str(snap_dir / fname))
            out["files"].append({
                "level": level, "file": fname, "n_points": int(iso.n_points),
            })
        except Exception as exc:
            out["error"] = f"contour({level}): {exc}"
            return out
    return out


def _fmt_level(level: float) -> str:
    """Stable filename suffix that survives float round-trip.

    5e4 → '5e+04', 2e5 → '2e+05'. matches what
    `f'{level:.0e}'` produces on the writer side and what the loader
    reconstructs."""
    return f"{level:.0e}"


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--case", required=True, type=Path,
                   help="case directory (must contain VTK/)")
    p.add_argument("--field", default="Qdot",
                   help="volume scalar to contour (default Qdot)")
    p.add_argument("--levels", nargs="+", type=float,
                   default=[5e4, 2e5, 5e5],
                   help="iso-surface thresholds (W/m^3 for Qdot)")
    p.add_argument("--workers", type=int, default=8,
                   help="parallel workers; pyvista contour is single-threaded")
    args = p.parse_args()

    vtk_root = args.case / "VTK"
    if not vtk_root.is_dir():
        print(json.dumps({"error": f"VTK/ not found in {args.case}"}),
              file=sys.stderr)
        return 2

    snap_dirs = sorted(
        [d for d in vtk_root.iterdir()
         if d.is_dir() and (d / "internal.vtu").exists()],
        key=lambda d: _snap_index(d.name),
    )
    if not snap_dirs:
        print(json.dumps({"error": "no snapshots with internal.vtu"}),
              file=sys.stderr)
        return 2

    t0 = time.time()
    job_args = [(str(d), args.field, list(args.levels)) for d in snap_dirs]
    n_workers = max(1, min(args.workers, len(snap_dirs)))
    with mp.Pool(n_workers) as pool:
        results = pool.map(_process_one, job_args)
    dt = time.time() - t0

    n_iso_files = sum(len(r["files"]) for r in results)
    errors = [r for r in results if r["error"]]

    print(json.dumps({
        "case_path": str(args.case),
        "field": args.field,
        "levels": list(args.levels),
        "n_snapshots": len(snap_dirs),
        "n_iso_files": n_iso_files,
        "n_errors": len(errors),
        "elapsed_seconds": round(dt, 2),
        "snapshots": results,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
