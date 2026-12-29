#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MEDIA_ROOT = PROJECT_ROOT / "benchmark_runs/20260811-result-media-v1"


def ratio(value: str) -> float:
    numerator, separator, denominator = value.partition("/")
    if not separator:
        return float(value)
    return float(numerator) / float(denominator)


def probe_video(path: Path, ffprobe: str = "ffprobe") -> dict:
    process = subprocess.run(
        [
            ffprobe, "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=codec_name,width,height,pix_fmt,r_frame_rate,nb_frames,duration",
            "-of", "json", str(path),
        ],
        capture_output=True,
        text=True,
    )
    if process.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {path}: {process.stderr[-1000:]}")
    payload = json.loads(process.stdout)
    streams = payload.get("streams") or []
    if len(streams) != 1:
        raise RuntimeError(f"expected one primary video stream in {path}")
    return streams[0]


def verify_manifest(path: Path, ffprobe: str = "ffprobe") -> dict:
    manifest = json.loads(path.read_text())
    video = path.parent / str(manifest.get("video") or "")
    failures = []
    if not video.is_file() or video.stat().st_size == 0:
        failures.append("declared MP4 is missing or empty")
        stream = {}
    else:
        stream = probe_video(video, ffprobe)
    expected = {
        "codec_name": "h264",
        "width": 1920,
        "height": 1080,
        "pix_fmt": "yuv420p",
    }
    for key, value in expected.items():
        if stream.get(key) != value:
            failures.append(f"ffprobe {key}={stream.get(key)!r}; expected {value!r}")
    try:
        actual_fps = ratio(str(stream.get("r_frame_rate") or "0"))
    except (ValueError, ZeroDivisionError):
        actual_fps = 0.0
    if not math.isclose(actual_fps, 15.0, abs_tol=1e-6):
        failures.append(f"ffprobe fps={actual_fps}; expected 15")
    if manifest.get("codec") != "H.264":
        failures.append("manifest codec is not H.264")
    if manifest.get("pixel_format") != "yuv420p":
        failures.append("manifest pixel format is not yuv420p")
    if manifest.get("resolution") != [1920, 1080] or manifest.get("fps") != 15:
        failures.append("manifest resolution/fps is not 1920x1080 at 15 fps")
    camera = manifest.get("camera") or {}
    if camera.get("parallel_projection") is not True:
        failures.append("camera is not a fixed parallel projection")
    color = manifest.get("color_range") or {}
    if color.get("mode") != "fixed" or not all(
        isinstance(color.get(key), (int, float)) for key in ("minimum", "maximum")
    ):
        failures.append("color range is not fixed and numeric")
    source_hash = manifest.get("source_hash") or {}
    if source_hash.get("algorithm") != "sha256" or len(str(source_hash.get("value") or "")) != 64:
        failures.append("source hash is not a declared SHA-256")
    if not manifest.get("case_id") or not manifest.get("run_id") or not manifest.get("field"):
        failures.append("manifest lacks case/run/field provenance")
    return {
        "manifest": str(path),
        "video": str(video),
        "case_id": manifest.get("case_id"),
        "variant": manifest.get("variant"),
        "region": manifest.get("region"),
        "field": manifest.get("field"),
        "time_range_s": manifest.get("time_range_s"),
        "ffprobe": stream,
        "passed": not failures,
        "failures": failures,
    }


def verify_tree(media_root: Path, ffprobe: str = "ffprobe") -> dict:
    manifests = sorted(media_root.rglob("video-manifest.json"))
    if not manifests:
        raise RuntimeError(f"no video manifests found under {media_root}")
    rows = [verify_manifest(path, ffprobe) for path in manifests]
    return {
        "schema": "prepfoam-benchmark-video-verification-v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "media_root": str(media_root),
        "manifest_count": len(rows),
        "passed_count": sum(row["passed"] for row in rows),
        "failed_count": sum(not row["passed"] for row in rows),
        "passed": all(row["passed"] for row in rows),
        "videos": rows,
    }


def atomic_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n")
    temporary.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--media-root", type=Path, default=DEFAULT_MEDIA_ROOT)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    media_root = args.media_root.resolve()
    ffprobe = shutil.which("ffprobe")
    if ffprobe is None:
        raise RuntimeError("ffprobe is required for independent MP4 verification")
    payload = verify_tree(media_root, ffprobe)
    output = args.output or media_root / "video-verification.json"
    atomic_json(output, payload)
    print(json.dumps(payload, indent=2))
    return 0 if payload["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
