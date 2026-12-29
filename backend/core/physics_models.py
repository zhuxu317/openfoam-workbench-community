"""Canonical physics model identifiers and deterministic resolution.

The workflow used to carry physics in several loosely related dictionaries.
This module keeps the small, backend-owned model vocabulary in one place.  It
does not write OpenFOAM files or claim that a selected model is prepared.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping


@dataclass(frozen=True)
class PhysicsModel:
    model_id: str
    dependencies: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()
    derived_tabs: tuple[str, ...] = ()
    run_constraints: tuple[str, ...] = ()
    title: str = "Physics"
    model_label: str = ""
    description: str = ""
    file_refs: tuple[tuple[str, str, str, bool], ...] = ()
    context: str = "solver_physics"


MODEL_DEFINITIONS: dict[str, PhysicsModel] = {
    "transport.newtonian": PhysicsModel(
        "transport.newtonian", derived_tabs=("transport",), title="Flow",
        model_label="Newtonian transport", description="Transport and flow fields for the selected solver.",
        file_refs=(("0/U", "velocity", "native", True), ("0/p", "pressure", "native", True),
                   ("constant/transportProperties", "transport", "native", True),
                   ("system/fvSchemes", "discretization", "native", True),
                   ("system/fvSolution", "linear-solver", "native", True)),
    ),
    "turbulence.kOmegaSST": PhysicsModel(
        "turbulence.kOmegaSST",
        dependencies=("transport.newtonian",),
        conflicts=("turbulence.laminar",),
        derived_tabs=("turbulence",),
        title="Turbulence", model_label="k-ω SST turbulence",
        description="Turbulence closure and its transported fields.",
        file_refs=(("0/k", "turbulent-kinetic-energy", "native", True),
                   ("0/omega", "specific-dissipation-rate", "native", True),
                   ("0/nut", "turbulent-viscosity", "native", True),
                   ("constant/turbulenceProperties", "turbulence", "native", True),
                   ("system/fvSolution", "linear-solver", "native", True)),
    ),
    "turbulence.laminar": PhysicsModel(
        "turbulence.laminar",
        dependencies=("transport.newtonian",),
        conflicts=("turbulence.kOmegaSST",),
        derived_tabs=("turbulence",),
        title="Turbulence", model_label="Laminar flow",
        description="Laminar flow selection and turbulence-field requirements.",
        file_refs=(("constant/turbulenceProperties", "turbulence", "native", True),
                   ("system/fvSolution", "linear-solver", "native", True)),
    ),
    "thermo.heRhoThermo": PhysicsModel(
        "thermo.heRhoThermo", derived_tabs=("thermodynamics",), title="Phase",
        model_label="heRhoThermo energy/phase model",
        description="Thermodynamic phase and energy-field configuration.",
        file_refs=(("0/T", "temperature", "native", True),
                   ("0/p_rgh", "thermodynamic-pressure", "native", True),
                   ("constant/thermophysicalProperties", "thermo", "native", True)),
    ),
    "buoyancy.gravity": PhysicsModel(
        "buoyancy.gravity",
        dependencies=("thermo.heRhoThermo",),
        derived_tabs=("buoyancy",),
        title="Buoyancy", model_label="Gravity / buoyancy",
        description="Gravity and buoyancy terms used by the active solver.",
        file_refs=(("constant/g", "buoyancy", "native", True),),
    ),
    "combustion.edm": PhysicsModel(
        "combustion.edm",
        dependencies=("thermo.heRhoThermo",),
        derived_tabs=("combustion",),
        run_constraints=("combustion_inputs_required",),
        title="Combustion", model_label="Eddy dissipation model",
        description="Combustion model and reaction dictionaries.",
        file_refs=(("constant/combustionProperties", "combustion", "native", True),
                   ("constant/chemistryProperties", "chemistry", "native", True),
                   ("constant/reactions", "reaction-mechanism", "native", True)),
    ),
    "radiation.fvDOM": PhysicsModel(
        "radiation.fvDOM",
        dependencies=("thermo.heRhoThermo",),
        derived_tabs=("radiation",),
        title="Radiation", model_label="fvDOM radiation",
        description="Radiation transport and boundary radiation properties.",
        file_refs=(("constant/radiationProperties", "radiation", "native", True),
                   ("constant/boundaryRadiationProperties", "boundary-radiation", "native", True)),
    ),
    "pyrolysis.reactingOneDim": PhysicsModel(
        "pyrolysis.reactingOneDim",
        dependencies=("thermo.heRhoThermo", "combustion.edm"),
        derived_tabs=("pyrolysis", "materials"),
        run_constraints=("pyrolysis_regions_required",),
        title="Pyrolysis", model_label="Reacting one-dimensional pyrolysis",
        description="Solid-region pyrolysis and coupled material inputs.",
        file_refs=(("constant/pyrolysisZones", "pyrolysis", "native", True),
                   ("constant/thermophysicalProperties", "solid-thermo", "native", True)),
    ),
    "spray.coneInjection": PhysicsModel(
        "spray.coneInjection",
        dependencies=("thermo.heRhoThermo",),
        derived_tabs=("spray",),
        run_constraints=("spray_inputs_required",),
        title="Spray", model_label="Cone injection spray",
        description="Lagrangian spray injection and parcel properties.",
        file_refs=(("constant/reactingCloud1Properties", "spray", "native", True),),
    ),
    "surfaceFilm.thermoSurfaceFilm": PhysicsModel(
        "surfaceFilm.thermoSurfaceFilm",
        dependencies=("thermo.heRhoThermo",),
        derived_tabs=("surfaceFilm",),
        run_constraints=("surface_film_region_required",),
        title="Surface film", model_label="Thermo surface film",
        description="Thermal surface-film region and receiver-wall coupling.",
        file_refs=(("constant/surfaceFilmProperties", "surface-film", "native", True),),
    ),
}


_ALIASES = {
    "newtonian": "transport.newtonian",
    "transport:newtonian": "transport.newtonian",
    "transport.newtonian": "transport.newtonian",
    "koms": "turbulence.kOmegaSST",
    "komegasst": "turbulence.kOmegaSST",
    "turbulence:komegasst": "turbulence.kOmegaSST",
    "turbulence.komegasst": "turbulence.kOmegaSST",
    "laminar": "turbulence.laminar",
    "turbulence:laminar": "turbulence.laminar",
    "turbulence.laminar": "turbulence.laminar",
    "herhothermo": "thermo.heRhoThermo",
    "thermo:herhothermo": "thermo.heRhoThermo",
    "thermo.herhothermo": "thermo.heRhoThermo",
    "gravity": "buoyancy.gravity",
    "buoyancy:gravity": "buoyancy.gravity",
    "buoyancy.gravity": "buoyancy.gravity",
    "edm": "combustion.edm",
    "combustion:edm": "combustion.edm",
    "combustion.edm": "combustion.edm",
    "fvdom": "radiation.fvDOM",
    "radiation:fvdom": "radiation.fvDOM",
    "radiation.fvdom": "radiation.fvDOM",
    "reactingonedim": "pyrolysis.reactingOneDim",
    "reactingonedimff": "pyrolysis.reactingOneDim",
    "pyrolysis:reactingonedim": "pyrolysis.reactingOneDim",
    "pyrolysis.reactingonedim": "pyrolysis.reactingOneDim",
    "coneinjection": "spray.coneInjection",
    "spray:coneinjection": "spray.coneInjection",
    "spray.coneinjection": "spray.coneInjection",
    "thermosurfacefilm": "surfaceFilm.thermoSurfaceFilm",
    "surfacefilm:thermosurfacefilm": "surfaceFilm.thermoSurfaceFilm",
    "surfacefilm.thermosurfacefilm": "surfaceFilm.thermoSurfaceFilm",
}



def _key(value: object) -> str:
    return str(value).strip().casefold().replace("_", ":")


def normalize_model_id(value: object) -> str:
    """Return a stable known ID or a stable ``unknown.*`` review ID."""
    raw = str(value).strip()
    if not raw:
        return ""
    normalized = _ALIASES.get(_key(raw))
    if normalized:
        return normalized
    if raw in MODEL_DEFINITIONS:
        return raw
    if re.fullmatch(r'unknown\.[a-z0-9]+(?:-[a-z0-9]+)*', raw):
        return raw
    slug = re.sub(r"[^A-Za-z0-9]+", "-", raw).strip("-").lower() or "model"
    return f"unknown.{slug}"


def recommended_models(application: str) -> list[str]:
    return {
        "simpleFoam": ["transport.newtonian", "turbulence.kOmegaSST"],
        "pimpleFoam": ["transport.newtonian", "turbulence.laminar"],
        "buoyantPimpleFoam": [
            "transport.newtonian", "thermo.heRhoThermo", "buoyancy.gravity",
        ],
        "fireFoam": [
            "transport.newtonian", "thermo.heRhoThermo", "combustion.edm",
            "radiation.fvDOM",
        ],
    }.get(application, [])


def resolve_physics_models(
    enabled_models: Iterable[object] = (),
    *,
    settings: Mapping[str, Any] | None = None,
    auto_recommended: Iterable[object] = (),
) -> dict[str, Any]:
    """Resolve dependencies and conflicts without mutating the selection."""
    enabled = sorted(dict.fromkeys(filter(None, (normalize_model_id(item) for item in enabled_models))))
    recommended = sorted(dict.fromkeys(filter(None, (normalize_model_id(item) for item in auto_recommended))))
    effective: list[str] = []
    dependencies: list[dict[str, str]] = []
    unknown: list[str] = []

    def add(model_id: str, *, requested_by: str | None = None) -> None:
        if model_id in effective:
            return
        definition = MODEL_DEFINITIONS.get(model_id)
        if definition is None:
            effective.append(model_id)
            unknown.append(model_id)
            return
        for dependency in definition.dependencies:
            add(dependency, requested_by=model_id)
            dependencies.append({"model": model_id, "requires": dependency})
        effective.append(model_id)

    for model_id in enabled:
        add(model_id)

    conflicts: list[dict[str, str]] = []
    for model_id in effective:
        definition = MODEL_DEFINITIONS.get(model_id)
        if definition is None:
            continue
        for other in definition.conflicts:
            if other in effective and model_id < other:
                conflicts.append({"model": model_id, "conflictsWith": other})

    tabs: list[str] = []
    constraints: list[str] = []
    for model_id in effective:
        definition = MODEL_DEFINITIONS.get(model_id)
        if definition is None:
            continue
        tabs.extend(definition.derived_tabs)
        constraints.extend(definition.run_constraints)
    if unknown:
        constraints.append("unknown_physics_model_requires_review")
        tabs.append("physicsReview")

    return {
        "enabledModels": enabled,
        "settings": dict(settings or {}),
        "autoRecommended": recommended,
        "effectiveModels": list(dict.fromkeys(effective)),
        "dependencies": dependencies,
        "conflicts": conflicts,
        "derivedTabs": list(dict.fromkeys(tabs)),
        "runConstraints": list(dict.fromkeys(constraints)),
        "unknownModels": unknown,
        "needsReview": bool(unknown or conflicts),
    }


def physics_digest(value: Mapping[str, Any]) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


# Short compatibility alias for callers that use the noun form.
resolve_physics = resolve_physics_models
