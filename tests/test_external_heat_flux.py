from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api.materials import (
    ExternalHeatFluxBoundary,
    ExternalHeatFluxRequest,
    apply_external_heat_flux,
    reapply_external_heat_flux,
)


class ExternalHeatFluxTests(unittest.TestCase):
    def setUp(self) -> None:
        cases_root = ROOT / "data" / "cases"
        self.temporary = tempfile.TemporaryDirectory(
            prefix="external-flux-test-",
            dir=cases_root,
        )
        self.case = Path(self.temporary.name)
        (self.case / "constant" / "pmmaRegion" / "polyMesh").mkdir(parents=True)
        (self.case / "system").mkdir()
        (self.case / "system" / "controlDict").write_text("application fireFoam;\n")
        (self.case / "0" / "pmmaRegion").mkdir(parents=True)
        (self.case / "0" / "T").write_text(
            """FoamFile { class volScalarField; object T; }
dimensions [0 0 0 1 0 0 0];
internalField uniform 298.15;
boundaryField
{
    region0_to_pmmaRegion_Fuel_PMMA_IrradiatedSampleDisc_zone
    {
        type compressible::turbulentTemperatureRadCoupledMixed;
        value uniform 298.15;
    }
}
"""
        )
        (self.case / "constant" / "pmmaRegion" / "polyMesh" / "boundary").write_text(
            """FoamFile { class polyBoundaryMesh; object boundary; }
2
(
    oneDEmptyPatch
    {
        type empty;
        nFaces 4;
        startFace 0;
    }
    region0_to_pmmaRegion_Fuel_PMMA_IrradiatedSampleDisc_zone
    {
        type mappedWall;
        nFaces 1;
        startFace 4;
    }
)
"""
        )
        (self.case / "0" / "pmmaRegion" / "T").write_text(
            """FoamFile { class volScalarField; object T; }
dimensions [0 0 0 1 0 0 0];
internalField uniform 298.15;
boundaryField
{
    oneDEmptyPatch
    {
        type empty;
    }
    region0_to_pmmaRegion_Fuel_PMMA_IrradiatedSampleDisc_zone
    {
        type compressible::turbulentTemperatureRadCoupledMixed;
        value uniform 298.15;
    }
}
"""
        )
        (self.case / ".viscfd_metadata.json").write_text(json.dumps({
            "schema_version": "1",
            "case_name": self.case.name,
            "workflow": {"caseName": self.case.name},
        }))

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_fixed_incident_radiation_is_written_with_provenance(self) -> None:
        result = apply_external_heat_flux(ExternalHeatFluxRequest(
            case_path=str(self.case),
            boundaries=[ExternalHeatFluxBoundary(
                target="Fuel_PMMA_IrradiatedSampleDisc",
                region="pmmaRegion",
                flux_w_m2=50_000,
                provenance="MaCFP UMD cone calorimeter 50 kW/m2 variant",
            )],
        ))

        self.assertEqual(result["applied"][0]["flux_w_m2"], 50_000)
        text = (self.case / "0" / "pmmaRegion" / "T").read_text()
        self.assertIn("type            fixedIncidentRadiation;", text)
        self.assertIn("qrIncident      uniform 50000;", text)
        self.assertNotIn("turbulentTemperatureRadCoupledMixed", text)
        gas_text = (self.case / "0" / "T").read_text()
        self.assertIn("type            zeroGradient;", gas_text)
        self.assertNotIn("turbulentTemperatureRadCoupledMixed", gas_text)
        metadata = json.loads((self.case / ".prepfoam_external_heat_flux.json").read_text())
        self.assertIn("simplePMMApanel", metadata["boundaries"][0]["mapping"])
        workflow = json.loads((self.case / ".viscfd_metadata.json").read_text())
        self.assertEqual(workflow["workflow"]["externalHeatFluxes"][0]["flux_w_m2"], 50_000)

        solid_path = self.case / "0" / "pmmaRegion" / "T"
        solid_path.write_text(solid_path.read_text().replace(
            "fixedIncidentRadiation", "compressible::turbulentTemperatureRadCoupledMixed"
        ))
        gas_path = self.case / "0" / "T"
        gas_path.write_text(gas_path.read_text().replace(
            "zeroGradient", "compressible::turbulentTemperatureRadCoupledMixed"
        ))
        reapplied = reapply_external_heat_flux(self.case)
        self.assertEqual(len(reapplied), 1)
        self.assertIn("fixedIncidentRadiation", solid_path.read_text())
        self.assertIn("zeroGradient", gas_path.read_text())

    def test_missing_region_is_a_clear_conflict(self) -> None:
        request = ExternalHeatFluxRequest(
            case_path=str(self.case),
            boundaries=[ExternalHeatFluxBoundary(
                target="Fuel_PMMA_Missing",
                region="missingRegion",
                flux_w_m2=25_000,
                provenance="test",
            )],
        )
        with self.assertRaises(HTTPException) as caught:
            apply_external_heat_flux(request)
        self.assertEqual(caught.exception.status_code, 409)
        self.assertIn("build the solid region", caught.exception.detail)


if __name__ == "__main__":
    unittest.main()
