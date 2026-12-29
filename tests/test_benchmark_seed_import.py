from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api.case import BenchmarkSeedImportRequest, import_case_benchmark_seed
from core.benchmark_seeds import (
    BenchmarkSeedSelections,
    available_benchmark_seeds,
    import_benchmark_seed,
)


def boundary_text(patches: list[str]) -> str:
    blocks = "\n".join(
        f"""    {name}
    {{
        type wall;
        nFaces 1;
        startFace {index};
    }}"""
        for index, name in enumerate(patches)
    )
    return f"""FoamFile
{{
    class polyBoundaryMesh;
    object boundary;
}}
{len(patches)}
(
{blocks}
)
"""


@unittest.skipUnless(os.environ.get("PREPFOAM_RUN_REFERENCE_DATA_TESTS") == "1",
                     "reference-data integration: set PREPFOAM_RUN_REFERENCE_DATA_TESTS=1 with all eight seed datasets")
class BenchmarkSeedImportTests(unittest.TestCase):
    def setUp(self) -> None:
        cases_root = ROOT / "data" / "cases"
        cases_root.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(
            prefix="benchmark-seed-test-",
            dir=cases_root,
        )
        self.case = Path(self.temporary.name)
        (self.case / "constant" / "polyMesh").mkdir(parents=True)
        (self.case / "system").mkdir()
        (self.case / "system" / "controlDict").write_text("application fireFoam;\n")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def configure_case(self, modules: list[str], patches: list[str]) -> None:
        (self.case / "constant" / "polyMesh" / "boundary").write_text(
            boundary_text(patches)
        )
        metadata = {
            "schema_version": "1",
            "case_name": self.case.name,
            "workflow": {
                "caseName": self.case.name,
                "geometry": {
                    "case_path": str(self.case),
                    "params": {
                        "source": "openscad",
                        "modules": [{"name": name} for name in modules],
                    },
                },
                "monitors": {"probes": [{"name": "preserved"}]},
            },
        }
        (self.case / ".viscfd_metadata.json").write_text(json.dumps(metadata))

    def import_seed(
        self,
        benchmark_id: str,
        selections: dict | None = None,
        patch_overrides: dict[str, str] | None = None,
    ):
        return import_benchmark_seed(
            case=self.case,
            database_root=ROOT / "database",
            benchmark_id=benchmark_id,
            selections=BenchmarkSeedSelections.model_validate(selections or {}),
            patch_overrides=patch_overrides,
        )

    def test_inventory_contains_the_eight_source_backed_seeds(self) -> None:
        self.assertEqual(
            available_benchmark_seeds(ROOT / "database"),
            [
                "fm_datacenter_smoke_transport",
                "fm_global_rack_storage_suppression",
                "iso_9705_room_corner_fire",
                "lithium_ion_battery_fire",
                "mccaffrey_buoyant_plume",
                "nist_parallel_panel_flame_spread",
                "pmma_solid_pyrolysis",
                "steckler_compartment_fire",
            ],
        )

    def test_mccaffrey_maps_selected_variant_without_defaults(self) -> None:
        self.configure_case(
            ["Fuel_NaturalGas_BurnerInlet"],
            ["Fuel_NaturalGas_BurnerInlet"],
        )
        result = self.import_seed("mccaffrey_buoyant_plume", {"hrr_kw": 21.7})
        source = result.workflow_patch["sources"][0]
        self.assertEqual(source["target_hrr"], 21_700.0)
        self.assertEqual(source["heat_of_combustion"], 45_000_000.0)
        self.assertEqual(source["patch_name"], "Fuel_NaturalGas_BurnerInlet")
        self.assertEqual(
            result.workflow_patch["firePhysicalModel"]["radiative_fraction"],
            0.21,
        )
        with self.assertRaisesRegex(ValueError, "requires selections.hrr_kw"):
            self.import_seed("mccaffrey_buoyant_plume")

    def test_iso9705_imports_direct_mass_flux_and_api_persists_provenance(self) -> None:
        self.configure_case(
            ["Fuel_Methane_BurnerTopSource"],
            ["Fuel_Methane_BurnerTopSource"],
        )
        response = import_case_benchmark_seed(BenchmarkSeedImportRequest(
            case_path=str(self.case),
            benchmark_id="iso_9705_room_corner_fire",
            apply=True,
        ))

        self.assertTrue(response["applied"])
        source = response["workflow_patch"]["sources"][0]
        self.assertEqual(len(source["time_series"]), 16)
        self.assertIsNone(source["heat_of_combustion"])
        self.assertTrue(any(
            "layered_room_wall" in item for item in response["blockers"]
        ))
        self.assertAlmostEqual(
            source["time_series"][1]["fuel_mass_flow_rate"],
            0.014798,
        )
        metadata = json.loads((self.case / ".viscfd_metadata.json").read_text())
        self.assertEqual(
            metadata["workflow"]["monitors"]["probes"][0]["name"],
            "preserved",
        )
        self.assertEqual(
            metadata["workflow"]["benchmarkSeed"]["case_id"],
            "iso_9705_room_corner_fire",
        )
        self.assertTrue((self.case / ".prepfoam" / "benchmark" / "seed.json").is_file())
        self.assertTrue((self.case / ".prepfoam" / "benchmark" / "import.json").is_file())

    def test_pmma_selection_maps_material_and_external_flux(self) -> None:
        target = "Fuel_PMMA_IrradiatedSampleDisc"
        self.configure_case([target], [target])
        result = self.import_seed(
            "pmma_solid_pyrolysis",
            {"external_flux_kw_m2": 50},
        )
        assignment = result.workflow_patch["materials"]["assignments"][0]
        self.assertEqual(assignment["material_id"], "pmma_umd_2021")
        self.assertEqual(assignment["region"], "pmmaRegion")
        flux = result.workflow_patch["benchmarkSeed"]["external_heat_fluxes"][0]
        self.assertEqual(flux["flux_w_m2"], 50_000.0)

    def test_missing_scientific_inputs_are_blockers_not_runtime_defaults(self) -> None:
        self.configure_case(
            [
                "Fuel_Cardboard_BoxArray",
                "Fuel_Wood_PalletArray",
                "Fuel_PMMA_LeftPanel",
                "Fuel_PMMA_RightPanel",
                "Fuel_Propane_BurnerTopSource",
            ],
            ["Fuel_Propane_BurnerTopSource"],
        )
        rack = self.import_seed(
            "fm_global_rack_storage_suppression",
            {"rack_tiers": 3},
        )
        self.assertTrue(any("measured droplet profile" in item for item in rack.blockers))
        self.assertEqual(rack.workflow_patch["suppression"]["sprinklers"], [])
        self.assertFalse(rack.workflow_patch["suppression"]["enabled"])

        panels = self.import_seed("nist_parallel_panel_flame_spread")
        self.assertTrue(any("layered_panel_backing" in item for item in panels.blockers))
        panel_source = panels.workflow_patch["sources"][0]
        self.assertEqual(panel_source["fuel_species"], "C3H8")
        self.assertAlmostEqual(panel_source["heat_of_combustion"], 46_334_625.0)
        self.assertGreater(len(panel_source["time_series"]), 2)

        data_center = self.import_seed(
            "fm_datacenter_smoke_transport",
            {"flow_ach": 78},
        )
        self.assertTrue(any("source patch is absent" in item for item in data_center.blockers))
        self.assertTrue(any("porous_screen_zones" in item for item in data_center.blockers))
        self.assertTrue(any("leak_network" in item for item in data_center.blockers))

        battery = self.import_seed("lithium_ion_battery_fire")
        self.assertTrue(any("battery_vent" in item for item in battery.blockers))
        self.assertEqual(battery.workflow_patch["sources"], [])

    def test_datacenter_maps_only_an_explicit_fan_patch_and_preserves_network_gaps(self) -> None:
        self.configure_case([], ["Fan_Outlet", "Fuel_Propylene_SmokeSourcePatch"])
        result = self.import_seed(
            "fm_datacenter_smoke_transport",
            {"flow_ach": 78},
            {"fan": "Fan_Outlet"},
        )

        forced = result.workflow_patch["airflow"]["forced_boundaries"]
        self.assertEqual(len(forced), 1)
        self.assertEqual(forced[0]["role"], "outlet")
        self.assertEqual(forced[0]["patch_name"], "Fan_Outlet")
        self.assertAlmostEqual(forced[0]["volume_flow_rate"], 3.769538618)
        inventory = result.workflow_patch["benchmarkSeed"]["airflow"]["fds_inventory"]
        transform = result.workflow_patch["benchmarkSeed"]["airflow"]["coordinate_transform"]
        self.assertEqual(transform["matrix"], [[0, 1, 0], [1, 0, 0], [0, 0, 1]])
        self.assertGreater(inventory["screens"][0]["placement_count"], 0)
        self.assertNotIn("placement_bounds", inventory["screens"][0])
        self.assertGreater(inventory["resolved_leak_endpoints"], inventory["leak_count"])
        self.assertEqual(len(inventory["screens"]), 14)
        self.assertEqual(inventory["leak_count"], 311)
        plans = result.workflow_patch["benchmarkSeed"]["airflow"]["screen_zone_plans"]
        self.assertEqual(len(plans), 6)
        self.assertTrue(all(plan["placement_count"] > 0 for plan in plans))
        self.assertFalse(any("fan_patch" in item for item in result.blockers))
        self.assertTrue(any("porous_screen_zones" in item for item in result.blockers))
        source = result.workflow_patch["sources"][0]
        self.assertEqual(source["fuel_species"], "C3H6")
        self.assertEqual(source["patch_name"], "Fuel_Propylene_SmokeSourcePatch")
        self.assertEqual(len(source["time_series"]), 2)
        self.assertAlmostEqual(
            source["time_series"][-1]["fuel_mass_flow_rate"],
            0.000271998976,
        )

    def test_steckler_reports_missing_planar_patch(self) -> None:
        target = "Solid_CeramicFiber_RoomShell"
        self.configure_case([target, "Boundary_Methane_Burner"], [target])
        result = self.import_seed("steckler_compartment_fire")
        self.assertTrue(any("planar methane burner patch" in item for item in result.blockers))
        self.assertEqual(result.workflow_patch["sources"], [])
        assignment = result.workflow_patch["materials"]["assignments"][0]
        self.assertEqual(assignment["material_id"], "ceramic_fiberboard_steckler")

    def test_steckler_maps_source_with_pinned_fds_thermochemistry(self) -> None:
        target = "Solid_CeramicFiber_RoomShell"
        burner = "Boundary_Methane_Burner"
        self.configure_case([target, burner], [target, burner])
        result = self.import_seed("steckler_compartment_fire")

        self.assertEqual(result.blockers, [])
        source = result.workflow_patch["sources"][0]
        self.assertEqual(source["delivery_mode"], "surface_patch")
        self.assertEqual(source["patch_name"], burner)
        self.assertEqual(source["target_hrr"], 62_900.0)
        self.assertAlmostEqual(source["heat_of_combustion"], 50_027_365.0)
        self.assertEqual(source["inlet_temperature"], 373.15)


