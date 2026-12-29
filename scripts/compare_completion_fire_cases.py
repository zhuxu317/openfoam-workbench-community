#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pyvista as pv


PROJECT_ROOT = Path(__file__).resolve().parents[1]
TIME_LINE = re.compile(r"^Time =\s*([0-9.eE+-]+)\s*$")
SOLID_LOSS_LINE = re.compile(
    r"Total solid mass lost\s*\[kg\]\s*=\s*([0-9.eE+-]+)"
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_frozen_plan(plan: dict, case_id: str, source_case: Path) -> list[dict]:
    if plan.get("schema") != "prepfoam-comparison-plan-v1":
        raise RuntimeError("unsupported comparison plan schema")
    if plan.get("status") != "frozen_before_target_completion":
        raise RuntimeError("comparison plan was not frozen before target completion")
    source_case = source_case.resolve()
    expected_identity = {
        "run_id": source_case.parent.parent.name,
        "case_id": source_case.parent.name,
        "variant": source_case.name,
    }
    if case_id != expected_identity["case_id"]:
        raise RuntimeError(
            f"requested comparison case {case_id!r} does not match source path "
            f"{expected_identity['case_id']!r}"
        )
    for key, expected in expected_identity.items():
        if plan.get(key) != expected:
            raise RuntimeError(
                f"comparison plan {key}={plan.get(key)!r} does not match "
                f"source {expected!r}"
            )
    if not (source_case / "system" / "controlDict").is_file():
        raise RuntimeError(f"comparison source is not an OpenFOAM case: {source_case}")
    verified = []
    for row in plan.get("experiment", {}).get("files", []):
        relative = Path(str(row.get("path") or ""))
        if relative.is_absolute():
            raise RuntimeError(f"comparison source path must be repository-relative: {relative}")
        path = (PROJECT_ROOT / relative).resolve()
        if not path.is_relative_to(PROJECT_ROOT.resolve()) or not path.is_file():
            raise RuntimeError(f"comparison source file is unavailable: {relative}")
        expected_hash = str(row.get("sha256") or "")
        actual_hash = sha256_file(path)
        if not expected_hash or actual_hash != expected_hash:
            raise RuntimeError(
                f"comparison source hash mismatch for {relative}: "
                f"expected={expected_hash!r}, actual={actual_hash}"
            )
        verified.append({"path": relative.as_posix(), "sha256": actual_hash})
    if not verified:
        raise RuntimeError("comparison plan declares no hashed experimental source files")
    return verified


def cumulative_solid_loss_at_time(log_path: Path, target_time: float) -> tuple[float, float]:
    current_time = None
    candidates = []
    with log_path.open(errors="replace") as stream:
        for raw_line in stream:
            line = raw_line.strip()
            time_match = TIME_LINE.match(line)
            if time_match:
                current_time = float(time_match.group(1))
                continue
            loss_match = SOLID_LOSS_LINE.search(line)
            if loss_match and current_time is not None and current_time <= target_time + 1e-6:
                candidates.append((current_time, abs(float(loss_match.group(1)))))
    if not candidates:
        raise RuntimeError(
            f"solver log has no cumulative solid-loss record at or before {target_time:g} s"
        )
    return max(candidates, key=lambda row: row[0])


def segmented_cumulative_solid_loss(
    segments: list[tuple[Path, float]],
) -> tuple[float, list[dict]]:
    if not segments:
        raise ValueError("at least one solver-log segment is required")
    total = 0.0
    evidence = []
    previous_cutoff = -math.inf
    for path, cutoff in segments:
        if not math.isfinite(cutoff) or cutoff <= previous_cutoff:
            raise ValueError("solver-log segment cutoffs must be finite and increasing")
        selected_time, loss = cumulative_solid_loss_at_time(path, cutoff)
        total += loss
        evidence.append({
            "path": str(path),
            "sha256": sha256_file(path),
            "cutoff_time_s": cutoff,
            "selected_time_s": selected_time,
            "segment_cumulative_loss_kg": loss,
        })
        previous_cutoff = cutoff
    return total, evidence


def segmented_solid_loss_series(
    segments: list[tuple[Path, float]],
) -> tuple[np.ndarray, np.ndarray, list[dict]]:
    if not segments:
        raise ValueError("at least one solver-log segment is required")
    combined = [(0.0, 0.0)]
    evidence = []
    offset = 0.0
    previous_cutoff = -math.inf
    for path, cutoff in segments:
        if not math.isfinite(cutoff) or cutoff <= previous_cutoff:
            raise ValueError("solver-log segment cutoffs must be finite and increasing")
        current_time = None
        rows = []
        for line in path.read_text(errors="replace").splitlines():
            match = TIME_LINE.match(line.strip())
            if match:
                current_time = float(match.group(1))
                continue
            match = SOLID_LOSS_LINE.search(line)
            if match and current_time is not None and current_time <= cutoff + 1e-9:
                rows.append((current_time, abs(float(match.group(1)))))
        if not rows:
            raise RuntimeError(
                f"solver log has no cumulative solid-loss record at or before {cutoff:g} s"
            )
        rows.sort(key=lambda row: row[0])
        selected_time, selected_loss = rows[-1]
        for time_value, segment_loss in rows:
            if time_value <= combined[-1][0] + 1e-12:
                continue
            combined.append((time_value, offset + segment_loss))
        evidence.append({
            "path": str(path),
            "sha256": sha256_file(path),
            "cutoff_time_s": cutoff,
            "selected_time_s": selected_time,
            "segment_cumulative_loss_kg": selected_loss,
            "cumulative_loss_through_segment_kg": offset + selected_loss,
        })
        offset += selected_loss
        previous_cutoff = cutoff
    time_values = np.asarray([row[0] for row in combined], dtype=float)
    losses = np.asarray([row[1] for row in combined], dtype=float)
    if np.any(np.diff(time_values) <= 0) or np.any(np.diff(losses) < -1e-12):
        raise RuntimeError("segmented solid-loss history is not monotonic")
    return time_values, losses, evidence


def read_vtk_series(vtk_root: Path) -> list[tuple[float, Path]]:
    series_files = sorted(vtk_root.glob("*.vtm.series"))
    if len(series_files) != 1:
        raise RuntimeError(
            f"expected one .vtm.series under {vtk_root}, found {len(series_files)}"
        )
    payload = json.loads(series_files[0].read_text())
    snapshots = []
    for row in payload.get("files", []):
        vtm = vtk_root / str(row["name"])
        internal = vtm.with_suffix("") / "internal.vtu"
        if internal.is_file():
            snapshots.append((float(row["time"]), internal))
    if len(snapshots) < 2:
        raise RuntimeError(f"need at least two VTK snapshots under {vtk_root}")
    return sorted(snapshots)


def integrated_scalar(mesh: pv.DataSet, field: str) -> float:
    if field not in mesh.array_names:
        raise RuntimeError(f"field {field!r} is absent; available={mesh.array_names}")
    integrated = mesh.integrate_data()
    if field in mesh.cell_data and field in integrated.cell_data:
        source = integrated.cell_data[field]
    elif field in mesh.point_data and field in integrated.point_data:
        source = integrated.point_data[field]
    else:
        raise RuntimeError(f"integrated field {field!r} has no scalar association")
    value = np.asarray(source, dtype=float).reshape(-1)
    if value.size != 1 or not np.isfinite(value[0]):
        raise RuntimeError(f"could not integrate scalar field {field!r}")
    return float(value[0])


def integrated_volume(mesh: pv.DataSet) -> float:
    integrated = mesh.integrate_data()
    for association in (integrated.cell_data, integrated.point_data):
        if "Volume" not in association:
            continue
        value = np.asarray(association["Volume"], dtype=float).reshape(-1)
        if value.size == 1 and np.isfinite(value[0]) and value[0] > 0:
            return float(value[0])
    raise RuntimeError("could not integrate the solid-region volume")


def initial_solid_density(source_case: Path, region: str) -> tuple[float, dict]:
    path = source_case / ".prepfoam_materials.json"
    payload = json.loads(path.read_text())
    assignments = [
        row for row in payload.get("assignments", [])
        if row.get("region") == region and float(row.get("rho", 0.0)) > 0
    ]
    if len(assignments) != 1:
        raise RuntimeError(
            f"expected one positive-density material assignment for {region}, "
            f"found {len(assignments)}"
        )
    assignment = assignments[0]
    return float(assignment["rho"]), {
        "path": str(path),
        "sha256": sha256_file(path),
        "region": region,
        "target": assignment.get("target"),
        "density_kg_m3": float(assignment["rho"]),
    }


def uniform_internal_value(path: Path) -> float:
    match = re.search(
        r"\binternalField\s+uniform\s+([0-9.eE+-]+)\s*;",
        path.read_text(errors="replace"),
    )
    if not match:
        raise RuntimeError(f"no uniform internalField in {path}")
    return float(match.group(1))


def validate_snapshot_fields(
    mesh: pv.DataSet,
    time_value: float,
    required_fields: tuple[str, ...],
    *,
    allow_uncomputed_initial: bool = False,
) -> list[str]:
    missing = [field for field in required_fields if field not in mesh.array_names]
    if not missing:
        return []
    if allow_uncomputed_initial and abs(time_value) <= 1e-12:
        return missing
    raise RuntimeError(
        f"snapshot at t={time_value:g} s is missing required fields {missing}; "
        f"available={mesh.array_names}"
    )


def patch_area_average(snapshot: Path, patch: str, field: str) -> float:
    boundary = snapshot.parent / "boundary" / f"{patch}.vtp"
    if not boundary.is_file():
        raise RuntimeError(f"missing VTK boundary patch {patch!r}: {boundary}")
    surface = pv.read(boundary)
    if field not in surface.array_names:
        raise RuntimeError(
            f"field {field!r} is absent on patch {patch!r}; "
            f"available={surface.array_names}"
        )
    integrated = surface.integrate_data()
    area = float(np.asarray(integrated.cell_data["Area"]).reshape(-1)[0])
    if not math.isfinite(area) or area <= 0:
        raise RuntimeError(f"patch {patch!r} has invalid area {area}")
    if field in surface.cell_data and field in integrated.cell_data:
        source = integrated.cell_data[field]
    elif field in surface.point_data and field in integrated.point_data:
        source = integrated.point_data[field]
    else:
        raise RuntimeError(f"integrated patch field {field!r} has no scalar association")
    value = float(np.asarray(source).reshape(-1)[0])
    return value / area


def read_two_header_csv(path: Path) -> dict[str, np.ndarray]:
    with path.open(newline="") as stream:
        rows = list(csv.reader(stream))
    names = rows[0]
    columns: dict[str, list[float]] = {name: [] for name in names}
    for row in rows[2:]:
        if not row or not row[0].strip():
            continue
        for index, name in enumerate(names):
            text = row[index].strip() if index < len(row) else ""
            try:
                value = float(text)
            except ValueError:
                value = math.nan
            columns[name].append(value)
    return {name: np.asarray(values, dtype=float) for name, values in columns.items()}


def aggregate_replicates(
    paths: list[Path], value_columns: list[str]
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    loaded = [read_two_header_csv(path) for path in paths]
    finite_times = [data["Time"][np.isfinite(data["Time"])] for data in loaded]
    common_time = np.arange(
        math.ceil(max(times.min() for times in finite_times)),
        math.floor(max(times.max() for times in finite_times)) + 1,
        dtype=float,
    )
    values = []
    for data in loaded:
        time = data["Time"]
        source_values = []
        for column in value_columns:
            if column in data:
                source_values.append(data[column])
        if not source_values:
            raise RuntimeError(f"none of {value_columns} found in a replicate")
        stacked = np.vstack(source_values)
        with np.errstate(invalid="ignore"):
            value = np.nanmean(stacked, axis=0)
        valid = np.isfinite(time) & np.isfinite(value)
        interpolated = np.full(common_time.shape, np.nan)
        inside = (common_time >= time[valid].min()) & (common_time <= time[valid].max())
        interpolated[inside] = np.interp(common_time[inside], time[valid], value[valid])
        values.append(interpolated)
    stack = np.vstack(values)
    with np.errstate(invalid="ignore"):
        return (
            common_time,
            np.nanmean(stack, axis=0),
            np.nanmin(stack, axis=0),
            np.nanmax(stack, axis=0),
        )


def comparison_metrics(
    simulation_time: np.ndarray,
    simulation_value: np.ndarray,
    experiment_time: np.ndarray,
    experiment_value: np.ndarray,
) -> dict[str, float | int]:
    valid_experiment = np.isfinite(experiment_time) & np.isfinite(experiment_value)
    lower = float(np.min(simulation_time))
    upper = float(np.max(simulation_time))
    selected = valid_experiment & (experiment_time >= lower) & (experiment_time <= upper)
    sample_time = experiment_time[selected]
    observed = experiment_value[selected]
    if sample_time.size < 2:
        raise RuntimeError("fewer than two overlapping comparison samples")
    predicted = np.interp(sample_time, simulation_time, simulation_value)
    error = predicted - observed
    rmse = float(np.sqrt(np.mean(error**2)))
    peak_scale = float(np.max(np.abs(observed)))
    return {
        "sample_count": int(sample_time.size),
        "time_start_s": float(sample_time[0]),
        "time_end_s": float(sample_time[-1]),
        "bias": float(np.mean(error)),
        "mae": float(np.mean(np.abs(error))),
        "rmse": rmse,
        "normalized_rmse_by_experimental_peak": (
            rmse / peak_scale if peak_scale > 0 else math.nan
        ),
        "simulation_peak": float(np.max(predicted)),
        "experimental_peak": float(np.max(observed)),
        "peak_error": float(np.max(predicted) - np.max(observed)),
        "time_to_peak_error_s": float(
            sample_time[int(np.argmax(predicted))]
            - sample_time[int(np.argmax(observed))]
        ),
    }


def resampled_mass_loss_rate(
    time_values: np.ndarray,
    solid_mass_kg: np.ndarray,
    exposed_area_m2: float,
) -> tuple[np.ndarray, np.ndarray]:
    if time_values.size < 2 or np.any(np.diff(time_values) <= 0):
        raise ValueError("mass-loss calculation requires increasing solver times")
    if exposed_area_m2 <= 0:
        raise ValueError("exposed area must be positive")
    sample_time = np.arange(
        math.ceil(float(time_values[0])),
        math.floor(float(time_values[-1])) + 1,
        dtype=float,
    )
    if sample_time.size < 2:
        raise ValueError("mass-loss calculation needs at least two 1 s samples")
    resampled_mass = np.interp(sample_time, time_values, solid_mass_kg)
    rate = (
        np.maximum(-np.gradient(resampled_mass, sample_time), 0.0)
        * 1000.0
        / exposed_area_m2
    )
    return sample_time, rate


def write_rows(path: Path, rows: list[dict[str, float]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def run_pmma(args: argparse.Namespace, plan: dict) -> dict:
    solid_snapshots = read_vtk_series(args.vtk_solid)
    initial_density, density_evidence = initial_solid_density(
        args.source_case, "pmmaRegion"
    )
    initial_temperature = uniform_internal_value(
        args.source_case / "0" / "pmmaRegion" / "T"
    )
    initial_mesh = pv.read(solid_snapshots[0][1])
    initial_volume = integrated_volume(initial_mesh)
    initial_mass = initial_density * initial_volume
    rows = []
    for time_value, snapshot in solid_snapshots:
        mesh = pv.read(snapshot)
        missing = validate_snapshot_fields(
            mesh,
            time_value,
            ("rho", "T"),
            allow_uncomputed_initial=True,
        )
        if missing:
            rows.append({
                "time_s": time_value,
                "integrated_rho_mass_kg": initial_mass,
                "back_temperature_K": initial_temperature,
                "surface_temperature_K": initial_temperature,
                "solid_temperature_min_K": initial_temperature,
                "solid_temperature_max_K": initial_temperature,
            })
            continue
        rows.append({
            "time_s": time_value,
            "integrated_rho_mass_kg": integrated_scalar(mesh, "rho"),
            "back_temperature_K": patch_area_average(
                snapshot, "Fuel_PMMA_IrradiatedSampleDisc_zone_top", "T"
            ),
            "surface_temperature_K": patch_area_average(
                snapshot,
                "region0_to_pmmaRegion_Fuel_PMMA_IrradiatedSampleDisc_zone",
                "T",
            ),
            "solid_temperature_min_K": float(np.nanmin(mesh["T"])),
            "solid_temperature_max_K": float(np.nanmax(mesh["T"])),
        })
    time_values = np.asarray([row["time_s"] for row in rows])
    loss_time, cumulative_loss, log_segments = segmented_solid_loss_series(
        args.solver_log_segments
    )
    mass_time = np.arange(
        0.0,
        math.floor(float(loss_time[-1])) + 1.0,
        dtype=float,
    )
    cumulative_loss_at_one_second = np.interp(
        mass_time, loss_time, cumulative_loss
    )
    solid_mass_at_one_second = initial_mass - cumulative_loss_at_one_second
    area = math.pi * 0.035**2
    mlr_time, mlr_at_one_second = resampled_mass_loss_rate(
        mass_time, solid_mass_at_one_second, area
    )
    for row in rows:
        time_value = float(row["time_s"])
        mass = float(np.interp(time_value, mass_time, solid_mass_at_one_second))
        value = float(np.interp(time_value, mlr_time, mlr_at_one_second))
        row["solid_mass_kg"] = mass
        row["mass_loss_rate_g_m2_s"] = float(value)
        row["remaining_mass_fraction"] = float(mass / initial_mass)

    source_root = PROJECT_ROOT / "database/pmma_solid_pyrolysis/raw/matl-db/Validation_Data/NIST_Gasification_Apparatus"
    mass_paths = [source_root / f"MaCFP-PMMA_Gasification_q50_Mass_R{i}.csv" for i in (3, 4, 5)]
    mlr_paths = [source_root / f"MaCFP-PMMA_Gasification_q50_MLR_R{i}.csv" for i in (3, 4, 5)]
    temp_paths = [source_root / f"MaCFP-PMMA_Gasification_q50_Temp_R{i}.csv" for i in (3, 4, 5)]
    mass_t, mass_mean, mass_min, mass_max = aggregate_replicates(mass_paths, ["Mass"])
    initial_by_replicate = [read_two_header_csv(path)["Mass"][0] for path in mass_paths]
    normalized_mass_series = []
    for path, initial in zip(mass_paths, initial_by_replicate, strict=True):
        data = read_two_header_csv(path)
        valid = np.isfinite(data["Time"]) & np.isfinite(data["Mass"])
        values = np.full(mass_t.shape, np.nan)
        inside = (mass_t >= data["Time"][valid].min()) & (mass_t <= data["Time"][valid].max())
        values[inside] = np.interp(mass_t[inside], data["Time"][valid], data["Mass"][valid]) / initial
        normalized_mass_series.append(values)
    normalized_stack = np.vstack(normalized_mass_series)
    normalized_mass = np.nanmean(normalized_stack, axis=0)
    mlr_t, mlr_mean, mlr_min, mlr_max = aggregate_replicates(mlr_paths, ["MLR"])
    temp_t, temp_mean, temp_min, temp_max = aggregate_replicates(
        temp_paths, ["T_back_1", "T_back_2", "T_back_3"]
    )
    metrics = {
        "remaining_mass_fraction": comparison_metrics(
            mass_time,
            solid_mass_at_one_second / initial_mass,
            mass_t,
            normalized_mass,
        ),
        "mass_loss_rate_g_m2_s": comparison_metrics(
            mlr_time, mlr_at_one_second, mlr_t, mlr_mean
        ),
        "back_temperature_K": comparison_metrics(
            time_values,
            np.asarray([row["back_temperature_K"] for row in rows]),
            temp_t,
            temp_mean,
        ),
    }
    vtk_crosscheck_time = float(time_values[-1])
    integrated_loss = initial_mass - float(rows[-1]["integrated_rho_mass_kg"])
    logged_loss = float(np.interp(vtk_crosscheck_time, loss_time, cumulative_loss))
    discrepancy = abs(integrated_loss - logged_loss)
    relative_discrepancy = discrepancy / max(logged_loss, integrated_loss, 1e-12)
    conservation_passed = math.isclose(
        integrated_loss, logged_loss, rel_tol=0.005, abs_tol=1e-8
    )
    equivalent_thickness = initial_volume / area
    predeclared_differences = list(plan["known_model_form_differences"])
    model_form_differences = [
        difference.replace(
            "The simulation sample is exactly 6.0 mm thick",
            "The simulation input targets a nominal 6.0 mm sample",
        )
        for difference in predeclared_differences
    ]
    model_form_differences.append(
        "The converted solid-region VTK volume divided by exposed area gives an "
        f"equivalent thickness of {equivalent_thickness * 1000.0:.3f} mm; this "
        "mesh-derived value, rather than the nominal input thickness, is used for "
        "the initial-mass evidence."
    )
    write_rows(args.output_dir / "simulation-series.csv", rows)
    figure, axes = plt.subplots(3, 1, figsize=(10, 12), constrained_layout=True)
    axes[0].fill_between(mass_t, np.nanmin(normalized_stack, axis=0), np.nanmax(normalized_stack, axis=0), alpha=0.2, label="experiment replicate range")
    axes[0].plot(mass_t, normalized_mass, label="experiment mean")
    axes[0].plot(
        mass_time,
        solid_mass_at_one_second / initial_mass,
        label="FireFOAM cumulative lostSolidMass",
    )
    axes[0].set_ylabel("remaining mass fraction")
    axes[1].fill_between(mlr_t, mlr_min, mlr_max, alpha=0.2)
    axes[1].plot(mlr_t, mlr_mean, label="experiment mean")
    axes[1].plot(mlr_time, mlr_at_one_second, label="FireFOAM (1 s resampled mass)")
    axes[1].set_ylabel("MLR [g/m²/s]")
    axes[2].fill_between(temp_t, temp_min, temp_max, alpha=0.2)
    axes[2].plot(temp_t, temp_mean, label="experiment mean")
    axes[2].plot(time_values, [row["back_temperature_K"] for row in rows], "o-", label="FireFOAM")
    axes[2].set_ylabel("back temperature [K]")
    axes[2].set_xlabel("time [s]")
    for axis in axes:
        axis.grid(alpha=0.25)
        axis.legend()
    figure.suptitle("PMMA q50 — pre-registered comparison (no fitted shift)")
    figure.savefig(args.output_dir / "comparison.png", dpi=160)
    plt.close(figure)
    return {
        "case_id": args.case,
        "highest_comparison_gate": "G5",
        "validation": "Not Assessable",
        "metrics": metrics,
        "initial_solid_mass_kg": initial_mass,
        "initial_solid_mass_method": "material density times VTK solid-region volume",
        "initial_solid_volume_m3": initial_volume,
        "equivalent_solid_thickness_m": equivalent_thickness,
        "initial_density_evidence": density_evidence,
        "exposed_area_m2": area,
        "solid_mass_conservation_crosscheck": {
            "vtk_time_s": vtk_crosscheck_time,
            "solver_log_time_s": vtk_crosscheck_time,
            "solver_log_segments": log_segments,
            "integrated_rho_loss_kg": integrated_loss,
            "logged_cumulative_loss_kg": logged_loss,
            "relative_difference": relative_discrepancy,
            "relative_tolerance": 0.005,
            "status": "passed" if conservation_passed else "failed",
            "claim_boundary": (
                "A failed independent rho-integral cross-check is retained as a "
                "quantitative model/numerics limitation; G5 records experiment "
                "mapping and does not imply G6 validation."
            ),
        },
        "predeclared_model_form_differences": predeclared_differences,
        "model_form_differences": model_form_differences,
    }


def run_nist(args: argparse.Namespace, plan: dict) -> dict:
    gas_snapshots = read_vtk_series(args.vtk_gas)
    rows = []
    excluded_snapshots = []
    for time_value, snapshot in gas_snapshots:
        mesh = pv.read(snapshot)
        missing = validate_snapshot_fields(
            mesh,
            time_value,
            ("Qdot", "T"),
            allow_uncomputed_initial=True,
        )
        if missing:
            excluded_snapshots.append({
                "time_s": time_value,
                "reason": "initial directory predates computed FireFOAM fields",
                "missing_fields": missing,
            })
            continue
        rows.append({
            "time_s": time_value,
            "total_hrr_kW": integrated_scalar(mesh, "Qdot") / 1000.0,
            "gas_temperature_min_K": float(np.nanmin(mesh["T"])),
            "gas_temperature_max_K": float(np.nanmax(mesh["T"])),
        })
    time_values = np.asarray([row["time_s"] for row in rows])
    hrr = np.asarray([row["total_hrr_kW"] for row in rows])
    experiment = read_two_header_csv(
        PROJECT_ROOT / "database/nist_parallel_panel_flame_spread/raw/macfp/Experimental_Data/PMMA_HRR_qrad_R6.csv"
    )
    metrics = comparison_metrics(time_values, hrr, experiment["Time"], experiment["HRR"])
    write_rows(args.output_dir / "simulation-series.csv", rows)
    figure, axis = plt.subplots(figsize=(10, 6), constrained_layout=True)
    selected = experiment["Time"] <= 130
    axis.plot(experiment["Time"][selected], experiment["HRR"][selected], "o-", label="NIST R6 total HRR")
    axis.plot(time_values, hrr, "o-", label="FireFOAM total Qdot")
    axis.axvline(120, color="black", linestyle="--", alpha=0.5, label="burner off")
    axis.set(xlabel="time [s]", ylabel="total HRR [kW]", title="NIST parallel panel — pre-registered 0–130 s comparison")
    axis.grid(alpha=0.25)
    axis.legend()
    figure.savefig(args.output_dir / "comparison.png", dpi=160)
    plt.close(figure)
    return {
        "case_id": args.case,
        "highest_comparison_gate": "G5",
        "validation": "Not Assessable",
        "metrics": {"total_hrr_kW": metrics},
        "excluded_snapshots": excluded_snapshots,
        "model_form_differences": plan["known_model_form_differences"],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", choices=["pmma_solid_pyrolysis", "nist_parallel_panel_flame_spread"], required=True)
    parser.add_argument("--source-case", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--vtk-gas", type=Path)
    parser.add_argument("--vtk-solid", type=Path)
    parser.add_argument(
        "--solver-log-segment",
        action="append",
        nargs=2,
        metavar=("PATH", "CUTOFF_TIME"),
        help=(
            "PMMA restart segment and its persisted-time cutoff. Repeat for "
            "each cumulative-loss segment; values are summed in cutoff order."
        ),
    )
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    args.source_case = args.source_case.resolve()
    args.plan = args.plan.resolve()
    plan = json.loads(args.plan.read_text())
    verified_sources = validate_frozen_plan(plan, args.case, args.source_case)
    for vtk_path in (args.vtk_gas, args.vtk_solid):
        if vtk_path is not None and not vtk_path.resolve().is_relative_to(args.source_case):
            raise RuntimeError(f"VTK comparison input is outside the declared source case: {vtk_path}")
    args.solver_log_segments = []
    if args.solver_log_segment:
        for raw_path, raw_cutoff in args.solver_log_segment:
            path = Path(raw_path).resolve()
            if not path.is_file() or not path.is_relative_to(args.source_case):
                raise RuntimeError(
                    f"solver-log segment is outside the declared source case: {path}"
                )
            args.solver_log_segments.append((path, float(raw_cutoff)))
    elif args.case == "pmma_solid_pyrolysis":
        args.solver_log_segments = [
            (args.source_case / "log.solver.txt", float(plan["simulation_target_s"]))
        ]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    if args.case == "pmma_solid_pyrolysis":
        if args.vtk_solid is None:
            parser.error("--vtk-solid is required for PMMA")
        payload = run_pmma(args, plan)
    else:
        if args.vtk_gas is None:
            parser.error("--vtk-gas is required for NIST parallel panel")
        payload = run_nist(args, plan)
    payload.update({
        "schema": "prepfoam-experiment-comparison-v1",
        "plan": str(args.plan.resolve()),
        "plan_sha256": sha256_file(args.plan),
        "source_case": str(args.source_case),
        "verified_experimental_sources": verified_sources,
        "acceptance_criteria": plan["acceptance_criteria"],
    })
    (args.output_dir / "comparison.json").write_text(json.dumps(payload, indent=2, allow_nan=False) + "\n")
    print(json.dumps(payload, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
