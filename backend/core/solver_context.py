"""Canonical solver and physics context for saved Cases and Run requests."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Mapping

from core.physics_models import (
    physics_digest,
    recommended_models,
    resolve_physics_models,
)
from core.solvers import (
    LEGACY_FIRE_PROFILE,
    get_solver,
)


CONTEXT_SCHEMA_VERSION = 2
_PROFILE_DISTRIBUTIONS = {
    "fm-firefoam-v2306": "fm-firefoam",
    "openfoam-firefoam-v2206": "openfoam-com",
}


def _entry(text: str, name: str) -> str | None:
    match = re.search(rf"(?m)^\s*{re.escape(name)}\s+([^;]+);", text)
    return match.group(1).strip() if match else None


def _control_application(case: Path | None) -> str | None:
    if case is None:
        return None
    path = case / "system" / "controlDict"
    try:
        return _entry(path.read_text(errors="replace"), "application") if path.is_file() else None
    except OSError:
        return None


def _profile_distribution(profile_key: str | None) -> str:
    if profile_key in _PROFILE_DISTRIBUTIONS:
        return _PROFILE_DISTRIBUTIONS[profile_key]
    return "openfoam-com"


def distribution_for_profile(profile_key: str | None) -> str:
    return _profile_distribution(profile_key)


def _profile_for(
    case: Path | None,
    application: str | None,
    profile_key: str | None,
):
    control_application = _control_application(case)
    # A saved controlDict is the authoritative application for an old Case.
    # In particular, simpleFoam must never inherit the fire default merely
    # because a legacy solverConfig was absent.
    application = control_application or application or ""
    if application == "fireFoam":
        from core.firefoam_v2306 import detect_firefoam_profile

        detected = detect_firefoam_profile(case) if case is not None else None
        profile_key = profile_key or detected or LEGACY_FIRE_PROFILE
    elif application == "simpleFoam" and not profile_key:
        profile_key = "simpleFoam-v2206"
    elif not profile_key:
        profile_key = application or None
    profile = get_solver(profile_key) if profile_key else None
    if profile is None and application and not profile_key:
        profile = get_solver(application)
    if profile is not None and application and application != profile.application:
        profile = None
    if profile is not None:
        application = profile.application
    return application or "unknown", profile


def normalize_solver(
    *,
    case: Path | None = None,
    solver: Mapping[str, Any] | None = None,
    solver_config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Normalize canonical or legacy solver selection into one identity."""
    canonical = dict(solver or {})
    legacy = dict(solver_config or {})
    if case is not None and (canonical.get('versionSource') == 'profile-default' or not any(canonical.get(key) or legacy.get(key) for key in ('version', 'openfoam_version'))):
        from core.case_paths import safe_case_file
        provenance = safe_case_file(case, '.prepfoam/tutorial-source.json')
        if provenance.is_file() and provenance.stat().st_size <= 512000:
            try:
                source = json.loads(provenance.read_text())
            except (ValueError, UnicodeError):
                source = {}
            if isinstance(source, dict):
                declared_version = source.get('openfoam_version') or source.get('source_version')
                if declared_version:
                    from core.openfoam_compatibility import version_name
                    canonical.update(version=str(declared_version), versionSource='declared')
                    canonical.setdefault('distribution', source.get('distribution') or ('openfoam-com' if version_name(declared_version) != 'unknown' else 'unknown'))
    profile_key = (
        canonical.get("profile")
        or canonical.get("profileId")
        or legacy.get("profile")
        or legacy.get("solver_profile")
    )
    requested_application = canonical.get("application") or legacy.get("application")
    application, profile = _profile_for(case, requested_application, str(profile_key) if profile_key else None)
    version = str(canonical.get("version") or canonical.get("openfoam_version") or legacy.get("version") or legacy.get("openfoam_version") or (profile.openfoam_version if profile else "unknown"))
    distribution = str(canonical.get("distribution") or legacy.get("distribution") or _profile_distribution(profile.key if profile else None))
    from core.openfoam_compatibility import version_name
    profile_mismatch = profile is not None and (version_name(version) != version_name(profile.openfoam_version)
                        or distribution != _profile_distribution(profile.key))
    if profile_mismatch and not profile_key:
        profile = None
    resolved_profile = profile.key if profile else (str(profile_key) if profile_key else None)
    source = "canonical" if solver else "legacy-migration" if solver_config else "controlDict"
    if not solver and not solver_config and case is None:
        source = "default"
    return {
        "application": application,
        "version": version,
        "versionSource": canonical.get('versionSource') or ("declared" if any(canonical.get(key) or legacy.get(key) for key in ('version', 'openfoam_version')) else "profile-default"),
        "distribution": distribution,
        "profile": resolved_profile,
        "source": source,
        "needsReview": profile is None or profile_mismatch or application == "unknown",
    }


