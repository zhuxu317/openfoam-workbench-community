#!/usr/bin/env python3
from __future__ import annotations

import csv
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

if __package__:
    from . import tool_locations
else:
    import tool_locations


PROJECT_ROOT = Path(__file__).resolve().parents[1]
RUNS_ROOT = PROJECT_ROOT / "benchmark_runs"
COMPLETION_ROOT = RUNS_ROOT / "20260811-completion-phase"
MEDIA_ROOT = RUNS_ROOT / "20260811-result-media-v1"
DOCS_ROOT = PROJECT_ROOT / "docs"
TIME_PATTERN = re.compile(r"^Time =\s*([0-9.eE+-]+)\s*$", re.MULTILINE)


CASES = [
    {
        "id": "steckler_compartment_fire",
        "variant": "coarse_surface",
        "manifest": COMPLETION_ROOT / "steckler_compartment_fire" / "manifest.json",
        "target": 1800.0,
        "experiment": "G5 door temperature/velocity comparison",
        "blocker": "No sourced numeric uncertainty or acceptance threshold for G6.",
    },
    {
        "id": "mccaffrey_buoyant_plume",
        "variant": "medium",
        "manifest": RUNS_ROOT / "20260811-final-phase" / "mccaffrey_buoyant_plume" / "manifest.json",
        "target": 30.0,
        "experiment": "G5 centerline temperature/velocity comparison",
        "blocker": "No sourced numeric digitization uncertainty or acceptance threshold for G6.",
    },
    {
        "id": "pmma_solid_pyrolysis",
        "variant": "q50_450s",
        "manifest": COMPLETION_ROOT / "pmma_solid_pyrolysis" / "manifest.json",
        "target": 450.0,
        "experiment": "MLR and solid-temperature comparison pending completion",
        "blocker": "UMD temperature-dependent properties and calibrated MMA transport remain reduced.",
    },
    {
        "id": "nist_parallel_panel_flame_spread",
        "variant": "medium_layered_propane_v16",
        "manifest": COMPLETION_ROOT / "nist_parallel_panel_flame_spread" / "manifest.json",
        "target": 130.01,
        "experiment": "HRR/heat-flux/flame-front comparison pending completion and mapping",
        "blocker": "MMA is mapped to a single C3H8 carrier; no quantitative acceptance threshold is sourced.",
    },
    {
        "id": "fm_global_rack_storage_suppression",
        "variant": "medium_freeburn_skin_v3",
        "manifest": COMPLETION_ROOT / "fm_global_rack_storage_suppression" / "medium_freeburn_skin_v3" / "run-manifest.json",
        "target": None,
        "experiment": "Not Assessable",
        "blocker": "Authoritative ignition history, measured nozzle distribution and safe complete film topology are absent.",
    },
    {
        "id": "fm_datacenter_smoke_transport",
        "variant": "medium_enclosed_hot_aisle_propylene_v4",
        "manifest": COMPLETION_ROOT / "fm_datacenter_smoke_transport" / "manifest.json",
        "target": 5.0,
        "experiment": "Not Assessable",
        "blocker": "Porous screens, leaks, detector/soot optics and authoritative ignition are absent.",
    },
    {
        "id": "iso_9705_room_corner_fire",
        "variant": "baseline_layered_interfaces_v3",
        "manifest": COMPLETION_ROOT / "iso_9705_room_corner_fire" / "manifest.json",
        "target": 600.01,
        "experiment": "Not yet quantitatively mapped",
        "blocker": "The run covers the first source plateau, not the complete 4500 s experiment; property reductions remain.",
    },
    {
        "id": "lithium_ion_battery_fire",
        "variant": "illustrative_vent_medium_v4_courant_bounded",
        "manifest": COMPLETION_ROOT / "lithium_ion_battery_fire" / "illustrative_vent_medium_v4_courant_bounded" / "run-manifest.json",
        "target": 60.0,
        "experiment": "Not Assessable",
        "blocker": "The article does not provide a complete vent mass/species/enthalpy history; the run is Illustrative.",
    },
]


def read_json(path: Path) -> dict:
    return json.loads(path.read_text())


