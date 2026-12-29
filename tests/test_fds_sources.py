from __future__ import annotations

from pathlib import Path
import os
import sys
import unittest

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from core.fds_sources import extract_fds_surface_sources
from core.source_boundaries import BurnerSourceConfig, SourceTimePoint


class FDSSurfaceSourceTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("PREPFOAM_RUN_REFERENCE_DATA_TESTS") == "1",
                         "reference-data integration: set PREPFOAM_RUN_REFERENCE_DATA_TESTS=1 with the database inputs")
    def test_iso9705_mass_flux_ramp_maps_all_reference_points(self) -> None:
        reference = (
            ROOT
            / "database/iso_9705_room_corner_fire/model_reference/fds/FDS_Input_Files/ISONG3.fds"
        )
        imported = extract_fds_surface_sources(
            reference.read_text(),
            surface_areas={"fire": 1.0},
            source_reference=str(reference.relative_to(ROOT)),
        )

        self.assertEqual(len(imported.sources), 1)
        source = imported.sources[0]
        self.assertEqual(source.quantity, "mass_flux")
        self.assertEqual(source.fuel_species, "CH4")
        self.assertEqual(source.ramp_id, "fire_ramp")
        self.assertEqual(len(source.time_series), 16)
        self.assertAlmostEqual(source.time_series[1].fuel_mass_flow_rate, 0.014798)
        self.assertAlmostEqual(source.time_series[-1].fuel_mass_flow_rate, 0.0)
        prepfoam = source.prepfoam_source(
            name="iso9705_burner",
            patch_name="Fuel_Methane_BurnerTopSource",
        )
        self.assertIsNone(prepfoam.heat_of_combustion)
        self.assertIsNone(prepfoam.target_hrr)
        self.assertEqual(len(prepfoam.time_series), 16)
        self.assertAlmostEqual(
            prepfoam.time_series[1].fuel_mass_flow_rate or 0.0,
            0.014798,
        )

    @unittest.skipUnless(os.environ.get("PREPFOAM_RUN_REFERENCE_DATA_TESTS") == "1",
                         "reference-data integration: set PREPFOAM_RUN_REFERENCE_DATA_TESTS=1 with the database inputs")
    def test_hrrpua_without_explicit_heat_of_combustion_stays_blocked(self) -> None:
        reference = (
            ROOT
            / "database/nist_parallel_panel_flame_spread/model_reference/fds/"
            "FDS_Input_Files/PMMA_60_kW_2_cm.fds"
        )
        imported = extract_fds_surface_sources(
            reference.read_text(),
            surface_areas={"BURNER": 0.18},
            source_reference=str(reference.relative_to(ROOT)),
        )

        source = next(item for item in imported.sources if item.surface_id == "BURNER")
        self.assertEqual(source.quantity, "hrrpua")
        self.assertEqual(len(source.time_series), 7)
        self.assertIsNone(source.heat_of_combustion)
        self.assertTrue(any("HEAT_OF_COMBUSTION" in item for item in source.warnings))
        with self.assertRaisesRegex(ValueError, "explicit heat of combustion"):
            source.prepfoam_source(
                name="parallel_panel_burner",
                patch_name="Fuel_Propane_BurnerTopSource",
            )

    @unittest.skipUnless(os.environ.get("PREPFOAM_RUN_REFERENCE_DATA_TESTS") == "1",
                         "reference-data integration: set PREPFOAM_RUN_REFERENCE_DATA_TESTS=1 with the database inputs")
    def test_propylene_maps_explicitly_to_c3h6_not_propane(self) -> None:
        reference = (
            ROOT
            / "database/fm_datacenter_smoke_transport/model_reference/fds/"
            "FDS_Input_Files/FM_Datacenter_High_C3H6_SF.fds"
        )
        imported = extract_fds_surface_sources(
            reference.read_text(),
            surface_areas={"propylene-FIRE": 0.1016 * 0.1016},
            source_reference=str(reference.relative_to(ROOT)),
        )

        source = next(item for item in imported.sources if item.surface_id == "propylene-FIRE")
        self.assertEqual(source.quantity, "mlrpua")
        self.assertEqual(source.fuel_name, "PROPYLENE")
        self.assertEqual(source.fuel_species, "C3H6")
        self.assertFalse(any("not mapped" in item for item in source.warnings))
        prepfoam = source.prepfoam_source(
            name="propylene",
            patch_name="Fuel_Propylene_Source",
        )
        self.assertEqual(prepfoam.fuel_species, "C3H6")
        self.assertAlmostEqual(prepfoam.fuel_mass_flow_rate or 0, 0.000271998976)

    def test_synthetic_mass_flux_ramp_and_fuel_mapping(self) -> None:
        for fuel, species in (("METHANE", "CH4"), ("PROPYLENE", "C3H6")):
            with self.subTest(fuel=fuel):
                source = f"""
&REAC FUEL='{fuel}' /
&SURF ID='burner', MASS_FLUX=0.02, RAMP_MF='pulse' /
&RAMP ID='pulse', T=0, F=0 /
&RAMP ID='pulse', T=2, F=1 /
&RAMP ID='pulse', T=4, F=0 /
"""
                result = extract_fds_surface_sources(source, surface_areas={"burner": 0.5},
                                                     source_reference="synthetic unit input")
                converted = result.sources[0].prepfoam_source(name="pilot", patch_name="burner")
                self.assertEqual(converted.fuel_species, species)
                self.assertEqual([p.fuel_mass_flow_rate for p in converted.time_series], [0, 0.01, 0])
                self.assertIsNone(converted.heat_of_combustion)
                self.assertIsNone(converted.target_hrr)

    def test_synthetic_hrr_requires_explicit_combustion_heat(self) -> None:
        source = "&REAC FUEL='PROPANE' /\n&SURF ID='pilot', HRRPUA=20 /\n"
        result = extract_fds_surface_sources(source, surface_areas={"pilot": 0.5})
        self.assertTrue(any("HEAT_OF_COMBUSTION" in w for w in result.sources[0].warnings))
        with self.assertRaisesRegex(ValueError, "explicit heat of combustion"):
            result.sources[0].prepfoam_source(name="pilot", patch_name="inlet")
        source = source.replace("FUEL='PROPANE'", "FUEL='PROPANE', HEAT_OF_COMBUSTION=40000")
        converted = extract_fds_surface_sources(source, surface_areas={"pilot": 0.5}).sources[0]
        self.assertEqual(converted.heat_of_combustion, 40_000_000)
        self.assertEqual(converted.prepfoam_source(name="pilot", patch_name="inlet").target_hrr, 10_000)

    def test_direct_mass_flow_does_not_require_unused_combustion_heat(self) -> None:
        source = BurnerSourceConfig(
            name="measured_mass_flux",
            delivery_mode="surface_patch",
            patch_name="Burner",
            fuel_mass_flow_rate=0.001,
            pilot_power=0,
        )
        self.assertIsNone(source.target_hrr)
        self.assertIsNone(source.heat_of_combustion)

        with self.assertRaisesRegex(ValidationError, "requires heat_of_combustion"):
            BurnerSourceConfig(
                name="unresolved_hrr",
                delivery_mode="surface_patch",
                patch_name="Burner",
                pilot_power=0,
                time_series=[
                    SourceTimePoint(time=0, target_hrr=0),
                    SourceTimePoint(time=1, target_hrr=1000),
                ],
            )


if __name__ == "__main__":
    unittest.main()
