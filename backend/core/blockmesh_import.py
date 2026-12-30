from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException

from core.config import PROJECT_ROOT, settings
from core.native_geometry_preview import mesh_fingerprint as _mesh_fingerprint, poly_mesh_exists as _poly_mesh_exists


ADAPTER_VERSION = "openfoam-blockmesh-v3"
FOAM_BASHRC = Path(
    os.environ.get(
        "PREPFOAM_OPENFOAM_BASHRC",
        str(Path(settings.prepfoam_openfoam_root) / "etc/bashrc"),
    )
).expanduser().resolve()
PITZDAILY_SOURCE = Path(
    settings.prepfoam_openfoam_root
) / "tutorials/incompressible/simpleFoam/pitzDaily"
PITZDAILY_BLOCKMESH_SHA256 = "6f1a530f010a4a97cd9feab14a37cf1579bfbfa44d223c6c5e47e79854a6a5f5"
PITZDAILY_TEMPLATE_ID = "openfoam-v2206-incompressible-simplefoam-pitzdaily"
CACHE_ROOT = Path(os.environ.get("PREPFOAM_BLOCKMESH_CACHE", PROJECT_ROOT / "data" / ".prepfoam-cache" / "blockmesh"))
CURATED_REGISTRY = CACHE_ROOT / "curated-cases.json"
INSTALLED_TUTORIAL_REGISTRY = CACHE_ROOT / "installed-tutorials.json"
TUTORIAL_PROVENANCE = Path(".prepfoam/tutorial-source.json")
TUTORIAL_WORKING_COPY = Path(".prepfoam/tutorial-working-copy.json")
TUTORIAL_GALLERY_REGISTRY = PROJECT_ROOT / "backend" / "core" / "tutorial_registry.json"
STATE_PATH = Path(".prepfoam/blockmesh-state.json")

_CASE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
_DANGEROUS_DIRECTIVE = re.compile(r"(?m)^\s*#\s*(codeStream|calc|include|includeIfPresent|includeEtc)\b")
_DYNAMIC_LIBRARY = re.compile(r"(?m)^\s*(libs|functions)\s*(?:\(|\{)")
_SHELL_TOKEN = re.compile(r"(?i)\b(systemCall|execute|shell|allrun|allclean)\b")
_NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json_write_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    candidate = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    candidate.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    os.replace(candidate, path)


