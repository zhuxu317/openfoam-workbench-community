from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from core.solver_sources import _foam_block


def _boundary_patch_type_map(case: Path) -> dict[str, str]:
    boundary = case / "constant" / "polyMesh" / "boundary"
    if not boundary.is_file():
        return {}
    result = {}
    for match in re.finditer(
        r"^\s{4}([A-Za-z_][A-Za-z0-9_]*)\s*\n\s*\{(.*?)^\s{4}\}",
        boundary.read_text(errors="replace"),
        flags=re.MULTILINE | re.DOTALL,
    ):
        patch_type = re.search(r"^\s*type\s+([^;]+);", match.group(2), re.MULTILINE)
        if patch_type:
            result[match.group(1)] = patch_type.group(1).strip()
    return result


def _field_patch_selectors(path: Path) -> list[str]:
    if not path.is_file():
        return []
    text = path.read_text(errors="replace")
    start_match = re.search(r"^\s*boundaryField\s*$", text, re.MULTILINE)
    if not start_match:
        return []
    body_start = text.find("{", start_match.end())
    if body_start < 0:
        return []
    depth = 0
    body_end = len(text)
    for index in range(body_start, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                body_end = index
                break
    body = text[body_start + 1:body_end]
    return [
        name
        for match in re.finditer(
            r'^\s{4}(?:"([^"]+)"|([A-Za-z_][A-Za-z0-9_]*))\s*$',
            body,
            re.MULTILINE,
        )
        if (match.group(1) or match.group(2))
        for name in [match.group(1) or match.group(2)]
    ]


def _field_patch_entries(text: str) -> list[tuple[str, str]]:
    boundary = _foam_block(text, "boundaryField")
    if boundary is None:
        return []
    entries = []
    for match in re.finditer(
        r'^\s{4}(?:"([^"]+)"|([A-Za-z_][A-Za-z0-9_.-]*))\s*$',
        boundary,
        flags=re.MULTILINE,
    ):
        selector = match.group(1) or match.group(2)
        opening = boundary.find("{", match.end())
        if opening < 0:
            continue
        depth = 0
        closing = None
        for index in range(opening, len(boundary)):
            if boundary[index] == "{":
                depth += 1
            elif boundary[index] == "}":
                depth -= 1
                if depth == 0:
                    closing = index
                    break
        if closing is not None:
            entries.append((selector, boundary[opening + 1:closing]))
    return entries


def _ui_boundary_type(patch_type: str) -> Literal["wall", "patch", "symmetry", "empty"]:
    if patch_type == "empty":
        return "empty"
    if patch_type in {"symmetry", "symmetryPlane"}:
        return "symmetry"
    if patch_type == "patch":
        return "patch"
    return "wall"


def _foam_top_blocks(text: str) -> list[str]:
    names = []
    depth = 0
    pending: str | None = None
    for raw in text.splitlines():
        line = re.sub(r"//.*$", "", raw).strip()
        if depth == 0 and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", line):
            pending = line
            continue
        if depth == 0 and line.startswith("{") and pending:
            if pending != "FoamFile":
                names.append(pending)
            pending = None
        depth += line.count("{") - line.count("}")
        if line and not line.startswith("{") and depth == 0:
            pending = None
    return names