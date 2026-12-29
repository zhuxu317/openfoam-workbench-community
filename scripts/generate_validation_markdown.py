#!/usr/bin/env python3
"""Generate a compact fire validation target report from the registry JSON."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
REGISTRY_PATH = PROJECT_ROOT / "backend/core/fire_validation_registry.json"
REPORT_PATH = PROJECT_ROOT / "data/cases/Validation/Fire/FM_GLOBAL_TARGETS.md"


def load_registry(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def report_relative(project_path: str | None, report_path: Path) -> str | None:
    if not project_path:
        return None
    absolute = PROJECT_ROOT / project_path
    try:
        return absolute.relative_to(report_path.parent).as_posix()
    except ValueError:
        return project_path


def format_value(value: Any, suffix: str = "") -> str:
    if value is None:
        return "not extracted"
    if isinstance(value, dict):
        parts = []
        for key, item in value.items():
            label = str(key).replace("_", " ")
            parts.append(f"{label}: {format_value(item)}")
        return "<br>".join(parts) if parts else "not extracted"
    if isinstance(value, list):
        if not value:
            return "not extracted"
        if all(not isinstance(item, (dict, list)) for item in value):
            return ", ".join(format_value(item, suffix=suffix) for item in value)
        return "; ".join(format_value(item, suffix=suffix) for item in value)
    if isinstance(value, float):
        text = f"{value:g}"
    else:
        text = str(value)
    text = f"{text}{suffix}" if suffix and text != "not extracted" else text
    return text.replace("|", "\\|")


def format_hrr(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(format_hrr(item) for item in value)
    if isinstance(value, (int, float)):
        return f"{value:g} kW"
    if value is None:
        return "not extracted"
    return str(value)


def case_matrix_lines(matrix: list[dict[str, Any]]) -> list[str]:
    if not matrix:
        return []
    headers = ["Fuel", "Burner/source", "HRR"]
    rows = []
    for item in matrix[:8]:
        fuel = item.get("fuel", "")
        diameter = item.get("diameter_cm")
        burner = f"{diameter:g} cm diameter" if isinstance(diameter, (int, float)) else ""
        if item.get("test_no"):
            burner = f"Test {item['test_no']}"
        rows.append([format_value(fuel), burner or "-", format_hrr(item.get("heat_release_rate_kW"))])

    lines = ["| " + " | ".join(headers) + " |", "| --- | --- | --- |"]
    lines.extend("| " + " | ".join(row) + " |" for row in rows)
    if len(matrix) > len(rows):
        lines.append("")
        lines.append(f"_Showing {len(rows)} of {len(matrix)} extracted test points._")
    return lines


def generate_markdown(registry: dict[str, Any], output: Path) -> str:
    cases = registry.get("cases", [])
    commercial_count = registry.get(
        "commercial_case_count",
        len([case for case in cases if case.get("category") == "Commercial"]),
    )
    basic_count = registry.get("basic_case_count", len(cases) - commercial_count)
    lines = [
        "# FM Global Fire Validation Targets",
        "",
        "Catalogue generated from the MaCFP open fire validation database plus prepFOAM commercial benchmark scenarios.",
        "",
        f"- Source repository: {registry.get('source', {}).get('repository', 'unknown')}",
        f"- Source commit: `{registry.get('source', {}).get('commit', 'unknown')}`",
        f"- Registry: `backend/core/fire_validation_registry.json`",
        f"- Cases: {registry.get('case_count', len(cases))}",
        f"- Basic MaCFP cases: {basic_count}",
        f"- Commercial benchmarks: {commercial_count}",
        "",
    ]

    for case in cases:
        setup = case.get("experimental_setup", {})
        assets = case.get("assets", {})
        image_path = report_relative(assets.get("schematic_image"), output)

        lines.extend([f"## {case.get('title', case.get('case_id', 'Untitled'))}", ""])
        if image_path:
            lines.extend([f'<img src="{image_path}" width="420">', ""])

        lines.extend(
            [
                f"**Case ID:** `{case.get('case_id', '')}`",
                "",
                f"**Description:** {case.get('description', '')}",
                "",
                "| Field | Value |",
                "| --- | --- |",
                f"| Category | {case.get('category', 'not extracted')} |",
                f"| Fuel | {format_value(setup.get('fuel'))} |",
                f"| Burner/source size | {format_value(setup.get('burner_size'))} |",
                f"| Heat release rate | {format_hrr(setup.get('heat_release_rate_kW'))} |",
                f"| Reference | {assets.get('reference', 'not extracted')} |",
                f"| MaCFP path | `{assets.get('source_path', '')}` |",
                "",
            ]
        )

        extra_keys = [
            key
            for key in setup
            if key
            not in {
                "fuel",
                "burner_size",
                "heat_release_rate_kW",
                "test_matrix",
            }
        ]
        if extra_keys:
            lines.extend(["**Additional parameters:**", "", "| Parameter | Value |", "| --- | --- |"])
            for key in extra_keys:
                lines.append(f"| {key} | {format_value(setup.get(key))} |")
            lines.append("")

        matrix = setup.get("test_matrix")
        if isinstance(matrix, list) and matrix:
            lines.extend(["**Extracted test matrix:**", ""])
            lines.extend(case_matrix_lines(matrix))
            lines.append("")

    warnings = registry.get("warnings") or []
    if warnings:
        lines.extend(["## Extraction Warnings", ""])
        lines.extend(f"- {warning}" for warning in warnings)
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=REGISTRY_PATH)
    parser.add_argument("--output", type=Path, default=REPORT_PATH)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    registry = load_registry(args.registry)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(generate_markdown(registry, args.output), encoding="utf-8")
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
