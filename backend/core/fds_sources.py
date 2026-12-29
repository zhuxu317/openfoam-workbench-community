from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from core.fds_namelist import number, optional_number, parse_namelists
from core.source_boundaries import BurnerSourceConfig, SourceTimePoint


class FDSSourceTimePoint(BaseModel):
    time: float = Field(..., ge=0)
    factor: float = Field(..., ge=0)
    fuel_mass_flow_rate: float | None = Field(None, ge=0)
    target_hrr: float | None = Field(None, ge=0)


class FDSSurfaceSourceDefinition(BaseModel):
    surface_id: str
    fuel_name: str
    fuel_species: Literal["CH4", "C3H8", "C3H6"] | None = None
    quantity: Literal["mass_flux", "mlrpua", "hrrpua"]
    base_value: float = Field(..., ge=0)
    surface_area: float = Field(..., gt=0)
    inlet_temperature: float | None = Field(None, ge=200, le=4000)
    heat_of_combustion: float | None = Field(None, gt=0)
    radiative_fraction: float | None = Field(None, ge=0, le=1)
    ramp_id: str | None = None
    time_series: list[FDSSourceTimePoint] = Field(default_factory=list)
    source_reference: str = ""
    warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_conversion(self) -> "FDSSurfaceSourceDefinition":
        if self.quantity == "hrrpua" and self.heat_of_combustion is None:
            self.warnings.append(
                "FDS source specifies HRRPUA but no explicit HEAT_OF_COMBUSTION; "
                "a FireFOAM fuel mass-flow boundary cannot be generated without it"
            )
        return self

    def prepfoam_source(self, *, name: str, patch_name: str) -> BurnerSourceConfig:
        if self.fuel_species is None:
            raise ValueError(
                f"FDS fuel {self.fuel_name!r} has no supported FireFOAM chemistry mapping"
            )
        if self.quantity == "hrrpua" and self.heat_of_combustion is None:
            raise ValueError(
                f"FDS surface {self.surface_id!r} needs an explicit heat of combustion"
            )
        source_points = []
        for point in self.time_series:
            values: dict[str, Any] = {"time": point.time}
            if point.fuel_mass_flow_rate is not None:
                values["fuel_mass_flow_rate"] = point.fuel_mass_flow_rate
            else:
                values["target_hrr"] = point.target_hrr
            if self.inlet_temperature is not None:
                values["temperature"] = self.inlet_temperature
            source_points.append(SourceTimePoint.model_validate(values))

        total_mass_flow = None
        target_hrr = None
        if self.quantity in {"mass_flux", "mlrpua"}:
            total_mass_flow = self.base_value * self.surface_area
        else:
            target_hrr = self.base_value * 1000.0 * self.surface_area
        note = (
            f"Imported from FDS SURF ID={self.surface_id}; area={self.surface_area:.12g} m2; "
            f"quantity={self.quantity}; reference={self.source_reference}"
        )
        return BurnerSourceConfig(
            name=name,
            source_mode="fuel",
            delivery_mode="surface_patch",
            patch_name=patch_name,
            start_time=0.0,
            duration=(
                self.time_series[-1].time
                if self.time_series and self.time_series[-1].time > 0
                else 1000.0
            ),
            target_hrr=target_hrr,
            fuel_species=self.fuel_species,
            heat_of_combustion=self.heat_of_combustion,
            fuel_mass_flow_rate=total_mass_flow,
            inlet_temperature=self.inlet_temperature or 293.15,
            time_series=source_points,
            pilot_power=0.0,
            note=note,
        )


class FDSSurfaceSourceImport(BaseModel):
    sources: list[FDSSurfaceSourceDefinition]
    warnings: list[str] = Field(default_factory=list)


