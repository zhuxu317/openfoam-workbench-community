"""Results stage endpoints.

Materialises a case's solver output into VTK form via `foamToVTK` and exposes
metadata the Vue `VTKViewer` view can use to mount the data through VTK.js.
The case's `VTK/` folder is served as static files under
`/results/static/<path-relative-to-data/cases>/...` by `main.py`.
"""

from __future__ import annotations

import json
import html
import math
import os
import re
import signal
import shlex
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, model_validator

from core import post_processing as post

from core import jobs
from vtk_export import ExportError, export_vtk
from core import monitor_dict as md
from core.case_paths import (
    DEFAULT_CASES_ROOT,
    current_workspace_case_root,
    safe_case_file,
    validate_case_path,
)
from core.config import PROJECT_ROOT, settings
from core.result_runs import (
    RESULT_CACHE_ROOT,
    archived_vtk_name,
    list_result_runs,
    list_result_videos,
    prepare_result_cache,
    resolve_result_run,
    result_time_state,
    safe_cache_file,
    safe_media_file,
    video_output_directory,
)
from core.source_boundaries import boundary_patch_names

router = APIRouter(prefix="/results", tags=["results"])

FOAM_BASHRC = str(Path(settings.prepfoam_openfoam_root) / "etc/bashrc")
CASES_ROOT = DEFAULT_CASES_ROOT
VIZ_PYTHON = Path(settings.prepfoam_viz_python)
EXTRACT_FLAME_SCRIPT = PROJECT_ROOT / "scripts" / "extract_flame.py"
RENDER_VIDEO_SCRIPT = PROJECT_ROOT / "scripts" / "render_ignition_video.py"
MESH_PREVIEW_SCRIPT = PROJECT_ROOT / "scripts" / "cache_mesh_preview.py"
RESULT_SURFACE_SCRIPT = PROJECT_ROOT / "scripts" / "cache_result_surfaces.py"
RANK_SCHEDULER_SCRIPT = PROJECT_ROOT / "scripts" / "benchmark_rank_scheduler.py"
BUILD_RESULT_VIDEO_SCRIPT = PROJECT_ROOT / "scripts" / "build_result_video.py"
PATCH_TEMPERATURE_REPORT_SCRIPT = PROJECT_ROOT / "scripts" / "generate_patch_temperature_report.py"


class VtkRequest(BaseModel):
    case_path: str = Field(..., description="Absolute path to the OpenFOAM case directory")
    force: bool = Field(False, description="Re-run foamToVTK even if VTK/ exists")
    region: str | None = Field(None, description="OpenFOAM region; auto-selects a solved solid region when needed")


class PostProcessingSave(post.Strict):
    case_path: str
    expected_revision: str = Field(pattern=r'^[a-f0-9]{64}$')
    input_revision: str = Field(pattern=r'^[a-f0-9]{64}$')
    document: post.Plan
    preview: bool = False


@router.get('/catalog')
def post_processing_catalog(case_path: str):
    return post.catalog(validate_case_path(case_path))


@router.get('/definitions')
def post_processing_plan(case_path: str):
    case = validate_case_path(case_path)
    plan = post.read_plan(case)
    return {**plan, 'location_review': post.read_location_review(case, plan),
            'metric_review': post.read_metric_review(case, plan)}


class SceneSave(post.Strict):
    case_path: str
    expected_revision: str = Field(pattern=r'^[a-f0-9]{64}$')
    input_revision: str = Field(pattern=r'^[a-f0-9]{64}$')
    scene: post.Scene | None = None
    remove_id: str = Field(default='',pattern=r'^(|[A-Za-z][A-Za-z0-9_-]{0,63})$')

    @model_validator(mode='after')
    def one_operation(self):
        if bool(self.scene)==bool(self.remove_id):raise ValueError('Choose one scene save or removal')
        return self


@router.put('/scenes')
def update_scene(request: SceneSave):
    return post.save_scene(validate_case_path(request.case_path),request.scene,request.remove_id,
                           request.expected_revision,request.input_revision)


@router.get('/section')
def post_processing_section(case_path: str, location_id: str, document_revision: str, input_revision: str):
    return post.read_section(validate_case_path(case_path), location_id, document_revision, input_revision)


@router.get('/table')
def post_processing_table(case_path: str, source_id: str, table_id: str):
    return post.table(validate_case_path(case_path),source_id,table_id)


@router.get('/evidence')
def post_processing_evidence(case_path: str, source_id: str, path: str):
    return post.evidence(validate_case_path(case_path),source_id,path)


@router.put('/definitions')
def post_processing_definitions(request: PostProcessingSave):
    return post.save_plan(validate_case_path(request.case_path),request.document,request.expected_revision,
                          request.input_revision,request.preview)


class ResultStateRequest(BaseModel):
    case_path: str
    region: str | None = None


