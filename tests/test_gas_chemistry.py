from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from core.fds_sources import extract_fds_surface_sources
from core.gas_chemistry import install_single_step_gas_chemistry


class GasChemistryTests(unittest.TestCase):
    def test_installs_source_backed_propylene_chemistry(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            case = root / "case"
            template = (
                root / "openfoam" / "tutorials" / "combustion" / "fireFoam"
                / "LES" / "oppositeBurningPanels" / "constant"
            )
            template.mkdir(parents=True)
            (template / "thermophysicalProperties").write_text("fuel C3H8;\n")
            (template / "reactions").write_text(
                'species (O2 H2O C3H8 CO2 N2);\nreaction "C3H8 + 5O2 = 3CO2 + 4H2O";\n'
            )
            (template / "thermo.compressibleGas").write_text(
                "C3H8\n{\n specie { molWeight 44.01; }\n}\n"
                "O2\n{\n specie { molWeight 31.9988; }\n}\n"
            )
            (case / "0").mkdir(parents=True)
            (case / "constant").mkdir()
            (case / "system").mkdir()
            (case / "0" / "CH4").write_text(
                "FoamFile\n{\n object CH4;\n}\ninternalField uniform 0;\n"
            )
            (case / "system" / "fvSchemes").write_text("div(phi,CH4) Gauss upwind;\n")
            (case / "system" / "fvSolution").write_text('"(CH4|O2).*" 1;\n')

            record = install_single_step_gas_chemistry(
                case,
                "C3H6",
                openfoam_root=root / "openfoam",
            )

            thermo = (case / "constant" / "thermo.compressibleGas").read_text()
            reactions = (case / "constant" / "reactions").read_text()
            self.assertIn("molWeight       42.0813;", thermo)
            self.assertIn("Thigh           6000;", thermo)
            self.assertIn("6.0387 0.0162964", thermo)
            self.assertNotIn("C3H8\n{", thermo)
            self.assertIn("C3H6 + 4.5O2 + 16.92N2 = 3CO2 + 3H2O + 16.92N2", reactions)
            self.assertIn("fuel C3H6;", (case / "constant" / "thermophysicalProperties").read_text())
            self.assertTrue((case / "0" / "C3H6").is_file())
            self.assertFalse((case / "0" / "CH4").exists())
            self.assertIn("object C3H6;", (case / "0" / "C3H6").read_text())
            self.assertIn("C3H6", (case / "system" / "fvSchemes").read_text())
            self.assertNotIn("CH4", (case / "system" / "fvSchemes").read_text())
            sidecar = json.loads((case / ".prepfoam_gas_chemistry.json").read_text())
            self.assertEqual(sidecar["fuel"], "C3H6")
            self.assertEqual(record["reaction"], sidecar["reaction"])

    def test_fds_propylene_surface_maps_to_c3h6(self) -> None:
        imported = extract_fds_surface_sources(
            """
&REAC ID='PROP', FUEL='PROPYLENE', SOOT_YIELD=0.095 /
&SURF ID='SOURCE', MLRPUA=0.02635, SPEC_ID='PROPYLENE', RAMP_Q='FIRE' /
&RAMP ID='FIRE', T=0.0, F=0.0 /
&RAMP ID='FIRE', T=5.0, F=1.0 /
""",
            surface_areas={"SOURCE": 0.1016 * 0.1016},
            source_reference="authoritative.fds",
        )
        source = imported.sources[0]
        self.assertEqual(source.fuel_species, "C3H6")
        self.assertEqual(source.ramp_id, "FIRE")
        config = source.prepfoam_source(name="data_center_source", patch_name="Source")
        self.assertEqual(config.fuel_species, "C3H6")
        self.assertAlmostEqual(config.time_series[-1].fuel_mass_flow_rate, 0.000271998976)


if __name__ == "__main__":
    unittest.main()
