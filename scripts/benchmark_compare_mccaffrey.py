#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import math
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from benchmark_validation import PROJECT_ROOT, RUNS_ROOT, load_json, now


PROBE_RE = re.compile(r"^# Probe \d+ \(([-+0-9.eE]+) ([-+0-9.eE]+) ([-+0-9.eE]+)\)")
VECTOR_RE = re.compile(r"\(([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\)")


def probe_coordinates(path: Path) -> np.ndarray:
    points = []
    for line in path.read_text().splitlines():
        match = PROBE_RE.match(line)
        if match:
            points.append([float(value) for value in match.groups()])
    if not points:
        raise ValueError("no probe coordinates in {}".format(path))
    return np.asarray(points)


def scalar_samples(path: Path, count: int) -> tuple[np.ndarray, np.ndarray]:
    rows = []
    for line in path.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        values = [float(value) for value in line.split()]
        if len(values) != count + 1:
            raise ValueError("unexpected scalar probe row in {}".format(path))
        rows.append(values)
    data = np.asarray(rows)
    return data[:, 0], data[:, 1:]


def vector_samples(path: Path, count: int) -> tuple[np.ndarray, np.ndarray]:
    times = []
    rows = []
    for line in path.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        time_text = line.split("(", 1)[0].strip()
        vectors = [[float(value) for value in match] for match in VECTOR_RE.findall(line)]
        if len(vectors) != count:
            raise ValueError("unexpected vector probe row in {}".format(path))
        times.append(float(time_text))
        rows.append(vectors)
    return np.asarray(times), np.asarray(rows)


def time_average(times: np.ndarray, values: np.ndarray, mask: np.ndarray) -> np.ndarray:
    selected_times = times[mask]
    selected_values = values[mask]
    if len(selected_times) < 2 or selected_times[-1] <= selected_times[0]:
        raise ValueError("at least two distinct samples are required for a time average")
    return np.trapz(selected_values, selected_times, axis=0) / (selected_times[-1] - selected_times[0])


def csv_xy(path: Path) -> tuple[np.ndarray, np.ndarray]:
    data = np.genfromtxt(path, delimiter=",", skip_header=1)
    data = data[np.isfinite(data).all(axis=1)]
    return data[:, 0], data[:, 1]


