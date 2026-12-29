#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
import re
import statistics
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


def read_rows(root: Path) -> list[tuple[float, float]]:
    rows: dict[float, float] = {}
    for path in sorted(root.glob("*/surfaceFieldValue.dat")):
        for line in path.read_text(errors="replace").splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            values = line.split()
            try:
                time = float(values[0])
                temperature = float(values[1])
            except (IndexError, ValueError):
                continue
            rows[time] = temperature
    return sorted(rows.items())


def resolve_monitor_name(case: Path, requested: str, patch: str) -> str:
    requested_root = case / "postProcessing" / requested
    if read_rows(requested_root):
        return requested

    matches: list[str] = []
    post_processing = case / "postProcessing"
    if not post_processing.is_dir():
        return requested
    for monitor_root in post_processing.iterdir():
        if not monitor_root.is_dir() or not NAME.fullmatch(monitor_root.name):
            continue
        data_files = sorted(monitor_root.glob("*/surfaceFieldValue.dat"))
        if not data_files or not read_rows(monitor_root):
            continue
        header = "\n".join(
            path.read_text(errors="replace")[:4096]
            for path in data_files
        )
        region_match = re.search(r"^#\s*Region type\s*:\s*patch\s+(\S+)\s*$", header, re.MULTILINE)
        if region_match and region_match.group(1) == patch and "max(T)" in header:
            matches.append(monitor_root.name)
    return matches[0] if len(matches) == 1 else requested


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True, type=Path)
    parser.add_argument("--monitor", required=True)
    parser.add_argument("--patch", required=True)
    args = parser.parse_args()
    if not NAME.fullmatch(args.monitor) or not NAME.fullmatch(args.patch):
        raise SystemExit("monitor and patch must be OpenFOAM identifiers")

    monitor_name = resolve_monitor_name(args.case, args.monitor, args.patch)
    monitor_root = args.case / "postProcessing" / monitor_name
    rows = read_rows(monitor_root)
    if not rows:
        raise SystemExit(f"no surfaceFieldValue data found for monitor {args.monitor}")

    report_root = args.case / "postProcessing" / "prepfoam-reports" / monitor_name
    report_root.mkdir(parents=True, exist_ok=True)
    png_path = report_root / "temperature.png"
    markdown_path = report_root / "REPORT.md"
    maximum = max(rows, key=lambda row: row[1])
    final = rows[-1]
    baseline = rows[0][1]
    temperature_rise = max(0.0, maximum[1] - baseline)
    selection_margin = max(100.0, 0.1 * temperature_rise)
    required_upper_C = 50.0 * math.ceil(
        max(0.0, maximum[1] + selection_margin - 273.15) / 50.0
    )
    intervals = [right[0] - left[0] for left, right in zip(rows, rows[1:]) if right[0] > left[0]]
    heating_rates = [
        (right[1] - left[1]) / (right[0] - left[0])
        for left, right in zip(rows, rows[1:])
        if right[0] > left[0]
    ]
    median_interval = statistics.median(intervals) if intervals else None
    maximum_heating_rate = max(heating_rates, default=0.0)

    figure, axis = plt.subplots(figsize=(8, 4.5), dpi=160)
    axis.plot([row[0] for row in rows], [row[1] for row in rows], color="#c23b22", linewidth=2)
    axis.scatter([maximum[0]], [maximum[1]], color="#111827", s=28, zorder=3)
    axis.set_title(f"Maximum temperature on {args.patch}")
    axis.set_xlabel("Time [s]")
    axis.set_ylabel("Temperature [K]")
    axis.grid(True, color="#d1d5db", linewidth=0.6)
    figure.tight_layout()
    figure.savefig(png_path)
    plt.close(figure)

    markdown_path.write_text(
        "\n".join([
            f"# Patch Temperature Report: {args.patch}",
            "",
            f"- Monitor: `{monitor_name}`",
            "- Operation: maximum",
            f"- Samples: {len(rows)}",
            f"- Peak temperature: **{maximum[1]:.3f} K ({maximum[1] - 273.15:.3f} degC)** at {maximum[0]:.6g} s",
            f"- Final temperature: **{final[1]:.3f} K ({final[1] - 273.15:.3f} degC)** at {final[0]:.6g} s",
            "- Interpretation: gas-region boundary-field `T` on this wall Patch; this is not an internal solid temperature unless a conjugate solid region is configured.",
            "",
            "![Patch temperature](temperature.png)",
            "",
            "## Thermocouple Selection Envelope",
            "",
            f"- Observed baseline: **{baseline:.3f} K ({baseline - 273.15:.3f} degC)**.",
            f"- Illustrative screening upper range: at least **{required_upper_C:.0f} degC**. This applies a {selection_margin:.1f} K margin above the simulated peak; it is not a code-prescribed margin. Verify the selected assembly's continuous rating and calibration certificate.",
            f"- Maximum change rate of the Patch-wise maximum signal: **{maximum_heating_rate:.3f} K/s**. The hottest face can move between samples, so this is not a local bead heating rate.",
            *( [f"- Median saved-field interval: **{median_interval:.6g} s**. Select and validate a junction/sheath time constant that resolves the required event timescale."] if median_interval is not None else [] ),
            "- Placement: use a fluid-space bead offset from the wall for gas temperature, or a documented attached-junction method for surface temperature. The current Patch maximum is a selection envelope, not a simulated thermocouple reading.",
            "- Construction: choose junction style, wire diameter, sheath material, insulation and radiation treatment for the actual fire environment; response speed and survivability trade against each other.",
            "- Qualification: CFD alone cannot certify a thermocouple type. Confirm accuracy class, installation, radiation/conduction error and data-acquisition range against the governing test method and manufacturer data.",
            "",
        ])
    )
    print(json.dumps({
        "monitor_name": monitor_name,
        "requested_monitor_name": args.monitor,
        "patch": args.patch,
        "samples": len(rows),
        "peak_temperature_K": maximum[1],
        "peak_time_s": maximum[0],
        "final_temperature_K": final[1],
        "final_time_s": final[0],
        "selection_minimum_upper_range_C": required_upper_C,
        "maximum_patch_max_change_rate_K_s": maximum_heating_rate,
        "median_sample_interval_s": median_interval,
        "png_path": str(png_path),
        "markdown_path": str(markdown_path),
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
