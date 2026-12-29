from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from api.materials import MaterialAssignment, _with_library_defaults
from scripts.configure_coupled_pyrolysis import (
    material_from_library,
    write_region_constant,
    write_region_zero,
)


BOUNDARY = """FoamFile
{
    version 2.0;
    format ascii;
    class polyBoundaryMesh;
    object boundary;
}
3
(
    exposed
    {
        type patch;
        nFaces 1;
        startFace 0;
    }
    region0_to_pmmaRegion_sample
    {
        type mappedWall;
        nFaces 1;
        startFace 1;
    }
    oneDEmptyPatch
    {
        type empty;
        nFaces 4;
        startFace 2;
    }
)
"""


class MultistepMaterialMappingTests(unittest.TestCase):
    def test_library_assignment_exposes_the_validated_umd_network(self) -> None:
        assignment = _with_library_defaults(MaterialAssignment(
            target="Fuel_PMMA_Sample",
            material_id="pmma_umd_2021",
        ))

        self.assertEqual(assignment.region, "pmmaRegion")
        self.assertEqual(assignment.gas_species, "MMA")
        self.assertIsNotNone(assignment.reaction_network)
        self.assertEqual(len(assignment.reaction_network.reactions), 2)

    def test_material_writer_emits_all_component_fields_and_preserves_heat_bc(self) -> None:
        material = material_from_library("pmma_umd_2021", "pmmaRegion")
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            boundary = case / "constant" / "pmmaRegion" / "polyMesh" / "boundary"
            boundary.parent.mkdir(parents=True)
            boundary.write_text(BOUNDARY)
            zero = case / "0" / "pmmaRegion"
            zero.mkdir(parents=True)
            original_temperature = "authoritative external heat-flux boundary\n"
            (zero / "T").write_text(original_temperature)

            write_region_constant(case, material)
            write_region_zero(case, material)

            self.assertEqual((zero / "T").read_text(), original_temperature)
            for field, initial in (
                ("PMMA", "uniform 1.0"),
                ("PMMA_INT", "uniform 0.0"),
                ("PMMA_CHAR", "uniform 0.0"),
            ):
                text = (zero / field).read_text()
                self.assertIn(initial, text)
            reactions = (
                case / "constant" / "pmmaRegion" / "reactions"
            ).read_text()
            self.assertIn("pmmaToIntermediate", reactions)
            self.assertIn("intermediateToChar", reactions)


if __name__ == "__main__":
    unittest.main()
