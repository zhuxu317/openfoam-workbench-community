"""Initial Conditions stage.

OpenFOAM has two layers of "initial":

  1. The `internalField uniform <value>` line in each `0/<field>` file —
     the everywhere-default at t = 0.
  2. `setFields` (driven by `system/setFieldsDict`) — overrides cells inside
     listed box / sphere regions with localised values.

This module exposes:

  * Pydantic models the frontend stores (uniform_defaults + regions list).
  * `/initial/defaults?solver=…` — solver-aware suggestions for the
    uniform defaults (avoids the user typing them from scratch).
  * `/initial/preview` — renders the would-be setFieldsDict so the user
    can sanity-check before Solver Run.

The solver pipeline (in `backend/api/solver.py`) imports `apply_uniform`
and `write_set_fields_dict` to write the case files just before the
solver run.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/initial", tags=["initial"])


# ---- models ---------------------------------------------------------------

class FieldValue(BaseModel):
    """One entry in either uniform_defaults or a region's field_values."""
    field: str = Field(..., description="OpenFOAM field name, e.g. T or U")
    value: str = Field(..., description="Raw OpenFOAM-syntax value: '300', '(0 0 0)', etc.")


class LocalRegion(BaseModel):
    name: str = Field(..., min_length=1)
    role: Literal["ignition", "hot_spot", "cold_pocket", "tracer", "custom"] = "custom"
    target_region: str = Field("region0", pattern=r"^[A-Za-z][A-Za-z0-9_]*$|^region0$")
    shape: Literal["box", "sphere"] = "box"
    # box geometry
    box_min: list[float] | None = None
    box_max: list[float] | None = None
    # sphere geometry
    sphere_center: list[float] | None = None
    sphere_radius: float | None = None
    field_values: list[FieldValue] = []


class InitialConditions(BaseModel):
    uniform_defaults: list[FieldValue] = []
    regions: list[LocalRegion] = []


# ---- field-type classification -------------------------------------------

# `setFields` needs the field type (`volScalarFieldValue` vs
# `volVectorFieldValue`) — OpenFOAM doesn't infer it from the value alone.
_SCALAR_FIELDS = {
    "T", "p", "p_rgh", "h", "k", "epsilon", "omega", "nut", "nuTilda",
    "alphat", "rho", "Yi",
    # combustion-relevant species supported by prepFoam gas chemistry
    "CH4", "C3H8", "C3H6", "CO2", "O2", "H2O", "N2",
}
_VECTOR_FIELDS = {"U"}


def field_type(name: str) -> str:
    if name in _VECTOR_FIELDS:
        return "volVectorFieldValue"
    return "volScalarFieldValue"


# ---- solver-aware defaults -----------------------------------------------

_DEFAULTS_BY_FAMILY = {
    "fire": [
        ("T", "300"),
        ("U", "(0 0 0)"),
        ("p_rgh", "101325"),
        ("CH4", "0"),
        ("O2", "0.23"),
        ("N2", "0.77"),
    ],
    "buoyant": [
        ("T", "300"),
        ("U", "(0 0 0)"),
        ("p_rgh", "101325"),
    ],
    "incompressible": [
        ("U", "(0 0 0)"),
        ("p", "0"),
        ("k", "0.01"),
        ("epsilon", "0.001"),
    ],
}


def suggest_defaults(solver: str) -> list[FieldValue]:
    s = (solver or "").lower()
    if "fire" in s or "reactive" in s:
        family = "fire"
    elif "buoyant" in s:
        family = "buoyant"
    else:
        family = "incompressible"
    return [FieldValue(field=f, value=v) for f, v in _DEFAULTS_BY_FAMILY[family]]


# ---- setFieldsDict rendering ---------------------------------------------

_HEADER = """\
/*--------------------------------*- C++ -*----------------------------------*\\
| =========                 |                                                 |
| \\\\      /  F ield         | OpenFOAM                                        |
|  \\\\    /   O peration     |                                                 |
|   \\\\  /    A nd           |                                                 |
|    \\\\/     M anipulation  |                                                 |
\\*---------------------------------------------------------------------------*/
FoamFile
{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      setFieldsDict;
}

"""


def set_fields_targets(ic: InitialConditions) -> list[str]:
    targets = {region.target_region for region in ic.regions}
    return sorted(targets, key=lambda target: (target != "region0", target))


