#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pyvista as pv
import trimesh
from PIL import Image

from showcase_geometry_inspection import data_center_inspection_manifest
from build_urban_height_inputs import load_height_inventory, dimension_evidence


ROOT = Path(__file__).resolve().parents[1]
DATABASE = ROOT / "database" / "Demo"
CASES = ROOT / "data" / "cases"
FREECAD_CMD = Path(
    os.environ.get("PREPFOAM_FREECAD_CMD")
    or shutil.which("FreeCADCmd")
    or shutil.which("freecadcmd")
    or Path(os.sys.executable).with_name("FreeCADCmd")
)
FREECAD_BUILDER = ROOT / "scripts" / "build_showcase_cad.py"
FREECAD_WORKER = ROOT / "scripts" / "freecad_worker.py"
OPENSCAD = Path(os.environ.get(
    "PREPFOAM_OPENSCAD_BIN",
    str(ROOT / "tools" / "OpenSCAD-2021.01-x86_64.AppImage"),
))
SNAPPY_SETUP = ROOT / "scripts" / "snappy_setup_freeform.py"
SNAPPY_RUN = ROOT / "scripts" / "snappy_run.py"
PREVIEW_RENDER = ROOT / "scripts" / "preview_render.py"
V2306_BASHRC = Path(os.environ.get(
    "PREPFOAM_V2306_BASHRC",
    str(ROOT / ".workbench-unconfigured/openfoam-v2306/etc/bashrc"),
))
DATA_CENTER_PROJECT = os.environ.get("PREPFOAM_SHOWCASE_DATA_CENTER_PROJECT")



