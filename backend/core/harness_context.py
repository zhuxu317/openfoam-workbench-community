"""Stage-scoped harness selection and mesh policy for AI Freeform Cases."""

from __future__ import annotations

import json
import hashlib
import math
import os
import re
import tempfile
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from pydantic import ValidationError

from core.config import PROJECT_ROOT
from core.harness_schema import ConfigurationHarness, HarnessDefinition, STAGES


HARNESS_ROOT = PROJECT_ROOT / "harness"
SELECTION_PATH = Path(".prepfoam/harness-context.json")
VALID_STAGES = STAGES


class HarnessError(HTTPException):
    def __init__(self, code: str, message: str, *, status: int = 409, **context):
        super().__init__(status, {"stage": "harness", "code": code, "message": message, **context})


def definition_hash(value: dict) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def configuration_harness_inventory() -> tuple[list[dict], list[dict]]:
    rows, diagnostics, identifiers = [], [], set()
    for path in sorted(HARNESS_ROOT.glob("*/configuration_rules.json")):
        relative = path.relative_to(HARNESS_ROOT).as_posix()
        try:
            if path.is_symlink() or path.parent.is_symlink() or not path.is_file() or path.stat().st_size > 512 * 1024:
                raise ValueError("Rule packs must be bounded regular files inside the Harness root")
            row = ConfigurationHarness.model_validate_json(path.read_bytes()).model_dump(mode="json")
            if row["harness_id"] in identifiers:
                raise ValueError("Duplicate configuration Harness ID")
            identifiers.add(row["harness_id"])
            rows.append(row)
        except (OSError, ValueError) as exc:
            diagnostics.append({"code": "invalid_configuration_rules", "file": relative, "message": str(exc)})
    return rows, diagnostics


def _rule_observation(context: dict, field: str) -> tuple[Any, str | None, str | None]:
    current = context
    for key in field.split("."):
        if not isinstance(current, dict) or key not in current:
            return None, None, None
        current = current[key]
    if isinstance(current, dict) and "status" in current and "value" in current:
        return (None if current["status"] == "unknown" else current["value"],
                current.get("unit"), current["status"])
    return current, None, None