class SyntheticBenchmarkSeedTests(unittest.TestCase):
    """Importer behavior, not scientific validation of the reference datasets."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.database = self.root / "database"
        self.case = self.root / "case"
        (self.case / "system").mkdir(parents=True)
        (self.case / "constant/polyMesh").mkdir(parents=True)
        (self.case / "system/controlDict").write_text("application fireFoam;\n")
        (self.case / "constant/polyMesh/boundary").write_text(
            boundary_text(["Fuel_Methane_BurnerTopSource", "Fuel_NaturalGas_BurnerInlet"])
        )
        (self.case / ".viscfd_metadata.json").write_text(json.dumps({
            "workflow": {"monitors": {"probes": [{"name": "preserved"}]}}
        }))
        guard = patch("core.case_paths.DEFAULT_CASES_ROOT", self.root)
        guard.start()
        self.addCleanup(guard.stop)

    def seed(self, identity, **values):
        path = self.database / identity / "seed.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({
            "schema": "prepfoam-benchmark-seed-v1", "case_id": identity, **values,
        }))
        return path

    def test_selected_variant_requires_explicit_selection(self):
        identity = "mccaffrey_buoyant_plume"
        self.seed(identity, variants=[{"hrr_kW": 10, "surface_temperature_C": 20,
                                     "radiative_fraction": 0.1}],
                  combustion={"heat_of_combustion_kJ_kg": 40000})
        self.assertEqual(available_benchmark_seeds(self.database), [identity])
        kwargs = dict(case=self.case, database_root=self.database, benchmark_id=identity)
        with self.assertRaisesRegex(ValueError, "requires selections.hrr_kw"):
            import_benchmark_seed(**kwargs, selections=BenchmarkSeedSelections())
        result = import_benchmark_seed(**kwargs, selections=BenchmarkSeedSelections(hrr_kw=10))
        self.assertEqual(result.workflow_patch["sources"][0]["target_hrr"], 10000)
        self.assertEqual(result.workflow_patch["sources"][0]["heat_of_combustion"], 40_000_000)

    def test_api_persists_synthetic_mass_flow_and_preserves_other_state(self):
        identity = "iso_9705_room_corner_fire"
        seed = self.seed(identity, recommended_variant={"reference_input": "pulse.fds"})
        seed.with_name("pulse.fds").write_text(
            "&REAC FUEL='METHANE' /\n"
            "&SURF ID='fire', MASS_FLUX=0.02, RAMP_MF='pulse' /\n"
            "&RAMP ID='pulse', T=0, F=0 /\n"
            "&RAMP ID='pulse', T=2, F=1 /\n"
            "&RAMP ID='pulse', T=4, F=0 /\n"
        )
        with patch("api.case.PROJECT_ROOT", self.root):
            response = import_case_benchmark_seed(BenchmarkSeedImportRequest(
                case_path=str(self.case), benchmark_id=identity, apply=True,
            ))
        self.assertTrue(response["applied"])
        source = response["workflow_patch"]["sources"][0]
        self.assertIsNone(source["heat_of_combustion"])
        self.assertEqual([p["fuel_mass_flow_rate"] for p in source["time_series"]], [0, 0.02, 0])
        self.assertTrue(any("layered_room_wall" in b for b in response["blockers"]))
        saved = json.loads((self.case / ".viscfd_metadata.json").read_text())
        self.assertEqual(saved["workflow"]["monitors"]["probes"], [{"name": "preserved"}])
        self.assertTrue((self.case / ".prepfoam/benchmark/import.json").is_file())


if __name__ == "__main__":
    unittest.main()
