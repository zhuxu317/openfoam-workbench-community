"""Mesh the actual imported STEP in mm. Match periodic triangles before conversion to metres."""

import hashlib
import json
import math
from pathlib import Path
import sys

import gmsh
import numpy as np
from scipy.spatial import cKDTree
from profiles import GAP, PITCH, STATIONS

ROT = math.radians(PITCH)
C, S = math.cos(ROT), math.sin(ROT)
RX = np.array([[1, 0, 0], [0, C, -S], [0, S, C]])
PATCHES = ("inlet", "outlet", "hub", "casing", "blade", "tip", "periodicLow", "periodicHigh")


def classify(model):
    groups = {label: [] for label in PATCHES}
    for dim, face in model.getEntities(2):
        x, y, z = model.occ.getCenterOfMass(dim, face)
        xmin, _, _, xmax, _, _ = model.getBoundingBox(dim, face)
        if abs(x - STATIONS[0]) < 1e-4:
            label = "inlet"
        elif abs(x - STATIONS[-1]) < 1e-4:
            label = "outlet"
        elif xmin < STATIONS[0] + 0.01 and xmax > STATIONS[-1] - 0.01:
            if y < 200:
                label = "hub"
            elif y > 232:
                label = "casing"
            else:
                label = "periodicLow" if z < 0 else "periodicHigh"
        else:
            label = "tip" if y > 232 else "blade"
        groups[label].append(face)
    if any(len(tags) != (2 if k == "blade" else 1) for k, tags in groups.items()):
        raise ValueError(f"Unexpected passage topology {groups}")
    return groups


def match_faces(m, groups, manifest):
    (body,) = manifest["bodies"]
    faces = {face["face_id"]: face for face in body["faces"]}
    assigned = {}
    for name, tags in groups.items():
        assigned[name] = []
        for tag in tags:
            center = np.array(m.occ.getCenterOfMass(2, tag)) / 1000
            area = m.occ.getMass(2, tag) / 1e6
            matches = [
                key
                for key, face in faces.items()
                if np.linalg.norm(center - face["centroid_m"]) < 1e-7
                and abs(area / face["area_m2"] - 1) < 1e-5
            ]
            if len(matches) != 1:
                raise ValueError(f"Cannot identify {name} in the imported revision")
            assigned[name].append(matches[0])
            del faces[matches[0]]
    if faces:
        raise ValueError("Unmapped CAD faces")
    return assigned


def mesh(step, out, size=3.6, tip=0.48):
    m = gmsh.model
    m.occ.importShapes(str(step))
    m.occ.synchronize()
    volumes = m.getEntities(3)
    if len(volumes) != 1:
        raise ValueError("Expected one passage")
    fluid_volume = m.occ.getMass(*volumes[0])
    groups = classify(m)
    face_ids = match_faces(m, groups, json.loads((step.parents[1] / "manifest.json").read_text()))
    for name, faces in groups.items():
        m.addPhysicalGroup(2, faces, name=name)
    m.addPhysicalGroup(3, [volumes[0][1]], name="rotor")
    a = np.eye(4)
    a[:3, :3] = RX
    m.mesh.setPeriodic(2, groups["periodicHigh"], groups["periodicLow"], a.ravel())
    for key, value in {
        "MeshSizeExtendFromBoundary": 0,
        "MeshSizeFromCurvature": 0,
        "MeshSizeFromPoints": 0,
        "Optimize": 1,
        "OptimizeThreshold": 0.42,
        "MaxNumThreads3D": 1,
        "Algorithm": 6,
    }.items():
        gmsh.option.setNumber("Mesh." + key, value)
    gmsh.option.setNumber("General.NumThreads", 1)
    field = m.mesh.field
    for i, (label, h, extent) in enumerate([("blade", 1.4, 7), ("tip", tip, 5)]):
        dist, threshold = 2 * i + 1, 2 * i + 2
        field.add("Distance", dist)
        field.setNumbers(dist, "FacesList", groups[label])
        field.setNumber(dist, "Sampling", 120)
        field.add("Threshold", threshold)
        for key, v in dict(
            InField=dist, SizeMin=h, SizeMax=size, DistMin=h * 1.8, DistMax=extent
        ).items():
            field.setNumber(threshold, key, v)
    field.add("Min", 5)
    field.setNumbers(5, "FieldsList", [2, 4])
    field.setAsBackgroundMesh(5)
    m.mesh.generate(3)
    m.mesh.optimize("Netgen")
    ids, xyz, _ = m.mesh.getNodes()
    xyz = xyz.reshape(-1, 3)
    lookup = np.full(int(ids.max()) + 1, -1, dtype=int)
    lookup[ids] = np.arange(len(ids))
    patches = {
        label: np.vstack([lookup[m.mesh.getElementsByType(2, tag)[1]].reshape(-1, 3) for tag in tags])
        for label, tags in groups.items()
    }
    low, high = patches["periodicLow"], patches["periodicHigh"]
    err, order = cKDTree(xyz[high].mean(1)).query(xyz[low].mean(1) @ RX.T)
    if len(high) != len(low) or len(set(order)) != len(low) or err.max() > 1e-4:
        raise ValueError(f"Unpaired periodic faces {len(low)} / {len(high)} / {err.max()}")
    patches["periodicHigh"] = high[order]
    err = (
        np.linalg.norm((xyz[low] @ RX.T)[:, :, None, :] - xyz[high[order]][:, None, :, :], axis=-1)
        .min(2)
        .max()
    )
    if err > 1e-4:
        raise ValueError("Rotated triangle mismatch")
    cells = lookup[m.mesh.getElementsByType(4)[1]].reshape(-1, 4)
    det = np.linalg.det(xyz[cells[:, 1:]] - xyz[cells[:, :1]])
    if det.min() <= 0 or abs(det.sum() / 6 / fluid_volume - 1) > 0.01:
        raise ValueError("Nonpositive cells or volume mismatch")
    tip_nodes = np.unique(patches["tip"])
    casing_nodes = np.unique(patches["casing"])
    clearance = cKDTree(xyz[casing_nodes]).query(xyz[tip_nodes])[0].min()
    if not GAP * 0.6 < clearance < GAP * 1.4:
        raise ValueError(f"Tip gap check failed {clearance}")
    info = dict(
        step_sha256=hashlib.sha256(step.read_bytes()).hexdigest(),
        cells=len(cells),
        nodes=len(ids),
        mm3=float(det.sum() / 6),
        cad_mm3=fluid_volume,
        pair_error_mm=float(err),
        nearest_tip_node_mm=float(clearance),
        patches={k: len(v) for k, v in patches.items()},
        surfaces=groups,
        workbench_faces=face_ids,
        gmsh=gmsh.__version__,
    )
    print(info, flush=True)
    np.savez_compressed(out / "mesh.npz", points=xyz, cells=cells, **patches)
    (out / "mesh.json").write_text(json.dumps(info, indent=2))


if __name__ == "__main__":
    gmsh.initialize()
    try:
        mesh(Path(sys.argv[1]), Path(sys.argv[2]), *map(float, sys.argv[3:]))
    finally:
        gmsh.finalize()
