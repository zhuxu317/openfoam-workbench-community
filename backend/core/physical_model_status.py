"""Pure log projection for physical-model runtime status."""
from __future__ import annotations

import re
from typing import Any


def physical_model_readiness(
    active_zones: list[dict[str, Any]],
    inert_zones: list[dict[str, Any]],
    fuel_patches: list[str],
    radiation_enabled: bool,
    has_incident_radiation: bool,
) -> dict[str, Any]:
    """Project physical-model readiness and warnings from a prepared snapshot."""
    warnings: list[str] = []
    if fuel_patches and not active_zones:
        warnings.append(
            "Fuel-labelled patches are present but no active pyrolysis region is configured"
        )
    for zone in active_zones:
        missing = [
            key for key in (
                "region_mesh",
                "thermophysical_properties",
                "chemistry_properties",
                "reactions",
            )
            if not zone[key]
        ]
        if missing:
            warnings.append(f"{zone['name']} is active but missing: {', '.join(missing)}")
    for zone in inert_zones:
        missing = [
            key for key in ("region_mesh", "thermophysical_properties")
            if not zone[key]
        ]
        if missing:
            warnings.append(
                f"{zone['name']} is an inert conjugate-solid region but missing: "
                f"{', '.join(missing)}"
            )
    if active_zones and not radiation_enabled and not has_incident_radiation:
        warnings.append(
            "Radiation is disabled; solid ignition and spread rely on localized heating "
            "plus coupled convection/conduction"
        )
    return {
        "pyrolysis": {
            "enabled": bool(active_zones),
            "ready": bool(active_zones) and all(
                zone["region_mesh"] and zone["thermophysical_properties"]
                and zone["chemistry_properties"] and zone["reactions"]
                for zone in active_zones
            ),
            "zones": active_zones,
        },
        "conjugate_solids": {
            "enabled": bool(inert_zones),
            "ready": bool(inert_zones) and all(
                zone["region_mesh"] and zone["thermophysical_properties"]
                for zone in inert_zones
            ),
            "zones": inert_zones,
        },
        "warnings": warnings,
    }


def runtime_status_from_log(
    log_text: str,
    active_zone_count: int,
    *,
    log_path: str = '',
) -> dict[str, Any]:
    """Project solver log evidence into the physical-model runtime summary.

    File discovery and Case metadata remain at the API boundary. This function
    only parses the captured log text, so runtime status rules can be tested
    without a Case directory or an OpenFOAM process.
    """
    temperatures = [
        (float(lo), float(hi))
        for lo, hi in re.findall(
            r"pyrolysis min/max\(T\)\s*=\s*([-+\deE.]+)\s*,\s*([-+\deE.]+)",
            log_text,
        )
    ]
    gas_masses = [
        float(value)
        for value in re.findall(
            r"Total gas mass produced\s+\[kg\]\s*=\s*([-+\deE.]+)",
            log_text,
        )
    ]
    solid_losses = [
        abs(float(value))
        for value in re.findall(
            r"Total solid mass lost\s+\[kg\]\s*=\s*([-+\deE.]+)",
            log_text,
        )
    ]
    heat_release_rates = [
        float(value)
        for value in re.findall(
            r"Total heat release rate\s+\[J/s\]\s*=\s*([-+\deE.]+)",
            log_text,
        )
    ]
    latest_temperatures = temperatures[-active_zone_count:] if active_zone_count else []
    latest_heat_release_rate = next(
        (value for value in reversed(heat_release_rates) if abs(value) > 0),
        heat_release_rates[-1] if heat_release_rates else None,
    )
    return {
        "evolution_steps": log_text.count("Evolving pyrolysis in region:"),
        "max_solid_temperature": max((hi for _, hi in temperatures), default=None),
        "latest_solid_temperature_range": [
            min(lo for lo, _ in latest_temperatures),
            max(hi for _, hi in latest_temperatures),
        ] if latest_temperatures else None,
        "max_added_gas_mass": max(gas_masses, default=None),
        "max_solid_mass_loss": max(solid_losses, default=None),
        "latest_heat_release_rate": latest_heat_release_rate,
        "validated": bool(
            temperatures and gas_masses and max(gas_masses) > 0
            and "Evolving pyrolysis in region:" in log_text
        ),
        "log_path": log_path,
    }
