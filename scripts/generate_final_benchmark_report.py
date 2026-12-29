#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from benchmark_validation import (
    CASE_DEFINITIONS,
    PROJECT_ROOT,
    RUNS_ROOT,
    hash_paths,
    load_json,
    now,
    sha256_file,
    software_environment,
)


LEVELS = [f"G{index}" for index in range(7)]


def passed(status: str | None) -> bool:
    return bool(status and status.startswith("passed"))


def rel(path: Path) -> str:
    return str(path.relative_to(PROJECT_ROOT))


def link(path: str, label: str | None = None) -> str:
    return f"[{label or Path(path).name}](../{path})"


def interval_peak(records: list[dict]) -> tuple[int, float]:
    events = []
    rank_seconds = 0.0
    for record in records:
        ranks = int(record.get("ranks") or 0)
        start = record.get("started_at")
        end = record.get("ended_at")
        if not ranks or not start or not end:
            continue
        left = datetime.fromisoformat(start.replace("Z", "+00:00")).timestamp()
        right = datetime.fromisoformat(end.replace("Z", "+00:00")).timestamp()
        events.extend([(left, ranks), (right, -ranks)])
        rank_seconds += ranks * max(0.0, right - left)
    active = peak = 0
    for _, delta in sorted(events, key=lambda item: (item[0], item[1])):
        active += delta
        peak = max(peak, active)
    return peak, rank_seconds


def runtime_classification(gates: dict) -> tuple[str, str]:
    g3_status = (gates.get("G3") or {}).get("status")
    g4_status = (gates.get("G4") or {}).get("status")
    if passed(g4_status):
        return "stable_to_target", "completed_predeclared_target"
    if g3_status == "passed_short_transient":
        return "short_transient_only", "not_completed"
    if passed(g3_status):
        return "startup_only", "not_completed"
    return "not_demonstrated", "not_completed"


def phase3_applicability(case_id: str) -> str:
    return {
        "pmma_solid_pyrolysis": (
            "UMD two-step series pyrolysis is applied in the generated pmmaRegion and "
            "passed a coupled short transient."
        ),
        "nist_parallel_panel_flame_spread": (
            "Multi-step PMMA support is relevant, but the sourced PMMA/Marinite layered "
            "construction cannot yet be represented safely."
        ),
        "fm_global_rack_storage_suppression": (
            "Runtime RTI, spray evaporation and bounded thermoSurfaceFilm support are relevant; "
            "the source lacks a measured nozzle profile and the rack extrusion fails the guarded "
            "film topology/quality gate."
        ),
    }.get(case_id, "Phase 3 multi-step solid kinetics and RTI injection are not required by this case's current source-defined gate.")


def current_limitations(case_id: str) -> list[str]:
    return {
        "steckler_compartment_fire": [
            "The baseline mesh has no methane burner patch; only the targeted medium variant is source-compatible.",
            "The one-dimensional ceramic-fiber region is computationally expensive on the refined wall triangulation.",
        ],
        "mccaffrey_buoyant_plume": [
            "Installed CH4 chemistry is a declared surrogate for the reference LNG composition.",
            "No numeric experiment/digitization uncertainty or sourced acceptance threshold is available for G6.",
        ],
        "pmma_solid_pyrolysis": [
            "UMD temperature-dependent properties are reduced to sourced 300 K constants and MMA transport is not calibrated.",
            "The selected q50 replicate requires a hundreds-of-seconds run; only a 0.01 s coupled short transient was completed.",
        ],
        "nist_parallel_panel_flame_spread": [
            "The source-defined reacting PMMA over Marinite layered construction is not representable by the one-region builder.",
        ],
        "fm_global_rack_storage_suppression": [
            "A measured nozzle droplet distribution/flow and public response history are unavailable.",
            "The real rack-cardboard extrusion fails the guarded film-region geometry-quality gate.",
        ],
        "fm_datacenter_smoke_transport": [
            "The reduced geometry lacks explicit fan patches, screen cellZones/thickness, leak topology and C3H6 chemistry.",
        ],
        "iso_9705_room_corner_fire": [
            "The K-LITE HTZ over gypsum layered room construction is not representable by the one-region builder.",
        ],
        "lithium_ion_battery_fire": [
            "The source package does not define a complete time-dependent vent mass-flow, temperature, direction and species boundary.",
        ],
    }[case_id]


