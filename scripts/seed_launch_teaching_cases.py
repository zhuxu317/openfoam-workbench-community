"""Create four bounded native v2206 teaching Cases without touching their sources."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

if __package__:
    from . import tool_locations
else:
    import tool_locations


ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "data/cases"
OPENFOAM = Path(os.environ.get("OPENFOAM_V2206_ROOT") or tool_locations.openfoam_root())
TUTORIALS = OPENFOAM / "tutorials"
LICENSE = OPENFOAM / "COPYING"

SEEDS = {
    "teaching_lid_driven_cavity_v2206": {
        "source": "incompressible/icoFoam/cavity/cavity",
        "solver": "icoFoam",
        "goal": "Relate lid velocity, no-slip walls, pressure and the transient cavity vortex.",
        "changes": "Short 0.02 s startup with two 0.01 s steps; original geometry and physical boundaries retained.",
    },
    "teaching_cylinder_crossflow_v2206": {
        "source": "incompressible/nonNewtonianIcoFoam/offsetCylinder",
        "solver": "pimpleFoam",
        "goal": "Inspect curved blockMesh arcs, low-Re crossflow boundaries and the cylinder force monitor.",
        "changes": "Official offset-cylinder mesh and U/p boundaries; Newtonian pimpleFoam settings, U=0.01 m/s, nu=0.001 m2/s (Re=20), two 0.01 s steps, force monitor. No vortex-shedding claim.",
    },
    "teaching_backward_facing_step_v2206": {
        "source": "incompressible/simpleFoam/backwardFacingStep2D",
        "solver": "simpleFoam",
        "goal": "Identify inlet, outlet, step-wall and turbulence-field roles in a steady separated-flow setup.",
        "changes": "Official native inputs with 0.orig copied to 0; aggressive tutorial mesh grading relaxed while retaining block topology and boundaries; run limited to three SIMPLE iterations. No reattachment-length or convergence claim.",
    },
    "teaching_heated_cavity_v2206": {
        "source": "heatTransfer/buoyantSimpleFoam/buoyantCavity",
        "solver": "buoyantSimpleFoam",
        "goal": "Compare the hot and cold wall temperature boundaries and buoyancy coupling.",
        "changes": "Official hot/cold-wall native inputs with 0.orig copied to 0; blockMesh reduced from 35x150x15 to 12x48x4 and run limited to three SIMPLE iterations. No steady-state claim.",
    },
}


def set_dictionary(case: Path, relative: str, entry: str, value: str) -> None:
    target = case / relative
    command = (
        f'source "{OPENFOAM}/etc/bashrc" >/dev/null 2>&1 && '
        f'foamDictionary "{target}" -entry "{entry}" -set "{value}"'
    )
    result = subprocess.run(["bash", "-c", command], text=True, capture_output=True, timeout=20)
    if result.returncode:
        raise RuntimeError(f"foamDictionary {relative}:{entry}: {result.stderr[-800:]}")


def copy_native(source: Path, target: Path) -> None:
    for directory in ("system", "constant"):
        shutil.copytree(source / directory, target / directory)
    initial = source / "0"
    shutil.copytree(initial if initial.is_dir() else source / "0.orig", target / "0")
    for path in target.rglob("*"):
        if path.is_symlink():
            raise RuntimeError(f"Tutorial inputs contain a symlink: {path}")


def simplify_step_mesh(case: Path) -> None:
    path = case / "system/blockMeshDict"
    content = path.read_text()
    replacements = {
        "ySpacing ((0.3 0.47 250)(0.2 0.06 1)(0.3 0.47 0.004));": "ySpacing 1;",
        "ySpacing2 ((0.75 0.3 1)(0.25 0.7 0.004));": "ySpacing2 1;",
        "yWall ((0.5 0.5 100)(0.5 0.5 0.03));": "yWall 1;",
        "yLower1 ((0.4 0.7 50)(0.6 0.3 1));": "yLower1 1;",
        "yLower2 ((1 1 50));": "yLower2 1;",
        "yUpper1 ((0.1 0.2 2)(0.75 0.35 5)(0.25 0.45 0.005));": "yUpper1 1;",
        "((106 63 0.1)(4 25 0.3))": "1",
        "edgeGrading (80 80 80 80": "edgeGrading (1 1 1 1",
    }
    for old, new in replacements.items():
        expected = 2 if old == "edgeGrading (80 80 80 80" else 1
        if content.count(old) != expected:
            raise RuntimeError(f"Unexpected installed step mesh grading: {old}")
        content = content.replace(old, new)
    path.write_text(content)


def prepare(case: Path, name: str) -> None:
    spec = SEEDS[name]
    source = TUTORIALS / spec["source"]
    if not (source / "system/controlDict").is_file():
        raise FileNotFoundError(source / "system/controlDict")
    if name == "teaching_cylinder_crossflow_v2206":
        (case / "system").mkdir()
        (case / "constant").mkdir()
        (case / "0").mkdir()
        shutil.copy2(source / "system/blockMeshDict", case / "system/blockMeshDict")
        for field in ("U", "p"):
            shutil.copy2(source / "0" / field, case / "0" / field)
        channel = CASES / "channel_qa_ramp_parabolic_20260930"
        for file in ("controlDict", "fvSchemes", "fvSolution"):
            shutil.copy2(channel / "system" / file, case / "system" / file)
        for file in ("transportProperties", "turbulenceProperties"):
            shutil.copy2(channel / "constant" / file, case / "constant" / file)
        set_dictionary(case, "0/U", "boundaryField.left.value", "uniform (0.01 0 0)")
        set_dictionary(case, "constant/transportProperties", "nu", "[0 2 -1 0 0 0 0] 0.001")
        set_dictionary(case, "system/controlDict", "endTime", "0.02")
        set_dictionary(case, "system/controlDict", "deltaT", "0.01")
        set_dictionary(case, "system/controlDict", "writeInterval", "0.02")
        with (case / "system/controlDict").open("a") as handle:
            handle.write("\nfunctions\n{\n    cylinderForces\n    {\n        type forces;\n"
                         "        libs (forces);\n        patches (cylinder);\n"
                         "        rho rhoInf;\n        rhoInf 1;\n        CofR (0 0 0);\n"
                         "        writeControl timeStep;\n        writeInterval 1;\n    }\n}\n")
    else:
        copy_native(source, case)
        if name == "teaching_lid_driven_cavity_v2206":
            set_dictionary(case, "system/controlDict", "endTime", "0.02")
            set_dictionary(case, "system/controlDict", "deltaT", "0.01")
            set_dictionary(case, "system/controlDict", "writeInterval", "2")
        else:
            set_dictionary(case, "system/controlDict", "endTime", "3")
            set_dictionary(case, "system/controlDict", "writeInterval", "3")
        if name == "teaching_backward_facing_step_v2206":
            simplify_step_mesh(case)
        if name == "teaching_heated_cavity_v2206":
            path = case / "system/blockMeshDict"
            old = "(35 150 15)"
            contents = path.read_text()
            if contents.count(old) != 1:
                raise RuntimeError("Unexpected buoyantCavity blockMesh resolution; inspect the installed tutorial.")
            path.write_text(contents.replace(old, "(12 48 4)"))
    (case / "LICENSES").mkdir()
    shutil.copy2(LICENSE, case / "LICENSES/OpenFOAM-v2206-COPYING")
    provenance = {"source": "OpenCFD OpenFOAM v2206 installed tutorial",
                  "source_relative_path": f"tutorials/{spec['source']}",
                  "openfoam_version": "OpenFOAM-v2206", "license": "GPL-3.0-or-later",
                  "changes": spec["changes"]}
    (case / ".prepfoam").mkdir()
    (case / ".prepfoam/tutorial-source.json").write_text(json.dumps(provenance, indent=2) + "\n")
    (case / "README.md").write_text(
        f"# {name}\n\nLearning goal: {spec['goal']}\n\n"
        f"Solver: {spec['solver']} from OpenFOAM v2206. Geometry source: native blockMesh dictionary. "
        "Mesh method: blockMesh. These are distinct fields; no OpenSCAD source is claimed.\n\n"
        f"Source: installed OpenFOAM v2206 `tutorials/{spec['source']}`. "
        "The copied OpenFOAM inputs retain their upstream file headers; see `LICENSES/OpenFOAM-v2206-COPYING`.\n\n"
        f"Changes: {spec['changes']}\n\n"
        "Validation logs, when run, are under `.prepfoam/launch-checks/`. A short startup is not convergence or scientific validation.\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("names", nargs="*")
    args = parser.parse_args()
    CASES.mkdir(parents=True, exist_ok=True)
    for name in args.names or SEEDS:
        if name not in SEEDS:
            parser.error(f"Unknown launch Case: {name}")
        target = CASES / name
        if target.exists():
            print(f"exists; kept unchanged: {target}")
            continue
        with tempfile.TemporaryDirectory(prefix=f".{name}.", dir=CASES) as temporary:
            stage = Path(temporary) / name
            stage.mkdir()
            prepare(stage, name)
            os.rename(stage, target)
        print(f"created: {target}")


if __name__ == "__main__":
    main()