def variant_path(case: dict) -> Path:
    if case["id"] == "mccaffrey_buoyant_plume":
        return RUNS_ROOT / "20260811-final-phase" / case["id"] / case["variant"]
    return COMPLETION_ROOT / case["id"] / case["variant"]


def highest_level(manifest: dict) -> str:
    direct = manifest.get("highest_level")
    if direct:
        return str(direct).split("-", 1)[0]
    gate = manifest.get("gate") or {}
    return str(gate.get("highest_level") or "G0").split("-", 1)[0]


def latest_solver_time(path: Path) -> float | None:
    values: list[float] = []
    for log in [*path.glob("log.*"), *path.glob("results/log.*")]:
        if not log.is_file() or log.stat().st_size > 2_000_000_000:
            continue
        try:
            with log.open("rb") as stream:
                stream.seek(max(0, log.stat().st_size - 8 * 1024 * 1024))
                text = stream.read().decode(errors="replace")
        except OSError:
            continue
        values.extend(float(value) for value in TIME_PATTERN.findall(text))
    return max(values) if values else None


def latest_persisted_time(path: Path) -> float | None:
    values: list[float] = []
    for root in [path, path / "processor0"]:
        if not root.is_dir():
            continue
        for child in root.iterdir():
            if not child.is_dir():
                continue
            try:
                values.append(float(child.name))
            except ValueError:
                pass
    return max(values) if values else None


def active_workdirs() -> tuple[set[Path], dict]:
    command = [
        str(tool_locations.viz_python()),
        str(PROJECT_ROOT / "scripts" / "benchmark_rank_scheduler.py"),
        "status",
    ]
    result = subprocess.run(command, capture_output=True, text=True, check=True)
    status = json.loads(result.stdout)
    return {
        Path(lease["workdir"]).resolve() for lease in status.get("leases", [])
    }, status


def videos(case_id: str, variant: str) -> list[dict]:
    rows = []
    root = MEDIA_ROOT / case_id / variant
    for path in sorted(root.glob("*/video-manifest.json")):
        payload = read_json(path)
        video = path.parent / str(payload.get("video") or "")
        if not video.is_file():
            continue
        rows.append({
            "field": payload.get("field"),
            "region": payload.get("region", "region0"),
            "time_range_s": payload.get("time_range_s"),
            "fps": payload.get("fps"),
            "resolution": payload.get("resolution"),
            "duration_s": payload.get("expected_duration_seconds"),
            "manifest": str(path.relative_to(PROJECT_ROOT)),
            "video": str(video.relative_to(PROJECT_ROOT)),
        })
    return rows


def comparison(case_id: str) -> dict | None:
    case_root = (
        RUNS_ROOT / "20260811-final-phase" / case_id
        if case_id == "mccaffrey_buoyant_plume"
        else COMPLETION_ROOT / case_id
    )
    root = case_root / "results" / "comparison"
    path = root / "comparison.json"
    if not path.is_file():
        return None
    payload = read_json(path)
    figure = root / "comparison.png"
    declared_figure = payload.get("figure")
    if not figure.is_file() and declared_figure:
        candidate = PROJECT_ROOT / str(declared_figure)
        if candidate.is_file():
            figure = candidate
    series = root / "simulation-series.csv"
    gate = payload.get("highest_comparison_gate") or payload.get("highest_level")
    validation = payload.get("validation") or payload.get("validation_conclusion")
    if not gate or not validation:
        return None
    return {
        "highest_comparison_gate": gate,
        "validation": validation,
        "metrics": payload.get("metrics") or payload.get("variants"),
        "solid_mass_conservation_crosscheck": payload.get(
            "solid_mass_conservation_crosscheck"
        ),
        "model_form_differences": payload.get("model_form_differences") or [],
        "report": str(path.relative_to(PROJECT_ROOT)),
        "figure": str(figure.relative_to(PROJECT_ROOT)) if figure.is_file() else None,
        "series": str(series.relative_to(PROJECT_ROOT)) if series.is_file() else None,
    }