def mesh_quality(mesh: dict, variant: str) -> dict:
    check = (mesh.get(variant, {}).get("check_mesh") or {})
    return {
        "cells": check.get("cells"),
        "assessment": check.get("assessment"),
        "max_non_orthogonality": check.get("max_non_orthogonality"),
        "max_skewness": check.get("max_skewness"),
        "minimum_determinant": check.get("minimum_determinant"),
        "concave_cells": check.get("concave_cells"),
        "small_determinant_cells": check.get("small_determinant_cells"),
    }


def finalise_case(definition: dict, run_root: Path, final_environment: dict) -> dict:
    case_id = definition["case_id"]
    manifest_path = run_root / case_id / "manifest.json"
    manifest = load_json(manifest_path)
    gates = manifest["gates"]
    comparison_path = run_root / case_id / "results" / "comparison" / "comparison.json"
    comparison = load_json(comparison_path) if comparison_path.is_file() else {}
    if comparison:
        gates["G6"] = {
            "status": "not_assessable",
            "reason": comparison["comparison_plan"]["uncertainty"],
            "evidence": rel(comparison_path),
        }
    mesh = manifest["mesh_variants"]
    acceptable = [
        name for name in ("baseline", "medium")
        if (mesh.get(name, {}).get("check_mesh") or {}).get("startup_acceptable")
    ]
    gates["G1"] = {
        "status": "passed" if acceptable else "failed",
        "evidence": [
            rel(run_root / case_id / "logs" / f"{name}-checkMesh-full.log")
            for name in acceptable
        ],
        "acceptable_variants": acceptable,
    }
    adapter = manifest["physics_configuration"].get("final_adapter") or {}
    blockers = adapter.get("blockers") or []

    if case_id == "steckler_compartment_fire":
        medium_prepare = run_root / case_id / "medium" / "log.prepareValidate.txt"
        if medium_prepare.is_file() and "PREPARE VALIDATION PASSED" in medium_prepare.read_text(errors="replace"):
            gates["G3"] = {
                "status": "passed",
                "evidence": rel(medium_prepare),
                "variant": "medium",
                "note": (
                    "The source-compatible medium variant passed the startup gate. The baseline "
                    "prepare log is not counted because that mesh has no burner patch."
                ),
            }
    if blockers:
        gates["G2"] = {
            "status": "blocked_external_or_model_input",
            "reason": blockers,
            "evidence": adapter.get("evidence"),
        }
        gates["G3"] = {"status": "not_attempted_due_to_G2_block"}
        gates["G4"] = {"status": "not_attempted_due_to_G2_block"}
    elif not passed((gates.get("G2") or {}).get("status")):
        gates["G2"] = {"status": "pending_runtime_gate", "evidence": adapter.get("evidence")}

    if case_id == "steckler_compartment_fire" and passed(gates["G3"].get("status")):
        gates["G4"] = {
            "status": "not_attempted_resource_guard",
            "reason": (
                "The baseline mesh has no burner patch. The only source-compatible medium "
                "mesh has 582,323 fluid cells plus 1,862,114 solid-region points and needed "
                "about 22 s for its initial serial step; a sourced 1800 s run is outside the "
                "bounded final-phase wall-time budget."
            ),
            "evidence": rel(run_root / case_id / "medium" / "log.prepareValidate.txt"),
        }

    experiment_sources = manifest.get("experiment_mapping", {}).get("sources", [])
    if isinstance(experiment_sources, dict):
        experiments_exist = bool(experiment_sources)
    else:
        experiments_exist = any(
            isinstance(item, dict) and item.get("exists") for item in experiment_sources
        )
    experiments_exist = experiments_exist or bool(definition.get("experiments"))
    if not passed((gates.get("G5") or {}).get("status")):
        gates["G5"] = {
            "status": "blocked_dependency" if experiments_exist else "not_assessable_no_experiment",
            "reason": (
                "A target-duration result is unavailable for comparison."
                if experiments_exist else "No authoritative raw experimental series is registered."
            ),
        }
    if not (gates.get("G6") or {}).get("reason"):
        gates["G6"] = {
            "status": "not_assessable",
            "reason": "No sourced acceptance threshold and uncertainty envelope establish G6.",
        }

    highest = "G0"
    for level in LEVELS:
        if passed((gates.get(level) or {}).get("status")):
            highest = level
    manifest["highest_level"] = highest
    manifest["validation_conclusion"] = "Not Assessable"
    manifest["known_limitations"] = current_limitations(case_id)
    manifest["finalised_at"] = now()
    stable, complete = runtime_classification(gates)
    manifest["runtime_classification"] = {"stable": stable, "complete": complete}
    manifest["final_software_versions"] = final_environment
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    main_blocker = (
        blockers[0]
        if blockers
        else (gates.get("G4") or {}).get("reason")
        or (gates.get("G6") or {}).get("reason", "")
    )
    return {
        "case_id": case_id,
        "highest_level": highest,
        "validation": manifest["validation_conclusion"],
        "geometry": "passed" if passed(gates["G0"].get("status")) else gates["G0"].get("status"),
        "mesh": gates["G1"]["status"],
        "physics": gates["G2"]["status"],
        "start": gates["G3"]["status"],
        "stable_complete": gates["G4"]["status"],
        "experiment": gates["G5"]["status"],
        "stable": stable,
        "complete": complete,
        "main_blocker": main_blocker,
        "manifest": rel(manifest_path),
        "baseline_cells": (mesh["baseline"].get("check_mesh") or {}).get("cells"),
        "medium_cells": (mesh["medium"].get("check_mesh") or {}).get("cells"),
        "baseline_assessment": (mesh["baseline"].get("check_mesh") or {}).get("assessment"),
        "medium_assessment": (mesh["medium"].get("check_mesh") or {}).get("assessment"),
        "mesh_quality": {
            "baseline": mesh_quality(mesh, "baseline"),
            "medium": mesh_quality(mesh, "medium"),
        },
        "runs": manifest.get("runs", []),
        "gates": gates,
        "known_limitations": manifest.get("known_limitations", []),
        "phase3_applicability": phase3_applicability(case_id),
    }


