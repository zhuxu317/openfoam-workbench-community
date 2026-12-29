"""Monitor stage endpoints — cross-sections, patch monitors, probe points.

Writes OpenFOAM `functionObjects` into `system/controlDict` via the
`core.monitor_dict` helper. The block is enclosed in marker comments so
re-applying overwrites cleanly.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import re
import shlex
import shutil
import subprocess
from collections import defaultdict
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, model_validator

from core import monitor_dict as md
from core.case_paths import DEFAULT_CASES_ROOT, validate_case_path
from core.config import PROJECT_ROOT, settings

router = APIRouter(prefix="/monitor", tags=["monitor"])

CASES_ROOT = DEFAULT_CASES_ROOT
FOAM_BASHRC = str(Path(settings.prepfoam_openfoam_root) / "etc/bashrc")
MONITOR_METADATA = ".prepfoam_monitors.json"
CASE_METADATA = ".viscfd_metadata.json"
COLLECTED_DIR = "prepFoamMonitorData"
VIZ_PYTHON = Path(settings.prepfoam_viz_python)
NEAREST_CELL_SCRIPT = PROJECT_ROOT / "scripts" / "nearest_cell_centres.py"


class CrossSectionIn(BaseModel):
    name: str = Field(..., min_length=1)
    origin: tuple[float, float, float]
    normal: tuple[float, float, float]
    fields: list[str] = ["T", "U", "p_rgh"]


class PatchMonitorIn(BaseModel):
    name: str
    patch: str
    operation: str = "average"
    fields: list[str] = ["T"]
    write_interval: int = 1


class VolumeMonitorIn(BaseModel):
    name: str = Field(..., pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    operation: Literal[
        "sum", "average", "volAverage", "volIntegrate",
        "weightedVolIntegrate", "min", "max"
    ] = "volIntegrate"
    fields: list[str] = ["Qdot"]
    region_type: Literal["all", "cellZone", "box"] = "all"
    region_name: str = ""
    box_min: tuple[float, float, float] | None = None
    box_max: tuple[float, float, float] | None = None
    weight_field: str = Field("", pattern=r"^$|^[A-Za-z][A-Za-z0-9_.:]*$")
    write_interval: int = Field(1, ge=1)

    @model_validator(mode="after")
    def validate_weight_field(self):
        if self.operation == "weightedVolIntegrate" and not self.weight_field:
            raise ValueError("weightedVolIntegrate requires weight_field")
        if self.region_type == "cellZone" and not self.region_name:
            raise ValueError("cellZone monitor requires region_name")
        if self.region_type == "box":
            if self.box_min is None or self.box_max is None:
                raise ValueError("box monitor requires box_min and box_max")
            if any(left >= right for left, right in zip(self.box_min, self.box_max)):
                raise ValueError("box monitor requires box_min < box_max on every axis")
        return self


class CloudMonitorIn(BaseModel):
    name: str = Field("water_inventory", pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    cloud: str = Field("reactingCloud1", pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    write_interval: int = Field(1, ge=1)


class DerivedFieldIn(BaseModel):
    name: str = Field(..., pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    expression: str = Field(..., min_length=1, max_length=1000)
    dimensions: str = Field("[0 0 0 0 0 0 0]", pattern=r"^\[[^\]]+\]$")


class ProbeIn(BaseModel):
    name: str
    position: tuple[float, float, float]
    fields: list[str] = ["T", "U"]


class IsoSurfaceIn(BaseModel):
    name: str
    iso_field: str = "T"
    iso_value: float = 600.0
    fields: list[str] = ["T", "U"]


class MonitorSetIn(BaseModel):
    cross_sections: list[CrossSectionIn] = []
    patch_monitors: list[PatchMonitorIn] = []
    volume_monitors: list[VolumeMonitorIn] = []
    cloud_monitors: list[CloudMonitorIn] = []
    derived_fields: list[DerivedFieldIn] = []
    probes: list[ProbeIn] = []
    iso_surfaces: list[IsoSurfaceIn] = []


class ApplyRequest(BaseModel):
    case_path: str
    monitors: MonitorSetIn


class ProbeValidationRequest(BaseModel):
    case_path: str
    probes: list[ProbeIn] = Field(..., max_length=1000)
    include_nearest_cell: bool = True


class ApplyResponse(BaseModel):
    applied: bool
    control_dict_path: str
    n_cross_sections: int
    n_patch_monitors: int
    n_volume_monitors: int = 0
    n_cloud_monitors: int = 0
    n_derived_fields: int = 0
    n_probes: int
    n_iso_surfaces: int = 0
    probe_validation: dict = Field(default_factory=dict)
    block_preview: str


def _foam_name(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", value)
    return cleaned if cleaned and cleaned[0].isalpha() else f"zone_{cleaned}"


def _monitor_zone_name(monitor: VolumeMonitorIn) -> str:
    return f"prepFoamMonitor_{_foam_name(monitor.name)}"


def _prepare_volume_monitor_zones(case: Path, monitors: list[VolumeMonitorIn]) -> None:
    boxes = [monitor for monitor in monitors if monitor.region_type == "box"]
    if not boxes:
        return
    actions = []
    for monitor in boxes:
        zone = _monitor_zone_name(monitor)
        lo = " ".join(f"{value:.9g}" for value in monitor.box_min or ())
        hi = " ".join(f"{value:.9g}" for value in monitor.box_max or ())
        actions.append(f"""\
    {{
        name    {zone}Cells;
        type    cellSet;
        action  new;
        source  boxToCell;
        box     ({lo}) ({hi});
    }}
    {{
        name    {zone};
        type    cellZoneSet;
        action  new;
        source  setToCellZone;
        set     {zone}Cells;
    }}""")
    path = case / "system" / "topoSetDictPrepFoamMonitors"
    path.write_text(f"""\
FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      topoSetDict;
}}

actions
(
{chr(10).join(actions)}
);

// ************************************************************************* //
""")
    log_path = case / "log.monitorZones"
    command = (
        f"source '{FOAM_BASHRC}' >/dev/null 2>&1 && "
        f"cd '{case}' && topoSet -case . -dict system/{path.name}"
    )
    with log_path.open("w") as log:
        proc = subprocess.run(
            ["bash", "-c", command],
            stdout=log,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=300,
        )
    if proc.returncode != 0:
        raise HTTPException(500, {
            "stage": "monitor_volume_zones",
            "log_path": str(log_path),
            "log_tail": log_path.read_text(errors="replace")[-5000:],
        })


def _volume_monitor_model(monitor: VolumeMonitorIn) -> md.VolumeMonitor:
    values = monitor.model_dump()
    values.pop("box_min", None)
    values.pop("box_max", None)
    if monitor.region_type == "box":
        values["region_type"] = "cellZone"
        values["region_name"] = _monitor_zone_name(monitor)
    return md.VolumeMonitor(**values)


def _mesh_revision(case: Path) -> str:
    digest = hashlib.sha256()
    mesh = case / "constant" / "polyMesh"
    for name in ("points", "faces", "owner", "neighbour", "boundary"):
        path = mesh / name
        if not path.is_file():
            raise HTTPException(422, f"constant/polyMesh/{name} is required for probe validation")
        stat = path.stat()
        digest.update(f"{name}:{stat.st_size}:{stat.st_mtime_ns}\n".encode())
    return digest.hexdigest()


def _probe_scratch(case: Path, probes: list[ProbeIn]) -> Path:
    scratch = case / ".prepfoam" / "probeValidation"
    shutil.rmtree(scratch, ignore_errors=True)
    (scratch / "constant").mkdir(parents=True)
    (scratch / "system").mkdir()
    (scratch / "0").mkdir()
    (scratch / "constant" / "polyMesh").symlink_to(
        case / "constant" / "polyMesh",
        target_is_directory=True,
    )
    for name in ("fvSchemes", "fvSolution"):
        source = case / "system" / name
        if not source.is_file():
            raise HTTPException(422, f"system/{name} is required for probe validation")
        (scratch / "system" / name).symlink_to(source)
    (scratch / "0" / "T").write_text("""FoamFile
{
    version 2.0;
    format ascii;
    class volScalarField;
    location \"0\";
    object T;
}
dimensions [0 0 0 1 0 0 0];
internalField uniform 0;
boundaryField
{
    \".*\"
    {
        type calculated;
        value uniform 0;
    }
}
""")
    locations = "\n".join(
        f"            ({' '.join(f'{value:.17g}' for value in probe.position)})"
        for probe in probes
    )
    control_text = f"""FoamFile
{{
    version 2.0;
    format ascii;
    class dictionary;
    object controlDict;
}}
application postProcess;
startFrom startTime;
startTime 0;
stopAt endTime;
endTime 0;
deltaT 1;
writeControl timeStep;
writeInterval 1;
writeFormat ascii;
writePrecision 12;
functions
{{
    prepFoamProbeValidation
    {{
        type probes;
        libs (sampling);
        writeControl timeStep;
        writeInterval 1;
        fields (T);
        fixedLocations true;
        probeLocations
        (
{locations}
        );
    }}
}}
"""
    (scratch / "system" / "probeValidationDict").write_text(control_text)
    (scratch / "system" / "controlDict").write_text(control_text)
    return scratch


def _run_probe_foam(case: Path, scratch: Path, command: str, log_path: Path) -> None:
    environment = os.environ.copy()
    environment["OMP_NUM_THREADS"] = "1"
    shell = (
        f"source {shlex.quote(FOAM_BASHRC)} >/dev/null 2>&1 && "
        f"cd {shlex.quote(str(case))} && {command}"
    )
    with log_path.open("w") as log:
        completed = subprocess.run(
            ["bash", "-c", shell],
            stdout=log,
            stderr=subprocess.STDOUT,
            text=True,
            env=environment,
            timeout=600,
        )
    if completed.returncode != 0:
        raise HTTPException(500, {
            "stage": "probe_mesh_validation",
            "command": command,
            "log_path": str(log_path),
            "log_tail": log_path.read_text(errors="replace")[-5000:],
        })


def _same_point(left: tuple[float, float, float], right: tuple[float, float, float]) -> bool:
    scale = max(1.0, *(abs(value) for value in (*left, *right)))
    return all(abs(a - b) <= 1.0e-10 * scale for a, b in zip(left, right))


def _validate_probe_locations(
    case: Path,
    probes: list[ProbeIn],
    include_nearest_cell: bool = True,
) -> dict:
    revision = _mesh_revision(case)
    if not probes:
        return {
            "mesh_revision": revision,
            "all_valid": True,
            "valid_count": 0,
            "invalid_count": 0,
            "probes": [],
        }
    scratch = _probe_scratch(case, probes)
    validation_log = case / "log.probeValidation"
    centres_log = case / "log.probeCellCentres"
    try:
        _run_probe_foam(
            case,
            scratch,
            (
                f"postProcess -case {shlex.quote(str(scratch))} "
                "-dict system/probeValidationDict -time 0"
            ),
            validation_log,
        )
        text = validation_log.read_text(errors="replace")
        missing_locations = [
            tuple(float(value) for value in match.split())
            for match in re.findall(
                r"Did not find location \(([^)]+)\) in any cell",
                text,
            )
        ]
        invalid_indices = [
            index
            for index, probe in enumerate(probes)
            if any(_same_point(probe.position, missing) for missing in missing_locations)
        ]
        suggestions: dict[int, dict] = {}
        if invalid_indices and include_nearest_cell:
            _run_probe_foam(
                case,
                scratch,
                f"postProcess -case {shlex.quote(str(scratch))} -func writeCellCentres -constant",
                centres_log,
            )
            request_path = scratch / "nearest-request.json"
            output_path = scratch / "nearest-output.json"
            request_path.write_text(json.dumps({
                "points": [list(probes[index].position) for index in invalid_indices],
            }))
            completed = subprocess.run(
                [
                    str(VIZ_PYTHON),
                    str(NEAREST_CELL_SCRIPT),
                    "--centres", str(scratch / "constant" / "C"),
                    "--request", str(request_path),
                    "--output", str(output_path),
                ],
                capture_output=True,
                text=True,
                timeout=600,
            )
            if completed.returncode != 0:
                raise HTTPException(500, {
                    "stage": "nearest_fluid_cell",
                    "msg": (completed.stderr or completed.stdout)[-5000:],
                })
            nearest = json.loads(output_path.read_text())
            suggestions = dict(zip(invalid_indices, nearest["nearest"]))
        rows = []
        for index, probe in enumerate(probes):
            valid = index not in invalid_indices
            rows.append({
                "name": probe.name,
                "requested_position": list(probe.position),
                "valid": valid,
                "mapping": "containing fluid cell" if valid else "outside reconstructed fluid mesh",
                "nearest_cell": suggestions.get(index),
            })
        result = {
            "schema_version": 1,
            "case_path": str(case),
            "mesh_revision": revision,
            "method": "OpenFOAM-v2206 probes::findElements; nearest suggestion uses writeCellCentres",
            "all_valid": not invalid_indices,
            "valid_count": len(probes) - len(invalid_indices),
            "invalid_count": len(invalid_indices),
            "probes": rows,
            "log_path": str(validation_log),
        }
        (case / ".prepfoam_probe_validation.json").write_text(
            json.dumps(result, indent=2) + "\n"
        )
        return result
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


@router.post("/probes/validate")
def validate_probes(req: ProbeValidationRequest) -> dict:
    case = _validate_case(req.case_path)
    return _validate_probe_locations(case, req.probes, req.include_nearest_cell)


@router.post("/apply", response_model=ApplyResponse)
def apply_monitors(req: ApplyRequest) -> ApplyResponse:
    case = _validate_case(req.case_path)
    cd_path = case / "system" / "controlDict"
    if not cd_path.exists():
        raise HTTPException(404, "system/controlDict missing — bootstrap solver case first")

    probe_validation = _validate_probe_locations(
        case,
        req.monitors.probes,
        include_nearest_cell=True,
    )
    if not probe_validation["all_valid"]:
        raise HTTPException(422, {
            "stage": "probe_mesh_validation",
            "reason": "One or more probes are outside the reconstructed fluid mesh",
            "validation": probe_validation,
        })
    _prepare_volume_monitor_zones(case, req.monitors.volume_monitors)
    ms = md.MonitorSet(
        cross_sections=[md.CrossSection(**cs.model_dump()) for cs in req.monitors.cross_sections],
        patch_monitors=[md.PatchMonitor(**pm.model_dump()) for pm in req.monitors.patch_monitors],
        volume_monitors=[_volume_monitor_model(vm) for vm in req.monitors.volume_monitors],
        cloud_monitors=[md.CloudMonitor(**cm.model_dump()) for cm in req.monitors.cloud_monitors],
        derived_fields=[md.DerivedField(**field.model_dump()) for field in req.monitors.derived_fields],
        probes=[md.ProbePoint(**p.model_dump()) for p in req.monitors.probes],
        iso_surfaces=[md.IsoSurface(**iso.model_dump()) for iso in req.monitors.iso_surfaces],
    )
    block = md.render(ms)
    cd_text = cd_path.read_text()
    new_text = md.inject_into_controldict(cd_text, block)
    cd_path.write_text(new_text)
    (case / MONITOR_METADATA).write_text(json.dumps({
        "schema_version": 4,
        "monitors": req.monitors.model_dump(mode="json"),
        "probe_validation": probe_validation,
    }, indent=2) + "\n")
    workflow_path = case / CASE_METADATA
    try:
        workflow_metadata = json.loads(workflow_path.read_text()) if workflow_path.is_file() else {}
    except json.JSONDecodeError:
        workflow_metadata = {}
    workflow_metadata.setdefault("schema_version", "1")
    workflow_metadata.setdefault("case_name", case.name)
    workflow_metadata.setdefault("workflow", {})["monitors"] = req.monitors.model_dump(mode="json")
    workflow_path.write_text(json.dumps(workflow_metadata, indent=2) + "\n")

    return ApplyResponse(
        applied=True,
        control_dict_path=str(cd_path),
        n_cross_sections=len(ms.cross_sections),
        n_patch_monitors=len(ms.patch_monitors),
        n_volume_monitors=len(ms.volume_monitors),
        n_cloud_monitors=len(ms.cloud_monitors),
        n_derived_fields=len(ms.derived_fields),
        n_probes=len(ms.probes),
        n_iso_surfaces=len(ms.iso_surfaces),
        probe_validation=probe_validation,
        block_preview=block,
    )


@router.post("/preview")
def preview_monitors(req: ApplyRequest) -> dict:
    """Render the monitors block without touching disk — for the UI to show."""
    ms = md.MonitorSet(
        cross_sections=[md.CrossSection(**cs.model_dump()) for cs in req.monitors.cross_sections],
        patch_monitors=[md.PatchMonitor(**pm.model_dump()) for pm in req.monitors.patch_monitors],
        volume_monitors=[_volume_monitor_model(vm) for vm in req.monitors.volume_monitors],
        cloud_monitors=[md.CloudMonitor(**cm.model_dump()) for cm in req.monitors.cloud_monitors],
        derived_fields=[md.DerivedField(**field.model_dump()) for field in req.monitors.derived_fields],
        probes=[md.ProbePoint(**p.model_dump()) for p in req.monitors.probes],
        iso_surfaces=[md.IsoSurface(**iso.model_dump()) for iso in req.monitors.iso_surfaces],
    )
    return {"block": md.render(ms), "n_iso_surfaces": len(ms.iso_surfaces)}


class CollectRequest(BaseModel):
    case_path: str


def _float(value: str) -> float | None:
    try:
        parsed = float(value)
    except ValueError:
        return None
    return parsed if math.isfinite(parsed) and abs(parsed) < 1e299 else None


def _row_tokens(line: str) -> list[str]:
    return re.findall(r"\([^()]*\)|[^\s]+", line.strip())


def _value_columns(label: str, token: str) -> dict[str, float]:
    if token.startswith("(") and token.endswith(")"):
        values = [_float(item) for item in token[1:-1].split()]
        if values and all(value is not None for value in values):
            numeric = [float(value) for value in values if value is not None]
            axes = ["x", "y", "z"]
            columns = {
                f"{label}.{axes[index] if index < len(axes) else index}": value
                for index, value in enumerate(numeric)
            }
            columns[f"{label}.magnitude"] = math.sqrt(sum(value * value for value in numeric))
            return columns
        return {}
    value = _float(token)
    return {label: value} if value is not None else {}


def _time_stats(rows: list[tuple[float, float]]) -> dict:
    ordered = sorted({time: value for time, value in rows}.items())
    if not ordered:
        return {}
    times = [item[0] for item in ordered]
    values = [item[1] for item in ordered]
    minimum = min(range(len(values)), key=values.__getitem__)
    maximum = max(range(len(values)), key=values.__getitem__)
    integral = 0.0
    for index in range(1, len(ordered)):
        dt = times[index] - times[index - 1]
        if dt > 0:
            integral += 0.5 * (values[index] + values[index - 1]) * dt
    duration = times[-1] - times[0]
    return {
        "count": len(values),
        "time_start": times[0],
        "time_end": times[-1],
        "min": values[minimum],
        "time_of_min": times[minimum],
        "max": values[maximum],
        "time_of_max": times[maximum],
        "mean": sum(values) / len(values),
        "time_weighted_mean": integral / duration if duration > 0 else values[-1],
        "integral": integral,
        "final": values[-1],
    }


def _probe_names(case: Path) -> list[str]:
    metadata = case / MONITOR_METADATA
    if not metadata.is_file():
        return []
    try:
        payload = json.loads(metadata.read_text())
    except json.JSONDecodeError:
        return []
    return [
        str(item.get("name") or f"probe_{index}")
        for index, item in enumerate(payload.get("monitors", {}).get("probes", []))
    ]


def _parse_probe_field(path: Path, names: list[str]) -> list[dict]:
    rows: list[dict] = []
    for line in path.read_text(errors="replace").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        tokens = _row_tokens(line)
        time = _float(tokens[0]) if tokens else None
        if time is None:
            continue
        row: dict[str, float] = {"time": time}
        for index, token in enumerate(tokens[1:]):
            label = names[index] if index < len(names) else f"probe_{index}"
            row.update(_value_columns(label, token))
        if len(row) > 1:
            rows.append(row)
    return rows


def _table_header(lines: list[str]) -> list[str]:
    for line in reversed(lines):
        clean = line.lstrip("#").strip()
        if re.match(r"(?i)^time(?:\s|$)", clean):
            return re.split(r"\s+", clean)
    return []


def _parse_table(path: Path) -> list[dict]:
    comments: list[str] = []
    rows: list[dict] = []
    for line in path.read_text(errors="replace").splitlines():
        if not line.strip():
            continue
        if line.lstrip().startswith("#"):
            comments.append(line)
            continue
        tokens = _row_tokens(line)
        time = _float(tokens[0]) if tokens else None
        if time is None:
            continue
        header = _table_header(comments)
        labels = header[1:] if len(header) > 1 else []
        row: dict[str, float] = {"time": time}
        for index, token in enumerate(tokens[1:]):
            label = labels[index] if index < len(labels) else f"value_{index + 1}"
            row.update(_value_columns(label, token))
        if len(row) > 1:
            rows.append(row)
    return rows


def _merge_rows(parts: list[list[dict]]) -> list[dict]:
    by_time: dict[float, dict] = {}
    for rows in parts:
        for row in rows:
            by_time.setdefault(float(row["time"]), {}).update(row)
    return [by_time[key] for key in sorted(by_time)]


def _safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value).strip("._") or "monitor"


def _write_dataset(output: Path, name: str, rows: list[dict], source: str) -> dict:
    columns = sorted({key for row in rows for key in row if key != "time"})
    csv_name = f"{_safe_name(name)}.csv"
    with (output / csv_name).open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["time", *columns])
        writer.writeheader()
        writer.writerows(rows)
    stats = {
        column: _time_stats([
            (float(row["time"]), float(row[column]))
            for row in rows if column in row
        ])
        for column in columns
    }
    return {
        "name": name,
        "source": source,
        "csv": csv_name,
        "rows": len(rows),
        "columns": columns,
        "statistics": stats,
    }


def _collect_case(case: Path) -> dict:
    post = case / "postProcessing"
    if not post.is_dir():
        raise HTTPException(404, "postProcessing/ does not exist; run the solver or function objects first")
    output = post / COLLECTED_DIR
    shutil.rmtree(output, ignore_errors=True)
    output.mkdir(parents=True)
    names = _probe_names(case)
    datasets: list[dict] = []

    probe_root = post / "probes"
    if probe_root.is_dir():
        fields: dict[str, list[Path]] = defaultdict(list)
        for path in sorted(probe_root.glob("*/*")):
            if path.is_file() and not path.name.startswith("."):
                fields[path.name].append(path)
        for field_name, paths in sorted(fields.items()):
            rows = _merge_rows([_parse_probe_field(path, names) for path in paths])
            if rows:
                datasets.append(_write_dataset(
                    output, f"probes_{field_name}", rows,
                    str(paths[0].relative_to(case)),
                ))

    ignored = {COLLECTED_DIR, "videos", "meshPreview", "resultPreview", "probes"}
    for monitor_dir in sorted(post.iterdir()):
        if not monitor_dir.is_dir() or monitor_dir.name in ignored:
            continue
        table_paths = [
            path for path in sorted(monitor_dir.glob("*/*"))
            if path.is_file() and path.suffix.lower() in {"", ".dat"}
        ]
        if not table_paths:
            continue
        rows = _merge_rows([_parse_table(path) for path in table_paths])
        if rows:
            datasets.append(_write_dataset(
                output, monitor_dir.name, rows,
                str(table_paths[0].relative_to(case)),
            ))

    payload = {
        "schema_version": 1,
        "case_name": case.name,
        "case_path": str(case),
        "datasets": datasets,
        "warnings": [] if datasets else ["No numeric monitor outputs were found."],
    }
    summary_path = output / "summary.json"
    summary_path.write_text(json.dumps(payload, indent=2) + "\n")
    return {**payload, "output_path": str(output), "summary_path": str(summary_path)}


@router.post("/collect")
def collect_monitor_results(req: CollectRequest) -> dict:
    return _collect_case(_validate_case(req.case_path))


@router.get("/results")
def monitor_results(case_path: str) -> dict:
    case = _validate_case(case_path)
    summary = case / "postProcessing" / COLLECTED_DIR / "summary.json"
    if not summary.is_file():
        return _collect_case(case)
    try:
        return {
            **json.loads(summary.read_text()),
            "output_path": str(summary.parent),
            "summary_path": str(summary),
        }
    except json.JSONDecodeError as exc:
        raise HTTPException(500, f"invalid monitor summary: {summary}") from exc


@router.get("/export")
def export_monitor_results(case_path: str):
    case = _validate_case(case_path)
    collected = _collect_case(case)
    output = Path(collected["output_path"])
    archive = shutil.make_archive(
        str(case / "postProcessing" / f"{case.name}_monitor_data"),
        "zip",
        root_dir=output,
    )
    return FileResponse(
        archive,
        filename=f"{case.name}_monitor_data.zip",
        media_type="application/zip",
    )


def _validate_case(case_path: str) -> Path:
    return validate_case_path(case_path)
