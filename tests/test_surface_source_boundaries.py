from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
import sys

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from core.source_boundaries import (
    BurnerSourceConfig,
    SourceTimePoint,
    apply_surface_fuel_sources,
    replace_patch_field,
)


BOUNDARY = """FoamFile
{
    class polyBoundaryMesh;
}
2
(
    Burner_Inlet
    {
        type            wall;
        physicalType    wall;
        inGroups          1(wall);
        nFaces          4;
        startFace       12;
    }
    Atmosphere
    {
        type            patch;
        nFaces          8;
        startFace       16;
    }
)
"""


def field_text(field_class: str, dimensions: str, internal: str) -> str:
    return f"""FoamFile
{{
    class {field_class};
}}
dimensions {dimensions};
internalField uniform {internal};
boundaryField
{{
    Burner_Inlet
    {{
        type            zeroGradient;
    }}
    Atmosphere
    {{
        type            zeroGradient;
    }}
}}
"""


class SurfaceSourceBoundaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.case = Path(self.temporary_directory.name)
        (self.case / "constant" / "polyMesh").mkdir(parents=True)
        (self.case / "0").mkdir()
        (self.case / "system").mkdir()
        (self.case / "constant" / "polyMesh" / "boundary").write_text(BOUNDARY)
        vector_fields = {"U": "(0 0 0)"}
        scalar_fields = {
            "T": "293.15",
            "CH4": "0",
            "O2": "0.233",
            "N2": "0.767",
            "Ydefault": "0",
            "CO2": "0",
            "H2O": "0",
            "k": "1e-4",
            "nut": "0",
            "alphat": "0",
            "p": "100000",
            "p_rgh": "0",
            "ph_rgh": "0",
        }
        for name, value in vector_fields.items():
            (self.case / "0" / name).write_text(
                field_text("volVectorField", "[0 1 -1 0 0 0 0]", value)
            )
        for name, value in scalar_fields.items():
            (self.case / "0" / name).write_text(
                field_text("volScalarField", "[0 0 0 0 0 0 0]", value)
            )

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_surface_source_writes_firefoam_patch_boundaries(self) -> None:
        source = BurnerSourceConfig(
            name="porous_burner",
            delivery_mode="surface_patch",
            patch_name="Burner_Inlet",
            fuel_species="CH4",
            inlet_temperature=310.0,
            start_time=2.0,
            duration=3.0,
            fuel_mass_flow_rate=None,
            target_hrr=50_000.0,
            heat_of_combustion=50_000_000.0,
            pilot_power=0,
        )

        records = apply_surface_fuel_sources(self.case, [source])

        self.assertEqual(records[0]["mass_flow_rate"], 0.001)
        boundary = (self.case / "constant" / "polyMesh" / "boundary").read_text()
        self.assertIn("type            patch;", boundary)
        self.assertIn("physicalType    patch;", boundary)
        self.assertIn("inGroups          1(patch);", boundary)
        velocity = (self.case / "0" / "U").read_text()
        self.assertIn("type            flowRateInletVelocity;", velocity)
        self.assertIn("massFlowRate     table", velocity)
        self.assertIn("(0 0)", velocity)
        self.assertIn("(2 0.001)", velocity)
        self.assertIn("(5 0.001)", velocity)
        self.assertIn("(5.000001 0)", velocity)
        self.assertIn("rho             rho;", velocity)
        methane = (self.case / "0" / "CH4").read_text()
        self.assertIn("type            totalFlowRateAdvectiveDiffusive;", methane)
        self.assertIn("value           uniform 1;", methane)
        self.assertIn("value           uniform 310;", (self.case / "0" / "T").read_text())
        self.assertIn("value           uniform 0;", (self.case / "0" / "O2").read_text())
        self.assertEqual(records[0]["profile_flow_basis"], "scheduled_mass_flow")
        self.assertEqual(records[0]["time_points"], 5)

    def test_unspecified_delivery_does_not_silently_create_a_volume_source(self) -> None:
        with self.assertRaisesRegex(ValidationError, "requires patch_name"):
            BurnerSourceConfig(
                name="physical_ignitor",
                fuel_mass_flow_rate=0.001,
            )

    def test_patch_rewrite_preserves_binary_internal_field_bytes(self) -> None:
        field_path = self.case / "0" / "ph_rgh"
        binary_values = b"\xff\x00\x80\x10"
        field_path.write_bytes(
            b"FoamFile\n{\n    format binary;\n}\n"
            b"internalField nonuniform List<scalar> 1\n(\n"
            + binary_values
            + b"\n)\n;\nboundaryField\n{\n"
            b"    Burner_Inlet\n    {\n        type zeroGradient;\n    }\n"
            b"    Atmosphere\n    {\n        type zeroGradient;\n    }\n}\n"
        )

        replace_patch_field(
            field_path,
            "Burner_Inlet",
            "type            fixedFluxPressure;\nvalue           $internalField;",
        )

        rewritten = field_path.read_bytes()
        self.assertIn(binary_values, rewritten)
        self.assertIn(b"type            fixedFluxPressure;", rewritten)
        self.assertIn(b"value           $internalField;", rewritten)

    def test_surface_schema_rejects_missing_patch_or_volume_pilot(self) -> None:
        with self.assertRaisesRegex(ValidationError, "requires patch_name"):
            BurnerSourceConfig(
                name="invalid",
                delivery_mode="surface_patch",
                pilot_power=0,
            )
        with self.assertRaisesRegex(ValidationError, "volumetric pilot_power"):
            BurnerSourceConfig(
                name="invalid",
                delivery_mode="surface_patch",
                patch_name="Burner_Inlet",
                pilot_power=1,
            )

    def test_missing_patch_and_species_are_explicit_errors(self) -> None:
        missing_patch = SimpleNamespace(
            name="missing",
            patch_name="Not_A_Patch",
            fuel_species="CH4",
            inlet_temperature=293.15,
            fuel_mass_flow_rate=0.001,
            target_hrr=1,
            heat_of_combustion=1,
        )
        with self.assertRaisesRegex(ValueError, "missing from mesh"):
            apply_surface_fuel_sources(self.case, [missing_patch])

        missing_species = SimpleNamespace(
            **{**missing_patch.__dict__, "patch_name": "Burner_Inlet", "fuel_species": "C3H8"}
        )
        with self.assertRaisesRegex(ValueError, "0/C3H8 is missing"):
            apply_surface_fuel_sources(self.case, [missing_species])

    def test_hrr_profile_generates_mass_flow_and_uniform_value_tables(self) -> None:
        source = BurnerSourceConfig(
            name="iso_ramp",
            delivery_mode="surface_patch",
            patch_name="Burner_Inlet",
            heat_of_combustion=50_000_000,
            pilot_power=0,
            time_series=[
                SourceTimePoint(
                    time=0,
                    target_hrr=0,
                    temperature=293.15,
                    mass_fractions={"CH4": 1.0, "O2": 0.0},
                ),
                SourceTimePoint(
                    time=10,
                    target_hrr=50_000,
                    temperature=310,
                    mass_fractions={"CH4": 0.8, "O2": 0.2},
                ),
            ],
        )

        apply_surface_fuel_sources(self.case, [source])

        velocity = (self.case / "0" / "U").read_text()
        temperature = (self.case / "0" / "T").read_text()
        methane = (self.case / "0" / "CH4").read_text()
        self.assertIn("massFlowRate     table", velocity)
        self.assertIn("(0 0)", velocity)
        self.assertIn("(10 0.001)", velocity)
        self.assertIn("type            uniformFixedValue;", temperature)
        self.assertIn("uniformValue     table", temperature)
        self.assertIn("(10 310)", temperature)
        self.assertIn("uniformValue     table", methane)
        self.assertIn("(10 0.8)", methane)

    def test_csv_profile_writes_portable_constant_files(self) -> None:
        source = BurnerSourceConfig(
            name="csv_burner",
            delivery_mode="surface_patch",
            patch_name="Burner_Inlet",
            pilot_power=0,
            profile_storage="csv_file",
            time_series=[
                SourceTimePoint(time=0, fuel_mass_flow_rate=0, temperature=293.15),
                SourceTimePoint(time=5, fuel_mass_flow_rate=0.002, temperature=500),
            ],
        )

        apply_surface_fuel_sources(self.case, [source])

        velocity = (self.case / "0" / "U").read_text()
        temperature = (self.case / "0" / "T").read_text()
        profile_dir = self.case / "constant" / "prepFoamProfiles"
        self.assertRegex(velocity, r"massFlowRate\s+csvFile;")
        self.assertIn('file            "<constant>/prepFoamProfiles/csv_burner_massFlowRate.csv";', velocity)
        self.assertIn("uniformValue\n        {", temperature)
        self.assertIn("type            csvFile;", temperature)
        self.assertEqual(
            (profile_dir / "csv_burner_massFlowRate.csv").read_text(),
            "time,value\n0,0\n5,0.002\n",
        )
        self.assertEqual(
            (profile_dir / "csv_burner_T.csv").read_text(),
            "time,value\n0,293.15\n5,500\n",
        )

    def test_velocity_profile_generates_vector_uniform_fixed_value(self) -> None:
        source = BurnerSourceConfig(
            name="velocity_inlet",
            delivery_mode="surface_patch",
            patch_name="Burner_Inlet",
            pilot_power=0,
            time_series=[
                SourceTimePoint(time=0, velocity=(0, 0, 0)),
                SourceTimePoint(time=2, velocity=(0, 0, 1.5)),
            ],
        )

        apply_surface_fuel_sources(self.case, [source])

        velocity = (self.case / "0" / "U").read_text()
        self.assertIn("type            uniformFixedValue;", velocity)
        self.assertIn("(2 (0 0 1.5))", velocity)
        self.assertNotIn("massFlowRate", velocity)

    def test_time_series_validation_rejects_ambiguous_profiles(self) -> None:
        with self.assertRaisesRegex(ValidationError, "exactly one"):
            SourceTimePoint(time=0, target_hrr=10, fuel_mass_flow_rate=0.1)
        with self.assertRaisesRegex(ValidationError, "strictly increasing"):
            BurnerSourceConfig(
                name="bad_times",
                delivery_mode="surface_patch",
                patch_name="Burner_Inlet",
                pilot_power=0,
                time_series=[
                    SourceTimePoint(time=1, target_hrr=0),
                    SourceTimePoint(time=1, target_hrr=100),
                ],
            )
        with self.assertRaisesRegex(ValidationError, "same flow quantity"):
            BurnerSourceConfig(
                name="bad_basis",
                delivery_mode="surface_patch",
                patch_name="Burner_Inlet",
                pilot_power=0,
                time_series=[
                    SourceTimePoint(time=0, target_hrr=0),
                    SourceTimePoint(time=1, fuel_mass_flow_rate=0.1),
                ],
            )


if __name__ == "__main__":
    unittest.main()