def compose_configuration_rules(packs: list[dict], context: dict) -> dict:
    """Evaluate data-only checks. Never supply a missing physical value or save a Case."""
    active, pending, findings, provenance, seen = [], [], [], [], set()
    for value in sorted(packs, key=lambda row: row["harness_id"]):
        pack = ConfigurationHarness.model_validate(value).model_dump(mode="json")
        provenance.append({"harness_id": pack["harness_id"], "version": pack["version"],
                           "definition_hash": definition_hash(pack)})
        for rule in sorted(pack["rules"], key=lambda row: row["rule_id"]):
            if rule["rule_id"] in seen:
                raise HarnessError("duplicate_rule_id", "Rule identities must be globally unique.",
                                   status=422, rule_id=rule["rule_id"])
            seen.add(rule["rule_id"])
            unknown, mismatched = [], False
            for field, expected in rule["applies_when"].items():
                observed, _, _ = _rule_observation(context, field)
                if observed is None:
                    unknown.append(field)
                elif definition_hash(observed) != definition_hash(expected):
                    mismatched = True
            if mismatched:
                continue
            if unknown:
                pending.append({"rule_id": rule["rule_id"], "unknown_conditions": sorted(unknown)})
                continue
            active.append(rule)

    constraints = {}
    for rule in active:
        check = rule["check"]
        constraints.setdefault(check["field"], []).append(rule)
    conflicts = []
    for field, rules in sorted(constraints.items()):
        values, units = None, set()
        for rule in rules:
            check = rule["check"]
            if check["unit"]:
                units.add(check["unit"])
            if check["operation"] != "required":
                allowed = check["expected"] if check["operation"] == "one_of" else [check["expected"]]
                encoded = {definition_hash(item) for item in allowed}
                values = encoded if values is None else values & encoded
        if values == set() or len(units) > 1:
            conflicts.append({"code": "rule_conflict", "field": field,
                              "rule_ids": sorted(rule["rule_id"] for rule in rules),
                              "reason": "incompatible_units" if len(units) > 1 else "disjoint_constraints"})

    for rule in active:
        check = rule["check"]
        value, unit, origin = _rule_observation(context, check["field"])
        code = None
        if value is None or value == "" or value == [] or value == {}:
            code = "missing_input"
        elif check["unit"] and unit != check["unit"]:
            code = "unit_mismatch"
        elif check["operation"] == "equals" and definition_hash(value) != definition_hash(check["expected"]):
            code = "incompatible_value"
        elif check["operation"] == "one_of" and definition_hash(value) not in {
            definition_hash(item) for item in check["expected"]
        }:
            code = "unsupported_value"
        if code:
            findings.append({"rule_id": rule["rule_id"], "severity": rule["severity"], "code": code,
                             "field": check["field"], "observed": value, "observed_unit": unit,
                             "required_unit": check["unit"], "rationale": rule["rationale"],
                             "next_question": rule["question"], "evidence": rule["evidence"]})
        elif origin == "example":
            findings.append({"rule_id": rule["rule_id"], "severity": "info", "code": "example_input",
                             "field": check["field"], "observed": value,
                             "rationale": "An explicit illustrative value is not a validated physical input.",
                             "evidence": rule["evidence"]})
    return {"schema_version": 1, "harnesses": provenance,
            "active_rules": sorted(active, key=lambda row: row["rule_id"]),
            "pending_applicability": sorted(pending, key=lambda row: row["rule_id"]),
            "conflicts": conflicts, "findings": findings,
            "status": "conflict" if conflicts else "needs_input" if any(
                row["severity"] == "error" for row in findings) else "needs_clarification" if pending else "rules_satisfied",
            "runtime_validation": "not_checked", "qualified_to_run": False}


def _validate_definition(value: Any) -> dict:
    HarnessDefinition.model_validate(value)
    return deepcopy(value)


def harness_inventory() -> tuple[list[dict], list[dict]]:
    rows, diagnostics = [], []
    identifiers = set()
    for path in sorted(HARNESS_ROOT.glob("*/workflow_harness.json")):
        relative = path.relative_to(HARNESS_ROOT).as_posix()
        try:
            if path.is_symlink() or path.parent.is_symlink() or not path.resolve().is_relative_to(HARNESS_ROOT.resolve()):
                raise ValueError("Harness paths must stay inside their configured root without symlinks")
            if path.stat().st_size > 512 * 1024:
                raise ValueError("Harness exceeds 512 KiB")
            value = _validate_definition(json.loads(path.read_text(encoding="utf-8")))
            if value["harness_id"] in identifiers:
                raise ValueError(f"duplicate harness_id: {value['harness_id']}")
            identifiers.add(value["harness_id"])
            rows.append(value)
        except (OSError, ValueError, ValidationError) as exc:
            diagnostics.append({"code": "invalid_harness", "file": relative, "message": str(exc)})
    return rows, diagnostics


def _load_harnesses() -> list[dict[str, Any]]:
    rows, diagnostics = harness_inventory()
    if diagnostics:
        raise HarnessError("invalid_harness_catalog", "Repair Harness data before selecting or upgrading.",
                           status=422, diagnostics=diagnostics)
    return rows


def available_harnesses(rows: list[dict] | None = None) -> list[dict[str, Any]]:
    return [
        {
            "harness_id": harness["harness_id"],
            "version": harness["version"],
            "definition_hash": definition_hash(harness),
            "title": harness.get("title", harness["harness_id"]),
            "case_type": harness.get("case_type"),
            "solver_profile": harness.get("solver_profile"),
            "capability_bundle": harness.get("capability_bundle"),
            "available_stages": list((harness.get("stages") or {}).keys()),
            "mesh_defaults": ((harness.get("stages") or {}).get("mesh") or {}).get(
                "engineering_review_defaults", {}
            ),
            "device_profiles": harness.get("device_profiles") or {},
        }
        for harness in (_load_harnesses() if rows is None else rows)
    ]


