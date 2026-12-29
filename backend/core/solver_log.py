"""Pure parsing and display sampling for OpenFOAM solver progress logs."""
from __future__ import annotations

import re

_TIME = re.compile(r"^Time\s*=\s*([\d.eE+-]+)\s*$")
_DELTAT = re.compile(r"^deltaT\s*=\s*([\d.eE+-]+)\s*$")
_COURANT = re.compile(r"Courant Number mean:\s*([\d.eE+-]+)\s*max:\s*([\d.eE+-]+)")
_SOLVING = re.compile(
    r"Solving for (\w+),\s*Initial residual\s*=\s*([\d.eE+-]+),"
    r"\s*Final residual\s*=\s*([\d.eE+-]+),\s*No Iterations\s*(\d+)"
)
_MINMAX = re.compile(r"min/max\((\w+)\)\s*=\s*([\d.eE+-]+),\s*([\d.eE+-]+)")
_EXECTIME = re.compile(r"ExecutionTime\s*=\s*([\d.eE+-]+)\s*s\s+ClockTime\s*=\s*([\d.eE+-]+)\s*s")


def parse_residuals(log_text: str) -> list[dict]:
    steps: list[dict] = []
    cur: dict | None = None
    for raw in log_text.splitlines():
        stripped = raw.strip()
        if m := _TIME.match(stripped):
            if cur is not None:
                steps.append(cur)
            cur = {"time": float(m.group(1)), "residuals": {}}
            continue
        if cur is None:
            continue
        if m := _DELTAT.match(stripped):
            cur["deltaT"] = float(m.group(1))
            continue
        if m := _COURANT.search(stripped):
            cur["Co_mean"] = float(m.group(1))
            cur["Co_max"] = float(m.group(2))
            continue
        if m := _SOLVING.search(stripped):
            eq = m.group(1)
            if eq not in cur["residuals"]:
                cur["residuals"][eq] = {
                    "initial": float(m.group(2)),
                    "final": float(m.group(3)),
                    "iters": int(m.group(4)),
                }
            continue
        if m := _MINMAX.search(stripped):
            cur[f"min_{m.group(1)}"] = float(m.group(2))
            cur[f"max_{m.group(1)}"] = float(m.group(3))
            continue
        if m := _EXECTIME.search(stripped):
            cur["exec_time"] = float(m.group(1))
            cur["clock_time"] = float(m.group(2))
    if cur is not None:
        steps.append(cur)
    return steps


def downsample_residuals(steps: list[dict], max_points: int) -> list[dict]:
    limit = min(5000, max(3, int(max_points)))
    if len(steps) <= limit:
        return steps
    interior_slots = limit - 2
    stride = max(1, (len(steps) - 2 + interior_slots - 1) // interior_slots)
    sampled = [steps[0], *steps[1:-1:stride], steps[-1]]
    return sampled[:limit - 1] + [steps[-1]] if len(sampled) > limit else sampled
