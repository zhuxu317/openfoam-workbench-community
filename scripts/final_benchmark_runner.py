#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from urllib.parse import quote

import httpx

from benchmark_validation import CASE_DEFINITIONS, PROJECT_ROOT, RUNS_ROOT, load_json, now
from benchmark_rank_scheduler import RankLease, update_run_manifest


SELECTIONS = {
    "mccaffrey_buoyant_plume": {"hrr_kw": 21.7},
    "pmma_solid_pyrolysis": {"external_flux_kw_m2": 50.0},
    "fm_global_rack_storage_suppression": {"rack_tiers": 3},
    "fm_datacenter_smoke_transport": {"flow_ach": 78},
}


def case_headers(case: Path) -> dict[str, str]:
    return {"X-PrepFoam-Case-Root": quote(str(case.resolve()), safe="")}


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n")
    temporary.replace(path)


def update_manifest(path: Path, mutate) -> None:
    payload = load_json(path)
    mutate(payload)
    write_json(path, payload)


def apply_seeds(run_id: str, backend_url: str) -> None:
    run_root = RUNS_ROOT / run_id
    rows = []
    with httpx.Client(trust_env=False, timeout=120) as client:
        for definition in CASE_DEFINITIONS:
            case_id = definition["case_id"]
            case_root = run_root / case_id
            variant_results = {}
            for variant in ("baseline", "medium"):
                case = case_root / variant
                request = {
                    "case_path": str(case.resolve()),
                    "benchmark_id": case_id,
                    "selections": SELECTIONS.get(case_id, {}),
                    "patch_overrides": {},
                    "apply": True,
                }
                response = client.post(
                    backend_url.rstrip("/") + "/case/benchmark-seed/import",
                    json=request,
                    headers=case_headers(case),
                )
                response.raise_for_status()
                result = response.json()
                log = case_root / "logs" / f"{variant}-seed-import.json"
                write_json(log, {"request": request, "response": result, "applied_at": now()})
                variant_results[variant] = {
                    "log": str(log.relative_to(PROJECT_ROOT)),
                    "seed_sha256": result["seed_sha256"],
                    "mapped": sum(item["status"] == "mapped" for item in result["mappings"]),
                    "blockers": result["blockers"],
                    "warnings": result["warnings"],
                }

            def mutate(manifest: dict) -> None:
                manifest["final_seed_import"] = variant_results
                manifest["physics_configuration"]["final_adapter"] = {
                    "status": "mapped_with_blockers" if variant_results["medium"]["blockers"] else "mapped",
                    "evidence": variant_results["medium"]["log"],
                    "blockers": variant_results["medium"]["blockers"],
                }

            update_manifest(case_root / "manifest.json", mutate)
            rows.append({"case_id": case_id, **variant_results["medium"]})
            print(
                f"[{case_id}] mapped={variant_results['medium']['mapped']} "
                f"blockers={len(variant_results['medium']['blockers'])}",
                flush=True,
            )
    write_json(run_root / "final-seed-import-summary.json", {
        "schema": "prepfoam-final-seed-import-summary-v1",
        "generated_at": now(),
        "cases": rows,
    })


def wait_job(client: httpx.Client, backend_url: str, job_id: str, headers: dict[str, str], timeout: float) -> dict:
    started = time.monotonic()
    last_status = None
    while True:
        if time.monotonic() - started > timeout:
            raise TimeoutError(f"job {job_id} exceeded {timeout:.0f} s")
        response = client.get(
            backend_url.rstrip("/") + f"/solver/status/{job_id}",
            headers=headers,
        )
        response.raise_for_status()
        status = response.json()
        if status.get("status") != last_status:
            print(f"[job {job_id}] {status.get('status')}", flush=True)
            last_status = status.get("status")
        if status.get("status") in {"done", "failed", "not_found"}:
            return status
        time.sleep(2)


