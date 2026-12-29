#!/usr/bin/env python3
"""Publish a full-resolution native mesh boundary or its saved mesher input."""

import argparse
import os
from pathlib import Path
import shutil
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory

import pyvista as pv
import trimesh
from vtkmodules.vtkIOGeometry import vtkOpenFOAMReader

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "core"))
from native_geometry_preview import PREVIEW_MAX_BYTES, mesher_input_preview_path, native_mesh_files, preview_path


def read_boundary(case, expected):
    with TemporaryDirectory(prefix="workbench-native-surface-") as temporary:
        scratch = Path(temporary)
        mesh = scratch / "constant" / "polyMesh"
        mesh.mkdir(parents=True)
        (scratch / "0").mkdir()
        marker = scratch / "case.foam"
        marker.touch()
        for source in native_mesh_files(case):
            shutil.copy2(source, mesh / source.name)
        if preview_path(case) != expected:
            raise ValueError("The native mesh changed while staging its surface")
        reader = vtkOpenFOAMReader()
        reader.SetFileName(str(marker))
        reader.SetListTimeStepsByControlDict(False)
        reader.UpdateInformation()
        reader.DisableAllPatchArrays()
        for i in range(reader.GetNumberOfPatchArrays()):
            name = reader.GetPatchArrayName(i)
            if name.startswith("patch/"):
                reader.SetPatchArrayStatus(name, True)
        reader.Update()
        blocks = pv.wrap(reader.GetOutput())
        if "boundary" not in blocks.keys():
            raise ValueError("No readable single-region native mesh boundary")
        return blocks["boundary"]


def read_mesher_input(directory):
    surfaces = sorted(path for path in directory.iterdir() if path.is_file() and path.suffix.lower() in {".obj", ".stl"})
    if not surfaces or len({path.stem for path in surfaces}) != len(surfaces):
        raise ValueError("Provide the mesher's OBJ or STL surfaces with unique patch names")
    for path in surfaces:
        yield path.stem, pv.read(path)


def build(case, expected_name=None, *, mesher_input=None):
    resolve_target = mesher_input_preview_path if mesher_input else preview_path
    target = resolve_target(case)
    if target is None:
        raise ValueError("The Case has no complete single-region native polyMesh")
    if expected_name and target.name != expected_name:
        raise ValueError("The requested native mesh version is stale")
    if not target.parent.resolve().is_relative_to(case):
        raise ValueError("The preview directory escapes its Case")
    scene = trimesh.Scene()
    if mesher_input:
        scene.metadata["workbenchGeometrySource"] = "mesher-input"
        patches = read_mesher_input(mesher_input)
    else:
        boundary = read_boundary(case, target)
        patches = ((name, boundary[name]) for name in boundary.keys())
    for name, patch in patches:
        poly = patch.triangulate(pass_verts=False, pass_lines=False)
        if not poly.n_cells:
            continue
        surface = trimesh.Trimesh(vertices=poly.points, faces=poly.faces.reshape(-1, 4)[:, 1:], process=False)
        scene.add_geometry(surface, geom_name=name, node_name=name)
    if not scene.geometry:
        raise ValueError("There are no nonempty boundary patches to display")
    data = scene.export(file_type="glb", include_normals=False)
    if len(data) > PREVIEW_MAX_BYTES:
        raise ValueError(f"Overview exceeds {PREVIEW_MAX_BYTES} bytes")
    if resolve_target(case) != target or not target.parent.resolve().is_relative_to(case):
        raise ValueError("The native mesh changed while building its overview")
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, delete=False) as temporary:
        pending = Path(temporary.name)
        try:
            temporary.write(data)
            temporary.close()
            os.replace(pending, target)
        finally:
            pending.unlink(missing_ok=True)
    return target, len(data), len(scene.geometry)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("--expected")
    parser.add_argument("--mesher-input", type=Path, help="Directory containing the exact source surfaces used to generate this mesh")
    args = parser.parse_args()
    path, size, count = build(args.case.resolve(), args.expected, mesher_input=args.mesher_input)
    print(f"{path} {size} bytes {count} patches")