class PatchTemperatureReportRequest(BaseModel):
    case_path: str
    monitor_name: str = Field(..., pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    patch: str = Field(..., pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")


class ResultRunRequest(BaseModel):
    run_id: str
    case_id: str
    variant: str
    force: bool = False
    region: str | None = None


class RunVideoRequest(BaseModel):
    run_id: str
    case_id: str
    variant: str
    region: str = Field("region0", pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    field: Literal[
        "T",
        "U",
        "Qdot",
        "CO2",
        "C3H6",
        "chemistryQdot",
        "solidMassLossRate",
        "rho",
        "PMMA",
        "PMMA_INT",
        "PMMA_CHAR",
    ]
    color_min: float
    color_max: float
    fps: int = Field(15, ge=1, le=60)
    snapshot_hold_seconds: float = Field(0.0, ge=0.0, le=10.0)
    width: int = Field(1920, ge=320, le=3840)
    height: int = Field(1080, ge=240, le=2160)
    media_run_id: str | None = None
    rerender: bool = False
    force_export: bool = False
    keep_frames: bool = True


class ResultStateResponse(BaseModel):
    solver_time_count: int
    solver_latest_time: float | None = None
    solver_latest_mtime_ns: int = 0
    vtk_snapshot_count: int
    vtk_latest_time: float | None = None


class Snapshot(BaseModel):
    name: str
    time: float
    static_url: str


class Slice(BaseModel):
    monitor_name: str
    time: float
    filename: str
    static_url: str


class InternalSurface(BaseModel):
    snapshot: str
    name: str = "Internal Field"
    static_url: str
    points: int | None = None
    cells: int | None = None
    source: str = ""


class VtkResponse(BaseModel):
    case_path: str
    case_name: str
    region: str
    available_regions: list[str]
    vtk_root: str
    series_url: str | None
    snapshots: list[Snapshot]
    boundary_patches: list[str]
    fields_volume: list[str]
    fields_boundary: list[str]
    slices: list[Slice] = []
    slice_monitors: list[str] = []
    internal_surfaces: list[InternalSurface] = []
    result_source: dict | None = None


@router.get("/runs")
def result_runs() -> dict:
    return {"runs": list_result_runs()}


@router.post("/vtk", response_model=VtkResponse)
def materialize_vtk(req: VtkRequest) -> VtkResponse:
    case = validate_case_path(req.case_path)

    return _materialize_vtk_response(case, req.force, req.region)


@router.get('/inventory',response_model=VtkResponse)
def existing_vtk(case_path: str,region: str | None = None):
    return _materialize_vtk_response(validate_case_path(case_path),False,region,existing_only=True)


@router.get('/run/inventory',response_model=VtkResponse)
def existing_run_vtk(run_id: str,case_id: str,variant: str,region: str | None = None):
    target=resolve_result_run(run_id,case_id,variant)
    response=_materialize_vtk_response(target.cache_case,False,region,static_prefix=f'/results/cache-static/{target.cache_id}/case',include_postprocessing=False,existing_only=True)
    response.case_path=str(target.case_path);response.case_name=target.case_id
    response.result_source={'kind':'benchmark_run','run_id':run_id,'case_id':case_id,'variant':variant}
    return response


@router.post("/run/vtk", response_model=VtkResponse)
def materialize_run_vtk(req: ResultRunRequest) -> VtkResponse:
    target = resolve_result_run(req.run_id, req.case_id, req.variant)
    cache_case = prepare_result_cache(target)
    response = _materialize_vtk_response(
        cache_case,
        req.force,
        req.region,
        static_prefix=f"/results/cache-static/{target.cache_id}/case",
        include_postprocessing=False,
    )
    response.case_path = str(target.case_path)
    response.case_name = target.case_id
    response.result_source = {
        "kind": "benchmark_run",
        "run_id": target.run_id,
        "case_id": target.case_id,
        "variant": target.variant,
        "highest_level": target.highest_level,
        "validation_conclusion": target.validation_conclusion,
        "decomposed": result_time_state(target.case_path)["decomposed"],
    }
    return response


def _materialize_vtk_response(
    case: Path,
    force: bool,
    requested_region: str | None,
    *,
    static_prefix: str | None = None,
    include_postprocessing: bool = True,
    existing_only: bool = False,
) -> VtkResponse:

    available_regions = _available_result_regions(case)
    region = requested_region or _default_result_region(case)

    def empty_inventory():
        return VtkResponse(
            case_path=str(case), case_name=case.name, region=region,
            available_regions=available_regions, vtk_root="", series_url=None,
            snapshots=[], boundary_patches=[], fields_volume=[], fields_boundary=[],
        )

    # A regional mesh can have only VTK/<region> or VTK_<region>/<region>.
    # Keep a real primary mesh/export, but never offer an imaginary region0
    # for export. With several candidates the client must choose explicitly.
    if len(available_regions) > 1 and not (case / "constant/polyMesh/points").is_file():
        root = case / "VTK"
        if not (root.is_dir() and _case_vtk_files(case, root)[1]):
            available_regions.remove("region0")
            if not requested_region and region == "region0":
                if len(available_regions) == 1:
                    region = available_regions[0]
                elif existing_only:
                    return empty_inventory()
                else:
                    raise HTTPException(400, "Select a result region before exporting.")
    if region not in available_regions:
        raise HTTPException(400, f"unknown result region '{region}'; available={available_regions}")
    output_name = "VTK" if region == "region0" else f"VTK_{region}"
    vtk_root = case / output_name
    vtk_dir = vtk_root if region == "region0" else vtk_root / region
    regional_files = None
    if (existing_only and region != "region0"
            and not vtk_root.exists() and not vtk_root.is_symlink()):
        # A dedicated export, even incomplete, supersedes any older all-region result.
        regional_files = _native_region_files(case, region)
        if regional_files:
            vtk_dir = case / "VTK" / region
    if force or not vtk_dir.exists() or not any(vtk_dir.iterdir()):
        # An empty default region must not hide prepared siblings on first open.
        if existing_only and not requested_region and len(available_regions) > 1:
            return empty_inventory()
        if existing_only:raise HTTPException(409,'No prepared VTK output for this scene. Use Export explicitly; opening a scene does not run conversion.')
        _run_foam_to_vtk(case, region, output_name)
    if not vtk_dir.exists():
        raise HTTPException(500, f"foamToVTK produced no output for region {region}")

    case_name = case.name
    static_prefix = static_prefix or _static_case_prefix(case)
    vtk_relative = vtk_dir.relative_to(case).as_posix()
    series, snapshots = regional_files or _case_vtk_files(case, vtk_dir)
    series_times = _series_times(series)
    fields_vol, fields_bnd, patches = _inspect_first_snapshot(snapshots, vtk_dir, case_name)

    slices, slice_monitors = _collect_slices(case) if include_postprocessing else ([], [])
    internal_surfaces = (
        (_existing_result_surfaces(case, snapshots, static_prefix) if existing_only else _build_result_surfaces(case, force=force))
        if include_postprocessing and region == "region0"
        else []
    )

    return VtkResponse(
        case_path=str(case),
        case_name=case_name,
        region=region,
        available_regions=available_regions,
        vtk_root=str(vtk_dir),
        series_url=f"{static_prefix}/{vtk_relative}/{series.name}" if series else None,
        snapshots=[
            Snapshot(
                name=s.name,
                time=series_times.get(s.name, _step_to_time(s.name, case_name)),
                static_url=f"{static_prefix}/{vtk_relative}/{s.name}/internal.vtu",
            )
            for s in snapshots
        ],
        boundary_patches=patches,
        fields_volume=fields_vol,
        fields_boundary=fields_bnd,
        slices=slices,
        slice_monitors=slice_monitors,
        internal_surfaces=internal_surfaces,
    )


@router.post("/state", response_model=ResultStateResponse)
def result_state(req: ResultStateRequest) -> ResultStateResponse:
    case = validate_case_path(req.case_path)
    state = result_time_state(case)

    region = req.region or _default_result_region(case)
    if region not in _available_result_regions(case):
        raise HTTPException(400, "Unknown result region")
    output_name = "VTK" if region == "region0" else f"VTK_{region}"
    vtk_root = case / output_name
    vtk_dir = vtk_root if region == "region0" else vtk_root / region
    vtk_times: list[float] = []
    if vtk_dir.is_dir():
        series, snapshots = _case_vtk_files(case, vtk_dir)
        vtk_times = _snapshot_series_times(snapshots, series)
    elif region != "region0" and not vtk_root.exists() and not vtk_root.is_symlink():
        files = _native_region_files(case, region)
        if files:
            series, snapshots = files
            vtk_times = _snapshot_series_times(snapshots, series)
    return ResultStateResponse(
        solver_time_count=state["solver_time_count"],
        solver_latest_time=state["solver_latest_time"],
        solver_latest_mtime_ns=state["solver_latest_mtime_ns"],
        vtk_snapshot_count=len(vtk_times),
        vtk_latest_time=max(vtk_times) if vtk_times else None,
    )


@router.post("/patch_temperature_report")
def patch_temperature_report(req: PatchTemperatureReportRequest) -> dict:
    case = validate_case_path(req.case_path)
    process = _generate_patch_temperature_report(case, req.monitor_name, req.patch)
    backfill_log = None
    if process.returncode != 0 and "no surfaceFieldValue data found" in (
        process.stderr + process.stdout
    ):
        backfill_log = _backfill_patch_temperature_monitor(
            case, req.monitor_name, req.patch
        )
        process = _generate_patch_temperature_report(case, req.monitor_name, req.patch)
    if process.returncode != 0:
        raise HTTPException(422, {
            "stage": "patch-temperature-report",
            "msg": process.stderr.strip() or process.stdout.strip() or "report generation failed",
        })
    try:
        payload = json.loads(process.stdout)
    except json.JSONDecodeError as exc:
        raise HTTPException(500, "temperature report returned invalid JSON") from exc
    payload["monitor_backfilled"] = backfill_log is not None
    if backfill_log is not None:
        payload["backfill_log_path"] = str(backfill_log)
    return payload


def _generate_patch_temperature_report(
    case: Path,
    monitor_name: str,
    patch: str,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            str(VIZ_PYTHON),
            str(PATCH_TEMPERATURE_REPORT_SCRIPT),
            "--case", str(case),
            "--monitor", monitor_name,
            "--patch", patch,
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )


def _backfill_patch_temperature_monitor(case: Path, monitor_name: str, patch: str) -> Path:
    latest_job = jobs.latest_for_case(case, kinds={"solver"})
    if latest_job is not None and latest_job.status == "running":
        raise HTTPException(409, {
            "stage": "patch-temperature-backfill",
            "msg": "the solver is still running; wait for completion before offline monitor recovery",
        })
    if result_time_state(case)["solver_time_count"] < 2:
        raise HTTPException(422, {
            "stage": "patch-temperature-backfill",
            "msg": "no saved non-zero solver fields are available for monitor recovery",
        })
    boundary = case / "constant" / "polyMesh" / "boundary"
    if patch not in boundary_patch_names(boundary):
        raise HTTPException(422, {
            "stage": "patch-temperature-backfill",
            "msg": f"patch {patch!r} is absent from constant/polyMesh/boundary",
        })

    recovery_root = case / ".prepfoam" / "reportBackfill" / monitor_name
    recovery_root.mkdir(parents=True, exist_ok=True)
    dictionary = recovery_root / "controlDict"
    monitor_set = md.MonitorSet(patch_monitors=[md.PatchMonitor(
        name=monitor_name,
        patch=patch,
        operation="max",
        fields=["T"],
        write_interval=1,
    )])
    control_text = (case / "system" / "controlDict").read_text(errors="replace")
    dictionary.write_text(md.inject_into_controldict(control_text, md.render(monitor_set)))

    log_path = case / f"log.patchTemperatureBackfill.{monitor_name}"
    command = (
        f"source {shlex.quote(FOAM_BASHRC)} >/dev/null 2>&1 && "
        f"postProcess -case . -dict {shlex.quote(str(dictionary))} "
        "-fields '(T)' -time '0:'"
    )
    environment = os.environ.copy()
    environment["OMP_NUM_THREADS"] = "1"
    with log_path.open("w") as log:
        completed = subprocess.run(
            ["bash", "-c", command],
            cwd=str(case),
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=600,
        )
    if completed.returncode != 0:
        raise HTTPException(422, {
            "stage": "patch-temperature-backfill",
            "msg": "OpenFOAM postProcess could not recover the missing Patch monitor",
            "log_path": str(log_path),
            "log_tail": log_path.read_text(errors="replace")[-5000:],
        })
    return log_path


@router.post("/run/state", response_model=ResultStateResponse)
def run_result_state(req: ResultRunRequest) -> ResultStateResponse:
    target = resolve_result_run(req.run_id, req.case_id, req.variant)
    state = result_time_state(target.case_path)
    cache = target.cache_case
    vtk_times: list[float] = []
    vtk_dir = cache / "VTK"
    if vtk_dir.is_dir():
        snapshots = _list_snapshots(vtk_dir, cache.name)
        series = _find_series(vtk_dir, cache.name)
        vtk_times = _snapshot_series_times(snapshots, series)
    return ResultStateResponse(
        solver_time_count=state["solver_time_count"],
        solver_latest_time=state["solver_latest_time"],
        solver_latest_mtime_ns=state["solver_latest_mtime_ns"],
        vtk_snapshot_count=len(vtk_times),
        vtk_latest_time=max(vtk_times) if vtk_times else None,
    )


@router.get("/run/videos")
def run_videos(run_id: str, case_id: str, variant: str) -> dict:
    target = resolve_result_run(run_id, case_id, variant)
    return {"videos": list_result_videos(target)}


@router.post("/run/video")
def start_run_video(req: RunVideoRequest) -> dict:
    target = resolve_result_run(req.run_id, req.case_id, req.variant)
    try:
        gate = int(target.highest_level.removeprefix("G"))
    except ValueError:
        gate = 0
    state = result_time_state(target.case_path)
    if gate < 4 or state["solver_time_count"] < 2:
        raise HTTPException(
            409,
            "Simulation Result video requires G4 and at least two real solver snapshots; "
            "use a labelled Mesh Preview for G1 cases",
        )
    if req.color_max <= req.color_min:
        raise HTTPException(400, "color_max must exceed color_min")
    if req.region != "region0" and not (
        target.case_path / "constant" / req.region / "polyMesh" / "points"
    ).is_file():
        raise HTTPException(422, f"OpenFOAM region {req.region!r} is absent from this variant")
    media_run_id = req.media_run_id or datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ-result-media"
    )
    video_key = req.field if req.region == "region0" else f"{req.region}--{req.field}"
    output = video_output_directory(
        media_run_id, target.case_id, target.variant, video_key
    )
    manifest_path = output / "video-manifest.json"
    if manifest_path.exists() and not req.rerender:
        raise HTTPException(409, "video output already exists; set rerender=true or use a new media_run_id")
    cache_case = prepare_result_cache(target)
    output.mkdir(parents=True, exist_ok=True)
    log_path = output / "log.video.txt"
    job = jobs.new(
        str(target.case_path),
        str(log_path),
        kind="result_video",
        run_id=target.run_id,
        case_id=target.case_id,
        variant=target.variant,
        region=req.region,
        field=req.field,
        media_run_id=media_run_id,
        output_dir=str(output),
    )
    command = [
        str(VIZ_PYTHON),
        str(BUILD_RESULT_VIDEO_SCRIPT),
        "--source-case", str(target.case_path),
        "--source-manifest", str(target.manifest_path),
        "--cache-case", str(cache_case),
        "--output-dir", str(output),
        "--run-id", target.run_id,
        "--media-run-id", media_run_id,
        "--case-id", target.case_id,
        "--variant", target.variant,
        "--region", req.region,
        "--field", req.field,
        "--color-min", str(req.color_min),
        "--color-max", str(req.color_max),
        "--fps", str(req.fps),
        "--snapshot-hold-seconds", str(req.snapshot_hold_seconds),
        "--width", str(req.width),
        "--height", str(req.height),
    ]
    if req.force_export:
        command.append("--force-export")
    if req.keep_frames:
        command.append("--keep-frames")
    threading.Thread(
        target=_run_video_job,
        args=(job.id, cache_case, log_path, command),
        daemon=True,
    ).start()
    return {
        "job_id": job.id,
        "status": "running",
        "media_run_id": media_run_id,
        "output_dir": str(output),
    }


@router.get("/video/status/{job_id}")
def run_video_status(job_id: str) -> dict:
    record = jobs.get(job_id)
    if record is None or record.extra.get("kind") != "result_video":
        raise HTTPException(404, "video job not found")
    progress_path = Path(record.extra.get("output_dir", "")) / "progress.jsonl"
    progress = None
    if progress_path.is_file():
        try:
            progress = json.loads(progress_path.read_text().splitlines()[-1])
        except (OSError, IndexError, json.JSONDecodeError):
            progress = None
    payload = {
        "job_id": record.id,
        "status": record.status,
        "error": record.error,
        "return_code": record.return_code,
        "progress": progress,
        "log_path": record.log_path,
    }
    if record.status == "done":
        target = resolve_result_run(
            record.extra["run_id"], record.extra["case_id"], record.extra["variant"]
        )
        payload["videos"] = list_result_videos(target)
    return payload


@router.post("/video/cancel/{job_id}")
def cancel_run_video(job_id: str) -> dict:
    record = jobs.get(job_id)
    if record is None or record.extra.get("kind") != "result_video":
        raise HTTPException(404, "video job not found")
    if record.status != "running" or record.process_pid is None:
        return {"job_id": job_id, "cancelled": False, "status": record.status}
    try:
        os.killpg(record.process_pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    jobs.finish(job_id, 143, error="cancelled by user")
    return {"job_id": job_id, "cancelled": True, "status": "failed"}


def _run_video_job(job_id: str, cwd: Path, log_path: Path, command: list[str]) -> None:
    environment = os.environ.copy()
    environment.update({
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "PYVISTA_OFF_SCREEN": "true",
    })
    try:
        with log_path.open("w") as log:
            process = subprocess.Popen(
                command,
                cwd=str(cwd),
                env=environment,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            jobs.attach_process(job_id, process.pid, cwd=cwd, command=" ".join(command), mpi_ranks=0)
            return_code = process.wait()
        jobs.finish(
            job_id,
            return_code,
            error=None if return_code == 0 else "result video pipeline failed; inspect log.video.txt",
        )
    except Exception as error:
        jobs.finish(job_id, -1, error=f"{type(error).__name__}: {error}")


def _collect_slices(case: Path) -> tuple[list[Slice], list[str]]:
    """Scan `postProcessing/` for cross-section .vtp slices.

    OpenFOAM's `surfaces` functionObject writes each monitor's output to
        postProcessing/<monitor_name>/<time>/<surfaceName>.vtp
    We surface them so the VTK.js viewer can render them alongside the
    boundary patches.
    """
    pp = case / "postProcessing"
    if not pp.exists():
        return [], []
    slices: list[Slice] = []
    monitors: set[str] = set()
    static_prefix = _static_case_prefix(case)
    for monitor_dir in sorted(pp.iterdir()):
        if not monitor_dir.is_dir():
            continue
        if monitor_dir.name in {"meshPreview", "resultPreview"}:
            continue
        time_dirs = [d for d in monitor_dir.iterdir() if d.is_dir()]
        time_dirs.sort(key=lambda d: _safe_float(d.name))
        for tdir in time_dirs:
            for vtp in sorted(tdir.glob("*.vtp")):
                monitors.add(monitor_dir.name)
                slices.append(Slice(
                    monitor_name=monitor_dir.name,
                    time=_safe_float(tdir.name),
                    filename=vtp.name,
                    static_url=(
                        f"{static_prefix}/postProcessing/"
                        f"{monitor_dir.name}/{tdir.name}/{vtp.name}"
                    ),
                ))
    return slices, sorted(monitors)


def _safe_float(s: str) -> float:
    try: return float(s)
    except ValueError: return -1.0


def _run_foam_to_vtk(case: Path, region: str, output_name: str) -> None:
    region_flag = "" if region == "region0" else f" -region {region}"
    state = result_time_state(case)
    ranks = state["processor_count"] if state["decomposed"] else 1
    parallel_flag = " -parallel" if state["decomposed"] else ""
    launcher = f"mpirun -np {ranks} " if state["decomposed"] else ""
    conversion = (
        f"source {shlex.quote(FOAM_BASHRC)} >/dev/null 2>&1 && "
        f"OMP_NUM_THREADS=1 {launcher}foamToVTK -case .{parallel_flag}{region_flag}"
    )
    try:
        export_vtk(
            case, region, output_name, scheduler=RANK_SCHEDULER_SCRIPT,
            label=f"result-export-{case.parent.name}-{region}", ranks=ranks,
            conversion=conversion, log=case / "log.foamToVTK", timeout=3600,
        )
    except ExportError as error:
        raise HTTPException(error.status, str(error)) from error


def _available_result_regions(case: Path) -> list[str]:
    regions = ["region0"]
    constant = case / "constant"
    if constant.is_dir():
        regions.extend(sorted(
            child.name for child in constant.iterdir()
            if child.is_dir()
            and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", child.name)
            and (child / "polyMesh" / "points").is_file()
        ))
    return regions


def _default_result_region(case: Path) -> str:
    controls = case / "constant" / "additionalControls"
    primary_disabled = bool(
        controls.is_file()
        and re.search(r"^\s*solvePrimaryRegion\s+(?:false|no|off)\s*;", controls.read_text(errors="replace"), re.MULTILINE)
    )
    if not primary_disabled:
        return "region0"
    metadata = case / ".prepfoam_physics.json"
    try:
        payload = json.loads(metadata.read_text()) if metadata.is_file() else {}
    except json.JSONDecodeError:
        payload = {}
    for material in payload.get("materials", []):
        region = str(material.get("region") or "")
        if region and (case / "constant" / region / "polyMesh" / "points").is_file():
            return region
    pyrolysis_zones = case / "constant" / "pyrolysisZones"
    if pyrolysis_zones.is_file():
        for region in re.findall(
            r"^\s*region\s+([A-Za-z][A-Za-z0-9_]*)\s*;",
            pyrolysis_zones.read_text(errors="replace"),
            re.MULTILINE,
        ):
            if (case / "constant" / region / "polyMesh" / "points").is_file():
                return region
    return _available_result_regions(case)[-1]


def _cached_surface_counts(surface: Path) -> tuple[int | None, int | None]:
    """Read just the single-piece VTP header written by cache_result_surfaces.py."""
    try:
        with surface.open("rb") as stream:
            header = stream.read(8192)
    except OSError:
        return None, None
    piece = re.search(rb'<Piece\s+([^<>]+)>', header)
    if piece is None:
        return None, None
    counts = dict(re.findall(rb'\bNumberOf(Points|Verts|Lines|Strips|Polys)="([0-9]{1,18})"', piece[1]))
    if len(counts) != 5:
        return None, None
    return int(counts[b"Points"]), sum(int(counts[k]) for k in (b"Verts", b"Lines", b"Strips", b"Polys"))


def _existing_result_surfaces(case: Path, snapshots: list[Path], static_prefix: str) -> list[InternalSurface]:
    """Reuse prepared centre surfaces without invoking the cache builder."""
    surfaces = []
    for snapshot in snapshots:
        directory = f"postProcessing/resultPreview/{snapshot.name}"
        relative = f"{directory}/internal_surface_v2.vtp"
        surface = safe_case_file(case, relative)
        if not surface.exists():
            relative = f"{directory}/internal_surface.vtp"
            surface = safe_case_file(case, relative)
        native = snapshot / 'internal.vtu'
        if surface.is_file() and native.is_file() and surface.stat().st_mtime_ns >= native.stat().st_mtime_ns:
            points, cells = _cached_surface_counts(surface)
            surfaces.append(InternalSurface(
                snapshot=snapshot.name, static_url=f"{static_prefix}/{relative}",
                points=points, cells=cells, source="existing cache",
            ))
    return surfaces


def _build_result_surfaces(case: Path, *, force: bool = False) -> list[InternalSurface]:
    cmd = [
        str(VIZ_PYTHON),
        str(RESULT_SURFACE_SCRIPT),
        "--case",
        str(case),
    ]
    if force:
        cmd.append("--force")
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    except (OSError, subprocess.TimeoutExpired):
        # Surface previews are optional. A missing renderer must not report a
        # failed export after the native VTK was already published.
        return []
    if proc.returncode != 0:
        return []
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return []
    static_prefix = _static_case_prefix(case)
    surfaces = []
    for item in payload.get("surfaces", []):
        snapshot = str(item.get("snapshot") or "")
        file = str(item.get("file") or "")
        if not snapshot or not file:
            continue
        surfaces.append(InternalSurface(
            snapshot=snapshot,
            static_url=f"{static_prefix}/postProcessing/resultPreview/{snapshot}/{file}",
            points=int(item.get("points") or 0),
            cells=int(item.get("cells") or 0),
            source=str(item.get("source") or ""),
        ))
    return surfaces


def _find_series(vtk_dir: Path, case_name: str) -> Path | None:
    series = vtk_dir / f"{case_name}.vtm.series"
    return series if series.is_file() and not series.is_symlink() else None


def _native_region_files(case: Path, region: str) -> tuple[Path, list[Path]] | None:
    """Read foamToVTK -allRegions only for the region validated by the caller."""
    root = case / "VTK"
    directory = root / region
    if root.is_symlink() or directory.is_symlink() or not directory.is_dir():
        return None
    series, snapshots = _case_vtk_files(case, directory)
    if not series or not snapshots:
        return None
    prefix = series.name.removesuffix(".vtm.series")
    if prefix != case.name and _find_series(root, f"{case.name}-regions"):
        return None
    regional = _series_times(series)
    combined = _series_times(_find_series(root, f"{prefix}-regions"))
    if not combined or len(regional) != len(combined):
        return None
    selected = []
    for snapshot in snapshots:
        # Ignore unindexed directories, but never substitute an older time when
        # the combined series refers to missing or inconsistent regional data.
        key = f"{prefix}-regions{snapshot.name[len(prefix):]}"
        if key not in combined:
            continue
        data = snapshot / "internal.vtu"
        if (regional.get(snapshot.name) != combined[key] or snapshot.is_symlink()
                or data.is_symlink() or not data.is_file()):
            return None
        selected.append(snapshot)
    if len(selected) != len(combined):
        return None
    return series, selected


def _case_vtk_files(case: Path, vtk_dir: Path) -> tuple[Path | None, list[Path]]:
    """Keep live exports authoritative and recover the declared archived series only."""
    series = _find_series(vtk_dir, case.name)
    snapshots = _list_snapshots(vtk_dir, case.name)
    if series or snapshots:
        return series, snapshots
    original = archived_vtk_name(case)
    if not original or original == case.name:
        return None, []
    series = _find_series(vtk_dir, original)
    times = _series_times(series)
    snapshots = [
        path for path in _list_snapshots(vtk_dir, original)
        if path.name in times and not path.is_symlink()
        and (path / "internal.vtu").is_file() and not (path / "internal.vtu").is_symlink()
    ]
    return (series, snapshots) if snapshots else (None, [])


def _series_times(series: Path | None) -> dict[str, float]:
    if not series or not series.exists():
        return {}
    try:
        payload = json.loads(series.read_text())
    except (OSError, ValueError):
        return {}
    rows = payload.get("files") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return {}
    times: dict[str, float] = {}
    for entry in rows:
        if not isinstance(entry, dict):
            continue
        name, time = entry.get("name"), entry.get("time")
        if not isinstance(name, str) or not name.endswith(".vtm") or type(time) not in (float, int):
            continue
        try:
            value = float(time)
        except OverflowError:
            continue
        name = name.removeprefix("./")
        if math.isfinite(value) and "/" not in name and "\\" not in name:
            times[name.removesuffix(".vtm")] = value
    return times


def _snapshot_series_times(snapshots: list[Path], series: Path | None) -> list[float]:
    series_times = _series_times(series)
    return [series_times[snapshot.name] for snapshot in snapshots if snapshot.name in series_times]


def _list_snapshots(vtk_dir: Path, case_name: str) -> list[Path]:
    pat = re.compile(rf"^{re.escape(case_name)}_(\d+)$")
    snaps = []
    for d in vtk_dir.iterdir():
        if d.is_dir() and pat.match(d.name):
            snaps.append(d)
    snaps.sort(key=lambda p: int(pat.match(p.name).group(1)))
    return snaps


def _step_to_time(name: str, case_name: str) -> float:
    m = re.match(rf"^{re.escape(case_name)}_(\d+)$", name)
    return float(m.group(1)) if m else 0.0


def _inspect_first_snapshot(
    snaps: list[Path], vtk_dir: Path, case_name: str
) -> tuple[list[str], list[str], list[str]]:
    """Probe the LAST snapshot (most likely to have all solved fields).

    The t=0 internal.vtu only has mesh data — fields appear once the
    solver has advanced.
    """
    if not snaps:
        return [], [], []
    snap = snaps[-1]
    vtu = snap / "internal.vtu"
    fields_vol = _grep_field_names(vtu) if vtu.exists() else []
    bnd = snap / "boundary"
    patches = []
    fields_bnd: list[str] = []
    if bnd.is_dir():
        for vtp in sorted(bnd.glob("*.vtp")):
            patches.append(vtp.stem)
            if not fields_bnd:
                fields_bnd = _grep_field_names(vtp)
    return fields_vol, fields_bnd, patches


_STRUCTURAL_FIELDS = {
    "TimeValue", "Points", "connectivity", "offsets", "types",
    "faces", "faceoffsets",
}


def _grep_field_names(path: Path) -> list[str]:
    """Pull scalar/vector field names out of a VTU/VTP file.

    Cheap; avoids depending on VTK in the backend env. foamToVTK writes
    field `DataArray` blocks AFTER the heavy binary `Points`/`connectivity`
    blobs, so a partial-head read would miss them — we read the whole file.
    Typical sizes are a few MB so the memory cost is fine.
    """
    try:
        text = path.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return []
    names = [html.unescape(name) for name in re.findall(r"Name=['\"]([^'\"]+)['\"]", text)]
    return sorted({n for n in names if n not in _STRUCTURAL_FIELDS})


# ---- flame iso-surface extraction ---------------------------------------

class FlameRequest(BaseModel):
    case_path: str = Field(..., description="Absolute path to the case dir")
    field: str = Field("Qdot", description="Volume scalar to contour")
    levels: list[float] = Field(
        default_factory=lambda: [5e4, 2e5, 5e5],
        description="Iso-surface thresholds (W/m^3 for Qdot)",
    )
    workers: int = Field(8, ge=1, le=32)


class FlameFile(BaseModel):
    level: float
    file: str        # relative filename inside the snapshot dir
    n_points: int


class FlameSnapshot(BaseModel):
    name: str
    files: list[FlameFile] = []
    error: str | None = None


class FlameResponse(BaseModel):
    case_path: str
    field: str
    levels: list[float]
    n_snapshots: int
    n_iso_files: int
    n_errors: int
    elapsed_seconds: float
    # Static URL prefix for the flame files — frontend builds
    # `${prefix}/${snapshot.name}/${snapshot.files[i].file}` per snapshot.
    static_url_prefix: str
    snapshots: list[FlameSnapshot]


class VideoRequest(BaseModel):
    case_path: str = Field(..., description="Absolute path to the case dir")
    field: str = Field("Qdot", description="Volume scalar used for flame iso-surfaces")
    levels: list[float] = Field(
        default_factory=lambda: [5e4, 2e5, 5e5],
        description="Iso-surface thresholds rendered as flame layers",
    )
    fps: int = Field(15, ge=1, le=60)
    width: int = Field(1440, ge=320, le=3840)
    height: int = Field(900, ge=240, le=2160)
    max_frames: int = Field(
        0,
        ge=0,
        description="0 renders every snapshot; otherwise evenly samples this many keyframes",
    )
    inbetween_frames: int = Field(
        2,
        ge=0,
        le=10,
        description="Blended PNG frames inserted between solver snapshots",
    )
    workers: int = Field(8, ge=1, le=32)
    extract_flame: bool = Field(
        True,
        description="Run flame extraction before rendering so missing iso files are generated",
    )
    output_name: str = Field("ignition.mp4", pattern=r"^[A-Za-z0-9_.-]+\.mp4$")


class VideoResponse(BaseModel):
    case_path: str
    field: str
    levels: list[float]
    snapshots_total: int
    keyframes_rendered: int
    frames_rendered: int
    flame_files_rendered: int
    fps: int
    output: str
    frame_dir: str
    size_bytes: int
    elapsed_seconds: float
    static_url: str
    extraction: dict | None = None


class MeshPreviewRequest(BaseModel):
    case_path: str = Field(..., description="Absolute path to the case dir")
    max_points_per_patch: int = Field(500_000, ge=1_000, le=500_000)
    force: bool = False


class MeshPreviewPatch(BaseModel):
    name: str
    file: str
    source_points: int | None = None
    preview_points: int
    reduced: bool | None = None
    source: str = "boundary_vtp"
    static_url: str


class MeshPreviewSection(BaseModel):
    axis: Literal["x", "y", "z"]
    file: str
    preview_points: int
    preview_faces: int
    static_url: str = ""


class MeshPreviewInternalGrid(BaseModel):
    file: str = ""
    source_cells: int | None = None
    preview_points: int = 0
    preview_lines: int = 0
    preview_faces: int = 0
    skipped: bool = False
    reason: str = ""
    mode: str = ""
    default_visible: bool = False
    plane_axis: Literal["x", "y", "z"] | None = None
    static_url: str = ""
    sections: list[MeshPreviewSection] = Field(default_factory=list)


class MeshPreviewSurfaceFilm(BaseModel):
    file: str
    region: str = "filmRegion"
    film_cells: int | None = None
    connected_parts: int | None = None
    preview_points: int
    preview_faces: int
    source_mtime_ns: int
    source: str = "validated_wetted_surface"
    meshing_strategy: str = "single_zone"
    coverage_fraction: float | None = None
    edge_seam_omitted_faces: int = 0
    dry_seam_count: int = 0
    connected_top_to_sides: bool = False
    static_url: str = ""


class MeshPreviewResponse(BaseModel):
    cache_version: int
    case_path: str
    snapshot: str
    cache_dir: str
    max_points_per_patch: int
    n_patches: int
    elapsed_seconds: float
    patches: list[MeshPreviewPatch]
    internal_grid: MeshPreviewInternalGrid | None = None
    surface_film: MeshPreviewSurfaceFilm | None = None


@router.post("/extract_flame", response_model=FlameResponse)
def extract_flame(req: FlameRequest) -> FlameResponse:
    """Run scripts/extract_flame.py over the case's VTK/ snapshots.

    For each `VTK/ui_case_<N>/internal.vtu` write iso-surfaces of the
    requested field at the requested levels as `flame_iso_<level>.vtp`
    next to internal.vtu. Returns the inventory; the frontend uses it to
    spin up an emissive overlay actor per level per snapshot.

    Runtime budget: ~2 minutes for ~160 snapshots on 8 workers. Synchronous
    (blocks the HTTP request) since the typical case is small enough that
    the UI spinner is acceptable.
    """
    case = validate_case_path(req.case_path)
    if not (case / "VTK").exists():
        raise HTTPException(400, "VTK/ not present — run /results/vtk first")

    cmd = [
        str(VIZ_PYTHON), str(EXTRACT_FLAME_SCRIPT),
        "--case", str(case),
        "--field", req.field,
        "--workers", str(req.workers),
        "--levels", *[f"{lv}" for lv in req.levels],
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "extract_flame timed out (> 15 min)")

    if proc.returncode != 0:
        raise HTTPException(
            500,
            detail={"stage": "extract_flame",
                    "stderr": proc.stderr[-2000:],
                    "stdout_tail": proc.stdout[-1000:]},
        )

    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise HTTPException(500, detail={"stage": "parse_extract_flame",
                                         "stdout_tail": proc.stdout[-1000:]})

    return FlameResponse(
        **payload,
        static_url_prefix=f"{_static_case_prefix(case)}/VTK",
    )


@router.post("/render_video", response_model=VideoResponse)
def render_video(req: VideoRequest) -> VideoResponse:
    """Render an ignition-process MP4 from the case's VTK snapshots."""
    case = validate_case_path(req.case_path)
    if not (case / "VTK").exists():
        raise HTTPException(400, "VTK/ not present — run /results/vtk first")

    output = case / "postProcessing" / "videos" / req.output_name
    cmd = [
        str(VIZ_PYTHON), str(RENDER_VIDEO_SCRIPT),
        "--case", str(case),
        "--field", req.field,
        "--fps", str(req.fps),
        "--width", str(req.width),
        "--height", str(req.height),
        "--workers", str(req.workers),
        "--inbetween-frames", str(req.inbetween_frames),
        "--output", str(output),
        "--levels", *[f"{lv}" for lv in req.levels],
    ]
    if req.max_frames:
        cmd.extend(["--max-frames", str(req.max_frames)])
    if req.extract_flame:
        cmd.append("--extract-flame")

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "render_video timed out (> 60 min)")

    if proc.returncode != 0:
        raise HTTPException(
            500,
            detail={"stage": "render_video",
                    "stderr": proc.stderr[-3000:],
                    "stdout_tail": proc.stdout[-1000:]},
        )

    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise HTTPException(500, detail={"stage": "parse_render_video",
                                         "stdout_tail": proc.stdout[-1000:]})

    return VideoResponse(
        **payload,
        static_url=f"{_static_case_prefix(case)}/postProcessing/videos/{req.output_name}",
    )


@router.post("/mesh_preview_cache", response_model=MeshPreviewResponse)
def mesh_preview_cache(req: MeshPreviewRequest) -> MeshPreviewResponse:
    """Generate/read a field-free VTK cache of the current polyMesh."""
    case = validate_case_path(req.case_path)
    from core.geometry_studio import active
    if active(case)['revision']:
        from core.geometry_mesh import display
        return MeshPreviewResponse(**display(case))
    active_mesh = next(
        (
            record for record in jobs.all_jobs()
            if record.status == "running"
            and record.extra.get("kind") == "mesh"
            and Path(record.case_path).resolve() == case
        ),
        None,
    )
    if active_mesh:
        raise HTTPException(409, detail={
            "stage": "mesh_in_progress",
            "job_id": active_mesh.id,
            "msg": "Mesh preview is locked until snappyHexMesh and checkMesh finish.",
        })
    mesh_vtk = _ensure_mesh_vtk(case)

    cmd = [
        str(VIZ_PYTHON), str(MESH_PREVIEW_SCRIPT),
        "--case", str(case),
        "--vtk-root", str(mesh_vtk),
        "--max-points-per-patch", str(req.max_points_per_patch),
    ]
    if req.force:
        cmd.append("--force")
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "mesh_preview_cache timed out (> 15 min)")
    if proc.returncode != 0:
        raise HTTPException(
            500,
            detail={"stage": "mesh_preview_cache",
                    "stderr": proc.stderr[-2000:],
                    "stdout_tail": proc.stdout[-1000:]},
        )
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise HTTPException(500, detail={"stage": "parse_mesh_preview_cache",
                                         "stdout_tail": proc.stdout[-1000:]})
    if not payload.get("patches") or not any(
        int(patch.get("preview_points", 0) or 0) > 0
        for patch in payload["patches"]
    ):
        raise HTTPException(500, detail={
            "stage": "mesh_preview_empty",
            "msg": "The reconstructed mesh produced no non-empty boundary preview patches.",
            "check_mesh_log": str(case / "log.checkMesh"),
        })

    patches = [
        MeshPreviewPatch(
            **patch,
            static_url=(
                f"{_static_case_prefix(case)}/postProcessing/meshPreview/"
                f"{payload['snapshot']}/boundary/{patch['file']}"
                f"?v={payload['cache_version']}"
            ),
        )
        for patch in payload["patches"]
    ]
    if (case / "system" / "blockMeshDict").is_file():
        from core.blockmesh_import import patch_catalog
        rendered = {patch.name for patch in patches}
        for patch in patch_catalog(case):
            if patch["name"] in rendered:
                continue
            patches.append(MeshPreviewPatch(
                name=patch["name"],
                file="",
                source_points=0,
                preview_points=0,
                reduced=False,
                source="patch-catalog-only",
                static_url="",
            ))
        payload["n_patches"] = len(patches)
    internal_grid = None
    if isinstance(payload.get("internal_grid"), dict):
        internal_payload = dict(payload["internal_grid"])
        if internal_payload.get("file"):
            internal_payload["static_url"] = (
                f"{_static_case_prefix(case)}/postProcessing/meshPreview/"
                f"{payload['snapshot']}/{internal_payload['file']}"
                f"?v={payload['cache_version']}"
            )
        sections = []
        for section in internal_payload.get("sections", []):
            section_payload = dict(section)
            section_payload["static_url"] = (
                f"{_static_case_prefix(case)}/postProcessing/meshPreview/"
                f"{payload['snapshot']}/{section_payload['file']}"
                f"?v={payload['cache_version']}"
            )
            sections.append(section_payload)
        internal_payload["sections"] = sections
        internal_grid = MeshPreviewInternalGrid(**internal_payload)
    surface_film = None
    if isinstance(payload.get("surface_film"), dict):
        film_payload = dict(payload["surface_film"])
        film_payload["static_url"] = (
            f"{_static_case_prefix(case)}/postProcessing/meshPreview/"
            f"{payload['snapshot']}/{film_payload['file']}"
            f"?v={payload['cache_version']}&film={film_payload['source_mtime_ns']}"
        )
        surface_film = MeshPreviewSurfaceFilm(**film_payload)
    return MeshPreviewResponse(
        **{
            k: v for k, v in payload.items()
            if k not in {"patches", "internal_grid", "surface_film"}
        },
        patches=patches,
        internal_grid=internal_grid,
        surface_film=surface_film,
    )


def _ensure_mesh_vtk(case: Path) -> Path:
    poly_mesh = case / "constant" / "polyMesh"
    if not poly_mesh.is_dir():
        raise HTTPException(400, "constant/polyMesh not present")
    mesh_vtk = case / "meshVTK"
    try:
        mesh_mtime = max(path.stat().st_mtime_ns for path in poly_mesh.iterdir() if path.is_file())
        vtk_mtime = max(path.stat().st_mtime_ns for path in mesh_vtk.glob("*/internal.vtu"))
    except (OSError, ValueError):
        vtk_mtime = -1
        mesh_mtime = 0
    if mesh_mtime <= vtk_mtime:
        return mesh_vtk
    full = (
        f"cd '{case}' && "
        f"source {FOAM_BASHRC} >/dev/null 2>&1 && "
        "foamToVTK -case . -constant -time constant -no-fields "
        "-name meshVTK -overwrite > log.foamToVTK.mesh 2>&1"
    )
    try:
        proc = subprocess.run(["bash", "-c", full], timeout=900)
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "field-free mesh conversion timed out (> 15 min)")
    if proc.returncode != 0:
        log_path = case / "log.foamToVTK.mesh"
        log = log_path.read_text(errors="replace") if log_path.exists() else ""
        raise HTTPException(
            500,
            f"field-free mesh conversion failed (rc={proc.returncode}). Tail:\n{log[-800:]}",
        )
    return mesh_vtk


def _static_case_prefix(case: Path) -> str:
    if case.is_relative_to(CASES_ROOT):
        return f"/results/static/{case.relative_to(CASES_ROOT).as_posix()}"
    workspace_root = current_workspace_case_root()
    if workspace_root is not None and case == workspace_root:
        return "/results/workspace-static"
    raise HTTPException(400, "result assets are outside the active case")


@router.get("/workspace-static/{relative_path:path}")
def workspace_static_file(relative_path: str):
    case = current_workspace_case_root()
    if case is None:
        raise HTTPException(400, "no VS Code workspace case is active")
    path = safe_case_file(case, relative_path)
    if not path.is_file():
        raise HTTPException(404, f"result asset not found: {relative_path}")
    return FileResponse(path)


@router.get("/cache-static/{cache_id}/{relative_path:path}")
def result_cache_static_file(cache_id: str, relative_path: str):
    path = safe_cache_file(cache_id, relative_path)
    if not path.is_file():
        raise HTTPException(404, f"result cache asset not found: {relative_path}")
    return FileResponse(path)


@router.get("/media-static/{media_run_id}/{case_id}/{variant}/{field}/{filename}")
def result_media_static_file(
    media_run_id: str,
    case_id: str,
    variant: str,
    field: str,
    filename: str,
):
    path = safe_media_file(media_run_id, case_id, variant, field, filename)
    if not path.is_file():
        raise HTTPException(404, f"result video asset not found: {filename}")
    return FileResponse(path, filename=path.name if filename.endswith(".mp4") else None)