DEMO_ORDER = ("fm-fire", "data-center", "drivaer", "urban-heatwave-campus", "terrain")
CASE_NAMES = {
    "fm-fire": "showcase_fm_cardboard_box_rack_geometry",
    "data-center": "showcase_data_center_ventilation",
    "drivaer": "showcase_drivaer_external_aero",
    "urban-heatwave-campus": "showcase_urban_heatwave_campus",
    "terrain": "showcase_alpine_terrain_wind",
}
LEGACY_CASE_NAMES = {
    "fm-fire": "showcase_fm_battery_rack_geometry",
}
TITLES = {
    "fm-fire": "FM Cardboard Box Rack Fire · Geometry",
    "data-center": "Data Center Ventilation · Geometry",
    "drivaer": "DrivAer External Aerodynamics · Geometry",
    "urban-heatwave-campus": "Urban Heatwave Campus · Geometry",
    "terrain": "Alpine Terrain Wind · Geometry",
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(
    command: list[str],
    *,
    cwd: Path = ROOT,
    timeout: int = 900,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    completed = subprocess.run(
        command,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout,
        env={**os.environ, **(env or {})},
    )
    if completed.returncode:
        raise RuntimeError(
            f"command failed ({completed.returncode}): {' '.join(command)}\n"
            f"stdout:\n{completed.stdout[-3000:]}\nstderr:\n{completed.stderr[-3000:]}"
        )
    return completed


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def last_json(text: str) -> dict:
    starts = [index for index, character in enumerate(text) if character == "{"]
    for start in reversed(starts):
        try:
            value = json.loads(text[start:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    raise ValueError("command did not emit a JSON object")


def clean_mesh(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    mesh.remove_unreferenced_vertices()
    mesh.merge_vertices()
    trimesh.repair.fix_normals(mesh, multibody=True)
    return mesh


def write_binary_stl(mesh: trimesh.Trimesh, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(trimesh.exchange.stl.export_stl(clean_mesh(mesh)))


def box_mesh(origin: tuple[float, float, float], size: tuple[float, float, float]) -> trimesh.Trimesh:
    mesh = trimesh.creation.box(extents=size)
    mesh.apply_translation(np.asarray(origin, dtype=float) + np.asarray(size, dtype=float) / 2.0)
    return mesh


def compile_scad(code: str, output: Path) -> tuple[Path, dict]:
    output.mkdir(parents=True, exist_ok=True)
    source, target = output / "model.scad", output / "model.stl"
    source.write_text(code, encoding="utf-8")
    result = run([str(OPENSCAD), "-o", str(target), str(source)], timeout=900)
    (output / "openscad.log").write_text(result.stdout + result.stderr, encoding="utf-8")
    mesh = trimesh.load_mesh(target, process=True)
    validation = {
        "backend": "openscad", "units": "m", "source_sha256": sha256(source),
        "watertight": bool(mesh.is_watertight), "winding_consistent": bool(mesh.is_winding_consistent),
        "volume_m3": float(mesh.volume), "bounds_m": mesh.bounds.tolist(),
        "triangle_count": len(mesh.faces),
    }
    write_json(output / "geometry-validation.json", validation)
    if not validation["watertight"] or not validation["winding_consistent"] or mesh.volume <= 0:
        raise ValueError(f"OpenSCAD geometry failed closed-surface validation: {source}")
    return target, validation


def planar_inspection_body(path: Path, name: str, output: Path) -> dict:
    mesh = trimesh.load_mesh(path, process=True)
    entity_id = "scad_" + name
    facets = list(mesh.facets)
    covered = {int(index) for facet in facets for index in facet}
    facets.extend(np.asarray([index]) for index in range(len(mesh.faces)) if index not in covered)
    faces = []
    for facet in facets:
        surface = mesh.submesh([facet], append=True, repair=False)
        area = float(surface.area)
        centroid = np.average(surface.triangles_center, weights=surface.area_faces, axis=0)
        normal = np.average(surface.face_normals, weights=surface.area_faces, axis=0)
        signature = np.round(np.concatenate([surface.bounds.ravel(), centroid, normal, [area]]), 7).tolist()
        face_id = entity_id + "_face_" + hashlib.sha256(json.dumps(signature).encode()).hexdigest()[:20]
        target = output / (face_id + ".stl")
        write_binary_stl(surface, target)
        axis = int(np.argmax(np.abs(normal)))
        label = ("West plane", "South plane", "Bottom plane")[axis] if normal[axis] < 0 else ("East plane", "North plane", "Top plane")[axis]
        faces.append({"face_id": face_id, "entity_id": entity_id, "display_name": label,
                      "source_label": "", "name_origin": "inferred", "confidence": 1.0,
                      "surface_type": "Plane", "area_m2": area, "centroid_m": centroid.tolist(),
                      "normal": normal.tolist(), "bbox_min": surface.bounds[0].tolist(),
                      "bbox_max": surface.bounds[1].tolist(), "stl_path": target.name})
    return {"entity_id": entity_id, "name": name, "enabled": True, "faces": sorted(faces, key=lambda item: item["face_id"])}


def build_cad(spec: dict, output: Path, backend: str = "freecad") -> tuple[Path, dict]:
    spec_path = output / "cad-spec.json"
    write_json(spec_path, spec)
    if backend == "openscad":
        lines = ["// Lengths are metres. Source dimensions are retained in cad-spec.json."]
        for obj in spec["objects"]:
            if obj["kind"] == "box":
                expression = f'translate({json.dumps(obj["origin_m"])}) cube({json.dumps(obj["size_m"])});'
            elif obj["kind"] == "extrusion":
                expression = (f'translate([0,0,{obj["z0_m"]}]) linear_extrude(height={obj["height_m"]}) '
                              f'polygon(points={json.dumps(obj["polygon_m"])});')
            else:
                raise ValueError(f"unsupported showcase OpenSCAD primitive: {obj['kind']}")
            lines.append(f'module {obj["name"]}() {{ {expression} }}')
        lines.append(f'module {spec["assembly_name"]}() {{ union() {{')
        lines.extend(f'{obj["name"]}();' for obj in spec["objects"])
        lines.extend(["} }", f'{spec["assembly_name"]}();'])
        return compile_scad("\n".join(lines) + "\n", output)
    run(
        [str(FREECAD_CMD), str(FREECAD_BUILDER)],
        timeout=900,
        env={
            "PREPFOAM_SHOWCASE_CAD_SPEC": str(spec_path),
            "PREPFOAM_SHOWCASE_CAD_OUTPUT": str(output),
        },
    )
    return output / "model.stl", json.loads((output / "cad-validation.json").read_text(encoding="utf-8"))


def geometry_asset(
    name: str,
    path: Path,
    label: str,
    source_kind: str = "imported_cad",
    **metadata,
) -> dict:
    return {
        "name": name,
        "path": path,
        "label": label,
        "source_kind": source_kind,
        **metadata,
    }


def fm_fire_assets(source_dir: Path, output: Path, backend: str = "freecad") -> tuple[list[dict], dict]:
    box_size = 1.07
    pallet_plan = 1.05
    pallet_height = 0.126
    box_to_pallet_clearance = 0.004
    horizontal_flue = 0.15
    horizontal_pitch = box_size + horizontal_flue
    tier_pitch = (4.24 - box_size - pallet_height - box_to_pallet_clearance) / 2.0
    boxes = []
    pallet_parts = []
    for tier in range(3):
        for row in range(2):
            for column in range(6):
                load = f"R{row + 1:02d}_C{column + 1:02d}_T{tier + 1:02d}"
                box_origin = [
                    column * horizontal_pitch,
                    row * horizontal_pitch,
                    tier * tier_pitch + pallet_height + box_to_pallet_clearance,
                ]
                boxes.append({
                    "kind": "box",
                    "name": f"CardboardBox_{load}",
                    "origin_m": box_origin,
                    "size_m": [box_size, box_size, box_size],
                })
                pallet_x = box_origin[0] + (box_size - pallet_plan) * 0.5
                pallet_y = box_origin[1] + (box_size - pallet_plan) * 0.5
                pallet_z = tier * tier_pitch
                for board in range(3):
                    y = pallet_y + board * (pallet_plan - 0.11) / 2.0
                    pallet_parts.append({
                        "kind": "box",
                        "name": f"PalletBottom_{load}_{board + 1:02d}",
                        "origin_m": [pallet_x, y, pallet_z],
                        "size_m": [pallet_plan, 0.11, 0.022],
                    })
                for runner in range(3):
                    x = pallet_x + runner * (pallet_plan - 0.10) / 2.0
                    pallet_parts.append({
                        "kind": "box",
                        "name": f"PalletRunner_{load}_{runner + 1:02d}",
                        "origin_m": [x, pallet_y, pallet_z + 0.025],
                        "size_m": [0.10, pallet_plan, 0.070],
                    })
                for board in range(5):
                    y = pallet_y + board * (pallet_plan - 0.13) / 4.0
                    pallet_parts.append({
                        "kind": "box",
                        "name": f"PalletTop_{load}_{board + 1:02d}",
                        "origin_m": [pallet_x, y, pallet_z + 0.098],
                        "size_m": [pallet_plan, 0.13, 0.028],
                    })
    box_spec = {
        "schema_version": 1,
        "document_name": "Ren2017CardboardBoxes",
        "assembly_name": "CorrugatedCardboardBoxes",
        "assembly_label": "Corrugated cardboard boxes",
        "source_kind": "ren2017_class2_commodity",
        "linear_deflection_m": 0.02,
        "objects": boxes,
    }
    pallet_spec = {
        "schema_version": 1,
        "document_name": "Ren2017WoodPallets",
        "assembly_name": "WoodPallets",
        "assembly_label": "Wood pallets",
        "source_kind": "ren2017_pallet_geometry_approximation",
        "linear_deflection_m": 0.01,
        "objects": pallet_parts,
    }
    box_stl, box_validation = build_cad(box_spec, output / "cad" / "boxes", backend)
    pallet_stl, pallet_validation = build_cad(pallet_spec, output / "cad" / "pallets", backend)
    assumptions = {
        "status": "source_grounded_geometry_only",
        "reference": "Ren et al. (2017), Fire Safety Journal 91, 695-704, Fig. 1",
        "confirmed": {
            "commodity": "three nested double-wall corrugated-cardboard cartons on hardwood pallets",
            "array": [2, 6, 3],
            "box_size_m": [box_size, box_size, box_size],
            "pallet_plan_m": [pallet_plan, pallet_plan],
            "pallet_height_m": pallet_height,
            "horizontal_flue_m": horizontal_flue,
            "top_of_storage_m": 4.24,
            "ceiling_height_m": 7.62,
        },
        "approximated_for_preview": {
            "pallet_construction": "three separated bottom boards, three runners and five top boards",
            "tier_pitch_m": tier_pitch,
            "box_to_pallet_clearance_m": box_to_pallet_clearance,
        },
        "not_ready_for": ["material/pyrolysis assignment", "ignitor setup", "sprinkler setup", "surface film", "validation claim"],
    }
    return [
        geometry_asset("CorrugatedCardboardBoxes", box_stl, "Corrugated cardboard boxes", "openscad" if backend == "openscad" else "imported_cad"),
        geometry_asset("WoodPallets", pallet_stl, "Wood pallets", "openscad" if backend == "openscad" else "imported_cad"),
    ], {
        "cad_validation": {"boxes": box_validation, "pallets": pallet_validation},
        "interpretation": assumptions,
    }


def data_center_assets(source_dir: Path, output: Path, backend: str = "freecad") -> tuple[list[dict], dict]:
    if not DATA_CENTER_PROJECT:
        raise ValueError("Set PREPFOAM_SHOWCASE_DATA_CENTER_PROJECT to your own CAD project directory.")
    project = Path(DATA_CENTER_PROJECT)
    if backend == "openscad":
        parameters = json.loads((project / "parameters.json").read_text())
        write_json(output / "openscad" / "parameters.json", parameters)
        lines = ["// Parametric interior fluid domain. All dimensions in metres."]
        lines.extend(f"{key} = {value['value']};" for key, value in parameters["parameters"].items())
        layout = parameters["layout"]
        lines.extend(f"{key} = {json.dumps(value)};" for key, value in layout.items() if key != "returns")
        lines.append("return_positions = " + json.dumps([[item["x"], item["y"]] for item in layout["returns"]]) + ";")
        lines.append('''
module FluidDomain() {
  difference() {
    union() {
      cube([room_length,room_width,room_height]);
      for(i=[0:rack_count_per_row-1])
        translate([rack_first_x+i*(rack_width+rack_spacing),supply_y,supply_top_z-supply_duct_height])
          cube([supply_width,supply_depth,supply_duct_height]);
      for(p=return_positions)
        translate([p[0],p[1],room_height-return_overlap_m])
          cube([return_width,return_depth,return_duct_height]);
    }
    for(y=[rack_row_a_y,rack_row_b_y]) for(i=[0:rack_count_per_row-1])
      translate([rack_first_x+i*(rack_width+rack_spacing),y,0])
        cube([rack_width,rack_depth,rack_height]);
  }
}
FluidDomain();
''')
        stl, validation = compile_scad("\n".join(lines), output / "openscad")
        mesh = trimesh.load_mesh(stl, process=True)
        p = {key: entry["value"] for key, entry in parameters["parameters"].items()}
        expected_volume = (
            p["room_length"] * p["room_width"] * p["room_height"]
            - 2 * p["rack_count_per_row"] * p["rack_width"] * p["rack_depth"] * p["rack_height"]
            + p["rack_count_per_row"] * p["supply_width"] * p["supply_depth"] * (p["supply_duct_height"] - layout["supply_top_z"])
            + len(layout["returns"]) * p["return_width"] * p["return_depth"] * (p["return_duct_height"] - layout["return_overlap_m"])
        )
        validation.update({"connected_components": len(mesh.split()), "expected_volume_m3": expected_volume})
        if validation["connected_components"] != 1 or not math.isclose(mesh.volume, expected_volume, abs_tol=1e-4):
            raise ValueError(f"data-center fluid domain connectivity/volume mismatch: {validation}")
        write_json(output / "openscad" / "geometry-validation.json", validation)
        body = planar_inspection_body(stl, "FluidDomain", output / "openscad" / "faces")
        project_manifest = json.loads((project / "manifest.json").read_text())
        inspection = data_center_inspection_manifest({"bodies": [body]}, project_manifest)
        return [geometry_asset("FluidDomain", stl, "Fluid domain", "openscad", body=body,
                               face_root=output / "openscad" / "faces", inspection=inspection)], {
            "cad_validation": validation,
            "geometry_inspection": inspection,
            "interpretation": {"status": "openscad_rebuild_of_parameterized_layout", "units": "m",
                               "source_project": str(project.relative_to(ROOT)), "parameters": parameters,
                               "mesh_region": "interior_fluid_domain"},
        }
    source = project / "model.step"
    worker = output / "cad"
    run(
        [str(FREECAD_CMD), str(FREECAD_WORKER)],
        timeout=900,
        env={
            "PREPFOAM_FREECAD_SOURCE": str(source),
            "PREPFOAM_FREECAD_OUTPUT": str(worker),
            "PREPFOAM_FREECAD_LINEAR_DEFLECTION": "0.02",
            "PREPFOAM_FREECAD_ANGULAR_DEFLECTION": "0.35",
        },
    )
    manifest = json.loads((worker / "manifest.json").read_text(encoding="utf-8"))
    bodies = [body for body in manifest["bodies"] if body.get("enabled", True)]
    if len(bodies) != 1:
        raise ValueError(f"data-center FluidDomain import produced {len(bodies)} bodies, expected one")
    project_manifest = json.loads((project / "manifest.json").read_text(encoding="utf-8"))
    inspection = data_center_inspection_manifest(manifest, project_manifest)
    return [geometry_asset(
        "FluidDomain",
        worker / "geometry" / f"{bodies[0]['name']}.stl",
        "Fluid domain",
        body=bodies[0],
        face_root=worker / "faces",
        source_id="source_imported_cad_data_center",
        source_label="model.step",
        source_provider="imported_cad",
        inspection=inspection,
    )], {
        "cad_validation": manifest,
        "geometry_inspection": inspection,
        "interpretation": {
            "status": "parameterized_geometry_validated",
            "source_project": str(project.relative_to(ROOT)),
            "source_sha256": sha256(source),
            "mesh_region": "interior_fluid_domain",
        },
    }


def drivaer_assets(source_dir: Path, output: Path) -> tuple[list[dict], dict]:
    source = source_dir / "cad" / "drivaer_1.stl"
    surface = pv.read(source)
    target_faces = 60000
    if surface.n_cells > target_faces:
        surface = surface.triangulate().decimate_pro(
            1.0 - target_faces / surface.n_cells,
            preserve_topology=True,
            feature_angle=35.0,
        )
    path = output / "cad" / "DrivAerBody.stl"
    path.parent.mkdir(parents=True, exist_ok=True)
    surface.save(path, binary=True)
    check = pv.read(path)
    return [geometry_asset("DrivAerBody", path, "DrivAer body")], {
        "cad_validation": {
            "source_triangle_count": 753234,
            "preview_triangle_count": int(check.n_cells),
            "bounds_m": [[check.bounds.x_min, check.bounds.y_min, check.bounds.z_min], [check.bounds.x_max, check.bounds.y_max, check.bounds.z_max]],
            "manifold_preview_surface": bool(check.is_manifold),
        },
        "interpretation": {
            "status": "derived_preview_surface",
            "authoritative_source": str(source.relative_to(ROOT)),
            "authoritative_sha256": sha256(source),
            "derivation": "topology-preserving decimation for interactive geometry and draft meshing",
            "not_ready_for": ["production boundary layers", "wheel-motion policy", "validation claim"],
        },
    }


def local_xy(lon: float, lat: float, lon0: float, lat0: float) -> tuple[float, float]:
    return (
        (lon - lon0) * 111320.0 * math.cos(math.radians(lat0)),
        (lat - lat0) * 110540.0,
    )


def context_surface_class(tags: dict) -> str | None:
    natural = str(tags.get("natural") or "").lower()
    landuse = str(tags.get("landuse") or "").lower()
    leisure = str(tags.get("leisure") or "").lower()
    surface = str(tags.get("surface") or "").lower()
    if natural in {"water", "wetland"} or tags.get("water") or tags.get("waterway") or landuse in {"reservoir", "basin", "salt_pond"}:
        return "water"
    if natural in {"grassland", "wood", "scrub"} or landuse in {"grass", "forest", "meadow"} or leisure in {"park", "garden"}:
        return "green"
    if tags.get("amenity") == "parking" or surface in {"asphalt", "paved", "concrete", "tartan", "sett"}:
        return "hardscape"
    return None


def points_in_ring(points: np.ndarray, ring: np.ndarray) -> np.ndarray:
    inside = np.zeros(len(points), dtype=bool)
    x, y = points[:, 0], points[:, 1]
    x0, y0 = ring[-1]
    for x1, y1 in ring:
        crossing = (y1 > y) != (y0 > y)
        denominator = y0 - y1
        intersection = (x0 - x1) * (y - y1) / (denominator if abs(denominator) > 1.0e-15 else 1.0e-15) + x1
        inside ^= crossing & (x < intersection)
        x0, y0 = x1, y1
    return inside


def raster_solid(mask: np.ndarray, x_edges: np.ndarray, y_edges: np.ndarray, bottom: float, top: float) -> trimesh.Trimesh:
    rows, columns = mask.shape
    vertices = []
    faces = []

    def quad(a, b, c, d):
        start = len(vertices)
        vertices.extend((a, b, c, d))
        faces.extend(((start, start + 1, start + 2), (start, start + 2, start + 3)))

    for row, column in np.argwhere(mask):
        x0, x1 = float(x_edges[column]), float(x_edges[column + 1])
        y0, y1 = float(y_edges[row]), float(y_edges[row + 1])
        quad((x0, y0, top), (x1, y0, top), (x1, y1, top), (x0, y1, top))
        quad((x0, y0, bottom), (x0, y1, bottom), (x1, y1, bottom), (x1, y0, bottom))
        if row == 0 or not mask[row - 1, column]:
            quad((x0, y0, top), (x0, y0, bottom), (x1, y0, bottom), (x1, y0, top))
        if row == rows - 1 or not mask[row + 1, column]:
            quad((x0, y1, top), (x1, y1, top), (x1, y1, bottom), (x0, y1, bottom))
        if column == 0 or not mask[row, column - 1]:
            quad((x0, y0, top), (x0, y1, top), (x0, y1, bottom), (x0, y0, bottom))
        if column == columns - 1 or not mask[row, column + 1]:
            quad((x1, y0, top), (x1, y0, bottom), (x1, y1, bottom), (x1, y1, top))
    return clean_mesh(trimesh.Trimesh(vertices=np.asarray(vertices), faces=np.asarray(faces), process=True))


def regularize_diagonal_contacts(class_grid: np.ndarray) -> tuple[np.ndarray, int]:
    result = class_grid.copy()
    changes = 0
    for _ in range(20):
        changed = False
        for row in range(result.shape[0] - 1):
            for column in range(result.shape[1] - 1):
                a, b = int(result[row, column]), int(result[row, column + 1])
                c, d = int(result[row + 1, column]), int(result[row + 1, column + 1])
                if a == d and a != b and a != c:
                    if a >= max(b, c):
                        target = (row, column + 1) if b <= c else (row + 1, column)
                        value = a
                    else:
                        target = (row + 1, column + 1)
                        value = max(b, c)
                elif b == c and b != a and b != d:
                    if b >= max(a, d):
                        target = (row, column) if a <= d else (row + 1, column + 1)
                        value = b
                    else:
                        target = (row + 1, column)
                        value = max(a, d)
                else:
                    continue
                if int(result[target]) != value:
                    result[target] = value
                    changes += 1
                    changed = True
        if not changed:
            return result, changes
    raise ValueError("land-cover raster could not resolve diagonal point contacts")


def urban_ground_assets(
    source_dir: Path,
    output: Path,
    lon0: float,
    lat0: float,
    required_bounds: np.ndarray,
) -> tuple[list[dict], dict]:
    context_path = source_dir / "gis" / "context-features.geojson"
    roi_path = source_dir / "gis" / "source-roi.geojson"
    context = json.loads(context_path.read_text(encoding="utf-8"))
    roi = json.loads(roi_path.read_text(encoding="utf-8"))
    roi_ring = roi["features"][0]["geometry"]["coordinates"][0]
    roi_xy = np.asarray([local_xy(float(lon), float(lat), lon0, lat0) for lon, lat in roi_ring], dtype=float)
    minimum = np.minimum(roi_xy.min(axis=0), required_bounds[0, :2]) - 30.0
    maximum = np.maximum(roi_xy.max(axis=0), required_bounds[1, :2]) + 30.0
    target_resolution = 12.0
    columns = max(8, int(math.ceil((maximum[0] - minimum[0]) / target_resolution)))
    rows = max(8, int(math.ceil((maximum[1] - minimum[1]) / target_resolution)))
    x_edges = np.linspace(minimum[0], maximum[0], columns + 1)
    y_edges = np.linspace(minimum[1], maximum[1], rows + 1)
    xx, yy = np.meshgrid((x_edges[:-1] + x_edges[1:]) * 0.5, (y_edges[:-1] + y_edges[1:]) * 0.5)
    sample_points = np.column_stack((xx.ravel(), yy.ravel()))
    classes = np.zeros(len(sample_points), dtype=np.uint8)
    priorities = {"hardscape": 1, "green": 2, "water": 3}
    source_counts = {name: 0 for name in priorities}
    source_ids = {name: [] for name in priorities}
    for feature in context.get("features", []):
        geometry = feature.get("geometry") or {}
        if geometry.get("type") != "Polygon" or not geometry.get("coordinates"):
            continue
        properties = feature.get("properties") or {}
        classification = context_surface_class(properties.get("tags") or {})
        if classification is None:
            continue
        rings = geometry["coordinates"]
        outer = np.asarray([local_xy(float(lon), float(lat), lon0, lat0) for lon, lat in rings[0]], dtype=float)
        mask = points_in_ring(sample_points, outer)
        for hole in rings[1:]:
            hole_xy = np.asarray([local_xy(float(lon), float(lat), lon0, lat0) for lon, lat in hole], dtype=float)
            mask &= ~points_in_ring(sample_points, hole_xy)
        priority = priorities[classification]
        classes[mask & (classes <= priority)] = priority
        source_counts[classification] += 1
        source_ids[classification].append(str(properties.get("osm_id")))
    class_records = (
        ("Ground_GeneralLand", 0, "General land", "general_land"),
        ("Ground_Hardscape", 1, "Hardscape and parking", "hardscape"),
        ("Ground_Green", 2, "Grass and green space", "green"),
        ("Ground_Water", 3, "Water and wetland", "water"),
    )
    assets = []
    report_classes = {}
    output.mkdir(parents=True, exist_ok=True)
    cell_area = float((x_edges[1] - x_edges[0]) * (y_edges[1] - y_edges[0]))
    class_grid, regularized_cells = regularize_diagonal_contacts(classes.reshape(rows, columns))
    for name, value, label, semantic_class in class_records:
        mask = class_grid == value
        if not np.any(mask):
            continue
        mesh = raster_solid(mask, x_edges, y_edges, -2.0, 0.0)
        path = output / f"{name}.stl"
        write_binary_stl(mesh, path)
        if not mesh.is_watertight or not mesh.is_winding_consistent or mesh.volume <= 0:
            raise ValueError(f"{name}: raster ground surface is not a valid closed solid")
        assets.append(geometry_asset(name, path, label, "osm_landcover"))
        report_classes[name] = {
            "semantic_class": semantic_class,
            "cell_count": int(mask.sum()),
            "area_m2": float(mask.sum()) * cell_area,
            "source_feature_count": source_counts.get(semantic_class, 0),
            "source_osm_ids": source_ids.get(semantic_class, []),
            "watertight": bool(mesh.is_watertight),
            "volume_m3": float(mesh.volume),
        }
    return assets, {
        "source": str(context_path.relative_to(ROOT)),
        "source_sha256": sha256(context_path),
        "classification_resolution_m": [float(x_edges[1] - x_edges[0]), float(y_edges[1] - y_edges[0])],
        "bounds_m": [minimum.tolist(), maximum.tolist()],
        "outer_general_land_margin_m": 30.0,
        "priority": ["water", "green", "hardscape", "general_land"],
        "diagonal_contact_cells_regularized": regularized_cells,
        "classes": report_classes,
        "limitations": [
            "Polygon features are classified by the OSM tags present in the pinned extract.",
            "LineString roads are not widened or inferred in this geometry-only preview.",
            "The raster classification is a mesh-preparation approximation, not a survey parcel map.",
        ],
    }


def urban_assets(source_dir: Path, output: Path, backend: str = "freecad", height_inventory: Path | None = None) -> tuple[list[dict], dict]:
    source = source_dir / "gis" / "buildings.geojson"
    collection = json.loads(source.read_text(encoding="utf-8"))
    inventory = load_height_inventory(source, height_inventory) if height_inventory else None
    height_rows = {row["osm_id"]: row for row in inventory["buildings"]} if inventory else {}
    if inventory:
        write_json(output / "building-height-inventory.json", inventory)
    lon0, lat0 = -8.658, 40.631
    objects = []
    omitted = []
    for feature in collection["features"]:
        properties = feature["properties"]
        row = height_rows.get(str(properties["osm_id"]))
        if row is not None and not row["included"]:
            omitted.append(str(properties["osm_id"]))
            continue
        height = properties.get("height_m")
        if height is None and properties.get("building_levels"):
            try:
                height = float(properties["building_levels"]) * 3.0
            except ValueError:
                height = None
        if row is not None:
            height = row["height_m"]
        if not height:
            omitted.append(str(properties.get("osm_id")))
            continue
        geometry = feature.get("geometry") or {}
        if geometry.get("type") != "Polygon" or not geometry.get("coordinates"):
            omitted.append(str(properties.get("osm_id")))
            continue
        ring = geometry["coordinates"][0]
        polygon = [local_xy(float(lon), float(lat), lon0, lat0) for lon, lat in ring[:-1]]
        if len(polygon) < 3:
            omitted.append(str(properties.get("osm_id")))
            continue
        objects.append({
            "kind": "extrusion",
            "name": f"OSM_{properties['osm_id']}",
            "label": properties.get("name") or f"OSM building {properties['osm_id']}",
            "polygon_m": polygon,
            "z0_m": 0.0,
            "height_m": float(height) if inventory else min(float(height), 40.0),
            **({"height_provenance": {key: row[key] for key in (
                "height_status", "height_source", "conversion_assumption")}} if row else {}),
        })
    spec = {
        "schema_version": 1,
        "document_name": "AveiroCampusBuildings",
        "assembly_name": "CampusBuildings",
        "assembly_label": "Campus buildings - includes illustrative height estimates" if inventory else "OSM buildings with explicit height",
        "source_kind": "osm_odbl_derived_cad",
        "linear_deflection_m": 0.5,
        "objects": objects,
    }
    used_backend = backend
    fallback = None
    try:
        stl, validation = build_cad(spec, output / "cad", backend)
    except ValueError as exc:
        if backend != "openscad":
            raise
        fallback = {"attempted_backend": "openscad", "reason": str(exc),
                    "validation": json.loads((output / "cad" / "geometry-validation.json").read_text())}
        stl, validation = build_cad(spec, output / "freecad-fallback", "freecad")
        used_backend = "freecad"
    building_bounds = np.asarray(trimesh.load_mesh(stl, process=False).bounds, dtype=float)
    ground_assets, ground_report = urban_ground_assets(
        source_dir,
        output / "landcover",
        lon0,
        lat0,
        building_bounds,
    )
    return [geometry_asset("CampusBuildings", stl, "Campus buildings", "openscad" if used_backend == "openscad" else "imported_cad"), *ground_assets], {
        "cad_validation": validation,
        "geometry_backend": used_backend,
        "openscad_fallback": fallback,
        "landcover_validation": ground_report,
        "dimension_evidence": dimension_evidence(inventory) if inventory else [],
        "interpretation": {
            "height_inventory_sha256": sha256(height_inventory) if height_inventory else None,
            "height_status_counts": inventory["height_status_counts"] if inventory else None,
            "height_claim": "Observed source tags plus explicitly approved illustrative estimates; not surveyed heights" if inventory else "Legacy level-to-height conversion",
            "status": "independent_method_based_geometry_preview",
            "source": str(source.relative_to(ROOT)),
            "source_sha256": sha256(source),
            "projection": {"method": "local equirectangular preview", "origin_lon_lat": [lon0, lat0]},
            "included_buildings": len(objects),
            "omitted_missing_or_invalid_height": len(omitted),
            "omitted_osm_ids": omitted,
            "required_attribution": "© OpenStreetMap contributors, ODbL",
            "not_ready_for": ["survey-grade projection", "material assignment", "thermal validation claim"],
        },
    }


def terrain_assets(source_dir: Path, output: Path) -> tuple[list[dict], dict]:
    source = source_dir / "spatial" / "Copernicus_DSM_COG_10_N45_00_E007_00_DEM.tif"
    image = Image.open(source)
    image.seek(2)
    elevation = np.asarray(image, dtype=np.float64)
    window = 72
    stride = 18
    best = None
    for row in range(0, elevation.shape[0] - window + 1, stride):
        for column in range(0, elevation.shape[1] - window + 1, stride):
            sample = elevation[row:row + window, column:column + window]
            relief = float(np.nanpercentile(sample, 98) - np.nanpercentile(sample, 2))
            if best is None or relief > best[0]:
                best = (relief, row, column)
    relief, row, column = best
    roi = elevation[row:row + window, column:column + window]
    indices = np.linspace(0, window - 1, 41).round().astype(int)
    sampled = roi[np.ix_(indices, indices)]
    sampled -= np.nanmin(sampled)
    spacing = 120.0 * (window - 1) / 40.0
    rows, columns = sampled.shape
    top = np.array([[x * spacing, y * spacing, sampled[y, x]] for y in range(rows) for x in range(columns)], dtype=float)
    base_z = -80.0
    vertices = np.vstack([top, np.column_stack([top[:, :2], np.full(len(top), base_z)])])
    faces = []
    index = lambda y, x: y * columns + x
    bottom_offset = len(top)
    for y in range(rows - 1):
        for x in range(columns - 1):
            a, b, c, d = index(y, x), index(y, x + 1), index(y + 1, x + 1), index(y + 1, x)
            faces.extend(((a, b, c), (a, c, d), (bottom_offset + a, bottom_offset + c, bottom_offset + b), (bottom_offset + a, bottom_offset + d, bottom_offset + c)))
    perimeter = [(0, x) for x in range(columns)] + [(y, columns - 1) for y in range(1, rows)] + [(rows - 1, x) for x in range(columns - 2, -1, -1)] + [(y, 0) for y in range(rows - 2, 0, -1)]
    for i, (y0, x0) in enumerate(perimeter):
        y1, x1 = perimeter[(i + 1) % len(perimeter)]
        a, b = index(y0, x0), index(y1, x1)
        faces.extend(((a, bottom_offset + a, bottom_offset + b), (a, bottom_offset + b, b)))
    mesh = trimesh.Trimesh(vertices=vertices, faces=np.asarray(faces), process=True)
    path = output / "cad" / "TerrainGround.stl"
    write_binary_stl(mesh, path)
    lon_per_overview_pixel = 1.0 / 900.0
    lat_per_overview_pixel = 1.0 / 900.0
    bounds_lon_lat = [
        7.0 + column * lon_per_overview_pixel,
        46.0 - (row + window) * lat_per_overview_pixel,
        7.0 + (column + window) * lon_per_overview_pixel,
        46.0 - row * lat_per_overview_pixel,
    ]
    return [geometry_asset("TerrainGround", path, "Terrain ground", "dem_surface")], {
        "cad_validation": {
            "watertight": bool(mesh.is_watertight),
            "winding_consistent": bool(mesh.is_winding_consistent),
            "triangle_count": int(len(mesh.faces)),
            "bounds_m": mesh.bounds.tolist(),
            "relief_m": relief,
        },
        "interpretation": {
            "status": "derived_dem_geometry_preview",
            "authoritative_source": str(source.relative_to(ROOT)),
            "authoritative_sha256": sha256(source),
            "overview_level": 2,
            "source_roi_pixels": [column, row, window, window],
            "source_roi_lon_lat": bounds_lon_lat,
            "horizontal_spacing_m": spacing,
            "vertical_values": "Copernicus DEM elevations shifted by the ROI minimum",
            "not_ready_for": ["confirmed local projected CRS", "roughness map", "ABL validation claim"],
        },
    }


def auxiliary_scad(name: str, primary_bounds: np.ndarray) -> str:
    lo, hi = primary_bounds
    size = hi - lo
    if name == "fm-fire":
        return f'''$fn=20;
module Visual_Steel_Rack_Frame() {{
  color([0.22,0.25,0.29]) union() {{
    for (x=[{lo[0] - 0.08},{hi[0] + 0.02}]) for (y=[{lo[1] - 0.08},{hi[1] + 0.02}])
      translate([x,y,0]) cube([0.06,0.06,4.35]);
    for (z=[0,1.520,3.040]) for (y=[{lo[1] - 0.08},{hi[1] + 0.02}])
      translate([{lo[0] - 0.08},y,z]) cube([{size[0] + 0.16},0.06,0.07]);
  }}
}}
Visual_Steel_Rack_Frame();
'''
    if name == "data-center":
        return '''$fn=24;
module Visual_Aisle_Guides() {
  color([0.10,0.55,0.90,0.22]) translate([3.45,3.0,0.02]) cube([3.15,1.0,0.04]);
  color([0.92,0.30,0.16,0.18]) translate([3.45,1.25,0.02]) cube([3.15,0.45,0.04]);
  color([0.92,0.30,0.16,0.18]) translate([3.45,5.3,0.02]) cube([3.15,0.45,0.04]);
}
Visual_Aisle_Guides();
'''
    if name == "drivaer":
        return f'''$fn=24;
module Visual_Moving_Ground() {{
  color([0.25,0.28,0.31,0.35]) translate([{lo[0] - 1.5},{lo[1] - 1.2},{lo[2] - 0.06}]) cube([{size[0] + 3.0},{size[1] + 2.4},0.05]);
}}
Visual_Moving_Ground();
'''
    if name == "urban-heatwave-campus":
        return f'''$fn=16;
module Visual_Interest_Area() {{
  color([0.34,0.58,0.32,0.25]) translate([{lo[0] - 20},{lo[1] - 20},0.2]) difference() {{
    cube([{size[0] + 40},{size[1] + 40},0.2]);
    translate([0.5,0.5,-0.1]) cube([{size[0] + 39},{size[1] + 39},0.4]);
  }}
}}
Visual_Interest_Area();
'''
    return f'''$fn=20;
module Visual_Wind_Masts() {{
  color([0.92,0.92,0.94]) for (p=[[0.25,0.35],[0.52,0.58],[0.78,0.42]]) {{
    translate([{lo[0]} + p[0]*{size[0]},{lo[1]} + p[1]*{size[1]},{hi[2]}]) cylinder(h=250,r=12);
  }}
}}
Visual_Wind_Masts();
'''


def compile_auxiliary(name: str, primary: Path, output: Path) -> tuple[Path, str]:
    mesh = trimesh.load_mesh(primary, process=False)
    bounds = np.asarray(mesh.bounds, dtype=float)
    code = auxiliary_scad(name, bounds)
    source = output / "openscad" / "auxiliary.scad"
    stl = output / "openscad" / "Visual_Auxiliary.stl"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(code, encoding="utf-8")
    run([str(OPENSCAD), "-o", str(stl), str(source)], timeout=180)
    return stl, code


def mesh_case(name: str, stage: Path, surfaces: list[dict], interior_location: list[float] | None, refined: bool = False) -> dict:
    settings = {
        "fm-fire": (3.90, 0.5, 3.376, 0.40),
        "data-center": (0.25, 0.25, 0.25, 0.50),
        "drivaer": (3.0, 1.0, 2.5, 0.80),
        "urban-heatwave-campus": (0.0, 0.0, 80.0, 30.0),
        "terrain": (600.0, 100.0, 900.0, 300.0),
    }[name]
    pad_xy, pad_bottom, pad_top, cell_size = settings
    if refined:
        cell_size = {"fm-fire": 0.32, "data-center": 0.32, "drivaer": 0.6,
                     "urban-heatwave-campus": 20.0, "terrain": 220.0}[name]
    surface_level = "3" if refined and name in {"fm-fire", "terrain"} else "2"
    if refined and name == "drivaer":
        surface_level = "4"
    command = [
        os.sys.executable, str(SNAPPY_SETUP), "--dst", str(stage),
        "--pad-xy", str(pad_xy), "--pad-z-bottom", str(pad_bottom), "--pad-z-top", str(pad_top),
        "--cell-size", str(cell_size), "--mesh-strategy", "draft", "--surf-lo", surface_level, "--surf-hi", surface_level,
        "--min-refinement-cells", "20", "--n-cells-between-levels", "2", "--surface-snap", "on",
    ]
    for surface in surfaces:
        command.extend(["--stl", f"{surface['name']}={surface['path']}"])
    if refined and name not in {"fm-fire", "urban-heatwave-campus"}:
        command.extend(["--surface-levels-json", json.dumps({
            surface["name"]: [int(surface_level), int(surface_level)] for surface in surfaces
        }, separators=(",", ":"))])
    if name == "fm-fire":
        rack_bounds = np.vstack([
            np.asarray(trimesh.load_mesh(surface["path"], process=False).bounds, dtype=float)
            for surface in surfaces
        ])
        lower, upper = rack_bounds.min(axis=0), rack_bounds.max(axis=0)
        command.extend([
            "--surface-levels-json", json.dumps({
                "CorrugatedCardboardBoxes": [3, 3] if refined else [2, 2],
                "WoodPallets": [4, 4] if refined else [3, 3],
            }, separators=(",", ":")),
            "--refinement-boxes-json", json.dumps([{
                "name": "RackNearField",
                "min_corner": [float(lower[0] - 0.4), float(lower[1] - 0.4), 0.01],
                "max_corner": [float(upper[0] + 0.4), float(upper[1] + 0.4), 4.7],
                "level": 1,
            }], separators=(",", ":")),
        ])
    if name == "urban-heatwave-campus":
        building_bounds = np.asarray(trimesh.load_mesh(surfaces[0]["path"], process=False).bounds, dtype=float)
        surface_levels = {surface["name"]: [2, 2] for surface in surfaces}
        surface_levels["CampusBuildings"] = [3, 3]
        refinement_boxes = [{
            "name": "PedestrianAndBuildingLayer",
            "min_corner": [float(building_bounds[0, 0] - 30.0), float(building_bounds[0, 1] - 30.0), 0.05],
            "max_corner": [float(building_bounds[1, 0] + 30.0), float(building_bounds[1, 1] + 30.0), 45.0],
            "level": 1,
        }]
        command.extend([
            "--surface-levels-json", json.dumps(surface_levels, separators=(",", ":")),
            "--refinement-boxes-json", json.dumps(refinement_boxes, separators=(",", ":")),
        ])
    if interior_location:
        command.extend(["--location-in-mesh", *(str(value) for value in interior_location)])
    setup = last_json(run(command, timeout=300).stdout)
    mesh = last_json(run([
        os.sys.executable, str(SNAPPY_RUN), "--case", str(stage), "--nproc", "1", "--check-mode", "full",
        "--bashrc", str(V2306_BASHRC),
    ], timeout=1800).stdout)
    basic = check_basic_mesh(stage)
    mesh["strict_mesh_ok"] = "Mesh OK." in (stage / "log.checkMesh").read_text()
    (stage / ".viscfd_mesh_kind").write_text("snappyHexMesh\n", encoding="utf-8")
    return {"setup": setup, "quality": mesh, "ordinary_check": basic,
            "refinement_campaign": "refined" if refined else "draft",
            "requested_base_cell_m": cell_size}


def check_basic_mesh(stage: Path, log_name: str = "log.checkMesh.basic") -> dict:
    ordinary = subprocess.run(
        ["bash", "-c", 'profile=$1; case_dir=$2; set --; source "$profile" >/dev/null 2>&1 && cd "$case_dir" && checkMesh',
         "showcase-check", str(V2306_BASHRC), str(stage)],
        capture_output=True, text=True, timeout=300,
    )
    (stage / log_name).write_text(ordinary.stdout + ordinary.stderr, encoding="utf-8")
    return {"returncode": ordinary.returncode, "mesh_ok": ordinary.returncode == 0 and "Mesh OK." in ordinary.stdout,
            "log": log_name}


def export_mesh_vtk(stage: Path) -> None:
    command = (
        f"source '{V2306_BASHRC}' >/dev/null 2>&1 && "
        "LD_LIBRARY_PATH=$(printf '%s' \"$LD_LIBRARY_PATH\" | tr ':' '\\n' | "
        "sed \"\\|$HOME/OpenFOAM/|d\" | paste -sd: -) && "
        "export LD_LIBRARY_PATH && unset FOAM_USER_LIBBIN && "
        "foamToVTK -case . -constant -time constant -no-fields -name VTK -overwrite "
        "> log.foamToVTK.mesh 2>&1"
    )
    run(["bash", "-c", command], cwd=stage, timeout=600)


def render_case(stage: Path) -> dict:
    result = run([os.sys.executable, str(PREVIEW_RENDER), "--case", str(stage)], timeout=300)
    preview = last_json(result.stdout)
    three_quarter = stage / "preview" / "preview_three_quarter.png"
    if three_quarter.is_file():
        shutil.copy2(three_quarter, stage / "preview" / "cover.png")
    return preview


def module_record(
    case_name: str,
    name: str,
    label: str,
    path: Path,
    *,
    display_only: bool,
    source_kind: str,
    source_id: str | None = None,
    source_label: str | None = None,
    source_provider: str | None = None,
) -> dict:
    mesh = trimesh.load_mesh(path, process=False)
    bounds = np.asarray(mesh.bounds, dtype=float)
    relative = path.relative_to(path.parents[2]).as_posix() if ".prepfoam" in path.parts else path.name
    return {
        "name": name,
        "entity_id": f"demo_{hashlib.sha256((case_name + ':' + name).encode()).hexdigest()[:20]}",
        "body_id": name,
        "label": label,
        "display_name": label,
        "role": "Visual" if display_only else "Solid",
        "material": "Guide" if display_only else "Imported",
        "enabled": True,
        "closed": bool(getattr(mesh, "is_watertight", False)),
        "valid": True,
        "bbox_min": bounds[0].tolist(),
        "bbox_max": bounds[1].tolist(),
        "n_triangles": int(len(mesh.faces)),
        "stl_path": relative,
        "stl_url": f"/results/static/{case_name}/{relative}",
        "source_kind": source_kind,
        "source_id": source_id or f"source_{source_kind}",
        "source_label": source_label or label,
        "source_provider": source_provider or source_kind,
        "display_only": display_only,
        "faces": [],
        "transform": {"translation_m": [0.0, 0.0, 0.0]},
    }


def normalize_case_references(value, case_name: str):
    final = str((CASES / case_name).resolve())
    if isinstance(value, dict):
        return {key: normalize_case_references(item, case_name) for key, item in value.items()}
    if isinstance(value, list):
        return [normalize_case_references(item, case_name) for item in value]
    if isinstance(value, str):
        marker = f"/.{case_name}-"
        if marker in value:
            suffix = value.split(marker, 1)[1]
            relative = suffix.split("/", 1)[1] if "/" in suffix else ""
            return f"{final}/{relative}".rstrip("/")
        if value.startswith("/results/static/.") and marker[1:] in value:
            relative = value.split("/", 4)[-1]
            relative = relative.split("/", 1)[1] if "/" in relative else ""
            return f"/results/static/{case_name}/{relative}".rstrip("/")
    return value


def persist_case(name: str, stage: Path, surfaces: list[dict], asset_report: dict, mesh_report: dict, preview: dict, auxiliary: Path, case_name: str | None = None) -> None:
    case_name = case_name or CASE_NAMES[name]
    asset_report = normalize_case_references(asset_report, case_name)
    mesh_report = normalize_case_references(mesh_report, case_name)
    preview = normalize_case_references(preview, case_name)
    preview["case_name"] = case_name
    preview["case_path"] = str((CASES / case_name).resolve())
    for view in preview.get("views", []):
        view["static_url"] = f"/results/static/{case_name}/preview/{Path(view['path']).name}"
    geometry_dir = stage / ".prepfoam" / "geometry"
    geometry_dir.mkdir(parents=True, exist_ok=True)
    visual = geometry_dir / "Visual_Auxiliary.stl"
    shutil.copy2(auxiliary, visual)
    primary_modules = []
    inspection = {"schema_version": 1, "sources": [], "display_groups": [], "cfd_patch_groups": [], "open_enclosure_face_ids": [], "diagnostics": {}}
    for surface in surfaces:
        target = geometry_dir / f"{surface['name']}.stl"
        shutil.copy2(surface["path"], target)
        source_provider = surface.get("source_provider") or ("openscad" if surface["source_kind"] == "openscad" else "imported_cad")
        source_id = surface.get("source_id") or f"source_{source_provider}"
        source_label = surface.get("source_label") or "showcase geometry"
        module = module_record(
            case_name,
            surface["name"],
            surface["label"],
            target,
            display_only=False,
            source_kind=surface["source_kind"],
            source_id=source_id,
            source_label=source_label,
            source_provider=source_provider,
        )
        body = surface.get("body")
        if body:
            face_dir = geometry_dir / "faces"
            face_dir.mkdir(parents=True, exist_ok=True)
            face_records = []
            for face in body.get("faces", []):
                source_face = Path(surface["face_root"]) / Path(face["stl_path"]).name
                target_face = face_dir / source_face.name
                shutil.copy2(source_face, target_face)
                relative_face = target_face.relative_to(stage).as_posix()
                face_records.append({
                    **face,
                    "stl_path": relative_face,
                    "stl_url": f"/results/static/{case_name}/{relative_face}",
                })
            module.update({
                **{key: value for key, value in body.items() if key not in {"name", "stl_path", "faces"}},
                "name": surface["name"],
                "label": surface["label"],
                "display_name": surface["label"],
                "body_id": body.get("entity_id", module["body_id"]),
                "faces": face_records,
            })
        primary_modules.append(module)
        source = next((item for item in inspection["sources"] if item["source_id"] == source_id), None)
        if source is None:
            inspection["sources"].append({
                "source_id": source_id,
                "provider": module["source_provider"],
                "label": module["source_label"],
                "module_ids": [module["entity_id"]],
            })
        else:
            source["module_ids"].append(module["entity_id"])
        surface_inspection = surface.get("inspection") or {}
        for key in ("display_groups", "cfd_patch_groups", "open_enclosure_face_ids"):
            inspection[key].extend(surface_inspection.get(key, []))
        if surface_inspection.get("diagnostics"):
            inspection["diagnostics"][surface["name"]] = surface_inspection["diagnostics"]
    visual_module = module_record(
        case_name, "Visual_Auxiliary", "OpenSCAD guide", visual,
        display_only=True, source_kind="openscad",
        source_id="source_openscad_auxiliary", source_label="auxiliary.scad", source_provider="openscad",
    )
    inspection["sources"].append({
        "source_id": visual_module["source_id"],
        "provider": "openscad",
        "label": "auxiliary.scad",
        "module_ids": [visual_module["entity_id"]],
    })
    setup, quality = mesh_report["setup"], mesh_report["quality"]
    base_cell_size = max(
        float(setup["domain_size"][0]) / int(setup["nx"]),
        float(setup["domain_size"][1]) / int(setup["ny"]),
        float(setup["domain_size"][2]) / int(setup["nz"]),
    )
    geometry = {
        "case_path": str((CASES / case_name).resolve()),
        "mesh_path": "",
        "nodes": int(quality.get("n_points", 0)),
        "tets": int(quality.get("n_cells", 0)),
        "domain": setup["domain_size"],
        "stack": (np.asarray(setup["stl_bounds_max"]) - np.asarray(setup["stl_bounds_min"])).tolist(),
        "patches": quality.get("patches", []),
        "params": {
            "source": "hybrid_imported_cad_openscad",
            "provider_status": "geometry_preview",
            "dimension_evidence": asset_report.get("dimension_evidence", []),
            "modules": [*primary_modules, visual_module],
            "geometry_inspection": inspection,
            "module_count": len(primary_modules) + 1,
            "mesh_backend": "snappy",
            "mesh_strategy": "draft",
            "mesh_pending": False,
            "mesh_modules": [surface["name"] for surface in surfaces],
            "display_only_modules": ["Visual_Auxiliary"],
            "cell_size": base_cell_size,
            "domain_bounds": {"min": setup["domain_min"], "max": setup["domain_max"]},
            "location_in_mesh": setup["location_in_mesh"],
            "location_in_mesh_mode": setup["location_in_mesh_mode"],
            "mesh_quality": {
                "severity": "pass" if quality.get("strict_mesh_ok", False) else "warn",
                "strict_full_check_passed": quality.get("strict_mesh_ok", False),
                "metrics": quality,
                "check_mode": "full",
            },
            "demo": asset_report,
            "source_directory": str((DATABASE / name).relative_to(ROOT)),
        },
        "param_annotations": [],
        "mesh_kind": "snappyHexMesh",
    }
    if all(surface["source_kind"] == "openscad" for surface in surfaces):
        programs = []
        for surface in surfaces:
            source = Path(surface["path"]).with_suffix(".scad")
            programs.append(source.read_text().strip().removesuffix(surface["name"] + "();"))
        programs.extend(surface["name"] + "();" for surface in surfaces)
        auxiliary_code = auxiliary.with_name("auxiliary.scad").read_text()
        programs.append("module Visual_Auxiliary() {\n" + auxiliary_code + "\n}\nVisual_Auxiliary();")
        (stage / "freeform.scad").write_text("\n".join(programs) + "\n", encoding="utf-8")
        geometry["params"].update({"source": "openscad", "scad_path": str(CASES / case_name / "freeform.scad")})
    solver = "fireFoam" if name == "fm-fire" else ("simpleFoam" if name in {"drivaer", "terrain"} else "buoyantPimpleFoam")
    category = {
        "fm-fire": "Fire Safety",
        "data-center": "Thermal Management",
        "drivaer": "External Aerodynamics",
        "urban-heatwave-campus": "Urban Microclimate",
        "terrain": "Atmospheric Flow",
    }[name]
    metadata = {
        "schema_version": "1",
        "case_name": case_name,
        "workflow": {
            "caseName": case_name,
            "geometry": geometry,
            "solverConfig": {
                "profile": "fm-firefoam-v2306" if name == "fm-fire" else "openfoam-v2306-geometry-preview",
                "application": solver,
                "simulation_type": category,
                "openfoam_version": "OpenFOAM-v2306",
            },
            "labels": None,
            "labelsViewUrl": None,
            "monitors": {"probes": [], "patch_monitors": [], "volume_monitors": [], "cloud_monitors": [], "cross_sections": [], "iso_surfaces": []},
        },
        "demo": {
            "title": TITLES[name],
            "stage": "geometry_and_draft_mesh_only",
            "solver_started": False,
            "source_pack": str((DATABASE / name).relative_to(ROOT)),
            "preview": preview,
        },
    }
    write_json(stage / ".viscfd_metadata.json", metadata)
    write_json(stage / "DEMO_BUILD_REPORT.json", {
        "demo": name,
        "case_name": case_name,
        "title": TITLES[name],
        "assets": asset_report,
        "mesh": mesh_report,
        "preview": preview,
        "solver_started": False,
    })


@contextmanager
def showcase_stage(case_name: str):
    staging_root = CASES.parent / ".prepfoam-cache" / "showcase-staging"
    staging_root.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f".{case_name}-", dir=staging_root))
    try:
        yield stage
    except Exception:
        print(f"[showcase] failed stage retained for diagnosis: {stage}", flush=True)
        raise
    finally:
        if stage.exists() and not any(stage.iterdir()):
            stage.rmdir()


def build_one(name: str, *, replace_generated: bool = False, case_suffix: str = "", openscad_preferred: bool = False, refined: bool = False, urban_height_inventory: Path | None = None) -> dict:
    if name not in DEMO_ORDER:
        raise ValueError(f"unknown demo: {name}")
    if urban_height_inventory and (name != "urban-heatwave-campus" or not case_suffix or replace_generated):
        raise ValueError("Height inventory requires a new, explicitly suffixed urban Case")
    if case_suffix and not re.fullmatch(r"_[a-zA-Z0-9_]+", case_suffix):
        raise ValueError("case suffix must start with _ and contain only letters, digits and underscores")
    case_name = CASE_NAMES[name] + case_suffix
    target = CASES / case_name
    legacy_target = CASES / LEGACY_CASE_NAMES[name] if name in LEGACY_CASE_NAMES and not case_suffix else None
    if target.exists() and not replace_generated:
        raise FileExistsError(f"refusing to overwrite existing Case: {target}")
    if target.exists():
        current_report = target / "DEMO_BUILD_REPORT.json"
        if not current_report.is_file() or json.loads(current_report.read_text()).get("demo") != name:
            raise FileExistsError(f"refusing to replace a Case not created by this showcase builder: {target}")
    legacy_to_backup = None
    if replace_generated and not target.exists() and legacy_target and legacy_target.exists():
        legacy_report = legacy_target / "DEMO_BUILD_REPORT.json"
        if not legacy_report.is_file() or json.loads(legacy_report.read_text()).get("demo") != name:
            raise FileExistsError(f"refusing to replace a legacy Case not created by this showcase builder: {legacy_target}")
        legacy_to_backup = legacy_target
    source_dir = DATABASE / name
    build_dir = source_dir / "workbench-demo" / case_suffix.lstrip("_") if case_suffix else source_dir / "workbench-demo"
    build_dir.mkdir(parents=True, exist_ok=True)
    builders = {
        "fm-fire": fm_fire_assets,
        "data-center": data_center_assets,
        "drivaer": drivaer_assets,
        "urban-heatwave-campus": urban_assets,
        "terrain": terrain_assets,
    }
    with showcase_stage(case_name) as stage:
        if urban_height_inventory:
            surfaces, asset_report = urban_assets(source_dir, stage / "source",
                                                  backend="openscad" if openscad_preferred else "freecad",
                                                  height_inventory=urban_height_inventory)
        elif openscad_preferred and name in {"fm-fire", "data-center", "urban-heatwave-campus"}:
            surfaces, asset_report = builders[name](source_dir, stage / "source", backend="openscad")
        else:
            surfaces, asset_report = builders[name](source_dir, stage / "source")
        auxiliary, code = compile_auxiliary(name, surfaces[0]["path"], stage / "source")
        interior = {
            "data-center": [1.0, 1.0, 1.0],
            "urban-heatwave-campus": [0.0, 0.0, 55.0],
        }.get(name)
        mesh_report = mesh_case(name, stage, surfaces, interior, refined=refined)
        export_mesh_vtk(stage)
        preview = render_case(stage)
        persist_case(name, stage, surfaces, asset_report, mesh_report, preview, auxiliary, case_name=case_name)
        (stage / "geometry" / "auxiliary.scad").parent.mkdir(parents=True, exist_ok=True)
        (stage / "geometry" / "auxiliary.scad").write_text(code, encoding="utf-8")
        write_json(build_dir / "demo-config.json", {
            "schema_version": 1,
            "case_name": case_name,
            "title": TITLES[name],
            "primary_geometry": "OpenSCAD preferred with authoritative CAD/GIS fallback" if openscad_preferred else "CAD/GIS source-derived surface",
            "auxiliary_geometry": "OpenSCAD display-only guide",
            "mesh": {"backend": "snappyHexMesh", "profile": "refined" if refined else "draft", "solver_started": False},
        })
        (build_dir / "auxiliary.scad").write_text(code, encoding="utf-8")
        write_json(build_dir / "latest-build-report.json", json.loads((stage / "DEMO_BUILD_REPORT.json").read_text()))
        previous_target = target if target.exists() else legacy_to_backup
        if previous_target:
            report_hash = sha256(previous_target / "DEMO_BUILD_REPORT.json")[:12]
            backup = CASES / ".showcase-backups" / f"{previous_target.name}-{report_hash}"
            backup.parent.mkdir(parents=True, exist_ok=True)
            if backup.exists():
                raise FileExistsError(f"showcase backup already exists: {backup}")
            previous_target.replace(backup)
            try:
                stage.replace(target)
            except Exception:
                backup.replace(previous_target)
                raise
        else:
            stage.replace(target)
    return json.loads((target / "DEMO_BUILD_REPORT.json").read_text())


def main() -> int:
    parser = argparse.ArgumentParser(description="Build geometry-only OpenFOAM Workbench showcase Cases")
    parser.add_argument("--demo", choices=DEMO_ORDER, action="append", help="build one or more demos in launch order")
    parser.add_argument("--case-suffix", default="", help="append a safe suffix to create independent Cases")
    parser.add_argument("--openscad-preferred", action="store_true", help="build rack, data-center and building extrusions in OpenSCAD")
    parser.add_argument("--refined", action="store_true", help="use bounded, locally refined showcase mesh settings")
    parser.add_argument("--urban-height-inventory", type=Path, help="explicit reviewed height inventory for a new suffixed urban Case")
    parser.add_argument("--audit-existing", action="store_true", help="recheck only previously built suffixed showcase Cases, without remeshing")
    parser.add_argument(
        "--replace-generated",
        action="store_true",
        help="replace only a Case previously produced by this builder and retain a content-addressed backup",
    )
    args = parser.parse_args()
    names = args.demo or list(DEMO_ORDER)
    names = sorted(dict.fromkeys(names), key=DEMO_ORDER.index)
    reports = []
    for name in names:
        if args.audit_existing:
            reports.append(audit_existing(name, args.case_suffix))
            print(f"[showcase] audited {reports[-1]['case_name']}", flush=True)
            continue
        print(f"[showcase] building {name}", flush=True)
        reports.append(build_one(name, replace_generated=args.replace_generated, case_suffix=args.case_suffix,
                                 openscad_preferred=args.openscad_preferred, refined=args.refined,
                                 urban_height_inventory=args.urban_height_inventory))
        print(f"[showcase] completed {name}: {reports[-1]['case_name']}", flush=True)
    print(json.dumps({"ok": True, "cases": [report["case_name"] for report in reports]}, indent=2))
    return 0


def audit_existing(name: str, suffix: str) -> dict:
    if not re.fullmatch(r"_[a-zA-Z0-9_]+", suffix):
        raise ValueError("audit-existing requires an explicit safe nonempty suffix")
    case_name = CASE_NAMES[name] + suffix
    case = CASES / case_name
    report_path = case / "DEMO_BUILD_REPORT.json"
    report = json.loads(report_path.read_text())
    if report.get("demo") != name or report.get("case_name") != case_name or report.get("solver_started") is not False:
        raise ValueError("refusing to audit a Case without the matching geometry-only builder report")
    metadata_path = case / ".viscfd_metadata.json"
    metadata = json.loads(metadata_path.read_text())
    report["mesh"]["ordinary_check"] = check_basic_mesh(case, "log.checkMesh.basic.recheck")
    quality = report["mesh"]["quality"]
    quality["strict_mesh_ok"] = "Mesh OK." in (case / "log.checkMesh").read_text()
    params = metadata["workflow"]["geometry"]["params"]
    params["mesh_quality"].update({"strict_full_check_passed": quality["strict_mesh_ok"],
                                    "severity": "pass" if quality["strict_mesh_ok"] else "warn", "metrics": quality})
    modules = params.get("modules", [])
    primary = [module for module in modules if not module.get("display_only")]
    if primary and all(module.get("source_kind") == "openscad" for module in primary) and not (case / "freeform.scad").exists():
        programs = []
        sources = list((case / "source").rglob("model.scad"))
        for module in primary:
            name_token = module["name"]
            matches = [source for source in sources if f"module {name_token}()" in source.read_text()]
            if len(matches) != 1:
                raise ValueError(f"ambiguous OpenSCAD source for {name_token}")
            programs.append(matches[0].read_text().strip().removesuffix(name_token + "();"))
            module.update({"source_provider": "openscad", "source_id": "source_openscad"})
        programs.extend(module["name"] + "();" for module in primary)
        auxiliary_code = (case / "source" / "openscad" / "auxiliary.scad").read_text()
        programs.append("module Visual_Auxiliary() {\n" + auxiliary_code + "\n}\nVisual_Auxiliary();")
        (case / "freeform.scad").write_text("\n".join(programs) + "\n", encoding="utf-8")
        params.update({"source": "openscad", "scad_path": str(case / "freeform.scad")})
        params["geometry_inspection"]["sources"] = [{"source_id": "source_openscad", "provider": "openscad",
            "label": "freeform.scad", "module_ids": [module["entity_id"] for module in primary]},
            *[source for source in params["geometry_inspection"]["sources"] if source["source_id"] == "source_openscad_auxiliary"]]
    write_json(report_path, report)
    write_json(metadata_path, metadata)
    write_json(DATABASE / name / "workbench-demo" / suffix.lstrip("_") / "latest-build-report.json", report)
    return report


if __name__ == "__main__":
    raise SystemExit(main())
