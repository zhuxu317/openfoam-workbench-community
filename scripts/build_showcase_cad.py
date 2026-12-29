#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

import FreeCAD as App
import Import
import MeshPart
import Part


def _name(value: str, fallback: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", value).strip("_")
    if not cleaned or not cleaned[0].isalpha():
        cleaned = fallback
    return cleaned[:72]


def _vector_metres(values: list[float]):
    return App.Vector(*(float(value) * 1000.0 for value in values))


def _build_box(item: dict):
    size = [float(value) for value in item["size_m"]]
    if len(size) != 3 or any(value <= 0 for value in size):
        raise ValueError(f"{item['name']}: size_m must contain three positive values")
    return Part.makeBox(*(value * 1000.0 for value in size), _vector_metres(item["origin_m"]))


def _build_extrusion(item: dict):
    points = item["polygon_m"]
    if len(points) < 3:
        raise ValueError(f"{item['name']}: polygon_m needs at least three points")
    z0 = float(item.get("z0_m", 0.0))
    height = float(item["height_m"])
    if height <= 0:
        raise ValueError(f"{item['name']}: height_m must be positive")
    vectors = [App.Vector(float(x) * 1000.0, float(y) * 1000.0, z0 * 1000.0) for x, y in points]
    vectors.append(vectors[0])
    face = Part.Face(Part.makePolygon(vectors))
    if face.isNull() or not face.isValid() or face.Area <= 0:
        raise ValueError(f"{item['name']}: polygon does not form a valid planar face")
    return face.extrude(App.Vector(0, 0, height * 1000.0))


def _scale_to_metres(shape):
    matrix = App.Matrix()
    matrix.A11 = 0.001
    matrix.A22 = 0.001
    matrix.A33 = 0.001
    return shape.transformGeometry(matrix)


def build(spec_path: Path, output: Path) -> dict:
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    if spec.get("schema_version") != 1:
        raise ValueError("unsupported showcase CAD schema")
    output.mkdir(parents=True, exist_ok=True)
    document = App.newDocument(_name(spec.get("document_name", "ShowcaseCad"), "ShowcaseCad"))
    group = document.addObject("App::Part", "SourceFeatures")
    group.Label = "Source Features"
    shapes = []
    records = []
    for index, item in enumerate(spec.get("objects", []), 1):
        kind = item.get("kind")
        if kind == "box":
            shape = _build_box(item)
        elif kind == "extrusion":
            shape = _build_extrusion(item)
        else:
            raise ValueError(f"unsupported showcase CAD object kind: {kind}")
        if shape.isNull() or not shape.isValid() or not shape.isClosed() or shape.Volume <= 0:
            raise ValueError(f"{item.get('name', index)}: generated shape is not a valid closed solid")
        name = _name(str(item.get("name") or f"Feature_{index:03d}"), f"Feature_{index:03d}")
        feature = document.addObject("Part::Feature", name)
        feature.Label = str(item.get("label") or item.get("name") or name)
        feature.Shape = shape
        feature.Visibility = False
        group.addObject(feature)
        shapes.append(shape)
        records.append({
            "name": name,
            "label": feature.Label,
            "kind": kind,
            "valid": bool(shape.isValid()),
            "closed": bool(shape.isClosed()),
            "volume_m3": float(shape.Volume) * 1.0e-9,
        })
    if not shapes:
        raise ValueError("showcase CAD spec contains no objects")
    assembly = document.addObject("Part::Feature", _name(spec.get("assembly_name", "CadAssembly"), "CadAssembly"))
    assembly.Label = str(spec.get("assembly_label") or assembly.Name)
    assembly.Shape = Part.makeCompound(shapes)
    assembly.addProperty("App::PropertyString", "SourceKind", "CFD Provenance")
    assembly.SourceKind = str(spec.get("source_kind") or "derived_cad")
    assembly.Visibility = True
    document.recompute()
    if assembly.Shape.isNull() or not assembly.Shape.isValid():
        raise ValueError("CAD assembly is invalid after recompute")
    document.saveAs(str(output / "model.FCStd"))
    Import.export([assembly], str(output / "model.step"))
    metre_shape = _scale_to_metres(assembly.Shape)
    mesh = MeshPart.meshFromShape(
        Shape=metre_shape,
        LinearDeflection=float(spec.get("linear_deflection_m", 0.02)),
        AngularDeflection=float(spec.get("angular_deflection_rad", 0.35)),
        Relative=False,
    )
    mesh.write(str(output / "model.stl"))
    bounds = assembly.Shape.BoundBox
    report = {
        "schema_version": 1,
        "document_recompute": True,
        "assembly_name": assembly.Name,
        "assembly_label": assembly.Label,
        "source_kind": assembly.SourceKind,
        "object_count": len(records),
        "solid_count": len(assembly.Shape.Solids),
        "shape_valid": bool(assembly.Shape.isValid()),
        "bounds_m": [
            [bounds.XMin * 0.001, bounds.YMin * 0.001, bounds.ZMin * 0.001],
            [bounds.XMax * 0.001, bounds.YMax * 0.001, bounds.ZMax * 0.001],
        ],
        "volume_m3": sum(record["volume_m3"] for record in records),
        "triangle_count": int(mesh.CountFacets),
        "objects": records,
    }
    (output / "cad-validation.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    App.closeDocument(document.Name)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Build bounded CAD assets for Workbench showcase demos")
    parser.add_argument("--spec", type=Path, default=os.environ.get("PREPFOAM_SHOWCASE_CAD_SPEC"))
    parser.add_argument("--output", type=Path, default=os.environ.get("PREPFOAM_SHOWCASE_CAD_OUTPUT"))
    args, unknown = parser.parse_known_args()
    unexpected = [
        value for value in unknown
        if value != "--pass" and Path(value).name != Path(__file__).name
    ]
    if unexpected:
        parser.error(f"unrecognized arguments: {' '.join(unexpected)}")
    if args.spec is None or args.output is None:
        parser.error("spec and output are required")
    try:
        report = build(args.spec.resolve(), args.output.resolve())
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))
        return 2
    print(json.dumps({"ok": True, "report": report}))
    return 0


raise SystemExit(main())