def render_set_fields_dict(ic: InitialConditions, target_region: str) -> str:
    """Serialise the local overrides for one OpenFOAM mesh region."""
    lines: list[str] = [_HEADER]

    lines.append("defaultFieldValues")
    lines.append("(")
    if target_region == "region0":
        for fv in ic.uniform_defaults:
            lines.append(f"    {field_type(fv.field)} {fv.field} {fv.value}")
    lines.append(");")
    lines.append("")

    lines.append("regions")
    lines.append("(")
    for r in ic.regions:
        if r.target_region != target_region:
            continue
        lines.append(_render_region(r))
    lines.append(");")
    lines.append("")
    return "\n".join(lines)


def _render_region(r: LocalRegion) -> str:
    rows: list[str] = []
    if r.shape == "box":
        if not r.box_min or not r.box_max:
            raise ValueError(f"region '{r.name}': box shape requires box_min and box_max")
        rows.append("    boxToCell")
        rows.append("    {")
        rows.append(f"        box ({_vec(r.box_min)}) ({_vec(r.box_max)});")
    elif r.shape == "sphere":
        if not r.sphere_center or r.sphere_radius is None:
            raise ValueError(f"region '{r.name}': sphere shape requires sphere_center and sphere_radius")
        rows.append("    sphereToCell")
        rows.append("    {")
        rows.append(f"        centre ({_vec(r.sphere_center)});")
        rows.append(f"        radius {r.sphere_radius};")
    else:
        raise ValueError(f"region '{r.name}': unknown shape {r.shape!r}")
    rows.append("        fieldValues")
    rows.append("        (")
    for fv in r.field_values:
        rows.append(f"            {field_type(fv.field)} {fv.field} {fv.value}")
    rows.append("        );")
    rows.append("    }")
    return "\n".join(rows)


def _vec(v: list[float]) -> str:
    return " ".join(f"{x:.6g}" for x in v)


# ---- apply uniform defaults to 0/<field> ---------------------------------

# Matches both scalar (`300`, `1e5`, `-3.14`) and vector (`(0 0 0)`) values.
_INTERNAL_FIELD_RE = re.compile(
    r"internalField\s+uniform\s+(?:\([^)]+\)|[^;]+);"
)


def apply_uniform(case: Path, ic: InitialConditions) -> list[str]:
    """Rewrite `internalField uniform <v>` in `0/<field>` for each entry.

    Returns the list of fields that were actually rewritten so the caller
    can log a summary. Silently skips fields whose `0/<field>` file
    doesn't exist (the field isn't part of this solver's setup).
    """
    zero = case / "0"
    if not zero.is_dir():
        return []
    written: list[str] = []
    for fv in ic.uniform_defaults:
        f = zero / fv.field
        if not f.exists():
            continue
        txt = f.read_text()
        replacement = f"internalField   uniform {fv.value};"
        new_txt, n = _INTERNAL_FIELD_RE.subn(replacement, txt, count=1)
        if n > 0 and new_txt != txt:
            f.write_text(new_txt)
            written.append(fv.field)
    return written


def write_set_fields_dicts(case: Path, ic: InitialConditions) -> list[str]:
    """Write one setFieldsDict per targeted mesh region."""
    targets = set_fields_targets(ic)
    for target in targets:
        if target == "region0":
            sys_dir = case / "system"
        else:
            mesh = case / "constant" / target / "polyMesh" / "points"
            zero = case / "0" / target
            if not mesh.is_file() or not zero.is_dir():
                raise ValueError(f"target region '{target}' has no mesh and 0/{target} fields")
            sys_dir = case / "system" / target
        sys_dir.mkdir(parents=True, exist_ok=True)
        (sys_dir / "setFieldsDict").write_text(render_set_fields_dict(ic, target))
    return targets


# ---- endpoints -----------------------------------------------------------

class DefaultsResponse(BaseModel):
    solver: str
    family: str
    uniform_defaults: list[FieldValue]


@router.get("/defaults", response_model=DefaultsResponse)
def defaults(solver: str = "fireFoam") -> DefaultsResponse:
    s = (solver or "").lower()
    family = "fire" if ("fire" in s or "reactive" in s) else ("buoyant" if "buoyant" in s else "incompressible")
    return DefaultsResponse(solver=solver, family=family,
                            uniform_defaults=suggest_defaults(solver))


class PreviewResponse(BaseModel):
    setFieldsDicts: dict[str, str]
    needs_set_fields: bool


@router.post("/preview", response_model=PreviewResponse)
def preview(ic: InitialConditions) -> PreviewResponse:
    try:
        bodies = {
            target: render_set_fields_dict(ic, target)
            for target in set_fields_targets(ic)
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return PreviewResponse(setFieldsDicts=bodies, needs_set_fields=bool(ic.regions))