def _load_json(path: Path) -> dict:
    try:
        payload = json.loads(path.read_text())
        return payload if isinstance(payload, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return re.sub(r"//[^\n]*", "", text)


def _balanced(text: str, start: int, opening: str, closing: str) -> tuple[str, int]:
    begin = text.find(opening, start)
    if begin < 0:
        raise ValueError(f"missing {opening}")
    depth = 0
    for index in range(begin, len(text)):
        if text[index] == opening:
            depth += 1
        elif text[index] == closing:
            depth -= 1
            if depth == 0:
                return text[begin + 1:index], index + 1
    raise ValueError(f"unclosed {opening}")


def _section(text: str, keyword: str) -> str:
    match = re.search(rf"\b{re.escape(keyword)}\b", text)
    if not match:
        return ""
    body, _ = _balanced(text, match.end(), "(", ")")
    return body


def scan_blockmesh_source(path: Path) -> dict:
    return scan_blockmesh_source_text(path.read_text(errors="replace"))


def scan_blockmesh_source_text(text: str) -> dict:
    findings = []
    for match in _DANGEROUS_DIRECTIVE.finditer(text):
        findings.append({"kind": "directive", "token": match.group(1), "offset": match.start()})
    for match in _DYNAMIC_LIBRARY.finditer(_strip_comments(text)):
        findings.append({"kind": "dynamic-library-or-function", "token": match.group(1), "offset": match.start()})
    for match in _SHELL_TOKEN.finditer(_strip_comments(text)):
        findings.append({"kind": "shell-token", "token": match.group(1), "offset": match.start()})
    return {
        "safe_for_mvp": not findings,
        "findings": findings,
        "policy": "registered-tutorial-static-dictionary-v1",
    }


def tutorial_source_fingerprint(source: Path) -> str:
    from core.tutorial_evidence import chemkin_inputs
    digest = hashlib.sha256()
    for directory in ("0", "0.orig", "constant", "system"):
        root = source / directory
        if not root.is_dir():
            continue
        for path in sorted(
            (
                item
                for item in root.rglob("*")
                if item.is_file()
                and "polyMesh" not in item.relative_to(source).parts
            ),
            key=lambda item: item.relative_to(source).as_posix(),
        ):
            digest.update(path.relative_to(source).as_posix().encode())
            digest.update(b"\0")
            digest.update(path.read_bytes())
            digest.update(b"\0")
    for relative, data in sorted(chemkin_inputs(source).items()):
        digest.update(relative.encode() + b"\0" + data + b"\0")
    return digest.hexdigest()


def parse_blockmesh_summary(path: Path) -> dict:
    return parse_blockmesh_text(path.read_text(errors="replace"))


def parse_blockmesh_text(raw: str) -> dict:
    text = _strip_comments(raw)
    scale_match = re.search(rf"\b(?:scale|convertToMeters)\s+({_NUMBER})\s*;", text)
    scale = float(scale_match.group(1)) if scale_match else 1.0

    vertex_body = _section(text, "vertices")
    vertices = [
        [float(value) * scale for value in match]
        for match in re.findall(rf"\(\s*({_NUMBER})\s+({_NUMBER})\s+({_NUMBER})\s*\)", vertex_body)
    ]

    block_body = _section(text, "blocks")
    blocks = []
    pattern = re.compile(
        r"\bhex\s*\(\s*([0-9\s]+?)\s*\)\s*"
        r"(?:(?P<zone>[A-Za-z_][A-Za-z0-9_.-]*)\s*)?"
        r"\(\s*(\d+)\s+(\d+)\s+(\d+)\s*\)\s*"
        r"(simpleGrading|edgeGrading)",
        flags=re.DOTALL,
    )
    for index, match in enumerate(pattern.finditer(block_body)):
        vertex_ids = [int(value) for value in match.group(1).split()]
        blocks.append({
            "id": f"openfoam-block:region0:{index}",
            "index": index,
            "vertex_ids": vertex_ids,
            **({"cell_zone": match["zone"]} if match["zone"] else {}),
            "cell_counts": [int(match.group(i)) for i in (3, 4, 5)],
            "grading_type": match.group(6),
        })

    boundary_body = _section(text, "boundary")
    patches = []
    cursor = 0
    entry = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\{")
    while True:
        match = entry.search(boundary_body, cursor)
        if not match:
            break
        body, end = _balanced(boundary_body, match.end() - 1, "{", "}")
        type_match = re.search(r"\btype\s+([^;\s]+)\s*;", body)
        faces = _section(body, "faces")
        source_faces = [
            [int(value) for value in match.split()]
            for match in re.findall(r"\(\s*(\d+(?:\s+\d+){2,})\s*\)", faces)
        ]
        face_count = len(source_faces)
        name = match.group(1)
        links = re.findall(r"\b(neighbourPatch|sampleRegion|samplePatch)\s+([A-Za-z0-9_.-]+)\s*;", body)
        groups = re.search(r"\binGroups\s*(?:\d+\s*)?\(([^()]*)\)\s*;", body)
        patches.append({
            "id": f"openfoam-patch:region0:{name}",
            "name": name,
            "region": "region0",
            "mesh_patch_type": type_match.group(1) if type_match else "patch",
            "source_face_count": face_count,
            "source_faces": source_faces,
            "source_index": len(patches),
            **{re.sub(r"([A-Z])", r"_\1", key).lower(): value for key, value in links},
            **({"groups": groups[1].split()} if groups else {}),
        })
        cursor = end

    summary = {
        "scale": scale,
        "vertices": vertices,
        "vertex_count": len(vertices),
        "blocks": blocks,
        "block_count": len(blocks),
        "patches": patches,
        "patch_count": len(patches),
    }
    # Restrict the viewport to complete, literal straight-sided blocks. Never expand directives.
    literal = not re.search(r"[#$]|\b(?:transform|prescale|geometry|project|convertToMeters\s*\(|scale\s*\()", text)
    vertex = rf"\(\s*{_NUMBER}\s+{_NUMBER}\s+{_NUMBER}\s*\)"
    uniform = r"simpleGrading\s*\(\s*1(?:\.0*)?\s+1(?:\.0*)?\s+1(?:\.0*)?\s*\)"
    corners = r"hex\s*\(\s*(?:\d+\s+){7}\d+\s*\)\s*"
    zone_block = corners + r"(?:[A-Za-z_][A-Za-z0-9_.-]*\s*)?\(\s*\d+\s+\d+\s+\d+\s*\)\s*" + uniform
    summary["literal_hex"] = bool(literal and scale > 0 and blocks and vertices
        and not re.sub(vertex, "", vertex_body).strip() and not re.sub(zone_block, "", block_body).strip()
        and len(re.findall(r"\b(?:scale|convertToMeters)\b", text)) == int(bool(scale_match))
        and all(not _section(text, section).strip() for section in ("edges", "mergePatchPairs", "facesToProject")))
    if (summary["literal_hex"] and len(blocks) <= 128 and 8 <= len(vertices) <= 1024 and patches
            and not any("cell_zone" in block for block in blocks)):
        summary["preview_kind"] = "uniform"
    summary["editable_dimensions"] = editable_blockmesh_dimensions(summary)
    return summary


def _is_pitzdaily_topology(summary: dict) -> bool:
    return (
        summary.get("vertex_count") == 22
        and summary.get("block_count") == 5
        and [patch.get("name") for patch in summary.get("patches", [])]
        == ["inlet", "outlet", "upperWall", "lowerWall", "frontAndBack"]
        and all(len(block.get("vertex_ids", [])) == 8 for block in summary.get("blocks", []))
    )


def _is_rectangular_2d_topology(summary: dict) -> bool:
    if summary.get("vertex_count") != 8 or summary.get("block_count") != 1:
        return False
    block = summary["blocks"][0]
    if block.get("vertex_ids") != list(range(8)) or block.get("cell_counts", [0, 0, 0])[2] != 1:
        return False
    vertices = summary.get("vertices") or []
    unique_axes = [sorted({round(vertex[axis], 12) for vertex in vertices}) for axis in range(3)]
    return all(len(values) == 2 for values in unique_axes)


def rectangular_2d_editable_dimensions(summary: dict) -> list[dict]:
    if not _is_rectangular_2d_topology(summary):
        return []
    vertices = summary["vertices"]
    minima = [min(vertex[axis] for vertex in vertices) for axis in range(3)]
    maxima = [max(vertex[axis] for vertex in vertices) for axis in range(3)]
    centre = [(minima[axis] + maxima[axis]) * 0.5 for axis in range(3)]
    rows = [
        {
            "key": "domain_width", "label": "Base / outlet width", "value": maxima[0] - minima[0],
            "unit": "m", "min": 0.001, "max": 100.0, "step": 0.01,
            "description": "X extent of the rectangular domain; the centreline is preserved.",
            "start": [minima[0], minima[1], centre[2]], "end": [maxima[0], minima[1], centre[2]],
        },
        {
            "key": "side_length", "label": "Sides length", "value": maxima[1] - minima[1],
            "unit": "m", "min": 0.001, "max": 100.0, "step": 0.01,
            "description": "Y extent measured along the side patches; the lower/base coordinate is preserved.",
            "start": [maxima[0], minima[1], centre[2]], "end": [maxima[0], maxima[1], centre[2]],
        },
        {
            "key": "extrusion_thickness", "label": "2D thickness", "value": maxima[2] - minima[2],
            "unit": "m", "min": 1e-5, "max": 1.0, "step": 0.0001,
            "description": "Finite empty-direction thickness; the mesh remains one cell through Z.",
            "start": [minima[0], minima[1], minima[2]], "end": [minima[0], minima[1], maxima[2]],
        },
    ]
    return [{**row, "value": round(row["value"], 12)} for row in rows]


def editable_blockmesh_dimensions(summary: dict) -> list[dict]:
    pitzdaily = pitzdaily_editable_dimensions(summary)
    return pitzdaily or rectangular_2d_editable_dimensions(summary)


def pitzdaily_editable_dimensions(summary: dict) -> list[dict]:
    if not _is_pitzdaily_topology(summary):
        return []
    vertices = summary["vertices"]
    x_min = vertices[0][0]
    x_contraction = vertices[5][0]
    x_outlet = vertices[8][0]
    inlet_height = vertices[1][1] - vertices[0][1]
    outlet_height = vertices[10][1] - vertices[8][1]
    z_min = min(vertex[2] for vertex in vertices)
    z_max = max(vertex[2] for vertex in vertices)
    z_mid = (z_min + z_max) * 0.5
    y_bottom = min(vertex[1] for vertex in vertices)
    rows = [
        {
            "key": "inlet_height", "label": "Inlet height", "value": inlet_height,
            "unit": "m", "min": 0.001, "max": 2.0, "step": 0.001,
            "description": "Vertical opening from the upstream lower wall at y=0 to the upper wall.",
            "start": [x_min, 0.0, z_mid], "end": [x_min, inlet_height, z_mid],
        },
        {
            "key": "step_depth", "label": "Step depth", "value": -y_bottom,
            "unit": "m", "min": 0.001, "max": 2.0, "step": 0.001,
            "description": "Vertical drop from y=0 to the downstream lower wall behind the backward-facing step.",
            "start": [0.0, 0.0, z_mid], "end": [0.0, y_bottom, z_mid],
        },
        {
            "key": "inlet_extension", "label": "Inlet extension", "value": -x_min,
            "unit": "m", "min": 0.001, "max": 5.0, "step": 0.001,
            "description": "Distance from the inlet patch to the backward-facing step at x=0.",
            "start": [x_min, inlet_height, z_mid], "end": [0.0, inlet_height, z_mid],
        },
        {
            "key": "contraction_start", "label": "Contraction start", "value": x_contraction,
            "unit": "m", "min": 0.001, "max": 20.0, "step": 0.01,
            "description": "Distance from the step to the beginning of the tapered outlet section.",
            "start": [0.0, y_bottom, z_mid], "end": [x_contraction, y_bottom, z_mid],
        },
        {
            "key": "overall_length", "label": "Overall length", "value": x_outlet - x_min,
            "unit": "m", "min": 0.01, "max": 25.0, "step": 0.01,
            "description": "Full streamwise extent from inlet patch to outlet patch.",
            "start": [x_min, y_bottom, z_mid], "end": [x_outlet, y_bottom, z_mid],
        },
        {
            "key": "outlet_height", "label": "Outlet height", "value": outlet_height,
            "unit": "m", "min": 0.001, "max": 2.0, "step": 0.001,
            "description": "Full height of the outlet patch, kept symmetric about y=0.",
            "start": [x_outlet, -outlet_height * 0.5, z_mid], "end": [x_outlet, outlet_height * 0.5, z_mid],
        },
        {
            "key": "extrusion_thickness", "label": "2D thickness", "value": z_max - z_min,
            "unit": "m", "min": 1e-5, "max": 0.2, "step": 0.0001,
            "description": "Finite empty-direction thickness; the mesh remains one cell through Z.",
            "start": [x_min, 0.0, z_min], "end": [x_min, 0.0, z_max],
        },
    ]
    return [{**row, "value": round(row["value"], 12)} for row in rows]


def _replace_vertex_coordinates(source: str, coordinates: list[list[float]], scale: float) -> str:
    marker = re.search(r"\bvertices\b", source)
    if not marker:
        raise HTTPException(422, {"stage": "dimensions", "msg": "vertices section is missing"})
    opening = source.find("(", marker.end())
    if opening < 0:
        raise HTTPException(422, {"stage": "dimensions", "msg": "vertices section is malformed"})
    try:
        body, end = _balanced(source, opening, "(", ")")
    except ValueError as exc:
        raise HTTPException(422, {"stage": "dimensions", "msg": str(exc)}) from exc
    pattern = re.compile(rf"\(\s*({_NUMBER})\s+({_NUMBER})\s+({_NUMBER})\s*\)")
    matches = list(pattern.finditer(body))
    if len(matches) != len(coordinates):
        raise HTTPException(422, {"stage": "dimensions", "msg": "vertex count changed; use the dictionary editor"})
    replacements = []
    for match, vertex in zip(matches, coordinates):
        for axis, value in enumerate(vertex, start=1):
            raw = value / scale
            if abs(raw) < 5e-14:
                raw = 0.0
            replacements.append((match.start(axis), match.end(axis), f"{raw:.12g}"))
    updated = body
    for start, stop, value in reversed(replacements):
        updated = updated[:start] + value + updated[stop:]
    return source[:opening + 1] + updated + source[end - 1:]


def _transform_toposet_boxes(
    source: str,
    old_minima: list[float],
    old_maxima: list[float],
    new_minima: list[float],
    new_maxima: list[float],
) -> str:
    box_pattern = re.compile(
        rf"\bbox\s+"
        rf"\(\s*({_NUMBER})\s+({_NUMBER})\s+({_NUMBER})\s*\)\s*"
        rf"\(\s*({_NUMBER})\s+({_NUMBER})\s+({_NUMBER})\s*\)\s*;"
    )
    matches = list(box_pattern.finditer(source))
    updated = source
    for match in reversed(matches):
        segment = match.group(0)
        numbers = list(re.finditer(_NUMBER, segment))
        replacements = []
        for index, number in enumerate(numbers):
            axis = index % 3
            old_span = old_maxima[axis] - old_minima[axis]
            new_span = new_maxima[axis] - new_minima[axis]
            value = float(number.group(0))
            transformed = new_minima[axis] + (value - old_minima[axis]) * new_span / old_span
            if abs(transformed) < 5e-14:
                transformed = 0.0
            replacements.append((number.start(), number.end(), f"{transformed:.12g}"))
        for start, stop, value in reversed(replacements):
            segment = segment[:start] + value + segment[stop:]
        updated = updated[:match.start()] + segment + updated[match.end():]
    return updated


def update_blockmesh_dimensions(
    case: Path,
    values: dict[str, float],
    expected_fingerprint: str,
    workspace_trusted: bool = False,
) -> dict:
    assert_execution_allowed(case, workspace_trusted)
    block = case / "system" / "blockMeshDict"
    current_hash = sha256_file(block)
    if expected_fingerprint != current_hash:
        raise HTTPException(409, "blockMeshDict changed on disk; reload dimensions before applying")
    summary = parse_blockmesh_summary(block)
    dimensions = {row["key"]: row for row in editable_blockmesh_dimensions(summary)}
    if not dimensions:
        raise HTTPException(422, {
            "stage": "dimensions",
            "msg": "This blockMesh topology has no safe structured dimension contract; use the dictionary editor.",
        })
    unknown = sorted(set(values) - set(dimensions))
    if unknown:
        raise HTTPException(422, {"stage": "dimensions", "msg": f"Unsupported dimensions: {', '.join(unknown)}"})
    resolved = {}
    for key, row in dimensions.items():
        value = float(values.get(key, row["value"]))
        if not math.isfinite(value) or value < row["min"] or value > row["max"]:
            raise HTTPException(422, {"stage": "dimensions", "msg": f"{row['label']} must be between {row['min']} and {row['max']} m"})
        resolved[key] = value
    coordinates = [list(vertex) for vertex in summary["vertices"]]
    dependent_sources: dict[Path, tuple[str, str]] = {}
    if _is_pitzdaily_topology(summary):
        x_min = -resolved["inlet_extension"]
        x_outlet = x_min + resolved["overall_length"]
        if resolved["contraction_start"] >= x_outlet - 0.001:
            raise HTTPException(422, {
                "stage": "dimensions",
                "msg": "Overall length must leave at least 1 mm between contraction start and outlet.",
            })
        for index in (0, 1, 11, 12):
            coordinates[index][0] = x_min
        for index in (5, 6, 7, 16, 17, 18):
            coordinates[index][0] = resolved["contraction_start"]
        for index in (8, 9, 10, 19, 20, 21):
            coordinates[index][0] = x_outlet
        for index in (1, 4, 7, 12, 15, 18):
            coordinates[index][1] = resolved["inlet_height"]
        for index in (2, 5, 13, 16):
            coordinates[index][1] = -resolved["step_depth"]
        half_outlet = resolved["outlet_height"] * 0.5
        for index in (8, 19):
            coordinates[index][1] = -half_outlet
        for index in (10, 21):
            coordinates[index][1] = half_outlet
        half_thickness = resolved["extrusion_thickness"] * 0.5
        for index in range(11):
            coordinates[index][2] = -half_thickness
        for index in range(11, 22):
            coordinates[index][2] = half_thickness
    else:
        old_minima = [min(vertex[axis] for vertex in coordinates) for axis in range(3)]
        old_maxima = [max(vertex[axis] for vertex in coordinates) for axis in range(3)]
        centre_x = (old_minima[0] + old_maxima[0]) * 0.5
        centre_z = (old_minima[2] + old_maxima[2]) * 0.5
        new_minima = [
            centre_x - resolved["domain_width"] * 0.5,
            old_minima[1],
            centre_z - resolved["extrusion_thickness"] * 0.5,
        ]
        new_maxima = [
            centre_x + resolved["domain_width"] * 0.5,
            old_minima[1] + resolved["side_length"],
            centre_z + resolved["extrusion_thickness"] * 0.5,
        ]
        for vertex in coordinates:
            for axis in range(3):
                vertex[axis] = new_minima[axis] if abs(vertex[axis] - old_minima[axis]) < 1e-10 else new_maxima[axis]
        topo_set = case / "system/topoSetDict"
        if topo_set.is_file():
            original_topo = topo_set.read_text(errors="replace")
            dependent_sources[topo_set] = (
                sha256_file(topo_set),
                _transform_toposet_boxes(
                    original_topo,
                    old_minima,
                    old_maxima,
                    new_minima,
                    new_maxima,
                ),
            )
    candidate_source = _replace_vertex_coordinates(block.read_text(errors="replace"), coordinates, summary["scale"])
    if scan_blockmesh_source_text(candidate_source)["findings"]:
        raise HTTPException(403, {"stage": "trust", "msg": "The updated source contains unsupported directives"})
    with tempfile.TemporaryDirectory(prefix="prepfoam-blockmesh-dimensions-") as temp:
        worker = Path(temp) / "case"
        _prepare_worker_case(case, worker)
        (worker / "system" / "blockMeshDict").write_text(candidate_source)
        for path, (_, content) in dependent_sources.items():
            (worker / path.relative_to(case)).write_text(content)
        for command in mesh_recipe_for_source(worker):
            stage = command.split()[0]
            _run_openfoam(worker, command, f"log.{stage}.dimensions", 60)
    if sha256_file(block) != current_hash:
        raise HTTPException(409, "blockMeshDict changed while dimensions were being validated")
    for path, (fingerprint, _) in dependent_sources.items():
        if sha256_file(path) != fingerprint:
            raise HTTPException(409, f"{path.name} changed while dimensions were being validated")
    dependent_candidates = []
    for path, (_, content) in dependent_sources.items():
        candidate = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
        candidate.write_text(content)
        dependent_candidates.append((candidate, path))
    candidate = block.with_name(f".{block.name}.{uuid4().hex}.tmp")
    candidate.write_text(candidate_source)
    for dependent, destination in dependent_candidates:
        os.replace(dependent, destination)
    os.replace(candidate, block)
    mark_source_stale(case)
    preview = geometry_preview(case, workspace_trusted, force=True)
    record_valid_preview(case, preview)
    return {
        "source_fingerprint": preview["source_fingerprint"],
        "dimensions": preview["summary"].get("editable_dimensions", []),
        "preview": preview,
        "mesh_freshness": state_for_case(case)["mesh_freshness"],
    }


def update_blockmesh_source(
    case: Path,
    candidate_source: str,
    expected_fingerprint: str,
    workspace_trusted: bool = False,
) -> dict:
    assert_execution_allowed(case, workspace_trusted)
    block = case / "system" / "blockMeshDict"
    current_hash = sha256_file(block)
    if expected_fingerprint != current_hash:
        raise HTTPException(409, "blockMeshDict changed on disk; reload before applying the AI edit")
    findings = scan_blockmesh_source_text(candidate_source)["findings"]
    if findings:
        raise HTTPException(403, {
            "stage": "trust",
            "msg": "The proposed blockMeshDict contains unsupported directives.",
            "findings": findings,
        })
    original_summary = parse_blockmesh_summary(block)
    with tempfile.TemporaryDirectory(prefix="prepfoam-blockmesh-ai-edit-") as temp:
        worker = Path(temp) / "case"
        _prepare_worker_case(case, worker)
        worker_block = worker / "system" / "blockMeshDict"
        worker_block.write_text(candidate_source)
        candidate_summary = parse_blockmesh_summary(worker_block)
        original_patches = [
            (row["name"], row["mesh_patch_type"])
            for row in original_summary.get("patches", [])
        ]
        candidate_patches = [
            (row["name"], row["mesh_patch_type"])
            for row in candidate_summary.get("patches", [])
        ]
        _validate_ai_patch_contract(
            original_patches,
            candidate_patches,
            candidate_summary.get("patches", []),
        )
        for command in mesh_recipe_for_source(worker):
            stage = command.split()[0]
            _run_openfoam(worker, command, f"log.{stage}.ai-edit", 60)
    if sha256_file(block) != current_hash:
        raise HTTPException(409, "blockMeshDict changed while the AI edit was being validated")
    candidate = block.with_name(f".{block.name}.{uuid4().hex}.tmp")
    candidate.write_text(candidate_source)
    os.replace(candidate, block)
    mark_source_stale(case)
    preview = geometry_preview(case, workspace_trusted, force=True)
    record_valid_preview(case, preview)
    return {
        "source_fingerprint": preview["source_fingerprint"],
        "summary": preview["summary"],
        "preview": preview,
        "mesh_freshness": state_for_case(case)["mesh_freshness"],
    }


def _validate_ai_patch_contract(
    original_patches: list[tuple[str, str]],
    candidate_patches: list[tuple[str, str]],
    candidate_rows: list[dict] | None = None,
) -> list[str]:
    preserved = candidate_patches[:len(original_patches)]
    additions = candidate_patches[len(original_patches):]
    invalid_additions = [
        (name, patch_type)
        for name, patch_type in additions
        if (
            patch_type != "wall"
            or not _CASE_NAME.fullmatch(name)
            or name.lower().startswith(("processor", "defaultfaces"))
        )
    ]
    face_counts = {
        str(row.get("name")): int(row.get("source_face_count") or 0)
        for row in candidate_rows or []
    }
    empty_additions = [name for name, _ in additions if face_counts and face_counts.get(name, 0) <= 0]
    duplicate_names = sorted({name for name, _ in candidate_patches if sum(
        1 for candidate_name, _ in candidate_patches if candidate_name == name
    ) > 1})
    if (
        preserved != original_patches
        or len(candidate_patches) < len(original_patches)
        or len(additions) > 16
        or invalid_additions
        or empty_additions
        or duplicate_names
    ):
        raise HTTPException(422, {
            "stage": "patch_contract",
            "msg": (
                "AI geometry edits must preserve every existing Patch name, order and mesh "
                "type. A bounded geometry edit may only append non-empty wall Patches."
            ),
            "expected_prefix": original_patches,
            "proposed": candidate_patches,
            "allowed_additions": {"type": "wall", "maximum": 16},
            "invalid_additions": invalid_additions,
            "empty_additions": empty_additions,
            "duplicate_names": duplicate_names,
        })
    return [name for name, _ in additions]


def _field_patch_types(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    text = _strip_comments(path.read_text(errors="replace"))
    marker = re.search(r"\bboundaryField\b", text)
    if not marker:
        return {}
    try:
        boundary, _ = _balanced(text, marker.end(), "{", "}")
    except ValueError:
        return {}
    values: dict[str, str] = {}
    cursor = 0
    entry = re.compile(r"(?:^|\s)([A-Za-z_][A-Za-z0-9_]*)\s*\{")
    while True:
        match = entry.search(boundary, cursor)
        if not match:
            break
        try:
            body, end = _balanced(boundary, match.end() - 1, "{", "}")
        except ValueError:
            break
        type_match = re.search(r"\btype\s+([^;\s]+)\s*;", body)
        if type_match:
            values[match.group(1)] = type_match.group(1)
        cursor = end
    return values


def _poly_mesh_patch_catalog(case: Path, *, region: str = '') -> list[dict]:
    from core.case_paths import safe_case_file
    relative = f'constant/{region}/polyMesh/boundary' if region else 'constant/polyMesh/boundary'
    path = safe_case_file(case, relative)
    if not path.is_file():
        return []
    if path.stat().st_size > 2_000_000:
        return []
    text = _strip_comments(path.read_text(errors="replace"))
    count = re.search(r"(?m)^\s*\d+\s*\(", text)
    if not count:
        return []
    try:
        body, _ = _balanced(text, text.find("(", count.start()), "(", ")")
    except ValueError:
        return []
    rows = []
    cursor = 0
    entry = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\{")
    while match := entry.search(body, cursor):
        try:
            values, end = _balanced(body, match.end() - 1, "{", "}")
        except ValueError:
            break
        type_match = re.search(r"\btype\s+([^;\s]+)\s*;", values)
        faces_match = re.search(r"\bnFaces\s+(\d+)\s*;", values)
        start_match = re.search(r"\bstartFace\s+(\d+)\s*;", values)
        sample_region = re.search(r'\bsampleRegion\s+([^;\s]+)\s*;', values)
        sample_patch = re.search(r'\bsamplePatch\s+([^;\s]+)\s*;', values)
        neighbour = re.search(r'\bneighbourPatch\s+([^;\s]+)\s*;', values)
        groups = re.search(r'\binGroups\s*(?:\d+\s*)?\(([^()]*)\)\s*;', values)
        name = match.group(1)
        rows.append({
            "id": f"openfoam-patch:{region or 'region0'}:{name}",
            "name": name,
            "region": region or "region0",
            "mesh_patch_type": type_match.group(1) if type_match else "unknown",
            "mesh_face_count": int(faces_match.group(1)) if faces_match else None,
            "mesh_start_face": int(start_match.group(1)) if start_match else None,
            "sample_region": sample_region.group(1) if sample_region else None,
            "sample_patch": sample_patch.group(1) if sample_patch else None,
            "neighbour_patch": neighbour.group(1) if neighbour else None,
            "groups": groups.group(1).split() if groups else [],
            "source_index": len(rows),
            "provenance": relative,
        })
        cursor = end
    return rows


def patch_catalog(case: Path, summary: dict | None = None) -> list[dict]:
    summary = summary or parse_blockmesh_summary(case / "system" / "blockMeshDict")
    source_rows = {patch["name"]: patch for patch in summary["patches"]}
    mesh_rows = _poly_mesh_patch_catalog(case)
    catalog = []
    for patch in mesh_rows or summary["patches"]:
        source = source_rows.get(patch["name"], {})
        catalog.append({**source, **patch})
    fields: dict[str, dict[str, str]] = {}
    zero = case / "0" if (case / "0").is_dir() else case / "0.orig"
    if zero.is_dir():
        for path in sorted(zero.iterdir()):
            if path.is_file() and path.stat().st_size <= 2_000_000:
                for patch, bc_type in _field_patch_types(path).items():
                    fields.setdefault(patch, {})[path.name] = bc_type
    rows = []
    for patch in catalog:
        vertex_ids = sorted({index for face in patch.get("source_faces", []) for index in face})
        points = [summary["vertices"][index] for index in vertex_ids if index < len(summary["vertices"])]
        label_anchor = [
            sum(point[axis] for point in points) / len(points) for axis in range(3)
        ] if points else None
        rows.append({
            **patch,
            "field_boundary_conditions": fields.get(patch["name"], {}),
            "label_anchor": label_anchor,
        })
    return rows


def state_for_case(case: Path) -> dict:
    state = _load_json(case / STATE_PATH)
    source_hash = sha256_file(case / "system" / "blockMeshDict")
    preview_hash = str(state.get("geometry_preview_fingerprint") or "")
    mesh_hash = str(state.get("mesh_source_hash") or "")
    preview_mesh_hash = str(state.get("preview_mesh_fingerprint") or mesh_hash)
    return {
        **state,
        "source_fingerprint": source_hash,
        "geometry_preview_stale": preview_hash != source_hash,
        "preview_mesh_stale": bool(state.get("preview_mesh_stale", True)) or preview_mesh_hash != source_hash,
        "mesh_freshness": (
            "absent" if not _poly_mesh_exists(case)
            else "fresh" if mesh_hash == source_hash
            else "possibly-stale"
        ),
    }


def detect_dimensionality(summary: dict, face_payload: dict | None = None, check_text: str = "") -> dict:
    counts = [block["cell_counts"] for block in summary["blocks"]]
    unit_axes = [axis for axis in range(3) if counts and all(row[axis] == 1 for row in counts)]
    empty_patches = [patch["name"] for patch in summary["patches"] if patch["mesh_patch_type"] == "empty"]
    normal_axes: set[int] = set()
    if face_payload:
        patch_by_index = {patch["source_index"]: patch for patch in summary["patches"]}
        points = face_payload["points"]
        for face, patch_index in zip(face_payload["polys"], face_payload["patch_ids"]):
            patch = patch_by_index.get(patch_index)
            if not patch or patch["mesh_patch_type"] != "empty" or len(face) < 3:
                continue
            a, b, c = (points[index] for index in face[:3])
            ab = [b[i] - a[i] for i in range(3)]
            ac = [c[i] - a[i] for i in range(3)]
            normal = [
                ab[1] * ac[2] - ab[2] * ac[1],
                ab[2] * ac[0] - ab[0] * ac[2],
                ab[0] * ac[1] - ab[1] * ac[0],
            ]
            if max(abs(value) for value in normal) > 1e-12:
                normal_axes.add(max(range(3), key=lambda axis: abs(normal[axis])))
    else:
        points = summary.get("vertices") or []
        for patch in summary["patches"]:
            if patch["mesh_patch_type"] != "empty":
                continue
            for face in patch.get("source_faces", []):
                if len(face) < 3 or any(index >= len(points) for index in face[:3]):
                    continue
                a, b, c = (points[index] for index in face[:3])
                ab = [b[i] - a[i] for i in range(3)]
                ac = [c[i] - a[i] for i in range(3)]
                normal = [
                    ab[1] * ac[2] - ab[2] * ac[1],
                    ab[2] * ac[0] - ab[0] * ac[2],
                    ab[0] * ac[1] - ab[1] * ac[0],
                ]
                if max(abs(value) for value in normal) > 1e-12:
                    normal_axes.add(max(range(3), key=lambda axis: abs(normal[axis])))
    check_dims = None
    match = re.search(r"(?:Mesh has\s+)?(\d+)\s+geometric \(non-empty/wedge\) directions", check_text)
    if match:
        check_dims = int(match.group(1))

    consistent_axes = [axis for axis in unit_axes if not normal_axes or normal_axes == {axis}]
    dimensionality = 2 if len(consistent_axes) == 1 and empty_patches and check_dims in {None, 2} else None
    possible = dimensionality is None and bool(unit_axes or empty_patches or check_dims == 2)
    axis = consistent_axes[0] if dimensionality == 2 else (unit_axes[0] if len(unit_axes) == 1 else None)
    names = ["x", "y", "z"]
    active = "" if axis is None else "".join(name for idx, name in enumerate(names) if idx != axis)
    evidence = {
        "unit_cell_axes": [names[item] for item in unit_axes],
        "empty_patch_normal_axes": [names[item] for item in sorted(normal_axes)],
        "checkmesh_geometric_dimensions": check_dims,
    }
    return {
        "dimensionality": dimensionality,
        "possible_2d": possible,
        "empty_axis": names[axis] if axis is not None else None,
        "active_plane": active or None,
        "extrusion_cells": 1 if axis is not None and axis in unit_axes else None,
        "empty_patches": empty_patches,
        "confidence": "high" if dimensionality == 2 and normal_axes and check_dims == 2 else (
            "medium" if dimensionality == 2 else "diagnostic"
        ),
        "evidence": evidence,
    }


def source_fingerprint(case: Path, flags: str = "write-vtk", *, _runtime_identity=None) -> str:
    digest = hashlib.sha256()
    digest.update(ADAPTER_VERSION.encode())
    for relative in (
        "system/blockMeshDict",
        "system/topoSetDict",
        "system/createPatchDict",
        "constant/boundaryRadiationProperties",
    ):
        path = case / relative
        if path.is_file():
            digest.update(relative.encode())
            digest.update(sha256_file(path).encode())
    field_root = case / ("0.orig" if (case / "0.orig").is_dir() else "0")
    for path in sorted(field_root.rglob("*")) if field_root.is_dir() else []:
        if path.is_file() and not path.is_symlink():
            digest.update(str(path.relative_to(case)).encode())
            digest.update(sha256_file(path).encode())
    digest.update(json.dumps(_runtime_identity,sort_keys=True).encode() if _runtime_identity is not None else openfoam_identity()["build"].encode())
    digest.update(b"region0")
    digest.update(flags.encode())
    return digest.hexdigest()


def openfoam_identity() -> dict:
    return {
        "version": "v2206",
        "build": "_76d719d1e6-20220624",
        "bashrc": str(FOAM_BASHRC),
    }


def _curated_registry() -> dict:
    return _load_json(CURATED_REGISTRY)


def _installed_tutorial_registry() -> dict:
    return _load_json(INSTALLED_TUTORIAL_REGISTRY)


def tutorial_template_id(source: Path, tutorial_root: Path, openfoam_version: str) -> str:
    relative = source.resolve().relative_to(tutorial_root.resolve()).as_posix().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", relative).strip("-")
    version = re.sub(r"[^a-z0-9]+", "-", openfoam_version.lower()).strip("-")
    return f"{version}-{slug}"


def mesh_recipe_for_source(source: Path) -> list[str]:
    if not (source / "system/blockMeshDict").is_file():
        return []
    recipe = ["blockMesh"]
    if (source / "system/topoSetDict").is_file():
        recipe.append("topoSet")
    if (source / "system/createPatchDict").is_file():
        recipe.append("createPatch -overwrite")
    recipe.append("checkMesh -allGeometry -allTopology")
    return recipe


def register_installed_tutorial_source(
    source: Path,
    tutorial_root: Path,
    source_fingerprint: str,
    openfoam_version: str,
) -> dict:
    source = source.resolve()
    tutorial_root = tutorial_root.resolve()
    if not source.is_relative_to(tutorial_root):
        raise ValueError("Tutorial source is outside its installation root")
    recipe = mesh_recipe_for_source(source)
    record = {
        "template_id": tutorial_template_id(source, tutorial_root, openfoam_version),
        "source_path": str(source),
        "tutorial_root": str(tutorial_root),
        "source_fingerprint": source_fingerprint,
        "openfoam_version": openfoam_version,
        "mesh_recipe": recipe,
        "registered_at": datetime.now(timezone.utc).isoformat(),
    }
    registry = _installed_tutorial_registry()
    registry.setdefault("sources", {})[str(source)] = record
    registry["schema_version"] = 1
    _json_write_atomic(INSTALLED_TUTORIAL_REGISTRY, registry)
    return record


def register_installed_tutorial_root(tutorial_root: Path, openfoam_version: str) -> dict:
    tutorial_root = tutorial_root.resolve()
    record = {
        "tutorial_root": str(tutorial_root),
        "openfoam_version": openfoam_version,
        "registered_at": datetime.now(timezone.utc).isoformat(),
    }
    registry = _installed_tutorial_registry()
    registry.setdefault("roots", {})[str(tutorial_root)] = record
    registry["schema_version"] = 1
    _json_write_atomic(INSTALLED_TUTORIAL_REGISTRY, registry)
    return record


def installed_tutorial_root_for(source: Path) -> dict | None:
    source = source.resolve()
    candidates = [
        row for raw_root, row in _installed_tutorial_registry().get("roots", {}).items()
        if isinstance(row, dict)
        and (source == Path(raw_root).resolve() or source.is_relative_to(Path(raw_root).resolve()))
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda row: len(Path(row["tutorial_root"]).parts))


def installed_tutorial_source(source: Path) -> dict | None:
    row = _installed_tutorial_registry().get("sources", {}).get(str(source.resolve()))
    return row if isinstance(row, dict) else None


def installed_gallery_tutorial_source(template_key: str) -> dict | None:
    registry = _load_json(TUTORIAL_GALLERY_REGISTRY)
    template = next(
        (
            row for row in registry.get("templates", [])
            if isinstance(row, dict) and row.get("key") == template_key
        ),
        None,
    )
    relative = str((template or {}).get("source_path") or "").strip("/")
    if not relative:
        return None
    for row in _installed_tutorial_registry().get("sources", {}).values():
        if not isinstance(row, dict):
            continue
        source_path = Path(str(row.get("source_path") or "")).expanduser()
        tutorial_root = Path(str(row.get("tutorial_root") or "")).expanduser()
        try:
            source_relative = source_path.resolve().relative_to(tutorial_root.resolve()).as_posix()
        except (OSError, ValueError):
            continue
        if source_relative == relative:
            return row
    return None


def tutorial_provenance_for_working_copy(template_key: str, source_record: dict) -> dict:
    return {
        "schema_version": 1,
        "source": "openfoam-official-tutorial",
        "source_path": source_record["source_path"],
        "source_fingerprint": source_record["source_fingerprint"],
        "template_id": source_record["template_id"],
        "template_key": template_key,
        "tutorial_root": source_record["tutorial_root"],
        "openfoam_version": source_record["openfoam_version"],
        "mesh_recipe": source_record.get("mesh_recipe", []),
        "created_by": "prepfoam-example-working-copy",
        "registered_by": "prepfoam-installed-tutorial-registry",
    }


def register_curated_case(case: Path, *, adopted_from_trusted_workspace: bool = False, template_id: str = PITZDAILY_TEMPLATE_ID) -> None:
    registry = _curated_registry()
    cases = registry.setdefault("cases", {})
    cases[str(case.resolve())] = {
        "template_id": template_id,
        "registered_at": datetime.now(timezone.utc).isoformat(),
        "adopted_from_trusted_workspace": adopted_from_trusted_workspace,
    }
    _json_write_atomic(CURATED_REGISTRY, registry)


def register_installed_tutorial_case(case: Path, source_record: dict) -> None:
    registry = _curated_registry()
    registry.setdefault("cases", {})[str(case.resolve())] = {
        "template_id": source_record["template_id"],
        "source_path": source_record["source_path"],
        "source_fingerprint": source_record["source_fingerprint"],
        "mesh_recipe": source_record.get("mesh_recipe", []),
        "registered_at": datetime.now(timezone.utc).isoformat(),
        "registration": "installed-tutorial",
    }
    _json_write_atomic(CURATED_REGISTRY, registry)


def _matches_gallery_source_anchors(case: Path, source_record: dict) -> bool:
    source = Path(str(source_record.get("source_path") or "")).expanduser().resolve()
    if not source.is_dir() or not (case / "system/blockMeshDict").is_file():
        return False
    anchors: list[Path] = []
    for root_name in ("0.orig", "constant"):
        root = source / root_name
        if not root.is_dir():
            continue
        anchors.extend(
            path for path in root.rglob("*")
            if path.is_file() and "polyMesh" not in path.relative_to(source).parts
        )
    if not anchors:
        return False
    return all(
        (case / source_file.relative_to(source)).is_file()
        and sha256_file(case / source_file.relative_to(source)) == sha256_file(source_file)
        for source_file in anchors
    )


def _adopt_gallery_working_copy(case: Path) -> bool:
    working_copy = _load_json(case / TUTORIAL_WORKING_COPY)
    template_key = str(working_copy.get("template_key") or "")
    source_record = installed_gallery_tutorial_source(template_key)
    if not source_record or not _matches_gallery_source_anchors(case, source_record):
        return False
    _json_write_atomic(
        case / TUTORIAL_PROVENANCE,
        tutorial_provenance_for_working_copy(template_key, source_record),
    )
    register_installed_tutorial_case(case, source_record)
    return True


def _has_official_pitzdaily_provenance(case: Path) -> bool:
    provenance = _load_json(case / TUTORIAL_PROVENANCE)
    template_matches = provenance.get("template_id") == PITZDAILY_TEMPLATE_ID
    legacy_extension_copy = (
        provenance.get("created_by") == "prepfoam-vscode"
        and Path(str(provenance.get("source_path") or "")).expanduser().resolve()
        == PITZDAILY_SOURCE.resolve()
    )
    return bool(
        (template_matches or legacy_extension_copy)
        and provenance.get("source") == "openfoam-official-tutorial"
        and provenance.get("source_blockmesh_sha256") == PITZDAILY_BLOCKMESH_SHA256
    )


def is_curated_case(case: Path) -> bool:
    row = _curated_registry().get("cases", {}).get(str(case.resolve()))
    if not isinstance(row, dict):
        return False
    if row.get('template_id') == 'workbench-mesh-smoke-v1':
        from core.plugin_case_seed import BLOCK
        from openfoam_dict import format_generated_foam
        block = case / 'system/blockMeshDict'
        return (block.is_file() and not block.is_symlink()
                and block.read_text() in (BLOCK, format_generated_foam(BLOCK)))
    if row.get("template_id") == PITZDAILY_TEMPLATE_ID:
        return _has_official_pitzdaily_provenance(case)
    provenance = _load_json(case / TUTORIAL_PROVENANCE)
    source_path = provenance.get("source_path")
    if not source_path:
        return False
    source = installed_tutorial_source(Path(str(source_path)))
    return bool(
        source
        and row.get("registration") == "installed-tutorial"
        and row.get("template_id") == source.get("template_id") == provenance.get("template_id")
        and row.get("source_fingerprint") == source.get("source_fingerprint")
        and provenance.get("source_fingerprint") == source.get("source_fingerprint")
        and provenance.get("mesh_recipe") == source.get("mesh_recipe")
    )


def adopt_installed_tutorial_case(case: Path) -> bool:
    provenance = _load_json(case / TUTORIAL_PROVENANCE)
    source_path = provenance.get("source_path")
    source_fingerprint = provenance.get("source_fingerprint")
    if not source_path or not source_fingerprint:
        return _adopt_gallery_working_copy(case)
    source_path = Path(str(source_path)).expanduser().resolve()
    source_record = installed_tutorial_source(source_path)
    if source_record is None:
        root_record = installed_tutorial_root_for(source_path)
        if (
            root_record
            and (source_path / "constant").is_dir()
            and (source_path / "system/controlDict").is_file()
            and (source_path / "system/blockMeshDict").is_file()
            and tutorial_source_fingerprint(source_path) == source_fingerprint
        ):
            source_record = register_installed_tutorial_source(
                source_path,
                Path(root_record["tutorial_root"]),
                source_fingerprint,
                str(root_record["openfoam_version"]),
            )
    if not source_record or source_record.get("source_fingerprint") != source_fingerprint:
        return False
    provenance.update({
        "source": "openfoam-official-tutorial",
        "template_id": source_record["template_id"],
        "tutorial_root": source_record["tutorial_root"],
        "mesh_recipe": source_record.get("mesh_recipe", []),
        "registered_by": "prepfoam-installed-tutorial-registry",
    })
    _json_write_atomic(case / TUTORIAL_PROVENANCE, provenance)
    register_installed_tutorial_case(case, source_record)
    return True


def assert_execution_allowed(case: Path, workspace_trusted: bool = False) -> dict:
    block = case / "system" / "blockMeshDict"
    scan = scan_blockmesh_source(block)
    if not scan["safe_for_mvp"]:
        raise HTTPException(403, {
            "stage": "trust",
            "msg": "The blockMesh importer refuses executable directives, includes, dynamic libraries and shell tokens.",
            "findings": scan["findings"],
        })
    if (case / '.prepfoam_configuration.json').is_file():
        from core.case_configuration import require_managed_blockmesh
        curated = require_managed_blockmesh(case)
    else:
        curated = is_curated_case(case) or adopt_installed_tutorial_case(case)
    if not curated and workspace_trusted and _has_official_pitzdaily_provenance(case):
        try:
            summary = parse_blockmesh_summary(block)
        except (OSError, ValueError) as exc:
            raise HTTPException(422, {"stage": "parse", "msg": str(exc)}) from exc
        if _is_pitzdaily_topology(summary):
            register_curated_case(case, adopted_from_trusted_workspace=True)
            curated = True
    if not curated and not workspace_trusted:
        raise HTTPException(403, {
            "stage": "trust",
            "msg": "Automatic blockMesh execution is limited to copies created from a registered OpenFOAM Tutorial installation or an explicitly trusted VS Code workspace.",
            "reason": "case-not-registered",
            "case_path": str(case),
            "actions": [
                "In the browser, create the case with Initialize from Tutorial so source provenance is retained.",
                "In VS Code Remote-SSH, trust the workspace and retry.",
            ],
        })
    return scan


def inspect_case(case: Path, workspace_trusted: bool = False, *, adopt_tutorial: bool = True) -> dict:
    block = case / "system" / "blockMeshDict"
    if not block.is_file():
        raise HTTPException(400, "system/blockMeshDict is required")
    try:
        summary = parse_blockmesh_summary(block)
        if summary["vertices"] and summary["blocks"] and not summary["patches"]:
            text = _strip_comments(block.read_text(errors="replace"))
            if re.search(r"\bpatches\s*\(", text) and not re.search(r"\bboundary\s*\(", text):
                raise HTTPException(422, {"stage": "parse", "msg": (
                    "Workbench cannot open legacy patches syntax, even for viewing. "
                    "Convert patches to boundary in a copy of blockMeshDict and retry."
                )})
    except (OSError, ValueError) as exc:
        raise HTTPException(422, {"stage": "parse", "msg": str(exc)}) from exc
    if not summary["vertices"] or not summary["blocks"] or not summary["patches"]:
        raise HTTPException(422, {"stage": "parse", "msg": "vertices, blocks and boundary are required"})
    state = state_for_case(case)
    source_hash = sha256_file(block)
    mesh_exists = _poly_mesh_exists(case)
    mesh_source_hash = str(state.get("mesh_source_hash") or "")
    freshness = str(state["mesh_freshness"])
    scan = scan_blockmesh_source(block)
    curated = is_curated_case(case) or (adopt_tutorial and adopt_installed_tutorial_case(case))
    trust = "curated" if curated else ("workspace" if workspace_trusted else "untrusted")
    check_text = ""
    check_candidates = [case / "log.checkMesh", case / ".prepfoam/blockmesh/final-checkMesh.log"]
    run_root = case / ".prepfoam/blockmesh/runs"
    if run_root.is_dir():
        check_candidates.extend(sorted(run_root.glob("*/log.checkMesh"), reverse=True))
    for candidate in check_candidates:
        if candidate.is_file():
            check_text = candidate.read_text(errors="replace")
            break
    return {
        "adapter": "openfoam-blockmesh",
        "adapter_version": ADAPTER_VERSION,
        "source_file": "system/blockMeshDict",
        "source_fingerprint": source_hash,
        "openfoam": openfoam_identity(),
        "trust": {"status": trust, **scan},
        "summary": {key: value for key, value in summary.items() if key != "vertices"},
        "patches": patch_catalog(case, summary),
        "dimensionality": detect_dimensionality(summary, check_text=check_text),
        "mesh": {
            "source": "existing-polyMesh" if mesh_exists else "absent",
            "generator": str(state.get("generator") or ("unknown" if mesh_exists else "blockMesh")),
            "freshness": freshness,
            "fingerprint": _mesh_fingerprint(case),
            "source_fingerprint": mesh_source_hash or None,
        },
        "state": state,
        "capabilities": {
            "geometry_view": True,
            "geometry_edit": "dictionary",
            "mesh_view": mesh_exists,
            "preview_mesh": scan["safe_for_mvp"] and trust != "untrusted",
            "generate_mesh": scan["safe_for_mvp"] and trust != "untrusted",
            "patch_rename": False,
        },
    }


def _minimal_control_dict() -> str:
    return """FoamFile
{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      controlDict;
}
application     blockMesh;
startFrom       startTime;
startTime       0;
stopAt          endTime;
endTime         1;
deltaT          1;
writeControl    timeStep;
writeInterval   1;
runTimeModifiable false;
"""


def _prepare_worker_case(case: Path, target: Path) -> str:
    (target / "system").mkdir(parents=True, exist_ok=True)
    (target / "constant").mkdir(parents=True, exist_ok=True)
    shutil.copy2(case / "system" / "blockMeshDict", target / "system" / "blockMeshDict")
    (target / "system" / "controlDict").write_text(_minimal_control_dict())
    for relative in (
        "system/fvSchemes",
        "system/fvSolution",
        "system/topoSetDict",
        "system/createPatchDict",
    ):
        source = case / relative
        if source.is_file() and not source.is_symlink():
            scan = scan_blockmesh_source(source)
            if not scan["safe_for_mvp"]:
                raise HTTPException(403, {
                    "stage": "trust",
                    "msg": f"Temporary OpenFOAM execution rejected unsafe syntax in {relative}.",
                    "findings": scan["findings"],
                })
            shutil.copy2(source, target / relative)
    field_root = "0.orig" if (case / "0.orig").is_dir() else "0"
    for root_name in (field_root, "constant"):
        source_root = case / root_name
        if not source_root.is_dir():
            continue
        for source in sorted(source_root.rglob("*")):
            if not source.is_file() or source.is_symlink() or "polyMesh" in source.parts:
                continue
            relative = source.relative_to(case)
            if root_name == "0.orig":
                relative = Path("0") / source.relative_to(source_root)
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
    return field_root


def _boundary_entry(body: str, patch_name: str) -> str | None:
    match = re.search(rf"(?m)^([ \t]*){re.escape(patch_name)}\s*\{{", body)
    if not match:
        return None
    try:
        _, end = _balanced(body, match.end() - 1, "{", "}")
    except ValueError:
        return None
    return body[match.start():end]


def _add_wall_patch_field_entries(worker: Path) -> list[dict]:
    summary = parse_blockmesh_summary(worker / "system/blockMeshDict")
    wall_patches = [
        row["name"] for row in summary.get("patches", [])
        if row.get("mesh_patch_type") == "wall"
    ]
    if not wall_patches:
        return []
    zero = worker / "0"
    records = []
    for path in sorted(zero.iterdir() if zero.is_dir() else []):
        if not path.is_file() or path.stat().st_size > 2_000_000:
            continue
        text = path.read_text(errors="replace")
        marker = re.search(r"\bboundaryField\b", text)
        if not marker:
            continue
        opening = text.find("{", marker.end())
        if opening < 0:
            continue
        try:
            body, end = _balanced(text, marker.end(), "{", "}")
        except ValueError:
            continue
        missing = [name for name in wall_patches if _boundary_entry(body, name) is None]
        if not missing or re.search(r'(?m)^\s*"\.\*"\s*\{', body):
            continue
        reference_name = next(
            (
                name for name in ("base", "wall", "walls", "floor")
                if _boundary_entry(body, name) is not None
            ),
            None,
        )
        if reference_name is None:
            raise HTTPException(422, {
                "stage": "wall_patch_fields",
                "msg": f"Cannot derive a wall boundary condition for {path.name}.",
                "new_wall_patches": missing,
            })
        reference = _boundary_entry(body, reference_name)
        additions = []
        for name in missing:
            additions.append(re.sub(
                rf"^([ \t]*){re.escape(reference_name)}\b",
                rf"\1{name}",
                reference or "",
                count=1,
            ))
        closing = end - 1
        updated = text[:closing] + "\n" + "\n\n".join(additions) + "\n" + text[closing:]
        path.write_text(updated)
        records.append({
            "field": path.name,
            "reference_patch": reference_name,
            "added_patches": missing,
        })
    return records


def _add_wall_patch_radiation_entries(worker: Path) -> list[dict]:
    path = worker / "constant" / "boundaryRadiationProperties"
    if not path.is_file():
        return []
    summary = parse_blockmesh_summary(worker / "system/blockMeshDict")
    wall_patches = [
        row["name"] for row in summary.get("patches", [])
        if row.get("mesh_patch_type") == "wall"
    ]
    if not wall_patches:
        return []
    text = path.read_text(errors="replace")
    missing = [name for name in wall_patches if _boundary_entry(text, name) is None]
    if not missing or re.search(r'(?m)^\s*"\.\*"\s*\{', text):
        return []
    existing_patches = [
        row["name"] for row in summary.get("patches", [])
        if row["name"] not in missing and _boundary_entry(text, row["name"]) is not None
    ]
    reference_name = next(
        (
            name for name in ("base", "wall", "walls", "floor")
            if _boundary_entry(text, name) is not None
        ),
        existing_patches[0] if existing_patches else None,
    )
    if reference_name is None:
        raise HTTPException(422, {
            "stage": "wall_patch_radiation",
            "msg": "Cannot derive boundary radiation properties for a new wall Patch.",
            "new_wall_patches": missing,
        })
    reference = _boundary_entry(text, reference_name) or ""
    additions = [
        re.sub(
            rf"^([ \t]*){re.escape(reference_name)}\b",
            rf"\1{name}",
            reference,
            count=1,
        )
        for name in missing
    ]
    footer = "// ************************************************************************* //"
    insertion = text.rfind(footer)
    if insertion < 0:
        insertion = len(text)
    updated = (
        text[:insertion].rstrip()
        + "\n\n"
        + "\n\n".join(additions)
        + "\n\n"
        + text[insertion:].lstrip()
    )
    path.write_text(updated)
    return [{
        "dictionary": "constant/boundaryRadiationProperties",
        "reference_patch": reference_name,
        "added_patches": missing,
    }]


def _run_openfoam(case: Path, command: str, log_name: str, timeout: int) -> tuple[str, float]:
    log = case / log_name
    started = datetime.now(timezone.utc)
    shell = (
        f"source '{FOAM_BASHRC}' >/dev/null 2>&1 && "
        f"cd '{case}' && export OMP_NUM_THREADS=1 && {command}"
    )
    try:
        proc = subprocess.run(
            ["bash", "-c", shell],
            capture_output=True,
            text=True,
            timeout=timeout,
            env={
                "HOME": os.environ.get("HOME", "/tmp"),
                "PATH": "/usr/local/bin:/usr/bin:/bin",
                "LANG": "C.UTF-8",
                "LC_ALL": "C.UTF-8",
                "OMP_NUM_THREADS": "1",
            },
        )
    except subprocess.TimeoutExpired as exc:
        log.write_text((exc.stdout or "") + "\n" + (exc.stderr or ""))
        raise HTTPException(504, {"stage": command.split()[0], "msg": f"command timed out after {timeout}s", "log": str(log)}) from exc
    output = (proc.stdout or "") + (proc.stderr or "")
    log.write_text(output)
    if proc.returncode != 0:
        raise HTTPException(422, {
            "stage": command.split()[0],
            "msg": f"{command} failed with exit code {proc.returncode}",
            "log_tail": output[-3000:],
            "source_untouched": True,
        })
    elapsed = (datetime.now(timezone.utc) - started).total_seconds()
    return output, elapsed


def _xml_array(root: ET.Element, section: str, name: str) -> tuple[list[float], int]:
    parent = root.find(f".//{section}")
    if parent is None:
        return [], 1
    array = next((item for item in parent.findall("DataArray") if item.get("Name") == name), None)
    if array is None:
        return [], 1
    return [float(value) for value in (array.text or "").split()], int(array.get("NumberOfComponents", "1"))


def _read_faces_vtp(path: Path) -> dict:
    root = ET.parse(path).getroot()
    values, components = _xml_array(root, "Points", "Points")
    points = [values[index:index + components] for index in range(0, len(values), components)]
    connectivity, _ = _xml_array(root, "Polys", "connectivity")
    offsets, _ = _xml_array(root, "Polys", "offsets")
    patch_ids, _ = _xml_array(root, "CellData", "patch")
    block_ids, _ = _xml_array(root, "CellData", "block")
    polys = []
    start = 0
    for offset in [int(value) for value in offsets]:
        polys.append([int(value) for value in connectivity[start:offset]])
        start = offset
    return {
        "points": points,
        "polys": polys,
        "patch_ids": [int(value) for value in patch_ids],
        "block_ids": [int(value) for value in block_ids],
    }


def _read_topology_vtu(path: Path) -> dict:
    root = ET.parse(path).getroot()
    values, components = _xml_array(root, "Points", "Points")
    points = [values[index:index + components] for index in range(0, len(values), components)]
    connectivity, _ = _xml_array(root, "Cells", "connectivity")
    offsets, _ = _xml_array(root, "Cells", "offsets")
    cells = []
    start = 0
    for offset in [int(value) for value in offsets]:
        cells.append([int(value) for value in connectivity[start:offset]])
        start = offset
    return {"points": points, "cells": cells}


def _triangulate(polys: list[list[int]], points: list[list[float]]) -> tuple[list[float], list[int]]:
    vertices: list[float] = []
    indices: list[int] = []
    for poly in polys:
        base = len(vertices) // 3
        for point_id in poly:
            vertices.extend(points[point_id])
        for offset in range(1, len(poly) - 1):
            indices.extend((base, base + offset, base + offset + 1))
    return vertices, indices


def _block_surface(cell: list[int], points: list[list[float]]) -> tuple[list[float], list[int], list[int]]:
    faces = [
        [0, 1, 2, 3], [4, 7, 6, 5], [0, 4, 5, 1],
        [1, 5, 6, 2], [2, 6, 7, 3], [3, 7, 4, 0],
    ]
    vertices, indices = _triangulate([[cell[index] for index in face] for face in faces], points)
    edges = [0, 1, 1, 2, 2, 3, 3, 0, 4, 5, 5, 6, 6, 7, 7, 4, 0, 4, 1, 5, 2, 6, 3, 7]
    edge_vertices = []
    for local in edges:
        edge_vertices.extend(points[cell[local]])
    return vertices, indices, edge_vertices


def geometry_preview(case: Path, workspace_trusted: bool = False, force: bool = False, *, allow_build: bool = True) -> dict:
    assert_execution_allowed(case, workspace_trusted)
    summary = parse_blockmesh_summary(case / "system" / "blockMeshDict")
    fingerprint = source_fingerprint(case, "write-vtk")
    cache = CACHE_ROOT / fingerprint / "geometry"
    manifest_path = cache / "manifest.json"
    if force or not (cache / "blockFaces.vtp").is_file() or not (cache / "blockTopology.vtu").is_file():
        if not allow_build:
            raise HTTPException(409, {"stage": "geometry-preview", "code": "preview_required", "msg": "Geometry preview has not been built for these inputs."})
        if cache.exists():
            shutil.rmtree(cache)
        cache.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="prepfoam-blockmesh-") as temp:
            worker = Path(temp) / "case"
            _prepare_worker_case(case, worker)
            output, elapsed = _run_openfoam(worker, "blockMesh -write-vtk", "log.blockMesh.write-vtk", 30)
            for name in ("blockFaces.vtp", "blockTopology.vtu", "log.blockMesh.write-vtk"):
                shutil.copy2(worker / name, cache / name)
            _json_write_atomic(manifest_path, {
                "adapter_version": ADAPTER_VERSION,
                "source_fingerprint": sha256_file(case / "system" / "blockMeshDict"),
                "cache_key": fingerprint,
                "command": "blockMesh -write-vtk",
                "openfoam": openfoam_identity(),
                "elapsed_seconds": elapsed,
                "log_tail": output[-2000:],
                "created_at": datetime.now(timezone.utc).isoformat(),
            })
    faces = _read_faces_vtp(cache / "blockFaces.vtp")
    topology = _read_topology_vtu(cache / "blockTopology.vtu")
    patch_rows = patch_catalog(case, summary)
    patches = []
    colors = ([0.16, 0.52, 0.78], [0.88, 0.45, 0.18], [0.42, 0.62, 0.32], [0.68, 0.42, 0.72], [0.55, 0.62, 0.70])
    for patch in patch_rows:
        selected = [poly for poly, patch_id in zip(faces["polys"], faces["patch_ids"]) if patch_id == patch["source_index"]]
        vertices, indices = _triangulate(selected, faces["points"])
        patches.append({
            **patch,
            "patch_id": patch["id"],
            "body_id": "",
            "vertices": vertices,
            "indices": indices,
            "color": list(colors[patch["source_index"] % len(colors)]),
            "default_visible": patch["mesh_patch_type"] != "empty",
            "entity_kind": "patch",
        })
    blocks = []
    for index, cell in enumerate(topology["cells"]):
        vertices, indices, edge_vertices = _block_surface(cell, topology["points"])
        blocks.append({
            "id": f"openfoam-block:region0:{index}",
            "name": f"Block {index + 1}",
            "index": index,
            "vertices": vertices,
            "indices": indices,
            "edge_vertices": edge_vertices,
            "cell_counts": summary["blocks"][index]["cell_counts"],
            "grading_type": summary["blocks"][index]["grading_type"],
        })
    all_points = faces["points"]
    bounds_min = [min(point[axis] for point in all_points) for axis in range(3)]
    bounds_max = [max(point[axis] for point in all_points) for axis in range(3)]
    dimensionality = detect_dimensionality(summary, faces)
    return {
        "source": "openfoam-blockmesh",
        "source_file": "system/blockMeshDict",
        "source_fingerprint": sha256_file(case / "system" / "blockMeshDict"),
        "cache_key": fingerprint,
        "bounds": {"min": bounds_min, "max": bounds_max},
        "n_nodes": len(topology["points"]),
        "n_tets": 0,
        "patches": patches,
        "blocks": blocks,
        "dimensionality": dimensionality,
        "summary": {key: value for key, value in summary.items() if key != "vertices"},
        "derived": True,
        "editable": "dictionary",
        "manifest": _load_json(manifest_path),
    }


def _checkmesh_summary(text: str) -> dict:
    def integer(label: str) -> int | None:
        match = re.search(rf"^\s*{re.escape(label)}\s*:\s*(\d+)", text, flags=re.MULTILINE | re.IGNORECASE)
        return int(match.group(1)) if match else None
    bounds = None
    match = re.search(rf"bounding box\s*\(\s*({_NUMBER})\s+({_NUMBER})\s+({_NUMBER})\s*\)\s*\(\s*({_NUMBER})\s+({_NUMBER})\s+({_NUMBER})\s*\)", text, flags=re.IGNORECASE)
    if match:
        bounds = {"min": [float(match.group(i)) for i in range(1, 4)], "max": [float(match.group(i)) for i in range(4, 7)]}
    return {
        "mesh_ok": "Mesh OK." in text,
        "points": integer("points"),
        "faces": integer("faces"),
        "internal_faces": integer("internal faces"),
        "cells": integer("cells"),
        "bounds": bounds,
    }


def build_staged_mesh(case: Path, workspace_trusted: bool = False, force: bool = False, *, _private_cache=None, _run_stage=None, _runtime_identity=None, _prepare_worker=None) -> dict:
    assert_execution_allowed(case, workspace_trusted)
    from core.case_configuration import read_config, require_managed_blockmesh, step_mesh_geometry_fingerprint
    managed_geometry = step_mesh_geometry_fingerprint(read_config(case))
    if managed_geometry:
        require_managed_blockmesh(case)
    source_hash = sha256_file(case / "system" / "blockMeshDict")
    recipe = mesh_recipe_for_source(case)
    if not recipe or recipe[0] != "blockMesh" or recipe[-1] != "checkMesh -allGeometry -allTopology":
        raise HTTPException(422, {"stage": "recipe", "msg": "No safe blockMesh generation recipe is available."})
    mesh_input_fingerprint = source_fingerprint(case, "+".join(recipe),_runtime_identity=_runtime_identity)
    fingerprint = mesh_input_fingerprint
    cache = Path(_private_cache) if _private_cache is not None else CACHE_ROOT / fingerprint / "mesh"
    manifest_path = cache / "manifest.json"
    ready = cache / "constant" / "polyMesh" / "points"
    if force or not ready.is_file() or not manifest_path.is_file():
        if cache.exists():
            shutil.rmtree(cache)
        cache.mkdir(parents=True, exist_ok=True)
        worker = cache / "worker"
        input_snapshot = None
        if _prepare_worker is None:
            zero_source = _prepare_worker_case(case, worker)
        else:
            zero_source, input_snapshot = _prepare_worker(case, worker)
            if (input_snapshot.get('source_fingerprint') != source_hash
                    or input_snapshot.get('mesh_input_fingerprint') != mesh_input_fingerprint):
                raise HTTPException(409, 'Actual copied mesh snapshot differs from the staged source identity')
        timings = {}
        log_names = []
        check_text = ""
        for command in recipe:
            stage = command.split()[0]
            log_name = f"log.{stage}"
            output, elapsed = (_run_stage or _run_openfoam)(worker, command, log_name, 60)
            timings[stage] = elapsed
            log_names.append(log_name)
            if stage == "checkMesh":
                check_text = output
        check = _checkmesh_summary(check_text)
        if not check["mesh_ok"]:
            raise HTTPException(422, {"stage": "checkMesh", "msg": "checkMesh did not report Mesh OK", "log_tail": check_text[-3000:]})
        wall_field_entries = _add_wall_patch_field_entries(worker)
        wall_radiation_entries = _add_wall_patch_radiation_entries(worker)
        shutil.copytree(worker / "constant", cache / "constant", dirs_exist_ok=True)
        if (worker / "0").is_dir():
            shutil.copytree(worker / "0", cache / "0", dirs_exist_ok=True)
        for log_name in log_names:
            shutil.copy2(worker / log_name, cache / log_name)
        _json_write_atomic(manifest_path, {
            "adapter_version": ADAPTER_VERSION,
            "source_fingerprint": source_hash,
            "mesh_input_fingerprint": mesh_input_fingerprint,
            "cache_key": fingerprint,
            "commands": recipe,
            "log_files": log_names,
            "openfoam": _runtime_identity if _runtime_identity is not None else openfoam_identity(),
            **({"managed_runtime_identity": _runtime_identity} if _runtime_identity is not None else {}),
            **({"managed_input_snapshot": input_snapshot} if input_snapshot is not None else {}),
            "timings": timings,
            "check_mesh": check,
            "zero_source": zero_source,
            "wall_field_entries": wall_field_entries,
            "wall_radiation_entries": wall_radiation_entries,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
    return {"cache": cache, "manifest": _load_json(manifest_path), "managed_step_geometry": managed_geometry}


def mark_source_stale(case: Path) -> dict:
    source_hash = sha256_file(case / "system" / "blockMeshDict")
    state = _load_json(case / STATE_PATH)
    state.update({
        "source_fingerprint": source_hash,
        "geometry_preview_stale": True,
        "preview_mesh_stale": True,
        "mesh_freshness": "possibly-stale" if _poly_mesh_exists(case) else "absent",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })
    _json_write_atomic(case / STATE_PATH, state)
    return state


def record_valid_preview(case: Path, preview: dict) -> None:
    state = _load_json(case / STATE_PATH)
    state.update({
        "source_fingerprint": preview["source_fingerprint"],
        "geometry_preview_fingerprint": preview["source_fingerprint"],
        "geometry_preview_stale": False,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })
    _json_write_atomic(case / STATE_PATH, state)


def record_valid_mesh_preview(case: Path, source_hash: str) -> None:
    state = _load_json(case / STATE_PATH)
    state.update({
        "source_fingerprint": source_hash,
        "preview_mesh_fingerprint": source_hash,
        "preview_mesh_stale": False,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })
    _json_write_atomic(case / STATE_PATH, state)


def install_staged_mesh(case: Path, staged: dict, *, _before_publish=None) -> dict:
    from core.case_access import case_lock
    with case_lock(case):
        if _before_publish is not None:_before_publish()
        return _install_staged_mesh_locked(case, staged)


def _install_staged_mesh_locked(case: Path, staged: dict) -> dict:
    manifest = staged["manifest"]
    source_hash = sha256_file(case / "system" / "blockMeshDict")
    if manifest.get("source_fingerprint") != source_hash:
        raise HTTPException(409, "blockMeshDict changed after staging; preview again before generating")
    current_mesh_input = source_fingerprint(case, "+".join(manifest.get("commands", [])),_runtime_identity=manifest.get("managed_runtime_identity"))
    if manifest.get("mesh_input_fingerprint", current_mesh_input) != current_mesh_input:
        raise HTTPException(409, "A mesh recipe dictionary changed after staging; generate again")
    from core.case_configuration import read_config, require_managed_blockmesh, step_mesh_geometry_fingerprint
    managed_geometry = step_mesh_geometry_fingerprint(read_config(case))
    if managed_geometry or staged.get('managed_step_geometry'):
        require_managed_blockmesh(case)
        if managed_geometry != staged.get('managed_step_geometry'):
            raise HTTPException(409, 'Saved step geometry changed after staging; reprepare and generate again')
    sidecars = ('.viscfd_metadata.json', STATE_PATH.as_posix(), '.viscfd_mesh_kind') if managed_geometry else ()
    if managed_geometry:
        from core.case_configuration import safe_path
        for name in sidecars:
            safe_path(case, name)
        check = manifest.get('check_mesh') or {}
        if check.get('mesh_ok') is not True or any(type(check.get(key)) is not int or check[key] <= 0 for key in ('points', 'cells')):
            raise HTTPException(422, 'Managed step mesh needs a successful checkMesh receipt with positive counts')
    sidecar_bytes = {name: (case / name).read_bytes() if (case / name).is_file() else None for name in sidecars}
    source = staged["cache"] / "constant" / "polyMesh"
    if not (source / "points").is_file():
        raise HTTPException(500, "staged polyMesh is incomplete")
    staging_root = case / ".prepfoam" / "staging" / f"polyMesh-{uuid4().hex}"
    ready = staging_root / "polyMesh"
    ready.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, ready)
    target = case / "constant" / "polyMesh"
    replace_zero = (
        (staged["cache"] / "0").is_dir()
        and (manifest.get("zero_source") == "0.orig" or not (case / "0").exists())
    )
    zero_ready = staging_root / "0"
    if replace_zero:
        shutil.copytree(staged["cache"] / "0", zero_ready)
    radiation_source = staged["cache"] / "constant" / "boundaryRadiationProperties"
    replace_radiation = bool(manifest.get("wall_radiation_entries")) and radiation_source.is_file()
    radiation_ready = staging_root / "boundaryRadiationProperties"
    if replace_radiation:
        shutil.copy2(radiation_source, radiation_ready)
    radiation_target = case / "constant" / "boundaryRadiationProperties"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = None
    zero_backup = None
    radiation_backup = None
    if target.exists():
        backup = case / ".prepfoam" / "backups" / f"polyMesh-{stamp}-{_mesh_fingerprint(case)[:10]}"
        backup.parent.mkdir(parents=True, exist_ok=True)
        os.replace(target, backup)
    if replace_zero and (case / "0").exists():
        zero_backup = case / ".prepfoam" / "backups" / f"zero-{stamp}-{uuid4().hex[:10]}"
        zero_backup.parent.mkdir(parents=True, exist_ok=True)
        os.replace(case / "0", zero_backup)
    if replace_radiation and radiation_target.exists():
        radiation_backup = (
            case / ".prepfoam" / "backups"
            / f"boundaryRadiationProperties-{stamp}-{uuid4().hex[:10]}"
        )
        radiation_backup.parent.mkdir(parents=True, exist_ok=True)
        os.replace(radiation_target, radiation_backup)
    try:
        os.replace(ready, target)
        if replace_zero:
            os.replace(zero_ready, case / "0")
        if replace_radiation:
            os.replace(radiation_ready, radiation_target)
        restored_zero = replace_zero
        run_name = datetime.now().strftime("%Y%m%d_%H%M%S") + ("-" + uuid4().hex[:10] if managed_geometry else "")
        logs = case / ".prepfoam" / "blockmesh" / "runs" / run_name
        logs.mkdir(parents=True, exist_ok=True)
        for name in [*manifest.get("log_files", ["log.blockMesh", "log.checkMesh"]), "manifest.json"]:
            source_log = staged["cache"] / name
            if source_log.is_file():
                shutil.copy2(source_log, logs / name)
        (case / ".viscfd_mesh_kind").write_text("blockMesh\n")
        state = _load_json(case / STATE_PATH)
        state.update({
            "source_fingerprint": source_hash,
            "mesh_source_hash": source_hash,
            "preview_mesh_fingerprint": source_hash,
            "mesh_freshness": "fresh",
            "generator": "blockMesh",
            "mesh_recipe": manifest.get("commands", []),
            "preview_mesh_stale": False,
            "last_check_mesh": manifest.get("check_mesh", {}),
            "checked_mesh_fingerprint": _mesh_fingerprint(case),
            "last_mesh_manifest": str(logs.relative_to(case) / "manifest.json"),
            "backup": str(backup.relative_to(case)) if backup else None,
            "zero_backup": str(zero_backup.relative_to(case)) if zero_backup else None,
            "radiation_backup": str(radiation_backup.relative_to(case)) if radiation_backup else None,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
        if managed_geometry:
            from core.case_configuration import read_config, reconcile_step_mesh_workflow, step_mesh_file_fingerprints, step_mesh_status
            proof = {'job_id': os.environ.get('PREPFOAM_MESH_JOB_ID'), 'geometry_fingerprint': managed_geometry, 'mesh_fingerprint': _mesh_fingerprint(case),
                     'mesh_sha256': step_mesh_file_fingerprints(case),
                     'recipe_sha256': {name: sha256_file(case / name)
                         for name in ('system/blockMeshDict', 'system/topoSetDict', 'system/createPatchDict') if (case / name).is_file()}}
            manifest = {**manifest, 'managed_step_mesh': proof}
            _json_write_atomic(logs / 'manifest.json', manifest)
            state['managed_step_mesh'] = proof
        _json_write_atomic(case / STATE_PATH, state)
        if managed_geometry:
            from core.case_configuration import safe_path
            metadata_path = safe_path(case, '.viscfd_metadata.json')
            metadata = json.loads(metadata_path.read_text()) if metadata_path.is_file() else {}
            config = read_config(case)
            status = step_mesh_status(case, config, publishing=True)
            metadata['workflow'] = reconcile_step_mesh_workflow(case, metadata.get('workflow') or {}, config, mesh_status=status)
            if metadata['workflow']['geometry']['params']['mesh_pending']:
                raise HTTPException(409, 'Installed mesh receipt no longer matches saved step inputs')
            _json_write_atomic(case / '.viscfd_metadata.json', metadata)
        shutil.rmtree(staging_root, ignore_errors=True)
        return {
            "backup": str(backup) if backup else None,
            "zero_backup": str(zero_backup) if zero_backup else None,
            "radiation_backup": str(radiation_backup) if radiation_backup else None,
            "updated_boundary_radiation": replace_radiation,
            "restored_zero": restored_zero,
            "state": state,
            "manifest": manifest,
        }
    except Exception:
        if target.exists():
            shutil.rmtree(target)
        if backup and backup.exists():
            os.replace(backup, target)
        if replace_zero and (case / "0").exists():
            shutil.rmtree(case / "0")
        if zero_backup and zero_backup.exists():
            os.replace(zero_backup, case / "0")
        if replace_radiation and radiation_target.exists():
            radiation_target.unlink()
        if radiation_backup and radiation_backup.exists():
            os.replace(radiation_backup, radiation_target)
        for name, content in sidecar_bytes.items():
            path = case / name
            if content is None:
                path.unlink(missing_ok=True)
            else:
                rollback = path.with_name(path.name + '.rollback-' + uuid4().hex)
                rollback.write_bytes(content)
                os.replace(rollback, path)
        shutil.rmtree(staging_root, ignore_errors=True)
        raise


def create_pitzdaily_case(target: Path) -> dict:
    if not _CASE_NAME.fullmatch(target.name):
        raise HTTPException(400, "case name must use letters, numbers, dots, underscores or hyphens")
    if target.exists():
        raise HTTPException(409, f"target case already exists: {target}")
    source_block = PITZDAILY_SOURCE / "system" / "blockMeshDict"
    if not PITZDAILY_SOURCE.is_dir() or sha256_file(source_block) != PITZDAILY_BLOCKMESH_SHA256:
        raise HTTPException(503, "the pinned OpenFOAM-v2206 pitzDaily Tutorial is unavailable or has changed")
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.parent / f".{target.name}.prepfoam-create-{uuid4().hex}"
    try:
        staging.mkdir()
        fingerprints = {}
        for root_name in ("0", "constant", "system"):
            source_root = PITZDAILY_SOURCE / root_name
            if not source_root.is_dir():
                continue
            for source in sorted(source_root.rglob("*")):
                if not source.is_file() or source.is_symlink():
                    continue
                relative = source.relative_to(PITZDAILY_SOURCE)
                destination = staging / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
                fingerprints[relative.as_posix()] = sha256_file(source)
        provenance = {
            "schema_version": 1,
            "template_id": PITZDAILY_TEMPLATE_ID,
            "source": "openfoam-official-tutorial",
            "source_path": str(PITZDAILY_SOURCE),
            "openfoam": openfoam_identity(),
            "source_blockmesh_sha256": PITZDAILY_BLOCKMESH_SHA256,
            "files": fingerprints,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        _json_write_atomic(staging / TUTORIAL_PROVENANCE, provenance)
        os.replace(staging, target)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    register_curated_case(target)
    return provenance


def validate_empty_patch_fields(case: Path, candidate_path: Path, content: str) -> list[str]:
    block = case / "system" / "blockMeshDict"
    if not block.is_file() or candidate_path.parent.name not in {"0", "0.orig"}:
        return []
    summary = parse_blockmesh_summary(block)
    empty_patches = [patch["name"] for patch in summary["patches"] if patch["mesh_patch_type"] == "empty"]
    field_types = _field_patch_types_from_text(content)
    errors = [name for name in empty_patches if field_types.get(name) != "empty"]
    return errors


def _field_patch_types_from_text(text: str) -> dict[str, str]:
    with tempfile.NamedTemporaryFile("w", delete=False) as stream:
        stream.write(text)
        path = Path(stream.name)
    try:
        return _field_patch_types(path)
    finally:
        path.unlink(missing_ok=True)
