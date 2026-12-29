"""Transactional foamToVTK publication, shared with the standalone video worker.

Only standard library imports: the renderer need not have FastAPI installed.
"""
from __future__ import annotations

from atomic_directory import publish_directory
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET


class ExportError(RuntimeError):
    def __init__(self, message: str, status: int = 500):
        self.status = status
        super().__init__(message + " Existing VTK results were not replaced.")


def _identity(path: Path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISDIR(info.st_mode):
        raise ExportError("VTK output must be a local directory, not a link or file.", 409)
    return info.st_dev, info.st_ino


def _publish(source: Path, target: Path, previous):
    # Same atomic primitive as geometry_mesh.publish. No delete/rename fallback:
    # either the old tree stays at its address or the entire new tree does.
    if _identity(target) != previous:
        raise ExportError("VTK output changed during conversion. Refresh and retry.", 409)
    try:
        publish_directory(source, target, exchange=bool(previous))
    except OSError as error:
        raise ExportError("Atomic VTK publication failed. Check storage and permissions.") from error


def _validate(root: Path, name: str, region: str):
    if not _identity(root):
        raise ValueError
    for path in root.rglob("*"):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError
    vtk = root if region == "region0" else root / region
    entries = json.loads((vtk / f"{name}.vtm.series").read_bytes())["files"]
    if not isinstance(entries, list) or not entries:
        raise ValueError
    found = set()
    for entry in entries:
        filename = entry["name"].removeprefix("./")
        if not re.fullmatch(rf"{re.escape(name)}_[0-9]+\.vtm", filename):
            raise ValueError
        if type(entry["time"]) not in (int, float) or not math.isfinite(entry["time"]):
            raise ValueError
        step = filename[:-4]
        if step in found:
            raise ValueError
        found.add(step)
        files = set()
        for item in ET.parse(vtk / filename).iter("DataSet"):
            relative = item.attrib["file"].removeprefix("./")
            if not relative.startswith(step + "/") or ".." in Path(relative).parts:
                raise ValueError
            path = vtk / relative
            if not path.is_file() or not path.stat().st_size:
                raise ValueError
            files.add(relative)
        if f"{step}/internal.vtu" not in files:
            raise ValueError
        # Avoid decoding the potentially large, binary volume arrays.
        with (vtk / step / "internal.vtu").open("rb") as stream:
            head = stream.read(4096)
            stream.seek(max(0, os.fstat(stream.fileno()).st_size - 256))
            if not re.search(br"<VTKFile\b[^>]*\btype=['\"]UnstructuredGrid['\"]", head):
                raise ValueError
            if not stream.read().rstrip().endswith(b"</VTKFile>"):
                raise ValueError
    if found != {p.name for p in vtk.iterdir() if p.is_dir() and re.fullmatch(rf"{re.escape(name)}_[0-9]+", p.name)}:
        raise ValueError


def _failure(rc, stderr, launched):
    if not launched:
        if "untracked MPI launcher(s) already active" in stderr:
            return ExportError("Scheduler busy: an external MPI job is active. Retry after it finishes.", 409)
        if "rank capacity unavailable" in stderr:
            return ExportError("Scheduler busy: no free ranks. Retry later.", 409)
        if "requested ranks=" in stderr:
            return ExportError("Requested ranks exceed scheduler capacity.", 409)
        if "insufficient available memory" in stderr or "insufficient free disk" in stderr:
            return ExportError("Scheduler refused export. Check available memory and disk space.", 503)
        return ExportError("Scheduler did not start foamToVTK. Check the scheduler and retry.", 503)
    if rc == 124:
        return ExportError("foamToVTK timed out. Check log.foamToVTK.", 504)
    return ExportError(f"foamToVTK failed (exit {rc}). Check log.foamToVTK for this attempt.")


def export_vtk(case: Path, region: str, output_name: str, *, scheduler: Path, label: str,
               ranks: int, conversion: str, log: Path, timeout: int, cwd=None):
    """Keep readers on the published output throughout scheduling and conversion."""
    import fcntl

    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", region) or (
        output_name not in ({"VTK"} if region == "region0" else {f"VTK_{region}", f"VTK__{region}"})
    ):
        raise ExportError("Invalid VTK region or output directory.", 400)
    fd = os.open(case, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ExportError("Another VTK export is active for this Case. Retry later.", 409)
        if not os.path.samestat(os.fstat(fd), case.lstat()):
            raise ExportError("Case changed during export preparation. Reopen and retry.", 409)
        target = case / output_name
        previous = _identity(target)
        stage = Path(tempfile.mkdtemp(prefix=".prepfoam-vtk-", dir=case))
        owner = _identity(stage)
        try:
            root = stage / "output"
            attempt = stage / "log.foamToVTK"
            command = [
                sys.executable, str(scheduler), "run", "--ranks", str(ranks), "--label", label,
                "--workdir", str(case), "--log", str(attempt), "--timeout", str(timeout),
                "--", "bash", "-c", f"{conversion} -name {shlex.quote(str(root.relative_to(case)))}",
            ]
            process = subprocess.run(command, cwd=cwd, stderr=subprocess.PIPE, text=True, errors="replace")
            if _identity(stage) != owner:
                raise ExportError("The VTK staging directory changed.", 409)
            # The scheduler opens its log only after acquiring a lease. Never use
            # the preceding conversion's log to diagnose an admission failure.
            for suffix in ("", ".resources"):
                src, dst = Path(str(attempt) + suffix), Path(str(log) + suffix)
                if src.is_symlink() or dst.is_symlink():
                    raise ExportError("Refusing a linked VTK log.", 409)
                if src.is_file():
                    os.replace(src, dst)
                elif not suffix and process.returncode:
                    raise _failure(process.returncode, process.stderr or "", False)
            if process.returncode:
                raise _failure(process.returncode, process.stderr or "", True)
            try:
                _validate(root, case.name, region)
            except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, ET.ParseError):
                raise ExportError("foamToVTK produced incomplete or invalid output. Check the region and saved fields.") from None
            _publish(root, target, previous)
        finally:
            # After an exchange, only our own staging directory contains the old tree.
            # Never follow or clean a substituted directory.
            try:
                current = os.stat(stage.name, dir_fd=fd, follow_symlinks=False)
                if (current.st_dev, current.st_ino) == owner:
                    shutil.rmtree(stage.name, dir_fd=fd, ignore_errors=True)
            except FileNotFoundError:
                pass
    except OSError as error:
        raise ExportError("Could not complete VTK export. Check storage, permissions and the scheduler.") from error
    finally:
        os.close(fd)
