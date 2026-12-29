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

try:
    from .render_openfoam_video import FIELD_DEFAULTS, camera_from_bounds, event
except ImportError:
    from render_openfoam_video import FIELD_DEFAULTS, camera_from_bounds, event


def sampled_surface_series(
    root: Path,
    surface_name: str,
    field: str,
) -> tuple[list[tuple[Path, float]], list[float]]:
    snapshots: list[tuple[Path, float]] = []
    excluded: list[float] = []
    for time_dir in root.iterdir() if root.is_dir() else ():
        if not time_dir.is_dir():
            continue
        try:
            time_value = float(time_dir.name)
        except ValueError:
            continue
        candidates = [
            time_dir / f"{surface_name}.vtp",
            *sorted(time_dir.glob(f"{surface_name}_*.vtp")),
        ]
        path = next((candidate for candidate in candidates if candidate.is_file()), None)
        if path is None:
            excluded.append(time_value)
            continue
        mesh = pv.read(path)
        if field not in mesh.array_names:
            excluded.append(time_value)
            continue
        snapshots.append((path, time_value))
    snapshots.sort(key=lambda row: row[1])
    excluded.sort()
    if len(snapshots) < 2:
        raise RuntimeError(
            f"sampled surface {surface_name!r} has only {len(snapshots)} snapshots "
            f"containing {field!r} under {root}"
        )
    return snapshots, excluded


def sampled_source_hash(
    snapshots: list[tuple[Path, float]],
    source_manifest: Path | None,
    surface_name: str,
    field: str,
    geometry_paths: list[Path] | None = None,
) -> str:
    digest = hashlib.sha256()
    if source_manifest and source_manifest.is_file():
        digest.update(source_manifest.read_bytes())
    digest.update(surface_name.encode())
    digest.update(field.encode())
    for path, time_value in snapshots:
        digest.update(f"{time_value:.17g}".encode())
        digest.update(path.name.encode())
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    for path in geometry_paths or []:
        digest.update(path.name.encode())
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    return digest.hexdigest()


def scalar_name(mesh: pv.DataSet, field: str) -> str:
    if field not in mesh.array_names:
        raise RuntimeError(f"field {field!r} is absent from sampled surface")
    if field != "U":
        return field
    values = mesh[field]
    name = "U_magnitude"
    mesh[name] = abs(values) if values.ndim == 1 else ((values ** 2).sum(axis=1) ** 0.5)
    return name


