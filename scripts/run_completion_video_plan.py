#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
RUNS_ROOT = PROJECT_ROOT / "benchmark_runs"
BUILDER = PROJECT_ROOT / "scripts" / "build_result_video.py"
IDENTIFIER = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-")


def valid_identifier(value: str) -> bool:
    return bool(value) and set(value) <= IDENTIFIER and value not in {".", ".."}


def video_key(row: dict) -> str:
    return row["field"] if row["region"] == "region0" else f"{row['region']}--{row['field']}"


def select_plan_rows(plan: dict, case_id: str | None = None) -> list[dict]:
    rows = list(plan.get("videos") or [])
    if case_id is None:
        return rows
    if not valid_identifier(case_id):
        raise ValueError(f"invalid video-plan case filter {case_id!r}")
    selected = [row for row in rows if row.get("case_id") == case_id]
    if not selected:
        raise ValueError(f"video plan contains no rows for case {case_id!r}")
    return selected


def command_for(plan: dict, row: dict) -> tuple[list[str], Path]:
    common = plan["common"]
    for key in ("run_id", "case_id", "variant", "region", "field"):
        if not valid_identifier(str(row[key])):
            raise ValueError(f"invalid video-plan identifier {key}={row[key]!r}")
    run_root = (RUNS_ROOT / row["run_id"]).resolve()
    case_root = (run_root / row["case_id"]).resolve()
    case = (case_root / row["variant"]).resolve()
    if not case.is_relative_to(case_root) or not (case / "system" / "controlDict").is_file():
        raise ValueError(f"video-plan source is not an OpenFOAM case: {case}")
    manifest = case_root / "manifest.json"
    metadata = json.loads(manifest.read_text())
    level = str(metadata.get("highest_level") or "G0")
    if not level.startswith("G") or int(level[1]) < 4:
        raise RuntimeError(f"refusing Simulation Result video for {row['case_id']}: highest={level}")
    output = (
        RUNS_ROOT
        / plan["media_run_id"]
        / row["case_id"]
        / row["variant"]
        / video_key(row)
    ).resolve()
    if not output.is_relative_to(RUNS_ROOT):
        raise ValueError("video-plan output escapes benchmark_runs")
    command = [
        sys.executable,
        str(BUILDER),
        "--source-case", str(case),
        "--source-manifest", str(manifest),
        "--cache-case", str(case),
        "--output-dir", str(output),
        "--run-id", row["run_id"],
        "--media-run-id", plan["media_run_id"],
        "--case-id", row["case_id"],
        "--variant", row["variant"],
        "--region", row["region"],
        "--field", row["field"],
        "--color-min", str(row["color_min"]),
        "--color-max", str(row["color_max"]),
        "--fps", str(common["fps"]),
        "--snapshot-hold-seconds", str(common["snapshot_hold_seconds"]),
        "--width", str(common["width"]),
        "--height", str(common["height"]),
    ]
    return command, output


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--summary", type=Path)
    parser.add_argument("--case-id")
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text())
    if plan.get("schema") != "prepfoam-result-video-plan-v1":
        raise ValueError("unsupported video plan schema")
    selected_rows = select_plan_rows(plan, args.case_id)
    results = []
    for row in selected_rows:
        command, output = command_for(plan, row)
        manifest = output / "video-manifest.json"
        if manifest.is_file() and not args.force:
            payload = json.loads(manifest.read_text())
            video = output / str(payload.get("video") or "")
            if video.is_file():
                results.append({"key": video_key(row), "status": "reused", "manifest": str(manifest)})
                continue
        process = subprocess.run(command, cwd=PROJECT_ROOT)
        results.append({
            "key": video_key(row),
            "status": "completed" if process.returncode == 0 else "failed",
            "return_code": process.returncode,
            "manifest": str(manifest),
        })
        if process.returncode != 0:
            break
    summary = {
        "schema": "prepfoam-result-video-plan-result-v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "plan": str(args.plan.resolve()),
        "case_filter": args.case_id,
        "results": results,
        "completed": len(results) == len(selected_rows) and all(
            row["status"] in {"completed", "reused"} for row in results
        ),
    }
    summary_path = args.summary or args.plan.with_name("completion-render-result.json")
    summary_path.write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    return 0 if summary["completed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