def prepare_pmma(run_id: str, variant: str, backend_url: str, timeout: float) -> None:
    case_root = RUNS_ROOT / run_id / "pmma_solid_pyrolysis"
    case = case_root / variant
    manifest_path = case_root / "manifest.json"
    logs = case_root / "logs"
    workflow = load_json(case / ".viscfd_metadata.json").get("workflow") or {}
    assignments = (workflow.get("materials") or {}).get("assignments") or []
    fluxes = workflow.get("externalHeatFluxes") or []
    if not assignments or not fluxes:
        raise RuntimeError("PMMA seed assignments/external heat flux are missing")
    build_request = {
        "case_path": str(case.resolve()),
        "assignments": assignments,
        "overwrite_regions": False,
    }
    flux_request = {
        "case_path": str(case.resolve()),
        "boundaries": [
            {
                "target": item["target"],
                "region": item["region"],
                "flux_w_m2": item["flux_w_m2"],
                "provenance": item["provenance"],
            }
            for item in fluxes
        ],
    }
    patch_types = {
        "Floor": "wall",
        "Ceiling": "patch",
        "Atmosphere_Open": "patch",
        "Fuel_PMMA_IrradiatedSampleDisc": "wall",
    }
    solver_request = {
        "case_path": str(case.resolve()),
        "bootstrap_template": True,
        "n_procs": 1,
        "resume": False,
        "control_dict": {
            "application": "fireFoam",
            "start_from": "firstTime",
            "start_time": 0,
            "end_time": 0.01,
            "delta_t": 0.001,
            "write_control": "adjustableRunTime",
            "write_interval": 0.01,
            "write_format": "binary",
            "adjust_time_step": True,
            "max_co": 0.5,
            "max_di": 0.25,
            "max_delta_t": 0.001,
        },
        "physical_model": {
            "gravity": [0.0, 0.0, -9.81],
            "radiative_fraction": 0.0,
            "provenance": (
                "MaCFP NIST Gasification Apparatus q50 anaerobic replicate; "
                "external flux is applied on the solid boundary"
            ),
        },
        "patch_types": patch_types,
        "initial": {
            "uniform_defaults": [
                {"field": "T", "value": "298.15"},
                {"field": "U", "value": "(0 0 0)"},
                {"field": "CH4", "value": "0"},
                {"field": "O2", "value": "0"},
                {"field": "N2", "value": "1"},
            ],
            "regions": [],
        },
        "sources": [],
        "suppression": None,
        "bc_overrides": [],
    }
    write_json(logs / f"{variant}-pmma-build-request.json", build_request)
    write_json(logs / f"{variant}-pmma-flux-request.json", flux_request)
    write_json(logs / f"{variant}-pmma-prepare-request.json", solver_request)
    started_at = now()
    started = time.monotonic()
    headers = case_headers(case)
    final = None
    with RankLease(1, f"pmma-{variant}-prepare", case, wait_seconds=0) as lease:
        with httpx.Client(trust_env=False, timeout=1800) as client:
            response = client.post(
                backend_url.rstrip("/") + "/materials/build-regions",
                json=build_request,
                headers=headers,
            )
            response.raise_for_status()
            build_result = response.json()
            write_json(logs / f"{variant}-pmma-build-response.json", build_result)
            response = client.post(
                backend_url.rstrip("/") + "/materials/external-heat-flux/apply",
                json=flux_request,
                headers=headers,
            )
            response.raise_for_status()
            flux_result = response.json()
            write_json(logs / f"{variant}-pmma-flux-response.json", flux_result)
            response = client.post(
                backend_url.rstrip("/") + "/solver/prepare",
                json=solver_request,
                headers=headers,
            )
            response.raise_for_status()
            final = wait_job(
                client, backend_url, response.json()["job_id"], headers, timeout
            )
    record = {
        "label": f"pmma-{variant}-prepare",
        "kind": "final_benchmark_pmma_prepare",
        "case_path": str(case),
        "ranks": 1,
        "omp_num_threads": 1,
        "started_at": started_at,
        "ended_at": now(),
        "wall_seconds": round(time.monotonic() - started, 3),
        "exit_code": 0 if final and final.get("status") == "done" else 1,
        "job_status": final,
        "scheduler_lease_id": lease.lease_id,
        "logs": {
            "build": str((logs / f"{variant}-pmma-build-response.json").relative_to(PROJECT_ROOT)),
            "flux": str((logs / f"{variant}-pmma-flux-response.json").relative_to(PROJECT_ROOT)),
            "prepare": str((case / "log.prepareValidate.txt").relative_to(PROJECT_ROOT)),
        },
    }
    update_run_manifest(manifest_path, record)
    if record["exit_code"]:
        raise RuntimeError(f"PMMA prepare failed: {final}")

    def mutate(manifest: dict) -> None:
        manifest["gates"]["G2"] = {
            "status": "passed",
            "evidence": record["logs"]["build"],
        }
        manifest["gates"]["G3"] = {
            "status": "passed",
            "evidence": record["logs"]["prepare"],
        }
        manifest["highest_level"] = "G3"

    update_manifest(manifest_path, mutate)
    print(json.dumps(record, indent=2), flush=True)


