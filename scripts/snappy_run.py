"""Run the OpenFOAM meshing chain on a case prepared by snappy_setup.py.

Pipeline (each step writes log.<command> next to the case):

    blockMesh                  → constant/polyMesh (uniform hex base)
    snappyHexMesh -overwrite   → refines + snaps to the Stack STL
    checkMesh                  → quality report

OpenFOAM commands require their runtime to be sourced; this script invokes
each one through `bash -c "source FOAM_BASHRC && <cmd>"`. Prints a JSON
summary on stdout (cell count, bbox, patch names) so the caller doesn't
have to grep the logs itself.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from openfoam_dict import format_openfoam_dictionary

if __package__:
    from . import tool_locations
else:
    import tool_locations

FOAM_BASHRC = str(tool_locations.openfoam_bashrc())

# Minimal dictionaries that blockMesh / snappyHexMesh / checkMesh insist on
# being present. We only write each one when missing so we don't clobber
# anything the user has already set up (e.g. for the solver run later).
MIN_CONTROL_DICT = format_openfoam_dictionary("""\
FoamFile
{
    version         2.0;
    format          ascii;
    class           dictionary;
    object          controlDict;
}

application         blockMesh;

startFrom           startTime;
startTime           0;
stopAt              endTime;
endTime             1;
deltaT              1;

writeControl        timeStep;
writeInterval       1;
purgeWrite          0;
writeFormat         ascii;
writePrecision      6;
writeCompression    off;
timeFormat          general;
timePrecision       6;

runTimeModifiable   true;
""")

MIN_FV_SCHEMES = format_openfoam_dictionary("""\
FoamFile
{
    version         2.0;
    format          ascii;
    class           dictionary;
    object          fvSchemes;
}

ddtSchemes
{
    default         Euler;
}

gradSchemes
{
    default         Gauss linear;
}

divSchemes
{
    default         none;
}

laplacianSchemes
{
    default         Gauss linear corrected;
}

interpolationSchemes
{
    default         linear;
}

snGradSchemes
{
    default         corrected;
}
""")

MIN_FV_SOLUTION = format_openfoam_dictionary("""\
FoamFile
{
    version         2.0;
    format          ascii;
    class           dictionary;
    object          fvSolution;
}

solvers
{
}
""")


DECOMPOSE_PAR_DICT_TEMPLATE = """\
FoamFile
{{
    version             2.0;
    format              ascii;
    class               dictionary;
    object              decomposeParDict;
}}

