from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException

from core.case_paths import is_openfoam_case
from core.config import PROJECT_ROOT


BENCHMARK_RUNS_ROOT = PROJECT_ROOT / "benchmark_runs"
RESULT_CACHE_ROOT = BENCHMARK_RUNS_ROOT / ".result-cache"
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


def archived_vtk_name(case: Path) -> str | None:
    """Read only the exporter identity from a bundle, never a filesystem path."""
    sidecar = case / ".viscfd_metadata.json"
    try:
        if sidecar.is_symlink() or not sidecar.is_file():
            return None
        metadata = json.loads(sidecar.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(metadata, dict):
        return None
    options = metadata.get("options")
    if not isinstance(options, dict) or options.get("include_vtk") is not True:
        return None
    name = metadata.get("vtk_series_name", metadata.get("case_name"))
    return name if isinstance(name, str) and _IDENTIFIER.fullmatch(name) else None


@dataclass(frozen=True)
class ResultRunTarget:
    run_id: str
    case_id: str
    variant: str
    case_path: Path
    manifest_path: Path
    highest_level: str
    validation_conclusion: str

    @property
    def cache_id(self) -> str:
        identity = f"{self.run_id}\0{self.case_id}\0{self.variant}\0{self.case_path}"
        return hashlib.sha256(identity.encode()).hexdigest()[:20]

    @property
    def cache_case(self) -> Path:
        return RESULT_CACHE_ROOT / self.cache_id / "case"


def list_result_runs() -> list[dict]:
    if not BENCHMARK_RUNS_ROOT.is_dir():
        return []
    runs: list[dict] = []
    for run_root in sorted(BENCHMARK_RUNS_ROOT.iterdir(), reverse=True):
        if not run_root.is_dir() or run_root.name.startswith("."):
            continue
        cases = []
        for case_root in sorted(run_root.iterdir()):
            manifest_path = case_root / "manifest.json"
            if not manifest_path.is_file():
                continue
            try:
                manifest = json.loads(manifest_path.read_text())
            except (OSError, json.JSONDecodeError):
                continue
            case_id = str(manifest.get("case_id") or case_root.name)
            if case_id != case_root.name or not _valid_identifier(case_id):
                continue
            variants = []
            for variant, details in sorted((manifest.get("mesh_variants") or {}).items()):
                if not _valid_identifier(variant):
                    continue
                candidate = (case_root / variant).resolve()
                if not candidate.is_relative_to(case_root.resolve()) or not is_openfoam_case(candidate):
                    continue
                state = result_time_state(candidate)
                variants.append({
                    "id": variant,
                    "cells": int((details or {}).get("cells") or (details or {}).get("check_mesh", {}).get("cells") or 0),
                    "solver_time_count": state["solver_time_count"],
                    "solver_latest_time": state["solver_latest_time"],
                    "decomposed": state["decomposed"],
                    "vtk_ready": (result_cache_case(run_root.name, case_id, variant) / "VTK").is_dir(),
                })
            if variants:
                cases.append({
                    "id": case_id,
                    "highest_level": str(manifest.get("highest_level") or ""),
                    "validation_conclusion": str(manifest.get("validation_conclusion") or ""),
                    "variants": variants,
                })
        if cases:
            runs.append({"id": run_root.name, "cases": cases})
    return runs


def resolve_result_run(run_id: str, case_id: str, variant: str) -> ResultRunTarget:
    for value, label in ((run_id, "run"), (case_id, "case"), (variant, "variant")):
        if not _valid_identifier(value):
            raise HTTPException(400, f"invalid result {label} identifier")
    run_root = (BENCHMARK_RUNS_ROOT / run_id).resolve()
    case_root = (run_root / case_id).resolve()
    manifest_path = case_root / "manifest.json"
    if not run_root.is_relative_to(BENCHMARK_RUNS_ROOT.resolve()) or not manifest_path.is_file():
        raise HTTPException(404, "benchmark run manifest not found")
    try:
        manifest = json.loads(manifest_path.read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise HTTPException(500, f"invalid benchmark run manifest: {error}") from error
    if str(manifest.get("case_id") or case_id) != case_id:
        raise HTTPException(400, "benchmark manifest case ID does not match its directory")
    variants = manifest.get("mesh_variants") or {}
    if variant not in variants:
        raise HTTPException(404, "variant is not declared by the run manifest")
    case_path = (case_root / variant).resolve()
    if not case_path.is_relative_to(case_root) or not is_openfoam_case(case_path):
        raise HTTPException(404, "manifest variant is not an OpenFOAM case")
    return ResultRunTarget(
        run_id=run_id,
        case_id=case_id,
        variant=variant,
        case_path=case_path,
        manifest_path=manifest_path,
        highest_level=str(manifest.get("highest_level") or ""),
        validation_conclusion=str(manifest.get("validation_conclusion") or ""),
    )


def result_cache_case(run_id: str, case_id: str, variant: str) -> Path:
    identity = f"{run_id}\0{case_id}\0{variant}\0{(BENCHMARK_RUNS_ROOT / run_id / case_id / variant).resolve()}"
    cache_id = hashlib.sha256(identity.encode()).hexdigest()[:20]
    return RESULT_CACHE_ROOT / cache_id / "case"


def prepare_result_cache(target: ResultRunTarget) -> Path:
    cache = target.cache_case
    cache.mkdir(parents=True, exist_ok=True)
    for name in ("0", "constant", "system"):
        _ensure_symlink(cache / name, target.case_path / name)
    for _, name in sorted(_numeric_directories(target.case_path).items()):
        if name != "0":
            _ensure_symlink(cache / name, target.case_path / name)
    for processor in sorted(target.case_path.glob("processor[0-9]*")):
        if processor.is_dir():
            _ensure_symlink(cache / processor.name, processor)
    metadata = {
        "schema_version": 1,
        "source": {
            "run_id": target.run_id,
            "case_id": target.case_id,
            "variant": target.variant,
            "case_path": str(target.case_path),
            "manifest": str(target.manifest_path),
        },
    }
    (cache.parent / "cache-manifest.json").write_text(json.dumps(metadata, indent=2) + "\n")
    return cache


def result_time_state(case: Path) -> dict:
    direct = _numeric_directories(case)
    processor_roots = sorted(path for path in case.glob("processor[0-9]*") if path.is_dir())
    parallel_sets = [_numeric_directories(path) for path in processor_roots]
    parallel_times = set.intersection(*(set(row) for row in parallel_sets)) if parallel_sets else set()
    use_parallel = bool(
        parallel_times
        and (
            not direct
            or max(parallel_times) > max(direct)
            or len(parallel_times) > len(direct)
        )
    )
    selected = parallel_times if use_parallel else direct
    values = sorted(selected)
    latest_mtime = 0
    if values:
        latest_name = _time_directory_name(values[-1], selected)
        candidates = (
            [path / latest_name for path in processor_roots]
            if use_parallel
            else [case / latest_name]
        )
        for candidate in candidates:
            try:
                latest_mtime = max(latest_mtime, candidate.stat().st_mtime_ns)
            except OSError:
                pass
    return {
        "solver_time_count": len(values),
        "solver_latest_time": values[-1] if values else None,
        "solver_latest_mtime_ns": latest_mtime,
        "decomposed": use_parallel,
        "processor_count": len(processor_roots),
    }


def safe_cache_file(cache_id: str, relative_path: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{20}", cache_id):
        raise HTTPException(400, "invalid result cache identifier")
    root = (RESULT_CACHE_ROOT / cache_id).resolve()
    relative = Path(relative_path)
    if relative.is_absolute():
        raise HTTPException(400, "result asset path must be relative")
    target = (root / relative).resolve()
    if not target.is_relative_to(root):
        raise HTTPException(400, "result asset path escapes its cache")
    return target


def video_output_directory(
    media_run_id: str,
    case_id: str,
    variant: str,
    field: str,
) -> Path:
    for value in (media_run_id, case_id, variant, field):
        if not _valid_identifier(value):
            raise HTTPException(400, "invalid video output identifier")
    root = (BENCHMARK_RUNS_ROOT / media_run_id).resolve()
    output = (root / case_id / variant / field).resolve()
    if not output.is_relative_to(BENCHMARK_RUNS_ROOT.resolve()):
        raise HTTPException(400, "video output escapes benchmark_runs")
    return output


def list_result_videos(target: ResultRunTarget) -> list[dict]:
    videos = []
    if not BENCHMARK_RUNS_ROOT.is_dir():
        return videos
    for manifest_path in BENCHMARK_RUNS_ROOT.glob(
        f"*/{target.case_id}/{target.variant}/*/video-manifest.json"
    ):
        try:
            payload = json.loads(manifest_path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if (
            payload.get("run_id") != target.run_id
            or payload.get("case_id") != target.case_id
            or payload.get("variant") != target.variant
            or payload.get("media_type") != "Simulation Result"
        ):
            continue
        video = manifest_path.parent / str(payload.get("video") or "")
        if not video.is_file():
            continue
        media_run_id = manifest_path.parents[3].name
        videos.append({
            **payload,
            "media_run_id": media_run_id,
            "manifest_path": str(manifest_path),
            "static_url": (
                f"/results/media-static/{media_run_id}/{target.case_id}/"
                f"{target.variant}/{manifest_path.parent.name}/{video.name}"
            ),
            "manifest_url": (
                f"/results/media-static/{media_run_id}/{target.case_id}/"
                f"{target.variant}/{manifest_path.parent.name}/video-manifest.json"
            ),
        })
    videos.sort(
        key=lambda row: (
            str(row.get("region", "region0")),
            str(row.get("field")),
            str(row.get("created_at")),
        ),
        reverse=True,
    )
    return videos


def safe_media_file(
    media_run_id: str,
    case_id: str,
    variant: str,
    field: str,
    filename: str,
) -> Path:
    output = video_output_directory(media_run_id, case_id, variant, field)
    if filename not in {"video-manifest.json", "progress.jsonl"}:
        manifest_path = output / "video-manifest.json"
        try:
            manifest = json.loads(manifest_path.read_text())
        except (OSError, json.JSONDecodeError) as error:
            raise HTTPException(404, "video manifest not found") from error
        if filename != manifest.get("video"):
            raise HTTPException(404, "file is not declared by the video manifest")
    target = (output / filename).resolve()
    if not target.is_relative_to(output):
        raise HTTPException(400, "video asset path escapes its output directory")
    return target


def _numeric_directories(root: Path) -> dict[float, str]:
    values = {}
    try:
        children = root.iterdir()
    except OSError:
        return values
    for child in children:
        if not child.is_dir():
            continue
        try:
            value = float(child.name)
        except ValueError:
            continue
        values[value] = child.name
    return values


def _time_directory_name(value: float, values: dict[float, str] | set[float]) -> str:
    return values[value] if isinstance(values, dict) else f"{value:g}"


def _ensure_symlink(link: Path, source: Path) -> None:
    source = source.resolve()
    if link.is_symlink() and link.resolve() == source:
        return
    if link.exists() or link.is_symlink():
        raise RuntimeError(f"result cache path already exists and is not the expected link: {link}")
    link.symlink_to(source, target_is_directory=True)


def _valid_identifier(value: str) -> bool:
    return bool(_IDENTIFIER.fullmatch(value)) and value not in {".", ".."}