def _matches(text: str, terms: list[str]) -> list[str]:
    normalized = re.sub(r"\s+", " ", text.casefold())
    return [term for term in terms if term.casefold() in normalized]


def detect_harness(evidence: str, explicit_id: str | None = None) -> dict[str, Any] | None:
    harnesses = _load_harnesses()
    if explicit_id:
        selected = next((row for row in harnesses if row["harness_id"] == explicit_id), None)
        if selected is None:
            raise HarnessError("unknown_harness", "The requested Harness is not installed.",
                               status=404, harness_id=explicit_id)
        return selected
    ranked = []
    for harness in harnesses:
        detection = harness.get("detection") or {}
        matches = _matches(evidence, list(detection.get("terms") or []))
        if len(matches) >= int(detection.get("minimum_score", 1)):
            ranked.append((len(matches), matches, harness))
    score, matches, harness = max(ranked, default=(0, [], None), key=lambda row: row[0])
    if not harness or score < int((harness.get("detection") or {}).get("minimum_score", 1)):
        return None
    tied = [row[2]["harness_id"] for row in ranked if row[0] == score]
    if len(tied) > 1:
        raise HarnessError("ambiguous_harness", "Select one Harness explicitly.", candidates=tied)
    return {**harness, "detection_matches": matches, "detection_score": score}


def load_selection(case: Path) -> dict[str, Any] | None:
    path = case / SELECTION_PATH
    if not path.exists():
        return None
    try:
        if path.is_symlink() or not path.resolve().is_relative_to(case.resolve()) or path.stat().st_size > 1024 * 1024:
            raise ValueError("invalid Harness selection path or size")
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise HarnessError("invalid_harness_selection", "Cannot read the saved Harness selection.") from exc
    if not isinstance(value, dict) or not value.get("harness_id"):
        raise HarnessError("invalid_harness_selection", "Saved Harness selection must identify a Harness.")
    if value.get("schema_version") == 1:
        return {**value, "selection_status": "unversioned", "requires_confirmation": True}
    try:
        definition = _validate_definition(value["definition"])
        if (value.get("schema_version") != 2 or definition_hash(definition) != value["definition_hash"]
                or definition["harness_id"] != value["harness_id"]):
            raise ValueError("Harness snapshot hash or identity mismatch")
        compiled = _compile_definition(definition, value["active_stage"])
    except (KeyError, ValueError) as exc:
        raise HarnessError("invalid_harness_selection", "Saved Harness snapshot failed validation.") from exc
    value.update(compiled)
    value["selection_status"] = "pinned"
    return value


def clear_selection(case: Path, *, expected_hash: str | None = None) -> None:
    existing = load_selection(case)
    if expected_hash is not None and expected_hash != (existing or {}).get("definition_hash"):
        raise HarnessError("stale_harness_selection", "Reload the Case before clearing its Harness.")
    (case / SELECTION_PATH).unlink(missing_ok=True)


