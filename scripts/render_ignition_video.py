"""Render an ignition-process MP4 from VTK snapshots.

The browser result viewer is interactive, but video export is better done
offline: read the foamToVTK snapshots with PyVista, render flame iso-surfaces
off-screen, write PNG frames, then encode them with ffmpeg.
"""

from __future__ import annotations

import argparse
from functools import cache
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("PYVISTA_OFF_SCREEN", "true")

import pyvista as pv
from PIL import Image, ImageDraw, ImageFont


PROJECT_ROOT = Path(__file__).resolve().parents[1]
EXTRACT_FLAME_SCRIPT = PROJECT_ROOT / "scripts" / "extract_flame.py"
_SNAP_RE = re.compile(r"(\d+)$")


def _snap_index(path: Path) -> int:
    match = _SNAP_RE.search(path.name)
    return int(match.group(1)) if match else -1


def _fmt_level(level: float) -> str:
    return f"{level:.0e}"


def _list_snapshots(case: Path) -> list[Path]:
    vtk_root = case / "VTK"
    if not vtk_root.is_dir():
        raise RuntimeError(f"VTK/ not found in {case}")
    snapshots = sorted(
        [d for d in vtk_root.iterdir() if d.is_dir() and (d / "internal.vtu").exists()],
        key=_snap_index,
    )
    if not snapshots:
        raise RuntimeError("no VTK snapshots with internal.vtu")
    return snapshots


