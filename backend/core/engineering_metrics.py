"""Case-owned arithmetic and observational window criteria. No native actions."""

from __future__ import annotations

import math
import operator
import re
from dataclasses import dataclass
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.case_documents import document_path
from core.solver_log import parse_residuals

OBJECT_ID = r"^[A-Za-z][A-Za-z0-9_-]{0,63}$"
OPS = {"+": operator.add, "-": operator.sub, "*": operator.mul, "/": operator.truediv}
# Explicit SI scales only. Surface pressure and kinematic pressure must never alias.
SI = {
    "1": (0, 0, 0, 0), "kg": (1, 0, 0, 0), "m": (0, 1, 0, 0),
    "s": (0, 0, 1, 0), "K": (0, 0, 0, 1), "Pa": (1, -1, -2, 0),
    "m/s": (0, 1, -1, 0), "m²/s²": (0, 2, -2, 0), "m³/s": (0, 3, -1, 0),
    "m²/s": (0, 2, -1, 0), "kg/s": (1, 0, -1, 0), "kg/m³": (1, -3, 0, 0),
    "N": (1, 1, -2, 0), "W": (1, 2, -3, 0), "J": (1, 2, -2, 0),
    "W/m²": (1, 0, -3, 0), "m²": (0, 2, 0, 0), "m³": (0, 3, 0, 0),
    "Hz": (0, 0, -1, 0), "Pa·s": (1, -1, -1, 0),
}
LABELS = {dims: name for name, dims in SI.items()}


def normalized(unit):
    return unit.replace("^2", "²").replace("^3", "³").replace("Pa s", "Pa·s")


def label(dims):
    if dims in LABELS:
        return LABELS[dims]
    return " ".join(f"{k}^{n}" for k, n in zip(("kg", "m", "s", "K"), dims) if n)


class Expression(BaseModel):
    model_config = ConfigDict(extra="forbid")
    left: str = Field(pattern=OBJECT_ID)
    op: Literal["+", "-", "*", "/"]
    right: str = Field(pattern=OBJECT_ID)


class Criterion(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)
    id: str = Field(pattern=OBJECT_ID)
    name: str = Field(min_length=1, max_length=160)
    quantity_id: str = Field(pattern=OBJECT_ID)
    window: int = Field(strict=True, ge=2, le=100000)
    threshold: float = Field(strict=True, gt=0)
    metric: Literal["range", "relative_range"] = "range"
    unit: str = Field(min_length=1, max_length=80)


