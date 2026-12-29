"""OpenFOAM boundary generation for patch-delivered gaseous fire sources."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, Field, model_validator


class SourceTimePoint(BaseModel):
    time: float = Field(..., ge=0)
    target_hrr: float | None = Field(None, ge=0)
    fuel_mass_flow_rate: float | None = Field(None, ge=0)
    velocity: tuple[float, float, float] | None = None
    temperature: float | None = Field(None, ge=200, le=4000)
    mass_fractions: dict[str, float] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_point(self):
        flow_values = (
            self.target_hrr,
            self.fuel_mass_flow_rate,
            self.velocity,
        )
        if sum(value is not None for value in flow_values) != 1:
            raise ValueError(
                "each source time point requires exactly one of target_hrr, "
                "fuel_mass_flow_rate, or velocity"
            )
        for species, fraction in self.mass_fractions.items():
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", species):
                raise ValueError(f"invalid OpenFOAM species field {species!r}")
            if not 0 <= fraction <= 1:
                raise ValueError(f"mass fraction for {species} must be between 0 and 1")
        if self.mass_fractions and abs(sum(self.mass_fractions.values()) - 1) > 1e-6:
            raise ValueError("time-point mass fractions must sum to 1")
        return self


class SurfacePatchSelection(BaseModel):
    parent_patch: str = Field(..., pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    center: tuple[float, float, float]
    normal: tuple[float, float, float] = Field(
        (0.0, 0.0, 1.0),
        description=(
            "Patch-selection axis and expected inward jet direction before the "
            "mesh patch exists; resolved inlet flow follows the mesh inward normal"
        ),
    )
    radius: float = Field(..., gt=0)
    half_thickness: float = Field(0.01, gt=0)

    @model_validator(mode="after")
    def validate_normal(self):
        if sum(value * value for value in self.normal) <= 1.0e-20:
            raise ValueError("surface patch selection normal must be non-zero")
        return self


class BurnerSourceConfig(BaseModel):
    name: str = Field(..., pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    enabled: bool = True
    source_mode: Literal["fuel", "prescribed_heat"] = "fuel"
    delivery_mode: Literal["volume", "surface_patch"] = "surface_patch"
    patch_name: str | None = Field(None, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    patch_creation: SurfacePatchSelection | None = None
    shape: Literal["sphere", "box"] = "sphere"
    position: tuple[float, float, float] = (0.0, 0.0, 0.2)
    radius: float = Field(0.15, gt=0)
    box_min: tuple[float, float, float] | None = None
    box_max: tuple[float, float, float] | None = None
    start_time: float = Field(0.0, ge=0)
    duration: float = Field(1000.0, gt=0)
    target_hrr: float | None = Field(None, gt=0)
    fuel_species: Literal["CH4", "C3H8", "C3H6"] = "CH4"
    heat_of_combustion: float | None = Field(None, gt=0)
    fuel_mass_flow_rate: float | None = Field(None, gt=0)
    inlet_temperature: float = Field(293.15, ge=200, le=4000)
    time_series: list[SourceTimePoint] = Field(default_factory=list, max_length=10_000)
    profile_storage: Literal["inline_table", "csv_file"] = "inline_table"
    pilot_power: float = Field(0.0, ge=0)
    parameter_status: Literal[
        "source_backed", "user_supplied", "illustrative_default", "unknown"
    ] = "unknown"
    profile_id: str = Field("", max_length=200)
    profile_provenance: str = Field("", max_length=1000)
    note: str = Field("", max_length=1000)

    @model_validator(mode="after")
    def validate_source(self):
        if self.delivery_mode != "surface_patch":
            if self.time_series:
                raise ValueError(
                    "time_series currently requires delivery_mode='surface_patch'"
                )
            if self.patch_creation is not None:
                raise ValueError("patch_creation requires delivery_mode='surface_patch'")
        else:
            if self.source_mode != "fuel":
                raise ValueError("surface_patch delivery requires source_mode='fuel'")
            if not self.patch_name:
                raise ValueError("surface_patch delivery requires patch_name")
            if self.pilot_power > 0:
                raise ValueError(
                    "surface_patch delivery cannot use a volumetric pilot_power; "
                    "set pilot_power=0 and use inlet_temperature or a separate ignitor"
                )
        if self.source_mode == "prescribed_heat" and self.target_hrr is None:
            raise ValueError("prescribed_heat source requires target_hrr")
        if self.source_mode == "fuel" and not self.time_series:
            if self.fuel_mass_flow_rate is None and (
                self.target_hrr is None or self.heat_of_combustion is None
            ):
                raise ValueError(
                    "fuel source requires fuel_mass_flow_rate, or both target_hrr "
                    "and heat_of_combustion"
                )
        if self.time_series:
            times = [point.time for point in self.time_series]
            if len(times) < 2:
                raise ValueError("time_series requires at least two points")
            if any(right <= left for left, right in zip(times, times[1:])):
                raise ValueError("time_series times must be strictly increasing")
            flow_basis = [_time_point_flow_basis(point) for point in self.time_series]
            if len(set(flow_basis)) != 1:
                raise ValueError("all time_series points must use the same flow quantity")
            if flow_basis[0] == "target_hrr" and self.heat_of_combustion is None:
                raise ValueError(
                    "target_hrr time series requires heat_of_combustion"
                )
            uses_temperature = [point.temperature is not None for point in self.time_series]
            if any(uses_temperature) and not all(uses_temperature):
                raise ValueError("temperature must be provided at every time_series point")
            uses_composition = [bool(point.mass_fractions) for point in self.time_series]
            if any(uses_composition) and not all(uses_composition):
                raise ValueError("mass_fractions must be provided at every time_series point")
            if all(uses_composition):
                species_sets = [set(point.mass_fractions) for point in self.time_series]
                if any(species != species_sets[0] for species in species_sets[1:]):
                    raise ValueError(
                        "mass_fractions must use the same species at every time point"
                    )
        return self


class SurfaceFuelSource(Protocol):
    name: str
    patch_name: str | None
    fuel_species: str
    inlet_temperature: float
    start_time: float
    duration: float
    fuel_mass_flow_rate: float | None
    target_hrr: float | None
    heat_of_combustion: float | None
    time_series: list[SourceTimePoint]
    profile_storage: str


def effective_mass_flow(source: SurfaceFuelSource) -> float:
    if source.fuel_mass_flow_rate is not None:
        return source.fuel_mass_flow_rate
    if source.target_hrr is None or source.heat_of_combustion is None:
        raise ValueError(
            f"{source.name}: mass flow requires target_hrr and heat_of_combustion"
        )
    return source.target_hrr / source.heat_of_combustion


def apply_surface_fuel_sources(
    case: Path,
    sources: list[SurfaceFuelSource],
) -> list[dict]:
    profile_dir = case / "constant" / "prepFoamProfiles"
    if profile_dir.is_dir():
        for path in profile_dir.glob("*.csv"):
            path.unlink()
    if not sources:
        return []
    patch_names = [source.patch_name for source in sources]
    duplicate = next(
        (name for name in patch_names if patch_names.count(name) > 1),
        None,
    )
    if duplicate:
        raise ValueError(f"multiple surface sources target patch {duplicate!r}")

    boundary = case / "constant" / "polyMesh" / "boundary"
    if not boundary.is_file():
        raise ValueError("surface fuel sources require constant/polyMesh/boundary")
    available = set(boundary_patch_names(boundary))
    missing = [source.patch_name for source in sources if source.patch_name not in available]
    if missing:
        raise ValueError(
            "surface fuel source patch(es) missing from mesh: " + ", ".join(missing)
        )

    records = []
    for source in sources:
        patch = source.patch_name
        if patch is None:
            raise ValueError(f"{source.name}: patch_name is required")
        fuel_field = case / "0" / source.fuel_species
        if not fuel_field.is_file():
            raise ValueError(
                f"{source.name}: fuel species field 0/{source.fuel_species} is missing; "
                "select chemistry that contains the requested fuel"
            )
        set_boundary_patch_type(boundary, patch, "patch")
        mass_flow = (
            effective_mass_flow(source)
            if not source.time_series
            else _initial_profile_mass_flow(source)
        )
        _write_surface_field_bcs(case, patch=patch, source=source)
        records.append(
            {
                "name": source.name,
                "patch_name": patch,
                "fuel_species": source.fuel_species,
                "mass_flow_rate": mass_flow,
                "inlet_temperature": source.inlet_temperature,
                "time_points": (
                    len(source.time_series)
                    if source.time_series
                    else len(_scheduled_mass_flow(source))
                ),
                "profile_storage": source.profile_storage,
                "profile_flow_basis": (
                    _time_point_flow_basis(source.time_series[0])
                    if source.time_series
                    else "scheduled_mass_flow"
                ),
            }
        )
    return records


def boundary_patch_names(path: Path) -> list[str]:
    text = path.read_text(errors="replace")
    return [
        match.group(1)
        for match in re.finditer(
            r"^\s{4}([A-Za-z_][A-Za-z0-9_]*)\s*\n\s*\{",
            text,
            flags=re.MULTILINE,
        )
    ]


def set_boundary_patch_type(path: Path, patch: str, patch_type: str) -> None:
    text = path.read_bytes().decode("latin-1")
    start, end = _named_block_span(text, patch)
    block = text[start:end]
    updated, count = re.subn(
        r"(^\s*type\s+)[^;]+;",
        rf"\g<1>{patch_type};",
        block,
        count=1,
        flags=re.MULTILINE,
    )
    if count != 1:
        raise ValueError(f"patch {patch!r} has no type entry in {path}")
    updated = re.sub(
        r"(^\s*physicalType\s+)[^;]+;",
        rf"\g<1>{patch_type};",
        updated,
        count=1,
        flags=re.MULTILINE,
    )
    updated = re.sub(
        r"(^\s*inGroups\s+)\d+\s*\([^)]*\);",
        rf"\g<1>1({patch_type});",
        updated,
        count=1,
        flags=re.MULTILINE,
    )
    path.write_bytes((text[:start] + updated + text[end:]).encode("latin-1"))


def replace_patch_field(path: Path, patch: str, body: str) -> None:
    if not path.is_file():
        return
    text = path.read_bytes().decode("latin-1")
    start, end = _named_block_span(text, patch)
    opening = text.find("{", start, end)
    closing = end - 1
    indent = " " * 8
    formatted = "\n".join(
        f"{indent}{line}" if line else ""
        for line in body.strip().splitlines()
    )
    replacement = text[start : opening + 1] + "\n" + formatted + "\n    }"
    path.write_bytes((text[:start] + replacement + text[end:]).encode("latin-1"))


def _write_surface_field_bcs(
    case: Path,
    *,
    patch: str,
    source: SurfaceFuelSource,
) -> None:
    zero = case / "0"
    fuel_species = source.fuel_species
    velocity_body = _velocity_boundary(case, source)
    temperature_body = _temperature_boundary(case, source)
    fields = {
        "U": velocity_body,
        "T": temperature_body,
        fuel_species: (
            "type            totalFlowRateAdvectiveDiffusive;\n"
            "value           uniform 1;"
        ),
        "O2": "type            fixedValue;\nvalue           uniform 0;",
        "Ydefault": "type            fixedValue;\nvalue           uniform 0;",
        "N2": "type            calculated;\nvalue           uniform 0;",
        "k": "type            fixedValue;\nvalue           uniform 1e-5;",
        "nut": "type            zeroGradient;",
        "alphat": "type            zeroGradient;",
        "p": "type            calculated;\nvalue           $internalField;",
        "p_rgh": "type            fixedFluxPressure;\nvalue           $internalField;",
        "ph_rgh": "type            fixedFluxPressure;\nvalue           $internalField;",
    }

    if source.time_series and source.time_series[0].mass_fractions:
        profiled_species = set(source.time_series[0].mass_fractions)
        missing = [name for name in profiled_species if not (zero / name).is_file()]
        if missing:
            raise ValueError(
                f"{source.name}: profiled species field(s) missing: {', '.join(sorted(missing))}"
            )
        for species in profiled_species:
            values = [
                (point.time, point.mass_fractions[species])
                for point in source.time_series
            ]
            fields[species] = _uniform_profile(
                case,
                source,
                field_name=species,
                values=values,
            )
        for species in ("CH4", "C3H8", "C3H6", "O2", "N2", "CO2", "H2O"):
            if species not in profiled_species and (zero / species).is_file():
                fields[species] = (
                    "type            fixedValue;\n"
                    "value           uniform 0;"
                )
    for field, body in fields.items():
        replace_patch_field(zero / field, patch, body)

    for species in ("CH4", "C3H8", "C3H6", "CO2", "H2O"):
        if species == fuel_species or species in fields:
            continue
        replace_patch_field(
            zero / species,
            patch,
            "type            fixedValue;\nvalue           uniform 0;",
        )


def _named_block_span(text: str, name: str) -> tuple[int, int]:
    match = re.search(
        rf"^\s{{4}}{re.escape(name)}\s*$",
        text,
        flags=re.MULTILINE,
    )
    if not match:
        raise ValueError(f"patch {name!r} is missing")
    opening = text.find("{", match.end())
    if opening < 0:
        raise ValueError(f"patch {name!r} has no opening brace")
    depth = 0
    for index in range(opening, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return match.start(), index + 1
    raise ValueError(f"patch {name!r} has an unterminated block")


def _foam_number(value: float) -> str:
    return f"{value:.12g}"


def _time_point_flow_basis(point: SourceTimePoint) -> str:
    if point.target_hrr is not None:
        return "target_hrr"
    if point.fuel_mass_flow_rate is not None:
        return "fuel_mass_flow_rate"
    return "velocity"


def _initial_profile_mass_flow(source: SurfaceFuelSource) -> float | None:
    point = source.time_series[0]
    basis = _time_point_flow_basis(point)
    if basis == "fuel_mass_flow_rate":
        return point.fuel_mass_flow_rate
    if basis == "target_hrr":
        if source.heat_of_combustion is None:
            raise ValueError(
                f"{source.name}: target_hrr profile requires heat_of_combustion"
            )
        return point.target_hrr / source.heat_of_combustion
    return None


def _velocity_boundary(case: Path, source: SurfaceFuelSource) -> str:
    if not source.time_series:
        return (
            "type            flowRateInletVelocity;\n"
            + _function1_profile(
                case,
                source,
                entry_name="massFlowRate",
                field_name="massFlowRate",
                values=_scheduled_mass_flow(source),
            )
            + "\n"
            "rho             rho;\n"
            "value           uniform (0 0 0);"
        )
    basis = _time_point_flow_basis(source.time_series[0])
    if basis == "velocity":
        values = [(point.time, point.velocity) for point in source.time_series]
        return _uniform_profile(
            case,
            source,
            field_name="U",
            values=values,
            vector=True,
        )
    mass_flow_values = []
    for point in source.time_series:
        value = point.fuel_mass_flow_rate
        if basis == "target_hrr":
            if source.heat_of_combustion is None:
                raise ValueError(
                    f"{source.name}: target_hrr profile requires heat_of_combustion"
                )
            value = point.target_hrr / source.heat_of_combustion
        mass_flow_values.append((point.time, value))
    return (
        "type            flowRateInletVelocity;\n"
        + _function1_profile(
            case,
            source,
            entry_name="massFlowRate",
            field_name="massFlowRate",
            values=mass_flow_values,
        )
        + "\nrho             rho;\n"
        "value           uniform (0 0 0);"
    )


def _scheduled_mass_flow(source: SurfaceFuelSource) -> list[tuple[float, float]]:
    mass_flow = effective_mass_flow(source)
    start = source.start_time
    end = start + source.duration
    epsilon = max(1.0e-9, min(1.0e-6, source.duration * 1.0e-6))
    values: list[tuple[float, float]] = []
    if start > 0:
        values.extend(
            [
                (0.0, 0.0),
                (max(0.0, start - epsilon), 0.0),
                (start, mass_flow),
            ]
        )
    else:
        values.append((0.0, mass_flow))
    values.extend([(end, mass_flow), (end + epsilon, 0.0)])
    return _deduplicate_profile_times(values)


def _deduplicate_profile_times(
    values: list[tuple[float, float]],
) -> list[tuple[float, float]]:
    deduplicated: list[tuple[float, float]] = []
    for point in values:
        if deduplicated and point[0] == deduplicated[-1][0]:
            deduplicated[-1] = point
        else:
            deduplicated.append(point)
    return deduplicated


def _temperature_boundary(case: Path, source: SurfaceFuelSource) -> str:
    if not source.time_series or source.time_series[0].temperature is None:
        return (
            "type            fixedValue;\n"
            f"value           uniform {_foam_number(source.inlet_temperature)};"
        )
    return _uniform_profile(
        case,
        source,
        field_name="T",
        values=[(point.time, point.temperature) for point in source.time_series],
    )


def _uniform_profile(
    case: Path,
    source: SurfaceFuelSource,
    *,
    field_name: str,
    values: list[tuple[float, object]],
    vector: bool = False,
) -> str:
    return (
        "type            uniformFixedValue;\n"
        + _function1_profile(
            case,
            source,
            entry_name="uniformValue",
            field_name=field_name,
            values=values,
            vector=vector,
            dictionary_csv=True,
        )
    )


def _function1_profile(
    case: Path,
    source: SurfaceFuelSource,
    *,
    entry_name: str,
    field_name: str,
    values: list[tuple[float, object]],
    vector: bool = False,
    dictionary_csv: bool = False,
) -> str:
    if source.profile_storage == "inline_table":
        rows = "\n".join(
            f"    ({_foam_number(time)} {_foam_value(value)})"
            for time, value in values
        )
        return f"{entry_name:<16} table\n(\n{rows}\n);"

    profile_dir = case / "constant" / "prepFoamProfiles"
    profile_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{_foam_word(source.name)}_{_foam_word(field_name)}.csv"
    path = profile_dir / filename
    component_count = 3 if vector else 1
    header = "time," + ",".join(
        ("x", "y", "z") if vector else ("value",)
    )
    lines = [header]
    for time, value in values:
        components = value if vector else (value,)
        lines.append(
            ",".join(
                [_foam_number(time), *(_foam_number(float(item)) for item in components)]
            )
        )
    path.write_text("\n".join(lines) + "\n")
    columns = " ".join(str(index) for index in range(1, component_count + 1))
    coefficients = (
        "type            csvFile;\n"
        "nHeaderLine     1;\n"
        "refColumn       0;\n"
        f"componentColumns ({columns});\n"
        'separator       ",";\n'
        "mergeSeparators no;\n"
        f'file            "<constant>/prepFoamProfiles/{filename}";'
    )
    if dictionary_csv:
        indented = "\n".join(f"    {line}" for line in coefficients.splitlines())
        return f"{entry_name}\n{{\n{indented}\n}}"
    return f"{entry_name:<16} csvFile;\n" + "\n".join(
        line for line in coefficients.splitlines()[1:]
    )


def _foam_value(value: object) -> str:
    if isinstance(value, (tuple, list)):
        return "(" + " ".join(_foam_number(float(item)) for item in value) + ")"
    return _foam_number(float(value))


def _foam_word(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", value)
    return cleaned if cleaned and not cleaned[0].isdigit() else f"source_{cleaned}"