def extract_fds_surface_sources(
    source: str,
    *,
    surface_areas: dict[str, float] | None = None,
    source_reference: str = "",
) -> FDSSurfaceSourceImport:
    records = parse_namelists(source)
    ramps: dict[str, list[tuple[float, float]]] = {}
    for name, record in records:
        if name != "RAMP" or not record.get("ID"):
            continue
        ramp_id = str(record["ID"])
        ramps.setdefault(ramp_id, []).append(
            (number(record.get("T"), "RAMP T"), number(record.get("F"), "RAMP F"))
        )
    for ramp_id, points in ramps.items():
        points.sort()
        if any(right[0] <= left[0] for left, right in zip(points, points[1:])):
            raise ValueError(f"FDS RAMP {ramp_id!r} times must be strictly increasing")

    reactions = [record for name, record in records if name == "REAC"]
    primary_reaction = reactions[0] if reactions else {}
    definitions: list[FDSSurfaceSourceDefinition] = []
    warnings: list[str] = []
    for name, record in records:
        if name != "SURF" or not record.get("ID"):
            continue
        quantity_key, quantity = _source_quantity(record)
        if quantity_key is None:
            continue
        surface_id = str(record["ID"])
        area = (surface_areas or {}).get(surface_id)
        if area is None:
            warnings.append(
                f"FDS SURF {surface_id!r} has no authoritative mapped area and was not imported"
            )
            continue
        fuel_name = str(
            _indexed(record, "SPEC_ID")
            or primary_reaction.get("FUEL")
            or ""
        )
        fuel_species = _fuel_species(fuel_name)
        heat_of_combustion = optional_number(
            primary_reaction.get("HEAT_OF_COMBUSTION"),
            "HEAT_OF_COMBUSTION",
        )
        if heat_of_combustion is not None:
            heat_of_combustion *= 1000.0
        ramp_fields = (
            ("RAMP_MF", "RAMP_Q")
            if quantity in {"mass_flux", "mlrpua"}
            else ("RAMP_Q",)
        )
        ramp_field = next((field for field in ramp_fields if record.get(field)), None)
        ramp_id = str(record[ramp_field]) if ramp_field else None
        factors = ramps.get(ramp_id, []) if ramp_id else []
        if ramp_id and not factors:
            raise ValueError(f"FDS SURF {surface_id!r} references missing RAMP {ramp_id!r}")
        base_value = number(record[quantity_key], quantity_key)
        time_points = []
        for time, factor in factors:
            if quantity in {"mass_flux", "mlrpua"}:
                time_points.append(FDSSourceTimePoint(
                    time=time,
                    factor=factor,
                    fuel_mass_flow_rate=base_value * area * factor,
                ))
            else:
                time_points.append(FDSSourceTimePoint(
                    time=time,
                    factor=factor,
                    target_hrr=base_value * 1000.0 * area * factor,
                ))
        item_warnings = []
        if fuel_species is None:
            item_warnings.append(
                f"FDS fuel {fuel_name!r} is not mapped to supported CH4/C3H8/C3H6 chemistry"
            )
        temperature_celsius = optional_number(record.get("TMP_FRONT"), "TMP_FRONT")
        definitions.append(FDSSurfaceSourceDefinition(
            surface_id=surface_id,
            fuel_name=fuel_name,
            fuel_species=fuel_species,
            quantity=quantity,
            base_value=base_value,
            surface_area=area,
            inlet_temperature=(
                temperature_celsius + 273.15
                if temperature_celsius is not None
                else None
            ),
            heat_of_combustion=heat_of_combustion,
            radiative_fraction=optional_number(
                primary_reaction.get("RADIATIVE_FRACTION"),
                "RADIATIVE_FRACTION",
            ),
            ramp_id=ramp_id,
            time_series=time_points,
            source_reference=source_reference,
            warnings=item_warnings,
        ))
    if not definitions:
        warnings.append("No FDS SURF with a mapped area and supported source quantity was found")
    return FDSSurfaceSourceImport(sources=definitions, warnings=warnings)


def _source_quantity(record: dict[str, Any]) -> tuple[str | None, str | None]:
    mass_flux_key = _indexed_key(record, "MASS_FLUX")
    if mass_flux_key:
        return mass_flux_key, "mass_flux"
    if "MLRPUA" in record:
        return "MLRPUA", "mlrpua"
    if "HRRPUA" in record:
        return "HRRPUA", "hrrpua"
    return None, None


def _indexed(record: dict[str, Any], name: str) -> Any:
    key = _indexed_key(record, name)
    return record.get(key) if key else None


def _indexed_key(record: dict[str, Any], name: str) -> str | None:
    return next(
        (key for key in record if key == name or re.fullmatch(rf"{name}\(\d+\)", key)),
        None,
    )


def _fuel_species(value: str) -> Literal["CH4", "C3H8", "C3H6"] | None:
    normalized = re.sub(r"[^A-Z0-9]", "", value.upper())
    if normalized in {"METHANE", "CH4", "NATURALGAS", "LNG"}:
        return "CH4"
    if normalized in {"PROPANE", "C3H8"}:
        return "C3H8"
    if normalized in {"PROPYLENE", "PROPENE", "C3H6"}:
        return "C3H6"
    return None