def aggregate_duplicate_x(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    unique = np.unique(x)
    return unique, np.asarray([np.mean(y[x == value]) for value in unique])


def metrics(simulation: np.ndarray, reference: np.ndarray) -> dict:
    residual = simulation - reference
    span = float(np.max(reference) - np.min(reference))
    rmse = float(np.sqrt(np.mean(np.square(residual))))
    return {
        "count": int(simulation.size),
        "bias": float(np.mean(residual)),
        "mae": float(np.mean(np.abs(residual))),
        "rmse": rmse,
        "normalized_rmse_by_reference_range": rmse / span if span > 0 else None,
        "maximum_absolute_error": float(np.max(np.abs(residual))),
    }


def variant_profile(case: Path, start: float, end: float, power_kw: float) -> dict:
    t_path = case / "postProcessing" / "probes" / "0" / "T"
    u_path = case / "postProcessing" / "probes" / "0" / "U"
    points = probe_coordinates(t_path)
    t_time, temperature = scalar_samples(t_path, len(points))
    u_time, velocity = vector_samples(u_path, len(points))
    if not np.array_equal(t_time, u_time):
        raise ValueError("T and U probe times differ in {}".format(case))
    mask = (t_time >= start) & (t_time <= end)
    if not np.any(mask):
        raise ValueError("no samples in requested averaging interval")
    q04 = power_kw ** 0.4
    q02 = power_kw ** 0.2
    return {
        "z_m": points[:, 2],
        "z_over_q04": points[:, 2] / q04,
        "delta_temperature_c": time_average(t_time, temperature, mask) - 293.15,
        "vertical_velocity_over_q02": time_average(t_time, velocity[:, :, 2], mask) / q02,
        "vertical_velocity_m_per_s": time_average(t_time, velocity[:, :, 2], mask),
        "sample_count": int(np.count_nonzero(mask)),
        "actual_start_s": float(t_time[mask][0]),
        "actual_end_s": float(t_time[mask][-1]),
    }


def serializable_profile(profile: dict) -> dict:
    return {
        key: value.tolist() if isinstance(value, np.ndarray) else value
        for key, value in profile.items()
    }


def compare_profile(profile: dict, reference_x: np.ndarray, reference_y: np.ndarray) -> dict:
    reference_x, reference_y = aggregate_duplicate_x(reference_x, reference_y)
    mask = (profile["z_over_q04"] >= reference_x.min()) & (
        profile["z_over_q04"] <= reference_x.max()
    )
    return {
        "mask": mask,
        "reference_at_probe": np.interp(profile["z_over_q04"][mask], reference_x, reference_y),
        "reference_x": reference_x,
        "reference_y": reference_y,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--start", type=float, default=10.0)
    parser.add_argument("--end", type=float, default=30.0)
    parser.add_argument("--variants", nargs="+", default=["medium"])
    parser.add_argument("--declare-only", action="store_true")
    args = parser.parse_args()

    case_root = RUNS_ROOT / args.run_id / "mccaffrey_buoyant_plume"
    output = case_root / "results" / "comparison"
    figures = case_root / "results" / "figures"
    output.mkdir(parents=True, exist_ok=True)
    figures.mkdir(parents=True, exist_ok=True)
    plan = {
        "quantities_interval_and_alignment_predeclared_before_results": True,
        "power_kw": 21.7,
        "time_alignment": "simulation ignition t=0; unshifted physical time",
        "averaging_interval_s": [args.start, args.end],
        "temperature_quantity": "centerline time-mean T - 293.15 K",
        "velocity_quantity": "centerline time-mean U_z / Q^0.2",
        "time_averaging": "trapezoidal integration over physical time",
        "spatial_mapping": "linear interpolation of digitized reference at probe z/Q^0.4",
        "uncertainty": (
            "The MaCFP documentation calls the digitization a rough estimate but "
            "provides no numeric experimental or digitization uncertainty."
        ),
        "acceptance_criteria": None,
        "consequence": "Metrics are reported; Pass/Fail cannot be assigned scientifically.",
    }
    plan_path = output / "comparison-plan.json"
    if args.declare_only:
        plan_path.write_text(json.dumps({"declared_at": now(), **plan}, indent=2) + "\n")
        print(json.dumps({"comparison_plan": str(plan_path)}, indent=2))
        return 0
    if not plan_path.is_file():
        raise RuntimeError("comparison plan must be declared before reading formal results")
    declared_plan = load_json(plan_path)
    if any(declared_plan.get(key) != value for key, value in plan.items()):
        raise RuntimeError("declared comparison plan differs from requested comparison")
    data_root = PROJECT_ROOT / "database" / "mccaffrey_buoyant_plume" / "raw" / "macfp"
    correlation_root = data_root / "Experimental_Data"
    experiment_root = data_root / "Computational_Results" / "2017" / "Data"
    temperature_correlation = csv_xy(correlation_root / "McCaffrey_Correlation_Temperature.csv")
    velocity_correlation = csv_xy(correlation_root / "McCaffrey_Correlation_Velocity.csv")
    temperature_experiment = csv_xy(experiment_root / "McCaffrey_22kW_T.csv")
    velocity_experiment = csv_xy(experiment_root / "McCaffrey_22kW_V.csv")

    profiles = {
        variant: variant_profile(case_root / variant, args.start, args.end, 21.7)
        for variant in args.variants
    }
    result = {
        "generated_at": now(),
        "case": "mccaffrey_buoyant_plume",
        "comparison_plan": declared_plan,
        "sources": {
            "temperature_experiment": str(
                (experiment_root / "McCaffrey_22kW_T.csv").relative_to(PROJECT_ROOT)
            ),
            "velocity_experiment": str(
                (experiment_root / "McCaffrey_22kW_V.csv").relative_to(PROJECT_ROOT)
            ),
            "temperature_correlation": str(
                (correlation_root / "McCaffrey_Correlation_Temperature.csv").relative_to(PROJECT_ROOT)
            ),
            "velocity_correlation": str(
                (correlation_root / "McCaffrey_Correlation_Velocity.csv").relative_to(PROJECT_ROOT)
            ),
        },
        "variants": {},
        "validation_conclusion": "Not Assessable",
        "highest_level": "G5",
        "limitations": [
            "No numeric experimental uncertainty or scientifically sourced acceptance criterion.",
            "The stock fireFoam CH4 reaction is a declared surrogate for the reference LNG formula.",
            "The source is a surface mass-flow inlet on the mapped burner patch; the installed FireFOAM CH4 chemistry remains the declared LNG surrogate.",
        ],
    }

    with (output / "centerline_profiles.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow([
            "variant", "z_m", "z_over_q04", "delta_temperature_c",
            "vertical_velocity_m_per_s", "vertical_velocity_over_q02",
        ])
        for variant, profile in profiles.items():
            for values in zip(
                profile["z_m"], profile["z_over_q04"], profile["delta_temperature_c"],
                profile["vertical_velocity_m_per_s"], profile["vertical_velocity_over_q02"],
            ):
                writer.writerow([variant, *values])

    for variant, profile in profiles.items():
        t_exp = compare_profile(profile, *temperature_experiment)
        v_exp = compare_profile(profile, *velocity_experiment)
        t_corr = compare_profile(profile, *temperature_correlation)
        v_corr = compare_profile(profile, *velocity_correlation)
        result["variants"][variant] = {
            "profile": serializable_profile(profile),
            "temperature_vs_digitized_experiment": metrics(
                profile["delta_temperature_c"][t_exp["mask"]], t_exp["reference_at_probe"]
            ),
            "velocity_vs_digitized_experiment": metrics(
                profile["vertical_velocity_over_q02"][v_exp["mask"]], v_exp["reference_at_probe"]
            ),
            "temperature_vs_published_correlation": metrics(
                profile["delta_temperature_c"][t_corr["mask"]], t_corr["reference_at_probe"]
            ),
            "velocity_vs_published_correlation": metrics(
                profile["vertical_velocity_over_q02"][v_corr["mask"]], v_corr["reference_at_probe"]
            ),
        }

    colors = {"baseline": "#2563eb", "medium": "#dc2626"}
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.5))
    for variant, profile in profiles.items():
        axes[0].plot(
            profile["z_over_q04"], profile["delta_temperature_c"], "o-",
            color=colors[variant], label="prepFOAM {}".format(variant),
        )
        axes[1].plot(
            profile["z_over_q04"], profile["vertical_velocity_over_q02"], "o-",
            color=colors[variant], label="prepFOAM {}".format(variant),
        )
    axes[0].scatter(*temperature_experiment, s=14, color="black", alpha=0.45, label="McCaffrey data")
    axes[0].plot(*temperature_correlation, "k--", linewidth=1.2, label="published correlation")
    axes[1].scatter(*velocity_experiment, s=14, color="black", alpha=0.45, label="McCaffrey data")
    axes[1].plot(*velocity_correlation, "k--", linewidth=1.2, label="published correlation")
    axes[0].set_ylabel("$\\Delta T$ (°C)")
    axes[1].set_ylabel("$U_z/Q^{0.2}$")
    for axis in axes:
        axis.set_xscale("log")
        axis.set_xlabel("$z/Q^{0.4}$")
        axis.grid(True, which="both", alpha=0.2)
        axis.legend(fontsize=8)
    fig.suptitle("McCaffrey 21.7 kW centerline, 10–30 s mean")
    fig.tight_layout()
    figure_path = figures / "mccaffrey_centerline_comparison.png"
    fig.savefig(figure_path, dpi=180)
    plt.close(fig)
    result["figure"] = str(figure_path.relative_to(PROJECT_ROOT))

    mapping_fig, mapping_axis = plt.subplots(figsize=(4.5, 6))
    mapping_axis.add_patch(plt.Rectangle((-1.5, 0), 3.0, 3.3, fill=False, color="#64748b"))
    mapping_axis.add_patch(plt.Rectangle((-0.15, 0), 0.3, 0.025, color="#f97316", label="0.3 m burner"))
    probe_heights = profiles[args.variants[0]]["z_m"]
    mapping_axis.scatter(np.zeros_like(probe_heights), probe_heights, color="#eab308", zorder=3, label="T/U probes")
    mapping_axis.plot([0, 0], [float(np.min(probe_heights)), float(np.max(probe_heights))], color="#eab308", alpha=0.5)
    mapping_axis.set(xlim=(-1.65, 1.65), ylim=(-0.05, 3.4), xlabel="x (m)", ylabel="z (m)", title="McCaffrey centerline probe mapping")
    mapping_axis.set_aspect("equal")
    mapping_axis.grid(True, alpha=0.2)
    mapping_axis.legend(fontsize=8, loc="upper right")
    mapping_fig.tight_layout()
    mapping_path = figures / "mccaffrey_probe_mapping.png"
    mapping_fig.savefig(mapping_path, dpi=180)
    plt.close(mapping_fig)
    result["mapping_figure"] = str(mapping_path.relative_to(PROJECT_ROOT))

    result_path = output / "comparison.json"
    result_path.write_text(json.dumps(result, indent=2) + "\n")
    manifest_path = case_root / "manifest.json"
    manifest = load_json(manifest_path)
    manifest["experiment_mapping"] = result["comparison_plan"] | result["sources"]
    manifest["gates"]["G5"] = {
        "status": "passed",
        "evidence": str(result_path.relative_to(PROJECT_ROOT)),
    }
    manifest["gates"]["G6"] = {
        "status": "not_assessable",
        "reason": result["comparison_plan"]["uncertainty"],
        "evidence": str(result_path.relative_to(PROJECT_ROOT)),
    }
    manifest["highest_level"] = "G5"
    manifest["validation_conclusion"] = "Not Assessable"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({"comparison": str(result_path), "figure": str(figure_path)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