def render_frames(
    snapshots: list[tuple[Path, float]],
    frame_dir: Path,
    field: str,
    color_range: tuple[float, float],
    width: int,
    height: int,
    run_id: str,
    case_id: str,
    variant: str,
    surface_name: str,
    progress_log: Path,
    geometry_overlays: list[tuple[Path, pv.DataSet]],
    focus_geometry: bool,
    sprinkler_position: tuple[float, float, float] | None = None,
    sprinkler_activation_time: float | None = None,
) -> tuple[dict, dict, str]:
    frame_dir.mkdir(parents=True, exist_ok=True)
    first = pv.read(snapshots[0][0])
    if first.n_points == 0:
        raise RuntimeError(f"sampled surface {surface_name!r} is empty")
    dimensions = (
        first.bounds.x_max - first.bounds.x_min,
        first.bounds.y_max - first.bounds.y_min,
        first.bounds.z_max - first.bounds.z_min,
    )
    view_axis = min(range(3), key=lambda axis: dimensions[axis])
    camera_bounds = first.bounds
    if focus_geometry and geometry_overlays:
        bounds = [mesh.bounds for _, mesh in geometry_overlays]
        x_values = [value for item in bounds for value in (item.x_min, item.x_max)]
        y_values = [value for item in bounds for value in (item.y_min, item.y_max)]
        z_values = [value for item in bounds for value in (item.z_min, item.z_max)]
        if sprinkler_position is not None:
            x_values.append(sprinkler_position[0])
            y_values.append(sprinkler_position[1])
            z_values.append(sprinkler_position[2])
        camera_bounds = pv.Box(bounds=(
            min(x_values),
            max(x_values),
            min(y_values),
            max(y_values),
            min(z_values),
            max(z_values),
        )).bounds
    camera = camera_from_bounds(camera_bounds, "region0", view_axis)
    metadata = FIELD_DEFAULTS.get(field, {"label": field, "unit": "", "cmap": "viridis"})
    association = "point" if field in first.point_data else "cell"
    pv.OFF_SCREEN = True
    for index, (path, time_value) in enumerate(snapshots):
        mesh = pv.read(path)
        name = scalar_name(mesh, field)
        plotter = pv.Plotter(off_screen=True, window_size=(width, height))
        plotter.set_background("#020617" if focus_geometry else "#f8fafc")
        plotter.add_mesh(
            mesh,
            scalars=name,
            clim=color_range,
            cmap=metadata["cmap"],
            show_edges=False,
            nan_color="#020617",
            preference=association,
            scalar_bar_args={
                "title": (
                    f"{metadata['label']} [{metadata['unit']}]"
                    if metadata["unit"]
                    else metadata["label"]
                ),
                "vertical": True,
                "position_x": 0.86,
                "position_y": 0.15,
                "height": 0.7,
                "width": 0.08,
                "fmt": "%.3g",
                "color": "#f8fafc" if focus_geometry else "#0f172a",
            },
        )
        plotter.add_mesh(mesh.outline(), color="#334155", line_width=2)
        for geometry_path, geometry in geometry_overlays:
            name = geometry_path.stem.lower()
            color = "#d6a15d" if "cardboard" in name else "#8b5e3c" if "wood" in name else "#64748b"
            opacity = 0.88 if "cardboard" in name else 0.62 if "wood" in name else 0.8
            plotter.add_mesh(
                geometry,
                color=color,
                opacity=opacity,
                show_edges=True,
                edge_color="#334155",
                line_width=1,
            )
        sprinkler_state = "not configured"
        if sprinkler_position is not None:
            activated = (
                sprinkler_activation_time is not None
                and time_value >= sprinkler_activation_time
            )
            sprinkler_state = (
                f"activated at {sprinkler_activation_time:.3f} s"
                if sprinkler_activation_time is not None
                else "RTI monitoring"
            )
            marker_radius = 0.012 * max(dimensions)
            plotter.add_mesh(
                pv.Sphere(
                    radius=marker_radius,
                    center=sprinkler_position,
                    theta_resolution=20,
                    phi_resolution=20,
                ),
                color="#22d3ee" if activated else "#f59e0b",
                smooth_shading=True,
            )
        plotter.camera_position = (
            camera["position"],
            camera["focal_point"],
            camera["view_up"],
        )
        plotter.camera.parallel_projection = True
        plotter.camera.parallel_scale = camera["parallel_scale"]
        overlay = (
            f"Run: {run_id}\nCase: {case_id}\nVariant: {variant}\n"
            f"Surface: {surface_name}\n{metadata['label']} [{metadata['unit']}]\n"
            f"OpenFOAM time = {time_value:.3f} s\nSprinkler: {sprinkler_state}\n"
            f"Geometry: {', '.join(path.stem for path, _ in geometry_overlays) or 'none'}"
        )
        plotter.add_text(
            overlay,
            position=(28, height - 220),
            font_size=13,
            color="#e2e8f0" if focus_geometry else "#0f172a",
        )
        plotter.show(screenshot=str(frame_dir / f"frame_{index:05d}.png"), auto_close=True)
        event(
            progress_log,
            "render",
            (index + 1) / len(snapshots),
            f"rendered sampled-surface frame {index + 1}/{len(snapshots)}",
            time=time_value,
        )
    return camera, metadata, association


