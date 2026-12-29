#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

from firefoam_stability import (
    apply_bounded_enthalpy_transport,
    apply_gas_temperature_bounds,
    apply_pimple_outer_correctors,
)


def tree_hash(path: Path) -> str:
    digest = hashlib.sha256()
    for item in sorted(candidate for candidate in path.rglob("*") if candidate.is_file()):
        digest.update(item.relative_to(path).as_posix().encode())
        with item.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    return digest.hexdigest()


def create_continuation(
    source: Path,
    output: Path,
    restart_time: str,
    variant: str,
    minimum_temperature: float,
    maximum_temperature: float,
    bounded_enthalpy: bool = False,
    pimple_outer_correctors: int | None = None,
    reason: str = "immutable restart continuation with explicitly recorded numerical controls",
) -> dict:
    source = source.resolve()
    output = output.resolve()
    restart = source / restart_time
    if output.exists():
        raise FileExistsError(f"refusing to overwrite existing continuation: {output}")
    if not restart.is_dir():
        raise FileNotFoundError(f"restart time is missing: {restart}")
    required_regions = sorted(
        path.parent.parent.name
        for path in (source / "constant").glob("*/polyMesh/points")
    )
    missing_regions = [
        region for region in required_regions
        if not (restart / region).is_dir()
    ]
    if missing_regions:
        raise FileNotFoundError(
            f"restart time {restart_time} is missing reconstructed region fields: "
            + ", ".join(missing_regions)
        )

    def ignore(directory: str, names: list[str]) -> set[str]:
        if Path(directory).resolve() != source:
            return set()
        return {
            name for name in names
            if name.startswith("processor")
            or name.startswith("log.")
            or name in {"VTK", "postProcessing", "preview", "dynamicCode", "logs"}
            or (
                re.fullmatch(r"\d+(?:\.\d+)?", name)
                and name not in {"0", restart_time}
            )
        }

    shutil.copytree(source, output, ignore=ignore, symlinks=True)
    bounds = apply_gas_temperature_bounds(
        output,
        minimum=minimum_temperature,
        maximum=maximum_temperature,
    )
    enthalpy = apply_bounded_enthalpy_transport(output) if bounded_enthalpy else None
    pimple = (
        apply_pimple_outer_correctors(output, pimple_outer_correctors)
        if pimple_outer_correctors is not None
        else None
    )
    manifest_path = output / "run-manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.is_file() else {}
    parent_variant = manifest.get("variant")
    manifest.pop("request", None)
    manifest.update({
        "variant": variant,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "parent_variant": parent_variant,
        "continuation": {
            "source_case": str(source),
            "restart_time_s": float(restart_time),
            "restart_state_sha256": tree_hash(output / restart_time),
            "reconstructed_regions": required_regions,
            "copied_result_times": [0.0, float(restart_time)],
            "excluded": ["processor*", "logs", "VTK", "postProcessing", "other time directories"],
            "reason": reason,
        },
    })
    manifest.setdefault("physics", {})["gas_thermo_bounds"] = bounds
    if enthalpy:
        manifest["physics"]["bounded_enthalpy_transport"] = enthalpy
    if pimple:
        manifest["physics"]["pimple_coupling"] = pimple
    manifest["gate"] = {
        "highest_level": "G3",
        "next": "bounded continuation stability gate",
        "reason": reason,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    return {
        "case": str(output),
        "variant": variant,
        "restart_time_s": float(restart_time),
        "restart_state_sha256": manifest["continuation"]["restart_state_sha256"],
        "gas_thermo_bounds": bounds,
        "bounded_enthalpy_transport": enthalpy,
        "pimple_coupling": pimple,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--restart-time", required=True)
    parser.add_argument("--variant", required=True)
    parser.add_argument("--minimum-temperature", type=float, default=200.0)
    parser.add_argument("--maximum-temperature", type=float, default=4000.0)
    parser.add_argument("--bounded-enthalpy", action="store_true")
    parser.add_argument("--pimple-outer-correctors", type=int)
    parser.add_argument("--reason", default="immutable restart continuation with explicitly recorded numerical controls")
    args = parser.parse_args()
    result = create_continuation(
        args.source,
        args.output,
        args.restart_time,
        args.variant,
        args.minimum_temperature,
        args.maximum_temperature,
        args.bounded_enthalpy,
        args.pimple_outer_correctors,
        args.reason,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
