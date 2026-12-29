"""Isolated handoff to Workbench's FreeCAD revision service, without publishing a new route."""

import hashlib
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
NAME = "Rotor37"


def isolate(root):
    sys.path.insert(0, str(REPO / "backend"))
    os.environ.update(
        PREPFOAM_CASES_ROOT=str(root / "cases"),
        PREPFOAM_VIZ_PYTHON=sys.executable,
        PREPFOAM_PLUGIN_DB=str(root / "plugin.sqlite3"),
        PREPFOAM_JOB_DB=str(root / "jobs.sqlite3"),
        PREPFOAM_AGENT_STATE_DIR=str(root / "agent"),
        PREPFOAM_FREECAD_CMD=str(HERE / "freecad-mac"),
        PREPFOAM_FREECAD_LINEAR_DEFLECTION="0.000035",
    )


def passage_view(root):
    """The imported fluid solid is already the domain. Drop the obstacle padding."""
    import numpy as np

    case = root / "cases" / NAME
    path = case / ".viscfd_metadata.json"
    metadata = json.loads(path.read_text())
    mesh = json.loads((root / "mesh.json").read_text())
    exchange = json.loads((root / "exchange.json").read_text())
    if (
        not (root / "quality.json").exists()
        or exchange["revision"] != metadata["freecad"]["revision_id"]
        or exchange["step_sha256"] != mesh["step_sha256"]
    ):
        raise ValueError("Mesh and CAD evidence do not match")
    geometry = metadata["workflow"]["geometry"]
    params = geometry["params"]
    with np.load(root / "mesh.npz") as m:
        xyz = m["points"] * 0.001
    bounds = dict(min=xyz.min(0).tolist(), max=xyz.max(0).tolist())
    geometry.update(
        nodes=mesh["nodes"],
        tets=mesh["cells"],
        patches=list(mesh["patches"]),
        domain=np.ptp(xyz, axis=0).tolist(),
        mesh_kind="imported-polyMesh",
    )
    params.update(
        domain_bounds=bounds,
        mesh_pending=False,
        pad_xy=0,
        pad_z_bottom=0,
        pad_z_top=0,
        mesh_backend="gmsh",
        rotor37_faces=mesh["workbench_faces"],
    )
    temp = path.with_suffix(".part")
    temp.write_text(json.dumps(metadata, indent=2))
    temp.replace(path)


def ingest(root):
    isolate(root)
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from api import freecad

    step = root / "cad/Fluid.step"
    original = json.loads((root / "cad/cad.json").read_text())
    case = root / "cases" / NAME
    if case.exists():
        raise FileExistsError(case)
    app = FastAPI()
    app.include_router(freecad.router)
    with TestClient(app) as client:
        response = client.post(
            "/freecad/import",
            data={"case_name": NAME},
            files={"file": (step.name, step.read_bytes(), "application/octet-stream")},
        )
        if response.status_code != 200:
            raise RuntimeError(response.text[:2000])
    if Path(response.json()["case_path"]) != case:
        raise ValueError("Unexpected case path")
    source = case / ".prepfoam/freecad/source" / step.name
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    manifest = json.loads((source.parents[1] / "manifest.json").read_text())
    (body,) = manifest["bodies"]
    mm3 = body["volume_m3"] * 1.0e9
    if (
        digest != original["sha256"]
        or abs(mm3 / original["fluid_mm3"] - 1) > 1e-4
        or len(body["faces"]) != original["faces"]
    ):
        raise ValueError("Workbench source, volume or topology mismatch")
    rev = json.loads((case / ".viscfd_metadata.json").read_text())["freecad"]["revision_id"]
    record = dict(revision=rev, step_sha256=digest, mm3=mm3, faces=len(body["faces"]),
                  face_ids=[face["face_id"] for face in body["faces"]])
    temp = root / "exchange.part"
    temp.write_text(json.dumps(record, indent=2))
    temp.replace(root / "exchange.json")
    print(record)


if __name__ == "__main__":
    ingest(Path(sys.argv[1]).resolve())
