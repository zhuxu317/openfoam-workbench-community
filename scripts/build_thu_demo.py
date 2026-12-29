#!/usr/bin/env python3
"""Build a NEW geometry-only teaching Case from a reviewed THU scene."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import re
import shutil
import sys

import numpy as np
import trimesh

from build_showcase_demos import (
    CASES, ROOT, SNAPPY_SETUP, SNAPPY_RUN, V2306_BASHRC,
    check_basic_mesh, clean_mesh, compile_scad, export_mesh_vtk,
    geometry_asset, last_json, persist_case, planar_inspection_body,
    points_in_ring, raster_solid, regularize_diagonal_contacts, render_case,
    run, sha256, write_binary_stl, write_json,
)


def footprint_code(rings):
    shapes = ["polygon(points=" + json.dumps(ring, separators=(",", ":")) + ");" for ring in rings]
    return "difference(){" + "".join(shapes) + "}"


def building_code(item):
    name = item["name"]
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name):
        raise ValueError("invalid stable OpenSCAD module name")
    rings = item["rings_m"]
    shape = footprint_code(rings)
    height = float(item["height_m"])
    details = item["details"]
    points = np.asarray(rings[0])
    lo, hi = points.min(axis=0), points.max(axis=0)
    center = (lo + hi) / 2
    if name == "Tsinghua_Auditorium":
        body, drum, radius, rise = [float(details[key]) for key in ("body_height_m", "drum_height_m", "dome_radius_m", "dome_rise_m")]
        if abs(body + drum + rise - height) > 1e-8:
            raise ValueError("Auditorium body + drum + dome must preserve reported total height")
        core = f"""union(){{
  linear_extrude(height={body}) {shape}
  translate([{center[0]},{center[1]},{body - 0.01}]) cylinder(h={drum + 0.01},r={radius},$fn=48);
  translate([{center[0]},{center[1]},{body + drum}]) intersection(){{
    scale([1,1,{rise / radius}]) sphere(r={radius},$fn=48);
    translate([-{radius + 1},-{radius + 1},-0.01]) cube([{2 * radius + 2},{2 * radius + 2},{rise + 1}]);
  }}
}}"""
    elif name == "Second_Gate":
        edge = points[2] - points[1]
        width = float(np.linalg.norm(edge))
        direction = edge / width
        normal = np.array([-direction[1], direction[0]])
        depth = float(np.ptp(points @ normal))
        angle = math.degrees(math.atan2(direction[1], direction[0]))
        opening = width * float(details["opening_width_fraction"])
        spring = float(details["opening_spring_m"])
        core = f"""translate([{center[0]},{center[1]},0]) rotate([0,0,{angle}]) difference(){{
  translate([-{width / 2},-{depth / 2},0]) cube([{width},{depth},{height}]);
  for(x=[-{width * 0.31},0,{width * 0.31}]) {{
    translate([x-{opening / 2},-{depth},-0.1]) cube([{opening},{depth * 2},{spring + 0.1}]);
    translate([x,0,{spring}]) rotate([90,0,0]) cylinder(h={depth * 2},r={opening / 2},center=true,$fn=24);
  }}
}}"""
    else:
        core = f"linear_extrude(height={height}) {shape}"
    return f"// Metres. Source {item['id']}; height status: {item['height_status']}.\nmodule {name}() {{\n{core}\n}}\n{name}();\n"


def ground_assets(scene, output, bounds):
    settings = scene["parameters"]["mesh"]
    margin = settings["context_margin_m"]
    lo, hi = bounds[0, :2] - margin, bounds[1, :2] + margin
    if "ground_bounds_m" in settings:
        extent = np.asarray(settings["ground_bounds_m"], dtype=float)
        if extent.shape != (2, 2) or not np.isfinite(extent).all() or np.any(extent[0] >= extent[1]):
            raise ValueError("ground_bounds_m must be finite increasing XY bounds")
        if np.any(extent[0] > bounds[0, :2]) or np.any(extent[1] < bounds[1, :2]):
            raise ValueError("ground_bounds_m must contain all selected buildings")
        lo, hi = extent
    resolution = settings["ground_raster_m"]
    xs = np.linspace(lo[0], hi[0], math.ceil((hi[0] - lo[0]) / resolution) + 1)
    ys = np.linspace(lo[1], hi[1], math.ceil((hi[1] - lo[1]) / resolution) + 1)
    xx, yy = np.meshgrid((xs[:-1] + xs[1:]) / 2, (ys[:-1] + ys[1:]) / 2)
    points = np.column_stack([xx.ravel(), yy.ravel()])
    classes = np.zeros(len(points), dtype=np.uint8)
    used = []
    for item in scene["landcover"]:
        tags = item["tags"]
        value = 4 if tags.get("leisure") in ("playground", "pitch", "track") else 3 if tags.get("natural") == "water" else 2 if tags.get("landuse") in ("grass", "forest", "meadow") or tags.get("leisure") in ("garden", "park") else 1 if tags.get("landuse") in ("commercial", "retail") else 0
        if not value:
            continue
        mask = points_in_ring(points, np.asarray(item["rings_m"][0]))
        for ring in item["rings_m"][1:]:
            mask &= ~points_in_ring(points, np.asarray(ring))
        classes[mask & (classes <= value)] = value
        used.append({"id": item["id"], "class": value})
    grid, regularized = regularize_diagonal_contacts(classes.reshape(xx.shape))
    assets = []
    for value, name in enumerate(("Ground_General", "Ground_Hardscape", "Ground_Green", "Ground_Water", "Ground_Recreation")):
        mask = grid == value
        if not mask.any():
            continue
        mesh = clean_mesh(raster_solid(mask, xs, ys, -2, 0))
        if not mesh.is_watertight or not mesh.is_winding_consistent or mesh.volume <= 0:
            raise ValueError(f"Invalid ground solid {name}")
        target = output / (name + ".stl")
        write_binary_stl(mesh, target)
        assets.append(geometry_asset(name, target, name.replace("_", " "), "osm_landcover",
                                     source_id="thu_ground", source_label="OSM ground classification", source_provider="imported_cad"))
    return assets, {"bounds_m": [lo.tolist(), hi.tolist()], "source_records": used,
                    "raster_cell_m": [float(xs[1] - xs[0]), float(ys[1] - ys[0])], "regularized_cells": regularized,
                    "limitations": ["Only tagged polygon landcover; unknown ground remains general land.",
                                    "Road centerlines are not converted to measured road widths.",
                                    "Flat ground and no resolved tree canopy or water flow."]}


def build_geometry(scene_path, target):
    scene = json.loads(scene_path.read_text())
    target.mkdir(parents=True, exist_ok=False)
    source = target / "source"
    source.mkdir()
    shutil.copy2(scene_path, source / "scene.json")
    write_json(target / "THU_BUILD_STATE.json", {"builder": "thu-v1", "stage": "geometry_started", "scene_sha256": sha256(scene_path)})
    assets, validations, all_bounds = [], [], []
    for index, item in enumerate(scene["buildings"]):
        output = source / item["name"]
        path, validation = compile_scad(building_code(item), output)
        named = output / (item["name"] + ".stl")
        shutil.copy2(path, named)
        shutil.copy2(output / "model.scad", named.with_suffix(".scad"))
        faces_dir = output / "faces"
        faces_dir.mkdir()
        # Curved landmark tessellations remain one selectable Body, not thousands of fake CAD faces.
        body = None if item["name"] in ("Tsinghua_Auditorium", "Second_Gate") else planar_inspection_body(named, item["name"], faces_dir)
        assets.append(geometry_asset(item["name"], named, item["label"], "openscad", source_id="thu_buildings",
                                     source_label="THU campus.scad", source_provider="openscad", body=body, face_root=str(faces_dir)))
        validations.append({"name": item["name"], "source_id": item["id"], **validation})
        all_bounds.append(validation["bounds_m"])
        print(f"[THU geometry {index + 1}/{len(scene['buildings'])}] {item['name']} validated", flush=True)
    bounds = np.asarray(all_bounds)
    bounds = np.array([bounds[:, 0, :].min(axis=0), bounds[:, 1, :].max(axis=0)])
    grounds, ground_report = ground_assets(scene, source, bounds)
    assets.extend(grounds)
    report = {"source_scene_sha256": sha256(scene_path), "source_pack": "database/Demo/THU",
              "dimension_evidence": scene["dimension_evidence"], "buildings": validations,
              "ground": ground_report, "solver_started": False,
              "limitations": ["Illustrative heights except explicit source records; no survey or wind validation.",
                              "Old school and context roofs simplified to flat extrusions in this first CAD pass.",
                              "Auditorium body/drum/dome and gate openings are source-inspired estimates."]}
    write_json(target / "THU_ASSETS.json", {"surfaces": [{**asset, "path": str(asset["path"])} for asset in assets], "report": report})
    write_json(target / "THU_BUILD_STATE.json", {"builder": "thu-v1", "stage": "geometry_validated", "scene_sha256": sha256(scene_path)})


def mesh_and_publish(target):
    state = json.loads((target / "THU_BUILD_STATE.json").read_text())
    if state.get("builder") != "thu-v1" or state.get("stage") != "geometry_validated" or (target / "constant" / "polyMesh").exists():
        raise ValueError("Meshing requires this builder's new unmeshed validated geometry")
    scene = json.loads((target / "source" / "scene.json").read_text())
    saved = json.loads((target / "THU_ASSETS.json").read_text())
    surfaces, report = saved["surfaces"], saved["report"]
    settings = scene["parameters"]["mesh"]
    levels = {surface["name"]: [settings["ground_level"] if surface["name"].startswith("Ground_") else settings["building_level"]] * 2 for surface in surfaces}
    for name in ("Tsinghua_Auditorium", "Old_Tsinghua_School"):
        levels[name] = [settings["landmark_level"]] * 2
    levels["Second_Gate"] = [settings["gate_level"]] * 2
    command = [sys.executable, str(SNAPPY_SETUP), "--dst", str(target), "--pad-xy", "0", "--pad-z-bottom", "0",
               "--pad-z-top", str(settings["top_clearance_m"]), "--cell-size", str(settings["base_cell_m"]),
               "--mesh-strategy", "draft", "--surf-lo", "2", "--surf-hi", "2", "--surface-levels-json", json.dumps(levels),
               "--min-refinement-cells", "20", "--n-cells-between-levels", "3", "--surface-snap", "on",
               "--location-in-mesh", "0", "0", "60"]
    for surface in surfaces:
        command.extend(["--stl", surface["name"] + "=" + surface["path"]])
    setup = last_json(run(command, timeout=300).stdout)
    quality = last_json(run([sys.executable, str(SNAPPY_RUN), "--case", str(target), "--nproc", str(settings["nproc"]),
                             "--check-mode", "full", "--bashrc", str(V2306_BASHRC)], timeout=1800).stdout)
    ordinary = check_basic_mesh(target)
    quality["strict_mesh_ok"] = "Mesh OK." in (target / "log.checkMesh").read_text()
    mesh_report = {"setup": setup, "quality": quality, "ordinary_check": ordinary, "requested_levels": levels}
    write_json(target / "THU_MESH_REPORT.json", mesh_report)
    export_mesh_vtk(target)
    preview = render_case(target)
    lo, hi = np.asarray(report["ground"]["bounds_m"])
    width, depth = hi - lo
    code = f"translate([{lo[0]-2},{lo[1]-2},0.2]) difference(){{cube([{width+4},{depth+4},0.2]);translate([0.5,0.5,-0.1])cube([{width+3},{depth+3},0.4]);}}"
    auxiliary, _ = compile_scad(code, target / "source" / "guide")
    shutil.copy2(auxiliary.with_suffix(".scad"), auxiliary.with_name("auxiliary.scad"))
    persist_case("urban-heatwave-campus", target, surfaces, report, mesh_report, preview, auxiliary, case_name=target.name)
    metadata_path = target / ".viscfd_metadata.json"
    metadata = json.loads(metadata_path.read_text())
    title = scene["parameters"].get("title", "Tsinghua Historic Campus · Workbench Tutorial (illustrative)")
    metadata["demo"].update({"title": title, "source_pack": "database/Demo/THU", "tutorial_origin": "workbench_authored", "solver_started": False})
    metadata["workflow"]["solverConfig"].update({"application": "simpleFoam", "simulation_type": "External Aerodynamics"})
    params = metadata["workflow"]["geometry"]["params"]
    params["source_directory"] = "database/Demo/THU"
    landmark_names = {item["name"] for item in scene["buildings"] if item["details"]}
    modules = params["modules"]
    for module in modules:
        if not module.get("display_only"):
            module["source_label"] = module["label"]
    metadata["workflow"]["geometryGroups"] = [
        {"group_id": "thu:" + key, "name": label, "entity_kind": "body",
         "member_ids": sorted(module["entity_id"] for module in modules if predicate(module))}
        for key, label, predicate in (
            ("landmarks", "Historic landmarks", lambda module: module["name"] in landmark_names),
            ("context", "Surrounding buildings", lambda module: module["name"].startswith("Building_")),
            ("ground_general", "General ground", lambda module: module["name"] == "Ground_General"),
            ("ground_green", "Grass and gardens", lambda module: module["name"] == "Ground_Green"),
            ("ground_water", "Water surfaces", lambda module: module["name"] == "Ground_Water"),
            ("ground_recreation", "Recreation ground", lambda module: module["name"] == "Ground_Recreation"),
        )
    ]
    metadata["workflow"]["geometryGroups"] = [group for group in metadata["workflow"]["geometryGroups"] if group["member_ids"]]
    programs = [Path(surface["path"]).with_suffix(".scad").read_text().removesuffix(surface["name"] + "();\n") for surface in surfaces if surface["source_kind"] == "openscad"]
    (target / "campus.scad").write_text("\n".join(programs) + "\n" + "\n".join(item["name"] + "();" for item in scene["buildings"]))
    params["scad_reference_path"] = str(target / "campus.scad")
    write_json(metadata_path, metadata)
    demo_report = json.loads((target / "DEMO_BUILD_REPORT.json").read_text())
    demo_report.update({"demo": "thu-historic-campus", "title": title, "tutorial_origin": "workbench_authored"})
    write_json(target / "DEMO_BUILD_REPORT.json", demo_report)
    (target / ".viscfd_mesh_kind").write_text("snappyHexMesh\n")
    write_json(target / "THU_BUILD_STATE.json", {**state, "stage": "mesh_and_metadata_generated", "solver_started": False})
    print(json.dumps({"case": str(target), "ordinary": ordinary, "strict_mesh_ok": quality["strict_mesh_ok"]}), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scene", type=Path)
    parser.add_argument("--case-name", required=True)
    parser.add_argument("--mesh", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"showcase_thu_[a-zA-Z0-9_]+", args.case_name):
        raise ValueError("Use a new showcase_thu_ case name, no paths")
    target = CASES / args.case_name
    if args.mesh:
        mesh_and_publish(target)
    else:
        if not args.scene:
            parser.error("--scene required for initial geometry build")
        build_geometry(args.scene, target)


if __name__ == "__main__":
    main()