def _native_models(case: Path | None) -> list[str]:
    if case is None:
        return []
    files = {
        "transport": case / "constant" / "transportProperties",
        "turbulence": case / "constant" / "turbulenceProperties",
        "combustion": case / "constant" / "combustionProperties",
        "radiation": case / "constant" / "radiationProperties",
        "pyrolysis": case / "constant" / "pyrolysisZones",
        "spray": case / "constant" / "reactingCloud1Properties",
        "film": case / "constant" / "surfaceFilmProperties",
    }
    text: dict[str, str] = {}
    for name, path in files.items():
        try:
            text[name] = path.read_text(errors="replace") if path.is_file() else ""
        except OSError:
            text[name] = ""
    models: list[str] = []
    from core.case_fields import literal_dictionary, native_regions
    for region in ['', *(row['name'] for row in native_regions(case) if row['kind'] != 'solid')]:
        prefix = 'constant/' + (region + '/' if region else '')
        transport, _ = literal_dictionary(case, prefix + 'transportProperties')
        turbulence, _ = literal_dictionary(case, prefix + 'turbulenceProperties')
        if transport.get(('transportModel',)) == 'Newtonian': models.append('transport.newtonian')
        mode = turbulence.get(('simulationType',))
        if mode == 'laminar': models.append('turbulence.laminar')
        elif mode == 'RAS' or not mode:
            model = turbulence.get(('RAS', 'model')) or turbulence.get(('RAS', 'RASModel')) or turbulence.get(('RASModel',))
            if model and re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', model): models.append('turbulence.' + model)
    if re.search(r"\bactive\s+(?:yes|true|on)\s*;", text["combustion"], re.I):
        models.append("combustion.edm")
    if re.search(r"\bradiation\s+(?:on|yes|true)\s*;", text["radiation"], re.I):
        models.append("radiation.fvDOM")
    if re.search(r"\bpyrolysisModel\s+(?!none|noPyrolysis)\w+", text["pyrolysis"]):
        models.append("pyrolysis.reactingOneDim")
    if re.search(r"\bactive\s+(?:yes|true|on)\s*;", text["spray"], re.I):
        models.append("spray.coneInjection")
    if re.search(r"\bactive\s+(?:yes|true|on)\s*;", text["film"], re.I):
        models.append("surfaceFilm.thermoSurfaceFilm")
    return list(dict.fromkeys(models))


def _legacy_physics_models(physical: Mapping[str, Any] | None) -> list[str]:
    if not isinstance(physical, Mapping):
        return []
    models: list[str] = []
    combustion = physical.get("gas_combustion") or physical.get("combustion") or {}
    radiation = physical.get("radiation") or {}
    pyrolysis = physical.get("pyrolysis") or {}
    if combustion.get("enabled") or combustion.get("active"):
        models.append(str(combustion.get("model") or "combustion.edm"))
    if radiation.get("enabled") in (True, "on", "yes", "true"):
        models.append(str(radiation.get("model") or "radiation.fvDOM"))
    if pyrolysis.get("enabled") or pyrolysis.get("zones"):
        models.append("pyrolysis.reactingOneDim")
    spray = physical.get("spray") if isinstance(physical.get("spray"), Mapping) else {}
    film = physical.get("surface_film") if isinstance(physical.get("surface_film"), Mapping) else {}
    if spray.get("enabled"):
        models.append("spray.coneInjection")
    if film.get("enabled"):
        models.append("surfaceFilm.thermoSurfaceFilm")
    return models


