"""Create a new, local Rotor 37 demonstration. No access to the configured Workbench service."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import numpy as np

from exchange import HERE, NAME, ingest, passage_view
from native import NAMES, inputs, polymesh
from post import addressing, measure, residuals, save, section, write_mach


def gate(log, cells):
    if not (
        re.search(r"^Mesh OK\.$", log, re.M)
        and "Failed " not in log
        and re.search(r"\bcells:\s+" + str(cells) + r"\b", log)
        and "Coupled point location match" in log
        and "version=v2606" in log
    ):
        raise ValueError("Mesh has not passed the v2606 checks")
    return {
        k: float(re.search(pattern + r"([\d.eE+-]+)", log)[1].rstrip("."))
        for k, pattern in [
            ("nonOrtho", r"non-orthogonality Max:\s+"),
            ("skew", r"Max skewness = "),
            ("volume", r"Total volume = "),
            ("minVolume", r"Min volume = "),
        ]
    }


class ReviewStopped(Exception):
    pass


def confirm_step(prompt):
    try:
        decision = input(prompt + "  [next / stop] ")
    except EOFError:
        decision = ''
    if decision.strip().lower() != 'next':
        raise ReviewStopped(prompt)


def review_inputs(paths):
    checksums = {}
    for path in paths:
        files = path.rglob("*") if path.is_dir() else [path]
        for file in files:
            if file.is_symlink():
                raise ValueError("Expected independent pilot inputs")
            if file.is_file():
                with file.open('rb') as stream:
                    checksums[file] = hashlib.file_digest(stream, 'sha256').hexdigest()
    return checksums


def verify_ends(mesh):
    counts = {}
    for patch, x, direction in (('inlet', -30., -1), ('outlet', 85., 1)):
        points = mesh['points'][mesh[patch]]
        if not len(points) or not np.allclose(points[:, :, 0], x, rtol=0, atol=1e-6):
            raise ValueError(f'{patch}: expected X = {x:g} mm')
        normals = np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0])
        if not np.all(normals[:, 0] * direction > 0):
            raise ValueError(f'{patch}: inspect triangle winding at X = {x:g} mm')
        counts[patch] = len(points)
    return counts


def visible_cad(root, replay=False, guided=False):
    env = {
        k: os.environ[k]
        for k in (
            "HOME",
            "USER",
            "LOGNAME",
            "TMPDIR",
            "LANG",
            "LC_CTYPE",
            "FREECAD_USER_HOME",
            "QT_QPA_PLATFORM",
        )
        if k in os.environ
    }
    env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
    env.update(ROTOR37_SCRIPTS=str(HERE))
    if guided:
        env["ROTOR37_GUIDED"] = "1"
    if replay:
        env["ROTOR37_SIGNAL"] = str(root / "ready")
    else:
        env["ROTOR37_OUTPUT"] = str(root / "cad")
    with (root / "cad.log").open("w") as out:
        proc = subprocess.Popen(
            ["/Applications/FreeCAD.app/Contents/MacOS/FreeCAD", HERE / "replay.FCMacro"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=out,
        )
        deadline = time.monotonic() + 150
        while time.monotonic() < deadline or (guided and (root / "cad/review").exists()):
            if guided and (root / "cad/stopped").exists():
                raise ReviewStopped("FreeCAD")
            if guided and (root / "cad/review").exists():
                deadline = time.monotonic() + 150
            if (root / ("ready" if replay else "cad/ready")).is_file():
                return
            if proc.poll() is not None:
                break
            time.sleep(0.5)
    raise RuntimeError("FreeCAD did not confirm export. Check the new window and cad.log.")


def monitor(case, root, final=False):
    log = (case / "log.rhoPimpleFoam").read_text()
    values = residuals(log)
    last = max(values, default=0)
    save(
        root / "residuals.json",
        dict(
            values=values,
            boundT=len(re.findall(r"LimitedCells=[1-9]", log)),
            boundP=log.count("pressureControl: p "),
        ),
    )
    path = root / "history.json"
    series = json.loads(path.read_text()) if path.exists() else []
    after = series[-1]["step"] if series else 0
    patches = None
    for step in range(after + 1, last + 1):
        directory = case / str(step)
        if (directory / "phi").is_file():
            if patches is None:
                patches = addressing(case)
            series.append(measure(directory, patches))
            save(path, series)
    if final:
        pilot = json.loads((case / "pilot.json").read_text())
        if (
            last != pilot["iterations"]
            or not log.strip().endswith("End")
            or not series
            or series[-1]["step"] != last
        ):
            raise ValueError("Incomplete pilot")
        with np.load(root / "mesh.npz") as m:
            save(root / "section.json", section(case / str(last), m, pilot["omega"]))


def main(args, root):
    case = root / "cases" / NAME

    def stage(name, **details):
        print(name, flush=True)
        save(root / "status.json", dict(stage=name, iterations=args.iterations, updated=time.time(), guided=args.guided, **details))

    def review(next_stage, prompt, *paths):
        if args.guided:
            before = review_inputs(paths)
            stage('waiting', next_stage=next_stage, prompt=prompt)
            confirm_step(prompt)
            if before != review_inputs(paths):
                raise ValueError("Inputs changed during review. Stop and inspect the new files.")

    def run(cmd, cwd, log):
        env = os.environ.copy()
        if log in ("cad.log", "mesh.log"):
            # The OpenFOAM Mac image prepends a private libc++ incompatible with OCC.
            env.pop("DYLD_LIBRARY_PATH", None)
            env.pop("DYLD_FALLBACK_LIBRARY_PATH", None)
        with (cwd / log).open("w") as stream:
            subprocess.run(cmd, cwd=cwd, stdout=stream, stderr=subprocess.STDOUT, check=True, env=env)

    stage("cad")
    (root / "cad").mkdir()
    if args.visible:
        visible_cad(root, guided=args.guided)
    else:
        run([HERE / "freecad-mac", HERE / "cad.py", root / "cad"], root, "cad.log")
    review('import', '将新导出的 Fluid.step 导入独立 Workbench 算例？', root / 'cad/Fluid.step', root / 'cad/cad.json')
    stage("import")
    ingest(root)
    exchange = json.loads((root / "exchange.json").read_text())
    step = case / ".prepfoam/freecad/source/Fluid.step"
    if args.cad_only:
        stage("imported", revision=exchange["revision"], faces=exchange["faces"])
        return
    review('mesh', f"STEP 已核对 · {exchange['faces']} 个面 · {exchange['mm3'] / 1000:.3f} cm³。生成网格并检查？",
           case, root / 'exchange.json')
    if hashlib.sha256(step.read_bytes()).hexdigest() != exchange['step_sha256']:
        raise ValueError("Imported STEP changed before meshing")
    stage("mesh")
    run([sys.executable, HERE / "mesh.py", step, root], root, "mesh.log")
    mesh = json.loads((root / "mesh.json").read_text())
    if mesh["step_sha256"] != json.loads((root / "exchange.json").read_text())["step_sha256"]:
        raise ValueError("STEP changed during import")
    with np.load(root / "mesh.npz") as m:
        ends = verify_ends(m)
        polymesh(m, case / "constant/polyMesh")
        save(
            root / "surface.json",
            dict(points=m["points"].round(6).tolist(), patches={key: m[key].tolist() for key in NAMES}),
        )
    inputs(case, args.iterations)
    stage("check")
    run(["checkMesh", "-allTopology", "-allGeometry"], case, "log.checkMesh")
    quality = gate((case / "log.checkMesh").read_text(), mesh["cells"])
    if abs(quality["volume"] * 1e9 / mesh["mm3"] - 1) > 1.0e-6:
        raise ValueError("Volume or units mismatch")
    save(root / "quality.json", quality)
    passage_view(root)
    run(
        ["foamToVTK", "-constant", "-time", "constant", "-no-fields", "-name", "meshVTK"],
        case,
        "log.foamToVTK.mesh",
    )
    if not args.solve:
        stage("checked")
        return
    review('solve', f"checkMesh 通过 · {mesh['cells']} 单元 · 入口 −X {ends['inlet']} 面 · 出口 +X {ends['outlet']} 面。启动 {args.iterations} 步试算？",
           case / "system", case / "constant", case / "0", step, root / 'mesh.npz', case / 'pilot.json')
    stage("solve")
    with (case / "log.rhoPimpleFoam").open("w") as stream:
        proc = subprocess.Popen(
            ["nice", "-n", "12", "rhoPimpleFoam"], cwd=case, stdout=stream, stderr=subprocess.STDOUT
        )
        try:
            while proc.poll() is None:
                monitor(case, root)
                stage("solve")
                time.sleep(4)
            if proc.returncode:
                raise RuntimeError("See log.rhoPimpleFoam")
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait()
    monitor(case, root, True)
    with np.load(root / "mesh.npz") as m:
        write_mach(
            case / str(args.iterations), m, json.loads((case / "pilot.json").read_text())["omega"]
        )
    run(["foamToVTK", "-latestTime", "-fields", "(MaRel T U p)"], case, "log.foamToVTK")
    stage("complete")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument(
        "--visible", action="store_true", help="Open a new FreeCAD window and use its actual STEP"
    )
    parser.add_argument("--guided", action="store_true", help="Require local confirmation before each handoff")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--cad-only", action="store_true", help="Stop after verified STEP import without OpenFOAM")
    mode.add_argument("--solve", action="store_true")
    parser.add_argument("--iterations", type=int, default=500)
    args = parser.parse_args()
    if args.guided and not args.visible:
        parser.error("Use --visible with --guided to review the FreeCAD steps")
    if not 10 <= args.iterations <= 2000 or args.iterations % (50 if args.iterations >= 500 else 10):
        parser.error("Use 10-step increments below 500, then 50-step increments, maximum 2000.")
    if not args.cad_only and os.environ.get("WM_PROJECT_VERSION", "").strip("v") != "2606":
        parser.error("Source stock OpenFOAM v2606 first")
    root = args.directory.resolve()
    root.mkdir(parents=True, exist_ok=False)
    try:
        main(args, root)
    except ReviewStopped as exc:
        save(root / "status.json", dict(stage="stopped", iterations=args.iterations, updated=time.time(), prompt=str(exc)))
        print("Stopped by reviewer. Existing outputs retained.")
        sys.exit(2)
    except BaseException as exc:
        previous = json.loads((root / 'status.json').read_text()) if (root / 'status.json').is_file() else {}
        save(root / "status.json", dict(stage="failed", failed_at=previous.get('stage'), reason=str(exc)[:240],
                                         iterations=args.iterations, updated=time.time()))
        raise
