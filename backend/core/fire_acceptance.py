"""Quantitative source-off free-burn gate for staged fire suppression."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


ARTIFACT = ".prepfoam/free-burn-gate.json"


def _hrr_series(case: Path) -> tuple[Path | None, list[tuple[float, float]]]:
    candidates = sorted((case / "postProcessing/HRR").glob("*/*.dat"))
    candidates.extend(sorted((case / "postProcessing").glob("**/*HRR*.dat")))
    for path in candidates:
        values: list[tuple[float, float]] = []
        for line in path.read_text(errors="replace").splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            columns = line.split()
            if len(columns) < 2:
                continue
            try:
                values.append((float(columns[0]), float(columns[1])))
            except ValueError:
                continue
        if values:
            return path, values
    return None, []


def _source_cutoff_evidence(case: Path, cutoff: float) -> dict[str, Any]:
    path = case / ".prepfoam_sources.json"
    if not path.is_file():
        return {"passed": False, "path": str(path), "reason": "source sidecar missing"}
    try:
        sources = json.loads(path.read_text()).get("sources", [])
    except (json.JSONDecodeError, AttributeError):
        return {"passed": False, "path": str(path), "reason": "invalid source sidecar"}
    active = [row for row in sources if row.get("enabled", True)]
    if not active:
        return {"passed": False, "path": str(path), "reason": "no declared active pilot"}
    cutoffs = [float(row.get("start_time", 0)) + float(row.get("duration", 0)) for row in active]
    passed = all(value <= cutoff + 1.0e-6 for value in cutoffs)
    return {"passed": passed, "path": str(path), "declared_cutoffs_s": cutoffs}


def evaluate_source_off_gate(
    free_burn_case: Path,
    suppression_case: Path,
    *,
    pilot_off_time_s: float,
    evaluation_end_time_s: float,
    minimum_mean_hrr_w: float,
    minimum_final_hrr_w: float,
    minimum_retention_fraction: float,
    provenance: str,
) -> dict[str, Any]:
    path, values = _hrr_series(free_burn_case)
    cutoff = [row for row in values if row[0] <= pilot_off_time_s + 1.0e-9]
    window = [row for row in values if pilot_off_time_s < row[0] <= evaluation_end_time_s + 1.0e-9]
    coverage = bool(window and window[-1][0] >= evaluation_end_time_s - 1.0e-6)
    cutoff_hrr = cutoff[-1][1] if cutoff else None
    mean_hrr = sum(value for _, value in window) / len(window) if window else None
    final_hrr = window[-1][1] if window else None
    retention = (
        final_hrr / cutoff_hrr
        if final_hrr is not None and cutoff_hrr is not None and cutoff_hrr > 0
        else None
    )
    source_evidence = _source_cutoff_evidence(free_burn_case, pilot_off_time_s)
    checks = {
        "hrr_data_coverage": coverage,
        "declared_pilot_is_off": source_evidence["passed"],
        "mean_hrr": mean_hrr is not None and mean_hrr >= minimum_mean_hrr_w,
        "final_hrr": final_hrr is not None and final_hrr >= minimum_final_hrr_w,
        "retention": retention is not None and retention >= minimum_retention_fraction,
    }
    result = {
        "schema_version": 1,
        "status": "passed" if all(checks.values()) else "failed",
        "scope": "source-off free-burn readiness; not suppression validation",
        "free_burn_case": str(free_burn_case.resolve()),
        "suppression_case": str(suppression_case.resolve()),
        "hrr_source": str(path) if path else None,
        "criteria": {
            "pilot_off_time_s": pilot_off_time_s,
            "evaluation_end_time_s": evaluation_end_time_s,
            "minimum_mean_hrr_w": minimum_mean_hrr_w,
            "minimum_final_hrr_w": minimum_final_hrr_w,
            "minimum_retention_fraction": minimum_retention_fraction,
            "provenance": provenance,
        },
        "metrics": {
            "cutoff_hrr_w": cutoff_hrr,
            "post_cutoff_mean_hrr_w": mean_hrr,
            "post_cutoff_final_hrr_w": final_hrr,
            "retention_fraction": retention,
            "last_time_s": values[-1][0] if values else None,
        },
        "source_cutoff_evidence": source_evidence,
        "checks": checks,
    }
    artifact = suppression_case / ARTIFACT
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_text(json.dumps(result, indent=2) + "\n")
    return result


def suppression_gate_status(case: Path) -> dict[str, Any]:
    path = case / ARTIFACT
    if not path.is_file():
        return {"status": "missing", "passed": False, "path": str(path)}
    try:
        payload = json.loads(path.read_text())
    except json.JSONDecodeError:
        return {"status": "invalid", "passed": False, "path": str(path)}
    return {**payload, "passed": payload.get("status") == "passed", "path": str(path)}
