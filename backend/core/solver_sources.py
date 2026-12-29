"""Shared OpenFOAM dictionary editing for UI and plugin operations.

This preserves the existing Properties parser and validation rules; it is not
a general lossless OpenFOAM AST or a solver bootstrap service.
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import threading
from pathlib import Path
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from core.blockmesh_import import mark_source_stale, validate_empty_patch_fields
from core.case_access import case_lock, check_idle, revision
from core.case_paths import validate_case_path
from core.firefoam_v2306 import detect_firefoam_profile
from core.solvers import SolverPreset, get_solver, legacy_solver, shell_prefix

SOURCE_FILES = {
    "controlDict": "controlDict",
    "fvSchemes": "fvSchemes",
    "fvSolution": "fvSolution",
}


class SourceReadRequest(BaseModel):
    case_path: str
    name: Literal["controlDict", "fvSchemes", "fvSolution"]
    application: str = "fireFoam"
    solver_profile: str | None = None


class SourceWriteRequest(SourceReadRequest):
    content: str = Field(..., min_length=1, max_length=2_000_000)
    revision: str


class SourcePropertiesRequest(SourceReadRequest):
    properties: dict
    expected_revision: str | None = None


class SourceFileResponse(BaseModel):
    name: str
    path: str
    content: str
    revision: str
    properties: dict = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    saved_revision: str | None = None


def solver_profile_for_case(
    case: Path,
    application: str,
    requested_profile: str | None = None,
) -> SolverPreset:
    from core.project_environment import retired_fm
    if retired_fm(case):
        raise HTTPException(422, 'This FM Case requires independent stock migration before native writes or execution.')
    if str(requested_profile or '').startswith('fm-'):
        raise HTTPException(422, 'FM FireFOAM support is retired; preserve and migrate an independent stock Case.')
    if requested_profile:
        profile = get_solver(requested_profile)
    elif application == "fireFoam":
        profile = get_solver(detect_firefoam_profile(case))
    else:
        profile = legacy_solver(application)
    if profile is None:
        raise HTTPException(422, f"unknown solver capability profile: {requested_profile or application}")
    if profile.key.startswith('fm-'):
        raise HTTPException(422, 'FM FireFOAM support is retired; use an independently migrated stock Case.')
    if profile.application != application:
        raise HTTPException(
            422,
            f"solver profile {profile.key} runs {profile.application}, not {application}",
        )
    from core.solver_context import case_solver_context, distribution_for_profile
    from core.openfoam_compatibility import version_name
    identity = case_solver_context(case)['solver']
    from core.project_environment import stored
    binding = stored(case)
    if binding and (binding['binding']['version'] != profile.openfoam_version or str(profile.key).startswith('fm-')):
        raise HTTPException(422, 'This legacy adapter does not match the Project environment. Use the matching native task or a reviewed adapter.')
    if binding:
        from core.project_environment import bound_runtime
        from dataclasses import replace
        selected = bound_runtime(case, application)
        profile = replace(profile, bashrc=selected['bashrc'])
    if identity.get('versionSource') == 'declared' and (
            version_name(identity['version']) != version_name(profile.openfoam_version)
            or identity['distribution'] != distribution_for_profile(profile.key)):
        raise HTTPException(422, f"Case targets {identity['distribution']} {identity['version']}; profile {profile.key} does not match.")
    if not profile.available():
        raise HTTPException(409, f"solver capability profile is not installed: {profile.key}")
    return profile


def source_path(case_path: str, name: str) -> Path:
    case = validate_case_path(case_path)
    return case / "system" / SOURCE_FILES[name]


def source_revision(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()


def _foam_entry(text: str, key: str) -> str | None:
    match = re.search(rf"^\s*{re.escape(key)}\s+([^;]+);", text, re.MULTILINE)
    return match.group(1).strip() if match else None


def _foam_block(text: str, key: str) -> str | None:
    match = re.search(rf"^\s*{re.escape(key)}\s*\{{", text, re.MULTILINE)
    if not match:
        return None
    start = text.find("{", match.start())
    depth = 0
    for index in range(start, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[start + 1:index]
    return None


def _replace_entry(text: str, key: str, value: object, append: bool = False) -> str:
    formatted = "yes" if value is True else "no" if value is False else str(value)
    pattern = rf"^(\s*{re.escape(key)}\s+)([^;]+);"

    def replace(match: re.Match) -> str:
        existing = match.group(2).strip()
        if existing == formatted:
            return match.group(0)
        try:
            if float(existing) == float(formatted):
                return match.group(0)
        except ValueError:
            pass
        return f"{match.group(1)}{formatted};"

    updated, count = re.subn(
        pattern, replace, text, count=1, flags=re.MULTILINE,
    )
    if count or not append:
        return updated
    return updated.rstrip() + f"\n{key:<20} {formatted};\n"


def _replace_block_entry(text: str, block_name: str, key: str, value: object) -> str:
    block = _foam_block(text, block_name)
    if block is None:
        return text
    updated_block = _replace_entry(block, key, value)
    return text.replace(block, updated_block, 1)


def apply_source_properties(name: str, text: str, properties: dict) -> str:
    if name == "controlDict":
        keys = {
            "application": "application", "start_from": "startFrom",
            "start_time": "startTime", "end_time": "endTime", "delta_t": "deltaT",
            "write_control": "writeControl", "write_interval": "writeInterval",
            "purge_write": "purgeWrite", "write_format": "writeFormat",
            "write_precision": "writePrecision", "adjust_time_step": "adjustTimeStep",
            "max_co": "maxCo", "max_di": "maxDi", "max_delta_t": "maxDeltaT",
        }
        for property_name, foam_name in keys.items():
            if property_name in properties:
                text = _replace_entry(text, foam_name, properties[property_name], append=True)
        return text

    if name == "fvSchemes":
        keys = {
            "ddt": ("ddtSchemes", "default"),
            "grad": ("gradSchemes", "default"),
            "div_default": ("divSchemes", "default"),
            "div_phi_U": ("divSchemes", "div(phi,U)"),
            "div_phi_k": ("divSchemes", "div(phi,k)"),
            "laplacian": ("laplacianSchemes", "default"),
            "interp": ("interpolationSchemes", "default"),
            "snGrad": ("snGradSchemes", "default"),
        }
        for property_name, (block_name, foam_name) in keys.items():
            if property_name in properties:
                text = _replace_block_entry(text, block_name, foam_name, properties[property_name])
        return text

    for property_name, (block_name, foam_name) in {
        "solver_p_rgh": ("p_rgh", "solver"),
        "tol_p_rgh": ("p_rgh", "tolerance"),
        "solver_U": ("U", "solver"),
        "tol_U": ("U", "tolerance"),
    }.items():
        if property_name in properties:
            text = _replace_block_entry(text, block_name, foam_name, properties[property_name])
    algorithm_name = next((key for key in ("PIMPLE", "PISO", "SIMPLE") if _foam_block(text, key)), None)
    if algorithm_name:
        if "nNonOrthoCorr" in properties:
            text = _replace_block_entry(
                text, algorithm_name, "nNonOrthogonalCorrectors", properties["nNonOrthoCorr"],
            )
        if "nCorrectors" in properties:
            text = _replace_block_entry(text, algorithm_name, "nCorrectors", properties["nCorrectors"])
    return text


def _number(value: str | None, integer: bool = False) -> int | float | None:
    try:
        return int(float(value)) if integer else float(value)
    except (TypeError, ValueError):
        return None


def source_properties(name: str, text: str) -> tuple[dict, list[str]]:
    if name == "controlDict":
        fields = {
            "application": ("application", str),
            "start_from": ("startFrom", str),
            "start_time": ("startTime", _number),
            "end_time": ("endTime", _number),
            "delta_t": ("deltaT", _number),
            "write_control": ("writeControl", str),
            "write_interval": ("writeInterval", _number),
            "purge_write": ("purgeWrite", lambda value: _number(value, True)),
            "write_format": ("writeFormat", str),
            "write_precision": ("writePrecision", lambda value: _number(value, True)),
            "adjust_time_step": ("adjustTimeStep", lambda value: value.lower() in {"yes", "true", "on", "1"}),
            "max_co": ("maxCo", _number),
            "max_di": ("maxDi", _number),
            "max_delta_t": ("maxDeltaT", _number),
        }
        properties = {}
        for output_key, (foam_key, convert) in fields.items():
            value = _foam_entry(text, foam_key)
            if value is not None:
                converted = convert(value)
                if converted is not None:
                    properties[output_key] = converted
        warnings = []
        required = ("application", "startFrom", "endTime", "deltaT", "writeControl", "writeInterval")
        missing = [key for key in required if _foam_entry(text, key) is None]
        if missing:
            warnings.append(f"Missing common controlDict entries: {', '.join(missing)}")
        if properties.get("delta_t", 1) <= 0:
            warnings.append("deltaT must be greater than zero")
        if properties.get("write_interval", 1) <= 0:
            warnings.append("writeInterval must be greater than zero")
        if properties.get("end_time", 0) < properties.get("start_time", 0):
            warnings.append("endTime is earlier than startTime")
        if properties.get("max_co", 1) <= 0:
            warnings.append("maxCo must be greater than zero")
        if properties.get("start_from") not in {"firstTime", "latestTime", "startTime"}:
            warnings.append("startFrom uses a custom value that Properties cannot represent")
        if properties.get("write_control") not in {"timeStep", "runTime", "adjustable", "adjustableRunTime", "cpuTime"}:
            warnings.append("writeControl uses a custom value that Properties cannot represent")
        if properties.get("write_format") not in {"ascii", "binary"}:
            warnings.append("writeFormat uses a custom value that Properties cannot represent")
        return properties, warnings

    if name == "fvSchemes":
        block_fields = {
            "ddt": ("ddtSchemes", "default"),
            "grad": ("gradSchemes", "default"),
            "div_default": ("divSchemes", "default"),
            "div_phi_U": ("divSchemes", "div(phi,U)"),
            "div_phi_k": ("divSchemes", "div(phi,k)"),
            "laplacian": ("laplacianSchemes", "default"),
            "interp": ("interpolationSchemes", "default"),
            "snGrad": ("snGradSchemes", "default"),
        }
        properties = {}
        missing_blocks = []
        for output_key, (block_name, foam_key) in block_fields.items():
            block = _foam_block(text, block_name)
            if block is None:
                if block_name not in missing_blocks:
                    missing_blocks.append(block_name)
                continue
            value = _foam_entry(block, foam_key)
            if value is not None:
                properties[output_key] = value
        warnings = [f"Missing common scheme blocks: {', '.join(missing_blocks)}"] if missing_blocks else []
        return properties, warnings

    properties = {}
    for prefix, block_name in (("p_rgh", "p_rgh"), ("U", "U")):
        block = _foam_block(text, block_name)
        if block:
            solver_value = _foam_entry(block, "solver")
            tolerance = _number(_foam_entry(block, "tolerance"))
            if solver_value is not None:
                properties[f"solver_{prefix}"] = solver_value
            if tolerance is not None:
                properties[f"tol_{prefix}"] = tolerance
    algorithm_name = next((key for key in ("PIMPLE", "PISO", "SIMPLE") if _foam_block(text, key)), None)
    if algorithm_name:
        block = _foam_block(text, algorithm_name) or ""
        n_non_ortho = _number(_foam_entry(block, "nNonOrthogonalCorrectors"), True)
        n_correctors = _number(_foam_entry(block, "nCorrectors"), True)
        if n_non_ortho is not None:
            properties["nNonOrthoCorr"] = n_non_ortho
        if n_correctors is not None:
            properties["nCorrectors"] = n_correctors
    warnings = []
    if not algorithm_name:
        warnings.append("No PIMPLE, PISO, or SIMPLE algorithm block was found")
    if "solver_p_rgh" not in properties:
        warnings.append("p_rgh uses a custom/grouped solver entry that Properties cannot represent")
    if "solver_U" not in properties:
        warnings.append("U uses a custom/grouped solver entry that Properties cannot represent")
    return properties, warnings


def validated_source_write(
    path: Path,
    name: str,
    content: str,
    solver_profile: str | None = None,
    expected_source_revision: str | None = None,
    *, case: Path,
) -> SourceFileResponse:
    from core.solver_context import case_solver_context
    application = case_solver_context(case)['solver']['application']
    profile = solver_profile_for_case(case, application, solver_profile)
    empty_patch_errors = validate_empty_patch_fields(case, path, content)
    if empty_patch_errors:
        raise HTTPException(422, {
            "stage": "two_dimensional_empty_patch",
            "msg": "2D empty patches must remain type=empty in every initial field.",
            "patches": empty_patch_errors,
        })
    candidate = path.parent / (
        f".{path.name}.{source_revision(content)[:12]}.{threading.get_ident()}.visioncfd-validate"
    )
    candidate.write_text(content)
    try:
        command = (
            f"{shell_prefix(profile)} "
            "foamDictionary -disableFunctionEntries -keywords \"$1\""
        )
        proc = subprocess.run(
            ["bash", "-c", command, "foamDictionary", str(candidate)],
            cwd=str(case), capture_output=True, text=True, timeout=20,
        )
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout)[-1600:]
            raise HTTPException(422, {
                "stage": "foam_dictionary_syntax",
                "msg": detail or "OpenFOAM rejected the dictionary syntax",
            })
        if expected_source_revision is not None and (
            not path.is_file() or source_revision(path.read_text(errors="replace")) != expected_source_revision
        ):
            raise HTTPException(409, "source file changed during validation; reload it before saving")
        os.replace(candidate, path)
    finally:
        candidate.unlink(missing_ok=True)

    properties, warnings = (
        source_properties(name, content) if name in SOURCE_FILES else ({}, [])
    )
    if path.name == "blockMeshDict" and path.parent.name == "system":
        mark_source_stale(case)
        warnings.append(
            "blockMeshDict changed. Geometry Preview and the existing polyMesh are stale until explicitly previewed or regenerated."
        )
    return SourceFileResponse(
        name=name,
        path=str(path),
        content=content,
        revision=source_revision(content),
        properties=properties,
        warnings=warnings,
    )


def write_source(req: SourceWriteRequest) -> SourceFileResponse:
    with case_lock(Path(req.case_path)):
        check_idle(Path(req.case_path))
        result = _write_source_locked(req)
        return result.model_copy(update={'saved_revision': revision(Path(req.case_path))})


def _write_source_locked(req: SourceWriteRequest) -> SourceFileResponse:
    path = source_path(req.case_path, req.name)
    if not path.is_file():
        raise HTTPException(404, f"system/{req.name} does not exist yet")
    current = path.read_text(errors="replace")
    if source_revision(current) != req.revision:
        raise HTTPException(409, "source file changed on disk; reload it before saving")
    return validated_source_write(path, req.name, req.content, req.solver_profile,
                                  expected_source_revision=req.revision, case=path.parent.parent)
