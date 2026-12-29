#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n")
    temporary.replace(path)


def promote(
    parent_path: Path,
    variant: str,
    audit_path: Path,
    comparison_path: Path,
    variant_manifest_path: Path | None = None,
) -> dict:
    parent = json.loads(parent_path.read_text())
    audit = json.loads(audit_path.read_text())
    comparison = json.loads(comparison_path.read_text())
    case_id = str(parent.get("case_id") or "")
    run_id = parent_path.parent.parent.name
    if not case_id or Path(audit["case_path"]).name != variant:
        raise ValueError("parent case/variant does not match runtime audit")
    if parent_path.parent.name != case_id:
        raise ValueError("parent manifest path does not match its case ID")
    if parent.get("run_id") not in {None, run_id}:
        raise ValueError("parent manifest run ID does not match its run directory")
    if not audit.get("g4_runtime_gate"):
        raise ValueError("runtime audit does not prove G4")
    if comparison.get("case_id") != case_id:
        raise ValueError("comparison case ID does not match parent manifest")
    if comparison.get("highest_comparison_gate") != "G5":
        raise ValueError("comparison does not prove a G5 mapping")
    if comparison.get("validation") != "Not Assessable":
        raise ValueError("completion workflow expects evidence-limited Not Assessable validation")
    variant_manifest = None
    if variant_manifest_path is not None:
        variant_manifest = (
            json.loads(variant_manifest_path.read_text())
            if variant_manifest_path.is_file()
            else {
                "schema": "prepfoam-benchmark-run-v1",
                "run_id": parent.get("run_id"),
                "case_id": case_id,
                "variant": variant,
            }
        )
        if variant_manifest.get("case_id") != case_id:
            raise ValueError("variant manifest case ID does not match parent")
        if variant_manifest.get("run_id") not in {None, run_id}:
            raise ValueError("variant manifest run ID does not match its run directory")
        if variant_manifest.get("variant") not in {None, variant}:
            raise ValueError("variant manifest variant does not match its directory")
    relative_audit = str(audit_path)
    relative_comparison = str(comparison_path)
    parent["run_id"] = run_id
    parent["highest_level"] = "G5"
    parent["validation_conclusion"] = "Not Assessable"
    gates = parent.setdefault("gates", {})
    gates["G4"] = {
        "status": "passed_bounded_target",
        "target_time_s": audit["target_time_s"],
        "latest_solver_time_s": audit["solver"]["latest_time_s"],
        "latest_persisted_time_s": audit["latest_decomposed_time_s"],
        "evidence": relative_audit,
    }
    gates["G5"] = {
        "status": "passed_quantitative_mapping",
        "evidence": relative_comparison,
        "validation_conclusion": "Not Assessable",
    }
    gates["G6"] = {
        "status": "not_assessable",
        "reason": "No scientifically sourced acceptance criterion establishes Pass, Mixed or Fail.",
    }
    variants = parent.setdefault("mesh_variants", {})
    details = variants.setdefault(variant, {})
    details.update({
        "status": "completed_bounded_target",
        "target_time_s": audit["target_time_s"],
        "latest_solver_time_s": audit["solver"]["latest_time_s"],
        "latest_persisted_time_s": audit["latest_decomposed_time_s"],
        "runtime_audit": relative_audit,
        "comparison": relative_comparison,
    })
    parent["completion_evidence"] = {
        "promoted_at": datetime.now(timezone.utc).isoformat(),
        "variant": variant,
        "runtime_audit": relative_audit,
        "comparison": relative_comparison,
        "claim_boundary": "G5 is a quantitative mapping, not agreement; G6 remains Not Assessable.",
    }
    write_json(parent_path, parent)

    if variant_manifest_path is not None and variant_manifest is not None:
        variant_manifest["variant"] = variant
        variant_manifest["run_id"] = run_id
        variant_manifest["validation_conclusion"] = "Not Assessable"
        variant_manifest["gate"] = {
            "highest_level": "G5",
            "stable_time_s": audit["solver"]["latest_time_s"],
            "persisted_time_s": audit["latest_decomposed_time_s"],
            "runtime_evidence": relative_audit,
            "comparison_evidence": relative_comparison,
            "next": "A sourced acceptance criterion and higher-fidelity model closure are required for G6.",
        }
        write_json(variant_manifest_path, variant_manifest)
    return parent


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--parent", type=Path, required=True)
    parser.add_argument("--variant", required=True)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--comparison", type=Path, required=True)
    parser.add_argument("--variant-manifest", type=Path)
    args = parser.parse_args()
    payload = promote(
        args.parent.resolve(),
        args.variant,
        args.audit.resolve(),
        args.comparison.resolve(),
        args.variant_manifest.resolve() if args.variant_manifest else None,
    )
    print(json.dumps({
        "case_id": payload["case_id"],
        "variant": args.variant,
        "highest_level": payload["highest_level"],
        "validation_conclusion": payload["validation_conclusion"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