numberOfSubdomains      {nproc};
method                  scotch;
"""


def write_decompose_par_dict(case: Path, nproc: int) -> None:
    """Write system/decomposeParDict for `nproc` subdomains using scotch.

    scotch is a general graph-partitioner that handles irregular meshes
    without any manual hint (unlike hierarchical which needs an nxnynz
    factorisation). It's bundled with OpenFOAM-v2206.
    """
    (case / "system" / "decomposeParDict").write_text(
        format_openfoam_dictionary(DECOMPOSE_PAR_DICT_TEMPLATE.format(nproc=nproc)))


def clean_stale_time_dirs(case: Path) -> list[str]:
    """Remove any numeric-named time directories (other than 0/) so snappy's
    `-overwrite` actually overwrites constant/polyMesh.

    Without this, a leftover `<t>/` from an earlier solver run is treated by
    snappyHexMesh as the "latest time" and the snapped mesh ends up there
    instead of in constant/polyMesh — fireFoam then runs against the
    unsnapped block mesh and silently produces nonsense.
    """
    removed: list[str] = []
    for child in case.iterdir():
        if not child.is_dir():
            continue
        if child.name in ("0", "constant", "system"):
            continue
        try:
            t = float(child.name)
        except ValueError:
            continue
        if t == 0.0:
            continue
        shutil.rmtree(child)
        removed.append(child.name)
    # processor* dirs from a previous decomposed run would similarly throw
    # snappy off — clean those too.
    for child in case.iterdir():
        if child.is_dir() and child.name.startswith("processor"):
            shutil.rmtree(child)
            removed.append(child.name)
    return removed


def clean_stale_stage_logs(case: Path) -> None:
    for name in (
        "log.blockMesh",
        "log.surfaceFeatureExtract",
        "log.decomposePar",
        "log.snappyHexMesh",
        "log.reconstructParMesh",
        "log.checkMesh",
    ):
        (case / name).unlink(missing_ok=True)


def ensure_min_dicts(case: Path) -> None:
    sys_dir = case / "system"
    sys_dir.mkdir(parents=True, exist_ok=True)
    for name, content in (
        ("controlDict", MIN_CONTROL_DICT),
        ("fvSchemes",   MIN_FV_SCHEMES),
        ("fvSolution",  MIN_FV_SOLUTION),
    ):
        f = sys_dir / name
        if not f.exists():
            f.write_text(content)


def run(
    case: Path,
    cmd: str,
    log_name: str | None = None,
    *,
    bashrc: str = FOAM_BASHRC,
) -> int:
    log = case / (log_name or f"log.{cmd.split()[0]}")
    full = (
        f"cd {shlex.quote(str(case))} && unset DESTDIR && "
        f"source {shlex.quote(str(bashrc))} >/dev/null 2>&1 && {cmd}"
    )
    with log.open("w") as f:
        proc = subprocess.Popen(["bash", "-c", full], stdout=f, stderr=subprocess.STDOUT)
        return proc.wait()


def parse_check_mesh(case: Path) -> dict:
    log = case / "log.checkMesh"
    if not log.exists():
        return {}
    txt = log.read_text()
    out: dict = {}
    if m := re.search(r"cells:\s+(\d+)", txt):
        out["n_cells"] = int(m.group(1))
    if m := re.search(r"points:\s+(\d+)", txt):
        out["n_points"] = int(m.group(1))
    if m := re.search(r"faces:\s+(\d+)", txt):
        out["n_faces"] = int(m.group(1))
    # checkMesh formats non-ortho as either
    #   "Max non-orthogonality = 34.9" (older) or
    #   "Mesh non-orthogonality Max: 34.9 average: 9.06" (v2206).
    if m := re.search(r"Max non-orthogonality\s*=\s*([\d.eE+-]+)", txt):
        out["max_non_ortho"] = float(m.group(1))
    elif m := re.search(r"Mesh non-orthogonality Max:\s*([\d.eE+-]+)\s+average:\s*([\d.eE+-]+)", txt):
        out["max_non_ortho"] = float(m.group(1))
        out["avg_non_ortho"] = float(m.group(2))
    if m := re.search(r"Max skewness\s*=\s*([\d.eE+-]+)", txt):
        out["max_skewness"] = float(m.group(1))
    # snappy commonly leaves a few concave cells at surface intersections;
    # a large fraction of concave cells → thin / pointy geometry.
    if m := re.search(r"Concave cells .*? number of cells:\s*(\d+)", txt):
        out["n_concave"] = int(m.group(1))
    else:
        out["n_concave"] = 0
    # Severe non-orthogonality (only printed when non-empty).
    if m := re.search(r"Number of severely non-orthogonal.*?faces:\s*(\d+)", txt):
        out["n_severely_non_ortho"] = int(m.group(1))
    else:
        out["n_severely_non_ortho"] = 0
    if m := re.search(r"Failed\s+(\d+)\s+mesh checks", txt):
        out["n_failed_checks"] = int(m.group(1))
    else:
        out["n_failed_checks"] = 0
    if mb := re.search(r"Overall domain bounding box \(([^)]+)\) \(([^)]+)\)", txt):
        out["bbox_min"] = [float(v) for v in mb.group(1).split()]
        out["bbox_max"] = [float(v) for v in mb.group(2).split()]
    return out


def parse_patch_face_counts(case: Path) -> dict[str, int]:
    boundary = case / "constant" / "polyMesh" / "boundary"
    if not boundary.exists():
        return {}
    txt = boundary.read_text()
    counts = {}
    for match in re.finditer(
        r"^\s{4}([A-Za-z_][\w]*)\s*\n\s{4}\{(.*?)^\s{4}\}",
        txt,
        re.MULTILINE | re.DOTALL,
    ):
        faces = re.search(r"\bnFaces\s+(\d+)\s*;", match.group(2))
        if faces:
            counts[match.group(1)] = int(faces.group(1))
    return counts


def parse_patches(case: Path) -> list[str]:
    return list(parse_patch_face_counts(case))


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--case", required=True, type=Path)
    p.add_argument("--nproc", type=int, default=1,
                   help="MPI subdomains for snappyHexMesh (1 = serial). "
                        "8-16 is the sweet spot for 2M-cell meshes; more "
                        "gives diminishing returns from communication overhead.")
    p.add_argument("--check-mode", choices=("basic", "full"), default="full")
    p.add_argument("--bashrc", default=FOAM_BASHRC)
    args = p.parse_args()
    total_started = monotonic()
    stage_timings: dict[str, float] = {}

    case = args.case.resolve()
    if not (case / "system" / "blockMeshDict").exists():
        print(json.dumps({"error": "blockMeshDict missing — run snappy_setup first"}),
              file=sys.stderr)
        return 2
    if not (case / "system" / "snappyHexMeshDict").exists():
        print(json.dumps({"error": "snappyHexMeshDict missing — run snappy_setup first"}),
              file=sys.stderr)
        return 2

    ensure_min_dicts(case)
    removed = clean_stale_time_dirs(case)
    clean_stale_stage_logs(case)
    if removed:
        print(f"[snappy_run] cleaned stale time dirs: {', '.join(removed)}",
              file=sys.stderr)

    stage_started = monotonic()
    rc = run(case, "blockMesh", bashrc=args.bashrc)
    stage_timings["blockMesh"] = monotonic() - stage_started
    if rc != 0:
        print(json.dumps({"error": "blockMesh failed", "log": str(case / 'log.blockMesh')}),
              file=sys.stderr)
        return rc

    feature_dictionary = case / "system" / "surfaceFeatureExtractDict"
    if feature_dictionary.is_file():
        stage_started = monotonic()
        rc = run(
            case,
            "surfaceFeatureExtract",
            log_name="log.surfaceFeatureExtract",
            bashrc=args.bashrc,
        )
        stage_timings["surfaceFeatureExtract"] = monotonic() - stage_started
        if rc != 0:
            print(json.dumps({
                "error": "surfaceFeatureExtract failed",
                "log": str(case / "log.surfaceFeatureExtract"),
            }), file=sys.stderr)
            return rc

    nproc = max(1, int(args.nproc))
    if nproc > 1:
        # Parallel path: decompose → mpirun -parallel → reconstruct.
        # Each rank meshes its subdomain; scotch balances by cell count.
        write_decompose_par_dict(case, nproc)
        stage_started = monotonic()
        rc = run(case, "decomposePar -force -no-fields",
                 log_name="log.decomposePar", bashrc=args.bashrc)
        stage_timings["decomposePar"] = monotonic() - stage_started
        if rc != 0:
            print(json.dumps({"error": "decomposePar failed",
                              "log": str(case / 'log.decomposePar')}),
                  file=sys.stderr)
            return rc
        stage_started = monotonic()
        rc = run(
            case,
            f"mpirun -np {nproc} stdbuf -oL -eL snappyHexMesh -parallel -overwrite",
            log_name="log.snappyHexMesh",
            bashrc=args.bashrc,
        )
        stage_timings["snappyHexMesh"] = monotonic() - stage_started
        if rc != 0:
            print(json.dumps({"error": "snappyHexMesh (parallel) failed",
                              "log": str(case / 'log.snappyHexMesh')}),
                  file=sys.stderr)
            return rc
        # reconstructParMesh stitches the processor*/constant/polyMesh back
        # into constant/polyMesh so downstream tools (checkMesh, foamToVTK,
        # BC labeller) work exactly as they did in the serial path.
        stage_started = monotonic()
        rc = run(case, "reconstructParMesh -constant -mergeTol 1e-6",
                 log_name="log.reconstructParMesh", bashrc=args.bashrc)
        stage_timings["reconstructParMesh"] = monotonic() - stage_started
        if rc != 0:
            print(json.dumps({"error": "reconstructParMesh failed",
                              "log": str(case / 'log.reconstructParMesh')}),
                  file=sys.stderr)
            return rc
        # Clean up processor* dirs — the reconstructed mesh is what the
        # rest of the pipeline expects; keeping the split copies would
        # confuse later serial-fireFoam runs.
        stage_started = monotonic()
        for child in case.iterdir():
            if child.is_dir() and child.name.startswith("processor"):
                shutil.rmtree(child)
        stage_timings["processorCleanup"] = monotonic() - stage_started
    else:
        stage_started = monotonic()
        rc = run(case, "snappyHexMesh -overwrite", bashrc=args.bashrc)
        stage_timings["snappyHexMesh"] = monotonic() - stage_started
        if rc != 0:
            print(json.dumps({"error": "snappyHexMesh failed",
                              "log": str(case / 'log.snappyHexMesh')}),
                  file=sys.stderr)
            return rc

    check_command = (
        "checkMesh -allTopology -allGeometry"
        if args.check_mode == "full"
        else "checkMesh"
    )
    stage_started = monotonic()
    check_rc = run(case, check_command, log_name="log.checkMesh", bashrc=args.bashrc)
    stage_timings["checkMesh"] = monotonic() - stage_started
    stage_timings["total"] = monotonic() - total_started

    stats = parse_check_mesh(case)
    stats["check_mesh_returncode"] = check_rc
    patch_face_counts = parse_patch_face_counts(case)
    patches = list(patch_face_counts)

    print(json.dumps({
        "case_path": str(case),
        "mesh_kind": "snappyHexMesh",
        "patches": patches,
        "patch_face_counts": patch_face_counts,
        "zero_face_patches": sorted(
            name for name, count in patch_face_counts.items() if count == 0
        ),
        "nproc": nproc,
        "check_mesh_mode": args.check_mode,
        "stage_timings": {
            name: round(seconds, 3) for name, seconds in stage_timings.items()
        },
        **stats,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