def _series_times(case: Path) -> dict[str, float]:
    series = case / "VTK" / f"{case.name}.vtm.series"
    if not series.exists():
        return {}
    try:
        payload = json.loads(series.read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    return {
        Path(str(entry.get("name", ""))).stem: float(entry["time"])
        for entry in payload.get("files", [])
        if entry.get("name") and isinstance(entry.get("time"), (int, float))
    }


def _sample_snapshots(snapshots: list[Path], max_frames: int | None) -> list[Path]:
    if not max_frames or max_frames <= 0 or len(snapshots) <= max_frames:
        return snapshots
    if max_frames == 1:
        return [snapshots[-1]]
    indices = {
        round(i * (len(snapshots) - 1) / (max_frames - 1))
        for i in range(max_frames)
    }
    return [snapshots[i] for i in sorted(indices)]


def _extract_flame(case: Path, field: str, levels: list[float], workers: int) -> dict:
    cmd = [
        sys.executable,
        str(EXTRACT_FLAME_SCRIPT),
        "--case",
        str(case),
        "--field",
        field,
        "--workers",
        str(workers),
        "--levels",
        *[str(level) for level in levels],
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    if proc.returncode != 0:
        raise RuntimeError(
            f"extract_flame failed rc={proc.returncode}: {proc.stderr[-2000:]}"
        )
    return json.loads(proc.stdout)


def _bounds_union(bounds: list[tuple[float, float, float, float, float, float]]) -> tuple[float, ...]:
    if not bounds:
        return (-1.0, 1.0, -1.0, 1.0, -1.0, 1.0)
    return (
        min(b[0] for b in bounds),
        max(b[1] for b in bounds),
        min(b[2] for b in bounds),
        max(b[3] for b in bounds),
        min(b[4] for b in bounds),
        max(b[5] for b in bounds),
    )


def _collect_context_bounds(snapshots: list[Path], levels: list[float]) -> tuple[float, ...]:
    scene_bounds: list[tuple[float, float, float, float, float, float]] = []
    fallback_bounds: list[tuple[float, float, float, float, float, float]] = []
    latest_boundary = snapshots[-1] / "boundary"
    if latest_boundary.is_dir():
        for vtp in latest_boundary.glob("*.vtp"):
            try:
                bounds = tuple(pv.read(str(vtp)).bounds)
            except Exception:
                pass
            else:
                fallback_bounds.append(bounds)
                name = vtp.stem.lower()
                if not any(
                    token in name
                    for token in ("atmosphere", "open", "floor", "ground", "ceiling", "concrete")
                ):
                    scene_bounds.append(bounds)
    for snap in snapshots:
        for level in levels:
            flame = snap / f"flame_iso_{_fmt_level(level)}.vtp"
            if flame.exists():
                try:
                    scene_bounds.append(tuple(pv.read(str(flame)).bounds))
                except Exception:
                    pass
    return _bounds_union(scene_bounds or fallback_bounds)


def _camera_for(bounds: tuple[float, ...]) -> tuple[tuple[float, float, float], ...]:
    xmin, xmax, ymin, ymax, zmin, zmax = bounds
    cx = (xmin + xmax) * 0.5
    cy = (ymin + ymax) * 0.5
    cz = (zmin + zmax) * 0.5
    span = max(xmax - xmin, ymax - ymin, zmax - zmin, 1.0)
    distance = span * 1.6
    return (
        (cx + distance * 0.9, cy - distance * 1.1, cz + distance * 0.75),
        (cx, cy, cz),
        (0.0, 0.0, 1.0),
    )


def _add_boundary_context(plotter: pv.Plotter, snapshot: Path, fallback: Path) -> None:
    boundary_dir = snapshot / "boundary"
    if not boundary_dir.is_dir():
        boundary_dir = fallback / "boundary"
    if not boundary_dir.is_dir():
        return
    for vtp in sorted(boundary_dir.glob("*.vtp")):
        try:
            mesh = pv.read(str(vtp))
        except Exception:
            continue
        name = vtp.stem.lower()
        if any(
            token in name
            for token in ("atmosphere", "open", "floor", "ground", "ceiling", "concrete")
        ):
            continue
        if "ignition" in name or "burner" in name:
            plotter.add_mesh(mesh, color="#ef3b24", opacity=0.92, show_edges=False)
        elif "cardboard" in name or "carton" in name:
            plotter.add_mesh(mesh, color="#c9965a", opacity=0.20, show_edges=False)
        elif "wood" in name or "pallet" in name:
            plotter.add_mesh(mesh, color="#8b5a2b", opacity=0.24, show_edges=False)
        elif "steel" in name or "rack" in name:
            plotter.add_mesh(mesh, color="#252a30", opacity=0.48, show_edges=False)
        else:
            plotter.add_mesh(mesh, color="#1f2933", opacity=0.20, show_edges=False)


def _add_flame(plotter: pv.Plotter, snapshot: Path, levels: list[float]) -> int:
    colors = ["#ffcc33", "#ff7a1a", "#f4f1de", "#ff3b1f"]
    opacities = [0.52, 0.68, 0.86, 0.95]
    count = 0
    for idx, level in enumerate(levels):
        flame = snapshot / f"flame_iso_{_fmt_level(level)}.vtp"
        if not flame.exists():
            continue
        try:
            mesh = pv.read(str(flame))
        except Exception:
            continue
        if mesh.n_points == 0:
            continue
        plotter.add_mesh(
            mesh,
            color=colors[idx % len(colors)],
            opacity=opacities[idx % len(opacities)],
            smooth_shading=True,
        )
        count += 1
    return count


def _render_frames(
    snapshots: list[Path],
    levels: list[float],
    frame_dir: Path,
    window_size: tuple[int, int],
    series_times: dict[str, float],
) -> tuple[int, int]:
    if frame_dir.exists():
        shutil.rmtree(frame_dir)
    frame_dir.mkdir(parents=True, exist_ok=True)
    keyframe_dir = frame_dir / "_keyframes"
    keyframe_dir.mkdir()
    bounds = _collect_context_bounds(snapshots, levels)
    camera = _camera_for(bounds)
    fallback = snapshots[-1]
    rendered_flame_files = 0

    pv.OFF_SCREEN = True
    for frame_idx, snap in enumerate(snapshots):
        plotter = pv.Plotter(off_screen=True, window_size=window_size)
        plotter.set_background("white")
        _add_boundary_context(plotter, snap, fallback)
        rendered_flame_files += _add_flame(plotter, snap, levels)
        plotter.camera_position = camera
        plotter.show(
            screenshot=str(keyframe_dir / f"keyframe_{frame_idx:05d}.png"),
            auto_close=True,
        )
    return len(snapshots), rendered_flame_files


@cache
def _frame_font() -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    font_path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    if font_path.exists():
        return ImageFont.truetype(str(font_path), 24)
    return ImageFont.load_default()


def _write_labeled_frame(image: Image.Image, output: Path, time_value: float) -> None:
    draw = ImageDraw.Draw(image)
    label = f"t = {time_value:.2f} s"
    box = draw.textbbox((0, 0), label, font=_frame_font())
    width = box[2] - box[0]
    height = box[3] - box[1]
    draw.rounded_rectangle((18, 16, width + 42, height + 36), radius=8, fill=(255, 255, 255, 215))
    draw.text((30, 22), label, fill=(17, 24, 39), font=_frame_font())
    image.save(output)


def _interpolate_frames(
    snapshots: list[Path],
    frame_dir: Path,
    series_times: dict[str, float],
    inbetween_frames: int,
) -> int:
    keyframe_dir = frame_dir / "_keyframes"
    keyframes = sorted(keyframe_dir.glob("keyframe_*.png"))
    if len(keyframes) != len(snapshots):
        raise RuntimeError("rendered keyframe count does not match selected snapshots")

    times = [series_times.get(snap.name, float(_snap_index(snap))) for snap in snapshots]
    output_index = 0
    for index in range(len(keyframes) - 1):
        with Image.open(keyframes[index]) as source_image, Image.open(keyframes[index + 1]) as target_image:
            source = source_image.convert("RGB")
            target = target_image.convert("RGB")
            for step in range(inbetween_frames + 1):
                alpha = step / (inbetween_frames + 1)
                image = source.copy() if step == 0 else Image.blend(source, target, alpha)
                time_value = times[index] + (times[index + 1] - times[index]) * alpha
                _write_labeled_frame(image, frame_dir / f"frame_{output_index:05d}.png", time_value)
                output_index += 1

    with Image.open(keyframes[-1]) as final_image:
        _write_labeled_frame(
            final_image.convert("RGB"),
            frame_dir / f"frame_{output_index:05d}.png",
            times[-1],
        )
    shutil.rmtree(keyframe_dir)
    return output_index + 1


def _encode_mp4(frame_dir: Path, output: Path, fps: int) -> None:
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg not found on PATH")
    output.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-framerate",
        str(fps),
        "-i",
        str(frame_dir / "frame_%05d.png"),
        "-vf",
        "pad=ceil(iw/2)*2:ceil(ih/2)*2",
        "-pix_fmt",
        "yuv420p",
        str(output),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed rc={proc.returncode}: {proc.stderr[-2000:]}")


def _default_output(case: Path) -> Path:
    return case / "postProcessing" / "videos" / "ignition.mp4"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True, type=Path)
    parser.add_argument("--field", default="Qdot")
    parser.add_argument("--levels", nargs="+", type=float, default=[5e4, 2e5, 5e5])
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--fps", type=int, default=15)
    parser.add_argument("--width", type=int, default=1440)
    parser.add_argument("--height", type=int, default=900)
    parser.add_argument("--max-frames", type=int, default=0)
    parser.add_argument("--inbetween-frames", type=int, default=2)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--extract-flame", action="store_true")
    args = parser.parse_args()

    t0 = time.time()
    case = args.case.resolve()
    output = args.output.resolve() if args.output else _default_output(case)
    frame_dir = output.parent / f"{output.stem}_frames"

    try:
        snapshots = _list_snapshots(case)
        series_times = _series_times(case)
        extraction = None
        if args.extract_flame:
            extraction = _extract_flame(case, args.field, args.levels, args.workers)
        selected = _sample_snapshots(snapshots, args.max_frames or None)
        n_keyframes, n_flame_files = _render_frames(
            selected,
            args.levels,
            frame_dir,
            (args.width, args.height),
            series_times,
        )
        n_frames = _interpolate_frames(
            selected,
            frame_dir,
            series_times,
            max(0, args.inbetween_frames),
        )
        _encode_mp4(frame_dir, output, args.fps)
    except Exception as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2

    print(json.dumps({
        "case_path": str(case),
        "field": args.field,
        "levels": args.levels,
        "snapshots_total": len(snapshots),
        "keyframes_rendered": n_keyframes,
        "frames_rendered": n_frames,
        "flame_files_rendered": n_flame_files,
        "fps": args.fps,
        "output": str(output),
        "frame_dir": str(frame_dir),
        "size_bytes": output.stat().st_size,
        "extraction": extraction,
        "elapsed_seconds": round(time.time() - t0, 2),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