def video_verification(expected_count: int) -> dict:
    path = MEDIA_ROOT / "video-verification.json"
    if not path.is_file():
        return {"status": "not_run", "evidence": None}
    payload = read_json(path)
    if payload.get("schema") != "prepfoam-benchmark-video-verification-v1":
        raise RuntimeError("unsupported benchmark video verification schema")
    if not payload.get("passed") or int(payload.get("failed_count") or 0) != 0:
        raise RuntimeError("benchmark video verification contains failures")
    if int(payload.get("manifest_count") or 0) != expected_count:
        raise RuntimeError(
            "video verification manifest count does not match discoverable report videos"
        )
    return {
        "status": "passed",
        "manifest_count": payload["manifest_count"],
        "passed_count": payload["passed_count"],
        "evidence": str(path.relative_to(PROJECT_ROOT)),
    }


def resource_records() -> list[dict]:
    records: dict[tuple[str, str], dict] = {}
    for path in COMPLETION_ROOT.rglob("*.json"):
        try:
            payload = read_json(path)
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict):
            continue
        candidates = payload.get("runs") if isinstance(payload.get("runs"), list) else []
        if payload.get("schema") == "prepfoam-external-process-resource-monitor-v1" and payload.get("ended_at"):
            candidates = [{
                "label": payload.get("label"),
                "started_at": payload.get("process_started_at") or payload.get("coverage_started_at"),
                "ended_at": payload.get("ended_at"),
                "wall_seconds": payload.get("elapsed_coverage_seconds"),
                "ranks": payload.get("ranks"),
                "omp_num_threads": 1,
                "exit_code": None,
                "workdir": payload.get("workdir"),
                "max_rss_kib": payload.get("max_rss_kib"),
                "max_sum_process_vm_hwm_kib_upper_bound": payload.get("max_sum_process_vm_hwm_kib_upper_bound"),
                "partial_lifetime_resource_coverage": payload.get("partial_lifetime_coverage"),
            }]
        if payload.get("schema") == "prepfoam-benchmark-segment-v1":
            candidates = [{
                "label": payload.get("label"),
                "started_at": payload.get("started_at"),
                "ended_at": payload.get("ended_at"),
                "wall_seconds": payload.get("wall_seconds"),
                "ranks": payload.get("ranks"),
                "omp_num_threads": payload.get("required_omp_num_threads"),
                "exit_code": (payload.get("job_status") or {}).get("return_code"),
                "workdir": payload.get("case_path"),
                "evidence": str(path.relative_to(PROJECT_ROOT)),
            }]
        for row in candidates:
            if row.get("mode") == "adopt_external_mpi":
                continue
            label = str(row.get("label") or "")
            workdir = str(row.get("workdir") or row.get("case_path") or "")
            if not label or not row.get("started_at") or not row.get("ended_at"):
                continue
            normalized = {**row, "evidence": str(path.relative_to(PROJECT_ROOT))}
            key = (label, workdir)
            previous = records.get(key)
            if previous is None or normalized.get("max_rss_kib") is not None:
                records[key] = normalized
    return list(records.values())


def resource_summary(records: list[dict]) -> dict:
    events = []
    rank_seconds = 0.0
    for row in records:
        ranks = int(row.get("ranks") or 0)
        if not ranks:
            continue
        start = datetime.fromisoformat(str(row["started_at"]).replace("Z", "+00:00"))
        end = datetime.fromisoformat(str(row["ended_at"]).replace("Z", "+00:00"))
        left, right = start.timestamp(), end.timestamp()
        events.extend([(left, ranks), (right, -ranks)])
        rank_seconds += ranks * max(0.0, right - left)
    active = peak = 0
    for _, delta in sorted(events, key=lambda item: (item[0], item[1])):
        active += delta
        peak = max(peak, active)
    return {
        "completed_record_count": len(records),
        "completed_interval_peak_ranks": peak,
        "completed_rank_hours": round(rank_seconds / 3600.0, 6),
    }


