"""Render supported FM v2306 draft monitors without promoting other intents."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass


_WORD = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
_OPERATIONS = {
    "TotalChemicalHRR": "volIntegrate",
    "FieldExtrema": "fieldMinMax",
    "Residuals": "solverInfo",
    "ProbePoints": "probes",
}


@dataclass(frozen=True)
class MonitorBlocker:
    name: str
    field: str
    reason: str


@dataclass(frozen=True)
class MonitorRender:
    text: str
    generated: tuple[str, ...]
    blockers: tuple[MonitorBlocker, ...]


def _value(parameters: dict, key: str):
    entry = parameters.get(key)
    if not isinstance(entry, dict):
        return None
    return entry.get("value")


def _word(value: object, field: str) -> str:
    if not isinstance(value, str) or not _WORD.fullmatch(value):
        raise ValueError(f"{field}: expected OpenFOAM word")
    return value


def _fields(parameters: dict, name: str) -> str:
    values = _value(parameters, "fields")
    if not isinstance(values, list) or not values:
        raise ValueError(f"{name}.fields: nonempty list required")
    return " ".join(_word(value, f"{name}.fields") for value in values)


def _write_control(parameters: dict, name: str) -> str:
    if name == "Residuals":
        if _value(parameters, "write_every_timestep") is not True:
            raise ValueError(f"{name}.write_every_timestep: true required")
        return "writeControl timeStep;\n        writeInterval 1;"
    seconds = _value(parameters, "write_interval_s")
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or seconds <= 0:
        raise ValueError(f"{name}.write_interval_s: positive finite seconds required")
    return f"writeControl runTime;\n        writeInterval {seconds:g};"


def render_fm_v2306_monitors(configuration: dict) -> MonitorRender:
    """Return a standalone functions dictionary and explicit unsupported intents."""
    blocks: list[str] = []
    generated: list[str] = []
    blockers: list[MonitorBlocker] = []
    names: set[str] = set()
    for item in configuration.get("monitors", []):
        name = item.get("name") if isinstance(item, dict) else None
        if not isinstance(name, str) or not _WORD.fullmatch(name):
            blockers.append(MonitorBlocker(str(name), "name", "invalid OpenFOAM word"))
            continue
        if name in names:
            blockers.append(MonitorBlocker(name, "name", "duplicate monitor"))
            continue
        names.add(name)
        if name not in _OPERATIONS:
            blockers.append(MonitorBlocker(name, "operation", "native renderer not implemented"))
            continue
        params = item.get("parameters", {})
        try:
            if _value(params, "operation") != _OPERATIONS[name]:
                raise ValueError(f"{name}.operation: unexpected operation")
            control = _write_control(params, name)
            fields = _fields(params, name)
            if name == "TotalChemicalHRR":
                body = f"type volFieldValue;\n        libs (fieldFunctionObjects);\n        writeFields false;\n        regionType all;\n        operation volIntegrate;\n        fields ({fields});"
            elif name == "FieldExtrema":
                body = f"type fieldMinMax;\n        libs (fieldFunctionObjects);\n        mode magnitude;\n        fields ({fields});"
            elif name == "Residuals":
                body = f"type solverInfo;\n        libs (utilityFunctionObjects);\n        fields ({fields});"
            else:
                positions = _value(params, "positions_m")
                if not isinstance(positions, list) or not positions:
                    raise ValueError(f"{name}.positions_m: nonempty list required")
                points = []
                for point in positions:
                    if not isinstance(point, list) or len(point) != 3 or any(
                        isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
                        for v in point
                    ):
                        raise ValueError(f"{name}.positions_m: finite 3D points required")
                    points.append("(" + " ".join(f"{v:g}" for v in point) + ")")
                body = (
                    "type probes;\n        libs (sampling);\n"
                    f"        fields ({fields});\n        probeLocations ({' '.join(points)});\n"
                    "        includeOutOfBounds false;"
                )
            blocks.append(f"    {name}\n    {{\n        {body}\n        {control}\n    }}")
            generated.append(name)
        except ValueError as exc:
            field, _, reason = str(exc).partition(": ")
            blockers.append(MonitorBlocker(name, field, reason))
    return MonitorRender("functions\n{\n" + "\n\n".join(blocks) + "\n}\n", tuple(generated), tuple(blockers))