def encode(frame_dir: Path, output: Path, fps: int, progress_log: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg is not installed")
    event(progress_log, "encode", 0.0, "encoding H.264 MP4")
    process = subprocess.run(
        [
            ffmpeg,
            "-y",
            "-framerate",
            str(fps),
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
        ],
        capture_output=True,
        text=True,
    )
    if process.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {process.stderr[-2000:]}")
    event(progress_log, "encode", 1.0, "H.264 MP4 complete")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-case", required=True, type=Path)
    parser.add_argument("--source-manifest", type=Path)
    parser.add_argument("--sampled-root", required=True, type=Path)
    parser.add_argument("--surface-name", required=True)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--media-run-id", required=True)
    parser.add_argument("--case-id", required=True)
    parser.add_argument("--variant", required=True)
    parser.add_argument("--field", required=True, choices=["T", "U", "Qdot", "CO2"])
    parser.add_argument("--color-min", required=True, type=float)
    parser.add_argument("--color-max", required=True, type=float)
    parser.add_argument("--fps", type=int, default=15)
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--keep-frames", action="store_true")
    parser.add_argument("--sprinkler-position", nargs=3, type=float)
    parser.add_argument("--sprinkler-activation-time", type=float)
    parser.add_argument("--geometry-stl", action="append", default=[], type=Path)
    parser.add_argument("--focus-geometry", action="store_true")
    args = parser.parse_args()

    started = time.monotonic()
    source_case = args.source_case.resolve()
    source_manifest = args.source_manifest.resolve() if args.source_manifest else None
    sampled_root = args.sampled_root.resolve()
    output_dir = args.output_dir.resolve()
    geometry_paths = [path.resolve() for path in args.geometry_stl]
    output_dir.mkdir(parents=True, exist_ok=True)
    frame_dir = output_dir / "frames"
    progress_log = output_dir / "progress.jsonl"
    progress_log.unlink(missing_ok=True)
    video = output_dir / f"{args.case_id}-{args.variant}-{args.surface_name}-{args.field}.mp4"
    try:
        if args.color_max <= args.color_min:
            raise ValueError("color max must exceed color min")
        snapshots, excluded_times = sampled_surface_series(
            sampled_root, args.surface_name, args.field
        )
        missing_geometry = [str(path) for path in geometry_paths if not path.is_file()]
        if missing_geometry:
            raise FileNotFoundError(
                "geometry overlay files are missing: " + ", ".join(missing_geometry)
            )
        geometry_overlays = [(path, pv.read(path)) for path in geometry_paths]
        empty_geometry = [str(path) for path, mesh in geometry_overlays if mesh.n_points == 0]
        if empty_geometry:
            raise RuntimeError(
                "geometry overlay files are empty: " + ", ".join(empty_geometry)
            )
        event(
            progress_log,
            "inventory",
            1.0,
            f"found {len(snapshots)} sampled-surface snapshots",
            excluded_times=excluded_times,
        )
        digest = sampled_source_hash(
            snapshots, source_manifest, args.surface_name, args.field, geometry_paths
        )
        camera, metadata, association = render_frames(
            snapshots,
            frame_dir,
            args.field,
            (args.color_min, args.color_max),
            args.width,
            args.height,
            args.run_id,
            args.case_id,
            args.variant,
            args.surface_name,
            progress_log,
            geometry_overlays,
            args.focus_geometry,
            tuple(args.sprinkler_position) if args.sprinkler_position else None,
            args.sprinkler_activation_time,
        )
        encode(frame_dir, video, args.fps, progress_log)
        manifest = {
            "schema_version": 2,
            "media_type": "Simulation Result",
            "scientific_classification": "simulation_result",
            "run_id": args.run_id,
            "media_run_id": args.media_run_id,
            "case_id": args.case_id,
            "variant": args.variant,
            "source_case": str(source_case),
            "source_manifest": str(source_manifest) if source_manifest else None,
            "source_hash": {"algorithm": "sha256", "value": digest},
            "source_representation": "OpenFOAM sampled surface with static Case geometry overlays",
            "surface_name": args.surface_name,
            "geometry_overlays": [
                {
                    "path": str(path),
                    "name": path.stem,
                    "points": mesh.n_points,
                    "cells": mesh.n_cells,
                    "rendering": "translucent surface with visible edges",
                }
                for path, mesh in geometry_overlays
            ],
            "camera_focus": "geometry_overlays" if args.focus_geometry else "sampled_surface",
            "sprinkler": {
                "position": args.sprinkler_position,
                "activation_time_s": args.sprinkler_activation_time,
                "marker": "amber before activation; cyan at and after measured RTI trigger",
            } if args.sprinkler_position else None,
            "field": args.field,
            "field_label": metadata["label"],
            "unit": metadata["unit"],
            "scalar_association": association,
            "time_range_s": [snapshots[0][1], snapshots[-1][1]],
            "snapshot_count": len(snapshots),
            "excluded_snapshot_times_s": excluded_times,
            "camera": camera,
            "color_range": {
                "mode": "fixed",
                "minimum": args.color_min,
                "maximum": args.color_max,
                "colormap": metadata["cmap"],
            },
            "frame_sampling": "one PNG per available solver sample",
            "fps": args.fps,
            "expected_duration_seconds": round(len(snapshots) / args.fps, 6),
            "resolution": [args.width, args.height],
            "codec": "H.264",
            "pixel_format": "yuv420p",
            "video": video.name,
            "size_bytes": video.stat().st_size,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "elapsed_seconds": round(time.monotonic() - started, 3),
        }
        (output_dir / "video-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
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
