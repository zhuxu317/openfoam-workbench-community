#!/usr/bin/env python3
from __future__ import annotations

import argparse
import array
import hashlib
import json
import math
import os
import re
import shutil
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


INTERNAL_FIELD = re.compile(
    rb"internalField\s+nonuniform\s+List<scalar>\s+(\d+)\s*\(",
    re.MULTILINE,
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass
class ScalarField:
    path: Path
    payload: bytes
    values: list[float]
    value_start: int
    value_end: int
    encoding: str

    def rendered(self, values: list[float]) -> bytes:
        if len(values) != len(self.values):
            raise ValueError("replacement scalar count changed")
        if self.encoding == "binary64-little-endian":
            packed = array.array("d", values)
            if sys.byteorder != "little":
                packed.byteswap()
            body = packed.tobytes()
        else:
            body = ("\n" + "\n".join(f"{value:.17g}" for value in values) + "\n").encode()
        return self.payload[: self.value_start] + body + self.payload[self.value_end :]


def parse_scalar_field(path: Path) -> ScalarField:
    payload = path.read_bytes()
    match = INTERNAL_FIELD.search(payload)
    if not match:
        raise ValueError(f"{path} has no nonuniform scalar internalField")
    count = int(match.group(1))
    header = payload[: match.start()]
    binary = re.search(rb"\bformat\s+binary\s*;", header) is not None
    cursor = match.end()
    if binary:
        arch = re.search(rb'\barch\s+"([^"]+)"\s*;', header)
        if arch is None or b"LSB" not in arch.group(1) or b"scalar=64" not in arch.group(1):
            raise ValueError(f"{path} uses an unsupported binary scalar architecture")
        candidates = [cursor]
        if payload[cursor : cursor + 2] == b"\r\n":
            candidates.append(cursor + 2)
        elif payload[cursor : cursor + 1] == b"\n":
            candidates.append(cursor + 1)
        selected = next(
            (
                start
                for start in candidates
                if re.match(rb"\s*\)\s*;", payload[start + count * 8 :])
            ),
            None,
        )
        if selected is None:
            raise ValueError(f"{path} binary scalar payload is truncated")
        cursor = selected
        end = cursor + count * 8
        packed = array.array("d")
        packed.frombytes(payload[cursor:end])
        if sys.byteorder != "little":
            packed.byteswap()
        values = packed.tolist()
        encoding = "binary64-little-endian"
    else:
        close = re.search(rb"\)\s*;", payload[cursor:], re.MULTILINE)
        if close is None:
            raise ValueError(f"{path} has an unterminated ASCII scalar list")
        end = cursor + close.start()
        tokens = re.findall(rb"[^\s()]+", payload[cursor:end])
        if len(tokens) != count:
            raise ValueError(
                f"{path} declares {count} scalars but contains {len(tokens)}"
            )
        try:
            values = [float(token) for token in tokens]
        except ValueError as error:
            raise ValueError(f"{path} contains a non-numeric scalar") from error
        encoding = "ascii"
    if len(values) != count or not all(math.isfinite(value) for value in values):
        raise ValueError(f"{path} contains an invalid scalar list")
    return ScalarField(path, payload, values, cursor, end, encoding)


def regularized_columns(
    columns: list[list[float]], floor: float
) -> tuple[list[list[float]], dict]:
    if not columns or any(len(column) != len(columns[0]) for column in columns):
        raise ValueError("mass-fraction fields must have one shared nonzero cell count")
    if not 0 < floor <= 1e-6:
        raise ValueError("mass-fraction floor must be in (0, 1e-6]")
    output = [[] for _ in columns]
    changed_cells = 0
    values_below_floor = 0
    max_absolute_delta = 0.0
    sum_before_min = math.inf
    sum_before_max = -math.inf
    sum_after_min = math.inf
    sum_after_max = -math.inf
    for values in zip(*columns):
        if not all(math.isfinite(value) and value >= -1e-12 for value in values):
            raise ValueError("mass fractions must be finite and non-negative")
        total_before = sum(values)
        if total_before <= 0:
            raise ValueError("mass-fraction column has a non-positive sum")
        normalized_input = [value / total_before for value in values]
        floored = [max(value, floor) for value in normalized_input]
        values_below_floor += sum(value < floor for value in values)
        host = max(range(len(floored)), key=floored.__getitem__)
        floored[host] += 1.0 - sum(floored)
        if floored[host] < floor:
            raise ValueError("mass-fraction floor leaves no component available for normalization")
        normalized = floored
        deltas = [abs(after - before) for before, after in zip(values, normalized)]
        changed_cells += int(any(delta > 0 for delta in deltas))
        max_absolute_delta = max(max_absolute_delta, *deltas)
        total_after = sum(normalized)
        sum_before_min = min(sum_before_min, total_before)
        sum_before_max = max(sum_before_max, total_before)
        sum_after_min = min(sum_after_min, total_after)
        sum_after_max = max(sum_after_max, total_after)
        for target, value in zip(output, normalized):
            target.append(value)
    return output, {
        "cell_count": len(columns[0]),
        "changed_cells": changed_cells,
        "values_below_floor": values_below_floor,
        "max_absolute_delta": max_absolute_delta,
        "sum_before": {"minimum": sum_before_min, "maximum": sum_before_max},
        "sum_after": {"minimum": sum_after_min, "maximum": sum_after_max},
    }


def atomic_write(path: Path, payload: bytes) -> None:
    temporary = path.with_name(f".{path.name}.regularize-{os.getpid()}")
    try:
        temporary.write_bytes(payload)
        shutil.copymode(path, temporary)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def regularize_restart(
    case: Path,
    time_name: str,
    region: str,
    species: list[str],
    floor: float,
    backup_dir: Path,
    manifest_path: Path,
) -> dict:
    case = case.resolve()
    field_dir = case / time_name / region
    if not (case / "system" / "controlDict").is_file() or not field_dir.is_dir():
        raise ValueError(f"invalid OpenFOAM restart location: {field_dir}")
    if not species or len(species) != len(set(species)):
        raise ValueError("species names must be unique and nonempty")
    fields = [parse_scalar_field(field_dir / name) for name in species]
    regularized, statistics = regularized_columns(
        [field.values for field in fields], floor
    )
    backup_dir = backup_dir.resolve()
    backup_dir.mkdir(parents=True, exist_ok=False)
    before = {}
    for field in fields:
        target = backup_dir / field.path.name
        shutil.copy2(field.path, target)
        before[field.path.name] = {
            "path": str(field.path),
            "sha256": sha256_file(field.path),
            "encoding": field.encoding,
        }
    after = {}
    try:
        for field, values in zip(fields, regularized):
            atomic_write(field.path, field.rendered(values))
        reparsed = [parse_scalar_field(field.path) for field in fields]
        _, verification = regularized_columns(
            [field.values for field in reparsed], floor
        )
        if verification["values_below_floor"]:
            raise RuntimeError("written restart fields do not preserve the requested floor")
        if max(
            abs(verification["sum_after"][key] - 1.0)
            for key in ("minimum", "maximum")
        ) > 5e-15:
            raise RuntimeError("written restart fields are not normalized")
        for field in reparsed:
            after[field.path.name] = {
                "path": str(field.path),
                "sha256": sha256_file(field.path),
                "encoding": field.encoding,
            }
    except Exception:
        for field in fields:
            shutil.copy2(backup_dir / field.path.name, field.path)
        raise
    manifest = {
        "schema": "prepfoam-restart-mass-fraction-regularization-v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "case": str(case),
        "time": time_name,
        "region": region,
        "species": species,
        "floor": floor,
        "classification": "numerical restart regularization; not calibration",
        "reason": (
            "OpenFOAM v2206 reacting solid mixture construction divides by the "
            "cumulative mass fraction and can raise SIGFPE when leading species "
            "are exactly zero at a restart checkpoint."
        ),
        "backup_dir": str(backup_dir),
        "statistics": statistics,
        "files_before": before,
        "files_after": after,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2, allow_nan=False) + "\n")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--time", required=True)
    parser.add_argument("--region", required=True)
    parser.add_argument("--species", nargs="+", required=True)
    parser.add_argument("--floor", type=float, default=1e-12)
    parser.add_argument("--backup-dir", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args()
    payload = regularize_restart(
        args.case,
        args.time,
        args.region,
        args.species,
        args.floor,
        args.backup_dir,
        args.manifest,
    )
    print(json.dumps(payload, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
