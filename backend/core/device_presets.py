"""Load reviewable device data; equations and execution remain in application code."""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.actions import AddSprinklerAction
from core.config import PROJECT_ROOT
from core.harness_context import HarnessError, definition_hash


PRESETS_PATH = PROJECT_ROOT / "harness/common/sprinkler_presets.json"


class ArrayLayout(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    rows: int = Field(ge=1, le=20)
    columns: int = Field(ge=1, le=20)
    spacing_x: float = Field(gt=0)
    spacing_y: float = Field(gt=0)
    center_x: float
    center_y: float
    z: float | None
    ceiling_clearance_m: float = Field(ge=0)


class SprinklerPreset(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    label: str
    profile_id: str
    version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")
    classification: Literal["illustrative_preset"]
    reference_status: Literal["unverified_legacy_attribution"]
    reference: str
    provenance: str
    layout: ArrayLayout
    defaults: dict
    derivations: dict[str, str]

    @model_validator(mode="after")
    def validate_device(self):
        prohibited = {"kind", "type", "name", "position", "narration", "profile_id", "parameter_status", "profile_provenance"}
        ui_fields = {"enabled", "triggered_activation_time"}
        if set(self.defaults) - ((set(AddSprinklerAction.model_fields) - prohibited) | ui_fields):
            raise ValueError("Preset contains unsupported device fields")
        if type(self.defaults.get("enabled", True)) is not bool or self.defaults.get("triggered_activation_time") is not None:
            raise ValueError("Presets may enable a head but may not fabricate a runtime trigger")
        AddSprinklerAction.model_validate({"kind": "add_sprinkler", "name": "preset_validation",
                                           "position": [0, 0, 0], **self.defaults})
        definition_hash(self.defaults)
        return self


class PresetCollection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1]
    default_preset: str
    presets: list[SprinklerPreset]

    @model_validator(mode="after")
    def unique_ids(self):
        ids = [row.id for row in self.presets]
        if len(ids) != len(set(ids)) or self.default_preset not in ids:
            raise ValueError("Preset identifiers must be unique and include the default selection")
        return self


def load_device_presets(path: Path | None = None) -> dict:
    path = path or PRESETS_PATH
    try:
        if path.is_symlink() or path.stat().st_size > 128 * 1024:
            raise ValueError("Invalid preset path or size")
        value = json.loads(path.read_text(encoding="utf-8"))
        PresetCollection.model_validate(value)
        return {**value, "definition_hash": definition_hash(value)}
    except (OSError, ValueError) as exc:
        raise HarnessError("invalid_device_presets", "Repair the installed device preset data.",
                           status=422, diagnostics=str(exc)) from exc