def _write_selection(case: Path, value: dict) -> None:
    path = case / SELECTION_PATH
    if path.is_symlink() or not path.parent.resolve().is_relative_to(case.resolve()):
        raise HarnessError("invalid_harness_selection", "Harness selection must stay inside the Case.")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".harness-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(value, stream, indent=2, ensure_ascii=False, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def activate_harness(
    case: Path,
    *,
    stage: str,
    evidence: str = "",
    explicit_id: str | None = None,
    refresh: bool = False,
    expected_hash: str | None = None,
) -> dict[str, Any] | None:
    if stage not in VALID_STAGES:
        raise ValueError(f"unsupported harness stage: {stage}")
    existing = load_selection(case)
    if expected_hash is not None and expected_hash != (existing or {}).get("definition_hash"):
        raise HarnessError("stale_harness_selection", "Reload the Case before changing its Harness.")
    if existing and not refresh:
        if explicit_id and explicit_id != existing["harness_id"]:
            raise HarnessError("harness_selection_conflict", "Select the new Harness before changing this Case.")
        if existing.get("requires_confirmation"):
            raise HarnessError("harness_confirmation_required", "Select a versioned Harness explicitly; the saved selection is unversioned.")
        selection = {**existing, **_compile_definition(existing["definition"], stage)}
        selection["updated_at"] = datetime.now(timezone.utc).isoformat()
        _write_selection(case, selection)
        return selection
    selected_id = explicit_id or (existing or {}).get("harness_id")
    harness = detect_harness(evidence, selected_id)
    if harness is None:
        return None
    # Detection observations are not part of the pinned, versioned definition.
    definition = {key: value for key, value in harness.items() if key not in {"detection_matches", "detection_score"}}
    selection = {
        **_compile_definition(definition, stage),
        "schema_version": 2,
        "selection_status": "pinned",
        "definition": definition,
        "detection": {
            "score": harness.get("detection_score", (existing or {}).get("detection", {}).get("score")),
            "matches": harness.get("detection_matches", (existing or {}).get("detection", {}).get("matches", [])),
            "method": "explicit" if explicit_id else "persisted" if existing else "evidence",
        },
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    _write_selection(case, selection)
    return selection


def stage_prompt(selection: dict[str, Any] | None) -> str:
    if not selection:
        return ""
    stage = selection.get("stage") or {}
    payload = {
        "harness_id": selection.get("harness_id"),
        "version": selection.get("version"),
        "definition_hash": selection.get("definition_hash"),
        "case_type": selection.get("case_type"),
        "active_stage": selection.get("active_stage"),
        "solver_profile": selection.get("solver_profile"),
        "capability_bundle": selection.get("capability_bundle"),
        "objective": stage.get("objective"),
        "rules": stage.get("rules", []),
        "required_parameters": stage.get("required_parameters", []),
        "engineering_review_defaults": stage.get("engineering_review_defaults", {}),
        "device_profiles": selection.get("device_profiles") or {},
        "non_defaults": selection.get("non_defaults", []),
    }
    return (
        "\n\n<ACTIVE_PREPFOAM_HARNESS>\n"
        + json.dumps(payload, indent=2, ensure_ascii=False)
        + "\n</ACTIVE_PREPFOAM_HARNESS>"
    )


def compile_harness_stage(harness_id: str | None, stage: str, *, case: Path | None = None) -> dict[str, Any] | None:
    if not harness_id or stage not in VALID_STAGES:
        return None
    if case is not None:
        saved = load_selection(case)
        if saved:
            if saved["harness_id"] != harness_id or saved.get("requires_confirmation"):
                raise HarnessError("harness_confirmation_required", "Confirm the Case Harness selection before proceeding.")
            return _compile_definition(saved["definition"], stage)
    harness = detect_harness("", harness_id)
    return _compile_definition(harness, stage)


def _compile_definition(harness: dict, stage: str) -> dict:
    if stage not in harness.get("stages", {}):
        raise HarnessError("unsupported_harness_stage", "The selected Harness does not define this stage.",
                           harness_id=harness["harness_id"], active_stage=stage)
    return deepcopy({
        "harness_id": harness["harness_id"],
        "version": harness["version"],
        "definition_hash": definition_hash(harness),
        "title": harness.get("title", harness["harness_id"]),
        "case_type": harness.get("case_type"),
        "active_stage": stage,
        "solver_profile": harness.get("solver_profile"),
        "capability_bundle": harness.get("capability_bundle"),
        "stage": (harness.get("stages") or {}).get(stage) or {},
        "available_stages": list((harness.get("stages") or {}).keys()),
        "non_defaults": list(harness.get("non_defaults") or []),
        "mesh_defaults": ((harness.get("stages") or {}).get("mesh") or {}).get(
            "engineering_review_defaults", {}
        ),
        "device_profiles": harness.get("device_profiles") or {},
    })


def surface_film_plan(
    case: Path,
    available_patches: list[str] | tuple[str, ...],
) -> dict[str, Any] | None:
    selection = load_selection(case)
    if selection and selection.get("requires_confirmation"):
        raise HarnessError("harness_confirmation_required", "Confirm a versioned Harness before preparing film.")
    profile = ((selection or {}).get("device_profiles") or {}).get("surface_film")
    if not isinstance(profile, dict):
        return None
    prefixes = tuple(
        str(value) for value in profile.get("receiver_patch_prefixes", []) if value
    )
    defaults = profile.get("defaults") or {}
    wetted_orientations = tuple(
        str(value) for value in defaults.get("wetted_orientations", []) if value
    )
    candidates = [
        str(name)
        for name in dict.fromkeys(available_patches)
        if name and not is_display_only_module(str(name))
        and (not prefixes or str(name).startswith(prefixes))
    ]
    directional_candidates = [
        name for name in candidates
        if any(
            re.search(rf"{re.escape(suffix)}(?=_|Region|Zone|$)", name)
            for suffix in wetted_orientations
        )
    ]
    patches = directional_candidates or candidates
    directional_carrier = bool(directional_candidates)
    return {
        "profile_id": profile.get("profile_id"),
        "label": profile.get("label"),
        "solver_profile": profile.get("solver_profile") or selection.get("solver_profile"),
        "patches": patches,
        "thickness": float(defaults.get("extrusion_thickness_m", 0.001)),
        "meshing_strategy": (
            defaults.get("meshing_strategy", "single_zone")
            if directional_carrier
            else defaults.get("fallback_meshing_strategy", "axis_split_no_downward")
        ),
        "conformal_meshing_strategy": defaults.get("conformal_meshing_strategy"),
        "carrier_patch_strategy": defaults.get("carrier_patch_strategy"),
        "wetted_orientations": list(wetted_orientations),
        "directional_carrier_patches": directional_carrier,
        "include_in_mesh_job": bool(defaults.get("include_in_mesh_job", False)),
        "required_fields": list(profile.get("required_fields") or []),
        "quality_requirements": dict(profile.get("quality_requirements") or {}),
        "solver_startup_regression": dict(profile.get("solver_startup_regression") or {}),
        "steps": list(profile.get("steps") or []),
        "tutorial_reference": profile.get("tutorial_reference"),
        "provenance": profile.get("provenance", ""),
    }


def is_display_only_module(name: str) -> bool:
    return name.startswith("Visual_")


def _union_bounds(modules: list[dict[str, Any]], predicate) -> tuple[list[float], list[float]] | None:
    selected = [row for row in modules if predicate(str(row.get("name", "")))]
    if not selected:
        return None
    lo = [min(float(row["bbox_min"][axis]) for row in selected) for axis in range(3)]
    hi = [max(float(row["bbox_max"][axis]) for row in selected) for axis in range(3)]
    return lo, hi


def _level_for_target(base: float, target: float) -> int:
    return max(1, min(6, int(math.ceil(math.log2(base / target))))) if base > target else 1


def apply_mesh_harness(
    case: Path,
    params: dict[str, Any],
    modules: list[dict[str, Any]],
    *,
    explicit_id: str | None = None,
    use_defaults: bool = True,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    selection = activate_harness(case, stage="mesh", explicit_id=explicit_id)
    if not selection:
        return params, None
    stage = selection.get("stage") or {}
    defaults = stage.get("engineering_review_defaults") or {}
    updated = dict(params)
    if use_defaults:
        updated.setdefault("mesh_strategy", defaults.get("mesh_strategy", "balanced"))
        updated.setdefault("check_mesh_mode", defaults.get("check_mesh_mode", "full"))
        updated.setdefault(
            "min_refinement_cells", int(defaults.get("min_refinement_cells", 100))
        )
        updated.setdefault(
            "n_cells_between_levels", int(defaults.get("n_cells_between_levels", 2))
        )
        if updated.get("surface_snap") is None:
            updated["surface_snap"] = bool(defaults.get("surface_snap", True))
        harness_backend = str(defaults.get("mesh_backend", "auto"))
        backend_policy = str(defaults.get("mesh_backend_policy", "default"))
        if backend_policy == "required":
            requested_backend = str(updated.get("mesh_backend") or "auto")
            updated["mesh_backend"] = harness_backend
            updated["mesh_backend_source"] = "harness_required"
            if requested_backend not in {"auto", harness_backend}:
                updated["mesh_backend_override"] = {
                    "requested": requested_backend,
                    "effective": harness_backend,
                    "reason": "active harness requires its tutorial-native mesh topology",
                }
        elif updated.get("mesh_backend") in (None, "auto"):
            updated["mesh_backend"] = harness_backend
            updated["mesh_backend_source"] = "harness"
        updated.setdefault(
            "conformal_contact_tolerance",
            float(defaults.get("conformal_contact_tolerance_m", 0.005)),
        )
    if updated.get("surface_snap") is None:
        updated["surface_snap"] = True
    base = float(updated.get("cell_size") or defaults.get("base_cell_size_m") or 0.2)
    surface_levels = dict(updated.get("surface_levels") or {})
    for module in modules:
        name = str(module.get("name", ""))
        if is_display_only_module(name):
            surface_levels.pop(name, None)
        elif name.startswith("Fuel_") and name not in surface_levels:
            surface_levels[name] = [2, 3]
        elif name and name not in surface_levels:
            surface_levels[name] = [2, 3]
    updated["surface_levels"] = surface_levels

    boxes = list(updated.get("refinement_boxes") or [])
    existing_names = {str(row.get("name")) for row in boxes}
    if use_defaults:
        for recipe in defaults.get("refinement_regions", []):
            if recipe["name"] in existing_names:
                continue
            prefixes = tuple(recipe["module_prefixes"])
            bounds = _union_bounds(modules, lambda name: name.startswith(prefixes))
            if bounds is None:
                continue
            lo, hi = bounds
            if recipe["mode"] == "padded_bounds":
                lower = [lo[a] - recipe.get("padding_min_m", [0, 0, 0])[a] for a in range(3)]
                upper = [hi[a] + recipe.get("padding_max_m", [0, 0, 0])[a] for a in range(3)]
                if recipe.get("lower_z_floor_m") is not None:
                    lower[2] = max(float(recipe["lower_z_floor_m"]), lower[2])
            else:
                centre = [(lo[a] + hi[a]) * 0.5 for a in range(2)]
                half = [max(recipe.get("minimum_half_width_m", 0),
                            (hi[a] - lo[a]) * recipe.get("half_width_fraction", 0)) for a in range(2)]
                lower = [centre[0] - half[0], centre[1] - half[1], hi[2]]
                upper = [centre[0] + half[0], centre[1] + half[1],
                         hi[2] + float(updated.get("pad_z_top", 2.0))]
            boxes.append({
                "name": recipe["name"], "min_corner": lower, "max_corner": upper,
                "level": _level_for_target(base, float(defaults[recipe["target_parameter"]]
                    if recipe.get("target_parameter") else recipe["target_m"])),
            })
    updated["refinement_boxes"] = boxes
    if "region_topology" in defaults:
        updated["region_topology"] = deepcopy(defaults["region_topology"])
    updated["harness"] = selection
    if selection.get("solver_profile"):
        updated["solver_profile"] = selection["solver_profile"]
    return updated, selection
