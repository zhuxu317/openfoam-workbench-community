"""Pure parallel restart validation used by the solver Run pipeline."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Sequence


def _format_time(value: float) -> str:
    if isinstance(value, float) and value.is_integer():
        return f"{int(value)}"
    return f"{value}"


def parallel_resume_decomposition_error(
    processor_dirs: Sequence[Path], n_procs: int
) -> str | None:
    indices = sorted(
        int(match.group(1))
        for path in processor_dirs
        if (match := re.fullmatch(r"processor(\d+)", path.name))
    )
    if indices == list(range(n_procs)):
        return None
    return (
        "Parallel resume decomposition mismatch: requested "
        f"{n_procs} ranks but found processor indices {indices}. "
        "Resume with the original rank count, or reconstruct and create a "
        "fresh decomposition explicitly."
    )


def missing_decomposed_region_restart_fields(
    case: Path,
    processor_dirs: Sequence[Path],
    regions: Sequence[str],
    restart_time: float,
) -> list[str]:
    time_name = _format_time(restart_time)
    missing: list[str] = []
    for region in regions:
        source = case / time_name / region
        if not source.is_dir():
            missing.append(f"{time_name}/{region} (reconstructed region missing)")
            continue
        fields = sorted(path.name for path in source.iterdir() if path.is_file())
        if not fields:
            missing.append(f"{time_name}/{region} (no restart fields)")
            continue
        for processor in processor_dirs:
            target = processor / time_name / region
            for field_name in fields:
                if not (target / field_name).is_file():
                    missing.append(f"{processor.name}/{time_name}/{region}/{field_name}")
    return missing
