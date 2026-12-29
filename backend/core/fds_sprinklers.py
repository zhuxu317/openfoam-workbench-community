from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field, model_validator

from core.fds_namelist import (
    number,
    numeric_tuple,
    optional_number,
    optional_numeric_tuple,
    parse_namelists,
)


class FDSSprinklerDefinition(BaseModel):
    device_id: str
    property_id: str
    position: tuple[float, float, float]
    response_time_index: float = Field(..., gt=0)
    activation_temperature: float = Field(..., gt=273.15)
    conduction_factor: float = Field(0.0, ge=0)
    flow_rate_lpm: float | None = Field(None, gt=0)
    water_mass_flow_rate: float | None = Field(None, gt=0)
    injection_velocity: float | None = Field(None, gt=0)
    cone_inner_angle: float | None = Field(None, ge=0, lt=90)
    cone_outer_angle: float | None = Field(None, gt=0, lt=90)
    particle_id: str | None = None
    distribution: str | None = None
    volume_median_diameter: float | None = Field(None, gt=0)
    distribution_spread: float | None = Field(None, gt=0)
    droplet_min_diameter: float | None = Field(None, gt=0)
    droplet_max_diameter: float | None = Field(None, gt=0)
    warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_angles_and_diameters(self) -> "FDSSprinklerDefinition":
        if (
            self.cone_inner_angle is not None
            and self.cone_outer_angle is not None
            and self.cone_inner_angle >= self.cone_outer_angle
        ):
            raise ValueError("FDS SPRAY_ANGLE requires inner < outer")
        if (
            self.droplet_min_diameter is not None
            and self.droplet_max_diameter is not None
            and self.droplet_min_diameter >= self.droplet_max_diameter
        ):
            raise ValueError("FDS droplet minimum diameter must be below maximum")
        return self

    def prepfoam_patch(self) -> dict[str, Any]:
        patch: dict[str, Any] = {
            "name": _foam_word(self.device_id),
            "position": list(self.position),
            "direction": [0.0, 0.0, -1.0],
            "activation_mode": "rti_runtime",
            "response_time_index": self.response_time_index,
            "activation_temperature": self.activation_temperature,
            "ambient_temperature": 293.15,
            "conduction_factor": self.conduction_factor,
            "profile_provenance": (
                f"FDS PROP_ID={self.property_id}, DEVC ID={self.device_id}; "
                "FLOW_RATE interpreted in L/min and DIAMETER in micrometres"
            ),
        }
        optional = {
            "mass_flow_rate": self.water_mass_flow_rate,
            "injection_velocity": self.injection_velocity,
            "cone_inner_angle": self.cone_inner_angle,
            "cone_outer_angle": self.cone_outer_angle,
            "volume_median_diameter": self.volume_median_diameter,
            "distribution_spread": self.distribution_spread,
            "droplet_min_diameter": self.droplet_min_diameter,
            "droplet_max_diameter": self.droplet_max_diameter,
        }
        patch.update({key: value for key, value in optional.items() if value is not None})
        return patch


class FDSSprinklerImport(BaseModel):
    sprinklers: list[FDSSprinklerDefinition]
    warnings: list[str] = Field(default_factory=list)


def extract_fds_sprinklers(source: str) -> FDSSprinklerImport:
    records = parse_namelists(source)
    properties = {
        str(record.get("ID")): record
        for name, record in records
        if name == "PROP" and record.get("ID")
    }
    particles = {
        str(record.get("ID")): record
        for name, record in records
        if name == "PART" and record.get("ID")
    }
    devices = [record for name, record in records if name == "DEVC"]

    definitions: list[FDSSprinklerDefinition] = []
    warnings: list[str] = []
    for device in devices:
        property_id = str(device.get("PROP_ID", ""))
        prop = properties.get(property_id)
        if not prop or "RTI" not in prop or "ACTIVATION_TEMPERATURE" not in prop:
            continue
        xyz = numeric_tuple(device.get("XYZ"), 3, "DEVC XYZ")
        device_id = str(device.get("ID") or f"sprinkler_{len(definitions) + 1}")
        activation_celsius = number(prop["ACTIVATION_TEMPERATURE"], "ACTIVATION_TEMPERATURE")
        flow_lpm = optional_number(prop.get("FLOW_RATE"), "FLOW_RATE")
        spray_angle = optional_numeric_tuple(prop.get("SPRAY_ANGLE"), 2, "SPRAY_ANGLE")
        particle_id = str(prop["PART_ID"]) if prop.get("PART_ID") else None
        particle = particles.get(particle_id, {}) if particle_id else {}

        item_warnings: list[str] = []
        if flow_lpm is None:
            item_warnings.append("FDS PROP has no FLOW_RATE; prepFoam mass flow remains unset")
        if not particle_id:
            item_warnings.append("FDS PROP has no PART_ID; droplet distribution remains unset")

        diameter_um = optional_number(particle.get("DIAMETER"), "DIAMETER")
        minimum_um = optional_number(
            particle.get("MINIMUM_DIAMETER"), "MINIMUM_DIAMETER"
        )
        maximum_um = optional_number(
            particle.get("MAXIMUM_DIAMETER"), "MAXIMUM_DIAMETER"
        )
        if diameter_um is not None and (minimum_um is None or maximum_um is None):
            item_warnings.append(
                "FDS PART does not specify both MINIMUM_DIAMETER and MAXIMUM_DIAMETER; "
                "the imported Dv50 is preserved but prepFoam must obtain explicit numerical truncation"
            )

        definitions.append(FDSSprinklerDefinition(
            device_id=device_id,
            property_id=property_id,
            position=xyz,
            response_time_index=number(prop["RTI"], "RTI"),
            activation_temperature=activation_celsius + 273.15,
            conduction_factor=optional_number(prop.get("C_FACTOR"), "C_FACTOR") or 0.0,
            flow_rate_lpm=flow_lpm,
            water_mass_flow_rate=flow_lpm / 60.0 if flow_lpm is not None else None,
            injection_velocity=optional_number(
                prop.get("PARTICLE_VELOCITY"), "PARTICLE_VELOCITY"
            ),
            cone_inner_angle=spray_angle[0] if spray_angle else None,
            cone_outer_angle=spray_angle[1] if spray_angle else None,
            particle_id=particle_id,
            distribution=str(particle["DISTRIBUTION"]) if particle.get("DISTRIBUTION") else None,
            volume_median_diameter=diameter_um * 1e-6 if diameter_um is not None else None,
            distribution_spread=optional_number(particle.get("GAMMA_D"), "GAMMA_D"),
            droplet_min_diameter=minimum_um * 1e-6 if minimum_um is not None else None,
            droplet_max_diameter=maximum_um * 1e-6 if maximum_um is not None else None,
            warnings=item_warnings,
        ))

    if not definitions:
        warnings.append(
            "No DEVC linked to a PROP containing both RTI and ACTIVATION_TEMPERATURE was found"
        )
    return FDSSprinklerImport(sprinklers=definitions, warnings=warnings)


def _foam_word(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", value).strip("_") or "sprinkler"
    return cleaned if cleaned[0].isalpha() else f"sprinkler_{cleaned}"
