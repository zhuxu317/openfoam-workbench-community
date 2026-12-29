"""Read-only solver, physics and navigation catalog projections."""

from __future__ import annotations

from pathlib import Path

from core.case_navigation import build_case_navigation
from core.physics_models import MODEL_DEFINITIONS
from core.solver_context import case_solver_context, distribution_for_profile
from core.solvers import DEFAULT_FIRE_PROFILE, LEGACY_FIRE_PROFILE, SOLVERS


def solver_list_payload() -> dict:
    return {
        "default_fire_profile": LEGACY_FIRE_PROFILE,
        "legacy_fire_profile": LEGACY_FIRE_PROFILE,
        "solvers": [
            {
                "key": solver.key,
                "application": solver.application,
                "description": solver.description,
                "openfoam_version": solver.openfoam_version,
                "version": solver.openfoam_version,
                "distribution": distribution_for_profile(solver.key),
                "tags": list(solver.tags),
                "capabilities": list(solver.capabilities),
                "atomic_bundles": list(solver.atomic_bundles),
                "transient": solver.transient,
                "bootstrap_available": solver.bootstrap_tutorial_path is not None,
                "available": solver.available(),
                "default_for_fire": solver.default_for_fire,
                "default_end_time": solver.default_end_time,
                "default_delta_t": solver.default_delta_t,
                "default_write_interval": solver.default_write_interval,
                "default_max_co": solver.default_max_co,
                "default_max_di": solver.default_max_di,
                "default_max_delta_t": solver.default_max_delta_t,
            }
            for solver in SOLVERS if not solver.key.startswith('fm-')
        ],
    }


def physics_model_catalog_payload() -> dict:
    return {
        "schemaVersion": 2,
        "models": [
            {
                "modelId": model_id,
                "title": definition.title,
                "label": definition.model_label or model_id,
                "description": definition.description,
                "context": definition.context,
                "dependencies": list(definition.dependencies),
                "conflicts": list(definition.conflicts),
                "derivedTabs": list(definition.derived_tabs),
                "runConstraints": list(definition.run_constraints),
                "fileRefs": [
                    {"path": path, "role": role, "source": source, "editable": editable, "relatedModelId": model_id}
                    for path, role, source, editable in definition.file_refs
                ],
            }
            for model_id, definition in MODEL_DEFINITIONS.items()
        ],
    }


def solver_context_payload(case: Path) -> dict:
    return case_solver_context(case)


def navigation_payload(case: Path) -> dict:
    return build_case_navigation(case, solver_context_payload(case))
