"""Normalize untrusted reference uploads in the isolated visualization runtime."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import subprocess
import warnings

from PIL import Image, ImageOps

MAX_BYTES = 40 * 1024 * 1024
MAX_PIXELS = 25_000_000
MAX_PAGES = 8
MAX_TEXT = 40_000
MAX_SIDE = 1600
IMAGE_FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}


def normalize_image(source: Path, target: Path, expected_format: str | None = None) -> dict:
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(source) as original:
            if expected_format and original.format != expected_format:
                raise ValueError("image content does not match its extension")
            if original.width * original.height > MAX_PIXELS:
                raise ValueError("image exceeds decoded pixel limit")
            original.verify()
        with Image.open(source) as original:
            dimensions = [original.width, original.height]
            frame_count = getattr(original, "n_frames", 1)
            picture = ImageOps.exif_transpose(original).convert("RGB")
            picture.thumbnail((MAX_SIDE, MAX_SIDE))
            picture.save(target, format="PNG")
    return {"original_size_px": dimensions, "frame_count": frame_count,
            "frames_processed": 1, "frames_truncated": frame_count > 1}


def command(argv: list[str], *, stdout=None) -> subprocess.CompletedProcess:
    return subprocess.run(argv, check=True, timeout=60, stdout=stdout or subprocess.PIPE,
                          stderr=subprocess.PIPE, env={**os.environ, "LC_ALL": "C"})


def convert(source: Path, output: Path) -> dict:
    if source.is_symlink() or not source.is_file():
        raise ValueError("reference must be a regular file")
    if not 0 < source.stat().st_size <= MAX_BYTES:
        raise ValueError("reference exceeds file size limit or is empty")
    suffix = source.suffix.lower()
    if suffix not in {*IMAGE_FORMATS, ".pdf"}:
        raise ValueError("only PNG, JPEG, WebP and PDF references are supported")
    # A fresh directory makes failed conversions disposable, never an update in place.
    output.mkdir(parents=False, exist_ok=False)
    result = {"schema_version": 1, "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
              "visuals": [], "text": "", "text_truncated": False}
    if suffix in IMAGE_FORMATS:
        target = output / "page-001.png"
        result.update(normalize_image(source, target, IMAGE_FORMATS[suffix]))
        result["visuals"] = [target.name]
    else:
        info = command(["pdfinfo", str(source)]).stdout.decode("utf-8", errors="replace")
        fields = dict(line.split(":", 1) for line in info.splitlines() if ":" in line)
        pages = int(fields.get("Pages", "0").strip())
        if pages < 1:
            raise ValueError("PDF has no readable pages")
        if fields.get("Encrypted", "").strip().startswith("yes"):
            raise ValueError("encrypted PDF references are not supported")
        count = min(pages, MAX_PAGES)
        command(["pdftoppm", "-png", "-scale-to", str(MAX_SIDE), "-f", "1", "-l",
                 str(count), str(source), str(output / "render")])
        rendered = sorted(output.glob("render-*.png"))
        if len(rendered) != count:
            raise ValueError("PDF renderer did not produce every requested page")
        for index, page in enumerate(rendered, 1):
            target = output / f"page-{index:03d}.png"
            normalize_image(page, target, "PNG")
            page.unlink()
            result["visuals"].append(target.name)
        text_path = output / "extracted.txt"
        with text_path.open("wb") as stream:
            command(["pdftotext", "-layout", "-f", "1", "-l", str(count), str(source), "-"],
                    stdout=stream)
        with text_path.open(encoding="utf-8", errors="replace") as stream:
            excerpt = stream.read(MAX_TEXT + 1)
        text_path.unlink()
        result.update(pages_total=pages, pages_processed=count, pages_truncated=count < pages,
                      text=excerpt[:MAX_TEXT], text_truncated=len(excerpt) > MAX_TEXT)
    (output / "manifest.json").write_text(json.dumps(result, indent=2, ensure_ascii=True) + "\n")
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    resource.setrlimit(resource.RLIMIT_AS, (2 * 1024**3, 2 * 1024**3))
    resource.setrlimit(resource.RLIMIT_FSIZE, (64 * 1024**2, 64 * 1024**2))
    resource.setrlimit(resource.RLIMIT_CPU, (90, 90))
    try:
        result = convert(args.source.absolute(), args.output.absolute())
    except (ValueError, OSError, subprocess.SubprocessError, Image.DecompressionBombError,
            Image.DecompressionBombWarning) as exc:
        # Do not echo subprocess arguments, extracted document text, or filesystem paths.
        reason = "conversion_timeout" if isinstance(exc, subprocess.TimeoutExpired) else "invalid_reference"
        print(json.dumps({"ok": False, "error": reason, "error_type": type(exc).__name__}))
        return 1
    print(json.dumps({"ok": True, "visual_count": len(result["visuals"])}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
