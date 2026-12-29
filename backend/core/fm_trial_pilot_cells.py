"""Explicitly diagnostic cell-source alternative to unresolved pilot face patches."""

from __future__ import annotations

import math


def render_trial_pilot_cell_sources(
    configuration: dict,
    gas_offset_m: float = 0.005,
    inlet_temperature_k: float = 1000.0,
    fuel_sensible_enthalpy_j_kg: float | None = None,
) -> str:
    """Use saved pilot locations; offset into gas from the specified face normal.

    This is not an inlet patch. A caller must explicitly opt into the physical
    approximation before installing the returned dictionary in a Case.
    """
    if not 0 < gas_offset_m <= 0.01:
        raise ValueError("gas offset must be within 0.01 m")
    ambient_k = configuration.get("parameters", {}).get("initial_temperature", {}).get("value")
    if (isinstance(ambient_k, bool) or not isinstance(ambient_k, (int, float))
            or isinstance(fuel_sensible_enthalpy_j_kg, bool)
            or not isinstance(fuel_sensible_enthalpy_j_kg, (int, float))
            or not all(math.isfinite(v) for v in (inlet_temperature_k, ambient_k, fuel_sensible_enthalpy_j_kg))):
        raise ValueError("finite initial temperature and source-backed fuel sensible enthalpy required")
    if inlet_temperature_k <= ambient_k or fuel_sensible_enthalpy_j_kg <= 0:
        raise ValueError("pilot inlet temperature and sensible enthalpy must be positive")
    pilots = configuration.get("ignitors", [])
    if len(pilots) != 4:
        raise ValueError("four pilot intents required")
    sections = []
    positions = set()
    for pilot in pilots:
        name = pilot["name"]
        params = pilot["parameters"]
        def val(key, unit=None):
            entry = params.get(key, {})
            if entry.get("value") is None or (unit is not None and entry.get("unit") != unit):
                raise ValueError(f"{name}.{key}: value and unit required")
            return entry["value"]
        if val("fuel_species") != "C2H4":
            raise ValueError(f"{name}.fuel_species: single surrogate must be C2H4")
        position = val("position", "m")
        normal = val("normal", "1")
        if not all(isinstance(v, list) and len(v) == 3 and all(isinstance(x, (int, float)) and math.isfinite(x) for x in v) for v in (position, normal)):
            raise ValueError(f"{name}.position/normal: finite 3D vectors required")
        norm = math.sqrt(sum(float(x) ** 2 for x in normal))
        if not 0.999 <= norm <= 1.001:
            raise ValueError(f"{name}.normal: unit vector required")
        point = tuple(float(a) + gas_offset_m * float(b) for a, b in zip(position, normal))
        if point in positions:
            raise ValueError("pilot source points must be distinct")
        positions.add(point)
        rate = val("mass_flow_rate", "kg/s")
        power = val("chemical_hrr", "W")
        heat = val("heat_of_combustion", "J/kg")
        duration = val("duration", "s")
        if not all(isinstance(v, (int, float)) and math.isfinite(v) and v > 0 for v in (rate, power, heat, duration)):
            raise ValueError(f"{name}: positive finite pilot rate, power, heat and duration required")
        if abs(rate * heat - power) > 0.005 * power:
            raise ValueError(f"{name}: rate times heat disagrees with requested HRR")
        if abs(duration - 1) > 1e-12:
            raise ValueError(f"{name}.duration: one-second trial required")
        sensible_power = rate * fuel_sensible_enthalpy_j_kg
        xyz = " ".join(f"{v:.12g}" for v in point)
        sections.append(f'''{name}
{{
    type scalarSemiImplicitSource;
    active yes;
    timeStart 0;
    duration 1;
    selectionMode points;
    points (({xyz}));
    volumeMode absolute;
    sources
    {{
        rho ({rate:.12g} 0);
        C2H4 ({rate:.12g} 0);
        h ({sensible_power:.12g} 0);
    }}
}}''')
    return '''FoamFile
{
    version 2.0;
    format ascii;
    class dictionary;
    object fvOptions;
}

// Diagnostic approximation: point-selected gas-cell source, NOT a surface inlet.
// Four user positions are offset 0.005 m into the central flue along saved normals.
// Source mass is C2H4 surrogate. Chemical heat arises from the gas combustion model.
// h is mdot * C2H4 JANAF Hs(Tinlet) on the 298.15 K basis, not chemical heat.

''' + (f"// Trial inlet {inlet_temperature_k:.12g} K; initial gas {ambient_k:.12g} K; "
       f"fuel Hs {fuel_sensible_enthalpy_j_kg:.12g} J/kg (298.15 K reference).\n\n") + "\n\n".join(sections) + "\n"
