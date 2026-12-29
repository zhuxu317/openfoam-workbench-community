from __future__ import annotations

from collections.abc import Iterable
import json
from pathlib import Path


GEOMETRY_ARTIFACTS_RELATIVE = Path(".prepfoam") / "geometry"
METADATA_SIDECAR = ".viscfd_metadata.json"


def geometry_source(case_dir: Path, metadata: dict | None = None) -> str:
    """Return the case's authored geometry source, not its mesh bootstrap tool."""
    if metadata is None:
        sidecar = case_dir / METADATA_SIDECAR
        if sidecar.is_file():
            try:
                metadata = json.loads(sidecar.read_text())
            except (OSError, UnicodeError, json.JSONDecodeError, RecursionError):
                metadata = None
    workflow = metadata.get("workflow") if isinstance(metadata, dict) else None
    geometry = workflow.get("geometry") if isinstance(workflow, dict) else None
    params = geometry.get("params") if isinstance(geometry, dict) else None
    declared = str(params.get("source") or "") if isinstance(params, dict) else ""
    if (
        declared == "openfoam_tutorial"
        and params.get("working_copy_of")
        and (case_dir / "system" / "blockMeshDict").is_file()
        and not (case_dir / "system" / "snappyHexMeshDict").is_file()
    ):
        declared = "openfoam-blockmesh"
    if declared and declared != "openfoam-blockmesh":
        return declared
    if (case_dir / ".prepfoam" / "room_capture" / "normalized-room.json").is_file():
        return "room_capture"
    if (case_dir / ".prepfoam" / "freecad" / "manifest.json").is_file():
        return "freecad"
    if (case_dir / "freeform.scad").is_file():
        return "openscad"
    if declared:
        return declared
    if (case_dir / "system" / "snappyHexMeshDict").is_file() or any(
        (case_dir / "constant" / "triSurface").glob("*.stl")
    ):
        return "snappyHexMesh"
    if (case_dir / "system" / "blockMeshDict").is_file():
        return "openfoam-blockmesh"
    if (case_dir / "constant" / "polyMesh" / "points").is_file():
        return "imported-polyMesh"
    return "unknown"


def uses_blockmesh_geometry(case_dir: Path, metadata: dict | None = None) -> bool:
    return geometry_source(case_dir, metadata) == "openfoam-blockmesh"


def geometry_artifacts_dir(case_dir: Path, *, create: bool = False) -> Path:
    directory = case_dir / GEOMETRY_ARTIFACTS_RELATIVE
    if create:
        directory.mkdir(parents=True, exist_ok=True)
    return directory


def migrate_legacy_geometry_artifacts(
    case_dir: Path,
    module_names: Iterable[str] = (),
) -> Path:
    directory = geometry_artifacts_dir(case_dir, create=True)
    names = set(module_names)
    for wrapper in case_dir.glob("_render_*.scad"):
        names.add(wrapper.stem.removeprefix("_render_"))
    candidates = [
        case_dir / "_freeform_full.stl",
        *[case_dir / f"{name}.stl" for name in names],
        *case_dir.glob("_render_*.scad"),
        *case_dir.glob("_preview_*.scad"),
        *case_dir.glob("_module_*.scad"),
        *case_dir.glob("*.preview.csg"),
    ]
    for source in candidates:
        if not source.is_file():
            continue
        destination = directory / source.name
        if destination.exists():
            if source.stat().st_mtime_ns <= destination.stat().st_mtime_ns:
                source.unlink()
                continue
            destination.unlink()
        source.replace(destination)
    return directory
