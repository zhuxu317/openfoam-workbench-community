from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from core.airflow import (
    AirflowConfig,
    AxisAlignedCoordinateTransform,
    ForcedFlowBoundary,
    extract_fds_airflow,
    plan_fds_screen_zones,
    transform_fds_airflow,
)
from core.fds_sources import extract_fds_surface_sources
from core.source_boundaries import BurnerSourceConfig, boundary_patch_names


class BenchmarkSeedSelections(BaseModel):
    hrr_kw: float | None = Field(None, gt=0)
    external_flux_kw_m2: float | None = Field(None, gt=0)
    flow_ach: int | None = Field(None, gt=0)
    rack_tiers: int | None = Field(None, gt=0)


class BenchmarkSeedDocument(BaseModel):
    schema_: Literal["prepfoam-benchmark-seed-v1"] = Field(alias="schema")
    case_id: str = Field(..., pattern=r"^[a-z0-9_]+$")

    model_config = {"extra": "allow", "populate_by_name": True}


class SeedMapping(BaseModel):
    section: str
    field: str
    status: Literal["mapped", "preserved", "blocked", "not_applicable"]
    value: Any = None
    provenance: str = ""
    reason: str = ""


class BenchmarkSeedImportResult(BaseModel):
    case_id: str
    seed_path: str
    seed_sha256: str
    selections: BenchmarkSeedSelections
    workflow_patch: dict[str, Any]
    mappings: list[SeedMapping]
    warnings: list[str]
    blockers: list[str]


def available_benchmark_seeds(database_root: Path) -> list[str]:
    return sorted(
        path.parent.name
        for path in database_root.glob("*/seed.json")
        if _is_seed(path)
    )