class Residual(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(min_length=1, max_length=80)
    log: str = Field(min_length=1, max_length=255)
    field: str = Field(min_length=1, max_length=128)


def validate_definitions(plan):
    rows = {q.id: q for q in plan.quantities}
    dimensions, visiting = {}, set()

    def visit(key):
        if key in dimensions:
            return dimensions[key]
        if key not in rows:
            raise ValueError("Missing operand or criterion source: " + key)
        if key in visiting:
            raise ValueError("Circular engineering quantity definition")
        visiting.add(key)
        q = rows[key]
        if (q.expression or q.residual) and (q.table_id or q.series or q.location_id or q.native_object):
            raise ValueError("Choose one quantity source")
        if q.expression and q.residual:
            raise ValueError("Residual and arithmetic are separate quantity sources")
        if q.residual and q.unit != "1":
            raise ValueError("A residual is dimensionless (1)")
        dims = SI.get(normalized(q.unit))
        if expr := q.expression:
            left, right = visit(expr.left), visit(expr.right)
            if left is None or right is None:
                raise ValueError("Set supported SI units for both operands")
            if expr.op in "+-":
                if left != right:
                    raise ValueError("Addition and subtraction require the same SI units")
                dims = left
            else:
                dims = tuple(OPS["+" if expr.op == "*" else "-"](a, b) for a, b in zip(left, right))
                if any(abs(v) > 99 for v in dims):
                    raise ValueError("Unit exponents exceed supported bounds")
            if q.unit and normalized(q.unit) != label(dims):
                raise ValueError("Expression unit must be " + label(dims))
            q.unit = label(dims)
        visiting.remove(key)
        dimensions[key] = dims
        return dims

    for key in rows:
        visit(key)
    for rule in plan.criteria:
        dims = visit(rule.quantity_id)
        if dims is None:
            raise ValueError("Set an explicit SI unit for the criterion source")
        required = "%" if rule.metric == "relative_range" else label(dims)
        if normalized(rule.unit) != required:
            raise ValueError("Criterion threshold unit must be " + required)


@dataclass
class Trace:
    source: str
    axis: str
    points: list
    verified: bool


def observation_stamp(stat):
    # Reading a Linux table can itself advance atime. Keep replacement and write checks.
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def evaluate(case, plan, sources):
    from core.post_processing import read_observed_table

    if not plan.criteria and not any(q.table_id or q.expression or q.residual for q in plan.quantities):
        return {"quantities": {}, "criteria": {}}
    rows = {q.id: q for q in plan.quantities}
    by_source = {s["id"]: s for s in sources}
    tables = {t["id"]: (s, t) for s in sources for t in s["tables"]}
    locations = {l.id: l for l in plan.locations}
    cache, values, checks, observations, stamps = {}, {}, {}, {}, {}
    remaining = 400000

    def observed(q):
        nonlocal remaining
        if q.residual:
            source = by_source.get(q.residual.source_id)
            if not source or q.residual.log not in source["logs"]:
                raise ValueError("missingSource")
            path = q.residual.log
        else:
            if q.table_id not in tables:
                raise ValueError("missingSource" if q.table_id else "definitionOnly")
            source, item = tables[q.table_id]
            path = item["path"]
        if source["current"] is False:
            raise ValueError("historical")
        if source["status"] not in ("saved", "done", "finished"):
            raise ValueError("incomplete")
        if loc := locations.get(q.location_id):
            if loc.source_id != source["id"] or (loc.mesh_basis and loc.mesh_basis != source["mesh_bases"].get(loc.region)):
                raise ValueError("sourceChanged")
        root = document_path(case, source["relative"]) if source["relative"] else case
        file = document_path(root, path)
        axis = source["time_axis"]["kind"]
        key = (source["id"], path)
        if key not in observations:
            stamp = file.stat()
            if len(observations) >= 16 or stamp.st_size > 2000000 or remaining <= 0:
                raise ValueError("incomplete")
            stamps[file] = observation_stamp(stamp)
            if q.residual:
                text = file.read_text(encoding="utf-8")
                steps = parse_residuals(text)
                if (not text.endswith("\n") or not steps
                        or len(steps) != len(re.findall(r"(?m)^[ \t]*Time\s*=", text))
                        or any(not s["residuals"] or "exec_time" not in s for s in steps)):
                    raise ValueError("incomplete")
                observations[key] = steps
                remaining -= len(steps)
            else:
                table = read_observed_table(root, source, q.table_id, point_limit=320001, series_limit=128)
                if any(table[k] for k in ("tail_only", "head_only", "omitted_or_invalid_rows", "omitted_series", "incomplete_rows")):
                    raise ValueError("incomplete")
                if table["axis_kind"] not in ("time", "iteration", "pseudo"):
                    raise ValueError("notTimeSeries")
                observations[key] = table
                remaining -= sum(s["samples"] for s in table["series"])
        if q.residual:
            points = [(s["time"], s["residuals"][q.residual.field]["initial"]) for s in observations[key]]
        else:
            table = observations[key]
            axis = table["axis_kind"]
            series = next((s for s in table["series"] if s["name"] == q.series), None)
            if not series or series["samples"] != len(series["points"]):
                raise ValueError("missingSeries")
            points = series["points"]
        if not points or axis == "unknown" or remaining < 0:
            raise ValueError("incomplete")
        if any(not math.isfinite(x) or not math.isfinite(y) for x, y in points):
            raise ValueError("invalid")
        if any(a[0] >= b[0] for a, b in zip(points, points[1:])):
            raise ValueError("restart")
        return Trace(source["id"], axis, points, source["current"] is True)

    def get(key):
        nonlocal remaining
        if key in cache:
            result = cache[key]
            if not result:
                raise ValueError(values[key]["reason"])
            return result
        q = rows[key]
        try:
            if expr := q.expression:
                a, b = get(expr.left), get(expr.right)
                if a.source != b.source:
                    raise ValueError("sourceChanged")
                if (a.axis != b.axis or len(a.points) != len(b.points)
                        or any(x[0] != y[0] for x, y in zip(a.points, b.points))):
                    raise ValueError("axisMismatch")
                remaining -= len(a.points)
                if remaining < 0:
                    raise ValueError("incomplete")
                if expr.op == "/" and any(y == 0 for _, y in b.points):
                    raise ValueError("zeroDivision")
                points = [(x, OPS[expr.op](u, v)) for (x, u), (_, v) in zip(a.points, b.points)]
                if any(not math.isfinite(y) for _, y in points):
                    raise ValueError("invalid")
                trace = Trace(a.source, a.axis, points, a.verified and b.verified)
            else:
                trace = observed(q)
        except (ValueError, KeyError, OSError, EOFError, HTTPException, OverflowError) as exc:
            reason = str(exc) if type(exc) is ValueError and str(exc).isalpha() else "incomplete"
            values[key] = {"status": "insufficient", "reason": reason}
            cache[key] = None
            raise ValueError(reason) from exc
        cache[key] = trace
        values[key] = {"status": "observed", "current": trace.verified, "source_id": trace.source,
                       "axis": trace.axis, "samples": len(trace.points), "last": trace.points[-1], "unit": q.unit}
        return trace

    for q in plan.quantities:
        try:
            get(q.id)
        except ValueError:
            pass
    for rule in plan.criteria:
        trace = cache[rule.quantity_id]
        if not trace or not trace.verified or len(trace.points) < rule.window:
            checks[rule.id] = {"status": "insufficient", "reason": values[rule.quantity_id].get("reason")
                               or ("unverified" if not trace.verified else "shortWindow")}
            continue
        window = trace.points[-rule.window:]
        numbers = [y for x, y in window]
        value = max(numbers) - min(numbers)
        if rule.metric == "relative_range":
            scale = max(map(abs, numbers))
            value = value / scale * 100 if scale else math.nan
        if not math.isfinite(value):
            checks[rule.id] = {"status": "insufficient", "reason": "invalid"}
            continue
        checks[rule.id] = {"status": "met" if value < rule.threshold else "notMet",
                           "value": value, "unit": rule.unit, "axis": trace.axis,
                           "start": window[0][0], "end": window[-1][0], "samples": len(window)}
    try:
        if all(observation_stamp(f.stat()) == stamp for f, stamp in stamps.items()):
            return {"quantities": values, "criteria": checks}
    except OSError:
        pass
    def changed(items):
        return {item.id: {"status": "insufficient", "reason": "sourceChanged"} for item in items}
    return {"quantities": changed(plan.quantities), "criteria": changed(plan.criteria), "reason": "sourceChanged"}
