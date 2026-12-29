#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("PYVISTA_OFF_SCREEN", "true")

import pyvista as pv


FIELD_DEFAULTS = {
    "T": {"label": "Temperature", "unit": "K", "cmap": "inferno"},
    "U": {"label": "Velocity magnitude", "unit": "m/s", "cmap": "viridis"},
    "Qdot": {"label": "Heat release rate density", "unit": "W/m³", "cmap": "inferno"},
    "CO2": {"label": "CO₂ mass fraction", "unit": "kg/kg", "cmap": "cividis"},
    "C3H6": {"label": "Propylene mass fraction", "unit": "kg/kg", "cmap": "plasma"},
    "chemistryQdot": {"label": "Solid chemistry heat rate", "unit": "W/m³", "cmap": "inferno"},
    "solidMassLossRate": {"label": "Solid mass-loss rate density", "unit": "kg/m³/s", "cmap": "inferno"},
    "rho": {"label": "Density", "unit": "kg/m³", "cmap": "viridis"},
    "PMMA": {"label": "PMMA mass fraction", "unit": "1", "cmap": "viridis"},
    "PMMA_INT": {"label": "PMMA intermediate mass fraction", "unit": "1", "cmap": "viridis"},
    "PMMA_CHAR": {"label": "PMMA char mass fraction", "unit": "1", "cmap": "viridis"},
}


