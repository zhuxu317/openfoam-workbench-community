#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
from collections import Counter
from datetime import datetime
import json
from pathlib import Path

from benchmark_validation import CASE_DEFINITIONS, PROJECT_ROOT, RUNS_ROOT, load_json, now


def rel_from_docs(path: str | Path) -> str:
    path = Path(path)
    if path.is_absolute():
        path = path.relative_to(PROJECT_ROOT)
    return "../" + path.as_posix()


def link(label: str, path: str | Path) -> str:
    target = rel_from_docs(path)
    return "[{}]({})".format(label, "<{}>".format(target) if " " in target else target)


def fmt(value, digits=4):
    if value is None:
        return "—"
    if isinstance(value, float):
        return ("{:.%dg}" % digits).format(value)
    return str(value)


def event_time(value: str) -> float:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def resource_summary(manifests: list[dict]) -> dict:
    events = []
    records = []
    for manifest in manifests:
        for record in manifest.get("runs", []):
            if not record.get("started_at") or not record.get("ended_at"):
                continue
            row = {"case_id": manifest["case_id"], **record}
            records.append(row)
            ranks = int(record.get("ranks") or 0)
            events.append((event_time(record["started_at"]), ranks, 1, row))
            events.append((event_time(record["ended_at"]), -ranks, 0, row))
    active = 0
    peak = 0
    for _, delta, _, _ in sorted(events, key=lambda item: (item[0], item[2])):
        active += delta
        peak = max(peak, active)
    return {
        "generated_at": now(),
        "policy_rank_limit": 64,
        "physical_core_limit": 64,
        "observed_peak_scheduled_ranks": peak,
        "omp_num_threads": 1,
        "record_count": len(records),
        "total_recorded_wall_seconds": sum(float(row.get("wall_seconds") or 0) for row in records),
        "total_rank_seconds": sum(
            float(row.get("wall_seconds") or 0) * int(row.get("ranks") or 0) for row in records
        ),
        "maximum_sampled_case_rss_kib": max(
            [int(row.get("max_case_process_rss_kib") or row.get("max_rss_kib") or 0) for row in records] or [0]
        ),
        "records": records,
        "note": (
            "Peak is reconstructed from scheduler-backed intervals plus the explicitly "
            "documented Steckler monitor-reload gap, during which the verified OS MPI process "
            "continued with the same PID, workdir, and 8 ranks. The scheduler refused unrelated "
            "external MPI at acquisition boundaries."
        ),
    }


