from pathlib import Path
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from _rewrite_bcs import _radiation_enabled, rewrite


BOUNDARY = """FoamFile{}
1
(
    region0_to_wallRegion_wallZone
    {
        type mappedWall;
        nFaces 1;
        startFace 0;
    }
)
"""


class RewriteBoundaryRadiationTests(unittest.TestCase):
    def case(self, root: Path, state: str) -> Path:
        (root / "0").mkdir()
        (root / "constant" / "polyMesh").mkdir(parents=True)
        (root / "constant" / "polyMesh" / "boundary").write_text(BOUNDARY)
        (root / "constant" / "radiationProperties").write_text(
            f"radiation {state};\n"
        )
        return root

    def test_disabled_radiation_writes_none_for_fluid_qr(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = self.case(Path(directory), "off")
            rewrite(case)
            temperature = (case / "0" / "T").read_text()
        self.assertIn("qr              none;", temperature)
        self.assertNotIn("qr              qr;", temperature)

    def test_enabled_radiation_keeps_fluid_qr_coupling(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = self.case(Path(directory), "on")
            self.assertTrue(_radiation_enabled(case))
            rewrite(case)
            temperature = (case / "0" / "T").read_text()
        self.assertIn("qr              qr;", temperature)

    def test_rewrite_uses_declared_primary_fuel_species(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = self.case(Path(directory), "on")
            (case / "constant" / "thermophysicalProperties").write_text(
                "fuel        C3H8;\n"
            )
            rewrite(case)

            propane = (case / "0" / "C3H8").read_text()
            self.assertFalse((case / "0" / "CH4").exists())
            self.assertIn("object      C3H8;", propane)
            self.assertIn("totalFlowRateAdvectiveDiffusive", propane)


if __name__ == "__main__":
    unittest.main()
