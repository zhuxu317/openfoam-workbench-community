"""Render a registered Case's saved geometry or inlet definition as a gallery cover."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

import numpy as np
import pyvista as pv

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from core.case_access import revision
from core.case_configuration import read_config
from core.case_paths import validate_case_path
from core.example_cases import COVERS_ROOT, load_example_case_state, upsert_example_case


def render_boxes(plotter: pv.Plotter, geometry: dict, groups: list[dict]) -> None:
    boxes = geometry.get("boxes") or []
    if not boxes:
        raise ValueError("The saved configuration has no boxes to render.")
    roles = {member: group.get("semantic_role") for group in groups for member in group.get("member_ids", [])}
    colors = {"cardboard": "#bd8b55", "wood_pallet": "#69513c"}
    extents = []
    for box in boxes:
        position, size = box["position_m"], box["size_m"]
        bounds = tuple(value for start, length in zip(position, size) for value in (start, start + length))
        extents.append(bounds)
        plotter.add_mesh(pv.Box(bounds=bounds), color=colors.get(roles.get(box["name"]), "#718096"),
                         show_edges=True, edge_color="#475569", line_width=0.5)
    low = [min(item[2 * axis] for item in extents) for axis in range(3)]
    high = [max(item[2 * axis + 1] for item in extents) for axis in range(3)]
    center = [(a + b) / 2 for a, b in zip(low, high)]
    span = max(b - a for a, b in zip(low, high))
    plotter.camera_position = [(center[0] + 1.3 * span, center[1] - 1.7 * span, center[2] + 1.1 * span),
                               center, (0, 0, 1)]
    plotter.camera.parallel_projection = True
    plotter.camera.parallel_scale = span * 0.75


def render_inlet(plotter: pv.Plotter, geometry: dict, inlet: dict) -> None:
    low, high = geometry["domain_min_m"], geometry["domain_max_m"]
    if inlet["patch"] != "boundary_xmin" or inlet["spatial_profile"] != "parabolic_y":
        raise ValueError("This cover renderer supports only a saved parabolic boundary_xmin definition.")
    if abs(inlet["origin_y_m"] - low[1]) > 1e-9 or abs(inlet["height_m"] - (high[1] - low[1])) > 1e-9:
        raise ValueError("The saved inlet profile does not span the saved channel height.")
    times, means = zip(*inlet["time_values_s_mps"])
    sample_time = min(0.03, times[-1])
    mean = float(np.interp(sample_time, times, means))
    y = np.linspace(low[1], high[1], 40)
    eta = (y - inlet["origin_y_m"]) / inlet["height_m"]
    speed = 6 * mean * eta * (1 - eta)
    plotter.add_mesh(pv.Box(bounds=(low[0], high[0], low[1], high[1], low[2], high[2])),
                     color="#d6e7ee", opacity=0.22, show_edges=True, edge_color="#477089", line_width=2)
    yy, zz = np.meshgrid(y, np.linspace(low[2], high[2], 5), indexing="ij")
    face = pv.StructuredGrid(np.full_like(yy, low[0]), yy, zz)
    face.point_data["U"] = np.repeat(speed[:, None], 5, axis=1).ravel(order="F")
    plotter.add_mesh(face, scalars="U", cmap="viridis", show_scalar_bar=False, opacity=0.95)
    for fraction in (0.17, 0.33, 0.5, 0.67, 0.83):
        position_y = low[1] + fraction * inlet["height_m"]
        local_speed = 6 * mean * fraction * (1 - fraction)
        arrow = pv.Arrow(start=(low[0] + 0.012, position_y, (low[2] + high[2]) / 2),
                         direction=(1, 0, 0), scale=local_speed * 3.5,
                         tip_radius=0.08, shaft_radius=0.025)
        plotter.add_mesh(arrow, color="#e67e32")
    curve = pv.lines_from_points(np.column_stack((low[0] - 2.3 * speed, y,
                                                  np.full_like(y, (low[2] + high[2]) / 2))))
    plotter.add_mesh(curve.tube(radius=0.0013), color="#cf5b32")
    plotter.camera_position = [(high[0] + 0.18, low[1] - 0.32, high[2] + 0.24),
                               ((low[0] + high[0]) / 2, (low[1] + high[1]) / 2, (low[2] + high[2]) / 2),
                               (0, 0, 1)]
    plotter.camera.parallel_projection = True
    plotter.camera.parallel_scale = 0.16
    plotter.add_text(f"INLET DEFINITION  t = {sample_time:.2f} s", position="upper_left",
                     font_size=15, color="#334155")


def render_mesh_geometry(plotter: pv.Plotter, case: Path, focus_patch: str = "", view_plane: str = "xy") -> None:
    if not (case / "constant/polyMesh/points").is_file():
        raise ValueError("Generate a real blockMesh before rendering a mesh-geometry cover.")
    # Read a temporary input-only copy so a .foam marker never changes the source Case.
    with tempfile.TemporaryDirectory(prefix="example-cover-") as temporary:
        staged = Path(temporary) / "case"
        staged.mkdir()
        for directory in ("0", "system"):
            if (case / directory).is_dir():
                shutil.copytree(case / directory, staged / directory)
        (staged / "constant").mkdir()
        shutil.copytree(case / "constant/polyMesh", staged / "constant/polyMesh")
        marker = staged / "case.foam"
        marker.touch()
        reader = pv.OpenFOAMReader(str(marker))
        reader.set_active_time_value(0)
        mesh = reader.read()
        internal = mesh["internalMesh"]
        surface = internal.extract_surface(algorithm="dataset_surface")
        plotter.add_mesh(surface, color="#b9d3dc", opacity=0.8 if view_plane == "yz" else 1,
                         show_edges=internal.n_cells <= 3000,
                         edge_color="#8ca9b4", line_width=0.5, lighting=True)
        boundary = mesh["boundary"]
        highlights = {
            "movingWall": "#d95839", "cylinder": "#d95839",
            "heatedWall": "#d95839", "hotWall": "#d95839", "hot": "#d95839",
            "cooledWall": "#397eae", "coldWall": "#397eae", "cold": "#397eae",
            "inlet": "#3e977b", "poolFire": "#d95839",
            "lowerWallStartup": "#d95839", "lowerWall": "#d95839",
        }
        xmin, xmax, ymin, ymax, zmin, zmax = internal.bounds
        span = max(xmax - xmin, ymax - ymin, zmax - zmin)
        if focus_patch and focus_patch not in boundary.keys():
            raise ValueError(f"Focus patch {focus_patch} is absent from the actual mesh.")
        focus_bounds = boundary[focus_patch].bounds if focus_patch else None
        frame = span * 0.76
        if focus_bounds:
            pxmin, pxmax, *_ = focus_bounds
            frame = min(frame, max((pxmax - pxmin) * 0.4, (ymax - ymin) * 1.25))
        for patch, color in highlights.items():
            if patch not in boundary.keys() or not boundary[patch].n_cells:
                continue
            if view_plane == "yz":
                if patch in {"cold", "coldWall", "cooledWall"}:
                    continue  # The opposite wall is occluded from this physical camera angle.
                plotter.add_mesh(boundary[patch], color=color, opacity=1, lighting=False)
                continue
            edge = boundary[patch].extract_surface(algorithm="dataset_surface").extract_feature_edges(
                boundary_edges=True, feature_edges=False, manifold_edges=False,
                non_manifold_edges=False)
            if not edge.n_cells:
                continue
            edge.points[:, 2] = zmax + span * 0.005
            plotter.add_mesh(edge.tube(radius=frame * 0.006), color=color, lighting=False)
        center = ((xmin + xmax) / 2, (ymin + ymax) / 2, (zmin + zmax) / 2)
        if focus_patch:
            pxmin, pxmax, *_ = focus_bounds
            center = (pxmax + (ymax - ymin) * 0.4, center[1], center[2])
        plotter.camera_position = (
            [(xmax + 2 * frame, center[1], center[2]), center, (0, 1, 0)]
            if view_plane == "yz" else
            [(center[0], center[1], zmax + 2 * frame), center, (0, 1, 0)]
        )
        plotter.camera.parallel_projection = True
        plotter.camera.parallel_scale = frame
        plotter.add_text("NATIVE MESH GEOMETRY  /  NOT A SOLVED FIELD", position="upper_left",
                         font_size=12, color="#334155")
        if view_plane == "yz":
            plotter.add_text("HOT WALL VIEW  /  COLD WALL OPPOSITE", position="lower_left",
                             font_size=11, color="#334155")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True, type=Path)
    parser.add_argument("--kind", required=True, choices=("box_geometry", "inlet_definition", "mesh_geometry"))
    parser.add_argument("--focus-patch", default="")
    parser.add_argument("--view-plane", choices=("xy", "yz"), default="xy")
    args = parser.parse_args()
    case = validate_case_path(str(args.case))
    state = load_example_case_state()
    entry = next((item for item in state["entries"].values()
                  if item.get("source_type") == "case" and Path(item["case_path"]).resolve() == case), None)
    if entry is None:
        raise ValueError("Register the source Case in Example Cases before rendering its cover.")
    config = read_config(case)
    if args.kind != "mesh_geometry" and (config is None or config.geometry is None):
        raise ValueError("A saved geometry configuration is required for a factual cover.")
    data = config.model_dump(mode="json") if config is not None else {}
    before = revision(case)
    os.environ.setdefault("PYVISTA_OFF_SCREEN", "true")
    pv.OFF_SCREEN = True
    plotter = pv.Plotter(off_screen=True, window_size=(800, 800))
    try:
        plotter.set_background("#eff4f6")
        plotter.enable_anti_aliasing("ssaa")
        if args.kind == "box_geometry":
            render_boxes(plotter, data["geometry"], data.get("geometry_groups", []))
        elif args.kind == "inlet_definition":
            if not data.get("inlet_function"):
                raise ValueError("The saved Case has no inlet function to illustrate.")
            render_inlet(plotter, data["geometry"], data["inlet_function"])
        else:
            render_mesh_geometry(plotter, case, args.focus_patch, args.view_plane)
        COVERS_ROOT.mkdir(parents=True, exist_ok=True)
        key = entry["key"]
        descriptor, temporary = tempfile.mkstemp(prefix=f".{key}.", suffix=".png", dir=COVERS_ROOT)
        os.close(descriptor)
        try:
            plotter.screenshot(temporary)
            if revision(case) != before:
                raise RuntimeError("Source Case changed during cover rendering; retry from its new revision.")
            Path(temporary).replace(COVERS_ROOT / f"{key}.png")
        finally:
            Path(temporary).unlink(missing_ok=True)
    finally:
        plotter.close()
    scope = {"box_geometry": "saved geometry", "inlet_definition": "boundary definition, not a solved field",
             "mesh_geometry": "actual mesh geometry, not a solved field"}
    manifest = {"case_name": case.name, "source_revision": before, "render_kind": args.kind,
                "scope": scope[args.kind]}
    (COVERS_ROOT / f"{key}.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    url = f"/case/gallery/cover/{key}?v={before[:12]}"
    upsert_example_case({**entry, "thumbnail_url": url, "cover_source_revision": before,
                         "cover_kind": args.kind})
    print(json.dumps({"key": key, "image": str(COVERS_ROOT / f"{key}.png"), "url": url,
                      "source_revision": before, "render_kind": args.kind}))


if __name__ == "__main__":
    main()