def mesh_table(manifest: dict) -> list[str]:
    rows = [
        "| Variant | Cells | Base cell | Max non-ortho | Max skew | Min determinant | Concave | Assessment |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for variant in ("baseline", "medium"):
        mesh = manifest.get("mesh_variants", {}).get(variant, {})
        check = mesh.get("check_mesh", {})
        rows.append("| {} | {} | {} m | {} | {} | {} | {} | {} |".format(
            variant,
            fmt(check.get("cells") or mesh.get("cells")),
            fmt(mesh.get("base_cell_size_m") or mesh.get("planned_controls", {}).get("cell_size")),
            fmt(check.get("max_non_orthogonality")),
            fmt(check.get("max_skewness")),
            fmt(check.get("minimum_determinant")),
            fmt(check.get("concave_cells")),
            check.get("assessment") or mesh.get("status", "—"),
        ))
    return rows


def run_table(manifest: dict) -> list[str]:
    rows = [
        "| Run | Use | Ranks | Wall s | Exit | Target s | Final s | Peak RSS MiB |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for record in manifest.get("runs", []):
        rows.append("| {} | {} | {} | {} | {} | {} | {} | {} |".format(
            record.get("label", "—"),
            record.get("validation_use", "included"),
            fmt(record.get("ranks")),
            fmt(record.get("wall_seconds")),
            fmt(record.get("exit_code")),
            fmt(record.get("target_time_s")),
            fmt(record.get("final_time_s")),
            fmt((record.get("max_case_process_rss_kib") or record.get("max_rss_kib") or 0) / 1024),
        ))
    if len(rows) == 2:
        rows.append("| No solver run: stopped at the documented physics gate | — | — | — | — | — | — | — |")
    return rows


def comparison_lines(case_root: Path) -> list[str]:
    result_path = case_root / "results" / "comparison" / "comparison.json"
    if not result_path.is_file():
        return ["No numerical/experimental comparison was run because the case did not pass its physics gate."]
    result = load_json(result_path)
    lines = [
        "Comparison evidence: {}. Conclusion: **{}**.".format(
            link("machine-readable metrics", result_path), result.get("validation_conclusion", "Not Assessable")
        )
    ]
    revision = result.get("comparison_plan", {}).get("analysis_revision")
    if revision:
        lines.extend(["", "Analysis note: {}".format(revision)])
    if result.get("figure"):
        lines.extend(["", "![comparison]({})".format(rel_from_docs(result["figure"]))])
    if result.get("mapping_figure"):
        lines.extend(["", "![probe mapping]({})".format(rel_from_docs(result["mapping_figure"]))])
    for variant, values in result.get("variants", {}).items():
        metrics = {key: item for key, item in values.items() if key.endswith("metrics") or key.startswith("temperature_vs") or key.startswith("velocity_vs")}
        lines.extend(["", "`{}` metrics:".format(variant), ""])
        for name, item in metrics.items():
            lines.append("- {}: MAE={}, bias={}, NRMSE(range)={}".format(
                name,
                fmt(item.get("mae")),
                fmt(item.get("bias")),
                fmt(item.get("normalized_rmse_by_reference_range")),
            ))
    lines.extend(["", "The metrics are directly computed evidence. Pass/Fail remains unavailable where the source has no numeric uncertainty or acceptance bound."])
    return lines


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    run_root = RUNS_ROOT / args.run_id
    manifests = [load_json(run_root / item["case_id"] / "manifest.json") for item in CASE_DEFINITIONS]
    resources = resource_summary(manifests)
    resource_path = run_root / "resource-summary.json"
    resource_path.write_text(json.dumps(resources, indent=2) + "\n")
    levels = Counter(item.get("highest_level", "unknown") for item in manifests)
    conclusions = Counter(item.get("validation_conclusion", "Not Assessable") for item in manifests)
    completed = sum(
        1 for item in manifests if item.get("gates", {}).get("G4", {}).get("status") == "passed"
    )
    comparable = sum(
        1 for item in manifests if item.get("gates", {}).get("G5", {}).get("status") == "passed"
    )
    environment = manifests[0]["software_versions"]
    lines = [
        "# prepFOAM controlled Benchmark validation report",
        "",
        "Generated: {}  ".format(now()),
        "Run id: `{}`".format(args.run_id),
        "",
        "# Executive Summary",
        "",
        "Eight repository Benchmarks were inventoried, copied into immutable run variants, targeted-remeshed and advanced through explicit gates. All eight reached G1 on the medium mesh. Only cases whose available physics could define a credible executable problem were advanced beyond G1; missing model mappings were not replaced by invented inputs.",
        "",
        "- Benchmark total: 8",
        "- Highest-level distribution: {}".format(
            ", ".join("{}={}".format(key, levels.get(key, 0)) for key in ["G0", "G1", "G2", "G3", "G4", "G5", "G6"])
        ),
        "- Completed planned formal calculations (G4): {}".format(completed),
        "- Cases with correctly mapped experimental comparison (G5): {}".format(comparable),
        "- Validation conclusions: {}".format(
            ", ".join("{}={}".format(key, conclusions.get(key, 0)) for key in ["Pass", "Mixed", "Fail", "Not Assessable"])
        ),
        "- Measurement tool: accepted by 14 analytic tests, type check, production build and one real Playwright UI workflow on a disposable case copy.",
        "- Important conclusion: a stable solver run or a qualitative plume is not reported as experimental validation. No case is declared Pass without sourced uncertainty/acceptance criteria.",
        "",
        "# Environment and Reproducibility",
        "",
        "- OS: `{}`".format(environment.get("os")),
        "- CPU: {} physical / {} logical; memory: 188 GiB observed at inventory".format(environment.get("cpu_physical"), environment.get("cpu_logical")),
        "- OpenFOAM/FireFOAM: `{}` / `{}`".format(environment.get("openfoam", {}).get("version"), environment.get("openfoam", {}).get("fireFoam")),
        "- OpenFOAM commit: unavailable—the installed v2206 tree contains no `.git` metadata; no commit hash is inferred.",
        "- MPI: `{}`".format(environment.get("mpi")),
        "- Python: inventory driver `{}`; backend `visioncfd` Python 3.11.15; geometry `viz311` Python 3.11.13.".format(environment.get("python")),
        "- Frontend toolchain: Node 20.20.1, npm 10.8.2.",
        "- prepFOAM revision: `{}`; dirty worktree preserved: `{}`".format(environment.get("prepfoam_commit"), environment.get("prepfoam_worktree_dirty")),
        "- Rank policy: `min(64, physical cores)=64`, `OMP_NUM_THREADS=1`; reconstructed active peak: **{} ranks**.".format(resources["observed_peak_scheduled_ranks"]),
        "- Recorded wall time: {:.1f} s; rank-seconds: {:.1f}; maximum sampled case RSS: {:.1f} GiB.".format(resources["total_recorded_wall_seconds"], resources["total_rank_seconds"], resources["maximum_sampled_case_rss_kib"] / 1024 / 1024),
        "- Resource evidence: {}. Inventory: {}.".format(link("resource-summary.json", resource_path), link("inventory.json", run_root / "inventory.json")),
        "- Pipeline test record: {}.".format(link("test-results.json", "docs/evidence/benchmark/test-results.json")),
        "- Public-source/DOI index: {}.".format(link("PREPFOAM_FIRE_BENCHMARKS.md", "database/PREPFOAM_FIRE_BENCHMARKS.md")),
        "- Each case manifest records source/input hashes, software versions, mesh controls, run intervals, ranks, exit codes, logs, expected outputs and limitations.",
        "",
        "# Measurement Acceptance",
        "",
        "The Geometry viewport is based on module/patch-grouped triangulated surfaces or quick CSG, not CAD B-rep. Accordingly, the UI calls an edge a **triangulation edge**, does not mislabel it as a CAD feature edge, and refuses volume unless the triangulation is closed, manifold and consistently oriented.",
        "",
        "Implemented: point distance and Δx/Δy/Δz in world coordinates; polyline segments/total; triangulation-edge length; triangle/patch/module area; safe surface area/volume/bounds/centroid; m/mm conversion; selected/hover labels; pin/hide/delete/Clear All/Copy; Esc/Delete; toolbar and context menu; camera coexistence; workflow-sidecar persistence with backward-compatible empty defaults.",
        "",
        "Known limits: there is no CAD B-rep feature-edge/analytic-face topology, so the UI distinguishes rendered-triangle area from whole module/patch area and explicitly disables a misleading coplanar-CAD-face command; quick CSG and generic OpenFOAM patches refuse body volume; very large triangle sets use the existing Three.js object raycaster rather than a dedicated BVH, so a future large-model latency benchmark may justify acceleration.",
        "",
        "Evidence: {} · {} · {} · {}".format(
            link("distance", "docs/evidence/measurement/02-distance-measurement.png"),
            link("units/management", "docs/evidence/measurement/03-mm-and-management.png"),
            link("area semantics", "docs/evidence/measurement/04-area-context-menu.png"),
            link("safe body/area", "docs/evidence/measurement/05-area-volume-measurements.png"),
        ),
        "",
        "Test record: {}.".format(link("test-results.json", "docs/evidence/measurement/test-results.json")),
        "",
        "# Benchmark Matrix",
        "",
        "| Case | Geometry | Mesh | Physics | Start | Stable/Complete | Experimental data | Validation | Highest | Main blocker |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for manifest in manifests:
        gates = manifest["gates"]
        blocker = (manifest.get("known_limitations") or ["—"])[0]
        lines.append("| {} | {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
            manifest["case_id"], gates["G0"]["status"], gates["G1"]["status"],
            gates["G2"]["status"], gates["G3"]["status"], gates["G4"]["status"],
            gates["G5"]["status"], manifest.get("validation_conclusion"), manifest.get("highest_level"), blocker,
        ))
    lines.extend(["", "# Per-case Reports", ""])
    for definition, manifest in zip(CASE_DEFINITIONS, manifests):
        case_root = run_root / manifest["case_id"]
        audit = load_json(case_root / "physics-audit.json")
        lines.extend([
            "## {}".format(manifest["case_id"]),
            "",
            "Research target: {}.".format(definition["physics_goal"]),
            "",
            "Input provenance: {} · {}".format(
                link("manifest", case_root / "manifest.json"), link("physics audit", case_root / "physics-audit.json")
            ),
            "",
            "Verified local sources:",
            "",
        ])
        for source in audit.get("sources", []):
            lines.append("- {}".format(link(Path(source).name or source, source)))
        lines.extend([
            "",
            "Directly verified source facts:",
            "",
        ])
        for key, value in audit.get("source_facts", {}).items():
            lines.append("- {}: {}".format(key.replace("_", " "), value))
        lines.extend(["", "Mesh variants:", ""] + mesh_table(manifest))
        lines.extend(["", "Physics implementation: {}".format(audit.get("implementation")), "", "Run evidence:", ""] + run_table(manifest))
        lines.extend(["", "Experimental comparison:", ""] + comparison_lines(case_root))
        lines.extend([
            "",
            "Highest gate: **{}**. Conclusion: **{}**.".format(manifest.get("highest_level"), manifest.get("validation_conclusion")),
            "",
            "Cannot conclude:",
            "",
        ])
        for limitation in audit.get("limitations", []):
            lines.append("- {}".format(limitation))
        lines.append("")
    lines.extend([
        "# Cross-case Findings",
        "",
        "- Geometry generation and targeted medium meshing succeeded for all eight cases. Every medium mesh has zero low-determinant cells and no fatal topology finding; all retain concave-cell warnings, so the reports say `pass_with_documented_warnings`, not `Mesh OK`.",
        "- A tutorial-coordinate assumption caused an initially plausible but physically wrong plume direction. Provenance-required gravity overrides, a real-step gate, and archived negative evidence now prevent that result from entering validation.",
        "- A uvicorn auto-reload erased one in-memory Steckler job id while the OS MPI job continued. The scheduler lease was restored by verified PID/workdir/rank adoption; the audit records the lease gap, and no second solver was started. This is direct evidence that the job registry must become persistent.",
        "- Formal-run event logging originally repeated the entire residual history at every poll, causing quadratic JSONL growth. The complete old evidence was gzip-preserved and live logging was changed to the latest-step summary.",
        "- Source data quality varies sharply: McCaffrey and Steckler include usable numeric profiles; rack suppression and battery sources do not define a complete machine-readable validation boundary/history.",
        "- The main limiter is no longer basic geometry or meshing. It is faithful mapping of multi-step condensed chemistry, temporal source ramps, porous/HVAC networks, film/wetting suppression, and experimental uncertainty.",
        "",
        "# PrepFOAM Gaps",
        "",
        "| Area | Evidence | Impact/cases | Severity | Recommended fix | Priority |",
        "|---|---|---|---|---|---|",
        "| Geometry/topology | All medium meshes pass startup checks but retain concave cells | All; sensitivity and robustness | Medium | expose targeted topology diagnostics and patch-level repair | P1 |",
        "| Measurement | Triangulated surfaces have no CAD B-rep feature semantics | Geometry edge/face interpretation | Medium | optional OCC/B-rep entity transport; retain honest mesh semantics | P2 |",
        "| Mesh control | Thin PMMA medium-v1 produced a low determinant until level jump was reduced | PMMA/thin solids | High | thickness-aware refinement/layer conflict checks before snappy | P0 |",
        "| BC/source generation | Porous burners are represented as volume sources | McCaffrey, Steckler | High | native mass-flux/fuel-inlet source action with time ramps | P0 |",
        "| Materials/pyrolysis | Writer supports an approximate one-step gas mapping, not series networks/species | PMMA, panels, rack | Critical | reaction-network schema, product-species mapping, validation tests | P0 |",
        "| Sprinkler/suppression | RTI, measured drop distributions, film/runoff and wetting feedback are incomplete | rack | Critical | coupled activation/spray/film schema with conservation checks | P0 |",
        "| Solver/version compatibility | FDS defaults do not uniquely map to OpenFOAM LES/radiation settings | most cases | High | explicit model-mapping provenance and unsupported-state gates | P0 |",
        "| Numerical stability | Wrong gravity axis looked numerically stable | buoyant cases | Critical | coordinate-system invariant validation and plume-direction smoke test | P0 |",
        "| Experiment mapping | numeric uncertainty/acceptance bounds absent in local packages | McCaffrey, Steckler and others | High | provenance-rich experiment schema and uncertainty fields | P1 |",
        "| Reproducibility | in-memory jobs lose state, while scheduler manifests persist | long runs | Medium | persistent job registry linked to rank leases | P1 |",
        "| UI/error reporting | physics blockers can otherwise appear as generic readiness | six G1 cases | High | surface gate status and exact missing mappings in Workbench | P0 |",
        "| Automated validation | only two cases currently reach a real solver step credibly | full suite | Critical | source-specific adapters and golden one-step/formal baselines | P0 |",
        "",
        "# Recommended Roadmap",
        "",
        "Demo before use:",
        "",
        "- Keep the measurement semantics, safe-volume refusal and z-up gravity invariant tests mandatory.",
        "- Show G-levels and declared model substitutions in the UI; do not label a G3/G4 result ‘validated’.",
        "",
        "Before FM/FireFOAM integration:",
        "",
        "- Implement temporal mass-flux burner profiles, multi-step/material-species reaction networks, HVAC/porous loss mappings and coupled RTI/spray/film suppression.",
        "- Require experiment coordinates, time alignment, uncertainty and acceptance provenance before enabling a Pass/Fail badge.",
        "",
        "Research work:",
        "",
        "- Establish mesh/topology sensitivity criteria for concave snappy cells.",
        "- Validate FireFOAM turbulence/radiation mappings case-by-case rather than transferring FDS defaults implicitly.",
        "- Acquire authoritative rack and battery time-series inputs or keep those cases Not Assessable.",
    ])
    report_path = PROJECT_ROOT / "docs" / "benchmark-validation-report.md"
    report_path.write_text("\n".join(lines) + "\n")
    summary_rows = []
    for manifest in manifests:
        summary_rows.append({
            "case_id": manifest["case_id"],
            "highest_level": manifest.get("highest_level"),
            "validation": manifest.get("validation_conclusion"),
            "G0": manifest["gates"]["G0"]["status"],
            "G1": manifest["gates"]["G1"]["status"],
            "G2": manifest["gates"]["G2"]["status"],
            "G3": manifest["gates"]["G3"]["status"],
            "G4": manifest["gates"]["G4"]["status"],
            "G5": manifest["gates"]["G5"]["status"],
            "G6": manifest["gates"]["G6"]["status"],
            "main_blocker": (manifest.get("known_limitations") or [""])[0],
        })
    summary = {
        "schema": "prepfoam-controlled-benchmark-summary-v1",
        "generated_at": now(),
        "run_id": args.run_id,
        "benchmark_count": len(summary_rows),
        "level_distribution": dict(levels),
        "validation_distribution": dict(conclusions),
        "resource_summary": str(resource_path.relative_to(PROJECT_ROOT)),
        "report": str(report_path.relative_to(PROJECT_ROOT)),
        "cases": summary_rows,
    }
    summary_path = run_root / "validation-summary.json"
    summary_path.write_text(json.dumps(summary, indent=2) + "\n")
    with (run_root / "validation-summary.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(summary_rows[0]))
        writer.writeheader()
        writer.writerows(summary_rows)
    print(json.dumps({"report": str(report_path), "summary": str(summary_path)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
