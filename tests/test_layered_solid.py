from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from configure_layered_solid import (
    LayeredSolidConfig,
    layer_component_values,
    write_region_extrusion_dicts,
    write_reactive_layered_region,
    write_inert_layered_region,
    fluid_radiation_enabled,
    set_coupled_temperature_thermal_inertia,
    synchronize_region_decomposition,
)
from core.solid_reactions import (
    GasSpeciesThermo,
    SolidComponent,
    SolidReactionNetwork,
    SolidReactionStep,
)


BOUNDARY = """FoamFile
{
    object boundary;
}
2
(
    region0_to_wallRegion_Wall_zone
    {
        type mappedWall;
        nFaces 1;
        startFace 0;
    }
    outer
    {
        type patch;
        nFaces 1;
        startFace 1;
    }
)
"""


class LayeredSolidTests(unittest.TestCase):
    def panel_tutorial(self, reacting=False):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        source = Path(directory.name)
        paths = ["system/panelRegion/fvSchemes", "system/panelRegion/fvSolution"]
        if reacting:
            paths.append("constant/panelRegion/chemistryProperties")
        for path in paths:
            target = source / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(f"// test fixture {path}\n")
        return source

    def test_synchronizes_root_and_region_decomposition(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            (case / "system" / "panelRegion").mkdir(parents=True)
            (case / "system" / "ceilingRegion").mkdir()
            root = case / "system" / "decomposeParDict"
            root.write_text("numberOfSubdomains 16;\nmethod scotch;\n")
            (case / "system" / "panelRegion" / "decomposeParDict").write_text(
                "numberOfSubdomains 16;\nmethod scotch;\n"
            )

            synchronized = synchronize_region_decomposition(case, 8)

            self.assertEqual(synchronized, ["panelRegion"])
            self.assertIn("numberOfSubdomains 8;", root.read_text())
            self.assertEqual(
                (case / "system" / "panelRegion" / "decomposeParDict").read_text(),
                root.read_text(),
            )

    def test_rejects_invalid_parallel_rank_count(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "positive"):
                synchronize_region_decomposition(Path(directory), 0)

    def reaction_network(self) -> SolidReactionNetwork:
        return SolidReactionNetwork(
            name="ANALYTIC_ONE_STEP",
            components=[
                SolidComponent(
                    name="VIRGIN",
                    density=500,
                    heat_capacity=1200,
                    conductivity=0.15,
                    initial_mass_fraction=1,
                ),
                SolidComponent(
                    name="CHAR",
                    density=100,
                    heat_capacity=1000,
                    conductivity=0.1,
                ),
            ],
            gas_species=[GasSpeciesThermo(
                name="CH4",
                molecular_weight=16.0428,
                high_cp_coefficients=(1, 0, 0, 0, 0, 0, 0),
                low_cp_coefficients=(1, 0, 0, 0, 0, 0, 0),
                sutherland_as=1.67212e-6,
                sutherland_ts=170.672,
                provenance="analytic test",
            )],
            reactions=[SolidReactionStep(
                name="virginToChar",
                reactant="VIRGIN",
                solid_product="CHAR",
                gas_product="CH4",
                solid_yield=0.2,
                pre_exponential_factor=1e7,
                activation_energy=100000,
                heat_of_reaction=100000,
            )],
            provenance="analytic test",
        )

    def config(self) -> LayeredSolidConfig:
        return LayeredSolidConfig.model_validate({
            "target": "Wall",
            "region": "wallRegion",
            "layers": [
                {
                    "name": "KLITE",
                    "material_id": "klite_htz",
                    "thickness": 0.025,
                    "cells": 2,
                    "density": 250,
                    "heat_capacity": 1100,
                    "conductivity": 0.12,
                    "provenance": "analytic test",
                },
                {
                    "name": "GYPSUM",
                    "material_id": "gypsum",
                    "thickness": 0.0125,
                    "cells": 1,
                    "density": 800,
                    "heat_capacity": 1000,
                    "conductivity": 0.17,
                    "provenance": "analytic test",
                },
            ],
        })

    def test_cell_modulo_maps_surface_to_backing_layers(self) -> None:
        config = self.config()
        self.assertEqual(
            layer_component_values(config, "KLITE", 6),
            [1, 1, 0, 1, 1, 0],
        )
        self.assertEqual(
            layer_component_values(config, "GYPSUM", 6),
            [0, 0, 1, 0, 0, 1],
        )

    def test_single_material_skin_is_supported(self) -> None:
        config = self.config().model_copy(update={
            "layers": [self.config().layers[0]],
        })
        self.assertEqual(config.total_cells_per_column, 2)
        self.assertEqual(layer_component_values(config, "KLITE", 4), [1, 1, 1, 1])

    def test_disabled_fluid_radiation_does_not_reference_missing_qr_field(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case = Path(temporary_directory)
            (case / "constant").mkdir()
            (case / "constant" / "radiationProperties").write_text("radiation off;\n")
            self.assertFalse(fluid_radiation_enabled(case))

    def test_incompatible_region_cell_count_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "not divisible"):
            layer_component_values(self.config(), "KLITE", 5)

    def test_inexact_physical_layer_split_is_rejected(self) -> None:
        payload = self.config().model_dump(mode="json")
        payload["layers"][1]["thickness"] = 0.012
        with self.assertRaisesRegex(ValueError, "equal normal cell size"):
            LayeredSolidConfig.model_validate(payload)

    def test_extrusion_dict_combines_source_patches_without_scanning(self) -> None:
        config = self.config().model_copy(update={
            "source_patches": ["PanelLeft", "PanelRight"],
        })
        boundary = BOUNDARY.replace(
            "region0_to_wallRegion_Wall_zone", "PanelLeft"
        ).replace("outer", "PanelRight")
        with tempfile.TemporaryDirectory() as temporary_directory:
            case = Path(temporary_directory)
            mesh = case / "constant" / "polyMesh"
            mesh.mkdir(parents=True)
            (mesh / "boundary").write_text(boundary)
            topo, extrude = write_region_extrusion_dicts(case, config)
            topo_text = topo.read_text()
            extrude_text = extrude.read_text()

        self.assertIn("sourceInfo { patch PanelLeft; }", topo_text)
        self.assertIn("action add;", topo_text)
        self.assertIn("sourceInfo { patch PanelRight; }", topo_text)
        self.assertIn("nLayers 3;", extrude_text)
        self.assertIn("thickness 0.0375;", extrude_text)

    def test_extrusion_dict_can_restrict_patch_to_physical_interface_box(self) -> None:
        config = self.config().model_copy(update={
            "source_patches": ["PanelLeft"],
            "source_face_box": ((-0.001, 0.0, 0.0), (0.001, 2.0, 3.0)),
        })
        boundary = BOUNDARY.replace(
            "region0_to_wallRegion_Wall_zone", "PanelLeft"
        )
        with tempfile.TemporaryDirectory() as temporary_directory:
            case = Path(temporary_directory)
            mesh = case / "constant" / "polyMesh"
            mesh.mkdir(parents=True)
            (mesh / "boundary").write_text(boundary)
            topo, _ = write_region_extrusion_dicts(case, config)
            topo_text = topo.read_text()

        self.assertIn("action subset;", topo_text)
        self.assertIn("source boxToFace;", topo_text)
        self.assertIn("box (-0.001 0 0) (0.001 2 3);", topo_text)

    def test_extrusion_dict_can_partition_patch_by_outward_face_normal(self) -> None:
        config = self.config().model_copy(update={
            "source_patches": ["PanelLeft"],
            "source_face_normal": (0.0, 1.0, 0.0),
            "source_face_normal_tolerance": 0.02,
        })
        boundary = BOUNDARY.replace(
            "region0_to_wallRegion_Wall_zone", "PanelLeft"
        )
        with tempfile.TemporaryDirectory() as temporary_directory:
            case = Path(temporary_directory)
            mesh = case / "constant" / "polyMesh"
            mesh.mkdir(parents=True)
            (mesh / "boundary").write_text(boundary)
            topo, _ = write_region_extrusion_dicts(case, config)
            topo_text = topo.read_text()

        self.assertIn("source normalToFace;", topo_text)
        self.assertIn("normal (0 1 0);", topo_text)
        self.assertIn("cos 0.02;", topo_text)

    def test_writer_generates_spatial_composition_and_mapping(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case = Path(temporary_directory)
            mesh = case / "constant" / "wallRegion" / "polyMesh"
            mesh.mkdir(parents=True)
            (mesh / "boundary").write_text(BOUNDARY)
            (mesh / "cellToPatchFaceAddressing").write_text("FoamFile{}\n6\n(\n0\n0\n0\n1\n1\n1\n)\n")
            (case / "0").mkdir()
            (case / "system").mkdir()
            (case / "system" / "decomposeParDict").write_text(
                "numberOfSubdomains 8;\n"
            )
            (case / "0" / "T").write_text("""FoamFile{}
boundaryField
{
    region0_to_wallRegion_Wall_zone
    {
        type zeroGradient;
    }
}
""")
            tutorial = self.panel_tutorial()
            with patch("configure_layered_solid.INERT_SOLID_TUTORIAL", tutorial):
                mapping = write_inert_layered_region(case, self.config())
            for name in ("fvSchemes", "fvSolution"):
                self.assertEqual((case / "system/wallRegion" / name).read_bytes(),
                                 (tutorial / "system/panelRegion" / name).read_bytes())

            thermo = (case / "constant" / "wallRegion" / "thermophysicalProperties").read_text()
            klite = (case / "0" / "wallRegion" / "KLITE").read_text()
            gypsum = (case / "0" / "wallRegion" / "GYPSUM").read_text()
            temperature = (case / "0" / "wallRegion" / "T").read_text()
            fluid_temperature = (case / "0" / "T").read_text()
            region_decomposition = (
                case / "system" / "wallRegion" / "decomposeParDict"
            ).read_text()

        self.assertIn("mixture         multiComponentMixture", thermo)
        self.assertIn("species (KLITE GYPSUM);", thermo)
        self.assertIn("nonuniform List<scalar>\n6", klite)
        self.assertIn("1\n1\n0\n1\n1\n0", klite)
        self.assertIn("0\n0\n1\n0\n0\n1", gypsum)
        self.assertIn("turbulentTemperatureRadCoupledMixed", temperature)
        self.assertIn("turbulentTemperatureRadCoupledMixed", fluid_temperature)
        self.assertIn("thermalInertia  true;", temperature)
        self.assertIn("thermalInertia  true;", fluid_temperature)
        self.assertEqual(region_decomposition, "numberOfSubdomains 8;\n")
        self.assertIn("qr              none;", fluid_temperature)
        self.assertNotIn("type zeroGradient", fluid_temperature)
        self.assertEqual(mapping["columns"], 2)
        self.assertEqual(
            mapping["fluid_temperature_interfaces"],
            ["region0_to_wallRegion_Wall_zone"],
        )
        self.assertEqual(mapping["cell_layer_mapping"], "extrudeToRegionMesh cell label modulo nLayers")

    def test_reacting_writer_maps_front_reactant_and_inert_backing(self) -> None:
        config = self.config().model_copy(update={
            "gas_product_to_carrier": {"CH4": "CH4"},
            "gas_product_mapping_note": "analytic identity mapping",
            "layers": [
                self.config().layers[0].model_copy(update={
                    "name": "REACTIVE",
                    "cells": 2,
                    "reaction_network": self.reaction_network(),
                }),
                self.config().layers[1],
            ],
        })
        with tempfile.TemporaryDirectory() as temporary_directory:
            case = Path(temporary_directory)
            mesh = case / "constant" / "wallRegion" / "polyMesh"
            mesh.mkdir(parents=True)
            (mesh / "boundary").write_text(BOUNDARY)
            (mesh / "cellToPatchFaceAddressing").write_text(
                "FoamFile{}\n6\n(\n0\n0\n0\n1\n1\n1\n)\n"
            )
            (case / "0").mkdir()
            (case / "0" / "T").write_text("""FoamFile{}
boundaryField
{
    region0_to_wallRegion_Wall_zone
    {
        type zeroGradient;
    }
}
""")
            (case / "0" / "CH4").write_text("""FoamFile{}
boundaryField
{
    region0_to_wallRegion_Wall_zone
    {
        type totalFlowRateAdvectiveDiffusive;
        value uniform 0;
    }
}
""")
            tutorial = self.panel_tutorial(reacting=True)
            with patch("configure_layered_solid.REACTING_SOLID_TUTORIAL", tutorial):
                mapping = write_reactive_layered_region(case, config)
            for name in ("fvSchemes", "fvSolution"):
                self.assertEqual((case / "system/wallRegion" / name).read_bytes(),
                                 (tutorial / "system/panelRegion" / name).read_bytes())
            chemistry = "constant/wallRegion/chemistryProperties"
            self.assertEqual((case / chemistry).read_bytes(),
                             (tutorial / "constant/panelRegion/chemistryProperties").read_bytes())
            virgin = (case / "0" / "wallRegion" / "VIRGIN").read_text()
            char = (case / "0" / "wallRegion" / "CHAR").read_text()
            backing = (case / "0" / "wallRegion" / "GYPSUM").read_text()
            zones = (case / "constant" / "pyrolysisZones").read_text()
            solid_temperature = (case / "0" / "wallRegion" / "T").read_text()
            fluid_temperature = (case / "0" / "T").read_text()

        self.assertIn("1\n1\n1e-12\n1\n1\n1e-12", virgin)
        self.assertIn("0\n0\n0\n0\n0\n0", char)
        self.assertIn("0\n0\n0.999999999999\n0\n0\n0.999999999999", backing)
        self.assertIn("reactingOneDim", zones)
        self.assertIn(
            "thermalInertia  true;",
            solid_temperature,
        )
        self.assertIn("thermalInertia  true;", fluid_temperature)
        self.assertEqual(mapping["reactive_layer"], "REACTIVE")
        self.assertTrue(mapping["interface_thermal_inertia"])
        self.assertEqual(
            mapping["pyrolysis_carrier_mapping"]["primary_carrier_species"],
            "CH4",
        )
        self.assertTrue(mapping["pyrolysis_carrier_mapping"]["identity_mapping"])
        self.assertEqual(mapping["numerical_mass_fraction_floor"]["value"], 1e-12)

    def test_non_identity_carrier_mapping_requires_declared_model_form_note(self) -> None:
        payload = self.config().model_dump(mode="json")
        payload["layers"][0]["reaction_network"] = self.reaction_network().model_dump(
            mode="json"
        )
        payload["gas_product_to_carrier"] = {"CH4": "C3H8"}
        with self.assertRaisesRegex(ValueError, "provenance/model-form note"):
            LayeredSolidConfig.model_validate(payload)

    def test_existing_ascii_restart_can_enable_interface_thermal_inertia(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case = Path(temporary_directory)
            mesh = case / "constant" / "wallRegion" / "polyMesh"
            mesh.mkdir(parents=True)
            (mesh / "boundary").write_text(BOUNDARY)
            for path in (case / "4" / "T", case / "4" / "wallRegion" / "T"):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(
                    "boundaryField\n{\n"
                    "    region0_to_wallRegion_Wall_zone\n"
                    "    {\n"
                    "        type compressible::turbulentTemperatureRadCoupledMixed;\n"
                    "        value uniform 298.15;\n"
                    "    }\n}\n"
                )

            result = set_coupled_temperature_thermal_inertia(
                case,
                "wallRegion",
                time_name="4",
            )

            self.assertTrue(result["thermal_inertia"])
            self.assertEqual(
                result["interfaces"],
                ["region0_to_wallRegion_Wall_zone"],
            )
            self.assertIn("thermalInertia  true;", (case / "4" / "T").read_text())
            self.assertIn(
                "thermalInertia  true;",
                (case / "4" / "wallRegion" / "T").read_text(),
            )


if __name__ == "__main__":
    unittest.main()
