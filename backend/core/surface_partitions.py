"""Read and validate saved surface regions for existing Case mesh exports.

The retired growth editor stays unsupported. Reviewed authoring lives in
surface_region_authoring; this exporter does not create or modify assignments.
"""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import hashlib
import json
from pathlib import Path
import re

STORE = Path(".prepfoam/surface-partitions")
NAME = r"^[A-Za-z][A-Za-z0-9_]{0,63}$"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def inside(case: Path, relative: str | Path) -> Path:
    path = (case / relative).resolve()
    if not path.is_relative_to(case.resolve()):
        raise ValueError("Surface artifact escapes the Case directory")
    return path


def source(case: Path, body_name: str) -> tuple[dict, Path]:
    metadata = json.loads((case / ".viscfd_metadata.json").read_text())
    modules = metadata["workflow"]["geometry"]["params"].get("modules", [])
    matches = [m for m in modules if m.get("name") == body_name]
    if len(matches) != 1:
        raise ValueError("Select one exact source Body")
    module = matches[0]
    if module.get("display_only") or module.get("enabled") is False or body_name.startswith("Visual_"):
        raise ValueError("Display-only or disabled geometry cannot become a CFD patch")
    if module.get("faces"):
        raise ValueError("This Body has native CAD Faces; use CAD Face patch assignment instead")
    declared = module.get("stl_path")
    path = inside(case, declared or f".prepfoam/geometry/{body_name}.stl")
    # Some templates only record the viewer URL. Never interpret arbitrary URLs as paths.
    native = f"constant/triSurface/{body_name}.stl"
    if (not declared and not path.exists() and re.fullmatch(NAME, body_name)
            and module.get("stl_url") == f"/results/static/{case.name}/{native}"):
        path = inside(case, native)
    if path.suffix.lower() != ".stl" or not path.is_file() or path.stat().st_size > 150_000_000:
        raise ValueError("A local STL smaller than 150 MB is required")
    return module, path


def state(case: Path) -> dict:
    path = inside(case, STORE / "current.json")
    return json.loads(path.read_text()) if path.exists() else {"schema_version": 1, "revision": None, "bodies": {}}


@contextmanager
def locked(case: Path):
    root = inside(case, STORE)
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def mesh_regions(case: Path, surfaces: list[tuple[str, Path]]) -> dict:
    """Fail before meshing if a confirmed source or generated region file changed."""
    bodies = state(case)["bodies"]
    result = {}
    names = {name for name, _ in surfaces}
    used = set(names) | {"Floor", "Ceiling", "Atmosphere_Open"}
    for name, record in bodies.items():
        if name not in names:
            raise ValueError(f"Partitioned Body {name} is absent from the mesh inputs")
        _, original = source(case, name)
        supplied = dict(surfaces)[name]
        if sha256(original) != record["source_hash"] or sha256(supplied) != record["source_hash"]:
            raise ValueError(f"Stale surface partition for {name}; prepare the changed geometry in external CAD and import it into a new Case")
        artifact = inside(case, record["surface_path"])
        if sha256(artifact) != record["surface_hash"]:
            raise ValueError(f"Partition artifact checksum mismatch for {name}")
        for region in record["regions"]:
            patch_name = region["name"]
            if not re.fullmatch(NAME, patch_name) or patch_name in used:
                raise ValueError(f"Conflicting output patch name: {patch_name}")
            used.add(patch_name)
        result[name] = {"surface_path": str(artifact), "regions": record["regions"]}
    return result


def audit_mesh(case: Path, regions: dict) -> dict:
    from core.blockmesh_import import patch_catalog
    rows = {p["name"]: p for p in patch_catalog(case, {"patches": [], "vertices": []})}
    expected = {r["name"]: r for body in regions.values() for r in body["regions"]}
    failures = []
    for name, record in expected.items():
        mesh_type = "patch" if record["role"] in {"inlet", "outlet"} else "symmetryPlane" if record["role"] == "symmetry" else "wall"
        if not rows.get(name, {}).get("mesh_face_count") or rows[name]["mesh_patch_type"] != mesh_type:
            failures.append(name)
    if failures:
        raise ValueError("Missing, empty or mistyped partition mesh Patches: " + ", ".join(failures))
    return {"passed": True, "patches": {name: rows[name]["mesh_face_count"] for name in expected}}
