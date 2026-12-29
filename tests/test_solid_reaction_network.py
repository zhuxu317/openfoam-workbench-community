from pathlib import Path
import json
import math
import sys
import tempfile
import unittest

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from core.solid_reactions import (
    GasSpeciesThermo,
    SolidComponent,
    SolidReactionNetwork,
    SolidReactionStep,
    render_solid_reaction_network,
    umd_pmma_network,
    umd_pmma_reference_network,
    write_solid_reaction_network,
)


def gas_fixture(name: str = "MMA") -> GasSpeciesThermo:
    return GasSpeciesThermo(
        name=name,
        molecular_weight=100.1179,
        high_cp_coefficients=(
            1.25278274e1,
            2.51768500e-2,
            -9.11142068e-6,
            1.47235313e-9,
            -8.80615201e-14,
            -5.18939696e4,
            -3.28338508e1,
        ),
        low_cp_coefficients=(
            6.44846009,
            1.49046334e-2,
            6.25237489e-5,
            -9.05328362e-8,
            3.66335422e-11,
            -4.88999072e4,
            5.10355831,
        ),
        sutherland_as=1.67212e-6,
        sutherland_ts=170.672,
        provenance=(
            "Syntax-only C5H8O2 gas test fixture; not asserted as calibrated MMA thermo"
        ),
    )


class SolidReactionNetworkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        source = (
            ROOT
            / "tests"
            / "fixtures"
            / "umd_pmma_2021.json"
        )
        cls.umd_record = json.loads(source.read_text())

    def test_umd_two_step_series_is_ingested_without_changing_kinetics(self) -> None:
        network = umd_pmma_network(self.umd_record, gas_fixture())

        self.assertEqual(network.topology, "series")
        self.assertEqual([item.name for item in network.components], [
            "PMMA", "PMMA_INT", "PMMA_CHAR",
        ])
        self.assertEqual(len(network.reactions), 2)
        self.assertEqual(
            [item.pre_exponential_factor for item in network.reactions],
            [4.95e16, 1.35e11],
        )
        self.assertEqual(
            [item.activation_energy for item in network.reactions],
            [164_000, 164_000],
        )
        self.assertEqual(
            [item.heat_of_reaction for item in network.reactions],
            [5_000, 817_000],
        )
        self.assertTrue(math.isclose(
            network.reactions[0].activation_temperature,
            164_000 / 8.31446261815324,
        ))

    def test_render_maps_v2206_solid_yields_and_reaction_heat(self) -> None:
        network = umd_pmma_network(self.umd_record, gas_fixture())
        rendered = render_solid_reaction_network("pmmaRegion", network)

        self.assertAlmostEqual(rendered.effective_densities["PMMA"], 1210)
        self.assertAlmostEqual(rendered.effective_densities["PMMA_INT"], 1185.8)
        self.assertAlmostEqual(rendered.effective_densities["PMMA_CHAR"], 2.3716)
        self.assertAlmostEqual(
            rendered.formation_enthalpies["PMMA_INT"],
            5_000 / 0.98,
        )
        self.assertAlmostEqual(
            rendered.formation_enthalpies["PMMA_CHAR"],
            ((5_000 / 0.98) + 817_000) / 0.002,
        )
        reactions = rendered.files["reactions"]
        self.assertIn("PMMA = 0.98 PMMA_INT + 0.02 MMA", reactions)
        self.assertIn("PMMA_INT = 0.002 PMMA_CHAR + 0.998 MMA", reactions)
        self.assertEqual(
            rendered.initial_mass_fractions,
            {"PMMA": 1.0, "PMMA_INT": 0.0, "PMMA_CHAR": 0.0},
        )

    def test_reference_mapping_records_the_mma_transport_limitation(self) -> None:
        network = umd_pmma_reference_network(self.umd_record)

        self.assertEqual(network.gas_species[0].name, "MMA")
        self.assertIn("linear Cp fit", network.gas_species[0].provenance)
        self.assertIn("not measured MMA transport", network.gas_species[0].provenance)

    def test_writer_keeps_generated_artifacts_together_in_region(self) -> None:
        network = umd_pmma_network(self.umd_record, gas_fixture())
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            write_solid_reaction_network(case, "pmmaRegion", network)
            target = case / "constant" / "pmmaRegion"

            self.assertEqual(
                {item.name for item in target.iterdir()},
                {
                    "thermophysicalProperties",
                    "thermo.solid",
                    "reactions",
                    "prepfoamReactionMapping.json",
                },
            )
            mapping = json.loads((target / "prepfoamReactionMapping.json").read_text())
            self.assertEqual(mapping["network"]["topology"], "series")
            self.assertIn("effective_density_reason", mapping["openfoam_v2206_mapping"])

    def test_rejects_unreachable_or_branching_v2206_network(self) -> None:
        components = [
            SolidComponent(
                name="A",
                density=100,
                heat_capacity=1000,
                conductivity=0.1,
                initial_mass_fraction=1,
            ),
            SolidComponent(
                name="B",
                density=50,
                heat_capacity=1000,
                conductivity=0.1,
            ),
        ]
        common = dict(
            solid_product="B",
            gas_product="gas",
            solid_yield=0.5,
            pre_exponential_factor=1e6,
            activation_energy=100_000,
            heat_of_reaction=10_000,
        )
        with self.assertRaisesRegex(ValidationError, "one reaction per solid reactant"):
            SolidReactionNetwork(
                name="invalid",
                components=components,
                gas_species=[gas_fixture("gas")],
                reactions=[
                    SolidReactionStep(name="r1", reactant="A", **common),
                    SolidReactionStep(name="r2", reactant="A", **common),
                ],
                provenance="test",
            )


if __name__ == "__main__":
    unittest.main()