def event(path: Path, phase: str, progress: float, message: str, **extra) -> None:
    payload = {
        "at": datetime.now(timezone.utc).isoformat(),
        "phase": phase,
        "progress": round(max(0.0, min(1.0, progress)), 4),
        "message": message,
        **extra,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as stream:
        stream.write(json.dumps(payload, separators=(",", ":")) + "\n")


def read_series(vtk_root: Path) -> list[tuple[Path, float]]:
    series_files = sorted(vtk_root.glob("*.vtm.series"))
    if not series_files:
        raise RuntimeError(f"no .vtm.series found under {vtk_root}")
    payload = json.loads(series_files[0].read_text())
    snapshots = []
    for row in payload.get("files", []):
        path = vtk_root / str(row.get("name") or "")
        if path.is_file():
            snapshots.append((path, float(row["time"])))
    if len(snapshots) < 2:
        raise RuntimeError("simulation video requires at least two real solver snapshots")
    return snapshots


def source_hash(
    source_case: Path,
    source_manifest: Path | None,
    region: str,
    field: str,
) -> tuple[str, list[str]]:
    digest = hashlib.sha256()
    if source_manifest and source_manifest.is_file():
        digest.update(source_manifest.read_bytes())
    source_fields = ["rho"] if field == "solidMassLossRate" else [field]
    digest.update(region.encode())
    digest.update(field.encode())
    roots = sorted(source_case.glob("processor[0-9]*")) or [source_case]
    for root in roots:
        for time_dir in sorted(root.iterdir(), key=lambda path: path.name):
            if not time_dir.is_dir():
                continue
            try:
                float(time_dir.name)
            except ValueError:
                continue
            for source_field in source_fields:
                field_path = (
                    time_dir / source_field
                    if region == "region0"
                    else time_dir / region / source_field
                )
                if not field_path.is_file():
                    continue
                digest.update(str(field_path.relative_to(source_case)).encode())
                with field_path.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
    return digest.hexdigest(), source_fields


def read_internal(snapshot: Path) -> pv.UnstructuredGrid:
    directory = snapshot.with_suffix("")
    internal = directory / "internal.vtu"
    if not internal.is_file():
        raise RuntimeError(f"missing VTK internal field: {internal}")
    return pv.read(internal)


def filter_snapshots_for_field(
    snapshots: list[tuple[Path, float]], field: str
) -> tuple[list[tuple[Path, float]], list[float]]:
    source_field = "rho" if field == "solidMassLossRate" else field
    available = []
    excluded = []
    for snapshot, time_value in snapshots:
        if source_field in read_internal(snapshot).array_names:
            available.append((snapshot, time_value))
        else:
            excluded.append(time_value)
    if len(available) < 2:
        raise RuntimeError(
            f"field {source_field!r} is present in only {len(available)} VTK snapshots; "
            "a simulation video requires at least two"
        )
    return available, excluded


def scalar_mesh(
    mesh: pv.UnstructuredGrid, field: str, region: str = "region0"
) -> tuple[pv.DataSet, str, dict]:
    if field not in mesh.array_names:
        raise RuntimeError(f"field {field!r} is absent; available={mesh.array_names}")
    scalar_name = field
    if field == "U":
        scalar_name = "U_magnitude"
        mesh[scalar_name] = abs(mesh[field]) if mesh[field].ndim == 1 else (
            (mesh[field] ** 2).sum(axis=1) ** 0.5
        )
    if region != "region0" and field == "solidMassLossRate":
        bounds = mesh.bounds
        origin = (
            (bounds.x_min + bounds.x_max) * 0.5,
            (bounds.y_min + bounds.y_max) * 0.5,
            (bounds.z_min + bounds.z_max) * 0.5,
        )
        section = mesh.slice(normal=(0.0, 1.0, 0.0), origin=origin)
        if section.n_points:
            return section, scalar_name, {
                "type": "plane",
                "normal": [0.0, 1.0, 0.0],
                "origin": "region_center",
            }
    if region != "region0":
        surface = mesh.extract_surface(algorithm="dataset_surface")
        if surface.n_points == 0:
            raise RuntimeError("the solid-region exterior surface is empty")
        return surface, scalar_name, {"type": "exterior_surface"}
    bounds = mesh.bounds
    origin = (
        (bounds.x_min + bounds.x_max) * 0.5,
        (bounds.y_min + bounds.y_max) * 0.5,
        (bounds.z_min + bounds.z_max) * 0.5,
    )
    sliced = mesh.slice(normal=(1.0, 0.0, 0.0), origin=origin)
    if sliced.n_points == 0:
        raise RuntimeError("the reproducible x-midplane slice is empty")
    return sliced, scalar_name, {
        "type": "plane",
        "normal": [1.0, 0.0, 0.0],
        "origin": "domain_center",
    }


def derive_solid_mass_loss_rate(
    mesh: pv.UnstructuredGrid,
    previous: pv.UnstructuredGrid | None,
    delta_t: float | None,
) -> None:
    derived = False
    for association in ("point_data", "cell_data"):
        current_data = getattr(mesh, association)
        if "rho" not in current_data:
            continue
        current = current_data["rho"]
        if previous is None or delta_t is None or delta_t <= 0:
            rate = current * 0.0
        else:
            previous_data = getattr(previous, association)
            if "rho" not in previous_data or len(previous_data["rho"]) != len(current):
                raise RuntimeError("solid density topology changed between video snapshots")
            rate = ((previous_data["rho"] - current) / delta_t).clip(min=0.0)
        current_data["solidMassLossRate"] = rate
        derived = True
    if not derived:
        raise RuntimeError("solidMassLossRate requires the solid-region rho field")


def camera_from_bounds(
    bounds, region: str = "region0", view_axis_override: int | None = None
) -> dict:
    center = (
        (bounds.x_min + bounds.x_max) * 0.5,
        (bounds.y_min + bounds.y_max) * 0.5,
        (bounds.z_min + bounds.z_max) * 0.5,
    )
    dimensions = (
        bounds.x_max - bounds.x_min,
        bounds.y_max - bounds.y_min,
        bounds.z_max - bounds.z_min,
    )
    span = max(*dimensions, 1e-9)
    ordered_axes = sorted(range(3), key=lambda axis: (dimensions[axis], axis))
    thin_axis = ordered_axes[0]
    genuinely_thin = dimensions[thin_axis] <= 0.25 * max(
        dimensions[ordered_axes[1]], 1e-9
    )
    if view_axis_override is not None or region == "region0" or genuinely_thin:
        view_axis = (
            view_axis_override
            if view_axis_override is not None
            else (0 if region == "region0" else thin_axis)
        )
        position = list(center)
        position[view_axis] += 2.2 * span
        view_up = [0.0, 1.0, 0.0] if view_axis == 2 else [0.0, 0.0, 1.0]
        displayed_dimensions = [
            value for axis, value in enumerate(dimensions) if axis != view_axis
        ]
        projection_axis = f"+{'xyz'[view_axis]}"
        parallel_scale = 0.58 * max(*displayed_dimensions, 1e-9)
    else:
        diagonal = 2**-0.5
        position = [
            center[0] + 2.2 * span * diagonal,
            center[1] + 2.2 * span * diagonal,
            center[2],
        ]
        view_up = [0.0, 0.0, 1.0]
        projection_axis = "diagonal(+x,+y)"
        parallel_scale = 0.58 * max(
            dimensions[2],
            (dimensions[0] ** 2 + dimensions[1] ** 2) ** 0.5,
            1e-9,
        )
    return {
        "position": position,
        "focal_point": list(center),
        "view_up": view_up,
        "projection_axis": projection_axis,
        "parallel_projection": True,
        "parallel_scale": parallel_scale,
    }


def render_frames(
    snapshots: list[tuple[Path, float]],
    frame_dir: Path,
    field: str,
    color_range: tuple[float, float],
    width: int,
    height: int,
    run_label: str,
    region: str,
    progress_log: Path,
) -> tuple[dict, dict, dict]:
    frame_dir.mkdir(parents=True, exist_ok=True)
    first = read_internal(snapshots[0][0])
    if field == "solidMassLossRate":
        derive_solid_mass_loss_rate(first, None, None)
    _first_section, _first_scalar, first_display_geometry = scalar_mesh(
        first, field, region
    )
    view_axis_override = (
        1
        if first_display_geometry.get("type") == "plane"
        and first_display_geometry.get("normal") == [0.0, 1.0, 0.0]
        else None
    )
    camera = camera_from_bounds(first.bounds, region, view_axis_override)
    metadata = FIELD_DEFAULTS.get(field, {"label": field, "unit": "", "cmap": "viridis"})
    pv.OFF_SCREEN = True
    previous_mesh = None
    previous_time = None
    for index, (snapshot, time_value) in enumerate(snapshots):
        mesh = read_internal(snapshot)
        if field == "solidMassLossRate":
            derive_solid_mass_loss_rate(
                mesh,
                previous_mesh,
                None if previous_time is None else time_value - previous_time,
            )
        section, scalar_name, display_geometry = scalar_mesh(mesh, field, region)
        scalar_preference = (
            "cell"
            if field == "solidMassLossRate"
            and display_geometry.get("type") == "exterior_surface"
            and scalar_name in section.cell_data
            else "point"
        )
        display_geometry["scalar_association"] = scalar_preference
        plotter = pv.Plotter(off_screen=True, window_size=(width, height))
        plotter.set_background("#f8fafc")
        plotter.add_mesh(
            section,
            scalars=scalar_name,
            clim=color_range,
            cmap=metadata["cmap"],
            show_edges=False,
            scalar_bar_args={
                "title": f"{metadata['label']} [{metadata['unit']}]" if metadata["unit"] else metadata["label"],
                "vertical": True,
                "position_x": 0.86,
                "position_y": 0.15,
                "height": 0.7,
                "width": 0.08,
                "fmt": "%.3g",
            },
            preference=scalar_preference,
        )
        plotter.add_mesh(mesh.outline(), color="#334155", line_width=2)
        plotter.camera_position = (
            camera["position"], camera["focal_point"], camera["view_up"]
        )
        plotter.camera.parallel_projection = True
        plotter.camera.parallel_scale = camera["parallel_scale"]
        run_id, case_variant = run_label.removeprefix("run ").split(" · ", 1)
        case_id, variant = case_variant.rsplit("/", 1)
        overlay = (
            f"Run: {run_id}\nCase: {case_id}\nVariant: {variant}\n"
            f"Region: {region}\n"
            f"{metadata['label']} [{metadata['unit']}]\n"
            f"OpenFOAM time = {time_value:.3f} s"
        )
        plotter.add_text(overlay, position=(28, height - 220), font_size=13, color="#0f172a")
        plotter.show(screenshot=str(frame_dir / f"frame_{index:05d}.png"), auto_close=True)
        previous_mesh = mesh
        previous_time = time_value
        event(
            progress_log,
            "render",
            (index + 1) / len(snapshots),
            f"rendered frame {index + 1}/{len(snapshots)}",
            time=time_value,
        )
    return camera, metadata, display_geometry


def encode(
    frame_dir: Path,
    output: Path,
    fps: int,
    snapshot_hold_seconds: float,
    progress_log: Path,
) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg is not installed")
    event(progress_log, "encode", 0.0, "encoding H.264 MP4")
    input_fps = 1.0 / snapshot_hold_seconds if snapshot_hold_seconds > 0 else float(fps)
    command = [
        ffmpeg,
        "-y",
        "-framerate",
        f"{input_fps:.12g}",
        "-i",
        str(frame_dir / "frame_%05d.png"),
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "18",
        "-r",
        str(fps),
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(output),
    ]
    process = subprocess.run(command, capture_output=True, text=True)
    if process.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {process.stderr[-2000:]}")
    event(progress_log, "encode", 1.0, "H.264 MP4 complete")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-case", required=True, type=Path)
    parser.add_argument("--source-manifest", type=Path)
    parser.add_argument("--vtk-root", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--media-run-id", required=True)
    parser.add_argument("--case-id", required=True)
    parser.add_argument("--variant", required=True)
    parser.add_argument("--region", default="region0")
    parser.add_argument("--field", required=True)
    parser.add_argument("--color-min", required=True, type=float)
    parser.add_argument("--color-max", required=True, type=float)
    parser.add_argument("--fps", type=int, default=15)
    parser.add_argument("--snapshot-hold-seconds", type=float, default=0.0)
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args()

    started = time.monotonic()
    source_case = args.source_case.resolve()
    source_manifest = args.source_manifest.resolve() if args.source_manifest else None
    vtk_root = args.vtk_root.resolve()
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    frame_dir = output_dir / "frames"
    progress_log = output_dir / "progress.jsonl"
    region_name = "" if args.region == "region0" else f"-{args.region}"
    video = output_dir / f"{args.case_id}-{args.variant}{region_name}-{args.field}.mp4"
    manifest_path = output_dir / "video-manifest.json"
    try:
        if args.color_max <= args.color_min:
            raise ValueError("color max must exceed color min")
        snapshots = read_series(vtk_root)
        snapshots, excluded_times = filter_snapshots_for_field(snapshots, args.field)
        event(
            progress_log,
            "inventory",
            1.0,
            f"found {len(snapshots)} VTK snapshots containing {args.field}",
            excluded_times=excluded_times,
        )
        digest, source_fields = source_hash(
            source_case, source_manifest, args.region, args.field
        )
        camera, field_metadata, display_geometry = render_frames(
            snapshots,
            frame_dir,
            args.field,
            (args.color_min, args.color_max),
            args.width,
            args.height,
            f"run {args.run_id} · {args.case_id}/{args.variant}",
            args.region,
            progress_log,
        )
        snapshot_hold_seconds = (
            args.snapshot_hold_seconds
            if args.snapshot_hold_seconds > 0
            else 1.0 / args.fps
        )
        encode(
            frame_dir,
            video,
            args.fps,
            args.snapshot_hold_seconds,
            progress_log,
        )
        manifest = {
            "schema_version": 2,
            "media_type": "Simulation Result",
            "scientific_classification": "simulation_result",
            "run_id": args.run_id,
            "media_run_id": args.media_run_id,
            "case_id": args.case_id,
            "variant": args.variant,
            "region": args.region,
            "source_case": str(source_case),
            "source_manifest": str(source_manifest) if source_manifest else None,
            "source_hash": {"algorithm": "sha256", "value": digest},
            "field": args.field,
            "source_fields": source_fields,
            "field_label": field_metadata["label"],
            "unit": field_metadata["unit"],
            "time_range_s": [snapshots[0][1], snapshots[-1][1]],
            "snapshot_count": len(snapshots),
            "excluded_snapshot_times_s": excluded_times,
            "camera": camera,
            "display_geometry": display_geometry,
            "color_range": {
                "mode": "fixed",
                "minimum": args.color_min,
                "maximum": args.color_max,
                "colormap": field_metadata["cmap"],
            },
            "fps": args.fps,
            "snapshot_hold_seconds": snapshot_hold_seconds,
            "expected_duration_seconds": round(
                len(snapshots) * snapshot_hold_seconds, 6
            ),
            "resolution": [args.width, args.height],
            "codec": "H.264",
            "pixel_format": "yuv420p",
            "video": video.name,
            "size_bytes": video.stat().st_size,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "elapsed_seconds": round(time.monotonic() - started, 3),
        }
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
        if not args.keep_frames:
            shutil.rmtree(frame_dir)
        event(progress_log, "complete", 1.0, "video and manifest complete")
        print(json.dumps(manifest, indent=2))
        return 0
    except Exception as error:
        event(progress_log, "failed", 1.0, str(error))
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