def import_benchmark_seed(
    *,
    case: Path,
    database_root: Path,
    benchmark_id: str,
    selections: BenchmarkSeedSelections,
    patch_overrides: dict[str, str] | None = None,
) -> BenchmarkSeedImportResult:
    seed_path = (database_root / benchmark_id / "seed.json").resolve()
    root = database_root.resolve()
    if not seed_path.is_relative_to(root) or not seed_path.is_file():
        raise ValueError(f"unknown Benchmark seed: {benchmark_id}")
    raw = seed_path.read_bytes()
    payload = json.loads(raw)
    document = BenchmarkSeedDocument.model_validate(payload)
    if document.case_id != benchmark_id:
        raise ValueError(
            f"Benchmark seed directory {benchmark_id!r} contains case_id "
            f"{document.case_id!r}"
        )

    available_patches = _case_patches(case)
    geometry_targets = _geometry_targets(case) | available_patches
    overrides = patch_overrides or {}
    mappings: list[SeedMapping] = []
    warnings: list[str] = []
    blockers: list[str] = []
    sources: list[dict[str, Any]] = []
    materials: list[dict[str, Any]] = []
    fire_physical_model: dict[str, Any] | None = None
    benchmark_state: dict[str, Any] = {
        "schema_version": 1,
        "case_id": benchmark_id,
        "seed_path": str(seed_path.relative_to(root.parent)),
        "seed_sha256": hashlib.sha256(raw).hexdigest(),
        "selections": selections.model_dump(mode="json"),
        "expected_monitors": payload.get("monitors", []),
    }

    def mapped(section: str, field: str, value: Any, provenance: str) -> None:
        mappings.append(SeedMapping(
            section=section,
            field=field,
            status="mapped",
            value=value,
            provenance=provenance,
        ))

    def blocked(section: str, field: str, reason: str, provenance: str = "") -> None:
        message = f"{section}.{field}: {reason}"
        blockers.append(message)
        mappings.append(SeedMapping(
            section=section,
            field=field,
            status="blocked",
            provenance=provenance,
            reason=reason,
        ))

    def material(
        target: str,
        material_id: str,
        region: str,
        provenance: str,
        **values: Any,
    ) -> None:
        if target not in geometry_targets:
            blocked("materials", target, "target is absent from current Geometry/mesh", provenance)
            return
        assignment = {
            "target": target,
            "material_id": material_id,
            "region": region,
            "calibration_note": provenance,
            **values,
        }
        materials.append(assignment)
        mapped("materials", target, assignment, provenance)

    def patch(source_id: str, candidates: list[str]) -> str | None:
        requested = overrides.get(source_id)
        if requested:
            if requested not in available_patches:
                blocked(
                    "sources",
                    source_id,
                    f"patch override {requested!r} is absent from current polyMesh",
                )
                return None
            return requested
        return next((name for name in candidates if name in available_patches), None)

    provenance = payload.get("provenance", {})
    if benchmark_id == "mccaffrey_buoyant_plume":
        variants = payload["variants"]
        if selections.hrr_kw is None:
            raise ValueError("mccaffrey_buoyant_plume requires selections.hrr_kw")
        variant = _select_numeric(variants, "hrr_kW", selections.hrr_kw)
        source_patch = patch("burner", ["Fuel_NaturalGas_BurnerInlet"])
        if source_patch:
            source = BurnerSourceConfig(
                name="mccaffrey_burner",
                source_mode="fuel",
                delivery_mode="surface_patch",
                patch_name=source_patch,
                target_hrr=variant["hrr_kW"] * 1000.0,
                fuel_species="CH4",
                heat_of_combustion=payload["combustion"]["heat_of_combustion_kJ_kg"] * 1000.0,
                inlet_temperature=variant["surface_temperature_C"] + 273.15,
                pilot_power=0.0,
                note="NBSIR 79-1910 / MaCFP seed; LNG represented by installed CH4 chemistry",
            )
            sources.append(source.model_dump(mode="json"))
            mapped("sources", "burner", sources[-1], "seed.json variants + combustion")
        else:
            blocked("sources", "burner", "resolved burner patch is absent from current polyMesh")
        fire_physical_model = {
            "radiative_fraction": variant["radiative_fraction"],
            "gravity": [0.0, 0.0, -9.81],
            "provenance": "MaCFP seed radiative fraction; current prepFOAM geometry audited as z-up",
        }
        mapped("solver", "fire_physical_model", fire_physical_model, "seed.json + coordinate audit")

    elif benchmark_id == "steckler_compartment_fire":
        material(
            "Solid_CeramicFiber_RoomShell",
            "ceramic_fiberboard_steckler",
            "ceramicFiberRegion",
            "database/steckler_compartment_fire/seed.json walls",
            thickness=payload["walls"]["thickness_m"],
            rho=payload["walls"]["density_kg_m3"],
            cp=payload["walls"]["cp_J_kgK"],
            kappa=payload["walls"]["conductivity_W_mK"],
        )
        source_patch = patch(
            "burner",
            ["Boundary_Methane_Burner", "Fuel_Methane_BurnerInlet"],
        )
        if source_patch is None:
            blocked("sources", "burner", "planar methane burner patch is absent from current polyMesh")
        else:
            source_config = payload["source"]
            combustion = payload["combustion"]
            source = BurnerSourceConfig(
                name="steckler_test11_burner",
                source_mode="fuel",
                delivery_mode="surface_patch",
                patch_name=source_patch,
                duration=source_config["duration_s"],
                target_hrr=source_config["hrr_kW"] * 1000.0,
                fuel_species="CH4",
                heat_of_combustion=combustion["heat_of_combustion_kJ_kg"] * 1000.0,
                inlet_temperature=source_config["surface_temperature_C"] + 273.15,
                pilot_power=0.0,
                note=(
                    "Steckler Test 11 HRR/TMP_FRONT plus pinned FDS thermochemistry; "
                    + combustion["derivation"]
                ),
            )
            sources.append(source.model_dump(mode="json"))
            mapped("sources", "burner", sources[-1], combustion["derivation"])
        fire_physical_model = {
            "radiative_fraction": payload["combustion"]["radiative_fraction"],
            "gravity": [0.0, 0.0, -9.81],
            "provenance": (
                "Steckler_011.fds REAC FUEL=METHANE and pinned FDS "
                f"{payload['provenance']['fds_commit']} thermochemistry/CHI_R"
            ),
        }
        mapped("solver", "fire_physical_model", fire_physical_model, payload["combustion"]["derivation"])

    elif benchmark_id == "iso_9705_room_corner_fire":
        reference = seed_path.parent / payload["recommended_variant"]["reference_input"]
        imported = extract_fds_surface_sources(
            reference.read_text(),
            surface_areas={"fire": 1.0},
            source_reference=str(reference.relative_to(root.parent)),
        )
        source_patch = patch("burner", ["Fuel_Methane_BurnerTopSource"])
        definition = next((item for item in imported.sources if item.surface_id == "fire"), None)
        warnings.extend(imported.warnings)
        if source_patch and definition:
            source = definition.prepfoam_source(name="iso9705_burner", patch_name=source_patch)
            sources.append(source.model_dump(mode="json"))
            mapped("sources", "burner_ramp", sources[-1], str(reference.relative_to(root.parent)))
        elif not source_patch:
            blocked("sources", "burner_ramp", "resolved burner patch is absent from current polyMesh")
        else:
            blocked("sources", "burner_ramp", "reference FDS source could not be parsed")
        fire_physical_model = {
            "radiative_fraction": 0.0,
            "gravity": [0.0, 0.0, -9.81],
            "provenance": f"{reference.relative_to(root.parent)} REAC and z-up Geometry audit",
        }
        mapped("solver", "fire_physical_model", fire_physical_model, str(reference.relative_to(root.parent)))
        blocked(
            "materials",
            "layered_room_wall",
            (
                "the reference WALL is a 25 mm temperature-dependent K-LITE HTZ layer "
                "backed by 12 mm gypsum; prepFOAM currently builds one material per solid "
                "region and cannot preserve this two-layer construction without an explicit "
                "layered-solid mapping"
            ),
            str(reference.relative_to(root.parent)),
        )

    elif benchmark_id == "pmma_solid_pyrolysis":
        if selections.external_flux_kw_m2 is None:
            raise ValueError("pmma_solid_pyrolysis requires selections.external_flux_kw_m2")
        _select_numeric(
            [{"value": value} for value in payload["environment"]["external_flux_kW_m2"]],
            "value",
            selections.external_flux_kw_m2,
        )
        material(
            "Fuel_PMMA_IrradiatedSampleDisc",
            "pmma_umd_2021",
            "pmmaRegion",
            "database/pmma_solid_pyrolysis/seed.json + MaCFP UMD material registry",
            thickness=payload["material"]["nominal_thickness_m"],
            rho=payload["material"]["density_kg_m3"],
            emissivity=payload["material"]["emissivity"],
        )
        heat_flux = {
            "target": "Fuel_PMMA_IrradiatedSampleDisc",
            "region": "pmmaRegion",
            "flux_w_m2": selections.external_flux_kw_m2 * 1000.0,
            "mode": "external_radiative_flux",
            "provenance": "database/pmma_solid_pyrolysis/seed.json environment.external_flux_kW_m2",
        }
        benchmark_state["external_heat_fluxes"] = [heat_flux]
        mapped("boundaries", "external_heat_flux", heat_flux, heat_flux["provenance"])

    elif benchmark_id == "nist_parallel_panel_flame_spread":
        for target, region in (
            ("Fuel_PMMA_LeftPanel", "pmmaLeftRegion"),
            ("Fuel_PMMA_RightPanel", "pmmaRightRegion"),
        ):
            material(
                target,
                "pmma_umd_2021",
                region,
                "parallel-panel seed references pmma_solid_pyrolysis/seed.json",
                thickness=payload["geometry_m"]["panel_thickness"],
            )
        reference = seed_path.parent / payload["data"]["reference_input"]
        imported = extract_fds_surface_sources(
            reference.read_text(),
            surface_areas={"BURNER": payload["geometry_m"]["burner"][0] * payload["geometry_m"]["burner"][1]},
            source_reference=str(reference.relative_to(root.parent)),
        )
        definition = next((item for item in imported.sources if item.surface_id == "BURNER"), None)
        source_patch = patch("burner", ["Fuel_Propane_BurnerTopSource"])
        if definition:
            definition.heat_of_combustion = (
                payload["ignition"]["heat_of_combustion_kJ_kg"] * 1000.0
            )
            definition.warnings = [
                item for item in definition.warnings
                if "no explicit HEAT_OF_COMBUSTION" not in item
            ]
            warnings.extend(definition.warnings)
        if not source_patch:
            blocked("sources", "ignition_burner", "resolved burner patch is absent from current polyMesh")
        elif definition is None:
            blocked(
                "sources",
                "ignition_burner",
                "reference FDS ignition source could not be parsed",
                str(reference.relative_to(root.parent)),
            )
        else:
            source = definition.prepfoam_source(
                name="nist_parallel_panel_ignition_burner",
                patch_name=source_patch,
            )
            source.note += "; " + payload["ignition"]["thermochemistry_derivation"]
            sources.append(source.model_dump(mode="json"))
            mapped(
                "sources",
                "ignition_burner",
                sources[-1],
                payload["ignition"]["thermochemistry_derivation"],
            )
        blocked(
            "materials",
            "layered_panel_backing",
            (
                "the reference panels couple 6.35 mm reacting PMMA to 25.4 mm Marinite; "
                "the current one-region material builder maps PMMA but cannot preserve the "
                "source-backed two-layer front/back construction"
            ),
            str(reference.relative_to(root.parent)),
        )
        fire_physical_model = {
            "radiative_fraction": payload["pmma"]["radiative_fraction"],
            "gravity": [0.0, 0.0, -9.81],
            "provenance": "parallel-panel seed PMMA radiation model; current Geometry audited as z-up",
        }
        mapped("solver", "fire_physical_model", fire_physical_model, "seed.json pmma")

    elif benchmark_id == "fm_global_rack_storage_suppression":
        if selections.rack_tiers is None:
            raise ValueError("fm_global_rack_storage_suppression requires selections.rack_tiers")
        if selections.rack_tiers not in payload["geometry"]["tiers"]:
            raise ValueError(
                f"rack_tiers must be one of {payload['geometry']['tiers']}"
            )
        material(
            "Fuel_Cardboard_BoxArray",
            "corrugated_cardboard_ren2017",
            "cardboardRegion",
            "database/fm_global_rack_storage_suppression/seed.json cardboard",
        )
        material(
            "Fuel_Wood_PalletArray",
            "hardwood_pallet_ren2017",
            "woodRegion",
            "database/fm_global_rack_storage_suppression/seed.json wood",
        )
        benchmark_state["suppression_plan"] = payload["sprinkler"]
        blocked(
            "suppression",
            "sprinkler_runtime",
            "seed requires a measured droplet profile; bounds/distribution are not available",
            "seed.json sprinkler.droplet_distribution",
        )

    elif benchmark_id == "fm_datacenter_smoke_transport":
        if selections.flow_ach is None:
            raise ValueError("fm_datacenter_smoke_transport requires selections.flow_ach")
        if selections.flow_ach not in payload["flow_variants_ACH"]:
            raise ValueError(f"flow_ach must be one of {payload['flow_variants_ACH']}")
        reference_name = (
            "FM_Datacenter_Veltest_Low.fds"
            if selections.flow_ach == 78
            else "FM_Datacenter_Veltest_High.fds"
        )
        reference = (
            seed_path.parent
            / payload["data"]["reference_inputs"]
            / reference_name
        )
        imported_airflow = extract_fds_airflow(
            reference.read_text(),
            source_revision=payload["provenance"]["fds_commit"],
        )
        coordinate_transform = AxisAlignedCoordinateTransform.model_validate(
            payload["fds_to_geometry_transform"]
        )
        imported_airflow = transform_fds_airflow(imported_airflow, coordinate_transform)
        warnings.extend(imported_airflow.warnings)
        screen_zone_plans, screen_plan_warnings = plan_fds_screen_zones(
            imported_airflow,
            provenance=(
                f"{reference.relative_to(root.parent)}; FDS revision "
                f"{payload['provenance']['fds_commit']}"
            ),
        )
        warnings.extend(screen_plan_warnings)
        mapped(
            "airflow",
            "coordinate_transform",
            coordinate_transform.model_dump(mode="json"),
            coordinate_transform.provenance,
        )
        fan_patch = patch("fan", []) if overrides.get("fan") else None
        forced_boundaries = []
        if fan_patch:
            fan = imported_airflow.fans[0]
            forced_boundaries.append(ForcedFlowBoundary(
                name=f"datacenter_{selections.flow_ach}ach_fan",
                patch_name=fan_patch,
                role="outlet",
                volume_flow_rate=fan.volume_flow_rate,
                provenance=(
                    f"{reference.relative_to(root.parent)} SURF ID={fan.surface_id}; "
                    f"FDS revision {payload['provenance']['fds_commit']}"
                ),
            ))
            mapped(
                "airflow",
                "forced_fan",
                forced_boundaries[-1].model_dump(mode="json"),
                str(reference.relative_to(root.parent)),
            )
        else:
            blocked(
                "airflow",
                "fan_patch",
                "the reduced prepFOAM geometry has no source-backed fan boundary; provide patch_overrides.fan for an explicit mapping",
                str(reference.relative_to(root.parent)),
            )
        airflow = {
            "flow_ach": selections.flow_ach,
            "enclosure_m": payload["geometry_m"]["enclosure"],
            "required_boundaries": payload["boundaries"],
            "reference_input": str(reference.relative_to(root.parent)),
            "source_revision": imported_airflow.source_revision,
            "coordinate_transform": coordinate_transform.model_dump(mode="json"),
            "fds_inventory": {
                "fans": [item.model_dump(mode="json") for item in imported_airflow.fans],
                "screens": [
                    {
                        **item.model_dump(mode="json", exclude={"placement_bounds"}),
                        "placement_count": len(item.placement_bounds),
                    }
                    for item in imported_airflow.screens
                ],
                "leak_count": len(imported_airflow.leaks),
                "resolved_leak_endpoints": sum(
                    item.resolved_endpoint_count for item in imported_airflow.leaks
                ),
            },
            "screen_zone_plans": [
                {
                    "name": item.name,
                    "cell_zone": item.cell_zone,
                    "source_particle_ids": item.source_particle_ids,
                    "placement_count": len(item.placement_bounds),
                    "zone_thickness_by_axis": item.zone_thickness_by_axis,
                    "porous_zone": item.porous_zone.model_dump(mode="json"),
                }
                for item in screen_zone_plans
            ],
            "provenance": payload["provenance"],
        }
        benchmark_state["airflow"] = airflow
        mapped("airflow", "requested_variant", airflow, "seed.json flow_variants_ACH")
        mappings.append(SeedMapping(
            section="airflow",
            field="screen_zone_plan",
            status="preserved",
            value=airflow["screen_zone_plans"],
            provenance=str(reference.relative_to(root.parent)),
            reason="source-backed porous coefficients and transformed boxes await a permeable-fluid remesh",
        ))
        blocked(
            "airflow",
            "porous_screen_zones",
            "FDS screen coefficients and INIT placement boxes are transformed into prepFOAM coordinates, but the current reduced mesh represents cabinet volumes as removed solids rather than permeable fluid cellZones",
            str(reference.relative_to(root.parent)),
        )
        blocked(
            "airflow",
            "leak_network",
            "FDS HVAC leak areas and available VENT endpoints were inventoried, but the reduced geometry lacks matching openings and the source does not provide a directly transferable FireFOAM pressure-flow law",
            str(reference.relative_to(root.parent)),
        )
        source_patch = patch(
            "propylene",
            ["Fuel_Propylene_SmokeSourcePatch"],
        )
        if source_patch:
            flow_label = "Low" if selections.flow_ach == 78 else "High"
            fire_reference = (
                seed_path.parent
                / payload["data"]["reference_inputs"]
                / f"FM_Datacenter_{flow_label}_C3H6_HA.fds"
            )
            imported_sources = extract_fds_surface_sources(
                fire_reference.read_text(),
                surface_areas={"propylene-FIRE": 0.1016 * 0.1016},
                source_reference=str(fire_reference.relative_to(root.parent)),
            )
            definition = next(
                item
                for item in imported_sources.sources
                if item.surface_id == "propylene-FIRE"
            )
            source = definition.prepfoam_source(
                name="fm_datacenter_propylene_source",
                patch_name=source_patch,
            )
            sources.append(source.model_dump(mode="json"))
            mapped(
                "sources",
                "propylene",
                sources[-1],
                str(fire_reference.relative_to(root.parent)),
            )
            warnings.extend(imported_sources.warnings)
            warnings.extend(definition.warnings)
        else:
            blocked(
                "sources",
                "propylene",
                "the sourced C3H6 chemistry is supported, but the propylene source patch is absent from the current polyMesh",
                "seed.json sources[propylene]",
            )

    elif benchmark_id == "lithium_ion_battery_fire":
        requirement = payload["source_model_required"]
        benchmark_state["required_source_model"] = requirement
        blocked(
            "sources",
            "battery_vent",
            requirement["status"].replace("_", " "),
            "seed.json source_model_required",
        )

    benchmark_state["mappings"] = [item.model_dump(mode="json") for item in mappings]
    benchmark_state["warnings"] = warnings
    benchmark_state["blockers"] = blockers
    workflow_patch: dict[str, Any] = {
        "benchmarkSeed": benchmark_state,
        "sources": sources,
        "materials": {"library_schema": 4, "assignments": materials},
    }
    if fire_physical_model:
        workflow_patch["firePhysicalModel"] = fire_physical_model
    if benchmark_state.get("external_heat_fluxes"):
        workflow_patch["externalHeatFluxes"] = benchmark_state["external_heat_fluxes"]
    if benchmark_id == "fm_datacenter_smoke_transport":
        workflow_patch["airflow"] = AirflowConfig(
            forced_boundaries=forced_boundaries,
        ).model_dump(mode="json")
    if benchmark_id == "fm_global_rack_storage_suppression":
        workflow_patch["suppression"] = {
            "enabled": False,
            "wall_interaction": "rebound",
            "surface_film": False,
            "sprinklers": [],
        }

    return BenchmarkSeedImportResult(
        case_id=benchmark_id,
        seed_path=str(seed_path),
        seed_sha256=hashlib.sha256(raw).hexdigest(),
        selections=selections,
        workflow_patch=workflow_patch,
        mappings=mappings,
        warnings=warnings,
        blockers=blockers,
    )


def _is_seed(path: Path) -> bool:
    try:
        return json.loads(path.read_text()).get("schema") == "prepfoam-benchmark-seed-v1"
    except (OSError, json.JSONDecodeError):
        return False


def _case_patches(case: Path) -> set[str]:
    boundary = case / "constant" / "polyMesh" / "boundary"
    return set(boundary_patch_names(boundary)) if boundary.is_file() else set()


def _geometry_targets(case: Path) -> set[str]:
    metadata = case / ".viscfd_metadata.json"
    if not metadata.is_file():
        return set()
    try:
        payload = json.loads(metadata.read_text())
    except json.JSONDecodeError:
        return set()
    modules = (
        payload.get("workflow", {})
        .get("geometry", {})
        .get("params", {})
        .get("modules", [])
    )
    return {
        str(module["name"])
        for module in modules
        if isinstance(module, dict) and module.get("name")
    }


def _select_numeric(rows: list[dict], key: str, requested: float) -> dict:
    match = next(
        (row for row in rows if abs(float(row[key]) - requested) <= 1.0e-9),
        None,
    )
    if match is None:
        available = [row[key] for row in rows]
        raise ValueError(f"selection {key}={requested} is not available; choose from {available}")
    return match
