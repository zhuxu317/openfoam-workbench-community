"""The editable Harness data boundary; no executable expressions or plugin loading."""

from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator


STAGES = {"geometry", "mesh", "physics", "acceptance", "boundary_labeling"}


class RefinementRecipe(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    mode: Literal["padded_bounds", "plume"]
    module_prefixes: list[str] = Field(min_length=1)
    target_m: float | None = Field(None, gt=0, allow_inf_nan=False)
    target_parameter: str | None = Field(None, pattern=r"^[a-z][a-z0-9_]*_m$")
    padding_min_m: list[float] = Field(default_factory=lambda: [0, 0, 0], min_length=3, max_length=3)
    padding_max_m: list[float] = Field(default_factory=lambda: [0, 0, 0], min_length=3, max_length=3)
    lower_z_floor_m: float | None = None
    minimum_half_width_m: float = Field(0, ge=0)
    half_width_fraction: float = Field(0, ge=0)

    @model_validator(mode="after")
    def positive_padding(self):
        if (self.target_m is None) == (self.target_parameter is None):
            raise ValueError("Refinement requires exactly one target_m or target_parameter")
        if any(value < 0 for value in (*self.padding_min_m, *self.padding_max_m)):
            raise ValueError("Refinement padding must be nonnegative")
        if any(not prefix for prefix in self.module_prefixes):
            raise ValueError("Refinement requires explicit module prefixes")
        return self


class HarnessDetection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    minimum_score: int = Field(1, ge=1)
    terms: list[str] = Field(default_factory=list)


class HarnessStage(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    objective: str
    rules: list[str] = Field(default_factory=list)
    required_parameters: list[str] = Field(default_factory=list)
    engineering_review_defaults: dict[str, Any] = Field(default_factory=dict)
    validation_reference_only: dict[str, Any] = Field(default_factory=dict)


class PlacementProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    profile_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    required_geometry: list[str]
    defaults: dict[str, Any]
    provenance: str = Field(min_length=1)


class HarnessDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: Literal[1]
    harness_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,79}$")
    version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")
    title: str = Field(min_length=1)
    case_type: str = Field(min_length=1)
    solver_profile: str | None = None
    capability_bundle: str | None = None
    detection: HarnessDetection = Field(default_factory=HarnessDetection)
    stages: dict[str, HarnessStage]
    device_profiles: dict[str, Any] = Field(default_factory=dict)
    non_defaults: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_data(self):
        if not self.stages or set(self.stages) - STAGES:
            raise ValueError("Harness requires supported, named stages")

        def finite(value):
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError("Harness numbers must be finite")
            if isinstance(value, dict):
                for item in value.values():
                    finite(item)
            elif isinstance(value, list):
                for item in value:
                    finite(item)

        finite(self.model_dump())
        for name in ("sprinkler", "ignitor"):
            if name in self.device_profiles:
                PlacementProfile.model_validate(self.device_profiles[name])
        for stage in self.stages.values():
            defaults = stage.engineering_review_defaults
            for recipe in defaults.get("refinement_regions", []):
                parsed = RefinementRecipe.model_validate(recipe)
                if parsed.target_parameter:
                    value = defaults.get(parsed.target_parameter)
                    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                        raise ValueError("Refinement target_parameter must identify a positive length")
            if defaults.get("mesh_backend", "snappy") not in {"snappy", "auto", "rack_conformal"}:
                raise ValueError("unsupported mesh backend")
            if defaults.get("mesh_backend_policy", "default") not in {"default", "required"}:
                raise ValueError("unsupported mesh backend policy")
            if "surface_snap" in defaults and type(defaults["surface_snap"]) is not bool:
                raise ValueError("surface_snap must be a JSON boolean")
            for key in ("min_refinement_cells", "n_cells_between_levels"):
                if key in defaults and (type(defaults[key]) is not int or defaults[key] < 0):
                    raise ValueError(f"{key} must be a nonnegative integer")
            for key in ("base_cell_size_m", "near_field_target_m", "plume_target_m"):
                if key in defaults and (isinstance(defaults[key], bool)
                        or not isinstance(defaults[key], (int, float)) or defaults[key] <= 0):
                    raise ValueError(f"{key} must be a positive length in metres")
        return self


class RuleEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["policy", "tutorial", "source", "test"]
    reference: str = Field(min_length=1, max_length=500)
    status: Literal["observed", "reviewed", "tested", "unverified"]
    location: str | None = Field(None, max_length=200)


class RuleCheck(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    operation: Literal["required", "equals", "one_of"]
    field: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_.]{0,159}$")
    expected: JsonValue = None
    unit: str | None = Field(None, max_length=64)

    @model_validator(mode="after")
    def operands(self):
        if self.operation == "required" and self.expected is not None:
            raise ValueError("Required inputs must not carry example/default values")
        if self.operation == "equals" and self.expected is None:
            raise ValueError("An equality rule needs an explicit expected value")
        if self.operation == "one_of" and (not isinstance(self.expected, list) or not self.expected):
            raise ValueError("one_of requires a nonempty list")
        return self


class ConfigurationRule(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    rule_id: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,79}$")
    layer: Literal["base", "physics", "solver", "scenario"]
    module: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,79}$")
    requirement: Literal["compatibility", "conditional", "advice"]
    severity: Literal["error", "warning", "info"]
    applies_when: dict[str, JsonValue] = Field(default_factory=dict, max_length=12)
    check: RuleCheck
    rationale: str = Field(min_length=1, max_length=1200)
    question: str = Field(min_length=1, max_length=400)
    evidence: list[RuleEvidence] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def portable_data(self):
        import re

        for field in self.applies_when:
            if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_.]{0,159}", field):
                raise ValueError("Conditions may address data fields only")
        def finite(value):
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError("Rule values must be finite")
            if isinstance(value, dict):
                for item in value.values():
                    finite(item)
            if isinstance(value, list):
                for item in value:
                    finite(item)
        finite(self.model_dump())
        return self


class ConfigurationHarness(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: Literal[1]
    harness_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,79}$")
    version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")
    rules: list[ConfigurationRule] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def unique_rules(self):
        ids = [rule.rule_id for rule in self.rules]
        if len(ids) != len(set(ids)):
            raise ValueError("Configuration rule IDs must be unique")
        return self


class IntentQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    field: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    question: str
    value_type: Literal["text", "boolean", "positive_number", "string_list", "choice"]
    choices: list[str] = Field(default_factory=list)
    unit: str | None = None
    required: bool = True


class PreparationProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    profile_id: str
    distribution: str
    version: str
    application: str
    adapter: str | None
    matches: dict[str, JsonValue]
    allowed_physics: list[str]
    required_libraries: list[str]
    reference_models: list[str] = Field(default_factory=list)
    reference_boundary_types: list[str] = Field(default_factory=list)
    rationale: str
    limitations: list[str]


class PreparationProfiles(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: Literal[1]
    version: str
    questions: list[IntentQuestion]
    profiles: list[PreparationProfile]

    @model_validator(mode="after")
    def identities(self):
        if len({row.field for row in self.questions}) != len(self.questions):
            raise ValueError("Intent question fields must be unique")
        if len({row.profile_id for row in self.profiles}) != len(self.profiles):
            raise ValueError("Preparation profile IDs must be unique")
        known = {row.field for row in self.questions}
        for profile in self.profiles:
            if set(profile.matches) - known or set(profile.allowed_physics) - known:
                raise ValueError("Profile conditions must refer to declared intent fields")
        return self
