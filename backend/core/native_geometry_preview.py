import hashlib
from pathlib import Path

PREVIEW_ROOT = Path("postProcessing/geometryPreview")
PREVIEW_MAX_BYTES = 128_000_000
MESH_FILES = ("points", "faces", "owner", "neighbour", "boundary")


def poly_mesh_exists(case: Path) -> bool:
    root = case / "constant" / "polyMesh"
    return all((root / name).is_file() for name in ("points", "faces", "owner", "boundary"))


def mesh_fingerprint(case: Path) -> str:
    root = case / "constant" / "polyMesh"
    if not root.is_dir():
        return ""
    digest = hashlib.sha256()
    for name in MESH_FILES:
        path = root / name
        if not path.is_file():
            continue
        stat = path.stat()
        digest.update(f"{name}:{stat.st_size}:{stat.st_mtime_ns}".encode())
    return digest.hexdigest()


def native_mesh_files(case: Path, *, region: str = '') -> tuple[Path, ...]:
    root = case / "constant" / region / "polyMesh"
    paths = []
    for name in MESH_FILES:
        path = root / name
        if not path.is_file():
            path = path.with_suffix(".gz")
        if not path.is_file() or not path.resolve().is_relative_to(case) or (region and path.is_symlink()):
            return ()
        paths.append(path)
    return tuple(paths)


def preview_path(case: Path) -> Path | None:
    paths = native_mesh_files(case)
    if not paths:
        return None
    digest = hashlib.sha256()
    for path in paths:
        stat = path.stat()
        digest.update(f"{path.name}:{stat.st_size}:{stat.st_mtime_ns}".encode())
    return case / PREVIEW_ROOT / f"surface-{digest.hexdigest()}.glb"


def mesher_input_preview_path(case: Path) -> Path | None:
    mesh_preview = preview_path(case)
    if mesh_preview is None:
        return None
    return mesh_preview.with_name(mesh_preview.name.replace("surface-", "mesher-input-", 1))