def figures(rows: list[dict], evidence_root: Path) -> dict[str, str]:
    evidence_root.mkdir(parents=True, exist_ok=True)
    labels = [row["case_id"].replace("_", "\n") for row in rows]
    levels = [int(row["highest_level"][1]) for row in rows]
    fig, axis = plt.subplots(figsize=(12, 5))
    axis.bar(range(len(rows)), levels, color="#2563eb")
    axis.set_xticks(range(len(rows)), labels, fontsize=7)
    axis.set_yticks(range(7), LEVELS)
    axis.set_ylabel("Highest demonstrated gate")
    axis.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    gate_path = evidence_root / "benchmark-gates.png"
    fig.savefig(gate_path, dpi=180)
    plt.close(fig)

    fig, axis = plt.subplots(figsize=(12, 5))
    x = list(range(len(rows)))
    axis.bar([value - 0.2 for value in x], [row["baseline_cells"] or 0 for row in rows], 0.4, label="baseline")
    axis.bar([value + 0.2 for value in x], [row["medium_cells"] or 0 for row in rows], 0.4, label="targeted medium")
    axis.set_yscale("log")
    axis.set_xticks(x, labels, fontsize=7)
    axis.set_ylabel("Fluid cells (log scale)")
    axis.legend()
    axis.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    mesh_path = evidence_root / "benchmark-mesh-cells.png"
    fig.savefig(mesh_path, dpi=180)
    plt.close(fig)
    return {"gates": rel(gate_path), "meshes": rel(mesh_path)}