def run_pmma_short(run_id: str, variant: str, backend_url: str, timeout: float) -> None:
    case_root = RUNS_ROOT / run_id / "pmma_solid_pyrolysis"
    case = case_root / variant
    manifest_path = case_root / "manifest.json"
    logs = case_root / "logs"
    request_path = logs / f"{variant}-pmma-prepare-request.json"
    request = load_json(request_path)
    if not request:
        raise FileNotFoundError(f"prepare PMMA before the short run: {request_path}")
    request["bootstrap_template"] = False
    request["n_procs"] = 4
    request["control_dict"]["end_time"] = 0.01
    request["control_dict"]["write_interval"] = 0.01
    run_request_path = logs / f"{variant}-pmma-short-run-request.json"
    write_json(run_request_path, request)
    headers = case_headers(case)
    started_at = now()
    started = time.monotonic()
    final = None
    with RankLease(4, f"pmma-{variant}-short", case, wait_seconds=0) as lease:
        with httpx.Client(trust_env=False, timeout=120) as client:
            response = client.post(
                backend_url.rstrip("/") + "/solver/run",
                json=request,
                headers=headers,
            )
            response.raise_for_status()
            final = wait_job(
                client, backend_url, response.json()["job_id"], headers, timeout
            )
    log_path = case / "log.solver.txt"
    log_text = log_path.read_text(errors="replace") if log_path.is_file() else ""
    record = {
        "label": f"pmma-{variant}-short",
        "kind": "final_benchmark_pmma_short_transient",
        "case_path": str(case),
        "ranks": 4,
        "omp_num_threads": 1,
        "started_at": started_at,
        "ended_at": now(),
        "wall_seconds": round(time.monotonic() - started, 3),
        "exit_code": 0 if final and final.get("status") == "done" else 1,
        "job_status": final,
        "target_time_s": 0.01,
        "completed_target": bool(final and final.get("status") == "done" and "End" in log_text),
        "scheduler_lease_id": lease.lease_id,
        "request": str(run_request_path.relative_to(PROJECT_ROOT)),
        "log": str(log_path.relative_to(PROJECT_ROOT)),
        "scientific_scope": (
            "short numerical-stability gate only; the experimental gasification duration "
            "is not claimed complete"
        ),
    }
    update_run_manifest(manifest_path, record)
    if record["exit_code"] or not record["completed_target"]:
        raise RuntimeError(f"PMMA short run failed: {final}")

    def mutate(manifest: dict) -> None:
        manifest["gates"]["G3"] = {
            "status": "passed_short_transient",
            "evidence": record["log"],
            "simulated_time_s": 0.01,
        }
        manifest["gates"]["G4"] = {
            "status": "not_attempted_resource_guard",
            "reason": (
                "The selected q50 validation replicate is hundreds of seconds; the "
                "medium gas/solid mesh required about 16 s per initial serial step, so a "
                "complete run is outside the bounded final-phase wall-time budget."
            ),
        }
        manifest["highest_level"] = "G3"

    update_manifest(manifest_path, mutate)
    print(json.dumps(record, indent=2), flush=True)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="Run final, immutable prepFOAM Benchmark gates")
    root.add_argument("--run-id", required=True)
    root.add_argument("--backend-url", default="http://127.0.0.1:8000")
    sub = root.add_subparsers(dest="action", required=True)
    sub.add_parser("apply-seeds")
    pmma = sub.add_parser("prepare-pmma")
    pmma.add_argument("--variant", choices=["baseline", "medium"], required=True)
    pmma.add_argument("--timeout", type=float, default=3600)
    pmma_short = sub.add_parser("run-pmma-short")
    pmma_short.add_argument("--variant", choices=["baseline", "medium"], required=True)
    pmma_short.add_argument("--timeout", type=float, default=3600)
    return root


def main() -> int:
    args = parser().parse_args()
    if args.action == "apply-seeds":
        apply_seeds(args.run_id, args.backend_url)
    elif args.action == "prepare-pmma":
        prepare_pmma(args.run_id, args.variant, args.backend_url, args.timeout)
    elif args.action == "run-pmma-short":
        run_pmma_short(args.run_id, args.variant, args.backend_url, args.timeout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
