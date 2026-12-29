#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from benchmark_validation import PROJECT_ROOT, RUNS_ROOT, load_json, now


PROBE_RE = re.compile(r"^# Probe \d+ \(([-+0-9.eE]+) ([-+0-9.eE]+) ([-+0-9.eE]+)\)")
VECTOR_RE = re.compile(r"\(([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\)")


def coordinates(path: Path) -> np.ndarray:
    points = []
    for line in path.read_text().splitlines():
        match = PROBE_RE.match(line)
        if match:
            points.append([float(value) for value in match.groups()])
    return np.asarray(points)


def scalar(path: Path, count: int) -> tuple[np.ndarray, np.ndarray]:
    rows = [
        [float(value) for value in line.split()]
        for line in path.read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    data = np.asarray(rows)
    if data.shape[1] != count + 1:
        raise ValueError("unexpected scalar probe width")
    return data[:, 0], data[:, 1:]


def vector(path: Path, count: int) -> tuple[np.ndarray, np.ndarray]:
    times, values = [], []
    for line in path.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        times.append(float(line.split("(", 1)[0]))
        row = [[float(value) for value in item] for item in VECTOR_RE.findall(line)]
        if len(row) != count:
            raise ValueError("unexpected vector probe width")
        values.append(row)
    return np.asarray(times), np.asarray(values)


def time_average(times: np.ndarray, values: np.ndarray, mask: np.ndarray) -> np.ndarray:
    selected_times = times[mask]
    selected_values = values[mask]
    if len(selected_times) < 2 or selected_times[-1] <= selected_times[0]:
        raise ValueError("at least two distinct samples are required for a time average")
    return np.trapz(selected_values, selected_times, axis=0) / (selected_times[-1] - selected_times[0])


def profile(case: Path, start: float, end: float) -> dict:
    probe_root = case / "postProcessing" / "probes"
    roots = sorted(
        (
            path
            for path in probe_root.iterdir()
            if path.is_dir() and (path / "T").is_file() and (path / "U").is_file()
        ),
        key=lambda path: float(path.name),
    )
    eligible = [path for path in roots if float(path.name) <= start]
    if not eligible:
        raise ValueError(f"no probe segment begins before {start} s")
    root = eligible[-1]
    points = coordinates(root / "T")
    times_t, temperature = scalar(root / "T", len(points))
    times_u, velocity = vector(root / "U", len(points))
    if not np.array_equal(times_t, times_u):
        raise ValueError("probe time axes differ")
    mask = (times_t >= start) & (times_t <= end)
    if not np.any(mask):
        raise ValueError("no samples in {}–{} s".format(start, end))
    door = np.arange(12)
    return {
        "height_m": points[door, 2],
        "temperature_c": time_average(times_t, temperature[:, door], mask) - 273.15,
        "door_normal_velocity_m_per_s": -time_average(times_t, velocity[:, door, 1], mask),
        "sample_count": int(np.count_nonzero(mask)),
        "actual_interval_s": [float(times_t[mask][0]), float(times_t[mask][-1])],
        "normal_mapping": "-U_y: generated door outward normal points toward negative y",
    }


def metrics(simulation: np.ndarray, reference: np.ndarray) -> dict:
    residual = simulation - reference
    span = float(np.max(reference) - np.min(reference))
    rmse = float(np.sqrt(np.mean(residual ** 2)))
    return {
        "count": int(len(simulation)),
        "bias": float(np.mean(residual)),
        "mae": float(np.mean(np.abs(residual))),
        "rmse": rmse,
        "normalized_rmse_by_reference_range": rmse / span if span else None,
        "maximum_absolute_error": float(np.max(np.abs(residual))),
    }


def comparison_plan(start: float, end: float) -> dict:
    return {
        "defined_before_comparison_window_was_available": True,
        "declaration_basis": "The mapping was recorded in the progress log and comparison script before the solver reached the 1700–1800 s window.",
        "time_alignment": "unshifted burner start at t=0",
        "averaging_interval_s": [start, end],
        "temperature_mapping": "door centerline T_C (°C) versus trapezoidal time-average probe T-273.15",
        "velocity_mapping": "door centerline V_C versus trapezoidal time-average -U_y",
        "spatial_mapping": "linear interpolation of experimental centerline profiles to simulation probe heights within the shared measured-height range only; no extrapolation",
        "uncertainty": "No numeric experimental uncertainty was found in the local CSV/source package.",
        "acceptance_criteria": None,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--start", type=float, default=1700.0)
    parser.add_argument("--end", type=float, default=1800.0)
    parser.add_argument("--variants", nargs="+", default=["baseline"])
    parser.add_argument("--declare-only", action="store_true")
    args = parser.parse_args()
    case_root = RUNS_ROOT / args.run_id / "steckler_compartment_fire"
    output = case_root / "results" / "comparison"
    figures = case_root / "results" / "figures"
    output.mkdir(parents=True, exist_ok=True)
    figures.mkdir(parents=True, exist_ok=True)
    plan_path = output / "comparison-plan.json"
    plan = comparison_plan(args.start, args.end)
    if args.declare_only:
        declared = {"declared_at": now(), "case": "steckler_compartment_fire", **plan}
        plan_path.write_text(json.dumps(declared, indent=2) + "\n")
        manifest_path = case_root / "manifest.json"
        manifest = load_json(manifest_path)
        manifest["experiment_mapping"] = declared | {
            "source": "database/steckler_compartment_fire/raw/firemodels_exp/Steckler_Test_11.csv"
        }
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
        print(json.dumps({"comparison_plan": str(plan_path)}, indent=2))
        return 0
    if not plan_path.is_file():
        raise RuntimeError("comparison plan must be declared before reading formal results")
    declared = load_json(plan_path)
    for key, expected in plan.items():
        if declared.get(key) != expected:
            raise RuntimeError("declared comparison plan differs for {}".format(key))
    experiment_path = PROJECT_ROOT / "database/steckler_compartment_fire/raw/firemodels_exp/Steckler_Test_11.csv"
    experiment = np.genfromtxt(experiment_path, delimiter=",", names=True)
    valid_t = np.isfinite(experiment["T_C"])
    valid_v = np.isfinite(experiment["V_C"])
    profiles = {variant: profile(case_root / variant, args.start, args.end) for variant in args.variants}
    overlap_min = max(float(np.min(experiment["Height"][valid_t])), float(np.min(experiment["Height"][valid_v])))
    overlap_max = min(float(np.max(experiment["Height"][valid_t])), float(np.max(experiment["Height"][valid_v])))
    result = {
        "generated_at": now(),
        "case": "steckler_compartment_fire",
        "comparison_plan": declared,
        "source": str(experiment_path.relative_to(PROJECT_ROOT)),
        "variants": {},
        "validation_conclusion": "Not Assessable",
        "highest_level": "G5",
        "limitations": [
            "No numeric uncertainty or scientifically sourced pass/fail threshold.",
            "The porous burner is represented by a source-backed surface CH4 mass-flow inlet on the resolved burner patch.",
            "Only the door-center profile has an unambiguous mapping to current probes.",
        ],
    }
    for variant, values in profiles.items():
        overlap = (values["height_m"] >= overlap_min) & (values["height_m"] <= overlap_max)
        compared = {
            key: value[overlap] if isinstance(value, np.ndarray) and value.shape[:1] == overlap.shape else value
            for key, value in values.items()
        }
        t_ref = np.interp(compared["height_m"], experiment["Height"][valid_t][::-1], experiment["T_C"][valid_t][::-1])
        v_ref = np.interp(compared["height_m"], experiment["Height"][valid_v][::-1], experiment["V_C"][valid_v][::-1])
        result["variants"][variant] = {
            "profile": {key: value.tolist() if isinstance(value, np.ndarray) else value for key, value in compared.items()},
            "comparison_height_range_m": [overlap_min, overlap_max],
            "temperature_reference_c": t_ref.tolist(),
            "velocity_reference_m_per_s": v_ref.tolist(),
            "temperature_metrics": metrics(compared["temperature_c"], t_ref),
            "velocity_metrics": metrics(compared["door_normal_velocity_m_per_s"], v_ref),
        }
    with (output / "door_profiles.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["variant", "height_m", "temperature_c", "door_normal_velocity_m_per_s"])
        for variant, values in profiles.items():
            for row in zip(values["height_m"], values["temperature_c"], values["door_normal_velocity_m_per_s"]):
                writer.writerow([variant, *row])
    fig, axes = plt.subplots(1, 2, figsize=(10, 5))
    axes[0].plot(experiment["T_C"][valid_t], experiment["Height"][valid_t], "ko", label="Steckler T_C")
    axes[1].plot(experiment["V_C"][valid_v], experiment["Height"][valid_v], "ko", label="Steckler V_C")
    colors = ["#2563eb", "#dc2626", "#059669"]
    for color, (variant, values) in zip(colors, profiles.items()):
        axes[0].plot(values["temperature_c"], values["height_m"], "o-", color=color, label=variant)
        axes[1].plot(values["door_normal_velocity_m_per_s"], values["height_m"], "o-", color=color, label=variant)
    axes[0].set_xlabel("Temperature (°C)")
    axes[1].set_xlabel("Door normal velocity (m/s)")
    for axis in axes:
        axis.set_ylabel("Height (m)")
        axis.grid(True, alpha=0.2)
        axis.legend(fontsize=8)
    fig.suptitle("Steckler Test 11 door center, 1700–1800 s mean")
    fig.tight_layout()
    figure_path = figures / "steckler_door_profile_comparison.png"
    fig.savefig(figure_path, dpi=180)
    plt.close(fig)
    result["figure"] = str(figure_path.relative_to(PROJECT_ROOT))

    mapping_fig, mapping_axis = plt.subplots(figsize=(4.5, 6))
    mapping_axis.add_patch(plt.Rectangle((-0.37, 0), 0.74, 1.83, fill=False, color="#64748b", label="0.74 × 1.83 m door"))
    simulation_heights = profiles[args.variants[0]]["height_m"]
    measured_heights = experiment["Height"][valid_t & valid_v]
    mapping_axis.scatter(np.full_like(simulation_heights, -0.04), simulation_heights, color="#eab308", label="prepFOAM T/U probes")
    mapping_axis.scatter(np.full_like(measured_heights, 0.04), measured_heights, marker="x", color="#111827", label="Steckler T_C/V_C heights")
    mapping_axis.set(xlim=(-0.45, 0.45), ylim=(-0.05, 1.95), xlabel="door width x (m)", ylabel="z (m)", title="Steckler door-center probe mapping")
    mapping_axis.grid(True, alpha=0.2)
    mapping_axis.legend(fontsize=8, loc="upper right")
    mapping_fig.tight_layout()
    mapping_path = figures / "steckler_door_probe_mapping.png"
    mapping_fig.savefig(mapping_path, dpi=180)
    plt.close(mapping_fig)
    result["mapping_figure"] = str(mapping_path.relative_to(PROJECT_ROOT))
    result_path = output / "comparison.json"
    result_path.write_text(json.dumps(result, indent=2) + "\n")
    manifest_path = case_root / "manifest.json"
    manifest = load_json(manifest_path)
    manifest["experiment_mapping"] = result["comparison_plan"] | {"source": result["source"]}
    manifest["gates"]["G5"] = {"status": "passed", "evidence": str(result_path.relative_to(PROJECT_ROOT))}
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