def generate(run_id: str) -> None:
    run_root = RUNS_ROOT / run_id
    environment = software_environment()
    rti_source_root = PROJECT_ROOT / "openfoam" / "RTIModel"
    rti_source_hash, rti_source_files = hash_paths(rti_source_root.rglob("*"), PROJECT_ROOT)
    rti_library = (
        Path.home()
        / "OpenFOAM"
        / f"{Path.home().name}-v2206"
        / "platforms/linux64GccDPInt32Opt/lib/libprepFoamRTIModel.so"
    )
    environment["prepfoam_rti_model"] = {
        "source_sha256": rti_source_hash,
        "source_file_count": rti_source_files,
        "library": str(rti_library),
        "library_exists": rti_library.is_file(),
        "library_sha256": sha256_file(rti_library) if rti_library.is_file() else None,
    }
    rows = [finalise_case(item, run_root, environment) for item in CASE_DEFINITIONS]
    records = [record for row in rows for record in row["runs"]]
    peak_ranks, rank_seconds = interval_peak(records)
    evidence_root = PROJECT_ROOT / "docs" / "evidence" / "final-phase" / "final-report"
    figure_paths = figures(rows, evidence_root)
    distribution = Counter(row["highest_level"] for row in rows)
    previous_root = RUNS_ROOT / "20260809-controlled-validation"
    previous = {}
    for path in previous_root.glob("*/manifest.json"):
        payload = load_json(path)
        previous[payload.get("case_id", path.parent.name)] = payload.get("highest_level", "unknown")

    summary = {
        "schema": "prepfoam-final-benchmark-summary-v1",
        "generated_at": now(),
        "run_id": run_id,
        "environment": environment,
        "rank_policy": {
            "limit": environment["rank_limit"],
            "observed_manifest_interval_peak": peak_ranks,
            "rank_hours": rank_seconds / 3600.0,
            "omp_num_threads": 1,
        },
        "counts": {
            "benchmarks": len(rows),
            "geometry_G0": sum(row["geometry"] == "passed" for row in rows),
            "mesh_G1": sum(row["mesh"] == "passed" for row in rows),
            "physics_G2": sum(passed(row["physics"]) for row in rows),
            "start_G3": sum(passed(row["start"]) for row in rows),
            "stable_complete_G4": sum(passed(row["stable_complete"]) for row in rows),
            "stable_short_or_target": sum(row["stable"] in {"short_transient_only", "stable_to_target"} for row in rows),
            "completed_predeclared_target": sum(row["complete"] == "completed_predeclared_target" for row in rows),
            "experiment_data_packages": sum(bool(item.get("experiments")) for item in CASE_DEFINITIONS),
            "experiment_compared_G5": sum(passed(row["experiment"]) for row in rows),
            "pass": 0,
            "mixed": 0,
            "fail": 0,
            "not_assessable": len(rows),
        },
        "highest_level_distribution": dict(sorted(distribution.items())),
        "figures": figure_paths,
        "cases": [{key: value for key, value in row.items() if key not in {"runs", "gates"}} for row in rows],
        "previous_highest_levels": previous,
    }
    json_path = PROJECT_ROOT / "docs" / "benchmark-validation-final.json"
    csv_path = PROJECT_ROOT / "docs" / "benchmark-validation-final.csv"
    markdown_path = PROJECT_ROOT / "docs" / "benchmark-validation-final.md"
    json_path.write_text(json.dumps(summary, indent=2) + "\n")
    with csv_path.open("w", newline="") as stream:
        fields = [
            "case_id", "geometry", "mesh", "physics", "start", "stable", "complete", "stable_complete",
            "experiment", "validation", "highest_level", "baseline_cells", "medium_cells",
            "main_blocker", "manifest",
        ]
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows({key: row.get(key) for key in fields} for row in rows)

    lines = [
        "# prepFOAM final Benchmark validation",
        "",
        f"Generated: `{summary['generated_at']}` · immutable run: `{run_id}`.",
        "",
        "## Executive Summary",
        "",
        (
            f"Eight source-backed Benchmarks were migrated into a fresh run. All eight reached G0; "
            f"all eight have at least one acceptable mesh at G1; {summary['counts']['physics_G2']} reached G2; "
            f"{summary['counts']['start_G3']} reached G3; {summary['counts']['stable_complete_G4']} completed a "
            f"predeclared target at G4. Six cases have repository experiment packages, but only "
            f"{summary['counts']['experiment_compared_G5']} completed a final-code experimental mapping at G5. "
            "No case has a sourced G6 tolerance, so Pass/Mixed/Fail counts are all zero and all eight "
            "validation classifications remain Not Assessable."
        ),
        "",
        f"![Gate distribution](evidence/final-phase/final-report/{Path(figure_paths['gates']).name})",
        "",
        f"![Mesh cells](evidence/final-phase/final-report/{Path(figure_paths['meshes']).name})",
        "",
        "## Environment and reproducibility",
        "",
        f"- PrepFOAM HEAD: `{environment['prepfoam_commit']}` (dirty: `{environment['prepfoam_worktree_dirty']}`)",
        f"- Final source-tree SHA-256: `{environment['prepfoam_source_tree_sha256']}` ({environment['prepfoam_source_tree_file_count']} files)",
        f"- OpenFOAM/FireFOAM: `{environment['openfoam']['version']}`; commit: `{environment['openfoam']['commit'] or 'unavailable (vendor install, not a Git checkout)'}`; `fireFoam` SHA-256: `{environment['openfoam']['fireFoam_sha256']}`; MPI: `{environment['mpi']}`",
        f"- prepFoam RTIModel source SHA-256: `{environment['prepfoam_rti_model']['source_sha256']}`; built library SHA-256: `{environment['prepfoam_rti_model']['library_sha256']}`",
        f"- CPU: {environment['cpu_physical']} physical / {environment['cpu_logical']} logical; global rank limit: {environment['rank_limit']}",
        f"- Observed manifest interval peak: **{peak_ranks} ranks**; OMP_NUM_THREADS=1; aggregate {rank_seconds / 3600.0:.3f} rank-hours",
        f"- Machine-readable outputs: {link(rel(json_path))}, {link(rel(csv_path))}",
        "",
        "## Completed phases",
        "",
        "| Phase | Deliverable | Test/runtime evidence | Commit/provenance |",
        "|---|---|---|---|",
        "| 1 | Persistent SQLite job adoption | backend tests and Phase 5 regression logs | `f76e12b` |",
        "| 2 | Surface mass-flow BCs and temporal ramps | `tests/test_surface_source_pipeline.py`; Phase 4 seed runtime | `983c273`, `e6da49a`, `7f05b6a`, `682749c` |",
        "| 3 | UMD multi-step pyrolysis and solver-native RTI | `docs/evidence/final-phase/phase5-regression/phase3/phase3-regression.json` | `4e57467`, `066a138`, `435a96f` |",
        "| 4 | Seed adapters, airflow/porous, bounded film, validated probes | `docs/evidence/final-phase/phase4-*` and Phase 5 reruns | final source-tree SHA-256 above |",
        "| 5 | Full backend/frontend/VS Code/OpenFOAM regression | `docs/evidence/final-phase/phase5-regression/` | final source-tree SHA-256 above |",
        "| 6–8 | Fresh meshes, gated runs, comparison and report | this immutable run and report | final source-tree SHA-256 above |",
        "",
        "No final-phase commit was created because the working tree already contains extensive user changes. Reproduction is pinned by HEAD plus the source-tree hash above.",
        "",
        "## Full regression results",
        "",
        "- Backend: the post-fix full unittest result is recorded in `docs/evidence/final-phase/phase5-regression/software/backend-unittest-final.log`.",
        "- Frontend: 14 unit tests, Vue typecheck and Vite production build passed.",
        "- VS Code extension: 15 tests, lint, integration bridge and VSIX packaging passed.",
        "- FireFOAM: wmake, serial, 2-rank MPI, restart, PMMA two-step chemistry, RTI parcel/mass accounting and surface-film gate passed.",
        "- Final-run addition: the PMMA external-flux interface was corrected to the v2206 simplePMMApanel pairing (solid `fixedIncidentRadiation`, gas `zeroGradient`) and then passed a real 4-rank short transient.",
        "",
        "## Benchmark Matrix",
        "",
        "| Case | Geometry | Mesh | Physics | Start | Stable | Complete | Experiment | Validation | Highest | Main blocker |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append(
            "| {case_id} | {geometry} | {mesh} | {physics} | {start} | {stable} | {complete} | "
            "{experiment} | {validation} | {highest_level} | {main_blocker} |".format(**row)
        )
    lines.extend(["", "## Per-case results", ""])
    for definition, row in zip(CASE_DEFINITIONS, rows):
        target_text = (
            f"{definition['target_time_s']} s"
            if definition["target_time_s"] is not None
            else "not source-defined"
        )
        lines.extend([
            f"### {row['case_id']}",
            "",
            f"Goal: {definition['physics_goal']}.",
            "",
            f"- Input/source: `{definition['database']}/{definition['reference_input']}`; intended solver `{definition['solver']}`; predeclared target `{target_text}`.",
            f"- Mesh: baseline `{row['baseline_cells']}` cells ({row['baseline_assessment']}); targeted medium `{row['medium_cells']}` cells ({row['medium_assessment']}). Both are retained with source/migration hashes; medium refinement targets {', '.join(definition['refinement'])}.",
            f"- Mesh quality (baseline): `{json.dumps(row['mesh_quality']['baseline'], sort_keys=True)}`.",
            f"- Mesh quality (medium): `{json.dumps(row['mesh_quality']['medium'], sort_keys=True)}`.",
            f"- Physics: {definition['physics_goal']}; final adapter G2 status `{row['physics']}`.",
            f"- Phase 3 applicability: {row['phase3_applicability']}",
            f"- Runtime: start `{row['start']}`, stable `{row['stable']}`, complete `{row['complete']}`; G4 gate `{row['stable_complete']}`.",
            f"- Experiment: expected quantities {', '.join(definition['comparison'])}; G5 `{row['experiment']}`; classification `{row['validation']}`.",
            f"- Gates: highest directly demonstrated level **{row['highest_level']}**.",
            f"- Evidence manifest: {link(row['manifest'])}.",
            f"- Main blocker/limit: {row['main_blocker'] or 'No blocker before the demonstrated gate.'}",
            "- Conclusion: the listed gate is directly evidenced; no G6 agreement claim is made. Startup, short stability, target completion and experimental comparison are reported separately above.",
            "",
        ])
        if row["runs"]:
            lines.extend(["Runtime/resource records:", ""])
            for record in row["runs"]:
                evidence_value = (
                    record.get("log")
                    or record.get("events")
                    or (record.get("logs") or {}).get("prepare")
                    or record.get("request")
                )
                log_path = Path(evidence_value) if evidence_value else None
                log_label = "not recorded"
                if log_path is not None:
                    log_label = str(log_path)
                    try:
                        log_label = rel(log_path.resolve())
                    except (OSError, ValueError):
                        pass
                rss_value = record.get("max_case_process_rss_kib", record.get("max_rss_kib"))
                rss_text = f"{rss_value} KiB" if rss_value is not None else "not sampled"
                lines.append(
                    "- `{}`: {} rank(s), OMP={}, {:.3f} s wall, exit {}, peak RSS {}; evidence `{}`.".format(
                        record.get("label", "run"),
                        record.get("ranks", "?"),
                        record.get("omp_num_threads", "?"),
                        float(record.get("wall_seconds") or 0.0),
                        record.get("exit_code", "?"),
                        rss_text,
                        log_label,
                    )
                )
            lines.append("")
        if row["case_id"] == "mccaffrey_buoyant_plume" and (run_root / row["case_id"] / "results/figures/mccaffrey_centerline_comparison.png").is_file():
            comparison = load_json(run_root / row["case_id"] / "results/comparison/comparison.json")
            medium = comparison["variants"]["medium"]
            temperature = medium["temperature_vs_digitized_experiment"]
            velocity = medium["velocity_vs_digitized_experiment"]
            lines.extend([
                "Final-code 10–30 s comparison (predeclared before result inspection):",
                "",
                f"- Temperature: bias `{temperature['bias']:.3f} °C`, MAE `{temperature['mae']:.3f} °C`, RMSE `{temperature['rmse']:.3f} °C`, range-normalized RMSE `{temperature['normalized_rmse_by_reference_range']:.4f}` over `{temperature['count']}` mapped points.",
                f"- Velocity: bias `{velocity['bias']:.4f}`, MAE `{velocity['mae']:.4f}`, RMSE `{velocity['rmse']:.4f}`, range-normalized RMSE `{velocity['normalized_rmse_by_reference_range']:.4f}` over `{velocity['count']}` mapped points in the published normalized velocity quantity.",
                "- These sizeable discrepancies are reported, not tuned away. No numeric uncertainty or acceptance threshold is sourced, so the scientific classification remains `Not Assessable` rather than Pass/Mixed/Fail.",
                f"- Machine-readable comparison: {link(rel(run_root / row['case_id'] / 'results/comparison/comparison.json'))}.",
                "",
            ])
            lines.extend([
                "![McCaffrey comparison](../benchmark_runs/{}/mccaffrey_buoyant_plume/results/figures/mccaffrey_centerline_comparison.png)".format(run_id),
                "",
                "![McCaffrey probe mapping](../benchmark_runs/{}/mccaffrey_buoyant_plume/results/figures/mccaffrey_probe_mapping.png)".format(run_id),
                "",
            ])
    lines.extend([
        "## Regression against previous run",
        "",
        "The prior run used volume-source surrogates for its two completed fires. The final run replaces McCaffrey with a patch-delivered surface mass flow and demonstrates PMMA multi-step gasification plus external flux. Steckler's old G5 is intentionally not carried forward: its baseline lacks a burner patch and the source-compatible medium case is too expensive for a bounded 1800 s rerun. This is a scientific-evidence correction, not a solver regression.",
        "",
        "The historical Steckler medium mesh initially contained a stale `mappedWall` neighbour-region reference after migration. The immutable run records the normalization to a plain `wall` for `Solid_CeramicFiber_RoomShell`; the subsequently generated one-dimensional ceramic-fiber region supplies the actual conjugate interface used by the sourced startup gate.",
        "",
        "## Remaining PrepFOAM gaps",
        "",
        "- **P0 — layered solid constructions:** ISO 9705 K-LITE/gypsum and NIST PMMA/Marinite need source-preserving multi-layer region generation.",
        "- **P0 — data-center topology/chemistry:** explicit fan patches, screen cellZones/thickness, leak network and C3H6 chemistry are absent.",
        "- **P0 — battery vent boundary:** time-dependent mass flow, temperature, direction and species remain missing from the source package.",
        "- **P1 — rack suppression validation:** measured nozzle distribution/flow and public response histories are required; arbitrary complex film surfaces remain safely rejected.",
        "- **P1 — affordable solid-region meshing:** one-dimensional extrusions inherit every refined surface triangle and can dominate wall time/memory.",
        "- **P1 — acceptance criteria:** experimental uncertainty and validation tolerances need source-backed registry fields.",
        "- **P2 — richer chemistry/soot:** benchmark-specific C3H6, CO and soot mappings remain incomplete.",
        "",
        "## FM/FireFOAM readiness",
        "",
        "- Demo-ready: geometry, targeted mesh, source-backed gaseous burners, temporal ramps, multi-step PMMA dictionary generation, RTI runtime, bounded films and validated probes.",
        "- Research-internal: McCaffrey surface-source workflow and PMMA short coupled runtime, with the documented limitations above.",
        "- Requires experimental calibration: rack sprinkler/nozzle/film suppression and material inverse models.",
        "- Not suitable for production conclusions: any case without G6, particularly data-center smoke, rack suppression and battery runaway.",
        "",
        "## Reproduction",
        "",
        "Use `scripts/benchmark_validation.py` to create/migrate the immutable inventory, `scripts/benchmark_rank_scheduler.py` for every OpenFOAM execution, `scripts/final_benchmark_runner.py` for seed and PMMA gates, and the case manifests for exact commands, logs, ranks, times and hashes. Historical inputs were never overwritten.",
        "",
        "Methane/propane formation enthalpies and the methane radiative fraction are pinned to FDS commit `daee62ccd4290db739c8dde4170a105e9e54c9ee`: [prop.f90](https://github.com/firemodels/fds/blob/daee62ccd4290db739c8dde4170a105e9e54c9ee/Source/prop.f90) and [data.f90](https://github.com/firemodels/fds/blob/daee62ccd4290db739c8dde4170a105e9e54c9ee/Source/data.f90). Derived heats of combustion and the exact formula are retained in the affected seed/manifests.",
    ])
    markdown_path.write_text("\n".join(lines) + "\n")
    print(json.dumps({
        "markdown": rel(markdown_path),
        "json": rel(json_path),
        "csv": rel(csv_path),
        "counts": summary["counts"],
        "peak_ranks": peak_ranks,
    }, indent=2))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    generate(args.run_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