def generate() -> None:
    active, scheduler = active_workdirs()
    rows = []
    for case in CASES:
        manifest = read_json(case["manifest"])
        path = variant_path(case).resolve()
        level = highest_level(manifest)
        latest = latest_solver_time(path)
        persisted = latest_persisted_time(path)
        target = case["target"]
        is_active = path in active
        target_reached = bool(target is not None and latest is not None and latest >= target - 1e-6)
        case_comparison = comparison(case["id"])
        if is_active:
            state = "running"
        elif level in {"G4", "G5", "G6"}:
            state = "completed_bounded_target"
        elif case["id"] in {"fm_global_rack_storage_suppression", "lithium_ion_battery_fire"}:
            state = "stopped_at_scientific_input_blocker"
        else:
            state = "pending_or_incomplete"
        rows.append({
            "run_id": path.parent.parent.name,
            "case_id": case["id"],
            "variant": case["variant"],
            "highest_level": level,
            "state": state,
            "target_time_s": target,
            "latest_solver_time_s": latest,
            "latest_persisted_time_s": persisted,
            "target_reached_from_log": target_reached,
            "validation": str(manifest.get("validation_conclusion") or "Not Assessable"),
            "experiment": (
                f"{case_comparison['highest_comparison_gate']} quantitative mapping complete"
                if case_comparison else case["experiment"]
            ),
            "main_blocker": case["blocker"],
            "manifest": str(case["manifest"].relative_to(PROJECT_ROOT)),
            "videos": videos(case["id"], case["variant"]),
            "comparison": case_comparison,
        })

    records = resource_records()
    resources = resource_summary(records)
    video_count = sum(len(row["videos"]) for row in rows)
    verified_videos = video_verification(video_count)
    summary = {
        "schema": "prepfoam-benchmark-completion-summary-v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "base_inventory_run": "20260811-final-phase",
        "completion_run": "20260811-completion-phase",
        "media_run": "20260811-result-media-v1",
        "counts": {
            "benchmarks": len(rows),
            "G4_or_higher": sum(int(row["highest_level"][1]) >= 4 for row in rows),
            "G5_or_higher": sum(int(row["highest_level"][1]) >= 5 for row in rows),
            "active": sum(row["state"] == "running" for row in rows),
            "scientific_input_blocked": sum(row["state"] == "stopped_at_scientific_input_blocker" for row in rows),
            "videos": video_count,
            "pass": 0,
            "mixed": 0,
            "fail": 0,
            "not_assessable": len(rows),
        },
        "rank_policy": {
            "limit": scheduler["rank_limit"],
            "physical_cores": scheduler["physical_cores"],
            "active_ranks_at_generation": scheduler["active_ranks"],
            "omp_num_threads": 1,
            **resources,
        },
        "video_verification": verified_videos,
        "cases": rows,
        "resource_records": records,
    }

    json_path = DOCS_ROOT / "benchmark-completion-report.json"
    csv_path = DOCS_ROOT / "benchmark-completion-report.csv"
    markdown_path = DOCS_ROOT / "benchmark-completion-report.md"
    json_path.write_text(json.dumps(summary, indent=2) + "\n")
    with csv_path.open("w", newline="") as stream:
        fields = [
            "run_id", "case_id", "variant", "highest_level", "state", "target_time_s",
            "latest_solver_time_s", "target_reached_from_log", "validation",
            "latest_persisted_time_s",
            "experiment", "main_blocker", "manifest",
        ]
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows({key: row.get(key) for key in fields} for row in rows)

    lines = [
        "# prepFOAM Benchmark completion report",
        "",
        f"Generated: `{summary['generated_at']}`.",
        "",
        "This report overlays the immutable `20260811-completion-phase` runs on the earlier `20260811-final-phase` inventory. A clean solver exit, a persisted snapshot, target completion, experiment mapping and G6 validation are separate claims.",
        "",
        "## Executive Summary",
        "",
        f"- Benchmarks: **{len(rows)}**; G4 or higher: **{summary['counts']['G4_or_higher']}**; G5 or higher: **{summary['counts']['G5_or_higher']}**.",
        f"- Active: **{summary['counts']['active']}**; stopped at scientific-input blockers: **{summary['counts']['scientific_input_blocked']}**.",
        f"- Discoverable Simulation Result videos: **{summary['counts']['videos']}**; independent stream verification: **{verified_videos['status']}**.",
        "- G6: no sourced acceptance threshold supports Pass/Mixed/Fail; all eight remain **Not Assessable**.",
        f"- Rank policy: active **{scheduler['active_ranks']}/{scheduler['rank_limit']}** at generation, OMP_NUM_THREADS=1; completed-record interval peak **{resources['completed_interval_peak_ranks']}** ranks.",
        "",
        "## Benchmark Matrix",
        "",
        "| Case | Variant | State | Solver / persisted / target [s] | Highest | Experiment | Validation | Main blocker |",
        "|---|---|---|---:|---|---|---|---|",
    ]
    for row in rows:
        latest = "—" if row["latest_solver_time_s"] is None else f"{row['latest_solver_time_s']:.6g}"
        persisted = "—" if row["latest_persisted_time_s"] is None else f"{row['latest_persisted_time_s']:.6g}"
        target = "—" if row["target_time_s"] is None else f"{row['target_time_s']:.6g}"
        lines.append(
            f"| {row['case_id']} | {row['variant']} | {row['state']} | {latest} / {persisted} / {target} | "
            f"{row['highest_level']} | {row['experiment']} | {row['validation']} | {row['main_blocker']} |"
        )
    lines.extend(["", "## Per-case evidence", ""])
    for row in rows:
        lines.extend([
            f"### {row['case_id']}",
            "",
            f"- Run/variant: `{row['run_id']}` / `{row['variant']}`.",
            f"- Manifest: [`{Path(row['manifest']).name}`](../{row['manifest']})",
            f"- State: `{row['state']}`; highest demonstrated gate: `{row['highest_level']}`.",
            f"- Solver time: `{row['latest_solver_time_s']}`; latest persisted field: "
            f"`{row['latest_persisted_time_s']}`; requested bounded target: `{row['target_time_s']}`.",
            f"- Experiment status: {row['experiment']}; validation conclusion: `{row['validation']}`.",
            f"- Main blocker/limit: {row['main_blocker']}",
        ])
        if row["videos"]:
            lines.append("- Videos:")
            for video in row["videos"]:
                lines.append(
                    f"  - {video['field']} ({video['region']}), {video['time_range_s']} s, "
                    f"{video['resolution']} at {video['fps']} fps: "
                    f"[MP4](../{video['video']}) · [manifest](../{video['manifest']})"
                )
        if row["comparison"]:
            comparison_row = row["comparison"]
            links = [f"[metrics](../{comparison_row['report']})"]
            if comparison_row["figure"]:
                links.append(f"[figure](../{comparison_row['figure']})")
            if comparison_row["series"]:
                links.append(f"[simulation CSV](../{comparison_row['series']})")
            lines.append(
                f"- Quantitative comparison: {comparison_row['highest_comparison_gate']}, "
                f"`{comparison_row['validation']}`; " + " · ".join(links)
            )
            crosscheck = comparison_row.get("solid_mass_conservation_crosscheck")
            if crosscheck:
                lines.append(
                    "- Independent solid-mass cross-check: "
                    f"`{crosscheck['status']}`; relative discrepancy "
                    f"`{100.0 * float(crosscheck['relative_difference']):.3f}%` versus "
                    f"the declared `{100.0 * float(crosscheck['relative_tolerance']):.3f}%` "
                    "tolerance. This limitation is retained and G5 does not imply G6."
                )
            for difference in comparison_row.get("model_form_differences") or []:
                lines.append(f"- Model-form evidence: {difference}")
        lines.append("")
    lines.extend([
        "## Video evidence",
        "",
        (
            f"Independent ffprobe and manifest verification passed for `{verified_videos['passed_count']}` videos: "
            f"[machine-readable evidence](../{verified_videos['evidence']})."
            if verified_videos["status"] == "passed"
            else "The independent video verification gate has not run yet."
        ),
        "",
        "## Resource evidence",
        "",
        f"The completed manifest subset contains `{resources['completed_record_count']}` auditable records, `{resources['completed_rank_hours']}` rank-hours and an interval peak of `{resources['completed_interval_peak_ranks']}` ranks. The live scheduler is authoritative for current allocation; the final total will be regenerated after active runs finish.",
        "",
        "## Interpretation limits",
        "",
        "- G1 mesh success is not a simulation result.",
        "- G3 startup is not stable target completion.",
        "- G4 is assigned only to a declared bounded physical-time gate with normal runtime evidence.",
        "- G5 means experiment data were mapped and compared; it does not imply agreement.",
        "- Illustrative Rack/Battery runs are not Benchmark validation.",
    ])
    markdown_path.write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    generate()
