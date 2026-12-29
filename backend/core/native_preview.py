"""Small, read-only browser. Never adopt a case, expand directives or invoke a solver."""
from __future__ import annotations

from itertools import islice
import os
from pathlib import Path
import re
import stat

from fastapi import HTTPException


_ROOT = re.compile(r"(?:system|constant|chemkin|0\.orig|postProcessing|VTK(?:_[\w.-]+)?|[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?)")
_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:+()-]{0,191}")
_LIMIT = 256 * 1024
_MESH_SOURCES = ("system/blockMeshDict", "system/blockMeshDict.m4",
                 "constant/polyMesh/blockMeshDict", "constant/polyMesh/blockMeshDict.m4")


def _regular(case: Path, key: str) -> bool:
    file = case / key
    if not file.is_file():
        return False
    while file != case:
        if file.is_symlink():
            return False
        file = file.parent
    return True


def mesh_source(case: Path) -> str | None:
    return next((key for key in _MESH_SOURCES if _regular(case, key)), None)


def _parts(key: str):
    parts = key.split("/") if key else []
    if parts and (len(parts) > 8 or not _ROOT.fullmatch(parts[0])
                  or any(not _NAME.fullmatch(part) for part in parts[1:])):
        raise HTTPException(400, "Invalid native case path")
    return parts


def _read(case: Path, parts: list[str]):
    # Walk by directory descriptor so a renamed parent cannot redirect the read.
    fd = os.open(case, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for i, part in enumerate(parts):
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            if i < len(parts) - 1:
                flags |= os.O_DIRECTORY
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.fstat(fd)
        if stat.S_ISDIR(info.st_mode):
            entries = []
            with os.scandir(fd) as listing:
                for index, item in enumerate(islice(listing, 2049)):
                    if index == 2048:
                        break
                    folder = item.is_dir(follow_symlinks=False)
                    if not parts:
                        if not folder or not _ROOT.fullmatch(item.name):
                            continue
                    elif not _NAME.fullmatch(item.name) or not (folder or item.is_file(follow_symlinks=False)):
                        continue
                    entries.append({"name": item.name, "directory": folder})
                else:
                    index = -1
            entries.sort(key=lambda e: (not e['directory'], e['name']))
            return {"entries": entries, "truncated": index == 2048}
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise HTTPException(400, "Not a regular native file")
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            data = stream.read(_LIMIT + 1)
        if b'\x00' in data or re.search(rb'\bformat\s+binary\s*;', data[:4096]):
            return {"binary": True, "size": info.st_size}
        return {"text": data[:_LIMIT].decode('utf-8', 'replace'), "truncated": len(data) > _LIMIT}
    finally:
        os.close(fd)


def preview(case: Path, key: str) -> dict:
    try:
        return _read(case, _parts(key))
    except OSError as exc:
        raise HTTPException(404, "Native entry is unavailable") from exc


def browse_first(case: Path):
    # Only test the vertex section. Variables in grading alone (e.g. pitzDaily)
    # do not prevent display. Never infer a partial mesh from just literal vertices.
    key = mesh_source(case)
    if not key:
        return False
    if key != _MESH_SOURCES[0]:
        return True
    content = preview(case, key)
    if content.get("binary") or content.get("truncated"):
        return True
    from core.blockmesh_import import _section, _strip_comments
    text = _strip_comments(content["text"])
    if re.search(r"\bpatches\s*\(", text):
        return True
    try:
        vertices = _section(text, "vertices")
    except ValueError:
        return True
    return not vertices or "$" in vertices or "#" in vertices
