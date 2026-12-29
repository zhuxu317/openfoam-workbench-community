"""Shared STL preview metadata used by geometry adapters."""

from __future__ import annotations

import re
import struct
from pathlib import Path

from core.case_paths import DEFAULT_CASES_ROOT, current_workspace_case_root


_VALID_MODULE_NAME_RE = re.compile(r"^(Solid|Fuel|Visual)_([A-Z][a-zA-Z0-9]*)_([A-Z][a-zA-Z0-9]*)$")


def case_asset_url(case_dir: Path, filename: str) -> str:
    workspace = current_workspace_case_root()
    if workspace is not None and case_dir == workspace:
        return f"/results/workspace-static/{filename}"
    try:
        relative = case_dir.relative_to(DEFAULT_CASES_ROOT).as_posix()
    except ValueError:
        relative = case_dir.name
    return f"/results/static/{relative}/{filename}"


def stl_bbox(path: Path) -> tuple[list[float], list[float], int]:
    """Return (min_xyz, max_xyz, n_triangles) for a local STL file."""
    data = path.read_bytes()
    head = data[:512].lower()
    is_ascii = head.startswith(b"solid") and b"facet" in head
    lo = [float("inf")] * 3
    hi = [float("-inf")] * 3
    n_tri = 0

    if is_ascii:
        text = data.decode("ascii", errors="ignore")
        for line in text.splitlines():
            fields = line.strip().split()
            if len(fields) == 4 and fields[0] == "vertex":
                values = [float(value) for value in fields[1:]]
                lo = [min(old, value) for old, value in zip(lo, values)]
                hi = [max(old, value) for old, value in zip(hi, values)]
        n_tri = sum(1 for line in text.splitlines() if line.strip().startswith("facet normal"))
    elif len(data) >= 84:
        (n_tri,) = struct.unpack_from("<I", data, 80)
        for index in range(n_tri):
            base = 84 + 50 * index + 12
            for vertex in range(3):
                values = struct.unpack_from("<fff", data, base + 12 * vertex)
                lo = [min(old, value) for old, value in zip(lo, values)]
                hi = [max(old, value) for old, value in zip(hi, values)]

    if n_tri == 0 or any(value == float("inf") for value in lo):
        return [0, 0, 0], [0, 0, 0], 0
    return lo, hi, n_tri


def module_meta(name: str) -> dict:
    match = _VALID_MODULE_NAME_RE.match(name)
    if not match:
        return {"name": name, "role": "Solid", "material": "Unknown", "label": name, "well_formed": False}
    return {"name": name, "role": match.group(1), "material": match.group(2), "label": match.group(3), "well_formed": True}


def preview_module(case_dir: Path, name: str, stl_path: Path) -> dict:
    bbox_min, bbox_max, n_triangles = stl_bbox(stl_path)
    meta = module_meta(name)
    version = str(stl_path.stat().st_mtime_ns)
    relative_path = stl_path.relative_to(case_dir).as_posix()
    meta.update({
        "stl_url": f"{case_asset_url(case_dir, relative_path)}?v={version}",
        "preview_key": version,
        "bbox_min": bbox_min,
        "bbox_max": bbox_max,
        "n_triangles": n_triangles,
    })
    return meta