def normalize_physics(
    *,
    application: str,
    case: Path | None = None,
    physics: Mapping[str, Any] | None = None,
    physical_model: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], str]:
    canonical = dict(physics or {})
    if "enabledModels" in canonical or "enabled_models" in canonical:
        enabled = canonical.get("enabledModels", canonical.get("enabled_models", []))
        source = "canonical"
    else:
        enabled = _legacy_physics_models(physical_model)
        if enabled:
            source = "legacy-migration"
        else:
            enabled = _native_models(case)
            source = "controlDict" if enabled else "default"
    if not isinstance(enabled, list):
        enabled = list(enabled) if isinstance(enabled, (tuple, set)) else [enabled]
    auto = canonical.get("autoRecommended", canonical.get("auto_recommended"))
    if auto is None:
        auto = recommended_models(application)
    settings = canonical.get("settings")
    if not isinstance(settings, Mapping):
        settings = {}
    return resolve_physics_models(enabled, settings=settings, auto_recommended=auto), source


def _legacy_solver_config(solver: Mapping[str, Any], old: Mapping[str, Any] | None) -> dict[str, Any]:
    legacy = dict(old or {})
    if solver.get("application") == "unknown" and not legacy:
        return legacy
    legacy.update({
        "application": solver["application"],
        "profile": solver.get("profile"),
        "openfoam_version": solver["version"],
        "distribution": solver["distribution"],
    })
    return legacy


def _digest_payload(solver: Mapping[str, Any], physics: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schemaVersion": CONTEXT_SCHEMA_VERSION,
        "solver": {key: solver.get(key) for key in ("application", "version", "distribution", "profile")},
        "physics": physics,
    }


def resolve_solver_context(
    *,
    case: Path | None = None,
    workflow: Mapping[str, Any] | None = None,
    solver: Mapping[str, Any] | None = None,
    physics: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Return the canonical, read-only context and a legacy workflow alias."""
    workflow = workflow or {}
    old_solver = workflow.get("solverConfig") if isinstance(workflow.get("solverConfig"), Mapping) else {}
    solver_value = solver if solver is not None else workflow.get("solver")
    physical_model = workflow.get("physicalModel") if isinstance(workflow.get("physicalModel"), Mapping) else None
    solver_identity = normalize_solver(case=case, solver=solver_value, solver_config=old_solver)
    physics_selection, physics_source = normalize_physics(
        application=solver_identity["application"],
        case=case,
        physics=physics if physics is not None else workflow.get("physics"),
        physical_model=physical_model,
    )
    payload = _digest_payload(solver_identity, physics_selection)
    digest = physics_digest(payload)
    run_constraints = list(physics_selection["runConstraints"])
    if solver_identity["needsReview"]:
        run_constraints.append("solver_identity_requires_review")
    resolved = {
        "schemaVersion": CONTEXT_SCHEMA_VERSION,
        "modelIds": list(physics_selection["effectiveModels"]),
        "effectiveModels": list(physics_selection["effectiveModels"]),
        "dependencies": physics_selection["dependencies"],
        "conflicts": physics_selection["conflicts"],
        "derivedTabs": physics_selection["derivedTabs"],
        "runConstraints": list(dict.fromkeys(run_constraints)),
        "source": physics_source,
        "digest": digest,
        "needsReview": bool(physics_selection["needsReview"] or solver_identity["needsReview"]),
    }
    return {
        "schemaVersion": CONTEXT_SCHEMA_VERSION,
        "solver": solver_identity,
        "physics": physics_selection,
        "resolvedPhysicsContext": resolved,
        "solverConfig": _legacy_solver_config(solver_identity, old_solver),
        "profile": solver_identity.get("profile"),
    }


def migrate_workflow_context(
    workflow: Mapping[str, Any] | None,
    *,
    case: Path | None = None,
) -> dict[str, Any]:
    """Add canonical fields while retaining the legacy solverConfig shape."""
    output = copy.deepcopy(dict(workflow or {}))
    context = resolve_solver_context(case=case, workflow=output)
    output["solver"] = context["solver"]
    output["physics"] = context["physics"]
    output["resolvedPhysicsContext"] = context["resolvedPhysicsContext"]
    output["solverConfig"] = context["solverConfig"]
    return output


def case_solver_context(case: Path) -> dict[str, Any]:
    metadata_path = case / ".viscfd_metadata.json"
    workflow: dict[str, Any] = {}
    try:
        if metadata_path.is_file():
            metadata = json.loads(metadata_path.read_text())
            workflow = metadata.get("workflow") or {}
    except (OSError, json.JSONDecodeError, AttributeError):
        workflow = {}
    return resolve_solver_context(case=case, workflow=workflow)


# Explicit short aliases make the seam easy to consume from API and tests.
resolve_context = resolve_solver_context
normalize_context = resolve_solver_context
