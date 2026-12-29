from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from core.fds_namelist import number, parse_namelists
from core.source_boundaries import boundary_patch_names, replace_patch_field, set_boundary_patch_type


class ForcedFlowBoundary(BaseModel):
    name: str = Field(..., pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    patch_name: str = Field(..., pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    role: Literal["inlet", "outlet"]
    volume_flow_rate: float = Field(..., gt=0)
    temperature: float | None = Field(None, ge=200, le=4000)
    mass_fractions: dict[str, float] = Field(default_factory=dict)
    provenance: str = Field(..., min_length=1, max_length=2000)

    @model_validator(mode="after")
    def validate_composition(self) -> "ForcedFlowBoundary":
        for species, fraction in self.mass_fractions.items():
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", species):
                raise ValueError(f"invalid OpenFOAM species field {species!r}")
            if not 0 <= fraction <= 1:
                raise ValueError(f"mass fraction for {species} must be between 0 and 1")
        if self.mass_fractions and abs(sum(self.mass_fractions.values()) - 1) > 1e-6:
            raise ValueError("forced-flow inlet mass fractions must sum to 1")
        if self.role == "outlet" and (self.temperature is not None or self.mass_fractions):
            raise ValueError("outlet forced flow cannot prescribe inlet temperature or composition")
        return self


class PorousCellZone(BaseModel):
    name: str = Field(..., pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    cell_zone: str = Field(..., pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    darcy: tuple[float, float, float]
    forchheimer: tuple[float, float, float]
    e1: tuple[float, float, float] = (1.0, 0.0, 0.0)
    e2: tuple[float, float, float] = (0.0, 1.0, 0.0)
    provenance: str = Field(..., min_length=1, max_length=2000)

    @model_validator(mode="after")
    def validate_coefficients(self) -> "PorousCellZone":
        if any(value < 0 or not math.isfinite(value) for value in (*self.darcy, *self.forchheimer)):
            raise ValueError("Darcy and Forchheimer coefficients must be finite and non-negative")
        if not any(self.darcy) and not any(self.forchheimer):
            raise ValueError("porous cell zone requires non-zero resistance")
        if _norm(self.e1) < 1e-9 or _norm(self.e2) < 1e-9:
            raise ValueError("porous coordinate axes must be non-zero")
        if abs(_dot(self.e1, self.e2)) / (_norm(self.e1) * _norm(self.e2)) > 1e-6:
            raise ValueError("porous coordinate axes e1/e2 must be orthogonal")
        return self


class AirflowConfig(BaseModel):
    forced_boundaries: list[ForcedFlowBoundary] = Field(default_factory=list, max_length=100)
    porous_cell_zones: list[PorousCellZone] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def validate_targets(self) -> "AirflowConfig":
        patches = [item.patch_name for item in self.forced_boundaries]
        zones = [item.cell_zone for item in self.porous_cell_zones]
        if len(patches) != len(set(patches)):
            raise ValueError("each forced-flow patch may be configured only once")
        if len(zones) != len(set(zones)):
            raise ValueError("each porous cellZone may be configured only once")
        return self


class AxisAlignedCoordinateTransform(BaseModel):
    matrix: tuple[
        tuple[int, int, int],
        tuple[int, int, int],
        tuple[int, int, int],
    ]
    translation: tuple[float, float, float] = (0.0, 0.0, 0.0)
    provenance: str = Field(..., min_length=1, max_length=2000)

    @model_validator(mode="after")
    def validate_signed_permutation(self) -> "AxisAlignedCoordinateTransform":
        if any(value not in {-1, 0, 1} for row in self.matrix for value in row):
            raise ValueError("coordinate transform matrix entries must be -1, 0, or 1")
        if any(sum(value != 0 for value in row) != 1 for row in self.matrix):
            raise ValueError("each coordinate transform row must select exactly one source axis")
        if any(sum(self.matrix[row][column] != 0 for row in range(3)) != 1 for column in range(3)):
            raise ValueError("each source axis must be selected exactly once")
        if any(not math.isfinite(value) for value in self.translation):
            raise ValueError("coordinate transform translation must be finite")
        return self

    def point(self, value: tuple[float, float, float]) -> tuple[float, float, float]:
        return tuple(
            sum(self.matrix[row][column] * value[column] for column in range(3))
            + self.translation[row]
            for row in range(3)
        )  # type: ignore[return-value]

    def vector(self, value: tuple[float, float, float]) -> tuple[float, float, float]:
        return tuple(
            sum(self.matrix[row][column] * value[column] for column in range(3))
            for row in range(3)
        )  # type: ignore[return-value]

    def bounds(
        self,
        value: tuple[float, float, float, float, float, float],
    ) -> tuple[float, float, float, float, float, float]:
        corners = [
            self.point((x, y, z))
            for x in (value[0], value[1])
            for y in (value[2], value[3])
            for z in (value[4], value[5])
        ]
        return (
            min(point[0] for point in corners),
            max(point[0] for point in corners),
            min(point[1] for point in corners),
            max(point[1] for point in corners),
            min(point[2] for point in corners),
            max(point[2] for point in corners),
        )


class FDSFan(BaseModel):
    surface_id: str
    volume_flow_rate: float = Field(..., gt=0)
    vent_bounds: list[tuple[float, float, float, float, float, float]] = Field(default_factory=list)


class FDSScreen(BaseModel):
    particle_id: str
    surface_id: str
    free_area_fraction: float = Field(..., gt=0, le=1)
    orientation: tuple[float, float, float]
    surface_radius: float = Field(..., gt=0)
    resistance_length: float = Field(..., gt=0)
    permeability: float = Field(..., gt=0)
    drag_coefficient: float = Field(..., gt=0)
    darcy_per_m2: float = Field(..., gt=0)
    forchheimer_per_m: float = Field(..., gt=0)
    placement_bounds: list[tuple[float, float, float, float, float, float]] = Field(
        default_factory=list
    )

    def prepfoam_zone(
        self,
        *,
        name: str,
        cell_zone: str,
        zone_thickness: float,
        provenance: str,
    ) -> PorousCellZone:
        if zone_thickness <= 0:
            raise ValueError("zone_thickness must be positive")
        length_scale = self.resistance_length / zone_thickness
        normal = tuple(abs(value) for value in self.orientation)
        return PorousCellZone(
            name=name,
            cell_zone=cell_zone,
            darcy=tuple(self.darcy_per_m2 * length_scale * value for value in normal),
            forchheimer=tuple(self.forchheimer_per_m * length_scale * value for value in normal),
            provenance=(
                f"{provenance}; FDS SCREEN {self.particle_id}; "
                f"FDS resistance length={self.resistance_length:.12g} m; "
                f"OpenFOAM cellZone thickness={zone_thickness:.12g} m"
            ),
        )


class FDSLeak(BaseModel):
    id: str
    vent_id: str
    vent2_id: str
    area: float = Field(..., gt=0)
    vent_bounds: tuple[float, float, float, float, float, float] | None = None
    vent2_bounds: tuple[float, float, float, float, float, float] | None = None

    @property
    def resolved_endpoint_count(self) -> int:
        return int(self.vent_bounds is not None) + int(self.vent2_bounds is not None)


class FDSAirflowImport(BaseModel):
    fans: list[FDSFan] = Field(default_factory=list)
    screens: list[FDSScreen] = Field(default_factory=list)
    leaks: list[FDSLeak] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    source_revision: str = ""


class PorousScreenZonePlan(BaseModel):
    name: str
    cell_zone: str
    source_particle_ids: list[str]
    placement_bounds: list[tuple[float, float, float, float, float, float]]
    zone_thickness_by_axis: tuple[float | None, float | None, float | None]
    porous_zone: PorousCellZone


def transform_fds_airflow(
    imported: FDSAirflowImport,
    transform: AxisAlignedCoordinateTransform,
) -> FDSAirflowImport:
    return FDSAirflowImport(
        fans=[
            fan.model_copy(update={
                "vent_bounds": [transform.bounds(bounds) for bounds in fan.vent_bounds],
            })
            for fan in imported.fans
        ],
        screens=[
            screen.model_copy(update={
                "orientation": transform.vector(screen.orientation),
                "placement_bounds": [
                    transform.bounds(bounds) for bounds in screen.placement_bounds
                ],
            })
            for screen in imported.screens
        ],
        leaks=[
            leak.model_copy(update={
                "vent_bounds": (
                    transform.bounds(leak.vent_bounds) if leak.vent_bounds else None
                ),
                "vent2_bounds": (
                    transform.bounds(leak.vent2_bounds) if leak.vent2_bounds else None
                ),
            })
            for leak in imported.leaks
        ],
        warnings=imported.warnings,
        source_revision=imported.source_revision,
    )


def plan_fds_screen_zones(
    imported: FDSAirflowImport,
    *,
    provenance: str,
) -> tuple[list[PorousScreenZonePlan], list[str]]:
    grouped: dict[
        tuple[str, tuple[tuple[float, float, float, float, float, float], ...]],
        list[FDSScreen],
    ] = {}
    warnings: list[str] = []
    for screen in imported.screens:
        if not screen.placement_bounds:
            warnings.append(
                f"FDS SCREEN {screen.particle_id!r} has no transformed INIT placement"
            )
            continue
        key = (screen.surface_id, tuple(screen.placement_bounds))
        grouped.setdefault(key, []).append(screen)

    plans: list[PorousScreenZonePlan] = []
    used_names: set[str] = set()
    for (surface_id, placement_bounds), screens in grouped.items():
        base = re.sub(r"[^A-Za-z0-9_]", "_", surface_id).strip("_") or "screen"
        candidate = f"prepFoamScreen_{base}"
        suffix = 2
        while candidate in used_names:
            candidate = f"prepFoamScreen_{base}_{suffix}"
            suffix += 1
        used_names.add(candidate)

        darcy = [0.0, 0.0, 0.0]
        forchheimer = [0.0, 0.0, 0.0]
        thicknesses: list[float | None] = [None, None, None]
        for screen in screens:
            normal = tuple(abs(value) for value in screen.orientation)
            axes = [axis for axis, value in enumerate(normal) if value > 1e-9]
            if len(axes) != 1:
                warnings.append(
                    f"FDS SCREEN {screen.particle_id!r} transformed orientation is not axis-aligned"
                )
                continue
            axis = axes[0]
            extents = [
                bounds[2 * axis + 1] - bounds[2 * axis]
                for bounds in placement_bounds
            ]
            if any(value <= 0 for value in extents):
                warnings.append(
                    f"FDS SCREEN {screen.particle_id!r} has zero placement thickness along its normal"
                )
                continue
            thickness = sum(extents) / len(extents)
            thicknesses[axis] = thickness
            length_scale = screen.resistance_length / thickness
            darcy[axis] += screen.darcy_per_m2 * length_scale
            forchheimer[axis] += screen.forchheimer_per_m * length_scale

        if not any(darcy) and not any(forchheimer):
            continue
        particle_ids = [screen.particle_id for screen in screens]
        zone = PorousCellZone(
            name=f"{candidate}_loss",
            cell_zone=candidate,
            darcy=tuple(darcy),
            forchheimer=tuple(forchheimer),
            provenance=(
                f"{provenance}; combined transformed FDS SCREEN particles "
                + ", ".join(particle_ids)
            ),
        )
        plans.append(PorousScreenZonePlan(
            name=candidate,
            cell_zone=candidate,
            source_particle_ids=particle_ids,
            placement_bounds=list(placement_bounds),
            zone_thickness_by_axis=tuple(thicknesses),
            porous_zone=zone,
        ))
    return plans, warnings


def extract_fds_airflow(source: str, *, source_revision: str = "") -> FDSAirflowImport:
    records = parse_namelists(source)
    surfaces = {
        str(record["ID"]): record
        for name, record in records
        if name == "SURF" and record.get("ID")
    }
    vents_by_id = {
        str(record["ID"]): _bounds(record["XB"])
        for name, record in records
        if name == "VENT" and record.get("ID") and record.get("XB")
    }
    screen_placements: dict[str, list[tuple[float, float, float, float, float, float]]] = {}
    for name, record in records:
        if name != "INIT" or not record.get("PART_ID") or not record.get("XB"):
            continue
        screen_placements.setdefault(str(record["PART_ID"]), []).append(
            _bounds(record["XB"])
        )
    fans = []
    for surface_id, surface in surfaces.items():
        if surface.get("VOLUME_FLOW") is None:
            continue
        vents = [
            _bounds(record["XB"])
            for name, record in records
            if name == "VENT" and str(record.get("SURF_ID", "")) == surface_id and record.get("XB")
        ]
        fans.append(FDSFan(
            surface_id=surface_id,
            volume_flow_rate=number(surface["VOLUME_FLOW"], f"SURF {surface_id} VOLUME_FLOW"),
            vent_bounds=vents,
        ))

    screens = []
    warnings = []
    for name, record in records:
        if name != "PART" or str(record.get("DRAG_LAW", "")).upper() != "SCREEN":
            continue
        particle_id = str(record.get("ID", ""))
        surface_id = str(record.get("SURF_ID", ""))
        surface = surfaces.get(surface_id)
        if not surface or surface.get("THICKNESS") is None:
            warnings.append(
                f"FDS SCREEN {particle_id!r} has no linked SURF thickness and cannot be mapped"
            )
            continue
        free_area = number(record.get("FREE_AREA_FRACTION"), "FREE_AREA_FRACTION")
        if not 0 < free_area <= 1:
            raise ValueError(f"FDS SCREEN {particle_id!r} free area must be in (0, 1]")
        orientation = _vector(record.get("ORIENTATION"), "ORIENTATION")
        if sum(abs(value) > 1e-9 for value in orientation) != 1:
            warnings.append(
                f"FDS SCREEN {particle_id!r} orientation is not axis-aligned and needs an explicit coordinate mapping"
            )
            continue
        radius = number(surface["THICKNESS"], f"SURF {surface_id} THICKNESS")
        permeability = 3.44e-9 * free_area**1.6
        drag = 4.30e-2 * free_area**2.13
        screens.append(FDSScreen(
            particle_id=particle_id,
            surface_id=surface_id,
            free_area_fraction=free_area,
            orientation=orientation,
            surface_radius=radius,
            resistance_length=2.0 * radius,
            permeability=permeability,
            drag_coefficient=drag,
            darcy_per_m2=1.0 / permeability,
            forchheimer_per_m=2.0 * drag / math.sqrt(permeability),
            placement_bounds=screen_placements.get(particle_id, []),
        ))

    leaks = []
    for name, record in records:
        if name != "HVAC" or str(record.get("TYPE_ID", "")).upper() != "LEAK":
            continue
        leaks.append(FDSLeak(
            id=str(record.get("ID", "")),
            vent_id=str(record.get("VENT_ID", "")),
            vent2_id=str(record.get("VENT2_ID", "")),
            area=number(record.get("AREA"), "HVAC LEAK AREA"),
            vent_bounds=vents_by_id.get(str(record.get("VENT_ID", ""))),
            vent2_bounds=vents_by_id.get(str(record.get("VENT2_ID", ""))),
        ))
    if leaks:
        resolved = sum(leak.resolved_endpoint_count for leak in leaks)
        warnings.append(
            f"FDS HVAC LEAK records were inventoried with {resolved}/{2 * len(leaks)} "
            "resolved VENT endpoints but not converted: AREA and endpoint geometry do not define "
            "an equivalent FireFOAM pressure-flow boundary without a sourced leakage law"
        )
    return FDSAirflowImport(
        fans=fans,
        screens=screens,
        leaks=leaks,
        warnings=warnings,
        source_revision=source_revision,
    )


def apply_airflow_config(case: Path, config: AirflowConfig) -> dict[str, Any]:
    boundary = case / "constant" / "polyMesh" / "boundary"
    if not boundary.is_file():
        raise ValueError("airflow configuration requires constant/polyMesh/boundary")
    available_patches = set(boundary_patch_names(boundary))
    missing_patches = sorted(
        {item.patch_name for item in config.forced_boundaries} - available_patches
    )
    if missing_patches:
        raise ValueError("forced-flow patch(es) missing from mesh: " + ", ".join(missing_patches))
    available_zones = set(_cell_zone_names(case / "constant" / "polyMesh" / "cellZones"))
    missing_zones = sorted(
        {item.cell_zone for item in config.porous_cell_zones} - available_zones
    )
    if missing_zones:
        raise ValueError("porous cellZone(s) missing from mesh: " + ", ".join(missing_zones))

    for item in config.forced_boundaries:
        set_boundary_patch_type(boundary, item.patch_name, "patch")
        if item.role == "inlet":
            velocity = (
                "type                flowRateInletVelocity;\n"
                f"volumetricFlowRate constant {item.volume_flow_rate:.12g};\n"
                "value               uniform (0 0 0);"
            )
        else:
            velocity = (
                "type                flowRateOutletVelocity;\n"
                f"volumetricFlowRate constant {item.volume_flow_rate:.12g};\n"
                "value               uniform (0 0 0);"
            )
        replace_patch_field(case / "0" / "U", item.patch_name, velocity)
        if item.role == "inlet":
            if item.temperature is not None:
                replace_patch_field(
                    case / "0" / "T",
                    item.patch_name,
                    f"type            fixedValue;\nvalue           uniform {item.temperature:.12g};",
                )
            for species, fraction in item.mass_fractions.items():
                field = case / "0" / species
                if not field.is_file():
                    raise ValueError(
                        f"{item.name}: inlet species field 0/{species} is missing"
                    )
                replace_patch_field(
                    field,
                    item.patch_name,
                    f"type            fixedValue;\nvalue           uniform {fraction:.12g};",
                )
            _write_inlet_pressure(case, item.patch_name)
        else:
            _write_outlet_pressure(case, item.patch_name)

    _write_porous_options(case, config.porous_cell_zones)
    payload = {
        "schema_version": 1,
        "forced_boundaries": [item.model_dump(mode="json") for item in config.forced_boundaries],
        "porous_cell_zones": [item.model_dump(mode="json") for item in config.porous_cell_zones],
    }
    (case / ".prepfoam_airflow.json").write_text(json.dumps(payload, indent=2) + "\n")
    return payload


def _write_inlet_pressure(case: Path, patch: str) -> None:
    for field in ("p_rgh", "ph_rgh"):
        replace_patch_field(
            case / "0" / field,
            patch,
            "type            fixedFluxPressure;\nvalue           $internalField;",
        )


def _write_outlet_pressure(case: Path, patch: str) -> None:
    for field in ("p_rgh", "ph_rgh"):
        replace_patch_field(
            case / "0" / field,
            patch,
            "type            prghTotalHydrostaticPressure;\n"
            "p0              $internalField;\n"
            "gamma           1;\n"
            "value           $internalField;",
        )


def _write_porous_options(case: Path, zones: list[PorousCellZone]) -> None:
    path = case / "constant" / "fvOptions"
    text = path.read_text() if path.is_file() else _foam_header("fvOptions")
    begin = "// PREPFOAM-AIRFLOW-BEGIN"
    end = "// PREPFOAM-AIRFLOW-END"
    block = begin + "\n"
    for zone in zones:
        d = " ".join(f"{value:.12g}" for value in zone.darcy)
        f = " ".join(f"{value:.12g}" for value in zone.forchheimer)
        e1 = " ".join(f"{value:.12g}" for value in zone.e1)
        e2 = " ".join(f"{value:.12g}" for value in zone.e2)
        block += f"""{zone.name}
{{
    type            explicitPorositySource;
    explicitPorositySourceCoeffs
    {{
        selectionMode   cellZone;
        cellZone        {zone.cell_zone};
        type            DarcyForchheimer;
        DarcyForchheimerCoeffs
        {{
            d d [0 -2 0 0 0 0 0] ({d});
            f f [0 -1 0 0 0 0 0] ({f});
            coordinateSystem
            {{
                origin  (0 0 0);
                e1      ({e1});
                e2      ({e2});
            }}
        }}
    }}
}}

"""
    block += end
    managed = re.compile(
        rf"{re.escape(begin)}.*?{re.escape(end)}",
        flags=re.DOTALL,
    )
    if managed.search(text):
        text = managed.sub(block, text)
    else:
        text = text.rstrip() + "\n\n" + block + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _cell_zone_names(path: Path) -> list[str]:
    if not path.is_file():
        return []
    text = path.read_text(errors="replace")
    metadata = re.search(r"\bnames\s+\d+\s*\(([^)]*)\)\s*;", text)
    if metadata:
        return re.findall(r"[A-Za-z_][A-Za-z0-9_]*", metadata.group(1))
    return [
        match.group(1)
        for match in re.finditer(
            r"^\s{4}([A-Za-z_][A-Za-z0-9_]*)\s*\n\s*\{",
            text,
            flags=re.MULTILINE,
        )
    ]


def _bounds(value: Any) -> tuple[float, float, float, float, float, float]:
    numbers = _numbers(value)
    if len(numbers) != 6:
        raise ValueError(f"FDS VENT XB must contain six values, got {value!r}")
    return tuple(numbers)  # type: ignore[return-value]


def _vector(value: Any, name: str) -> tuple[float, float, float]:
    numbers = _numbers(value)
    if len(numbers) != 3:
        raise ValueError(f"FDS {name} must contain three values, got {value!r}")
    return tuple(numbers)  # type: ignore[return-value]


def _numbers(value: Any) -> list[float]:
    if isinstance(value, (tuple, list)):
        return [float(item) for item in value]
    return [float(item) for item in re.findall(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?", str(value))]


def _dot(left: tuple[float, float, float], right: tuple[float, float, float]) -> float:
    return sum(a * b for a, b in zip(left, right))


def _norm(value: tuple[float, float, float]) -> float:
    return math.sqrt(_dot(value, value))


def _foam_header(object_name: str) -> str:
    return f"""FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      {object_name};
}}
"""
